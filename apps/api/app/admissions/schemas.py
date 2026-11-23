"""Pydantic IO for the admission enquiry register (docs/09 "Admissions"; ADR-0061;
FR-ENQ-001..FR-ENQ-040).

Inputs forbid unknown fields, trim and NFC-normalise text and bound every string and list. The
guardian's name and phone are C3 at rest (encrypted); they are returned in clear only to holders
of ``admissions.read`` (the office works the pipeline with them) and never logged or audited.
"""

from __future__ import annotations

import datetime as dt
import unicodedata
import uuid
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints

from app.admissions.config import (
    AppointmentKind,
    CallOutcome,
    EventKind,
    LostReason,
    MoveStage,
    Source,
    Stage,
)
from app.fees.schemas import CounterMode, ModeDetailsIn, PositiveMoney
from app.students.schemas import AdmissionKind, Relationship

_NO_CONTROL = r"^[^\x00-\x1f\x7f]*$"
FollowUpState = Literal["none", "upcoming", "due_today", "overdue"]
Due = Literal["today", "overdue", "due"]


def _nfc(value: Any) -> Any:
    if isinstance(value, str):
        return unicodedata.normalize("NFC", value).strip()
    return value


FirstName = Annotated[
    str, BeforeValidator(_nfc), StringConstraints(min_length=1, max_length=60, pattern=_NO_CONTROL)
]
PersonName = Annotated[
    str,
    BeforeValidator(_nfc),
    StringConstraints(min_length=1, max_length=120, pattern=_NO_CONTROL),
]
PhoneText = Annotated[
    str, BeforeValidator(_nfc), StringConstraints(min_length=6, max_length=20, pattern=_NO_CONTROL)
]
Notes = Annotated[
    str, BeforeValidator(_nfc), StringConstraints(min_length=1, max_length=500, pattern=_NO_CONTROL)
]
Note = Annotated[
    str, BeforeValidator(_nfc), StringConstraints(min_length=1, max_length=300, pattern=_NO_CONTROL)
]
AdmissionNo = Annotated[
    str,
    BeforeValidator(_nfc),
    StringConstraints(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9][A-Za-z0-9/._-]{0,31}$"),
]
RollNo = Annotated[
    str, BeforeValidator(_nfc), StringConstraints(min_length=1, max_length=16, pattern=_NO_CONTROL)
]
Pen = Annotated[
    str, BeforeValidator(_nfc), StringConstraints(min_length=11, max_length=15, pattern=_NO_CONTROL)
]
Gender = Literal["female", "male", "transgender"]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class _Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --- inputs -------------------------------------------------------------------------------------


class EnquiryFields(_In):
    """The fields the office types for an enquiry (create and edit)."""

    academic_year_id: uuid.UUID = Field(description="The academic year the seat is sought for.")
    class_id: uuid.UUID = Field(description="The class the seat is sought in.")
    child_first_name: FirstName = Field(
        description="The child's first name only (1-60 characters); the full name is typed at "
        "admission from the admission register."
    )
    guardian_name: PersonName = Field(description="The parent or guardian who enquired.")
    phone: PhoneText | None = Field(
        default=None,
        description="A 10-digit Indian mobile number the family gave for admission follow-up "
        "(encrypted; matched by a keyed index, never shown in logs).",
    )
    source: Source = Field(description="How the family heard of the school or reached it.")
    assigned_membership_id: uuid.UUID | None = Field(
        default=None, description="The staff member who follows it up (an active member)."
    )
    next_follow_up_on: dt.date | None = Field(
        default=None, description="When to call or meet next; a reminder goes out on that day."
    )
    notes: Notes | None = Field(
        default=None,
        description="Short notes for the office (at most 500 characters). Never an Aadhaar "
        "number, health or caste details.",
    )
    whatsapp_agreed: bool = Field(
        default=False,
        description="The family agreed, for this number, to an appointment confirmation on "
        "WhatsApp (recorded with who and when). Needs a phone.",
    )
    sibling_guardian_id: uuid.UUID | None = Field(
        default=None,
        description="A current parent this family is (a suggestion staff confirmed): at "
        "admission the child is linked to that guardian instead of a new one.",
    )


class EnquiryCreate(EnquiryFields):
    """Record a new enquiry (walk-in, phone, WhatsApp, referral, signboard, social media...)."""


class EnquiryUpdate(EnquiryFields):
    """Correct an enquiry: send every field (``If-Match``)."""


class StageIn(_In):
    """Move an enquiry to another stage (``admitted`` only through admit)."""

    stage: MoveStage
    lost_reason: LostReason | None = Field(
        default=None, description="Required exactly when the stage is closed_lost."
    )
    appointment_at: dt.datetime | None = Field(
        default=None,
        description="Required for visit_scheduled and interaction_scheduled: the date and time "
        "of the visit or interaction (timezone-aware).",
    )
    note: Note | None = None
    next_follow_up_on: dt.date | None = Field(
        default=None, description="The next follow-up date (empty: none)."
    )


