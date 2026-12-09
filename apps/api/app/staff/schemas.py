"""Pydantic IO for the staff register (docs/09 "Staff register"; ADR-0067; FR-STF-001..040).

Fields a portal asks for, nothing more: no Aadhaar, no salary, bank or provident fund details,
no caste or religion. Verifications hold status and dates, never the report's content. Inputs
forbid unknown fields; every string and list is bounded.
"""

from __future__ import annotations

import datetime as dt
import unicodedata
import uuid
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from app.staff.config import (
    CODE,
    AppointmentType,
    Category,
    Gender,
    VerificationKind,
    VerificationResult,
)

StaffSafetyState = Literal["clear", "due_soon", "lapsed", "pending", "adverse", "missing"]


def _nfc(value: str | None) -> str | None:
    if value is None:
        return None
    out = unicodedata.normalize("NFC", value).strip()
    return out or None


def _nfc_list(values: list[str]) -> list[str]:
    out = []
    for v in values:
        clean = _nfc(v)
        if clean is not None and clean not in out:
            out.append(clean)
    return out


Code = Annotated[str, Field(pattern=CODE, max_length=41)]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class StaffMemberWrite(_In):
    """Add a person or correct one (every field; ``If-Match`` on correction). On a correction
    an omitted ``phone`` keeps the stored number and ``null`` removes it."""

    full_name: Annotated[str, Field(min_length=2, max_length=120), AfterValidator(_nfc)]
    designation: Annotated[
        str,
        Field(
            min_length=2,
            max_length=80,
            description="As the school calls it: PGT Mathematics, Driver, Ayah, Security guard.",
        ),
        AfterValidator(_nfc),
    ]
    category: Category
    appointment_type: AppointmentType | None = None
    gender: Gender | None = None
    date_of_birth: dt.date | None = Field(
        default=None, description="Asked by the UDISE+ teacher module; optional."
    )
    joined_on: dt.date | None = None
    left_on: dt.date | None = Field(
        default=None, description="Set when the person leaves; they stay in the register."
    )
    works_with_children: bool = Field(
        default=True,
        description="Works with or near children (teachers, drivers, attendants, ayahs). "
        "They need a clear police verification and psychometric evaluation.",
    )
    academic_qualification: Code | None = None
    professional_qualification: Code | None = None
    teaching_levels: Annotated[list[Code], Field(default_factory=list, max_length=6)]
    subjects: Annotated[
        list[Annotated[str, Field(min_length=1, max_length=60)]],
        Field(default_factory=list, max_length=10, description="Subjects taught (teachers)."),
        AfterValidator(_nfc_list),
    ]
    phone: str | None = Field(
        default=None, max_length=20, description="A 10-digit mobile number (stored encrypted)."
    )
    membership_id: uuid.UUID | None = Field(
        default=None, description="The person's SchoolOS login in this school, if they have one."
    )


class StaffVerificationWrite(_In):
    """Record a verification or correct one (every field; ``If-Match`` on correction)."""

    requested_on: dt.date | None = None
    received_on: dt.date | None = Field(
        default=None, description="When the result came back (required unless pending)."
    )
    issuer: Annotated[
        str | None,
        Field(
            default=None,
            max_length=120,
            description="The police station, agency or employer (never the report's content).",
        ),
        AfterValidator(_nfc),
    ] = None
    result: VerificationResult = "pending"
    valid_until: dt.date | None = Field(
        default=None,
        description="Re-verification date. Left empty, a clear result gets the school's default "
        "period from the date received.",
    )
    document_id: uuid.UUID | None = Field(
        default=None, description="Optional evidence in Documents (restricted)."
    )


class StaffVerificationCreate(StaffVerificationWrite):
    kind: VerificationKind


class StaffTrainingCreate(_In):
    held_on: dt.date
    topic: Code
    label: Annotated[
        str | None,
        Field(default=None, max_length=120, description="Only for the topic ``other``."),
        AfterValidator(_nfc),
    ] = None
    provider: Annotated[
        str,
        Field(min_length=2, max_length=120, description="Who gave the training."),
        AfterValidator(_nfc),
    ]
    policy_id: uuid.UUID | None = Field(
        default=None, description="Only for ``policy_briefing``: the policy from the library."
    )
    document_id: uuid.UUID | None = None
    staff_ids: Annotated[list[uuid.UUID], Field(default_factory=list, max_length=500)]


class StaffAttendanceWrite(_In):
    """Who attended (the full list; ticks replace the previous list; ``If-Match``)."""

    staff_ids: Annotated[list[uuid.UUID], Field(max_length=500)]


# --- outputs ------------------------------------------------------------------------------------


class StaffKeyLabelOut(BaseModel):
    value: str
    label: str


class StaffTopicOut(StaffKeyLabelOut):
    wellbeing: bool = Field(description="Counts as staff wellbeing training (FR-WEL-012).")


class StaffKindOut(StaffKeyLabelOut):
    revalidate_months: int | None
    required: bool


class StaffCatalogueOut(BaseModel):
    categories: list[StaffKeyLabelOut]
    appointment_types: list[StaffKeyLabelOut]
    genders: list[StaffKeyLabelOut]
    academic_qualifications: list[StaffKeyLabelOut]
    professional_qualifications: list[StaffKeyLabelOut]
    teaching_levels: list[StaffKeyLabelOut]
    verification_kinds: list[StaffKindOut]
    training_topics: list[StaffTopicOut]
    verified: bool = Field(description="False: the code lists follow secondary guides.")


class StaffLoginOut(BaseModel):
    membership_id: uuid.UUID
    display_name: str | None
    active: bool
    invited: bool = Field(
        default=False, description="The sign-in was made but has not been used yet."
    )


