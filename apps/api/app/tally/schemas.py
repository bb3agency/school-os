"""Pydantic IO for the Tally connector (docs/09 Tally connector; ADR-0032; FR-TALLY-001..010).

School side (staff sessions) and agent side (``/edge/tally/*``, device-signed). Agent bodies are
strict (unknown fields rejected); text is NFC-normalised and trimmed. Money is ``Decimal`` with
two places (INR), never a float; a positive balance is what the party owes the school.
"""

from __future__ import annotations

import datetime as dt
import unicodedata
import uuid
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StrictBool, field_validator

from app.core.redaction import mask_aadhaar
from app.core.textnorm import nfc
from app.tally.config import VERSION_PATTERN

DeviceStatus = Literal["active", "revoked"]
LinkFilter = Literal["all", "linked", "unlinked"]
MAX_AMOUNT = Decimal("999999999999.99")


# Bidi overrides and isolates, marks and invisible separators (ZWJ/ZWNJ stay: Indic scripts use
# them).
_FORMAT_CHARS = frozenset(
    map(chr, (0x200B, 0x200E, 0x200F, *range(0x202A, 0x202F), *range(0x2066, 0x206A), 0xFEFF))
)


def _clean(value: Any) -> Any:
    """NFC, trimmed, no control or bidi format characters, Aadhaar-like numbers masked.

    Agent text is the school's own Tally data typed by people (audit 2026-10-06 R-08): a ledger
    name may hold an Aadhaar number (invariant 4) or characters that make one ledger look like
    another. It is cleaned, never refused, so one ledger cannot stop a whole sync."""
    if not isinstance(value, str):
        return value
    text = "".join(
        c for c in nfc(value) if c not in _FORMAT_CHARS and unicodedata.category(c) != "Cc"
    )
    return mask_aadhaar(text).strip()


Text = Annotated[str, BeforeValidator(_clean)]
TallyName = Annotated[Text, Field(min_length=1, max_length=200)]
Amount = Annotated[Decimal, Field(max_digits=14, decimal_places=2, ge=-MAX_AMOUNT, le=MAX_AMOUNT)]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class _Out(BaseModel):
    model_config = ConfigDict(frozen=True)


# --- school side ----------------------------------------------------------------------------------


class EnrolmentCodeCreate(_In):
    device_name: Annotated[Text, Field(min_length=1, max_length=80)] = "Office PC"
    """A label for the PC (e.g. "Accounts PC"); shown on the connector screen."""


class EnrolmentCodeOut(_Out):
    """Shown ONCE: SchoolOS keeps only a hash of the code (ADR-0032 §2)."""

    id: uuid.UUID
    code: str = Field(description="12 characters, grouped XXXX-XXXX-XXXX; valid once")
    device_name: str
    expires_at: dt.datetime


class DeviceOut(_Out):
    id: uuid.UUID
    name: str
    status: DeviceStatus
    agent_version: str | None
    platform: str | None
    tally_product: str | None
    enrolled_at: dt.datetime
    revoked_at: dt.datetime | None
    last_seen_at: dt.datetime | None
    last_sync_at: dt.datetime | None
    silent: bool = Field(description="Active, and no call for longer than the silence limit")
    outdated: bool = Field(description="Older than the minimum agent version; it stops syncing")
    auto_update: bool = Field(
        description="Install verified updates automatically (off: the agent only notifies)"
    )
    update_available: str | None = Field(
        description="The newer agent version SchoolOS offers this active agent, else null"
    )
    version: int


class ConnectorStatus(_Out):
    """The connector at a glance. Money totals only for school-wide ``finance.read`` holders."""

    devices_active: int
    silent: bool
    last_sync_at: dt.datetime | None
    as_of: dt.date | None
    company: str | None
    groups_selected: int
    parties: int
    parties_linked: int
    parties_unlinked: int
    total_due: Decimal | None
    unlinked_due: Decimal | None


class GroupOut(_Out):
    id: uuid.UUID
    company: str
    name: str
    parent: str | None
    present: bool
    selected: bool
    version: int


