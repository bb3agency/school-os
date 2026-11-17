"""Fee follow-up log (FM-09; ADR-0073; FR-FEE-246..265; US-4601..; lead defaults D93-A, PO to
confirm).

What the office did about a fee account's dues, kept as coded entries (``fin.fee_followups``):

- **Entries (FR-FEE-246..249).** The day, what staff did (``action``), an optional coded outcome,
  an optional promise to pay (``promised_by``, amount optional; only with the outcome
  ``promised_to_pay``), an optional pause of fee reminders until a day with a coded reason (or
  lifting the pause in force), and an optional short note (C2, under the school's key; never
  logged, audited or sent to an AI provider). Append-only: a correction is a new entry naming
  the one it replaces (``corrects_id``); the corrected entry stays visible, marked, and no longer
  counts.
- **Who (FR-FEE-250).** Writing needs ``fee.followup.record`` and ``finance.read`` school-wide
  (principal and accountant by default); reading the log needs ``finance.read``; the note text
  is shown only to holders of ``fee.followup.record``. Teachers and class teachers see nothing
  (FR-FEE-024).
- **Pauses (FR-FEE-251..253).** An account is paused on a day when its latest pause entry that
  still counts was not lifted and its ``pause_until`` is that day or later. The automatic fee
  reminders, the bulk dues reminders and payment links and the fee wave before an exam skip it
  and say how many they skipped (``reminders_paused``). Pauses are per account (FM-09 owner
  question; lead default): a message about a student's total (earlier years, before exams)
  skips the student when any of the student's accounts is paused.
- **Promises (FR-FEE-254..256).** The latest promise that counts, per account: ``kept`` when
  receipts dated from the promise day to the promised day reach the amount (any receipt without
  an amount) or nothing is overdue any more; otherwise ``due`` until the day and ``broken``
  after it.
- **Counts only (FR-FEE-257..258).** The dues list and the weekly management brief show counts
  (paused, promises due and broken, no contact in 30 days), never names or notes.
- **Purpose limit (FR-FEE-259; invariant 14).** Only for collecting the school's own fees:
  never read by insights, Ask, parent pages, financing partners or sponsors; no public list,
  nothing on a TC, hall ticket or result (D16).
- **Retention (FR-FEE-260).** ``fees.purge_followups`` deletes entries older than
  ``retention.keep_years`` once the account's year has ended, keeping students under a legal
  hold (ADR-0059).
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Final

import yaml
from pydantic import BaseModel, ConfigDict
from sqlalchemy import Select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.authz.context import UserContext
from app.core import holds
from app.core.crypto import ciphertext_key_version
from app.core.errors import Conflict, ValidationFailed
from app.core.ids import new_id
from app.core.logging import get_logger
from app.core.records import RecordTable
from app.core.report_format import EMPTY, cap_rows, fmt_date, fmt_money, humanise
from app.core.subjects import ReportSection
from app.fees import _common as c
from app.fees import arrears, ledger
from app.fees import followup_repository as frepo
from app.fees import repository as repo
from app.fees.account_scope import AccountIds, AccountRef
from app.fees.followup_models import FeeFollowup
from app.fees.followup_schemas import (
    FeeFollowupCounts,
    FeeFollowupEntryOut,
    FeeFollowupIn,
    FeeFollowupLogOut,
    FeeFollowupStateOut,
    FeePauseOut,
    FeePromiseOut,
    FeePromiseRow,
    FeePromisesOut,
    PromiseFilter,
    PromiseStatus,
)
from app.fees.models import StudentFeeAccount
from app.fees.money import total
from app.identity import service as identity
from app.students import crypto
from app.students import rotation as key_rotation
from app.students import service as students
from app.tenancy import service as tenancy

log = get_logger(__name__)

CONFIG_PATH: Final = Path(__file__).with_name("followups.yaml")
TABLE: Final = "fin.fee_followups"
NOTE_COLUMN: Final = "note_ciphertext"
PURGE_JOB: Final = "fees.purge_followups"
RECORD_CLASS: Final = "fee_followups"
PAUSED_REASON: Final = "reminders_paused"


# --- configuration (invariant 13) ---------------------------------------------------------------


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Limits(_Frozen):
    note_max_length: int
    max_backdate_days: int
    max_promise_days: int
    max_pause_days: int
    max_promised_amount: Decimal
    entries_max: int
    list_max: int


class Promises(_Frozen):
    due_soon_days: int


class Queue(_Frozen):
    no_contact_days: int


class Retention(_Frozen):
    keep_years: int


class FollowupConfig(_Frozen):
    version: int
    actions: tuple[str, ...]
    outcomes: tuple[str, ...]
    pause_reasons: tuple[str, ...]
    limits: Limits
    promises: Promises
    queue: Queue
    retention: Retention


@lru_cache(maxsize=1)
def load_config() -> FollowupConfig:
    return FollowupConfig.model_validate(yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8")))


# --- note encryption and key rotation (SEC-012) --------------------------------------------------


def _encrypt_note(
    session: Session, text: str | None, entry_id: uuid.UUID
) -> tuple[bytes | None, int | None]:
    if text is None:
        return None, None
    blob, version = crypto.encrypt_value(
        session, text, table=TABLE, column=NOTE_COLUMN, row_id=entry_id
    )
    return blob, version


def _decrypt_note(session: Session, row: FeeFollowup) -> str | None:
    if row.note_ciphertext is None:
        return None
    try:
        return crypto.decrypt_value(
            session, bytes(row.note_ciphertext), table=TABLE, column=NOTE_COLUMN, row_id=row.id
        )
    except crypto.CryptoError:  # pragma: no cover - tampered or moved ciphertext
        log.error("fees.followup_note_unreadable", resource_id=row.id, error_code="crypto")
        return None


def reencrypt_batch(
    session: Session, keyring: crypto.TenantKeyring, target_version: int, limit: int
) -> int:
    """DEK rotation (``app.students.rotation.Reencryptor``): follow-up notes under another key
    version are re-encrypted to ``target_version`` with the same associated data (rows locked,
    ``SKIP LOCKED``); returns how many."""
    done = 0
    for row in frepo.stale_notes(session, target_version, limit):
        blob = bytes(row.note_ciphertext or b"")
        if ciphertext_key_version(blob) != target_version:
            blob = crypto.reencrypt_value(
                session,
                blob,
                table=TABLE,
                column=NOTE_COLUMN,
                row_id=row.id,
                key_version=target_version,
                keyring=keyring,
            )
        frepo.set_note_ciphertext(session, row.id, blob, target_version)
        done += 1
    return done


key_rotation.register_reencryptor("fees_followups", reencrypt_batch)


# --- state: pauses and promises (pure) ----------------------------------------------------------


@dataclass(frozen=True, slots=True)
class AccountState:
    """What counts on one account: the latest pause entry (``None`` when lifted or none) and
    the latest promise entry."""

    pause: FeeFollowup | None
    promise: FeeFollowup | None

    def paused_on(self, day: dt.date) -> bool:
        return (
            self.pause is not None
            and self.pause.pause_until is not None
            and self.pause.pause_until >= day
        )


def states_of(entries: Iterable[FeeFollowup]) -> dict[uuid.UUID, AccountState]:
    """Per account, from its state entries oldest first: corrected entries never count."""
    rows = sorted(entries, key=lambda e: (e.created_at, e.id))
    corrected = {e.corrects_id for e in rows if e.corrects_id is not None}
    pause: dict[uuid.UUID, FeeFollowup | None] = {}
    promise: dict[uuid.UUID, FeeFollowup | None] = {}
    accounts: list[uuid.UUID] = []
    for e in rows:
        if e.account_id not in pause:
            accounts.append(e.account_id)
            pause[e.account_id] = None
            promise[e.account_id] = None
        if e.id in corrected:
            continue
        if e.pause_lifted:
            pause[e.account_id] = None
        elif e.pause_until is not None:
            pause[e.account_id] = e
        if e.promised_by is not None:
            promise[e.account_id] = e
    return {a: AccountState(pause=pause[a], promise=promise[a]) for a in accounts}


def promise_status(
    entry: FeeFollowup,
    receipts: Iterable[tuple[dt.date, Decimal]],
    overdue: Decimal | None,
    today: dt.date,
) -> tuple[PromiseStatus, Decimal]:
    """``(status, paid since the promise day up to the promised day)``."""
    by = entry.promised_by
    if by is None:  # pragma: no cover - callers pass promise entries only
        raise ValueError("not a promise")
    paid = total(a for d, a in receipts if entry.entry_on <= d <= by)
    amount = entry.promised_amount
    kept = (paid >= amount if amount is not None else paid > 0) or (
        overdue is not None and overdue <= 0
    )
    if kept:
        return "kept", paid
    return ("due" if by >= today else "broken"), paid


# --- validation ---------------------------------------------------------------------------------


def _err(field: str, code: str) -> ValidationFailed:
    return ValidationFailed([c.error(field, code)])


def _clean_note(value: str | None) -> str | None:
    if value is None or not value.strip():
        return None
    text = value.strip()
    c.refuse_aadhaar("note", text)
    if len(text) > load_config().limits.note_max_length:
        raise _err("note", "too_long")
    return text


def _check_promise(data: FeeFollowupIn, day: dt.date, today: dt.date) -> None:
    lim = load_config().limits
    if data.outcome == "promised_to_pay":
        if data.promised_by is None:
            raise _err("promised_by", "missing")
    elif data.promised_by is not None or data.promised_amount is not None:
        raise _err("promised_by", "needs_promised_outcome")
    if data.promised_by is not None:
        if data.promised_by < day:
            raise _err("promised_by", "before_entry")
        if data.promised_by > today + dt.timedelta(days=lim.max_promise_days):
            raise _err("promised_by", "too_far")
    if data.promised_amount is not None and data.promised_amount > lim.max_promised_amount:
        raise _err("promised_amount", "too_large")


def _check_pause(data: FeeFollowupIn, state: AccountState | None, today: dt.date) -> None:
    lim = load_config().limits
    if (data.pause_until is None) != (data.pause_reason is None):
        raise _err("pause_reason" if data.pause_until else "pause_until", "missing")
    if data.pause_until is not None:
        if data.lift_pause:
            raise _err("lift_pause", "with_pause")
        if data.pause_until < today:
            raise _err("pause_until", "in_past")
        if data.pause_until > today + dt.timedelta(days=lim.max_pause_days):
            raise _err("pause_until", "too_far")
    if data.lift_pause and (state is None or not state.paused_on(today)):
        raise _err("lift_pause", "not_paused")


def _check_correction(session: Session, data: FeeFollowupIn, account: StudentFeeAccount) -> None:
    if data.corrects_id is None:
        return
    target = frepo.get_entry(session, data.corrects_id)
    if target is None or target.account_id != account.id:
        raise _err("corrects_id", "invalid")
    if frepo.corrected_ids(session, [target.id]):
        raise Conflict(
            "This entry was already corrected. Correct the newer entry instead.",
            code="already_corrected",
        )


def _check(
    session: Session,
    data: FeeFollowupIn,
    account: StudentFeeAccount,
    state: AccountState | None,
    today: dt.date,
) -> dt.date:
    """Field rules (422 with field codes); returns the entry day."""
    lim = load_config().limits
    day = data.entry_on or today
    if day > today:
        raise _err("entry_on", "in_future")
    if day < today - dt.timedelta(days=lim.max_backdate_days):
        raise _err("entry_on", "too_old")
    _check_promise(data, day, today)
    _check_pause(data, state, today)
    _check_correction(session, data, account)
    has_something = (
        data.action != "record_only"
        or data.outcome is not None
        or data.promised_by is not None
        or data.pause_until is not None
        or data.lift_pause
        or data.corrects_id is not None
        or (data.note is not None and data.note.strip() != "")
    )
    if not has_something:
        raise _err("action", "nothing_to_record")
    return day


# --- output -------------------------------------------------------------------------------------


def _entry_out(
    session: Session,
    row: FeeFollowup,
    *,
    corrected: bool,
    names: Mapping[uuid.UUID, str],
    show_note: bool,
) -> FeeFollowupEntryOut:
    return FeeFollowupEntryOut.model_validate(
        {
            "id": row.id,
            "account_id": row.account_id,
            "entry_on": row.entry_on,
            "action": row.action,
            "outcome": row.outcome,
            "promised_by": row.promised_by,
            "promised_amount": row.promised_amount,
            "pause_until": row.pause_until,
            "pause_reason": row.pause_reason,
            "pause_lifted": row.pause_lifted,
            "corrects_id": row.corrects_id,
            "corrected": corrected,
            "has_note": row.note_ciphertext is not None,
            "note": _decrypt_note(session, row) if show_note else None,
            "recorded_by_name": names.get(row.recorded_by),
            "created_at": row.created_at,
        }
    )


def _promise_out(
    entry: FeeFollowup,
    receipts: Iterable[tuple[dt.date, Decimal]],
    overdue: Decimal | None,
    today: dt.date,
) -> FeePromiseOut:
    status, paid = promise_status(entry, receipts, overdue, today)
    return FeePromiseOut.model_validate(
        {
            "entry_id": entry.id,
            "promised_on": entry.entry_on,
            "promised_by": entry.promised_by,
            "amount": entry.promised_amount,
            "paid_since": paid,
            "status": status,
        }
    )


def _state_out(
    session: Session, account: StudentFeeAccount, state: AccountState | None, today: dt.date
) -> FeeFollowupStateOut:
    paused = None
    promise = None
    if state is not None and state.paused_on(today) and state.pause is not None:
        p = state.pause
        paused = FeePauseOut.model_validate(
            {"until": p.pause_until, "reason": p.pause_reason, "entry_id": p.id}
        )
    if state is not None and state.promise is not None:
        e = state.promise
        overdue = ledger.dues_of(session, [account], today)[account.id].overdue
        receipts = frepo.paid_between(session, [account.id], e.entry_on).get(account.id, [])
        promise = _promise_out(e, receipts, overdue, today)
    last = frepo.last_contacts(session, [account.id]).get(account.id)
    return FeeFollowupStateOut(as_of=today, paused=paused, promise=promise, last_contact_on=last)


# --- routes' operations -------------------------------------------------------------------------


def account_log(session: Session, ctx: UserContext, account_id: uuid.UUID) -> FeeFollowupLogOut:
    """The account's follow-up state and entries, newest first (``finance.read``; the note text
    only for ``fee.followup.record``). 404 for an account that is not this school's."""
    c.require_on(session, ctx)
    c.require_school_wide(ctx, c.READ)
    account = ledger.load_account(session, account_id)
    today = c.today(session)
    state = states_of(frepo.state_entries(session, [account.id])).get(account.id)
    rows = frepo.entries_of_account(session, account.id, load_config().limits.entries_max)
    corrected = frepo.corrected_ids(session, [r.id for r in rows])
    names = identity.member_display_names(session, {r.recorded_by for r in rows})
    show = c.holds(ctx, c.FOLLOWUP)
    return FeeFollowupLogOut(
        account_id=account.id,
        student_id=account.student_id,
        state=_state_out(session, account, state, today),
        entries=[
            _entry_out(session, r, corrected=r.id in corrected, names=names, show_note=show)
            for r in rows
        ],
        total=frepo.count_of_account(session, account.id),
        can_record=show,
    )


