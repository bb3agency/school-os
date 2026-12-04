"""Database access for the exam schedule, rooms, seating plans and invigilation duties
(0134_exam_seating; ADR-0074; FR-EXM-001..FR-EXM-050).

Callers inside ``app.academics`` only. Every function runs in a ``core.db.tenant_session``: RLS
limits each statement to that school.
"""

from __future__ import annotations

import uuid
from collections.abc import Collection, Mapping, Sequence
from typing import Any, Final

from sqlalchemy import delete, insert, select, text, update
from sqlalchemy.orm import Session

from app.academics.exam_models import (
    ExamRoom,
    ExamScheduleEntry,
    InvigilationDuty,
    SeatAssignment,
    SeatingPlan,
    SeatingPlanRoom,
)
from app.academics.models import Exam
from app.core.record_tables import dump_table
from app.core.records import RecordTable

DUTIES_LIMIT: Final = 200
"""At most this many of a member's duties are read (the newest)."""

_FRESH = {"populate_existing": True}

# --- schedule -------------------------------------------------------------------------------------


def entries_of_exam(session: Session, exam_id: uuid.UUID) -> list[ExamScheduleEntry]:
    stmt = (
        select(ExamScheduleEntry)
        .where(ExamScheduleEntry.exam_id == exam_id)
        .order_by(
            ExamScheduleEntry.sits_on,
            ExamScheduleEntry.session.desc(),  # FN before AN
            ExamScheduleEntry.starts_at,
            ExamScheduleEntry.id,
        )
    )
    return list(session.scalars(stmt, execution_options=_FRESH))


def insert_entries(session: Session, rows: Sequence[Mapping[str, Any]]) -> None:
    if rows:
        session.execute(insert(ExamScheduleEntry), [dict(r) for r in rows])


def update_entry(
    session: Session, entry_id: uuid.UUID, values: Mapping[str, Any], *, expected_version: int
) -> bool:
    result = session.execute(
        update(ExamScheduleEntry)
        .where(ExamScheduleEntry.id == entry_id, ExamScheduleEntry.version == expected_version)
        .values({**values, "version": ExamScheduleEntry.version + 1})
        .returning(ExamScheduleEntry.id),
        execution_options={"synchronize_session": False},
    )
    return result.scalar_one_or_none() is not None


def delete_entries(session: Session, ids: Collection[uuid.UUID]) -> int:
    if not ids:
        return 0
    result = session.execute(
        delete(ExamScheduleEntry)
        .where(ExamScheduleEntry.id.in_(list(ids)))
        .returning(ExamScheduleEntry.id),
        execution_options={"synchronize_session": False},
    )
    return len(result.all())


def lock_exam(session: Session, exam_id: uuid.UUID) -> Exam | None:
    """The exam row locked for this transaction (schedule and plan writes of one exam queue)."""
    stmt = select(Exam).where(Exam.id == exam_id).with_for_update()
    return session.scalars(stmt, execution_options=_FRESH).one_or_none()


# --- rooms ----------------------------------------------------------------------------------------


def list_rooms(session: Session) -> list[ExamRoom]:
    stmt = select(ExamRoom).order_by(ExamRoom.name, ExamRoom.id)
    return list(session.scalars(stmt, execution_options=_FRESH))


def rooms_by_id(session: Session, ids: Collection[uuid.UUID]) -> dict[uuid.UUID, ExamRoom]:
    if not ids:
        return {}
    stmt = select(ExamRoom).where(ExamRoom.id.in_(list(ids)))
    return {r.id: r for r in session.scalars(stmt, execution_options=_FRESH)}


def get_room(session: Session, room_id: uuid.UUID) -> ExamRoom | None:
    return session.scalars(
        select(ExamRoom).where(ExamRoom.id == room_id), execution_options=_FRESH
    ).one_or_none()


def room_count(session: Session) -> int:
    return len(session.execute(select(ExamRoom.id)).all())


def room_name_taken(session: Session, name: str, *, skip: uuid.UUID | None = None) -> bool:
    stmt = select(ExamRoom.id).where(text("lower(name) = lower(:n)").bindparams(n=name))
    if skip is not None:
        stmt = stmt.where(ExamRoom.id != skip)
    return session.execute(stmt.limit(1)).first() is not None


def insert_room(session: Session, **values: Any) -> ExamRoom:
    row = ExamRoom(**values)
    session.add(row)
    session.flush()
    session.refresh(row)
    return row


def update_room(
    session: Session, room_id: uuid.UUID, values: Mapping[str, Any], *, expected_version: int
) -> ExamRoom | None:
    result = session.execute(
        update(ExamRoom)
        .where(ExamRoom.id == room_id, ExamRoom.version == expected_version)
        .values({**values, "version": ExamRoom.version + 1})
        .returning(ExamRoom.id),
        execution_options={"synchronize_session": False},
    )
    if result.scalar_one_or_none() is None:
        return None
    return get_room(session, room_id)


# --- plans ----------------------------------------------------------------------------------------


