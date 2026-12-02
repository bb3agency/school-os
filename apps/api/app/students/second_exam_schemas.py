"""Pydantic IO of the CBSE Class X second board exam list (FT-10; FR-EXP-041..044)."""

from __future__ import annotations

import uuid
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.students.board_candidate_schemas import BoardCodeOut

SecondExamSource = Literal["manual_entry", "parent_form"]
_CODE = r"^[A-Za-z0-9][A-Za-z0-9_]{1,15}$"


class SecondExamSchemeOut(BaseModel):
    """The second-exam rules of ``second_exam.yaml`` (``verified: false`` until confirmed)."""

    key: str
    version: int
    label_en: str
    board: str
    classes: list[str]
    verified: bool
    source: list[str]
    source_note: str
    max_subjects: int
    eligible: list[BoardCodeOut] = Field(
        description="Subjects offered in the second exam (external assessment above 50%)"
    )
    absent_limit: int | None = Field(
        description="Absent from this many subjects in the first exam or more: may not register "
        "(checked by DQ-034 when the first exam's results are chosen; unconfirmed rule)"
    )
    best_of_two: bool = Field(
        description="Information only: the better of the two results counts (unconfirmed rule)"
    )


class SecondExamIssueOut(BaseModel):
    field: str
    reason: Literal[
        "missing", "not_registered", "not_eligible", "not_taken", "too_many", "absent_limit"
    ]
    code: str | None = None


class SecondExamRowOut(BaseModel):
    student_id: uuid.UUID
    admission_no: str | None
    display_name: str | None
    roll_no: str | None
    registered: bool | None = Field(description="null: no answer recorded yet")
    subjects: list[str] = Field(description="Board codes chosen for the second exam")
    offered: list[str] = Field(
        description="Codes this student may choose: offered in the second exam and among the "
        "languages and subjects recorded on the board candidates screen"
    )
    issues: list[SecondExamIssueOut]
    ready: bool = Field(description="Registered with a valid choice")


class SecondExamGridOut(BaseModel):
    section_id: uuid.UUID
    class_section: str | None
    class_code: str | None
    scheme: SecondExamSchemeOut | None = Field(
        description="null: the section's class has no second exam at this school"
    )
    rows: list[SecondExamRowOut]
    registered_count: int
    ready_count: int


class SecondExamEntryIn(BaseModel):
    """One student's registration; a field left out (null) is not changed. ``registered: false``
    withdraws (the old choice stays as history and is not printed). ``subjects: []`` clears the
    choice (FR-STU-037)."""

    model_config = ConfigDict(extra="forbid")

    student_id: uuid.UUID
    registered: bool | None = None
    subjects: list[Annotated[str, Field(max_length=16, pattern=_CODE)]] | None = Field(
        default=None, max_length=5
    )


class SecondExamSaveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: SecondExamSource = "manual_entry"
    rows: list[SecondExamEntryIn] = Field(min_length=1, max_length=200)


class SecondExamSaveOut(BaseModel):
    recorded: int = Field(description="Values recorded (a new or changed value).")
    unchanged: int = Field(description="Values that were already recorded as sent.")
    grid: SecondExamGridOut
