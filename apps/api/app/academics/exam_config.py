"""Exam schedule, seating and hall-ticket rules (``exam_schedule.yaml``; ADR-0074; FR-EXM-001).
Pure; a bad file stops the API."""

from __future__ import annotations

import datetime as dt
from functools import lru_cache
from importlib import resources
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

SessionKey = Literal["FN", "AN"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SessionRule(_Model):
    label: str = Field(min_length=1, max_length=40)
    starts_at: dt.time
    ends_at: dt.time

    @model_validator(mode="after")
    def _window(self) -> SessionRule:
        if self.ends_at <= self.starts_at:
            raise ValueError("a session must end after it starts")
        return self


class ExamLimits(_Model):
    max_entries: int = Field(ge=1, le=2000)
    max_rooms: int = Field(ge=1, le=1000)
    max_plan_rooms: int = Field(ge=1, le=60)
    max_plan_students: int = Field(ge=1, le=10000)
    max_invigilators_per_room: int = Field(ge=1, le=10)
    max_hall_tickets: int = Field(ge=1, le=500)


class ExamRules(_Model):
    version: int = Field(ge=1)
    sessions: dict[SessionKey, SessionRule]
    limits: ExamLimits
    min_unlock_reason_chars: int = Field(ge=1, le=100)
    hall_ticket_note: str = Field(min_length=1, max_length=300)

    @model_validator(mode="after")
    def _both_sessions(self) -> ExamRules:
        if set(self.sessions) != {"FN", "AN"}:
            raise ValueError("sessions must list FN and AN")
        return self


def parse(raw: object) -> ExamRules:
    return ExamRules.model_validate(raw)


@lru_cache(maxsize=1)
def rules() -> ExamRules:
    text = resources.files("app.academics").joinpath("exam_schedule.yaml").read_text("utf-8")
    return parse(yaml.safe_load(text))


__all__ = ["ExamLimits", "ExamRules", "SessionKey", "SessionRule", "parse", "rules"]
