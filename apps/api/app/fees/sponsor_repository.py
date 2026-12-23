"""Database access for sponsor and scheme payers (FM-11; FR-FEE-200..225). Only ``app.fees``
modules call this module.

Every function runs in the caller's ``tenant_session``: RLS limits each statement to the current
school. Fee permissions are school-wide (FR-FEE-024), so there is no per-object scope filter here;
the service decides who may call what.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Collection, Mapping
from decimal import Decimal
from typing import Any

from sqlalchemy import Table, func, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.errors import Conflict, DomainError, Forbidden, ValidationFailed
from app.core.record_tables import dump_table
from app.core.records import RecordTable
from app.fees import account_scope as scope
from app.fees.account_scope import AccountIds
from app.fees.models import LedgerEntry, Receipt
from app.fees.money import ZERO
from app.fees.sponsor_models import (
    SPONSOR_MODELS,
    Sponsor,
    SponsorPayment,
    SponsorPaymentReceipt,
    Sponsorship,
)

# --- errors ---------------------------------------------------------------------------------------

_CONFLICTS: dict[str, tuple[str, str]] = {
    "fee_sponsors_name_once": (
        "sponsor_exists",
        "A sponsor with this name is already in the list. Edit it instead.",
    ),
    "fee_sponsorships_frozen": (
        "request_not_pending",
        "This sponsorship was already decided or ended. Reload to see it.",
    ),
    "fee_sponsorships_live_once": (
        "sponsorship_exists",
        "This sponsor already has a sponsorship for this student this year.",
    ),
    "sponsor_payment_receipts_receipt_once": (
        "receipt_already_linked",
        "This receipt already belongs to a sponsor payment.",
    ),
}
_FIELDS: dict[str, str] = {
    "fee_sponsors_pan_shape": "pan",
    "fee_sponsors_gstin_shape": "gstin",
    "fee_sponsors_name_length": "name",
    "fee_sponsorships_evidence_fk": "evidence_document_id",
    "fee_sponsorships_window": "ends_on",
}


def translate_db_error(exc: DBAPIError) -> DomainError | None:
    """Map a PostgreSQL error to a domain error (never echoes values); ``None`` if unexpected."""
    orig = exc.orig
    state = getattr(orig, "sqlstate", None)
    constraint = getattr(getattr(orig, "diag", None), "constraint_name", None) or ""
    if constraint == "fee_sponsorships_maker_checker":
        return Forbidden(
            "Someone else must decide this request: you made it.", code="self_approval_forbidden"
        )
    if constraint in _CONFLICTS:
        code, message = _CONFLICTS[constraint]
        return Conflict(message, code=code)
    if state in ("23503", "23514") and constraint in _FIELDS:
        return ValidationFailed(
            [{"field": _FIELDS[constraint], "code": "invalid", "message_key": "errors.invalid"}]
        )
    return None


def current_tenant_id(session: Session) -> uuid.UUID:
    value: object = session.execute(text("SELECT core.current_tenant()")).scalar_one()
    return uuid.UUID(str(value))


def _insert(session: Session, model: Any, values: Mapping[str, Any]) -> Any:
    tenant_id = current_tenant_id(session)
    return session.scalars(
        pg_insert(model).values(tenant_id=tenant_id, **values).returning(model)
    ).one()


def _update(session: Session, model: Any, row_id: uuid.UUID, values: Mapping[str, Any]) -> Any:
    stmt = (
        update(model)
        .where(model.id == row_id)
        .values(**values, version=model.version + 1)
        .returning(model)
        .execution_options(synchronize_session=False)
    )
    return session.scalars(stmt, execution_options={"populate_existing": True}).one()


# --- sponsors -------------------------------------------------------------------------------------


def list_sponsors(session: Session) -> list[Sponsor]:
    stmt = select(Sponsor).order_by(Sponsor.active.desc(), func.lower(Sponsor.name))
    return list(session.scalars(stmt))


def get_sponsor(session: Session, sponsor_id: uuid.UUID, *, lock: bool = False) -> Sponsor | None:
    stmt = select(Sponsor).where(Sponsor.id == sponsor_id)
    if lock:
        stmt = stmt.with_for_update()
    return session.scalars(stmt).first()


def sponsors_by_id(session: Session, ids: Collection[uuid.UUID]) -> dict[uuid.UUID, Sponsor]:
    if not ids:
        return {}
    stmt = select(Sponsor).where(Sponsor.id.in_(list(ids)))
    return {s.id: s for s in session.scalars(stmt)}


def count_sponsors(session: Session) -> int:
    value: int = session.execute(select(func.count()).select_from(Sponsor)).scalar_one()
    return value


def insert_sponsor(session: Session, values: Mapping[str, Any]) -> Sponsor:
    row: Sponsor = _insert(session, Sponsor, values)
    return row


def update_sponsor(session: Session, row_id: uuid.UUID, values: Mapping[str, Any]) -> Sponsor:
    row: Sponsor = _update(session, Sponsor, row_id, values)
    return row


def stale_contacts(session: Session, key_version: int, limit: int) -> list[Sponsor]:
    """Sponsors whose contact ciphertext is under another key version (rotation; SKIP LOCKED)."""
    if limit <= 0:
        return []
    stmt = (
        select(Sponsor)
        .where(Sponsor.contact_ciphertext.is_not(None), Sponsor.key_version != key_version)
        .order_by(Sponsor.id)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    return list(session.scalars(stmt))


def set_contact_ciphertext(
    session: Session, sponsor_id: uuid.UUID, blob: bytes, key_version: int
) -> None:
    session.execute(
        update(Sponsor)
        .where(Sponsor.id == sponsor_id)
        .values(contact_ciphertext=blob, key_version=key_version)
        .execution_options(synchronize_session=False)
    )


def key_census(session: Session) -> dict[int, int]:
    stmt = (
        select(Sponsor.key_version, func.count())
        .where(Sponsor.contact_ciphertext.is_not(None))
        .group_by(Sponsor.key_version)
    )
    return {int(v): int(n) for v, n in session.execute(stmt) if v is not None}


# --- sponsorships ---------------------------------------------------------------------------------


def insert_sponsorship(session: Session, values: Mapping[str, Any]) -> Sponsorship:
    row: Sponsorship = _insert(session, Sponsorship, values)
    return row


def update_sponsorship(
    session: Session, row_id: uuid.UUID, values: Mapping[str, Any]
) -> Sponsorship:
    row: Sponsorship = _update(session, Sponsorship, row_id, values)
    return row


def get_sponsorship(
    session: Session, row_id: uuid.UUID, *, lock: bool = False
) -> Sponsorship | None:
    """``lock``: ``FOR NO KEY UPDATE``, so a sponsor's payment, which holds the account and only
    refers to the sponsorship, never waits for someone who waits for the account (FR-FEE-282)."""
    stmt = select(Sponsorship).where(Sponsorship.id == row_id)
    if lock:
        stmt = stmt.with_for_update(key_share=True)
    return session.scalars(stmt).first()


def sponsorships_by_id(
    session: Session, ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, Sponsorship]:
    if not ids:
        return {}
    stmt = select(Sponsorship).where(Sponsorship.id.in_(list(ids)))
    return {s.id: s for s in session.scalars(stmt)}


def sponsorships_of_accounts(
    session: Session, account_ids: AccountIds, *, statuses: Collection[str] | None = None
) -> list[Sponsorship]:
    """Sponsorships of ``account_ids`` (a list or a SELECT of ids), oldest decision first (the
    order shares are taken in)."""
    if scope.is_empty(account_ids):
        return []
    stmt = select(Sponsorship).where(scope.matches(Sponsorship.account_id, account_ids))
    if statuses is not None:
        stmt = stmt.where(Sponsorship.status.in_(list(statuses)))
    stmt = stmt.order_by(
        Sponsorship.decided_at.nulls_last(), Sponsorship.requested_at, Sponsorship.id
    )
    return list(session.scalars(stmt))


def sponsorships_of_sponsor(
    session: Session,
    sponsor_id: uuid.UUID,
    *,
    statuses: Collection[str] | None = None,
    account_ids: Collection[uuid.UUID] | None = None,
) -> list[Sponsorship]:
    stmt = select(Sponsorship).where(Sponsorship.sponsor_id == sponsor_id)
    if statuses is not None:
        stmt = stmt.where(Sponsorship.status.in_(list(statuses)))
    if account_ids is not None:
        stmt = stmt.where(Sponsorship.account_id.in_(list(account_ids)))
    stmt = stmt.order_by(Sponsorship.requested_at, Sponsorship.id)
    return list(session.scalars(stmt))


def list_sponsorships(
    session: Session,
    *,
    status: str | None,
    sponsor_id: uuid.UUID | None,
    limit: int,
) -> list[Sponsorship]:
    stmt = select(Sponsorship)
    if status is not None:
        stmt = stmt.where(Sponsorship.status == status)
    if sponsor_id is not None:
        stmt = stmt.where(Sponsorship.sponsor_id == sponsor_id)
    stmt = stmt.order_by(Sponsorship.requested_at.desc(), Sponsorship.id.desc()).limit(limit)
    return list(session.scalars(stmt))


def pending_sponsorships(session: Session, limit: int) -> list[Sponsorship]:
    stmt = (
        select(Sponsorship)
        .where(Sponsorship.status == "pending")
        .order_by(Sponsorship.requested_at, Sponsorship.id)
        .limit(limit)
    )
    return list(session.scalars(stmt))


def sponsor_paid_lines(
    session: Session, sponsorship_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, dict[tuple[int, uuid.UUID | None], Decimal]]:
    """What each sponsorship's receipts net paid per line (positive): the ``payment``,
    ``payment_reversal`` and ``refund`` ledger entries of its receipts, negated."""
    if not sponsorship_ids:
        return {}
    stmt = (
        select(
            SponsorPaymentReceipt.sponsorship_id,
            LedgerEntry.instalment_no,
            LedgerEntry.head_id,
            func.sum(LedgerEntry.amount),
        )
        .join(
            LedgerEntry,
            (LedgerEntry.tenant_id == SponsorPaymentReceipt.tenant_id)
            & (LedgerEntry.receipt_id == SponsorPaymentReceipt.receipt_id),
        )
        .where(
            SponsorPaymentReceipt.sponsorship_id.in_(list(sponsorship_ids)),
            LedgerEntry.entry_kind.in_(("payment", "payment_reversal", "refund")),
        )
        .group_by(
            SponsorPaymentReceipt.sponsorship_id, LedgerEntry.instalment_no, LedgerEntry.head_id
        )
    )
    out: dict[uuid.UUID, dict[tuple[int, uuid.UUID | None], Decimal]] = defaultdict(dict)
    for sid, inst_no, head_id, amount in session.execute(stmt):
        out[sid][(int(inst_no), head_id)] = -Decimal(amount or ZERO)
    return dict(out)


# --- payments -------------------------------------------------------------------------------------


def insert_payment(session: Session, values: Mapping[str, Any]) -> SponsorPayment:
    row: SponsorPayment = _insert(session, SponsorPayment, values)
    return row


def insert_payment_receipts(session: Session, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    tenant_id = current_tenant_id(session)
    session.execute(
        pg_insert(SponsorPaymentReceipt).values([{**r, "tenant_id": tenant_id} for r in rows])
    )


def get_payment(session: Session, payment_id: uuid.UUID) -> SponsorPayment | None:
    return session.scalars(select(SponsorPayment).where(SponsorPayment.id == payment_id)).first()


def payments_of_sponsor(
    session: Session, sponsor_id: uuid.UUID, limit: int
) -> list[SponsorPayment]:
    stmt = (
        select(SponsorPayment)
        .where(SponsorPayment.sponsor_id == sponsor_id)
        .order_by(SponsorPayment.payment_date.desc(), SponsorPayment.created_at.desc())
        .limit(limit)
    )
    return list(session.scalars(stmt))


def payments_by_ids(session: Session, payment_ids: Collection[uuid.UUID]) -> list[SponsorPayment]:
    """Exactly these payments, newest first, however many there are (a statement's)."""
    if not payment_ids:
        return []
    stmt = (
        select(SponsorPayment)
        .where(SponsorPayment.id.in_(list(payment_ids)))
        .order_by(SponsorPayment.payment_date.desc(), SponsorPayment.created_at.desc())
    )
    return list(session.scalars(stmt))


def links_of_payments(
    session: Session, payment_ids: Collection[uuid.UUID]
) -> list[SponsorPaymentReceipt]:
    if not payment_ids:
        return []
    stmt = (
        select(SponsorPaymentReceipt)
        .where(SponsorPaymentReceipt.payment_id.in_(list(payment_ids)))
        .order_by(SponsorPaymentReceipt.created_at, SponsorPaymentReceipt.id)
    )
    return list(session.scalars(stmt))


def links_of_sponsorships(
    session: Session, sponsorship_ids: Collection[uuid.UUID]
) -> list[SponsorPaymentReceipt]:
    if not sponsorship_ids:
        return []
    stmt = (
        select(SponsorPaymentReceipt)
        .where(SponsorPaymentReceipt.sponsorship_id.in_(list(sponsorship_ids)))
        .order_by(SponsorPaymentReceipt.created_at, SponsorPaymentReceipt.id)
    )
    return list(session.scalars(stmt))


def links_of_receipts(
    session: Session, receipt_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, SponsorPaymentReceipt]:
    if not receipt_ids:
        return {}
    stmt = select(SponsorPaymentReceipt).where(
        SponsorPaymentReceipt.receipt_id.in_(list(receipt_ids))
    )
    return {r.receipt_id: r for r in session.scalars(stmt)}


def receipts_of_links(
    session: Session, links: Collection[SponsorPaymentReceipt]
) -> dict[uuid.UUID, Receipt]:
    ids = [x.receipt_id for x in links]
    if not ids:
        return {}
    return {r.id: r for r in session.scalars(select(Receipt).where(Receipt.id.in_(ids)))}


# --- export ---------------------------------------------------------------------------------------

_EXCLUDE: dict[str, tuple[str, ...]] = {"fee_sponsors": ("contact_ciphertext", "key_version")}


def export_tables(session: Session) -> list[RecordTable]:
    """The sponsor tables for the full data export (FR-FEE-027); the contact ciphertext is left
    out (record_tables rule)."""
    out: list[RecordTable] = []
    for model in SPONSOR_MODELS:
        table = model.__table__
        if not isinstance(table, Table):  # pragma: no cover - declarative tables
            raise TypeError(model.__name__)
        out.append(
            dump_table(
                session,
                table,
                name=f"fees_{table.name}",
                order_by=("created_at", "id"),
                exclude=_EXCLUDE.get(table.name, ()),
            )
        )
    return out