def record(
    session: Session, ctx: UserContext, account_id: uuid.UUID, data: FeeFollowupIn
) -> FeeFollowupEntryOut:
    """Add one entry (``fee.followup.record`` and ``finance.read``). Errors (422): ``entry_on``
    ``in_future`` / ``too_old``; ``promised_by`` ``missing`` / ``needs_promised_outcome`` /
    ``before_entry`` / ``too_far``; ``promised_amount`` ``too_large``; ``pause_until`` /
    ``pause_reason`` ``missing``; ``pause_until`` ``in_past`` / ``too_far``; ``lift_pause``
    ``with_pause`` / ``not_paused``; ``corrects_id`` ``invalid``; ``note`` ``too_long`` /
    ``aadhaar_full_number_rejected``; ``action`` ``nothing_to_record``. 409
    ``already_corrected``. Audit ``fee.followup.recorded`` (codes, dates and flags; never the
    note)."""
    c.require_on(session, ctx)
    c.require_school_wide(ctx, c.FOLLOWUP)
    c.require_school_wide(ctx, c.READ)
    account = ledger.load_account(session, account_id, lock=True)
    today = c.today(session)
    state = states_of(frepo.state_entries(session, [account.id])).get(account.id)
    day = _check(session, data, account, state, today)
    note = _clean_note(data.note)
    entry_id = new_id()
    blob, version = _encrypt_note(session, note, entry_id)
    try:
        row = frepo.insert_entry(
            session,
            id=entry_id,
            tenant_id=repo.current_tenant_id(session),
            account_id=account.id,
            student_id=account.student_id,
            entry_on=day,
            action=data.action,
            outcome=data.outcome,
            promised_by=data.promised_by,
            promised_amount=data.promised_amount,
            pause_until=data.pause_until,
            pause_reason=data.pause_reason,
            pause_lifted=data.lift_pause,
            corrects_id=data.corrects_id,
            note_ciphertext=blob,
            key_version=version,
            recorded_by=ctx.membership_id,
        )
    except DBAPIError as exc:
        constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
        if constraint == "fee_followups_corrected_once":
            raise Conflict(
                "This entry was already corrected. Correct the newer entry instead.",
                code="already_corrected",
            ) from exc
        raise
    c.record(
        session,
        action="fee.followup.recorded",
        resource_type="fee_account",
        resource_id=account.id,
        summary={
            "entry_id": str(row.id),
            "action": row.action,
            "outcome": row.outcome,
            "promised_by": row.promised_by.isoformat() if row.promised_by else None,
            "promised_amount": (
                c.money_text(row.promised_amount) if row.promised_amount is not None else None
            ),
            "pause_until": row.pause_until.isoformat() if row.pause_until else None,
            "pause_reason": row.pause_reason,
            "pause_lifted": row.pause_lifted,
            "corrects_id": str(row.corrects_id) if row.corrects_id else None,
            "has_note": note is not None,
        },
    )
    names = identity.member_display_names(session, [row.recorded_by])
    return _entry_out(session, row, corrected=False, names=names, show_note=True)


