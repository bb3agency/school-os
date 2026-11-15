"""ADR-0006 embeddings comparison: Recall@10 per candidate, model and dimension (FA-03; docs/06
§13.14; FR-KB-105..FR-KB-107).

The harness side of the comparison the ADR-0006 evaluation plan describes. The runner
(``apps/api/tests/knowledge/embeddings_eval.py``) builds one :class:`Run` per candidate variant
(provider x model x dimensions) from the application's providers and passes them in; this module
never imports application code and does no I/O except :func:`load_rules`.

For every variant:

1. every ``corpus.jsonl`` document is embedded as ``title + blank line + content``
   (``input_type="document"``; the production context header is title-like) and every selected
   question with ``input_type="query"``, in calls of ``batch_size`` texts (latency per call);
2. per question the candidate pool is the documents the asker may retrieve, decided by the
   harness's own ACL oracle (:func:`sos_evals.acl.retrievable`) BEFORE ranking, as SQL does in
   production (invariant 8);
3. the pool is ranked by cosine similarity (vector-only); optionally a reranker reorders the
   vector top ``rerank_candidates`` (a failed call keeps the vector order and is counted);
4. Recall@10 and MRR@10 overall and per locale (``en``, ``te``, ``mixed``), p95 latency per
   embed call, texts and characters sent (a token proxy), ``halfvec`` storage bytes per chunk.

A variant that cannot run (no provider implementation, offline run) is reported as
``unavailable`` with the reason; a provider failure as ``failed`` with the error type only (never
its message: providers' messages may echo input). The ADR-0006 "Proposed decision rule" and the
512-dimension rule are evaluated for the report and decide nothing: selection is the owner's.
"""

from __future__ import annotations

import math
import time
import tomllib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from sos_evals.acl import can_ask, retrievable
from sos_evals.datasets import EVALS_DIR, Dataset, Suite
from sos_evals.metrics import percentile, recall_at_k, reciprocal_rank
from sos_evals.schema import CorpusItem, EvalItem, Locale

RULES_PATH: Final = EVALS_DIR / "embeddings.toml"
LOCALES: Final[tuple[Locale, ...]] = ("en", "te", "mixed")
InputType = Literal["document", "query"]
Residency = Literal["india", "india_unverified", "outside_india", "local"]
Status = Literal["ok", "unavailable", "failed"]


class Embedder(Protocol):
    """The application's ``EmbeddingsProvider`` shape (structural; no import)."""

    @property
    def model(self) -> str: ...

    @property
    def dimensions(self) -> int: ...

    def embed(self, texts: Sequence[str], input_type: InputType) -> list[list[float]]: ...


class Ranker(Protocol):
    """The application's ``Reranker`` shape (structural; no import)."""

    @property
    def model(self) -> str: ...

    def rerank(self, query: str, passages: Sequence[str], *, timeout_s: float) -> list[float]: ...


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Rules(_Model):
    k: int = Field(ge=1, le=100)
    categories: tuple[str, ...] = Field(min_length=1)
    batch_size: int = Field(ge=1, le=1000)
    min_recall_at_10: float = Field(ge=0, le=1)
    min_mrr_at_10: float = Field(ge=0, le=1)
    max_locale_gap_points: float = Field(ge=0, le=100)
    residency_tolerance_points: float = Field(ge=0, le=100)


def load_rules(path: Path = RULES_PATH) -> Rules:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    return Rules.model_validate({**data["comparison"], **data["decision_rule"]})


@dataclass(frozen=True)
class Run:
    """One embedding variant to compare (built by the runner)."""

    candidate: str
    """The ``embeddings.yaml`` candidate key (or ``fake`` for the offline floor)."""
    provider: str
    model: str | None
    dimensions: int
    residency: Residency
    embedder: Embedder | None = None
    unavailable: str | None = None
    """Why this variant cannot run (no implementation, offline run); ``embedder`` is then None."""

    @property
    def name(self) -> str:
        return f"{self.candidate}/{self.model or '-'}@{self.dimensions}"


@dataclass(frozen=True)
class RerankRun:
    name: str
    """``vertex``, ``voyage`` or ``fake``."""
    ranker: Ranker | None = None
    unavailable: str | None = None
    residency: Residency = "local"


class LocaleScore(_Model):
    questions: int
    recall_at_10: float | None = None
    mrr_at_10: float | None = None


class VariantResult(_Model):
    name: str
    candidate: str
    provider: str
    model: str | None
    dimensions: int
    residency: Residency
    reranker: str | None = None
    status: Status
    detail: str = ""
    overall: LocaleScore = LocaleScore(questions=0)
    by_locale: dict[str, LocaleScore] = Field(default_factory=dict)
    p95_embed_call_ms: float | None = None
    texts_embedded: int = 0
    chars_embedded: int = 0
    storage_bytes_per_chunk: int = 0
    """``halfvec``: 2 bytes per dimension (docs/05 §6)."""
    rerank_failures: int = 0
    leaked: int = 0
    """Ranked documents the asker may not retrieve (0 by construction: the pool is filtered)."""
    passes_decision_rule: bool | None = None
    rule_notes: tuple[str, ...] = ()


