"""Sponsor and scheme payer routes (docs/09 "Fees"; FM-11; US-3901..US-3906; FR-FEE-200..225).

A sponsor (management scholarship, trust, CSR, alumni, other) pays part or all of a student's
fees. SchoolOS records who pays each line; the sponsor's money reaches the school's own bank or
counter (the school is always the merchant; ADR-0042) and is receipted from the one gap-free
series in the sponsor's name.

Every route declares its guard; fee permissions are school-wide only (FR-FEE-024): single-
permission routes use ``scope="school"`` and :func:`require_any` reads are re-checked school-wide
by the service. Decisions need step-up MFA and are refused to the person who made the request
(403 ``self_approval_forbidden``). While fees are off for the school every route answers 404
``module_hidden``. No personal data in URLs: filters are ids and codes.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Response
from fastapi.responses import HTMLResponse

from app.authz.context import UserContext
from app.authz.dependencies import TenantDB, require, require_any
from app.authz.http import OptionalIfMatch, RequiredIdempotencyDep, etag
from app.fees import service
from app.fees.schemas import DecisionIn, RejectIn
from app.fees.sponsor_schemas import (
    SponsorIn,
    SponsorOut,
    SponsorPatch,
    SponsorPaymentIn,
    SponsorPaymentOut,
    SponsorshipCreate,
    SponsorshipEndIn,
    SponsorshipOut,
    SponsorshipStatus,
    SponsorStatementOut,
    UtilisationOut,
)
from app.fees.templates import STYLE_CSP

router = APIRouter(prefix="/api/v1", tags=["fees"])

R = service
SponsorReader = Annotated[
    UserContext,
    Depends(require_any(R.READ, R.MANAGE, R.COLLECT, R.CONCESSION_REQUEST, R.CONCESSION_APPROVE)),
]
Manager = Annotated[UserContext, Depends(require(R.MANAGE, scope="school"))]
Requester = Annotated[UserContext, Depends(require(R.CONCESSION_REQUEST, scope="school"))]
Approver = Annotated[
    UserContext, Depends(require(R.CONCESSION_APPROVE, scope="school", step_up=True))
]
Collector = Annotated[UserContext, Depends(require(R.COLLECT, scope="school"))]
PaymentReader = Annotated[UserContext, Depends(require_any(R.COLLECT, R.READ, R.MANAGE))]
StatementReader = Annotated[UserContext, Depends(require_any(R.READ, R.MANAGE))]
Reporter = Annotated[UserContext, Depends(require(R.REPORT, scope="school", step_up=True))]

_PAGE: dict[int | str, dict[str, Any]] = {
    200: {"content": {"text/html": {}}, "description": "A4 print page (no scripts)"}
}

_CSV: dict[int | str, dict[str, Any]] = {
    200: {"content": {"text/csv": {"schema": {"type": "string"}}}, "description": "CSV file"}
}


# --- sponsors (FR-FEE-200..202) -------------------------------------------------------------------


@router.get("/fees/sponsors", response_model=list[SponsorOut])
def list_fee_sponsors(ctx: SponsorReader, db: TenantDB) -> list[SponsorOut]:
    """The school's sponsors, active first (``finance.read``, ``fee.manage``, ``fee.collect``,
    ``fee.concession.request`` or ``fee.concession.approve``). The contact is shown to
    ``fee.manage`` and ``finance.read`` holders only."""
    return service.list_sponsors(db, ctx)


@router.post("/fees/sponsors", response_model=SponsorOut, status_code=201)
def create_fee_sponsor(
    ctx: Manager, db: TenantDB, body: SponsorIn, idem: RequiredIdempotencyDep
) -> Response:
    """Add a sponsor (``fee.manage``; ``Idempotency-Key``). 409 ``sponsor_exists``; 422 PAN or
    GSTIN shape, an Aadhaar number in the name or contact, ``too_many_sponsors``."""
    return idem.run(
        db,
        body,
        lambda: service.create_sponsor(db, ctx, body),
        headers=lambda o: {"Location": f"/api/v1/fees/sponsors/{o.id}", "ETag": etag(o.version)},
    )


@router.get("/fees/sponsors/{sponsor_id}", response_model=SponsorOut)
def get_fee_sponsor(
    ctx: SponsorReader, db: TenantDB, sponsor_id: uuid.UUID, response: Response
) -> SponsorOut:
    out = service.get_sponsor(db, ctx, sponsor_id)
    response.headers["ETag"] = etag(out.version)
    return out


@router.patch("/fees/sponsors/{sponsor_id}", response_model=SponsorOut)
def update_fee_sponsor(  # noqa: PLR0917 - FastAPI dependencies
    ctx: Manager,
    db: TenantDB,
    sponsor_id: uuid.UUID,
    body: SponsorPatch,
    expected: OptionalIfMatch,
    response: Response,
) -> SponsorOut:
    """Change a sponsor or switch it off (``fee.manage``; ``If-Match``). Issued receipts keep
    the name they were issued with."""
    out = service.update_sponsor(db, ctx, sponsor_id, body, expected_version=expected)
    response.headers["ETag"] = etag(out.version)
    return out


@router.get("/fees/sponsors/{sponsor_id}/payments", response_model=list[SponsorPaymentOut])
def list_fee_sponsor_payments(
    ctx: PaymentReader, db: TenantDB, sponsor_id: uuid.UUID
) -> list[SponsorPaymentOut]:
    """A sponsor's payments, newest first, with their receipts (``fee.collect``,
    ``finance.read`` or ``fee.manage``)."""
    return service.list_sponsor_payments(db, ctx, sponsor_id)


@router.get("/fees/sponsors/{sponsor_id}/statement", response_model=SponsorStatementOut)
def get_fee_sponsor_statement(
    ctx: StatementReader,
    db: TenantDB,
    sponsor_id: uuid.UUID,
    academic_year_id: uuid.UUID | None = None,
) -> SponsorStatementOut:
    """The sponsor's statement for a year (default: current; ``finance.read`` or
    ``fee.manage``): students by name and class only, expected, received, outstanding, and the
    sponsor's payments with receipt numbers."""
    return service.sponsor_statement(db, ctx, sponsor_id, academic_year_id)


