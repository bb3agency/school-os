"""Engine settings and export pre-check profiles (FR-DQ-002, US-501, CLAUDE.md §6.13).

Pure module (no database): reads and validates the packaged YAML once.

- ``config/engine.yaml`` -> :class:`EngineConfig`: synchronous-run limit, source attribute
  mapping (Aadhaar-as-printed values are their own C3 attributes), DQ-008 duplicate classes,
  DQ-007 age bands per class code and the DQ-006 format-issue labels (EN/TE).
- ``config/profiles/<key>.yaml`` -> :class:`Profile`: what one board/portal submission needs
  (DQ-005 required fields, DQ-006 name format, DQ-009 APAAR details), which board and classes
  it belongs to, the board's own form columns, and where the format came from (``source`` URLs,
  ``verified``: owner decision D3, docs/18 §8; ADR-0041).
"""

from __future__ import annotations

import functools
import re
from collections.abc import Mapping
from decimal import Decimal
from importlib import resources
from typing import Any, Final, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.textnorm import has_telugu
from app.dq.matching import MatchClass
from app.dq.rules import Severity

PROFILE_KEY_RE: Final = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
BOARD_CODES: Final = ("BSEAP", "CBSE", "CISCE")  # FR-TEN-020 (ADR-0041)
CLASS_CODE_RE: Final = re.compile(r"^[A-Z0-9][A-Z0-9_-]{0,15}$")
_URL_RE: Final = re.compile(r"^https://\S{4,500}$")
_ATTRIBUTE_RE: Final = re.compile(r"^[a-z][a-z0-9_]*$")
FORMAT_ISSUES: Final = (
    "too_long",
    "too_short",
    "not_latin",
    "digits",
    "title",
    "symbols",
)


class Label(BaseModel):
    """An English and a Telugu phrase."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    en: str = Field(min_length=1)
    te: str = Field(min_length=1)

    @model_validator(mode="after")
    def _telugu(self) -> Label:
        if not has_telugu(self.te):
            raise ValueError("the Telugu label must be written in Telugu script")
        return self

    def text(self, language: str) -> str:
        return self.te if language == "te" else self.en


class DuplicatePolicy(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name_classes: frozenset[MatchClass]
    parent_classes: frozenset[MatchClass]

    @field_validator("name_classes", "parent_classes")
    @classmethod
    def _no_missing(cls, value: frozenset[MatchClass]) -> frozenset[MatchClass]:
        if not value or MatchClass.MISSING in value:
            raise ValueError("duplicate classes must be non-empty and never MISSING")
        return value


class EngineConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    version: int
    sync_max_students: int = Field(ge=0)
    keepalive_seconds: float = Field(gt=0, le=10)
    source_attributes: dict[str, dict[str, str]]
    apaar_attributes: tuple[str, ...] = Field(min_length=1)
    apaar_attribute: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    duplicate: DuplicatePolicy
    age_bands: dict[str, tuple[int, int]]
    format_issues: dict[str, Label]

    @field_validator("age_bands")
    @classmethod
    def _bands(cls, value: dict[str, tuple[int, int]]) -> dict[str, tuple[int, int]]:
        for code, (low, high) in value.items():
            if not 0 <= low <= high <= 30:
                raise ValueError(f"age band for {code} must satisfy 0 <= min <= max <= 30")
        return value

    @model_validator(mode="after")
    def _issues(self) -> EngineConfig:
        if set(self.format_issues) != set(FORMAT_ISSUES):
            raise ValueError(f"format_issues must list exactly {list(FORMAT_ISSUES)}")
        for mapping in self.source_attributes.values():
            for key, physical in mapping.items():
                if not (_ATTRIBUTE_RE.match(key) and _ATTRIBUTE_RE.match(physical)):
                    raise ValueError("source attribute keys must be lowercase identifiers")
        return self

    def physical_key(self, attribute_key: str, source: str) -> str:
        """The attribute key under which ``source`` stores ``attribute_key``."""
        return self.source_attributes.get(source, {}).get(attribute_key, attribute_key)


class NameFormat(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    fields: tuple[str, ...] = Field(min_length=1)
    min_length: int = Field(ge=1)
    max_length: int = Field(ge=1)
    latin_only: bool = True
    allowed_punctuation: str = " "
    # FR-FIT-071: a title in the name ("SMT. P LAKSHMI", "K RAMANA (LATE)") is an issue.
    no_titles: bool = False

    @model_validator(mode="after")
    def _lengths(self) -> NameFormat:
        if self.min_length > self.max_length:
            raise ValueError("name_format min_length is above max_length")
        return self


READINESS_SOURCES: Final = frozenset(
    {"admission_register", "aadhaar_as_printed", "udise_plus", "board_registration"}
)


class ReadinessField(BaseModel):
    """One identity field a readiness profile compares, exactly, across ``sources``
    (FR-DQ-040). ``required`` sources must hold a value (else the field cannot be checked)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    attribute: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    sources: tuple[str, ...] = Field(min_length=2)
    required: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _sources(self) -> ReadinessField:
        if len(set(self.sources)) != len(self.sources):
            raise ValueError(f"{self.attribute}: repeated readiness sources")
        unknown = sorted(set(self.sources) - READINESS_SOURCES)
        if unknown:
            raise ValueError(f"{self.attribute}: unknown readiness sources {unknown}")
        if not set(self.required) <= set(self.sources):
            raise ValueError(f"{self.attribute}: required sources must be compared sources")
        return self


