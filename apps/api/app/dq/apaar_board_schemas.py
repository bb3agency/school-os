"""Pydantic IO for APAAR on board forms (FR-APC-008..FR-APC-020; docs/09 Data quality). Codes,
counts, ids and attribute keys only: never an APAAR ID, a value of the record or an Aadhaar
number (invariant 4)."""

from __future__ import annotations

import uuid

from pydantic import BaseModel, ConfigDict, Field

from app.dq.apaar_board import Action, Owner, Reason, Status
from app.dq.schemas import StudentRef


class _Out(BaseModel):
    model_config = ConfigDict(frozen=True)


class ApaarBoardCounts(_Out):
    students: int = Field(description="Students of the class or section in your reach")
    with_apaar_id: int = Field(description="Students with a verified, 12-digit APAAR ID")
    ready: int = Field(description="The form would accept them today")
    blocked: int = Field(description="The form would reject them today")
    check: int = Field(description="An ID exists but something should be checked first")
    refused: int = Field(description="Parent refused or withdrew consent (lawful; recorded)")


class ApaarBoardFormOut(_Out):
    board: str
    code: str
    label: str
    classes: list[str]
    profile: str


class ApaarBoardNotApplicableOut(_Out):
    board: str
    classes: list[str]
    note: str


class ApaarBoardReasonCount(_Out):
    code: Reason
    students: int


class ApaarBoardSectionOut(ApaarBoardCounts):
    section_id: uuid.UUID
    class_id: uuid.UUID
    class_code: str
    board: str
    form_code: str


class ApaarBoardSummaryOut(_Out):
    version: int
    verified: bool = Field(description="false: built from public sources, not yet confirmed")
    source: list[str]
    forms: list[ApaarBoardFormOut] = Field(description="Board forms that ask for the APAAR ID")
    not_applicable: list[ApaarBoardNotApplicableOut] = Field(
        description="The school's boards whose forms do not ask for it (as far as we know)"
    )
    totals: ApaarBoardCounts
    reasons: list[ApaarBoardReasonCount] = Field(description="Students per reason")
    sections: list[ApaarBoardSectionOut]


class ApaarBoardReasonOut(_Out):
    code: Reason
    owner: Owner = Field(description="Who takes the next action")
    actions: list[Action] = Field(description="The fix flows that apply, in order")
    blocking: bool = Field(description="true: the form would reject the student for this")
    attributes: list[str] = Field(description="Attribute keys involved (never a value)")
    sources: list[str] = Field(description="Records to correct, when known")


class ApaarBoardStudentOut(_Out):
    student: StudentRef
    status: Status
    has_apaar_id: bool
    consent: str = Field(description="given, refused, pending or withdrawn")
    reasons: list[ApaarBoardReasonOut]


class ApaarBoardSectionStudentsOut(_Out):
    section_id: uuid.UUID
    class_code: str
    required: bool = Field(description="false: this class's board form does not ask for APAAR")
    board: str | None
    form_code: str | None
    refusal_code: str | None
    note: str | None = Field(description="Why the class is not applicable, when it is not")
    counts: ApaarBoardCounts
    students: list[ApaarBoardStudentOut] = Field(
        description="Every student of the section in your reach, worst first"
    )
