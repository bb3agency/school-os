"""Exam schedule, rooms, seating plans, hall tickets and invigilation routes (docs/09 "Exam
schedule and seating"; ADR-0074; FR-EXM-001..FR-EXM-050).

Planning declares ``exam.schedule.manage`` school-wide (principal, office admin, exam
coordinator). Reading the schedule, the rooms, printing a section's hall tickets and seeing your
own duties declare ``exam.schedule.read`` (class teachers: their classes and sections; the
service answers 404 for a section outside the caller's reach). Seating plans, door lists and
the duty chart list many sections and declare ``exam.schedule.read`` school-wide. Writes to an
existing plan or room take ``If-Match``; creating a room or a plan accepts ``Idempotency-Key``.
The hall-ticket PDF routes live in ``app.exports.hall_tickets_api``. The print views are
self-contained A4 pages with their own Content-Security-Policy (one hashed style block). Hall
tickets never check fees (owner decision D16).
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Response
from fastapi.responses import HTMLResponse

from app.academics import exam_schedule as service
from app.academics.exam_pages import STYLE_CSP
from app.academics.exam_schemas import (
    DutiesWrite,
    ExamScheduleOut,
    InvigilatorsOut,
    MyDutiesOut,
    PlanUnlockIn,
    RoomIn,
    RoomOut,
    RoomsOut,
    RoomUpdate,
    ScheduleWrite,
    SeatingPlanCreate,
    SeatingPlanOut,
    SeatMoveIn,
)
from app.authz.context import UserContext
from app.authz.dependencies import TenantDB, require
from app.authz.http import IdempotencyDep, IfMatch, etag

router = APIRouter(prefix="/api/v1", tags=["exam schedule and seating"])

Reader = Annotated[UserContext, Depends(require(service.READ))]
SchoolReader = Annotated[UserContext, Depends(require(service.READ, scope="school"))]
Manager = Annotated[UserContext, Depends(require(service.MANAGE, scope="school"))]

PLAN = "/seating-plans/{seating_plan_id}"
_PAGE: dict[int | str, dict[str, Any]] = {
    200: {"content": {"text/html": {}}, "description": "A4 print page (no scripts)"}
}


def _page(body: str, filename: str) -> HTMLResponse:
    return HTMLResponse(
        body,
        headers={
            "Cache-Control": "no-store",
            "Content-Security-Policy": STYLE_CSP,
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": f'inline; filename="{filename}"',
        },
    )


def _plan(response: Response, out: SeatingPlanOut) -> SeatingPlanOut:
    response.headers["ETag"] = etag(out.version)
    return out


# --- schedule -------------------------------------------------------------------------------------


@router.get("/exams/{exam_id}/schedule", response_model=ExamScheduleOut)
def get_schedule(ctx: Reader, db: TenantDB, exam_id: uuid.UUID) -> ExamScheduleOut:
    """The exam's papers (date, session, window per class and subject) of the classes you
    reach, with clash and holiday warnings, the sessions and their seating plans
    (``exam.schedule.read``). 404 for another school's exam."""
    return service.get_schedule(db, ctx, exam_id)


@router.put("/exams/{exam_id}/schedule", response_model=ExamScheduleOut)
def save_schedule(
    ctx: Manager, db: TenantDB, exam_id: uuid.UUID, body: ScheduleWrite
) -> ExamScheduleOut:
    """Save the whole schedule (``exam.schedule.manage``): papers with an ``id`` are updated
    (their ``expected_version``), new ones added, those left out removed. Send the
    ``schedule_version`` read as ``expected_schedule_version``: then nobody's newer paper is lost
    (412). Clashes and holidays
    are warnings. Errors: 409 ``seating_plan_locked``; 412 ``schedule_changed``; 422
    ``class_not_found``, ``subject_not_in_catalogue``, ``duplicate_paper``, ``invalid_window``,
    ``entry_not_found``, ``class_changed``, ``too_many``. Audited."""
    return service.save_schedule(db, ctx, exam_id, body)


# --- rooms ----------------------------------------------------------------------------------------


@router.get("/exam-rooms", response_model=RoomsOut)
def list_rooms(ctx: Reader, db: TenantDB) -> RoomsOut:
    """The school's exam rooms with their bench grid and seats (``exam.schedule.read``)."""
    return service.list_rooms(db, ctx)


@router.post("/exam-rooms", response_model=RoomOut, status_code=201)
def create_room(ctx: Manager, db: TenantDB, body: RoomIn, idem: IdempotencyDep) -> Response:
    """Add a room: name, bench rows, benches per row, seats per bench
    (``exam.schedule.manage``; ``Idempotency-Key``). Errors: 409 ``room_name_taken``; 422
    ``too_many``. Audited."""
    return idem.run(
        db,
        body,
        lambda: service.create_room(db, ctx, body),
        status_code=201,
        headers=lambda item: {"ETag": etag(item.version)},
    )


@router.put("/exam-rooms/{room_id}", response_model=RoomOut)
def update_room(
    *,
    ctx: Manager,
    db: TenantDB,
    room_id: uuid.UUID,
    body: RoomUpdate,
    version: IfMatch,
    response: Response,
) -> RoomOut:
    """Change or archive a room (``exam.schedule.manage``; ``If-Match``). Plans already made
    keep their grid. Errors: 409 ``room_name_taken``; 412. Audited."""
    out = service.update_room(db, ctx, room_id, body, expected_version=version)
    response.headers["ETag"] = etag(out.version)
    return out


# --- seating plans --------------------------------------------------------------------------------


