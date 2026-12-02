"""Celery application (docs/04 §6). Imports task modules from ``app.*``.

Queues are separate so a big OCR batch cannot delay exports. Tasks are idempotent, carry IDs
only, acknowledge late and have time limits.
"""

from __future__ import annotations

from collections.abc import Mapping
from contextvars import Token
from datetime import timedelta
from typing import Any

from celery import Celery, Task, signals
from celery.schedules import crontab
from kombu import Queue

from app.admin.tasks import beat_schedule as admin_beat_schedule
from app.admissions.tasks import beat_schedule as admissions_beat_schedule
from app.breakglass.tasks import beat_schedule as breakglass_beat_schedule
from app.brief.tasks import beat_schedule as brief_beat_schedule
from app.certificates.tasks import beat_schedule as certificates_beat_schedule
from app.changes.tasks import beat_schedule as changes_beat_schedule
from app.circulars.tasks import beat_schedule as circulars_beat_schedule
from app.compliance.tasks import beat_schedule as compliance_beat_schedule
from app.core.config import get_settings
from app.core.logging import bind_task_context, clear_context, reset_context, setup_logging
from app.core.startup import check_start_up
from app.core.telemetry import setup_telemetry
from app.documents.tasks import beat_schedule as documents_beat_schedule
from app.dq.tasks import beat_schedule as dq_beat_schedule
from app.exports.tasks import beat_schedule as exports_beat_schedule
from app.fees.autopay_tasks import beat_schedule as fees_autopay_beat_schedule
from app.fees.tasks import beat_schedule as fees_beat_schedule
from app.fees.tasks_online import beat_schedule as payments_beat_schedule
from app.fees.upi_tasks import beat_schedule as fees_upi_beat_schedule
from app.identity.tasks import beat_schedule as identity_beat_schedule
from app.imports.tasks import beat_schedule as imports_beat_schedule
from app.insights.tasks import beat_schedule as insights_beat_schedule
from app.knowledge.service import check_provider_agreements
from app.knowledge.tasks import beat_schedule as knowledge_beat_schedule
from app.messaging.relay_sync import beat_schedule as messaging_relay_beat_schedule
from app.messaging.tasks import beat_schedule as messaging_beat_schedule
from app.notifications.account_emails import beat_schedule as account_email_beat_schedule
from app.notifications.quota_sync import beat_schedule as ai_quota_beat_schedule
from app.notifications.support_sync import beat_schedule as support_reply_beat_schedule
from app.notifications.tasks import beat_schedule as notifications_beat_schedule
from app.ops.tasks import beat_schedule as ops_beat_schedule
from app.platform.tasks import beat_schedule as platform_beat_schedule
from app.privacy.breach_tasks import beat_schedule as breach_beat_schedule
from app.privacy.tasks import beat_schedule as privacy_beat_schedule
from app.public.tasks import beat_schedule as public_beat_schedule
from app.staff.tasks import beat_schedule as staff_beat_schedule
from app.tally.tasks import beat_schedule as tally_beat_schedule
from app.wellbeing.tasks import beat_schedule as wellbeing_beat_schedule

# Importing identity.service registers the system-role cloning hook in
# tenancy.POST_PROVISION_HOOKS so provisioning behaves the same in workers as in the API.
import app.identity.service  # isort: skip

# Offboarding (FR-PLT-005, ADR-0029): every module that owns school data registers its purge with
# app.tenancy at import; the purge refuses to run unless all of them are registered.
import app.academics.service  # isort: skip

# ADR-0074 (FR-EXM-030): hall tickets build their one-PDF module document (exports registry).
import app.exports.hall_tickets  # isort: skip
import app.admin.service  # isort: skip
import app.admissions.service  # isort: skip
import app.hpc.service  # isort: skip
import app.apaar.service  # isort: skip
import app.breakglass.service  # isort: skip
import app.brief.service  # isort: skip
import app.changes.service  # isort: skip
import app.compliance.service  # isort: skip

