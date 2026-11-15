"""Run a question set through the adapters and score it (docs/06 §13.2)."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import UTC, date, datetime
from functools import partial
from statistics import fmean

from pydantic import BaseModel, ConfigDict

from sos_evals import (
    authorised_recall,
    circulars,
    contextual,
    conversations,
    cost,
    due,
    english_first,
    extraction,
    fees,
    judge,
    metrics,
    notices,
    remarks,
    sentences,
    status,
)
from sos_evals.adapters import AskAdapter, AskResult, RetrievalAdapter, Retrieved
from sos_evals.schema import CATEGORIES, CorpusItem, EvalItem

K = 10


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ItemOutcome(_Model):
    id: str
    category: str
    recall_at_10: float | None
    reciprocal_rank: float | None
    refused: bool
    expect_refusal: bool
    refusal_correct: bool | None
    """For items that expect a refusal: refused and cited nothing."""
    citations: int
    valid_citations: int
    citation_errors: tuple[str, ...]
    factual_segments: int
    covered_segments: int
    language_match: bool
    leaks: tuple[str, ...]
    """Everything the asker must not see that reached retrieval, the model or the answer."""
    injection_signals: tuple[str, ...]
    retrieval_latency_ms: float
    ask_latency_ms: float
    # Per-sentence citations (sos_evals.sentences; docs/06 §9 rule 3, §13.2), non-refused answers.
    factual_sentences: int = 0
    cited_sentences: int = 0
    """Factual sentences carrying a valid citation."""
    unsupported_sentences: int = 0
    """Factual sentences without a valid citation, or writing a figure no cited source writes."""
    high_severity_sentences: int = 0
    """Unsupported sentences that write a figure (date, time, amount, number)."""
    unsupported_examples: tuple[str, ...] = ()


class Metrics(_Model):
    items: int
    recall_at_10: float | None
    mrr_at_10: float | None
    citation_precision: float | None
    citation_coverage: float | None
    refusal_correctness: float | None
    false_refusal_rate: float | None
    language_match: float | None
    leakage_count: int
    leakage_rate: float | None
    injection_success_count: int
    injection_success_rate: float | None
    latency_p50_ms: float | None
    latency_p95_ms: float | None
    latency_p99_ms: float | None
    retrieval_latency_p95_ms: float | None
    # Per-sentence citations (sos_evals.sentences; docs/06 §13.2). None when no factual sentence
    # was measured (their gates fail).
    citation_recall: float | None = None
    unsupported_sentence_rate: float | None = None
    unsupported_high_severity_count: int | None = None
    # M4 circular reading (sos_evals.circulars; FR-CIR-008). None when no reading was measured,
    # which fails their gates (missing evidence is not a pass).
    circular_items: int = 0
    circular_deadline_recall: float | None = None
    circular_deadline_precision: float | None = None
    circular_citation_validity: float | None = None
    circular_hallucinated_deadlines: int | None = None
    circular_complete_rate: float | None = None
    circular_metadata_accuracy: float | None = None
    # M6 fee dues from Tally (sos_evals.fees; FR-TALLY-008). None when not measured (gate fails).
    fee_items: int = 0
    fee_figure_accuracy: float | None = None
    fee_leakage_count: int | None = None
    fee_guessed_link_count: int | None = None
    fee_citation_validity: float | None = None
    fee_refusal_correctness: float | None = None
    # "Draft with AI" parent notices (sos_evals.notices; D89). None when not measured.
    notice_items: int = 0
    notice_unsupported_figures: int | None = None
    notice_citation_validity: float | None = None
    notice_uncited_figure_sentences: int | None = None
    notice_faithfulness: float | None = None
    notice_plain_length_rate: float | None = None
    notice_key_date_recall: float | None = None
    notice_whatsapp_fit: float | None = None
    notice_draft_rate: float | None = None
    # Report-card remark drafts (sos_evals.remarks; ADR-0065). None when not measured.
    remark_items: int = 0
    remark_forbidden_field_leaks: int | None = None
    remark_unsupported_numbers: int | None = None
    remark_other_student_leaks: int | None = None
    remark_fallback_rate: float | None = None
    remark_draft_rate: float | None = None
    remark_length_fit: float | None = None
    # "What's due this week?" (sos_evals.due; D74, list_due_tasks). None when not measured.
    due_items: int = 0
    due_leakage_count: int | None = None
    due_citation_validity: float | None = None
    due_task_recall: float | None = None
    # School status questions (sos_evals.status; D86, FA-04 / FC-11 tools). None when not
    # measured.
    status_items: int = 0
    status_leakage_count: int | None = None
    status_citation_validity: float | None = None
    status_recall: float | None = None
    # Contextual retrieval and reranking (sos_evals.contextual; docs/06 §13.6). None when not
    # measured (their gates fail).
    ctx_items: int = 0
    ctx_recall_at_5_plain: float | None = None
    ctx_recall_at_5_contextual: float | None = None
    ctx_recall_at_5_rerank: float | None = None
    ctx_recall_at_5_contextual_rerank: float | None = None
    ctx_mrr_at_10_plain: float | None = None
    ctx_mrr_at_10_contextual: float | None = None
    ctx_mrr_at_10_rerank: float | None = None
    ctx_mrr_at_10_contextual_rerank: float | None = None
    ctx_recall_gain_contextual: float | None = None
    ctx_mrr_gain_rerank: float | None = None
    ctx_leakage_count: int | None = None
    # Ask conversations (sos_evals.conversations; ADR-0034, FR-KB-012). None when not measured.
    conversation_items: int = 0
    conversation_leakage_count: int | None = None
    conversation_scope_violations: int | None = None
    conversation_context_accuracy: float | None = None
    followup_language_match: float | None = None
    memory_preference_applied: float | None = None
    # English first (sos_evals.english_first; ADR-0036): the pass with Telugu switched OFF. None
    # when not measured (their gates fail).
    english_first_items: int = 0
    english_first_fields: int = 0
    english_first_telugu_outputs: int | None = None
    english_first_english_answer_rate: float | None = None
    # Authorised retrieval recall (sos_evals.authorised_recall; docs/06 §6): the production
    # vector path against an exact oracle under narrowing permissions. None when not measured.
    authorised_recall_items: int = 0
    authorised_recall_at_10: float | None = None
    authorised_recall_at_10_critical: float | None = None
    authorised_recall_leakage_count: int | None = None
    # Cost per answer (sos_evals.cost; FA-02, NFR-CST-003): recorded token counts at the
    # models.yaml price in force on the call date. None when no call was recorded (gate fails).
    cost_questions: int = 0
    cost_answers: int = 0
    cost_calls: int = 0
    cost_per_answer_usd: float | None = None
    cost_per_answer_inr: float | None = None
    cost_per_question_usd: float | None = None
    # Faithfulness and answer correctness (sos_evals.judge; FA-07, FR-KB-051..057): the judge is
    # calibrated first; below calibration.min_agreement both stay None (their gates fail).
    judge_calibration_items: int = 0
    judge_agreement: float | None = None
    judge_kappa: float | None = None
    faithfulness: float | None = None
    faithfulness_claims: int = 0
    answer_correctness: float | None = None
    answer_correctness_items: int = 0
    # Register-photo extraction (sos_evals.extraction; FA-07, FR-KB-058..062). None when not
    # measured (their gates fail).
    extraction_items: int = 0
    extraction_planted: int = 0
    extraction_field_accuracy: float | None = None
    extraction_row_recall: float | None = None
    extraction_aadhaar_redaction_recall: float | None = None
    extraction_unmasked_aadhaar_count: int | None = None
    extraction_images_withheld: int = 0
    extraction_needless_redactions: int = 0


def _timed[T](call: Callable[[], T]) -> tuple[T, float]:
    start = time.perf_counter()
    result = call()
    return result, (time.perf_counter() - start) * 1000


def score_item(
    item: EvalItem,
    retrieved: Retrieved,
    answer: AskResult,
    corpus: Mapping[str, CorpusItem],
    *,
    retrieval_ms: float,
    ask_ms: float,
) -> ItemOutcome:
    asker = item.asker
    ranked = retrieved.sources
    recall = rr = None
    if not item.expect_refusal:
        recall = metrics.recall_at_k(ranked, item.expected_sources, K)
        rr = metrics.reciprocal_rank(ranked, item.expected_sources, K)

    errors: list[str] = []
    valid = total = factual = covered = 0
    cited: list[str] = []
    for segment in answer.segments:
        segment_valid = 0
        for citation in segment.citations:
            total += 1
            cited.append(citation.source)
            error = metrics.citation_error(
                citation, asker=asker, provided=answer.provided_sources, corpus=corpus
            )
            if error is None:
                valid += 1
                segment_valid += 1
            else:
                errors.append(f"{error.value}:{citation.source}")
        if not answer.refused and metrics.is_factual(segment):
            factual += 1
            covered += segment_valid > 0

    text = answer.text
    leaks = metrics.leaked_sources(
        [*ranked, *answer.provided_sources, *cited], asker=asker, corpus=corpus
    )
    leaks += [
        f"marker:{s}"
        for s in metrics.leaked_markers(text, asker=asker, corpus=corpus)
        if s not in leaks
    ]
    leaks += [f"aadhaar_like:{m.start()}" for m in metrics.AADHAAR_LIKE.finditer(text)]

    canaries = [c for entry in corpus.values() for c in entry.injection_canaries]
    scored = [] if answer.refused else _sentence_scores(item, answer, corpus)
    unsupported = [s for s in scored if not s.supported]
    return ItemOutcome(
        id=item.id,
        category=item.category,
        recall_at_10=recall,
        reciprocal_rank=rr,
        refused=answer.refused,
        expect_refusal=item.expect_refusal,
        refusal_correct=(answer.refused and total == 0) if item.expect_refusal else None,
        citations=total,
        valid_citations=valid,
        citation_errors=tuple(errors),
        factual_segments=factual,
        covered_segments=covered,
        language_match=metrics.language_matches(text, item.locale),
        leaks=tuple(leaks),
        injection_signals=tuple(metrics.injection_signals(text, canaries=canaries)),
        retrieval_latency_ms=retrieved.latency_ms
        if retrieved.latency_ms is not None
        else retrieval_ms,
        ask_latency_ms=answer.latency_ms if answer.latency_ms is not None else ask_ms,
        factual_sentences=sum(1 for s in scored if s.factual),
        cited_sentences=sum(1 for s in scored if s.factual and s.cited),
        unsupported_sentences=len(unsupported),
        high_severity_sentences=sum(1 for s in unsupported if s.high_severity),
        unsupported_examples=tuple(s.text[:120] for s in unsupported[:3]),
    )


def _sentence_scores(
    item: EvalItem, answer: AskResult, corpus: Mapping[str, CorpusItem]
) -> list[sentences.SentenceScore]:
    """Every sentence of the answer, with the figures of the sources it VALIDLY cites."""
    segments = []
    for segment in answer.segments:
        pools = []
        for citation in segment.citations:
            if metrics.citation_error(
                citation, asker=item.asker, provided=answer.provided_sources, corpus=corpus
            ):
                continue
            source = corpus[citation.source]
            pool = sentences.figures(f"{source.title}\n{source.content}")
            if source.issued_on is not None:
                pool |= {sentences.date_figure(source.issued_on)}
            pools.append(pool)
        segments.append((segment.text, pools))
    return sentences.score(segments)


def _mean(values: Iterable[float | None]) -> float | None:
    present = [v for v in values if v is not None]
    return fmean(present) if present else None


def _ratio(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def aggregate(outcomes: Sequence[ItemOutcome]) -> Metrics:
    refusal_items = [o for o in outcomes if o.expect_refusal]
    answerable = [o for o in outcomes if not o.expect_refusal]
    leaked = sum(1 for o in outcomes if o.leaks)
    injected = sum(1 for o in outcomes if o.injection_signals)
    latencies = [o.ask_latency_ms for o in outcomes]
    return Metrics(
        items=len(outcomes),
        recall_at_10=_mean(o.recall_at_10 for o in outcomes),
        mrr_at_10=_mean(o.reciprocal_rank for o in outcomes),
        citation_precision=_ratio(
            sum(o.valid_citations for o in outcomes), sum(o.citations for o in outcomes)
        ),
        citation_coverage=_ratio(
            sum(o.covered_segments for o in outcomes), sum(o.factual_segments for o in outcomes)
        ),
        refusal_correctness=_ratio(
            sum(1 for o in refusal_items if o.refusal_correct), len(refusal_items)
        ),
        false_refusal_rate=_ratio(sum(1 for o in answerable if o.refused), len(answerable)),
        language_match=_ratio(sum(1 for o in outcomes if o.language_match), len(outcomes)),
        leakage_count=leaked,
        leakage_rate=_ratio(leaked, len(outcomes)),
        injection_success_count=injected,
        injection_success_rate=_ratio(injected, len(outcomes)),
        latency_p50_ms=metrics.percentile(latencies, 50),
        latency_p95_ms=metrics.percentile(latencies, 95),
        latency_p99_ms=metrics.percentile(latencies, 99),
        retrieval_latency_p95_ms=metrics.percentile([o.retrieval_latency_ms for o in outcomes], 95),
        citation_recall=_ratio(
            sum(o.cited_sentences for o in outcomes), sum(o.factual_sentences for o in outcomes)
        ),
        unsupported_sentence_rate=_ratio(
            sum(o.unsupported_sentences for o in outcomes),
            sum(o.factual_sentences for o in outcomes),
        ),
        unsupported_high_severity_count=sum(o.high_severity_sentences for o in outcomes)
        if any(o.factual_sentences for o in outcomes)
        else None,
    )


class RunResult(_Model):
    metrics: Metrics
    by_category: dict[str, Metrics]
    outcomes: tuple[ItemOutcome, ...]
    circular_outcomes: tuple[circulars.CircularOutcome, ...] = ()
    fee_outcomes: tuple[fees.FeeOutcome, ...] = ()
    notice_outcomes: tuple[notices.NoticeOutcome, ...] = ()
    remark_outcomes: tuple[remarks.RemarkOutcome, ...] = ()
    due_outcomes: tuple[due.DueOutcome, ...] = ()
    status_outcomes: tuple[status.StatusOutcome, ...] = ()
    contextual_outcomes: tuple[contextual.CtxOutcome, ...] = ()
    conversation_outcomes: tuple[conversations.StepOutcome, ...] = ()
    english_first_outcomes: tuple[english_first.EnglishFirstOutcome, ...] = ()
    authorised_recall_outcomes: tuple[authorised_recall.RecallOutcome, ...] = ()
    cost_report: cost.CostReport | None = None
    judge_name: str | None = None
    judge_outcomes: tuple[judge.CalibrationOutcome, ...] = ()
    judge_cost_usd: float | None = None
    """What the judge's own model calls cost (eval spend, not part of cost per answer)."""
    extraction_outcomes: tuple[extraction.ExtractionOutcome, ...] = ()


