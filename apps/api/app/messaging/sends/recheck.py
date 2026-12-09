"""Is a queued message still true when it is sent? (wave A2; FR-MSG-121..FR-MSG-124, FR-PTM-039,
FR-PTM-040; lead decision D107, PO to confirm)

A message can wait for hours: quiet hours, the daily cap, a retry. The sender asks here just before
it hands the message to Meta, in the transaction that claims it. Anything no longer true is skipped
with a plain reason code in the delivery log, never sent and never silently dropped.

======================  =====================================================================
Purpose                 What is checked again
======================  =====================================================================
every one               the guardian is still linked to the child (``guardian_unlinked``)
school_notice,          the family still has a child at the school (``student_left``); the notice
school_closure,         itself is checked by the sender
school_reopening
school_closure          the school has not announced an earlier reopening (``closure_changed``)
absence_alert,          the mark of that day is still ``absent`` / ``late`` (``mark_changed``)
late_arrival            and the day was not declared a day off since (``day_off``, FR-QA5-090)
fee_reminder,           something is still due (``fee_paid``); after a part payment the message
exam_fee_reminder       carries the amount still due (``amount_changed`` when it cannot be told)
fee_receipt             the receipt is not cancelled (``receipt_cancelled``)
ptm_invitation          the meeting is on (``ptm_cancelled``), at the same time for this family
                        (``ptm_slot_changed``), and that time has not come (``too_late``)
ptm_cancelled           the meeting is still cancelled (``ptm_not_cancelled``) and this family's
                        invitation really went out (``not_invited``)
======================  =====================================================================

STOP, opt-in, a changed number, the account and the template are checked for every message by
:func:`app.messaging.service.deliver`; a suspended school by the sender (D31).
"""

from __future__ import annotations

import datetime as dt
import re
import uuid
from collections.abc import Callable, Sequence
from decimal import Decimal
from typing import Final, Literal

from sqlalchemy.orm import Session

from app.academics import service as academics
from app.fees import service as fees
from app.messaging import service as messaging
from app.messaging.models import Message
from app.messaging.sends import repository as repo
from app.messaging.sends import rules
from app.ptm import service as ptm
from app.students import service as students

WAIT: Final = "wait"  # not now: look again in a few minutes
Verdict = str | None

# A message to the family, whichever child it names.
_FAMILY: Final = frozenset({"school_notice", "school_closure", "school_reopening", "ptm_cancelled"})
# About a child who is at the school now. Receipts, report cards and reminders a person sends may
# also go to the family of a child who left.
_CURRENT_STUDENT: Final = frozenset(
    {"absence_alert", "late_arrival", "ptm_invitation", "attendance_letter", "exam_fee_reminder"}
)
_MARK: Final[dict[str, Literal["absent", "late"]]] = {
    "absence_alert": "absent",
    "late_arrival": "late",
}
_INSTALMENT: Final = re.compile(r"^i(\d{1,3}):o-?\d{1,4}$")
PTM_WENT_OUT: Final = frozenset({"sent", "delivered", "read"})


def ptm_time_key(held_on: dt.date, starts_at: dt.time) -> str:
    """``ptm:<YYYYMMDD>:<HHMM>``: the slot time an invitation names (FR-PTM-023). A repeated
    invitation for the same time adds ``:2``, ``:3`` (:func:`ptm_key_time`)."""
    return f"ptm:{held_on.strftime('%Y%m%d')}:{starts_at.strftime('%H%M')}"


def ptm_key_time(key: str) -> str:
    """The slot time part of an invitation's dedupe key."""
    return ":".join(key.split(":")[:3])


def slot_passed(held_on: dt.date, starts_at: dt.time, now: dt.datetime) -> bool:
    """The family's own time has come: an invitation to it says nothing any more (FR-PTM-041)."""
    return dt.datetime.combine(held_on, starts_at, tzinfo=rules.IST) <= now


def _live(session: Session, student_ids: Sequence[uuid.UUID]) -> bool:
    statuses = students.record_statuses(session, student_ids).values()
    return any(s in students.LIVE_STATUSES for s in statuses)


def _family(session: Session, message: Message) -> Verdict:
    if message.guardian_id is None:
        return None
    linked = students.guardian_student_ids(session, message.guardian_id)
    if message.purpose in _FAMILY:
        about = linked
    elif message.student_id is None:
        return None
    else:
        about = [s for s in linked if s == message.student_id]
    if not about:
        return "guardian_unlinked"
    automatic_reminder = message.purpose == "fee_reminder" and message.created_by is None
    needs_live = message.purpose in _FAMILY | _CURRENT_STUDENT or automatic_reminder
    return "student_left" if needs_live and not _live(session, about) else None


