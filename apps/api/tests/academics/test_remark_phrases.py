"""The report-card remark phrase bank and per-child facts (ADR-0065; FR-RC-033..FR-RC-036;
invariants 13, 14). Pure: no database. Synthetic values only."""

from __future__ import annotations

import dataclasses
import inspect
import re
from decimal import Decimal

import pytest

from app.academics import remark_phrases as rp

SUBJECTS = [
    ("English", Decimal("91"), "A1"),
    ("Mathematics", Decimal("44"), "C2"),
    ("General Science", Decimal("72"), "B2"),
]


def _facts(**kw: object) -> rp.RemarkFacts:
    args: dict[str, object] = {
        "overall_percent": Decimal("72"),
        "overall_grade": "B1",
        "subjects": SUBJECTS,
        "previous_overall": Decimal("64"),
        "present": 180,
        "working_days": 190,
    }
    args.update(kw)
    found = rp.facts_for("S1", **args)  # type: ignore[arg-type]
    assert found is not None
    return found


def test_FR_RC_033_phrase_bank_is_versioned_complete_and_writes_no_numbers() -> None:
    bank = rp.load_phrase_bank()
    assert bank.version >= 1
    for text in bank.phrases.all_phrases():
        assert not re.search(r"\d", text), text
        for pronoun in (" he ", " she ", " his ", " her "):
            assert pronoun not in f" {text.lower()} ", text
    for band in rp.BAND_ORDER:
        assert bank.phrases.overall[band]
        assert bank.phrases.closing[band]


def test_FR_RC_043_facts_take_only_results_and_attendance() -> None:
    """The facts builder has no input for notes, flags, wellbeing, guardians or identity."""
    params = set(inspect.signature(rp.facts_for).parameters)
    assert params == {
        "ref",
        "overall_percent",
        "overall_grade",
        "subjects",
        "previous_overall",
        "present",
        "working_days",
        "bank",
    }
    fields = {f.name for f in dataclasses.fields(rp.RemarkFacts)}
    assert fields == {
        "ref",
        "overall_band",
        "overall_grade",
        "trend",
        "attendance_band",
        "strengths",
        "needs_work",
        "subjects",
    }


def test_FR_RC_034_bands_trend_strengths_and_attendance() -> None:
    f = _facts()
    assert f.overall_band == "good"
    assert f.trend == "improved"
    assert f.attendance_band == "high"
    assert f.strengths == ("English",)
    assert f.needs_work == ("Mathematics",)
    assert _facts(previous_overall=Decimal("80")).trend == "declined"
    assert _facts(previous_overall=Decimal("70")).trend == "steady"
    assert _facts(previous_overall=None).trend is None
    assert _facts(present=150, working_days=190).attendance_band == "fair"
    assert _facts(present=100, working_days=190).attendance_band == "low"
    assert _facts(present=None, working_days=None).attendance_band is None
    assert (
        rp.facts_for(
            "S1",
            overall_percent=None,
            overall_grade=None,
            subjects=[],
            previous_overall=None,
            present=None,
            working_days=None,
        )
        is None
    )


def test_FR_RC_035_drafts_are_deterministic_bounded_and_use_the_placeholder() -> None:
    f = _facts()
    one = rp.phrase_bank_draft(f, "student-1|T1", 300)
    assert one == rp.phrase_bank_draft(f, "student-1|T1", 300)
    assert rp.PLACEHOLDER in one
    assert "English" in one
    assert "Mathematics" in one
    assert not re.search(r"\d", one)
    seen = {rp.phrase_bank_draft(f, f"student-{i}|T1", 300) for i in range(30)}
    assert len(seen) > 1, "a class does not get one identical remark"
    short = rp.phrase_bank_draft(f, "student-1|T1", 120)
    assert len(rp.fill_name(short, "Abcdefghijklmnopqrst")) <= 120


@pytest.mark.parametrize(
    ("name", "expected"),
    [("Ravi", "Ravi has"), ("", "The student has")],
)
def test_FR_RC_036_name_is_filled_in_on_the_server(name: str, expected: str) -> None:
    text = f"{rp.PLACEHOLDER} has done well. Teachers can help {rp.PLACEHOLDER} more."
    filled = rp.fill_name(text, name)
    assert filled.startswith(expected)
    assert rp.PLACEHOLDER not in filled
    if not name:
        assert "help the student more" in filled
