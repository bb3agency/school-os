"""The Today card of the home page (FR-FIT-124..127; lead decision D114).

What the owner of a school asks each evening, on one phone screen and without opening anything:
how many children came, what came in, what is still to come, what waits for me, what is late.

- **Live**, nothing stored; every figure comes from the service of the module that owns it, so it
  agrees with the screen behind it.
- **Counts and totals only**, like the weekly brief (:mod:`app.brief.service`): no names, no
  student, no early-warning data (invariants 5 and 14).
- **Attendance** is the whole school's count and the labels of the classes that have not marked
  yet. ``brief.read`` is enough for it: the owner holds no ``attendance.read`` and sees no class's
  figure and no child through this (lead decision D114, PO to confirm). Every other part needs
  the permission of its own screen, school-wide (FR-IAM-038).
"""

from __future__ import annotations

from typing import Final

from sqlalchemy.orm import Session

from app.academics import service as academics
from app.authz.context import UserContext
from app.brief.config import BriefConfig, load_config
from app.brief.schemas import (
    DeadlineOut,
    TodayAttendanceOut,
    TodayFeesOut,
    TodayModeOut,
    TodayOut,
    TodayTasksOut,
    TodayWaitingOut,
)
from app.brief.service import READ, today_ist
from app.certificates import service as certificates
from app.changes import service as changes
from app.circulars import service as circulars
from app.core.errors import Forbidden
from app.dq import service as dq
from app.fees import service as fees

_FINANCE: Final = "finance.read"
_READINESS: Final = "dq.readiness.read"
_CORRECTIONS: Final = "student.identity_change.approve"
_CERTIFICATES: Final = "certificate.approve"
_FEE_REQUESTS: Final = ("fee.concession.approve", "fee.receipt.cancel", "fee.refund.approve")


def _attendance(session: Session, cfg: BriefConfig) -> TodayAttendanceOut | None:
    day = academics.school_day(session)
    if day is None:
        return None
    small = day.students < cfg.small_cell_min
    return TodayAttendanceOut(
        students=None if small else day.students,
        marked=None if small else day.marked,
        present=None if small else day.present,
        sections=day.sections,
        sections_not_marked=len(day.not_marked),
        not_marked=list(day.not_marked[: cfg.today_sections_shown]),
    )


def _fees(session: Session, ctx: UserContext) -> TodayFeesOut:
    book = fees.daily_report(session, ctx, None)
    owing = fees.ask_school_fees(session, ctx)
    return TodayFeesOut(
        receipts=sum(1 for r in book.receipts if r.status != "cancelled"),
        net_total=book.net_total,
        by_mode=sorted(
            (TodayModeOut(mode=m.mode, total=m.total) for m in book.by_mode),
            key=lambda m: -m.total,
        ),
        taken_back=book.cancelled_total + book.refunded_total,
        day_closed=book.closed is not None,
        open_days=len(book.open_days),
        overdue=owing.overdue + owing.earlier_years_due,
        earlier_years_overdue=owing.earlier_years_due,
        students_owing=owing.students_owing,
    )


def today(session: Session, ctx: UserContext) -> TodayOut:
    """``GET /brief/today`` (``brief.read``)."""
    if not ctx.has(READ):
        raise Forbidden()
    cfg = load_config()
    fees_on = fees.enabled(session, ctx.tenant_id)
    tasks = circulars.tasks_today(session, ctx)
    day = today_ist()
    closing = (
        dq.windows_closing(session, day, cfg.today_deadline_days)
        if ctx.has_school_wide(_READINESS)
        else []
    )
    return TodayOut(
        date=day,
        small_cell_min=cfg.small_cell_min,
        attendance=_attendance(session, cfg),
        fees=_fees(session, ctx) if fees_on and ctx.has_school_wide(_FINANCE) else None,
        waiting=TodayWaitingOut(
            corrections=(
                changes.waiting_for(session, ctx) if ctx.has_school_wide(_CORRECTIONS) else None
            ),
            certificates=(
                certificates.waiting_for(session, ctx)
                if ctx.has_school_wide(_CERTIFICATES)
                else None
            ),
            fee_requests=(
                sum(1 for item in fees.approvals_inbox(session, ctx) if item.can_decide)
                if fees_on and any(ctx.has_school_wide(p) for p in _FEE_REQUESTS)
                else None
            ),
        ),
        tasks=(
            TodayTasksOut(
                overdue=tasks.overdue, due_today=tasks.due_today, whole_school=tasks.whole_school
            )
            if tasks is not None
            else None
        ),
        next_deadline=(
            DeadlineOut(
                event_key=closing[0].event_key,
                portal=closing[0].portal,
                label=closing[0].label_en,
                closes_on=closing[0].closes_on,
                days_left=closing[0].days_left,
                confirmed=closing[0].confirmed,
            )
            if closing
            else None
        ),
    )


__all__ = ["today"]
