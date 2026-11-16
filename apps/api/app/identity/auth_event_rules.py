"""Rules of Cognito sign-in events and lockout notices (``auth_events.yaml``; ADR-0077,
FR-IAM-019..030, SEC-055).

Pure module (no database or web): loads and validates the packaged YAML once (invariant 13).
"""

from __future__ import annotations

import datetime as dt
import uuid
from functools import lru_cache
from importlib import resources
from typing import Final, Literal, get_args

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

AuthEventKind = Literal["password_reset_requested", "password_reset_completed", "sign_in_locked"]
AUTH_EVENT_KINDS: Final[tuple[AuthEventKind, ...]] = get_args(AuthEventKind)
LockoutSource = Literal["schoolos", "cognito"]
_ACTION_PREFIX: Final = "auth."


class AuthEventRules(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    version: int = Field(ge=1)
    clock_skew_s: int = Field(ge=30, le=900)
    kinds: dict[AuthEventKind, str]
    lockout_notice_window_minutes: int = Field(ge=5, le=24 * 60)

    @field_validator("kinds")
    @classmethod
    def _every_kind(cls, value: dict[AuthEventKind, str]) -> dict[AuthEventKind, str]:
        if set(value) != set(AUTH_EVENT_KINDS):
            raise ValueError("kinds must list every auth event kind exactly once")
        if any(not action.startswith(_ACTION_PREFIX) for action in value.values()):
            raise ValueError("auth event actions start with 'auth.'")
        return value


@lru_cache(maxsize=1)
def rules() -> AuthEventRules:
    raw = yaml.safe_load(
        resources.files("app.identity").joinpath("auth_events.yaml").read_text("utf-8")
    )
    return AuthEventRules.model_validate(raw)


def lockout_notice_key(user_id: uuid.UUID, now: dt.datetime | None = None) -> str:
    """Dedupe key of the lockout notices of one person in one notice window (FR-IAM-027): the
    same for a SchoolOS and a Cognito lockout, so the person and the admins hear once per
    window. IDs and a window number only."""
    moment = now or dt.datetime.now(dt.UTC)
    window = rules().lockout_notice_window_minutes * 60
    return f"auth.sign_in_locked.{user_id}.{int(moment.timestamp()) // window}"


__all__ = [
    "AUTH_EVENT_KINDS",
    "AuthEventKind",
    "AuthEventRules",
    "LockoutSource",
    "lockout_notice_key",
    "rules",
]
