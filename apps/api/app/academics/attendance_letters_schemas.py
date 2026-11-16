"""Pydantic IO for the attendance-shortage parent letters (FT-07; FR-ATT-061..FR-ATT-080;
docs/09 "Attendance letters"). The register is append-only: there is no update model.
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.academics.schemas import RecordSectionOut, RosterStudentOut

AttendanceLetterKind = Literal["watch", "below_threshold", "final_notice"]
AttendanceLetterDelivery = Literal["handed", "posted", "whatsapp"]
AttendanceLetterStatus = Literal["watch", "at_risk", "short"]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class _Out(BaseModel):
    model_config = ConfigDict(frozen=True)


class AttendanceLettersIn(_In):
    """Issue one letter per chosen student of the section (``Idempotency-Key``)."""

    student_ids: list[uuid.UUID] = Field(min_length=1, max_length=200)
    kind: AttendanceLetterKind
    delivery: AttendanceLetterDelivery = Field(
        description="How the school delivers the letters: handed (or sent home), posted, or "
        "whatsapp (the optional WhatsApp message goes out for these)"
    )


class AttendanceLetterKindOut(_Out):
    code: AttendanceLetterKind
    label: str
    statuses: list[AttendanceLetterStatus] = Field(
        description="Eligibility statuses this kind may be issued for"
    )
    before_cutoff_only: bool = Field(description="Refused after the counting window's cut-off")


class AttendanceLetterDeliveryOut(_Out):
    code: AttendanceLetterDelivery
    label: str


class AttendanceLetterOut(_Out):
    id: uuid.UUID
    batch_id: uuid.UUID
    academic_year_id: uuid.UUID
    student: RosterStudentOut
    section: RecordSectionOut
    board: str
    kind: AttendanceLetterKind
    kind_label: str
    delivery: AttendanceLetterDelivery
    as_of: dt.date = Field(description="The date the figures are counted to")
    percent: float
    attended_days: int
    counted_days: int
    threshold_percent: int
    window_starts_on: dt.date
    cutoff_on: dt.date
    status: AttendanceLetterStatus = Field(description="The eligibility status when issued")
    rule_version: int
    text_version: int
    issued_by_name: str | None
    issued_at: dt.datetime


class AttendanceLetterBatchOut(_Out):
    batch_id: uuid.UUID
    section: RecordSectionOut
    kind: AttendanceLetterKind
    delivery: AttendanceLetterDelivery
    as_of: dt.date
    letters: list[AttendanceLetterOut]


class AttendanceLettersOut(_Out):
    academic_year_id: uuid.UUID
    items: list[AttendanceLetterOut] = Field(description="Newest first")
    total: int
    truncated: bool
    kinds: list[AttendanceLetterKindOut]
    deliveries: list[AttendanceLetterDeliveryOut]


__all__ = [
    "AttendanceLetterBatchOut",
    "AttendanceLetterDelivery",
    "AttendanceLetterDeliveryOut",
    "AttendanceLetterKind",
    "AttendanceLetterKindOut",
    "AttendanceLetterOut",
    "AttendanceLetterStatus",
    "AttendanceLettersIn",
    "AttendanceLettersOut",
]
