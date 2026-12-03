"""The parent's name fee papers show (FR-FIT-042, FR-FIT-048; internal).

A receipt, a due slip and the counter's search name one parent, so that two children of one name
are told apart and the paper reaches the right home: the father, else the main guardian, else any.
Names only, from the student's record; nothing is inferred.
"""

from __future__ import annotations

import uuid
from collections.abc import Collection

from sqlalchemy.orm import Session

from app.students import service as students


def names_of(session: Session, student_ids: Collection[uuid.UUID]) -> dict[uuid.UUID, str]:
    """``student_ids`` MUST come from a record the caller already reached under their scope."""
    best: dict[uuid.UUID, tuple[tuple[bool, bool, str], str]] = {}
    for g in students.guardians_of_students(session, list(student_ids)):
        rank = (g.relationship != "father", not g.is_primary, str(g.guardian_id))
        held = best.get(g.student_id)
        if held is None or rank < held[0]:
            best[g.student_id] = (rank, g.full_name)
    return {student_id: name for student_id, (_, name) in best.items()}


__all__ = ["names_of"]
