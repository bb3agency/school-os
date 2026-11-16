"""The optional WhatsApp message for attendance-shortage parent letters (FT-07;
FR-ATT-071..FR-ATT-075; lead defaults, PO to confirm).

- **Who (FR-ATT-071).** ``message.send`` school-wide (the route) and
  ``attendance_eligibility.read`` in the issue's section (``academics.service``; 404 otherwise).
  Only the issue's letters recorded as delivered by WhatsApp (``delivery: whatsapp``); handed or
  posted letters get no message. Each letter's student's guardians get one message each.
- **Opt-in and STOP (FR-ATT-072).** A guardian must be opted in for **attendance** messages on
  their current number; an inbound STOP is honoured (``opted_out``); quiet hours, the daily cap,
  the account pause and D31 apply in the sender as for every message.
- **Once (FR-ATT-073).** One message per letter and guardian (``messages_once``), and one per
  student, guardian and as-of date whatever the number of letters (dedupe key ``al:<as-of>``): a
  second preview shows them as ``already_sent`` and a second send queues nothing for them.
- **The message (FR-ATT-074).** Template ``attendance_letter`` (utility, attendance opt-ins):
  the school's name, the attendance % and the as-of date only (PRV-026: no name, no days, no
  board rule). No button.
- **Preview, then send (FR-ATT-075).** The preview counts letters, students, messages, who is
  left out by reason, the estimated Meta cost and shows the English text with the first letter's
  % and date; no names. The send recomputes the token (409 ``preview_stale``). Audit
  ``messaging.attendance_letters.sent`` on the issue (counts); ``messaging.message.queued`` per
  message. Logs carry counts only.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import re
import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Final

from sqlalchemy.orm import Session

from app.academics import service as academics
from app.authz.context import UserContext
from app.messaging import catalogue as cat
from app.messaging import repository as mrepo
from app.messaging import service as messaging
from app.messaging.config import load_config
from app.messaging.sends import repository as repo
from app.messaging.sends.attendance_letters_schemas import (
    AttendanceLetterMessagesConfirmIn,
    AttendanceLetterMessagesOut,
    AttendanceLetterMessagesPreviewOut,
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

PURPOSE: Final = "attendance_letter"
SOURCE_TYPE: Final = "attendance_letter"
OPTIN: Final = "attendance"
TOKEN_PREFIX: Final = "al_"  # noqa: S105 - a preview digest prefix, not a secret
_PLACEHOLDER: Final = re.compile(r"\{\{(\d+)\}\}")


def dedupe_key(as_of: dt.date) -> str:
    """``al:2026-11-13``: one message per student, guardian and as-of date."""
    return "al:" + as_of.isoformat()


@dataclass
class _Plan:
    audience: academics.AttendanceLetterAudience
    items: list[tuple[academics.AttendanceLetterMessage, uuid.UUID]] = field(default_factory=list)
    skipped_students: Counter[str] = field(default_factory=Counter)
    skipped_guardians: Counter[str] = field(default_factory=Counter)

    def token(self) -> str:
        parts = [str(self.audience.batch_id)]
        parts += sorted(f"{m.letter_id}:{g}" for m, g in self.items)
        parts += [f"s.{k}={v}" for k, v in sorted(self.skipped_students.items())]
        parts += [f"g.{k}={v}" for k, v in sorted(self.skipped_guardians.items())]
        return TOKEN_PREFIX + hashlib.sha256("|".join(parts).encode()).hexdigest()[:40]

    @property
    def students(self) -> int:
        return len({m.student_id for m, _ in self.items})


def _plan(session: Session, ctx: UserContext, batch_id: uuid.UUID) -> _Plan:
    audience = academics.attendance_letter_audience(session, ctx, batch_id)
    plan = _Plan(audience=audience)
    student_ids = sorted({m.student_id for m in audience.letters})
    briefs = students.guardians_of_students(session, student_ids)
    by_student: dict[uuid.UUID, dict[uuid.UUID, bool]] = defaultdict(dict)
    for brief in briefs:
        by_student[brief.student_id][brief.guardian_id] = brief.has_phone
    current = mrepo.current_optins(session, sorted({b.guardian_id for b in briefs}))
    already_letters = {
        (source, guardian)
        for key in {dedupe_key(m.as_of_on) for m in audience.letters}
        for source, guardian in repo.queued_pairs(
            session, PURPOSE, [m.letter_id for m in audience.letters], key
        )
    }
    already_students = {
        (key, student, guardian)
        for key in {dedupe_key(m.as_of_on) for m in audience.letters}
        for student, guardian in repo.student_guardian_pairs(session, PURPOSE, student_ids, key)
    }
    planned: set[tuple[str, uuid.UUID, uuid.UUID]] = set()
    for letter in audience.letters:
        guardians = by_student.get(letter.student_id, {})
        if not guardians:
            plan.skipped_students["no_guardian"] += 1
            continue
        key = dedupe_key(letter.as_of_on)
        for guardian_id, has_phone in sorted(guardians.items()):
            done = (letter.letter_id, guardian_id) in already_letters or (
                key,
                letter.student_id,
                guardian_id,
            ) in (already_students | planned)
            reason = (
                "already_sent"
                if done
                else _guardian_reason(
                    session, guardian_id, has_phone, current.get((guardian_id, OPTIN))
                )
            )
            if reason is not None:
                plan.skipped_guardians[reason] += 1
                continue
            planned.add((key, letter.student_id, guardian_id))
            plan.items.append((letter, guardian_id))
    return plan


def _example(school: str, letter: academics.AttendanceLetterMessage | None) -> str | None:
    if letter is None:
        return None
    values = [school, letter.percent, letter.as_of]
    body = cat.template(PURPOSE).en.body
    return _PLACEHOLDER.sub(lambda m: values[int(m.group(1)) - 1], body)


def preview(
    session: Session, ctx: UserContext, batch_id: uuid.UUID
) -> AttendanceLetterMessagesPreviewOut:
    """Who would get the attendance letter message, who is left out and why, the estimated Meta
    cost and the English text (``message.send`` and ``attendance_eligibility.read``). Nothing is
    sent or stored. 404 for an issue outside the caller's sections."""
    messaging.ensure_available()
    plan = _plan(session, ctx, batch_id)
    cfg = load_config().cost
    school = tenancy.school_display_name(session)[:60]
    first = plan.items[0][0] if plan.items else None
    return AttendanceLetterMessagesPreviewOut(
        preview_token=plan.token(),
        letters=len(plan.audience.letters),
        other_letters=plan.audience.other_letters,
        students=plan.students,
        recipients=len(plan.items),
        skipped_students=dict(plan.skipped_students),
        skipped_guardians=dict(plan.skipped_guardians),
        example_text=_example(school, first),
        estimated_cost_inr=_cost(len(plan.items)),
        utility_rate_inr=str(cfg.utility_rate_inr),
        gst_percent=str(cfg.gst_percent),
        blocked_reason=messaging.account_block(session, PURPOSE),
    )


