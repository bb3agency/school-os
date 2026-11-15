"""Pydantic v2 IO models for sponsor and scheme payers (docs/09 "Fees"; FM-11; FR-FEE-200..225).

A sponsor (a management scholarship, a trust, a company's CSR, alumni or another payer) pays part
or all of a student's fees. A sponsorship only says who pays a line: its approved share leaves
the family's dues and becomes the sponsor's; a sponsor payment is written as one gap-free receipt
per student account in the sponsor's name. Inputs forbid unknown fields and NFC-normalise + trim
text; money is exact (strings out). No Aadhaar number is ever accepted (the service checks).
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Annotated, Literal

from pydantic import BeforeValidator, Field, StringConstraints

from app.fees.schemas import (
    ConcessionBasis,
    CounterMode,
    ModeDetailsIn,
    Money,
    Note,
    PositiveMoney,
    _In,
    _nfc,
    _Out,
)

SponsorType = Literal["management_scholarship", "trust", "csr", "alumni", "other"]
SponsorshipStatus = Literal["pending", "approved", "rejected", "withdrawn", "ended"]

SponsorName = Annotated[
    str,
    BeforeValidator(_nfc),
    StringConstraints(min_length=2, max_length=120, pattern=r"^[^\x00-\x1f\x7f]*$"),
]
Contact = Annotated[
    str,
    BeforeValidator(_nfc),
    StringConstraints(min_length=1, max_length=300, pattern=r"^[^\x00-\x09\x0b-\x1f\x7f]*$"),
]
Pan = Annotated[
    str,
    BeforeValidator(lambda v: _nfc(v).upper() if isinstance(v, str) else v),
    StringConstraints(pattern=r"^[A-Z]{5}[0-9]{4}[A-Z]$"),
]
Gstin = Annotated[
    str,
    BeforeValidator(lambda v: _nfc(v).upper() if isinstance(v, str) else v),
    StringConstraints(pattern=r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$"),
]


# --- sponsors (FR-FEE-200..202) -------------------------------------------------------------------


class SponsorIn(_In):
    """A sponsor of the school. ``contact`` (a contact person, phone or e-mail; optional) is
    stored encrypted under the school's key. PAN and GSTIN are optional and printed on the
    sponsor's receipts and statement. Never an Aadhaar number."""

    name: SponsorName
    sponsor_type: SponsorType
    contact: Contact | None = None
    pan: Pan | None = None
    gstin: Gstin | None = None


class SponsorPatch(_In):
    """Change a sponsor (``If-Match``). ``contact``/``pan``/``gstin`` set to null clear them."""

    name: SponsorName | None = None
    sponsor_type: SponsorType | None = None
    contact: Contact | None = None
    pan: Pan | None = None
    gstin: Gstin | None = None
    active: bool | None = None


class SponsorOut(_Out):
    id: uuid.UUID
    name: str
    sponsor_type: SponsorType
    contact: str | None = Field(
        description="Shown to ``fee.manage`` and ``finance.read`` holders only (null otherwise)"
    )
    has_contact: bool
    pan: str | None
    gstin: str | None
    active: bool
    students_covered: int
    version: int


# --- sponsorships (FR-FEE-203..209) ---------------------------------------------------------------


class SponsorshipCreate(_In):
    """Ask for a sponsorship of one student fee account (a year; ``fee.concession.request``).

    ``head_ids`` null = every collectable fee head of the plan (never the late fee). The covered
    instalments are those due between ``starts_on`` and ``ends_on`` (both optional, inclusive).
    ``basis`` ``percent``: ``value`` % of each covered line's charge after concessions, rounded
    half up to the paisa; ``amount``: ``value`` rupees spread oldest line first. ``cap`` (optional)
    limits the total. Only what the family still owes can be sponsored; money already paid comes
    back through a refund, never here."""

    sponsor_id: uuid.UUID
    head_ids: list[uuid.UUID] | None = Field(default=None, min_length=1, max_length=60)
    starts_on: dt.date | None = None
    ends_on: dt.date | None = None
    basis: ConcessionBasis
    value: PositiveMoney
    cap: PositiveMoney | None = None
    reason: Note
    evidence_document_id: uuid.UUID | None = None


class SponsorshipEndIn(_In):
    reason: Note


class SponsoredLineOut(_Out):
    instalment_no: int
    label: str
    due_on: dt.date | None
    head_id: uuid.UUID | None
    head_name: str | None
    expected: Money
    paid: Money
    outstanding: Money


