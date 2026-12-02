"""Data-principal access report and erasure for WhatsApp messaging (R3-1A; FR-DPDP-009,
FR-DPDP-012..014, ADR-0048 decisions 6 and 8, PRV-031, PRV-032; ADR-0043).

**Report.** For a guardian: their opt-in decisions (category, decision, date, how it was given),
the messages sent to them (template, date and time, status) and how many replies of each kind
(join, STOP, other) came from their current number. For a student: the messages sent about
them. Never the message variables, phone blind indexes, provider ids, link handles or who
recorded a decision.

**Erasure.** ``message_optins`` (guardian): ``msg.optins`` is append-only evidence for the app
role (no DELETE grant; the rows are deleted with the guardian), so every category the guardian
is opted in to gets an opt-out decision recorded by the signed-in staff member
(``staff_recorded_stop``), audited ``messaging.optin.recorded`` like any opt-out, and their open
parent links are revoked (FR-MSG-010). ``messages`` (guardian or student): the encrypted
variables of their messages are erased now, as the 180-day retention job would; the message
rows (template, status, dates) stay as evidence until their 13-month retention.
``message_replies`` (guardian or student; FP-09, FR-MSG-073): their quick replies to absence
messages are deleted; tasks they created stay (the school's own to-dos). Counts cover only rows
that change.

**Legal holds** (ADR-0059, D107): while a student is under a hold, a guardian's erasure keeps the
messages and replies about that student (counted as ``held``) and erases the rest.

**Join slips** (F14, lead decision D101, PO to confirm): ``msg.join_codes`` holds one printed
code per guardian (only its SHA-256), so it is about that guardian (record class
``message_join_codes``). The report shows when each slip was printed, its categories, until when
it was valid and when it was used (never the code or its hash); erasure deletes every code
printed for the guardian (the opt-in decisions it led to are their own class).
"""

from __future__ import annotations

import uuid
from collections.abc import Collection, Mapping
from typing import Any, Final, TypedDict

from sqlalchemy.orm import Session

from app.audit import service as audit
from app.core import holds
from app.core.ids import new_id
from app.core.logging import get_context
from app.core.report_format import IST, cap_rows, fmt_count, fmt_date, fmt_datetime, humanise
from app.core.subjects import MAX_SECTION_ROWS, ErasureOutcome, ReportSection, Subject
from app.identity import service as identity
from app.messaging import replies as reply_store
from app.messaging import repository as repo
from app.messaging.config import OPTIN_CATEGORIES, load_config
from app.messaging.contacts import repository as contact_repo
from app.messaging.models import Message
from app.public import service as public
from app.students import crypto
from app.students import service as students

MESSAGES_CLASS: Final = "messages"
OPTINS_CLASS: Final = "message_optins"
INBOUND_CLASS: Final = "message_inbound"
CONTACT_CLASS: Final = "contact_changes"
CONTACT_COLUMNS: Final = ("Slip printed on", "Status", "Request sent on")
REPLIES_CLASS: Final = "message_replies"
JOIN_CLASS: Final = "message_join_codes"
JOIN_COLUMNS: Final = ("Printed on", "Categories", "Valid until", "Used on")
REPLY_COLUMNS: Final = ("Absence date", "Answer", "Answered on")
_REPLIES: Final = {
    "on_leave": "On leave, the school knows (the school checks)",
    "call_me": "Please call me",
}
REASON: Final = "privacy_request"
OPTOUT_METHOD: Final = "staff_recorded_stop"
MESSAGE_COLUMNS: Final = ("Message", "Queued on", "Status")
OPTIN_COLUMNS: Final = ("Category", "Decision", "Decided on", "How")
INBOUND_COLUMNS: Final = ("Kind of message", "Count")
_METHODS: Final = {
    "whatsapp_join": "Join message on WhatsApp",
    "signed_form": "Signed form",
    "in_person": "In person at the school",
    "whatsapp_stop": "STOP sent on WhatsApp",
    "staff_recorded_stop": "Opt-out recorded by the school",
}
_INBOUND: Final = {"join": "Join message", "stop": "STOP", "other": "Other reply"}
_NO_ACTOR_STEP: Final = (
    "Record an opt-out for each WhatsApp category on the guardian's messaging page "
    "(no signed-in staff member was available to record it)."
)


