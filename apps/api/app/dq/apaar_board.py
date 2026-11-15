"""APAAR on board forms: who would block the form, and why (FR-APC-008..FR-APC-020; lead
decision D89, PO to confirm).

Pure module (no database, no routes): the configuration (``config/apaar_board.yaml``) and the
classification of one student from facts the service loads in bulk.

CBSE was reported to make the APAAR ID a mandatory field of Registration (Classes IX and XI) and
the List of Candidates (Classes X and XII) from 2026-27. For each student of those classes this
module says whether the form would accept the student today and, if not, every reason with its
owner and next action:

- the parent **refused or withdrew** consent: a lawful choice. The student is listed as a
  refusal (status ``refused``) with the board's refusal code, never as a gap to chase
  (FR-APC-006, ADR-0039); no other reason is given for them;
- no APAAR ID: the consent decision is not recorded (``consent_pending``) or consent was given
  but no ID is recorded (``no_apaar_id``); the differences that make APAAR generation fail
  (UDISE+ vs Aadhaar-as-printed, readiness profile ``apaar``) are listed with their fix owner;
- an APAAR ID that is not 12 digits or that another student has (DQ-021);
- an ID that nobody verified yet, or differences between the school's records although an ID
  exists: listed as "to check" (status ``check``), since the form may still accept the student.

Only codes and attribute keys leave this module; never a value, never an Aadhaar number
(invariant 4).
"""

from __future__ import annotations

import functools
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from importlib import resources
from typing import Any, Final, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.dq import readiness as rd

Status = Literal["ready", "blocked", "check", "refused"]
Reason = Literal[
    "consent_refused",
    "consent_withdrawn",
    "consent_pending",
    "no_apaar_id",
    "apaar_id_unverified",
    "apaar_id_invalid",
    "apaar_id_duplicate",
    "generation_mismatch",
    "record_mismatch",
    "details_missing",
]
Owner = Literal["school_office", "parent_aadhaar", "school_udise", "school_register", "unknown"]
Action = Literal[
    "board_refusal_code",
    "print_consent_form",
    "record_consent",
    "record_apaar_id",
    "verify_apaar_id",
    "correct_apaar_id",
    "parent_letter",
    "udise_correction",
    "change_request",
    "decide_record",
    "record_details",
]

STATUSES: Final[tuple[Status, ...]] = ("blocked", "check", "refused", "ready")
REASONS: Final[tuple[Reason, ...]] = (
    "consent_refused",
    "consent_withdrawn",
    "consent_pending",
    "no_apaar_id",
    "apaar_id_unverified",
    "apaar_id_invalid",
    "apaar_id_duplicate",
    "generation_mismatch",
    "record_mismatch",
    "details_missing",
)
OWNERS: Final[tuple[Owner, ...]] = (
    "school_office",
    "parent_aadhaar",
    "school_udise",
    "school_register",
    "unknown",
)
REFUSED_STATES: Final = frozenset({"refused", "withdrawn"})
APAAR_RE: Final = re.compile(r"[0-9]{12}")
CLASS_RE: Final = r"^[A-Za-z0-9-]{1,10}$"

# The fix of a record difference, by who fixes it (readiness owners, config/readiness.yaml).
_FIX_ACTION: Final[dict[str, Action]] = {
    "parent_aadhaar": "parent_letter",
    "school_udise": "udise_correction",
    "school_register": "change_request",
    "unknown": "decide_record",
}


# --- configuration ------------------------------------------------------------------------------


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class BoardForm(_Model):
    key: str = Field(pattern=r"^[a-z][a-z0-9-]{1,40}$")
    label: str = Field(min_length=3, max_length=120)
    classes: tuple[str, ...] = Field(min_length=1)
    profile: str = Field(pattern=r"^[a-z][a-z0-9-]{1,63}$")


