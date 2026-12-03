"""Committee kinds, composition hints and due rules (``committees.yaml``; FC-05; FR-CMT-001..
FR-CMT-006, FR-CMT-015..FR-CMT-018; ADR-0068).

Pure module (no database or web). ``verified: false``: every kind carries its own source and
flag; the school decides who sits on a committee and SchoolOS only shows hints and reminds.

- :func:`composition` checks a committee's active members against its kind's hints and returns
  the issues (an empty list: the composition looks complete).
- :func:`meeting_due` and :func:`meeting_state` say when the next meeting falls due: one
  interval (12 / ``meetings_per_year`` months) after the latest meeting, or after the term start
  while none was held.
- :func:`term_state` says whether the term is ``ok``, ``ending`` soon, ``ended`` or ``open``
  (no end date).
- Reminders reuse :func:`app.compliance.config.due_reminder` (the certificate lead-day rule).
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources
from typing import Final, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.compliance.config import BOARDS
from app.compliance.safety_config import add_months

KEY: Final = re.compile(r"^[a-z][a-z0-9_]{1,62}$")
OTHER: Final = "other"
MEETINGS_PER_YEAR: Final = frozenset({1, 2, 3, 4, 6, 12})

Category = Literal["staff", "parent", "external"]
CATEGORIES: Final[tuple[Category, ...]] = ("staff", "parent", "external")
TermState = Literal["ok", "ending", "ended", "open"]
MeetingState = Literal["ok", "due_soon", "overdue", "none"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class RoleRule(_Model):
    role: str = Field(pattern=KEY.pattern)
    min: int = Field(default=0, ge=0, le=50)
    max: int | None = Field(default=None, ge=1, le=50)
    woman: bool = False
    """The holder must be recorded as a woman (e.g. the POSH presiding officer)."""
    category: Category | None = None
    """The holder must be of this category (e.g. the POSH external member)."""

    @model_validator(mode="after")
    def _range(self) -> RoleRule:
        if self.max is not None and self.max < self.min:
            raise ValueError(f"{self.role}: max below min")
        return self


class Composition(_Model):
    min_members: int | None = Field(default=None, ge=1, le=100)
    women_min: int | None = Field(default=None, ge=1, le=50)
    women_share_min: float | None = Field(default=None, gt=0, le=1)
    category_share_min: dict[Category, float] = Field(default_factory=dict)
    roles: tuple[RoleRule, ...] = Field(default=(), max_length=20)

    @field_validator("category_share_min")
    @classmethod
    def _shares(cls, value: dict[Category, float]) -> dict[Category, float]:
        if any(not 0 < share <= 1 for share in value.values()):
            raise ValueError("category shares are in (0, 1]")
        return value

    @model_validator(mode="after")
    def _unique(self) -> Composition:
        keys = [r.role for r in self.roles]
        if len(keys) != len(set(keys)):
            raise ValueError("a role is named twice in a composition")
        return self

    @property
    def asks_gender(self) -> bool:
        """Whether the form asks if a member is a woman (only for kinds with a women rule)."""
        return bool(self.women_min or self.women_share_min or any(r.woman for r in self.roles))


class CommitteeKind(_Model):
    label: str = Field(min_length=3, max_length=120)
    boards: tuple[str, ...] = ()
    expected: bool = True
    """False: most schools on SchoolOS do not need it. It can be set up, but it is never listed
    as missing and counts in the inspection pack only once it exists (FR-FIT-108)."""
    confidential: bool
    term_months: int | None = Field(default=None, ge=1, le=120)
    meetings_per_year: int | None = None
    composition: Composition = Field(default_factory=Composition)
    note: str = Field(min_length=3, max_length=600)
    applies_note: str | None = Field(default=None, min_length=3, max_length=300)
    source: str = Field(min_length=10, max_length=600)
    """Where the kind comes from, as we read it, or "source to confirm" (FR-CMT-002)."""
    verified: bool
    disclosure_items: tuple[str, ...] = ()
    """CBSE Appendix IX item keys the committee's list backs (FR-CMT-024)."""

    @field_validator("boards")
    @classmethod
    def _boards(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        unknown = [b for b in value if b not in BOARDS]
        if unknown:
            raise ValueError(f"unknown boards {unknown}")
        return value

    @field_validator("meetings_per_year")
    @classmethod
    def _meetings(cls, value: int | None) -> int | None:
        if value is not None and value not in MEETINGS_PER_YEAR:
            raise ValueError(f"meetings_per_year is one of {sorted(MEETINGS_PER_YEAR)}")
        return value

    @field_validator("disclosure_items")
    @classmethod
    def _items(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        bad = [i for i in value if not KEY.fullmatch(i)]
        if bad:
            raise ValueError(f"bad disclosure items {bad}")
        return value

    @property
    def meeting_every_months(self) -> int | None:
        return 12 // self.meetings_per_year if self.meetings_per_year else None

    def applies_to(self, boards: Sequence[str]) -> bool:
        return not self.boards or any(b in self.boards for b in boards)


class Reminders(_Model):
    term_lead_days: tuple[int, ...] = Field(min_length=1, max_length=10)
    term_expired_every_days: int = Field(ge=1, le=180)
    meeting_lead_days: tuple[int, ...] = Field(min_length=1, max_length=10)
    meeting_overdue_every_days: int = Field(ge=1, le=180)

    @field_validator("term_lead_days", "meeting_lead_days")
    @classmethod
    def _leads(cls, value: tuple[int, ...]) -> tuple[int, ...]:
        if any(d < 0 or d > 365 for d in value) or len(set(value)) != len(value):
            raise ValueError("lead days are distinct, 0..365")
        if 0 not in value:
            raise ValueError("lead day 0 (the day itself) is required")
        return tuple(sorted(value, reverse=True))


class CommitteesCatalogue(_Model):
    version: int = Field(ge=1)
    verified: bool
    source: str = Field(min_length=10)
    reminders: Reminders
    term_due_soon_days: int = Field(ge=1, le=120)
    meeting_due_soon_days: int = Field(ge=1, le=60)
    roles: dict[str, str]
    kinds: dict[str, CommitteeKind]

    @model_validator(mode="after")
    def _check(self) -> CommitteesCatalogue:
        if OTHER not in self.kinds:
            raise ValueError("the reserved kind 'other' is required")
        other = self.kinds[OTHER]
        if other.meetings_per_year is not None or other.disclosure_items:
            raise ValueError("'other' has no meeting frequency and backs no disclosure item")
        if other.composition != Composition():
            raise ValueError("'other' has no composition hints")
        for key in (*self.kinds, *self.roles):
            if not KEY.fullmatch(key):
                raise ValueError(f"bad key {key!r}")
        if not self.roles or "member" not in self.roles:
            raise ValueError("the role 'member' is required")
        for key, kind in self.kinds.items():
            unknown = [r.role for r in kind.composition.roles if r.role not in self.roles]
            if unknown:
                raise ValueError(f"{key}: unknown roles {unknown}")
        return self

    def kinds_for(self, boards: Sequence[str]) -> dict[str, CommitteeKind]:
        """The kinds that apply to a school with ``boards`` (``other`` left out)."""
        return {k: v for k, v in self.kinds.items() if k != OTHER and v.applies_to(boards)}

    def kinds_for_item(self, item_key: str) -> tuple[str, ...]:
        return tuple(k for k, v in self.kinds.items() if item_key in v.disclosure_items)


def parse(raw: object) -> CommitteesCatalogue:
    return CommitteesCatalogue.model_validate(raw)


@lru_cache(maxsize=1)
def catalogue() -> CommitteesCatalogue:
    raw = yaml.safe_load(
        resources.files("app.compliance").joinpath("committees.yaml").read_text("utf-8")
    )
    return parse(raw)


# --- composition (FR-CMT-015..FR-CMT-017) ---------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Seat:
    """One active member as the composition rules see it."""

    role: str
    category: Category
    woman: bool | None


@dataclass(frozen=True, slots=True)
class Issue:
    """One composition gap. ``code``: ``too_few_members``, ``role_missing``, ``role_too_many``,
    ``role_must_be_woman``, ``role_wrong_category``, ``too_few_women``, ``women_share_low``,
    ``category_share_low``, ``gender_not_recorded``."""

    code: str
    role: str | None = None
    category: str | None = None
    needed: int | None = None
    have: int | None = None


def _share_needed(total: int, share: float) -> int:
    """The smallest whole number of members that reaches ``share`` of ``total``."""
    whole = int(total * share)
    return whole if whole >= total * share - 1e-9 else whole + 1


def composition(rules: Composition, seats: Sequence[Seat]) -> list[Issue]:  # noqa: PLR0912 - one rule per branch
    """The gaps between the active members and the kind's hints (FR-CMT-015). A rule about
    women is checked only on members whose answer is recorded; any active member without an
    answer on such a kind adds ``gender_not_recorded``."""
    issues: list[Issue] = []
    total = len(seats)
    if rules.min_members is not None and total < rules.min_members:
        issues.append(Issue("too_few_members", needed=rules.min_members, have=total))
    for rule in rules.roles:
        holders = [s for s in seats if s.role == rule.role]
        if len(holders) < rule.min:
            issues.append(Issue("role_missing", role=rule.role, needed=rule.min, have=len(holders)))
        if rule.max is not None and len(holders) > rule.max:
            issues.append(
                Issue("role_too_many", role=rule.role, needed=rule.max, have=len(holders))
            )
        if rule.woman and any(s.woman is False for s in holders):
            issues.append(Issue("role_must_be_woman", role=rule.role))
        if rule.category is not None and any(s.category != rule.category for s in holders):
            issues.append(Issue("role_wrong_category", role=rule.role, category=rule.category))
    women = sum(1 for s in seats if s.woman is True)
    if rules.women_min is not None and women < rules.women_min:
        issues.append(Issue("too_few_women", needed=rules.women_min, have=women))
    if rules.women_share_min is not None and total:
        needed = _share_needed(total, rules.women_share_min)
        if women < needed:
            issues.append(Issue("women_share_low", needed=needed, have=women))
    for category, share in rules.category_share_min.items():
        if not total:
            continue
        needed = _share_needed(total, share)
        have = sum(1 for s in seats if s.category == category)
        if have < needed:
            issues.append(Issue("category_share_low", category=category, needed=needed, have=have))
    if rules.asks_gender and any(s.woman is None for s in seats):
        issues.append(Issue("gender_not_recorded"))
    return issues


# --- term and meetings (FR-CMT-018) ---------------------------------------------------------------


def suggested_term_end(kind: CommitteeKind, term_start: dt.date) -> dt.date | None:
    """The day before the usual term has run from ``term_start`` (None: no usual term)."""
    if kind.term_months is None:
        return None
    return add_months(term_start, kind.term_months) - dt.timedelta(days=1)


def term_state(term_end: dt.date | None, today: dt.date, *, due_soon_days: int) -> TermState:
    """``open`` without an end date; ``ended`` after it (the term runs through the end date);
    ``ending`` within ``due_soon_days``; else ``ok``."""
    if term_end is None:
        return "open"
    left = (term_end - today).days
    if left < 0:
        return "ended"
    return "ending" if left <= due_soon_days else "ok"


def meeting_due(
    kind: CommitteeKind, term_start: dt.date, last_held: dt.date | None
) -> dt.date | None:
    """The day the next meeting falls due: one interval after the latest meeting, or after the
    term start while none was held (None: the kind sets no frequency)."""
    every = kind.meeting_every_months
    if every is None:
        return None
    return add_months(last_held or term_start, every)


def meeting_state(due: dt.date | None, today: dt.date, *, due_soon_days: int) -> MeetingState:
    if due is None:
        return "none"
    left = (due - today).days
    if left < 0:
        return "overdue"
    return "due_soon" if left <= due_soon_days else "ok"


__all__ = [
    "CATEGORIES",
    "OTHER",
    "Category",
    "CommitteeKind",
    "CommitteesCatalogue",
    "Composition",
    "Issue",
    "MeetingState",
    "Reminders",
    "RoleRule",
    "Seat",
    "TermState",
    "catalogue",
    "composition",
    "meeting_due",
    "meeting_state",
    "parse",
    "suggested_term_end",
    "term_state",
]
