"""Roll-number sort keys never fail on non-ASCII digits (wave Q1; no database).

``str.isdigit()`` is true for superscript digits such as "²", which ``int()`` refuses, so a roll
number typed as "²" answered 500 on every roster, register, card and letter. ``isdecimal()`` is
the test ``int()`` accepts.
"""

from __future__ import annotations

import uuid

from app.academics import attendance_letters, eligibility, exam_schedule, report_cards, year_end
from app.academics import service as academics
from app.academics.schemas import RosterStudentOut
from app.admissions import service as admissions
from app.core.errors import ValidationFailed
from app.hpc import service as hpc
from app.students.schemas import ValueIn

ODD = "²"


def test_roll_keys_sort_superscript_digits_as_text() -> None:
    for key in (academics._roll_key, exam_schedule._roll_key, report_cards._roll_key):
        assert key(ODD)[0] == 1
        assert key("07") == (0, 7, "07")
    assert hpc._roll_key(ODD)[0] == 1
    assert eligibility._roll_key(ODD, "A")[0] == 1
    assert year_end._roll_key(ODD, "A")[0] == 1
    student = RosterStudentOut(
        student_id=uuid.uuid4(), full_name="A", admission_no=None, roll_no=ODD
    )
    assert attendance_letters._roll_key(student)[0] == 1


def test_admit_error_remap_ignores_a_non_decimal_index() -> None:
    values = [ValueIn(attribute_key="full_name", source="admission_register", value="X")]
    exc = ValidationFailed([{"field": f"values.{ODD}.value", "code": "invalid"}])
    out = admissions._remap(exc, values)
    assert out.errors[0]["field"] == f"values.{ODD}.value"
