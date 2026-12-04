"""Database access for CBSE senior secondary streams (migration 0128_senior_secondary;
ADR-0071). Runs inside the caller's ``tenant_session`` (RLS); bound parameters only. Private to
the students module (import-linter ``students-internals``)."""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Collection, Sequence

from sqlalchemy import and_, delete, func, select
from sqlalchemy.orm import Session

from app.core.ids import new_id
from app.core.record_tables import dump_table
from app.core.records import RecordTable
from app.students.models import SeniorStream, SeniorStreamSubject, SeniorStudentStream, Student
from app.students.repository import LIVE_STATUSES


def streams(session: Session, *, include_retired: bool = True) -> list[SeniorStream]:
    stmt = select(SeniorStream).order_by(
        SeniorStream.retired_at.is_not(None), SeniorStream.sort_order, func.lower(SeniorStream.name)
    )
    if not include_retired:
        stmt = stmt.where(SeniorStream.retired_at.is_(None))
    return list(session.scalars(stmt))


def stream(session: Session, stream_id: uuid.UUID) -> SeniorStream | None:
    return session.get(SeniorStream, stream_id)


def stream_subjects(
    session: Session, stream_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, list[SeniorStreamSubject]]:
    out: dict[uuid.UUID, list[SeniorStreamSubject]] = {sid: [] for sid in stream_ids}
    if not stream_ids:
        return out
    rows = session.scalars(
        select(SeniorStreamSubject)
        .where(SeniorStreamSubject.stream_id.in_(list(stream_ids)))
        .order_by(SeniorStreamSubject.position, SeniorStreamSubject.code)
    )
    for row in rows:
        out.setdefault(row.stream_id, []).append(row)
    return out


def name_taken(session: Session, name: str, *, other_than: uuid.UUID | None = None) -> bool:
    stmt = select(SeniorStream.id).where(
        func.lower(SeniorStream.name) == name.lower(), SeniorStream.retired_at.is_(None)
    )
    if other_than is not None:
        stmt = stmt.where(SeniorStream.id != other_than)
    return session.scalars(stmt).first() is not None


def insert_stream(
    session: Session,
    *,
    tenant_id: uuid.UUID,
    name: str,
    template_key: str | None,
    sort_order: int,
    actor: uuid.UUID,
) -> SeniorStream:
    row = SeniorStream(
        id=new_id(),
        tenant_id=tenant_id,
        name=name,
        template_key=template_key,
        sort_order=sort_order,
        created_by=actor,
        updated_by=actor,
    )
    session.add(row)
    session.flush()
    return row


def replace_subjects(
    session: Session,
    *,
    tenant_id: uuid.UUID,
    stream_id: uuid.UUID,
    subjects: Sequence[tuple[str, bool]],
) -> None:
    session.execute(delete(SeniorStreamSubject).where(SeniorStreamSubject.stream_id == stream_id))
    for position, (code, required) in enumerate(subjects):
        session.add(
            SeniorStreamSubject(
                id=new_id(),
                tenant_id=tenant_id,
                stream_id=stream_id,
                code=code,
                required=required,
                position=position,
            )
        )
    session.flush()


def student_streams(
    session: Session, student_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, SeniorStudentStream]:
    if not student_ids:
        return {}
    rows = session.scalars(
        select(SeniorStudentStream).where(SeniorStudentStream.student_id.in_(list(student_ids)))
    )
    return {r.student_id: r for r in rows}


def stream_counts(session: Session) -> dict[uuid.UUID, int]:
    """Students at the school per stream (under RLS). Those who left or finished keep their stream
    on record and are not counted: the number only grew from year to year (FR-QA5-037)."""
    rows = session.execute(
        select(SeniorStudentStream.stream_id, func.count())
        .join(
            Student,
            and_(
                Student.tenant_id == SeniorStudentStream.tenant_id,
                Student.id == SeniorStudentStream.student_id,
            ),
        )
        .where(Student.status.in_(LIVE_STATUSES))
        .group_by(SeniorStudentStream.stream_id)
    )
    return {r[0]: int(r[1]) for r in rows}


def set_student_stream(
    session: Session,
    *,
    tenant_id: uuid.UUID,
    student_id: uuid.UUID,
    stream_id: uuid.UUID,
    actor: uuid.UUID,
    current: SeniorStudentStream | None,
) -> bool:
    """Record the student's stream; False when it was already that stream."""
    if current is not None:
        if current.stream_id == stream_id:
            return False
        current.stream_id = stream_id
        current.updated_by = actor
        current.version += 1
        current.updated_at = dt.datetime.now(dt.UTC)
        session.flush()
        return True
    session.add(
        SeniorStudentStream(
            id=new_id(),
            tenant_id=tenant_id,
            student_id=student_id,
            stream_id=stream_id,
            recorded_by=actor,
            updated_by=actor,
        )
    )
    session.flush()
    return True


def export_tables(session: Session) -> list[RecordTable]:
    """The school's streams, their subjects and the students' streams (full export)."""
    return [
        dump_table(session, SeniorStream.__table__, name="senior_streams"),
        dump_table(session, SeniorStreamSubject.__table__, name="senior_stream_subjects"),
        dump_table(session, SeniorStudentStream.__table__, name="senior_student_streams"),
    ]