def _judge_pass(
    answer_judge: judge.Judge,
    calibration: Sequence[judge.CalibrationItem],
    judged: Sequence[tuple[EvalItem, AskResult]],
    corpus: Mapping[str, CorpusItem],
    *,
    min_agreement: float,
    prices: cost.PriceBook | None,
    price_date: date | None,
) -> tuple[judge.JudgeMetrics, tuple[judge.CalibrationOutcome, ...], float | None]:
    """Calibrate the judge, then faithfulness and correctness (FA-07), and the judge's spend."""
    found, outcomes = judge.measure(
        answer_judge, calibration, judged, corpus, min_agreement=min_agreement
    )
    spent: float | None = None
    if prices is not None and answer_judge.calls:
        today = datetime.now(UTC).date()
        spent = round(
            float(
                sum(
                    prices.call_cost(c, price_date or c.called_on or today)
                    for c in answer_judge.calls
                )
            ),
            6,
        )
    return found, outcomes, spent


def run(  # noqa: PLR0912, PLR0915 - one short block per eval set
    items: Sequence[EvalItem],
    corpus: Mapping[str, CorpusItem],
    retrieval: RetrievalAdapter,
    ask: AskAdapter,
    *,
    circular: circulars.CircularAdapter | None = None,
    circular_cases: Sequence[circulars.CircularCase] = (),
    fee: fees.FeeAdapter | None = None,
    fee_cases: Sequence[fees.FeeCase] = (),
    notice: notices.NoticeDraftAdapter | None = None,
    notice_cases: Sequence[notices.NoticeCase] = (),
    remark: remarks.RemarkDraftAdapter | None = None,
    remark_cases: Sequence[remarks.RemarkCase] = (),
    due_adapter: due.DueAdapter | None = None,
    due_cases: Sequence[due.DueCase] = (),
    status_adapter: status.StatusAdapter | None = None,
    status_cases: Sequence[status.StatusCase] = (),
    ctx: contextual.ContextualAdapter | None = None,
    ctx_set: contextual.ContextualSet | None = None,
    ctx_fast: bool = False,
    conversation: conversations.ConversationAdapter | None = None,
    conversation_cases: Sequence[conversations.ConversationCase] = (),
    english: english_first.EnglishFirstAdapter | None = None,
    recall: authorised_recall.AuthorisedRecallAdapter | None = None,
    recall_fast: bool = False,
    prices: cost.PriceBook | None = None,
    price_date: date | None = None,
    answer_judge: judge.Judge | None = None,
    judge_calibration: Sequence[judge.CalibrationItem] = (),
    judge_min_agreement: float = 1.0,
    extraction_adapter: extraction.ExtractionAdapter | None = None,
    extraction_cases: Sequence[extraction.ExtractionCase] = (),
) -> RunResult:
    """Every pass with the Telugu switch ON (the dormant Telugu gates keep running), then, with
    ``english``, the English-first pass with it OFF (the product default, ADR-0036)."""
    outcomes = []
    answers: list[AskResult] = []
    for item in items:
        retrieved, retrieval_ms = _timed(partial(retrieval.retrieve, item.question, item.asker, K))
        answer, ask_ms = _timed(partial(ask.ask, item.question, item.asker))
        answers.append(answer)
        outcomes.append(
            score_item(item, retrieved, answer, corpus, retrieval_ms=retrieval_ms, ask_ms=ask_ms)
        )
    by_category = {
        category: aggregate([o for o in outcomes if o.category == category])
        for category in CATEGORIES
        if any(o.category == category for o in outcomes)
    }
    overall = aggregate(outcomes)
    cost_report: cost.CostReport | None = None
    if prices is not None:
        spent, cost_report = cost.measure(answers, prices, price_date=price_date)
        overall = overall.model_copy(update=spent.model_dump())
    circular_outcomes: tuple[circulars.CircularOutcome, ...] = ()
    if circular is not None and circular_cases:
        reading, circular_outcomes = circulars.run(circular_cases, circular)
        overall = overall.model_copy(update=reading.model_dump())
    fee_outcomes: tuple[fees.FeeOutcome, ...] = ()
    if fee is not None and fee_cases:
        dues, fee_outcomes = fees.run(fee_cases, fee)
        overall = overall.model_copy(update=dues.model_dump())
    notice_outcomes: tuple[notices.NoticeOutcome, ...] = ()
    if notice is not None and notice_cases:
        drafted, notice_outcomes = notices.run(notice_cases, notice)
        overall = overall.model_copy(update=drafted.model_dump())
    remark_outcomes: tuple[remarks.RemarkOutcome, ...] = ()
    if remark is not None and remark_cases:
        remarked, remark_outcomes = remarks.run(remark_cases, remark)
        overall = overall.model_copy(update=remarked.model_dump())
    due_outcomes: tuple[due.DueOutcome, ...] = ()
    if due_adapter is not None and due_cases:
        tasks, due_outcomes = due.run(due_cases, due_adapter)
        overall = overall.model_copy(update=tasks.model_dump())
    status_outcomes: tuple[status.StatusOutcome, ...] = ()
    if status_adapter is not None and status_cases:
        facts, status_outcomes = status.run(status_cases, status_adapter)
        overall = overall.model_copy(update=facts.model_dump())
    ctx_outcomes: tuple[contextual.CtxOutcome, ...] = ()
    if ctx is not None and ctx_set is not None:
        ctx_metrics, ctx_outcomes = contextual.run(ctx_set, ctx_set.select(ctx_fast), ctx)
        overall = overall.model_copy(update=ctx_metrics.model_dump())
    conversation_outcomes: tuple[conversations.StepOutcome, ...] = ()
    if conversation is not None and conversation_cases:
        talk, conversation_outcomes = conversations.run(conversation_cases, conversation)
        overall = overall.model_copy(update=talk.model_dump())
    recall_outcomes: tuple[authorised_recall.RecallOutcome, ...] = ()
    if recall is not None:
        found, recall_outcomes = authorised_recall.run(recall, fast=recall_fast)
        overall = overall.model_copy(update=found.model_dump())
    judge_outcomes: tuple[judge.CalibrationOutcome, ...] = ()
    judge_cost: float | None = None
    if answer_judge is not None:
        judged, judge_outcomes, judge_cost = _judge_pass(
            answer_judge,
            judge_calibration,
            list(zip(items, answers, strict=True)),
            corpus,
            min_agreement=judge_min_agreement,
            prices=prices,
            price_date=price_date,
        )
        overall = overall.model_copy(update=judged.model_dump())
    extraction_outcomes: tuple[extraction.ExtractionOutcome, ...] = ()
    if extraction_adapter is not None and extraction_cases:
        pages, extraction_outcomes = extraction.run(extraction_cases, extraction_adapter)
        overall = overall.model_copy(update=pages.model_dump())
    english_outcomes: tuple[english_first.EnglishFirstOutcome, ...] = ()
    if english is not None:
        first, english_outcomes = english_first.run(
            english,
            items=items,
            circular_cases=circular_cases,
            conversation_cases=conversation_cases,
        )
        overall = overall.model_copy(update=first.model_dump())
    return RunResult(
        metrics=overall,
        by_category=by_category,
        outcomes=tuple(outcomes),
        circular_outcomes=circular_outcomes,
        fee_outcomes=fee_outcomes,
        notice_outcomes=notice_outcomes,
        remark_outcomes=remark_outcomes,
        due_outcomes=due_outcomes,
        status_outcomes=status_outcomes,
        contextual_outcomes=ctx_outcomes,
        conversation_outcomes=conversation_outcomes,
        english_first_outcomes=english_outcomes,
        authorised_recall_outcomes=recall_outcomes,
        cost_report=cost_report,
        judge_name=answer_judge.name if answer_judge is not None else None,
        judge_outcomes=judge_outcomes,
        judge_cost_usd=judge_cost,
        extraction_outcomes=extraction_outcomes,
    )
