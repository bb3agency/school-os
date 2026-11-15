"""Staff register rules (``config.yaml``; ADR-0067). Pure; a bad file stops the API."""

from __future__ import annotations

import calendar
import datetime as dt
import re
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources
from typing import Final, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

CODE = r"^[a-z][a-z0-9_]{1,40}$"
EXPIRED_LEAD: Final = -1
UDISE_FIELDS: Final = frozenset(
    {
        "gender",
        "date_of_birth",
        "joined_on",
        "appointment_type",
        "academic_qualification",
        "professional_qualification",
        "teaching_levels",
    }
)
CATEGORIES: Final = ("teaching", "non_teaching", "transport", "support")
APPOINTMENT_TYPES: Final = ("regular", "contract", "part_time", "outsourced")
GENDERS: Final = ("female", "male", "transgender")
VERIFICATION_KINDS: Final = ("police", "psychometric", "character", "previous_employer")

Category = Literal["teaching", "non_teaching", "transport", "support"]
AppointmentType = Literal["regular", "contract", "part_time", "outsourced"]
Gender = Literal["female", "male", "transgender"]
VerificationKind = Literal["police", "psychometric", "character", "previous_employer"]
VerificationResult = Literal["pending", "clear", "adverse"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Kind(_Model):
    label: str = Field(min_length=3, max_length=80)
    revalidate_months: int | None = Field(ge=1, le=120)
    required: bool


class Topic(_Model):
    label: str = Field(min_length=3, max_length=80)
    wellbeing: bool = False


class Reminders(_Model):
    lead_days: tuple[int, ...] = Field(min_length=1, max_length=6)
    overdue_every_days: int = Field(ge=1, le=365)


class StaffRules(_Model):
    version: int = Field(ge=1)
    verified: bool
    source: str = Field(min_length=10)
    categories: dict[str, str]
    appointment_types: dict[str, str]
    genders: dict[str, str]
    academic_qualifications: dict[str, str] = Field(min_length=1)
    professional_qualifications: dict[str, str] = Field(min_length=1)
    teaching_levels: dict[str, str] = Field(min_length=1, max_length=6)
    udise_fields: tuple[str, ...]
    verification_kinds: dict[str, Kind]
    due_soon_days: int = Field(ge=1, le=180)
    reminders: Reminders
    verification_retention_years: int = Field(ge=1, le=10)
    training_topics: dict[str, Topic] = Field(min_length=2)
    list_limit: int = Field(ge=50, le=5000)

    @model_validator(mode="after")
    def _consistent(self) -> StaffRules:
        if tuple(self.categories) != CATEGORIES:
            raise ValueError("categories must match the database CHECK")
        if tuple(self.appointment_types) != APPOINTMENT_TYPES:
            raise ValueError("appointment_types must match the database CHECK")
        if tuple(self.genders) != GENDERS:
            raise ValueError("genders must match the database CHECK")
        if tuple(self.verification_kinds) != VERIFICATION_KINDS:
            raise ValueError("verification_kinds must match the database CHECK")
        if not set(self.udise_fields) <= UDISE_FIELDS:
            raise ValueError("unknown udise_fields")
        if not {"policy_briefing", "other"} <= set(self.training_topics):
            raise ValueError("training_topics needs policy_briefing and other")
        for group in (
            self.academic_qualifications,
            self.professional_qualifications,
            self.teaching_levels,
            self.training_topics,
        ):
            for key in group:
                if not re.fullmatch(CODE, key):
                    raise ValueError(f"bad code {key!r}")
        if any(d < 0 or d > 365 for d in self.reminders.lead_days):
            raise ValueError("reminder lead days are 0..365")
        return self

    def required_kinds(self) -> tuple[str, ...]:
        return tuple(k for k, v in self.verification_kinds.items() if v.required)

    def wellbeing_topics(self) -> frozenset[str]:
        return frozenset(k for k, v in self.training_topics.items() if v.wellbeing)


def parse(raw: object) -> StaffRules:
    return StaffRules.model_validate(raw)


@lru_cache(maxsize=1)
def rules() -> StaffRules:
    text = resources.files("app.staff").joinpath("config.yaml").read_text("utf-8")
    return parse(yaml.safe_load(text))


def add_months(day: dt.date, months: int) -> dt.date:
    """``day`` moved by ``months`` whole months (a day past the month's end becomes its last)."""
    index = day.year * 12 + day.month - 1 + months
    year, month = divmod(index, 12)
    last = calendar.monthrange(year, month + 1)[1]
    return dt.date(year, month + 1, min(day.day, last))


@dataclass(frozen=True, slots=True)
class DueReminder:
    lead: int
    days: int
    expired: bool


def due_reminder(  # noqa: PLR0911 - one answer per case reads best
    valid_until: dt.date | None,
    today: dt.date,
    *,
    lead_days: tuple[int, ...],
    expired_every_days: int,
    last_lead: int | None,
    last_on: dt.date | None,
) -> DueReminder | None:
    """The reminder due today, if any (the compliance certificate register's rules, FR-COMP-011):
    before the date the smallest lead day at or above the days left when no reminder for that
    lead day or a smaller one was sent; from the day after, the lapse notice once, then every
    ``expired_every_days`` days."""
    if valid_until is None:
        return None
    left = (valid_until - today).days
    if left < 0:
        if last_lead is None or last_lead >= 0:
            return DueReminder(lead=EXPIRED_LEAD, days=-left, expired=True)
        if last_on is None or (today - last_on).days >= expired_every_days:
            return DueReminder(lead=EXPIRED_LEAD, days=-left, expired=True)
        return None
    candidates = [d for d in lead_days if d >= left]
    if not candidates:
        return None
    lead = min(candidates)
    if last_lead is not None and last_lead <= lead:
        return None
    return DueReminder(lead=lead, days=left, expired=False)


__all__ = [
    "APPOINTMENT_TYPES",
    "CATEGORIES",
    "EXPIRED_LEAD",
    "GENDERS",
    "VERIFICATION_KINDS",
    "AppointmentType",
    "Category",
    "DueReminder",
    "Gender",
    "StaffRules",
    "VerificationKind",
    "VerificationResult",
    "add_months",
    "due_reminder",
    "parse",
    "rules",
]
