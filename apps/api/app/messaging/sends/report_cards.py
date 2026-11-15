"""\"The report card is ready\" WhatsApp messages for an approved batch (FR-PUB-024; ADR-0046
amendment of 2026-11-15, lead; PO to confirm).

- **Who.** ``report_card.share`` in the batch's section (the principal and the office everywhere,
  the class teacher in their sections; 404 otherwise). Only the current cards of an approved
  batch, only while the school's report card link switch is on (409 ``links_off`` /
  ``not_approved``). Each student's guardians opted in for notices, with a mobile number and
  the opt-in for that number, get one message about that child.
- **Once per card.** The dedupe key is ``rc:g<generation>``: a guardian gets each approved card
  once; after the cards are generated again and approved, the new card can be sent again.
- **Preview, then send.** The preview counts students, guardians and messages, who is left out
  by reason and the estimated Meta cost; no names. Its token is a digest of who gets what; the
  send recomputes it (409 ``preview_stale``).
- **The message.** Template ``report_card`` (utility, notices opt-ins): the school, the child's
  first name and the term; the URL button carries the card's parent link, issued by the sender
  just before the message goes (``LINKS``). The sender skips a message whose card is no longer
  approved, current or shareable (``report_card_withdrawn``) and issues no link for it. Quiet
  hours, the daily cap, the account pause and D31 apply as for every message.
- **Audit.** ``messaging.report_cards.sent`` with counts; ``messaging.message.queued`` per
  message. Logs carry counts only.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Final

from sqlalchemy.orm import Session

from app.academics import service as academics
from app.authz.context import UserContext
from app.messaging import repository as mrepo
from app.messaging import service as messaging
from app.messaging.config import load_config
from app.messaging.sends import repository as repo
from app.messaging.sends.report_card_schemas import (
    ReportCardMessagesConfirmIn,
    ReportCardMessagesOut,
    ReportCardMessagesPreviewOut,
)
from app.messaging.sends.service import (
    SEND_EVENT,
    PreviewStale,
    SendingBlocked,
    _cost,
    _guardian_reason,
)
from app.ops import service as ops
from app.students import service as students
from app.tenancy import service as tenancy

PURPOSE: Final = "report_card"
SOURCE_TYPE: Final = "report_card"
TOKEN_PREFIX: Final = "rc_"  # noqa: S105 - a preview digest prefix, not a secret
_DEDUPE_PREFIX: Final = "rc:g"


def dedupe_key(generation: int) -> str:
    """``rc:g<generation>``: one message per card generation and guardian."""
    return f"{_DEDUPE_PREFIX}{generation}"


def generation_of(key: str) -> int | None:
    """The card generation a message's dedupe key names (``None`` when it is not one)."""
    if not key.startswith(_DEDUPE_PREFIX):
        return None
    rest = key[len(_DEDUPE_PREFIX) :]
    return int(rest) if rest.isdigit() else None


@dataclass
class _Plan:
    audience: academics.ReportCardShareAudience
    day: dt.date
    items: list[tuple[uuid.UUID, uuid.UUID, uuid.UUID]] = field(default_factory=list)
    skipped_students: Counter[str] = field(default_factory=Counter)
    skipped_guardians: Counter[str] = field(default_factory=Counter)

    def token(self) -> str:
        parts = [str(self.audience.batch_id), str(self.audience.generation)]
        parts += sorted(f"{c}:{g}" for c, _, g in self.items)
        parts += [f"s.{k}={v}" for k, v in sorted(self.skipped_students.items())]
        parts += [f"g.{k}={v}" for k, v in sorted(self.skipped_guardians.items())]
        return TOKEN_PREFIX + hashlib.sha256("|".join(parts).encode()).hexdigest()[:40]

    @property
    def students(self) -> int:
        return len({s for _, s, _ in self.items})


def _plan(session: Session, ctx: UserContext, batch_id: uuid.UUID) -> _Plan:
    audience = academics.report_card_share_audience(session, ctx, batch_id)
    plan = _Plan(audience=audience, day=messaging.ist_today(session))
    if audience.blocked_reason is not None:
        return plan
    student_ids = sorted({s for _, s in audience.cards})
    briefs = students.guardians_of_students(session, student_ids)
    by_student: dict[uuid.UUID, dict[uuid.UUID, bool]] = defaultdict(dict)
    for brief in briefs:
        by_student[brief.student_id][brief.guardian_id] = brief.has_phone
    names = students.first_names(session, student_ids)
    current = mrepo.current_optins(session, sorted({b.guardian_id for b in briefs}))
    already = repo.queued_pairs(
        session, PURPOSE, [c for c, _ in audience.cards], dedupe_key(audience.generation)
    )
    for card_id, student_id in audience.cards:
        guardians = by_student.get(student_id, {})
        if not guardians or student_id not in names:
            plan.skipped_students["no_guardian"] += 1
            continue
        for guardian_id, has_phone in sorted(guardians.items()):
            reason = (
                "already_sent"
                if (card_id, guardian_id) in already
                else _guardian_reason(
                    session, guardian_id, has_phone, current.get((guardian_id, "notices"))
                )
            )
            if reason is not None:
                plan.skipped_guardians[reason] += 1
                continue
            plan.items.append((card_id, student_id, guardian_id))
    return plan


