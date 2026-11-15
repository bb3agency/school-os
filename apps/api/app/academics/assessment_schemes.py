"""Assessment schemes per board and stage, and the weighted result engine (FT-03; lead decision
D89; FR-MRK-041..FR-MRK-047; invariant 13).

**Schemes (FR-MRK-041).** One versioned YAML file per scheme in ``app/academics/schemes/``
(``bseap-cce``, ``cbse-secondary``, ``cisce``), each with ``source`` and ``verified: false`` (D3):
terms, components (with a default weight and the bounds a school may move it within), exam types
(each in one component and one term), how a component combines its papers (``average``,
``best_of`` n, ``latest``), which papers feed the annual result (``all`` or ``last_term``), what
an absent paper counts as (``left_out``: FR-MRK-005, or ``zero``) and the grade scale. Loading
refuses a file whose weights do not add up to 100, whose bounds do not hold the weight, whose
exam types name unknown components or terms, or whose grade scale does not run down to 0.

**Engine (FR-MRK-044..FR-MRK-046).** Pure functions, no database: a paper's percentage is marks
over maximum marks; a component's percentage combines the papers in scope; a period's percentage
is the weighted mean of the components that have a value (weights of components without papers
are spread over the others, so a missed component never counts as zero unless the scheme says
absent papers are zero); the grade is the first band whose minimum the percentage, rounded half
up to a whole number, reaches. Percentages are kept to two decimals (half up).
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from functools import lru_cache
from importlib import resources
from typing import Final, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

ANNUAL: Final = "annual"
SCHEMES_DIR: Final = "schemes"
_HUNDRED: Final = Decimal(100)
_CENT: Final = Decimal("0.01")
_KEY = r"^[a-z][a-z0-9_]{1,31}$"
_TYPE_KEY = r"^[A-Z][A-Z0-9]{0,7}$"
_TERM_KEY = r"^T[1-4]$"

Combine = Literal["average", "best_of", "latest"]
AnnualScope = Literal["all", "last_term"]
AbsentRule = Literal["left_out", "zero"]
ReportFormat = Literal["cce", "board_internal", "internal_written"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Term(_Model):
    key: str = Field(pattern=_TERM_KEY)
    name: str = Field(min_length=1, max_length=40)


class Component(_Model):
    key: str = Field(pattern=_KEY)
    name: str = Field(min_length=1, max_length=60)
    weight: int = Field(ge=0, le=100)
    min_weight: int = Field(ge=0, le=100)
    max_weight: int = Field(ge=0, le=100)
    combine: Combine
    best: int | None = Field(default=None, ge=1, le=10)
    annual: AnnualScope

    @model_validator(mode="after")
    def _bounds(self) -> Component:
        if not self.min_weight <= self.weight <= self.max_weight:
            raise ValueError(f"{self.key}: weight outside min_weight..max_weight")
        if (self.combine == "best_of") != (self.best is not None):
            raise ValueError(f"{self.key}: best is set exactly when combine is best_of")
        return self


class ExamType(_Model):
    key: str = Field(pattern=_TYPE_KEY)
    name: str = Field(min_length=1, max_length=60)
    component: str = Field(pattern=_KEY)
    term: str = Field(pattern=_TERM_KEY)


class GradeBand(_Model):
    grade: str = Field(min_length=1, max_length=4)
    min: int = Field(ge=0, le=100)
    points: int | None = Field(default=None, ge=0, le=10)


class Scheme(_Model):
    key: str = Field(pattern=r"^[a-z][a-z0-9-]{1,31}$")
    version: int = Field(ge=1)
    verified: bool
    source: str = Field(min_length=10)
    name: str = Field(min_length=1, max_length=80)
    board: Literal["BSEAP", "CBSE", "CISCE"]
    classes: tuple[str, ...] = Field(min_length=1)
    report_format: ReportFormat
    absent: AbsentRule
    terms: tuple[Term, ...] = Field(min_length=1, max_length=4)
    components: tuple[Component, ...] = Field(min_length=1, max_length=8)
    exam_types: tuple[ExamType, ...] = Field(min_length=1, max_length=24)
    grades: tuple[GradeBand, ...] = Field(min_length=2, max_length=12)

    @model_validator(mode="after")
    def _consistent(self) -> Scheme:
        for name, keys in (
            ("terms", [t.key for t in self.terms]),
            ("components", [c.key for c in self.components]),
            ("exam_types", [e.key for e in self.exam_types]),
            ("grades", [g.grade for g in self.grades]),
        ):
            if len(set(keys)) != len(keys):
                raise ValueError(f"{self.key}: duplicate {name}")
        if sum(c.weight for c in self.components) != 100:
            raise ValueError(f"{self.key}: component weights must add up to 100")
        components = {c.key for c in self.components}
        terms = {t.key for t in self.terms}
        for e in self.exam_types:
            if e.component not in components or e.term not in terms:
                raise ValueError(f"{self.key}: {e.key} names an unknown component or term")
        for c in components:
            if not any(e.component == c for e in self.exam_types):
                raise ValueError(f"{self.key}: component {c} has no exam type")
        for t in terms:
            if not any(e.term == t for e in self.exam_types):
                raise ValueError(f"{self.key}: term {t} has no exam type")
        mins = [g.min for g in self.grades]
        if mins != sorted(mins, reverse=True) or len(set(mins)) != len(mins) or mins[-1] != 0:
            raise ValueError(f"{self.key}: grades must run from the highest minimum down to 0")
        return self

    # --- lookups ----------------------------------------------------------------------------

    @property
    def periods(self) -> tuple[str, ...]:
        """Term keys in order, then ``annual``."""
        return (*(t.key for t in self.terms), ANNUAL)

    def exam_type(self, key: str) -> ExamType | None:
        return next((e for e in self.exam_types if e.key == key), None)

    def component(self, key: str) -> Component | None:
        return next((c for c in self.components if c.key == key), None)

    def term_name(self, period: str) -> str:
        if period == ANNUAL:
            return "Annual"
        return next((t.name for t in self.terms if t.key == period), period)

    def types_in(self, period: str) -> tuple[ExamType, ...]:
        """The exam types that can feed ``period`` (every type for the annual result)."""
        if period == ANNUAL:
            return self.exam_types
        return tuple(e for e in self.exam_types if e.term == period)

    def default_weights(self) -> dict[str, int]:
        return {c.key: c.weight for c in self.components}

    def grade_for(self, percent: Decimal | None) -> GradeBand | None:
        if percent is None:
            return None
        whole = percent.quantize(Decimal(1), rounding=ROUND_HALF_UP)
        return next((g for g in self.grades if whole >= g.min), self.grades[-1])


def weight_errors(scheme: Scheme, weights: Mapping[str, int]) -> list[tuple[str, str]]:
    """Problems of a school's weights (FR-MRK-043): every component named once, each within its
    bounds, together 100. ``(field, code)`` pairs; empty when the weights are fine."""
    errors: list[tuple[str, str]] = []
    known = {c.key for c in scheme.components}
    for key in weights:
        if key not in known:
            errors.append((f"weights.{key}", "unknown_component"))
    for c in scheme.components:
        value = weights.get(c.key)
        if value is None:
            errors.append((f"weights.{c.key}", "weight_missing"))
        elif not c.min_weight <= value <= c.max_weight:
            errors.append((f"weights.{c.key}", "weight_out_of_bounds"))
    if not errors and sum(weights.values()) != 100:
        errors.append(("weights", "weights_not_100"))
    return errors


def _read(name: str) -> Scheme:
    text = resources.files("app.academics").joinpath(SCHEMES_DIR, name).read_text("utf-8")
    return Scheme.model_validate(yaml.safe_load(text))


@lru_cache(maxsize=1)
def load_schemes() -> dict[str, Scheme]:
    """Every scheme file, by key (validated; a broken file fails at start-up and in CI)."""
    folder = resources.files("app.academics").joinpath(SCHEMES_DIR)
    out: dict[str, Scheme] = {}
    for entry in sorted(folder.iterdir(), key=lambda e: e.name):
        if entry.name.endswith(".yaml"):
            scheme = _read(entry.name)
            if f"{scheme.key}.yaml" != entry.name or scheme.key in out:
                raise ValueError(f"{entry.name}: the file name must be the scheme key")
            out[scheme.key] = scheme
    return out


def get_scheme(key: str) -> Scheme | None:
    return load_schemes().get(key)


# --- engine ---------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Paper:
    """One stored paper of a student in one catalogue subject (FR-MRK-005 fields)."""

    exam_id: uuid.UUID
    exam_type: str
    held_on: dt.date
    marks: Decimal | None
    max_marks: Decimal
    absent: bool


@dataclass(frozen=True, slots=True)
class ComponentResult:
    key: str
    percent: Decimal | None
    weight: Decimal
    """The weight used for this period (spread when another component had no value)."""
    papers: int
    absent: int


@dataclass(frozen=True, slots=True)
class PeriodResult:
    period: str
    percent: Decimal | None
    grade: str | None
    points: int | None
    components: tuple[ComponentResult, ...]
    exam_ids: tuple[uuid.UUID, ...]


def _q(value: Decimal) -> Decimal:
    return value.quantize(_CENT, rounding=ROUND_HALF_UP)


def _paper_percent(scheme: Scheme, paper: Paper) -> Decimal | None:
    if paper.absent:
        return Decimal(0) if scheme.absent == "zero" else None
    if paper.marks is None or paper.max_marks <= 0:
        return None
    return paper.marks * _HUNDRED / paper.max_marks


def _in_scope(
    scheme: Scheme, component: Component, period: str, papers: Sequence[Paper]
) -> list[Paper]:
    types = {e.key: e for e in scheme.exam_types if e.component == component.key}
    mine = [p for p in papers if p.exam_type in types]
    if period != ANNUAL:
        return [p for p in mine if types[p.exam_type].term == period]
    if component.annual == "all":
        return mine
    order = [t.key for t in scheme.terms]
    used = {types[p.exam_type].term for p in mine}
    last = next((t for t in reversed(order) if t in used), None)
    return [p for p in mine if types[p.exam_type].term == last]


def _combine(component: Component, scored: list[tuple[Paper, Decimal]]) -> Decimal | None:
    if not scored:
        return None
    if component.combine == "latest":
        return max(scored, key=lambda s: (s[0].held_on, str(s[0].exam_id)))[1]
    values = [v for _, v in scored]
    if component.combine == "best_of":
        values = sorted(values, reverse=True)[: component.best or len(values)]
    return sum(values, Decimal(0)) / len(values)


def compute(
    scheme: Scheme, weights: Mapping[str, int], papers: Sequence[Paper], period: str
) -> PeriodResult:
    """The weighted result of one student in one subject for a term or the year (FR-MRK-044)."""
    parts: list[tuple[Component, Decimal | None, int, int]] = []
    used: list[uuid.UUID] = []
    for component in scheme.components:
        scope = _in_scope(scheme, component, period, papers)
        scored = [(p, v) for p in scope if (v := _paper_percent(scheme, p)) is not None]
        used.extend(p.exam_id for p in scope)
        parts.append(
            (component, _combine(component, scored), len(scope), sum(1 for p in scope if p.absent))
        )
    counted = sum(
        (Decimal(weights.get(c.key, c.weight)) for c, v, _, _ in parts if v is not None),
        Decimal(0),
    )
    results: list[ComponentResult] = []
    total = Decimal(0)
    for c, value, n, absent in parts:
        w = Decimal(weights.get(c.key, c.weight))
        effective = (w * _HUNDRED / counted) if value is not None and counted > 0 else Decimal(0)
        if value is not None and counted > 0:
            total += value * w
        results.append(
            ComponentResult(
                key=c.key,
                percent=None if value is None else _q(value),
                weight=_q(effective),
                papers=n,
                absent=absent,
            )
        )
    percent = _q(total / counted) if counted > 0 else None
    band = scheme.grade_for(percent)
    return PeriodResult(
        period=period,
        percent=percent,
        grade=None if band is None else band.grade,
        points=None if band is None else band.points,
        components=tuple(results),
        exam_ids=tuple(dict.fromkeys(used)),
    )


__all__ = [
    "ANNUAL",
    "AbsentRule",
    "Component",
    "ComponentResult",
    "ExamType",
    "GradeBand",
    "Paper",
    "PeriodResult",
    "ReportFormat",
    "Scheme",
    "Term",
    "compute",
    "get_scheme",
    "load_schemes",
    "weight_errors",
]
