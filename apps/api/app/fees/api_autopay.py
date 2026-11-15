"""UPI Autopay routes (docs/09 "UPI Autopay"; FR-FEE-180..199; ADR-0064).

Every route declares its guard; fee permissions are school-wide only (FR-FEE-024): single-
permission routes use ``scope="school"`` and :func:`require_any` reads are re-checked school-wide
by the service. While fees are off for the school every route answers 404 ``module_hidden``. No
personal data in URLs: filters are ids and codes. The parent's own routes are in
``app.public.api`` (``/public/links/current/autopay``).
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response

from app.authz.context import UserContext
from app.authz.dependencies import TenantDB, require, require_any
from app.authz.http import Cursor, IfMatch, OptionalIfMatch, etag
from app.fees import service
from app.fees.autopay_schemas import (
    AutopayAccountOut,
    AutopayCancelIn,
    AutopayInviteIn,
    AutopayInviteOut,
    AutopayMandateDetailOut,
    AutopayMandatePage,
    AutopayPlanIn,
    AutopayPlanOut,
    AutopaySettingsIn,
    AutopaySettingsOut,
    MandateStatus,
)

router = APIRouter(prefix="/api/v1", tags=["fees"])

R = service
Reader = Annotated[UserContext, Depends(require_any(R.COLLECT, R.MANAGE, R.READ))]
Manager = Annotated[UserContext, Depends(require(R.MANAGE, scope="school"))]
Collector = Annotated[UserContext, Depends(require(R.COLLECT, scope="school"))]

_NO_STORE = {"Cache-Control": "no-store"}


# --- switches (FR-FEE-180, FR-FEE-181) ------------------------------------------------------------


@router.get("/fees/autopay/settings", response_model=AutopaySettingsOut)
def get_autopay_settings(ctx: Reader, db: TenantDB, response: Response) -> AutopaySettingsOut:
    """The school's Autopay switch, the limit per debit (RBI e-mandate framework, 2026), the
    notice and retry rules, and every active fee plan with whether it is monthly and on
    (``fee.collect``, ``fee.manage`` or ``finance.read``)."""
    out = service.get_autopay_settings(db, ctx)
    response.headers["ETag"] = etag(out.version)
    return out


@router.put("/fees/autopay/settings", response_model=AutopaySettingsOut)
def put_autopay_settings(
    ctx: Manager,
    db: TenantDB,
    body: AutopaySettingsIn,
    expected: OptionalIfMatch,
    response: Response,
) -> AutopaySettingsOut:
    """Turn UPI Autopay on or off for the school (``fee.manage``; ``If-Match`` once saved). On
    needs a live payment connection (409 ``payments_not_connected``)."""
    out = service.put_autopay_settings(db, ctx, body, expected_version=expected)
    response.headers["ETag"] = etag(out.version)
    return out


@router.put("/fees/plans/{plan_id}/autopay", response_model=AutopayPlanOut)
def put_plan_autopay(
    plan_id: uuid.UUID, ctx: Manager, db: TenantDB, body: AutopayPlanIn
) -> AutopayPlanOut:
    """Autopay on or off for one active fee plan with monthly instalments (``fee.manage``).
    409 ``autopay_plan_not_active``, ``autopay_plan_not_monthly``; 404 another school's plan."""
    return service.set_autopay_plan(db, ctx, plan_id, body)


# --- mandates (FR-FEE-193) ------------------------------------------------------------------------


@router.get("/fees/autopay/mandates", response_model=AutopayMandatePage)
def list_autopay_mandates(
    *,
    ctx: Reader,
    db: TenantDB,
    cursor: Cursor = None,
    status: Annotated[list[MandateStatus] | None, Query(max_length=6)] = None,
    section_id: uuid.UUID | None = None,
    class_id: uuid.UUID | None = None,
    student_id: uuid.UUID | None = None,
    limit: Annotated[int | None, Query(ge=1, le=200)] = None,
) -> AutopayMandatePage:
    """Mandates, newest first: student, class, status, the next debit (planned, notified or a
    retry) and failures (``fee.collect``, ``fee.manage`` or ``finance.read``)."""
    return service.list_autopay_mandates(
        db,
        ctx,
        status=status,
        section_id=section_id,
        class_id=class_id,
        student_id=student_id,
        cursor=cursor,
        limit=limit,
    )


