"""Bulk loading of the board marks facts (FT-10; FR-EXP-031..035, FR-EXP-045; DQ-033, DQ-034).

One fixed number of reads per run, whatever the number of students: the exams the school chose
per component (``sis.dq_board_mark_sources``, current academic year), the catalogue subjects of
the profiles' classes with their board codes and the papers of the students in those exams
(through ``app.academics.service``). ``student_ids`` must come from
``app.students.service.list_students_in_scope`` with the caller's context.
"""

from __future__ import annotations

import uuid
from collections.abc import Collection, Sequence

from sqlalchemy.orm import Session

from app.academics import service as academics
from app.dq import repository as repo
from app.dq.marks_checks import BoardMarksFacts, CatalogueSubjectFact, MarkFact
from app.dq.profiles import Profile
from app.tenancy import service as tenancy


def uses_marks(profile: Profile) -> bool:
    return profile.marks is not None or profile.second_exam_scheme is not None


def load_board_marks(
    session: Session,
    student_ids: Collection[uuid.UUID],
    profiles: Sequence[Profile],
    *,
    academic_year_id: uuid.UUID | None = None,
) -> dict[str, BoardMarksFacts]:
    """The facts of every marks or second-exam profile of ``profiles`` (default year: the
    current one; none without a current year)."""
    wanted = [p for p in profiles if uses_marks(p)]
    if not wanted:
        return {}
    year_id = academic_year_id
    if year_id is None:
        year = tenancy.get_current_academic_year(session)
        if year is None:
            return {}
        year_id = year.id
    sources: dict[str, dict[str, uuid.UUID]] = {p.key: {} for p in wanted}
    for row in repo.board_mark_sources(session, year_id, list(sources)):
        sources[row["profile_key"]][row["component_key"]] = row["exam_id"]
    codes = {code for p in wanted for code in p.classes}
    classes = {c.id: c.code for c in tenancy.list_classes(session) if c.code in codes}
    by_class: dict[str, list[CatalogueSubjectFact]] = {}
    for s in academics.board_subjects(session, year_id, list(classes)):
        by_class.setdefault(classes[s.class_id], []).append(
            CatalogueSubjectFact(id=s.id, optional=s.optional, board_codes=s.board_codes)
        )
    exam_ids = {e for per in sources.values() for e in per.values()}
    marks = {
        (m.student_id, m.exam_id, m.subject_id): MarkFact(
            max_marks=m.max_marks, marks=m.marks, absent=m.absent
        )
        for m in academics.board_marks_of(session, exam_ids, student_ids)
        if m.subject_id is not None
    }
    subjects = {code: tuple(rows) for code, rows in by_class.items()}
    return {
        p.key: BoardMarksFacts(sources=sources[p.key], subjects=subjects, marks=marks)
        for p in wanted
    }
