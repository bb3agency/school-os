"""Pydantic IO for the compliance dates (docs/09 "Compliance dates"; FR-FIT-105). School-level:
paper names, committee names and dates, with the staff member who looks after one."""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Literal

from pydantic import BaseModel, Field

DateSource = Literal[
    "certificate",
    "certificate_apply",
    "check",
    "policy",
    "committee_term",
    "committee_meeting",
    "portal",
]


class ComplianceDateOut(BaseModel):
    source: DateSource
    id: str = Field(description="Unique in the list (source and record id or catalogue code).")
    title: str = Field(description="The certificate, check, policy, committee or window.")
    detail: str | None = Field(default=None, description="What a certificate covers.")
    due_on: dt.date
    days_left: int = Field(description="Negative once it is overdue.")
    state: Literal["overdue", "due_soon", "later"]
    owner_name: str | None = Field(
        default=None, description="Who renews the certificate, when someone was chosen."
    )
    record_id: uuid.UUID | None = Field(
        default=None,
        description="The certificate, policy or committee; null for a check or window.",
    )


class ComplianceDatesOut(BaseModel):
    items: list[ComplianceDateOut] = Field(description="Soonest first; overdue ones lead.")
    overdue: int
    due_soon: int
    due_soon_days: int
    until: dt.date = Field(description="Dates up to this day are listed.")
    certificates_missing: int = Field(
        description="Expected certificates not recorded yet: no date is known for them."
    )
    checks_never: int = Field(description="Checks never logged: no date is known for them.")
    today: dt.date


__all__ = ["ComplianceDateOut", "ComplianceDatesOut", "DateSource"]
