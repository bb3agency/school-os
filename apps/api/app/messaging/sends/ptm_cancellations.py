"""The WhatsApp message that a parent-teacher meeting is cancelled (wave F9; FR-PTM-031..FR-PTM-038;
lead defaults, PO to confirm).

- **Who (FR-PTM-032).** Only the families already invited: guardians with a ``ptm_invitation``
  message about one of the meeting's slots in the caller's ``ptm.read`` reach that really went out
  (``sent``, ``delivered`` or ``read``) or that the sender is handing to Meta at this moment. An
  invitation still waiting is never sent once the meeting is cancelled (FR-PTM-039), so its family
  is not told either. The sender checks again: a cancellation message waits while the invitation
  is in flight and is skipped (``not_invited``) if it never went out, and is skipped
  (``ptm_not_cancelled``) when the meeting is on again. A guardian whose invited children are no
  longer on the roll of the meeting's sections is left out (``left_section``).
- **Opt-in and STOP (FR-PTM-033).** The guardian must still be opted in for notices on their
  current number; an inbound STOP after the invitation is honoured (``opted_out``).
- **Once per family (FR-PTM-034).** One message per guardian and meeting, whatever the number
  of children invited (dedupe key ``ptm_cancel``, source the meeting): a second preview shows
  them as ``already_told`` and a second send queues nothing for them. A message that was not sent
  (``skipped``), or after which the family was invited again, does not count.
- **The message (FR-PTM-035).** Template ``ptm_cancelled`` (utility, notice opt-ins, never
  marketing): school name and the meeting's date. No button and no new date.
- **Preview, then send (FR-PTM-036).** The preview counts invited families, messages, who is
  left out by reason and the estimated Meta cost; no names. The send recomputes the token (409
  ``preview_stale``). Only a cancelled meeting (409 ``ptm_not_cancelled``) on a day not yet
  past (409 ``ptm_passed``) sends anything. Quiet hours, the daily cap, the account pause and
  D31 apply as for every message (the sender).
- **Audit (FR-PTM-037).** ``messaging.ptm_cancellations.sent`` on the meeting (counts);
  ``messaging.message.queued`` per message. Logs carry counts only.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Final

from sqlalchemy.orm import Session

from app.authz.context import UserContext
from app.messaging import repository as mrepo
from app.messaging import service as messaging
from app.messaging.config import load_config
from app.messaging.sends import recheck
from app.messaging.sends import repository as repo
from app.messaging.sends.ptm_cancellations_schemas import (
    PtmCancellationConfirmIn,
    PtmCancellationOut,
    PtmCancellationPreviewOut,
)
from app.messaging.sends.service import (
    SEND_EVENT,
    PreviewStale,
    SendingBlocked,
    _cost,
    _guardian_reason,
)
from app.ops import service as ops
from app.ptm import service as ptm
from app.students import service as students
from app.tenancy import service as tenancy

PURPOSE: Final = "ptm_cancelled"
SOURCE_TYPE: Final = "ptm_event"
DEDUPE_KEY: Final = "ptm_cancel"
TOKEN_PREFIX: Final = "pc_"  # noqa: S105 - a preview digest prefix, not a secret


@dataclass
class _Plan:
    audience: ptm.InvitationAudience
    invited: set[uuid.UUID] = field(default_factory=set)
    items: list[tuple[uuid.UUID, uuid.UUID]] = field(default_factory=list)  # guardian, student
    skipped: Counter[str] = field(default_factory=Counter)
    already: int = 0
    # How many cancellation messages (of any status) each guardian already has.
    earlier: Counter[uuid.UUID] = field(default_factory=Counter)
    last_queued_at: dt.datetime | None = None

    def token(self) -> str:
        parts = [str(self.audience.ptm_id), str(self.audience.held_on), self.audience.status]
        parts += sorted(f"{g}:{s}" for g, s in self.items)
        parts += [f"g.{k}={v}" for k, v in sorted(self.skipped.items())]
        return TOKEN_PREFIX + hashlib.sha256("|".join(parts).encode()).hexdigest()[:40]

    def key(self, guardian_id: uuid.UUID) -> str:
        earlier = self.earlier[guardian_id]
        return f"{DEDUPE_KEY}:{earlier + 1}" if earlier else DEDUPE_KEY


def _plan(session: Session, ctx: UserContext, ptm_id: uuid.UUID) -> _Plan:
    audience = ptm.invitation_audience(session, ctx, ptm_id, None)
    plan = _Plan(audience=audience)
    student_of = {i.slot_id: i.student_id for i in audience.items}
    children: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    invited_at: dict[uuid.UUID, dt.datetime] = {}
    for row in repo.ptm_invitations(session, audience.all_slot_ids):
        guardian = row.guardian_id
        if guardian is None or not (row.status in recheck.PTM_WENT_OUT or row.in_flight):
            continue
        plan.invited.add(guardian)
        invited_at[guardian] = max(row.queued_at, invited_at.get(guardian, row.queued_at))
        student = student_of.get(row.slot_id)
        if student is not None:
            children[guardian].add(student)
    told = repo.ptm_cancellations(session, audience.ptm_id)
    plan.earlier.update(g for g, _, _ in told if g is not None)
    told_guardians = {
        g
        for g, status, queued in told
        if g is not None and status != "skipped" and queued >= invited_at.get(g, queued)
    }
    plan.last_queued_at = max((q for *_, q in told), default=None)
    briefs = students.guardians_of_students(
        session, sorted({s for kids in children.values() for s in kids})
    )
    has_phone: dict[uuid.UUID, bool] = {}
    for brief in briefs:
        has_phone[brief.guardian_id] = has_phone.get(brief.guardian_id, False) or brief.has_phone
    current = mrepo.current_optins(session, sorted(plan.invited))
    for guardian in sorted(plan.invited):
        if guardian in told_guardians:
            plan.already += 1
            plan.skipped["already_told"] += 1
            continue
        kids = sorted(children.get(guardian, set()))
        if not kids or guardian not in has_phone:
            plan.skipped["left_section"] += 1
            continue
        reason = _guardian_reason(
            session, guardian, has_phone[guardian], current.get((guardian, "notices"))
        )
        if reason is not None:
            plan.skipped[reason] += 1
            continue
        plan.items.append((guardian, kids[0]))
    return plan


def _event_block(session: Session, audience: ptm.InvitationAudience) -> str | None:
    if audience.status != "cancelled":
        return "ptm_not_cancelled"
    if audience.held_on < messaging.ist_today(session):
        return "ptm_passed"
    return None


def preview(session: Session, ctx: UserContext, ptm_id: uuid.UUID) -> PtmCancellationPreviewOut:
    """Who would be told that the meeting is cancelled, who is left out and why, and the
    estimated Meta cost (FR-PTM-036; ``message.send`` and ``ptm.read``). Nothing is sent or
    stored. Errors: 404 meeting outside your reach."""
    messaging.ensure_available()
    plan = _plan(session, ctx, ptm_id)
    cfg = load_config().cost
    return PtmCancellationPreviewOut(
        preview_token=plan.token(),
        invited_families=len(plan.invited),
        recipients=len(plan.items),
        skipped_guardians=dict(plan.skipped),
        already_told=plan.already,
        estimated_cost_inr=_cost(len(plan.items)),
        utility_rate_inr=str(cfg.utility_rate_inr),
        gst_percent=str(cfg.gst_percent),
        blocked_reason=_event_block(session, plan.audience)
        or messaging.account_block(session, PURPOSE),
        last_queued_at=plan.last_queued_at,
    )


def _date(plan: _Plan) -> str:
    """``21 Nov 2026``: the meeting day in the parent's message."""
    return plan.audience.held_on.strftime("%d %b %Y")


