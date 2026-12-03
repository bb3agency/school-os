"""Safety check kinds and policy review rules (``checks.yaml``, ``policies.yaml``; FC-09, FC-10;
FR-COMP-046, FR-COMP-047, FR-COMP-050, FR-COMP-056, FR-COMP-061, FR-COMP-075).

Every check kind carries its own ``source`` and ``verified`` flag (FR-COMP-075): the recurring
CBSE returns (menstrual hygiene, sugar and oil boards, SHVR, Nasha Mukt Vidyalaya) sit next to
the drills. All are school-level records, never per-student data (FR-COMP-076).

Pure module (no database or web). ``verified: false``: the frequencies and the review interval
are SchoolOS proposals from secondary sources; the school decides and SchoolOS only reminds.

- :func:`add_months` moves a date by whole months (the 31st becomes the month's last day).
- A kind with ``yearly_on`` (``MM-DD``) is a return due on that date every year (the yearly POSH
  report by 31 January): :func:`next_due` gives the next such date that the latest entry does not
  already cover (FR-FIT-104).
- :func:`check_state` says whether a periodic check is ``ok``, ``due_soon``, ``overdue`` or
  ``never`` done (``logged`` for a kind without a frequency).
- :func:`review_state` does the same for a policy's review date.
- Reminders reuse :func:`app.compliance.config.due_reminder` with the next due date as the
  "valid until" date (the same lead-day and repeat rules as certificates).
"""

from __future__ import annotations

import calendar
import datetime as dt
import re
from collections.abc import Sequence
from functools import lru_cache
from importlib import resources
from typing import Final, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.compliance.config import BOARDS

KEY: Final = re.compile(r"^[a-z][a-z0-9_]{1,62}$")
OTHER: Final = "other"
# An entry covers the yearly date that follows it within this many months, so a return filed a few
# weeks early or late does not count for two years (FR-FIT-104).
YEARLY_COVERS_MONTHS: Final = 6