def send(
    session: Session,
    ctx: UserContext,
    batch_id: uuid.UUID,
    data: AttendanceLetterMessagesConfirmIn,
) -> AttendanceLetterMessagesOut:
    """Queue the previewed messages (``message.send`` and ``attendance_eligibility.read``;
    ``Idempotency-Key``): one ``attendance_letter`` per WhatsApp letter and guardian opted in
    for attendance messages, once per student, guardian and as-of date, sent outside quiet hours
    within the daily cap. Errors: 409 ``preview_stale`` and the blocking reasons
    (``messaging_not_connected``, ``messaging_paused``, ``template_not_approved``,
    ``template_paused``, ``messaging_currency_not_inr``). Audit
    ``messaging.attendance_letters.sent`` (counts)."""
    messaging.ensure_available()
    plan = _plan(session, ctx, batch_id)
    blocked = messaging.account_block(session, PURPOSE)
    if blocked is not None:
        raise SendingBlocked(blocked)
    if plan.token() != data.preview_token:
        raise PreviewStale("Who would get a message has changed. Preview again.")
    school = tenancy.school_display_name(session)[:60]
    queued = 0
    for letter, guardian_id in plan.items:
        out = messaging.queue_message(
            session,
            purpose=PURPOSE,
            guardian_id=guardian_id,
            student_id=letter.student_id,
            source_type=SOURCE_TYPE,
            source_id=letter.letter_id,
            dedupe_key=dedupe_key(letter.as_of_on),
            variables={
                "school_name": school,
                "attendance_percent": letter.percent,
                "date": letter.as_of,
            },
            created_by=ctx.user_id,
        )
        queued += int(out is not None)
    result = AttendanceLetterMessagesOut(
        students=plan.students,
        recipients=len(plan.items),
        queued=queued,
        skipped_students=dict(plan.skipped_students),
        skipped_guardians=dict(plan.skipped_guardians),
    )
    messaging.record_audit(
        session,
        action="messaging.attendance_letters.sent",
        resource_type="attendance_letter_batch",
        resource_id=plan.audience.batch_id,
        summary={**result.model_dump(), "section_id": str(plan.audience.section_id)},
    )
    if queued:
        ops.enqueue_event(session, SEND_EVENT, {"attendance_letters": queued})
    return result


__all__ = ["PURPOSE", "dedupe_key", "preview", "send"]
