"""Bodies and answers of the counter entry routes (FR-FIT-005..008; ``students/entry.py``)."""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.students.schemas import PersonName, PhoneText, ValueIn

_IN = ConfigDict(extra="forbid", frozen=True)


class NextNumberOut(BaseModel):
    admission_no: str | None = Field(
        description="The number after the last one of the latest series (ADM/2026/0142 -> "
        "ADM/2026/0143); null when the school has none yet. A proposal to check against the paper "
        "register."
    )


class EntryCheckIn(BaseModel):
    """What has been typed so far. In the body, never the URL (SEC-008)."""

    model_config = _IN

    full_name: PersonName | None = None
    dob: dt.date | None = None
    father_name: PersonName | None = None
    mother_name: PersonName | None = None
    phones: list[PhoneText] = Field(
        default_factory=list,
        max_length=3,
        description="Mobile numbers typed for the parents; one that is not a whole number yet is "
        "ignored.",
    )
    student_id: uuid.UUID | None = Field(
        default=None, description="The record being edited: left out of the answer."
    )


class ChildRef(BaseModel):
    student_id: uuid.UUID
    display_name: str | None
    admission_no: str | None
    status: str
    class_section: str | None


class SameChildOut(ChildRef):
    """A record, current or former, that may be the same child. Twins are two children: their names
    differ, so a record is only named here when the names are alike too."""

    reason: Literal["birth_date", "father"] = Field(
        description="birth_date: like name and the same date of birth. father: like name and the "
        "same father's name."
    )


class FamilyParentOut(BaseModel):
    guardian_id: uuid.UUID
    full_name: str
    relationship: str
    relation_detail: str | None
    is_primary: bool


class FamilyOut(BaseModel):
    """Children who share a parent record, and all their parents."""

    reason: Literal["phone", "parents_names"]
    children: list[ChildRef]
    parents: list[FamilyParentOut]


class EntryCheckOut(BaseModel):
    same_child: list[SameChildOut]
    families: list[FamilyOut]


class DetailsIn(BaseModel):
    """Several details of one child, each with its source, recorded together or not at all."""

    model_config = _IN

    values: list[ValueIn] = Field(min_length=1, max_length=40)


class DetailsRecorded(BaseModel):
    """Ids and counts only: the replay record of the Idempotency-Key keeps this body."""

    student_id: uuid.UUID
    student_version: int
    recorded: int = Field(description="How many were new; the same value again is not counted.")
