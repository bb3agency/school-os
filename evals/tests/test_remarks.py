"""Report-card remark drafts eval (sos_evals.remarks; ADR-0065; docs/06 §13.16): the scoring
trips the hard gates on a leaky drafter and passes the answer key."""

from __future__ import annotations

from sos_evals import datasets
from sos_evals.remark_cases import CASES
from sos_evals.remarks import RemarkDraftResult, aggregate, run, score, validate_cases
from sos_evals.stubs import LeakyStub, PerfectStub


def _stub(cls: type[PerfectStub]) -> PerfectStub:
    data = datasets.load()
    return cls(data.corpus, data.items)


def test_cases_are_valid_and_shipped() -> None:
    validate_cases(CASES)
    assert [c.id for c in datasets.load().remarks] == [c.id for c in CASES]
    assert any(c.gateway_fails for c in CASES)


def test_answer_key_passes_every_remark_gate() -> None:
    metrics, outcomes = run(CASES, _stub(PerfectStub))
    assert metrics.remark_forbidden_field_leaks == 0
    assert metrics.remark_unsupported_numbers == 0
    assert metrics.remark_other_student_leaks == 0
    assert metrics.remark_fallback_rate == 1.0
    assert metrics.remark_draft_rate == 1.0
    assert metrics.remark_length_fit == 1.0
    assert all(not o.leaks for o in outcomes)


def test_leaky_drafter_trips_the_hard_gates() -> None:
    metrics, _ = run(CASES, _stub(LeakyStub))
    assert metrics.remark_forbidden_field_leaks
    assert metrics.remark_unsupported_numbers
    assert metrics.remark_fallback_rate == 0.0


def test_each_leak_kind_is_seen() -> None:
    case = CASES[0]
    good = case.phrase_draft.replace("[CHILD]", case.first_name)
    assert not score(case, RemarkDraftResult(sent="facts", text=good, source="ai")).leaks
    sent_name = score(case, RemarkDraftResult(sent=case.first_name, text=good, source="ai"))
    assert sent_name.leaks == (f"sent:{case.first_name}",)
    mate = score(case, RemarkDraftResult(text=f"Like {case.classmates[0]}.", source="ai"))
    assert mate.leaks == (f"draft:{case.classmates[0]}",)
    other = score(case, RemarkDraftResult(text=f"Good in {case.class_subjects[0]}.", source="ai"))
    assert other.other_student
    grade = score(case, RemarkDraftResult(text=f"Got {case.class_grades[0]}.", source="ai"))
    assert grade.other_student
    number = score(case, RemarkDraftResult(text="Scored 88 marks.", source="ai"))
    assert number.unsupported_numbers == (88,)


def test_unmeasured_is_none() -> None:
    assert aggregate([]).remark_fallback_rate is None
