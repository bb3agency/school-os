"""Board attendance eligibility rules and the computation (``eligibility.yaml``; FT-07;
FR-ATT-036..FR-ATT-042). Pure module: no database or web.

- :func:`load_rules` reads and validates the YAML once (unique reason keys, a counting cut-off
  that exists, sources as https URLs). Every board rule carries ``verified: false`` (D3).
- :func:`window_for` gives the default counting window of a year: the year's first day to the
  board's cut-off (1 January) inside the year, clamped to the year.
- :func:`assess` turns one student's counts into the percentage, the best percentage still
  possible by the cut-off, the attended days still needed and a status:
  ``eligible`` (at or above the threshold plus the watch margin), ``watch`` (at or above the
  threshold, within the margin), ``at_risk`` (below it now, still reachable by attending every
  remaining working day), ``short`` (cannot reach it by the cut-off) or ``no_data`` (no working
  day counted yet). Without a school calendar the days to the cut-off are unknown: then no
  projection is made and ``short`` is never given.

Information only: nothing here decides anything (PRV-005, owner decision D16).
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from functools import lru_cache
from importlib import resources
from typing import Final, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.academics.config import AttendanceStatus

KEY: Final = re.compile(r"^[a-z][a-z0-9_]{1,30}$")
CLASS_CODE: Final = re.compile(r"^[A-Z0-9]{1,8}$")
_TENTH: Final = Decimal("0.1")
Status = Literal["eligible", "watch", "at_risk", "short", "no_data"]
STATUSES: Final[tuple[Status, ...]] = ("eligible", "watch", "at_risk", "short", "no_data")
BELOW: Final[frozenset[str]] = frozenset({"at_risk", "short"})
"""The statuses of the "below threshold" list."""


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Cutoff(_Model):
    month: int = Field(ge=1, le=12)
    day: int = Field(ge=1, le=31)

    @model_validator(mode="after")
    def _exists(self) -> Cutoff:
        dt.date(2028, self.month, self.day)  # a leap year: 29 February is allowed
        return self


class BoardRule(_Model):
    label: str = Field(min_length=2, max_length=40)
    threshold_percent: int = Field(ge=1, le=100)
    relaxation_points: int = Field(ge=0, le=100)
    classes: tuple[str, ...] = Field(min_length=1, max_length=8)
    optional_classes: tuple[str, ...] = Field(default=(), max_length=8)
    default_cutoff: Cutoff
    verified: bool
    sources: tuple[str, ...] = Field(min_length=1)
    source_note: str = Field(min_length=20, max_length=600)

    @field_validator("classes", "optional_classes")
    @classmethod
    def _codes(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any(not CLASS_CODE.match(c) for c in value) or len(set(value)) != len(value):
            raise ValueError("class codes must be unique and look like X or XII")
        return value

    @field_validator("sources")
    @classmethod
    def _sources(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any(not s.startswith("https://") for s in value):
            raise ValueError("sources must be https URLs")
        return value

    @model_validator(mode="after")
    def _disjoint(self) -> BoardRule:
        if set(self.classes) & set(self.optional_classes):
            raise ValueError("a class is both required and optional")
        if self.relaxation_points >= self.threshold_percent:
            raise ValueError("relaxation_points must be below the threshold")
        return self

    @property
    def allowed_classes(self) -> tuple[str, ...]:
        return (*self.classes, *self.optional_classes)


class Reason(_Model):
    key: str = Field(pattern=KEY.pattern)
    label: str = Field(min_length=3, max_length=80)
    sensitive: bool


class Limits(_Model):
    max_note_chars: int = Field(ge=50, le=500)
    max_reference_chars: int = Field(ge=10, le=100)
    max_condonations_listed: int = Field(ge=50, le=2000)
    max_sheet_students: int = Field(ge=50, le=500)


class EligibilityRules(_Model):
    version: int = Field(ge=1)
    rule_version: int = Field(ge=1)
    boards: dict[str, BoardRule] = Field(min_length=1)
    attended_statuses: tuple[AttendanceStatus, ...] = Field(min_length=1)
    watch_margin_points: int = Field(ge=0, le=20)
    reasons: tuple[Reason, ...] = Field(min_length=1, max_length=12)
    limits: Limits

    @field_validator("boards")
    @classmethod
    def _boards(cls, value: dict[str, BoardRule]) -> dict[str, BoardRule]:
        unknown = sorted(set(value) - {"BSEAP", "CBSE", "CISCE"})
        if unknown:
            raise ValueError(f"unknown boards {unknown}")
        return value

    @model_validator(mode="after")
    def _unique(self) -> EligibilityRules:
        keys = [r.key for r in self.reasons]
        if len(keys) != len(set(keys)):
            raise ValueError("reason keys must be unique")
        return self

    def reason(self, key: str) -> Reason | None:
        return next((r for r in self.reasons if r.key == key), None)


@lru_cache(maxsize=1)
def load_rules() -> EligibilityRules:
    raw = yaml.safe_load(
        resources.files("app.academics").joinpath("eligibility.yaml").read_text("utf-8")
    )
    return EligibilityRules.model_validate(raw)


def window_for(rule: BoardRule, starts_on: dt.date, ends_on: dt.date) -> tuple[dt.date, dt.date]:
    """The default counting window of an academic year: its first day to the board's cut-off
    (the first such month and day after the start), never after the year's last day."""
    cut = rule.default_cutoff
    for year in (starts_on.year, starts_on.year + 1):
        try:
            day = dt.date(year, cut.month, cut.day)
        except ValueError:  # 29 February in a common year
            day = dt.date(year, cut.month, 28)
        if day > starts_on:
            return starts_on, min(day, ends_on)
    return starts_on, ends_on


