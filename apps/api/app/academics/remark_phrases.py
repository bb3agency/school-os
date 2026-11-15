"""Report-card remark phrase bank and the per-student facts a draft is made from (ADR-0065;
FR-RC-031..FR-RC-036; D90, lead default, PO to confirm). Pure: no database, web or AI.

:func:`facts_for` reduces ONE child's locked report-card results and attendance to the minimum a
remark needs (invariant 14, ADR-0065 decision 3): the overall band, the trend against the
previous term, the subjects that stand out with their grades, and the attendance band. It has
no parameter for behaviour notes, flags, wellbeing, guardians, other children, Aadhaar, caste or
religion, so none can reach a draft.

:func:`phrase_bank_draft` writes a teacher-style English remark from those facts with the
versioned phrases of ``remark_phrases.yaml`` (it works with AI off). The child's first name is
the placeholder :data:`PLACEHOLDER` until :func:`fill_name` puts it in on the server.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache
from importlib import resources
from typing import Final, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

Band = Literal["excellent", "good", "satisfactory", "needs_support"]
Trend = Literal["improved", "declined", "steady"]
AttendanceBand = Literal["high", "fair", "low"]

PLACEHOLDER: Final = "[CHILD]"
"""What a draft writes for the child's first name until the server fills it in."""

BAND_ORDER: Final[tuple[Band, ...]] = ("needs_support", "satisfactory", "good", "excellent")
_RANK: Final = {b: i for i, b in enumerate(BAND_ORDER)}
_NAME: Final = re.compile(r"\{name\}")


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Bands(_Model):
    excellent: int = Field(ge=1, le=100)
    good: int = Field(ge=1, le=100)
    satisfactory: int = Field(ge=1, le=100)

    @model_validator(mode="after")
    def _ordered(self) -> Bands:
        if not self.excellent > self.good > self.satisfactory:
            raise ValueError("bands must fall: excellent > good > satisfactory")
        return self


class AttendanceRule(_Model):
    min_percent: int = Field(ge=0, le=100)
    label: str = Field(min_length=1, max_length=40)


class AttendanceBands(_Model):
    high: AttendanceRule
    fair: AttendanceRule
    low: AttendanceRule


Variants = tuple[str, ...]


class Phrases(_Model):
    overall: dict[Band, Variants]
    strengths: Variants = Field(min_length=1)
    needs_work: Variants = Field(min_length=1)
    trend: dict[Trend, Variants]
    attendance: dict[AttendanceBand, Variants]
    closing: dict[Band, Variants]

    @model_validator(mode="after")
    def _complete(self) -> Phrases:
        for slot, table, keys in (
            ("overall", self.overall, BAND_ORDER),
            ("closing", self.closing, BAND_ORDER),
            ("trend", self.trend, ("improved", "declined", "steady")),
            ("attendance", self.attendance, ("high", "fair", "low")),
        ):
            missing = [k for k in keys if not table.get(k)]  # type: ignore[call-overload]
            if missing:
                raise ValueError(f"phrases.{slot}: no variants for {missing}")
        for text in self.all_phrases():
            if re.search(r"\d", text):
                raise ValueError(f"a phrase writes a number: {text!r}")
            if "{" in _NAME.sub("", text).replace("{subjects}", ""):
                raise ValueError(f"unknown placeholder in {text!r}")
        return self

    def all_phrases(self) -> list[str]:
        out: list[str] = [*self.strengths, *self.needs_work]
        for table in (self.overall, self.trend, self.attendance, self.closing):
            for variants in table.values():
                out.extend(variants)
        return out


class PhraseBank(_Model):
    version: int = Field(ge=1)
    bands: Bands
    max_named_subjects: int = Field(ge=1, le=3)
    trend_points: int = Field(ge=1, le=50)
    attendance: AttendanceBands
    name_fallback: str = Field(min_length=1, max_length=40)
    phrases: Phrases


@lru_cache(maxsize=1)
def load_phrase_bank() -> PhraseBank:
    raw = resources.files("app.academics").joinpath("remark_phrases.yaml").read_text("utf-8")
    return PhraseBank.model_validate(yaml.safe_load(raw))


# --- facts --------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SubjectFact:
    name: str
    grade: str | None
    band: Band | None


@dataclass(frozen=True, slots=True)
class RemarkFacts:
    """What one child's remark may be written from (ADR-0065 decision 3). ``ref`` is an opaque
    label (``S1``...) for this request only; the student id never leaves the server."""

    ref: str
    overall_band: Band
    overall_grade: str | None
    trend: Trend | None
    attendance_band: AttendanceBand | None
    strengths: tuple[str, ...]
    needs_work: tuple[str, ...]
    subjects: tuple[SubjectFact, ...]

    @property
    def grades(self) -> frozenset[str]:
        found = {s.grade for s in self.subjects if s.grade}
        if self.overall_grade:
            found.add(self.overall_grade)
        return frozenset(found)


def band_of(percent: Decimal | float | None, bank: PhraseBank) -> Band | None:
    if percent is None:
        return None
    value = Decimal(str(percent))
    if value >= bank.bands.excellent:
        return "excellent"
    if value >= bank.bands.good:
        return "good"
    if value >= bank.bands.satisfactory:
        return "satisfactory"
    return "needs_support"


def attendance_band_of(
    present: int | None, working_days: int | None, bank: PhraseBank
) -> AttendanceBand | None:
    """The attendance band from days present out of working days; None without a calendar."""
    if present is None or not working_days:
        return None
    percent = Decimal(present) * 100 / Decimal(working_days)
    rules = bank.attendance
    if percent >= rules.high.min_percent:
        return "high"
    if percent >= rules.fair.min_percent:
        return "fair"
    return "low"


