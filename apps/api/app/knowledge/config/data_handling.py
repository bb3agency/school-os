"""``data_handling.yaml``: display names and per-feature lists for "How SchoolOS AI handles
your data" (FR-KB-118..FR-KB-121; docs/06 §15.2). Pure: reads this package's file only."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Final

from pydantic import Field

from app.knowledge.config._base import CONFIG_DIR, KEY_PATTERN, ConfigModel, read_yaml

PATH: Final = CONFIG_DIR / "data_handling.yaml"


class ZdrText(ConfigModel):
    confirmed: str = Field(min_length=10, max_length=400)
    not_confirmed: str = Field(min_length=10, max_length=400)


class FeatureText(ConfigModel):
    key: str = Field(pattern=KEY_PATTERN)
    title: str = Field(min_length=3, max_length=80)
    sends: tuple[str, ...] = Field(min_length=1, max_length=10)
    never: tuple[str, ...] = Field(min_length=1, max_length=10)


class RetentionText(ConfigModel):
    questions: str = Field(min_length=10, max_length=400)
    """``{days}``: ``models.yaml`` ``query_log.retention_days``."""
    drafts: str = Field(min_length=10, max_length=400)
    ledger: str = Field(min_length=10, max_length=400)


class DataHandlingConfig(ConfigModel):
    version: int = Field(ge=1)
    providers: dict[str, str] = Field(min_length=1)
    regions: dict[str, str] = Field(min_length=1)
    zdr: ZdrText
    features: tuple[FeatureText, ...] = Field(min_length=1, max_length=20)
    always: tuple[str, ...] = Field(min_length=1, max_length=10)
    retention: RetentionText
    offline_note: str = Field(min_length=10, max_length=400)


def load_data_handling_config(path: Path | None = None) -> DataHandlingConfig:
    return _load(path or PATH)


@lru_cache(maxsize=4)
def _load(path: Path) -> DataHandlingConfig:
    return DataHandlingConfig.model_validate(read_yaml(path))


__all__ = ["DataHandlingConfig", "FeatureText", "load_data_handling_config"]