class CallLogIn(_In):
    """Log a call and its outcome; sets the next follow-up date (empty: none)."""

    outcome: CallOutcome
    note: Note | None = None
    next_follow_up_on: dt.date | None = None


class DuplicateIn(_In):
    """Mark this enquiry as a duplicate of another (it is closed with reason duplicate; nothing
    is merged)."""

    duplicate_of: uuid.UUID


class DuplicateCheckIn(_In):
    """Before saving: enquiries that look like the same child, and current parents with this
    phone (sibling suggestion)."""

    academic_year_id: uuid.UUID
    class_id: uuid.UUID
    child_first_name: FirstName | None = None
    phone: PhoneText | None = None
    exclude_id: uuid.UUID | None = None


class EnquirySearchIn(_In):
    """Search the register. Names and phone numbers go in the body, never the URL (SEC-008)."""

    academic_year_id: uuid.UUID | None = None
    class_id: uuid.UUID | None = None
    stages: list[Stage] = Field(default_factory=list, max_length=10)
    source: Source | None = None
    assigned_membership_id: uuid.UUID | None = None
    unassigned: bool = False
    mine: bool = Field(default=False, description="Only enquiries assigned to the caller.")
    due: Due | None = Field(
        default=None,
        description="today: follow-up due today; overdue: before today; due: today or earlier.",
    )
    open_only: bool = False
    query: FirstName | None = Field(default=None, description="Part of the child's first name.")
    phone: PhoneText | None = None
    limit: int = Field(default=50, ge=1, le=200)
    cursor: Annotated[str, StringConstraints(max_length=40, pattern=r"^[0-9]{1,9}$")] | None = None


class AdmissionFeeIn(_In):
    """The admission fee taken at the counter (fees on only): opens the student's fee account
    on the plan and issues the receipt (``fee.collect``)."""

    plan_id: uuid.UUID
    amount: PositiveMoney
    mode: CounterMode
    mode_details: ModeDetailsIn = Field(default_factory=ModeDetailsIn)
    utr: Annotated[str, BeforeValidator(_nfc), StringConstraints(max_length=40)] | None = None
    include_past_instalments: bool = False


class AdmitIn(_In):
    """Admit the enquiry: the values the office wrote in the admission register (BR-01)."""

    full_name: PersonName = Field(description="The child's full name as in the register.")
    date_of_birth: dt.date | None = None
    gender: Gender | None = None
    admission_no: AdmissionNo = Field(
        description="The admission register number (the proposal can be changed; unique)."
    )
    admission_date: dt.date
    admission_kind: AdmissionKind = "new"
    udise_pen: Pen | None = Field(
        default=None, description="Required for transfer_in: the PEN on the transfer certificate."
    )
    section_id: uuid.UUID | None = Field(
        default=None, description="A section of the class and year sought (optional)."
    )
    roll_no: RollNo | None = None
    relationship: Relationship = "guardian"
    link_sibling_guardian: bool = Field(
        default=False,
        description="Link the confirmed sibling's guardian (sibling_guardian_id) instead of "
        "creating a new guardian from the enquiry.",
    )
    father_name: PersonName | None = Field(
        default=None,
        description="The father's name as in the register (optional; FR-ENQ-041): recorded as "
        "the register value and, unless the primary guardian is the father, a guardian.",
    )
    mother_name: PersonName | None = Field(
        default=None,
        description="The mother's name as in the register (optional; FR-ENQ-041): recorded as "
        "the register value and, unless the primary guardian is the mother, a guardian.",
    )
    guardian_name: PersonName | None = Field(
        default=None,
        description="Another guardian's name (optional; FR-ENQ-041): a guardian, unless the "
        "primary guardian's relationship is already guardian.",
    )
    fee: AdmissionFeeIn | None = None


# --- outputs ------------------------------------------------------------------------------------


class MemberRefOut(_Out):
    membership_id: uuid.UUID
    display_name: str | None


class EnquiryOut(_Out):
    id: uuid.UUID
    academic_year_id: uuid.UUID
    year_label: str | None
    class_id: uuid.UUID
    class_label: str | None
    child_first_name: str
    guardian_name: str | None
    phone_last4: str | None
    source: Source
    stage: Stage
    lost_reason: LostReason | None
    assigned: MemberRefOut | None
    next_follow_up_on: dt.date | None
    follow_up_state: FollowUpState
    appointment_at: dt.datetime | None
    appointment_kind: AppointmentKind | None
    whatsapp_agreed: bool
    sibling_guardian_id: uuid.UUID | None
    duplicate_of: uuid.UUID | None
    student_id: uuid.UUID | None
    fee_receipt_id: uuid.UUID | None
    admitted_at: dt.datetime | None
    contact_cleared: bool
    created_at: dt.datetime
    updated_at: dt.datetime
    version: int