class DimensionVerdict(_Model):
    candidate: str
    model: str
    larger: int
    smaller: int
    recall_loss_points: float
    prefer_smaller: bool


class Comparison(_Model):
    dataset_sha256: str
    suite: str
    k: int
    questions: int
    documents: int
    variants: tuple[VariantResult, ...]
    dimension_rule: tuple[DimensionVerdict, ...] = ()
    notes: tuple[str, ...] = ()


def document_text(item: CorpusItem) -> str:
    return f"{item.title}\n\n{item.content}"


def select_questions(dataset: Dataset, suite: Suite, rules: Rules) -> list[EvalItem]:
    """Answerable questions whose expected sources are all documents, asked by someone who
    may ask."""
    out: list[EvalItem] = []
    for item in dataset.select(suite):
        if item.category not in rules.categories or item.expect_refusal or item.leakage_probe:
            continue
        if item.injection or not item.expected_sources or not can_ask(item.asker):
            continue
        if all(dataset.corpus[s].kind == "document" for s in item.expected_sources):
            out.append(item)
    return out


def _unit(vector: Sequence[float]) -> list[float]:
    norm = math.sqrt(sum(x * x for x in vector))
    return [x / norm for x in vector] if norm else [0.0 for _ in vector]


def rank_authorised(
    question: EvalItem,
    query_vector: Sequence[float],
    unit_documents: Mapping[str, Sequence[float]],
    corpus: Mapping[str, CorpusItem],
) -> list[str]:
    """The documents the asker may retrieve (ACL oracle FIRST, invariant 8), by cosine
    similarity to the query; ties by source id. ``unit_documents`` are L2-normalised."""
    qvec = _unit(query_vector)
    pool = [s for s in unit_documents if retrievable(question.asker, corpus[s])]
    sims = {s: sum(x * y for x, y in zip(qvec, unit_documents[s], strict=True)) for s in pool}
    return sorted(pool, key=lambda s: (-sims[s], s))


@dataclass
class _Embedded:
    vectors: list[list[float]] = field(default_factory=list)
    call_ms: list[float] = field(default_factory=list)
    chars: int = 0


def _embed_all(
    embedder: Embedder,
    texts: Sequence[str],
    input_type: InputType,
    batch_size: int,
    clock: Callable[[], float],
) -> _Embedded:
    out = _Embedded()
    for start in range(0, len(texts), batch_size):
        batch = list(texts[start : start + batch_size])
        began = clock()
        vectors = embedder.embed(batch, input_type)
        out.call_ms.append((clock() - began) * 1000.0)
        if len(vectors) != len(batch):
            raise ValueError(f"{len(vectors)} vectors for {len(batch)} texts")
        for vector in vectors:
            if len(vector) != embedder.dimensions:
                raise ValueError(f"a {len(vector)}-dim vector, expected {embedder.dimensions}")
        out.vectors.extend(vectors)
        out.chars += sum(len(t) for t in batch)
    return out


def _error(exc: BaseException) -> str:
    """Error type and status code only (provider messages may echo input)."""
    status = getattr(exc, "status", None)
    return f"{type(exc).__name__}" + (f" (HTTP {status})" if isinstance(status, int) else "")


def _scores(
    questions: Sequence[EvalItem], ranked: Mapping[str, list[str]], k: int
) -> tuple[LocaleScore, dict[str, LocaleScore]]:
    def score(items: Sequence[EvalItem]) -> LocaleScore:
        if not items:
            return LocaleScore(questions=0)
        recall = [recall_at_k(ranked[i.id], i.expected_sources, k) for i in items]
        mrr = [reciprocal_rank(ranked[i.id], i.expected_sources, k) for i in items]
        return LocaleScore(
            questions=len(items),
            recall_at_10=round(sum(recall) / len(recall), 4),
            mrr_at_10=round(sum(mrr) / len(mrr), 4),
        )

    by_locale: dict[str, LocaleScore] = {
        loc: score([q for q in questions if q.locale == loc]) for loc in LOCALES
    }
    return score(questions), by_locale