def promises(
    session: Session,
    ctx: UserContext,
    *,
    status: PromiseFilter = "open",
    section_id: uuid.UUID | None = None,
    class_id: uuid.UUID | None = None,
) -> FeePromisesOut:
    """Promises to pay of the dues list's accounts (``finance.read``): ``due`` (soonest first),
    ``broken`` (highest overdue first), ``kept``, or ``open`` (due and broken). Counts of every
    status come with the rows. Only students the caller may read carry names."""
    c.require_on(session, ctx)
    c.require_school_wide(ctx, c.READ)
    cfg = load_config()
    today = c.today(session)
    years = arrears.years_in_view(session)
    empty = FeePromisesOut(
        as_of=today,
        status=status,
        rows=[],
        due=0,
        due_soon=0,
        due_soon_days=cfg.promises.due_soon_days,
        broken=0,
        kept=0,
    )
    if years is None:
        return empty
    accounts = arrears.dues_accounts(
        session, ctx, years, section_id=section_id, class_id=class_id, arrears_only=False
    )
    by_id = {a.id: a for a in accounts}
    states = states_of(frepo.state_entries(session, list(by_id)))
    promised = {a: s.promise for a, s in states.items() if s.promise is not None}
    if not promised:
        return empty
    picked = [by_id[a] for a in promised]
    dues = ledger.dues_of(session, picked, today)
    first = min(e.entry_on for e in promised.values() if e is not None)
    paid = frepo.paid_between(session, list(promised), first)
    last = frepo.last_contacts(session, list(promised))
    people = students.summaries(session, ctx, {a.student_id for a in picked})
    soon = today + dt.timedelta(days=cfg.promises.due_soon_days)
    rows: list[FeePromiseRow] = []
    counts: dict[str, int] = defaultdict(int)
    for account in picked:
        entry = promised[account.id]
        if entry is None:  # pragma: no cover - filtered above
            continue
        out = _promise_out(entry, paid.get(account.id, []), dues[account.id].overdue, today)
        counts[out.status] += 1
        if out.status == "due" and out.promised_by <= soon:
            counts["due_soon"] += 1
        wanted = out.status in ("due", "broken") if status == "open" else out.status == status
        if not wanted:
            continue
        state = states[account.id]
        s = people.get(account.student_id)
        rows.append(
            FeePromiseRow(
                account_id=account.id,
                student_id=account.student_id,
                display_name=s.display_name if s else None,
                admission_no=s.admission_no if s else None,
                class_section=s.class_section if s else None,
                academic_year_label=years.labels.get(account.academic_year_id),
                earlier_year=years.earlier(account.academic_year_id),
                promise=out,
                overdue=dues[account.id].overdue,
                paused_until=(
                    state.pause.pause_until
                    if state.pause is not None and state.paused_on(today)
                    else None
                ),
                last_contact_on=last.get(account.id),
            )
        )
    order = {"due": 0, "broken": 1, "kept": 2}
    rows.sort(
        key=lambda r: (
            order[r.promise.status],
            -r.overdue if r.promise.status == "broken" else Decimal(0),
            r.promise.promised_by,
            r.display_name or "",
        )
    )
    return FeePromisesOut(
        as_of=today,
        status=status,
        rows=rows[: cfg.limits.list_max],
        due=counts["due"],
        due_soon=counts["due_soon"],
        due_soon_days=cfg.promises.due_soon_days,
        broken=counts["broken"],
        kept=counts["kept"],
    )


