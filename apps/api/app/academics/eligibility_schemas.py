"""Pydantic IO for board attendance eligibility and the condonation register (FT-07;
FR-ATT-036..FR-ATT-060; docs/09 "Board attendance eligibility"). Text is NFC-normalised and
trimmed on input. Information only: nothing here blocks an admit card or an exam (D16).
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.academics.schemas import RecordSectionOut, RosterStudentOut, Text

EligibilityStatus = Literal["eligible", "watch", "at_risk", "short", "no_data"]
CondonationStatus = Literal["draft", "sent", "accepted", "rejected", "withdrawn"]
CondonationRecommendation = Literal["recommended", "not_recommended"]
EligibilityBoard = Literal["CBSE"]
ClassCode = Annotated[str, Field(min_length=1, max_length=8, pattern=r"^[A-Z0-9]{1,8}$")]
ReasonCode = Annotated[str, Field(min_length=2, max_length=31, pattern=r"^[a-z][a-z0-9_]{1,30}$")]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class _Out(BaseModel):
    model_config = ConfigDict(frozen=True)


# --- rules and settings ---------------------------------------------------------------------------


class EligibilityRuleOut(_Out):
    """The board's rule as SchoolOS knows it (``app/academics/eligibility.yaml``)."""

    board: EligibilityBoard
    label: str
    threshold_percent: int
    relaxation_points: int = Field(
        description="Points below the threshold the board is reported to condone with "
        "documents; shown as 'up to', never applied"
    )
    classes: list[str] = Field(description="Board classes the rule always covers")
    optional_classes: list[str] = Field(description="Classes a school may add (early warning)")
    verified: bool = Field(description="False until the board's own circular is read (D3)")
    sources: list[str]
    source_note: str
    rule_version: int
    attended_statuses: list[str] = Field(description="Statuses counted as attended")
    watch_margin_points: int


class EligibilityReasonOut(_Out):
    code: str
    label: str
    sensitive: bool = Field(
        description="True (medical): only the category and an optional supporting document are "
        "kept; a typed note is refused"
    )


class EligibilitySettingsOut(_Out):
    academic_year_id: uuid.UUID
    board: EligibilityBoard
    starts_on: dt.date = Field(description="First day counted")
    ends_on: dt.date = Field(description="Last day counted (the board's attendance cut-off)")
    class_codes: list[str]
    set_up: bool = Field(description="False: the defaults of the rule are shown")
    calendar_set_up: bool = Field(
        description="False: no school calendar for the year, so days to the cut-off cannot be "
        "projected and 'short' is never shown"
    )
    rule: EligibilityRuleOut
    reasons: list[EligibilityReasonOut]
    version: int = Field(description="0 before the first save (If-Match: 0)")


class EligibilitySettingsIn(_In):
    starts_on: dt.date
    ends_on: dt.date
    class_codes: list[ClassCode] = Field(min_length=1, max_length=8)


# --- the lists ------------------------------------------------------------------------------------


class EligibilityCountsOut(_Out):
    students: int
    eligible: int
    watch: int
    at_risk: int
    short: int
    no_data: int
    condonations_open: int = Field(description="Requests not withdrawn")


class EligibilitySectionSummaryOut(_Out):
    section: RecordSectionOut
    class_code: str
    counts: EligibilityCountsOut


class EligibilityOverviewOut(_Out):
    """Every section of the classes the rule is shown for that the caller reaches."""

    academic_year_id: uuid.UUID
    applies: bool = Field(description="False: no class of the school follows the board's rule")
    starts_on: dt.date
    ends_on: dt.date
    counted_to: dt.date = Field(description="The last day counted so far (today or the cut-off)")
    calendar_set_up: bool
    threshold_percent: int
    verified: bool
    sections: list[EligibilitySectionSummaryOut]
    totals: EligibilityCountsOut
    information_only: bool = Field(
        default=True,
        description="Always true: the list never blocks an admit card, an exam or anything else",
    )