def _blocked(session: Session, plan: _Plan) -> str | None:
    return plan.audience.blocked_reason or messaging.account_block(session, PURPOSE)


def preview(
    session: Session, ctx: UserContext, batch_id: uuid.UUID
) -> ReportCardMessagesPreviewOut:
    """Who would get "the report card is ready" for the batch, who is left out and why, and the
    estimated Meta cost (``report_card.share`` in scope). Nothing is sent or stored. 404 for a
    batch outside the caller's sections."""
    messaging.ensure_available()
    plan = _plan(session, ctx, batch_id)
    cfg = load_config().cost
    return ReportCardMessagesPreviewOut(
        preview_token=plan.token(),
        cards=len(plan.audience.cards),
        students=plan.students,
        guardians=len({g for _, _, g in plan.items}),
        recipients=len(plan.items),
        skipped_students=dict(plan.skipped_students),
        skipped_guardians=dict(plan.skipped_guardians),
        estimated_cost_inr=_cost(len(plan.items)),
        utility_rate_inr=str(cfg.utility_rate_inr),
        gst_percent=str(cfg.gst_percent),
        blocked_reason=_blocked(session, plan),
    )


def send(
    session: Session, ctx: UserContext, batch_id: uuid.UUID, data: ReportCardMessagesConfirmIn
) -> ReportCardMessagesOut:
    """Queue the previewed messages (``report_card.share`` in scope; ``Idempotency-Key``): one
    per card and opted-in guardian, once per card generation (dedupe ``rc:g<generation>``),
    sent outside quiet hours within the daily cap. Errors: 409 ``links_off``, ``not_approved``,
    ``preview_stale`` and the messaging blocks (``messaging_not_connected``,
    ``messaging_paused``, ``template_not_approved``, ``template_paused``,
    ``messaging_currency_not_inr``). Audit ``messaging.report_cards.sent`` (counts)."""
    messaging.ensure_available()
    plan = _plan(session, ctx, batch_id)
    if plan.audience.blocked_reason is not None:
        raise academics.ReportCardShareBlocked(plan.audience.blocked_reason)
    blocked = messaging.account_block(session, PURPOSE)
    if blocked is not None:
        raise SendingBlocked(blocked)
    if plan.token() != data.preview_token:
        raise PreviewStale("Who would get a message has changed. Preview again.")
    names = students.first_names(session, sorted({s for _, s, _ in plan.items}))
    school = tenancy.school_display_name(session)
    key = dedupe_key(plan.audience.generation)
    queued = 0
    for card_id, student_id, guardian_id in plan.items:
        out = messaging.queue_message(
            session,
            purpose=PURPOSE,
            guardian_id=guardian_id,
            student_id=student_id,
            source_type=SOURCE_TYPE,
            source_id=card_id,
            dedupe_key=key,
            variables={
                "school_name": school,
                "child_first_name": names[student_id],
                "period": plan.audience.period_name,
            },
            created_by=ctx.user_id,
        )
        queued += int(out is not None)
    result = ReportCardMessagesOut(
        students=plan.students,
        recipients=len(plan.items),
        queued=queued,
        skipped_students=dict(plan.skipped_students),
        skipped_guardians=dict(plan.skipped_guardians),
    )
    messaging.record_audit(
        session,
        action="messaging.report_cards.sent",
        resource_type="report_card_batch",
        resource_id=plan.audience.batch_id,
        summary={
            **result.model_dump(),
            "section_id": plan.audience.section_id,
            "generation": plan.audience.generation,
        },
    )
    if queued:
        ops.enqueue_event(session, SEND_EVENT, {"report_cards": queued})
    return result


def card_live(session: Session, card_id: uuid.UUID, key: str) -> bool:
    """For the sender: the message's card is still approved, of the generation it was queued
    for, and shareable."""
    generation = generation_of(key)
    return generation is not None and academics.report_card_shareable(session, card_id, generation)


__all__ = ["PURPOSE", "card_live", "dedupe_key", "generation_of", "preview", "send"]
