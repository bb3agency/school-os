"""Database access for the fee follow-up log (FM-09; ADR-0073; FR-FEE-246..265). Only
``app.fees`` modules call this module.

Every function runs in the caller's ``tenant_session``: RLS limits each statement to the current
school. Fee permissions are school-wide (FR-FEE-024), so there is no per-object scope filter here;
the service decides who may call what. The table is append-only for the app: there is no update
here except the note ciphertext of a key rotation, and the only delete is the retention job's.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections import defaultdict
from collections.abc import Collection
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, func, insert, or_, select, update
from sqlalchemy.orm import Session

from app.fees import account_scope as scope
from app.fees.account_scope import AccountIds
from app.fees.followup_models import FeeFollowup
from app.fees.models import Receipt, StudentFeeAccount
from app.fees.money import ZERO


def insert_entry(session: Session, **values: Any) -> FeeFollowup:
    session.execute(insert(FeeFollowup).values(**values))
    row = session.get(FeeFollowup, values["id"])
    if row is None:  # pragma: no cover - just inserted
        raise RuntimeError("follow-up entry not found after insert")
    return row


def get_entry(session: Session, entry_id: uuid.UUID) -> FeeFollowup | None:
    return session.scalars(select(FeeFollowup).where(FeeFollowup.id == entry_id)).first()


def corrected_ids(session: Session, entry_ids: Collection[uuid.UUID]) -> set[uuid.UUID]:
    """Which of ``entry_ids`` a later entry corrects."""
    if not entry_ids:
        return set()
    stmt = select(FeeFollowup.corrects_id).where(FeeFollowup.corrects_id.in_(list(entry_ids)))
    return {v for v in session.scalars(stmt) if v is not None}


def entries_of_account(session: Session, account_id: uuid.UUID, limit: int) -> list[FeeFollowup]:
    """The account's entries, newest first (at most ``limit``)."""
    stmt = (
        select(FeeFollowup)
        .where(FeeFollowup.account_id == account_id)
        .order_by(FeeFollowup.created_at.desc(), FeeFollowup.id.desc())
        .limit(limit)
    )
    return list(session.scalars(stmt))


def count_of_account(session: Session, account_id: uuid.UUID) -> int:
    stmt = select(func.count()).select_from(FeeFollowup).where(FeeFollowup.account_id == account_id)
    return int(session.execute(stmt).scalar_one())


def state_entries(session: Session, account_ids: AccountIds | None = None) -> list[FeeFollowup]:
    """Entries that can change an account's pause or promise (a pause, a lifted pause, a
    promise or a correction), oldest first; all accounts of the school when ``account_ids`` is
    None."""
    stmt = select(FeeFollowup).where(
        or_(
            FeeFollowup.pause_until.is_not(None),
            FeeFollowup.pause_lifted.is_(True),
            FeeFollowup.promised_by.is_not(None),
            FeeFollowup.corrects_id.is_not(None),
        )
    )
    if account_ids is not None:
        if scope.is_empty(account_ids):
            return []
        stmt = stmt.where(scope.matches(FeeFollowup.account_id, account_ids))
    return list(session.scalars(stmt.order_by(FeeFollowup.created_at, FeeFollowup.id)))


def all_corrections(session: Session) -> set[uuid.UUID]:
    """Every corrected entry id of the school."""
    stmt = select(FeeFollowup.corrects_id).where(FeeFollowup.corrects_id.is_not(None))
    return {v for v in session.scalars(stmt) if v is not None}


def last_contacts(
    session: Session, account_ids: AccountIds | None = None
) -> dict[uuid.UUID, dt.date]:
    """The latest day staff were in touch about each account (any action but
    ``record_only``)."""
    stmt = (
        select(FeeFollowup.account_id, func.max(FeeFollowup.entry_on))
        .where(FeeFollowup.action != "record_only")
        .group_by(FeeFollowup.account_id)
    )
    if account_ids is not None:
        if scope.is_empty(account_ids):
            return {}
        stmt = stmt.where(scope.matches(FeeFollowup.account_id, account_ids))
    return {row[0]: row[1] for row in session.execute(stmt)}


