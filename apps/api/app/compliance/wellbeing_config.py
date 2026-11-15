"""Student wellbeing guidelines checklist rules (``wellbeing.yaml``; FR-WEL-001..FR-WEL-004).

Pure module (no database or web). ``verified: false``: the duties follow secondary summaries of
*Sukdeb Saha v. State of Andhra Pradesh* (2025 INSC 893); the school decides and SchoolOS shows
the evidence it holds. A bad file stops the API at start-up.
"""

from __future__ import annotations

import re
from functools import lru_cache
from importlib import resources
from typing import Final, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.compliance.safety_config import Reminders

KEY: Final = re.compile(r"^[a-z][a-z0-9_]{1,62}$")
OTHER: Final = "other"

Evidence = Literal[
    "policy",
    "counsellor",
    "referral",
    "helplines",
    "training",
    "topic",
    "parents",
    "grievance",
    "confirmation",
]
# Duties whose evidence also needs the school's dated confirmation.
CONFIRMED: Final = frozenset({"helplines", "grievance", "confirmation"})
ServiceKind = Literal[
    "in_house_counsellor",
    "external_counsellor",
    "mental_health_service",
    "hospital",
    "helpline",
    "other",
]
SERVICE_KINDS: Final[tuple[str, ...]] = (
    "in_house_counsellor",
    "external_counsellor",
    "mental_health_service",
    "hospital",
    "helpline",
    "other",
)
COUNSELLOR_KINDS: Final = frozenset(
    {"in_house_counsellor", "external_counsellor", "mental_health_service"}
)
REFERRAL_KINDS: Final = frozenset({"mental_health_service", "hospital"})


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Training(_Model):
    every_months: int = Field(ge=1, le=24)
    per_year: int = Field(ge=1, le=12)
    reminders: Reminders


class Duty(_Model):
    guideline: int = Field(ge=1, le=15)
    label: str = Field(min_length=3, max_length=120)
    evidence: Evidence
    topic: str | None = None
    applies: Literal["all", "residential"]
    fix_by: str = Field(min_length=3, max_length=60)
    note: str | None = Field(default=None, min_length=3, max_length=300)

    @model_validator(mode="after")
    def _topic(self) -> Duty:
        if (self.evidence == "topic") != (self.topic is not None):
            raise ValueError("a topic exactly for evidence 'topic'")
        return self


class Helpline(_Model):
    key: str
    name: str = Field(min_length=3, max_length=120)
    phone: str = Field(pattern=r"^\+?[0-9][0-9 -]{1,18}[0-9]$")
    verified: bool
    source: str = Field(min_length=10)


class WellbeingRules(_Model):
    version: int = Field(ge=1)
    verified: bool
    source: str = Field(min_length=10)
    student_threshold: int = Field(ge=1, le=10000)
    training: Training
    confirm_valid_months: int = Field(ge=1, le=36)
    referral_valid_months: int = Field(ge=1, le=36)
    due_soon_days: int = Field(ge=1, le=180)
    duties: dict[str, Duty] = Field(min_length=1)
    topics: dict[str, str] = Field(min_length=1)
    service_kinds: dict[str, str]
    helplines: tuple[Helpline, ...]

    @model_validator(mode="after")
    def _keys(self) -> WellbeingRules:
        for key in (*self.duties, *self.topics):
            if not KEY.fullmatch(key):
                raise ValueError(f"bad key {key!r}")
        if OTHER not in self.topics:
            raise ValueError("the 'other' topic is required")
        if tuple(self.service_kinds) != SERVICE_KINDS:
            raise ValueError("service_kinds must list exactly the kinds the database allows")
        for key, duty in self.duties.items():
            if duty.topic is not None and duty.topic not in self.topics:
                raise ValueError(f"{key}: unknown topic {duty.topic!r}")
        keys = [h.key for h in self.helplines]
        if len(set(keys)) != len(keys) or not all(KEY.fullmatch(k) for k in keys):
            raise ValueError("helpline keys are unique snake_case")
        return self

    def duties_for(self, *, residential: bool) -> dict[str, Duty]:
        """The duties that apply to the school (hostel duties only for a residential school)."""
        return {k: d for k, d in self.duties.items() if residential or d.applies == "all"}


def parse(raw: object) -> WellbeingRules:
    return WellbeingRules.model_validate(raw)


@lru_cache(maxsize=1)
def rules() -> WellbeingRules:
    text = resources.files("app.compliance").joinpath("wellbeing.yaml").read_text("utf-8")
    return parse(yaml.safe_load(text))


__all__ = [
    "CONFIRMED",
    "COUNSELLOR_KINDS",
    "OTHER",
    "REFERRAL_KINDS",
    "SERVICE_KINDS",
    "Duty",
    "Evidence",
    "Helpline",
    "ServiceKind",
    "Training",
    "WellbeingRules",
    "parse",
    "rules",
]
