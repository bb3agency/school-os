"""DQ-033 board marks and DQ-034 second exam checks on in-memory facts (FT-10; FR-EXP-031..035,
FR-EXP-041..044).

Synthetic facts only. Findings carry board codes, component labels and maxima, never a mark or
a name; nothing is corrected or rescaled (invariant 6).
"""

from __future__ import annotations

import sys
import uuid
from collections.abc import Mapping
from decimal import Decimal
from typing import Any, cast

from tests.text_checks import without_ids

from app.dq.checks import build_checks, evaluate
from app.dq.explanations import load_explanations
from app.dq.marks_checks import (
    BoardMarksFacts,
    CatalogueSubjectFact,
    MarkFact,
    candidate_marks,
    mark_text,
)
from app.dq.profiles import load_profiles
from app.dq.rules import Finding, load_rules
from app.students import service as students

CS = sys.modules["sos_test_dq_checks_support"]
CHECKS_ALL = build_checks(load_rules())
SECOND = {s.key: s for s in students.second_exam_schemes()}
IA_X = "cbse-ia-x-2027"
SECOND_X = "cbse-second-exam-2027"

ENG = CatalogueSubjectFact(uuid.uuid4(), optional=False, board_codes=("184",))
HIN = CatalogueSubjectFact(uuid.uuid4(), optional=True, board_codes=("002", "085"))
MAT = CatalogueSubjectFact(uuid.uuid4(), optional=False, board_codes=("041", "241"))
SCI = CatalogueSubjectFact(uuid.uuid4(), optional=False, board_codes=("086",))
SST = CatalogueSubjectFact(uuid.uuid4(), optional=False, board_codes=("087",))
IT = CatalogueSubjectFact(uuid.uuid4(), optional=True, board_codes=("402",))
CATALOGUE = {"X": (ENG, HIN, MAT, SCI, SST, IT)}
CODES = {"first_language": "184", "second_language": "085", "board_subjects": "041,086,087"}


def _paper(marks: str | None, maximum: str = "20", *, absent: bool = False) -> MarkFact:
    return MarkFact(
        max_marks=Decimal(maximum), marks=None if marks is None else Decimal(marks), absent=absent
    )


def _facts(
    sid: uuid.UUID,
    papers: dict[CatalogueSubjectFact, MarkFact],
    *,
    exam: uuid.UUID | None = None,
    sources: dict[str, uuid.UUID] | None = None,
) -> BoardMarksFacts:
    exam_id = exam or uuid.uuid4()
    return BoardMarksFacts(
        sources=sources if sources is not None else {"internal_assessment": exam_id},
        subjects=CATALOGUE,
        marks={(sid, exam_id, s.id): p for s, p in papers.items()},
    )


def _candidate(values: Mapping[str, str | None], sid: uuid.UUID, class_code: str = "X") -> Any:
    return CS.facts(
        student_id=sid,
        canonical=values,
        enrolments=[CS.enrolment(class_code=class_code, current=True)],
    )


def _run(facts: Any, marks: BoardMarksFacts, profile: str = IA_X) -> list[Finding]:
    context = CS.context([facts], profiles=(profile,), board_marks={profile: marks})
    return [f for f in evaluate(context, CHECKS_ALL) if f.rule_id == "DQ-033"]


def _params(finding: Finding) -> dict[str, Any]:
    return cast("dict[str, Any]", finding.details["params"])


def test_FR_EXP_031_profiles_are_unverified_and_name_their_sources() -> None:
    profiles = load_profiles()
    marks = {k: p for k, p in profiles.items() if p.marks is not None}
    assert set(marks) == {
        "cbse-ia-x-2027",
        "cbse-ia-xii-2027",
        "cisce-internal-2027",
        "bseap-ssc-internal-2027",
    }
    for profile in [*marks.values(), profiles[SECOND_X]]:
        assert profile.verified is False
        assert profile.source
        assert profile.board is not None
    assert profiles[SECOND_X].second_exam_scheme == "cbse-second-exam-x"
    assert [a.key for a in profiles[SECOND_X].attempts] == ["first_attempt", "second_attempt"]


def test_FR_EXP_032_complete_marks_within_the_maximum_raise_nothing() -> None:
    sid = uuid.uuid4()
    papers = {s: _paper("18") for s in (ENG, HIN, MAT, SCI, SST)}
    assert _run(_candidate(CODES, sid), _facts(sid, papers)) == []


