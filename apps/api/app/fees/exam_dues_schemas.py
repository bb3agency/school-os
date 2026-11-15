"""IO models of the "before exams" dues picture (FR-FEE-143..159; lead decision D89).

Read-only views over the ``fin`` ledger: amounts are :class:`decimal.Decimal` with two places
(``Money``), counts are integers, dates are IST calendar dates. Information only: nothing here
decides whether a child may sit an exam (owner decision D16, FR-FEE-030). No score, rank or
prediction about any family (invariant 14).
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Literal

from pydantic import Field

from app.fees.period_schemas import AgeingBucket
from app.fees.schemas import Money, _Out

ExamKind = Literal["exam", "calendar"]
# ``exam:<uuid>`` (a school exam of the current year, academics) or ``calendar:<event key>`` (a
# board window or the school's own event of the current year's portal calendar).
EXAM_KEY_PATTERN = r"^(exam:[0-9a-fA-F-]{36}|calendar:[a-z0-9][a-z0-9_:-]{2,63})$"


class ExamChoiceOut(_Out):
    """An exam a dues picture can be made for."""

    key: str = Field(description="exam:<uuid> or calendar:<event key>; pass it as ?exam=.")
    kind: ExamKind
    label: str
    starts_on: dt.date = Field(
        description="The exam date (school exam) or the window's first day (calendar)."
    )
    ends_on: dt.date | None = Field(description="The window's last day (calendar only).")
    confirmed: bool = Field(
        description="School exams and dates the school confirmed: true. Calendar dates nobody "
        "confirmed are expectations (verified: false, D3)."
    )
    classes: list[str] = Field(description="Class codes the event names; empty: every class.")
    past: bool = Field(description="It started before today.")


class ExamChoicesOut(_Out):
    as_of: dt.date
    items: list[ExamChoiceOut]


class ExamDuesSectionRow(_Out):
    """One section of the exam's classes. ``bands`` and ``band_students`` follow ``bands`` of
    the answer (days overdue, current year); ``due_before_exam`` is what falls due between
    today and the exam (not overdue yet). Earlier-year dues are their own column and are never
    in a reminder (FM-01, FR-FEE-035)."""

    section_id: uuid.UUID
    class_id: uuid.UUID
    class_section: str
    students: int = Field(description="Students of the section in this picture.")
    students_with_dues: int = Field(description="Students with an overdue amount this year.")
    families_with_dues: int = Field(
        description="Families (students sharing a guardian) with a student overdue here."
    )
    band_students: list[int]
    bands: list[Money]
    overdue: Money
    due_before_exam_students: int
    due_before_exam: Money
    earlier_years_students: int
    earlier_years: Money


class ExamDuesOut(_Out):
    """The dues picture before one exam (``finance.read``). Sections in class order, never in
    order of amount (invariant 14)."""

    exam: ExamChoiceOut
    as_of: dt.date
    bands: list[AgeingBucket]
    sections: list[ExamDuesSectionRow]
    students: int
    students_with_dues: int
    families_with_dues: int
    band_students: list[int]
    bands_total: list[Money]
    overdue_total: Money
    due_before_exam_students: int
    due_before_exam_total: Money
    earlier_years_students: int
    earlier_years_total: Money
    min_reminder_amount: Money = Field(
        description="The school's minimum reminder amount (fee settings); a reminder wave "
        "leaves out students below it."
    )


__all__ = [
    "EXAM_KEY_PATTERN",
    "ExamChoiceOut",
    "ExamChoicesOut",
    "ExamDuesOut",
    "ExamDuesSectionRow",
    "ExamKind",
]
