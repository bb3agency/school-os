"""Gemini embeddings on Vertex AI over HTTPS with ``httpx`` (FA-03; ADR-0006 amendment 2026-11-15).

Disabled unless ``SOS_KB_PROVIDER_MODE=live`` and ``embeddings.yaml`` selects a ``vertex``
candidate with a model: the composition root passes :func:`build_vertex_provider` to
``embeddings.select_embeddings_provider`` as the ``"vertex"`` factory, and selection refuses while
nothing is selected (lead default D88: selection is the owner's decision after the live
evaluation). The ADR-0006 comparison run (``make eval-embeddings-live``) builds it directly with a
shortlisted model.

Same Google Cloud project and service identity as the Gemini LLM roles (ADR-0033, invariant 10):
``SOS_LLM_GCP_PROJECT`` and ``SOS_LLM_GCP_CREDENTIALS_SOURCE`` / ``_JSON`` through
:class:`.gemini_auth.GoogleTokenSource` (workload identity federation or a service-account key;
never a person's login, never an API key). No new secret and no new sub-processor. Endpoint,
India location, API version, task types, per-request limit and timeouts come from
``embeddings.yaml`` ``vertex``; model ID and dimensions from the candidate (invariant 13).

One request is ``POST {regional}/v1/projects/{p}/locations/{loc}/publishers/google/models/{m}
:predict`` with ``instances: [{content, task_type}]`` (``RETRIEVAL_DOCUMENT`` / ``RETRIEVAL_QUERY``
from config) and ``parameters: {autoTruncate: false, outputDimensionality: dims}``. A provider call
with more texts than ``max_texts_per_request`` (``gemini-embedding-001``: one) is split into
several requests, in order. Vectors are L2-normalised when ``normalize`` is on (Google's advice for
a reduced dimensionality); a truncated input, a wrong count or a wrong length fails the call.

Retries are **not** done here: failures are raised as :class:`VertexEmbeddingsError` with
``retryable`` (timeouts, connection errors, HTTP 408, 429, 5xx, a token endpoint that could not be
reached) and ``retry_after_s``; ``TenantEmbedder`` applies the one retry policy (``embeddings.yaml``
``retry``). Errors carry status codes and error types only, never texts, response bodies or
tokens. Nothing here logs.

Texts are already Aadhaar-masked by the caller (invariant 4); as defence in depth each text is
masked again with :func:`app.core.redaction.mask_aadhaar` before it is sent.

Staging/prod refuse to build the provider while ``vertex.location_verified`` is false (FA-03:
availability of the embedding model in asia-south1 is unverified) or the Vertex project's Zero
Data Retention set-up is not confirmed (``SOS_LLM_ZDR_CONFIRMED``, docs/10 §11.1).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any, Final

import httpx

from app.core.config import Settings
from app.core.redaction import mask_aadhaar
from app.knowledge.config.embeddings import Candidate, VertexEmbeddingsHttp
from app.knowledge.domain import InputType
from app.knowledge.gateway.gemini_auth import GoogleTokenSource, TokenSource
from app.knowledge.gateway.transport import TransportError

PROVIDER: Final = "vertex"
_RETRYABLE_STATUS: Final = frozenset({408, 429})


class VertexEmbeddingsError(RuntimeError):
    """A failed Vertex embeddings call; ``retryable`` and ``retry_after_s`` follow
    ``embeddings.is_transient``."""

    def __init__(
        self,
        message: str,
        *,
        retryable: bool,
        status: int | None = None,
        retry_after_s: float | None = None,
    ) -> None:
        super().__init__(message)
        self.retryable = retryable
        self.status = status
        self.retry_after_s = retry_after_s


def bearer(tokens: TokenSource, label: str) -> str:
    """An access token from the service identity, classified like a provider failure."""
    try:
        return tokens.token()
    except TransportError as exc:
        raise VertexEmbeddingsError(
            f"{label}: token {exc.kind}", retryable=exc.kind == "connection"
        ) from None


class VertexEmbeddingsProvider:
    """:class:`app.knowledge.interfaces.EmbeddingsProvider` for one Vertex embedding model."""

    def __init__(
        self,
        *,
        project: str,
        model: str,
        dimensions: int,
        http: VertexEmbeddingsHttp,
        tokens: TokenSource,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._model = model
        self._dimensions = dimensions
        self._http = http
        self._url = http.url(project, model)
        self._tokens = tokens
        self._client = httpx.Client(
            timeout=httpx.Timeout(
                http.read_timeout_s, connect=http.connect_timeout_s, pool=http.connect_timeout_s
            ),
            headers={"Accept": "application/json"},
            transport=transport,
            follow_redirects=False,
            trust_env=False,
        )

    @property
    def name(self) -> str:
        return PROVIDER

    @property
    def model(self) -> str:
        return self._model

    @property
    def dimensions(self) -> int:
        return self._dimensions

    def close(self) -> None:
        self._client.close()

    def embed(self, texts: Sequence[str], input_type: InputType) -> list[list[float]]:
        if not texts:
            return []
        task_type = getattr(self._http.task_types, input_type)
        size = self._http.max_texts_per_request
        out: list[list[float]] = []
        for start in range(0, len(texts), size):
            out.extend(self._request(texts[start : start + size], task_type))
        return out

    def _request(self, texts: Sequence[str], task_type: str) -> list[list[float]]:
        payload = {
            "instances": [{"content": mask_aadhaar(t), "task_type": task_type} for t in texts],
            "parameters": {
                "autoTruncate": self._http.auto_truncate,
                "outputDimensionality": self._dimensions,
            },
        }
        headers = {"Authorization": f"Bearer {bearer(self._tokens, 'vertex')}"}
        try:
            response = self._client.post(self._url, json=payload, headers=headers)
        except httpx.TimeoutException:
            raise VertexEmbeddingsError("vertex: timeout", retryable=True) from None
        except httpx.TransportError as exc:
            raise VertexEmbeddingsError(
                f"vertex: transport error {type(exc).__name__}", retryable=True
            ) from None
        if response.status_code != httpx.codes.OK:
            status = response.status_code
            raise VertexEmbeddingsError(
                f"vertex: HTTP {status}",
                retryable=status in _RETRYABLE_STATUS or status >= 500,
                status=status,
                retry_after_s=retry_after(response.headers.get("Retry-After")),
            )
        return self._parse(response, len(texts))

    def _parse(self, response: httpx.Response, count: int) -> list[list[float]]:
        try:
            body: Any = response.json()
            predictions = body["predictions"]
            vectors: list[list[float]] = []
            truncated = False
            for row in predictions:
                embedding = row["embeddings"]
                vectors.append([float(x) for x in embedding["values"]])
                stats = embedding.get("statistics") or {}
                truncated = truncated or stats.get("truncated") is True
        except (ValueError, KeyError, TypeError, AttributeError):
            raise VertexEmbeddingsError("vertex: malformed response", retryable=False) from None
        if truncated:
            raise VertexEmbeddingsError("vertex: input truncated", retryable=False)
        if len(vectors) != count:
            raise VertexEmbeddingsError(
                f"vertex: {len(vectors)} embeddings for {count} texts", retryable=False
            )
        out: list[list[float]] = []
        for vector in vectors:
            if len(vector) != self._dimensions or not all(math.isfinite(x) for x in vector):
                raise VertexEmbeddingsError(
                    f"vertex: expected {self._dimensions}-dim finite vectors", retryable=False
                )
            out.append(_unit(vector) if self._http.normalize else vector)
        return out


def _unit(vector: list[float]) -> list[float]:
    norm = math.sqrt(sum(x * x for x in vector))
    if norm == 0.0:
        raise VertexEmbeddingsError("vertex: zero vector", retryable=False)
    return [x / norm for x in vector]


def retry_after(value: str | None) -> float | None:
    """Seconds from a numeric ``Retry-After`` (HTTP-date values are ignored)."""
    if value is None:
        return None
    try:
        seconds = float(value)
    except ValueError:
        return None
    return seconds if math.isfinite(seconds) and seconds >= 0 else None


def vertex_problem(settings: Settings, *, location_verified: bool, what: str) -> str | None:
    """Why ``settings`` may not reach a Vertex retrieval endpoint, or None (shared with the
    ranking adapter). Needs the LLM roles' project and service identity; in staging/prod also the
    ZDR confirmation and a verified India location."""
    if not settings.llm_gcp_project:
        return f"{what} on Vertex AI needs SOS_LLM_GCP_PROJECT"
    raw = settings.llm_gcp_credentials_json
    if (
        settings.llm_gcp_credentials_source is None
        or raw is None
        or not raw.get_secret_value().strip()
    ):
        return (
            f"{what} on Vertex AI needs SOS_LLM_GCP_CREDENTIALS_SOURCE and "
            "SOS_LLM_GCP_CREDENTIALS_JSON (a service identity)"
        )
    if settings.is_production_like:
        if not location_verified:
            return (
                f"{what} on Vertex AI: availability in an India location is unverified "
                "(FA-03); refused in staging/prod until it is confirmed"
            )
        if not settings.llm_zdr_confirmed:
            return f"{what} on Vertex AI needs the Vertex project set up for ZDR"
    return None


def service_identity_tokens(settings: Settings, http: httpx.Client) -> GoogleTokenSource:
    """The LLM roles' service identity (call :func:`vertex_problem` first)."""
    source = settings.llm_gcp_credentials_source
    raw = settings.llm_gcp_credentials_json
    if source is None or raw is None:
        raise ValueError("Vertex AI needs a service identity")
    return GoogleTokenSource(
        source, raw.get_secret_value(), http=http, aws_region=settings.aws_region
    )


