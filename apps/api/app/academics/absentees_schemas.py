"""Responses of the day's attendance across classes (FR-FIT-084)."""

from __future__ import annotations

import datetime as dt
import uuid

from pydantic import BaseModel, ConfigDict, Field

from app.academics.schemas import AttendanceStatus, RosterStudentOut


class _Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class DaySectionOut(_Out):
    """One class's strength that day, as the board outside the office carries it."""

    section_id: uuid.UUID
    label: str
    students: int = Field(description="Students on the roll that day")
    present: int
    late: int
    half_day: int
    absent: int
    leave: int
    not_marked: int = Field(description="Students of the roll without a mark")
    working: bool | None = Field(
        description="Whether the school calendar has a working day for this class; null without "
        "a calendar"
    )


class AwayStudentOut(_Out):
    student: RosterStudentOut
    section_id: uuid.UUID
    section_label: str
    status: AttendanceStatus = Field(description="absent, leave, half_day or late")
    days_in_a_row: int = Field(
        description="For an absent student: marked days absent in a row up to this day, this one "
        "included (looks 60 days back); 0 for the others"
    )


class DayAttendanceOut(_Out):
    on_date: dt.date
    school_name: str = Field(description="Printed at the top of the day's list")
    sections: list[DaySectionOut]
    away: list[AwayStudentOut]