def plans_of_exam(session: Session, exam_id: uuid.UUID) -> list[SeatingPlan]:
    stmt = (
        select(SeatingPlan)
        .where(SeatingPlan.exam_id == exam_id)
        .order_by(SeatingPlan.sits_on, SeatingPlan.session.desc())  # FN before AN
    )
    return list(session.scalars(stmt, execution_options=_FRESH))


def get_plan(session: Session, plan_id: uuid.UUID, *, lock: bool = False) -> SeatingPlan | None:
    stmt = select(SeatingPlan).where(SeatingPlan.id == plan_id)
    if lock:
        stmt = stmt.with_for_update()
    return session.scalars(stmt, execution_options=_FRESH).one_or_none()


def plan_of_session(
    session: Session, exam_id: uuid.UUID, sits_on: Any, session_key: str
) -> SeatingPlan | None:
    stmt = select(SeatingPlan).where(
        SeatingPlan.exam_id == exam_id,
        SeatingPlan.sits_on == sits_on,
        SeatingPlan.session == session_key,
    )
    return session.scalars(stmt, execution_options=_FRESH).one_or_none()


def insert_plan(db: Session, /, **values: Any) -> SeatingPlan:
    """``values`` include the plan's own ``session`` column (FN / AN), hence ``db``."""
    row = SeatingPlan(**values)
    db.add(row)
    db.flush()
    db.refresh(row)
    return row


def update_plan(
    session: Session, plan_id: uuid.UUID, values: Mapping[str, Any], *, expected_version: int
) -> SeatingPlan | None:
    result = session.execute(
        update(SeatingPlan)
        .where(SeatingPlan.id == plan_id, SeatingPlan.version == expected_version)
        .values({**values, "version": SeatingPlan.version + 1})
        .returning(SeatingPlan.id),
        execution_options={"synchronize_session": False},
    )
    if result.scalar_one_or_none() is None:
        return None
    return get_plan(session, plan_id)


def plan_rooms(session: Session, plan_ids: Collection[uuid.UUID]) -> list[SeatingPlanRoom]:
    if not plan_ids:
        return []
    stmt = (
        select(SeatingPlanRoom)
        .where(SeatingPlanRoom.plan_id.in_(list(plan_ids)))
        .order_by(SeatingPlanRoom.plan_id, SeatingPlanRoom.position)
    )
    return list(session.scalars(stmt, execution_options=_FRESH))


def plans_using_room(session: Session, room_id: uuid.UUID) -> int:
    stmt = select(SeatingPlanRoom.id).where(SeatingPlanRoom.room_id == room_id)
    return len(session.execute(stmt).all())


def clear_plan(session: Session, plan_id: uuid.UUID) -> list[tuple[uuid.UUID, uuid.UUID]]:
    """Delete the plan's seats, duties and rooms; returns the duties as (room, membership)
    pairs so the caller can put back those of rooms that stay in the plan."""
    session.execute(
        delete(SeatAssignment).where(SeatAssignment.plan_id == plan_id),
        execution_options={"synchronize_session": False},
    )
    result = session.execute(
        delete(InvigilationDuty)
        .where(InvigilationDuty.plan_id == plan_id)
        .returning(InvigilationDuty.room_id, InvigilationDuty.membership_id),
        execution_options={"synchronize_session": False},
    )
    duties = [(r[0], r[1]) for r in result.all()]
    session.execute(
        delete(SeatingPlanRoom).where(SeatingPlanRoom.plan_id == plan_id),
        execution_options={"synchronize_session": False},
    )
    return duties


def insert_plan_rooms(session: Session, rows: Sequence[Mapping[str, Any]]) -> None:
    if rows:
        session.execute(insert(SeatingPlanRoom), [dict(r) for r in rows])


# --- seats ----------------------------------------------------------------------------------------


def seats_of(session: Session, plan_ids: Collection[uuid.UUID]) -> list[SeatAssignment]:
    if not plan_ids:
        return []
    stmt = (
        select(SeatAssignment)
        .where(SeatAssignment.plan_id.in_(list(plan_ids)))
        .order_by(
            SeatAssignment.plan_id,
            SeatAssignment.room_id,
            SeatAssignment.bench_row,
            SeatAssignment.bench_column,
            SeatAssignment.bench_seat,
        )
    )
    return list(session.scalars(stmt, execution_options=_FRESH))


def seats_of_students(
    session: Session, plan_ids: Collection[uuid.UUID], student_ids: Collection[uuid.UUID]
) -> list[SeatAssignment]:
    if not plan_ids or not student_ids:
        return []
    stmt = select(SeatAssignment).where(
        SeatAssignment.plan_id.in_(list(plan_ids)),
        SeatAssignment.student_id.in_(list(student_ids)),
    )
    return list(session.scalars(stmt, execution_options=_FRESH))


def insert_seats(session: Session, rows: Sequence[Mapping[str, Any]]) -> None:
    if rows:
        session.execute(insert(SeatAssignment), [dict(r) for r in rows])


