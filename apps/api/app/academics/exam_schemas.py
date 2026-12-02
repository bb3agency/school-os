"""Pydantic IO for the exam schedule, rooms, seating plans, hall tickets and invigilation duties
(docs/09 "Exam schedule and seating"; ADR-0074; FR-EXM-001..FR-EXM-050).

Inputs forbid unknown fields; every string and list is bounded. Responses carry ids, class and
subject names, dates and times, room names, seats, and the names and roll numbers the caller may
already see on the class roll; never fees, marks, phone numbers or any Aadhaar digit.
"""

from __future__ import annotations

import datetime as dt
import unicodedata
import uuid
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

SessionKey = Literal["FN", "AN"]
PlanStatus = Literal["draft", "locked"]
FileStatus = Literal["queued", "running", "ready", "failed", "expired"]
WarningCode = Literal["clash", "holiday", "outside_year", "not_working_day"]


def _nfc(value: str) -> str:
    return unicodedata.normalize("NFC", value).strip()


RoomName = Annotated[str, Field(min_length=1, max_length=60), AfterValidator(_nfc)]
Reason = Annotated[str, Field(min_length=1, max_length=500), AfterValidator(_nfc)]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


# --- schedule -------------------------------------------------------------------------------------


class ScheduleEntryIn(_In):
    """One paper: a class, a subject of the class's catalogue, a date, a session and the IST
    window. ``id`` and ``expected_version`` for a paper already saved (412 when it changed)."""

    id: uuid.UUID | None = None
    expected_version: int | None = Field(default=None, ge=1)
    class_id: uuid.UUID
    subject_id: uuid.UUID
    sits_on: dt.date
    session: SessionKey
    starts_at: dt.time | None = Field(
        default=None, description="IST, HH:MM; default the session's usual start."
    )
    ends_at: dt.time | None = Field(
        default=None, description="IST, HH:MM; default the session's usual end."
    )


class ScheduleWrite(_In):
    """The whole schedule of the exam: papers left out are removed. ``expected_schedule_version``:
    the ``schedule_version`` it was made from, so a paper someone else added or removed since
    is never undone by this save (412 ``schedule_changed``; FR-EXM-051)."""

    expected_schedule_version: str | None = Field(default=None, max_length=64)
    entries: list[ScheduleEntryIn] = Field(max_length=400)


class ScheduleWarningOut(BaseModel):
    code: WarningCode
    detail: str = Field(description="Plain words, e.g. the holiday's name.")


class ScheduleEntryOut(BaseModel):
    id: uuid.UUID
    class_id: uuid.UUID
    class_label: str
    subject_id: uuid.UUID
    subject_name: str
    sits_on: dt.date
    session: SessionKey
    starts_at: dt.time
    ends_at: dt.time
    warnings: list[ScheduleWarningOut]
    version: int


class SessionOut(BaseModel):
    sits_on: dt.date
    session: SessionKey
    classes: int = Field(description="Classes sitting a paper in this session.")
    plan_id: uuid.UUID | None
    plan_status: PlanStatus | None
    seated: int = Field(description="Students seated in the plan (0 without one).")


class SessionRuleOut(BaseModel):
    session: SessionKey
    label: str
    starts_at: dt.time
    ends_at: dt.time


class ExamSectionOut(BaseModel):
    id: uuid.UUID
    label: str = Field(description="e.g. Class IX A.")


class ExamClassOut(BaseModel):
    class_id: uuid.UUID
    class_label: str
    subjects: list[ExamSubjectOut]
    sections: list[ExamSectionOut] = Field(
        description="The class's sections whose hall tickets you can print."
    )


class ExamSubjectOut(BaseModel):
    id: uuid.UUID
    code: str
    name: str
    retired: bool = Field(
        default=False,
        description="No longer a subject of the class; listed while this exam has a paper of it.",
    )


class ExamScheduleOut(BaseModel):
    exam_id: uuid.UUID
    exam_name: str
    academic_year_id: uuid.UUID
    entries: list[ScheduleEntryOut] = Field(description="Papers of the classes you reach.")
    sessions: list[SessionOut]
    classes: list[ExamClassOut] = Field(
        description="The classes you reach with their catalogue subjects (for the grid)."
    )
    session_rules: list[SessionRuleOut]
    warnings: int = Field(description="Papers with at least one warning.")
    schedule_version: str = Field(
        description="Changes whenever a paper is added, changed or removed (send it back as "
        "``expected_schedule_version``)."
    )
    can_manage: bool


# --- rooms ----------------------------------------------------------------------------------------


class RoomIn(_In):
    name: RoomName
    bench_rows: int = Field(ge=1, le=40, description="Rows of benches, front to back.")
    bench_columns: int = Field(ge=1, le=12, description="Benches in a row, left to right.")
    seats_per_bench: int = Field(ge=1, le=3)


