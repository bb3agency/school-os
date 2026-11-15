"""The "before exams" dues configuration (``exam_dues.yaml``; FR-FEE-143..159; invariant 13).

Pure: reads and validates the versioned file next to this module; no database.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Final

import yaml
from pydantic import BaseModel, ConfigDict, Field

CONFIG_PATH: Final = Path(__file__).with_name("exam_dues.yaml")


class ExamDuesConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    version: int = Field(ge=1)
    exam_past_days: int = Field(ge=0, le=60)
    calendar_past_days: int = Field(ge=0, le=60)
    print_max_rows: int = Field(ge=100, le=10000)


@lru_cache(maxsize=1)
def load_config() -> ExamDuesConfig:
    raw = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))
    return ExamDuesConfig.model_validate(raw)


__all__ = ["CONFIG_PATH", "ExamDuesConfig", "load_config"]
