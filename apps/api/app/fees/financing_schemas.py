"""Pydantic IO for fee financing settlements (docs/09 "Fees"; FR-FEE-160..179; ADR-0063).

Money is ``Decimal`` rupees with two decimals. Partner references and settlement references are
short codes (letters, digits, ``/ _ . -``); nothing here carries an Aadhaar number, a bank
account number or a family's loan details: the partner owns the EMI schedule.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints

from app.fees.schemas import (
    AllocationIn,
    InstalmentNo,
    Money,
    Note,
    PositiveMoney,
    _nfc,
)

FinancedStatus = Literal["awaiting", "settled", "withdrawn", "clawed_back"]
LineStatus = Literal["posted", "needs_review", "ignored"]
ReviewReason = Literal[
    "no_student",
    "several_students",
    "no_account",
    "account_closed",
    "no_financed_payment",
    "several_financed_payments",
    "amount_differs",
    "exceeds_due",
    "not_collectable",
]
IgnoreReason = Literal["not_a_fee", "paid_otherwise", "partner_error", "other"]
WithdrawReason = Literal["loan_not_approved", "parent_paid_otherwise", "entered_by_mistake"]
PartnerKey = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,39}$")]
_NO_CONTROL = r"^[^\x00-\x1f\x7f]*$"
PartnerName = Annotated[
    str, BeforeValidator(_nfc), StringConstraints(min_length=1, max_length=80, pattern=_NO_CONTROL)
]
AccountRef = Annotated[
    str,
    BeforeValidator(_nfc),
    StringConstraints(min_length=1, max_length=120, pattern=_NO_CONTROL),
]
Reference = Annotated[
    str,
    BeforeValidator(lambda v: _nfc(v) if isinstance(v, str) else v),
    StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9/_.-]{0,39}$"),
]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class _Out(BaseModel):
    model_config = ConfigDict(from_attributes=True, frozen=True)


# --- settings and partners (FR-FEE-160..162) ------------------------------------------------------


class CatalogueEntryOut(_Out):
    key: str
    name: str
    verified: bool = Field(description="False: not confirmed with the partner or a pilot school")


class FinancingSettingsIn(_In):
    enabled: bool = Field(description="The school records settlements of fee financing partners")


class FinancingSettingsOut(_Out):
    enabled: bool
    configured: bool = Field(description="False until the switch was saved once (off)")
    catalogue: list[CatalogueEntryOut]
    settlement_file_verified: bool
    version: int
    updated_at: dt.datetime | None


class PartnerIn(_In):
    partner_key: PartnerKey = Field(description="A key of the catalogue (``other``: type a name)")
    display_name: PartnerName | None = Field(
        default=None, description="Required for ``other``; the catalogue name otherwise"
    )
    settlement_account_ref: AccountRef | None = Field(
        default=None,
        description="Where the partner settles, as the school wants to see it (e.g. 'Current "
        "account ending 4321'); never a full account number",
    )


class PartnerPatch(_In):
    display_name: PartnerName | None = None
    settlement_account_ref: AccountRef | None = None
    clear_settlement_account_ref: bool = False
    active: bool | None = None


class PartnerOut(_Out):
    id: uuid.UUID
    partner_key: str
    display_name: str
    settlement_account_ref: str | None
    active: bool
    verified: bool
    version: int


# --- financed payments (FR-FEE-163..166) ----------------------------------------------------------


class FinancedPaymentIn(_In):
    """What a partner will settle for this account: the instalments and heads it covers (each
    within what is due now; collectable heads only)."""

    partner_id: uuid.UUID
    partner_ref: Reference | None = Field(
        default=None, description="The partner's application or loan id (for matching)"
    )
    allocations: list[AllocationIn] = Field(min_length=1, max_length=60)


class FinancedLineOut(_Out):
    instalment_no: InstalmentNo
    head_id: uuid.UUID | None
    label: str
    head_name: str
    amount: Money


class FinancedPaymentOut(_Out):
    id: uuid.UUID
    account_id: uuid.UUID
    student_id: uuid.UUID
    student_name: str | None
    admission_no: str | None
    class_section: str | None
    partner_id: uuid.UUID
    partner_name: str
    partner_ref: str | None
    amount: Money
    allocations: list[FinancedLineOut]
    status: FinancedStatus
    receipt_id: uuid.UUID | None
    receipt_number: str | None
    settled_on: dt.date | None = Field(description="The partner's settlement date")
    received: Money | None = Field(description="What the partner paid the school")
    deduction: Money | None = Field(description="The partner's fee or subvention kept back")
    requested_by_name: str | None
    requested_at: dt.datetime
    version: int


class FinancedWithdrawIn(_In):
    reason_code: WithdrawReason


class ManualSettlementIn(_In):
    """The partner's settlement of this financed payment, typed from its report or advice."""

    settlement_date: dt.date
    reference: Reference = Field(description="The partner's settlement reference or UTR")
    amount: PositiveMoney = Field(description="What the partner paid the school")
    deduction: Money = Field(
        default=Decimal("0.00"), ge=0, description="The partner's fee or subvention kept back"
    )


