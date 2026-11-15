"""Pydantic IO of the board marks pre-check and the second-exam best-of-two view (FT-10;
FR-EXP-031..050; docs/09 Data quality)."""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal
from typing import Literal

from pydantic import Field

from app.dq.schemas import _In, _Out

ProfileKind = Literal["marks", "second_exam"]
MarkStateName = Literal[
    "ok", "missing", "absent", "above_max", "max_differs", "no_exam", "unmapped"
]


class MarksComponentOut(_Out):
    key: str
    label_en: str


class MarksSubjectOut(_Out):
    code: str
    label_en: str
    components: dict[str, Decimal] = Field(description="Component key -> maximum marks")


class BoardExamChoiceOut(_Out):
    id: uuid.UUID
    name: str
    held_on: dt.date
    locked: bool


class BoardMarkSourceOut(_Out):
    component_key: str
    exam_id: uuid.UUID
    exam_name: str
    locked: bool = Field(description="The exam is locked (FT-01); the sheet is final only then")


class BoardMarksWindowOut(_Out):
    event_key: str
    label_en: str
    opens_on: dt.date
    closes_on: dt.date
    confirmed: bool = Field(description="The school confirmed the dates (else expected, D3)")
    verified: bool


class BoardMarksProfileOut(_Out):
    """A board marks pre-check profile (``kind: marks``) or the second-exam profile (``kind:
    second_exam``: the components are the two attempts of the best-of-two view)."""

    key: str
    profile_version: int = Field(description="Version of the profile file (not a row version)")
    kind: ProfileKind
    label_en: str
    board: str | None
    classes: list[str]
    applies_to_classes: list[str]
    verified: bool = Field(description="False until a school confirmed the format (D3)")
    source: list[str]
    subjects_from: Literal["candidate", "catalogue", "candidate_or_catalogue"] | None
    components: list[MarksComponentOut]
    subjects: list[MarksSubjectOut]
    sources: list[BoardMarkSourceOut] = Field(description="The exam chosen per component")
    missing_components: list[str] = Field(description="Components without a chosen exam")
    unlocked_exams: list[uuid.UUID] = Field(description="Chosen exams that are not locked")
    final: bool = Field(
        description="Every component has a chosen exam and every chosen exam is locked: the "
        "check sheet is final (else it is printed as a draft)"
    )
    windows: list[BoardMarksWindowOut] = Field(description="Portal calendar windows (FO-05)")


class BoardMarksOverviewOut(_Out):
    academic_year_id: uuid.UUID | None
    exams: list[BoardExamChoiceOut] = Field(description="The year's exams to choose from")
    profiles: list[BoardMarksProfileOut]


class BoardMarkSourceIn(_In):
    component_key: str = Field(pattern=r"^[a-z][a-z0-9_]{1,31}$")
    exam_id: uuid.UUID | None = Field(description="null: no exam for this component")


class BoardMarkSourcesIn(_In):
    sources: list[BoardMarkSourceIn] = Field(min_length=1, max_length=8)


class ComponentMarkOut(_Out):
    key: str
    max_marks: Decimal
    state: MarkStateName
    marks: Decimal | None = Field(description="The stored mark (shown with marks.read only)")
    paper_max: Decimal | None


class SubjectLineOut(_Out):
    code: str
    label: str
    listed: bool = Field(description="False: the code is not in the profile (a finding)")
    components: list[ComponentMarkOut]


class CandidateMarksOut(_Out):
    student_id: uuid.UUID
    admission_no: str | None
    display_name: str | None
    roll_no: str | None
    no_subjects: bool
    ready: bool
    lines: list[SubjectLineOut]


class BoardMarksSectionOut(_Out):
    profile_key: str
    section_id: uuid.UUID
    class_section: str | None
    applies: bool = Field(description="False: the section's class is not one of the profile's")
    final: bool
    candidates: list[CandidateMarksOut]
    ready_count: int


class AttemptMarkOut(_Out):
    marks: Decimal | None
    max_marks: Decimal | None
    absent: bool


class BestOfTwoSubjectOut(_Out):
    code: str
    label: str
    first: AttemptMarkOut | None
    second: AttemptMarkOut | None
    better: Literal["first", "second", "same"] | None = Field(
        description="Information only (unconfirmed rule): which result would count"
    )


class BestOfTwoRowOut(_Out):
    student_id: uuid.UUID
    admission_no: str | None
    display_name: str | None
    roll_no: str | None
    subjects: list[BestOfTwoSubjectOut]


class BestOfTwoOut(_Out):
    profile_key: str
    section_id: uuid.UUID
    class_section: str | None
    applies: bool = Field(description="False: the section's class is not one of the profile's")
    rule_confirmed: bool = Field(
        default=False, description="Always false: the best-of-two rule is not confirmed (D3)"
    )
    attempts: list[BoardMarkSourceOut]
    missing_attempts: list[str]
    rows: list[BestOfTwoRowOut]
