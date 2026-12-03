"""Pydantic v2 IO models for tenancy (FR-TEN-003, FR-TEN-010).

Inputs forbid unknown fields and NFC-normalise + trim text before validation (docs/05 §1).
"""

from __future__ import annotations

import datetime as dt
import unicodedata
import uuid
from typing import Annotated, Any, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)


def nfc(value: Any) -> Any:
    """NFC-normalise and trim strings; leave other types for the type validator to reject."""
    if isinstance(value, str):
        return unicodedata.normalize("NFC", value).strip()
    return value


_NO_CONTROL = r"^[^\x00-\x1f\x7f]+$"

NfcName = Annotated[
    str, BeforeValidator(nfc), StringConstraints(min_length=1, max_length=200, pattern=_NO_CONTROL)
]
NfcLabel = Annotated[
    str, BeforeValidator(nfc), StringConstraints(min_length=1, max_length=100, pattern=_NO_CONTROL)
]
SectionName = Annotated[
    str, BeforeValidator(nfc), StringConstraints(min_length=1, max_length=16, pattern=_NO_CONTROL)
]
TenantCode = Annotated[
    str, BeforeValidator(nfc), StringConstraints(pattern=r"^[a-z][a-z0-9-]{1,31}$")
]
BoardCode = Annotated[
    str, BeforeValidator(nfc), StringConstraints(pattern=r"^[A-Z][A-Z0-9_]{1,15}$")
]
ClassCode = Annotated[
    str, BeforeValidator(nfc), StringConstraints(pattern=r"^[A-Z0-9][A-Z0-9_-]{0,15}$")
]
YearLabel = Annotated[str, BeforeValidator(nfc), StringConstraints(pattern=r"^\d{4}-\d{2}$")]
# ADR-0061: seats a class has for admissions (capacity, FR-ENQ-031).
AdmissionSeats = Annotated[int, Field(ge=1, le=2000)]

# School calendar dates (academic years, enrolments): years 2000-2999 only. A date at the edge
# of the calendar (year 1 or 9999) reached the date maths and the database unchecked (audit
# 2026-10-06 hardening; the same bounds as the billing dates of R-13).
_SCHOOL_YEARS = (2000, 2999)


def _school_year(value: dt.date) -> dt.date:
    if not _SCHOOL_YEARS[0] <= value.year <= _SCHOOL_YEARS[1]:
        raise ValueError(f"must be between the years {_SCHOOL_YEARS[0]} and {_SCHOOL_YEARS[1]}")
    return value


SchoolDate = Annotated[dt.date, AfterValidator(_school_year)]

SortOrder = Annotated[int, Field(ge=0, le=10000)]

TenantStatus = Literal["provisioning", "active", "suspended", "offboarding", "deleted"]
Tier = Literal["shared", "dedicated"]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class _Out(BaseModel):
    model_config = ConfigDict(from_attributes=True, frozen=True)


# --- tenants -------------------------------------------------------------------------------


class TenantProvisionIn(_In):
    code: TenantCode
    name: NfcName
    boards: list[BoardCode] = Field(default_factory=list, max_length=8)
    plan_tier: Tier = "shared"
    deployment_mode: Tier = "shared"

    @field_validator("boards")
    @classmethod
    def _unique_boards(cls, boards: list[str]) -> list[str]:
        if len(set(boards)) != len(boards):
            raise ValueError("boards must be unique")
        return boards


class TenantProvisioned(_Out):
    tenant_id: uuid.UUID
    code: str
    status: TenantStatus
    key_version: int
    key_id: str


class TenantKeyVersion(_Out):
    """One wrapped key version of a school (never key material; SEC-012, 07 §8)."""

    key_version: int
    key_id: str
    created_at: dt.datetime
    retired_at: dt.datetime | None
    current: bool


class TenantStatusChange(_Out):
    tenant_id: uuid.UUID
    previous: TenantStatus
    current: TenantStatus


class TenantUsage(_Out):
    """Counts only (never personal data) for the control plane."""

    active_memberships: int
    users: int
    sections: int
    academic_years: int


