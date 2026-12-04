"""The roll number on the condonation register and parents' letters (FR-QA5-068; no database)."""

from __future__ import annotations

import datetime as dt
import uuid
from types import SimpleNamespace
from typing import Any

import pytest

from app.academics import attendance_letters, eligibility
from app.students import service as students


def test_FR_QA5_068_the_roll_number_is_the_one_of_the_section_asked_about(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two open enrolments (last year's was never closed), and a section left since: the number is
    of the section the request or letter is about, not of the first open class, and not empty."""
    child, left, old, now = (uuid.uuid4() for _ in range(4))

    def enrolment(section: uuid.UUID, roll: str, status: str) -> Any:
        return SimpleNamespace(section_id=section, roll_no=roll, status=status, started_on=None)

    rows = [enrolment(left, "3", "completed"), enrolment(old, "7", "active")]
    rows.append(enrolment(now, "12", "active"))
    active = [e for e in rows if e.status == "active"]
    monkeypatch.setattr(students, "enrolment_histories", lambda db, ids: {child: rows})
    monkeypatch.setattr(students, "active_enrolments", lambda db, ids: {child: active})
    monkeypatch.setattr(students, "canonical_values", lambda *a, **kw: {})
    session: Any = None

    for section, roll in ((left, "3"), (old, "7"), (now, "12")):
        (student,) = eligibility._roster_of(session, [child], section)
        assert student.roll_no == roll
        letter: Any = SimpleNamespace(
            student_id=child, section_id=section, as_of=dt.date(2026, 12, 1)
        )
        assert attendance_letters._students(session, [letter])[child].roll_no == roll
