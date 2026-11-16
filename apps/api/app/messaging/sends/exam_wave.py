"""The fee reminder wave before an exam (FR-FEE-152..157; lead decision D89, PO to confirm).

- **Who (FR-FEE-152).** The students of the exam's dues picture (``fees.service.
  exam_wave_students``: the exam's sections, the caller's ``finance.read``) with an overdue
  amount **this year** at least the school's minimum reminder amount. Earlier-year dues are never
  in it (FM-01, FR-FEE-035) and students who left are left out (FR-FEE-034). Each student's
  guardians opted in for fee messages, with a mobile number and the opt-in for that number,
  get one message about that student (the parent dues page is per child, ADR-0046).
- **One wave per exam per family (FR-FEE-154).** The dedupe key is ``be:<exam key>``; a family
  (students sharing a guardian) that any earlier wave for the same exam reached is left out
  as a whole (``family_already_reminded``), so a second wave reaches only families not reached
  yet. A repeated request with the same ``Idempotency-Key`` answers the first result.
- **Preview, then send (FR-FEE-155).** The preview counts students, families, guardians and
  messages, who is left out by reason and the estimated Meta cost; no names. Its token is a
  digest of who gets what; the send recomputes it (409 ``preview_stale``).
- **The message (FR-FEE-153).** Template ``exam_fee_reminder`` (utility, fee opt-ins): the
  amount due this year, the child's first name and today's date, and the words "It is not a
  condition for the exam, and your child will sit the exam as usual". Quiet hours, the daily
  cap, the account pause and D31 apply as for every message (the sender).
- **Fee reminder pauses (FR-FEE-252; FM-09).** A student with a fee account whose reminders are
  paused today (the follow-up log) is left out and counted as ``reminders_paused``.
- **Information only (FR-FEE-148).** No score, rank or prediction about a family (invariant
  14); the wave never touches hall tickets, marks, report cards or TCs.
- **Audit (FR-FEE-156).** ``messaging.exam_fee_reminders.sent`` with counts and the exam kind;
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
from app.core.errors import ValidationFailed
from app.fees import service as fees
from app.messaging import repository as mrepo
from app.messaging import service as messaging
from app.messaging.config import load_config
from app.messaging.sends import repository as repo
from app.messaging.sends import rules
from app.messaging.sends.exam_wave_schemas import (
    ExamWaveConfirmIn,
    ExamWaveEarlierOut,
    ExamWaveIn,
    ExamWaveOut,
    ExamWavePreviewOut,
)
from app.messaging.sends.service import (
    SEND_EVENT,
    PreviewStale,
    SendingBlocked,
    _cost,
    _error,
    _guardian_reason,
)
from app.ops import service as ops
from app.students import service as students
from app.tenancy import service as tenancy

PURPOSE: Final = "exam_fee_reminder"
TOKEN_PREFIX: Final = "ew_"  # noqa: S105 - a preview digest prefix, not a secret


def dedupe_key(exam_key: str) -> str:
    """``be:<exam key>``: one message per student, guardian and exam."""
    return f"be:{exam_key}"


@dataclass
class _Plan:
    exam_key: str
    exam_label: str
    day: dt.date
    with_dues: int = 0
    families_with_dues: int = 0
    items: list[tuple[fees.ExamWaveStudent, uuid.UUID]] = field(default_factory=list)
    skipped_students: Counter[str] = field(default_factory=Counter)
    skipped_guardians: Counter[str] = field(default_factory=Counter)
    earlier: ExamWaveEarlierOut | None = None

    def token(self) -> str:
        parts = [self.day.isoformat(), self.exam_key]
        parts += sorted(f"{s.student_id}:{g}:{s.overdue}" for s, g in self.items)
        parts += [f"s.{k}={v}" for k, v in sorted(self.skipped_students.items())]
        parts += [f"g.{k}={v}" for k, v in sorted(self.skipped_guardians.items())]
        return TOKEN_PREFIX + hashlib.sha256("|".join(parts).encode()).hexdigest()[:40]

    @property
    def families(self) -> int:
        return len({s.family for s, _ in self.items})

    @property
    def students(self) -> int:
        return len({s.student_id for s, _ in self.items})


def _earlier(
    session: Session, key: str, family_of: dict[uuid.UUID, uuid.UUID]
) -> tuple[ExamWaveEarlierOut, set[uuid.UUID], set[uuid.UUID]]:
    """What earlier waves for the exam reached, and the students and guardians they reached."""
    rows = repo.exam_wave_messages(session, dedupe_key(key))
    reached_students = {s for s, _, _ in rows if s is not None}
    reached_guardians = {g for _, g, _ in rows if g is not None}
    reached_families = {family_of.get(s, s) for s in reached_students}
    out = ExamWaveEarlierOut(
        families=len(reached_families),
        messages=len(rows),
        last_queued_at=max((q for _, _, q in rows), default=None),
    )
    return out, reached_students, reached_guardians


def _plan(session: Session, ctx: UserContext, data: ExamWaveIn) -> _Plan:
    audience = fees.exam_wave_students(session, ctx, data.exam, data.section_ids)
    owing = [s for s in audience.students if s.overdue > 0 and s.account_id is not None]
    if len(owing) > load_config().broadcasts.max_reminder_accounts:
        raise ValidationFailed([_error("section_ids", "too_many")])
    plan = _Plan(
        exam_key=audience.exam.key,
        exam_label=audience.exam.label,
        day=messaging.ist_today(session),
        with_dues=len(owing),
        families_with_dues=len({s.family for s in owing}),
    )
    student_ids = sorted({s.student_id for s in owing})
    briefs = students.guardians_of_students(session, student_ids)
    by_student: dict[uuid.UUID, dict[uuid.UUID, bool]] = defaultdict(dict)
    for brief in briefs:
        by_student[brief.student_id][brief.guardian_id] = brief.has_phone
    # A family is reached when any of its students, or any of its guardians, got a message.
    family_of = {s.student_id: s.family for s in audience.students}
    family_guardians: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    for s in owing:
        family_guardians[s.family] |= set(by_student.get(s.student_id, {}))
    plan.earlier, done_students, done_guardians = _earlier(session, plan.exam_key, family_of)
    done = {family_of[s] for s in done_students if s in family_of}
    done |= {f for f, gs in family_guardians.items() if gs & done_guardians}
    names = students.first_names(session, student_ids)
    current = mrepo.current_optins(session, sorted({b.guardian_id for b in briefs}))
    # FM-09 (FR-FEE-252): a student with any fee account paused today is left out.
    paused = fees.reminders_paused_on(session, plan.day)
    for s in owing:
        if not s.live:
            plan.skipped_students["left_school"] += 1
            continue
        if s.overdue < audience.minimum:
            plan.skipped_students["below_minimum"] += 1
            continue
        if s.student_id in paused.student_ids or s.account_id in paused.account_ids:
            plan.skipped_students[fees.FOLLOWUP_PAUSED_REASON] += 1
            continue
        if s.family in done:
            plan.skipped_students["family_already_reminded"] += 1
            continue
        guardians = by_student.get(s.student_id, {})
        if not guardians or s.student_id not in names:
            plan.skipped_students["no_guardian"] += 1
            continue
        for guardian_id, has_phone in sorted(guardians.items()):
            reason = _guardian_reason(
                session, guardian_id, has_phone, current.get((guardian_id, "fees"))
            )
            if reason is not None:
                plan.skipped_guardians[reason] += 1
                continue
            plan.items.append((s, guardian_id))
    return plan


def _counts(plan: _Plan, queued: int) -> ExamWaveOut:
    return ExamWaveOut(
        families=plan.families,
        students=plan.students,
        recipients=len(plan.items),
        queued=queued,
        skipped_students=dict(plan.skipped_students),
        skipped_guardians=dict(plan.skipped_guardians),
    )


def preview(session: Session, ctx: UserContext, data: ExamWaveIn) -> ExamWavePreviewOut:
    """Who would get the reminder before the exam, who is left out and why, what earlier waves
    for it reached, and the estimated Meta cost (FR-FEE-155; ``message.send`` and
    ``finance.read``, school-wide). Nothing is sent or stored. Errors: 403 without
    ``finance.read``; 404 exam (or fees off); 422 ``section_ids``."""
    messaging.ensure_available()
    plan = _plan(session, ctx, data)
    cfg = load_config().cost
    assert plan.earlier is not None  # noqa: S101 - set by _plan
    return ExamWavePreviewOut(
        preview_token=plan.token(),
        exam_key=plan.exam_key,
        exam_label=plan.exam_label,
        students_with_dues=plan.with_dues,
        families_with_dues=plan.families_with_dues,
        families=plan.families,
        students=plan.students,
        guardians=len({g for _, g in plan.items}),
        recipients=len(plan.items),
        skipped_students=dict(plan.skipped_students),
        skipped_guardians=dict(plan.skipped_guardians),
        earlier=plan.earlier,
        estimated_cost_inr=_cost(len(plan.items)),
        utility_rate_inr=str(cfg.utility_rate_inr),
        gst_percent=str(cfg.gst_percent),
        blocked_reason=messaging.account_block(session, PURPOSE),
    )


def send(session: Session, ctx: UserContext, data: ExamWaveConfirmIn) -> ExamWaveOut:
    """Queue the previewed wave (FR-FEE-152..156; ``message.send`` and ``finance.read``;
    ``Idempotency-Key``): one ``exam_fee_reminder`` per student and opted-in guardian, once per
    exam (dedupe key ``be:<exam key>``), sent outside quiet hours within the daily cap. Errors:
    409 ``preview_stale`` and the blocking reasons (``messaging_not_connected``,
    ``messaging_paused``, ``template_not_approved``, ``template_paused``,
    ``messaging_currency_not_inr``). Audit ``messaging.exam_fee_reminders.sent`` (counts)."""
    messaging.ensure_available()
    plan = _plan(session, ctx, data)  # checks finance.read first (403)
    blocked = messaging.account_block(session, PURPOSE)
    if blocked is not None:
        raise SendingBlocked(blocked)
    if plan.token() != data.preview_token:
        raise PreviewStale("Who would get a reminder has changed. Preview again.")
    names = students.first_names(session, sorted({s.student_id for s, _ in plan.items}))
    school = tenancy.school_display_name(session)
    key = dedupe_key(plan.exam_key)
    queued = 0
    for student, guardian_id in plan.items:
        assert student.account_id is not None  # noqa: S101 - owing students only
        out = messaging.queue_message(
            session,
            purpose=PURPOSE,
            guardian_id=guardian_id,
            student_id=student.student_id,
            source_type="fee_account",
            source_id=student.account_id,
            dedupe_key=key,
            variables={
                "school_name": school,
                "amount": rules.parent_amount(student.overdue),
                "child_first_name": names[student.student_id],
                "date": rules.parent_date(plan.day),
            },
            created_by=ctx.user_id,
        )
        queued += int(out is not None)
    out_counts = _counts(plan, queued)
    messaging.record_audit(
        session,
        action="messaging.exam_fee_reminders.sent",
        resource_type="exam_fee_reminders",
        resource_id=None,
        summary={
            **out_counts.model_dump(),
            "exam_kind": plan.exam_key.split(":", 1)[0],
            "sections": len(data.section_ids) if data.section_ids else None,
        },
    )
    if queued:
        ops.enqueue_event(session, SEND_EVENT, {"exam_fee_reminders": queued})
    return out_counts


__all__ = ["PURPOSE", "dedupe_key", "preview", "send"]
