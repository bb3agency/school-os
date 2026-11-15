"""Marks and catalogue board codes for the board marks pre-check (FT-10; FR-EXP-031..035).

System reads for ``app.dq`` (the DQ-033 check, the check sheets, the best-of-two view), exposed
through :mod:`app.academics.service`. The caller already limited ``student_ids`` to its reach
(``app.students.service.list_students_in_scope``) and checked marks access where marks are
shown; nothing here applies a scope. No writes, no audit.
"""

from __future__ import annotations

import uuid
from collections.abc import Collection
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.academics.models import Exam, ExamMark, Subject


@dataclass(frozen=True, slots=True)
class BoardSubject:
    """An active catalogue subject of a class with the board codes it stands for."""

    id: uuid.UUID
    class_id: uuid.UUID
    code: str
    name: str
    optional: bool
    board_codes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class BoardMark:
    """One stored paper of an exam (marks C2). ``subject_id`` is None for a free-text paper not
    mapped to the catalogue (FR-MRK-036): it cannot stand for a board code."""

    exam_id: uuid.UUID
    student_id: uuid.UUID
    subject_id: uuid.UUID | None
    max_marks: Decimal
    marks: Decimal | None
    absent: bool


@dataclass(frozen=True, slots=True)
class ExamState:
    id: uuid.UUID
    academic_year_id: uuid.UUID
    name: str
    locked: bool


def board_subjects(
    session: Session, academic_year_id: uuid.UUID, class_ids: Collection[uuid.UUID]
) -> list[BoardSubject]:
    """Active catalogue subjects of ``class_ids`` in the year, in catalogue order."""
    if not class_ids:
        return []
    rows = session.scalars(
        select(Subject)
        .where(
            Subject.academic_year_id == academic_year_id,
            Subject.class_id.in_(list(class_ids)),
            Subject.retired_at.is_(None),
        )
        .order_by(Subject.class_id, Subject.position, Subject.code)
    )
    return [
        BoardSubject(
            id=r.id,
            class_id=r.class_id,
            code=r.code,
            name=r.name,
            optional=r.optional,
            board_codes=tuple(r.board_codes or ()),
        )
        for r in rows
    ]


def board_marks(
    session: Session, exam_ids: Collection[uuid.UUID], student_ids: Collection[uuid.UUID]
) -> list[BoardMark]:
    """The papers of ``student_ids`` in ``exam_ids``."""
    if not exam_ids or not student_ids:
        return []
    rows = session.scalars(
        select(ExamMark).where(
            ExamMark.exam_id.in_(list(exam_ids)), ExamMark.student_id.in_(list(student_ids))
        )
    )
    return [
        BoardMark(
            exam_id=r.exam_id,
            student_id=r.student_id,
            subject_id=r.subject_id,
            max_marks=r.max_marks,
            marks=r.marks,
            absent=r.absent,
        )
        for r in rows
    ]


def exam_states(session: Session, exam_ids: Collection[uuid.UUID]) -> dict[uuid.UUID, ExamState]:
    """Name, year and lock state of ``exam_ids`` (unknown ids are left out)."""
    if not exam_ids:
        return {}
    rows = session.scalars(select(Exam).where(Exam.id.in_(list(exam_ids))))
    return {
        r.id: ExamState(
            id=r.id,
            academic_year_id=r.academic_year_id,
            name=r.name,
            locked=r.locked_at is not None,
        )
        for r in rows
    }