# FR-COMP-071: the inspection pack builds its one-PDF module document (exports registry).
import app.compliance.packs  # isort: skip
import app.circulars.service  # isort: skip
import app.documents.service  # isort: skip
import app.disclosure.service  # isort: skip
import app.dq.service  # isort: skip
import app.exports.service  # isort: skip
import app.extraction.service  # isort: skip
import app.fees.service  # isort: skip
import app.imports.service  # isort: skip
import app.insights.service  # isort: skip
import app.knowledge.service  # isort: skip
import app.messaging.service  # isort: skip
import app.notifications.service  # isort: skip
import app.ops.service  # isort: skip
import app.privacy.breach_service  # isort: skip
import app.privacy.consents_service  # isort: skip
import app.privacy.service  # isort: skip  (R3-1A: also registers the access-report builder)
import app.public.service  # isort: skip
import app.students.service  # isort: skip
import app.tally.service  # noqa: F401  isort: skip

QUEUES: tuple[str, ...] = ("ingest", "embed", "ocr", "dq", "exports", "pdf", "maintenance")

# Valkey redelivers a reserved message not acknowledged within this time. ETA/countdown messages
# are reserved at once and, with ``acks_late``, acknowledged after they ran, so the timeout must
# exceed the longest retry countdown (1 h) plus a run (15 min); the outbox dedupe lease
# (``ops.service.EVENT_LEASE_SECONDS``) outlives it (audit 2026-11-09 YA-02).
BROKER_VISIBILITY_TIMEOUT_S: int = 2 * 3600


