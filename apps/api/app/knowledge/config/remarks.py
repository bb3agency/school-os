"""``remarks.yaml``: prompt and limits for report-card remark drafts with AI (ADR-0065;
FR-RC-031..FR-RC-050; docs/06 §10.7). Invariant 13: the prompt id/version and every limit are
read from here; the model and output cap from ``models.yaml`` role ``remark_draft``.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Final

from pydantic import Field, field_validator

from app.knowledge.config._base import CONFIG_DIR, ConfigModel, read_yaml
from app.knowledge.config.circulars import PromptRef

PATH: Final = CONFIG_DIR / "remarks.yaml"


class RemarksConfig(ConfigModel):
    version: int = Field(ge=1)
    prompt: PromptRef
    placeholder: str = Field(pattern=r"^\[[A-Z]{2,12}\]$")
    students_per_call: int = Field(ge=1, le=40)
    max_input_chars: int = Field(ge=2000, le=60_000)
    forbidden_terms: tuple[str, ...] = Field(min_length=10, max_length=300)

    @field_validator("forbidden_terms")
    @classmethod
    def _lower(cls, v: tuple[str, ...]) -> tuple[str, ...]:
        if any(not t or t != t.strip().casefold() for t in v):
            raise ValueError("forbidden_terms must be lower case and trimmed")
        if len(set(v)) != len(v):
            raise ValueError("forbidden_terms must be unique")
        return v


def load_remarks_config(path: Path | None = None) -> RemarksConfig:
    return _load(path or PATH)


@lru_cache(maxsize=4)
def _load(path: Path) -> RemarksConfig:
    return RemarksConfig.model_validate(read_yaml(path))


__all__ = ["RemarksConfig", "load_remarks_config"]
