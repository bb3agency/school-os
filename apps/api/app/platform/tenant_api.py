"""School-side routes backed by the control plane (docs/16 §8.3, §5.18, §14, §15; FR-PLT-026,
FR-PLT-027, FR-PLT-030).

Mounted in BOTH deployment modes (they are tenant routes guarded by ``require``):
- ``GET /api/v1/tenant/billing`` and ``/tenant/billing/invoices`` (``tenant.billing.read``): the
  school's own plan, status, period, usage vs limits and invoices (each open invoice with its
  "Pay online" link when SchoolOS made one, FA-13), read through the allowlisted
  definer ``core.current_subscription()`` in the caller's ``tenant_session`` (never another
  school's rows). The AI answer bundle of that subscription, its ex-GST prices and this month's
  answer count are platform rows read for the caller's own tenant and subscription
  (``service.school_ai_bundle``; no tenant table, no definer). On a dedicated host there is no
  local subscription: the page shows the billing summary of the last verified heartbeat answer
  (``service.dedicated_billing_summary``, ADR-0058; ``summary_as_of`` says when it was
  received; invoices are sent by email).
- ``GET /api/v1/announcements`` (any member): active banners for this school and tier.
- ``POST/GET /api/v1/support/tickets``, ``GET /support/tickets/{id}``,
  ``POST /support/tickets/{id}/messages`` (``support.ticket.create``): the school's own tickets;
  text is redacted before storage; other schools' tickets answer 404. A member reads and
  answers only the tickets they opened; ``support.manage`` holders every ticket of the school
  (others' tickets answer 404 too; audit 2026-10-06 R-17).
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, ConfigDict

from app.audit import service as audit
from app.authz.catalog import AUTHENTICATED
from app.authz.context import UserContext
from app.authz.dependencies import TenantDB, require
from app.authz.http import Cursor, IdempotencyDep, Limit, Page
from app.core.config import get_settings
from app.platform import meters, service
from app.platform.meters import StoredFilesBreakdown
from app.platform.schemas import (
    AnnouncementBrief,
    SchoolAiBundle,
    SchoolTicketMessageIn,
    TicketCreateSchool,
    TicketOut,
)

router = APIRouter(prefix="/api/v1", tags=["school"])

BillingReader = Annotated[UserContext, Depends(require("tenant.billing.read", scope="school"))]
Member = Annotated[UserContext, Depends(require(AUTHENTICATED))]
TicketUser = Annotated[UserContext, Depends(require("support.ticket.create"))]
SUPPORT_MANAGE = "support.manage"


def _manages_tickets(ctx: UserContext) -> bool:
    """``support.manage`` held school-wide: tickets belong to the school, not to a class, so a
    class-limited grant reaches only the holder's own tickets (FR-IAM-037)."""
    return ctx.scope_for(SUPPORT_MANAGE).school_wide


def _ticket_viewer(ctx: UserContext) -> uuid.UUID | None:
    """``None`` (every ticket of the school) for ``support.manage`` holders, otherwise the
    caller: a member sees only the tickets they opened (audit 2026-10-06 R-17)."""
    return None if _manages_tickets(ctx) else ctx.user_id


class UsageAgainstLimit(BaseModel):
    model_config = ConfigDict(frozen=True)
    metric: str
    used: Decimal
    limit: Decimal | None
    percent: int | None


class TenantInvoice(BaseModel):
    model_config = ConfigDict(frozen=True)
    invoice_id: uuid.UUID
    invoice_number: str | None
    period_start: dt.date
    period_end: dt.date
    issue_date: dt.date | None
    due_date: dt.date | None
    total_inr: Decimal
    amount_due_inr: Decimal
    status: str
    # FA-13 (FR-PAY-027): SchoolOS's Razorpay page for this invoice's balance due, when an
    # active payment link exists ("Pay online"); null otherwise.
    payment_url: str | None = None