class GroupSelectionIn(_In):
    """The groups whose party ledgers the agent may send (all of one company). Replaces the
    current selection; an empty list stops the sync of parties."""

    company: TallyName
    group_ids: list[uuid.UUID] = Field(max_length=100)


class LinkedStudentOut(_Out):
    student_id: uuid.UUID
    display_name: str | None
    admission_no: str | None
    class_section: str | None


class PartyOut(_Out):
    id: uuid.UUID
    ledger_name: str
    group_name: str
    closing_balance: Decimal | None = Field(
        description="Positive: the party owes the school. Null without school-wide finance.read"
    )
    as_of: dt.date
    present: bool
    links: list[LinkedStudentOut]


class PartyDetail(PartyOut):
    candidates: list[LinkedStudentOut] = Field(
        description="Students whose name, admission number or class appears in the ledger name. "
        "Suggestions only: a person links (ADR-0032 §6)."
    )


class PartySearchIn(_In):
    query: Annotated[Text, Field(min_length=1, max_length=100)]
    link: LinkFilter = "all"


class LinkIn(_In):
    student_id: uuid.UUID


class DueBillOut(_Out):
    """One pending bill (Tally bill-wise allocation) of a linked ledger (D63)."""

    ledger_name: str
    reference: str = Field(description="Tally's bill name, e.g. the term it was raised for")
    bill_date: dt.date | None
    due_date: dt.date | None = Field(
        description="Tally's due date (or bill date + credit period); null when Tally has none"
    )
    pending: Decimal = Field(description="Positive: still owed to the school")
    overdue: bool = Field(description="Pending, and the due date is before today (IST)")
    shared: bool = Field(
        description="The ledger is also linked to another student (a family ledger; D54)"
    )


class StudentDuesOut(_Out):
    student_id: uuid.UUID
    display_name: str | None
    admission_no: str | None
    class_section: str | None
    total_due: Decimal = Field(
        description="Sum of this student's linked ledgers, a shared (family) ledger included in "
        "full (D54)."
    )
    ledgers: int
    as_of: dt.date
    shared_ledger: bool = Field(
        description="At least one of this student's ledgers is also linked to another student "
        "(a family ledger shared by siblings; D54)."
    )
    shared_with: int = Field(
        description="How many other students the caller can see share one of this student's "
        "ledgers (0 if none; siblings outside the caller's student scope are not counted)."
    )
    bills: list[DueBillOut] = Field(
        default_factory=list,
        description="Pending bills of this student's ledgers, by due date (D63). Empty when "
        "Tally keeps no bill-wise details for them: the total is then the ledgers' balance. "
        "The total stays the ledgers' balance either way.",
    )
    overdue_due: Decimal = Field(
        default=Decimal("0.00"),
        description="Sum of the overdue bills' pending amounts (a shared ledger in full; D54)",
    )
    overdue_bills: int = 0


class ClassDuesOut(_Out):
    class_id: uuid.UUID | None = Field(
        description="Null for students with no current class or one the caller cannot see."
    )
    class_name: str | None
    students_with_dues: int
    total_due: Decimal = Field(
        description="Each ledger once: a ledger shared by children of this class counts once (D54)."
    )


class DuesTotals(_Out):
    students_with_dues: int
    total_due: Decimal = Field(
        description="Each ledger once (D54): a family ledger linked to several children counts "
        "once, so this is not the sum of the students' totals nor of the class totals."
    )
    unlinked_parties: int
    unlinked_due: Decimal
    as_of: dt.date | None
    classes: list[ClassDuesOut] = Field(
        description="Totals per class, in class order. A ledger shared across two classes "
        "counts once in each, and once in the school total (D54)."
    )


class DuesPage(_Out):
    data: list[StudentDuesOut]
    next_cursor: str | None
    totals: DuesTotals


# --- agent side -----------------------------------------------------------------------------------


class AgentConfigOut(_Out):
    company: str | None = Field(description="The Tally company to read; null until chosen")
    groups: list[str] = Field(description="Selected ledger groups: send parties under these only")
    sync_interval_minutes: int
    max_parties: int
    min_agent_version: str
    rotate_after_days: int
    server_time: dt.datetime


