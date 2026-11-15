"""Parent-teacher meeting routes (docs/09 "Parent-teacher meetings"; FR-PTM-001..FR-PTM-030).

Planning a meeting and its slots declares ``ptm.manage`` school-wide (principal, office admin);
ticking attendance declares ``ptm.attendance`` and reading ``ptm.read`` (class teachers: their
sections; the service checks the section per object and answers 404 outside it). Changing a
meeting takes ``If-Match``; creating takes ``Idempotency-Key``. The WhatsApp invitation routes
live in ``app.messaging.sends.api`` (``message.send``).
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Response

from app.authz.context import UserContext
from app.authz.dependencies import TenantDB, require
from app.authz.http import IdempotencyDep, IfMatch, etag
from app.ptm import service
from app.ptm.schemas import (
    PtmAttendanceWrite,
    PtmEventOut,
    PtmEventsOut,
    PtmEventUpdate,
    PtmEventWrite,
    PtmPackDownloadOut,
    PtmPackFileOut,
    PtmPackIn,
    PtmSectionOut,
    PtmSlotsGenerateIn,
    PtmSlotsWrite,
)

router = APIRouter(prefix="/api/v1", tags=["ptm"])

Reader = Annotated[UserContext, Depends(require(service.READ))]
Manager = Annotated[UserContext, Depends(require(service.MANAGE, scope="school"))]
Marker = Annotated[UserContext, Depends(require(service.ATTENDANCE))]

EVENT = "/ptm-events/{ptm_id}"
SECTION = EVENT + "/sections/{section_id}"


@router.get("/ptm-events", response_model=PtmEventsOut)
def list_events(ctx: Reader, db: TenantDB) -> PtmEventsOut:
    """Parent-teacher meetings of the current academic year, newest first, with the sections
    you reach and how many families have a slot and came (``ptm.read``)."""
    return service.list_events(db, ctx)


@router.post("/ptm-events", response_model=PtmEventOut, status_code=201)
def create_event(ctx: Manager, db: TenantDB, body: PtmEventWrite, idem: IdempotencyDep) -> Response:
    """Plan a meeting: title, report-card period, date, time window, slot length and sections
    (``ptm.manage``, school-wide; ``Idempotency-Key``). Errors: 409 ``no_current_year``; 422
    ``date_out_of_range``, ``invalid_window``, ``window_too_short``, ``invalid_period``,
    ``section_not_found``, ``too_many``. Audited."""
    return idem.run(
        db,
        body,
        lambda: service.create_event(db, ctx, body),
        status_code=201,
        headers=lambda item: {"ETag": etag(item.version)},
    )


@router.get(EVENT, response_model=PtmEventOut)
def get_event(ctx: Reader, db: TenantDB, ptm_id: uuid.UUID, response: Response) -> PtmEventOut:
    """One meeting with your sections and their counts (``ptm.read``). ``ETag`` for
    ``If-Match``. 404 when none of its sections is yours."""
    out = service.get_event(db, ctx, ptm_id)
    response.headers["ETag"] = etag(out.version)
    return out


@router.put(EVENT, response_model=PtmEventOut)
def update_event(
    *,
    ctx: Manager,
    db: TenantDB,
    ptm_id: uuid.UUID,
    body: PtmEventUpdate,
    version: IfMatch,
    response: Response,
) -> PtmEventOut:
    """Change or cancel a meeting (``ptm.manage``; ``If-Match``). A new window moves the slots
    onto the new times in the same order; removing a section deletes its slots. Errors: 409
    ``attendance_recorded``; 412 stale; 422 as when planning. Audited."""
    out = service.update_event(db, ctx, ptm_id, body, expected_version=version)
    response.headers["ETag"] = etag(out.version)
    return out


@router.get(SECTION, response_model=PtmSectionOut)
def get_section(
    ctx: Reader, db: TenantDB, ptm_id: uuid.UUID, section_id: uuid.UUID
) -> PtmSectionOut:
    """A section of the meeting: students in roll order with their guardians' names, slot time
    and whether the family came (``ptm.read`` in the section's scope; 404 outside it)."""
    return service.get_section(db, ctx, ptm_id, section_id)


@router.post(SECTION + "/slots", response_model=PtmSectionOut, status_code=201)
def generate_slots(
    *,
    ctx: Manager,
    db: TenantDB,
    ptm_id: uuid.UUID,
    section_id: uuid.UUID,
    body: PtmSlotsGenerateIn,
    idem: IdempotencyDep,
) -> Response:
    """Make slots: every student without one gets a time in roll order, spread over the window
    (``replace``: all students; ``ptm.manage``; ``Idempotency-Key``). Staff assign slots; parents
    never book. Errors: 409 ``ptm_cancelled``, ``attendance_recorded``; 422
    ``too_many_students``. Audited."""
    return idem.run(db, body, lambda: service.generate_slots(db, ctx, ptm_id, section_id, body))


@router.put(SECTION + "/slots", response_model=PtmSectionOut)
def assign_slots(
    *, ctx: Manager, db: TenantDB, ptm_id: uuid.UUID, section_id: uuid.UUID, body: PtmSlotsWrite
) -> PtmSectionOut:
    """Move families to other times of the window, all or nothing (``ptm.manage``; each entry's
    ``expected_version``). Errors: 409 ``ptm_cancelled``; 412 ``slots_changed``; 422
    ``not_in_section``, ``slot_not_in_window``. Audited."""
    return service.assign_slots(db, ctx, ptm_id, section_id, body)


@router.put(SECTION + "/attendance", response_model=PtmSectionOut)
def record_attendance(
    *, ctx: Marker, db: TenantDB, ptm_id: uuid.UUID, section_id: uuid.UUID, body: PtmAttendanceWrite
) -> PtmSectionOut:
    """Tick which families came, from the meeting day (``ptm.attendance`` in the section's
    scope). Errors: 409 ``ptm_cancelled``; 412 ``slots_changed``; 422 ``meeting_not_held``,
    ``no_slot``. Audited (counts)."""
    return service.record_attendance(db, ctx, ptm_id, section_id, body)


@router.post(SECTION + "/pack", response_model=PtmPackFileOut, status_code=202)
def request_pack(
    *,
    ctx: Reader,
    db: TenantDB,
    ptm_id: uuid.UUID,
    section_id: uuid.UUID,
    body: PtmPackIn,
    idem: IdempotencyDep,
) -> Response:
    """Make the section's PTM pack as one PDF: the PTM sheet, the attendance summary and the
    approved report cards of the meeting's period (``ptm.read`` in the section's scope; the
    cards need ``report_card.read``; ``Idempotency-Key``). Errors: 409 ``ptm_cancelled``; 422
    ``no_students``. Audited ``export.requested``."""
    return idem.run(
        db, body, lambda: service.request_pack(db, ctx, ptm_id, section_id, body), status_code=202
    )


@router.get("/ptm-pack-files/{export_id}", response_model=PtmPackFileOut)
def pack_state(ctx: Reader, db: TenantDB, export_id: uuid.UUID) -> PtmPackFileOut:
    """The pack PDF's state (``ptm.read`` for its section)."""
    return service.pack_state(db, ctx, export_id)


@router.get("/ptm-pack-files/{export_id}/download-url", response_model=PtmPackDownloadOut)
def pack_download(
    ctx: Reader, db: TenantDB, export_id: uuid.UUID, response: Response
) -> PtmPackDownloadOut:
    """A link (5 minutes) to the ready pack PDF (``ptm.read`` for its section). Errors: 409
    ``export_not_ready``, ``export_failed``, ``export_expired``. Audited."""
    response.headers["Cache-Control"] = "no-store"
    return service.pack_download(db, ctx, export_id)
