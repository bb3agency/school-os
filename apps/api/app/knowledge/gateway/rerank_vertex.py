"""Vertex AI ranking API over HTTPS with ``httpx`` (FA-03; docs/06 §6, §13.6; ADR-0035 Proposed).

Disabled unless ``SOS_KB_PROVIDER_MODE=live`` AND ``retrieval.yaml`` ``rerank.provider`` (or
``SOS_KB_RERANK``) is ``vertex`` AND ``rerank.vertex.model`` names the model an evaluation chose:
the composition root passes :func:`build_vertex_reranker` to ``rerank.select_reranker`` as the
``"vertex"`` factory. The ADR-0006 / FA-03 comparison run builds it directly with a shortlisted
model. Same Google Cloud project and service identity as the Gemini roles (invariant 10; no new
secret, no new sub-processor), but a new purpose: enabling it needs the sub-processor register
entry updated (docs/08 §1).

**Availability in an India location is unverified** (FA-03): the documented location of the
ranking API is ``global``. Staging/prod refuse to build this reranker while
``rerank.vertex.location_verified`` is false.

One call is one request: ``POST {endpoint}/v1/projects/{p}/locations/{loc}/rankingConfigs/{cfg}
:rank`` with ``model``, ``query``, ``records: [{id, content}]`` (ONLY passages that already passed
the caller's ACL predicate in SQL, Aadhaar-masked by ingestion and again by the retriever, and
masked once more here; invariants 4 and 8), ``topN`` = every record and
``ignoreRecordDetailsInResponse: true`` (the response carries ids and scores, never text). The
response's ``records[].id`` / ``score`` become one score per passage, in order. Timeout = the
caller's latency budget. No retries (the retriever falls back to the RRF order at once), nothing
logged here, errors carry status codes only: never the query, passages, body or token.

API shape as documented by Google (Discovery Engine ranking API, model
``semantic-ranker-default-004``) on 2026-11-09; re-check against the provider's reference before
the live evaluation (docs/06 §13.6).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any, Final

import httpx

from app.core.config import Settings
from app.core.redaction import mask_aadhaar
from app.knowledge.config.retrieval import Rerank, VertexRerank
from app.knowledge.gateway.embeddings_vertex import (
    VertexEmbeddingsError,
    bearer,
    service_identity_tokens,
    vertex_problem,
)
from app.knowledge.gateway.gemini_auth import TokenSource

PROVIDER: Final = "vertex"


class VertexRerankError(RuntimeError):
    """A failed ranking call (status code or error type only)."""

    def __init__(self, message: str, *, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class VertexReranker:
    """:class:`app.knowledge.interfaces.Reranker` for one Vertex ranking model."""

    def __init__(
        self,
        *,
        project: str,
        model: str,
        config: VertexRerank,
        tokens: TokenSource,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._model = model
        self._url = config.url(project)
        self._max = config.max_records
        self._connect = config.connect_timeout_s
        self._tokens = tokens
        self._client = httpx.Client(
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

    def close(self) -> None:
        self._client.close()

    def rerank(self, query: str, passages: Sequence[str], *, timeout_s: float) -> list[float]:
        if not passages:
            return []
        if len(passages) > self._max:
            raise ValueError(f"at most {self._max} passages per Vertex ranking request")
        payload = {
            "model": self._model,
            "query": mask_aadhaar(query),
            "records": [{"id": str(i), "content": mask_aadhaar(p)} for i, p in enumerate(passages)],
            "topN": len(passages),
            "ignoreRecordDetailsInResponse": True,
        }
        try:
            token = bearer(self._tokens, "vertex rerank")
        except VertexEmbeddingsError as exc:
            raise VertexRerankError(str(exc)) from None
        connect = min(self._connect, timeout_s)
        timeout = httpx.Timeout(timeout_s, connect=connect, pool=connect)
        try:
            response = self._client.post(
                self._url,
                json=payload,
                headers={"Authorization": f"Bearer {token}"},
                timeout=timeout,
            )
        except httpx.TimeoutException:
            raise VertexRerankError("vertex rerank: timeout") from None
        except httpx.TransportError as exc:
            raise VertexRerankError(
                f"vertex rerank: transport error {type(exc).__name__}"
            ) from None
        if response.status_code != httpx.codes.OK:
            raise VertexRerankError(
                f"vertex rerank: HTTP {response.status_code}", status=response.status_code
            )
        return self._parse(response, len(passages))

    @staticmethod
    def _parse(response: httpx.Response, count: int) -> list[float]:
        try:
            body: Any = response.json()
            scores: dict[int, float] = {}
            for row in body["records"]:
                index, score = int(row["id"]), float(row["score"])
                if not 0 <= index < count or index in scores or not math.isfinite(score):
                    raise ValueError("bad row")
                scores[index] = score
        except (ValueError, KeyError, TypeError):
            raise VertexRerankError("vertex rerank: malformed response") from None
        if len(scores) != count:
            raise VertexRerankError(f"vertex rerank: {len(scores)} scores for {count} passages")
        return [scores[i] for i in range(count)]


def build_vertex_reranker(
    config: Rerank,
    *,
    settings: Settings,
    transport: httpx.BaseTransport | None = None,
    tokens: TokenSource | None = None,
) -> VertexReranker:
    """The ``"vertex"`` factory for ``rerank.select_reranker`` (bind settings). ``tokens``
    replaces the service identity in tests only."""
    if config.provider != PROVIDER:
        raise ValueError(f"not a vertex rerank configuration: {config.provider!r}")
    if config.vertex.model is None:
        raise ValueError("rerank.vertex.model is null (the evaluation has not chosen one)")
    problem = vertex_problem(
        settings, location_verified=config.vertex.location_verified, what="reranking"
    )
    if problem is not None:
        raise ValueError(problem)
    if tokens is None:
        tokens = service_identity_tokens(
            settings, httpx.Client(trust_env=False, follow_redirects=False)
        )
    return VertexReranker(
        project=str(settings.llm_gcp_project),
        model=config.vertex.model,
        config=config.vertex,
        tokens=tokens,
        transport=transport,
    )


__all__ = ["VertexRerankError", "VertexReranker", "build_vertex_reranker"]