class CondonationRefOut(_Out):
    id: uuid.UUID
    status: CondonationStatus
    reason: str


class EligibilityStudentOut(_Out):
    student: RosterStudentOut
    first_day: dt.date = Field(description="Window start, or the student's later enrolment start")
    counted_days: int = Field(description="Working days counted so far")
    attended: int = Field(description="Days present or late among them")
    percent: float | None
    window_days: int | None = Field(description="Working days of the whole window (calendar)")
    remaining_days: int | None
    max_percent: float | None = Field(description="Best possible at the cut-off")
    days_needed: int | None = Field(description="Attended days still needed for the threshold")
    shortfall_points: float | None
    beyond_relaxation: bool
    status: EligibilityStatus
    condonation: CondonationRefOut | None


class EligibilitySectionOut(_Out):
    section: RecordSectionOut
    class_code: str
    applies: bool = Field(description="False: the class does not follow the board's rule")
    starts_on: dt.date
    ends_on: dt.date
    counted_to: dt.date
    calendar_set_up: bool
    threshold_percent: int
    verified: bool
    counts: EligibilityCountsOut
    students: list[EligibilityStudentOut]
    information_only: bool = True


# --- condonation register -------------------------------------------------------------------------


class CondonationIn(_In):
    student_id: uuid.UUID
    reason: ReasonCode
    document_id: uuid.UUID | None = None
    note: Text | None = Field(default=None, min_length=1, max_length=300)
    days_requested: int | None = Field(default=None, ge=1, le=366)


class CondonationUpdate(_In):
    """Replace the editable fields of a draft request."""

    reason: ReasonCode
    document_id: uuid.UUID | None = None
    note: Text | None = Field(default=None, min_length=1, max_length=300)
    days_requested: int | None = Field(default=None, ge=1, le=366)


class CondonationRecommendIn(_In):
    recommendation: CondonationRecommendation


class CondonationStatusIn(_In):
    status: Literal["sent", "accepted", "rejected", "withdrawn"]
    on: dt.date | None = Field(default=None, description="Date sent or decided; default today")
    board_reference: Text | None = Field(default=None, min_length=1, max_length=60)


class CondonationDocumentOut(_Out):
    id: uuid.UUID
    title: str | None = Field(description="null when the document is gone or hidden from you")


class CondonationOut(_Out):
    id: uuid.UUID
    academic_year_id: uuid.UUID
    student: RosterStudentOut
    section: RecordSectionOut
    board: EligibilityBoard
    reason: str
    reason_label: str
    sensitive: bool
    document: CondonationDocumentOut | None
    note: str | None
    days_requested: int | None
    percent_shown: float | None = Field(description="Attendance % when the request was recorded")
    attended_shown: int | None
    counted_shown: int | None
    recommendation: CondonationRecommendation | None
    recommended_by_name: str | None
    recommended_at: dt.datetime | None
    status: CondonationStatus
    sent_on: dt.date | None
    decided_on: dt.date | None
    board_reference: str | None
    created_at: dt.datetime
    version: int


class CondonationsOut(_Out):
    academic_year_id: uuid.UUID
    items: list[CondonationOut]
    total: int
    truncated: bool
    reasons: list[EligibilityReasonOut]


__all__ = [
    "ClassCode",
    "CondonationDocumentOut",
    "CondonationIn",
    "CondonationOut",
    "CondonationRecommendIn",
    "CondonationRecommendation",
    "CondonationRefOut",
    "CondonationStatus",
    "CondonationStatusIn",
    "CondonationUpdate",
    "CondonationsOut",
    "EligibilityCountsOut",
    "EligibilityOverviewOut",
    "EligibilityReasonOut",
    "EligibilityRuleOut",
    "EligibilitySectionOut",
    "EligibilitySectionSummaryOut",
    "EligibilitySettingsIn",
    "EligibilitySettingsOut",
    "EligibilityStatus",
    "EligibilityStudentOut",
]