class SponsorshipOut(_Out):
    """A sponsorship. ``expected`` = the approved share (``total_amount``; a preview while
    pending), ``received`` = net of the sponsor's receipts (cancellations and refunds taken off),
    ``outstanding`` = what the sponsor still owes on lines the family no longer owes."""

    id: uuid.UUID
    sponsor_id: uuid.UUID
    sponsor_name: str
    account_id: uuid.UUID
    student_id: uuid.UUID
    student_name: str | None
    admission_no: str | None
    class_section: str | None
    academic_year_id: uuid.UUID
    head_ids: list[uuid.UUID] | None
    starts_on: dt.date | None
    ends_on: dt.date | None
    basis: ConcessionBasis
    value: Money
    cap: Money | None
    reason: str
    evidence_document_id: uuid.UUID | None
    status: SponsorshipStatus
    expected: Money
    received: Money
    outstanding: Money
    lines: list[SponsoredLineOut]
    requested_by: uuid.UUID
    requested_by_name: str | None
    requested_at: dt.datetime
    decided_by: uuid.UUID | None
    decided_by_name: str | None
    decided_at: dt.datetime | None
    decision_note: str | None
    ended_at: dt.datetime | None
    end_reason: str | None
    version: int


# --- sponsor payments (FR-FEE-210..214) -----------------------------------------------------------


class SponsorAllocationIn(_In):
    sponsorship_id: uuid.UUID
    amount: PositiveMoney


class SponsorPaymentIn(_In):
    """Record one payment from a sponsor (``fee.collect``; ``Idempotency-Key``): one receipt per
    student account, each in the sponsor's name, from the school's one gap-free series, dated
    today. ``allocations`` null = oldest sponsored line first across the sponsor's approved
    sponsorships; when given they must add up to ``amount`` and stay within what the sponsor
    owes on each. A UPI payment is one receipt (one UTR, one receipt): give one allocation."""

    sponsor_id: uuid.UUID
    amount: PositiveMoney
    mode: CounterMode
    mode_details: ModeDetailsIn = Field(default_factory=ModeDetailsIn)
    utr: Annotated[str, BeforeValidator(_nfc), StringConstraints(max_length=40)] | None = None
    allocations: list[SponsorAllocationIn] | None = Field(
        default=None, min_length=1, max_length=200
    )


class SponsorReceiptOut(_Out):
    receipt_id: uuid.UUID
    receipt_number: str
    sponsorship_id: uuid.UUID
    account_id: uuid.UUID
    student_name: str | None
    class_section: str | None
    amount: Money
    status: Literal["issued", "cancelled"]


class SponsorPaymentOut(_Out):
    id: uuid.UUID
    sponsor_id: uuid.UUID
    sponsor_name: str
    payment_date: dt.date
    amount: Money
    mode: CounterMode
    mode_details: dict[str, str]
    receipts: list[SponsorReceiptOut]
    recorded_by_name: str | None
    created_at: dt.datetime


# --- statement and reports (FR-FEE-215..220) ------------------------------------------------------


class StatementStudentOut(_Out):
    """One covered student on a sponsor's statement: the name and class only (the sponsor is a
    third party; docs/08 §22)."""

    sponsorship_id: uuid.UUID
    student_name: str
    class_section: str
    status: SponsorshipStatus
    expected: Money
    received: Money
    outstanding: Money


class StatementPaymentOut(_Out):
    payment_id: uuid.UUID
    payment_date: dt.date
    amount: Money
    mode: CounterMode
    receipt_numbers: list[str]


class SponsorStatementOut(_Out):
    sponsor_id: uuid.UUID
    sponsor_name: str
    sponsor_type: SponsorType
    pan: str | None
    gstin: str | None
    academic_year_id: uuid.UUID | None
    academic_year_label: str | None
    as_of: dt.date
    students: list[StatementStudentOut]
    payments: list[StatementPaymentOut]
    expected: Money
    received: Money
    outstanding: Money


class UtilisationRowOut(_Out):
    sponsor_id: uuid.UUID
    sponsor_name: str
    sponsor_type: SponsorType
    students: int
    expected: Money
    received: Money
    outstanding: Money
    utilisation_percent: Money = Field(description="received / expected * 100, 2 decimals")


class UtilisationOut(_Out):
    """Sponsor receivables and utilisation for the year (``finance.read`` or ``fee.manage``).
    Counts and amounts per sponsor; no student names."""

    academic_year_id: uuid.UUID | None
    academic_year_label: str | None
    as_of: dt.date
    rows: list[UtilisationRowOut]
    expected: Money
    received: Money
    outstanding: Money


__all__ = [
    "SponsorAllocationIn",
    "SponsorIn",
    "SponsorOut",
    "SponsorPatch",
    "SponsorPaymentIn",
    "SponsorPaymentOut",
    "SponsorReceiptOut",
    "SponsorStatementOut",
    "SponsorType",
    "SponsoredLineOut",
    "SponsorshipCreate",
    "SponsorshipEndIn",
    "SponsorshipOut",
    "SponsorshipStatus",
    "StatementPaymentOut",
    "StatementStudentOut",
    "UtilisationOut",
    "UtilisationRowOut",
]
