"""Database access for the attendance-shortage parent letters (0133_attendance_letters; FT-07).

Callers inside ``app.academics`` only. Every function runs in a ``core.db.tenant_session``: RLS
limits each statement to that school and ``tenant_id`` is taken from the session's context. The
register is append-only: there is no update or delete here (the grants and a trigger refuse
both; only the offboarding purge deletes).
"""

from __future__ import annotations

import uuid
from collections.abc import Collection, Mapping, Sequence
from typing import Any

from sqlalchemy import func, insert, select
from sqlalchemy.orm import Session

from app.academics.models import AttendanceLetterRow
from app.academics.repository import current_tenant_id
from app.core.record_tables import dump_table
from app.core.records import RecordTable


def insert_letters(
    session: Session, rows: Sequence[Mapping[str, Any]]
) -> list[AttendanceLetterRow]:
    """Insert the letters of one issue, in the given order."""
    if not rows:
        return []
    tenant_id = current_tenant_id(session)
    session.execute(insert(AttendanceLetterRow), [{"tenant_id": tenant_id, **r} for r in rows])
    ids = [r["id"] for r in rows]
    found = {
        r.id: r
        for r in session.scalars(select(AttendanceLetterRow).where(AttendanceLetterRow.id.in_(ids)))
    }
    return [found[i] for i in ids]


def letters(
    session: Session,
    academic_year_id: uuid.UUID,
    *,
    section_ids: Collection[uuid.UUID] | None = None,
    section_id: uuid.UUID | None = None,
    student_id: uuid.UUID | None = None,
    batch_id: uuid.UUID | None = None,
    limit: int,
) -> tuple[list[AttendanceLetterRow], int]:
    """The year's letters (newest first, at most ``limit``) and how many there are.
    ``section_ids``: the caller's reach (None: every section)."""
    where = [AttendanceLetterRow.academic_year_id == academic_year_id]
    if section_ids is not None:
        where.append(AttendanceLetterRow.section_id.in_(list(section_ids)))
    if section_id is not None:
        where.append(AttendanceLetterRow.section_id == section_id)
    if student_id is not None:
        where.append(AttendanceLetterRow.student_id == student_id)
    if batch_id is not None:
        where.append(AttendanceLetterRow.batch_id == batch_id)
    total = int(
        session.scalar(select(func.count()).select_from(AttendanceLetterRow).where(*where)) or 0
    )
    rows = session.scalars(
        select(AttendanceLetterRow)
        .where(*where)
        .order_by(AttendanceLetterRow.issued_at.desc(), AttendanceLetterRow.id.desc())
        .limit(limit)
    )
    return list(rows), total


def get_letter(session: Session, letter_id: uuid.UUID) -> AttendanceLetterRow | None:
    return session.get(AttendanceLetterRow, letter_id)


def batch_letters(
    session: Session, batch_id: uuid.UUID, *, limit: int
) -> list[AttendanceLetterRow]:
    """The letters of one issue, in the order they were issued (id order: UUIDv7)."""
    return list(
        session.scalars(
            select(AttendanceLetterRow)
            .where(AttendanceLetterRow.batch_id == batch_id)
            .order_by(AttendanceLetterRow.id)
            .limit(limit)
        )
    )


def letters_of_student(
    session: Session, student_id: uuid.UUID, *, limit: int
) -> list[AttendanceLetterRow]:
    return list(
        session.scalars(
            select(AttendanceLetterRow)
            .where(AttendanceLetterRow.student_id == student_id)
            .order_by(AttendanceLetterRow.issued_at.desc(), AttendanceLetterRow.id.desc())
            .limit(limit)
        )
    )


# --- full export (FR-ADM-001) ---------------------------------------------------------------------


def export_tables(session: Session) -> list[RecordTable]:
    return [
        dump_table(
            session,
            AttendanceLetterRow.__table__,
            name="attendance_letters",
            order_by=("academic_year_id", "issued_at", "id"),
        )
    ]


__all__ = [
    "batch_letters",
    "export_tables",
    "get_letter",
    "insert_letters",
    "letters",
    "letters_of_student",
]
