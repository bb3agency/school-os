"""Public API of the control plane for OTHER modules (CLAUDE.md §4: modules meet at service.py).

School-side (tenant API) routes that the authz owner wires with ``require(...)``
(docs/16 §8.3):

- GET  /api/v1/tenant/billing (tenant.billing.read): ``current_subscription(tenant_session)``
  and, for that subscription, ``school_ai_bundle(tenant_id, subscription_id)``
- GET  /api/v1/tenant/billing/invoices (tenant.billing.read): its ``["invoices"]``
- the next invoice of that subscription: ``school_next_invoice(tenant_id, subscription_id)``;
  on a dedicated host (no local subscription) the summary of the last verified heartbeat
  answer: ``dedicated_billing_summary()`` (ADR-0058)
- GET  /api/v1/announcements (any authenticated member): ``active_announcements(tenant, tier)``
- POST /api/v1/support/tickets (support.ticket.create): ``open_ticket_from_tenant(...)``
- GET  /api/v1/support/tickets (support.ticket.create): ``list_tenant_tickets(tenant_id, viewer)``
- GET  /api/v1/support/tickets/{id} (support.ticket.create): ``get_tenant_ticket(...)``
- POST /api/v1/support/tickets/{id}/messages (support.ticket.create): ``reply_from_tenant``
  (a member reads and answers only the tickets they opened; ``support.manage`` holders every
  ticket of the school: ``viewer=None`` / ``manager=True``; audit 2026-10-06 R-17)

Break-glass (school side, ``app.breakglass``; US-103, FR-OPS-004):
``breakglass_requests_for_school``,
``breakglass_request_for_school`` and ``record_breakglass_outcome`` (see ``platform.breakglass``).

Breach notices (school side, ``app.privacy.breach_sync``; ADR-0050, FR-DPDP-032):
``incident_notices_for_school``, ``record_incident_notice_pulled`` and
``record_incident_reopen_pulled`` (D49; see
``platform.incidents``; codes and counts only).

Feature flags for tenant code: ``is_flag_enabled(key, tenant_id, session=tenant_session)``.
One school's override for other modules and dev tooling: ``set_school_flag_override`` and
``clear_school_flag_override`` (system actor, platform audit chain; any school the database
knows, shared-tier schools without a deployments row included).

AI answer quota alerts (ADR-0038 follow-up, docs/16 §19 Q16): ``ai_quota_alerts_for_school``
(the highest 80 % / 100 % crossing of the previous and the current month's included answers;
counts only), and plan-limit crossings (docs/16 §5.10, D57): ``plan_limit_alerts_for_school``
(the highest crossing per metric in the previous and the current billing period; metric codes
and counts only). Both are pulled by the school side (``app.notifications.quota_sync``) into
in-app notifications.

WhatsApp relay (dedicated host side, ``app.messaging.relay_sync``; ADR-0070, FR-MSG-099):
``pull_whatsapp_relay(store)`` (sealed deliveries opened on the host; the control plane cannot
read them).

Admin shell (``app.identity.bootstrap_operator``, ``recover_operator``; ADR-0080 decision 13):
``first_owner_link`` and ``recover_operator``.

Provisioning helpers for dev tooling: ``invite_school_owner(platform_session, ...)``.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Callable, Iterable
from decimal import Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.platform import (
    announcements,
    billing,
    breakglass,
    flags,
    heartbeat_apply,
    incidents,
    payment_links,
    repository,
    support,
    usage,
    whatsapp_relay_client,
)
from app.platform.breakglass import SchoolBreakGlassRequest
from app.platform.incidents import SchoolIncidentNotice
from app.platform.meters import StoredFilesBreakdown
from app.platform.operators import first_owner_link, recover_operator
from app.platform.schemas import (
    AiQuotaAlertOut,
    AnnouncementBrief,
    HbBillingSummary,
    PlanLimitAlertOut,
    SchoolAiBundle,
    SchoolTicketMessageIn,
    TicketCreateSchool,
    TicketOut,
    TicketReplyNotice,
)

__all__ = [
    "AiQuotaAlertOut",
    "AnnouncementBrief",
    "PlanLimitAlertOut",
    "SchoolAiBundle",
    "SchoolBreakGlassRequest",
    "SchoolIncidentNotice",
    "SchoolTicketMessageIn",
    "TicketCreateSchool",
    "TicketOut",
    "TicketReplyNotice",
    "active_announcements",
    "ai_quota_alerts_for_school",
    "breakglass_request_for_school",
    "breakglass_requests_for_school",
    "clear_school_flag_override",
    "current_subscription",
    "dedicated_billing_summary",
    "first_owner_link",
    "get_tenant_ticket",
    "incident_notices_for_school",
    "invite_school_owner",
    "is_flag_enabled",
    "list_tenant_tickets",
    "open_ticket_from_tenant",
    "plan_limit_alerts_for_school",
    "pull_whatsapp_relay",
    "record_breakglass_outcome",
    "record_breakglass_session_started",
    "record_incident_notice_pulled",
    "record_incident_reopen_pulled",
    "recover_operator",
    "reply_from_tenant",
    "school_ai_bundle",
    "school_next_invoice",
    "school_stored_files",
    "set_school_flag_override",
    "ticket_replies_since",
]


def current_subscription(session: Session) -> dict[str, Any] | None:
    """The calling school's plan, status, period, limits, latest usage and invoices.

    ``session`` must be the request's ``tenant_session`` (sos_app); the allowlisted definer
    ``core.current_subscription()`` only ever returns ``core.current_tenant()``'s own records.
    """
    value: dict[str, Any] | None = session.execute(
        text("SELECT core.current_subscription()")
    ).scalar_one()
    return value


def school_ai_bundle(tenant_id: uuid.UUID, subscription_id: uuid.UUID) -> SchoolAiBundle | None:
    """The calling school's AI answer bundle and this month's answer count (platform data only;
    ``None`` without a bundle). ``subscription_id`` comes from ``current_subscription``."""
    return billing.school_ai_bundle(tenant_id, subscription_id)


def school_stored_files(
    tenant_id: uuid.UUID, usage_date: dt.date | None
) -> StoredFilesBreakdown | None:
    """FR-PLT-077: the calling school's stored bytes on ``usage_date`` (the usage day its page
    shows) split into its documents and generated files. Platform data only (its own
    ``platform.usage_daily`` row); ``None`` when unknown."""
    return usage.school_stored_files(tenant_id, usage_date)


def school_next_invoice(
    tenant_id: uuid.UUID, subscription_id: uuid.UUID
) -> tuple[dt.date | None, Decimal | None]:
    """(day, estimated total incl. GST) of the school's next invoice; ``(None, None)`` when
    none follows (trial, suspended, ending at the period end)."""
    return billing.school_next_invoice(tenant_id, subscription_id)


def school_payment_urls(
    tenant_id: uuid.UUID, invoices: Iterable[tuple[uuid.UUID, Decimal]]
) -> dict[uuid.UUID, str]:
    """invoice id -> SchoolOS's Razorpay link for the calling school's own open invoices
    ``(invoice_id, amount_due)`` (FA-13, FR-PAY-027); empty when online payment is off."""
    return payment_links.school_payment_urls(tenant_id, invoices)


def dedicated_billing_summary() -> tuple[HbBillingSummary | None, dt.datetime] | None:
    """Dedicated host: (summary or ``None`` for no live subscription, as of) of the last
    verified heartbeat answer (ADR-0058); ``None`` before the first one."""
    return heartbeat_apply.stored_billing_summary()


def active_announcements(tenant_id: uuid.UUID, tier: str) -> list[AnnouncementBrief]:
    return announcements.active_announcements(tenant_id, tier)


def is_flag_enabled(key: str, tenant_id: uuid.UUID, *, session: Session | None = None) -> bool:
    return flags.is_enabled(key, tenant_id, session=session)


def set_school_flag_override(
    key: str,
    tenant_id: uuid.UUID,
    enabled: bool,
    *,
    source: str,
    request_id: str | None = None,
) -> bool:
    """Turn feature flag ``key`` on or off for one school (system actor; audited
    ``flag.override_set`` on the platform chain with ``source``). Returns whether it changed.
    ``ValidationFailed`` (``invalid_flag_key``) for a malformed key, ``NotFound`` for a school
    the database does not know. Works for shared-tier schools without a deployments row."""
    return flags.set_school_override(key, tenant_id, enabled, source=source, request_id=request_id)


def clear_school_flag_override(
    key: str, tenant_id: uuid.UUID, *, source: str, request_id: str | None = None
) -> bool:
    """Remove one school's override of ``key`` (audited ``flag.override_removed``). Returns
    whether there was one."""
    return flags.clear_school_override(key, tenant_id, source=source, request_id=request_id)


def ai_quota_alerts_for_school(tenant_id: uuid.UUID) -> list[AiQuotaAlertOut]:
    """This school's AI answer quota alerts (pulled by the school side): for the previous and
    the current calendar month (IST), oldest first, the highest threshold (80 or 100 % of the
    bundle's included answers) the usage collector has recorded. The previous month is read too
    because a month's last day is recorded on the 1st (docs/16 §19 Q16, D57). Counts only."""
    return usage.ai_quota_alerts_for_school(tenant_id)


def plan_limit_alerts_for_school(tenant_id: uuid.UUID) -> list[PlanLimitAlertOut]:
    """This school's plan-limit crossings (pulled by the school side; docs/16 §5.10, D57): the
    highest threshold (80 or 100 %) per metric in its previous and current billing period,
    oldest period first. Metric codes and counts only; limits never block school work."""
    return usage.plan_limit_alerts_for_school(tenant_id)


def ticket_replies_since(since: dt.datetime) -> list[TicketReplyNotice]:
    """The newest operator answer per support ticket after ``since``, for every school (pulled by
    the school side; FR-WALK-006). Ids and ticket numbers only."""
    return support.replies_since(since)


def open_ticket_from_tenant(
    tenant_id: uuid.UUID, user_id: uuid.UUID, data: TicketCreateSchool
) -> TicketOut:
    return support.open_ticket_from_tenant(tenant_id, user_id, data)


def list_tenant_tickets(
    tenant_id: uuid.UUID,
    *,
    viewer: uuid.UUID | None,
    limit: int = 50,
    cursor: str | None = None,
) -> tuple[list[TicketOut], str | None]:
    return support.list_tenant_tickets(tenant_id, viewer=viewer, limit=limit, cursor=cursor)


def get_tenant_ticket(
    tenant_id: uuid.UUID, ticket_id: uuid.UUID, *, viewer: uuid.UUID | None
) -> TicketOut:
    return support.get_tenant_ticket(tenant_id, ticket_id, viewer=viewer)


def reply_from_tenant(
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    ticket_id: uuid.UUID,
    data: SchoolTicketMessageIn,
    *,
    manager: bool,
) -> TicketOut:
    return support.reply_from_tenant(tenant_id, user_id, ticket_id, data.body, manager=manager)


def invite_school_owner(
    platform_db: Session,
    *,
    tenant_id: uuid.UUID,
    subject: str,
    display_name: str,
    email: str | None,
    language: str,
) -> tuple[uuid.UUID, uuid.UUID, bool]:
    """Create a provisioning school's first (invited) owner via ``core.create_owner_invite``.

    Returns (user_id, membership_id, owner_role_assigned). Allowed only while the school is
    ``provisioning`` and has no members; the invitee activates it on first sign-in (ADR-0019).
    Permission assumed: ``platform.tenants.provision``. Audit is the caller's responsibility.
    The identity is issued by this deployment's staff pool (``SOS_OIDC_ISSUER``; FR-DEMO-036).
    """
    row = repository.call_create_owner_invite(
        platform_db,
        tenant_id=tenant_id,
        subject=subject,
        display_name=display_name,
        email=email,
        language=language,
        issuer=get_settings().staff_issuer,
    )
    return (
        uuid.UUID(str(row["user_id"])),
        uuid.UUID(str(row["membership_id"])),
        bool(row["owner_role_assigned"]),
    )


def breakglass_requests_for_school(tenant_id: uuid.UUID) -> list[SchoolBreakGlassRequest]:
    """Open support-access requests for this school (pulled by the school side)."""
    return breakglass.requests_for_school(tenant_id)


def breakglass_request_for_school(
    tenant_id: uuid.UUID, request_id: uuid.UUID
) -> SchoolBreakGlassRequest | None:
    return breakglass.request_for_school(tenant_id, request_id)


def record_breakglass_outcome(
    tenant_id: uuid.UUID, request_id: uuid.UUID, status: str, *, grant_id: uuid.UUID
) -> bool:
    """Report the school's decision / the grant's end to the control plane (idempotent)."""
    return breakglass.record_school_outcome(tenant_id, request_id, status, grant_id=grant_id)


def record_breakglass_session_started(
    tenant_id: uuid.UUID,
    request_id: uuid.UUID,
    *,
    grant_id: uuid.UUID,
    session_ref: str | None,
) -> bool:
    """Copy a support session start into the control-plane chain (ADR-0023 §4; IDs only)."""
    return breakglass.record_session_started(
        tenant_id, request_id, grant_id=grant_id, session_ref=session_ref
    )


def incident_notices_for_school(tenant_id: uuid.UUID) -> list[SchoolIncidentNotice]:
    """Confirmed incident notices this school has not stored yet (pulled by the school side;
    ADR-0050 decision 2). Categories, counts and times only; never personal data."""
    return incidents.notices_for_school(tenant_id)


def record_incident_notice_pulled(tenant_id: uuid.UUID, incident_id: uuid.UUID) -> bool:
    """The school stored the notice in its breach register (idempotent; platform audit)."""
    return incidents.mark_notice_pulled(tenant_id, incident_id)


def record_incident_reopen_pulled(
    tenant_id: uuid.UUID, incident_id: uuid.UUID, reopen_seq: int
) -> bool:
    """The school recorded a reopen of the incident on its breach (D49; idempotent; platform
    audit, ids and the reopen count only)."""
    return incidents.mark_reopen_pulled(tenant_id, incident_id, reopen_seq)


def pull_whatsapp_relay(store: Callable[[bytes], Any]) -> dict[str, int]:
    """Dedicated host (FP-12, ADR-0070): pull this school's sealed Meta deliveries from the
    control plane, open them with the host's relay key and hand each to ``store`` (the
    messaging inbox, ``app.messaging.relay_sync``); acknowledged once ``store`` returned.
    Outbound only, signed with the heartbeat key. Counts only."""
    return whatsapp_relay_client.pull_and_store(store)
