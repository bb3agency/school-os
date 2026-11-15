"""Pydantic IO for export routes (docs/09 Exports; US-501 AC4, US-901, FR-EXP-001..004)."""

from __future__ import annotations

import datetime as dt
import re
import uuid
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

ExportKind = Literal[
    "board_precheck",
    "portal_precheck",
    "student_list",
    # Print jobs (R1): parent verification slips (FR-DQ-047) and APAAR consent forms
    # (FR-APC-007) printed to PDF by the worker, kept and downloaded like other exports.
    "readiness_slips",
    "apaar_consent_forms",
    # R3-1B (FR-DPDP-023): consent forms for the school's optional purposes.
    "consent_forms",
    # FR-COMP-074 (D88): a scheme's attendance lists of several sections in one PDF.
    "scheme_attendance",
]
ExportStatus = Literal["queued", "running", "ready", "failed", "expired"]
PrecheckFormat = Literal["xlsx", "pdf"]
ListFormat = Literal["csv", "xlsx"]
FileFormat = Literal["xlsx", "pdf", "csv"]
Language = Literal["en", "te"]
# GET /exports?requested_by=: your own exports (default) or every export of the school
# (export.read_all, ADR-0021).
RequestedBy = Literal["me", "all"]
ConsentFormStatus = Literal["given", "refused", "pending", "withdrawn"]
PROFILE_PATTERN = r"^[a-z0-9][a-z0-9-]{0,63}$"
COLUMN_PATTERN = r"^[a-z][a-z0-9_]{0,63}$"


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class _Out(BaseModel):
    model_config = ConfigDict(frozen=True)


class ExportScopeIn(_In):
    """Sections or classes of the current academic year (at most one of the two); empty = every
    student you can see."""

    section_ids: list[uuid.UUID] | None = Field(default=None, min_length=1, max_length=100)
    class_ids: list[uuid.UUID] | None = Field(default=None, min_length=1, max_length=50)

    @model_validator(mode="after")
    def _one(self) -> ExportScopeIn:
        if self.section_ids and self.class_ids:
            raise ValueError("choose sections or classes, not both")
        return self


def _unique[T](values: list[T]) -> list[T]:
    if len(set(values)) != len(values):
        raise ValueError("list each item once")
    return values


class PrecheckCreate(_In):
    """US-501 AC4: a board or portal pre-check report."""

    profile_key: str = Field(pattern=PROFILE_PATTERN)
    scope: ExportScopeIn = Field(default_factory=ExportScopeIn)
    format: list[PrecheckFormat] = Field(default=["xlsx", "pdf"], min_length=1, max_length=2)
    language: Language = "en"
    include_sensitive: bool = False

    _formats = field_validator("format")(_unique)


class StudentListCreate(_In):
    """A student list with chosen columns (``student.export``, step-up)."""

    columns: list[Annotated[str, StringConstraints(max_length=64, pattern=COLUMN_PATTERN)]] = Field(
        min_length=1, max_length=60
    )
    scope: ExportScopeIn = Field(default_factory=ExportScopeIn)
    format: ListFormat = "xlsx"
    language: Language = "en"

    @field_validator("columns")
    @classmethod
    def _columns(cls, value: list[str]) -> list[str]:
        if not all(re.match(COLUMN_PATTERN, c) for c in value):
            raise ValueError("columns are attribute keys or class, section, roll_no")
        return _unique(value)


class _PrintTarget(_In):
    """One student or one section of the current academic year (exactly one of the two)."""

    student_id: uuid.UUID | None = None
    section_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def _one_target(self) -> _PrintTarget:
        if (self.student_id is None) == (self.section_id is None):
            raise ValueError("choose one student or one section")
        return self


class ReadinessSlipsCreate(_PrintTarget):
    """FR-DQ-047: parent verification slips of a readiness profile as one PDF (the same slips as
    ``GET /dq/readiness/{profile_key}/slips``). ``include_sensitive`` prints the
    Aadhaar-as-printed values (needs ``student.read_sensitive`` for every student); otherwise
    they are masked. Never an Aadhaar number."""

    profile_key: str = Field(pattern=PROFILE_PATTERN)
    include_ready: bool = True
    include_sensitive: bool = False


class ConsentFormsCreate(_PrintTarget):
    """FR-APC-007: APAAR consent forms as one PDF (the same forms as the print views).
    ``status`` (section only) prints only those students, e.g. ``pending``; ``language`` is the
    school's parent-form language when left out (owner decision D9)."""

    status: ConsentFormStatus | None = None
    language: Language | None = None


class PurposeConsentFormsCreate(_PrintTarget):
    """FR-DPDP-023: consent forms for the school's optional purposes as one PDF (the same forms
    as ``GET /consents/forms``). ``only_unanswered`` (section only) prints only students with an
    active purpose not answered yet; ``language`` is the school's parent language when left out."""

    only_unanswered: bool = False
    language: Language | None = None


class ExportFileOut(_Out):
    format: FileFormat
    content_type: str
    size_bytes: int


class ExportRequesterOut(_Out):
    """Who requested an export: the staff member's membership id and display name (``null``
    when the account is no longer visible). Nothing else about the person (ADR-0021)."""

    membership_id: uuid.UUID
    display_name: str | None


class ExportOut(_Out):
    id: uuid.UUID
    kind: ExportKind
    profile_key: str | None
    profile_version: int | None
    layout_version: int
    formats: list[FileFormat]
    language: Language
    scope: dict[str, list[uuid.UUID]]
    columns: list[str] | None
    include_sensitive: bool
    student_count: int
    status: ExportStatus
    error_code: str | None
    created_at: dt.datetime
    started_at: dt.datetime | None
    finished_at: dt.datetime | None
    expires_at: dt.datetime | None
    files: list[ExportFileOut]
    requested_by: ExportRequesterOut
    # For the screen: is this the caller's own export, and may the caller ask for a download
    # link now (permissions only; a 428 step-up can still follow, and the export must be ready)?
    own: bool
    can_download: bool


class ExportProfileOut(_Out):
    key: str
    kind: Literal["board", "portal"]
    permission: str
    version: int
    layout_version: int
    label_en: str
    label_te: str
    fields: list[str]
    required_fields: list[str]
    allowed: bool
    board: str | None = None
    verified: bool = False
    source: list[str] = Field(default_factory=list)
    superseded: bool = False


class ExportDownloadOut(_Out):
    url: str
    expires_at: dt.datetime
    format: FileFormat
    content_type: str
    filename: str