def defer_seat_check(session: Session) -> None:
    """Check ``seat_assignments_seat_one`` at commit (two students swap seats in one
    transaction)."""
    session.execute(text("SET CONSTRAINTS sis.seat_assignments_seat_one DEFERRED"))


def move_seat(session: Session, seat_id: uuid.UUID, values: Mapping[str, Any]) -> None:
    session.execute(
        update(SeatAssignment)
        .where(SeatAssignment.id == seat_id)
        .values({**values, "version": SeatAssignment.version + 1}),
        execution_options={"synchronize_session": False},
    )


def seats_of_student(session: Session, student_id: uuid.UUID) -> list[tuple[SeatAssignment, Any]]:
    """A student's seats with their plan and exam name (access report; FR-EXM-045)."""
    stmt = (
        select(SeatAssignment, SeatingPlan, Exam.name)
        .join(SeatingPlan, SeatingPlan.id == SeatAssignment.plan_id)
        .join(Exam, Exam.id == SeatingPlan.exam_id)
        .where(SeatAssignment.student_id == student_id)
        .order_by(SeatingPlan.sits_on.desc(), SeatingPlan.session)
        .limit(200)
    )
    return [(row[0], (row[1], row[2])) for row in session.execute(stmt)]


# --- invigilation ---------------------------------------------------------------------------------


def duties_of(session: Session, plan_ids: Collection[uuid.UUID]) -> list[InvigilationDuty]:
    if not plan_ids:
        return []
    stmt = (
        select(InvigilationDuty)
        .where(InvigilationDuty.plan_id.in_(list(plan_ids)))
        .order_by(InvigilationDuty.plan_id, InvigilationDuty.room_id, InvigilationDuty.created_at)
    )
    return list(session.scalars(stmt, execution_options=_FRESH))


def duties_of_member(
    session: Session, membership_id: uuid.UUID, *, scheduled: bool = False
) -> list[tuple[InvigilationDuty, SeatingPlan, Exam]]:
    """The member's newest :data:`DUTIES_LIMIT` duties, by date (forenoon before afternoon).
    Wave T2: the newest are kept (it used to keep the oldest, so upcoming duties vanished).
    ``scheduled``: without those of a session no paper is held in any more (FR-QA5-058)."""
    stmt = (
        select(InvigilationDuty, SeatingPlan, Exam)
        .join(SeatingPlan, SeatingPlan.id == InvigilationDuty.plan_id)
        .join(Exam, Exam.id == SeatingPlan.exam_id)
        .where(InvigilationDuty.membership_id == membership_id)
        # ``session`` is FN or AN: ascending text puts AN first, so newest first is AN first.
        .order_by(SeatingPlan.sits_on.desc(), SeatingPlan.session)
        .limit(DUTIES_LIMIT)
    )
    if scheduled:
        stmt = stmt.where(
            select(ExamScheduleEntry.id)
            .where(
                ExamScheduleEntry.exam_id == SeatingPlan.exam_id,
                ExamScheduleEntry.sits_on == SeatingPlan.sits_on,
                ExamScheduleEntry.session == SeatingPlan.session,
            )
            .exists()
        )
    return [(r[0], r[1], r[2]) for r in reversed(session.execute(stmt).all())]


def replace_duties(session: Session, plan_id: uuid.UUID, rows: Sequence[Mapping[str, Any]]) -> None:
    session.execute(
        delete(InvigilationDuty).where(InvigilationDuty.plan_id == plan_id),
        execution_options={"synchronize_session": False},
    )
    if rows:
        session.execute(insert(InvigilationDuty), [dict(r) for r in rows])


# --- full export ----------------------------------------------------------------------------------


def export_tables(session: Session) -> list[RecordTable]:
    return [
        dump_table(session, ExamScheduleEntry.__table__, name="exam_schedule_entries"),
        dump_table(session, ExamRoom.__table__, name="exam_rooms"),
        dump_table(session, SeatingPlan.__table__, name="seating_plans"),
        dump_table(session, SeatingPlanRoom.__table__, name="seating_plan_rooms"),
        dump_table(session, SeatAssignment.__table__, name="seat_assignments"),
        dump_table(session, InvigilationDuty.__table__, name="invigilation_duties"),
    ]


__all__ = [
    "clear_plan",
    "defer_seat_check",
    "delete_entries",
    "duties_of",
    "duties_of_member",
    "entries_of_exam",
    "export_tables",
    "get_plan",
    "get_room",
    "insert_entries",
    "insert_plan",
    "insert_plan_rooms",
    "insert_room",
    "insert_seats",
    "list_rooms",
    "lock_exam",
    "move_seat",
    "plan_of_session",
    "plan_rooms",
    "plans_of_exam",
    "plans_using_room",
    "replace_duties",
    "room_count",
    "room_name_taken",
    "rooms_by_id",
    "seats_of",
    "seats_of_student",
    "seats_of_students",
    "update_entry",
    "update_plan",
    "update_room",
]