class BoardRule(_Model):
    required: bool
    forms: tuple[BoardForm, ...] = ()
    classes: tuple[str, ...] = ()
    refusal_code: str | None = Field(default=None, pattern=r"^[A-Z]{3,20}$")
    refusal_note: str | None = None
    note: str | None = None

    @model_validator(mode="after")
    def _shape(self) -> BoardRule:
        if self.required:
            if not self.forms or not self.refusal_code or not self.refusal_note:
                raise ValueError("a board that requires APAAR needs forms and a refusal code")
            if self.classes:
                raise ValueError("a board that requires APAAR lists its classes per form")
        elif self.forms or not self.classes or not self.note:
            raise ValueError("a board that does not require APAAR lists classes and a note")
        return self

    @property
    def all_classes(self) -> tuple[str, ...]:
        if self.required:
            return tuple(dict.fromkeys(c for f in self.forms for c in f.classes))
        return self.classes

    def form_for(self, class_code: str) -> BoardForm | None:
        return next((f for f in self.forms if class_code in f.classes), None)


class ReasonWords(_Model):
    label: str = Field(min_length=3, max_length=160)
    next: str = Field(min_length=3, max_length=400)


class ApaarBoardConfig(_Model):
    version: int = Field(ge=1)
    verified: bool
    source: tuple[str, ...] = Field(min_length=1)
    boards: dict[str, BoardRule]
    generation_profile: str
    max_print_students: int = Field(ge=1, le=5000)
    reasons: dict[Reason, ReasonWords]
    owners: dict[Owner, str]

    @model_validator(mode="after")
    def _complete(self) -> ApaarBoardConfig:
        if set(self.reasons) != set(REASONS):
            raise ValueError(f"reasons must list exactly {list(REASONS)}")
        if set(self.owners) != set(OWNERS):
            raise ValueError(f"owners must list exactly {list(OWNERS)}")
        for code, rule in self.boards.items():
            if not re.fullmatch(r"^[A-Z][A-Z0-9-]{1,15}$", code):
                raise ValueError(f"board code {code!r}")
            for klass in rule.all_classes:
                if not re.fullmatch(CLASS_RE, klass):
                    raise ValueError(f"{code}: class code {klass!r}")
            keys = [f.key for f in rule.forms]
            if len(keys) != len(set(keys)):
                raise ValueError(f"{code}: duplicate form key")
        return self

    def board_for(self, class_code: str, boards: Sequence[str]) -> tuple[str, BoardRule] | None:
        """The board whose APAAR rule a class follows here: of the boards the class may follow
        (``boards``), the first that requires APAAR for it, else the first that lists it."""
        listing = [(b, self.boards[b]) for b in boards if b in self.boards]
        listing = [(b, r) for b, r in listing if class_code in r.all_classes]
        return next((x for x in listing if x[1].required), listing[0] if listing else None)


def parse_config(raw: Any) -> ApaarBoardConfig:
    return ApaarBoardConfig.model_validate(raw)


@functools.cache
def load_config() -> ApaarBoardConfig:
    """``app/dq/config/apaar_board.yaml``, validated once."""
    text = resources.files("app.dq").joinpath("config/apaar_board.yaml").read_text("utf-8")
    return parse_config(yaml.safe_load(text))


# --- classification -----------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class StudentInputs:
    """What one student's classification needs (plaintext only in memory; never returned)."""

    consent: str  # given | refused | pending | withdrawn (pending when nothing is recorded)
    apaar_values: Mapping[str, str]  # source -> current APAAR ID value of that source
    canonical: str | None  # the canonical APAAR ID
    verified: bool  # a person verified the canonical value (ADR-0037)
    duplicate: bool  # another current student of the school has the same canonical ID
    items: Sequence[rd.Item] = ()  # the generation profile's counted differences


@dataclass(frozen=True, slots=True)
class ReasonLine:
    code: Reason
    owner: Owner
    actions: tuple[Action, ...]
    blocking: bool
    attributes: tuple[str, ...] = ()
    sources: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Assessment:
    status: Status
    has_id: bool  # a verified, 12-digit APAAR ID
    reasons: tuple[ReasonLine, ...]


def valid_id(value: str | None) -> bool:
    return value is not None and APAAR_RE.fullmatch(value.strip()) is not None


