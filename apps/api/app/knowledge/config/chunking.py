"""``chunking.yaml``: extraction limits and structure-aware chunk sizes (docs/06 §4.2-4.5).

Owned by the chunking/ingestion package (K5). ``extraction`` is read by ``ingestion`` (which
files are indexed and how large they may be); everything else by ``chunking``.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Final, Literal

from pydantic import Field, model_validator

from app.knowledge.config._base import CONFIG_DIR, ConfigModel, read_yaml

PATH: Final = CONFIG_DIR / "chunking.yaml"

Sensitivity = Literal["C1", "C2", "C3"]


class TokenRange(ConfigModel):
    min: int = Field(ge=1, le=8000)
    max: int = Field(ge=1, le=8000)

    @model_validator(mode="after")
    def _ordered(self) -> TokenRange:
        if self.min > self.max:
            raise ValueError("min must not exceed max")
        return self


class TokenEstimate(ConfigModel):
    """How many tokens a word is assumed to cost (no tokenizer dependency; deterministic)."""

    latin_chars_per_token: float = Field(gt=0, le=16)
    """ASCII letters, digits and punctuation per token."""
    other_graphemes_per_token: float = Field(gt=0, le=16)
    """Grapheme clusters (e.g. Telugu aksharas) of any other script per token."""


class PdfLimits(ConfigModel):
    """PDF text layer (ADR-0027): hostile-input limits and the per-page quality check."""

    max_bytes: int = Field(ge=1024, le=512 * 1024 * 1024)
    """A larger file is not opened at all."""
    max_pages: int = Field(ge=1, le=10_000)
    time_budget_seconds: float = Field(gt=0, le=600)
    """Wall-clock budget per version, checked between pages (the Celery time limit is the
    hard stop for a single pathological page)."""
    max_objects_per_page: int = Field(ge=10, le=1_000_000)
    max_chars_per_page: int = Field(ge=100, le=1_000_000)
    min_letters_per_page: int = Field(ge=0, le=1000)
    """A page with graphics (a scan) and fewer letters than this needs OCR."""
    max_bad_char_share: float = Field(ge=0, le=1)
    """Share of unmapped characters (U+FFFD, private use, unassigned, controls) above which a
    page's text layer is mojibake (e.g. a legacy non-Unicode Telugu font) and needs OCR."""


class ExtractionConfig(ConfigModel):
    supported_mime_types: tuple[str, ...] = Field(min_length=1)
    excluded_purposes: tuple[str, ...]
    """``kb.documents.purpose`` values that are never indexed (student records, not knowledge)."""
    indexed_sensitivities: tuple[Sensitivity, ...] = Field(min_length=1)
    max_xml_bytes: int = Field(ge=1024, le=512 * 1024 * 1024)
    max_text_chars: int = Field(ge=1000, le=50_000_000)
    pdf: PdfLimits

    @model_validator(mode="after")
    def _safe(self) -> ExtractionConfig:
        for purpose in ("evidence", "import_file"):
            if purpose not in self.excluded_purposes:
                raise ValueError(f"excluded_purposes must keep {purpose!r} (student records)")
        return self


class ChunkingConfig(ConfigModel):
    version: int = Field(ge=1)
    index_rules: int = Field(ge=1)
    """Raised when passages indexed before must be indexed again (a wider Aadhaar mask, other
    cleaning): ``python -m app.release apply`` then queues every indexed document of each school
    once (FR-REL-003). ``tests/knowledge/test_index_rules.py`` fails when the code changes
    without a decision."""
    target_tokens: TokenRange
    overlap_tokens: TokenRange
    table_max_tokens: int = Field(ge=1, le=8000)
    """Tables up to this size stay whole; larger ones split by row groups with the header."""
    contextual_header: bool
    block_markers: tuple[str, ...] = Field(min_length=1)
    """Lines starting with these open a new block (Indian government circulars)."""
    token_estimate: TokenEstimate
    language_dominant_share: float = Field(gt=0.5, le=1)
    """A block is ``te``/``en`` when that script has this share of its letters, else ``mixed``."""
    extraction: ExtractionConfig

    @model_validator(mode="after")
    def _consistent(self) -> ChunkingConfig:
        if self.overlap_tokens.max >= self.target_tokens.min:
            raise ValueError("overlap_tokens.max must be below target_tokens.min")
        if self.table_max_tokens < self.target_tokens.max:
            raise ValueError("table_max_tokens must be at least target_tokens.max")
        return self


def load_chunking_config(path: Path | None = None) -> ChunkingConfig:
    return _load(path or PATH)


@lru_cache(maxsize=4)
def _load(path: Path) -> ChunkingConfig:
    return ChunkingConfig.model_validate(read_yaml(path))