def _request_id() -> str | None:
    value = get_context().get("request_id")
    return value if isinstance(value, str) else None


def _audit(
    session: Session,
    action: str,
    resource_type: str,
    resource_id: uuid.UUID,
    summary: Mapping[str, Any],
) -> None:
    audit.record(
        session,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        summary=summary,
        request_id=_request_id(),
    )


# --- report ---------------------------------------------------------------------------------------


def _message_label(row: Message) -> str:
    return humanise(row.template_key or row.purpose)


def _messages(
    session: Session,
    *,
    guardian_id: uuid.UUID | None = None,
    student_id: uuid.UUID | None = None,
) -> ReportSection | None:
    found, total = repo.messages_about(
        session, guardian_id=guardian_id, student_id=student_id, limit=MAX_SECTION_ROWS
    )
    if total == 0:
        return None
    rows = [(_message_label(m), fmt_datetime(m.queued_at), humanise(m.status)) for m in found]
    kept, note = cap_rows(rows, total)
    return ReportSection(
        class_key=MESSAGES_CLASS,
        title="WhatsApp messages sent to you" if guardian_id else "WhatsApp messages about you",
        columns=MESSAGE_COLUMNS,
        rows=tuple(kept),
        note=note,
    )


def _optins(session: Session, guardian_id: uuid.UUID) -> ReportSection | None:
    history = repo.optin_history(session, guardian_id)  # newest first
    if not history:
        return None
    rows = [
        (
            humanise(r.category),
            humanise(r.status),
            fmt_date(r.decided_on),
            _METHODS.get(r.method, humanise(r.method)),
        )
        for r in history
    ]
    kept, note = cap_rows(rows)
    return ReportSection(
        class_key=OPTINS_CLASS,
        title="WhatsApp opt-ins",
        columns=OPTIN_COLUMNS,
        rows=tuple(kept),
        note=note,
    )


def _inbound(session: Session, guardian_id: uuid.UUID) -> ReportSection | None:
    try:
        phone = students.guardian_phone_index(session, guardian_id)
    except crypto.KeyMaterialMissing:
        return None
    if phone is None:
        return None
    counts = repo.inbound_kind_counts(session, phone.digest)
    if not counts:
        return None
    rows = tuple(
        (_INBOUND.get(kind, humanise(kind)), fmt_count(n)) for kind, n in sorted(counts.items())
    )
    return ReportSection(
        class_key=INBOUND_CLASS,
        title="WhatsApp messages received from your number",
        columns=INBOUND_COLUMNS,
        rows=rows,
        note="Only the kind and time of a message are kept, never its text.",
    )


def _contact_changes(session: Session, guardian_id: uuid.UUID) -> ReportSection | None:
    found = contact_repo.of_guardian(session, guardian_id)
    if not found:
        return None
    rows = [
        (
            fmt_date(r.created_at.astimezone(IST).date()),
            humanise(r.status),
            fmt_date(r.requested_at.astimezone(IST).date()) if r.requested_at else "",
        )
        for r in found
    ]
    kept, note = cap_rows(rows)
    return ReportSection(
        class_key=CONTACT_CLASS,
        title="Requests to change your WhatsApp number",
        columns=CONTACT_COLUMNS,
        rows=tuple(kept),
        note=note or "Only the last four digits of a number are shown.",
    )


def _replies(
    session: Session, *, guardian_id: uuid.UUID | None = None, student_id: uuid.UUID | None = None
) -> ReportSection | None:
    found = reply_store.replies_about(session, guardian_id=guardian_id, student_id=student_id)
    if not found:
        return None
    rows = [
        (
            fmt_date(r.absent_on),
            _REPLIES.get(r.reply_code, humanise(r.reply_code)),
            fmt_datetime(r.replied_at),
        )
        for r in found
    ]
    kept, note = cap_rows(rows)
    return ReportSection(
        class_key=REPLIES_CLASS,
        title="Answers to absence messages"
        if guardian_id
        else "Answers to absence messages about you",
        columns=REPLY_COLUMNS,
        rows=tuple(kept),
        note=note or "Only the button tapped is kept, never a typed message.",
    )