class ReadinessSpec(BaseModel):
    """What "ready" means for one board or portal (FR-DQ-040, FR-DQ-042, FR-DQ-043)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    # Class codes (core.classes.code) the profile applies to; empty = every class.
    classes: tuple[str, ...] = ()
    # Students with a verified value of this attribute are ready (ADR-0037: an APAAR ID).
    skip_when_verified: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_]*$")
    # Differences of only these kinds are shown but do not change readiness.
    advisory_kinds: frozenset[str] = frozenset()
    fields: tuple[ReadinessField, ...] = Field(min_length=1)

    @field_validator("classes")
    @classmethod
    def _classes(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(set(value)) != len(value) or not all(CLASS_CODE_RE.match(c) for c in value):
            raise ValueError("readiness classes are unique class codes such as IX or X")
        return value

    @model_validator(mode="after")
    def _fields(self) -> ReadinessSpec:
        keys = [f.attribute for f in self.fields]
        if len(set(keys)) != len(keys):
            raise ValueError("a readiness field is listed twice")
        return self


PortalSection = Literal["general", "enrolment", "facility", "identifier"]


class PortalField(BaseModel):
    """One field of the portal's own data capture format, and where SchoolOS holds it (an
    attribute key, ``class``, ``section`` or ``roll_no``) or ``null`` when the clerk enters it in
    the portal directly. ``never_from_schoolos``: the value never leaves SchoolOS (e.g. the
    Aadhaar number; invariant 4)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    label: str = Field(min_length=1, max_length=120)
    section: PortalSection
    maps_to: str | None = None
    required: bool = False
    never_from_schoolos: bool = False
    note: str | None = Field(default=None, max_length=300)

    @field_validator("maps_to")
    @classmethod
    def _target(cls, value: str | None) -> str | None:
        if value is not None and not _ATTRIBUTE_RE.match(value):
            raise ValueError("maps_to must be an attribute key or class/section/roll_no")
        return value


class BoardField(BaseModel):
    """One column of the board's or portal's own form (FR-DQ-031). ``attribute`` names the
    SchoolOS attribute that fills it; ``None`` when SchoolOS does not hold the value (the clerk
    enters it on the portal)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    attribute: str | None = None
    required: bool = True
    note: str = Field(default="", max_length=400)

    @field_validator("attribute")
    @classmethod
    def _attribute(cls, value: str | None) -> str | None:
        if value is not None and not _ATTRIBUTE_RE.match(value):
            raise ValueError("attribute must be an attribute key")
        return value


BOARD_CODE_RE: Final = re.compile(r"^[A-Z0-9][A-Z0-9_]{1,15}$")
COMPONENT_KEY_RE: Final = re.compile(r"^[a-z][a-z0-9_]{1,31}$")
MarksSubjectSource = Literal["candidate", "catalogue", "candidate_or_catalogue"]


class MarksComponent(BaseModel):
    """One component of a board marks upload (FT-10, FR-EXP-031): internal assessment,
    practical, project, or an attempt of the second exam (best-of-two information)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    key: str
    label_en: str = Field(min_length=1, max_length=80)

    @field_validator("key")
    @classmethod
    def _key(cls, value: str) -> str:
        if not COMPONENT_KEY_RE.match(value):
            raise ValueError("component keys are lowercase identifiers")
        return value


