"""Contact update requests: staff side (FP-06; FR-MSG-076..085; ADR-0043 amendment of
2026-11-15, Proposed pending privacy review; lead decision D88, PO to confirm).

- **Switch (FR-MSG-076).** ``msg.settings.contact_changes_enabled``, off by default: no slip is
  printed (409 ``contact_changes_off``) and a JOIN with a change-of-number code is answered like
  any other message while it is off. Pending requests can still be decided.
- **Slip (FR-MSG-077, FR-MSG-078).** ``messaging.optin.record`` with the guardian's student in
  scope prints one A4 slip with a new single-use code (SHA-256 stored, ``code_days`` 14 days);
  an older unused slip of the guardian stops working (``superseded``). Audited.
- **Request (FR-MSG-079, FR-MSG-080).** :mod:`app.messaging.contacts.inbound` (worker).
- **Decision (FR-MSG-081, FR-MSG-082).** The office lists requests (both numbers as their last
  four digits) and approves or rejects one (``messaging.optin.record``; ``If-Match``). No second
  approver: the guardian's phone is C3 contact data, not an identity field (the ``changes``
  module's maker-checker covers identity fields only, invariant 6). Approving needs the
  guardian edit permission too (``student.update_nonidentity`` for every linked student,
  checked by :func:`app.students.service.change_guardian_phone`) and does in ONE transaction:
  the phone change (encrypted, blind index, ``guardian.updated``), the revocation of the
  guardian's open parent links, a ``whatsapp_join`` opt-in for each category of the slip bound
  to the new number (not after a later STOP), the request marked ``approved`` with its number
  erased, and the confirmation message queued (sent after commit by the worker).
- **Numbers to check (FR-MSG-084).** Guardians whose current number looks wrong from the
  delivery log (FP-01 data): the last message failed with a "not on WhatsApp" error, or the last
  ``check_after_failures`` finished messages all failed. ``message.read`` with scope; not
  audited (like the FP-01 lists).

Logs and audit summaries carry ids, codes and counts only (invariant 5).
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections import defaultdict
from collections.abc import Collection, Sequence
from typing import Final, cast

from sqlalchemy.orm import Session

from app.authz.context import UserContext
from app.core.errors import Conflict, NotFound, PreconditionFailed
from app.core.ids import new_id
from app.core.languages import parent_language
from app.core.logging import get_logger
from app.identity import service as identity
from app.messaging import number_stops
from app.messaging import repository as mrepo
from app.messaging import service as messaging
from app.messaging.config import OptinCategory, RejectReason, load_config
from app.messaging.contacts import inbound, slips
from app.messaging.contacts import repository as repo
from app.messaging.contacts.schemas import (
    CheckReason,
    ContactChangeOut,
    ContactChangePage,
    ContactChangeRejectIn,
    ContactChangeStatus,
    ContactStudentOut,
    NumbersToCheckOut,
    NumberToCheckOut,
)
from app.messaging.models import ContactChange, Message
from app.ops import service as ops
from app.students import crypto
from app.students import service as students
from app.tenancy import service as tenancy

RECORD: Final = messaging.RECORD
READ: Final = messaging.READ
SOURCE: Final = "whatsapp_contact_change"
CONFIRM_EVENT: Final = "messaging.contact_change.confirm"
CONFIRM_TASK: Final = "messaging.contact_change_confirm"

ops.register_outbox_route(CONFIRM_EVENT, CONFIRM_TASK)

log = get_logger(__name__)


class ContactChangesOff(Conflict):
    code = "contact_changes_off"


class NotPending(Conflict):
    code = "contact_change_not_pending"


class Stale(Conflict):
    code = "contact_change_stale"


# --- helpers ----------------------------------------------------------------------------------


def _status(row: ContactChange, now: dt.datetime) -> ContactChangeStatus:
    """The status as staff see it: an open row past its date is ``expired`` before the daily
    job writes it."""
    if row.status == "issued" and row.expires_at <= now:
        return "expired"
    if row.status == "pending" and row.decide_by is not None and row.decide_by <= now:
        return "expired"
    return cast(ContactChangeStatus, row.status)


def _guardians_in_reach(
    session: Session, ctx: UserContext, permission: str
) -> set[uuid.UUID] | None:
    """Guardians of the students the caller reaches with ``permission`` (``None`` = whole
    school)."""
    if ctx.scope_for(permission).school_wide:
        return None
    reach = students.list_students_in_scope(session, ctx, permissions=(permission,))
    return {g.guardian_id for g in students.guardians_of_students(session, reach)}


class _People:
    """Names of guardians and their students the reader may read (``students.summaries``)."""

    def __init__(self, session: Session, ctx: UserContext, guardian_ids: Collection[uuid.UUID]):
        self.linked: dict[uuid.UUID, list[uuid.UUID]] = {
            g: students.guardian_student_ids(session, g) for g in guardian_ids
        }
        every = {s for ids in self.linked.values() for s in ids}
        self.summaries = students.summaries(session, ctx, every)
        self.briefs = {
            b.guardian_id: b
            for b in students.guardians_of_students(session, list(self.summaries))
            if b.guardian_id in self.linked
        }

    def students_of(self, guardian_id: uuid.UUID) -> list[ContactStudentOut]:
        out = []
        for sid in self.linked.get(guardian_id, []):
            summary = self.summaries.get(sid)
            if summary is None:
                continue
            out.append(
                ContactStudentOut(
                    student_id=sid,
                    name=summary.display_name,
                    class_section=summary.class_section,
                )
            )
        return out

    def name(self, guardian_id: uuid.UUID) -> tuple[str | None, str | None]:
        brief = self.briefs.get(guardian_id)
        return (brief.full_name, brief.relationship) if brief is not None else (None, None)


def _number_on_record(session: Session, row: ContactChange) -> bool:
    if row.status != "pending" or row.new_phone_ciphertext is None:
        return False
    try:
        phone = inbound.decrypt_phone(session, row.id, bytes(row.new_phone_ciphertext))
    except crypto.KeyMaterialMissing:
        return False
    return bool(set(students.guardian_ids_by_phone(session, phone)) - {row.guardian_id})


def _outs(
    session: Session, ctx: UserContext, rows: Sequence[ContactChange]
) -> list[ContactChangeOut]:
    now = mrepo.now(session)
    people = _People(session, ctx, {r.guardian_id for r in rows})
    deciders = identity.member_display_names(
        session, {r.decided_by_membership for r in rows if r.decided_by_membership}
    )
    out: list[ContactChangeOut] = []
    for row in rows:
        name, relationship = people.name(row.guardian_id)
        status = _status(row, now)
        out.append(
            ContactChangeOut(
                id=row.id,
                guardian_id=row.guardian_id,
                guardian_name=name,
                relationship=relationship,
                students=people.students_of(row.guardian_id),
                categories=cast(list[OptinCategory], sorted(row.categories)),
                status=status,
                old_last4=row.old_last4,
                new_last4=row.new_last4,
                number_on_record=status == "pending" and _number_on_record(session, row),
                issued_at=row.created_at,
                expires_at=row.expires_at,
                requested_at=row.requested_at,
                decide_by=row.decide_by,
                decided_at=row.decided_at,
                decided_by_name=(
                    deciders.get(row.decided_by_membership) if row.decided_by_membership else None
                ),
                reject_reason=cast(RejectReason | None, row.reject_reason),
                version=row.version,
            )
        )
    return out


# --- slip (FR-MSG-077, FR-MSG-078) ------------------------------------------------------------


def slip(
    session: Session, ctx: UserContext, guardian_id: uuid.UUID, categories: Sequence[OptinCategory]
) -> str:
    """Print a change-of-number slip for one guardian (``messaging.optin.record``, the
    guardian's student in scope, else 404). 409 ``contact_changes_off``,
    ``messaging_not_connected``. A new code (``code_days``); the guardian's older unused slip
    stops working. Audit ``messaging.contact_change_slip.printed``."""
    messaging.ensure_available()
    reached = messaging._reach_guardian(session, ctx, guardian_id, (RECORD,))
    if not inbound.enabled(session):
        raise ContactChangesOff(
            "Change-of-number requests are off. Turn them on in School admin > WhatsApp first."
        )
    account = mrepo.live_account(session)
    if account is None or not account.display_phone:
        raise messaging.NotConnected("Connect WhatsApp before printing a change-of-number slip.")
    cfg = load_config().contact_changes
    now = mrepo.now(session)
    old = students.guardian_phone_index(session, guardian_id)
    superseded = repo.supersede_open(session, guardian_id, statuses=("issued",), keep=None)
    code = messaging._new_code()
    expires = now + dt.timedelta(days=cfg.code_days)
    wanted = sorted(set(categories))
    row = repo.insert(
        session,
        id=new_id(),
        guardian_id=guardian_id,
        code_hash=inbound.code_hash(code),
        categories=wanted,
        status="issued",
        expires_at=expires,
        old_phone_bidx=old.digest if old is not None else None,
        old_phone_key_version=old.key_version if old is not None else None,
        old_last4=old.last4 if old is not None else None,
        created_by=ctx.user_id,
    )
    names = students.summaries(session, ctx, reached)
    summary = next((names[s] for s in reached if s in names), None)
    language = parent_language(
        tenancy.parent_language(session), students.guardian_language(session, guardian_id)
    )
    page = slips.render(
        school_name=tenancy.school_display_name(session),
        whatsapp_number="".join(ch for ch in account.display_phone if ch.isdigit()),
        slip=slips.ContactSlip(
            language=language,
            student_name=(summary.display_name or "") if summary is not None else "",
            class_section=(summary.class_section or "") if summary is not None else "",
            code=code,
            old_last4=old.last4 if old is not None else None,
            valid_until=expires.astimezone(messaging.IST).date(),
        ),
    )
    messaging.record_audit(
        session,
        action="messaging.contact_change_slip.printed",
        resource_type="guardian",
        resource_id=guardian_id,
        summary={"change_id": row.id, "categories": wanted, "superseded": superseded},
    )
    return page


# --- list and decisions (FR-MSG-081, FR-MSG-082) ----------------------------------------------


def list_changes(
    session: Session, ctx: UserContext, status: ContactChangeStatus | None, limit: int
) -> ContactChangePage:
    """Slips and requests newest first (default: pending), within the caller's reach of
    ``messaging.optin.record`` (class teachers: guardians of their sections' students)."""
    messaging.ensure_available()
    reach = _guardians_in_reach(session, ctx, RECORD)
    if reach is not None and not reach:
        return ContactChangePage(items=[], truncated=False)
    stored: Collection[str] | None
    if status is None:
        stored = None
    elif status == "expired":
        stored = ("issued", "pending", "expired")
    else:
        stored = (status,)
    rows = repo.listed(session, statuses=stored, guardian_ids=reach, limit=limit * 2 + 1)
    now = mrepo.now(session)
    if status is not None:
        rows = [r for r in rows if _status(r, now) == status]
    truncated = len(rows) > limit
    return ContactChangePage(items=_outs(session, ctx, rows[:limit]), truncated=truncated)


def _decidable(
    session: Session, ctx: UserContext, change_id: uuid.UUID, expected_version: int
) -> ContactChange:
    row = repo.get(session, change_id, lock=True)
    if row is None:
        raise NotFound("Request not found")
    try:
        messaging._reach_guardian(session, ctx, row.guardian_id, (RECORD,))
    except NotFound:
        raise NotFound("Request not found") from None
    if row.version != expected_version:
        raise PreconditionFailed(
            "Someone else changed this request just now. Reload and try again."
        )
    status = _status(row, mrepo.now(session))
    if status != "pending":
        raise NotPending(
            "This request is no longer waiting for a decision."
            if status != "expired"
            else "This request expired. Print a new change-of-number slip for the family."
        )
    return row


def _old_number_unchanged(session: Session, row: ContactChange) -> bool:
    try:
        if row.old_phone_bidx is None:
            return students.guardian_phone_index(session, row.guardian_id) is None
        now_index = students.guardian_phone_index(
            session, row.guardian_id, key_version=row.old_phone_key_version
        )
    except crypto.KeyMaterialMissing:
        return False
    return now_index is not None and now_index.digest == bytes(row.old_phone_bidx)


def approve(
    session: Session, ctx: UserContext, change_id: uuid.UUID, *, expected_version: int
) -> ContactChangeOut:
    """Approve a pending request (FR-MSG-082). 404 outside the caller's reach; 412 stale
    ``If-Match``; 409 ``contact_change_not_pending`` (decided, superseded or expired),
    ``contact_change_stale`` (the guardian's number changed since the slip was printed); 403
    ``guardian_update_not_allowed`` / ``guardian_shared_out_of_scope`` without the guardian
    edit permission for every linked student. One
    transaction: phone change, link revocation, opt-ins on the new number, decision, audit and
    the queued confirmation."""
    messaging.ensure_available()
    row = _decidable(session, ctx, change_id, expected_version)
    if not _old_number_unchanged(session, row):
        raise Stale(
            "The family's number was changed after this slip was printed. Reject this request "
            "and print a new slip if the family still needs it."
        )
    phone = inbound.decrypt_phone(session, row.id, bytes(row.new_phone_ciphertext or b""))
    students.change_guardian_phone(session, ctx, row.guardian_id, phone, source=SOURCE)
    new_index = students.guardian_phone_index(session, row.guardian_id)
    requested_at = row.requested_at or mrepo.now(session)
    decided_on = requested_at.astimezone(messaging.IST).date()
    current = mrepo.current_optins(session, [row.guardian_id])
    history = mrepo.optin_history(session, row.guardian_id)
    # FR-MSG-120: a STOP the new number sent after asking for the change, while it belonged to
    # no guardian yet.
    number_stopped = number_stops.stopped_at(session, phone) is not None
    opted: list[str] = []
    skipped: list[str] = []
    for category in sorted(row.categories):
        previous = current.get((row.guardian_id, category))
        stop = messaging._binding_parent_stop(history, category)
        if number_stopped or (stop is not None and stop.recorded_at > requested_at):
            # The parent sent STOP after asking for the change: their latest word wins.
            skipped.append(category)
            continue
        messaging._insert_decision(
            session,
            guardian_id=row.guardian_id,
            category=category,
            previous=previous,
            status="opted_in",
            method="whatsapp_join",
            decided_on=decided_on,
            evidence_document_id=None,
            phone=new_index,
            # The parent's own JOIN from the new number (no staff recorder; the approval is
            # audited separately with the approver).
            ctx=None,
        )
        opted.append(category)
    now = mrepo.now(session)
    row = repo.set_values(
        session,
        row.id,
        {
            "status": "approved",
            "new_phone_ciphertext": None,
            "decided_by": ctx.user_id,
            "decided_by_membership": ctx.membership_id,
            "decided_at": now,
        },
    )
    messaging.record_audit(
        session,
        action="messaging.contact_change.approved",
        resource_type="guardian",
        resource_id=row.guardian_id,
        summary={"change_id": row.id, "opted_in": opted, "skipped_after_stop": skipped},
    )
    if opted:
        queued = messaging.queue_message(
            session,
            purpose="optin_confirm",
            guardian_id=row.guardian_id,
            student_id=None,
            source_type="contact_change",
            source_id=row.id,
            dedupe_key="confirm",
            variables={"school_name": tenancy.school_display_name(session)},
            created_by=ctx.user_id,
        )
        if queued is not None:
            ops.enqueue_event(session, CONFIRM_EVENT, {"message_id": str(queued.message_id)})
    return _outs(session, ctx, [row])[0]


def reject(
    session: Session,
    ctx: UserContext,
    change_id: uuid.UUID,
    data: ContactChangeRejectIn,
    *,
    expected_version: int,
) -> ContactChangeOut:
    """Reject a pending request with a reason code (FR-MSG-082): nothing changes on the
    guardian, the new number is erased (its last four digits stay). Audited."""
    messaging.ensure_available()
    row = _decidable(session, ctx, change_id, expected_version)
    row = repo.set_values(
        session,
        row.id,
        {
            "status": "rejected",
            "new_phone_ciphertext": None,
            "reject_reason": data.reason,
            "decided_by": ctx.user_id,
            "decided_by_membership": ctx.membership_id,
            "decided_at": mrepo.now(session),
        },
    )
    messaging.record_audit(
        session,
        action="messaging.contact_change.rejected",
        resource_type="guardian",
        resource_id=row.guardian_id,
        summary={"change_id": row.id, "reason": data.reason},
    )
    return _outs(session, ctx, [row])[0]


def deliver_confirmation(tenant_id: uuid.UUID, message_id: uuid.UUID) -> str:
    """Worker: send the queued confirmation to the new number (one try, like a join's)."""
    return messaging.deliver(tenant_id, message_id, retry=False)


# --- numbers to check (FR-MSG-084) ------------------------------------------------------------


def _on_number(
    session: Session, guardian_id: uuid.UUID, messages: Sequence[Message]
) -> tuple[list[Message], str | None]:
    """The guardian's messages sent to their current number (newest first) and its last four
    digits."""
    indexes: dict[int, bytes | None] = {}
    last4: str | None = None
    kept: list[Message] = []
    for message in messages:
        version = message.phone_key_version
        if message.phone_bidx is None or version is None:
            continue
        if version not in indexes:
            try:
                found = students.guardian_phone_index(session, guardian_id, key_version=version)
            except crypto.KeyMaterialMissing:
                found = None
            indexes[version] = found.digest if found is not None else None
            if found is not None:
                last4 = found.last4
        if indexes[version] == bytes(message.phone_bidx):
            kept.append(message)
    return kept, last4


def numbers_to_check(session: Session, ctx: UserContext) -> NumbersToCheckOut:
    """Guardians whose current number looks wrong from the delivery log (``message.read``,
    class teachers: guardians of their sections' students)."""
    messaging.ensure_available()
    cfg = load_config().contact_changes
    now = mrepo.now(session)
    since = now - dt.timedelta(days=cfg.check_window_days)
    candidates = repo.failed_guardians(session, since)
    reach = _guardians_in_reach(session, ctx, READ)
    if reach is not None:
        candidates = [g for g in candidates if g in reach]
    by_guardian: dict[uuid.UUID, list[Message]] = defaultdict(list)
    for message in repo.finished_messages(session, candidates, since):
        if message.guardian_id is not None:
            by_guardian[message.guardian_id].append(message)
    wrong_codes = {f"meta:{c}" for c in cfg.check_error_codes}
    found: list[tuple[uuid.UUID, CheckReason, int, dt.datetime, str | None]] = []
    for guardian_id, messages in by_guardian.items():
        kept, last4 = _on_number(session, guardian_id, messages)
        if not kept or kept[0].status != "failed":
            continue
        recent = kept[: cfg.check_after_failures]
        reason: CheckReason
        if kept[0].error_code in wrong_codes:
            reason = "number_not_on_whatsapp"
        elif len(recent) == cfg.check_after_failures and all(m.status == "failed" for m in recent):
            reason = "repeated_failures"
        else:
            continue
        failed = [m for m in kept if m.status == "failed"]
        last = max((m.failed_at or m.status_at) for m in failed)
        found.append((guardian_id, reason, len(failed), last, last4))
    found.sort(key=lambda item: (item[3], item[0]), reverse=True)
    truncated = len(found) > cfg.max_list_rows
    found = found[: cfg.max_list_rows]
    people = _People(session, ctx, [f[0] for f in found])
    open_rows = repo.open_by_guardian(session, [f[0] for f in found])
    items: list[NumberToCheckOut] = []
    for guardian_id, reason, count, last, last4 in found:
        name, relationship = people.name(guardian_id)
        open_row = open_rows.get(guardian_id)
        open_status = _status(open_row, now) if open_row is not None else None
        items.append(
            NumberToCheckOut(
                guardian_id=guardian_id,
                guardian_name=name,
                relationship=relationship,
                students=people.students_of(guardian_id),
                phone_last4=last4,
                reason=reason,
                failed_count=count,
                last_failed_at=last,
                open_change_status=(open_status if open_status in ("issued", "pending") else None),
            )
        )
    log.info("messaging.numbers_to_check", count=len(items), outcome="listed")
    return NumbersToCheckOut(items=items, truncated=truncated)


__all__ = [
    "CONFIRM_EVENT",
    "CONFIRM_TASK",
    "approve",
    "deliver_confirmation",
    "list_changes",
    "numbers_to_check",
    "reject",
    "slip",
]