class ClawbackIn(_In):
    """The partner took the settlement back: the receipt goes to the cancellation maker-checker."""

    reason: Note


# --- settlement imports and review (FR-FEE-167..173) ----------------------------------------------


class SettlementImportIn(_In):
    partner_id: uuid.UUID
    document_id: uuid.UUID = Field(description="An import_file the caller uploaded (CSV or XLSX)")


class SettlementImportOut(_Out):
    id: uuid.UUID
    partner_id: uuid.UUID
    partner_name: str
    source: Literal["csv", "manual"]
    line_count: int
    posted_count: int
    review_count: int
    duplicate_count: int
    imported_by_name: str | None
    imported_at: dt.datetime


class CandidateOut(_Out):
    financed_payment_id: uuid.UUID
    student_name: str | None
    admission_no: str | None
    class_section: str | None
    partner_ref: str | None
    amount: Money


class SettlementLineOut(_Out):
    id: uuid.UUID
    import_id: uuid.UUID
    partner_id: uuid.UUID
    partner_name: str
    line_no: int
    settlement_date: dt.date
    reference: str
    admission_no: str | None
    partner_student_ref: str | None
    amount: Money
    deduction: Money
    gross_amount: Money
    status: LineStatus
    review_reason: ReviewReason | None
    financed_payment_id: uuid.UUID | None
    receipt_id: uuid.UUID | None
    receipt_number: str | None
    ignore_reason: IgnoreReason | None
    candidates: list[CandidateOut] = Field(
        default_factory=list, description="Awaiting financed payments this line may settle"
    )
    version: int


class SettlementImportDetailOut(_Out):
    settlement: SettlementImportOut
    lines: list[SettlementLineOut]
    skipped_cells: int = Field(
        default=0,
        description="Cells of the uploaded report not read because they hold a full Aadhaar "
        "number. Only in the answer to the upload.",
    )


class SettlementReviewOut(_Out):
    lines: list[SettlementLineOut]
    total: int


class LineMatchIn(_In):
    financed_payment_id: uuid.UUID


class LineIgnoreIn(_In):
    reason: IgnoreReason


# --- report (FR-FEE-174..176) ---------------------------------------------------------------------


class FinancingMonthOut(_Out):
    month: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}$")
    settled_count: int
    financed: Money = Field(description="Fees settled through partners (receipts)")
    received: Money = Field(description="What partners paid the school")
    subvention: Money = Field(description="The school's financing cost")
    clawed_back_count: int
    clawed_back: Money
    subvention_reversed: Money


class FinancingPartnerTotalOut(_Out):
    partner_id: uuid.UUID
    partner_name: str
    settled_count: int
    financed: Money
    subvention: Money


class FinancingReportOut(_Out):
    date_from: dt.date
    date_to: dt.date
    months: list[FinancingMonthOut]
    partners: list[FinancingPartnerTotalOut]
    financed: Money
    received: Money
    subvention: Money
    clawed_back: Money
    unmatched_count: int = Field(description="Settlement lines waiting for review")
    unmatched_total: Money
    awaiting_count: int = Field(description="Financed payments not settled yet")
    awaiting_total: Money


__all__ = [
    "CandidateOut",
    "CatalogueEntryOut",
    "ClawbackIn",
    "FinancedLineOut",
    "FinancedPaymentIn",
    "FinancedPaymentOut",
    "FinancedStatus",
    "FinancedWithdrawIn",
    "FinancingMonthOut",
    "FinancingPartnerTotalOut",
    "FinancingReportOut",
    "FinancingSettingsIn",
    "FinancingSettingsOut",
    "IgnoreReason",
    "LineIgnoreIn",
    "LineMatchIn",
    "LineStatus",
    "ManualSettlementIn",
    "PartnerIn",
    "PartnerOut",
    "PartnerPatch",
    "ReviewReason",
    "SettlementImportDetailOut",
    "SettlementImportIn",
    "SettlementImportOut",
    "SettlementLineOut",
    "SettlementReviewOut",
]
