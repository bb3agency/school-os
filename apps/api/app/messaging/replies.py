"""Absence alert replies, structured, no inbox (FP-09; FR-MSG-066..073, FR-MSG-075; ADR-0043
amendment of 2026-11-15, Proposed pending privacy review; lead decision D88, PO to confirm).

With the school's switch on (``msg.settings.absence_replies_enabled``, default off) absence
alerts go out as ``absence_alert`` version 3 with two quick replies, "On leave, school knows" and
"Please call me" (:func:`sending_version`; version 2 without buttons otherwise, and while Meta has
not approved version 3 for the school). A tap comes back as a button message whose static payload
names the reply code; Meta's context id names the absence message it answers.

:func:`apply_reply` stores the code against that message (student, guardian, absence date and the
section of that day's mark) when the tap comes from the guardian the message went to, within
``reply_window_days`` of the absence. Never free text, never a health reason: a typed message keeps
getting the automatic reply and is not stored (FR-MSG-018). "Please call me" creates one task for
the section's class teacher (``circulars.create_parent_reply_task``). The class teacher sees the
replies next to the day's absences and on the early-warning flag (:func:`section_replies`,
:func:`student_replies`; ``attendance.read`` with the student scope).

Purpose limit (invariant 14): the code is used only to follow up the child's attendance. Logs and
audit summaries carry ids and codes only (invariant 5). Retention: record class
``message_replies``, 13 months (:func:`purge_expired`).
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Any, Final

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.academics import service as academics
from app.audit import service as audit
from app.authz.context import UserContext
from app.circulars import service as circulars
from app.core.errors import NotFound, ValidationFailed
from app.core.ids import new_id
from app.core.logging import get_logger
from app.identity import service as identity
from app.messaging import catalogue as cat
from app.messaging import eligibility as rules
from app.messaging import repository as repo
from app.messaging.config import REPLY_CODES, load_config
from app.messaging.models import AbsenceReply, Message, MessagingSettings
from app.messaging.schemas import AbsenceRepliesOut, AbsenceReplyOut
from app.messaging.sends.rules import parent_date
from app.students import service as students
from app.tenancy import service as tenancy

ATTENDANCE_READ: Final = "attendance.read"
PURPOSE: Final = "absence_alert"
TASK_TITLE: Final = "Call back a parent: absence reply"

log = get_logger(__name__)


# --- which version is sent ------------------------------------------------------------------------


def replies_on(row: MessagingSettings | None) -> bool:
    return bool(row is not None and row.absence_replies_enabled)


def template_ready(session: Session) -> bool:
    """Whether the English quick-reply version is approved and usable in the school's WABA."""
    account = repo.live_account(session)
    if account is None:
        return False
    version = load_config().absence_replies.template_version
    row = repo.template_for(session, account.id, PURPOSE, version, "en")
    state = (
        rules.TemplateState(row.status, row.provider_category, row.paused_by_sos) if row else None
    )
    return rules.template_usable(state)


def _approved_version(session: Session, template_key: str, current: int) -> int:
    """The current version, or an older one still in the catalogue while Meta has not approved
    the current one for this school (FR-FIT-089): a better text never stops the sending."""
    older = cat.catalogue().legacy.get(template_key, ())
    account = repo.live_account(session) if older else None
    if account is None:
        return current
    for version in (current, *sorted((t.version for t in older), reverse=True)):
        row = repo.template_for(session, account.id, template_key, version, "en")
        if row and rules.template_usable(
            rules.TemplateState(row.status, row.provider_category, row.paused_by_sos)
        ):
            return version
    return current


def sending_version(session: Session, template_key: str) -> int:
    """The catalogue version a new ``template_key`` message uses now (FR-MSG-067): for absence
    alerts the quick-reply version when the school turned replies on and Meta approved it,
    otherwise the version without buttons; every other template its current version."""
    current = cat.template(template_key).version
    if template_key != PURPOSE:
        return _approved_version(session, template_key, current)
    cfg = load_config().absence_replies
    if replies_on(repo.get_settings(session)) and template_ready(session):
        return cfg.template_version
    return cfg.fallback_version


def quick_reply_payloads(template_key: str, version: int | None) -> tuple[str, ...]:
    """The static payloads sent with a template's quick-reply buttons, in button order."""
    cfg = load_config().absence_replies
    return tuple(cfg.payload(code) for code in cat.template(template_key, version).quick_replies)


# --- inbound taps (worker) ----------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ReplyResult:
    """``stored``: the code was kept (confirm to the parent); otherwise ``outcome`` says why the
    tap was not stored and the caller answers it like any other message."""

    stored: bool
    outcome: str


def _absent_on(message: Message) -> dt.date | None:
    try:
        return dt.date.fromisoformat(message.dedupe_key)
    except ValueError:
        return None


def _section_label(session: Session, section_id: uuid.UUID) -> str | None:
    try:
        section = tenancy.get_section(session, section_id)
        klass = tenancy.get_class(session, section.class_id)
    except NotFound:
        return None
    return f"{klass.code}-{section.name}"


