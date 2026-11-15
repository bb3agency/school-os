"""Second board exam rules (FT-10; FR-EXP-041..044; ``second_exam.yaml``).

Pure (no database): the rules, their validation and :func:`second_exam_issues`, the one place
that decides whether a student's second-exam registration is valid. The second exam list
(``app.students.second_exam``) shows the same issues that DQ-034 raises as findings
(``app.dq.marks_checks``, through ``app.students.service``).

Values are board codes and a yes/no choice (C2). Rules are ``verified: false`` (owner decision
D3) and never correct a record (invariant 6).
"""

from __future__ import annotations

import functools
import re
from collections.abc import Mapping
from dataclasses import dataclass
from importlib import resources
from typing import Any, Final, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.students.board_catalogue import LANGUAGE_SLOTS, SUBJECTS_KEY, split_codes

OPT_IN_KEY: Final = "second_exam_opt_in"
CHOICE_KEY: Final = "second_exam_subjects"
SECOND_EXAM_KEYS: Final = (OPT_IN_KEY, CHOICE_KEY)
TAKEN_KEYS: Final = (*LANGUAGE_SLOTS, SUBJECTS_KEY)
OPTED_IN: Final = "yes"

_CODE_RE: Final = re.compile(r"^[A-Z0-9][A-Z0-9_]{1,15}$")
_KEY_RE: Final = re.compile(r"^[a-z][a-z0-9-]{1,39}$")
_CLASS_RE: Final = re.compile(r"^[A-Z0-9]{1,8}$")

SecondExamReason = Literal[
    "missing", "not_registered", "not_eligible", "not_taken", "too_many", "absent_limit"
]


class SecondExamScheme(BaseModel):
    """One board's second-exam rules (``verified: false`` until a school confirmed them)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    key: str
    version: int = Field(ge=1)
    label_en: str = Field(min_length=1)
    board: Literal["CBSE"]
    classes: tuple[str, ...] = Field(min_length=1)
    verified: bool = False
    source: tuple[str, ...] = Field(min_length=1)
    source_note: str = Field(min_length=1)
    candidate_scheme: str = Field(pattern=r"^[a-z][a-z0-9-]{1,39}$")
    max_subjects: int = Field(ge=1, le=5)
    eligible: tuple[str, ...] = Field(min_length=1)
    absent_limit: int | None = Field(default=None, ge=1, le=10)
    best_of_two: bool = False

    @field_validator("classes")
    @classmethod
    def _classes(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(set(value)) != len(value) or not all(_CLASS_RE.match(c) for c in value):
            raise ValueError("classes must be unique class codes")
        return value

    @field_validator("source")
    @classmethod
    def _source(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not all(v.startswith("https://") for v in value):
            raise ValueError("source entries must be https URLs")
        return value

    @model_validator(mode="after")
    def _consistent(self) -> SecondExamScheme:
        if not _KEY_RE.match(self.key):
            raise ValueError("scheme keys are lowercase letters, digits and hyphens")
        bad = sorted(c for c in self.eligible if not _CODE_RE.match(c))
        if bad or len(set(self.eligible)) != len(self.eligible):
            raise ValueError(f"{self.key}: malformed or repeated eligible codes {bad}")
        return self

    def applies_to(self, class_code: str | None) -> bool:
        return class_code is not None and class_code in self.classes

    def issues(
        self, values: Mapping[str, str | None], /, *, absent: int | None = None
    ) -> tuple[SecondExamIssue, ...]:
        """:func:`second_exam_issues` for this scheme (DQ-034 calls it through the engine)."""
        return second_exam_issues(self, values, absent=absent)


class SecondExamRules(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    version: int = Field(ge=1)
    schemes: Mapping[str, SecondExamScheme]


def parse_rules(raw: Any) -> SecondExamRules:
    if not isinstance(raw, dict) or not isinstance(raw.get("schemes"), dict):
        raise ValueError("second exam rules need a `schemes` mapping")
    schemes = {
        key: SecondExamScheme.model_validate({"key": key, **spec})
        for key, spec in raw["schemes"].items()
    }
    return SecondExamRules(version=raw.get("version", 0), schemes=schemes)


@functools.cache
def load_second_exam_rules() -> SecondExamRules:
    """The packaged rules (``app/students/second_exam.yaml``), validated once."""
    text = resources.files("app.students").joinpath("second_exam.yaml").read_text("utf-8")
    return parse_rules(yaml.safe_load(text))


@dataclass(frozen=True, slots=True)
class SecondExamIssue:
    """One reason a registration is not valid: ``field`` is the attribute key; ``code`` the
    offending board code (``not_eligible``, ``not_taken``)."""

    field: str
    reason: SecondExamReason
    code: str | None = None


def registered(values: Mapping[str, str | None]) -> bool:
    raw = values.get(OPT_IN_KEY)
    return raw is not None and raw.strip().lower() == OPTED_IN


def taken_codes(values: Mapping[str, str | None]) -> set[str]:
    """Board codes the student takes (the FO-10 languages and subjects)."""
    out: set[str] = set()
    for key in LANGUAGE_SLOTS:
        out.update(split_codes(values.get(key)))
    out.update(split_codes(values.get(SUBJECTS_KEY)))
    return out


def second_exam_issues(
    scheme: SecondExamScheme, values: Mapping[str, str | None], *, absent: int | None = None
) -> tuple[SecondExamIssue, ...]:
    """Every reason the recorded registration (attribute key -> canonical value, including the
    FO-10 languages and subjects) is not valid for ``scheme``. ``absent``: papers the student
    missed in the first exam (``None``: not known, so not checked). Empty: valid, not
    registered, or withdrawn (``no``)."""
    chosen = list(dict.fromkeys(split_codes(values.get(CHOICE_KEY))))
    if not registered(values):
        # Withdrawn ("no") keeps the old choice as history; only a choice without any
        # registration answer is an issue.
        answer = values.get(OPT_IN_KEY)
        return (
            (SecondExamIssue(CHOICE_KEY, "not_registered"),)
            if chosen and (answer is None or not answer.strip())
            else ()
        )
    out: list[SecondExamIssue] = []
    if scheme.absent_limit is not None and absent is not None and absent >= scheme.absent_limit:
        out.append(SecondExamIssue(OPT_IN_KEY, "absent_limit"))
    if not chosen:
        out.append(SecondExamIssue(CHOICE_KEY, "missing"))
        return tuple(out)
    taken = taken_codes(values)
    for code in chosen:
        if code not in scheme.eligible:
            out.append(SecondExamIssue(CHOICE_KEY, "not_eligible", code=code))
        elif code not in taken:
            out.append(SecondExamIssue(CHOICE_KEY, "not_taken", code=code))
    if len(chosen) > scheme.max_subjects:
        out.append(SecondExamIssue(CHOICE_KEY, "too_many"))
    return tuple(out)
