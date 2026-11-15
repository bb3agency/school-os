"""Vertex AI embeddings provider over httpx (FA-03; ADR-0006 amendment 2026-11-15; invariants 4,
5, 10, 13).

FR-KB-098 (vertex candidate in config, never selected), FR-KB-099 (request shaping: task types,
dimensionality, one text per request, normalisation), FR-KB-100 (errors and the TenantEmbedder
retry policy, nothing logged, Aadhaar masked before sending), FR-KB-101 (same service identity
as the LLM roles; staging/prod refuse while the India location is unverified).

Only ``httpx.MockTransport`` and a static token: no live network, no real credential.
"""

from __future__ import annotations

import json
import math
import uuid
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, cast

import httpx
import pytest
from pydantic import SecretStr

from app.core.config import Environment, KnowledgeProviderMode, LlmCredentialsSource, Settings
from app.core.redaction import verhoeff_check_digit
from app.knowledge.config.embeddings import (
    EmbeddingsConfig,
    VertexEmbeddingsHttp,
    load_embeddings_config,
)
from app.knowledge.embeddings import (
    CachingTenantEmbedder,
    EmbeddingsNotConfiguredError,
    InMemoryEmbeddingCache,
    is_transient,
    select_embeddings_provider,
)
from app.knowledge.gateway.embeddings_vertex import (
    VertexEmbeddingsError,
    VertexEmbeddingsProvider,
    build_vertex_provider,
    vertex_problem,
)
from app.knowledge.gateway.gemini_auth import StaticTokenSource
from app.knowledge.gateway.transport import TransportError
from app.knowledge.interfaces import EmbeddingsProvider

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

SESSION = cast("Session", object())
TENANT = uuid.UUID("00000000-0000-7000-8000-0000000000ab")
PROJECT = "sos-ai-test"
TOKEN = "synthetic" * 4  # low entropy on purpose: not a token shape (gitleaks)
MODEL = "gemini-embedding-001"
Handler = Callable[[httpx.Request], httpx.Response]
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


def raw_vector(i: int, dims: int = 1024, scale: float = 3.0) -> list[float]:
    v = [0.0] * dims
    v[i % dims] = scale  # not unit length: the provider normalises
    return v


def unit(i: int, dims: int = 1024) -> list[float]:
    v = [0.0] * dims
    v[i % dims] = 1.0
    return v


class Server:
    """Records requests; answers with queued responses, then one vector per instance whose
    position encodes the request number (so ordering across split requests is visible)."""

    def __init__(self, *responses: httpx.Response | type[httpx.TransportError]) -> None:
        self.requests: list[httpx.Request] = []
        self.queue = list(responses)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.queue:
            item = self.queue.pop(0)
            if isinstance(item, type):
                raise item("synthetic failure", request=request)
            return item
        body = json.loads(request.content)
        dims = body["parameters"]["outputDimensionality"]
        n = len(self.requests) - 1
        predictions = [
            {
                "embeddings": {
                    "values": raw_vector(n * 10 + i, dims),
                    "statistics": {"token_count": 3, "truncated": False},
                }
            }
            for i in range(len(body["instances"]))
        ]
        return httpx.Response(200, json={"predictions": predictions})

    def bodies(self) -> list[dict[str, Any]]:
        return [json.loads(r.content) for r in self.requests]


def http(**overrides: Any) -> VertexEmbeddingsHttp:
    return load_embeddings_config().vertex.model_copy(update=overrides)


def provider(
    handler: Handler, *, dims: int = 1024, tokens: Any = None, **http_overrides: Any
) -> VertexEmbeddingsProvider:
    return VertexEmbeddingsProvider(
        project=PROJECT,
        model=MODEL,
        dimensions=dims,
        http=http(**http_overrides),
        tokens=tokens or StaticTokenSource(TOKEN),
        transport=httpx.MockTransport(handler),
    )


def selected_config() -> EmbeddingsConfig:
    data = load_embeddings_config().model_dump()
    data["candidates"]["vertex_gemini"]["model"] = MODEL
    data["selected"] = "vertex_gemini"
    return EmbeddingsConfig.model_validate(data)


# --- config (FR-KB-098) --------------------------------------------------------------------------


