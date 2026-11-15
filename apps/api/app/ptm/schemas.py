"""Pydantic IO for parent-teacher meetings (docs/09 "Parent-teacher meetings"; FR-PTM-001..
FR-PTM-030). Inputs forbid unknown fields; every string and list is bounded. Responses carry
ids, names the caller may already see on the class roll, slot times and counts; never marks,
remarks, phone numbers or opt-in details.
"""

from __future__ import annotations

import datetime as dt
import unicodedata
import uuid
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

Period = Annotated[
    str,
    Field(
        pattern=r"^(T[1-4]|annual)$",
        max_length=6,
        description="The report-card period the meeting discusses (T1..T4 or annual).",
    ),
]
Status = Literal["planned", "cancelled"]
PackStatus = Literal["queued", "running", "ready", "failed", "expired"]


def _nfc(value: str) -> str:
    return unicodedata.normalize("NFC", value).strip()


Title = Annotated[str, Field(min_length=1, max_length=120), AfterValidator(_nfc)]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class PtmEventWrite(_In):
    """A meeting's details. The time window is in IST; slots start at ``starts_at`` and every
    ``slot_minutes`` after it, and end by ``ends_at``."""

    title: Title
    period: Period
    held_on: dt.date = Field(description="The meeting day (IST).")
    starts_at: dt.time = Field(description="When the first slot starts (IST, HH:MM).")
    ends_at: dt.time = Field(description="When the last slot must end (IST, HH:MM).")
    slot_minutes: int | None = Field(
        default=None, ge=5, le=60, description="Minutes per family (default 10)."
    )
    section_ids: list[uuid.UUID] = Field(min_length=1, max_length=60)
    attendance_from: dt.date | None = Field(
        default=None,
        description="First day of the attendance summary in the pack (default: the year start).",
    )
    attendance_to: dt.date | None = Field(
        default=None,
        description="Last day of the attendance summary (default: the day before the meeting).",
    )


class PtmEventUpdate(PtmEventWrite):
    """Change a meeting (``If-Match``). Removing a section deletes its slots; a section whose
    attendance was ticked cannot be removed (409 ``attendance_recorded``)."""

    status: Status = "planned"


class PtmSectionSummaryOut(BaseModel):
    section_id: uuid.UUID
    label: str = Field(description="Class and section, e.g. Class IX A.")
    students: int = Field(description="Students actively enrolled now.")
    slots: int = Field(description="Students with a slot.")
    came: int
    did_not_come: int
    not_marked: int = Field(description="Students with a slot whose attendance is not ticked.")


class PtmEventOut(BaseModel):
    id: uuid.UUID
    academic_year_id: uuid.UUID
    title: str
    period: str
    held_on: dt.date
    starts_at: dt.time
    ends_at: dt.time
    slot_minutes: int
    attendance_from: dt.date
    attendance_to: dt.date
    status: Status
    sections: list[PtmSectionSummaryOut] = Field(
        description="The invited sections the caller reaches, with counts."
    )
    created_at: dt.datetime
    updated_at: dt.datetime
    version: int


class PtmEventsOut(BaseModel):
    items: list[PtmEventOut]


class PtmGuardianOut(BaseModel):
    name: str
    relationship: str


class PtmStudentOut(BaseModel):
    student_id: uuid.UUID
    full_name: str | None
    admission_no: str | None
    roll_no: str | None
    guardians: list[PtmGuardianOut]
    slot_id: uuid.UUID | None = Field(description="Null until slots are made for the section.")
    starts_at: dt.time | None
    attended: bool | None = Field(description="Null until staff tick it on the day.")
    slot_version: int | None


class PtmSectionOut(BaseModel):
    ptm_id: uuid.UUID
    section_id: uuid.UUID
    label: str
    title: str
    period: str
    held_on: dt.date
    starts_at: dt.time
    ends_at: dt.time
    slot_minutes: int
    status: Status
    slot_times: list[dt.time] = Field(description="Every slot start time in the window.")
    students: list[PtmStudentOut]
    can_manage: bool = Field(description="Whether the caller may change slots.")
    can_mark: bool = Field(description="Whether the caller may tick attendance.")


class PtmSlotsGenerateIn(_In):
    """Give every student of the section without a slot one, in roll-number order, spread
    evenly over the window. ``replace``: give every student a new slot (refused once attendance
    is ticked)."""

    replace: bool = False


class PtmSlotEntryIn(_In):
    student_id: uuid.UUID
    starts_at: dt.time
    expected_version: int | None = Field(
        default=None, ge=1, description="The slot's version as read (412 slots_changed)."
    )


class PtmSlotsWrite(_In):
    entries: list[PtmSlotEntryIn] = Field(min_length=1, max_length=200)


class PtmAttendanceEntryIn(_In):
    student_id: uuid.UUID
    attended: bool | None = Field(description="true: came; false: did not come; null: clear.")
    expected_version: int | None = Field(default=None, ge=1)


class PtmAttendanceWrite(_In):
    entries: list[PtmAttendanceEntryIn] = Field(min_length=1, max_length=200)


class PtmPackIn(_In):
    """Make the section's pack (one PDF)."""

    include_report_cards: bool = Field(
        default=True,
        description="Include the section's approved report cards for the meeting's period "
        "(only for holders of report_card.read for the section).",
    )


class PtmPackFileOut(BaseModel):
    export_id: uuid.UUID
    status: PackStatus
    error_code: str | None
    created_at: dt.datetime
    finished_at: dt.datetime | None
    expires_at: dt.datetime | None


class PtmPackDownloadOut(BaseModel):
    url: str
    expires_at: dt.datetime
    filename: str
    content_type: str


__all__ = [
    "PackStatus",
    "Period",
    "PtmAttendanceEntryIn",
    "PtmAttendanceWrite",
    "PtmEventOut",
    "PtmEventUpdate",
    "PtmEventWrite",
    "PtmEventsOut",
    "PtmGuardianOut",
    "PtmPackDownloadOut",
    "PtmPackFileOut",
    "PtmPackIn",
    "PtmSectionOut",
    "PtmSectionSummaryOut",
    "PtmSlotEntryIn",
    "PtmSlotsGenerateIn",
    "PtmSlotsWrite",
    "PtmStudentOut",
    "Status",
]
