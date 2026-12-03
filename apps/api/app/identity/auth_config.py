"""``auth.yaml``: the numbers of accounts and sign-in (ADR-0080). Pure module, loaded once."""

from __future__ import annotations

import datetime as dt
import uuid
from functools import lru_cache
from importlib import resources
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

# Where a lockout came from: refused sign-ins after the password (``schoolos``, ADR-0075) or wrong
# passwords and codes on the sign-in pages (``password``, ADR-0080).
LockoutSource = Literal["schoolos", "password"]


class _Part(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Hashing(_Part):
    # Never below the OWASP minimum of ADR-0080 decision 4.
    memory_kib: int = Field(ge=19456, le=262_144)
    passes: int = Field(ge=2, le=10)
    lanes: int = Field(ge=1, le=4)
    at_once: int = Field(ge=1, le=64)
    waiting: int = Field(ge=0, le=256)
    wait_s: float = Field(gt=0, le=30)


class Tokens(_Part):
    access_s: int = Field(ge=60, le=600)
    session_hours: int = Field(ge=1, le=12)
    refresh_grace_s: int = Field(ge=0, le=30)
    sessions_staff: int = Field(ge=1, le=50)
    sessions_operator: int = Field(ge=1, le=10)
    ticket_minutes: int = Field(ge=1, le=10)
    ticket_wrong_codes: int = Field(ge=3, le=20)


class Support(_Part):
    assertion_s: int = Field(ge=10, le=60)
    leeway_s: int = Field(ge=0, le=10)
    session_hours: int = Field(ge=1, le=8)


class Links(_Part):
    setup_hours: int = Field(ge=1, le=72)
    reset_minutes: int = Field(ge=5, le=30)
    verify_email_hours: int = Field(ge=1, le=48)
    email_attempts: int = Field(ge=1, le=20)


class OneTimePassword(_Part):
    valid_days: int = Field(ge=1, le=7)
    characters: int = Field(ge=12, le=32)
    group: int = Field(ge=3, le=8)


class TwoStep(_Part):
    recovery_codes: int = Field(ge=8, le=16)
    recovery_code_characters: int = Field(ge=10, le=20)


class SignIn(_Part):
    known_address_days: int = Field(ge=1, le=90)
    failure_cap: int = Field(ge=10, le=100)


class Events(_Part):
    delivery_batch: int = Field(ge=1, le=1000)
    retry_minutes_max: int = Field(ge=1, le=1440)
    stuck_after_attempts: int = Field(ge=1, le=100)
    retention_days: int = Field(ge=181, le=3650)


class Purge(_Part):
    keep_days: int = Field(ge=1, le=90)


class AuthConfig(_Part):
    version: int = Field(ge=1)
    hashing: Hashing
    tokens: Tokens
    support: Support
    links: Links
    one_time_password: OneTimePassword
    two_step: TwoStep
    sign_in: SignIn
    events: Events
    purge: Purge
    lockout_notice_window_minutes: int = Field(ge=5, le=24 * 60)


@lru_cache(maxsize=1)
def auth_config() -> AuthConfig:
    raw = resources.files("app.identity").joinpath("auth.yaml").read_text("utf-8")
    return AuthConfig.model_validate(yaml.safe_load(raw))


def lockout_notice_key(user_id: uuid.UUID, now: dt.datetime | None = None) -> str:
    """Dedupe key of the lockout notices of one person in one notice window (FR-IAM-027): however
    sign-in was paused, the person and the admins hear once per window. IDs and a number only."""
    moment = now or dt.datetime.now(dt.UTC)
    window = auth_config().lockout_notice_window_minutes * 60
    return f"auth.sign_in_locked.{user_id}.{int(moment.timestamp()) // window}"


__all__ = ["AuthConfig", "LockoutSource", "auth_config", "lockout_notice_key"]
