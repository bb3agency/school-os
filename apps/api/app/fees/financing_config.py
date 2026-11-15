"""Fee financing configuration (``financing.yaml``; FR-FEE-160..179; ADR-0063; invariant 13).

Pure: no database, no logging. The partner catalogue (every entry ``verified: false``) and the
column headings of a partner's settlement report.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Final

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

CONFIG_PATH: Final = Path(__file__).with_name("financing.yaml")
OTHER: Final = "other"
COLUMN_KEYS: Final = (
    "settlement_date",
    "reference",
    "admission_no",
    "partner_student_ref",
    "amount",
    "deduction",
)
REQUIRED_COLUMNS: Final = ("settlement_date", "reference", "amount")


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class PartnerSpec(_Frozen):
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")
    name: str = Field(min_length=1, max_length=80)
    verified: bool
    source: str = Field(min_length=10)


class SettlementFileSpec(_Frozen):
    verified: bool
    max_file_bytes: int = Field(ge=1024, le=10 * 1024 * 1024)
    max_lines: int = Field(ge=1, le=5000)
    max_scanned_rows: int = Field(ge=10, le=10000)
    xlsx_max_uncompressed_bytes: int = Field(ge=1024, le=100 * 1024 * 1024)
    xlsx_max_compression_ratio: int = Field(ge=1, le=1000)
    xlsx_max_members: int = Field(ge=1, le=1000)
    header_search_rows: int = Field(ge=1, le=100)
    max_days_back: int = Field(ge=1, le=1000)
    max_days_ahead: int = Field(ge=0, le=7)
    date_formats: tuple[str, ...] = Field(min_length=1)
    columns: dict[str, tuple[str, ...]]

    @model_validator(mode="after")
    def _columns(self) -> SettlementFileSpec:
        if set(self.columns) != set(COLUMN_KEYS):
            raise ValueError(f"settlement_file.columns must name exactly {COLUMN_KEYS}")
        if any(not v for v in self.columns.values()):
            raise ValueError("every settlement column lists at least one heading")
        return self


class FinancingLimits(_Frozen):
    partners_max: int = Field(ge=1, le=100)
    financed_allocations_max: int = Field(ge=1, le=60)
    review_page_max: int = Field(ge=10, le=1000)
    report_months_max: int = Field(ge=1, le=60)


class FinancingConfig(_Frozen):
    version: int = Field(ge=1)
    partners: tuple[PartnerSpec, ...] = Field(min_length=1)
    settlement_file: SettlementFileSpec
    limits: FinancingLimits

    @model_validator(mode="after")
    def _catalogue(self) -> FinancingConfig:
        keys = [p.key for p in self.partners]
        if len(set(keys)) != len(keys):
            raise ValueError("partner keys are unique")
        if OTHER not in keys:
            raise ValueError("the catalogue has an 'other' entry")
        return self

    def partner(self, key: str) -> PartnerSpec | None:
        return next((p for p in self.partners if p.key == key), None)


@lru_cache(maxsize=1)
def load_financing_config() -> FinancingConfig:
    raw = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))
    return FinancingConfig.model_validate(raw)


__all__ = [
    "COLUMN_KEYS",
    "OTHER",
    "REQUIRED_COLUMNS",
    "FinancingConfig",
    "PartnerSpec",
    "load_financing_config",
]
