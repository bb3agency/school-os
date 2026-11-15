"""Holistic progress card rules (``config.yaml`` next to this module; ADR-0066; FR-HPC-*).

Pure module: no database, web or feature-module imports (import-linter ``hpc-pure-library``).
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Final, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

CONFIG_PATH: Final = Path(__file__).with_name("config.yaml")
AttendanceStatus = Literal["present", "late", "leave", "absent"]


class HpcRules(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    version: int = Field(ge=1)
    attended_statuses: tuple[AttendanceStatus, ...] = Field(min_length=1)
    max_students_per_batch: int = Field(ge=10, le=200)
    max_entries_per_save: int = Field(ge=50, le=2000)
    document_acl_roles: tuple[str, ...] = Field(min_length=1)
    download_url_ttl_s: int = Field(ge=30, le=300)


@lru_cache(maxsize=1)
def load_config() -> HpcRules:
    return HpcRules.model_validate(yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8")))


__all__ = ["HpcRules", "load_config"]
