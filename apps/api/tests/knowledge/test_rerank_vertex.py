"""Vertex AI ranking adapter (FA-03; docs/06 §6, §13.6; invariants 4, 5, 8, 10, 13).

FR-KB-102 (ranking candidate in config, model null, India availability marked unverified),
FR-KB-103 (request shape, scores in passage order, errors carry no text, the latency budget is the
timeout, Aadhaar masked before sending), FR-KB-104 (same service identity as the LLM roles; live
mode refuses without an evaluated model, staging/prod refuse while the location is unverified).

Only ``httpx.MockTransport`` and a static token: no network, no real credential.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from app.core.config import Environment, KnowledgeProviderMode, LlmCredentialsSource, Settings
from app.core.redaction import verhoeff_check_digit
from app.knowledge.config.retrieval import Rerank, load_retrieval_config
from app.knowledge.gateway.gemini_auth import StaticTokenSource
from app.knowledge.gateway.rerank_vertex import (
    VertexReranker,
    VertexRerankError,
    build_vertex_reranker,
)
from app.knowledge.gateway.transport import TransportError
from app.knowledge.interfaces import Reranker
from app.knowledge.rerank import RerankerNotConfiguredError, select_reranker

PROJECT = "sos-ai-test"
TOKEN = "synthetic" * 4  # low entropy on purpose: not a token shape (gitleaks)
MODEL = "semantic-ranker-default-004"
QUESTION = "What is the payment amount for the science exhibition?"
PASSAGES = [
    "Sports day timings: the programme begins at 9:30 on the ground.",
    "Science exhibition payment: each student pays Rs. 150 at the office.",
    "Annual day payment: each student pays Rs. 200 towards costumes.",
]
WIF = json.dumps(
    {
        "type": "external_account",
        "audience": "//iam.googleapis.com/projects/1/locations/global/workloadIdentityPools/"
        "sos/providers/aws",
        "subject_token_type": "urn:ietf:params:aws:token-type:aws4_request",
        "token_url": "https://sts.googleapis.com/v1/token",
        "service_account_impersonation_url": "https://iamcredentials.googleapis.com/v1/projects/"
        "-/serviceAccounts/sos-vertex@sos-ai-test.iam.gserviceaccount.com:generateAccessToken",
        "credential_source": {
            "environment_id": "aws1",
            "regional_cred_verification_url": "https://sts.{region}.amazonaws.com"
            "?Action=GetCallerIdentity&Version=2011-06-15",
        },
    }
)


def rerank_config(model: str | None = MODEL) -> Rerank:
    base = load_retrieval_config().rerank
    return base.model_copy(
        update={"provider": "vertex", "vertex": base.vertex.model_copy(update={"model": model})}
    )


def live(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "env": Environment.LOCAL,
        "kb_provider_mode": KnowledgeProviderMode.LIVE,
        "llm_gcp_project": PROJECT,
        "llm_gcp_credentials_source": LlmCredentialsSource.WORKLOAD_IDENTITY,
        "llm_gcp_credentials_json": SecretStr(WIF),
    }
    values.update(overrides)
    return Settings(**values)


def ranked(request: httpx.Request) -> httpx.Response:
    body = json.loads(request.content)
    rows = [{"id": r["id"], "score": 0.1 * int(r["id"])} for r in body["records"]]
    return httpx.Response(200, json={"records": list(reversed(rows))})  # best first, like Google


class Recorder:
    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return ranked(request)


def reranker(handler: Any = ranked, tokens: Any = None) -> VertexReranker:
    return build_vertex_reranker(
        rerank_config(),
        settings=live(),
        transport=httpx.MockTransport(handler),
        tokens=tokens or StaticTokenSource(TOKEN),
    )


# --- config (FR-KB-102) --------------------------------------------------------------------------


def test_FR_KB_102_vertex_ranking_is_configured_off_and_unverified() -> None:
    rerank = load_retrieval_config().rerank
    assert rerank.provider == "off"
    assert rerank.vertex.model is None  # chosen by evaluation
    assert MODEL in rerank.vertex.eval_models
    assert rerank.vertex.location_verified is False  # FA-03: India availability unverified
    assert rerank.vertex.max_records >= rerank.candidates


# --- request shape (FR-KB-103) -------------------------------------------------------------------


def test_FR_KB_103_request_shape_and_scores_in_passage_order() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return ranked(request)

    r = reranker(handler)
    assert isinstance(r, Reranker)
    assert (r.name, r.model) == ("vertex", MODEL)
    scores = r.rerank(QUESTION, PASSAGES, timeout_s=1.5)
    assert scores == pytest.approx([0.0, 0.1, 0.2])
    (request,) = seen
    assert str(request.url) == (
        "https://discoveryengine.googleapis.com/v1/projects/sos-ai-test/locations/global/"
        "rankingConfigs/default_ranking_config:rank"
    )
    assert request.headers["Authorization"] == f"Bearer {TOKEN}"
    assert json.loads(request.content) == {
        "model": MODEL,
        "query": QUESTION,
        "records": [{"id": str(i), "content": p} for i, p in enumerate(PASSAGES)],
        "topN": 3,
        "ignoreRecordDetailsInResponse": True,
    }
    timeout = request.extensions["timeout"]
    assert timeout["read"] == 1.5
    assert timeout["connect"] <= 1.5


def test_no_passages_make_no_request() -> None:
    server = Recorder()
    assert reranker(server).rerank(QUESTION, [], timeout_s=1) == []
    assert server.requests == []


def test_too_many_passages_are_refused_before_sending() -> None:
    limit = load_retrieval_config().rerank.vertex.max_records
    with pytest.raises(ValueError, match="at most"):
        reranker().rerank(QUESTION, ["p"] * (limit + 1), timeout_s=1)


def test_invariant_4_aadhaar_like_numbers_are_masked_before_sending() -> None:
    eleven = "34567890123"
    aadhaar = eleven + verhoeff_check_digit(eleven)  # synthetic, Verhoeff-valid
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.content.decode())
        return ranked(request)

    reranker(handler).rerank(f"who has {aadhaar}", [f"record {aadhaar} here"], timeout_s=1)
    assert aadhaar not in seen[0]


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(500, json={"error": {"message": "echo: Science exhibition"}}),
        httpx.Response(200, text="Science exhibition payment"),
        httpx.Response(200, json={"records": [{"id": "0", "score": 0.5}]}),
        httpx.Response(200, json={"records": [{"id": "7", "score": 0.5}] * 3}),
        httpx.Response(200, json={"records": [{"id": "0", "score": "nan"}] * 3}),
    ],
)
def test_invariant_5_vertex_errors_carry_no_text(response: httpx.Response) -> None:
    with pytest.raises(VertexRerankError) as info:
        reranker(lambda _: response).rerank(QUESTION, PASSAGES, timeout_s=1)
    message = str(info.value)
    assert "Science" not in message
    assert TOKEN not in message


def test_NFR_AVL_004_vertex_timeout_is_an_error_not_a_hang() -> None:
    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("synthetic", request=request)

    with pytest.raises(VertexRerankError, match="timeout"):
        reranker(slow).rerank(QUESTION, PASSAGES, timeout_s=0.2)


def test_FR_KB_104_token_failure_is_a_rerank_error_and_sends_nothing() -> None:
    class Failing:
        def token(self) -> str:
            raise TransportError("rejected")

    server = Recorder()
    with pytest.raises(VertexRerankError):
        reranker(server, tokens=Failing()).rerank(QUESTION, PASSAGES, timeout_s=1)
    assert server.requests == []


# --- construction and selection (FR-KB-104) ------------------------------------------------------


def factory(settings: Settings) -> Any:
    return lambda config: build_vertex_reranker(
        config,
        settings=settings,
        transport=httpx.MockTransport(ranked),
        tokens=StaticTokenSource(TOKEN),
    )


def test_FR_KB_104_selected_only_by_live_mode_config_and_an_evaluated_model() -> None:
    chosen = select_reranker(
        KnowledgeProviderMode.LIVE, rerank_config(), network={"vertex": factory(live())}
    )
    assert isinstance(chosen, VertexReranker)
    fake = select_reranker(
        KnowledgeProviderMode.FAKE, rerank_config(), network={"vertex": factory(live())}
    )
    assert not isinstance(fake, VertexReranker)
    with pytest.raises(ValueError, match="evaluation"):
        select_reranker(
            KnowledgeProviderMode.LIVE, rerank_config(None), network={"vertex": factory(live())}
        )
    with pytest.raises(RerankerNotConfiguredError, match="vertex"):
        select_reranker(KnowledgeProviderMode.LIVE, rerank_config(), network={})


def test_FR_KB_104_needs_the_llm_project_and_service_identity() -> None:
    with pytest.raises(ValueError, match="SOS_LLM_GCP_PROJECT"):
        factory(live(llm_gcp_project=None))(rerank_config())


def test_FR_KB_104_staging_refuses_the_unverified_location() -> None:
    staging = Settings.model_construct(
        env=Environment.STAGING,
        llm_gcp_project=PROJECT,
        llm_gcp_credentials_source=LlmCredentialsSource.WORKLOAD_IDENTITY,
        llm_gcp_credentials_json=SecretStr(WIF),
        llm_zdr_confirmed=True,
    )
    with pytest.raises(ValueError, match="unverified"):
        factory(staging)(rerank_config())


def test_build_refuses_another_provider() -> None:
    other = rerank_config().model_copy(update={"provider": "voyage"})
    with pytest.raises(ValueError, match="not a vertex"):
        build_vertex_reranker(other, settings=live(), tokens=StaticTokenSource(TOKEN))
