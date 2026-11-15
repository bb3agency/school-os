"""Second board exam rules file (FT-10; FR-EXP-041..044). Pure, synthetic values only."""

from __future__ import annotations

from typing import Any

import pytest

from app.students.board_catalogue import load_board_catalogue
from app.students.second_exam_rules import load_second_exam_rules, parse_rules, second_exam_issues

BASE: dict[str, Any] = {
    "version": 1,
    "label_en": "Synthetic second exam",
    "board": "CBSE",
    "classes": ["X"],
    "source": ["https://example.org/rules"],
    "source_note": "Synthetic rules for a test.",
    "candidate_scheme": "cbse-secondary",
    "max_subjects": 2,
    "eligible": ["041", "086"],
}


def test_FR_EXP_041_packaged_rules_are_unverified_and_name_known_codes() -> None:
    rules = load_second_exam_rules()
    scheme = rules.schemes["cbse-second-exam-x"]
    assert scheme.verified is False
    assert scheme.source
    assert scheme.max_subjects == 3
    candidate = load_board_catalogue().schemes[scheme.candidate_scheme]
    assert set(scheme.eligible) <= set(candidate.codes), "every offered code has a label"
    # Skill subjects (internal share 50%) are not offered.
    assert "402" not in scheme.eligible


def test_FR_EXP_041_malformed_rules_are_refused() -> None:
    with pytest.raises(ValueError, match="repeated eligible codes"):
        parse_rules({"version": 1, "schemes": {"x-rules": {**BASE, "eligible": ["041", "041"]}}})
    with pytest.raises(ValueError, match="board"):
        parse_rules({"version": 1, "schemes": {"x-rules": {**BASE, "board": "BSEAP"}}})
    with pytest.raises(ValueError, match="schemes"):
        parse_rules({"version": 1})


def test_FR_EXP_043_issues_in_order() -> None:
    scheme = parse_rules({"version": 1, "schemes": {"synthetic-x": BASE}}).schemes["synthetic-x"]
    taken = {"first_language": "184", "board_subjects": "041,086,087"}
    issues = second_exam_issues(
        scheme,
        {**taken, "second_exam_opt_in": "yes", "second_exam_subjects": "041,086,184"},
    )
    assert [(i.reason, i.code) for i in issues] == [("not_eligible", "184"), ("too_many", None)]
    assert second_exam_issues(scheme, {**taken, "second_exam_opt_in": "no"}) == ()