# --- counts (dues list, management brief) and pauses (reminder sends) ---------------------------


@dataclass(frozen=True, slots=True)
class DuesFollowup:
    """One dues-list row's follow-up status (dates only)."""

    paused_until: dt.date | None
    promised_by: dt.date | None
    promise_status: PromiseStatus | None
    last_contact_on: dt.date | None


def dues_status(
    session: Session,
    accounts: Collection[AccountRef],
    overdue: Mapping[uuid.UUID, Decimal],
    today: dt.date,
    *,
    selected_by: Select[uuid.UUID] | None = None,
) -> tuple[dict[uuid.UUID, DuesFollowup], FeeFollowupCounts]:
    """Each owing account's follow-up status and the counts of the list (FR-FEE-257).
    ``selected_by``: a SELECT of ids covering ``accounts`` (and maybe more), read as a subquery
    instead of the id list (NFR-PERF-022, FR-FEE-277); only ``accounts`` are counted."""
    cfg = load_config()
    ids: AccountIds = selected_by if selected_by is not None else [a.id for a in accounts]
    wanted = {a.id for a in accounts}
    states = {k: v for k, v in states_of(frepo.state_entries(session, ids)).items() if k in wanted}
    last = frepo.last_contacts(session, ids)
    promised = {a: s.promise for a, s in states.items() if s.promise is not None}
    first = min((e.entry_on for e in promised.values() if e is not None), default=today)
    paid = frepo.paid_between(session, list(promised), first) if promised else {}
    soon = today + dt.timedelta(days=cfg.promises.due_soon_days)
    since = today - dt.timedelta(days=cfg.queue.no_contact_days)
    counts: dict[str, int] = defaultdict(int)
    out: dict[uuid.UUID, DuesFollowup] = {}
    for a in accounts:
        state = states.get(a.id)
        paused = (
            state.pause.pause_until
            if state is not None and state.pause is not None and state.paused_on(today)
            else None
        )
        status: PromiseStatus | None = None
        by: dt.date | None = None
        entry = state.promise if state is not None else None
        if entry is not None:
            status, _ = promise_status(entry, paid.get(a.id, []), overdue.get(a.id), today)
            by = entry.promised_by
            counts[status] += 1
            if status == "due" and by is not None and by <= soon:
                counts["due_soon"] += 1
        if paused is not None:
            counts["paused"] += 1
        contact = last.get(a.id)
        if contact is None or contact < since:
            counts["no_contact"] += 1
        out[a.id] = DuesFollowup(
            paused_until=paused, promised_by=by, promise_status=status, last_contact_on=contact
        )
    return out, FeeFollowupCounts(
        paused=counts["paused"],
        promises_due=counts["due"],
        promises_due_soon=counts["due_soon"],
        promises_broken=counts["broken"],
        no_contact=counts["no_contact"],
        no_contact_days=cfg.queue.no_contact_days,
    )


