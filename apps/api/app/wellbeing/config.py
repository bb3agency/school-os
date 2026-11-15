"""Referral register rules (``config.yaml``; ADR-0062). Pure; a bad file stops the API."""

from __future__ import annotations

from functools import lru_cache
from importlib import resources

import yaml
from pydantic import BaseModel, ConfigDict, Field


class ReferralRules(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    version: int = Field(ge=1)
    retention_days_after_leaving: int = Field(ge=30, le=3650)
    note_max_chars: int = Field(ge=20, le=500)
    list_limit: int = Field(ge=10, le=500)
    designate_needs_step_up: bool


def parse(raw: object) -> ReferralRules:
    return ReferralRules.model_validate(raw)


@lru_cache(maxsize=1)
def rules() -> ReferralRules:
    text = resources.files("app.wellbeing").joinpath("config.yaml").read_text("utf-8")
    return parse(yaml.safe_load(text))


__all__ = ["ReferralRules", "parse", "rules"]