@router.get(
    "/fees/sponsors/{sponsor_id}/statement/print", response_class=HTMLResponse, responses=_PAGE
)
def print_fee_sponsor_statement(
    ctx: StatementReader,
    db: TenantDB,
    sponsor_id: uuid.UUID,
    academic_year_id: uuid.UUID | None = None,
) -> HTMLResponse:
    """The sponsor statement on A4 to print or save as PDF (``finance.read`` or ``fee.manage``).
    Audited ``fee.sponsor.statement_printed``."""
    page = service.sponsor_statement_page(db, ctx, sponsor_id, academic_year_id)
    return HTMLResponse(
        page,
        headers={
            "Cache-Control": "no-store",
            "Content-Security-Policy": STYLE_CSP,
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": 'inline; filename="sponsor-statement.html"',
        },
    )


# --- sponsorships (FR-FEE-203..209) ---------------------------------------------------------------


@router.get("/fees/sponsorships", response_model=list[SponsorshipOut])
def list_fee_sponsorships(
    ctx: SponsorReader,
    db: TenantDB,
    status: SponsorshipStatus | None = None,
    sponsor_id: uuid.UUID | None = None,
) -> list[SponsorshipOut]:
    """Sponsorships, newest first (readers as for the sponsors)."""
    return service.list_sponsorships(db, ctx, status=status, sponsor_id=sponsor_id)


@router.get("/fees/accounts/{account_id}/sponsorships", response_model=list[SponsorshipOut])
def list_fee_account_sponsorships(
    ctx: SponsorReader, db: TenantDB, account_id: uuid.UUID
) -> list[SponsorshipOut]:
    return service.list_account_sponsorships(db, ctx, account_id)


@router.post(
    "/fees/accounts/{account_id}/sponsorships", response_model=SponsorshipOut, status_code=201
)
def request_fee_sponsorship(
    ctx: Requester,
    db: TenantDB,
    account_id: uuid.UUID,
    body: SponsorshipCreate,
    idem: RequiredIdempotencyDep,
) -> Response:
    """Ask for a sponsorship of this fee account (``fee.concession.request``;
    ``Idempotency-Key``). 409 ``sponsor_inactive``, ``nothing_to_sponsor``,
    ``sponsorship_exists``, ``account_closed``; 422 heads, dates, percent above 100."""
    return idem.run(
        db,
        body,
        lambda: service.request_sponsorship(db, ctx, account_id, body),
        headers=lambda o: {"Location": f"/api/v1/fees/sponsorships/{o.id}"},
    )


@router.get("/fees/sponsorships/{sponsorship_id}", response_model=SponsorshipOut)
def get_fee_sponsorship(
    ctx: SponsorReader, db: TenantDB, sponsorship_id: uuid.UUID, response: Response
) -> SponsorshipOut:
    out = service.get_sponsorship(db, ctx, sponsorship_id)
    response.headers["ETag"] = etag(out.version)
    return out


