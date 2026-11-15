"""Pydantic IO for the student wellbeing guidelines checklist (docs/09 "Student wellbeing
guidelines"; FR-WEL-001..FR-WEL-030).

School-level records only: services (a service's public number, never a private person's),
sessions (staff attendees are signed-in staff members; parents are a head count), dated
confirmations. Inputs forbid unknown fields and trim text. Never student data.
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Literal

from pydantic import BaseModel, Field

from app.compliance.safety_schemas import Text120, _In
from app.compliance.schemas import ComplianceOwnerOut, DocumentRefOut

DutyState = Literal["met", "due_soon", "not_met"]
ServiceKind = Literal[
    "in_house_counsellor",
    "external_counsellor",
    "mental_health_service",
    "hospital",
    "helpline",
    "other",
]
Audience = Literal["staff", "parents"]
Mode = Literal["in_person", "online"]
KEY_PATTERN = r"^[a-z][a-z0-9_]{1,62}$"
PHONE_PATTERN = r"^\+?[0-9][0-9 -]{1,18}[0-9]$"


# --- inputs ---------------------------------------------------------------------------------------


class ProfileUpdate(_In):
    """The school's wellbeing settings (``If-Match``; ``W/"0"`` the first time)."""

    residential: bool = Field(description="The school has a hostel (the hostel duties apply).")
    policy_id: uuid.UUID | None = Field(
        default=None, description="The policy-library entry that is the mental health policy."
    )
    grievance_membership_id: uuid.UUID | None = Field(
        default=None, description="The staff member who is the confidential grievance contact."
    )


class ServiceCreate(_In):
    """A counsellor, service, hospital or helpline. The phone is the service's public or
    office number: never a private person's mobile."""

    kind: ServiceKind
    name: str = Field(min_length=3, max_length=120)
    phone: str | None = Field(default=None, max_length=20, pattern=PHONE_PATTERN)
    membership_id: uuid.UUID | None = Field(
        default=None, description="In-house counsellor only: the staff member (an active member)."
    )
    verified_on: dt.date | None = Field(
        default=None, description="The day the number was last checked (not in the future)."
    )
    display: bool = Field(default=False, description="Show it on the printed helpline notice.")


class ServiceUpdate(_In):
    """Correct a service (every field; ``If-Match``)."""

    name: str = Field(min_length=3, max_length=120)
    phone: str | None = Field(default=None, max_length=20, pattern=PHONE_PATTERN)
    membership_id: uuid.UUID | None = None
    verified_on: dt.date | None = None
    display: bool = False


class SessionCreate(_In):
    """A staff training or parent sensitisation session. Staff attendees are signed-in staff
    members; for parents only a head count (never names)."""

    audience: Audience
    held_on: dt.date = Field(description="The day it was held (not in the future).")
    topic: str = Field(max_length=63, pattern=KEY_PATTERN)
    label: Text120 = Field(default=None, description="Only for topic 'other' (3-120).")
    trainer: str = Field(
        min_length=3, max_length=120, description="The trainer or organisation (3-120)."
    )
    mode: Mode = "in_person"
    attendee_membership_ids: list[uuid.UUID] = Field(
        default_factory=list, max_length=500, description="Staff sessions: who attended."
    )
    parents_count: int | None = Field(
        default=None, ge=0, le=20000, description="Parent sessions: how many came."
    )
    document_id: uuid.UUID | None = Field(
        default=None, description="An attendance sheet or report in Documents you can see."
    )


class ConfirmationCreate(_In):
    """Confirm a duty SchoolOS cannot see (dated; counts for a year)."""

    duty: str = Field(max_length=63, pattern=KEY_PATTERN)
    confirmed_on: dt.date = Field(description="The day it was checked (not in the future).")
    document_id: uuid.UUID | None = Field(default=None, description="Evidence in Documents.")
    note: str | None = Field(
        default=None,
        min_length=1,
        max_length=300,
        description="A short note (1-300). Never a student's name.",
    )


# --- outputs --------------------------------------------------------------------------------------