def _mark(session: Session, message: Message) -> Verdict:
    if message.student_id is None:
        return None
    day = dt.date.fromisoformat(message.dedupe_key)
    status = academics.day_status(session, message.student_id, day)
    if status == academics.DAY_OFF:
        return "day_off"
    return None if status == _MARK[message.purpose] else "mark_changed"


def _fee(session: Session, message: Message, now: dt.datetime) -> Verdict:
    """FR-MSG-123 (US-2205 AC2: no reminder for an instalment already paid). An amount that only
    grew since (a late fee) stays as the message says it: it was true when it was written and the
    parent's page shows today's figure."""
    due = fees.reminder_now(session, message.source_id, rules.ist_today(now))
    if due is None:
        return "fee_paid"
    automatic = _INSTALMENT.fullmatch(message.dedupe_key)
    if automatic is not None:
        choices = {due.instalments.get(int(automatic.group(1)), Decimal(0))}
    elif message.purpose == "exam_fee_reminder":
        choices = {due.account}
    else:  # by hand: this account, or the student's total with earlier years (FR-FEE-035)
        choices = {due.account, due.student}
    if max(choices) <= 0:
        return "fee_paid"
    stated = messaging.message_variable(session, message, "amount")
    if stated is None or _decimal(stated) <= max(choices):
        return None
    if len(choices) > 1:
        return "amount_changed"
    messaging.set_message_variable(session, message, "amount", rules.parent_amount(max(choices)))
    return None


def _decimal(amount: str) -> Decimal:
    return Decimal(amount.replace(",", ""))


def _receipt(session: Session, message: Message) -> Verdict:
    receipt = fees.receipt_for_message(session, message.source_id)
    return "receipt_cancelled" if receipt is None or receipt.cancelled else None


def _invitation(session: Session, message: Message, now: dt.datetime) -> Verdict:
    slot = ptm.slot_for_message(session, message.source_id)
    if slot is None:
        return "ptm_slot_changed"
    if slot.status != "planned":
        return "ptm_cancelled"
    if ptm_time_key(slot.held_on, slot.starts_at) != ptm_key_time(message.dedupe_key):
        return "ptm_slot_changed"
    return "too_late" if slot_passed(slot.held_on, slot.starts_at, now) else None


def _cancellation(session: Session, message: Message, now: dt.datetime) -> Verdict:
    meeting = ptm.meeting_for_message(session, message.source_id)
    if meeting is None or meeting.status != "cancelled":
        return "ptm_not_cancelled"
    if meeting.held_on < rules.ist_today(now):
        return "too_late"
    invitations = [
        i
        for i in repo.ptm_invitations(session, meeting.slot_ids)
        if i.guardian_id == message.guardian_id
    ]
    if any(i.status in PTM_WENT_OUT for i in invitations):
        return None
    return WAIT if any(i.in_flight for i in invitations) else "not_invited"


def _closure(session: Session, message: Message) -> Verdict:
    """The school said it opens again within the closure's days: these dates are wrong now, and
    the reopening message tells the same families."""
    closure = repo.get_closure(session, message.source_id)
    if closure is None:
        return "too_late"
    reopening = repo.reopenings_of(session, [closure.id]).get(closure.id)
    if reopening is not None and reopening.reopens_on <= closure.closed_to:
        return "closure_changed"
    return None


_CHECKS: Final[dict[str, Callable[[Session, Message, dt.datetime], Verdict]]] = {
    "absence_alert": lambda s, m, _now: _mark(s, m),
    "late_arrival": lambda s, m, _now: _mark(s, m),
    "fee_reminder": _fee,
    "exam_fee_reminder": _fee,
    "fee_receipt": lambda s, m, _now: _receipt(s, m),
    "ptm_invitation": _invitation,
    "ptm_cancelled": _cancellation,
    "school_closure": lambda s, m, _now: _closure(s, m),
}


def verdict(session: Session, message: Message, now: dt.datetime) -> Verdict:
    """``None`` when the message may go, :data:`WAIT`, or the reason it is skipped with. May
    correct the amount of a fee reminder. The parent-teacher meeting is share-locked until the
    caller's transaction ends, so cancelling or moving it either sees the claimed message or
    stops it."""
    reason = _family(session, message)
    check = _CHECKS.get(message.purpose)
    if reason is not None or check is None:
        return reason
    return check(session, message, now)


__all__ = ["PTM_WENT_OUT", "WAIT", "ptm_key_time", "ptm_time_key", "verdict"]
