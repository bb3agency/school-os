"""ADR-0006 embeddings comparison harness (FA-03; FR-KB-105, FR-KB-107; invariant 8).

Pure: the shipped synthetic dataset and tiny in-test embedders, no application code.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from functools import cache

import pytest

from sos_evals import datasets
from sos_evals.acl import retrievable
from sos_evals.datasets import Dataset
from sos_evals.embeddings_compare import (
    InputType,
    RerankRun,
    Run,
    VariantResult,
    compare,
    dimension_verdicts,
    document_text,
    load_rules,
    rank_authorised,
    render_markdown,
    select_questions,
)
from sos_evals.schema import EvalItem


@cache
def dataset() -> Dataset:
    return datasets.load()


class HashEmbedder:
    """Deterministic bag-of-words vectors (stands in for a provider)."""

    def __init__(self, dimensions: int = 64, model: str = "hash-test-1") -> None:
        self._dims = dimensions
        self._model = model
        self.calls: list[tuple[int, InputType]] = []

    @property
    def model(self) -> str:
        return self._model

    @property
    def dimensions(self) -> int:
        return self._dims

    def embed(self, texts: Sequence[str], input_type: InputType) -> list[list[float]]:
        self.calls.append((len(texts), input_type))
        out = []
        for text in texts:
            v = [0.0] * self._dims
            for word in text.lower().split():
                v[int(hashlib.sha256(word.encode()).hexdigest(), 16) % self._dims] += 1.0
            out.append(v)
        return out


class Broken(HashEmbedder):
    def embed(self, texts: Sequence[str], input_type: InputType) -> list[list[float]]:
        raise RuntimeError("echo: " + texts[0])  # a provider message that echoes input


def run(embedder: HashEmbedder | None = None, **kw: object) -> Run:
    e = embedder or HashEmbedder()
    values: dict[str, object] = {
        "candidate": "test",
        "provider": "test",
        "model": e.model,
        "dimensions": e.dimensions,
        "residency": "local",
        "embedder": e,
    }
    values.update(kw)
    return Run(**values)  # type: ignore[arg-type]


def compared(runs: Sequence[Run], **kw: object):  # type: ignore[no-untyped-def]
    return compare(
        dataset(),
        runs,
        suite="fast",
        rules=load_rules(),
        prefer_dimensions=32,
        max_recall_loss_points=2.0,
        **kw,  # type: ignore[arg-type]
    )


def test_FR_KB_105_questions_are_answerable_document_questions_only() -> None:
    rules = load_rules()
    questions = select_questions(dataset(), "full", rules)
    assert questions
    for q in questions:
        assert q.category in rules.categories
        assert not q.expect_refusal
        assert not q.leakage_probe
        assert not q.injection
        assert all(dataset().corpus[s].kind == "document" for s in q.expected_sources)
    assert {q.locale for q in questions} == {"en", "te", "mixed"}


def _restricted_case() -> tuple[EvalItem, str]:
    corpus = dataset().corpus
    for q in select_questions(dataset(), "full", load_rules()):
        for source, item in corpus.items():
            same_school = item.kind == "document" and item.tenant == q.asker.tenant
            if same_school and not retrievable(q.asker, item):
                return q, source
    raise AssertionError("the dataset has no restricted document for any asker")


def test_invariant_8_acl_filter_runs_before_ranking() -> None:
    question, restricted = _restricted_case()
    corpus = dataset().corpus
    documents = [s for s, i in corpus.items() if i.kind == "document"]
    # The restricted document is the exact match of the query; every other one is orthogonal.
    vectors = {s: ([1.0, 0.0] if s == restricted else [0.0, 1.0]) for s in documents}
    ranked = rank_authorised(question, [1.0, 0.0], vectors, corpus)
    assert restricted not in ranked
    assert all(retrievable(question.asker, corpus[s]) for s in ranked)


def test_FR_KB_105_scores_per_locale_latency_and_storage() -> None:
    embedder = HashEmbedder()
    result = compared([run(embedder)])
    (variant,) = result.variants
    assert variant.status == "ok"
    assert variant.leaked == 0
    assert variant.overall.questions == result.questions > 0
    assert set(variant.by_locale) == {"en", "te", "mixed"}
    assert variant.overall.recall_at_10 is not None
    assert variant.storage_bytes_per_chunk == 2 * 64
    assert variant.texts_embedded == result.documents + result.questions
    assert variant.p95_embed_call_ms is not None
    batch = load_rules().batch_size
    assert all(n <= batch for n, _ in embedder.calls)
    assert {t for _, t in embedder.calls} == {"document", "query"}


def test_FR_KB_105_document_text_is_title_and_content() -> None:
    item = next(i for i in dataset().corpus.values() if i.kind == "document")
    assert document_text(item) == f"{item.title}\n\n{item.content}"


def test_FR_KB_107_unavailable_and_failed_variants_are_reported_without_text() -> None:
    result = compared(
        [
            Run(
                candidate="self_hosted_multilingual",
                provider="self_hosted",
                model="bge-m3",
                dimensions=1024,
                residency="india",
                unavailable="no provider implementation",
            ),
            run(Broken()),
        ]
    )
    unavailable, failed = result.variants
    assert (unavailable.status, unavailable.detail) == ("unavailable", "no provider implementation")
    assert failed.status == "failed"
    assert failed.detail == "RuntimeError"  # the type only, never the echoed input
    assert render_markdown(result)


class FailingRanker:
    model = "rank-test-1"

    def rerank(self, query: str, passages: Sequence[str], *, timeout_s: float) -> list[float]:
        raise TimeoutError


class ReverseRanker:
    model = "rank-test-2"

    def rerank(self, query: str, passages: Sequence[str], *, timeout_s: float) -> list[float]:
        return [float(i) for i in range(len(passages))]  # last becomes first


def test_FR_KB_105_rerank_variants_and_fallback_to_vector_order() -> None:
    result = compared(
        [run()],
        rerankers=[
            RerankRun(name="failing", ranker=FailingRanker()),
            RerankRun(name="reverse", ranker=ReverseRanker()),
            RerankRun(name="absent", unavailable="offline"),
        ],
        rerank_candidates=5,
    )
    plain, failing, reverse, absent = result.variants
    assert failing.reranker == "failing"
    assert failing.rerank_failures == result.questions
    assert failing.overall == plain.overall  # every call failed: vector order kept
    assert reverse.rerank_failures == 0
    assert absent.status == "unavailable"


def _variant(dims: int, recall: float, model: str = "m-1") -> VariantResult:
    from sos_evals.embeddings_compare import LocaleScore

    return VariantResult(
        name=f"c/{model}@{dims}",
        candidate="c",
        provider="vertex",
        model=model,
        dimensions=dims,
        residency="india_unverified",
        status="ok",
        overall=LocaleScore(questions=10, recall_at_10=recall, mrr_at_10=0.8),
    )


@pytest.mark.parametrize(("small", "prefer"), [(0.93, True), (0.92, False)])
def test_FR_KB_107_512_dimension_rule(small: float, prefer: bool) -> None:
    (verdict,) = dimension_verdicts(
        [_variant(1024, 0.94), _variant(512, small)], prefer=512, max_loss_points=2.0
    )
    assert verdict.prefer_smaller is prefer
    assert verdict.recall_loss_points == pytest.approx((0.94 - small) * 100)


def test_FR_KB_107_dimension_rule_runs_on_two_dimensions_of_one_model() -> None:
    result = compared([run(HashEmbedder(64)), run(HashEmbedder(32))])
    (verdict,) = result.dimension_rule
    assert (verdict.larger, verdict.smaller) == (64, 32)
    assert any("owner" in note for note in result.notes)