def _call_task(
    session: Session, reply: AbsenceReply, absent_on: dt.date, today: dt.date
) -> uuid.UUID | None:
    """The class teacher's task for a "Please call me" (FR-MSG-070), or ``None`` when the
    section has no class teacher. The title names no student; the details give the first name,
    section and date (the person who calls needs them)."""
    if reply.section_id is None:
        return None
    try:
        section = tenancy.get_section(session, reply.section_id)
    except NotFound:
        return None
    teacher = section.class_teacher_membership_id
    # FR-TEN-014 (D96): a class teacher whose membership ended counts as none.
    if teacher is None or not identity.is_active_member(session, teacher):
        return None
    name = students.first_names(session, [reply.student_id]).get(reply.student_id, "A student")
    label = _section_label(session, reply.section_id)
    where = f" ({label})" if label else ""
    details = (
        f"{name}{where} was absent on {parent_date(absent_on)}. The parent tapped "
        '"Please call me" on the absence message. Call from the school\'s phone; record what '
        "you learn on the student's early-warning flag if there is one."
    )
    due = today + dt.timedelta(days=load_config().absence_replies.call_me_task_due_days)
    return circulars.create_parent_reply_task(
        session,
        title=f"{TASK_TITLE} ({parent_date(absent_on)})",
        details=details,
        due_on=due,
        owner_membership_id=teacher,
    )


def apply_reply(  # noqa: PLR0911 - one return per outcome
    session: Session,
    payload: dict[str, Any],
    guardian_ids: Sequence[uuid.UUID],
    today: dt.date,
) -> ReplyResult:
    """Store one quick-reply tap (FR-MSG-068..070). Not stored (and answered like any other
    message) when the school's switch is off, the code or the answered message is unknown, the
    message is not a quick-reply absence alert, it went to another guardian than the number
    that tapped, or the absence is older than ``reply_window_days``. A repeat of the same code
    changes nothing; a different code replaces it. Audited ``messaging.absence_reply.recorded``
    (ids and code only)."""
    cfg = load_config().absence_replies
    code = payload.get("code")
    if code not in REPLY_CODES:
        return ReplyResult(False, "reply_unknown_code")
    if not replies_on(repo.get_settings(session)):
        return ReplyResult(False, "reply_switched_off")
    context = payload.get("context")
    message = repo.message_by_provider_id(session, context) if isinstance(context, str) else None
    if (
        message is None
        or message.purpose != PURPOSE
        or not cat.template(PURPOSE, message.template_version).quick_replies
        or message.student_id is None
        or message.guardian_id is None
    ):
        return ReplyResult(False, "reply_no_message")
    if message.guardian_id not in guardian_ids:
        return ReplyResult(False, "reply_other_number")
    absent_on = _absent_on(message)
    if absent_on is None or (today - absent_on).days > cfg.reply_window_days:
        return ReplyResult(False, "reply_too_late")
    now = repo.now(session)
    existing = session.scalars(
        select(AbsenceReply).where(AbsenceReply.message_id == message.id).with_for_update()
    ).first()
    if existing is not None and existing.reply_code == code:
        return ReplyResult(True, "absence_reply_repeat")
    if existing is None:
        section = academics.mark_sections(session, absent_on, [message.student_id])
        reply = AbsenceReply(
            id=new_id(),
            tenant_id=message.tenant_id,
            message_id=message.id,
            student_id=message.student_id,
            guardian_id=message.guardian_id,
            section_id=section.get(message.student_id),
            absent_on=absent_on,
            reply_code=code,
            first_replied_at=now,
            replied_at=now,
        )
        session.add(reply)
        session.flush()
    else:
        session.execute(
            update(AbsenceReply)
            .where(AbsenceReply.id == existing.id)
            .values(reply_code=code, replied_at=now, version=AbsenceReply.version + 1)
            .execution_options(synchronize_session=False)
        )
        session.refresh(existing)
        reply = existing
    if code == "call_me" and reply.task_id is None:
        task_id = _call_task(session, reply, absent_on, today)
        if task_id is not None:
            session.execute(
                update(AbsenceReply)
                .where(AbsenceReply.id == reply.id)
                .values(task_id=task_id)
                .execution_options(synchronize_session=False)
            )
            reply.task_id = task_id
    audit.record(
        session,
        action="messaging.absence_reply.recorded",
        resource_type="message",
        resource_id=message.id,
        summary={
            "reply_code": code,
            "student_id": message.student_id,
            "guardian_id": message.guardian_id,
            "task_id": reply.task_id,
            "changed": existing is not None,
        },
        actor_type="system",
    )
    return ReplyResult(True, "absence_reply")


# --- staff reads ---------------------------------------------------------------------------------


def _out(row: AbsenceReply) -> AbsenceReplyOut:
    return AbsenceReplyOut(
        student_id=row.student_id,
        absent_on=row.absent_on,
        reply_code=row.reply_code,
        replied_at=row.replied_at,
        task_id=row.task_id,
    )


def _error(field: str, code: str) -> dict[str, str]:
    return {"field": field, "code": code, "message_key": f"errors.{code}"}


