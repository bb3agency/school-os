"""Database access for the subject catalogue, allocations and the free-text mapping (FT-02;
0106_subject_catalogue).

Callers inside ``app.academics`` only. Every function runs in a ``core.db.tenant_session``: RLS
limits each statement to that school and ``tenant_id`` is taken from the session's context.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import delete, exists, func, insert, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session, aliased

from app.academics.models import Exam, ExamMark, Subject, SubjectAllocation
from app.academics.repository import current_tenant_id
from app.core.record_tables import dump_table
from app.core.records import RecordTable

# --- catalogue ------------------------------------------------------------------------------------


def list_subjects(
    session: Session, academic_year_id: uuid.UUID, class_ids: Collection[uuid.UUID] | None = None
) -> list[Subject]:
    stmt = select(Subject).where(Subject.academic_year_id == academic_year_id)
    if class_ids is not None:
        if not class_ids:
            return []
        stmt = stmt.where(Subject.class_id.in_(list(class_ids)))
    return list(session.scalars(stmt.order_by(Subject.class_id, Subject.position, Subject.code)))


def subjects_by_id(session: Session, ids: Collection[uuid.UUID]) -> dict[uuid.UUID, Subject]:
    if not ids:
        return {}
    rows = session.scalars(select(Subject).where(Subject.id.in_(list(ids))))
    return {r.id: r for r in rows}


def get_subject(
    session: Session, subject_id: uuid.UUID, *, for_update: bool = False
) -> Subject | None:
    stmt = select(Subject).where(Subject.id == subject_id)
    if for_update:
        stmt = stmt.with_for_update()
    return session.scalars(stmt).one_or_none()


def insert_subjects(session: Session, rows: Sequence[Mapping[str, Any]]) -> list[Subject]:
    """Insert subjects; a row whose code or name is taken in its class and year is skipped (a
    concurrent writer added it first). Returns the rows inserted."""
    if not rows:
        return []
    tenant_id = current_tenant_id(session)
    stmt = (
        pg_insert(Subject)
        .values([{"tenant_id": tenant_id, **r} for r in rows])
        .on_conflict_do_nothing()
        .returning(Subject)
    )
    return list(session.scalars(stmt))


def update_subject(
    session: Session, subject_id: uuid.UUID, version: int, values: Mapping[str, Any]
) -> Subject | None:
    stmt = (
        update(Subject)
        .where(Subject.id == subject_id, Subject.version == version)
        .values({**values, "version": Subject.version + 1})
        .returning(Subject)
    )
    return session.scalars(stmt).one_or_none()


def subjects_in_use(session: Session, subject_ids: Collection[uuid.UUID]) -> set[uuid.UUID]:
    """The subjects that marks point at."""
    if not subject_ids:
        return set()
    rows = session.scalars(
        select(ExamMark.subject_id).where(ExamMark.subject_id.in_(list(subject_ids))).distinct()
    )
    return {r for r in rows if r is not None}


# --- allocations ----------------------------------------------------------------------------------


def section_allocations(session: Session, section_id: uuid.UUID) -> list[SubjectAllocation]:
    return list(
        session.scalars(
            select(SubjectAllocation)
            .where(SubjectAllocation.section_id == section_id)
            .order_by(SubjectAllocation.subject_id, SubjectAllocation.created_at)
        )
    )


def lock_section_allocations(session: Session, section_id: uuid.UUID) -> None:
    """Serialise allocation writes of one section until the transaction ends."""
    session.execute(
        text(
            "SELECT pg_advisory_xact_lock(hashtextextended("
            "'sis.subject_allocations:' || core.current_tenant()::text || ':' || :s, 0))"
        ),
        {"s": str(section_id)},
    )


def delete_allocations(session: Session, ids: Collection[uuid.UUID]) -> int:
    if not ids:
        return 0
    result: Any = session.execute(
        delete(SubjectAllocation).where(SubjectAllocation.id.in_(list(ids)))
    )
    return int(result.rowcount or 0)


def insert_allocations(session: Session, rows: Sequence[Mapping[str, Any]]) -> int:
    if not rows:
        return 0
    tenant_id = current_tenant_id(session)
    session.execute(insert(SubjectAllocation).values([{"tenant_id": tenant_id, **r} for r in rows]))
    return len(rows)


def allocated_subject_ids(
    session: Session, membership_id: uuid.UUID, section_id: uuid.UUID
) -> set[uuid.UUID]:
    """The subjects ``membership_id`` is allocated in ``section_id`` (active subjects only)."""
    rows = session.scalars(
        select(SubjectAllocation.subject_id)
        .join(Subject, Subject.id == SubjectAllocation.subject_id)
        .where(
            SubjectAllocation.membership_id == membership_id,
            SubjectAllocation.section_id == section_id,
            Subject.retired_at.is_(None),
        )
    )
    return set(rows)


def member_allocations(
    session: Session, membership_id: uuid.UUID, academic_year_id: uuid.UUID
) -> list[tuple[uuid.UUID, Subject]]:
    """(section id, subject) pairs of one member in one year (active subjects), in subject
    order."""
    rows = session.execute(
        select(SubjectAllocation.section_id, Subject)
        .join(Subject, Subject.id == SubjectAllocation.subject_id)
        .where(
            SubjectAllocation.membership_id == membership_id,
            Subject.academic_year_id == academic_year_id,
            Subject.retired_at.is_(None),
        )
        .order_by(Subject.class_id, Subject.position, Subject.code, SubjectAllocation.section_id)
    )
    return [(r[0], r[1]) for r in rows]


# --- free-text subject mapping --------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class FreeTextRow:
    section_id: uuid.UUID
    folded: str
    subject_text: str
    papers: int
    exam_ids: tuple[uuid.UUID, ...]


def free_text_subjects(
    session: Session, academic_year_id: uuid.UUID, *, limit: int
) -> list[FreeTextRow]:
    """Free-text papers (no catalogue subject) of the year's exams, per section and subject
    (case-folded), with the exams they are in (at most ``limit`` section, subject and exam
    groups are read)."""
    folded = func.lower(ExamMark.subject)
    rows = session.execute(
        select(
            ExamMark.section_id,
            folded.label("folded"),
            ExamMark.exam_id,
            func.min(ExamMark.subject).label("subject_text"),
            func.count().label("papers"),
        )
        .join(Exam, Exam.id == ExamMark.exam_id)
        .where(Exam.academic_year_id == academic_year_id, ExamMark.subject_id.is_(None))
        .group_by(ExamMark.section_id, folded, ExamMark.exam_id)
        .order_by(ExamMark.section_id, folded, ExamMark.exam_id)
        .limit(limit)
    )
    grouped: dict[tuple[uuid.UUID, str], tuple[str, int, list[uuid.UUID]]] = {}
    for r in rows:
        text_, papers, exams = grouped.get((r.section_id, r.folded), (r.subject_text, 0, []))
        exams.append(r.exam_id)
        grouped[(r.section_id, r.folded)] = (
            min(text_, r.subject_text),
            papers + int(r.papers),
            exams,
        )
    return [
        FreeTextRow(section_id, key, text_, papers, tuple(exams))
        for (section_id, key), (text_, papers, exams) in grouped.items()
    ]


def _mapping_where(
    academic_year_id: uuid.UUID, section_ids: Collection[uuid.UUID], subject_text: str
) -> list[Any]:
    return [
        Exam.academic_year_id == academic_year_id,
        ExamMark.section_id.in_(list(section_ids)),
        ExamMark.subject_id.is_(None),
        func.lower(ExamMark.subject) == subject_text.lower(),
    ]


@dataclass(frozen=True, slots=True)
class MappingCounts:
    papers: int
    exams: int
    locked_exams: int
    conflicts: int
    exam_ids: tuple[uuid.UUID, ...]


def mapping_counts(
    session: Session,
    academic_year_id: uuid.UUID,
    section_ids: Collection[uuid.UUID],
    *,
    subject_text: str,
    subject_id: uuid.UUID,
    subject_name: str,
) -> MappingCounts:
    """What mapping ``subject_text`` to the catalogue subject would touch, and the conflicts:
    papers whose student already has a paper of the catalogue subject (linked or named like
    it) in the same exam."""
    if not section_ids:
        return MappingCounts(0, 0, 0, 0, ())
    rows = session.execute(
        select(ExamMark.id, ExamMark.exam_id, ExamMark.student_id, Exam.locked_at)
        .join(Exam, Exam.id == ExamMark.exam_id)
        .where(*_mapping_where(academic_year_id, section_ids, subject_text))
    ).all()
    if not rows:
        return MappingCounts(0, 0, 0, 0, ())
    other = aliased(ExamMark)
    conflicts = session.scalar(
        select(func.count())
        .select_from(ExamMark)
        .join(Exam, Exam.id == ExamMark.exam_id)
        .where(
            *_mapping_where(academic_year_id, section_ids, subject_text),
            exists().where(
                other.exam_id == ExamMark.exam_id,
                other.student_id == ExamMark.student_id,
                other.id != ExamMark.id,
                (other.subject_id == subject_id)
                | (func.lower(other.subject) == subject_name.lower()),
            ),
        )
    )
    exams = {r.exam_id: r.locked_at for r in rows}
    return MappingCounts(
        papers=len(rows),
        exams=len(exams),
        locked_exams=sum(1 for v in exams.values() if v is not None),
        conflicts=int(conflicts or 0),
        exam_ids=tuple(sorted(exams, key=str)),
    )


def apply_mapping(
    session: Session,
    academic_year_id: uuid.UUID,
    section_ids: Collection[uuid.UUID],
    *,
    subject_text: str,
    subject_id: uuid.UUID,
    subject_name: str,
) -> int:
    """Link and rename the free-text papers (their marks are untouched; the version moves so an
    open grid reloads before saving). Returns the papers changed."""
    if not section_ids:
        return 0
    ids = (
        select(ExamMark.id)
        .join(Exam, Exam.id == ExamMark.exam_id)
        .where(*_mapping_where(academic_year_id, section_ids, subject_text))
    )
    result: Any = session.execute(
        update(ExamMark)
        .where(ExamMark.id.in_(ids))
        .values(
            subject_id=subject_id,
            subject=subject_name,
            updated_at=dt.datetime.now(dt.UTC),
            version=ExamMark.version + 1,
        )
        .execution_options(synchronize_session=False)
    )
    return int(result.rowcount or 0)


# --- export ---------------------------------------------------------------------------------------


def export_tables(session: Session) -> list[RecordTable]:
    return [
        dump_table(
            session,
            Subject.__table__,
            name="subjects",
            order_by=("academic_year_id", "class_id", "position", "code"),
        ),
        dump_table(
            session,
            SubjectAllocation.__table__,
            name="subject_allocations",
            order_by=("section_id", "subject_id", "membership_id"),
        ),
    ]