def facts_for(
    ref: str,
    *,
    overall_percent: Decimal | None,
    overall_grade: str | None,
    subjects: Sequence[tuple[str, Decimal | None, str | None]],
    previous_overall: Decimal | None,
    present: int | None,
    working_days: int | None,
    bank: PhraseBank | None = None,
) -> RemarkFacts | None:
    """One child's facts from their own card: ``subjects`` are (name, percent, grade) of the
    period. None when the child has no overall result (no draft without results)."""
    bank = bank or load_phrase_bank()
    overall = band_of(overall_percent, bank)
    if overall is None or overall_percent is None:
        return None
    rows = [(name, pct, grade, band_of(pct, bank)) for name, pct, grade in subjects]
    rated = [(name, pct, band) for name, pct, _, band in rows if pct is not None and band]
    rank = _RANK[overall]
    strong = sorted(
        (r for r in rated if _RANK[r[2]] > rank and _RANK[r[2]] >= _RANK["good"]),
        key=lambda r: (-r[1], r[0]),
    )
    weak = sorted(
        (r for r in rated if _RANK[r[2]] < rank or r[2] == "needs_support"),
        key=lambda r: (r[1], r[0]),
    )
    limit = bank.max_named_subjects
    trend: Trend | None = None
    if previous_overall is not None:
        delta = overall_percent - previous_overall
        if delta >= bank.trend_points:
            trend = "improved"
        elif delta <= -bank.trend_points:
            trend = "declined"
        else:
            trend = "steady"
    return RemarkFacts(
        ref=ref,
        overall_band=overall,
        overall_grade=overall_grade,
        trend=trend,
        attendance_band=attendance_band_of(present, working_days, bank),
        strengths=tuple(r[0] for r in strong[:limit]),
        needs_work=tuple(r[0] for r in weak[:limit] if r[0] not in {s[0] for s in strong}),
        subjects=tuple(SubjectFact(name=n, grade=g, band=b) for n, _, g, b in rows),
    )


# --- phrase-bank drafts -------------------------------------------------------------------------


def _pick(variants: Sequence[str], seed: str, slot: str) -> str:
    digest = hashlib.sha256(f"{seed}|{slot}".encode()).digest()
    return variants[int.from_bytes(digest[:4], "big") % len(variants)]


def _subjects(names: Sequence[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _fill(text: str, subjects: Sequence[str] = ()) -> str:
    out = _NAME.sub(PLACEHOLDER, text)
    if subjects:
        out = out.replace("{subjects}", _subjects(subjects))
    return out[:1].upper() + out[1:]


def phrase_bank_draft(
    facts: RemarkFacts, seed: str, max_chars: int, bank: PhraseBank | None = None
) -> str:
    """A teacher-style remark from the phrase bank (deterministic for ``seed``: the student and
    period). Sentences are added in order (overall, strengths, needs work, trend, attendance,
    closing) while the remark stays within ``max_chars`` once the name is filled in (the
    placeholder is counted as a long first name)."""
    bank = bank or load_phrase_bank()
    p = bank.phrases
    sentences = [_fill(_pick(p.overall[facts.overall_band], seed, "overall"))]
    if facts.strengths:
        sentences.append(_fill(_pick(p.strengths, seed, "strengths"), facts.strengths))
    if facts.needs_work:
        sentences.append(_fill(_pick(p.needs_work, seed, "needs_work"), facts.needs_work))
    if facts.trend is not None:
        sentences.append(_fill(_pick(p.trend[facts.trend], seed, "trend")))
    if facts.attendance_band is not None:
        sentences.append(_fill(_pick(p.attendance[facts.attendance_band], seed, "attendance")))
    closing = _fill(_pick(p.closing[facts.overall_band], seed, "closing"))
    budget = max_chars - len(closing) - 1
    kept: list[str] = []
    used = 0
    for i, sentence in enumerate(sentences):
        cost = _length(sentence) + (1 if kept else 0)
        if i > 0 and used + cost > budget:
            continue
        kept.append(sentence)
        used += cost
    if used + 1 + _length(closing) <= max_chars:
        kept.append(closing)
    return " ".join(kept)


_NAME_ROOM: Final = 20
"""Characters a filled-in first name may take (the placeholder's length is replaced by this)."""


def _length(text: str) -> int:
    return len(text) + text.count(PLACEHOLDER) * (_NAME_ROOM - len(PLACEHOLDER))


def fill_name(text: str, first_name: str, bank: PhraseBank | None = None) -> str:
    """Put the child's first name in place of :data:`PLACEHOLDER` (the fallback text when the
    name is only initials: capitalised at a sentence start, lower case inside one)."""
    bank = bank or load_phrase_bank()
    if first_name:
        return text.replace(PLACEHOLDER, first_name)
    fallback = bank.name_fallback
    out: list[str] = []
    pos = 0
    for match in re.finditer(re.escape(PLACEHOLDER), text):
        before = text[: match.start()].rstrip()
        at_start = not before or before[-1] in ".!?"
        out.append(text[pos : match.start()])
        out.append(fallback if at_start else fallback[:1].lower() + fallback[1:])
        pos = match.end()
    out.append(text[pos:])
    return "".join(out)


__all__ = [
    "BAND_ORDER",
    "PLACEHOLDER",
    "AttendanceBand",
    "Band",
    "PhraseBank",
    "RemarkFacts",
    "SubjectFact",
    "Trend",
    "attendance_band_of",
    "band_of",
    "facts_for",
    "fill_name",
    "load_phrase_bank",
    "phrase_bank_draft",
]