def test_FR_KB_098_vertex_candidate_is_configured_but_not_selected() -> None:
    config = load_embeddings_config()
    candidate = config.candidates["vertex_gemini"]
    assert config.selected is None  # owner decision after the live evaluation (D88)
    assert candidate.provider == "vertex"
    assert candidate.model is None
    assert candidate.dimensions == config.storage.dimensions
    assert MODEL in candidate.eval_models
    assert config.selection_rule.prefer_dimensions == 512  # the comparison also runs 512
    assert config.vertex.location == "asia-south1"
    assert config.vertex.location_verified is False  # FA-03: unverified


def test_FR_KB_098_vertex_location_must_be_in_india() -> None:
    data = load_embeddings_config().model_dump()
    data["vertex"]["location"] = "us-central1"
    with pytest.raises(ValueError, match="location"):
        EmbeddingsConfig.model_validate(data)


# --- request shaping (FR-KB-099) -----------------------------------------------------------------


def test_FR_KB_099_request_shape_task_types_and_dimensionality() -> None:
    server = Server()
    vectors = provider(server).embed(["first text"], "document")
    assert vectors == [unit(0)]
    (request,) = server.requests
    assert request.method == "POST"
    assert str(request.url) == (
        "https://asia-south1-aiplatform.googleapis.com/v1/projects/sos-ai-test/locations/"
        "asia-south1/publishers/google/models/gemini-embedding-001:predict"
    )
    assert request.headers["Authorization"] == f"Bearer {TOKEN}"
    assert json.loads(request.content) == {
        "instances": [{"content": "first text", "task_type": "RETRIEVAL_DOCUMENT"}],
        "parameters": {"autoTruncate": False, "outputDimensionality": 1024},
    }
    provider(server).embed(["a question"], "query")
    assert server.bodies()[-1]["instances"][0]["task_type"] == "RETRIEVAL_QUERY"


def test_FR_KB_099_one_text_per_request_in_order() -> None:
    server = Server()
    vectors = provider(server).embed(["one", "two", "three"], "document")
    assert len(server.requests) == 3
    assert [b["instances"][0]["content"] for b in server.bodies()] == ["one", "two", "three"]
    assert vectors == [unit(0), unit(10), unit(20)]


def test_FR_KB_099_batches_follow_max_texts_per_request() -> None:
    server = Server()
    vectors = provider(server, max_texts_per_request=2).embed(["a", "b", "c"], "document")
    assert [len(b["instances"]) for b in server.bodies()] == [2, 1]
    assert vectors == [unit(0), unit(1), unit(10)]


def test_FR_KB_099_512_dimensions_and_unit_length() -> None:
    server = Server()
    (vector,) = provider(server, dims=512).embed(["t"], "document")
    assert server.bodies()[0]["parameters"]["outputDimensionality"] == 512
    assert len(vector) == 512
    assert math.isclose(math.sqrt(sum(x * x for x in vector)), 1.0)


def test_FR_KB_099_normalisation_can_be_switched_off() -> None:
    (vector,) = provider(Server(), normalize=False).embed(["t"], "document")
    assert vector == raw_vector(0)


def test_empty_input_makes_no_request() -> None:
    server = Server()
    assert provider(server).embed([], "document") == []
    assert server.requests == []


def test_satisfies_the_provider_protocol() -> None:
    p = provider(Server())
    assert isinstance(p, EmbeddingsProvider)
    assert (p.name, p.model, p.dimensions) == ("vertex", MODEL, 1024)


def test_timeouts_come_from_config() -> None:
    cfg = load_embeddings_config().vertex
    timeout = provider(Server())._client.timeout
    assert (timeout.connect, timeout.read) == (cfg.connect_timeout_s, cfg.read_timeout_s)


def test_invariant_4_aadhaar_like_numbers_are_masked_before_sending() -> None:
    eleven = "23456789012"
    aadhaar = eleven + verhoeff_check_digit(eleven)  # synthetic, Verhoeff-valid
    grouped = f"{aadhaar[:4]} {aadhaar[4:8]} {aadhaar[8:]}"
    server = Server()
    provider(server).embed([f"Synthetic note {grouped} end"], "document")
    sent = server.requests[0].content.decode()
    assert aadhaar not in sent
    assert grouped not in sent
    assert "Synthetic note" in sent