class RoomUpdate(RoomIn):
    active: bool = True


class RoomOut(BaseModel):
    id: uuid.UUID
    name: str
    bench_rows: int
    bench_columns: int
    seats_per_bench: int
    capacity: int
    active: bool
    version: int


class RoomsOut(BaseModel):
    items: list[RoomOut]


# --- seating plans --------------------------------------------------------------------------------


class SeatingPlanCreate(_In):
    """Make (or remake, while it is a draft) the plan of one session of the exam."""

    sits_on: dt.date
    session: SessionKey
    room_ids: list[uuid.UUID] = Field(
        min_length=1, max_length=60, description="Rooms in the order they fill."
    )


class SeatOut(BaseModel):
    student_id: uuid.UUID
    full_name: str | None
    roll_no: str | None
    admission_no: str | None
    class_id: uuid.UUID
    section_id: uuid.UUID
    section_label: str
    bench_row: int
    bench_column: int
    bench_seat: int
    label: str = Field(description="e.g. R2-B3-A (row 2, bench 3, seat A).")
    version: int


class InvigilatorOut(BaseModel):
    membership_id: uuid.UUID
    display_name: str


class PlanRoomOut(BaseModel):
    room_id: uuid.UUID
    name: str
    position: int
    bench_rows: int
    bench_columns: int
    seats_per_bench: int
    capacity: int
    seats: list[SeatOut]
    invigilators: list[InvigilatorOut]


class SeatingPlanOut(BaseModel):
    id: uuid.UUID
    exam_id: uuid.UUID
    exam_name: str
    sits_on: dt.date
    session: SessionKey
    status: PlanStatus
    algorithm: str
    students: int
    same_class_neighbours: int = Field(
        description="Pairs of neighbouring seats with two students of the same class."
    )
    sitting_now: int = Field(description="Students who sit this session today.")
    not_seated: int = Field(
        description="Students who sit now but have no seat (remake the plan to seat them)."
    )
    locked_at: dt.datetime | None
    unlocked_at: dt.datetime | None
    unlock_reason: str | None
    rooms: list[PlanRoomOut]
    version: int


class SeatMoveIn(_In):
    """Move a student to a seat of the plan; a student already there takes the first one's
    seat (a swap)."""

    student_id: uuid.UUID
    room_id: uuid.UUID
    bench_row: int = Field(ge=1, le=40)
    bench_column: int = Field(ge=1, le=12)
    bench_seat: int = Field(ge=1, le=3)


class PlanUnlockIn(_In):
    reason: Reason = Field(description="Why the printed plan must change. No Aadhaar numbers.")


class RoomDutyIn(_In):
    room_id: uuid.UUID
    membership_ids: list[uuid.UUID] = Field(max_length=4)


class DutiesWrite(_In):
    rooms: list[RoomDutyIn] = Field(max_length=60)


class InvigilatorsOut(BaseModel):
    items: list[InvigilatorOut]


class MyDutyOut(BaseModel):
    exam_id: uuid.UUID
    exam_name: str
    plan_id: uuid.UUID
    sits_on: dt.date
    session: SessionKey
    room_id: uuid.UUID
    room_name: str


class MyDutiesOut(BaseModel):
    items: list[MyDutyOut]


# --- hall tickets ---------------------------------------------------------------------------------


class HallTicketFileOut(BaseModel):
    export_id: uuid.UUID
    status: FileStatus
    error_code: str | None
    created_at: dt.datetime
    finished_at: dt.datetime | None
    expires_at: dt.datetime | None


class HallTicketDownloadOut(BaseModel):
    url: str
    expires_at: dt.datetime
    filename: str
    content_type: str


ExamClassOut.model_rebuild()

__all__ = [
    "DutiesWrite",
    "ExamClassOut",
    "ExamScheduleOut",
    "ExamSectionOut",
    "ExamSubjectOut",
    "FileStatus",
    "HallTicketDownloadOut",
    "HallTicketFileOut",
    "InvigilatorOut",
    "InvigilatorsOut",
    "MyDutiesOut",
    "MyDutyOut",
    "PlanRoomOut",
    "PlanStatus",
    "PlanUnlockIn",
    "RoomDutyIn",
    "RoomIn",
    "RoomOut",
    "RoomUpdate",
    "RoomsOut",
    "ScheduleEntryIn",
    "ScheduleEntryOut",
    "ScheduleWarningOut",
    "ScheduleWrite",
    "SeatMoveIn",
    "SeatOut",
    "SeatingPlanCreate",
    "SeatingPlanOut",
    "SessionKey",
    "SessionOut",
    "SessionRuleOut",
    "WarningCode",
]