def _rule(result: VariantResult, rules: Rules) -> VariantResult:
    if result.status != "ok" or result.overall.recall_at_10 is None:
        return result
    notes: list[str] = []
    ok = True
    if result.overall.recall_at_10 < rules.min_recall_at_10:
        ok = False
        notes.append(f"Recall@10 below {rules.min_recall_at_10:.2f}")
    if (result.overall.mrr_at_10 or 0.0) < rules.min_mrr_at_10:
        ok = False
        notes.append(f"MRR@10 below {rules.min_mrr_at_10:.2f}")
    english = result.by_locale.get("en")
    for loc in ("te", "mixed"):
        other = result.by_locale.get(loc)
        if english is None or other is None or other.recall_at_10 is None:
            continue
        if english.recall_at_10 is None:
            continue
        gap = (english.recall_at_10 - other.recall_at_10) * 100
        if gap > rules.max_locale_gap_points:
            ok = False
            notes.append(f"{loc} {gap:.1f} points below English")
    if result.leaked:
        ok = False
        notes.append(f"{result.leaked} unauthorised documents ranked")
    return result.model_copy(update={"passes_decision_rule": ok, "rule_notes": tuple(notes)})


def _evaluate(
    run: Run,
    *,
    dataset: Dataset,
    questions: Sequence[EvalItem],
    documents: Sequence[str],
    rules: Rules,
    rerankers: Sequence[RerankRun],
    rerank_candidates: int,
    rerank_timeout_s: float,
    clock: Callable[[], float],
) -> list[VariantResult]:
    base = {
        "name": run.name,
        "candidate": run.candidate,
        "provider": run.provider,
        "model": run.model,
        "dimensions": run.dimensions,
        "residency": run.residency,
        "storage_bytes_per_chunk": 2 * run.dimensions,
    }
    if run.embedder is None:
        detail = run.unavailable or "no provider"
        return [VariantResult(**base, status="unavailable", detail=detail)]
    try:
        docs = _embed_all(
            run.embedder,
            [document_text(dataset.corpus[s]) for s in documents],
            "document",
            rules.batch_size,
            clock,
        )
        asked = _embed_all(
            run.embedder, [q.question for q in questions], "query", rules.batch_size, clock
        )
    except Exception as exc:  # any provider failure: report it, keep comparing the others
        return [VariantResult(**base, status="failed", detail=_error(exc))]
    by_source = dict(zip(documents, (_unit(v) for v in docs.vectors), strict=True))
    vector_ranked: dict[str, list[str]] = {}
    leaked = 0
    for question, raw in zip(questions, asked.vectors, strict=True):
        order = rank_authorised(question, raw, by_source, dataset.corpus)
        vector_ranked[question.id] = order
        leaked += sum(
            1 for s in order[: rules.k] if not retrievable(question.asker, dataset.corpus[s])
        )
    calls = docs.call_ms + asked.call_ms
    common = {
        **base,
        "status": "ok",
        "p95_embed_call_ms": round(p, 1) if (p := percentile(calls, 95)) is not None else None,
        "texts_embedded": len(documents) + len(questions),
        "chars_embedded": docs.chars + asked.chars,
        "leaked": leaked,
    }
    overall, by_locale = _scores(questions, vector_ranked, rules.k)
    results = [_rule(VariantResult(**common, overall=overall, by_locale=by_locale), rules)]
    for rr in rerankers:
        name = f"{run.name}+rerank:{rr.name}"
        if rr.ranker is None:
            results.append(
                VariantResult(
                    **{**base, "name": name},
                    reranker=rr.name,
                    status="unavailable",
                    detail=rr.unavailable or "no reranker",
                )
            )
            continue
        reranked: dict[str, list[str]] = {}
        failures = 0
        for question in questions:
            head = vector_ranked[question.id][:rerank_candidates]
            tail = vector_ranked[question.id][rerank_candidates:]
            texts = [document_text(dataset.corpus[s]) for s in head]
            try:
                scores = rr.ranker.rerank(question.question, texts, timeout_s=rerank_timeout_s)
                if len(scores) != len(head):
                    raise ValueError("score count")
            except Exception:  # like production: a failed rerank keeps the vector order
                failures += 1
                reranked[question.id] = head + tail
                continue
            positions = sorted(range(len(head)), key=lambda i: (-scores[i], i))
            reranked[question.id] = [head[i] for i in positions] + tail
        r_overall, r_locale = _scores(questions, reranked, rules.k)
        results.append(
            _rule(
                VariantResult(
                    **{**common, "name": name},
                    reranker=rr.name,
                    overall=r_overall,
                    by_locale=r_locale,
                    rerank_failures=failures,
                ),
                rules,
            )
        )
    return results