# --- errors (FR-KB-100) --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, text="not json"),
        httpx.Response(200, json={"predictions": [{"embeddings": {}}]}),
        httpx.Response(200, json={"predictions": [{"embeddings": {"values": [1.0] * 512}}]}),
        httpx.Response(200, json={"predictions": []}),
        httpx.Response(200, json={"predictions": [{"embeddings": {"values": ["x"] * 1024}}]}),
        httpx.Response(200, json={"predictions": [{"embeddings": {"values": [0.0] * 1024}}]}),
        httpx.Response(
            200,
            json={
                "predictions": [
                    {"embeddings": {"values": [1.0] * 1024, "statistics": {"truncated": True}}}
                ]
            },
        ),
    ],
)
def test_FR_KB_100_malformed_truncated_or_wrong_responses_are_permanent(
    response: httpx.Response,
) -> None:
    with pytest.raises(VertexEmbeddingsError) as info:
        provider(Server(response)).embed(["t"], "document")
    assert info.value.retryable is False


@pytest.mark.parametrize(
    ("status", "retryable"),
    [(408, True), (429, True), (500, True), (503, True), (400, False), (403, False), (404, False)],
)
def test_FR_KB_100_http_errors_are_classified(status: int, retryable: bool) -> None:
    server = Server(httpx.Response(status, json={"error": {"message": "echo: first text"}}))
    with pytest.raises(VertexEmbeddingsError) as info:
        provider(server).embed(["first text"], "document")
    assert info.value.retryable is retryable
    assert info.value.status == status
    assert is_transient(info.value) is retryable
    message = str(info.value)
    assert "first text" not in message
    assert TOKEN not in message


def test_FR_KB_100_retry_after_header_is_parsed() -> None:
    with pytest.raises(VertexEmbeddingsError) as info:
        provider(Server(httpx.Response(429, headers={"Retry-After": "2"}))).embed(["t"], "query")
    assert info.value.retry_after_s == 2.0


@pytest.mark.parametrize("exc", [httpx.ReadTimeout, httpx.ConnectError])
def test_FR_KB_100_timeouts_and_transport_errors_are_transient(
    exc: type[httpx.TransportError],
) -> None:
    with pytest.raises(VertexEmbeddingsError) as info:
        provider(Server(exc)).embed(["t"], "document")
    assert info.value.retryable is True
    assert info.value.__cause__ is None


class FailingTokens:
    def __init__(self, kind: Any) -> None:
        self.kind = kind

    def token(self) -> str:
        raise TransportError(self.kind)


@pytest.mark.parametrize(("kind", "retryable"), [("connection", True), ("rejected", False)])
def test_FR_KB_101_token_failures_are_classified(kind: str, retryable: bool) -> None:
    server = Server()
    with pytest.raises(VertexEmbeddingsError) as info:
        provider(server, tokens=FailingTokens(kind)).embed(["t"], "document")
    assert info.value.retryable is retryable
    assert server.requests == []  # nothing is sent without a token


def test_FR_KB_100_tenant_embedder_retries_transient_vertex_failures() -> None:
    server = Server(
        httpx.Response(503),
        httpx.ReadTimeout,
        httpx.Response(429, headers={"Retry-After": "1"}),
    )
    sleeps: list[float] = []
    embedder = CachingTenantEmbedder(
        provider(server),
        selected_config(),
        InMemoryEmbeddingCache(),
        sleep=sleeps.append,
        jitter=lambda: 1.0,
    )
    vectors = embedder.embed(SESSION, TENANT, ["Synthetic circular"], "document")
    assert len(vectors) == 1
    assert len(server.requests) == 4
    assert sleeps == [0.5, 1.0, 2.0]


def test_FR_KB_100_tenant_embedder_does_not_retry_permanent_vertex_failures() -> None:
    server = Server(httpx.Response(403))
    sleeps: list[float] = []
    embedder = CachingTenantEmbedder(
        provider(server), selected_config(), InMemoryEmbeddingCache(), sleep=sleeps.append
    )
    with pytest.raises(VertexEmbeddingsError):
        embedder.embed(SESSION, TENANT, ["t"], "document")
    assert len(server.requests) == 1
    assert sleeps == []


