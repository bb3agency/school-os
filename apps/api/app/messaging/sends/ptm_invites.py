"""The WhatsApp invitation to a parent-teacher meeting (wave F7; FR-PTM-020..FR-PTM-026; lead
defaults, PO to confirm).

- **Who (FR-PTM-020).** The families of the meeting's sections (``ptm.service.
  invitation_audience``: the caller's ``ptm.read`` reach) whose child has a slot. Each
  student's guardians opted in for notices, with a mobile number and the opt-in for that number,
  get one message about that student. Students without a slot are left out (``no_slot``).
- **The message (FR-PTM-021).** Template ``ptm_invitation`` (utility, notice opt-ins, never
  marketing): school name, the child's first name, the date and the slot time, and "If this
  time does not suit you, reply to this message or call the school office". No button and no
  booking: parents never write to SchoolOS records (ADR-0046); a reply reaches the office, who
  moves the slot by hand. An inbound STOP is honoured like every message (FR-MSG-010).
- **Once per slot time (FR-PTM-023).** The dedupe key is ``ptm:<date>:<HHMM>`` per slot and
  guardian: a family is invited once for a time; moving their slot lets the office invite them
  again for the new time (``already_invited`` otherwise). An invitation that was not sent
  (``skipped``), or that a sent cancellation message took back, does not count (FR-PTM-040); the
  next one for that time has ``:2``, ``:3`` at the end of its key.
- **Still true when it is sent (FR-PTM-039, FR-PTM-040).** An invitation that waited is skipped
  when the meeting was cancelled or the slot moved (:mod:`app.messaging.sends.recheck`).
- **Preview, then send (FR-PTM-022).** The preview counts students, guardians and messages, who
  is left out by reason and the estimated Meta cost; no names. Its token is a digest of who gets
  what; the send recomputes it (409 ``preview_stale``). A cancelled meeting (409
  ``ptm_cancelled``) or one in the past (409 ``ptm_passed``) sends nothing. Quiet hours, the
  daily cap, the account pause and D31 apply as for every message (the sender).
- **Delivery log (FR-PTM-025).** Invitations per status and section (counts only).
- **Audit (FR-PTM-024).** ``messaging.ptm_invitations.sent`` on the meeting (counts);
  ``messaging.message.queued`` per message. Logs carry counts only.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import uuid
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Final

from sqlalchemy.orm import Session

from app.authz.context import UserContext
from app.core.errors import Forbidden
from app.messaging import repository as mrepo
from app.messaging import service as messaging
from app.messaging.config import load_config
from app.messaging.sends import recheck
from app.messaging.sends import repository as repo
from app.messaging.sends.ptm_invites_schemas import (
    PtmInviteConfirmIn,
    PtmInviteIn,
    PtmInviteLogOut,
    PtmInviteOut,
    PtmInvitePreviewOut,
    PtmInviteSectionLogOut,
)
from app.messaging.sends.service import (
    SEND_EVENT,
    PreviewStale,
    SendingBlocked,
    _cost,
    guardian_optins,
)
from app.ops import service as ops
from app.ptm import service as ptm
from app.students import service as students
from app.tenancy import service as tenancy

PURPOSE: Final = "ptm_invitation"
PTM_READ: Final = ptm.READ
MESSAGE_READ: Final = "message.read"
SOURCE_TYPE: Final = "ptm_slot"
TOKEN_PREFIX: Final = "pi_"  # noqa: S105 - a preview digest prefix, not a secret


def dedupe_key(item: ptm.InvitationItem, held_on: dt.date) -> str:
    """``ptm:<YYYYMMDD>:<HHMM>``: one invitation per slot, guardian and slot time."""
    return recheck.ptm_time_key(held_on, item.starts_at)


@dataclass
class _Plan:
    audience: ptm.InvitationAudience
    items: list[tuple[ptm.InvitationItem, uuid.UUID]] = field(default_factory=list)
    # How many invitations (of any status) this slot, guardian and time already have.
    earlier: Counter[tuple[uuid.UUID, uuid.UUID, str]] = field(default_factory=Counter)
    skipped_students: Counter[str] = field(default_factory=Counter)
    skipped_guardians: Counter[str] = field(default_factory=Counter)

    def token(self) -> str:
        parts = [str(self.audience.ptm_id), str(self.audience.held_on)]
        parts += sorted(f"{i.slot_id}:{g}:{i.starts_at.isoformat()}" for i, g in self.items)
        parts += [f"s.{k}={v}" for k, v in sorted(self.skipped_students.items())]
        parts += [f"g.{k}={v}" for k, v in sorted(self.skipped_guardians.items())]
        return TOKEN_PREFIX + hashlib.sha256("|".join(parts).encode()).hexdigest()[:40]

    def key(self, item: ptm.InvitationItem, guardian_id: uuid.UUID) -> str:
        base = dedupe_key(item, self.audience.held_on)
        earlier = self.earlier[item.slot_id, guardian_id, base]
        return f"{base}:{earlier + 1}" if earlier else base

    @property
    def students(self) -> int:
        return len({i.student_id for i, _ in self.items})


def _already_invited(session: Session, plan: _Plan) -> set[tuple[uuid.UUID, uuid.UUID, str]]:
    """(slot, guardian, slot time) with an invitation that still stands: not skipped and not taken
    back by a cancellation message sent after it (FR-PTM-023, FR-PTM-040). Counts every earlier
    invitation in ``plan.earlier``."""
    audience = plan.audience
    taken_back: dict[uuid.UUID, dt.datetime] = {}
    for told_guardian, status, queued_at in repo.ptm_cancellations(session, audience.ptm_id):
        if told_guardian is not None and status in recheck.PTM_WENT_OUT:
            taken_back[told_guardian] = max(queued_at, taken_back.get(told_guardian, queued_at))
    sent: set[tuple[uuid.UUID, uuid.UUID, str]] = set()
    for row in repo.ptm_invitations(session, [i.slot_id for i in audience.items]):
        if row.guardian_id is None:
            continue
        time_key = (row.slot_id, row.guardian_id, recheck.ptm_key_time(row.key))
        plan.earlier[time_key] += 1
        back = taken_back.get(row.guardian_id)
        if row.status != "skipped" and (back is None or row.queued_at > back):
            sent.add(time_key)
    return sent


def _plan(session: Session, ctx: UserContext, ptm_id: uuid.UUID, data: PtmInviteIn) -> _Plan:
    audience = ptm.invitation_audience(session, ctx, ptm_id, data.section_ids)
    plan = _Plan(audience=audience)
    if audience.without_slot:
        plan.skipped_students["no_slot"] = audience.without_slot
    if audience.left_section:
        plan.skipped_students["left_section"] = audience.left_section
    student_ids = sorted({i.student_id for i in audience.items})
    briefs = students.guardians_of_students(session, student_ids)
    by_student: dict[uuid.UUID, dict[uuid.UUID, bool]] = defaultdict(dict)
    for brief in briefs:
        by_student[brief.student_id][brief.guardian_id] = brief.has_phone
    names = students.first_names(session, student_ids)
    optins = guardian_optins(session, {b.guardian_id for b in briefs}, "notices")
    sent = _already_invited(session, plan)
    now = mrepo.now(session)
    for item in audience.items:
        if recheck.slot_passed(audience.held_on, item.starts_at, now):
            # A day already over is the meeting's own block (``ptm_passed``).
            plan.skipped_students["slot_passed"] += 1
            continue
        guardians = by_student.get(item.student_id, {})
        if not guardians or item.student_id not in names:
            plan.skipped_students["no_guardian"] += 1
            continue
        key = dedupe_key(item, audience.held_on)
        for guardian_id, has_phone in sorted(guardians.items()):
            reason = optins.reason(guardian_id, has_phone=has_phone)
            if reason is None and (item.slot_id, guardian_id, key) in sent:
                reason = "already_invited"
            if reason is not None:
                plan.skipped_guardians[reason] += 1
                continue
            plan.items.append((item, guardian_id))
    return plan


def _keeps_section(
    session: Session, ptm_id: uuid.UUID, slot_ids: Sequence[uuid.UUID]
) -> str | None:
    """``ptm.SECTION_REMOVAL_GUARDS`` (FR-PTM-042): a family was really invited to one of these
    slots, or is being invited now, and no later message told them that the meeting is off. Once
    the slots are gone nobody could be told."""
    told: dict[uuid.UUID, dt.datetime] = {}
    for guardian, status, queued_at in repo.ptm_cancellations(session, ptm_id):
        if guardian is not None and status in recheck.PTM_WENT_OUT:
            told[guardian] = max(queued_at, told.get(guardian, queued_at))
    for row in repo.ptm_invitations(session, slot_ids):
        if row.guardian_id is None or not (row.status in recheck.PTM_WENT_OUT or row.in_flight):
            continue
        if row.guardian_id not in told or told[row.guardian_id] < row.queued_at:
            return "families_invited"
    return None


if _keeps_section not in ptm.SECTION_REMOVAL_GUARDS:
    ptm.SECTION_REMOVAL_GUARDS.append(_keeps_section)


def _event_block(session: Session, audience: ptm.InvitationAudience) -> str | None:
    if audience.status != "planned":
        return "ptm_cancelled"
    if audience.held_on < messaging.ist_today(session):
        return "ptm_passed"
    return None


def preview(
    session: Session, ctx: UserContext, ptm_id: uuid.UUID, data: PtmInviteIn
) -> PtmInvitePreviewOut:
    """Who would get the invitation, who is left out and why, and the estimated Meta cost
    (FR-PTM-022; ``message.send`` and ``ptm.read``). Nothing is sent or stored. Errors: 404
    meeting outside your reach; 422 ``section_ids`` (``not_in_meeting``)."""
    messaging.ensure_available()
    plan = _plan(session, ctx, ptm_id, data)
    cfg = load_config().cost
    return PtmInvitePreviewOut(
        preview_token=plan.token(),
        students=plan.students,
        guardians=len({g for _, g in plan.items}),
        recipients=len(plan.items),
        skipped_students=dict(plan.skipped_students),
        skipped_guardians=dict(plan.skipped_guardians),
        estimated_cost_inr=_cost(len(plan.items)),
        utility_rate_inr=str(cfg.utility_rate_inr),
        gst_percent=str(cfg.gst_percent),
        blocked_reason=_event_block(session, plan.audience)
        or messaging.account_block(session, PURPOSE),
    )


def _time(value: dt.time) -> str:
    """``10:30 am``: the slot time in the parent's message (at most 10 characters)."""
    return f"{value.hour % 12 or 12}:{value.minute:02d} {'am' if value.hour < 12 else 'pm'}"


