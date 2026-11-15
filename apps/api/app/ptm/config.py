"""Parent-teacher meeting rules (``config.yaml``; FR-PTM-002). Pure; a bad file stops the API."""

from __future__ import annotations

from functools import lru_cache
from importlib import resources

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator


class PtmRules(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    version: int = Field(ge=1)
    default_slot_minutes: int = Field(ge=5, le=60)
    min_slot_minutes: int = Field(ge=5, le=60)
    max_slot_minutes: int = Field(ge=5, le=60)
    max_sections: int = Field(ge=1, le=200)
    max_students_per_section: int = Field(ge=1, le=500)
    list_limit: int = Field(ge=10, le=500)

    @model_validator(mode="after")
    def _bounds(self) -> PtmRules:
        if not self.min_slot_minutes <= self.default_slot_minutes <= self.max_slot_minutes:
            raise ValueError("default_slot_minutes must lie within the slot bounds")
        return self


def parse(raw: object) -> PtmRules:
    return PtmRules.model_validate(raw)


@lru_cache(maxsize=1)
def rules() -> PtmRules:
    text = resources.files("app.ptm").joinpath("config.yaml").read_text("utf-8")
    return parse(yaml.safe_load(text))


__all__ = ["PtmRules", "parse", "rules"]