class TenantDataCounts(_Out):
    """Offboarding (ADR-0029): rows per category (owning module, or table for what remains after
    a purge) and files of one school. Counts only."""

    rows: dict[str, int]
    objects: int


class TenantPurgeResult(_Out):
    """Rows per category removed by the offboarding purge, profiles cleared, files deleted."""

    rows: dict[str, int]
    profiles_cleared: int
    objects_deleted: int


class TenantKeysDestroyed(_Out):
    """Crypto-shredding result: wrapped key rows deleted and their versions (no key material)."""

    count: int
    key_versions: list[int]


# --- academic years ------------------------------------------------------------------------


def check_year_dates(label: str | None, starts_on: dt.date | None, ends_on: dt.date | None) -> None:
    if starts_on is not None and ends_on is not None and not starts_on < ends_on:
        raise ValueError("starts_on must be before ends_on")
    if label is not None:
        first, second = int(label[:4]), int(label[5:])
        if second != (first + 1) % 100:
            raise ValueError("label must name consecutive years, e.g. 2026-27")
        if starts_on is not None and starts_on.year != first:
            raise ValueError("label must start with the year of starts_on")


class AcademicYearCreate(_In):
    label: YearLabel
    starts_on: SchoolDate
    ends_on: SchoolDate
    is_current: bool = False

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        check_year_dates(self.label, self.starts_on, self.ends_on)
        return self


class AcademicYearUpdate(_In):
    label: YearLabel | None = None
    starts_on: SchoolDate | None = None
    ends_on: SchoolDate | None = None

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        check_year_dates(self.label, self.starts_on, self.ends_on)
        return self


class AcademicYearOut(_Out):
    id: uuid.UUID
    label: str
    starts_on: dt.date
    ends_on: dt.date
    is_current: bool
    archived_at: dt.datetime | None = Field(
        default=None, description="When it was archived (hidden from lists); null while in use."
    )
    in_use: bool | None = Field(
        default=None,
        description="Whether it has active enrolments, so archiving it answers 409 "
        "``structure_in_use`` (FR-TEN-010). Given by the list and get routes; null elsewhere.",
    )
    version: int
    created_at: dt.datetime
    updated_at: dt.datetime


# --- classes -------------------------------------------------------------------------------


class ClassCreate(_In):
    """``display_te`` is optional while Telugu is hidden (ADR-0036): left out, the English name
    is stored in its place. While Telugu is shown it is required (422)."""

    code: ClassCode
    display_en: NfcLabel
    display_te: NfcLabel | None = None
    sort_order: SortOrder


class ClassUpdate(_In):
    """The code is immutable (exports and registers refer to it)."""

    display_en: NfcLabel | None = None
    display_te: NfcLabel | None = None
    sort_order: SortOrder | None = None


class ClassOut(_Out):
    id: uuid.UUID
    code: str
    display_en: str
    display_te: str
    sort_order: int
    archived_at: dt.datetime | None = Field(
        default=None, description="When it was archived (hidden from lists); null while in use."
    )
    in_use: bool | None = Field(
        default=None,
        description="Whether it has active enrolments, so archiving it answers 409 "
        "``structure_in_use`` (FR-TEN-010). Given by the list and get routes; null elsewhere.",
    )
    version: int
    created_at: dt.datetime
    updated_at: dt.datetime


ClassNames = Literal["roman", "number", "ordinal"]


class DefaultClassesIn(_In):
    """Which standard classes to add and how the school writes them (FR-FIT-110)."""

    first: ClassCode | None = Field(default=None, description="Code of the lowest class (NUR).")
    last: ClassCode | None = Field(default=None, description="Code of the highest class (X).")
    names: ClassNames = Field(
        default="roman", description="Class X, Class 10 or 10th Class (Nursery to UKG stay)."
    )


# --- sections ------------------------------------------------------------------------------


class SectionCreate(_In):
    academic_year_id: uuid.UUID
    class_id: uuid.UUID
    name: SectionName
    class_teacher_membership_id: uuid.UUID | None = None