class StaffSafetyOut(BaseModel):
    state: StaffSafetyState = Field(description="The worst state of the required checks.")
    next_due: dt.date | None


class StaffRecordOut(BaseModel):
    id: uuid.UUID
    full_name: str
    designation: str
    category: Category
    appointment_type: AppointmentType | None
    gender: Gender | None
    date_of_birth: dt.date | None
    joined_on: dt.date | None
    left_on: dt.date | None
    working: bool
    works_with_children: bool
    academic_qualification: str | None
    professional_qualification: str | None
    teaching_levels: list[str]
    subjects: list[str]
    phone_last4: str | None
    phone: str | None = Field(
        default=None, description="Only on one person's page, for holders of staff.manage."
    )
    login: StaffLoginOut | None
    udise_missing: list[str] = Field(
        description="UDISE+ teacher fields still empty (teaching staff only)."
    )
    safety: StaffSafetyOut | None = Field(
        default=None, description="Only for holders of staff.safety.read."
    )
    created_at: dt.datetime
    updated_at: dt.datetime
    version: int


class StaffCountsOut(BaseModel):
    working: int
    left: int
    teaching: int
    without_login: int
    udise_incomplete: int


class StaffLoginChoiceOut(BaseModel):
    membership_id: uuid.UUID
    display_name: str


class StaffRegisterOut(BaseModel):
    items: list[StaffRecordOut]
    total: int = Field(
        description="People in the whole register; more than len(items) when the list is cut at "
        "the register's list limit (FR-QA5-169)."
    )
    counts: StaffCountsOut = Field(description="Of the whole register, never of the list.")
    catalogue: StaffCatalogueOut
    logins: list[StaffLoginChoiceOut] = Field(
        description="Active members not linked yet (holders of staff.manage only)."
    )
    can_manage: bool
    can_read_safety: bool
    today: dt.date


class StaffDocumentRefOut(BaseModel):
    id: uuid.UUID
    title: str | None = Field(description="Null when the caller cannot see the document.")


class StaffBriefOut(BaseModel):
    id: uuid.UUID
    full_name: str
    designation: str
    category: Category
    working: bool


class StaffVerificationOut(BaseModel):
    id: uuid.UUID
    staff_id: uuid.UUID
    kind: VerificationKind
    kind_label: str
    requested_on: dt.date | None
    received_on: dt.date | None
    issuer: str | None
    result: VerificationResult
    valid_until: dt.date | None
    state: StaffSafetyState
    document: StaffDocumentRefOut | None
    created_at: dt.datetime
    updated_at: dt.datetime
    version: int


class StaffVerificationsOut(BaseModel):
    staff: StaffBriefOut
    items: list[StaffVerificationOut]
    can_manage: bool


class StaffSafetyKindStateOut(BaseModel):
    kind: VerificationKind
    state: StaffSafetyState
    valid_until: dt.date | None


class StaffSafetyRowOut(BaseModel):
    staff: StaffBriefOut
    works_with_children: bool
    state: StaffSafetyState
    checks: list[StaffSafetyKindStateOut] = Field(description="One per required kind.")


class StaffSafetyCountsOut(BaseModel):
    working_with_children: int
    without_clear_checks: int = Field(
        description="Working with children without a current clear result for every required "
        "check (pending, missing, lapsed or adverse)."
    )
    due_soon: int
    lapsed: int
    pending: int
    adverse: int


class StaffSafetyOverviewOut(BaseModel):
    items: list[StaffSafetyRowOut]
    counts: StaffSafetyCountsOut
    required_kinds: list[StaffKindOut]
    due_soon_days: int
    can_manage: bool
    today: dt.date


class StaffTrainingOut(BaseModel):
    id: uuid.UUID
    held_on: dt.date
    topic: str
    topic_label: str
    label: str | None
    provider: str
    policy_id: uuid.UUID | None
    document: StaffDocumentRefOut | None
    attendees: int
    counts_for_wellbeing: bool
    status: Literal["recorded", "removed"]
    created_at: dt.datetime
    updated_at: dt.datetime
    version: int


class StaffTrainingDetailOut(StaffTrainingOut):
    attendee_list: list[StaffBriefOut]


class StaffTrainingsOut(BaseModel):
    items: list[StaffTrainingOut]
    topics: list[StaffTopicOut]
    can_manage: bool


class StaffCounts(BaseModel):
    """Counts only, for the CBSE disclosure and inspection packs (never names)."""

    enabled: bool
    working: int
    by_category: dict[str, int]
    teaching_by_professional_qualification: dict[str, int]
    teaching_by_academic_qualification: dict[str, int]
    working_with_children: int
    without_clear_checks: int


__all__ = [
    "StaffAttendanceWrite",
    "StaffBriefOut",
    "StaffCatalogueOut",
    "StaffCounts",
    "StaffCountsOut",
    "StaffDocumentRefOut",
    "StaffKeyLabelOut",
    "StaffKindOut",
    "StaffLoginChoiceOut",
    "StaffLoginOut",
    "StaffMemberWrite",
    "StaffRecordOut",
    "StaffRegisterOut",
    "StaffSafetyCountsOut",
    "StaffSafetyKindStateOut",
    "StaffSafetyOut",
    "StaffSafetyOverviewOut",
    "StaffSafetyRowOut",
    "StaffSafetyState",
    "StaffTopicOut",
    "StaffTrainingCreate",
    "StaffTrainingDetailOut",
    "StaffTrainingOut",
    "StaffTrainingsOut",
    "StaffVerificationCreate",
    "StaffVerificationOut",
    "StaffVerificationWrite",
    "StaffVerificationsOut",
]
