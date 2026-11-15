"""CBSE senior secondary (Classes XI and XII) catalogue: subjects with their CBSE codes and mark
split, the combination rules and starter streams (wave F9; ADR-0071; FR-SNR-001..FR-SNR-010;
``senior_secondary.yaml``, ``verified: false``).

Pure (no database). The catalogue feeds three things that must never disagree:

- :func:`board_scheme` builds the raw board candidate scheme ``cbse-senior-secondary`` that
  :func:`app.students.board_catalogue.load_board_catalogue` validates and adds to the FO-10
  schemes, so DQ-032 checks XI and XII candidates with the same ``candidate_issues`` as IX and X
  (minimum and maximum subjects, subject 1, the combinations CBSE disallows);
- :func:`stream_issues` adds the school's own stream rules (a subject the stream does not offer,
  a subject every student of the stream takes); they are school rules, shown on the grid and the
  pre-check sheets, never DQ findings;
- :func:`stored_values` / :func:`ordered_codes` map the ordered subject list (the first five are
  the main subjects, CBSE explanation ii) to and from the FO-10 attribute values
  ``first_language`` (subject 1) and ``board_subjects`` (subjects 2 onwards, in order).

Codes only; no personal data.
"""

from __future__ import annotations

import functools
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from importlib import resources
from typing import Any, Final, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

SCHEME_KEY: Final = "cbse-senior-secondary"
SENIOR_CLASSES: Final = ("XI", "XII")
FIRST_KEY: Final = "first_language"
REST_KEY: Final = "board_subjects"
GROUP_KEY: Final = "electives"

_CODE_RE: Final = re.compile(r"^[0-9]{3}$")
_KEY_RE: Final = re.compile(r"^[a-z][a-z0-9_]{1,39}$")

StreamIssueReason = Literal["not_offered", "stream_required", "no_stream"]


class SeniorSubject(BaseModel):
    """One subject of the list of subjects: marks out of 100 as printed (theory, practical,
    internal assessment)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    code: str
    name: str = Field(min_length=2, max_length=80)
    theory: int = Field(ge=0, le=100)
    practical: int = Field(default=0, ge=0, le=100)
    ia: int = Field(default=0, ge=0, le=100)

    @field_validator("code")
    @classmethod
    def _code(cls, value: str) -> str:
        if not _CODE_RE.match(value):
            raise ValueError("CBSE subject codes are three digits")
        return value

    @model_validator(mode="after")
    def _total(self) -> SeniorSubject:
        if self.theory + self.practical + self.ia != 100:
            raise ValueError(f"{self.code}: theory + practical + ia must be 100")
        return self


class SubjectGroupSpec(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    key: Literal["L", "A", "S"]
    label_en: str = Field(min_length=2)
    subjects: tuple[SeniorSubject, ...] = Field(min_length=1)


class ExclusiveSpec(BaseModel):
    """At most one code of the set (CBSE explanation i or an "Any One" row)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    key: str
    label_en: str = Field(min_length=2)
    codes: tuple[str, ...] = Field(min_length=2)
    source: str = Field(min_length=5)
    to_confirm: bool = False

    @field_validator("key")
    @classmethod
    def _key(cls, value: str) -> str:
        if not _KEY_RE.match(value):
            raise ValueError("exclusive keys are lowercase letters, digits and _")
        return value