class SectionsCreate(_In):
    """Add many sections to a year at once (FR-FIT-109): the same names in each chosen class, or
    the sections another year has. What already exists is left as it is."""

    academic_year_id: uuid.UUID
    class_ids: list[uuid.UUID] = Field(default_factory=list, max_length=40)
    names: list[SectionName] = Field(default_factory=list, max_length=20)
    copy_from_year_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def _one_way(self) -> Self:
        typed = bool(self.class_ids) and bool(self.names)
        if typed == (self.copy_from_year_id is not None) or bool(self.class_ids) != bool(
            self.names
        ):
            raise ValueError("send class_ids and names, or copy_from_year_id")
        folded = {n.casefold() for n in self.names}
        if len(folded) != len(self.names) or len(set(self.class_ids)) != len(self.class_ids):
            raise ValueError("classes and names must not repeat")
        return self


class SectionUpdate(_In):
    """Omit a field to keep it; send ``class_teacher_membership_id: null`` to clear it."""

    name: SectionName | None = None
    class_teacher_membership_id: uuid.UUID | None = None


class SectionOut(_Out):
    id: uuid.UUID
    academic_year_id: uuid.UUID
    class_id: uuid.UUID
    name: str
    class_teacher_membership_id: uuid.UUID | None
    archived_at: dt.datetime | None = Field(
        default=None, description="When it was archived (hidden from lists); null while in use."
    )
    in_use: bool | None = Field(
        default=None,
        description="Whether it has active enrolments, so archiving it answers 409 "
        "``structure_in_use`` (FR-TEN-010). Given by the list and get routes; null elsewhere.",
    )
    version: int
    created_at: dt.datetime
    updated_at: dt.datetime


class SectionsCreated(_Out):
    created: list[SectionOut]
    existing: int = Field(description="Sections that were there already (left as they are).")


# --- school settings (FR-TEN-012) -------------------------------------------------------------

DateFormat = Literal["DD/MM/YYYY", "DD-MM-YYYY", "YYYY-MM-DD"]
Language = Literal["en", "te"]
# FR-TEN-020 (ADR-0041): the boards SchoolOS has profiles for (AP State Board, CBSE, CISCE).
SupportedBoard = Literal["BSEAP", "CBSE", "CISCE"]
SUPPORTED_BOARDS: tuple[str, ...] = ("BSEAP", "CBSE", "CISCE")
OperatingMode = Literal["full", "alongside"]
# ADR-0065: report-card remark drafts (the same values as academics' RemarkDrafting).
RemarkDrafting = Literal["off", "phrase_bank", "ai"]
ErpName = Annotated[
    str, BeforeValidator(nfc), StringConstraints(max_length=80, pattern=r"^[^\x00-\x1f\x7f<>]*$")
]


def _default_languages() -> list[Language]:
    return ["en", "te"]


def _unique_languages(v: list[Language] | None) -> list[Language] | None:
    if v is not None and len(set(v)) != len(v):
        raise ValueError("languages must be unique")
    return v


LetterheadText = Annotated[
    str, BeforeValidator(nfc), StringConstraints(max_length=300, pattern=r"^[^\x00-\x1f\x7f]*$")
]


class CertificateLetterhead(BaseModel):
    """What certificates print at the top and at the signature (FR-CERT-013, US-1108). The
    English school name is the school's name; empty fields are left out of the page."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    school_name_te: LetterheadText = Field(default="", max_length=200)
    address_en: LetterheadText = ""
    address_te: LetterheadText = ""
    affiliation: LetterheadText = Field(
        default="",
        max_length=200,
        description="Recognition or affiliation line, e.g. the recognition order or UDISE code.",
    )
    place: LetterheadText = Field(default="", max_length=80)
    # Optional in the schema (default_factory): stored settings and older clients lack them.
    contact: LetterheadText = Field(
        default_factory=str,
        max_length=200,
        description="Phone and email printed under the address: the next school calls it to "
        "check a certificate (FR-FIT-020).",
    )
    mandal_district: LetterheadText = Field(
        default_factory=str,
        max_length=120,
        description="Mandal and district of the school, printed on study certificates "
        "(FR-FIT-022).",
    )


class CertificatePaper(BaseModel):
    """What the school prints its certificates on (FR-FIT-021): the choice the print view opens
    with. It can be changed for one print; it never changes what a certificate says."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    letterhead: Literal["plain", "preprinted"] = Field(
        default="plain",
        description="``plain``: SchoolOS prints the school's name at the top. ``preprinted``: the "
        "paper already carries it, so the top is left empty.",
    )
    top_mm: int = Field(default=45, ge=0, le=100, multiple_of=5)
    bottom_mm: int = Field(default=10, ge=0, le=50, multiple_of=5)
    small_paper: Literal["a4", "half", "a5"] = Field(
        default="a4",
        description="Paper of bonafide, study and conduct certificates: a whole A4 sheet, half a "
        "sheet (two on one A4) or A5. A transfer certificate is always a whole A4 sheet.",
    )