def _join_codes(session: Session, guardian_id: uuid.UUID) -> ReportSection | None:
    found = repo.join_codes_of_guardian(session, guardian_id, MAX_SECTION_ROWS + 1)
    if not found:
        return None
    rows = [
        (
            fmt_date(r.created_at.astimezone(IST).date()),
            ", ".join(humanise(c) for c in r.categories),
            fmt_date(r.expires_at.astimezone(IST).date()),
            fmt_date(r.used_at.astimezone(IST).date()) if r.used_at else "",
        )
        for r in found
    ]
    kept, note = cap_rows(rows)
    return ReportSection(
        class_key=JOIN_CLASS,
        title="WhatsApp join slips printed for you",
        columns=JOIN_COLUMNS,
        rows=tuple(kept),
        note=note or "The code on a slip is never kept, only a fingerprint of it.",
    )


def subject_report(session: Session, subject: Subject) -> list[ReportSection]:
    """Opt-ins, messages and reply kinds of a guardian; messages about a student; [] for staff
    members or when nothing is held."""
    if subject.kind == "guardian":
        sections = [
            _optins(session, subject.id),
            _messages(session, guardian_id=subject.id),
            _inbound(session, subject.id),
            _contact_changes(session, subject.id),
            _replies(session, guardian_id=subject.id),
            _join_codes(session, subject.id),
        ]
    elif subject.kind == "student":
        sections = [
            _messages(session, student_id=subject.id),
            _replies(session, student_id=subject.id),
        ]
    else:
        return []
    return [s for s in sections if s is not None]


# --- erasure --------------------------------------------------------------------------------------


def _actor(session: Session) -> tuple[uuid.UUID, uuid.UUID] | None:
    """(user, membership) of the signed-in staff member, else ``None``."""
    user_id = repo.current_user_id(session)
    if user_id is None:
        return None
    found = identity.members_for_users(session, [user_id]).get(user_id)
    return None if found is None else (user_id, found[0])


def _opt_out(session: Session, guardian_id: uuid.UUID, *, dry_run: bool) -> ErasureOutcome:
    current = repo.current_optins(session, [guardian_id])
    opted_in = [
        current[(guardian_id, c)]
        for c in OPTIN_CATEGORIES
        if (guardian_id, c) in current and current[(guardian_id, c)].status == "opted_in"
    ]
    if dry_run or not opted_in:
        return ErasureOutcome(class_key=OPTINS_CLASS, count=len(opted_in))
    actor = _actor(session)
    if actor is None:
        return ErasureOutcome(class_key=OPTINS_CLASS, count=0, manual_steps=(_NO_ACTOR_STEP,))
    user_id, membership_id = actor
    today = repo.now(session).astimezone(IST).date()
    wording = load_config().optin.wording_version
    for previous in opted_in:
        row = repo.insert_optin(
            session,
            id=new_id(),
            guardian_id=guardian_id,
            category=previous.category,
            seq=previous.seq + 1,
            status="opted_out",
            method=OPTOUT_METHOD,
            wording_version=wording,
            decided_on=today,
            evidence_document_id=None,
            phone_bidx=None,
            phone_key_version=None,
            recorded_by=user_id,
            recorded_by_membership=membership_id,
        )
        _audit(
            session,
            "messaging.optin.recorded",
            "guardian",
            guardian_id,
            {
                "optin_id": row.id,
                "category": previous.category,
                "status": "opted_out",
                "method": OPTOUT_METHOD,
                "previous_status": previous.status,
                "has_evidence": False,
                "evidence_document_id": None,
                "reason": REASON,
            },
        )
    # FR-MSG-010 / FR-PUB-007: links sent to this guardian stop working with the opt-out.
    public.revoke_for_guardian(session, guardian_id, reason="opted_out")
    return ErasureOutcome(class_key=OPTINS_CLASS, count=len(opted_in))


class _About(TypedDict, total=False):
    guardian_id: uuid.UUID
    student_id: uuid.UUID


def _held_students(session: Session, class_key: str) -> frozenset[uuid.UUID]:
    """Students under a legal hold (ADR-0059): a guardian's erasure keeps the rows about them.
    (A hold on the whole class never gets here: the erasure plan does not offer the class.)"""
    return holds.check(session, job="privacy.erasure", record_class=class_key).student_ids


