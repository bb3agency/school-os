"""``app/tally/config.yaml`` (versioned configuration; invariant 13; ADR-0032). Pure."""

from __future__ import annotations

from functools import lru_cache
from importlib import resources
from typing import Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

VERSION_PATTERN = r"^[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,6}$"


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class EnrolmentRules(_Model):
    code_ttl_minutes: int = Field(ge=5, le=120)
    max_attempts_per_address_per_hour: int = Field(ge=1, le=1000)
    max_failures_per_address_per_hour: int = Field(ge=1, le=100)
    max_failures_per_school_per_hour: int = Field(ge=1, le=1000)
    max_active_devices: int = Field(ge=1, le=5)

    @model_validator(mode="after")
    def _school_cap_above_address_cap(self) -> Self:
        """One address alone must never reach the school-wide cap (AA-15)."""
        if self.max_failures_per_school_per_hour <= self.max_failures_per_address_per_hour:
            raise ValueError("max_failures_per_school_per_hour must exceed the per-address cap")
        return self


class SigningRules(_Model):
    skew_seconds: int = Field(ge=30, le=900)
    nonce_ttl_seconds: int = Field(ge=60, le=3600)
    key_rotation_overlap_days: int = Field(ge=1, le=30)
    rotate_after_days: int = Field(ge=7, le=365)


class RateLimits(_Model):
    config: int = Field(ge=1, le=3600)
    catalog: int = Field(ge=1, le=3600)
    sync: int = Field(ge=1, le=3600)
    key_rotation: int = Field(ge=1, le=86400)
    release: int = Field(ge=1, le=86400)


class SyncRules(_Model):
    interval_minutes: int = Field(ge=5, le=1440)
    max_parties: int = Field(ge=1, le=20000)
    max_groups: int = Field(ge=1, le=2000)
    min_agent_version: str = Field(pattern=VERSION_PATTERN)


class UpdateRules(_Model):
    """ADR-0079: the release keys (also pinned in the agent) and the agent's check interval."""

    public_keys: dict[str, str] = Field(default_factory=dict)
    check_interval_hours: int = Field(ge=1, le=168)


class SilenceRules(_Model):
    notify_after_hours: int = Field(ge=1, le=720)


class RetentionRules(_Model):
    sync_days: int = Field(ge=30, le=3650)


class MappingRules(_Model):
    max_candidates: int = Field(ge=0, le=20)


class VoucherTypes(_Model):
    receipt: str = Field(min_length=1, max_length=50)
    payment: str = Field(min_length=1, max_length=50)
    journal: str = Field(min_length=1, max_length=50)


class VoucherDefaults(_Model):
    party_mode: Literal["student", "receivable"]
    include_demand: bool
    # Wave F9 (FR-TALLY-031): whose party a sponsor's receipt is posted to.
    sponsor_party: Literal["sponsor", "student"]
    receivable_ledger: str = Field(min_length=1, max_length=100)
    mode_ledgers: dict[str, str]


class VoucherRules(_Model):
    """FM-03 export file (FR-TALLY-011..030). ``verified: false`` until a pilot import."""

    verified: bool
    source: str = Field(min_length=1)
    tally_request: str = Field(min_length=1, max_length=50)
    report_name: str = Field(min_length=1, max_length=50)
    voucher_types: VoucherTypes
    max_period_days: int = Field(ge=1, le=400)
    max_vouchers: int = Field(ge=1, le=100000)
    history_limit: int = Field(ge=1, le=500)
    ledger_name_max_length: int = Field(ge=10, le=255)
    defaults: VoucherDefaults


class TallyRules(_Model):
    version: int = Field(ge=1)
    flag: str = Field(pattern=r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$")
    enrolment: EnrolmentRules
    signing: SigningRules
    rate_limits_seconds: RateLimits
    sync: SyncRules
    updates: UpdateRules
    silence: SilenceRules
    retention: RetentionRules
    mapping: MappingRules
    vouchers: VoucherRules


@lru_cache(maxsize=1)
def rules() -> TallyRules:
    raw = yaml.safe_load(resources.files("app.tally").joinpath("config.yaml").read_text("utf-8"))
    return TallyRules.model_validate(raw)


def version_tuple(version: str) -> tuple[int, int, int]:
    """``"1.2.3"`` -> ``(1, 2, 3)`` (versions are checked against :data:`VERSION_PATTERN`)."""
    major, minor, patch = (int(p) for p in version.split("."))
    return major, minor, patch


__all__ = ["VERSION_PATTERN", "TallyRules", "rules", "version_tuple"]