def test_SEC_008_no_text_or_token_in_logs(capsys: pytest.CaptureFixture[str]) -> None:
    text = "Synthetic student Lakshmi Devi, ph 9123456780"
    server = Server(httpx.Response(500, json={"error": {"message": text}}))
    embedder = CachingTenantEmbedder(
        provider(server), selected_config(), InMemoryEmbeddingCache(), sleep=lambda _: None
    )
    capsys.readouterr()
    embedder.embed(SESSION, TENANT, [text], "document")
    out = capsys.readouterr()
    logged = out.out + out.err
    assert "kb.embeddings.retry" in logged
    for fragment in ("Lakshmi", "9123456780", TOKEN):
        assert fragment not in logged


# --- construction and selection (FR-KB-101) ------------------------------------------------------


def settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "env": Environment.LOCAL,
        "kb_provider_mode": KnowledgeProviderMode.LIVE,
        "llm_gcp_project": PROJECT,
        "llm_gcp_credentials_source": LlmCredentialsSource.WORKLOAD_IDENTITY,
        "llm_gcp_credentials_json": SecretStr(WIF),
    }
    values.update(overrides)
    return Settings(**values)


def vertex_factory(s: Settings, handler: Handler | None = None) -> Any:
    cfg = load_embeddings_config().vertex
    return lambda c: build_vertex_provider(
        c,
        settings=s,
        http=cfg,
        transport=httpx.MockTransport(handler or Server()),
        tokens=StaticTokenSource(TOKEN),
    )


def test_FR_KB_101_vertex_is_selected_only_by_live_mode_and_config() -> None:
    cfg = selected_config()
    live = select_embeddings_provider(
        KnowledgeProviderMode.LIVE, cfg, network={"vertex": vertex_factory(settings())}
    )
    assert isinstance(live, VertexEmbeddingsProvider)
    assert live.model == MODEL
    fake = select_embeddings_provider(
        KnowledgeProviderMode.FAKE, cfg, network={"vertex": vertex_factory(settings())}
    )
    assert not isinstance(fake, VertexEmbeddingsProvider)


def test_FR_KB_098_shipped_config_refuses_live_vertex() -> None:
    with pytest.raises(EmbeddingsNotConfiguredError):
        select_embeddings_provider(
            KnowledgeProviderMode.LIVE,
            load_embeddings_config(),
            network={"vertex": vertex_factory(settings())},
        )


def test_FR_KB_101_vertex_needs_the_llm_project_and_service_identity() -> None:
    with pytest.raises(ValueError, match="SOS_LLM_GCP_PROJECT"):
        select_embeddings_provider(
            KnowledgeProviderMode.LIVE,
            selected_config(),
            network={"vertex": vertex_factory(settings(llm_gcp_project=None))},
        )
    no_identity = settings(llm_gcp_credentials_source=None, llm_gcp_credentials_json=None)
    with pytest.raises(ValueError, match="service identity"):
        select_embeddings_provider(
            KnowledgeProviderMode.LIVE,
            selected_config(),
            network={"vertex": vertex_factory(no_identity)},
        )


def test_FR_KB_101_staging_and_prod_refuse_an_unverified_location() -> None:
    staging = Settings.model_construct(
        env=Environment.STAGING,
        llm_gcp_project=PROJECT,
        llm_gcp_credentials_source=LlmCredentialsSource.WORKLOAD_IDENTITY,
        llm_gcp_credentials_json=SecretStr(WIF),
        llm_zdr_confirmed=True,
    )
    problem = vertex_problem(staging, location_verified=False, what="embeddings")
    assert problem is not None
    assert "unverified" in problem
    assert vertex_problem(staging, location_verified=True, what="embeddings") is None
    no_zdr = staging.model_copy(update={"llm_zdr_confirmed": False})
    assert "ZDR" in str(vertex_problem(no_zdr, location_verified=True, what="embeddings"))
    # local and CI (the comparison run on synthetic data) may use the unverified location
    assert vertex_problem(settings(), location_verified=False, what="embeddings") is None


def test_build_refuses_a_candidate_without_a_model() -> None:
    config = load_embeddings_config()
    with pytest.raises(ValueError, match="no model"):
        build_vertex_provider(
            config.candidates["vertex_gemini"], settings=settings(), http=config.vertex
        )


def test_build_refuses_a_non_vertex_candidate() -> None:
    config = load_embeddings_config()
    with pytest.raises(ValueError, match="not a vertex candidate"):
        build_vertex_provider(
            config.candidates["voyage_multilingual"], settings=settings(), http=config.vertex
        )