def _erase_vars(session: Session, subject: Subject, *, dry_run: bool) -> ErasureOutcome:
    about: _About = (
        {"guardian_id": subject.id} if subject.kind == "guardian" else {"student_id": subject.id}
    )
    keep = _held_students(session, MESSAGES_CLASS)
    count = repo.count_vars_about(session, **about, keep_students=keep)
    held = repo.count_vars_about(session, **about) - count
    if dry_run:
        return ErasureOutcome(class_key=MESSAGES_CLASS, count=count, held=held)
    erased = repo.erase_vars_about(session, **about, keep_students=keep)
    if erased:
        _audit(
            session,
            "messaging.message_vars.erased",
            subject.kind,
            subject.id,
            {"messages": erased, "reason": REASON},
        )
    return ErasureOutcome(class_key=MESSAGES_CLASS, count=erased, held=held)


def _withdraw_contact_changes(
    session: Session, guardian_id: uuid.UUID, *, dry_run: bool
) -> ErasureOutcome:
    """FP-06: open change-of-number slips and requests stop working and a pending new number is
    erased; decided rows (dates, status, last four digits) stay until their retention."""
    open_rows = [
        r for r in contact_repo.of_guardian(session, guardian_id) if r.status in contact_repo.OPEN
    ]
    if dry_run or not open_rows:
        return ErasureOutcome(class_key=CONTACT_CLASS, count=len(open_rows))
    done = contact_repo.erase_pending_of(session, guardian_id)
    _audit(
        session,
        "messaging.contact_change.withdrawn",
        "guardian",
        guardian_id,
        {"count": done, "reason": REASON},
    )
    return ErasureOutcome(class_key=CONTACT_CLASS, count=done)


def _erase_replies(session: Session, subject: Subject, *, dry_run: bool) -> ErasureOutcome:
    about: _About = (
        {"guardian_id": subject.id} if subject.kind == "guardian" else {"student_id": subject.id}
    )
    keep = _held_students(session, REPLIES_CLASS)
    count = reply_store.count_about(session, **about, keep_students=keep)
    held = reply_store.count_about(session, **about) - count
    if dry_run:
        return ErasureOutcome(class_key=REPLIES_CLASS, count=count, held=held)
    erased = reply_store.erase_about(session, **about, keep_students=keep)
    if erased:
        _audit(
            session,
            "messaging.absence_replies.erased",
            subject.kind,
            subject.id,
            {"replies": erased, "reason": REASON},
        )
    return ErasureOutcome(class_key=REPLIES_CLASS, count=erased, held=held)


def _erase_join_codes(session: Session, guardian_id: uuid.UUID, *, dry_run: bool) -> ErasureOutcome:
    """D101: every join-slip code printed for the guardian is deleted (used or not)."""
    if dry_run:
        return ErasureOutcome(
            class_key=JOIN_CLASS, count=repo.count_join_codes_of_guardian(session, guardian_id)
        )
    erased = repo.delete_join_codes_of_guardian(session, guardian_id)
    if erased:
        _audit(
            session,
            "messaging.join_codes.erased",
            "guardian",
            guardian_id,
            {"codes": erased, "reason": REASON},
        )
    return ErasureOutcome(class_key=JOIN_CLASS, count=erased)


def erase_for_subject(
    session: Session, subject: Subject, class_keys: Collection[str], *, dry_run: bool
) -> list[ErasureOutcome]:
    """Guardian: opt out of every category (``message_optins``) and erase the variables of the
    messages sent to them (``messages``). Student: erase the variables of the messages about
    them. With ``dry_run`` only count. Runs in the caller's transaction."""
    if subject.kind not in ("guardian", "student"):
        return []
    keys = set(class_keys)
    out: list[ErasureOutcome] = []
    if subject.kind == "guardian" and OPTINS_CLASS in keys:
        out.append(_opt_out(session, subject.id, dry_run=dry_run))
    if MESSAGES_CLASS in keys:
        out.append(_erase_vars(session, subject, dry_run=dry_run))
    if subject.kind == "guardian" and CONTACT_CLASS in keys:
        out.append(_withdraw_contact_changes(session, subject.id, dry_run=dry_run))
    if REPLIES_CLASS in keys:
        out.append(_erase_replies(session, subject, dry_run=dry_run))
    if subject.kind == "guardian" and JOIN_CLASS in keys:
        out.append(_erase_join_codes(session, subject.id, dry_run=dry_run))
    return out


__all__ = ["erase_for_subject", "subject_report"]
