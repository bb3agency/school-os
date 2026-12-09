"""Pydantic v2 IO models of the fee follow-up log (docs/09 "Fees"; FM-09; ADR-0073;
FR-FEE-246..265; US-4601..).

Coded entries only plus an optional short note: what staff did, what came of it, a promise to pay
(by a date, amount optional) and a pause of fee reminders until a date with a coded reason. The
note is returned only to holders of ``fee.followup.record`` (``note`` is null for other readers,
who see ``has_note``). Inputs forbid unknown fields; money is exact (strings out). The codes are
also in ``app/fees/followups.yaml`` (a test keeps both lists equal).
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Annotated, Literal

from pydantic import BeforeValidator, Field, StringConstraints

from app.fees.schemas import FeeFollowupCounts, Money, PositiveMoney, _In, _nfc, _Out

FollowupAction = Literal[
    "call_made", "call_no_answer", "spoke_to_guardian", "visited_office", "record_only"
]
FollowupOutcome = Literal[
    "promised_to_pay",
    "hardship",
    "disputes_amount",
    "call_back_later",
    "wrong_number",
    "paid_elsewhere",
    "other",
]
PauseReason = Literal[
    "promise_agreed",
    "hardship",
    "dispute_under_review",
    "management_instruction",
    "family_emergency",
]
PromiseStatus = Literal["due", "kept", "broken"]
PromiseFilter = Literal["due", "broken", "kept", "open"]
# The dues list's follow-up filter (the screen's fixed words; FR-QA5-166).
DuesFollowupFilter = Literal["broken", "due", "none", "paused"]
# Length (followups.yaml note_max_length) and the Aadhaar refusal are checked by the service.
FollowupNote = Annotated[
    str,
    BeforeValidator(_nfc),
    StringConstraints(max_length=400, pattern=r"^[^\x00-\x09\x0b-\x1f\x7f]*$"),
]


class FeeFollowupIn(_In):
    """One entry (``fee.followup.record``; ``Idempotency-Key``). A correction names the entry it
    replaces in ``corrects_id`` and carries the right values (nothing is edited)."""

    entry_on: dt.date | None = Field(
        default=None, description="The day it happened (default today; up to 14 days back)."
    )
    action: FollowupAction
    outcome: FollowupOutcome | None = None
    promised_by: dt.date | None = Field(
        default=None, description="Needed with outcome promised_to_pay; refused otherwise."
    )
    promised_amount: PositiveMoney | None = None
    pause_until: dt.date | None = Field(
        default=None,
        description="Fee reminders (automatic, bulk and before exams) skip this account up to "
        "and including this day.",
    )
    pause_reason: PauseReason | None = None
    lift_pause: bool = Field(default=False, description="End the account's pause now.")
    corrects_id: uuid.UUID | None = None
    note: FollowupNote | None = Field(
        default=None,
        description="Optional short factual note (C2, encrypted; no Aadhaar numbers).",
    )


class FeeFollowupEntryOut(_Out):
    id: uuid.UUID
    account_id: uuid.UUID
    entry_on: dt.date
    action: FollowupAction
    outcome: FollowupOutcome | None
    promised_by: dt.date | None
    promised_amount: Money | None
    pause_until: dt.date | None
    pause_reason: PauseReason | None
    pause_lifted: bool
    corrects_id: uuid.UUID | None
    corrected: bool = Field(description="A later entry corrects this one (it no longer counts).")
    has_note: bool
    note: str | None = Field(
        description="The note, only for holders of fee.followup.record; null otherwise."
    )
    recorded_by_name: str | None
    created_at: dt.datetime


class FeePauseOut(_Out):
    until: dt.date
    reason: PauseReason
    entry_id: uuid.UUID


class FeePromiseOut(_Out):
    entry_id: uuid.UUID
    promised_on: dt.date
    promised_by: dt.date
    amount: Money | None
    paid_since: Money = Field(description="Receipts dated from the promise day on.")
    status: PromiseStatus


class FeeFollowupStateOut(_Out):
    """The account's follow-up state on ``as_of``: the pause in force, the latest promise and
    the last contact."""

    as_of: dt.date
    paused: FeePauseOut | None
    promise: FeePromiseOut | None
    last_contact_on: dt.date | None


class FeeFollowupLogOut(_Out):
    account_id: uuid.UUID
    student_id: uuid.UUID
    state: FeeFollowupStateOut
    entries: list[FeeFollowupEntryOut]
    total: int
    can_record: bool = Field(description="Whether the caller may add entries.")


class FeePromiseRow(_Out):
    account_id: uuid.UUID
    student_id: uuid.UUID
    display_name: str | None
    admission_no: str | None
    class_section: str | None
    academic_year_label: str | None
    earlier_year: bool
    promise: FeePromiseOut
    overdue: Money
    paused_until: dt.date | None
    last_contact_on: dt.date | None


class FeePromisesOut(_Out):
    """Promises to pay (latest per account), soonest first (``finance.read``)."""

    as_of: dt.date
    status: PromiseFilter
    rows: list[FeePromiseRow]
    due: int
    due_soon: int = Field(description="Not kept, due from today to the end of the window.")
    due_soon_days: int
    broken: int
    kept: int


__all__ = [
    "FeeFollowupCounts",
    "FeeFollowupEntryOut",
    "FeeFollowupIn",
    "FeeFollowupLogOut",
    "FeeFollowupStateOut",
    "FeePauseOut",
    "FeePromiseOut",
    "FeePromiseRow",
    "FeePromisesOut",
    "FollowupAction",
    "FollowupNote",
    "FollowupOutcome",
    "PauseReason",
    "PromiseFilter",
    "PromiseStatus",
]