class MarksSubject(BaseModel):
    """One board subject of a marks upload: its board code, label and the maximum of each
    component it has (``{}``: no internal marks for this subject)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    code: str
    label_en: str = Field(min_length=1, max_length=80)
    components: Mapping[str, Decimal]

    @field_validator("code")
    @classmethod
    def _code(cls, value: str) -> str:
        if not BOARD_CODE_RE.match(value):
            raise ValueError("board codes are upper case letters, digits or _ (2-16)")
        return value

    @field_validator("components")
    @classmethod
    def _maxima(cls, value: Mapping[str, Decimal]) -> Mapping[str, Decimal]:
        for key, maximum in value.items():
            if not COMPONENT_KEY_RE.match(key) or not Decimal(0) < maximum <= Decimal(1000):
                raise ValueError("component maxima are 0 < max <= 1000 per component key")
        return value


class MarksSpec(BaseModel):
    """A board marks pre-check (FT-10, FR-EXP-031..035, DQ-033): every candidate x subject has
    each component mark within its maximum. ``subjects_from``: ``candidate`` reads the board
    codes recorded for the candidate (FO-10 languages and subjects); ``catalogue`` takes the
    class's catalogue subjects carrying a listed board code (boards whose subjects are fixed);
    ``candidate_or_catalogue`` the recorded codes when there are any, else the catalogue (CBSE
    Class XII, ADR-0071). ``unlisted``: a candidate code the profile does not list is a
    finding, or skipped."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    subjects_from: MarksSubjectSource
    components: tuple[MarksComponent, ...] = Field(min_length=1, max_length=6)
    subjects: tuple[MarksSubject, ...] = Field(min_length=1, max_length=80)
    unlisted: Literal["finding", "skip"] = "finding"

    @model_validator(mode="after")
    def _consistent(self) -> MarksSpec:
        keys = [c.key for c in self.components]
        if len(set(keys)) != len(keys):
            raise ValueError("a marks component is listed twice")
        codes = [s.code for s in self.subjects]
        if len(set(codes)) != len(codes):
            raise ValueError("a marks subject is listed twice")
        for subject in self.subjects:
            unknown = sorted(set(subject.components) - set(keys))
            if unknown:
                raise ValueError(f"{subject.code}: unknown components {unknown}")
        return self

    def subject(self, code: str) -> MarksSubject | None:
        return next((s for s in self.subjects if s.code == code), None)

    def component(self, key: str) -> MarksComponent | None:
        return next((c for c in self.components if c.key == key), None)