@router.post("/exams/{exam_id}/seating-plans", response_model=SeatingPlanOut, status_code=201)
def create_plan(
    ctx: Manager, db: TenantDB, exam_id: uuid.UUID, body: SeatingPlanCreate, idem: IdempotencyDep
) -> Response:
    """Make (or remake, while a draft) a session's seating plan: every student of the classes
    with a paper in the session, classes interleaved so neighbours differ where possible
    (``interleave-v1``, ADR-0074; ``exam.schedule.manage``). Errors: 409
    ``seating_plan_locked``; 422 ``session_not_scheduled``, ``room_not_found``,
    ``room_archived``, ``duplicate_room``, ``no_students``, ``too_many_students``,
    ``not_enough_seats``. Accepts ``Idempotency-Key``. Audited."""
    return idem.run(
        db,
        body,
        lambda: service.create_plan(db, ctx, exam_id, body),
        status_code=201,
        headers=lambda item: {"ETag": etag(item.version)},
    )


@router.get(PLAN, response_model=SeatingPlanOut)
def get_plan(
    ctx: SchoolReader, db: TenantDB, seating_plan_id: uuid.UUID, response: Response
) -> SeatingPlanOut:
    """A seating plan with its rooms, seats and invigilators (``exam.schedule.read``,
    school-wide). ``ETag`` for ``If-Match``."""
    return _plan(response, service.get_plan(db, ctx, seating_plan_id))


@router.post(PLAN + "/seat-moves", response_model=SeatingPlanOut)
def move_seat(
    *,
    ctx: Manager,
    db: TenantDB,
    seating_plan_id: uuid.UUID,
    body: SeatMoveIn,
    version: IfMatch,
    response: Response,
) -> SeatingPlanOut:
    """Move a student to another seat; a student already there swaps
    (``exam.schedule.manage``; ``If-Match``). Errors: 409 ``seating_plan_locked``; 412; 422
    ``student_not_seated``, ``seat_not_in_room``. Audited."""
    return _plan(
        response, service.move_seat(db, ctx, seating_plan_id, body, expected_version=version)
    )


@router.post(PLAN + "/lock", response_model=SeatingPlanOut)
def lock_plan(
    ctx: Manager, db: TenantDB, seating_plan_id: uuid.UUID, version: IfMatch, response: Response
) -> SeatingPlanOut:
    """Lock the plan for printing (``exam.schedule.manage``; ``If-Match``); a locked plan is
    answered as it is. Audited."""
    return _plan(response, service.lock_plan(db, ctx, seating_plan_id, expected_version=version))


@router.post(PLAN + "/unlock", response_model=SeatingPlanOut)
def unlock_plan(
    *,
    ctx: Manager,
    db: TenantDB,
    seating_plan_id: uuid.UUID,
    body: PlanUnlockIn,
    version: IfMatch,
    response: Response,
) -> SeatingPlanOut:
    """Unlock a printed plan with a reason (``exam.schedule.manage``; ``If-Match``). Errors:
    409 ``seating_plan_not_locked``; 412; 422 ``reason_too_short``. Audited (reason length)."""
    return _plan(
        response, service.unlock_plan(db, ctx, seating_plan_id, body, expected_version=version)
    )


@router.put(PLAN + "/invigilators", response_model=SeatingPlanOut)
def set_duties(
    *,
    ctx: Manager,
    db: TenantDB,
    seating_plan_id: uuid.UUID,
    body: DutiesWrite,
    version: IfMatch,
    response: Response,
) -> SeatingPlanOut:
    """Put staff on duty per room (``exam.schedule.manage``; ``If-Match``); one room per person
    per session. Errors: 412; 422 ``room_not_in_plan``, ``invigilator_not_eligible``,
    ``invigilator_twice``, ``too_many``. Audited."""
    return _plan(
        response, service.set_duties(db, ctx, seating_plan_id, body, expected_version=version)
    )


@router.get("/exam-invigilators", response_model=InvigilatorsOut)
def invigilators(ctx: Manager, db: TenantDB) -> InvigilatorsOut:
    """Staff who can be put on invigilation duty (``exam.schedule.manage``)."""
    return service.invigilators(db, ctx)


@router.get("/invigilation-duties/mine", response_model=MyDutiesOut)
def my_duties(ctx: Reader, db: TenantDB) -> MyDutiesOut:
    """Your own invigilation duties (``exam.schedule.read``)."""
    return service.my_duties(db, ctx)


# --- prints ---------------------------------------------------------------------------------------


@router.get(PLAN + "/door-lists/print", response_class=HTMLResponse, responses=_PAGE)
def door_lists(ctx: SchoolReader, db: TenantDB, seating_plan_id: uuid.UUID) -> HTMLResponse:
    """Per-room door lists with the seat map (``exam.schedule.read``, school-wide). 409
    ``seating_plan_not_locked``. Audited."""
    return _page(service.door_lists_page(db, ctx, seating_plan_id), "door-lists.html")


@router.get("/exams/{exam_id}/duty-chart/print", response_class=HTMLResponse, responses=_PAGE)
def duty_chart(ctx: SchoolReader, db: TenantDB, exam_id: uuid.UUID) -> HTMLResponse:
    """The exam's invigilation duty chart (``exam.schedule.read``, school-wide). Audited."""
    return _page(service.duty_chart_page(db, ctx, exam_id), "duty-chart.html")


@router.get(
    "/exams/{exam_id}/sections/{section_id}/hall-tickets/print",
    response_class=HTMLResponse,
    responses=_PAGE,
)
def hall_tickets(
    ctx: Reader, db: TenantDB, exam_id: uuid.UUID, section_id: uuid.UUID
) -> HTMLResponse:
    """The section's hall tickets, one A4 page per student (``exam.schedule.read`` in the
    section's scope). Never checks fees (D16). 422 ``too_many_students``. Audited."""
    return _page(service.hall_tickets_page(db, ctx, exam_id, section_id), "hall-tickets.html")