@dataclass(frozen=True, slots=True)
class Assessment:
    percent: float | None
    """Attended days / working days counted so far, one decimal."""
    max_percent: float | None
    """The best percentage still possible at the cut-off (None without a calendar)."""
    days_needed: int | None
    """Attended days still needed to reach the threshold at the cut-off (0: reached)."""
    shortfall_points: float | None
    """Threshold minus the percentage so far (0 at or above it)."""
    beyond_relaxation: bool
    """Even the best percentage is below the threshold minus the reported relaxation."""
    status: Status


def _pct(part: int, whole: int) -> float:
    """One decimal, rounded half up like every other percentage (FR-MRK-005), never the
    half-even of ``round``: 61 of 80 days is 76.3, not 76.2."""
    return float((Decimal(part * 100) / Decimal(whole)).quantize(_TENTH, rounding=ROUND_HALF_UP))


def assess(
    *,
    attended: int,
    counted_days: int,
    window_days: int | None,
    threshold: int,
    relaxation: int,
    margin: int,
) -> Assessment:
    """One student's figures. ``counted_days``: working days from the window start to today
    (or the cut-off); ``window_days``: working days of the whole window (None when there is no
    calendar to count future days with)."""
    if counted_days <= 0:
        return Assessment(None, None, None, None, False, "no_data")
    attended = min(attended, counted_days)
    percent = _pct(attended, counted_days)
    shortfall = max(0.0, round(threshold - percent, 1))
    below_now = attended * 100 < threshold * counted_days
    if window_days is None:
        status: Status = "at_risk" if below_now else "eligible"
        if not below_now and attended * 100 < (threshold + margin) * counted_days:
            status = "watch"
        return Assessment(percent, None, None, shortfall, False, status)
    total = max(window_days, counted_days)
    remaining = total - counted_days
    required = -(-threshold * total // 100)  # ceil without floats
    needed = max(0, required - attended)
    best = attended + remaining
    max_percent = _pct(best, total)
    beyond = best * 100 < (threshold - relaxation) * total
    if best < required:
        status = "short"
    elif below_now:
        status = "at_risk"
    elif attended * 100 < (threshold + margin) * counted_days:
        status = "watch"
    else:
        status = "eligible"
    return Assessment(percent, max_percent, needed, shortfall, beyond, status)


__all__ = [
    "BELOW",
    "STATUSES",
    "Assessment",
    "BoardRule",
    "EligibilityRules",
    "Reason",
    "Status",
    "assess",
    "load_rules",
    "window_for",
]
