"""Celery tasks for the control plane (shared deployment) and the dedicated-host heartbeat client.

Beat entries come from :func:`beat_schedule`, which registers control-plane jobs only when
``SOS_DEPLOYMENT_MODE=shared`` and the heartbeat client only when ``dedicated`` (ADR-0017);
the school-chain audit delivery runs in both modes (ADR-0020).
Times are UTC (celery ``timezone=UTC``); IST = UTC + 5:30. Tasks carry IDs/dates only.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from celery import shared_task
from celery.schedules import crontab

from app.core.config import DeploymentMode, Settings, get_settings
from app.platform import (
    announcements,
    billing,
    billing_emails,
    fleet,
    heartbeat_client,
    incident_alerts,
    invoice_files,
    offboarding,
    support,
    tenant_audit,
    usage,
    whatsapp_relay,
)
from app.platform.common import today_ist


@shared_task(name="billing.generate_invoices", acks_late=True)
def generate_invoices(month: str | None = None) -> dict[str, Any]:
    """Daily at 02:00 IST; only the first run of a month does work (idempotent per month)."""
    target = month or today_ist().strftime("%Y-%m")
    job = billing.generate_invoices(target)
    return {"job_id": str(job.id), "status": job.status}


@shared_task(name="billing.daily", acks_late=True)
def billing_daily() -> dict[str, int]:
    """06:00 IST: roll ended periods, then mark past-due subscriptions (never suspends)."""
    return {"rolled": billing.roll_periods(), "past_due": billing.mark_past_due()}


@shared_task(name="billing.send_emails", acks_late=True)
def send_billing_emails() -> dict[str, dict[str, int]]:
    """09:00 IST (shared only): payment reminder e-mails of issued invoices, trial-end reminders
    and usage-threshold e-mails to the school's billing contact, each once (FR-PLT-019,
    FR-PLT-021, FR-SHW-043; D94). Nothing
    while no e-mail provider is configured. Counts by outcome only."""
    return billing_emails.send_due()


@shared_task(name="billing.render_invoice_pdfs", queue="pdf", acks_late=True, ignore_result=True)
def render_invoice_pdfs() -> dict[str, int]:
    """Every minute on the ``pdf`` queue (Chromium workers, ADR-0025): render and store the PDFs
    of issued invoices that have none yet (idempotent per invoice; docs/16 §5.8)."""
    result = invoice_files.render_pending()
    return {"rendered": result.rendered, "existing": result.existing, "failed": result.failed}


@shared_task(name="usage.collect_daily", acks_late=True)
def collect_usage(day: str | None = None) -> dict[str, int]:
    return {"tenants": usage.collect_daily(dt.date.fromisoformat(day) if day else None)}


@shared_task(name="fleet.check_staleness", acks_late=True)
def check_staleness() -> dict[str, int]:
    return {"unreachable": fleet.check_staleness()}


@shared_task(name="fleet.whatsapp_relay_purge", acks_late=True)
def whatsapp_relay_purge() -> dict[str, int]:
    """FR-MSG-100 (ADR-0070): sealed relay deliveries past their TTL are deleted unread; routes
    whose host stopped pulling are logged for the stale-pull alarm (FR-DED-028)."""
    return {"deleted": whatsapp_relay.purge_expired(), "stale": whatsapp_relay.report_stale()}


@shared_task(name="announcements.publish", acks_late=True, ignore_result=True)
def publish_announcements() -> dict[str, int]:
    return {"active": announcements.publish()}


@shared_task(name="support.auto_close", acks_late=True)
def auto_close_tickets() -> dict[str, int]:
    """Daily at 02:40 IST: resolved tickets nobody wrote on for a week close (FR-PLT-144)."""
    return {"closed": support.auto_close_resolved()}


@shared_task(name="support.purge_closed", acks_late=True)
def purge_tickets() -> dict[str, int]:
    return {"purged": support.purge_closed()}


@shared_task(name="fleet.send_heartbeat", acks_late=True, ignore_result=True)
def send_heartbeat() -> dict[str, Any]:
    """Dedicated hosts: outbound heartbeat to the control plane every 5 minutes."""
    return heartbeat_client.send()


@shared_task(name="platform.deliver_tenant_audit", acks_late=True, ignore_result=True)
def deliver_tenant_audit() -> dict[str, int]:
    """Both modes, every minute (queue ``maintenance``): copy queued platform actions into the
    schools' own audit chains exactly once, in order per school (ADR-0020, FR-AUD-001)."""
    result = tenant_audit.deliver_pending()
    return {
        "delivered": result.delivered,
        "already_present": result.already_present,
        "failed": result.failed,
        "backlog": tenant_audit.check_backlog(),
    }


@shared_task(name="platform.purge_tenant_audit", acks_late=True)
def purge_tenant_audit() -> dict[str, int]:
    """Both modes, nightly at 02:50 IST (queue ``maintenance``): delete school-chain copies
    delivered more than ``tenant_audit.delivered_retention_days`` ago (lead decision D51 for the
    control plane). Undelivered copies are kept, and so are delivered copies not confirmed in
    the school's own chain (D68). Counts only."""
    result = tenant_audit.purge_delivered()
    return {"purged": result.purged, "kept_unconfirmed": result.kept_unconfirmed}


