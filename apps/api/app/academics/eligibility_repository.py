"""Database access for board attendance eligibility (0128_attendance_eligibility; FT-07).

Callers inside ``app.academics`` only. Every function runs in a ``core.db.tenant_session``: RLS
limits each statement to that school and ``tenant_id`` is taken from the session's context.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Collection, Mapping
from typing import Any

from sqlalchemy import func, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.academics.models import AttendanceMark, CondonationRow, EligibilitySettingsRow
from app.academics.repository import current_tenant_id
from app.core.record_tables import dump_table
from app.core.records import RecordTable

ONE_OPEN = "attendance_condonations_one_open"

# --- settings -------------------------------------------------------------------------------------


def get_settings(
    session: Session, academic_year_id: uuid.UUID, board: str, *, for_update: bool = False
) -> EligibilitySettingsRow | None:
    stmt = select(EligibilitySettingsRow).where(
        EligibilitySettingsRow.academic_year_id == academic_year_id,
        EligibilitySettingsRow.board == board,
    )
    if for_update:
        stmt = stmt.with_for_update()
    return session.scalars(stmt).one_or_none()


def insert_settings(session: Session, values: Mapping[str, Any]) -> EligibilitySettingsRow | None:
    """Insert a year's settings; None when a concurrent insert of the same year won."""
    tenant_id = current_tenant_id(session)
    stmt = (
        pg_insert(EligibilitySettingsRow)
        .values(tenant_id=tenant_id, **values)
        .on_conflict_do_nothing(constraint="attendance_eligibility_settings_one_per_year")
        .returning(EligibilitySettingsRow.id)
    )
    if session.execute(stmt).scalar_one_or_none() is None:
        return None
    return session.get(EligibilitySettingsRow, values["id"])


def update_settings(
    session: Session, row_id: uuid.UUID, values: Mapping[str, Any]
) -> EligibilitySettingsRow:
    session.execute(
        update(EligibilitySettingsRow)
        .where(EligibilitySettingsRow.id == row_id)
        .values(**values, version=EligibilitySettingsRow.version + 1)
    )
    row = session.get(EligibilitySettingsRow, row_id, populate_existing=True)
    if row is None:  # pragma: no cover - the row was just written in this transaction
        raise RuntimeError("settings row missing after write")
    return row


# --- attendance -----------------------------------------------------------------------------------


def marks_between(
    session: Session, student_ids: Collection[uuid.UUID], first: dt.date, last: dt.date
) -> list[tuple[uuid.UUID, dt.date, str]]:
    """(student, date, status) of the students' marks dated ``first..last``."""
    if not student_ids or last < first:
        return []
    rows = session.execute(
        select(AttendanceMark.student_id, AttendanceMark.on_date, AttendanceMark.status).where(
            AttendanceMark.student_id.in_(list(student_ids)),
            AttendanceMark.on_date >= first,
            AttendanceMark.on_date <= last,
        )
    )
    return [(sid, on_date, status) for sid, on_date, status in rows]


def section_dates(
    session: Session, section_id: uuid.UUID, first: dt.date, last: dt.date
) -> list[dt.date]:
    """Dates with at least one mark in the section (the school days while there is no
    calendar)."""
    if last < first:
        return []
    rows = session.scalars(
        select(AttendanceMark.on_date)
        .where(
            AttendanceMark.section_id == section_id,
            AttendanceMark.on_date >= first,
            AttendanceMark.on_date <= last,
        )
        .group_by(AttendanceMark.on_date)
        .order_by(AttendanceMark.on_date)
    )
    return list(rows)


# --- condonations ---------------------------------------------------------------------------------


def condonations(
    session: Session,
    academic_year_id: uuid.UUID,
    *,
    section_ids: Collection[uuid.UUID] | None = None,
    statuses: Collection[str] | None = None,
    limit: int,
) -> tuple[list[CondonationRow], int]:
    """The year's requests (newest first, at most ``limit``) and how many there are."""
    where = [CondonationRow.academic_year_id == academic_year_id]
    if section_ids is not None:
        where.append(CondonationRow.section_id.in_(list(section_ids)))
    if statuses:
        where.append(CondonationRow.status.in_(list(statuses)))
    total = int(session.scalar(select(func.count()).select_from(CondonationRow).where(*where)) or 0)
    rows = session.scalars(
        select(CondonationRow)
        .where(*where)
        .order_by(CondonationRow.created_at.desc(), CondonationRow.id.desc())
        .limit(limit)
    )
    return list(rows), total


def open_condonations(
    session: Session, academic_year_id: uuid.UUID, student_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, CondonationRow]:
    """The request of each student in the year that is not withdrawn (at most one)."""
    if not student_ids:
        return {}
    rows = session.scalars(
        select(CondonationRow).where(
            CondonationRow.academic_year_id == academic_year_id,
            CondonationRow.student_id.in_(list(student_ids)),
            CondonationRow.status != "withdrawn",
        )
    )
    return {r.student_id: r for r in rows}


def get_condonation(
    session: Session, condonation_id: uuid.UUID, *, for_update: bool = False
) -> CondonationRow | None:
    stmt = select(CondonationRow).where(CondonationRow.id == condonation_id)
    if for_update:
        stmt = stmt.with_for_update()
    return session.scalars(stmt).one_or_none()


def insert_condonation(session: Session, values: Mapping[str, Any]) -> CondonationRow | None:
    """Insert a request; None when the student already has one that is not withdrawn."""
    tenant_id = current_tenant_id(session)
    savepoint = session.begin_nested()
    try:
        session.execute(insert(CondonationRow).values(tenant_id=tenant_id, **values))
        savepoint.commit()
    except IntegrityError as exc:
        savepoint.rollback()
        if ONE_OPEN in str(exc.orig):
            return None
        raise
    return session.get(CondonationRow, values["id"])


def update_condonation(
    session: Session, condonation_id: uuid.UUID, values: Mapping[str, Any]
) -> CondonationRow | None:
    """Update a request; None when the change would make a second open request (reopened)."""
    savepoint = session.begin_nested()
    try:
        session.execute(
            update(CondonationRow)
            .where(CondonationRow.id == condonation_id)
            .values(**values, version=CondonationRow.version + 1)
        )
        savepoint.commit()
    except IntegrityError as exc:  # pragma: no cover - no transition reopens a request
        savepoint.rollback()
        if ONE_OPEN in str(exc.orig):
            return None
        raise
    return session.get(CondonationRow, condonation_id, populate_existing=True)


def condonations_of_student(
    session: Session, student_id: uuid.UUID, *, limit: int
) -> list[CondonationRow]:
    return list(
        session.scalars(
            select(CondonationRow)
            .where(CondonationRow.student_id == student_id)
            .order_by(CondonationRow.created_at.desc())
            .limit(limit)
        )
    )


# --- full export (FR-ADM-001) ---------------------------------------------------------------------


def export_tables(session: Session) -> list[RecordTable]:
    return [
        dump_table(
            session,
            EligibilitySettingsRow.__table__,
            name="attendance_eligibility_settings",
            order_by=("academic_year_id", "board"),
        ),
        dump_table(
            session,
            CondonationRow.__table__,
            name="attendance_condonations",
            order_by=("academic_year_id", "created_at", "id"),
        ),
    ]


__all__ = [
    "condonations",
    "condonations_of_student",
    "export_tables",
    "get_condonation",
    "get_settings",
    "insert_condonation",
    "insert_settings",
    "marks_between",
    "open_condonations",
    "section_dates",
    "update_condonation",
    "update_settings",
]
