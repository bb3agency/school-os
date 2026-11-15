"""Fee financing partner routes (docs/09 "Fees"; US-2120; FR-FEE-160..179; ADR-0063).

SchoolOS only records a financing partner's settlement to the school: the partner is the merchant
and the lender for the EMI, SchoolOS never lends, never holds money and sends the partner nothing.

Every route declares its guard; fee permissions are school-wide only (FR-FEE-024): single-
permission routes use ``scope="school"`` and :func:`require_any` reads are re-checked school-wide
by the service. While fees are off for the school every route answers 404 ``module_hidden``;
while fee financing is off for the school every write answers 404 ``financing_off``. No personal
data in URLs: admission numbers and references travel in bodies or files; filters are codes.
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Response

from app.authz.context import UserContext
from app.authz.dependencies import TenantDB, require, require_any
from app.authz.http import OptionalIfMatch, etag
from app.fees import service
from app.fees.financing_schemas import (
    ClawbackIn,
    FinancedPaymentIn,
    FinancedPaymentOut,
    FinancedWithdrawIn,
    FinancingReportOut,
    FinancingSettingsIn,
    FinancingSettingsOut,
    LineIgnoreIn,
    LineMatchIn,
    ManualSettlementIn,
    PartnerIn,
    PartnerOut,
    PartnerPatch,
    SettlementImportDetailOut,
    SettlementImportIn,
    SettlementImportOut,
    SettlementLineOut,
    SettlementReviewOut,
)
from app.fees.schemas import CancellationOut

router = APIRouter(prefix="/api/v1", tags=["fees"])

R = service
Reader = Annotated[UserContext, Depends(require_any(R.COLLECT, R.MANAGE, R.RECONCILE, R.READ))]
Manager = Annotated[UserContext, Depends(require(R.MANAGE, scope="school"))]
Collector = Annotated[UserContext, Depends(require(R.COLLECT, scope="school"))]
Reconciler = Annotated[UserContext, Depends(require(R.RECONCILE, scope="school"))]
ReportReader = Annotated[UserContext, Depends(require_any(R.READ, R.RECONCILE, R.MANAGE))]
Reporter = Annotated[UserContext, Depends(require(R.REPORT, scope="school", step_up=True))]
DateFrom = Annotated[dt.date | None, Query(alias="from")]
DateTo = Annotated[dt.date | None, Query(alias="to")]

_CSV: dict[int | str, dict[str, Any]] = {
    200: {"content": {"text/csv": {"schema": {"type": "string"}}}, "description": "CSV file"}
}


# --- settings and partners (FR-FEE-160..162) ------------------------------------------------------


@router.get("/fees/financing/settings", response_model=FinancingSettingsOut)
def get_fee_financing_settings(
    ctx: Reader, db: TenantDB, response: Response
) -> FinancingSettingsOut:
    """Whether the school records fee financing settlements, and the partner catalogue (names
    marked ``verified: false``) (``fee.collect``, ``fee.manage``, ``fee.reconcile`` or
    ``finance.read``)."""
    out = service.get_financing_settings(db, ctx)
    response.headers["ETag"] = etag(out.version)
    return out


@router.put("/fees/financing/settings", response_model=FinancingSettingsOut)
def put_fee_financing_settings(
    ctx: Manager,
    db: TenantDB,
    body: FinancingSettingsIn,
    expected: OptionalIfMatch,
    response: Response,
) -> FinancingSettingsOut:
    """Turn fee financing on or off (``fee.manage``; ``If-Match`` once saved). Off keeps every
    record. Audited ``fee.financing.settings_updated``."""
    out = service.put_financing_settings(db, ctx, body, expected_version=expected)
    response.headers["ETag"] = etag(out.version)
    return out


@router.get("/fees/financing/partners", response_model=list[PartnerOut])
def list_fee_financing_partners(ctx: Reader, db: TenantDB) -> list[PartnerOut]:
    """The school's financing partners, active first (readers as for the settings)."""
    return service.list_financing_partners(db, ctx)


@router.post("/fees/financing/partners", response_model=PartnerOut, status_code=201)
def create_fee_financing_partner(
    ctx: Manager, db: TenantDB, body: PartnerIn, response: Response
) -> PartnerOut:
    """Add a partner from the catalogue, or ``other`` with its name, and the settlement account
    reference the school wants to see (``fee.manage``). 409 ``partner_exists``; 422
    ``unknown_partner``, ``name_required``, ``too_many_partners``."""
    out = service.create_financing_partner(db, ctx, body)
    response.headers["Location"] = f"/api/v1/fees/financing/partners/{out.id}"
    response.headers["ETag"] = etag(out.version)
    return out