def test_FR_EXP_034_missing_absent_and_other_maximum_become_findings() -> None:
    sid = uuid.uuid4()
    papers = {
        ENG: _paper("18"),
        HIN: _paper(None, absent=True),
        MAT: _paper("80", "100"),
        SCI: _paper(None),
    }  # SST: no paper at all
    findings = {f.attribute_key: f for f in _run(_candidate(CODES, sid), _facts(sid, papers))}
    assert set(findings) == {
        "marks_085_internal_assessment",
        "marks_041_internal_assessment",
        "marks_086_internal_assessment",
        "marks_087_internal_assessment",
    }
    assert findings["marks_085_internal_assessment"].explanation_code == "DQ-033-ABSENT"
    assert findings["marks_041_internal_assessment"].explanation_code == "DQ-033-MAX"
    assert findings["marks_086_internal_assessment"].explanation_code == "DQ-033"
    assert findings["marks_087_internal_assessment"].explanation_code == "DQ-033"
    params = _params(findings["marks_041_internal_assessment"])
    assert params == {
        "profile": IA_X,
        "subject": "041 Mathematics Standard",
        "component": "Internal assessment (periodic tests, notebook, subject enrichment)",
        "max": "20",
    }
    # Codes, labels and maxima only: never the stored mark (80) in a finding.
    details = dict(findings["marks_041_internal_assessment"].details)
    details.pop("exam_id")
    assert "80" not in without_ids(details)
    for finding in findings.values():
        assert finding.details["profile_key"] == IA_X
        assert load_explanations().render(
            finding.explanation_code, "en", **{k: str(v) for k, v in _params(finding).items()}
        )


def test_FR_EXP_034_mark_above_the_maximum_is_out_of_range() -> None:
    sid = uuid.uuid4()
    papers = {s: _paper("18") for s in (ENG, HIN, SCI, SST)}
    papers[MAT] = _paper("21")  # a paper out of 20 with 21 (typed wrongly elsewhere)
    findings = _run(_candidate(CODES, sid), _facts(sid, papers))
    assert [(f.attribute_key, f.explanation_code) for f in findings] == [
        ("marks_041_internal_assessment", "DQ-033-RANGE")
    ]


def test_FR_EXP_033_unmapped_board_code_and_unlisted_code() -> None:
    sid = uuid.uuid4()
    values = {**CODES, "board_subjects": "041,086,087,999"}
    catalogue = {"X": (ENG, HIN, SCI, SST)}  # no subject carries 041 or 241
    papers = {s: _paper("18") for s in (ENG, HIN, SCI, SST)}
    facts = _facts(sid, papers)
    facts = BoardMarksFacts(sources=facts.sources, subjects=catalogue, marks=facts.marks)
    findings = {f.attribute_key: f.explanation_code for f in _run(_candidate(values, sid), facts)}
    assert findings == {
        "marks_041_internal_assessment": "DQ-033-UNMAPPED",
        "marks_999": "DQ-033-UNLISTED",
    }


def test_FR_EXP_035_component_without_an_exam_and_no_subjects() -> None:
    sid = uuid.uuid4()
    values = {**CODES, "board_subjects": "041,086,087,402"}
    papers = {s: _paper("18") for s in (ENG, HIN, MAT, SCI, SST)}
    findings = {
        f.attribute_key: f.explanation_code
        for f in _run(_candidate(values, sid), _facts(sid, papers))
    }
    # The practical component of the skill subject has no exam chosen: one finding per component.
    assert findings == {"marks_component_practical": "DQ-033-NOEXAM"}
    empty = _run(_candidate({}, sid), _facts(sid, {}))
    assert [f.explanation_code for f in empty] == ["DQ-033-NOSUBJECTS"]


def test_FR_EXP_032_only_candidates_of_the_profile_classes_are_checked() -> None:
    sid = uuid.uuid4()
    assert _run(_candidate({}, sid, class_code="IX"), _facts(sid, {})) == []


def test_FR_EXP_036_catalogue_profiles_take_electives_only_with_a_paper() -> None:
    profile = load_profiles()["cisce-internal-2027"]
    assert profile.marks is not None
    sid = uuid.uuid4()
    eng = CatalogueSubjectFact(uuid.uuid4(), optional=False, board_codes=("ENG",))
    ca = CatalogueSubjectFact(uuid.uuid4(), optional=True, board_codes=("CA",))
    exam = uuid.uuid4()
    facts = BoardMarksFacts(
        sources={"internal_assessment": exam},
        subjects={"X": (eng, ca)},
        marks={(sid, exam, eng.id): _paper("17")},
    )
    out = candidate_marks(profile.marks, student_id=sid, class_code="X", values={}, facts=facts)
    assert [line.code for line in out.lines] == ["ENG"]
    assert out.ready
    with_ca = BoardMarksFacts(
        sources=facts.sources,
        subjects=facts.subjects,
        marks={**facts.marks, (sid, exam, ca.id): _paper("40", "50")},
    )
    out = candidate_marks(profile.marks, student_id=sid, class_code="X", values={}, facts=with_ca)
    assert [(line.code, line.components[0].state) for line in out.lines] == [
        ("ENG", "ok"),
        ("CA", "ok"),
    ]