def send(
    session: Session, ctx: UserContext, ptm_id: uuid.UUID, data: PtmCancellationConfirmIn
) -> PtmCancellationOut:
    """Queue the previewed cancellation messages (FR-PTM-031..037; ``message.send`` and
    ``ptm.read``; ``Idempotency-Key``): one ``ptm_cancelled`` per invited guardian still opted
    in, once per meeting, sent outside quiet hours within the daily cap. Errors: 409
    ``preview_stale``, ``ptm_not_cancelled``, ``ptm_passed`` and the blocking reasons
    (``messaging_not_connected``, ``messaging_paused``, ``template_not_approved``,
    ``template_paused``, ``messaging_currency_not_inr``). Audit
    ``messaging.ptm_cancellations.sent`` (counts)."""
    messaging.ensure_available()
    plan = _plan(session, ctx, ptm_id)
    blocked = _event_block(session, plan.audience) or messaging.account_block(session, PURPOSE)
    if blocked is not None:
        raise SendingBlocked(blocked)
    if plan.token() != data.preview_token:
        raise PreviewStale("Who would be told has changed. Preview again.")
    school = tenancy.school_display_name(session)[:60]
    queued = 0
    for guardian_id, student_id in plan.items:
        out = messaging.queue_message(
            session,
            purpose=PURPOSE,
            guardian_id=guardian_id,
            student_id=student_id,
            source_type=SOURCE_TYPE,
            source_id=plan.audience.ptm_id,
            dedupe_key=plan.key(guardian_id),
            variables={"school_name": school, "date": _date(plan)},
            created_by=ctx.user_id,
        )
        queued += int(out is not None)
    result = PtmCancellationOut(
        recipients=len(plan.items), queued=queued, skipped_guardians=dict(plan.skipped)
    )
    messaging.record_audit(
        session,
        action="messaging.ptm_cancellations.sent",
        resource_type="ptm_event",
        resource_id=plan.audience.ptm_id,
        summary={**result.model_dump(), "invited_families": len(plan.invited)},
    )
    if queued:
        ops.enqueue_event(session, SEND_EVENT, {"ptm_cancellations": queued})
    return result


__all__ = ["PURPOSE", "preview", "send"]