class TenantBillingOut(BaseModel):
    """Plan & billing page (FR-PLT-030). On a dedicated host the plan comes from the signed
    heartbeat answer (ADR-0058): ``summary_as_of`` is set, ``usage`` is the host's own heartbeat
    counts against the plan's limits as the control plane holds them (ADR-0076; empty before the
    first counted day) and invoices are sent by email; ``available`` is false until the first
    verified answer arrives."""

    model_config = ConfigDict(frozen=True)
    available: bool
    plan_code: str | None = None
    plan_name: str | None = None
    tier: str | None = None
    billing_period: str | None = None
    status: str | None = None
    current_period_start: dt.date | None = None
    current_period_end: dt.date | None = None
    trial_ends_at: dt.datetime | None = None
    past_due_since: dt.date | None = None
    grace_ends_on: dt.date | None = None
    cancel_at_period_end: bool | None = None
    usage_date: dt.date | None = None
    usage: list[UsageAgainstLimit] = []
    # FR-PLT-077: that day's stored bytes split into the school's documents and generated
    # files (certificates, receipts, report cards, exports, print jobs); null when not known.
    stored_files: StoredFilesBreakdown | None = None
    amount_due_inr: Decimal = Decimal("0.00")
    ai_bundle: SchoolAiBundle | None = None
    # The next invoice (billing in advance) and its estimate incl. GST (ADR-0058).
    next_invoice_on: dt.date | None = None
    next_invoice_amount_inr: Decimal | None = None
    # Dedicated hosts only: when the control plane's summary was received.
    summary_as_of: dt.datetime | None = None


def _usage(limits: dict[str, Any], usage: dict[str, Any] | None) -> list[UsageAgainstLimit]:
    """The latest usage day against the plan's limits (ADR-0076; ``meters.against_limits``)."""
    return [UsageAgainstLimit(**m.model_dump()) for m in meters.against_limits(limits, usage)]


def _usage_date(usage: dict[str, Any] | None) -> dt.date | None:
    raw = (usage or {}).get("usage_date")
    if raw is None or isinstance(raw, dt.date):
        return raw
    return dt.date.fromisoformat(str(raw))


def _invoices(data: dict[str, Any] | None) -> list[TenantInvoice]:
    return [TenantInvoice.model_validate(i) for i in (data or {}).get("invoices", [])]


def _with_payment_urls(tenant_id: uuid.UUID, invoices: list[TenantInvoice]) -> list[TenantInvoice]:
    """Each open invoice with the short URL of its active payment link (FA-13): platform rows of
    the caller's own school only (``service.school_payment_urls``)."""
    urls = service.school_payment_urls(
        tenant_id, [(i.invoice_id, i.amount_due_inr) for i in invoices if i.amount_due_inr > 0]
    )
    return [
        i.model_copy(update={"payment_url": urls[i.invoice_id]}) if i.invoice_id in urls else i
        for i in invoices
    ]


@router.get("/tenant/billing", response_model=TenantBillingOut)
def get_billing(ctx: BillingReader, db: TenantDB) -> TenantBillingOut:
    """Current plan, status, period, usage vs limits and the AI answer bundle (permission
    ``tenant.billing.read``). ``ai_bundle`` is ``null`` when the school has no bundle."""
    data = service.current_subscription(db)
    if data is None:
        return _dedicated_billing() or TenantBillingOut(available=False)
    invoices = _invoices(data)
    subscription_id = uuid.UUID(str(data["subscription_id"]))
    usage_date = _usage_date(data.get("usage"))
    next_on, next_amount = service.school_next_invoice(ctx.tenant_id, subscription_id)
    return TenantBillingOut(
        available=True,
        plan_code=data["plan_code"],
        plan_name=data["plan_name"],
        tier=data["tier"],
        billing_period=data["billing_period"],
        status=data["status"],
        current_period_start=data["current_period_start"],
        current_period_end=data["current_period_end"],
        trial_ends_at=data["trial_ends_at"],
        past_due_since=data["past_due_since"],
        grace_ends_on=data["grace_ends_on"],
        cancel_at_period_end=data["cancel_at_period_end"],
        usage_date=usage_date,
        usage=_usage(dict(data.get("limits") or {}), data.get("usage")),
        stored_files=service.school_stored_files(ctx.tenant_id, usage_date),
        amount_due_inr=sum((i.amount_due_inr for i in invoices), Decimal("0.00")),
        ai_bundle=service.school_ai_bundle(ctx.tenant_id, subscription_id),
        next_invoice_on=next_on,
        next_invoice_amount_inr=next_amount,
    )


