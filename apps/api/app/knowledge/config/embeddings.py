"""``embeddings.yaml``: embeddings candidates, the selection and storage shape (ADR-0006).

Owned by the embeddings package (K2) after the skeleton. ``selected`` stays empty until the
ADR-0006 evaluation (Recall@10 on the Telugu/English/mixed set, storage cost, latency,
residency) picks a candidate; until then only the offline fake provider runs. The selected
candidate's dimensions must equal the ``kb.document_chunks.embedding`` column, so switching
models or dimensions is a re-embedding migration, never a config edit alone (docs/06 §4.6).
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Final, Literal

from pydantic import Field, model_validator

from app.knowledge.config._base import (
    CONFIG_DIR,
    KEY_PATTERN,
    MODEL_ID_PATTERN,
    ConfigModel,
    read_yaml,
)

PATH: Final = CONFIG_DIR / "embeddings.yaml"
Dimensions = Literal[256, 512, 1024, 2048]


class Storage(ConfigModel):
    dimensions: Dimensions
    """Must match ``kb.document_chunks.embedding`` and ``kb.embedding_cache.embedding``."""
    precision: Literal["halfvec", "vector"]


class SelectionRule(ConfigModel):
    """ADR-0006: prefer the smaller dimension if its recall loss is under this many points."""

    prefer_dimensions: Dimensions
    max_recall_loss_points: float = Field(ge=0, le=100)


ModelId = Annotated[str, Field(pattern=MODEL_ID_PATTERN)]
IndiaLocation = Literal["asia-south1", "asia-south2"]
"""The India regions of ``app.core.config.INDIA_GCP_LOCATIONS`` (config modules stay pure)."""


class Candidate(ConfigModel):
    provider: Literal["voyage", "vertex", "self_hosted"]
    """``voyage``: network provider (sub-processor outside India, disclosed; gateway only).
    ``vertex``: Gemini embeddings on Vertex AI, the LLM roles' sub-processor and service identity
    (FA-03; gateway only). ``self_hosted``: open-source multilingual model in ap-south-1
    (residency, no per-call cost; no implementation yet)."""
    model: str | None = Field(default=None, pattern=MODEL_ID_PATTERN)
    """Set by the evaluation; a candidate without a model cannot be selected."""
    dimensions: Dimensions
    eval_models: tuple[ModelId, ...] = ()
    """The ADR-0006 comparison's shortlist for this candidate (``make eval-embeddings-live``);
    never read by product code and never a selection."""


class Batching(ConfigModel):
    """How ``TenantEmbedder`` splits texts into provider requests (K2)."""

    max_texts: int = Field(ge=1, le=1000)
    """Texts per request (Voyage accepts up to 1000)."""
    max_chars: int = Field(ge=1000, le=2_000_000)
    """Characters per request: a conservative proxy for the provider's token limit per request
    (Telugu uses more tokens per character than English). A single longer text is sent alone."""


class Retry(ConfigModel):
    """Transient failures (timeouts, 429, 5xx): exponential backoff, capped, with jitter."""

    max_attempts: int = Field(ge=1, le=10)
    base_delay_s: float = Field(gt=0, le=10)
    max_delay_s: float = Field(gt=0, le=120)

    @model_validator(mode="after")
    def _order(self) -> Retry:
        if self.max_delay_s < self.base_delay_s:
            raise ValueError("retry.max_delay_s must be >= retry.base_delay_s")
        return self


class VoyageHttp(ConfigModel):
    """The Voyage embeddings endpoint (network provider in ``knowledge/gateway``)."""

    endpoint: str = Field(pattern=r"^https://[a-z0-9.\-]+(:[0-9]+)?/[A-Za-z0-9/._\-]*$")
    connect_timeout_s: float = Field(gt=0, le=30)
    read_timeout_s: float = Field(gt=0, le=300)


class VertexTaskTypes(ConfigModel):
    """Vertex ``task_type`` per ``input_type`` (asymmetric retrieval embeddings)."""

    document: str = Field(pattern=r"^[A-Z][A-Z_]{2,63}$")
    query: str = Field(pattern=r"^[A-Z][A-Z_]{2,63}$")


class VertexEmbeddingsHttp(ConfigModel):
    """The Vertex AI embeddings endpoint (``knowledge/gateway/embeddings_vertex.py``; FA-03)."""

    regional_endpoint: str = Field(pattern=r"^https://\{location\}-[a-z0-9.\-]+$")
    api_version: Literal["v1"]
    location: IndiaLocation
    """An India region only: product traffic goes to an India endpoint (docs/08 §1)."""
    location_verified: bool
    """Whether the model's availability in ``location`` has been confirmed (FA-03: not yet).
    While false, staging/prod refuse to build the provider."""
    max_texts_per_request: int = Field(ge=1, le=250)
    """Inputs per ``:predict`` request (``gemini-embedding-001``: one); a provider call with more
    texts is split into several requests."""
    auto_truncate: bool
    normalize: bool
    """L2-normalise returned vectors (Google's advice for a reduced output dimensionality)."""
    task_types: VertexTaskTypes
    connect_timeout_s: float = Field(gt=0, le=30)
    read_timeout_s: float = Field(gt=0, le=300)

    def url(self, project: str, model: str) -> str:
        base = self.regional_endpoint.format(location=self.location)
        return (
            f"{base}/{self.api_version}/projects/{project}/locations/{self.location}"
            f"/publishers/google/models/{model}:predict"
        )


class Fake(ConfigModel):
    """The deterministic offline provider (local/CI, eval stubs); never selected by evaluation."""

    model: str = Field(pattern=MODEL_ID_PATTERN)
    """Stored as ``embedding_model``, so fake vectors are never mistaken for a real model's."""


class EmbeddingsConfig(ConfigModel):
    version: int = Field(ge=1)
    selected: str | None = Field(default=None, pattern=KEY_PATTERN)
    storage: Storage
    query_cache_ttl_s: int = Field(ge=0, le=3600)
    """docs/06 §12: query embeddings are cached for 10 minutes."""
    query_cache_max_entries: int = Field(ge=0, le=100_000)
    """Per process; bounds memory (about 8 KiB per 1024-dim entry)."""
    orphan_vector_grace_hours: int = Field(ge=1, le=168)
    """Daily sweep (docs/08 §7 erasure chain): a cached document vector that no chunk uses is
    deleted once it is older than this. The grace covers an ingestion between embedding and
    writing its chunks."""
    batching: Batching
    retry: Retry
    voyage: VoyageHttp
    vertex: VertexEmbeddingsHttp
    fake: Fake
    selection_rule: SelectionRule
    candidates: dict[str, Candidate]

    @model_validator(mode="after")
    def _selection(self) -> EmbeddingsConfig:
        bad = [key for key in self.candidates if not re.fullmatch(KEY_PATTERN, key)]
        if bad:
            raise ValueError(f"candidate names must be keys: {bad}")
        if self.selected is None:
            return self
        candidate = self.candidates.get(self.selected)
        if candidate is None:
            raise ValueError(f"selected {self.selected!r} is not one of the candidates")
        if candidate.model is None:
            raise ValueError(f"selected candidate {self.selected!r} has no model")
        if candidate.dimensions != self.storage.dimensions:
            raise ValueError(
                "selected candidate's dimensions differ from storage.dimensions: change both "
                "through a re-embedding migration (docs/06 §4.6)"
            )
        return self

    @property
    def selected_candidate(self) -> Candidate | None:
        return None if self.selected is None else self.candidates[self.selected]


def load_embeddings_config(path: Path | None = None) -> EmbeddingsConfig:
    return _load(path or PATH)


@lru_cache(maxsize=4)
def _load(path: Path) -> EmbeddingsConfig:
    return EmbeddingsConfig.model_validate(read_yaml(path))
