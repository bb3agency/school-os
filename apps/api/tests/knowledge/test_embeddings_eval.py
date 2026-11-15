"""ADR-0006 embeddings comparison: runner and preflight (FA-03; FR-KB-105..FR-KB-107; inv. 10, 11).

Offline only: the live path is exercised with ``httpx.MockTransport`` and a static token in place
of Vertex AI, so the wiring (gateway factory -> harness) is tested without a network call.
"""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx
import pytest

from app.knowledge import live_preflight as pf
from app.knowledge.gateway import embeddings_vertex
from app.knowledge.gateway.gemini_auth import StaticTokenSource

SA_JSON = json.dumps(
    {
        "type": "service_account",
        "client_email": "sos-eval@sos-eval-nonprod.iam.gserviceaccount.com",
        "private_key": "SYNTHETIC-NOT-A-KEY-7f3a9",
    }
)


def _load() -> ModuleType:
    name = "sos_test_kb_embeddings_eval"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(
            name, Path(__file__).with_name("embeddings_eval.py")
        )
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


E = _load()


def ready_env(**overrides: str) -> dict[str, str]:
    env = {
        "SOS_ENV": "local",
        "SOS_EVAL_LIVE_ACK": "synthetic-only",
        "SOS_LLM_GCP_PROJECT": "sos-eval-nonprod",
        "SOS_LLM_GCP_CREDENTIALS_SOURCE": "service-account-key",
        "SOS_LLM_GCP_CREDENTIALS_JSON": SA_JSON,
        "SOS_LLM_ZDR_CONFIRMED": "true",
    }
    env.update(overrides)
    return {k: v for k, v in env.items() if v != ""}


def missing(env: dict[str, str], **kwargs: Any) -> set[str]:
    return {c.name for c in pf.preflight_embeddings(env, **kwargs).missing}


# --- preflight (FR-KB-106) -----------------------------------------------------------------------


def test_FR_KB_106_vertex_comparison_ready_without_printing_secrets() -> None:
    out = io.StringIO()
    code = pf.main(
        ["--embeddings", "--candidates", "vertex_gemini", "--rerankers", "vertex"],
        env=ready_env(),
        stdout=out,
    )
    text = out.getvalue()
    assert code == pf.EXIT_READY, text
    assert "make eval-embeddings-live" in text
    assert "UNVERIFIED" in text  # asia-south1 availability, ranking location
    assert "in-region ML processing" in text
    for secret in ("SYNTHETIC-NOT-A-KEY-7f3a9", "sos-eval-nonprod"):
        assert secret not in text
    text.encode("ascii")


def test_FR_KB_106_live_comparison_needs_the_acknowledgement_and_identity() -> None:
    names = missing({"SOS_ENV": "local"}, candidates=["vertex_gemini"])
    assert {"SOS_EVAL_LIVE_ACK", "SOS_LLM_GCP_PROJECT", "SOS_LLM_GCP_CREDENTIALS_JSON"} <= names
    assert "SOS_ENV" in missing(ready_env(SOS_ENV="staging"), candidates=["vertex_gemini"])


def test_FR_KB_106_voyage_needs_its_key_and_vertex_env_is_not_asked_for() -> None:
    env = {"SOS_ENV": "local", "SOS_EVAL_LIVE_ACK": "synthetic-only"}
    assert missing(env, candidates=["voyage_multilingual"]) == {"candidate voyage_multilingual"}
    assert not missing(
        {**env, "SOS_EMBEDDINGS_API_KEY": "synthetic"}, candidates=["voyage_multilingual"]
    )


def test_FR_KB_106_bge_m3_is_reported_not_required_and_unknown_names_fail() -> None:
    result = pf.preflight_embeddings(ready_env(), candidates=["self_hosted_multilingual"])
    assert result.ready
    (info,) = [c for c in result.checks if c.name == "candidate self_hosted_multilingual"]
    assert info.status == "info"
    assert "no provider implementation" in info.detail
    assert "candidate nope" in missing(ready_env(), candidates=["nope"])
    assert "reranker cohere" in missing(ready_env(), rerankers=["cohere"])