def build_vertex_provider(
    candidate: Candidate,
    *,
    settings: Settings,
    http: VertexEmbeddingsHttp,
    transport: httpx.BaseTransport | None = None,
    tokens: TokenSource | None = None,
) -> VertexEmbeddingsProvider:
    """The ``"vertex"`` factory for ``select_embeddings_provider`` (bind settings and http).
    ``tokens`` replaces the service identity in tests only."""
    if candidate.provider != PROVIDER:
        raise ValueError(f"not a vertex candidate: {candidate.provider!r}")
    if candidate.model is None:
        raise ValueError("the vertex candidate has no model (ADR-0006 evaluation pending)")
    problem = vertex_problem(settings, location_verified=http.location_verified, what="embeddings")
    if problem is not None:
        raise ValueError(problem)
    if tokens is None:
        tokens = service_identity_tokens(
            settings, httpx.Client(trust_env=False, follow_redirects=False)
        )
    return VertexEmbeddingsProvider(
        project=str(settings.llm_gcp_project),
        model=candidate.model,
        dimensions=candidate.dimensions,
        http=http,
        tokens=tokens,
        transport=transport,
    )


__all__ = [
    "VertexEmbeddingsError",
    "VertexEmbeddingsProvider",
    "build_vertex_provider",
    "service_identity_tokens",
    "vertex_problem",
]