def paid_between(
    session: Session, account_ids: Collection[uuid.UUID], first: dt.date
) -> dict[uuid.UUID, list[tuple[dt.date, Decimal]]]:
    """Issued receipts of ``account_ids`` dated ``first`` or later: ``{account: [(date,
    amount)]}`` (cancelled receipts left out)."""
    if not account_ids:
        return {}
    stmt = select(Receipt.account_id, Receipt.receipt_date, Receipt.amount).where(
        Receipt.account_id.in_(list(account_ids)),
        Receipt.receipt_date >= first,
        Receipt.status == "issued",
    )
    out: dict[uuid.UUID, list[tuple[dt.date, Decimal]]] = defaultdict(list)
    for account_id, day, amount in session.execute(stmt):
        out[account_id].append((day, amount or ZERO))
    return out


def created_between(session: Session, start: dt.datetime, end: dt.datetime) -> int:
    stmt = (
        select(func.count())
        .select_from(FeeFollowup)
        .where(FeeFollowup.created_at >= start, FeeFollowup.created_at < end)
    )
    return int(session.execute(stmt).scalar_one())


# --- key rotation (SEC-012) ----------------------------------------------------------------------


def stale_notes(session: Session, key_version: int, limit: int) -> list[FeeFollowup]:
    if limit <= 0:
        return []
    stmt = (
        select(FeeFollowup)
        .where(FeeFollowup.note_ciphertext.is_not(None), FeeFollowup.key_version != key_version)
        .order_by(FeeFollowup.id)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    return list(session.scalars(stmt))


def set_note_ciphertext(
    session: Session, entry_id: uuid.UUID, blob: bytes, key_version: int
) -> None:
    session.execute(
        update(FeeFollowup)
        .where(FeeFollowup.id == entry_id)
        .values(note_ciphertext=blob, key_version=key_version)
        .execution_options(synchronize_session=False)
    )


# --- retention (fees.purge_followups) ------------------------------------------------------------


def older_than(session: Session, before: dt.date) -> list[tuple[uuid.UUID, uuid.UUID, uuid.UUID]]:
    """``(entry, student, academic year)`` of entries dated before ``before``."""
    stmt = (
        select(FeeFollowup.id, FeeFollowup.student_id, StudentFeeAccount.academic_year_id)
        .join(StudentFeeAccount, StudentFeeAccount.id == FeeFollowup.account_id)
        .where(FeeFollowup.entry_on < before)
    )
    return [(row[0], row[1], row[2]) for row in session.execute(stmt)]


def delete_entries(session: Session, entry_ids: Collection[uuid.UUID]) -> int:
    """Delete ``entry_ids`` and every entry correcting one of them (same account, same age or
    newer: a correction never outlives what it corrects)."""
    if not entry_ids:
        return 0
    ids = set(entry_ids)
    while True:
        more = set(
            session.scalars(
                select(FeeFollowup.id).where(
                    FeeFollowup.corrects_id.in_(list(ids)), FeeFollowup.id.not_in(list(ids))
                )
            )
        )
        if not more:
            break
        ids |= more
    result = session.execute(
        delete(FeeFollowup)
        .where(FeeFollowup.id.in_(list(ids)))
        .execution_options(synchronize_session=False)
    )
    return int(getattr(result, "rowcount", 0) or 0)


def all_entries(session: Session) -> list[FeeFollowup]:
    return list(
        session.scalars(select(FeeFollowup).order_by(FeeFollowup.created_at, FeeFollowup.id))
    )


def entries_of_accounts(session: Session, account_ids: Collection[uuid.UUID]) -> list[FeeFollowup]:
    if not account_ids:
        return []
    stmt = (
        select(FeeFollowup)
        .where(FeeFollowup.account_id.in_(list(account_ids)))
        .order_by(FeeFollowup.created_at.desc(), FeeFollowup.id.desc())
    )
    return list(session.scalars(stmt))


__all__ = [
    "all_corrections",
    "all_entries",
    "corrected_ids",
    "count_of_account",
    "created_between",
    "delete_entries",
    "entries_of_account",
    "entries_of_accounts",
    "get_entry",
    "insert_entry",
    "last_contacts",
    "older_than",
    "paid_between",
    "set_note_ciphertext",
    "stale_notes",
    "state_entries",
]