def dimension_verdicts(
    results: Sequence[VariantResult], *, prefer: int, max_loss_points: float
) -> list[DimensionVerdict]:
    """ADR-0006: prefer ``prefer`` dims when its Recall@10 loss against the largest evaluated
    dimension of the same candidate and model is under ``max_loss_points``."""
    plain = [r for r in results if r.status == "ok" and r.reranker is None and r.model]
    out: list[DimensionVerdict] = []
    for small in (r for r in plain if r.dimensions == prefer):
        peers = [
            r
            for r in plain
            if r.candidate == small.candidate and r.model == small.model and r.dimensions > prefer
        ]
        if not peers:
            continue
        large = max(peers, key=lambda r: r.dimensions)
        loss = round(
            ((large.overall.recall_at_10 or 0.0) - (small.overall.recall_at_10 or 0.0)) * 100, 2
        )
        out.append(
            DimensionVerdict(
                candidate=small.candidate,
                model=str(small.model),
                larger=large.dimensions,
                smaller=prefer,
                recall_loss_points=round(loss, 2),
                prefer_smaller=loss < max_loss_points,
            )
        )
    return out


def compare(
    dataset: Dataset,
    runs: Sequence[Run],
    *,
    suite: Suite,
    rules: Rules,
    prefer_dimensions: int,
    max_recall_loss_points: float,
    rerankers: Sequence[RerankRun] = (),
    rerank_candidates: int = 50,
    rerank_timeout_s: float = 1.5,
    clock: Callable[[], float] = time.perf_counter,
) -> Comparison:
    questions = select_questions(dataset, suite, rules)
    documents = sorted(s for s, item in dataset.corpus.items() if item.kind == "document")
    results: list[VariantResult] = []
    for run in runs:
        results += _evaluate(
            run,
            dataset=dataset,
            questions=questions,
            documents=documents,
            rules=rules,
            rerankers=rerankers,
            rerank_candidates=rerank_candidates,
            rerank_timeout_s=rerank_timeout_s,
            clock=clock,
        )
    notes: list[str] = []
    passing = [r for r in results if r.passes_decision_rule]
    if passing:
        best = max(r.overall.recall_at_10 or 0.0 for r in passing)
        india = [
            r
            for r in passing
            if r.residency in ("india", "india_unverified")
            and (best - (r.overall.recall_at_10 or 0.0)) * 100 <= rules.residency_tolerance_points
        ]
        if india:
            notes.append(
                "within the residency tolerance of the best passing variant: "
                + ", ".join(r.name for r in india)
            )
    notes.append("selection is the owner's decision after this report (ADR-0006; D88)")
    return Comparison(
        dataset_sha256=dataset.sha256,
        suite=suite,
        k=rules.k,
        questions=len(questions),
        documents=len(documents),
        variants=tuple(results),
        dimension_rule=tuple(
            dimension_verdicts(
                results, prefer=prefer_dimensions, max_loss_points=max_recall_loss_points
            )
        ),
        notes=tuple(notes),
    )


def _fmt(value: float | None) -> str:
    return "-" if value is None else f"{value:.3f}"


def render_markdown(comparison: Comparison) -> str:
    lines = [
        "# ADR-0006 embeddings comparison",
        "",
        f"Suite `{comparison.suite}`, {comparison.questions} questions over "
        f"{comparison.documents} synthetic documents, dataset `{comparison.dataset_sha256[:12]}`.",
        "",
        "| Variant | Residency | Status | Recall@10 | MRR@10 | en | te | mixed | p95 ms/call "
        "| Bytes/chunk | Rule |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in comparison.variants:
        loc = {k: _fmt(v.recall_at_10) for k, v in r.by_locale.items()}
        rule = {True: "pass", False: "fail", None: "-"}[r.passes_decision_rule]
        status = r.status if not r.detail else f"{r.status}: {r.detail}"
        lines.append(
            f"| {r.name} | {r.residency} | {status} | "
            f"{_fmt(r.overall.recall_at_10)} | {_fmt(r.overall.mrr_at_10)} | "
            f"{loc.get('en', '-')} | {loc.get('te', '-')} | {loc.get('mixed', '-')} | "
            f"{'-' if r.p95_embed_call_ms is None else r.p95_embed_call_ms} | "
            f"{r.storage_bytes_per_chunk} | {rule} |"
        )
    if comparison.dimension_rule:
        lines += ["", "## 512-dimension rule", ""]
        for v in comparison.dimension_rule:
            keep = v.smaller if v.prefer_smaller else v.larger
            lines.append(
                f"- {v.candidate}/{v.model}: {v.smaller} vs {v.larger} dims loses "
                f"{v.recall_loss_points:.2f} points -> use {keep}"
            )
    if comparison.notes:
        lines += ["", "## Notes", "", *(f"- {n}" for n in comparison.notes)]
    return "\n".join(lines) + "\n"


__all__ = [
    "Comparison",
    "DimensionVerdict",
    "Embedder",
    "Ranker",
    "RerankRun",
    "Rules",
    "Run",
    "VariantResult",
    "compare",
    "dimension_verdicts",
    "load_rules",
    "rank_authorised",
    "render_markdown",
    "select_questions",
]
