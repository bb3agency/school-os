"""Pydantic v2 IO models for UPI Autopay (docs/09 "UPI Autopay"; FR-FEE-180..199; ADR-0064).

Inputs forbid unknown fields. Money is exact ``Decimal`` rupees (strings out). No response carries
a payer detail (UPI ID, bank, phone, email) or a provider secret: SchoolOS stores none (ADR-0064
decision 4). The provider ids are not shown to staff either (the mandate code identifies a
mandate on the screen and in the provider's dashboard notes).
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.fees.schemas import InstalmentNo, Money

MandateStatus = Literal["created", "active", "paused", "cancelled", "rejected", "expired"]
DebitStatus = Literal["notified", "paid", "failed", "cancelled", "exception"]
CancelReason = Literal["parent_request", "left_school", "fee_change", "other"]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class _Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class AutopayPlanOut(_Out):
    """A fee plan and whether Autopay may be (and is) on for it (FR-FEE-181)."""

    plan_id: uuid.UUID
    name: str
    academic_year_id: uuid.UUID
    class_id: uuid.UUID
    instalments: int
    monthly: bool = Field(description="Consecutive due dates about a month apart.")
    enabled: bool
    largest_instalment: Money = Field(
        description="The largest instalment without late fees; above the limit it is debited "
        "in part (the rest is paid at the office)."
    )


class AutopaySettingsOut(_Out):
    enabled: bool
    payments_connected: bool
    limit: Money = Field(description="Most one debit may take (RBI e-mandate framework, 2026).")
    min_notice_hours: int
    notify_days_before_due: int
    max_attempts: int
    plans: list[AutopayPlanOut]
    version: int = Field(description="0 until the school first saves the switch.")


class AutopaySettingsIn(_In):
    enabled: bool


class AutopayPlanIn(_In):
    enabled: bool


class AutopayInviteIn(_In):
    guardian_id: uuid.UUID


class AutopayInviteOut(_Out):
    """The parent link to start Autopay, shown once to the office (never stored in clear)."""

    url: str
    expires_at: dt.datetime


class AutopayCancelIn(_In):
    reason: CancelReason


class AutopayDebitOut(_Out):
    id: uuid.UUID
    instalment_no: int
    due_on: dt.date
    attempt_no: int
    amount: Money
    status: DebitStatus
    notified_at: dt.datetime
    debit_after: dt.datetime
    outcome_at: dt.datetime | None
    failure_code: str | None
    receipt_id: uuid.UUID | None
    receipt_number: str | None
    next_attempt_on: dt.date | None


class AutopayNextDebit(_Out):
    instalment_no: int
    due_on: dt.date
    amount: Money
    status: Literal["planned", "notified", "retry"]
    on: dt.date = Field(description="When the debit is requested (planned) or due (notified).")


class AutopayMandateOut(_Out):
    id: uuid.UUID
    account_id: uuid.UUID
    student_id: uuid.UUID
    student_name: str | None
    class_section: str | None
    admission_no: str | None
    mandate_code: str
    status: MandateStatus
    max_amount: Money
    pause_source: Literal["school", "payer"] | None
    cancel_source: Literal["payer", "school", "provider"] | None
    cancel_reason: str | None
    failure_code: str | None
    created_at: dt.datetime
    activated_at: dt.datetime | None
    paused_at: dt.datetime | None
    cancelled_at: dt.datetime | None
    next_debit: AutopayNextDebit | None
    failed_debits: int
    paid_debits: int
    last_failure_code: str | None
    version: int


class AutopayMandateDetailOut(AutopayMandateOut):
    debits: list[AutopayDebitOut]


class AutopayMandatePage(_Out):
    items: list[AutopayMandateOut]
    next_cursor: str | None


class AutopayAccountOut(_Out):
    """The Autopay box of the fee account screen: the newest mandate (if any) and whether a
    parent link may be made now."""

    available: bool = Field(description="School switch on, plan enabled, payments connected.")
    mandate: AutopayMandateOut | None


__all__ = [
    "AutopayAccountOut",
    "AutopayCancelIn",
    "AutopayDebitOut",
    "AutopayInviteIn",
    "AutopayInviteOut",
    "AutopayMandateDetailOut",
    "AutopayMandateOut",
    "AutopayMandatePage",
    "AutopayNextDebit",
    "AutopayPlanIn",
    "AutopayPlanOut",
    "AutopaySettingsIn",
    "AutopaySettingsOut",
    "CancelReason",
    "DebitStatus",
    "InstalmentNo",
    "MandateStatus",
]
