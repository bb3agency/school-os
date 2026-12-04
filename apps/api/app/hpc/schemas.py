"""Pydantic IO for holistic progress cards (FT-05; ADR-0066; FR-HPC-001..FR-HPC-040; docs/09
"Holistic progress cards").

Entries and cards are personal data (C2): they are shown only to people who reach the section
with the route's permission. Self, peer and parent values are keyed in by staff from paper; the
classmate who gave a peer view is never recorded. Texts are short, NFC-normalised and checked
for full Aadhaar numbers by the service. No rank anywhere (ADR-0066 decision 4).
"""

from __future__ import annotations

import datetime as dt
import unicodedata
import uuid
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field


def _clean(value: object) -> object:
    if isinstance(value, str):
        return unicodedata.normalize("NFC", value).strip()
    return value


Text = Annotated[str, BeforeValidator(_clean)]
Term = Annotated[str, Field(pattern=r"^T[1-4]$", examples=["T1"])]
FormatKey = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]{1,63}$", examples=["parakh-middle"])]
ItemKey = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,39}$", examples=["reading"])]
PartKey = Literal["teacher", "self", "peer", "parent", "about_me"]
Stage = Literal["foundational", "preparatory", "middle"]
BatchStatus = Literal["pending_approval", "approved"]
PdfStatus = Literal["none", "queued", "ready", "failed"]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class _Out(BaseModel):
    model_config = ConfigDict(frozen=True)


class HpcStudentOut(_Out):
    """A student of the section's roster (current-year active enrolment)."""

    student_id: uuid.UUID
    full_name: str | None
    admission_no: str | None
    roll_no: str | None


class HpcSectionOut(_Out):
    id: uuid.UUID
    class_id: uuid.UUID
    academic_year_id: uuid.UUID
    label: str = Field(description="Class code and section name, e.g. V-A")


# --- formats (FR-HPC-001..FR-HPC-006) ------------------------------------------------------------


class HpcLevelOut(_Out):
    value: int
    label: str


class HpcItemOut(_Out):
    key: str
    label: str
    type: Literal["level", "text"]
    max_length: int | None = Field(default=None, description="Text items: at most this many")


class HpcDomainOut(_Out):
    key: str
    title: str
    items: list[HpcItemOut]


class HpcPartOut(_Out):
    key: PartKey
    title: str
    levels: list[HpcLevelOut] = Field(description="The part's descriptor scale, lowest first")
    domains: list[HpcDomainOut]


class HpcTermOut(_Out):
    key: str
    name: str


class HpcFormatOut(_Out):
    key: str
    version: int
    stage: Stage
    title: str
    classes: list[str] = Field(description="Class codes the format is meant for (a hint)")
    verified: bool = Field(
        description="False until a person checked the file against the official PARAKH card"
    )
    sources: list[str]
    terms: list[HpcTermOut]
    parts: list[HpcPartOut]


class HpcFormatsOut(_Out):
    formats: list[HpcFormatOut]


class HpcClassFormatOut(_Out):
    class_id: uuid.UUID
    class_code: str
    class_name: str
    format_key: str | None = Field(description="Null: no format chosen yet")
    format_version: int | None
    suggested_format_key: str | None = Field(
        description="The format whose class list names this class code (a hint only)"
    )
    version: int = Field(description="0 before the first choice (If-Match)")


class HpcClassFormatsOut(_Out):
    academic_year_id: uuid.UUID
    classes: list[HpcClassFormatOut]


class HpcClassFormatWrite(_In):
    format_key: FormatKey


# --- entry grid (FR-HPC-007..FR-HPC-016) ---------------------------------------------------------


class HpcCellOut(_Out):
    item_key: str
    level: int | None
    text: str | None
    version: int


class HpcGridRowOut(_Out):
    student: HpcStudentOut
    cells: list[HpcCellOut] = Field(description="Only the items that hold a value")


class HpcGridOut(_Out):
    section: HpcSectionOut
    term: str
    term_name: str
    format_key: str
    format_version: int
    verified: bool
    part: PartKey
    part_title: str
    domain: str
    domain_title: str
    items: list[HpcItemOut]
    levels: list[HpcLevelOut]
    frozen: bool = Field(description="The term's cards are approved: entries are read-only")
    students: list[HpcGridRowOut]


