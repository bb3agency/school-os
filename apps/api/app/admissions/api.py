"""Admissions desk routes (docs/09 "Admissions"; ADR-0061; FR-ENQ-001..FR-ENQ-040).

Reads declare ``require(admissions.read)``, writes ``require(admissions.manage)``, admitting
``require(admissions.admit)`` and the reports ``require(admissions.reports)``, all school-wide.
Writes to an existing enquiry take ``If-Match``; recording one and admitting accept
``Idempotency-Key``. Another school's enquiry is 404 (RLS). While the school's switch
``admissions_enabled`` is off every route answers 404 ``module_hidden``. Names and phone numbers
travel in bodies only, never in URLs (SEC-008).
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response

from app.admissions import service
from app.admissions.schemas import (
    AdmitIn,
    AdmitOut,
    AdmitPreviewOut,
    CallLogIn,
    DuplicateCheckIn,
    DuplicateCheckOut,
    DuplicateIn,
    EnquiryCreate,
    EnquiryDetailOut,
    EnquiryPage,
    EnquirySearchIn,
    EnquiryUpdate,
    OverviewOut,
    ReportOut,
    StageIn,
)
from app.authz.context import UserContext
from app.authz.dependencies import TenantDB, require
from app.authz.http import IdempotencyDep, IfMatch, etag

router = APIRouter(prefix="/api/v1/admissions", tags=["admissions"])

Reader = Annotated[UserContext, Depends(require(service.READ, scope="school"))]
Manager = Annotated[UserContext, Depends(require(service.MANAGE, scope="school"))]
Admitter = Annotated[UserContext, Depends(require(service.ADMIT, scope="school"))]
Reporter = Annotated[UserContext, Depends(require(service.REPORTS, scope="school"))]
YearQuery = Annotated[uuid.UUID | None, Query(description="Default: the current year.")]


def _etag(response: Response, item: EnquiryDetailOut) -> EnquiryDetailOut:
    response.headers["ETag"] = etag(item.version)
    return item


@router.get("/overview", response_model=OverviewOut)
def get_overview(ctx: Reader, db: TenantDB, academic_year_id: YearQuery = None) -> OverviewOut:
    """The desk's header: years, seats per class (capacity from the school setting
    ``admission_seats``, placed, admitted, remaining), counts per stage, follow-ups due today
    and overdue, the staff enquiries can be assigned to (``admissions.manage`` only) and whether
    WhatsApp and fees are on. Permission ``admissions.read``."""
    return service.overview(db, ctx, academic_year_id)


@router.post("/enquiries/search", response_model=EnquiryPage)
def search_enquiries(ctx: Reader, db: TenantDB, body: EnquirySearchIn) -> EnquiryPage:
    """The enquiry register, filtered by year, class, stage, source, assignee, follow-up due
    (today, overdue), part of the child's first name or the phone (in the body). Follow-ups due
    first, then newest. ``limit`` ≤ 200, ``cursor`` from ``next_cursor``. Permission
    ``admissions.read``."""
    return service.search(db, ctx, body)


@router.post("/enquiries/duplicates/search", response_model=DuplicateCheckOut)
def check_duplicates(ctx: Manager, db: TenantDB, body: DuplicateCheckIn) -> DuplicateCheckOut:
    """Before saving: enquiries that look like the same child (same phone, or a similar first
    name for the same class and year) and current parents with this phone (a sibling
    suggestion). Nothing is merged. Permission ``admissions.manage``."""
    return service.check_duplicates(db, ctx, body)


@router.post("/enquiries", response_model=EnquiryDetailOut, status_code=201)
def create_enquiry(
    ctx: Manager, db: TenantDB, body: EnquiryCreate, idem: IdempotencyDep
) -> Response:
    """Record an enquiry (permission ``admissions.manage``). The answer carries look-alike
    enquiries and sibling suggestions for the office to check. Errors (422):
    ``academic_year_id``/``class_id`` ``not_found``, ``invalid_phone``,
    ``whatsapp_needs_phone``, ``not_assignable``, ``sibling_guardian_id`` ``not_found``,
    ``aadhaar_full_number_rejected``. Accepts ``Idempotency-Key`` (a repeat answers the enquiry
    as it is now)."""
    return idem.run(
        db,
        body,
        lambda: service.create(db, ctx, body),
        headers=lambda item: {
            "Location": f"/api/v1/admissions/enquiries/{item.id}",
            "ETag": etag(item.version),
        },
        refetch=lambda enquiry_id: service.get_detail(db, ctx, enquiry_id),
    )


@router.get("/enquiries/{enquiry_id}", response_model=EnquiryDetailOut)
def get_enquiry(
    ctx: Reader, db: TenantDB, enquiry_id: uuid.UUID, response: Response
) -> EnquiryDetailOut:
    """One enquiry with the guardian's phone, notes, timeline, look-alikes and sibling
    suggestion (permission ``admissions.read``). ``ETag`` for ``If-Match``."""
    return _etag(response, service.get_detail(db, ctx, enquiry_id))


@router.put("/enquiries/{enquiry_id}", response_model=EnquiryDetailOut)
def update_enquiry(
    *,
    ctx: Manager,
    db: TenantDB,
    enquiry_id: uuid.UUID,
    body: EnquiryUpdate,
    version: IfMatch,
    response: Response,
) -> EnquiryDetailOut:
    """Correct an enquiry, assign it or set its follow-up date (all fields; permission
    ``admissions.manage``, ``If-Match``). A changed phone needs the WhatsApp agreement again.
    Errors: 409 ``enquiry_admitted``, 412 stale ``If-Match``, 422 as when recording."""
    return _etag(response, service.update(db, ctx, enquiry_id, body, expected_version=version))


@router.post("/enquiries/{enquiry_id}:stage", response_model=EnquiryDetailOut)
def move_stage(
    *,
    ctx: Manager,
    db: TenantDB,
    enquiry_id: uuid.UUID,
    body: StageIn,
    version: IfMatch,
    response: Response,
) -> EnquiryDetailOut:
    """Move the enquiry to another stage (permission ``admissions.manage``, ``If-Match``);
    admitted only through ``:admit``. Errors: 409 ``enquiry_admitted``, 412, 422
    ``appointment_required``, ``lost_reason_required``, ``lost_reason_not_allowed``."""
    return _etag(response, service.move_stage(db, ctx, enquiry_id, body, expected_version=version))


@router.post("/enquiries/{enquiry_id}:log-call", response_model=EnquiryDetailOut)
def log_call(
    *,
    ctx: Manager,
    db: TenantDB,
    enquiry_id: uuid.UUID,
    body: CallLogIn,
    version: IfMatch,
    response: Response,
) -> EnquiryDetailOut:
    """Log a call outcome and the next follow-up date (permission ``admissions.manage``,
    ``If-Match``). Errors: 409 ``enquiry_admitted``, 412."""
    return _etag(response, service.log_call(db, ctx, enquiry_id, body, expected_version=version))


@router.post("/enquiries/{enquiry_id}:mark-duplicate", response_model=EnquiryDetailOut)
def mark_duplicate(
    *,
    ctx: Manager,
    db: TenantDB,
    enquiry_id: uuid.UUID,
    body: DuplicateIn,
    version: IfMatch,
    response: Response,
) -> EnquiryDetailOut:
    """Close the enquiry as a duplicate of another (nothing is merged; permission
    ``admissions.manage``, ``If-Match``). Errors: 409 ``enquiry_admitted``, 412, 422
    ``duplicate_of`` ``not_found`` / ``same_enquiry`` / ``duplicate_loop``."""
    return _etag(
        response, service.mark_duplicate(db, ctx, enquiry_id, body, expected_version=version)
    )


@router.post("/enquiries/{enquiry_id}:send-confirmation", response_model=EnquiryDetailOut)
def send_confirmation(
    ctx: Manager, db: TenantDB, enquiry_id: uuid.UUID, version: IfMatch, response: Response
) -> EnquiryDetailOut:
    """Send the WhatsApp appointment confirmation (utility template, the number the family
    agreed to; permission ``admissions.manage``, ``If-Match``). Errors (409):
    ``whatsapp_not_agreed``, ``no_appointment``, ``appointment_past``,
    ``messaging_not_connected``, ``confirmation_already_sent``, ``enquiry_admitted``,
    ``enquiry_closed``; 412."""
    return _etag(response, service.send_confirmation(db, ctx, enquiry_id, expected_version=version))


@router.get("/enquiries/{enquiry_id}/admit-preview", response_model=AdmitPreviewOut)
def admit_preview(ctx: Admitter, db: TenantDB, enquiry_id: uuid.UUID) -> AdmitPreviewOut:
    """What the admit form needs: the proposed admission register number, the sections of the
    class and year sought, the confirmed sibling, seats remaining and, with fees on, the class's
    fee plans (permission ``admissions.admit``)."""
    return service.admit_preview(db, ctx, enquiry_id)


@router.post("/enquiries/{enquiry_id}:admit", response_model=AdmitOut, status_code=201)
def admit(
    *,
    ctx: Admitter,
    db: TenantDB,
    enquiry_id: uuid.UUID,
    body: AdmitIn,
    version: IfMatch,
    idem: IdempotencyDep,
) -> Response:
    """Admit the enquiry: create the student (admission register values, recorded unverified;
    BR-01) and guardian (or link the confirmed sibling's), the father, mother and other guardian
    named on the form (optional; FR-ENQ-041), and with ``fee`` the admission fee
    receipt (permission ``admissions.admit``; also ``student.create`` for the whole school,
    ``student.update_nonidentity`` and, for the fee, ``fee.collect``; ``If-Match``; accepts
    ``Idempotency-Key``). Errors: 403 ``student_create_required`` / ``fee_collect_required``;
    409 ``enquiry_admitted``, ``enquiry_closed``, ``duplicate_admission_no``; 412; 422."""
    return idem.run(
        db,
        body,
        lambda: service.admit(db, ctx, enquiry_id, body, expected_version=version),
        headers=lambda item: {"Location": f"/api/v1/students/{item.student_id}"},
    )


@router.get("/reports", response_model=ReportOut)
def get_report(ctx: Reporter, db: TenantDB, academic_year_id: YearQuery = None) -> ReportOut:
    """Counts for the owner and principal: by source (with conversion), stage, class and week,
    lost reasons, follow-ups due today and overdue; the overdue enquiries by name only for
    holders of ``admissions.read``. Nothing to download. Permission ``admissions.reports``."""
    return service.report(db, ctx, academic_year_id)