def school_counts(session: Session, start: dt.datetime, end: dt.datetime) -> dict[str, int]:
    """The weekly brief's follow-up counts (FR-FEE-258): entries logged in ``[start, end)`` and,
    as of today, accounts owing with a pause, promises due this week and broken. Counts only;
    system read (the caller checks ``brief.read`` and that fees are on)."""
    today = c.today(session)
    logged = frepo.created_between(session, start, end)
    years = arrears.years_in_view(session)
    if years is None:
        return {"logged": logged, "paused": 0, "promises_due_soon": 0, "promises_broken": 0}
    accounts = arrears.accounts_of(session, years)
    dues = ledger.dues_of(session, accounts, today)
    owing = [a for a in accounts if dues[a.id].overdue > 0]
    _, counts = dues_status(session, owing, {a.id: dues[a.id].overdue for a in owing}, today)
    return {
        "logged": logged,
        "paused": counts.paused,
        "promises_due_soon": counts.promises_due_soon,
        "promises_broken": counts.promises_broken,
    }


@dataclass(frozen=True, slots=True)
class PausedReminders:
    """Accounts (and their students) whose fee reminders are paused on ``day`` (FR-FEE-251)."""

    day: dt.date
    account_ids: frozenset[uuid.UUID]
    student_ids: frozenset[uuid.UUID]