class HpcEntryIn(_In):
    student_id: uuid.UUID
    item_key: ItemKey
    level: int | None = Field(default=None, ge=1, le=5, description="Level items")
    text: Text | None = Field(
        default=None, max_length=300, description="Text items; empty or null clears it"
    )
    expected_version: int | None = Field(
        default=None,
        ge=0,
        le=2_147_483_647,
        description="The ``version`` read (0: empty then); 412 ``hpc_entries_changed`` when moved",
    )


class HpcEntriesWrite(_In):
    term: Term
    part: PartKey
    domain: ItemKey
    entries: list[HpcEntryIn] = Field(min_length=1, max_length=600)


class HpcSavedCellOut(_Out):
    student_id: uuid.UUID
    item_key: str
    version: int = Field(description="0: the cell is empty now")


class HpcEntriesWriteOut(_Out):
    saved: int
    removed: int
    unchanged: int
    cells: list[HpcSavedCellOut]


class HpcDomainProgressOut(_Out):
    part: PartKey
    domain: str
    title: str
    cells: int = Field(description="Students x items")
    filled: int


class HpcProgressOut(_Out):
    section: HpcSectionOut
    term: str
    format_key: str | None
    students: int
    domains: list[HpcDomainProgressOut]
    batch_id: uuid.UUID | None
    batch_status: BatchStatus | None


# --- batches and cards (FR-HPC-017..FR-HPC-030) --------------------------------------------------


class HpcGenerateIn(_In):
    term: Term
    attendance_until: dt.date | None = Field(
        default=None, description="Count attendance up to this date (default: today, IST)"
    )


class HpcCardOut(_Out):
    id: uuid.UUID
    student: HpcStudentOut
    generation: int
    pdf_status: PdfStatus
    pdf_generation: int | None
    has_pdf: bool
    version: int


class HpcBatchOut(_Out):
    id: uuid.UUID
    academic_year_id: uuid.UUID
    section: HpcSectionOut
    term: str
    term_name: str
    format_key: str
    format_version: int
    status: BatchStatus
    generation: int
    generated_at: dt.datetime
    approved_at: dt.datetime | None
    cards: int
    pdfs_ready: int
    version: int


class HpcBatchDetailOut(HpcBatchOut):
    items: list[HpcCardOut]
    outdated: bool = Field(
        default=False,
        description="Something was entered since these cards were made: make them again before "
        "the approval (FR-QA5-059).",
    )


class HpcBatchesOut(_Out):
    academic_year_id: uuid.UUID | None
    batches: list[HpcBatchOut]


class HpcDownloadOut(_Out):
    url: str
    expires_at: dt.datetime
    filename: str


# --- frozen content ------------------------------------------------------------------------------


class CardRow(_Out):
    label: str
    kind: Literal["level", "text"]
    value: str | None = Field(description="The level's label or the text; null when empty")
    level: int | None = None


class CardDomain(_Out):
    title: str
    rows: list[CardRow]


class CardPart(_Out):
    key: PartKey
    title: str
    scale: list[HpcLevelOut]
    domains: list[CardDomain]


class CardAttendance(_Out):
    present: int
    working_days: int | None = Field(description="Null when the year has no school calendar")
    until: dt.date


class HpcCardContent(_Out):
    """One student's frozen card (labels included, so a later format version never changes
    it). No rank and no comparison with other children."""

    school_name: str
    school_address: str
    school_affiliation: str
    title: str
    stage: Stage
    format_key: str
    format_version: int
    verified: bool
    term: str
    term_name: str
    year_label: str
    class_label: str
    student_name: str
    admission_no: str
    roll_no: str
    attendance: CardAttendance | None
    parts: list[CardPart]
    generated_on: dt.date
    generation: int


__all__ = [
    "CardAttendance",
    "CardDomain",
    "CardPart",
    "CardRow",
    "HpcBatchDetailOut",
    "HpcBatchOut",
    "HpcBatchesOut",
    "HpcCardContent",
    "HpcCardOut",
    "HpcCellOut",
    "HpcClassFormatOut",
    "HpcClassFormatWrite",
    "HpcClassFormatsOut",
    "HpcDomainOut",
    "HpcDomainProgressOut",
    "HpcDownloadOut",
    "HpcEntriesWrite",
    "HpcEntriesWriteOut",
    "HpcEntryIn",
    "HpcFormatOut",
    "HpcFormatsOut",
    "HpcGenerateIn",
    "HpcGridOut",
    "HpcGridRowOut",
    "HpcItemOut",
    "HpcLevelOut",
    "HpcPartOut",
    "HpcProgressOut",
    "HpcSavedCellOut",
    "HpcSectionOut",
    "HpcStudentOut",
    "HpcTermOut",
]