class WellbeingServiceOut(BaseModel):
    id: uuid.UUID
    kind: ServiceKind
    kind_label: str
    name: str
    phone: str | None
    counsellor: ComplianceOwnerOut | None
    verified_on: dt.date | None
    display: bool
    status: Literal["active", "removed"]
    version: int


class WellbeingSessionOut(BaseModel):
    id: uuid.UUID
    audience: Audience
    held_on: dt.date
    topic: str
    topic_label: str
    label: str | None
    trainer: str
    mode: Mode
    attendees: list[ComplianceOwnerOut]
    parents_count: int | None
    document: DocumentRefOut | None
    status: Literal["recorded", "removed"]
    recorded_by_name: str | None
    created_at: dt.datetime
    version: int


class WellbeingSessionsOut(BaseModel):
    items: list[WellbeingSessionOut]


class WellbeingConfirmationOut(BaseModel):
    id: uuid.UUID
    duty: str
    confirmed_on: dt.date
    valid_until: dt.date
    document: DocumentRefOut | None
    note: str | None
    confirmed_by_name: str | None
    created_at: dt.datetime


class DutyStatusOut(BaseModel):
    """One duty of the judgment with its state and the evidence SchoolOS holds."""

    duty: str
    guideline: int
    label: str
    note: str | None
    fix_by: str
    evidence: str
    state: DutyState
    detail: str = Field(description="What SchoolOS holds (dates and counts only).")
    valid_until: dt.date | None = Field(description="When the evidence lapses (null: no date).")
    needs_confirmation: bool
    confirmation: WellbeingConfirmationOut | None


class DutyCountsOut(BaseModel):
    met: int
    due_soon: int
    not_met: int
    applicable: int


class PolicyRefOut(BaseModel):
    id: uuid.UUID
    title: str
    review_due: dt.date
    status: Literal["active", "retired"]


class WellbeingProfileOut(BaseModel):
    residential: bool
    policy: PolicyRefOut | None
    grievance_contact: ComplianceOwnerOut | None
    version: int = Field(description='0 until first saved (send If-Match W/"0").')


class TrainingStateOut(BaseModel):
    last_held_on: dt.date | None
    next_due: dt.date | None
    sessions_last_year: int
    per_year: int
    every_months: int


class KeyLabelOut(BaseModel):
    value: str
    label: str


class HelplineSuggestionOut(BaseModel):
    code: str
    name: str
    phone: str
    verified: bool
    source: str
    added: bool = Field(description="This school already lists this number.")


class WellbeingOverviewOut(BaseModel):
    """The "Student wellbeing guidelines" checklist and its records (``compliance.read``)."""

    duties: list[DutyStatusOut]
    counts: DutyCountsOut
    profile: WellbeingProfileOut
    services: list[WellbeingServiceOut]
    sessions: list[WellbeingSessionOut]
    training: TrainingStateOut
    student_count: int
    student_threshold: int
    topics: list[KeyLabelOut]
    service_kinds: list[KeyLabelOut]
    helplines: list[HelplineSuggestionOut]
    policies: list[PolicyRefOut] = Field(description="Active policies (pickers; managers only).")
    staff: list[ComplianceOwnerOut] = Field(description="Active staff (pickers; managers only).")
    verified: bool
    source: str
    today: dt.date


class WellbeingSummaryOut(BaseModel):
    """Counts only (home card, inspection packs)."""

    met: int
    open: int
    applicable: int


__all__ = [
    "ConfirmationCreate",
    "DutyCountsOut",
    "DutyState",
    "DutyStatusOut",
    "HelplineSuggestionOut",
    "KeyLabelOut",
    "PolicyRefOut",
    "ProfileUpdate",
    "ServiceCreate",
    "ServiceUpdate",
    "SessionCreate",
    "TrainingStateOut",
    "WellbeingConfirmationOut",
    "WellbeingOverviewOut",
    "WellbeingProfileOut",
    "WellbeingServiceOut",
    "WellbeingSessionOut",
    "WellbeingSessionsOut",
    "WellbeingSummaryOut",
]