@router.get("/fees/autopay/mandates/{mandate_id}", response_model=AutopayMandateDetailOut)
def get_autopay_mandate(
    mandate_id: uuid.UUID, ctx: Reader, db: TenantDB, response: Response
) -> AutopayMandateDetailOut:
    """One mandate with every debit attempt and its receipt; 404 another school's."""
    out = service.get_autopay_mandate(db, ctx, mandate_id)
    response.headers["ETag"] = etag(out.version)
    return out


@router.post("/fees/autopay/mandates/{mandate_id}/pause", response_model=AutopayMandateDetailOut)
def pause_autopay_mandate(
    mandate_id: uuid.UUID,
    ctx: Manager,
    db: TenantDB,
    expected: IfMatch,
    response: Response,
) -> AutopayMandateDetailOut:
    """Pause an active mandate: no new debit is requested until resumed (``fee.manage``;
    audited)."""
    out = service.pause_autopay(db, ctx, mandate_id, expected_version=expected)
    response.headers["ETag"] = etag(out.version)
    return out


@router.post("/fees/autopay/mandates/{mandate_id}/resume", response_model=AutopayMandateDetailOut)
def resume_autopay_mandate(
    mandate_id: uuid.UUID,
    ctx: Manager,
    db: TenantDB,
    expected: IfMatch,
    response: Response,
) -> AutopayMandateDetailOut:
    """Resume a mandate the school paused (``fee.manage``; audited). 409
    ``autopay_paused_by_payer`` when the parent paused it in their UPI app."""
    out = service.resume_autopay(db, ctx, mandate_id, expected_version=expected)
    response.headers["ETag"] = etag(out.version)
    return out


@router.post("/fees/autopay/mandates/{mandate_id}/cancel", response_model=AutopayMandateDetailOut)
def cancel_autopay_mandate(
    *,
    mandate_id: uuid.UUID,
    ctx: Manager,
    db: TenantDB,
    body: AutopayCancelIn,
    expected: IfMatch,
    response: Response,
) -> AutopayMandateDetailOut:
    """Cancel a live mandate at the provider with a reason (``fee.manage``; audited). 502
    ``autopay_cancel_failed`` when the provider did not accept it (nothing changes)."""
    out = service.cancel_autopay(db, ctx, mandate_id, body, expected_version=expected)
    response.headers["ETag"] = etag(out.version)
    return out


# --- a fee account (FR-FEE-182) -------------------------------------------------------------------


@router.get("/fees/accounts/{account_id}/autopay", response_model=AutopayAccountOut)
def get_account_autopay(account_id: uuid.UUID, ctx: Reader, db: TenantDB) -> AutopayAccountOut:
    """The fee account's Autopay box: whether a parent link may be made and the newest
    mandate."""
    return service.account_autopay(db, ctx, account_id)


@router.post(
    "/fees/accounts/{account_id}/autopay/invite",
    response_model=AutopayInviteOut,
    status_code=201,
)
def invite_autopay(
    account_id: uuid.UUID,
    ctx: Collector,
    db: TenantDB,
    body: AutopayInviteIn,
    response: Response,
) -> AutopayInviteOut:
    """A 7-day UPI Autopay link for one guardian of the child, shown **once** (``Cache-Control:
    no-store``) for the office to hand over (``fee.collect``; audited without the link). 409
    ``autopay_off``, ``autopay_mandate_exists``; 422 guardian not linked to the child."""
    response.headers.update(_NO_STORE)
    return service.invite_autopay(db, ctx, account_id, body)