@shared_task(name="offboarding.process", acks_late=True, ignore_result=True)
def process_offboarding() -> dict[str, int]:
    """Every 10 minutes on ``maintenance`` (shared only): advance scheduled deletions (inventory,
    purge, verify, crypto-shred), check the 30-day deadlines, delete audit chains whose retention
    ended (FR-PLT-005, ADR-0029). Resumable: each run continues from the recorded state."""
    result = offboarding.process_due()
    deadlines = offboarding.check_deadlines()
    return {
        "advanced": result.advanced,
        "failed": result.failed,
        "skipped": result.skipped,
        "due_soon": deadlines["due_soon"],
        "overdue": deadlines["overdue"],
        "audit_chains_deleted": offboarding.purge_expired_audit(),
    }


@shared_task(name="offboarding.certify", queue="pdf", acks_late=True, ignore_result=True)
def certify_offboarding() -> dict[str, int]:
    """Every 5 minutes on the ``pdf`` queue (Chromium workers): issue certificates of deletion
    for schools whose keys are destroyed, and set them ``deleted`` (FR-PLT-005)."""
    result = offboarding.certify_pending()
    return {"issued": result.advanced, "failed": result.failed, "skipped": result.skipped}


@shared_task(name="platform.incident_clock_alerts", acks_late=True, ignore_result=True)
def incident_clock_alerts() -> dict[str, int]:
    """Every 5 minutes on ``maintenance`` (shared only): alert operators once per incident, clock
    and stage when a CERT-In or school-notice clock is due soon or overdue (D49, FR-DPDP-031,
    SEC-052; :mod:`app.platform.incident_alerts`). Ids and counts only."""
    sent = incident_alerts.check_clocks()
    return {
        "due_soon": sum(1 for a in sent if a.stage == "due_soon"),
        "overdue": sum(1 for a in sent if a.stage == "overdue"),
    }


# Both deployment modes: the dedicated host's own provisioning queues school-chain copies too.
_BOTH_MODES: dict[str, dict[str, Any]] = {
    "platform-deliver-tenant-audit": {
        "task": "platform.deliver_tenant_audit",
        "schedule": 60.0,
        "options": {"queue": "maintenance"},
    },
    # D51 for the control plane: the outbox fills in both modes, so it is purged in both.
    "platform-purge-tenant-audit": {
        "task": "platform.purge_tenant_audit",
        "schedule": crontab(minute=20, hour=21),  # 02:50 IST
        "options": {"queue": "maintenance"},
    },
}


def beat_schedule(settings: Settings | None = None) -> dict[str, dict[str, Any]]:
    settings = settings or get_settings()
    if settings.deployment_mode is DeploymentMode.DEDICATED:
        return {
            "fleet-send-heartbeat": {"task": "fleet.send_heartbeat", "schedule": 300.0},
            **_BOTH_MODES,
        }
    return {
        **_BOTH_MODES,
        "billing-generate-invoices": {
            "task": "billing.generate_invoices",
            "schedule": crontab(minute=30, hour=20),  # 02:00 IST
        },
        "billing-daily": {"task": "billing.daily", "schedule": crontab(minute=30, hour=0)},
        # FR-PLT-019, FR-PLT-021 (D94): after billing.daily and the usage collector.
        "billing-send-emails": {
            "task": "billing.send_emails",
            "schedule": crontab(minute=30, hour=3),  # 09:00 IST
        },
        "billing-render-invoice-pdfs": {
            "task": "billing.render_invoice_pdfs",
            "schedule": 60.0,
            "options": {"queue": "pdf"},
        },
        "usage-collect-daily": {
            "task": "usage.collect_daily",
            "schedule": crontab(minute=0, hour=20),  # 01:30 IST
        },
        "fleet-check-staleness": {"task": "fleet.check_staleness", "schedule": 300.0},
        # FP-12 (ADR-0070): relay envelopes past their TTL (runs even with the server off, so
        # switching it off never leaves sealed rows behind).
        "fleet-whatsapp-relay-purge": {
            "task": "fleet.whatsapp_relay_purge",
            "schedule": float(whatsapp_relay.relay_cfg()["purge_interval_seconds"]),
        },
        "announcements-publish": {"task": "announcements.publish", "schedule": 60.0},
        "offboarding-process": {
            "task": "offboarding.process",
            "schedule": 600.0,
            "options": {"queue": "maintenance"},
        },
        "offboarding-certify": {
            "task": "offboarding.certify",
            "schedule": 300.0,
            "options": {"queue": "pdf"},
        },
        "platform-incident-clock-alerts": {
            "task": "platform.incident_clock_alerts",
            "schedule": 300.0,
            "options": {"queue": "maintenance"},
        },
        "support-auto-close": {
            "task": "support.auto_close",
            "schedule": crontab(minute=10, hour=21),  # 02:40 IST
        },
        "support-purge-closed": {
            "task": "support.purge_closed",
            "schedule": crontab(minute=15, hour=21),  # 02:45 IST
        },
    }
