"""Pydantic IO for the weekly management brief (FA-05; FR-BRF-001..FR-BRF-015).

Counts only: no names, no student IDs, no child-level values, no early-warning data. A student
count shown as ``null`` is a small cell ("fewer than ``small_cell_min``"; FR-BRF-009).
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ReadinessLineOut(BaseModel):
    """One readiness profile ("142 of 160 ready, up 18"). Student counts; ``null`` = fewer than
    ``small_cell_min``."""

    profile_key: str
    label: str
    students: int | None
    ready: int | None
    needs_parent: int | None
    needs_school: int | None
    blocked: int | None
    ready_change: int | None = Field(
        description="Ready students compared with the previous stored week; null when there is "
        "no previous week for this profile or either count is hidden."
    )


class FindingsOut(BaseModel):
    """Open data-check findings of the whole school. ``blockers`` is hidden with the count of
    students it describes: null when ``students_with_blockers`` is, or when it is small itself."""

    blockers: int | None
    warnings: int
    students_with_blockers: int | None


class DeadlineOut(BaseModel):
    """A portal window of the school's calendar closing soon."""

    event_key: str
    portal: str
    label: str
    closes_on: dt.date
    days_left: int
    confirmed: bool


class FeeFollowupsOut(BaseModel):
    """Fee follow-up log counts (FM-09, FR-FEE-258): entries logged in the week and, on the day
    the brief was taken, owing accounts with reminders paused, promises due within a week and
    broken promises. Account counts below the small-cell minimum are hidden (null)."""

    logged: int
    paused: int | None
    promises_due_soon: int | None
    promises_broken: int | None


class FeesOut(BaseModel):
    """Fee totals (only when fees are on and the reader holds ``finance.read``)."""

    receipts: int | None = Field(
        description="Receipts of the week that the amount covers (not the cancelled ones); null "
        "when fewer than ``small_cell_min``."
    )
    cancelled: int | None = Field(
        default=0,
        description="Receipts cancelled in the week; null when fewer than ``small_cell_min``.",
    )
    collected: Decimal = Field(description="Net collected over the week (rupees).")
    balance: Decimal = Field(description="Balance due on the current year's accounts.")
    overdue: Decimal
    students_owing: int | None
    earlier_years_due: Decimal | None = Field(
        default=None,
        description="Still due from earlier academic years, apart from ``balance``; null in older "
        "briefs.",
    )
    earlier_years_students: int | None = Field(
        default=None, description="Null when fewer than ``small_cell_min`` and in older briefs."
    )
    followups: FeeFollowupsOut | None = Field(
        default=None, description="Fee follow-up log counts (FM-09); null in older briefs."
    )


class AskOut(BaseModel):
    """AI answers counted against the bundle this month (only for ``tenant.billing.read``)."""

    answers: int
    included: int | None


class WeeklyBriefOut(BaseModel):
    """The weekly management brief. Each section is null when the reader lacks the permission
    of the screen behind it (readiness and deadlines ``dq.readiness.read``, findings
    ``dq.findings.read``, corrections a change-request permission, certificates
    ``certificate.read``, fees ``finance.read``, Ask ``tenant.billing.read``)."""

    id: uuid.UUID | None = Field(description="Null for a live preview (no week stored yet).")
    stored: bool
    week_start: dt.date
    week_end: dt.date
    as_of: dt.date = Field(description="The day the counts were taken (IST).")
    built_at: dt.datetime | None
    previous_week_start: dt.date | None
    small_cell_min: int
    readiness: list[ReadinessLineOut] | None
    findings: FindingsOut | None
    changes_waiting: int | None
    certificates_issued: int | None
    deadlines: list[DeadlineOut] | None
    deadline_days: int
    fees: FeesOut | None
    ask: AskOut | None


class TodayAttendanceOut(BaseModel):
    """How many children came today, for the whole school only (FR-FIT-124)."""

    students: int | None = Field(
        description="On the roll of the classes that have school today; null = fewer than "
        "small_cell_min (then marked and present are null too)."
    )
    marked: int | None = Field(description="Of those, marked by now.")
    present: int | None = Field(description="Of those marked, came (late and half days count).")
    sections: int = Field(description="Classes with school today; 0 = no school today.")
    sections_not_marked: int
    not_marked: list[str] = Field(description="The first few of those, e.g. IX-A.")


class TodayModeOut(BaseModel):
    mode: str
    total: Decimal


class TodayFeesOut(BaseModel):
    """Today's day book and what is still to come (``finance.read``, while fees are on)."""

    receipts: int
    net_total: Decimal = Field(description="Receipts less today's cancellations and refunds.")
    by_mode: list[TodayModeOut] = Field(
        description="Receipts by way of paying, largest first, before ``taken_back``."
    )
    taken_back: Decimal = Field(
        description="Cancelled and refunded today: ``by_mode`` less this is ``net_total``."
    )
    day_closed: bool
    open_days: int = Field(description="Earlier days whose day book nobody closed.")
    overdue: Decimal = Field(description="Past its due date, this year and earlier years.")
    earlier_years_overdue: Decimal = Field(description="The part of ``overdue`` of earlier years.")
    students_owing: int = Field(description="Students with any balance this year.")


class TodayWaitingOut(BaseModel):
    """What waits for the reader's own yes or no (never their own requests); each null without
    the approving permission."""

    corrections: int | None
    certificates: int | None
    fee_requests: int | None


class TodayTasksOut(BaseModel):
    overdue: int
    due_today: int
    whole_school: bool


class TodayOut(BaseModel):
    """The school today, for the owner and the principal (FR-FIT-124..127). Counts and rupee
    totals only: no names, no student, no class's own attendance. A section is null when the
    reader lacks the permission of the screen behind it."""

    date: dt.date
    small_cell_min: int
    attendance: TodayAttendanceOut | None = Field(
        description="Null without a current academic year."
    )
    fees: TodayFeesOut | None
    waiting: TodayWaitingOut
    tasks: TodayTasksOut | None
    next_deadline: DeadlineOut | None


class BriefHistoryItemOut(BaseModel):
    id: uuid.UUID
    week_start: dt.date
    week_end: dt.date
    built_at: dt.datetime


class BriefHistoryOut(BaseModel):
    items: list[BriefHistoryItemOut]


class BriefPreferencesOut(BaseModel):
    """How the reader receives the weekly brief (their own choice only)."""

    in_app: bool
    email: bool
    email_available: bool = Field(description="E-mail is set up for this installation.")
    version: int = Field(description="0 until the member first saves a choice.")


class BriefPreferencesIn(_In):
    in_app: bool
    email: bool


__all__ = [
    "AskOut",
    "BriefHistoryItemOut",
    "BriefHistoryOut",
    "BriefPreferencesIn",
    "BriefPreferencesOut",
    "DeadlineOut",
    "FeesOut",
    "FindingsOut",
    "ReadinessLineOut",
    "TodayAttendanceOut",
    "TodayFeesOut",
    "TodayModeOut",
    "TodayOut",
    "TodayTasksOut",
    "TodayWaitingOut",
    "WeeklyBriefOut",
]
