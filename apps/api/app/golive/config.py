"""``app/golive/steps.yaml`` (versioned configuration; invariant 13). Pure: no database, web or
feature modules (import-linter ``golive-pure-config``)."""

from __future__ import annotations

from functools import lru_cache
from importlib import resources
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

Switch = Literal["fees", "messaging", "ask", "staff"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class StepConfig(_Model):
    key: str = Field(pattern=r"^[a-z][a-z_]{1,39}$")
    source: str = Field(pattern=r"^[a-z][a-z_]{1,39}$")
    module: Switch | None
    see: tuple[str, ...] = Field(min_length=1)
    href: str = Field(pattern=r"^/[a-z0-9/_-]*$")
    min: int | None = Field(default=None, ge=0, le=100_000)


class GoLiveConfig(_Model):
    version: int = Field(ge=1)
    steps: tuple[StepConfig, ...] = Field(min_length=1, max_length=30)

    @model_validator(mode="after")
    def _unique(self) -> GoLiveConfig:
        keys = [s.key for s in self.steps]
        sources = [s.source for s in self.steps]
        if len(set(keys)) != len(keys):
            raise ValueError("step keys must be unique")
        if len(set(sources)) != len(sources):
            raise ValueError("each source is used by one step only")
        return self


@lru_cache(maxsize=1)
def load_config() -> GoLiveConfig:
    raw = yaml.safe_load(resources.files("app.golive").joinpath("steps.yaml").read_text("utf-8"))
    return GoLiveConfig.model_validate(raw)


__all__ = ["GoLiveConfig", "StepConfig", "Switch", "load_config"]