class EnrolIn(_In):
    code: Annotated[str, Field(min_length=12, max_length=20, pattern=r"^[A-Za-z0-9 -]+$")]
    agent_version: Annotated[str, Field(pattern=VERSION_PATTERN)]
    platform: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9._-]{0,39}$")]


class EnrolOut(_Out):
    """Returned ONCE: the agent stores the secret with Windows DPAPI (ADR-0032 §7)."""

    device_id: uuid.UUID
    key_id: str
    secret: str = Field(description="base64url, 32 bytes; the HMAC key")
    config: AgentConfigOut


class CatalogGroupIn(_In):
    name: TallyName
    parent: TallyName | None = None


class CatalogIn(_In):
    """The ledger groups of the company open in Tally (names only; no ledgers, no people)."""

    company: TallyName
    tally_product: Annotated[Text, Field(min_length=1, max_length=80)] | None = None
    groups: list[CatalogGroupIn] = Field(max_length=2000)


class CatalogOut(_Out):
    groups: int
    selected: int


class BillIn(_In):
    """One pending bill of the ledger (Tally bill-wise allocation; D63)."""

    reference: TallyName
    bill_date: dt.date | None = None
    due_date: dt.date | None = None
    pending: Amount


class PartyIn(_In):
    guid: Annotated[str, Field(pattern=r"^[0-9A-Za-z-]{1,80}$")] | None = None
    name: TallyName
    group: TallyName
    closing_balance: Amount
    bills: list[BillIn] = Field(
        default_factory=list,
        max_length=100,
        description="Pending bills (D63). Empty: no bill-wise details, dues use the balance.",
    )


class SyncIn(_In):
    """One complete snapshot of the parties under the selected groups (FR-TALLY-004/005)."""

    batch_id: uuid.UUID
    company: TallyName
    as_of: dt.date
    groups: list[TallyName] = Field(max_length=100)
    parties: list[PartyIn] = Field(max_length=20000)

    @field_validator("as_of")
    @classmethod
    def _not_future(cls, value: dt.date) -> dt.date:
        if value > dt.datetime.now(dt.UTC).date() + dt.timedelta(days=1):
            raise ValueError("as_of is in the future")
        return value


class SyncOut(_Out):
    sync_id: uuid.UUID
    batch_id: uuid.UUID
    repeat: bool = Field(description="True when this batch was already accepted (nothing applied)")
    parties: int
    created: int
    updated: int
    missing: int
    received_at: dt.datetime


class AutoUpdateIn(_In):
    """ADR-0079: whether this PC installs verified updates by itself (default off)."""

    auto_update: StrictBool = Field(description="true: install automatically; false: notify only")


class ReleaseEnvelope(_Out):
    """The signed release envelope, relayed unchanged; the agent verifies it (ADR-0079)."""

    format: str
    key_id: str
    manifest: str = Field(description="base64 of the manifest JSON bytes")
    signature: str = Field(description="base64 Ed25519 signature over context + manifest")


class AgentReleaseOut(_Out):
    release: ReleaseEnvelope | None = Field(description="The offered release, or null for none")
    auto_update: bool = Field(description="Install automatically; false: notify only")
    check_interval_hours: int


class KeyRotationOut(_Out):
    """The new key, returned ONCE. The old key works until the new one is first used, or for
    the rotation overlap at most."""

    key_id: str
    secret: str


__all__ = [
    "AgentConfigOut",
    "AgentReleaseOut",
    "AutoUpdateIn",
    "BillIn",
    "CatalogGroupIn",
    "CatalogIn",
    "CatalogOut",
    "ClassDuesOut",
    "ConnectorStatus",
    "DeviceOut",
    "DeviceStatus",
    "DueBillOut",
    "DuesPage",
    "DuesTotals",
    "EnrolIn",
    "EnrolOut",
    "EnrolmentCodeCreate",
    "EnrolmentCodeOut",
    "GroupOut",
    "GroupSelectionIn",
    "KeyRotationOut",
    "LinkFilter",
    "LinkIn",
    "LinkedStudentOut",
    "PartyDetail",
    "PartyIn",
    "PartyOut",
    "PartySearchIn",
    "ReleaseEnvelope",
    "StudentDuesOut",
    "SyncIn",
    "SyncOut",
]