def paused_on(session: Session, day: dt.date) -> PausedReminders:
    """System read for the reminder sends (messaging): ids only. Empty while fees are off."""
    if not c.fees_on(session, repo.current_tenant_id(session)):
        return PausedReminders(day=day, account_ids=frozenset(), student_ids=frozenset())
    states = states_of(frepo.state_entries(session))
    paused = [s.pause for s in states.values() if s.paused_on(day) and s.pause is not None]
    return PausedReminders(
        day=day,
        account_ids=frozenset(p.account_id for p in paused),
        student_ids=frozenset(p.student_id for p in paused),
    )


# --- retention (fees.purge_followups; FR-FEE-260) -----------------------------------------------


def purge_expired(session: Session, *, today: dt.date | None = None) -> int:
    """One school: delete entries older than ``retention.keep_years`` whose account's academic
    year has ended, keeping students under a legal hold (ADR-0059). Audit
    ``fee.followups.retention_purged`` (counts)."""
    day = today or c.today(session)
    years = load_config().retention.keep_years
    try:
        cutoff = day.replace(year=day.year - years)
    except ValueError:  # 29 February
        cutoff = day.replace(year=day.year - years, day=28)
    ended = {y.id for y in tenancy.list_academic_years(session) if y.ends_on < day}
    candidates = [(e, s) for e, s, y in frepo.older_than(session, cutoff) if y in ended]
    if not candidates:
        return 0
    held = holds.check(session, job="fees.purge_followups", record_class="fee_followups")
    keep = set(held.releasable({s for _, s in candidates}))
    ids = [e for e, s in candidates if s in keep]
    deleted = frepo.delete_entries(session, ids)
    if deleted:
        c.record(
            session,
            action="fee.followups.retention_purged",
            resource_type="tenant",
            resource_id=repo.current_tenant_id(session),
            summary={"entries": deleted, "students": len(keep)},
            system=True,
        )
    return deleted


