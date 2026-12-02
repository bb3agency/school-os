"""FastAPI application factory."""

from __future__ import annotations

from fastapi import FastAPI

from app.academics.api import router as academics_router
from app.academics.attendance_letters_api import router as attendance_letters_router
from app.academics.eligibility_api import router as attendance_eligibility_router
from app.academics.exam_api import router as exam_schedule_router
from app.academics.report_card_api import router as report_cards_router
from app.academics.report_card_share_api import router as report_card_share_router
from app.admin.api import router as admin_router
from app.admissions.api import router as admissions_router
from app.apaar.api import router as apaar_router
from app.audit.api import router as audit_router
from app.breakglass.api import router as breakglass_router
from app.brief.api import router as brief_router
from app.certificates.api import public_router as certificates_public_router
from app.certificates.api import router as certificates_router
from app.changes.api import router as changes_router
from app.circulars.api import router as circulars_router
from app.compliance.api import router as compliance_router
from app.compliance.committees_api import router as compliance_committees_router
from app.compliance.packs_api import router as compliance_packs_router
from app.compliance.safety_api import router as compliance_safety_router
from app.compliance.wellbeing_api import router as compliance_wellbeing_router
from app.core import ratelimit, warmup
from app.core.config import DeploymentMode, Settings, get_settings
from app.core.errors import install_error_handlers
from app.core.health import router as health_router
from app.core.logging import setup_logging
from app.core.middleware import install_middleware
from app.core.startup import check_start_up
from app.core.telemetry import setup_telemetry
from app.disclosure.api import public_router as disclosure_public_router
from app.disclosure.api import router as disclosure_router
from app.documents.api import router as documents_router
from app.dq.apaar_board_api import router as dq_apaar_board_router
from app.dq.api import router as dq_router
from app.dq.api import tasks_router as dq_tasks_router
from app.dq.board_marks_api import router as board_marks_router
from app.dq.fix_letter_api import router as dq_fix_letter_router
from app.dq.followup_api import router as dq_followup_router
from app.dq.udise_api import router as udise_router
from app.exports.api import router as exports_router
from app.exports.board_marks_api import router as board_marks_sheets_router
from app.exports.hall_tickets_api import router as hall_tickets_router
from app.exports.pack_api import router as export_packs_router
from app.extraction.api import router as extraction_router
from app.fees import webhook as payments_webhook
from app.fees.api import router as fees_router
from app.fees.api_addons import router as fees_addons_router
from app.fees.api_arrears import router as fees_arrears_router
from app.fees.api_autopay import router as fees_autopay_router
from app.fees.api_bank_matching import router as fees_bank_matching_router
from app.fees.api_exam_dues import router as fees_exam_dues_router
from app.fees.api_family import router as fees_family_router
from app.fees.api_financing import router as fees_financing_router
from app.fees.api_followups import router as fees_followups_router
from app.fees.api_online import router as payments_router
from app.fees.api_online import webhook_router as payments_webhook_router
from app.fees.api_reports import router as fees_reports_router
from app.fees.api_siblings import router as fees_siblings_router
from app.fees.api_sponsors import router as fees_sponsors_router
from app.fees.api_tax import router as fees_tax_router
from app.fees.api_upi import router as fees_upi_router
from app.golive.api import router as golive_router
from app.hpc.api import router as hpc_router
from app.identity import auth_events as identity_auth_events
from app.identity.api import router as identity_router
from app.identity.auth_api import router as sign_in_router
from app.imports.api import router as imports_router
from app.insights.api import router as insights_router
from app.knowledge import service as knowledge
from app.knowledge.api import router as knowledge_router
from app.knowledge.gaps_api import router as knowledge_gaps_router
from app.knowledge.remark_drafts_api import router as remark_drafts_router
from app.messaging import webhook as messaging_webhook
from app.messaging.api import router as messaging_router
from app.messaging.api import webhook_router as messaging_webhook_router
from app.notifications.api import invitations_router
from app.notifications.api import router as notifications_router
from app.platform import payment_webhook as platform_payment_webhook
from app.platform import whatsapp_relay as platform_whatsapp_relay
from app.platform import whatsapp_relay_api as platform_whatsapp_relay_api
from app.platform.api import fleet_router
from app.platform.api import router as platform_router
from app.platform.tenant_api import router as platform_tenant_router
from app.privacy.api import router as privacy_router
from app.privacy.breach_api import router as breach_router
from app.privacy.consents_api import router as consents_router
from app.privacy.holds_api import router as holds_router
from app.privacy.readiness_api import router as readiness_router
from app.ptm.api import router as ptm_router
from app.public.api import router as public_router
from app.public.config import rules as public_rules
from app.staff.api import router as staff_router
from app.students.api import router as students_router
from app.students.board_candidate_api import router as board_candidate_router
from app.students.second_exam_api import router as second_exam_router
from app.students.senior_api import router as senior_router
from app.tally.api import agent_router as tally_agent_router
from app.tally.api import router as tally_router
from app.tally.api_vouchers import router as tally_vouchers_router
from app.tenancy.api import router as tenancy_router
from app.wellbeing.api import router as wellbeing_router