def _check_range(date_from: dt.date, date_to: dt.date) -> None:
    if date_to < date_from:
        raise ValidationFailed([_error("date_to", "before_date_from")])
    if (date_to - date_from).days >= load_config().absence_replies.max_range_days:
        raise ValidationFailed([_error("date_to", "range_too_long")])


def section_replies(
    session: Session, ctx: UserContext, section_id: uuid.UUID, on_date: dt.date
) -> AbsenceRepliesOut:
    """Replies to the absence messages of ``on_date`` for the students of a section the caller
    reaches with ``attendance.read`` (FR-MSG-071). 404 for a section outside the scope."""
    try:
        section = tenancy.get_section(session, section_id)
    except NotFound:
        raise NotFound("Section not found") from None
    reach = set(
        students.list_students_in_scope(
            session, ctx, section_ids=[section_id], permissions=(ATTENDANCE_READ,)
        )
    )
    if not reach:
        grant = ctx.scope_for(ATTENDANCE_READ)
        if not (
            grant.school_wide
            or section_id in grant.section_ids
            or section.class_id in grant.class_ids
        ):
            raise NotFound("Section not found")
    rows = session.scalars(
        select(AbsenceReply)
        .where(AbsenceReply.section_id == section_id, AbsenceReply.absent_on == on_date)
        .order_by(AbsenceReply.student_id)
    ).all()
    return AbsenceRepliesOut(items=[_out(r) for r in rows if r.student_id in reach])


def student_replies(
    session: Session,
    ctx: UserContext,
    student_id: uuid.UUID,
    date_from: dt.date,
    date_to: dt.date,
) -> AbsenceRepliesOut:
    """One student's replies between two absence dates (FR-MSG-072: the 3-day absence flag
    shows them). ``attendance.read`` with the student in scope, else 404; at most
    ``max_range_days`` days (422 ``range_too_long``)."""
    _check_range(date_from, date_to)
    students.ensure_in_scope(session, ctx, student_id, ATTENDANCE_READ)
    rows = session.scalars(
        select(AbsenceReply)
        .where(
            AbsenceReply.student_id == student_id,
            AbsenceReply.absent_on >= date_from,
            AbsenceReply.absent_on <= date_to,
        )
        .order_by(AbsenceReply.absent_on, AbsenceReply.replied_at)
    ).all()
    return AbsenceRepliesOut(items=[_out(r) for r in rows])


# --- retention, subjects, offboarding ------------------------------------------------------------


def purge_expired(session: Session, before: dt.datetime, limit: int) -> int:
    """Delete up to ``limit`` replies last changed before ``before`` (record class
    ``message_replies``; the message's own purge removes the rest by cascade)."""
    ids = list(
        session.scalars(
            select(AbsenceReply.id).where(AbsenceReply.replied_at < before).limit(limit)
        )
    )
    if not ids:
        return 0
    result = session.execute(delete(AbsenceReply).where(AbsenceReply.id.in_(ids)))
    return int(getattr(result, "rowcount", 0) or 0)


def _about(*, guardian_id: uuid.UUID | None, student_id: uuid.UUID | None) -> Any:
    if guardian_id is not None:
        return AbsenceReply.guardian_id == guardian_id
    return AbsenceReply.student_id == student_id


def replies_about(
    session: Session, *, guardian_id: uuid.UUID | None = None, student_id: uuid.UUID | None = None
) -> list[AbsenceReply]:
    """A guardian's or a student's replies, newest absence first (access report)."""
    return list(
        session.scalars(
            select(AbsenceReply)
            .where(_about(guardian_id=guardian_id, student_id=student_id))
            .order_by(AbsenceReply.absent_on.desc(), AbsenceReply.replied_at.desc())
        )
    )


def count_about(
    session: Session,
    *,
    guardian_id: uuid.UUID | None = None,
    student_id: uuid.UUID | None = None,
    keep_students: Collection[uuid.UUID] = (),
) -> int:
    value: int = session.execute(
        select(func.count())
        .select_from(AbsenceReply)
        .where(
            _about(guardian_id=guardian_id, student_id=student_id),
            AbsenceReply.student_id.not_in(list(keep_students)),
        )
    ).scalar_one()
    return value


def erase_about(
    session: Session,
    *,
    guardian_id: uuid.UUID | None = None,
    student_id: uuid.UUID | None = None,
    keep_students: Collection[uuid.UUID] = (),
) -> int:
    """Delete a guardian's or a student's replies (erasure of ``message_replies``), keeping those
    about ``keep_students``; their tasks stay (the school's own to-dos)."""
    result = session.execute(
        delete(AbsenceReply).where(
            _about(guardian_id=guardian_id, student_id=student_id),
            AbsenceReply.student_id.not_in(list(keep_students)),
        )
    )
    return int(getattr(result, "rowcount", 0) or 0)


__all__ = [
    "ReplyResult",
    "apply_reply",
    "count_about",
    "erase_about",
    "purge_expired",
    "quick_reply_payloads",
    "replies_about",
    "replies_on",
    "section_replies",
    "sending_version",
    "student_replies",
    "template_ready",
]