class SeniorRules(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    min_subjects: int = Field(ge=2, le=9)
    max_subjects: int = Field(ge=2, le=9)
    max_subjects_to_confirm: str | None = None
    subject_one: tuple[str, ...] = Field(min_length=1)
    main_subjects: int = Field(ge=1, le=9)
    same_subjects_in_xii: bool = True

    @model_validator(mode="after")
    def _bounds(self) -> SeniorRules:
        if not self.min_subjects <= self.max_subjects or self.main_subjects > self.max_subjects:
            raise ValueError("subject counts out of order")
        return self


class StreamTemplate(BaseModel):
    """A starter stream (lead default; CBSE itself has no streams)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    key: str
    name: str = Field(min_length=2, max_length=80)
    required: tuple[str, ...] = ()
    choices: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _disjoint(self) -> StreamTemplate:
        if set(self.required) & set(self.choices):
            raise ValueError(f"{self.key}: a code is both required and a choice")
        return self


class SeniorCatalogue(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    version: int = Field(ge=1)
    verified: bool = False
    read_on: str
    source: tuple[str, ...] = Field(min_length=1)
    source_note: str = Field(min_length=10)
    medium: tuple[str, ...] = Field(min_length=1)
    # Class code -> the DQ pre-check profile whose DQ-032 run raises the findings.
    precheck_profiles: Mapping[str, str]
    rules: SeniorRules
    exclusive: tuple[ExclusiveSpec, ...] = ()
    groups: tuple[SubjectGroupSpec, ...] = Field(min_length=1)
    internal_areas: tuple[str, ...] = ()
    templates: tuple[StreamTemplate, ...] = ()

    @field_validator("source")
    @classmethod
    def _source(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not all(v.startswith("https://") for v in value):
            raise ValueError("source entries must be https URLs")
        return value

    @model_validator(mode="after")
    def _consistent(self) -> SeniorCatalogue:
        codes = [s.code for g in self.groups for s in g.subjects]
        if len(set(codes)) != len(codes):
            raise ValueError("a subject code is listed twice")
        known = set(codes)
        if set(self.precheck_profiles) != set(SENIOR_CLASSES):
            raise ValueError("precheck_profiles names one profile per class XI and XII")
        languages = {s.code for g in self.groups if g.key == "L" for s in g.subjects}
        if not set(self.rules.subject_one) <= languages:
            raise ValueError("subject 1 must be a language of Group L")
        keys = [e.key for e in self.exclusive]
        if len(set(keys)) != len(keys):
            raise ValueError("an exclusive set is listed twice")
        for spec in self.exclusive:
            unknown = sorted(set(spec.codes) - known)
            if unknown:
                raise ValueError(f"{spec.key}: unknown codes {unknown}")
        for template in self.templates:
            unknown = sorted((set(template.required) | set(template.choices)) - known)
            if unknown:
                raise ValueError(f"template {template.key}: unknown codes {unknown}")
        return self

    @property
    def subjects(self) -> dict[str, SeniorSubject]:
        return {s.code: s for g in self.groups for s in g.subjects}

    def group_of(self, code: str) -> str | None:
        return next((g.key for g in self.groups for s in g.subjects if s.code == code), None)


def parse_senior_catalogue(raw: Any) -> SeniorCatalogue:
    if not isinstance(raw, dict):
        raise ValueError("the senior secondary catalogue is a mapping")
    return SeniorCatalogue.model_validate(raw)


@functools.cache
def load_senior_catalogue() -> SeniorCatalogue:
    """The packaged catalogue (``app/students/senior_secondary.yaml``), validated once."""
    text = resources.files("app.students").joinpath("senior_secondary.yaml").read_text("utf-8")
    return parse_senior_catalogue(yaml.safe_load(text))


def board_scheme(catalogue: SeniorCatalogue) -> dict[str, Any]:
    """The raw FO-10 board candidate scheme for Classes XI and XII (validated by
    ``app.students.board_catalogue``): subject 1 is the ``first_language`` slot and subjects 2
    onwards one ordered group, so the counts follow the CBSE minimum and maximum."""
    rules = catalogue.rules
    subjects = catalogue.subjects
    return {
        "key": SCHEME_KEY,
        "version": catalogue.version,
        "label_en": "CBSE senior secondary (Classes XI and XII)",
        "board": "CBSE",
        "classes": list(SENIOR_CLASSES),
        "verified": catalogue.verified,
        "source": list(catalogue.source),
        "source_note": catalogue.source_note,
        "medium": {"required": False, "options": list(catalogue.medium)},
        "languages": [{"slot": FIRST_KEY, "required": True, "options": list(rules.subject_one)}],
        "subjects": [
            {
                "key": GROUP_KEY,
                "label_en": "Subjects 2 onwards",
                "required": True,
                "min": rules.min_subjects - 1,
                # The total is checked once, by max_subjects (one "too many" issue, not two).
                "max": 9,
                "options": list(subjects),
            }
        ],
        "max_subjects": rules.max_subjects - 1,
        "photo_required": True,
        "entry": "ordered",
        "exclusive": [
            {"key": e.key, "label_en": e.label_en, "codes": list(e.codes)}
            for e in catalogue.exclusive
        ],
        "codes": {code: s.name for code, s in subjects.items()},
    }


# --- ordered subject lists ----------------------------------------------------------------------


def _split(value: str | None) -> list[str]:
    if value is None:
        return []
    return [p.strip().upper() for p in value.split(",") if p.strip()]


def ordered_codes(values: Mapping[str, str | None]) -> list[str]:
    """The student's subjects in order: subject 1 (``first_language``) then ``board_subjects``."""
    first = (values.get(FIRST_KEY) or "").strip().upper()
    out = [first] if first else []
    out.extend(c for c in _split(values.get(REST_KEY)) if c not in out)
    return out


def stored_values(codes: Sequence[str]) -> dict[str, str | list[str]]:
    """The FO-10 attribute values of an ordered subject list (the reverse of
    :func:`ordered_codes`). An empty list stores nothing; one code stores subject 1 only."""
    clean = list(dict.fromkeys(c.strip().upper() for c in codes if c.strip()))
    out: dict[str, str | list[str]] = {}
    if clean:
        out[FIRST_KEY] = clean[0]
    if len(clean) > 1:
        out[REST_KEY] = clean[1:]
    return out


@dataclass(frozen=True, slots=True)
class StreamIssue:
    """A school stream rule that is not met (``code``: the subject concerned)."""

    reason: StreamIssueReason
    code: str | None = None


def stream_issues(
    offered: Mapping[str, bool] | None, codes: Sequence[str]
) -> tuple[StreamIssue, ...]:
    """The stream rules for one ordered subject list. ``offered``: the stream's codes with
    ``required`` (None: no stream chosen). A stream without subjects offers everything."""
    if offered is None:
        return (StreamIssue("no_stream"),)
    out: list[StreamIssue] = []
    chosen = set(codes)
    if offered:
        out.extend(StreamIssue("not_offered", c) for c in codes if c not in offered)
    out.extend(
        StreamIssue("stream_required", c)
        for c, required in offered.items()
        if required and c not in chosen
    )
    return tuple(out)


def marks_split(code: str) -> tuple[int, int, int] | None:
    """(theory, practical, internal assessment) of a CBSE code, or None when not listed."""
    subject = load_senior_catalogue().subjects.get(code)
    return None if subject is None else (subject.theory, subject.practical, subject.ia)