class Profile(BaseModel):
    """One board/portal submission format (the exports module reuses the key).

    ``source``: the public documents the format was built from; ``verified``: false until a
    school or the official template confirmed it (owner decision D3 of 2026-10-10)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    key: str
    version: int = Field(ge=1)
    label_en: str = Field(min_length=1)
    label_te: str = Field(min_length=1)
    required_fields: tuple[str, ...] = Field(min_length=1)
    unverified_identity_severity: Severity | None = None
    name_format: NameFormat | None = None
    needs_apaar: bool = False
    # FR-DQ-030 (ADR-0041): the board this profile belongs to (None: a portal such as UDISE+,
    # shown to every school) and the class codes it registers.
    board: str | None = None
    classes: tuple[str, ...] = ()
    # Owner decision D3 (docs/18 §8): every board/portal format names its public sources and
    # stays ``verified: false`` until a school confirms it against the official document.
    source: tuple[str, ...] = ()
    verified: bool = False
    # A newer cycle of the same submission names the profile it replaces; the old one keeps
    # working (findings and exports store its key) and is listed as superseded.
    supersedes: str | None = None
    # The board expects parents to check and sign the printed details (FR-DQ-032).
    parent_verification_slip: bool = False
    board_fields: tuple[BoardField, ...] = ()

    @field_validator("board")
    @classmethod
    def _board(cls, value: str | None) -> str | None:
        if value is not None and value not in BOARD_CODES:
            raise ValueError(f"board must be one of {list(BOARD_CODES)}")
        return value

    @field_validator("classes")
    @classmethod
    def _classes(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(set(value)) != len(value) or not all(CLASS_CODE_RE.match(v) for v in value):
            raise ValueError("classes must be unique class codes")
        return value

    @field_validator("source")
    @classmethod
    def _source(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not all(_URL_RE.match(v) for v in value):
            raise ValueError("source entries must be https URLs")
        return value

    portal_fields: tuple[PortalField, ...] = ()
    # Board and portal readiness (FR-DQ-040..046, ADR-0040): the exact cross-source comparison.
    readiness: ReadinessSpec | None = None
    # FO-10 (FR-STU-030): the board candidate scheme of app/students/board_catalogue.yaml whose
    # medium, language, subject and photo choices DQ-032 checks for this profile.
    candidate_scheme: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9-]{1,39}$")
    # ADR-0071 (FR-SNR-021): the CBSE senior secondary scheme (Classes XI and XII) DQ-032 also
    # checks for this profile's XI or XII candidates (the scheme built from
    # app/students/senior_secondary.yaml).
    senior_scheme: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9-]{1,39}$")
    # FT-10 (FR-EXP-031..035, DQ-033): the board marks upload this profile pre-checks.
    marks: MarksSpec | None = None
    # FT-10 (FR-EXP-041..044, DQ-034): the second-exam rules of app/students/second_exam.yaml
    # this profile checks, and the attempts whose results the best-of-two view compares.
    second_exam_scheme: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9-]{1,39}$")
    attempts: tuple[MarksComponent, ...] = Field(default=(), max_length=2)

    @field_validator("key")
    @classmethod
    def _key(cls, value: str) -> str:
        if not PROFILE_KEY_RE.match(value):
            raise ValueError("profile keys are lowercase letters, digits and hyphens")
        return value

    @field_validator("required_fields")
    @classmethod
    def _fields(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(set(value)) != len(value) or not all(_ATTRIBUTE_RE.match(v) for v in value):
            raise ValueError("required fields must be unique attribute keys")
        return value

    @model_validator(mode="after")
    def _telugu(self) -> Profile:
        if not has_telugu(self.label_te):
            raise ValueError("label_te must be written in Telugu script")
        if self.readiness is not None and not self.source:
            raise ValueError("a readiness profile names the public sources it was built from")
        if (self.marks is not None or self.second_exam_scheme is not None) and (
            not self.source or self.board is None or not self.classes
        ):
            raise ValueError(
                "a marks or second-exam profile names its board, classes and public sources (D3)"
            )
        if self.attempts and self.second_exam_scheme is None:
            raise ValueError("attempts belong to a second-exam profile")
        return self

    def label(self, language: str) -> str:
        return self.label_te if language == "te" else self.label_en

    @property
    def candidate_schemes(self) -> tuple[str, ...]:
        """The board candidate schemes DQ-032 checks for this profile (FO-10 and ADR-0071)."""
        return tuple(k for k in (self.candidate_scheme, self.senior_scheme) if k)


def _read(path: str) -> Any:
    return yaml.safe_load(resources.files("app.dq").joinpath(path).read_text("utf-8"))


def parse_engine_config(raw: Any) -> EngineConfig:
    return EngineConfig.model_validate(raw)


@functools.cache
def load_engine_config() -> EngineConfig:
    """``app/dq/config/engine.yaml``, validated once."""
    return parse_engine_config(_read("config/engine.yaml"))


def parse_profiles(raw: Mapping[str, Any]) -> dict[str, Profile]:
    """``{file stem: raw yaml}`` -> profiles by key (the key must equal the file stem)."""
    out: dict[str, Profile] = {}
    for stem, data in raw.items():
        profile = Profile.model_validate(data)
        if profile.key != stem:
            raise ValueError(f"profile file {stem}.yaml declares key {profile.key!r}")
        out[profile.key] = profile
    for profile in out.values():
        if profile.supersedes is not None and profile.supersedes not in out:
            raise ValueError(f"{profile.key} supersedes unknown profile {profile.supersedes!r}")
    return dict(sorted(out.items()))


def superseded_keys(profiles: Mapping[str, Profile]) -> frozenset[str]:
    """Keys of profiles that a newer cycle replaces (still usable, listed as older)."""
    return frozenset(p.supersedes for p in profiles.values() if p.supersedes is not None)


@functools.cache
def load_profiles() -> dict[str, Profile]:
    """Every ``app/dq/config/profiles/*.yaml``, validated once."""
    folder = resources.files("app.dq").joinpath("config/profiles")
    raw = {
        entry.name.removesuffix(".yaml"): yaml.safe_load(entry.read_text("utf-8"))
        for entry in folder.iterdir()
        if entry.name.endswith(".yaml")
    }
    return parse_profiles(raw)


def profile_board(profile: Profile) -> str | None:
    """The board ``profile`` belongs to; a superseded profile written before boards were
    recorded (cisce-registration-2026) takes the board of the profile that replaces it."""
    if profile.board is not None:
        return profile.board
    for other in load_profiles().values():
        if other.supersedes == profile.key:
            return other.board
    return None
