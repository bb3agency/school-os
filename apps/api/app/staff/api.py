"""Staff register routes (docs/09 "Staff register"; ADR-0067; FR-STF-001..FR-STF-040).

Every route declares one of ``staff.read``, ``staff.manage``, ``staff.safety.read`` or
``staff.safety.manage``, school-wide. While the school's switch ``staff_register_enabled`` is
off every route answers 404 ``module_hidden``. Writes to an existing row take ``If-Match``;
creating takes ``Idempotency-Key``. Another school's row is 404 (RLS). No personal data in
URLs: only ids.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Response

from app.authz.context import UserContext
from app.authz.dependencies import TenantDB, require
from app.authz.http import IdempotencyDep, IfMatch, etag
from app.staff import service
from app.staff.schemas import (
    StaffAttendanceWrite,
    StaffMemberWrite,
    StaffRecordOut,
    StaffRegisterOut,
    StaffSafetyOverviewOut,
    StaffTrainingCreate,
    StaffTrainingDetailOut,
    StaffTrainingsOut,
    StaffVerificationCreate,
    StaffVerificationOut,
    StaffVerificationsOut,
    StaffVerificationWrite,
)

router = APIRouter(prefix="/api/v1/staff-register", tags=["staff"])

Reader = Annotated[UserContext, Depends(require(service.READ, scope="school"))]
Manager = Annotated[UserContext, Depends(require(service.MANAGE, scope="school"))]
SafetyReader = Annotated[UserContext, Depends(require(service.SAFETY_READ, scope="school"))]
SafetyManager = Annotated[UserContext, Depends(require(service.SAFETY_MANAGE, scope="school"))]


def _etag[M: (StaffRecordOut, StaffVerificationOut, StaffTrainingDetailOut)](
    response: Response, item: M
) -> M:
    response.headers["ETag"] = etag(item.version)
    return item


# --- people -------------------------------------------------------------------------------------


@router.get("", response_model=StaffRegisterOut)
def list_register(ctx: Reader, db: TenantDB) -> StaffRegisterOut:
    """The staff register: everyone who works at the school, with or without a login, working
    people first (``staff.read``). Phones show their last four digits; the safety state only for
    holders of ``staff.safety.read``. Errors: 404 ``module_hidden``."""
    return service.register(db, ctx)


@router.post("", response_model=StaffRecordOut, status_code=201)
def add_member(
    ctx: Manager, db: TenantDB, body: StaffMemberWrite, idem: IdempotencyDep
) -> Response:
    """Add a person (``staff.manage``; ``Idempotency-Key``). Errors: 404 ``module_hidden``; 422
    ``invalid_phone``, ``left_before_joining``, ``date_of_birth_out_of_range``,
    ``date_too_far_ahead``, ``unknown_code``, ``login_not_active``, ``login_already_linked``,
    ``aadhaar_full_number_rejected``. Audited ``staff.member.added``."""
    return idem.run(
        db,
        body,
        lambda: service.add_member(db, ctx, body),
        status_code=201,
        headers=lambda item: {"ETag": etag(item.version)},
    )


@router.get("/safety", response_model=StaffSafetyOverviewOut)
def safety_overview(ctx: SafetyReader, db: TenantDB) -> StaffSafetyOverviewOut:
    """Every working person's required checks (police verification and psychometric evaluation
    by default), the worst first, and who works with children without a current clear result
    (``staff.safety.read``; restricted). Audited ``staff.safety.viewed``."""
    return service.safety_overview(db, ctx)


@router.get("/trainings", response_model=StaffTrainingsOut)
def list_trainings(ctx: Reader, db: TenantDB) -> StaffTrainingsOut:
    """The staff training log, newest first (at most 200; ``staff.read``)."""
    return service.trainings(db, ctx)


@router.post("/trainings", response_model=StaffTrainingDetailOut, status_code=201)
def record_training(
    ctx: Manager, db: TenantDB, body: StaffTrainingCreate, idem: IdempotencyDep
) -> Response:
    """Log a training with who attended from the register (``staff.manage``;
    ``Idempotency-Key``). Errors: 422 ``unknown_topic``, ``topic_label_required``,
    ``topic_label_not_allowed``, ``policy_required``, ``policy_not_allowed``,
    ``policy_not_found``, ``held_in_future``, ``staff_not_found``, ``document_not_found``,
    ``aadhaar_full_number_rejected``. Audited ``staff.training.recorded``."""
    return idem.run(
        db,
        body,
        lambda: service.record_training(db, ctx, body),
        status_code=201,
        headers=lambda item: {"ETag": etag(item.version)},
    )


@router.get("/trainings/{training_id}", response_model=StaffTrainingDetailOut)
def get_training(
    ctx: Reader, db: TenantDB, training_id: uuid.UUID, response: Response
) -> StaffTrainingDetailOut:
    """One training with who attended (``staff.read``). ``ETag`` for ``If-Match``."""
    return _etag(response, service.get_training(db, ctx, training_id))


@router.put("/trainings/{training_id}/attendance", response_model=StaffTrainingDetailOut)
def set_attendance(
    *,
    ctx: Manager,
    db: TenantDB,
    training_id: uuid.UUID,
    body: StaffAttendanceWrite,
    version: IfMatch,
    response: Response,
) -> StaffTrainingDetailOut:
    """Tick who attended (the full list replaces the previous one; ``staff.manage``;
    ``If-Match``). Errors: 404, 409 ``training_removed``, 412, 422 ``staff_not_found``."""
    return _etag(
        response,
        service.set_attendance(db, ctx, training_id, body, expected_version=version),
    )


@router.post("/trainings/{training_id}/remove", response_model=StaffTrainingDetailOut)
def remove_training(
    ctx: Manager, db: TenantDB, training_id: uuid.UUID, version: IfMatch, response: Response
) -> StaffTrainingDetailOut:
    """Remove a training logged by mistake (kept as removed, no longer counted;
    ``staff.manage``; ``If-Match``). Errors: 404, 409 ``training_removed``, 412."""
    return _etag(response, service.remove_training(db, ctx, training_id, expected_version=version))


@router.put("/verifications/{verification_id}", response_model=StaffVerificationOut)
def update_verification(
    *,
    ctx: SafetyManager,
    db: TenantDB,
    verification_id: uuid.UUID,
    body: StaffVerificationWrite,
    version: IfMatch,
    response: Response,
) -> StaffVerificationOut:
    """Record the result of a verification or correct it (every field; ``staff.safety.manage``;
    ``If-Match``). Errors: 404, 412, 422 as when recording. Audited
    ``staff.verification.updated``."""
    return _etag(
        response,
        service.update_verification(db, ctx, verification_id, body, expected_version=version),
    )


@router.get("/{staff_id}", response_model=StaffRecordOut)
def get_member(
    ctx: Reader, db: TenantDB, staff_id: uuid.UUID, response: Response
) -> StaffRecordOut:
    """One person (``staff.read``). Holders of ``staff.manage`` also see the full phone (audited
    ``staff.contact_viewed``). ``ETag`` for ``If-Match``."""
    return _etag(response, service.get_member(db, ctx, staff_id))


@router.put("/{staff_id}", response_model=StaffRecordOut)
def update_member(
    *,
    ctx: Manager,
    db: TenantDB,
    staff_id: uuid.UUID,
    body: StaffMemberWrite,
    version: IfMatch,
    response: Response,
) -> StaffRecordOut:
    """Correct a person (every field; an omitted ``phone`` keeps the number; ``staff.manage``;
    ``If-Match``). Set ``left_on`` when they leave. Errors: 404, 412, 422 as when adding."""
    return _etag(response, service.update_member(db, ctx, staff_id, body, expected_version=version))


@router.get("/{staff_id}/verifications", response_model=StaffVerificationsOut)
def list_verifications(
    ctx: SafetyReader, db: TenantDB, staff_id: uuid.UUID
) -> StaffVerificationsOut:
    """One person's verifications, newest first (``staff.safety.read``; restricted). Audited
    ``staff.safety.viewed``."""
    return service.verifications(db, ctx, staff_id)


@router.post("/{staff_id}/verifications", response_model=StaffVerificationOut, status_code=201)
def record_verification(
    ctx: SafetyManager,
    db: TenantDB,
    staff_id: uuid.UUID,
    body: StaffVerificationCreate,
    idem: IdempotencyDep,
) -> Response:
    """Record a police or character verification, psychometric evaluation or reference:
    dates, the issuing station or agency, the result (``pending``, ``clear``, ``adverse``;
    never the report's content), optional evidence and the re-verification date
    (``staff.safety.manage``; ``Idempotency-Key``). Errors: 404; 422
    ``received_on_required``, ``date_in_future``, ``received_before_requested``,
    ``valid_until_before_received``, ``issuer_too_short``, ``document_not_found``,
    ``aadhaar_full_number_rejected``. Audited ``staff.verification.recorded``."""
    return idem.run(
        db,
        body,
        lambda: service.record_verification(db, ctx, staff_id, body),
        status_code=201,
        headers=lambda item: {"ETag": etag(item.version)},
    )