def _difference_lines(
    items: Iterable[rd.Item], code: Reason, *, blocking: bool
) -> list[ReasonLine]:
    """One line per fix owner, with the fields and the records to correct."""
    by_owner: dict[rd.Owner, tuple[list[str], list[str]]] = {}
    for item in items:
        attrs, sources = by_owner.setdefault(item.owner, ([], []))
        if item.attribute not in attrs:
            attrs.append(item.attribute)
        for source in (item.source,) if item.source else item.sources:
            if source not in sources:
                sources.append(source)
    order = {o: i for i, o in enumerate(rd.OWNERS)}
    return [
        ReasonLine(
            code=code,
            owner=owner,
            actions=(_FIX_ACTION[owner],),
            blocking=blocking,
            attributes=tuple(attrs),
            sources=tuple(sources),
        )
        for owner, (attrs, sources) in sorted(by_owner.items(), key=lambda kv: order[kv[0]])
    ]


def assess(inputs: StudentInputs) -> Assessment:
    """Whether the board form would accept the student today, and every reason it would not."""
    canonical_ok = valid_id(inputs.canonical)
    has_id = canonical_ok and inputs.verified
    if inputs.consent in REFUSED_STATES:
        code: Reason = "consent_refused" if inputs.consent == "refused" else "consent_withdrawn"
        line = ReasonLine(code, "school_office", ("board_refusal_code",), blocking=False)
        return Assessment("refused", has_id, (line,))

    lines: list[ReasonLine] = []
    bad_sources = tuple(
        sorted(s for s, v in inputs.apaar_values.items() if v.strip() and not valid_id(v))
    )
    if bad_sources or (inputs.canonical is not None and not canonical_ok):
        lines.append(
            ReasonLine(
                "apaar_id_invalid",
                "school_office",
                ("correct_apaar_id",),
                blocking=True,
                attributes=("apaar_id",),
                sources=bad_sources,
            )
        )
    if canonical_ok and inputs.duplicate:
        lines.append(
            ReasonLine(
                "apaar_id_duplicate",
                "school_office",
                ("correct_apaar_id",),
                blocking=True,
                attributes=("apaar_id",),
            )
        )
    differences = [i for i in inputs.items if i.counts() and i.reason != "missing"]
    if canonical_ok:
        if not inputs.verified:
            lines.append(
                ReasonLine(
                    "apaar_id_unverified",
                    "school_office",
                    ("verify_apaar_id",),
                    blocking=False,
                    attributes=("apaar_id",),
                )
            )
        lines.extend(_difference_lines(differences, "record_mismatch", blocking=False))
    else:
        if inputs.consent == "given":
            lines.append(
                ReasonLine(
                    "no_apaar_id",
                    "school_udise",
                    ("record_apaar_id",),
                    blocking=True,
                    attributes=("apaar_id",),
                )
            )
        else:
            lines.append(
                ReasonLine(
                    "consent_pending",
                    "school_office",
                    ("print_consent_form", "record_consent"),
                    blocking=True,
                )
            )
        lines.extend(_difference_lines(differences, "generation_mismatch", blocking=True))
        missing = [i for i in inputs.items if i.counts() and i.reason == "missing"]
        for line in _difference_lines(missing, "details_missing", blocking=True):
            lines.append(
                ReasonLine(
                    line.code,
                    line.owner,
                    ("record_details",),
                    blocking=True,
                    attributes=line.attributes,
                    sources=line.sources,
                )
            )
    if any(line.blocking for line in lines):
        status: Status = "blocked"
    elif lines:
        status = "check"
    else:
        status = "ready"
    return Assessment(status, has_id, tuple(lines))


def counts(statuses: Iterable[tuple[Status, bool]]) -> dict[str, int]:
    """Section counts from (status, has_id) pairs."""
    pairs = list(statuses)
    return {
        "students": len(pairs),
        "with_apaar_id": sum(1 for _, has_id in pairs if has_id),
        "ready": sum(1 for s, _ in pairs if s == "ready"),
        "blocked": sum(1 for s, _ in pairs if s == "blocked"),
        "check": sum(1 for s, _ in pairs if s == "check"),
        "refused": sum(1 for s, _ in pairs if s == "refused"),
    }


__all__ = [
    "REASONS",
    "STATUSES",
    "ApaarBoardConfig",
    "Assessment",
    "BoardRule",
    "ReasonLine",
    "StudentInputs",
    "assess",
    "counts",
    "load_config",
    "parse_config",
    "valid_id",
]