# --- runner ---------------------------------------------------------------------------------------


def test_FR_KB_105_offline_run_reports_floor_and_unavailable_candidates(tmp_path: Path) -> None:
    code = E.run(["--suite", "fast", "--out", str(tmp_path), "--rerankers", "fake"], env={})
    assert code == E.EXIT_OK
    report = json.loads((tmp_path / "embeddings-offline-fast.json").read_text(encoding="utf-8"))
    by_name = {v["name"]: v for v in report["variants"]}
    floor = [v for v in report["variants"] if v["candidate"] == "fake"]
    assert floor
    assert all(v["status"] == "ok" and v["leaked"] == 0 for v in floor)
    assert by_name["vertex_gemini/gemini-embedding-001@1024"]["status"] == "unavailable"
    assert by_name["vertex_gemini/gemini-embedding-001@512"]["residency"] == "india_unverified"
    assert "voyage_multilingual/voyage-4@1024" in by_name
    bge = by_name["self_hosted_multilingual/bge-m3@1024"]
    assert "no provider implementation" in bge["detail"]
    assert (tmp_path / "embeddings-offline-fast.md").is_file()


def test_FR_KB_106_live_run_refuses_without_the_acknowledgement(tmp_path: Path) -> None:
    assert E.run(["--live", "--out", str(tmp_path)], env={}) == E.EXIT_REFUSED
    assert not list(tmp_path.iterdir())


def test_FR_KB_106_live_run_refuses_when_preflight_is_not_ready(tmp_path: Path) -> None:
    env = {"SOS_EVAL_LIVE_ACK": "synthetic-only", "SOS_ENV": "local"}
    code = E.run(["--live", "--candidates", "vertex_gemini", "--out", str(tmp_path)], env=env)
    assert code == E.EXIT_REFUSED
    assert not list(tmp_path.iterdir())


def test_unknown_candidate_is_refused(tmp_path: Path) -> None:
    assert E.run(["--candidates", "nope", "--out", str(tmp_path)], env={}) == E.EXIT_REFUSED


def _fake_vertex(request: httpx.Request) -> httpx.Response:
    body = json.loads(request.content)
    dims = body["parameters"]["outputDimensionality"]
    predictions = []
    for instance in body["instances"]:
        v = [0.0] * dims
        for word in instance["content"].lower().split():
            v[int(hashlib.sha256(word.encode()).hexdigest(), 16) % dims] += 1.0
        predictions.append({"embeddings": {"values": v, "statistics": {"truncated": False}}})
    return httpx.Response(200, json={"predictions": predictions})


def test_FR_KB_105_live_vertex_variants_run_through_the_gateway_adapter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The live wiring with Vertex replaced by a MockTransport: the gateway factory builds the
    provider at both dimensions and the harness scores it (no network)."""
    built: list[tuple[str | None, int]] = []
    real = embeddings_vertex.build_vertex_provider

    def build(candidate: Any, **kwargs: Any) -> Any:
        built.append((candidate.model, candidate.dimensions))
        return real(
            candidate,
            **kwargs,
            transport=httpx.MockTransport(_fake_vertex),
            tokens=StaticTokenSource("synthetic" * 4),
        )

    monkeypatch.setattr(embeddings_vertex, "build_vertex_provider", build)
    for name, value in ready_env().items():
        monkeypatch.setenv(name, value)
    code = E.run(
        ["--live", "--candidates", "vertex_gemini", "--out", str(tmp_path)], env=ready_env()
    )
    assert code == E.EXIT_OK
    assert built == [("gemini-embedding-001", 1024), ("gemini-embedding-001", 512)]
    report = json.loads((tmp_path / "embeddings-live-fast.json").read_text(encoding="utf-8"))
    vertex = [v for v in report["variants"] if v["candidate"] == "vertex_gemini"]
    assert [v["status"] for v in vertex] == ["ok", "ok"]
    assert all(v["leaked"] == 0 for v in vertex)
    assert {d["candidate"] for d in report["dimension_rule"]} >= {"vertex_gemini"}
