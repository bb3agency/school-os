"""Pydantic IO of the CBSE senior secondary screens (wave F9; ADR-0071; FR-SNR-011..FR-SNR-035):
the catalogue, the school's streams, the per-section subject choice grid and the Class XI
registration / Class XII list-of-candidates pre-check sheets."""

from __future__ import annotations

import uuid
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.students.board_candidate_schemas import BoardCandidateIssueOut, BoardSchemeOut

SeniorSource = Literal["manual_entry", "parent_form", "board_registration"]
SeniorClass = Literal["XI", "XII"]
_SUBJECT = Annotated[str, Field(pattern=r"^[0-9]{3}$")]


# --- catalogue ----------------------------------------------------------------------------------


class SeniorSubjectOut(BaseModel):
    code: str
    name: str
    group: Literal["L", "A", "S"]
    theory: int
    practical: int
    ia: int = Field(description="Internal assessment out of 100 as printed in the scheme.")


class SeniorGroupOut(BaseModel):
    key: Literal["L", "A", "S"]
    label_en: str


class SeniorExclusiveOut(BaseModel):
    key: str
    label_en: str
    codes: list[str]
    source: str
    to_confirm: bool


class SeniorRulesOut(BaseModel):
    min_subjects: int
    max_subjects: int
    max_subjects_to_confirm: str | None
    subject_one: list[str]
    main_subjects: int
    same_subjects_in_xii: bool


class SeniorTemplateOut(BaseModel):
    key: str
    name: str
    required: list[str]
    choices: list[str]


class SeniorCatalogueOut(BaseModel):
    """The CBSE scheme of studies for Classes XI and XII (``verified: false`` until a school
    confirmed it) and whether it applies to this school's board configuration."""

    version: int
    verified: bool
    read_on: str
    source: list[str]
    source_note: str
    applies: bool = Field(
        description="True when Class XI or XII of this school follows CBSE (FR-TEN-020/021)."
    )
    scheme_key: str
    precheck_profiles: dict[str, str]
    medium: list[str]
    rules: SeniorRulesOut
    groups: list[SeniorGroupOut]
    subjects: list[SeniorSubjectOut]
    exclusive: list[SeniorExclusiveOut]
    internal_areas: list[str]
    templates: list[SeniorTemplateOut]


# --- streams ------------------------------------------------------------------------------------


class StreamSubjectIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: _SUBJECT
    required: bool = False


class StreamCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=80)
    template_key: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_]{1,39}$")
    sort_order: int = Field(default=0, ge=0, le=999)
    subjects: list[StreamSubjectIn] = Field(default_factory=list, max_length=60)


class StreamUpdateIn(BaseModel):
    """The whole stream as it should be (the subject list is replaced). Sent with ``If-Match``
    (the version read); a different current version is ``412 stale``."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=80)
    sort_order: int = Field(default=0, ge=0, le=999)
    subjects: list[StreamSubjectIn] = Field(default_factory=list, max_length=60)
    retired: bool = False


class StreamSubjectOut(BaseModel):
    code: str
    name: str
    required: bool


class StreamOut(BaseModel):
    id: uuid.UUID
    name: str
    template_key: str | None
    sort_order: int
    retired: bool
    subjects: list[StreamSubjectOut]
    students: int = Field(description="Students recorded in this stream (any class).")
    version: int


class StreamListOut(BaseModel):
    applies: bool
    streams: list[StreamOut]


# --- subject choice grid ------------------------------------------------------------------------


class StreamIssueOut(BaseModel):
    reason: Literal["not_offered", "stream_required", "no_stream"]
    code: str | None = None


class SeniorRowOut(BaseModel):
    student_id: uuid.UUID
    admission_no: str | None
    display_name: str | None
    roll_no: str | None
    stream_id: uuid.UUID | None
    subjects: list[str] = Field(description="CBSE codes in order; the first five are main.")
    exam_medium: str | None
    photo_signature_ready: bool
    issues: list[BoardCandidateIssueOut] = Field(description="Board rules (the same as DQ-032).")
    stream_issues: list[StreamIssueOut] = Field(description="The school's stream rules.")
    ready: bool


class SeniorGridOut(BaseModel):
    section_id: uuid.UUID
    class_section: str | None
    class_code: str | None
    applies: bool
    scheme: BoardSchemeOut | None
    streams: list[StreamOut]
    rows: list[SeniorRowOut]
    ready_count: int


class SeniorEntryIn(BaseModel):
    """One student's changes; a field left out (null) is not changed. Subjects are the whole
    ordered list (the first five are the main subjects); values are never cleared."""

    model_config = ConfigDict(extra="forbid")

    student_id: uuid.UUID
    stream_id: uuid.UUID | None = None
    subjects: list[_SUBJECT] | None = Field(default=None, min_length=1, max_length=10)
    exam_medium: str | None = Field(default=None, max_length=16)
    photo_signature_ready: bool | None = None


class SeniorSaveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: SeniorSource = "manual_entry"
    rows: list[SeniorEntryIn] = Field(min_length=1, max_length=200)


class SeniorSaveOut(BaseModel):
    recorded: int = Field(description="Subject, medium and photo values recorded (new or changed).")
    unchanged: int = Field(description="Values that were already recorded as sent.")
    streams_recorded: int = Field(description="Students whose stream was recorded or changed.")
    grid: SeniorGridOut


# --- pre-check sheets ---------------------------------------------------------------------------


class PrecheckSubjectOut(BaseModel):
    position: int
    code: str
    name: str | None = Field(description="Null for a code outside the CBSE list.")
    main: bool
    theory: int | None
    practical: int | None
    ia: int | None


class PrecheckRowOut(BaseModel):
    student_id: uuid.UUID
    admission_no: str | None
    display_name: str | None
    class_section: str | None
    stream: str | None
    subjects: list[PrecheckSubjectOut]
    issues: list[BoardCandidateIssueOut]
    stream_issues: list[StreamIssueOut]
    ready: bool


class PrecheckOut(BaseModel):
    """The Class XI registration or Class XII list-of-candidates subject pre-check: what to fix
    before the portal upload (nothing is corrected; DQ-032 raises the board issues as findings
    when the profile is checked)."""

    class_code: SeniorClass
    profile_key: str
    scheme_key: str
    scheme_version: int
    verified: bool
    applies: bool
    rows: list[PrecheckRowOut]
    ready_count: int
    no_stream_count: int
