"""Admissions desk settings and vocabularies (``config.yaml``; ADR-0061; FR-ENQ-002, FR-ENQ-005,
FR-ENQ-013, FR-ENQ-024, FR-ENQ-036). Pure module: no database, web or feature-module imports."""

from __future__ import annotations

from functools import lru_cache
from importlib import resources
from typing import Final, Literal, get_args

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

Source = Literal[
    "walk_in",
    "phone",
    "whatsapp",
    "referral_parent",
    "referral_staff",
    "signboard_pamphlet",
    "social_media",
    "other",
]
Stage = Literal[
    "new",
    "contacted",
    "visit_scheduled",
    "visited",
    "application",
    "interaction_scheduled",
    "offered",
    "fee_paid",
    "admitted",
    "closed_lost",
]
OpenStage = Literal[
    "new",
    "contacted",
    "visit_scheduled",
    "visited",
    "application",
    "interaction_scheduled",
    "offered",
    "fee_paid",
]
MoveStage = Literal[
    "new",
    "contacted",
    "visit_scheduled",
    "visited",
    "application",
    "interaction_scheduled",
    "offered",
    "fee_paid",
    "closed_lost",
]
LostReason = Literal[
    "chose_other_school",
    "fees",
    "distance_transport",
    "no_seat",
    "not_eligible",
    "no_response",
    "moved_away",
    "duplicate",
    "other",
]
CallOutcome = Literal[
    "reached", "no_answer", "busy", "wrong_number", "call_back_later", "not_interested"
]
AppointmentKind = Literal["visit", "interaction"]
EventKind = Literal[
    "created",
    "updated",
    "stage_changed",
    "call_logged",
    "duplicate_marked",
    "message_queued",
    "admitted",
    "contact_cleared",
]

SOURCES: Final[tuple[str, ...]] = get_args(Source)
STAGES: Final[tuple[str, ...]] = get_args(Stage)
OPEN_STAGES: Final[tuple[str, ...]] = get_args(OpenStage)
LOST_REASONS: Final[tuple[str, ...]] = get_args(LostReason)
CALL_OUTCOMES: Final[tuple[str, ...]] = get_args(CallOutcome)
CLOSED: Final[frozenset[str]] = frozenset({"admitted", "closed_lost"})
# Stages that carry an appointment, and its kind.
APPOINTMENT_STAGES: Final[dict[str, AppointmentKind]] = {
    "visit_scheduled": "visit",
    "interaction_scheduled": "interaction",
}
NAME_CLASSES: Final = frozenset(
    {"EXACT", "ORDER", "SPACING", "INITIALS", "VARIANT", "TYPO", "DIFFERENT", "MISSING"}
)


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Season(_Model):
    closes_after_year_start_days: int = Field(ge=0, le=366)
    retention_days: int = Field(ge=30, le=730)


class FollowUp(_Model):
    overdue_every_days: int = Field(ge=1, le=30)


class Duplicates(_Model):
    name_classes: tuple[str, ...] = Field(min_length=1)
    max_shown: int = Field(ge=1, le=50)

    @model_validator(mode="after")
    def _classes(self) -> Duplicates:
        unknown = set(self.name_classes) - NAME_CLASSES
        if unknown:
            raise ValueError(f"unknown name classes {sorted(unknown)}")
        if {"DIFFERENT", "MISSING"} & set(self.name_classes):
            raise ValueError("DIFFERENT and MISSING never count as the same child")
        return self


class Limits(_Model):
    page_size_default: int = Field(ge=1, le=200)
    page_size_max: int = Field(ge=1, le=200)
    seats_max: int = Field(ge=1, le=10_000)


class AdmissionsConfig(_Model):
    version: int = Field(ge=1)
    season: Season
    follow_up: FollowUp
    duplicates: Duplicates
    limits: Limits


@lru_cache(maxsize=1)
def load_config() -> AdmissionsConfig:
    raw = yaml.safe_load(
        resources.files("app.admissions").joinpath("config.yaml").read_text("utf-8")
    )
    return AdmissionsConfig.model_validate(raw)


__all__ = [
    "APPOINTMENT_STAGES",
    "CALL_OUTCOMES",
    "CLOSED",
    "LOST_REASONS",
    "OPEN_STAGES",
    "SOURCES",
    "STAGES",
    "AdmissionsConfig",
    "AppointmentKind",
    "CallOutcome",
    "EventKind",
    "LostReason",
    "MoveStage",
    "OpenStage",
    "Source",
    "Stage",
    "load_config",
]
