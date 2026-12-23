"""``app/academics/config.yaml`` (versioned configuration; invariant 13). Pure."""

from __future__ import annotations

from functools import lru_cache
from importlib import resources
from typing import Final, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

AttendanceStatus = Literal["present", "absent", "late", "half_day", "leave"]
HALF_DAY: Final = "half_day"


def whole_days(full: int, half: int) -> int:
    """Days present for a figure that takes whole days (report card, TC, UDISE+, the board's
    list): two half days make one day, and one left over counts as a day (FR-FIT-081; lead
    decision D114, PO to confirm). One rule, so every paper shows the same number."""
    return full + (half + 1) // 2


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class AttendanceRules(_Model):
    codes: dict[str, AttendanceStatus] = Field(min_length=4)
    max_entries: int = Field(ge=100, le=10000)
    max_sheet_dates: int = Field(ge=1, le=62)
    # FT-11 (FR-ATT-026): how long the screen keeps an unsent day on the device.
    draft_keep_hours: int = Field(default=24, ge=1, le=72)


class MarksRules(_Model):
    max_subjects: int = Field(ge=1, le=40)
    max_subject_chars: int = Field(ge=10, le=60)
    max_marks_ceiling: int = Field(ge=10, le=1000)
    absent_codes: tuple[str, ...] = Field(min_length=1)
    max_entries: int = Field(ge=100, le=10000)


class SheetLimits(_Model):
    """Satisfies :class:`app.core.spreadsheet.ReadLimits`."""

    max_rows: int = Field(ge=10, le=2000)
    max_columns: int = Field(ge=5, le=100)
    max_cell_chars: int = Field(ge=20, le=1000)
    xlsx_max_uncompressed_bytes: int = Field(ge=1_000_000, le=104_857_600)
    xlsx_max_compression_ratio: int = Field(ge=10, le=1000)
    xlsx_max_members: int = Field(ge=10, le=5000)
    max_scanned_rows: int = Field(ge=10, le=60000)


class SheetRules(_Model):
    admission_headers: tuple[str, ...] = Field(min_length=1)
    roll_headers: tuple[str, ...] = Field(min_length=1)
    name_headers: tuple[str, ...] = Field(min_length=1)
    aadhaar_headers: tuple[str, ...] = Field(min_length=1)
    max_label_rows: tuple[str, ...] = Field(min_length=1)
    limits: SheetLimits
    max_file_bytes: int = Field(ge=10_000, le=10_485_760)
    max_issues: int = Field(ge=10, le=1000)


YearResult = Literal["passed", "promoted", "detained", "not_appeared"]


class NoDetention(_Model):
    verified: bool
    class_codes: tuple[str, ...]
    source: str = Field(min_length=10)


class YearEndRules(_Model):
    """FT-08 (D85; FR-YRE-*): the proposal rule and the RTE warning (unverified, D3)."""

    rule_version: int = Field(ge=1)
    pass_percent: float = Field(ge=0, le=100)
    pass_percent_verified: bool
    pass_percent_source: str = Field(min_length=10)
    no_detention: NoDetention
    attended_statuses: tuple[AttendanceStatus, ...] = Field(min_length=1)
    max_entries: int = Field(ge=10, le=2000)
    max_reason_chars: int = Field(ge=50, le=500)
    max_sheet_students: int = Field(ge=100, le=20000)


class CompletenessRules(_Model):
    """FT-14 (D86; FR-ATT-022, FR-MRK-022): in-app reminders to class teachers, off by default."""

    reminders_enabled: bool = False


class ReportCardRules(_Model):
    """FT-03, FT-04 (D89; FR-MRK-041.., FR-RC-*): remarks, attendance, PDFs and the logo."""

    max_remark_chars: int = Field(ge=100, le=600)
    attended_statuses: tuple[AttendanceStatus, ...] = Field(min_length=1)
    max_students_per_batch: int = Field(ge=10, le=200)
    document_acl_roles: tuple[str, ...] = Field(min_length=1)
    download_url_ttl_s: int = Field(ge=30, le=300)
    logo_max_bytes: int = Field(ge=10_000, le=1_048_576)
    logo_mime_types: tuple[str, ...] = Field(min_length=1)


class AcademicsConfig(_Model):
    version: int = Field(ge=1)
    attendance: AttendanceRules
    marks: MarksRules
    sheets: SheetRules
    year_end: YearEndRules
    completeness: CompletenessRules = CompletenessRules()
    report_cards: ReportCardRules


@lru_cache(maxsize=1)
def load_config() -> AcademicsConfig:
    raw = yaml.safe_load(
        resources.files("app.academics").joinpath("config.yaml").read_text("utf-8")
    )
    return AcademicsConfig.model_validate(raw)


__all__ = [
    "AcademicsConfig",
    "AttendanceRules",
    "AttendanceStatus",
    "CompletenessRules",
    "MarksRules",
    "ReportCardRules",
    "SheetLimits",
    "SheetRules",
    "YearEndRules",
    "YearResult",
    "load_config",
]
