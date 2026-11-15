"""Student wellbeing referral register routes (docs/09 "Student wellbeing referrals"; ADR-0062;
FR-WEL-031..FR-WEL-040).

Every route declares ``require(wellbeing.referral.manage)``, school-wide. The service adds the
switch (404 ``module_hidden`` while off) and the designation (403
``not_designated_counsellor`` for a holder who is neither the principal nor the designated
counsellor). Writes to an existing row take ``If-Match``; recording one accepts
``Idempotency-Key``. Another school's referral is 404 (RLS). No personal data in URLs: a
student filter is an id. Every view is audited.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response

from app.authz.context import UserContext
from app.authz.dependencies import TenantDB, require
from app.authz.http import IdempotencyDep, IfMatch, etag
from app.wellbeing import service
from app.wellbeing.schemas import (
    ReferralCreate,
    ReferralOut,
    ReferralSettingsOut,
    ReferralSettingsUpdate,
    ReferralsOut,
    ReferralUpdate,
)

router = APIRouter(prefix="/api/v1/wellbeing", tags=["wellbeing"])

Keeper = Annotated[UserContext, Depends(require(service.MANAGE, scope="school"))]


def _etag[M: (ReferralOut, ReferralSettingsOut)](response: Response, item: M) -> M:
    response.headers["ETag"] = etag(item.version)
    return item


@router.get("/referral-settings", response_model=ReferralSettingsOut)
def get_settings(ctx: Keeper, db: TenantDB, response: Response) -> ReferralSettingsOut:
    """Whether the register is on for this school and who the designated counsellor is
    (permission ``wellbeing.referral.manage``). ``ETag`` for ``If-Match``."""
    return _etag(response, service.get_settings(db, ctx))


@router.put("/referral-settings", response_model=ReferralSettingsOut)
def put_settings(
    ctx: Keeper, db: TenantDB, body: ReferralSettingsUpdate, version: IfMatch, response: Response
) -> ReferralSettingsOut:
    """Switch the register on or off and designate the counsellor (the principal only, with a
    recent MFA sign-in; ``If-Match``, ``W/"0"`` before the first save). Errors: 403
    ``principal_only``, 412 stale, 422 ``counsellor_not_active``, 428 ``step_up_required``."""
    return _etag(response, service.update_settings(db, ctx, body, expected_version=version))


@router.get("/referrals", response_model=ReferralsOut)
def list_referrals(
    ctx: Keeper,
    db: TenantDB,
    open_only: Annotated[bool, Query()] = False,
    student_id: Annotated[uuid.UUID | None, Query()] = None,
) -> ReferralsOut:
    """The referral register, newest first (at most 200), optionally open ones or one
    student's. Errors: 403 ``not_designated_counsellor``, 404 ``module_hidden``. Audited
    ``wellbeing.referral.viewed``."""
    return service.list_referrals(db, ctx, open_only=open_only, student_id=student_id)


@router.post("/referrals", response_model=ReferralOut, status_code=201)
def create_referral(
    ctx: Keeper, db: TenantDB, body: ReferralCreate, idem: IdempotencyDep
) -> Response:
    """Record that a student was referred to a service (date, service, follow-up date and at
    most a 200-character note; never a diagnosis). Errors: 403, 404 (``module_hidden``, or a
    student outside your reach), 422 ``service_not_found``, ``referred_in_future``,
    ``follow_up_before_referral``, ``note_too_long``, ``aadhaar_full_number_rejected``. Accepts
    ``Idempotency-Key``."""
    return idem.run(
        db,
        body,
        lambda: service.create_referral(db, ctx, body),
        headers=lambda item: {"ETag": etag(item.version)},
    )


@router.get("/referrals/{referral_id}", response_model=ReferralOut)
def get_referral(
    ctx: Keeper, db: TenantDB, referral_id: uuid.UUID, response: Response
) -> ReferralOut:
    """One referral. Errors: 403, 404. Audited ``wellbeing.referral.viewed``."""
    return _etag(response, service.get_referral(db, ctx, referral_id))


@router.put("/referrals/{referral_id}", response_model=ReferralOut)
def put_referral(
    *,
    ctx: Keeper,
    db: TenantDB,
    referral_id: uuid.UUID,
    body: ReferralUpdate,
    version: IfMatch,
    response: Response,
) -> ReferralOut:
    """Record a follow-up (status, follow-up date, note) or close the referral (``If-Match``).
    Errors: 403, 404, 409 ``referral_closed``, 412 stale, 422 as when recording."""
    return _etag(
        response, service.update_referral(db, ctx, referral_id, body, expected_version=version)
    )