class EventOut(_Out):
    id: uuid.UUID
    kind: EventKind
    from_stage: Stage | None
    to_stage: Stage | None
    call_outcome: CallOutcome | None
    note: str | None
    appointment_at: dt.datetime | None
    fields: list[str]
    message_status: str | None
    actor_name: str | None
    created_at: dt.datetime


class DuplicateOut(_Out):
    id: uuid.UUID
    child_first_name: str
    class_label: str | None
    year_label: str | None
    stage: Stage
    reason: Literal["phone", "name", "phone_and_name"]
    created_at: dt.datetime


class SiblingChildOut(_Out):
    student_id: uuid.UUID
    display_name: str | None
    class_section: str | None


class SiblingOut(_Out):
    guardian_id: uuid.UUID
    guardian_name: str | None
    children: list[SiblingChildOut]


class EnquiryDetailOut(EnquiryOut):
    phone: str | None = Field(description="The full mobile number (admissions.read only).")
    notes: str | None
    whatsapp_agreed_at: dt.datetime | None
    whatsapp_agreed_by_name: str | None
    timeline: list[EventOut]
    duplicates: list[DuplicateOut]
    siblings: list[SiblingOut]
    can_send_confirmation: bool = Field(
        description="A WhatsApp appointment confirmation can be sent now: the family agreed, "
        "there is an appointment ahead and WhatsApp is connected."
    )


class EnquiryPage(_Out):
    data: list[EnquiryOut]
    next_cursor: str | None
    total: int
    limit: int


class DuplicateCheckOut(_Out):
    duplicates: list[DuplicateOut]
    siblings: list[SiblingOut]


class YearOut(_Out):
    id: uuid.UUID
    label: str
    is_current: bool


class ClassSeatsOut(_Out):
    class_id: uuid.UUID
    class_label: str
    seats: int | None = Field(description="Seats set for the class (school setting); null: none.")
    placed: int = Field(description="Students placed in the class in that year.")
    admitted: int = Field(description="Students admitted through an enquiry, not yet placed.")
    remaining: int | None = Field(description="Seats minus placed and admitted (null: no seats).")
    open_enquiries: int


class OverviewOut(_Out):
    today: dt.date
    academic_year_id: uuid.UUID | None
    years: list[YearOut]
    classes: list[ClassSeatsOut]
    stage_counts: dict[str, int]
    due_today: int
    overdue: int
    staff: list[MemberRefOut]
    messaging_ready: bool
    fees_on: bool


class SectionChoiceOut(_Out):
    id: uuid.UUID
    name: str


class PlanChoiceOut(_Out):
    id: uuid.UUID
    name: str
    category_code: str | None


class AdmitPreviewOut(_Out):
    enquiry_id: uuid.UUID
    child_first_name: str
    guardian_name: str | None
    proposed_admission_no: str | None = Field(
        description="The next number in the register's latest series (staff check it against "
        "the register before admitting); null when the school has no admission numbers yet."
    )
    sections: list[SectionChoiceOut]
    sibling: SiblingOut | None
    seats_remaining: int | None
    fees_on: bool
    can_collect_fee: bool
    plans: list[PlanChoiceOut]


class AdmitOut(_Out):
    """Ids only (the idempotent replay keeps this body; no names or numbers)."""

    id: uuid.UUID = Field(description="The enquiry, now admitted.")
    student_id: uuid.UUID
    guardian_id: uuid.UUID
    receipt_id: uuid.UUID | None
    receipt_number: str | None
    receipt_amount: Decimal | None
    version: int


class CountOut(_Out):
    key: str
    count: int


class SourceRowOut(_Out):
    source: Source
    enquiries: int
    admitted: int
    conversion_percent: float | None


class ClassRowOut(_Out):
    class_id: uuid.UUID
    class_label: str
    enquiries: int
    admitted: int


class WeekRowOut(_Out):
    week_start: dt.date
    enquiries: int
    admitted: int


class OverdueRowOut(_Out):
    id: uuid.UUID
    child_first_name: str
    class_label: str | None
    assigned_name: str | None
    next_follow_up_on: dt.date


class ReportOut(_Out):
    academic_year_id: uuid.UUID | None
    total: int
    admitted: int
    by_source: list[SourceRowOut]
    by_stage: list[CountOut]
    by_class: list[ClassRowOut]
    by_week: list[WeekRowOut]
    lost_reasons: list[CountOut]
    due_today: int
    overdue: int
    overdue_list: list[OverdueRowOut] = Field(
        description="Enquiries with an overdue follow-up, by name: only for holders of "
        "admissions.read (owner reports are counts only)."
    )
    names_shown: bool