def test_mark_text_drops_trailing_zeros() -> None:
    assert mark_text(Decimal("18.00")) == "18"
    assert mark_text(Decimal("17.50")) == "17.5"
    assert mark_text(None) == ""


# --- DQ-034 second exam ---------------------------------------------------------------------------


def _second(
    values: Mapping[str, str | None], marks: BoardMarksFacts | None = None
) -> list[Finding]:
    sid = uuid.uuid4()
    facts = _candidate(values, sid)
    context = CS.context(
        [facts],
        profiles=(SECOND_X,),
        second_exam_schemes=SECOND,
        board_marks={SECOND_X: marks} if marks is not None else {},
    )
    return [f for f in evaluate(context, CHECKS_ALL) if f.rule_id == "DQ-034"]


def test_FR_EXP_042_valid_registration_and_no_registration_raise_nothing() -> None:
    ok = {**CODES, "second_exam_opt_in": "yes", "second_exam_subjects": "041,086"}
    assert _second(ok) == []
    assert _second(CODES) == []
    withdrawn = {**CODES, "second_exam_opt_in": "no", "second_exam_subjects": "041"}
    assert _second(withdrawn) == []


def test_FR_EXP_043_rule_breaks_become_one_finding_per_field() -> None:
    missing = _second({**CODES, "second_exam_opt_in": "yes"})
    assert [(f.attribute_key, f.explanation_code) for f in missing] == [
        ("second_exam_subjects", "DQ-034")
    ]
    many = _second(
        {**CODES, "second_exam_opt_in": "yes", "second_exam_subjects": "184,041,086,087"}
    )
    assert [f.explanation_code for f in many] == ["DQ-034-MANY"]
    assert many[0].details["params"] == {"profile": SECOND_X, "max": 3}
    not_taken = _second({**CODES, "second_exam_opt_in": "yes", "second_exam_subjects": "241"})
    assert [f.explanation_code for f in not_taken] == ["DQ-034-TAKEN"]
    not_offered = _second({**CODES, "second_exam_opt_in": "yes", "second_exam_subjects": "402"})
    assert [f.explanation_code for f in not_offered] == ["DQ-034-ELIGIBLE"]
    unanswered = _second({**CODES, "second_exam_subjects": "041"})
    assert [f.explanation_code for f in unanswered] == ["DQ-034-NOTREGISTERED"]


def test_FR_EXP_044_absent_limit_needs_the_first_exam_results() -> None:
    values = {**CODES, "second_exam_opt_in": "yes", "second_exam_subjects": "041"}
    sid = uuid.uuid4()
    facts = _candidate(values, sid)
    exam = uuid.uuid4()
    absent = {(sid, exam, s.id): _paper(None, "80", absent=True) for s in (ENG, HIN, SCI)}
    marks = BoardMarksFacts(sources={"first_attempt": exam}, subjects=CATALOGUE, marks=absent)
    context = CS.context(
        [facts],
        profiles=(SECOND_X,),
        second_exam_schemes=SECOND,
        board_marks={SECOND_X: marks},
    )
    findings = [f for f in evaluate(context, CHECKS_ALL) if f.rule_id == "DQ-034"]
    assert [(f.attribute_key, f.explanation_code) for f in findings] == [
        ("second_exam_opt_in", "DQ-034-ABSENT")
    ]
    # Without the first exam chosen, the rule is not checked.
    assert _second(values, BoardMarksFacts(sources={}, subjects=CATALOGUE, marks=absent)) == []


def test_FR_EXP_031_roster_roll_key_survives_non_decimal_digits() -> None:
    """A roll number such as a superscript two passes ``str.isdigit`` but not ``int``: the
    section roster must sort it as text instead of failing with a 500 (audit Q1-2)."""
    from app.dq.board_marks import _roll_key

    assert _roll_key("²") == (0, 1 << 30, "²")
    assert _roll_key("12") == (0, 12, "")
    assert _roll_key(None) == (1, 0, "")
