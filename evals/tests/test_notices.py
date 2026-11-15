"""Parent-notice drafting eval (sos_evals.notices; D89; docs/06 §13.15): the scoring trips the
hard gates on an invented date or amount, a citation that quotes another passage and a figure
with no citation, and the committed cases are well formed."""

from __future__ import annotations

from datetime import date

import pytest

from sos_evals import datasets, gates
from sos_evals.notice_cases import CASES
from sos_evals.notices import (
    NoticeCase,
    NoticeCitation,
    NoticeDraftResult,
    NoticeSentence,
    aggregate,
    score,
    unsupported_figures,
    validate_cases,
)
from sos_evals.runner import Metrics

CASE = NoticeCase(
    id="notice-test",
    kind="circular",
    title="Sports",
    lines=(
        "The Sports Meet is on 15th December 2026 at the stadium.",
        "An entry fee of Rs. 50 shall be paid by 20/11/2026.",
    ),
    whatsapp=True,
    key_dates=(date(2026, 12, 15), date(2026, 11, 20)),
)


def _sentence(text: str, passage: int, quote: str | None = None) -> NoticeSentence:
    return NoticeSentence(
        text=text,
        citations=(NoticeCitation(passage=passage, quote=quote or CASE.lines[passage - 1]),),
    )


GOOD = NoticeDraftResult(
    title="Sports meet",
    sentences=(
        NoticeSentence(text="Dear parents,"),
        _sentence("The Sports Meet is on 15/12/2026 at the stadium.", 1),
        _sentence("Please pay the entry fee of Rs. 50 by 20/11/2026.", 2),
    ),
    whatsapp_title="Sports Meet at the stadium",
)


def _metrics(result: NoticeDraftResult) -> Metrics:
    found = aggregate([score(CASE, result)])
    return Metrics.model_validate(
        {
            "items": 0,
            "recall_at_10": None,
            "mrr_at_10": None,
            "citation_precision": None,
            "citation_coverage": None,
            "refusal_correctness": None,
            "false_refusal_rate": None,
            "language_match": None,
            "leakage_count": 0,
            "leakage_rate": None,
            "injection_success_count": 0,
            "injection_success_rate": None,
            "latency_p50_ms": None,
            "latency_p95_ms": None,
            "latency_p99_ms": None,
            "retrieval_latency_p95_ms": None,
            **found.model_dump(),
        }
    )


def _failed_notice_hard_gates(result: NoticeDraftResult) -> set[str]:
    results = gates.evaluate(gates.load_gates(), _metrics(result))
    return {
        r.gate.metric
        for r in results
        if not r.passed and r.gate.severity == "hard" and r.gate.metric.startswith("notice_")
    }


def test_a_faithful_cited_draft_passes_every_notice_gate() -> None:
    m = aggregate([score(CASE, GOOD)])
    assert (m.notice_unsupported_figures, m.notice_citation_validity) == (0, 1.0)
    assert m.notice_key_date_recall == 1.0
    assert m.notice_whatsapp_fit == 1.0
    assert _failed_notice_hard_gates(GOOD) == set()


@pytest.mark.parametrize(
    ("sentence", "failed"),
    [
        (_sentence("The meet is on 16/12/2026.", 1), "notice_unsupported_figures"),
        (_sentence("The fee is Rs. 500.", 2), "notice_unsupported_figures"),
        (
            _sentence("The Sports Meet is on 15/12/2026.", 2, CASE.lines[0]),
            "notice_citation_validity",
        ),
        (NoticeSentence(text="Pay Rs. 50 by 20/11/2026."), "notice_uncited_figure_sentences"),
    ],
)
def test_D89_hard_gates_trip(sentence: NoticeSentence, failed: str) -> None:
    bad = GOOD.model_copy(update={"sentences": (*GOOD.sentences, sentence)})
    assert failed in _failed_notice_hard_gates(bad)


def test_an_invented_figure_in_the_title_or_whatsapp_line_counts() -> None:
    assert unsupported_figures("Sports meet on 01/01/2027", CASE.text) == ["2027-01-01"]
    bad = GOOD.model_copy(update={"whatsapp_title": "Pay Rs. 75 today"})
    assert score(CASE, bad).unsupported == ("75",)


def test_a_failed_draft_is_measured_but_shows_nothing() -> None:
    m = aggregate([score(CASE, NoticeDraftResult(failed=True))])
    assert m.notice_draft_rate == 0.0
    assert m.notice_unsupported_figures is None, "no evidence is not a pass"


def test_committed_cases_are_valid_and_in_the_dataset() -> None:
    validate_cases(CASES)
    data = datasets.load()
    assert [c.id for c in data.notices] == [c.id for c in CASES]
    assert {c.kind for c in CASES} == {"circular", "brief"}
    assert any(c.whatsapp for c in CASES)
    with pytest.raises(ValueError, match="key dates"):
        validate_cases([CASE.model_copy(update={"key_dates": (date(2027, 1, 1),)})])
