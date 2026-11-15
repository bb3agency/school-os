"""UPI Autopay configuration (``autopay.yaml``; ADR-0064; FR-FEE-180..199; invariant 13).

Pure: reads and validates the versioned file next to this module; no database, web or feature
modules (import-linter ``fees-pure-library``). The RBI limit and the minimum notice are pinned
to the RBI e-mandate framework of 21 April 2026 (the validators refuse a looser value).
"""

from __future__ import annotations

from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Final, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator, model_validator

CONFIG_PATH: Final = Path(__file__).with_name("autopay.yaml")
# RBI/DPSS/2026-27/396 para 8 (without AFA) and para 6(a) (notice); never looser than these.
RBI_MAX_NO_AFA: Final = Decimal("15000.00")
RBI_MIN_NOTICE_HOURS: Final = 24


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class RbiSpec(_Frozen):
    no_afa_limit: Decimal = Field(gt=0, decimal_places=2)
    min_notice_hours: int = Field(ge=RBI_MIN_NOTICE_HOURS, le=96)
    source_url: HttpUrl

    @field_validator("no_afa_limit")
    @classmethod
    def _not_above_rbi(cls, value: Decimal) -> Decimal:
        if value > RBI_MAX_NO_AFA:
            raise ValueError("above the RBI limit for debits without additional authentication")
        return value


class MandateSpec(_Frozen):
    frequency: Literal["as_presented", "monthly"]
    validity_months: int = Field(ge=1, le=60)
    registration_hours: int = Field(ge=1, le=720)
    customer_label: str = Field(min_length=1, max_length=50)
    description: str = Field(min_length=1, max_length=200)
    school_name_max_length: int = Field(ge=5, le=80)
    registration_amount: Decimal = Field(ge=0, le=1, decimal_places=2)

    @field_validator("customer_label")
    @classmethod
    def _label(cls, value: str) -> str:
        if "{code}" not in value:
            raise ValueError("the customer label names the account code only")
        return value

    @field_validator("description")
    @classmethod
    def _description(cls, value: str) -> str:
        if "{school}" not in value:
            raise ValueError("the description names the school only")
        return value


class DebitsSpec(_Frozen):
    notify_days_before_due: int = Field(ge=1, le=10)
    max_attempts: int = Field(ge=1, le=5)
    retry_after_days: int = Field(ge=1, le=10)
    stale_after_hours: int = Field(ge=24, le=240)
    min_amount: Decimal = Field(ge=1, decimal_places=2)


class PlansSpec(_Frozen):
    min_instalments: int = Field(ge=2, le=24)
    monthly_gap_days_min: int = Field(ge=20, le=31)
    monthly_gap_days_max: int = Field(ge=28, le=45)


class ListsSpec(_Frozen):
    page_size: int = Field(ge=1, le=200)
    max_page_size: int = Field(ge=1, le=500)


class AutopayConfig(_Frozen):
    version: int = Field(ge=1)
    rbi: RbiSpec
    mandate: MandateSpec
    debits: DebitsSpec
    plans: PlansSpec
    lists: ListsSpec

    @model_validator(mode="after")
    def _notice_fits(self) -> AutopayConfig:
        # The debit is requested early enough for the payer's notice to come first (FR-FEE-186).
        if self.debits.notify_days_before_due * 24 < self.rbi.min_notice_hours:
            raise ValueError("debits.notify_days_before_due leaves less than the RBI notice")
        if self.plans.monthly_gap_days_min > self.plans.monthly_gap_days_max:
            raise ValueError("plans.monthly_gap_days_min is above the maximum")
        if self.debits.min_amount > self.rbi.no_afa_limit:
            raise ValueError("debits.min_amount is above the limit")
        return self

    @property
    def limit(self) -> Decimal:
        return self.rbi.no_afa_limit


@lru_cache(maxsize=1)
def load_autopay_config(path: Path = CONFIG_PATH) -> AutopayConfig:
    with path.open(encoding="utf-8") as fh:
        raw = yaml.safe_load(fh)
    return AutopayConfig.model_validate(raw)


__all__ = [
    "CONFIG_PATH",
    "RBI_MAX_NO_AFA",
    "RBI_MIN_NOTICE_HOURS",
    "AutopayConfig",
    "load_autopay_config",
]
