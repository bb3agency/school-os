"""Pydantic v2 IO models for contact update requests (FP-06; FR-MSG-076..085; docs/09 §4
"Messaging").

Responses carry a guardian's numbers as their last four digits only (C3 phone; FR-MSG-017,
FR-MSG-081); names appear only when the reader may read the student (``students.summaries``).
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.messaging.config import OptinCategory, RejectReason

ContactChangeStatus = Literal["issued", "pending", "approved", "rejected", "superseded", "expired"]
CheckReason = Literal["number_not_on_whatsapp", "repeated_failures"]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class _Out(BaseModel):
    model_config = ConfigDict(frozen=True)


class ContactChangeRejectIn(_In):
    """Why the office refused the request (a code; no free text about the family)."""

    reason: RejectReason


class ContactStudentOut(_Out):
    student_id: uuid.UUID
    name: str | None
    class_section: str | None


class ContactChangeOut(_Out):
    """A change-of-number slip and the request it became (FR-MSG-081). ``old_last4``: the
    number the school had when the slip was printed; ``new_last4``: the number the parent wrote
    from. ``number_on_record``: another guardian of the school already has the new number (a
    pending request only)."""

    id: uuid.UUID
    guardian_id: uuid.UUID
    guardian_name: str | None
    relationship: str | None
    students: list[ContactStudentOut]
    categories: list[OptinCategory]
    status: ContactChangeStatus
    old_last4: str | None
    new_last4: str | None
    number_on_record: bool
    issued_at: dt.datetime
    expires_at: dt.datetime
    requested_at: dt.datetime | None
    decide_by: dt.datetime | None
    decided_at: dt.datetime | None
    decided_by_name: str | None
    reject_reason: RejectReason | None
    version: int


class ContactChangePage(_Out):
    items: list[ContactChangeOut]
    truncated: bool


class NumberToCheckOut(_Out):
    """A guardian whose current number looks wrong (FR-MSG-084): the last messages to it failed.
    The office checks the number with the family or prints a change-of-number slip."""

    guardian_id: uuid.UUID
    guardian_name: str | None
    relationship: str | None
    students: list[ContactStudentOut]
    phone_last4: str | None
    reason: CheckReason
    failed_count: int
    last_failed_at: dt.datetime
    open_change_status: Literal["issued", "pending"] | None


class NumbersToCheckOut(_Out):
    items: list[NumberToCheckOut]
    truncated: bool


__all__ = [
    "CheckReason",
    "ContactChangeOut",
    "ContactChangePage",
    "ContactChangeRejectIn",
    "ContactChangeStatus",
    "ContactStudentOut",
    "NumberToCheckOut",
    "NumbersToCheckOut",
]