@router.post("/fees/sponsorships/{sponsorship_id}/approve", response_model=SponsorshipOut)
def approve_fee_sponsorship(
    ctx: Approver,
    db: TenantDB,
    sponsorship_id: uuid.UUID,
    body: DecisionIn,
    expected: OptionalIfMatch,
) -> SponsorshipOut:
    """Approve (``fee.concession.approve``, step-up, not the requester): the sponsor's share of
    each covered line is frozen and leaves the family's dues. 409 ``nothing_to_sponsor``."""
    return service.approve_sponsorship(db, ctx, sponsorship_id, body, expected_version=expected)


@router.post("/fees/sponsorships/{sponsorship_id}/reject", response_model=SponsorshipOut)
def reject_fee_sponsorship(
    ctx: Approver,
    db: TenantDB,
    sponsorship_id: uuid.UUID,
    body: RejectIn,
    expected: OptionalIfMatch,
) -> SponsorshipOut:
    return service.reject_sponsorship(db, ctx, sponsorship_id, body, expected_version=expected)


@router.post("/fees/sponsorships/{sponsorship_id}/withdraw", response_model=SponsorshipOut)
def withdraw_fee_sponsorship(
    ctx: Requester, db: TenantDB, sponsorship_id: uuid.UUID
) -> SponsorshipOut:
    """Withdraw your own pending request (``fee.concession.request``)."""
    return service.withdraw_sponsorship(db, ctx, sponsorship_id)


@router.post("/fees/sponsorships/{sponsorship_id}/end", response_model=SponsorshipOut)
def end_fee_sponsorship(
    ctx: Approver,
    db: TenantDB,
    sponsorship_id: uuid.UUID,
    body: SponsorshipEndIn,
    expected: OptionalIfMatch,
) -> SponsorshipOut:
    """End an approved sponsorship (``fee.concession.approve``, step-up): what the sponsor has
    not paid goes back to the family's dues."""
    return service.end_sponsorship(db, ctx, sponsorship_id, body, expected_version=expected)


# --- sponsor payments (FR-FEE-210..214) -----------------------------------------------------------


@router.post("/fees/sponsor-payments", response_model=SponsorPaymentOut, status_code=201)
def record_fee_sponsor_payment(
    ctx: Collector, db: TenantDB, body: SponsorPaymentIn, idem: RequiredIdempotencyDep
) -> Response:
    """Record a payment from a sponsor (``fee.collect``; ``Idempotency-Key``): one receipt per
    student account in the sponsor's name, dated today. 409 ``amount_exceeds_sponsor_due``,
    ``day_closed``, ``sponsor_inactive``, ``utr_in_use``, ``account_closed``; 422 mode details,
    UTR, ``allocations_do_not_add_up``, ``upi_one_receipt``."""
    return idem.run(
        db,
        body,
        lambda: service.record_sponsor_payment(db, ctx, body),
        headers=lambda o: {"Location": f"/api/v1/fees/sponsor-payments/{o.id}"},
    )


@router.get("/fees/sponsor-payments/{sponsor_payment_id}", response_model=SponsorPaymentOut)
def get_fee_sponsor_payment(
    ctx: PaymentReader, db: TenantDB, sponsor_payment_id: uuid.UUID
) -> SponsorPaymentOut:
    return service.get_sponsor_payment(db, ctx, sponsor_payment_id)


# --- reports (FR-FEE-216) -------------------------------------------------------------------------


@router.get("/fees/reports/sponsors", response_model=UtilisationOut)
def fee_sponsor_utilisation(
    ctx: StatementReader, db: TenantDB, academic_year_id: uuid.UUID | None = None
) -> UtilisationOut:
    """Sponsor receivables and utilisation per sponsor for a year (default: current;
    ``finance.read`` or ``fee.manage``). No student names."""
    return service.sponsor_utilisation(db, ctx, academic_year_id)


@router.get("/fees/reports/sponsors.csv", response_class=Response, responses=_CSV)
def fee_sponsor_utilisation_csv(
    ctx: Reporter, db: TenantDB, academic_year_id: uuid.UUID | None = None
) -> Response:
    """The sponsor utilisation as CSV (``fee.report``, step-up; FR-SHW-044). Audited like an
    export. No student names."""
    filename, text = service.sponsor_utilisation_csv(db, ctx, academic_year_id)
    return Response(
        content="\ufeff" + text,
        media_type="text/csv; charset=utf-8",
        headers={
            "Cache-Control": "no-store",
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Content-Type-Options": "nosniff",
        },
    )