@router.patch("/fees/financing/partners/{partner_id}", response_model=PartnerOut)
def update_fee_financing_partner(  # noqa: PLR0917 - FastAPI dependencies
    ctx: Manager,
    db: TenantDB,
    partner_id: uuid.UUID,
    body: PartnerPatch,
    expected: OptionalIfMatch,
    response: Response,
) -> PartnerOut:
    """Rename (``other`` only), change the settlement account reference or switch a partner off
    or on (``fee.manage``; optional ``If-Match``). 422 ``name_fixed``."""
    out = service.update_financing_partner(db, ctx, partner_id, body, expected_version=expected)
    response.headers["ETag"] = etag(out.version)
    return out


# --- financed payments (FR-FEE-163..166, FR-FEE-171, FR-FEE-172) ----------------------------------


@router.get(
    "/fees/accounts/{account_id}/financed-payments", response_model=list[FinancedPaymentOut]
)
def list_fee_account_financed_payments(
    ctx: Reader, db: TenantDB, account_id: uuid.UUID
) -> list[FinancedPaymentOut]:
    """The account's financed payments, newest first (readers as for the settings)."""
    return service.list_account_financed_payments(db, ctx, account_id)


@router.post(
    "/fees/accounts/{account_id}/financed-payments",
    response_model=FinancedPaymentOut,
    status_code=201,
)
def create_fee_financed_payment(
    ctx: Collector, db: TenantDB, account_id: uuid.UUID, body: FinancedPaymentIn, response: Response
) -> FinancedPaymentOut:
    """Record that a financing partner will settle these instalments and heads of the account
    (``fee.collect``); nothing is posted until the partner settles. Each line must be due now
    and collectable. 409 ``account_closed``, ``partner_inactive``, ``already_financed``,
    ``head_not_collectable``, ``partner_ref_in_use``; 422 for the allocations."""
    out = service.create_financed_payment(db, ctx, account_id, body)
    response.headers["Location"] = f"/api/v1/fees/financed-payments/{out.id}"
    return out