API_PREFIX = "/api/v1"


def create_app(settings: Settings | None = None) -> FastAPI:  # noqa: PLR0915 - one line per router
    settings = settings or get_settings()
    setup_logging(settings)
    # Claude safety lock: staging/prod refuse to start while a models.yaml role uses Anthropic
    # without SOS_ANTHROPIC_ZDR_CONFIRMED (docs/10 §11).
    knowledge.check_provider_agreements(settings)
    # Staging/production: every key, bucket and sign-in pool this process needs (NFR-PRD-006).
    check_start_up(settings)
    docs_enabled = not settings.is_production_like
    app = FastAPI(
        title="SchoolOS API",
        version=settings.version,
        openapi_url=f"{API_PREFIX}/openapi.json" if docs_enabled else None,
        docs_url=f"{API_PREFIX}/docs" if docs_enabled else None,
        redoc_url=None,
        # Every route may answer 429 (docs/09 §2.7; only the health checks are exempt).
        responses=ratelimit.OPENAPI_429,
        # F14 (NFR-PERF-033): build the route table before the first request (no I/O).
        lifespan=warmup.lifespan,
    )
    install_error_handlers(app)
    # R2-1C (ADR-0043): Meta's webhook deliveries may be up to 3 MB (app/public/config.yaml); the
    # signature guard enforces the provider's limit itself.
    meta_limit = public_rules().webhook_providers["meta"].max_body_bytes
    relay_limit = public_rules().webhook_providers["meta_relay"].max_body_bytes
    install_middleware(
        app,
        settings,
        path_body_limits={
            "/api/v1/webhooks/meta": meta_limit,
            # FP-12 (ADR-0070): the relay takes the same Meta deliveries for dedicated schools.
            "/api/v1/webhooks/meta-relay/": relay_limit,
        },
    )
    app.include_router(health_router)
    # Tenant (school-side) routes stay mounted in both shared and dedicated deployments.
    app.include_router(identity_router)
    # I1 (ADR-0080): SchoolOS's own sign-in and "Your account".
    app.include_router(sign_in_router)
    # F12 (ADR-0077): Cognito sign-in events (require_webhook_signature("cognito"), pinned in
    # app/public/public_routes.yaml); 404 until SOS_COGNITO_AUTH_EVENTS_SECRET is set.
    app.include_router(identity_auth_events.router)
    identity_auth_events.install()
    app.include_router(tenancy_router)
    app.include_router(students_router)
    app.include_router(board_candidate_router)  # FO-10 board candidate choices
    app.include_router(senior_router)  # ADR-0071 CBSE Classes XI and XII
    app.include_router(second_exam_router)  # FT-10 CBSE Class X second exam list
    app.include_router(audit_router)
    app.include_router(documents_router)
    app.include_router(imports_router)
    app.include_router(udise_router)  # FO-02 UDISE+ correction requests (before dq paths)
    app.include_router(dq_router)
    app.include_router(board_marks_router)  # FT-10 board marks pre-check
    app.include_router(dq_followup_router)
    app.include_router(dq_fix_letter_router)  # FA-08 fix-owner letters
    app.include_router(dq_apaar_board_router)  # FR-APC-008..020 APAAR on board forms
    # R3-1D (FR-RDY-010): link a circular task to a portal calendar event.
    app.include_router(dq_tasks_router)
    app.include_router(platform_tenant_router)
    app.include_router(notifications_router)
    app.include_router(invitations_router)
    app.include_router(breakglass_router)
    app.include_router(changes_router)
    app.include_router(extraction_router)
    app.include_router(board_marks_sheets_router)  # FT-10 check sheets (before /exports/{id})
    app.include_router(exports_router)
    app.include_router(export_packs_router)  # FO-06 enrolment statistics, FO-11 scheme packs
    app.include_router(admin_router)
    app.include_router(certificates_router)
    app.include_router(apaar_router)
    # R3-1B consents and breaches (ADR-0049, ADR-0050)
    app.include_router(consents_router)
    app.include_router(breach_router)
    app.include_router(knowledge_router)
    app.include_router(knowledge_gaps_router)  # FA-06 knowledge gaps
    app.include_router(remark_drafts_router)  # ADR-0065 report-card remark drafts
    app.include_router(circulars_router)
    app.include_router(academics_router)
    app.include_router(report_cards_router)
    app.include_router(report_card_share_router)  # FR-PUB-017..030 report card parent links
    app.include_router(attendance_eligibility_router)  # FT-07 board attendance eligibility
    app.include_router(attendance_letters_router)  # FT-07 attendance-shortage parent letters
    # Wave F10 exam schedule, seating plans, hall tickets and invigilation (ADR-0074).
    app.include_router(exam_schedule_router)
    app.include_router(hall_tickets_router)  # FR-EXM-030: the hall-ticket PDF
    # Wave F7 parent-teacher meetings and the section PTM pack (FR-PTM-001..030).
    app.include_router(ptm_router)
    app.include_router(insights_router)
    # R3-1A privacy requests, notices and record classes (ADR-0048).
    app.include_router(privacy_router)
    # FC-03 / FP-13 DPDP readiness checklist, notice at admission, notice on WhatsApp.
    app.include_router(readiness_router)
    # FC-12 legal holds (ADR-0059).
    app.include_router(holds_router)
    # FA-05 weekly management brief (FR-BRF-001..015).
    app.include_router(brief_router)
    # FA-11 school side: the go-live checklist (FR-ONB-001..020).
    app.include_router(golive_router)
    # FC-01 school compliance certificate register.
    app.include_router(compliance_router)
    # FC-09 safety drills and checks, FC-10 policy library with staff acknowledgement.
    app.include_router(compliance_safety_router)
    # FC-07 / FO-12 inspection readiness packs.
    app.include_router(compliance_packs_router)
    # FC-05 committees register (ADR-0068, FR-CMT-001..030).
    app.include_router(compliance_committees_router)
    # Student wellbeing guidelines (Sukdeb Saha, FR-WEL-001..030) and the referral register
    # behind its per-school switch (ADR-0062, FR-WEL-031..040).
    app.include_router(compliance_wellbeing_router)
    app.include_router(wellbeing_router)
    # ADR-0061 admissions desk: 404 module_hidden while the school's switch is off.
    app.include_router(admissions_router)
    # ADR-0066 holistic progress cards: 404 module_hidden while the school's switch is off.
    app.include_router(hpc_router)
    # ADR-0067 staff register and staff safety register: 404 module_hidden while the school's
    # switch is off.
    app.include_router(staff_router)
    # R2-1B fees (ADR-0042): every route answers 404 module_hidden while fees are off.
    app.include_router(fees_router)
    # R2-2E UPI and bank statements (ADR-0042 decision 9).
    app.include_router(fees_upi_router)
    app.include_router(fees_tax_router)  # FM-06 tuition fee certificates
    app.include_router(fees_arrears_router)
    app.include_router(fees_reports_router)  # FM-04 accountant and management reports
    app.include_router(fees_addons_router)  # FM-02 add-on fees
    app.include_router(fees_family_router)  # FM-07 family counter, FM-10 fee structure notice
    app.include_router(fees_bank_matching_router)  # FM-08 cheque status and deposit list
    app.include_router(fees_exam_dues_router)  # FR-FEE-143..151 dues before exams (D89)
    app.include_router(fees_autopay_router)  # ADR-0064 UPI Autopay
    app.include_router(fees_financing_router)  # ADR-0063 fee financing settlements
    app.include_router(fees_sponsors_router)  # FM-11 sponsor and scheme payers
    app.include_router(fees_siblings_router)  # FR-FEE-226..245 sibling concessions
    app.include_router(fees_followups_router)  # FR-FEE-246..265 fee follow-up log (ADR-0073)
    # R2-2D online payments (ADR-0042): the school's Razorpay account, payment links, the
    # Razorpay webhook (require_webhook_signature("razorpay")) and online reconciliation.
    app.include_router(payments_router)
    app.include_router(payments_webhook_router)
    payments_webhook.install()
    # M6 Tally connector (ADR-0032 Proposed): behind the per-school flag
    # tally.connector.enabled (default off, 404). The agent routes are device-signed.
    app.include_router(tally_router)
    app.include_router(tally_agent_router)
    # FM-03: the Tally voucher file (fees gate; SchoolOS never writes to Tally) and the
    # ledger-vs-Tally check (also needs the connector flag).
    app.include_router(tally_vouchers_router)
    # R2 public surface (ADR-0047): parent link pages through the BFF's service token only;
    # every route is pinned in app/public/public_routes.yaml.
    app.include_router(public_router)
    # R2-1C WhatsApp messaging (ADR-0043): staff routes answer 404 module_unavailable unless
    # SOS_MESSAGING_ENABLED on the shared tier; the Meta webhook is pinned in public_routes.yaml.
    app.include_router(messaging_router)
    app.include_router(messaging_webhook_router)
    messaging_webhook.install()
    # R2-1A: certificate verification by code (ADR-0045), pinned in public_routes.yaml.
    app.include_router(certificates_public_router)
    # R3-1C CBSE Appendix IX disclosure (ADR-0051): staff routes answer 404 module_hidden
    # outside CBSE schools; the public page routes are pinned in public_routes.yaml.
    app.include_router(disclosure_router)
    app.include_router(disclosure_public_router)
    # Control plane + fleet heartbeat: shared deployment only (ADR-0017); 404 on dedicated hosts.
    if settings.deployment_mode is DeploymentMode.SHARED:
        app.include_router(platform_router)
        app.include_router(fleet_router)
        # FA-13: Razorpay webhook of SchoolOS's own account (SchoolOS invoices), pinned in
        # public_routes.yaml; 404 until SOS_PLATFORM_PAYMENTS_ENABLED.
        app.include_router(platform_payment_webhook.router)
        platform_payment_webhook.install()
        # FP-12 (ADR-0070): the WhatsApp relay for dedicated schools (operator routes, the
        # host's signed pull, Meta's callback override), 404 until
        # SOS_WHATSAPP_RELAY_SERVER_ENABLED; the webhook routes are pinned in public_routes.yaml.
        app.include_router(platform_whatsapp_relay_api.operator_router)
        app.include_router(platform_whatsapp_relay_api.fleet_router)
        app.include_router(platform_whatsapp_relay_api.webhook_router)
        platform_whatsapp_relay.install()
    setup_telemetry(app, settings)
    return app


app = create_app()