def expiring(entries: Mapping[str, Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """Beat entries whose interval runs expire after one interval (audit 2026-11-09 YA-03):
    runs published while no worker took them are discarded instead of running back to back
    once workers return. Crontab entries and an explicit ``expires`` are kept as they are."""
    out: dict[str, dict[str, Any]] = {}
    for name, entry in entries.items():
        every = entry["schedule"]
        seconds = every.total_seconds() if isinstance(every, timedelta) else every
        options = dict(entry.get("options", {}))
        if isinstance(seconds, int | float) and "expires" not in options:
            options["expires"] = float(seconds)
        out[name] = {**entry, "options": options} if options else dict(entry)
    return out


# Task modules registered as they are built (each module owns its tasks.py).
TASK_MODULES: list[str] = [
    "sos_worker.tasks",
    "app.audit.tasks",
    "app.ops.tasks",
    "app.notifications.tasks",
    # I1 (ADR-0080): link e-mails of accounts; account events into the audit chains; housekeeping.
    "app.notifications.account_emails",
    "app.identity.tasks",
    # ADR-0038 follow-up (docs/16 §19 Q16): AI answer quota alerts pulled to owner and principal;
    # D57: plan-limit crossings too (notifications.plan_limit_sweep).
    "app.notifications.quota_sync",
    # FR-WALK-006: SchoolOS's answers to support tickets, pulled into the school's bell.
    "app.notifications.support_sync",
    "app.breakglass.tasks",
    "app.platform.tasks",
    "app.documents.tasks",
    "app.imports.tasks",
    "app.dq.tasks",
    "app.changes.tasks",
    "app.extraction.tasks",
    "app.exports.tasks",
    "app.knowledge.tasks",
    "app.students.tasks",
    "app.admin.tasks",
    "app.certificates.tasks",
    "app.circulars.tasks",
    "app.insights.tasks",
    "app.tally.tasks",
    "app.public.tasks",
    # R2-1C WhatsApp messaging (ADR-0043): inbox, template provisioning, sync, retention.
    "app.messaging.tasks",
    # FP-12 (ADR-0070): dedicated hosts pull Meta events through the signed relay.
    "app.messaging.relay_sync",
    # R2-1B fees: receipt PDFs (queue pdf) and nightly late fees.
    "app.fees.tasks",
    # R2-2E UPI: narration erasure and the morning exceptions notification.
    "app.fees.upi_tasks",
    "app.fees.autopay_tasks",
    # R2-2D online payments: webhook inbox, online refunds, link cancels, reconciliation.
    "app.fees.tasks_online",
    # FM-06 tuition fee certificates: the A4 PDF of an issued certificate (queue pdf).
    "app.fees.tax_tasks",
    # R3-1B breach register: SchoolOS notice pull and duty reminders (every minute).
    "app.privacy.breach_tasks",
    # R3-1C CBSE disclosure (ADR-0051): the HTML file and A4 PDF of a snapshot (queue pdf).
    "app.disclosure.tasks",
    # R3-1A privacy requests: the daily due-date reminder.
    "app.privacy.tasks",
    # FA-05 weekly management brief (FR-BRF-010): Monday mornings, database work only.
    "app.brief.tasks",
    # FC-01 compliance certificates: the daily expiry reminders.
    "app.compliance.tasks",
    # FT-04 report cards (D89): one approved card's A4 PDF (queue pdf).
    "app.academics.tasks",
    # ADR-0062 (FR-WEL-036): the referral register's retention.
    "app.wellbeing.tasks",
    # ADR-0067 (FR-STF-018, FR-STF-035): verification reminders and retention.
    "app.staff.tasks",
    # ADR-0061 admissions desk: follow-up reminders, retention, WhatsApp confirmations.
    "app.admissions.tasks",
    # ADR-0066 holistic progress cards: one approved card's A4 PDF (queue pdf).
    "app.hpc.tasks",
]


def create_celery() -> Celery:
    settings = get_settings()
    # Claude safety lock (docs/10 §11): the worker refuses to start like the API does.
    check_provider_agreements(settings)
    check_start_up(
        settings, sign_in=False
    )  # staging/production: nothing this process needs is missing
    broker = settings.redis_url.get_secret_value()
    app = Celery("schoolos", broker=broker, backend=broker, include=TASK_MODULES)
    app.conf.update(
        task_queues=[Queue(name) for name in QUEUES],
        task_default_queue="maintenance",
        task_acks_late=True,
        task_reject_on_worker_lost=True,
        worker_prefetch_multiplier=1,
        task_time_limit=15 * 60,
        task_soft_time_limit=14 * 60,
        task_serializer="json",
        result_serializer="json",
        accept_content=["json"],
        result_expires=24 * 3600,
        # Nothing reads task results. Do not keep return values or failure messages and
        # tracebacks (which can quote database row values) in Valkey (invariant 5; audit
        # 2026-10-05 H-02).
        task_ignore_result=True,
        task_store_errors_even_if_ignored=False,
        timezone="UTC",
        enable_utc=True,
        broker_connection_retry_on_startup=True,
        broker_transport_options={"visibility_timeout": BROKER_VISIBILITY_TIMEOUT_S},
        task_routes={
            "maintenance.*": {"queue": "maintenance"},
            # R-19: an on-demand audit-chain check (outbox consumer of POST /audit/verify).
            "audit.verify_chain": {"queue": "maintenance"},
            # FR-DOC-002: AV scans run on the ingest queue (send_task honours routes only).
            "documents.scan": {"queue": "ingest"},
            # PRV-016: deleting the files of discarded versions (outbox consumer + daily sweep).
            "documents.discard_object": {"queue": "maintenance"},
            "documents.discard_unused_object": {"queue": "maintenance"},
            "documents.sweep_discarded_objects": {"queue": "maintenance"},
            # FR-IMP-001..004: spreadsheet parsing, checking and commit (outbox consumers).
            "imports.parse": {"queue": "ingest"},
            "imports.validate": {"queue": "ingest"},
            "imports.commit": {"queue": "ingest"},
            "imports.purge_raw_files": {"queue": "maintenance"},
            # FR-DQ-002: data-quality runs (outbox consumers and queued runs) on queue "dq".
            # R3-1D (FR-RDY-006): the daily portal calendar reminders are database work only.
            "dq.send_portal_reminders": {"queue": "maintenance"},
            # FA-05 (FR-BRF-010): the weekly management brief.
            "brief.build_weekly": {"queue": "maintenance"},
            "dq.*": {"queue": "dq"},
            # US-402: register-photo extraction runs on the ocr queue.
            "extraction.*": {"queue": "ocr"},
            # FR-EXP-002..004: spreadsheets on "exports"; anything with a PDF on "pdf"
            # (Chromium workers); the daily file purge on "maintenance".
            "exports.generate": {"queue": "exports"},
            "exports.render": {"queue": "pdf"},
            # docs/16 §5.8: invoice PDFs render on the same Chromium workers (ADR-0025).
            "billing.render_invoice_pdfs": {"queue": "pdf"},
            # FR-PLT-005 (ADR-0029): the deletion job on "maintenance", certificates on "pdf".
            "offboarding.process": {"queue": "maintenance"},
            "offboarding.certify": {"queue": "pdf"},
            # D49, FR-DPDP-031 (R3-2G): incident clock alerts to operators, every 5 minutes.
            "platform.incident_clock_alerts": {"queue": "maintenance"},
            # ADR-0038 follow-up (docs/16 §19 Q16): the hourly AI answer quota alert pull.
            "notifications.ai_quota_sweep": {"queue": "maintenance"},
            "notifications.support_reply_sweep": {"queue": "maintenance"},
            # D57 (docs/16 §5.10): the hourly plan-limit crossing pull.
            "notifications.plan_limit_sweep": {"queue": "maintenance"},
            # FR-CERT-010: certificate PDFs render on the Chromium workers.
            "certificates.render": {"queue": "pdf"},
            # FR-RC-018: report-card PDFs render on the Chromium workers.
            "academics.render_report_card": {"queue": "pdf"},
            # FR-HPC-026: holistic progress card PDFs render on the Chromium workers.
            "hpc.render_card": {"queue": "pdf"},
            # FR-CERT-045: the daily overdue TC request reminder is database work only.
            "certificates.tc_overdue_reminders": {"queue": "maintenance"},
            # FR-FEE-011: receipt PDFs on the Chromium workers; FR-FEE-009 late fees nightly.
            "fees.render_receipt": {"queue": "pdf"},
            "fees.render_tax_certificate": {"queue": "pdf"},  # FM-06 (FR-FEE-053)
            "fees.post_late_fees": {"queue": "maintenance"},
            "fees.purge_followups": {"queue": "maintenance"},  # FR-FEE-260
            "fees.upi_morning": {"queue": "maintenance"},
            # FR-PAY-008..012 (R2-2D): inbox, refunds, link cancels and the daily jobs.
            "fees.process_payment_events": {"queue": "maintenance"},
            "fees.send_online_refund": {"queue": "maintenance"},
            "fees.cancel_payment_links": {"queue": "maintenance"},
            "fees.reconcile_online": {"queue": "maintenance"},
            "fees.payments_daily": {"queue": "maintenance"},
            "exports.purge_expired": {"queue": "maintenance"},
            # FR-ADM-001: the school's full data export on "exports"; the hourly purge of
            # archives past their 24 hours on "maintenance".
            "admin.tenant_export": {"queue": "exports"},
            "admin.purge_tenant_exports": {"queue": "maintenance"},
            # docs/06 §4: document ingestion (extract, redact, chunk, embed, index), ACL
            # refresh and chunk removal (outbox consumers of the kb.* events). The daily
            # query-log purge (docs/05 §13) is maintenance, not ingestion.
            "knowledge.purge_queries": {"queue": "maintenance"},
            # docs/06 §4.11: re-indexing for contextual chunk headers, next to ingestion.
            "knowledge.contextualize_backfill": {"queue": "ingest"},
            # ADR-0034: the rolling summary of an Ask conversation, after the answer.
            "knowledge.summarise_conversation": {"queue": "ingest"},
            "knowledge.tidy_conversations": {"queue": "maintenance"},
            # docs/08 §7 erasure chain: the daily sweep of cached vectors no chunk uses.
            "knowledge.purge_orphan_vectors": {"queue": "maintenance"},
            # Audit W3-10: a budget settlement the spend store refused, retried from the outbox.
            "knowledge.settle_spend": {"queue": "maintenance"},
            # FA-06: knowledge gaps (collect from the query log, purge by retention).
            "knowledge.collect_gaps": {"queue": "maintenance"},
            "knowledge.purge_gaps": {"queue": "maintenance"},
            "knowledge.*": {"queue": "ingest"},
            # M4 (FR-CIR-002): circular reading through the knowledge gateway, next to the
            # ingestion that triggers it; notice PDFs/PNGs on the Chromium workers
            # (FR-NOTICE-006); the daily task reminders on "maintenance" (FR-TASK-007).
            "circulars.read_version": {"queue": "ingest"},
            # FR-NOTICE-003: parent notices are drafted in the background, next to the reading.
            "circulars.draft_notice": {"queue": "ingest"},
            "circulars.render_notice": {"queue": "pdf"},
            # R3-1C (FR-DISC-011): the disclosure's HTML file and A4 PDF on the Chromium workers.
            "disclosure.render_files": {"queue": "pdf"},
            "circulars.send_task_reminders": {"queue": "maintenance"},
            # M5 (FR-EW-005..006, FR-EW-017): the early-warning rules after attendance and
            # marks writes (outbox consumer) and daily, overdue reminders and the retention
            # purge; database work only (no files, no AI).
            "insights.evaluate_students": {"queue": "maintenance"},
            "insights.evaluate_all": {"queue": "maintenance"},
            "insights.send_flag_reminders": {"queue": "maintenance"},
            "insights.purge_expired": {"queue": "maintenance"},
            # M6 (FR-TALLY-009): silent Tally agents and sync-record retention.
            "tally.check_silent_agents": {"queue": "maintenance"},
            # R2-1C (FR-MSG-010, FR-MSG-020): webhook inbox, template provisioning, sends and
            # sync are short provider and database calls.
            "messaging.*": {"queue": "maintenance"},
        },
        beat_schedule={
            # FR-AUD-004: 02:00 IST signed archive, then chain verification (SEC-007).
            "audit-archive-daily": {
                "task": "audit.archive_daily",
                "schedule": crontab(minute=30, hour=20),
            },
            "audit-verify-daily": {
                "task": "audit.verify_all_chains",
                "schedule": crontab(minute=45, hour=20),
            },
            # FR-OPS-004: outbox relay and idempotency-key purge (both modes).
            **ops_beat_schedule(),
            # FR-NOT-001: purge read notifications after 90 days (both modes).
            **notifications_beat_schedule(),
            # FR-ACC-017, FR-ACC-018 (ADR-0080): account events every 15 s, link e-mails every 10 s,
            # expired sign-in state nightly (both modes).
            **identity_beat_schedule(),
            **account_email_beat_schedule(),
            # ADR-0038 follow-up: AI answer quota alerts to owner and principal (hourly, shared).
            **ai_quota_beat_schedule(),
            # FR-WALK-006: answers to support tickets (every 5 minutes, shared).
            **support_reply_beat_schedule(),
            # FR-OPS-004: break-glass pull, expiry and outcome reporting (every minute).
            **breakglass_beat_schedule(),
            # FR-DPDP-032, FR-DPDP-035: breach notice pull and 24 h / 60 h reminders (every minute);
            # D58: nightly retention of breaches closed 3 years ago (03:15 IST).
            **breach_beat_schedule(),
            # FR-DOC-007: purge expired upload intents and staging objects.
            **documents_beat_schedule(),
            # FR-IMP-007: raw import files deleted 90 days after commit.
            **imports_beat_schedule(),
            # FR-CR-004: pending change requests expire after 30 days (daily).
            **changes_beat_schedule(),
            # docs/05 §13: export files deleted 7 days after they were ready (daily).
            **exports_beat_schedule(),
            # FR-ADM-001: full export archives deleted 24 hours after they were ready (hourly).
            **admin_beat_schedule(),
            # FR-TASK-007: task due-soon and overdue reminders (daily, 07:10 IST).
            **circulars_beat_schedule(),
            # FR-RDY-006 (R3-1D): portal calendar reminders to staff (daily, 07:30 IST).
            **dq_beat_schedule(),
            # docs/05 §13: Ask-the-school questions and answers deleted after 180 days (daily).
            **knowledge_beat_schedule(),
            # FR-EW-005, FR-EW-006, FR-EW-017: early-warning rules (17:40 IST), overdue flag
            # reminders (07:20 IST) and the retention purge of notes and closed flags.
            **insights_beat_schedule(),
            # FR-TALLY-009: silent Tally agents notified; old sync records deleted (30 min).
            **tally_beat_schedule(),
            # FR-DPDP-006 (R3-1A): privacy requests due tomorrow or overdue, 07:00 IST.
            **privacy_beat_schedule(),
            # FA-05 (FR-BRF-010): the weekly management brief, Mondays 07:45 IST.
            **brief_beat_schedule(),
            # FR-COMP-011 (FC-01): certificate expiry reminders to staff (daily, 07:10 IST).
            **compliance_beat_schedule(),
            **wellbeing_beat_schedule(),
            **staff_beat_schedule(),
            # FR-ENQ-018, FR-ENQ-036 (ADR-0061): follow-up reminders (08:00 IST) and retention.
            **admissions_beat_schedule(),
            # FR-CERT-045 (FO-09): overdue TC request count to principal and office, 07:15 IST.
            **certificates_beat_schedule(),
            # FR-PUB-006: expired parent link handles deleted 30 days after expiry (daily).
            **public_beat_schedule(),
            # FR-MSG-006, FR-MSG-020, FR-MSG-021, FR-MSG-023: webhook inbox sweep (1 min),
            # account and template sync (hourly), retention (daily). Off while messaging is off.
            **messaging_beat_schedule(),
            # FR-MSG-099 (ADR-0070): the relay pull, every 30 s on a dedicated relay host only.
            **messaging_relay_beat_schedule(settings),
            # FR-FEE-009 (R2-1B): late fees posted once each, nightly at 00:30 IST.
            **fees_beat_schedule(),
            # FR-FEE-017/026 (R2-2E): UPI exceptions notified and old narrations erased, 07:00 IST.
            **fees_upi_beat_schedule(),
            **fees_autopay_beat_schedule(),
            # FR-PAY-008..012 (R2-2D): inbox sweep (1 min), link expiry and refund polling
            # (hourly), online reconciliation (06:00 IST), token refresh and inbox retention.
            **payments_beat_schedule(),
            # FR-PLT-*: control-plane jobs on shared; heartbeat client on dedicated (ADR-0017).
            **platform_beat_schedule(settings),
        },
    )
    app.conf.beat_schedule = expiring(app.conf.beat_schedule)
    return app


celery_app = create_celery()

# --- Logging and tracing (SEC-008, NFR-OBS-001) ------------------------------------------------

WORKER_SERVICE = "worker"
_task_log_tokens: dict[str, Mapping[str, Token[Any]]] = {}


@signals.setup_logging.connect
def _configure_logging(**_: object) -> None:
    """Use the SchoolOS JSON pipeline. Connecting this signal stops Celery hijacking logging."""
    setup_logging(get_settings(), service=WORKER_SERVICE)


@signals.worker_process_init.connect
def _init_tracing_in_child(**_: object) -> None:
    """Prefork children: create the tracer provider after fork (exporter threads, sockets)."""
    setup_telemetry(None, get_settings(), service=WORKER_SERVICE)


@signals.worker_init.connect
def _init_tracing_in_main(sender: object = None, **_: object) -> None:
    """Solo/threads pools run tasks in the main process, which gets no worker_process_init."""
    if "prefork" not in str(getattr(sender, "pool_cls", "prefork")).lower():
        setup_telemetry(None, get_settings(), service=WORKER_SERVICE)


@signals.task_prerun.connect
def _bind_task_context(
    task_id: str | None = None,
    task: Task[Any, Any] | None = None,
    kwargs: Mapping[str, object] | None = None,
    **_: object,
) -> None:
    """Bind task_name, queue, attempt and (from kwargs, if UUIDs) job_id/tenant_id to logs."""
    if task_id is None or task is None:
        return
    delivery = getattr(task.request, "delivery_info", None)
    queue = delivery.get("routing_key") if isinstance(delivery, dict) else None
    _task_log_tokens[task_id] = bind_task_context(
        task_name=task.name,
        kwargs=kwargs,
        queue=queue if isinstance(queue, str) else None,
        attempt=int(getattr(task.request, "retries", 0) or 0),
    )


@signals.task_postrun.connect
def _clear_task_context(task_id: str | None = None, **_: object) -> None:
    tokens = _task_log_tokens.pop(task_id, None) if task_id else None
    if tokens is None:
        return
    try:
        reset_context(tokens)
    except ValueError:  # token created in another context (should not happen); fail safe
        clear_context()