@router.get("/fees/financed-payments", response_model=list[FinancedPaymentOut])
def list_fee_financed_payments(
    ctx: Reader,
    db: TenantDB,
    status: Literal["awaiting", "settled", "withdrawn"] | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> list[FinancedPaymentOut]:
    """The school's financed payments, newest first (readers as for the settings)."""
    return service.list_financed_payments(db, ctx, status=status, limit=limit)


@router.get("/fees/financed-payments/{financed_payment_id}", response_model=FinancedPaymentOut)
def get_fee_financed_payment(
    ctx: Reader, db: TenantDB, financed_payment_id: uuid.UUID
) -> FinancedPaymentOut:
    """One financed payment with its receipt and settlement (readers as for the settings)."""
    return service.get_financed_payment(db, ctx, financed_payment_id)


@router.post(
    "/fees/financed-payments/{financed_payment_id}/withdraw", response_model=FinancedPaymentOut
)
def withdraw_fee_financed_payment(
    ctx: Collector, db: TenantDB, financed_payment_id: uuid.UUID, body: FinancedWithdrawIn
) -> FinancedPaymentOut:
    """The partner will not settle: withdraw an awaiting financed payment (``fee.collect``).
    409 ``financed_payment_decided``."""
    return service.withdraw_financed_payment(db, ctx, financed_payment_id, body)


@router.post(
    "/fees/financed-payments/{financed_payment_id}/settlement",
    response_model=FinancedPaymentOut,
    status_code=201,
)
def settle_fee_financed_payment(
    ctx: Reconciler, db: TenantDB, financed_payment_id: uuid.UUID, body: ManualSettlementIn
) -> FinancedPaymentOut:
    """Record the partner's settlement typed from its report (``fee.reconcile``): the receipt
    (mode ``financing``) is issued in the same transaction and the partner's fee or subvention
    is recorded as the school's financing cost. 409 ``amount_differs``, ``exceeds_due``,
    ``not_collectable``, ``account_closed`` (never forced), ``settlement_recorded``,
    ``financed_payment_decided``, ``day_closed``."""
    return service.settle_financed_payment(db, ctx, financed_payment_id, body)


@router.post(
    "/fees/financed-payments/{financed_payment_id}/clawback",
    response_model=CancellationOut,
    status_code=201,
)
def clawback_fee_financed_payment(
    ctx: Reconciler, db: TenantDB, financed_payment_id: uuid.UUID, body: ClawbackIn
) -> CancellationOut:
    """The partner took the settlement back (``fee.reconcile``): a ``financing_clawback``
    cancellation request is raised on the receipt; another holder of ``fee.receipt.cancel``
    decides. 409 ``not_settled``, ``receipt_cancelled``."""
    return service.clawback_financed_payment(db, ctx, financed_payment_id, body)


# --- settlement reports and review (FR-FEE-167..171) ----------------------------------------------


@router.post(
    "/fees/financing/settlements", response_model=SettlementImportDetailOut, status_code=201
)
def import_fee_financing_settlements(
    ctx: Reconciler, body: SettlementImportIn, response: Response
) -> Any:
    """Read a partner's settlement report (CSV or XLSX, at most 2 MB and 5,000 lines;
    ``fee.reconcile``). The file is deleted once read; a reference already recorded is skipped
    (idempotent); an exact match posts its receipt; anything else waits for review. 422 with row
    numbers when the report cannot be read; 409 ``partner_inactive``, ``day_closed``,
    ``document_not_ready``."""
    out = service.import_financing_settlements(ctx, body)
    response.headers["Location"] = f"/api/v1/fees/financing/settlements/{out.settlement.id}"
    return out


@router.get("/fees/financing/settlements", response_model=list[SettlementImportOut])
def list_fee_financing_settlements(
    ctx: Reconciler, db: TenantDB, limit: Annotated[int, Query(ge=1, le=100)] = 25
) -> list[SettlementImportOut]:
    """Settlement uploads and manual entries, newest first (``fee.reconcile``)."""
    return service.list_financing_settlements(db, ctx, limit=limit)


@router.get(
    "/fees/financing/settlements/{settlement_import_id}", response_model=SettlementImportDetailOut
)
def get_fee_financing_settlement(
    ctx: Reconciler, db: TenantDB, settlement_import_id: uuid.UUID
) -> SettlementImportDetailOut:
    """One settlement upload with its lines (``fee.reconcile``)."""
    return service.get_financing_settlement(db, ctx, settlement_import_id)


@router.get("/fees/financing/review", response_model=SettlementReviewOut)
def fee_financing_review(ctx: Reconciler, db: TenantDB) -> SettlementReviewOut:
    """Settlement lines waiting for a person, with the financed payments each may settle
    (``fee.reconcile``)."""
    return service.financing_review_queue(db, ctx)


@router.post(
    "/fees/financing/settlement-lines/{settlement_line_id}/match", response_model=SettlementLineOut
)
def match_fee_financing_line(
    ctx: Reconciler, db: TenantDB, settlement_line_id: uuid.UUID, body: LineMatchIn
) -> SettlementLineOut:
    """Settle the chosen financed payment with this line (``fee.reconcile``); the receipt is
    posted in the same transaction. 409 ``partner_differs``, ``amount_differs``,
    ``exceeds_due``, ``not_collectable``, ``account_closed`` (never forced), ``line_decided``,
    ``financed_payment_decided``, ``day_closed``."""
    return service.match_financing_line(db, ctx, settlement_line_id, body)


@router.post(
    "/fees/financing/settlement-lines/{settlement_line_id}/ignore", response_model=SettlementLineOut
)
def ignore_fee_financing_line(
    ctx: Reconciler, db: TenantDB, settlement_line_id: uuid.UUID, body: LineIgnoreIn
) -> SettlementLineOut:
    """Mark a settlement line as not for a fee financed here, with a reason code
    (``fee.reconcile``). 409 ``line_decided``."""
    return service.ignore_financing_line(db, ctx, settlement_line_id, body)


# --- report (FR-FEE-174..176) ---------------------------------------------------------------------


@router.get("/fees/reports/financing", response_model=FinancingReportOut)
def fee_financing_report(
    ctx: ReportReader, db: TenantDB, date_from: DateFrom = None, date_to: DateTo = None
) -> FinancingReportOut:
    """Fees settled through partners per month, the school's financing cost, clawbacks,
    unmatched settlements and financed payments still awaited (``finance.read``,
    ``fee.reconcile`` or ``fee.manage``). Default the last 12 months; at most 24."""
    return service.financing_report(db, ctx, date_from=date_from, date_to=date_to)


@router.get("/fees/reports/financing.csv", response_class=Response, responses=_CSV)
def fee_financing_report_csv(
    ctx: Reporter, db: TenantDB, date_from: DateFrom = None, date_to: DateTo = None
) -> Response:
    """The financing report as CSV (``fee.report``, step-up). Audited like an export."""
    filename, text = service.financing_report_csv(db, ctx, date_from=date_from, date_to=date_to)
    return Response(
        content="\ufeff" + text,
        media_type="text/csv; charset=utf-8",
        headers={
            "Cache-Control": "no-store",
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Content-Type-Options": "nosniff",
        },
    )