def _date(value: dt.date) -> str:
    """``21 Nov 2026``: the meeting day in the parent's message."""
    return value.strftime("%d %b %Y")


def send(
    session: Session, ctx: UserContext, ptm_id: uuid.UUID, data: PtmInviteConfirmIn
) -> PtmInviteOut:
    """Queue the previewed invitations (FR-PTM-020..024; ``message.send`` and ``ptm.read``;
    ``Idempotency-Key``): one ``ptm_invitation`` per student with a slot and opted-in guardian,
    once per slot time, sent outside quiet hours within the daily cap. Errors: 409
    ``preview_stale``, ``ptm_cancelled``, ``ptm_passed`` and the blocking reasons
    (``messaging_not_connected``, ``messaging_paused``, ``template_not_approved``,
    ``template_paused``, ``messaging_currency_not_inr``). Audit ``messaging.ptm_invitations.sent``
    (counts)."""
    messaging.ensure_available()
    plan = _plan(session, ctx, ptm_id, data)
    blocked = _event_block(session, plan.audience) or messaging.account_block(session, PURPOSE)
    if blocked is not None:
        raise SendingBlocked(blocked)
    if plan.token() != data.preview_token:
        raise PreviewStale("Who would get an invitation has changed. Preview again.")
    names = students.first_names(session, sorted({i.student_id for i, _ in plan.items}))
    school = tenancy.school_display_name(session)[:60]
    queued = len(
        messaging.queue_messages(
            session,
            purpose=PURPOSE,
            source_type=SOURCE_TYPE,
            items=[
                messaging.MessageItem(
                    guardian_id,
                    item.student_id,
                    item.slot_id,
                    plan.key(item, guardian_id),
                    {
                        "school_name": school,
                        "child_first_name": names[item.student_id][:40],
                        "date": _date(plan.audience.held_on),
                        "time": _time(item.starts_at),
                    },
                )
                for item, guardian_id in plan.items
            ],
            created_by=ctx.user_id,
        )
    )
    result = PtmInviteOut(
        students=plan.students,
        recipients=len(plan.items),
        queued=queued,
        skipped_students=dict(plan.skipped_students),
        skipped_guardians=dict(plan.skipped_guardians),
    )
    summary = {**result.model_dump(), "sections": len(plan.audience.section_ids)}
    messaging.record_audit(
        session,
        action="messaging.ptm_invitations.sent",
        resource_type="ptm_event",
        resource_id=plan.audience.ptm_id,
        summary=summary,
    )
    if queued:
        ops.enqueue_event(session, SEND_EVENT, {"ptm_invitations": queued})
    return result