# --- R2-1A certificates (ADR-0045; FR-CERT-015, FR-CERT-018) ---------------------------------
# TC format keys a school may choose: the built-in generic format and the versioned format files
# in app/certificates/formats/ (kept equal by tests/certificates/test_formats.py).
TcFormatKey = Literal["generic-v1", "ap-tc-2027", "cbse-tc-2027"]
# Restricted (C3) attributes a TC prints only with print_restricted_tc_fields (owner decision D15);
# audited with these keys when the setting changes.
RESTRICTED_TC_FIELDS: tuple[str, ...] = ("caste", "community", "religion")


class CertificateFormatChoice(BaseModel):
    """The certificate format a school uses per certificate type (only the TC has a choice)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    transfer: TcFormatKey = Field(
        default="generic-v1",
        description="``generic-v1`` (built in), ``ap-tc-2027`` (Andhra Pradesh layout) or "
        "``cbse-tc-2027`` (the lines of CBSE's transfer certificate, without the two about fees). "
        "Both were built from public sources and are not yet confirmed with a school (ADR-0045).",
    )


# --- end R2-1A ----------------------------------------------------------------------------------


# --- R3-1A privacy contact (ADR-0048 decision 3; FR-DPDP-004, FR-DPDP-006) ----------------------
ContactName = Annotated[
    str,
    BeforeValidator(nfc),
    StringConstraints(min_length=2, max_length=120, pattern=r"^[^\x00-\x1f\x7f<>]*$"),
]
# E.164 (+91...) or an Indian landline with its STD code (e.g. 0863-2345678).
ContactPhone = Annotated[
    str,
    BeforeValidator(nfc),
    StringConstraints(pattern=r"^(\+[1-9][0-9]{7,14}|0[1-9][0-9]{1,4}[- ]?[0-9]{5,8})$"),
]
ContactEmail = Annotated[
    str,
    BeforeValidator(nfc),
    StringConstraints(max_length=254, pattern=r"^[^@\s<>]{1,64}@[^@\s<>]+\.[A-Za-z]{2,}$"),
]


class PrivacyContact(BaseModel):
    """The school's grievance and data-protection contact, printed on notices, letters and
    access reports and shown in the staff footer (PRV-011)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: ContactName = Field(description="A name or a designation such as 'The Principal'.")
    phone: ContactPhone | None = None
    email: ContactEmail | None = None


# --- end R3-1A ----------------------------------------------------------------------------------


def _remark_drafts_off() -> RemarkDrafting:
    return "off"