def _dedicated_billing() -> TenantBillingOut | None:
    """Dedicated host: the billing summary of the last verified heartbeat answer, if any."""
    if get_settings().deployment_mode.value != "dedicated":
        return None
    stored = service.dedicated_billing_summary()
    summary = None if stored is None else stored[0]
    if stored is None or summary is None:
        return None
    return TenantBillingOut(available=True, **summary.model_dump(), summary_as_of=stored[1])


@router.get("/tenant/billing/invoices", response_model=Page[TenantInvoice])
def list_billing_invoices(ctx: BillingReader, db: TenantDB) -> Page[TenantInvoice]:
    """This school's issued invoices, newest first (last 24; permission ``tenant.billing.read``)."""
    invoices = _with_payment_urls(ctx.tenant_id, _invoices(service.current_subscription(db)))
    return Page[TenantInvoice](data=invoices, next_cursor=None)


@router.get("/announcements", response_model=list[AnnouncementBrief])
def list_announcements(ctx: Member) -> list[AnnouncementBrief]:
    """Active platform announcements for this school (any active member; EN and TE text)."""
    tier = get_settings().deployment_mode.value
    return service.active_announcements(ctx.tenant_id, tier)


@router.post("/support/tickets", response_model=TicketOut, status_code=201)
def open_ticket(
    ctx: TicketUser, db: TenantDB, body: TicketCreateSchool, idem: IdempotencyDep
) -> Response:
    """Open a support ticket (permission ``support.ticket.create``). Do not include student
    names, dates of birth, Aadhaar or phone numbers: text is redacted before it is stored."""

    def operation() -> TicketOut:
        ticket = service.open_ticket_from_tenant(ctx.tenant_id, ctx.user_id, body)
        audit.record(
            db,
            action="support.ticket_opened",
            resource_type="support_ticket",
            resource_id=ticket.id,
            summary={"category": body.category, "priority": body.priority},
            request_id=ctx.request_id,
        )
        return ticket

    return idem.run(
        db,
        body,
        operation,
        headers=lambda t: {"Location": f"/api/v1/support/tickets/{t.id}"},
    )


@router.get("/support/tickets", response_model=Page[TicketOut])
def list_tickets(ctx: TicketUser, limit: Limit = 50, cursor: Cursor = None) -> Page[TicketOut]:
    """This school's tickets, newest first (permission ``support.ticket.create``): the ones
    you opened, or every ticket of the school with ``support.manage``."""
    items, nxt = service.list_tenant_tickets(
        ctx.tenant_id, viewer=_ticket_viewer(ctx), limit=limit, cursor=cursor
    )
    return Page[TicketOut](data=items, next_cursor=nxt)


@router.get("/support/tickets/{ticket_id}", response_model=TicketOut)
def get_ticket(ctx: TicketUser, ticket_id: uuid.UUID) -> TicketOut:
    """One of this school's tickets with its messages (internal notes are never shown). 404
    for a ticket someone else opened unless you hold ``support.manage``."""
    return service.get_tenant_ticket(ctx.tenant_id, ticket_id, viewer=_ticket_viewer(ctx))


@router.post("/support/tickets/{ticket_id}/messages", response_model=TicketOut)
def reply_to_ticket(
    ctx: TicketUser,
    db: TenantDB,
    ticket_id: uuid.UUID,
    body: SchoolTicketMessageIn,
    idem: IdempotencyDep,
) -> Response:
    """Reply on a ticket you opened, or on any ticket of the school with ``support.manage``
    (404 otherwise; permission ``support.ticket.create``). Accepts
    ``Idempotency-Key``: a retry with the same key does not post the reply twice."""

    def operation() -> TicketOut:
        ticket = service.reply_from_tenant(
            ctx.tenant_id, ctx.user_id, ticket_id, body, manager=_manages_tickets(ctx)
        )
        audit.record(
            db,
            action="support.ticket_updated",
            resource_type="support_ticket",
            resource_id=ticket_id,
            summary={"message": "school_reply"},
            request_id=ctx.request_id,
        )
        return ticket

    return idem.run(db, body, operation, status_code=200)