def delivery_log(session: Session, ctx: UserContext, ptm_id: uuid.UUID) -> PtmInviteLogOut:
    """The meeting's invitations per status and section, counts only (FR-PTM-025;
    ``message.read`` and ``ptm.read``; 404 outside your reach)."""
    messaging.ensure_available()
    if not ctx.has(MESSAGE_READ):
        raise Forbidden("Seeing the messages sent needs permission.")
    audience = ptm.invitation_audience(session, ctx, ptm_id, None)
    section_of = {i.slot_id: i.section_id for i in audience.items}
    rows = repo.ptm_invitations(session, audience.all_slot_ids)
    total: Counter[str] = Counter()
    per: dict[uuid.UUID, Counter[str]] = defaultdict(Counter)
    for row in rows:
        total[row.status] += 1
        section = section_of.get(row.slot_id)
        if section is not None:
            per[section][row.status] += 1
    return PtmInviteLogOut(
        total=sum(total.values()),
        statuses=dict(total),
        sections=[
            PtmInviteSectionLogOut(section_id=s, statuses=dict(per.get(s, Counter())))
            for s in audience.section_ids
        ],
        last_queued_at=max((row.queued_at for row in rows), default=None),
    )


__all__ = ["PTM_READ", "PURPOSE", "dedupe_key", "delivery_log", "preview", "send"]