class TenantSettings(BaseModel):
    """Validated school settings stored in ``core.tenants.settings`` (FR-TEN-012).

    Other keys in the stored object (e.g. retention rules, ``/admin/retention`` in M1) are kept
    untouched when these settings change.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    languages: list[Language] = Field(
        default_factory=_default_languages, min_length=1, max_length=2
    )
    date_format: DateFormat = "DD/MM/YYYY"
    idle_timeout_minutes: int = Field(default=15, ge=5, le=30)
    ai_features_enabled: bool = True
    ai_monthly_budget_inr: int = Field(default=5000, ge=0, le=10_000_000)
    ai_memory_enabled: bool = Field(
        default=True,
        description="Ask may remember each person's own preferences and work context "
        "(ADR-0034). Off: nothing is saved, suggested or used for anyone in the school.",
    )
    certificate_letterhead: CertificateLetterhead = Field(default_factory=CertificateLetterhead)
    class_boards: dict[ClassCode, SupportedBoard] = Field(
        default_factory=dict,
        max_length=20,
        description="Board of each class code where the school runs more than one board "
        "(FR-TEN-021); classes not listed follow the school's only board.",
    )
    operating_mode: OperatingMode = Field(
        default="full",
        description="``alongside``: SchoolOS is the records-and-readiness layer next to the "
        "school's current ERP, which keeps fees and other office work (FR-TEN-022, ADR-0041).",
    )
    current_erp_name: ErpName = Field(
        default="",
        description="Name of the school's current ERP, shown on the refresh-from-ERP path.",
    )
    parent_language: Language = Field(
        default="en",
        description="Language of everything parents receive: WhatsApp messages, parent link "
        "pages, printed parent slips and forms (ADR-0044, FR-LANG-001). Independent of the "
        "staff UI language; a guardian's own choice overrides it.",
    )
    # R2-1A certificates (ADR-0045).
    certificate_format: CertificateFormatChoice = Field(
        default_factory=CertificateFormatChoice,
        description="Certificate format per type (FR-CERT-015); issued certificates keep the "
        "format they were issued in.",
    )
    certificate_paper: CertificatePaper = Field(
        default_factory=CertificatePaper,
        description="Paper and letterhead certificates are printed on (FR-FIT-021).",
    )
    print_restricted_tc_fields: bool = Field(
        default_factory=bool,  # False; optional in the schema, like certificate_format
        description="Print religion and caste on transfer certificates instead of labelled "
        "blanks (FR-CERT-018, owner decision D15; an exception to FR-CERT-009 for the TC only). "
        "Audited with the field keys.",
    )
    fees_enabled: bool = Field(
        default_factory=bool,  # False; optional in the schema
        description="The school keeps its fee ledger and receipts in SchoolOS (R2-1B, FR-FEE-001; "
        "also needs the platform flag ``fees.enabled``). In ``alongside`` mode this is how the "
        "owner turns fees on despite the ERP (ADR-0042 decision 12). Audited with its value.",
    )
    # ADR-0061 admissions desk (FR-ENQ-001, FR-ENQ-031).
    admissions_enabled: bool = Field(
        default_factory=bool,  # False; optional in the schema
        description="The school keeps its admission enquiry register in SchoolOS (ADR-0061; "
        "off by default). Audited with its value. Recorded enquiries are kept when it is "
        "turned off.",
    )
    # ADR-0066 holistic progress cards (FR-HPC-031).
    hpc_enabled: bool = Field(
        default_factory=bool,  # False; optional in the schema
        description="The school keeps holistic progress cards (Classes I-VIII) in SchoolOS "
        "(ADR-0066; off by default until the privacy review). Audited with its value. Recorded "
        "entries and cards are kept when it is turned off.",
    )
    # ADR-0067 staff register and staff safety register (FR-STF-001).
    staff_register_enabled: bool = Field(
        default_factory=bool,  # False; optional in the schema
        description="The school keeps its staff register (people with and without a login), "
        "staff verifications and trainings in SchoolOS (ADR-0067; off by default until the "
        "privacy review). Audited with its value. Recorded entries are kept when it is turned "
        "off.",
    )
    admission_seats: dict[ClassCode, AdmissionSeats] = Field(
        default_factory=dict,
        max_length=40,
        description="Seats per class code (capacity); the admissions desk shows seats "
        "remaining (FR-ENQ-031). Classes not listed have no seat limit shown.",
    )
    # ADR-0065 report-card remark drafts (FR-RC-031): off by default.
    remark_drafts: RemarkDrafting = Field(
        default_factory=_remark_drafts_off,  # "off"; optional in the schema
        description="Draft remarks on the report-card remarks grid (ADR-0065; off by default): "
        "``phrase_bank`` drafts from the school's phrase bank only (no AI); ``ai`` also lets the "
        "AI rewrite each draft from the child's own results and attendance band. Audited with "
        "its value.",
    )
    # R3-1A (ADR-0048): privacy contact and the target for answering requests.
    privacy_contact: PrivacyContact | None = Field(
        default=None,
        description="The school's privacy and grievance contact (FR-DPDP-004); audited with "
        "field names only.",
    )
    privacy_request_target_days: int = Field(
        default=7,
        ge=1,
        le=7,
        description="Days the school gives itself to answer a privacy request (1-7; NFR-PRV-004).",
    )

    @field_validator("languages")
    @classmethod
    def _languages(cls, v: list[Language]) -> list[Language]:
        _unique_languages(v)
        return v


class TenantSettingsPatch(_In):
    """Send only the settings to change."""

    languages: list[Language] | None = Field(default=None, min_length=1, max_length=2)
    date_format: DateFormat | None = None
    idle_timeout_minutes: int | None = Field(default=None, ge=5, le=30)
    ai_features_enabled: bool | None = None
    ai_monthly_budget_inr: int | None = Field(default=None, ge=0, le=10_000_000)
    ai_memory_enabled: bool | None = None
    certificate_letterhead: CertificateLetterhead | None = None
    boards: list[SupportedBoard] | None = Field(
        default=None,
        max_length=3,
        description="The boards the school prepares students for (FR-TEN-020); stored in "
        "``core.tenants.boards``. Board pre-check profiles are listed for these boards only.",
    )
    class_boards: dict[ClassCode, SupportedBoard] | None = Field(default=None, max_length=20)
    operating_mode: OperatingMode | None = None
    current_erp_name: ErpName | None = None
    parent_language: Language | None = Field(
        default=None,
        description="``en`` or ``te``: the language parents receive (ADR-0044). Audited with "
        "its new value.",
    )
    # R2-1A certificates (ADR-0045). Both audited with their new values.
    certificate_format: CertificateFormatChoice | None = None
    print_restricted_tc_fields: bool | None = None
    certificate_paper: CertificatePaper | None = None
    fees_enabled: bool | None = Field(
        default=None,
        description="Turn the fee ledger and receipts on or off for the school (FR-FEE-001). "
        "Recorded data is kept when it is turned off.",
    )
    # ADR-0061 admissions desk: the switch audited with its value, seats with field names.
    admissions_enabled: bool | None = Field(
        default=None,
        description="Turn the admission enquiry register on or off for the school (ADR-0061).",
    )
    admission_seats: dict[ClassCode, AdmissionSeats] | None = Field(default=None, max_length=40)
    # ADR-0065: audited with its value.
    remark_drafts: RemarkDrafting | None = Field(
        default=None,
        description="``off``, ``phrase_bank`` or ``ai``: Draft remarks on report cards (ADR-0065).",
    )
    # ADR-0066 holistic progress cards: the switch audited with its value.
    hpc_enabled: bool | None = Field(
        default=None,
        description="Turn holistic progress cards on or off for the school (ADR-0066).",
    )
    # ADR-0067 staff register: the switch audited with its value.
    staff_register_enabled: bool | None = Field(
        default=None,
        description="Turn the staff register on or off for the school (ADR-0067).",
    )
    # R3-1A (ADR-0048). Both audited with field names only.
    privacy_contact: PrivacyContact | None = None
    privacy_request_target_days: int | None = Field(default=None, ge=1, le=7)

    @field_validator("languages")
    @classmethod
    def _languages(cls, v: list[Language] | None) -> list[Language] | None:
        return _unique_languages(v)

    @field_validator("boards")
    @classmethod
    def _unique_boards(cls, v: list[str] | None) -> list[str] | None:
        if v is not None and len(set(v)) != len(v):
            raise ValueError("boards must be unique")
        return v


class TenantOut(_Out):
    id: uuid.UUID
    code: str
    name: str
    boards: list[str]
    state_code: str
    status: TenantStatus
    plan_tier: Tier
    deployment_mode: Tier
    settings: TenantSettings
    modules_hidden: list[str] = Field(
        default_factory=list,
        description="Modules the school's operating mode hides, e.g. ``tally`` while SchoolOS "
        "runs alongside another ERP (FR-TEN-022).",
    )
    parent_language_unreviewed: list[str] = Field(
        default_factory=list,
        description="Parent-facing Telugu texts the school would use that a fluent reviewer "
        "has not signed off yet (FR-LANG-005); empty while the parent language is English.",
    )
    version: int
