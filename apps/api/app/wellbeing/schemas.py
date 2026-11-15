"""Pydantic IO for the referral register (docs/09 "Student wellbeing referrals"; ADR-0062;
FR-WEL-031..FR-WEL-040).

Minimal fields: the date, the service referred to, who referred, the follow-up date, the status
and at most a short follow-up note. No diagnosis and no free notes. Inputs forbid unknown fields.
"""

from __future__ import annotations

import datetime as dt
import unicodedata
import uuid
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

Status = Literal["open", "followed_up", "closed"]


def _nfc(value: str | None) -> str | None:
    if value is None:
        return None
    out = unicodedata.normalize("NFC", value).strip()
    return out or None


Note = Annotated[
    str | None,
    Field(
        default=None,
        max_length=200,
        description="A short follow-up note (at most 200 characters). Never a diagnosis, never "
        "the child's words, never another child's name.",
    ),
    AfterValidator(_nfc),
]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ReferralSettingsUpdate(_In):
    """Switch the register on or off and choose the designated counsellor (principal only,
    recent MFA; ``If-Match``, ``W/"0"`` before the first save)."""

    enabled: bool
    counsellor_membership_id: uuid.UUID | None = Field(
        default=None,
        description="The staff member who keeps the register with the principal. They also "
        "need a role with wellbeing.referral.manage and student.read_basic.",
    )


class ReferralCreate(_In):
    student_id: uuid.UUID
    service_id: uuid.UUID = Field(description="A service from the school's wellbeing list.")
    referred_on: dt.date = Field(description="The day of the referral (not in the future).")
    follow_up_on: dt.date | None = Field(default=None, description="When to follow up.")
    note: Note = None


class ReferralUpdate(_In):
    """Record a follow-up or close the referral (every field; ``If-Match``)."""

    service_id: uuid.UUID
    follow_up_on: dt.date | None = None
    status: Status
    note: Note = None


class StaffRefOut(BaseModel):
    membership_id: uuid.UUID
    display_name: str | None
    active: bool


class ServiceRefOut(BaseModel):
    id: uuid.UUID
    kind: str
    kind_label: str
    name: str
    active: bool


class StudentRefOut(BaseModel):
    id: uuid.UUID
    display_name: str | None = Field(description="null when outside your reach.")
    admission_no: str | None
    class_section: str | None


class ReferralOut(BaseModel):
    id: uuid.UUID
    student: StudentRefOut
    service: ServiceRefOut | None
    referred_on: dt.date
    referred_by: StaffRefOut
    follow_up_on: dt.date | None
    follow_up_due: bool = Field(description="Open, and the follow-up date is today or past.")
    status: Status
    note: str | None
    closed_on: dt.date | None
    created_at: dt.datetime
    updated_at: dt.datetime
    version: int


class ReferralCountsOut(BaseModel):
    open: int
    followed_up: int
    follow_up_due: int


class ReferralsOut(BaseModel):
    items: list[ReferralOut]
    counts: ReferralCountsOut
    services: list[ServiceRefOut] = Field(description="Services a referral may name.")
    retention_days_after_leaving: int
    note_max_chars: int
    today: dt.date


class ReferralSettingsOut(BaseModel):
    enabled: bool
    counsellor: StaffRefOut | None
    can_change: bool = Field(description="You are the principal (only they switch or designate).")
    can_use: bool = Field(
        description="The register is on and you are the principal or the designated counsellor."
    )
    staff: list[StaffRefOut] = Field(
        description="Active staff (the counsellor picker; principal only)."
    )
    version: int = Field(description='0 until first saved (send If-Match W/"0").')


__all__ = [
    "ReferralCountsOut",
    "ReferralCreate",
    "ReferralOut",
    "ReferralSettingsOut",
    "ReferralSettingsUpdate",
    "ReferralUpdate",
    "ReferralsOut",
    "ServiceRefOut",
    "StaffRefOut",
    "Status",
    "StudentRefOut",
]
