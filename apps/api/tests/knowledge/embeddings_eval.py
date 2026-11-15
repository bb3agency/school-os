"""ADR-0006 embeddings comparison runner (FA-03; docs/06 §13.14; FR-KB-105..FR-KB-107).

    make eval-embeddings                 # offline: the fake floor and the harness plumbing
    make eval-embeddings-live            # live: vertex and voyage candidates on synthetic data
    uv run python apps/api/tests/knowledge/embeddings_eval.py [--live] [--suite fast|full]
        [--candidates vertex_gemini,voyage_multilingual,self_hosted_multilingual]
        [--rerankers vertex,voyage] [--out DIR]

Test tooling (like ``eval_bridge.py``): it reads the process environment and builds the
application's providers; the comparison itself is :mod:`sos_evals.embeddings_compare`, which
imports no application code.

**Offline (default).** The deterministic ``FakeEmbeddingsProvider`` at the storage dimension and
at ``selection_rule.prefer_dimensions`` (the floor every real model must beat clearly) and the
``FakeReranker``. Every network candidate is listed as ``unavailable: offline run``; candidates
without a provider implementation (``self_hosted``: bge-m3) as unavailable with that reason. No
network, no credential. Exit 1 if the floor failed or ranked an unauthorised document.

**Live (``--live``).** Refuses unless ``SOS_EVAL_LIVE_ACK=synthetic-only`` and the offline
preflight (:func:`app.knowledge.live_preflight.preflight_embeddings`) is READY, and never with
staging/prod settings. Each shortlisted model (``eval_models``) of each chosen candidate runs at
the storage dimension and at the preferred smaller one, built by the same gateway factories the
product uses (``build_vertex_provider``: the LLM roles' Vertex project and service identity;
``build_voyage_provider``: ``SOS_EMBEDDINGS_API_KEY``). Rerankers (``--rerankers``) run on top of
each variant with their first shortlisted model and the production latency budget. Only the
synthetic ``evals/`` corpus is sent (invariant 11). ``embeddings.yaml`` is not changed:
``selected`` stays null until the owner decides (lead default D88).

Reports: ``evals/reports/embeddings-<offline|live>-<suite>.json`` and ``.md``.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Final

from app.core.config import KnowledgeProviderMode, Settings
from app.knowledge import live_preflight
from app.knowledge.config.embeddings import Candidate, EmbeddingsConfig, load_embeddings_config
from app.knowledge.config.retrieval import Rerank, load_retrieval_config
from app.knowledge.embeddings import FakeEmbeddingsProvider
from app.knowledge.rerank import FakeReranker
from sos_evals import datasets
from sos_evals.embeddings_compare import (
    Comparison,
    RerankRun,
    Residency,
    Run,
    compare,
    load_rules,
    render_markdown,
)

LIVE_ACK: Final = "synthetic-only"
EXIT_OK: Final = 0
EXIT_FAILED: Final = 1
EXIT_REFUSED: Final = 2
RESIDENCY: Final[dict[str, Residency]] = {
    "vertex": "india_unverified",  # asia-south1 endpoint; see the ADR-0006 amendment caveat
    "voyage": "outside_india",
    "self_hosted": "india",
}
NETWORK: Final = frozenset({"vertex", "voyage"})


def _dimensions(config: EmbeddingsConfig, candidate: Candidate) -> list[int]:
    return sorted({candidate.dimensions, config.selection_rule.prefer_dimensions}, reverse=True)


def fake_runs(config: EmbeddingsConfig) -> list[Run]:
    dims = sorted(
        {config.storage.dimensions, config.selection_rule.prefer_dimensions}, reverse=True
    )
    return [
        Run(
            candidate="fake",
            provider="fake",
            model=config.fake.model,
            dimensions=d,
            residency="local",
            embedder=FakeEmbeddingsProvider(model=config.fake.model, dimensions=d),
        )
        for d in dims
    ]


def offline_runs(config: EmbeddingsConfig, keys: Sequence[str]) -> list[Run]:
    runs = fake_runs(config)
    for key in keys:
        candidate = config.candidates[key]
        reason = (
            "offline run (make eval-embeddings-live)"
            if candidate.provider in NETWORK
            else "no provider implementation (ADR-0006: needs a serving component and its ADR)"
        )
        for model in candidate.eval_models or (None,):
            for d in _dimensions(config, candidate):
                runs.append(
                    Run(
                        candidate=key,
                        provider=candidate.provider,
                        model=model,
                        dimensions=d,
                        residency=RESIDENCY[candidate.provider],
                        unavailable=reason,
                    )
                )
    return runs


def live_runs(config: EmbeddingsConfig, keys: Sequence[str], settings: Settings) -> list[Run]:
    from app.knowledge.gateway.embeddings_vertex import build_vertex_provider
    from app.knowledge.gateway.embeddings_voyage import build_voyage_provider

    runs = fake_runs(config)
    for key in keys:
        candidate = config.candidates[key]
        for model in candidate.eval_models or (None,):
            for d in _dimensions(config, candidate):
                common: dict[str, Any] = {
                    "candidate": key,
                    "provider": candidate.provider,
                    "model": model,
                    "dimensions": d,
                    "residency": RESIDENCY[candidate.provider],
                }
                if model is None or candidate.provider not in NETWORK:
                    reason = "no provider implementation (ADR-0006: needs a serving component)"
                    runs.append(Run(**common, unavailable=reason))
                    continue
                variant = candidate.model_copy(update={"model": model, "dimensions": d})
                try:
                    if candidate.provider == "vertex":
                        embedder: Any = build_vertex_provider(
                            variant, settings=settings, http=config.vertex
                        )
                    else:
                        embedder = build_voyage_provider(
                            variant, settings=settings, http=config.voyage
                        )
                except ValueError as exc:
                    runs.append(Run(**common, unavailable=str(exc)))
                    continue
                runs.append(Run(**common, embedder=embedder))
    return runs


def live_rerankers(rerank: Rerank, names: Sequence[str], settings: Settings) -> list[RerankRun]:
    from app.knowledge.gateway.rerank_vertex import build_vertex_reranker
    from app.knowledge.gateway.rerank_voyage import build_voyage_reranker

    out: list[RerankRun] = []
    for name in names:
        if name == "vertex":
            model = rerank.vertex.eval_models[0]
            cfg = rerank.model_copy(
                update={
                    "provider": "vertex",
                    "vertex": rerank.vertex.model_copy(update={"model": model}),
                }
            )
            try:
                out.append(
                    RerankRun(
                        name=f"vertex:{model}",
                        ranker=build_vertex_reranker(cfg, settings=settings),
                        residency="india_unverified",
                    )
                )
            except ValueError as exc:
                out.append(RerankRun(name=f"vertex:{model}", unavailable=str(exc)))
        elif name == "voyage":
            model = rerank.voyage.eval_models[0]
            cfg = rerank.model_copy(
                update={
                    "provider": "voyage",
                    "voyage": rerank.voyage.model_copy(update={"model": model}),
                }
            )
            try:
                out.append(
                    RerankRun(
                        name=f"voyage:{model}",
                        ranker=build_voyage_reranker(cfg, settings=settings),
                        residency="outside_india",
                    )
                )
            except ValueError as exc:
                out.append(RerankRun(name=f"voyage:{model}", unavailable=str(exc)))
    return out


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="make eval-embeddings",
        description="ADR-0006 embeddings comparison (Recall@10 per candidate; FA-03).",
    )
    p.add_argument("--live", action="store_true", help="call the providers (synthetic data only)")
    p.add_argument("--suite", choices=("fast", "full"), default="fast")
    p.add_argument("--candidates", default=None, help="embeddings.yaml keys (default: all)")
    p.add_argument("--rerankers", default="", help="vertex,voyage (live) or fake (offline)")
    p.add_argument("--out", type=Path, default=datasets.EVALS_DIR / "reports")
    return p


def write_reports(comparison: Comparison, out: Path, label: str) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    stem = out / f"embeddings-{label}-{comparison.suite}"
    stem.with_suffix(".json").write_text(comparison.model_dump_json(indent=2), encoding="utf-8")
    stem.with_suffix(".md").write_text(render_markdown(comparison), encoding="utf-8")
    return stem


def live_settings(
    env: Mapping[str, str], keys: Sequence[str], names: Sequence[str]
) -> Settings | None:
    """Settings for the live run, or None (refused, reason on stderr): the acknowledgement, a
    READY embeddings preflight and never staging/prod settings."""
    if env.get("SOS_EVAL_LIVE_ACK") != LIVE_ACK:
        sys.stderr.write(f"set SOS_EVAL_LIVE_ACK={LIVE_ACK} to run the live comparison\n")
        return None
    result = live_preflight.preflight_embeddings(env, candidates=keys, rerankers=names)
    if not result.ready:
        live_preflight.render(result, sys.stderr, command=live_preflight.EMBEDDINGS_COMMAND)
        return None
    settings = Settings(kb_provider_mode=KnowledgeProviderMode.LIVE)
    if settings.is_production_like:
        sys.stderr.write("the live comparison never runs with staging/prod settings\n")
        return None
    return settings


def run(argv: Sequence[str] | None, env: Mapping[str, str]) -> int:
    args = _parser().parse_args(argv)
    config = load_embeddings_config()
    rerank = load_retrieval_config().rerank
    keys = live_preflight.split_names(args.candidates)
    keys = list(config.candidates) if keys is None else keys
    unknown = [k for k in keys if k not in config.candidates]
    if unknown:
        sys.stderr.write(f"unknown candidates: {', '.join(unknown)}\n")
        return EXIT_REFUSED
    names = live_preflight.split_names(args.rerankers) or []
    if args.live:
        settings = live_settings(env, keys, names)
        if settings is None:
            return EXIT_REFUSED
        runs = live_runs(config, keys, settings)
        rerankers = live_rerankers(rerank, names, settings)
        label = "live"
    else:
        runs = offline_runs(config, keys)
        rerankers = [RerankRun(name="fake", ranker=FakeReranker())] if "fake" in names else []
        label = "offline"
    comparison = compare(
        datasets.load(),
        runs,
        suite=args.suite,
        rules=load_rules(),
        prefer_dimensions=config.selection_rule.prefer_dimensions,
        max_recall_loss_points=config.selection_rule.max_recall_loss_points,
        rerankers=rerankers,
        rerank_candidates=rerank.candidates,
        rerank_timeout_s=rerank.latency_budget_ms / 1000,
    )
    stem = write_reports(comparison, args.out, label)
    sys.stdout.write(render_markdown(comparison))
    sys.stdout.write(f"\nreport: {stem}.json / .md\n")
    floor_failed = any(v.status != "ok" for v in comparison.variants if v.candidate == "fake")
    leaked = any(v.leaked for v in comparison.variants)
    return EXIT_FAILED if floor_failed or leaked else EXIT_OK


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:], os.environ))