CheckState = Literal["ok", "due_soon", "overdue", "never", "logged"]
ReviewState = Literal["ok", "due_soon", "overdue"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Reminders(_Model):
    lead_days: tuple[int, ...] = Field(min_length=1, max_length=10)
    overdue_every_days: int = Field(ge=1, le=180)

    @field_validator("lead_days")
    @classmethod
    def _leads(cls, value: tuple[int, ...]) -> tuple[int, ...]:
        if any(d < 0 or d > 365 for d in value) or len(set(value)) != len(value):
            raise ValueError("lead days are distinct, 0..365")
        if 0 not in value:
            raise ValueError("lead day 0 (the due day) is required")
        return tuple(sorted(value, reverse=True))


class CheckKind(_Model):
    label: str = Field(min_length=3, max_length=120)
    every_months: int | None = Field(default=None, ge=1, le=60)
    yearly_on: str | None = Field(default=None, pattern=r"^(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$")
    """``MM-DD``: due on this date every year, instead of so many months after the last entry."""
    committee: str | None = Field(default=None, pattern=KEY.pattern)
    """The committee kind that prepares it: shown on that committee's page (FR-FIT-104)."""
    boards: tuple[str, ...] = ()
    drill: bool = False
    note: str = Field(min_length=3, max_length=300)
    source: str = Field(min_length=10, max_length=600)
    """Where the kind comes from: the circular or guideline and its date as we read it, or
    "source to confirm" (FR-COMP-075)."""
    verified: bool
    """``false`` until the source has been checked against the official text (FR-COMP-075)."""
    disclosure_items: tuple[str, ...] = ()
    """CBSE Appendix IX item keys the check backs (``app/disclosure/formats``; informational)."""

    @model_validator(mode="after")
    def _one_rule(self) -> CheckKind:
        if self.yearly_on is not None:
            if self.every_months is not None:
                raise ValueError("every_months or yearly_on, not both")
            month, day = (int(p) for p in self.yearly_on.split("-"))
            if day > calendar.monthrange(2001, month)[1]:
                raise ValueError("yearly_on is no date of every year")
        return self

    @field_validator("disclosure_items")
    @classmethod
    def _items(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        bad = [i for i in value if not KEY.fullmatch(i)]
        if bad:
            raise ValueError(f"bad disclosure items {bad}")
        return value

    @field_validator("boards")
    @classmethod
    def _boards(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        unknown = [b for b in value if b not in BOARDS]
        if unknown:
            raise ValueError(f"unknown boards {unknown}")
        return value

    def applies_to(self, boards: Sequence[str]) -> bool:
        return not self.boards or any(b in self.boards for b in boards)


class ChecksCatalogue(_Model):
    version: int = Field(ge=1)
    verified: bool
    source: str = Field(min_length=10)
    reminders: Reminders
    due_soon_days: int = Field(ge=1, le=90)
    kinds: dict[str, CheckKind]

    @model_validator(mode="after")
    def _kinds(self) -> ChecksCatalogue:
        if OTHER not in self.kinds:
            raise ValueError("the reserved kind 'other' is required")
        if self.kinds[OTHER].every_months is not None or self.kinds[OTHER].yearly_on is not None:
            raise ValueError("'other' has no frequency")
        if self.kinds[OTHER].disclosure_items:
            raise ValueError("'other' backs no disclosure item")
        for key in self.kinds:
            if not KEY.fullmatch(key):
                raise ValueError(f"bad kind key {key!r}")
        return self

    def kinds_for(self, boards: Sequence[str]) -> dict[str, CheckKind]:
        """The kinds that apply to a school with ``boards`` (``other`` left out)."""
        return {k: v for k, v in self.kinds.items() if k != OTHER and v.applies_to(boards)}


TEMPLATE_FACTS: Final = frozenset(
    {"school_name", "ai_provider", "ai_region", "ai_retention_line", "query_retention_days"}
)
"""Placeholders a policy template may use: facts read at request time (FR-KB-122)."""
_PLACEHOLDER: Final = re.compile(r"\{([a-z_]+)\}")


class PolicyTemplate(_Model):
    """A short policy text a school can start from (FR-KB-122..FR-KB-125; D89): versioned here,
    filled with facts from the configuration, printed, reviewed and uploaded by the school as
    its own policy (the library keeps the clean PDF the school adds)."""

    key: str = Field(pattern=KEY.pattern)
    version: int = Field(ge=1, le=999)
    title: str = Field(min_length=5, max_length=120)
    summary: str = Field(min_length=10, max_length=300)
    suggested_roles: tuple[str, ...] = Field(max_length=20)
    sections: tuple[tuple[str, str], ...] = Field(min_length=1, max_length=20)
    """(heading, text) pairs; text may use the :data:`TEMPLATE_FACTS` placeholders only."""

    @model_validator(mode="after")
    def _placeholders(self) -> PolicyTemplate:
        for heading, text in self.sections:
            if not heading.strip() or not text.strip():
                raise ValueError(f"{self.key}: empty section")
            unknown = set(_PLACEHOLDER.findall(text)) - TEMPLATE_FACTS
            if unknown or "{" in _PLACEHOLDER.sub("", text) or "}" in _PLACEHOLDER.sub("", text):
                raise ValueError(f"{self.key}: unknown placeholder {sorted(unknown)}")
        return self


class OutlineSection(_Model):
    heading: str = Field(min_length=3, max_length=80)
    guidance: str = Field(min_length=10, max_length=600)


class PolicyOutline(_Model):
    """A policy outline the office prints and adapts (FR-WEL-005; ``verified: false``)."""

    title: str = Field(min_length=3, max_length=120)
    verified: bool
    source: str = Field(min_length=10)
    ack_roles: tuple[str, ...] = Field(max_length=50)
    review_months: int = Field(ge=1, le=60)
    sections: tuple[OutlineSection, ...] = Field(min_length=1, max_length=20)


class PolicyRules(_Model):
    version: int = Field(ge=1)
    verified: bool
    source: str = Field(min_length=10)
    review_months: int = Field(ge=1, le=60)
    reminders: Reminders
    due_soon_days: int = Field(ge=1, le=180)
    max_roles: int = Field(ge=1, le=50)
    templates: tuple[PolicyTemplate, ...] = Field(default=(), max_length=20)
    outlines: dict[str, PolicyOutline] = Field(default_factory=dict)
    """Policy outlines the office prints and adapts by hand (FR-WEL-005)."""

    @model_validator(mode="after")
    def _unique_templates(self) -> PolicyRules:
        keys = [t.key for t in self.templates]
        if len(keys) != len(set(keys)):
            raise ValueError("policy template keys must be unique")
        return self

    @model_validator(mode="after")
    def _outlines(self) -> PolicyRules:
        for key in self.outlines:
            if not KEY.fullmatch(key):
                raise ValueError(f"bad policy outline key {key!r}")
        return self


def parse_checks(raw: object) -> ChecksCatalogue:
    return ChecksCatalogue.model_validate(raw)


def parse_policies(raw: object) -> PolicyRules:
    return PolicyRules.model_validate(raw)


def _read(name: str) -> object:
    return yaml.safe_load(resources.files("app.compliance").joinpath(name).read_text("utf-8"))


@lru_cache(maxsize=1)
def checks() -> ChecksCatalogue:
    return parse_checks(_read("checks.yaml"))


@lru_cache(maxsize=1)
def policies() -> PolicyRules:
    return parse_policies(_read("policies.yaml"))


def add_months(day: dt.date, months: int) -> dt.date:
    """``day`` moved by ``months`` whole months; a day past the month's end becomes its last
    day (31 Jan + 1 month = 28 or 29 Feb)."""
    index = day.year * 12 + day.month - 1 + months
    year, month = divmod(index, 12)
    last = calendar.monthrange(year, month + 1)[1]
    return dt.date(year, month + 1, min(day.day, last))


def yearly_date(kind: CheckKind, after: dt.date) -> dt.date | None:
    """The first ``yearly_on`` date of the kind on or after ``after`` (FR-FIT-104)."""
    if kind.yearly_on is None:
        return None
    month, day = (int(p) for p in kind.yearly_on.split("-"))
    this_year = dt.date(after.year, month, day)
    return this_year if this_year >= after else dt.date(after.year + 1, month, day)


def next_due(kind: CheckKind, last_done: dt.date | None) -> dt.date | None:
    """FR-COMP-050: the day the next check falls due (``None``: never done, or no frequency)."""
    if last_done is None:
        return None
    if kind.yearly_on is not None:
        return yearly_date(kind, add_months(last_done, YEARLY_COVERS_MONTHS))
    return None if kind.every_months is None else add_months(last_done, kind.every_months)


def check_state(
    kind: CheckKind, last_done: dt.date | None, today: dt.date, *, due_soon_days: int
) -> CheckState:
    """FR-COMP-050: ``never`` (no entry), ``logged`` (no frequency), else from the next due
    date: ``overdue`` once it has passed, ``due_soon`` within ``due_soon_days``, else ``ok``."""
    if last_done is None:
        return "never"
    due = next_due(kind, last_done)
    if due is None:
        return "logged"
    left = (due - today).days
    if left < 0:
        return "overdue"
    return "due_soon" if left <= due_soon_days else "ok"


def review_state(review_due: dt.date, today: dt.date, *, due_soon_days: int) -> ReviewState:
    """FR-COMP-061: a policy review is ``overdue`` after its date (due through the date
    itself), ``due_soon`` within ``due_soon_days``, else ``ok``."""
    left = (review_due - today).days
    if left < 0:
        return "overdue"
    return "due_soon" if left <= due_soon_days else "ok"


__all__ = [
    "OTHER",
    "YEARLY_COVERS_MONTHS",
    "CheckKind",
    "CheckState",
    "ChecksCatalogue",
    "OutlineSection",
    "PolicyOutline",
    "PolicyRules",
    "PolicyTemplate",
    "Reminders",
    "ReviewState",
    "add_months",
    "check_state",
    "checks",
    "next_due",
    "parse_checks",
    "parse_policies",
    "policies",
    "review_state",
    "yearly_date",
]