# --- export and access report -------------------------------------------------------------------

EXPORT_COLUMNS: Final = (
    "id",
    "account_id",
    "student_id",
    "entry_on",
    "action",
    "outcome",
    "promised_by",
    "promised_amount",
    "pause_until",
    "pause_reason",
    "pause_lifted",
    "corrects_id",
    "note",
    "recorded_by",
    "created_at",
)


def export_tables(session: Session) -> list[RecordTable]:
    """The log for the school's full data export (FR-FEE-027): notes in clear (the school's own
    record), no ciphertext."""
    rows: list[tuple[object, ...]] = [
        (
            r.id,
            r.account_id,
            r.student_id,
            r.entry_on,
            r.action,
            r.outcome,
            r.promised_by,
            r.promised_amount,
            r.pause_until,
            r.pause_reason,
            r.pause_lifted,
            r.corrects_id,
            _decrypt_note(session, r),
            r.recorded_by,
            r.created_at,
        )
        for r in frepo.all_entries(session)
    ]
    return [RecordTable(name="fees_fee_followups", columns=EXPORT_COLUMNS, rows=rows)]


def subject_section(session: Session, account_ids: list[uuid.UUID]) -> ReportSection | None:
    """A student's follow-up entries for the access report (FR-FEE-261): date, what staff did,
    outcome, promise and pause; never the note or who recorded it."""
    found = frepo.entries_of_accounts(session, account_ids)
    if not found:
        return None
    corrected = {e.corrects_id for e in found if e.corrects_id is not None}
    rows = [
        (
            fmt_date(e.entry_on),
            humanise(e.action),
            humanise(e.outcome),
            fmt_date(e.promised_by),
            fmt_money(e.promised_amount),
            fmt_date(e.pause_until) if e.pause_until else ("Lifted" if e.pause_lifted else EMPTY),
            "Corrected" if e.id in corrected else "Counts",
        )
        for e in found
    ]
    kept, note = cap_rows(rows)
    return ReportSection(
        class_key=RECORD_CLASS,
        title="Fee follow-ups",
        columns=(
            "Date",
            "What the school did",
            "Outcome",
            "Promised by",
            "Promised amount",
            "Reminders paused until",
            "Status",
        ),
        rows=tuple(kept),
        note=note,
    )


__all__ = [
    "PAUSED_REASON",
    "PURGE_JOB",
    "RECORD_CLASS",
    "AccountState",
    "DuesFollowup",
    "FollowupConfig",
    "PausedReminders",
    "account_log",
    "dues_status",
    "export_tables",
    "load_config",
    "paused_on",
    "promise_status",
    "promises",
    "purge_expired",
    "record",
    "reencrypt_batch",
    "school_counts",
    "states_of",
    "subject_section",
]
