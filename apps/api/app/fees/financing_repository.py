"""Database access for fee financing settlements (FR-FEE-160..179; ADR-0063). Only ``app.fees``
modules call this module.

Every function runs in the caller's ``tenant_session``: RLS limits each statement to the current
school. Fee permissions are school-wide (FR-FEE-024), so there is no per-object scope filter here;
the service decides who may call what.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Collection, Mapping
from typing import Any

from sqlalchemy import Table, func, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.errors import Conflict, DomainError
from app.core.record_tables import dump_table
from app.core.records import RecordTable
from app.fees.financing_models import (
    FINANCING_MODELS,
    FinancedPayment,
    FinancingCostEntry,
    FinancingPartner,
    FinancingSettings,
    SettlementImport,
    SettlementLine,
)
from app.fees.models import Receipt, ReceiptCancellation

# --- errors ---------------------------------------------------------------------------------------

_CONFLICTS: dict[str, tuple[str, str]] = {
    "financing_settings_one_per_school": (
        "financing_settings_exist",
        "Reload the financing settings and try again.",
    ),
    "financing_partners_key_once": (
        "partner_exists",
        "This partner is already in the list. Edit it instead.",
    ),
    "financing_partners_name_once": (
        "partner_exists",
        "A partner with this name is already in the list. Edit it instead.",
    ),
    "financed_payments_ref_once": (
        "partner_ref_in_use",
        "This partner reference is already on another financed payment. Check the reference.",
    ),
    "financed_payments_frozen": (
        "financed_payment_decided",
        "This financed payment is already settled or withdrawn. Reload to see it.",
    ),
    "financed_payments_receipt_once": (
        "financed_payment_decided",
        "This financed payment is already settled. Reload to see it.",
    ),
    "financing_settlement_lines_reference_once": (
        "settlement_recorded",
        "This settlement reference of the partner is already recorded.",
    ),
    "financing_settlement_lines_frozen": (
        "line_decided",
        "Someone already decided this settlement line. Reload to see it.",
    ),
    "financing_settlement_lines_financed_once": (
        "financed_payment_decided",
        "This financed payment is already settled by another settlement line.",
    ),
    "financing_cost_entries_once": (
        "cost_recorded",
        "This financing cost is already recorded.",
    ),
}


def translate_db_error(exc: DBAPIError) -> DomainError | None:
    """Map a PostgreSQL error to a domain error (never echoes values); ``None`` if unexpected."""
    constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", None) or ""
    if constraint in _CONFLICTS:
        code, message = _CONFLICTS[constraint]
        return Conflict(message, code=code)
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


# --- settings and partners ------------------------------------------------------------------------


def get_settings(session: Session, *, lock: bool = False) -> FinancingSettings | None:
    stmt = select(FinancingSettings)
    if lock:
        stmt = stmt.with_for_update()
    return session.scalars(stmt).first()


def insert_settings(session: Session, values: Mapping[str, Any]) -> FinancingSettings:
    row: FinancingSettings = _insert(session, FinancingSettings, values)
    return row


def update_settings(
    session: Session, row_id: uuid.UUID, values: Mapping[str, Any]
) -> FinancingSettings:
    row: FinancingSettings = _update(session, FinancingSettings, row_id, values)
    return row


def list_partners(session: Session) -> list[FinancingPartner]:
    stmt = select(FinancingPartner).order_by(
        FinancingPartner.active.desc(), func.lower(FinancingPartner.display_name)
    )
    return list(session.scalars(stmt))


def get_partner(
    session: Session, partner_id: uuid.UUID, *, lock: bool = False
) -> FinancingPartner | None:
    stmt = select(FinancingPartner).where(FinancingPartner.id == partner_id)
    if lock:
        stmt = stmt.with_for_update()
    return session.scalars(stmt).first()


def partners_by_id(
    session: Session, ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, FinancingPartner]:
    if not ids:
        return {}
    stmt = select(FinancingPartner).where(FinancingPartner.id.in_(list(ids)))
    return {p.id: p for p in session.scalars(stmt)}


def count_partners(session: Session) -> int:
    value: int = session.execute(select(func.count()).select_from(FinancingPartner)).scalar_one()
    return value


def insert_partner(session: Session, values: Mapping[str, Any]) -> FinancingPartner:
    row: FinancingPartner = _insert(session, FinancingPartner, values)
    return row


def update_partner(
    session: Session, row_id: uuid.UUID, values: Mapping[str, Any]
) -> FinancingPartner:
    row: FinancingPartner = _update(session, FinancingPartner, row_id, values)
    return row


# --- financed payments ----------------------------------------------------------------------------


def insert_financed(session: Session, values: Mapping[str, Any]) -> FinancedPayment:
    row: FinancedPayment = _insert(session, FinancedPayment, values)
    return row


def update_financed(
    session: Session, row_id: uuid.UUID, values: Mapping[str, Any]
) -> FinancedPayment:
    row: FinancedPayment = _update(session, FinancedPayment, row_id, values)
    return row


def get_financed(
    session: Session, row_id: uuid.UUID, *, lock: bool = False
) -> FinancedPayment | None:
    stmt = select(FinancedPayment).where(FinancedPayment.id == row_id)
    if lock:
        stmt = stmt.with_for_update()
    return session.scalars(stmt).first()


def financed_of_account(session: Session, account_id: uuid.UUID) -> list[FinancedPayment]:
    stmt = (
        select(FinancedPayment)
        .where(FinancedPayment.account_id == account_id)
        .order_by(FinancedPayment.requested_at.desc(), FinancedPayment.id.desc())
    )
    return list(session.scalars(stmt))


def financed_of_accounts(
    session: Session, account_ids: Collection[uuid.UUID]
) -> list[FinancedPayment]:
    if not account_ids:
        return []
    stmt = (
        select(FinancedPayment)
        .where(FinancedPayment.account_id.in_(list(account_ids)))
        .order_by(FinancedPayment.requested_at, FinancedPayment.id)
    )
    return list(session.scalars(stmt))


def list_financed(session: Session, *, status: str | None, limit: int) -> list[FinancedPayment]:
    stmt = select(FinancedPayment)
    if status is not None:
        stmt = stmt.where(FinancedPayment.status == status)
    stmt = stmt.order_by(FinancedPayment.requested_at.desc(), FinancedPayment.id.desc()).limit(
        limit
    )
    return list(session.scalars(stmt))


def awaiting_of_partner(
    session: Session, partner_id: uuid.UUID, *, lock: bool = False
) -> list[FinancedPayment]:
    stmt = (
        select(FinancedPayment)
        .where(FinancedPayment.partner_id == partner_id, FinancedPayment.status == "awaiting")
        .order_by(FinancedPayment.id)
    )
    if lock:
        stmt = stmt.with_for_update()
    return list(session.scalars(stmt))


def financed_by_receipt(
    session: Session, receipt_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, FinancedPayment]:
    if not receipt_ids:
        return {}
    stmt = select(FinancedPayment).where(FinancedPayment.receipt_id.in_(list(receipt_ids)))
    return {f.receipt_id: f for f in session.scalars(stmt) if f.receipt_id is not None}


# --- settlement imports and lines -----------------------------------------------------------------


def lock_settlements(session: Session) -> None:
    """One settlement import per school at a time (references are compared with what is stored)."""
    session.execute(
        text(
            "SELECT pg_advisory_xact_lock(hashtextextended('fees.financing:' || "
            "core.current_tenant(), 0))"
        )
    )


def insert_import(session: Session, values: Mapping[str, Any]) -> SettlementImport:
    row: SettlementImport = _insert(session, SettlementImport, values)
    return row


def get_import(session: Session, import_id: uuid.UUID) -> SettlementImport | None:
    return session.scalars(select(SettlementImport).where(SettlementImport.id == import_id)).first()


def list_imports(session: Session, limit: int) -> list[SettlementImport]:
    stmt = (
        select(SettlementImport)
        .order_by(SettlementImport.imported_at.desc(), SettlementImport.id.desc())
        .limit(limit)
    )
    return list(session.scalars(stmt))


def known_references(
    session: Session, partner_id: uuid.UUID, references: Collection[str]
) -> set[str]:
    if not references:
        return set()
    stmt = select(SettlementLine.reference).where(
        SettlementLine.partner_id == partner_id, SettlementLine.reference.in_(list(references))
    )
    return set(session.scalars(stmt))


def insert_line(session: Session, values: Mapping[str, Any]) -> SettlementLine:
    row: SettlementLine = _insert(session, SettlementLine, values)
    return row


def update_line(session: Session, row_id: uuid.UUID, values: Mapping[str, Any]) -> SettlementLine:
    row: SettlementLine = _update(session, SettlementLine, row_id, values)
    return row


def get_line(session: Session, line_id: uuid.UUID, *, lock: bool = False) -> SettlementLine | None:
    stmt = select(SettlementLine).where(SettlementLine.id == line_id)
    if lock:
        stmt = stmt.with_for_update()
    return session.scalars(stmt).first()


def lines_of_import(session: Session, import_id: uuid.UUID) -> list[SettlementLine]:
    stmt = (
        select(SettlementLine)
        .where(SettlementLine.import_id == import_id)
        .order_by(SettlementLine.line_no)
    )
    return list(session.scalars(stmt))


def lines_by_status(session: Session, status: str, limit: int) -> list[SettlementLine]:
    stmt = (
        select(SettlementLine)
        .where(SettlementLine.status == status)
        .order_by(SettlementLine.settlement_date, SettlementLine.created_at, SettlementLine.id)
        .limit(limit)
    )
    return list(session.scalars(stmt))


def count_lines(session: Session, status: str) -> int:
    value: int = session.execute(
        select(func.count()).select_from(SettlementLine).where(SettlementLine.status == status)
    ).scalar_one()
    return value


def line_of_receipt(
    session: Session, receipt_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, SettlementLine]:
    if not receipt_ids:
        return {}
    stmt = select(SettlementLine).where(SettlementLine.receipt_id.in_(list(receipt_ids)))
    return {x.receipt_id: x for x in session.scalars(stmt) if x.receipt_id is not None}


def lines_between(session: Session, start: dt.date, end: dt.date) -> list[SettlementLine]:
    stmt = select(SettlementLine).where(
        SettlementLine.settlement_date >= start, SettlementLine.settlement_date <= end
    )
    return list(session.scalars(stmt))


# --- cost entries ---------------------------------------------------------------------------------


def insert_cost(session: Session, values: Mapping[str, Any]) -> FinancingCostEntry:
    row: FinancingCostEntry = _insert(session, FinancingCostEntry, values)
    return row


def costs_of_receipts(
    session: Session, receipt_ids: Collection[uuid.UUID]
) -> list[FinancingCostEntry]:
    if not receipt_ids:
        return []
    stmt = select(FinancingCostEntry).where(FinancingCostEntry.receipt_id.in_(list(receipt_ids)))
    return list(session.scalars(stmt))


def costs_between(session: Session, start: dt.date, end: dt.date) -> list[FinancingCostEntry]:
    stmt = select(FinancingCostEntry).where(
        FinancingCostEntry.entry_date >= start, FinancingCostEntry.entry_date <= end
    )
    return list(session.scalars(stmt))


# --- report ---------------------------------------------------------------------------------------


def financing_receipts_between(session: Session, start: dt.date, end: dt.date) -> list[Receipt]:
    stmt = select(Receipt).where(
        Receipt.mode == "financing", Receipt.receipt_date >= start, Receipt.receipt_date <= end
    )
    return list(session.scalars(stmt))


def clawbacks_between(
    session: Session, start: dt.date, end: dt.date
) -> list[tuple[ReceiptCancellation, Receipt]]:
    """Approved cancellations of financing receipts dated ``start``..``end`` (any reason)."""
    stmt = (
        select(ReceiptCancellation, Receipt)
        .join(Receipt, Receipt.id == ReceiptCancellation.receipt_id)
        .where(
            Receipt.mode == "financing",
            ReceiptCancellation.status == "approved",
            ReceiptCancellation.cancelled_on >= start,
            ReceiptCancellation.cancelled_on <= end,
        )
    )
    return [(x, r) for x, r in session.execute(stmt)]


# --- export ---------------------------------------------------------------------------------------

_ORDER: dict[str, tuple[str, ...]] = {"financing_cost_entries": ("posted_at", "id")}
_EXCLUDE: dict[str, tuple[str, ...]] = {"financing_settlement_imports": ("file_sha256",)}


def export_tables(session: Session) -> list[RecordTable]:
    """The financing tables for the full data export (FR-FEE-027); file hashes are left out."""
    out: list[RecordTable] = []
    for model in FINANCING_MODELS:
        table = model.__table__
        if not isinstance(table, Table):  # pragma: no cover - declarative tables
            raise TypeError(model.__name__)
        out.append(
            dump_table(
                session,
                table,
                name=f"fees_{table.name}",
                order_by=_ORDER.get(table.name, ("created_at", "id")),
                exclude=_EXCLUDE.get(table.name, ()),
            )
        )
    return out


__all__ = [
    "awaiting_of_partner",
    "clawbacks_between",
    "costs_between",
    "costs_of_receipts",
    "count_lines",
    "count_partners",
    "current_tenant_id",
    "export_tables",
    "financed_by_receipt",
    "financed_of_account",
    "financed_of_accounts",
    "financing_receipts_between",
    "get_financed",
    "get_import",
    "get_line",
    "get_partner",
    "get_settings",
    "insert_cost",
    "insert_financed",
    "insert_import",
    "insert_line",
    "insert_partner",
    "insert_settings",
    "known_references",
    "line_of_receipt",
    "lines_between",
    "lines_by_status",
    "lines_of_import",
    "list_financed",
    "list_imports",
    "list_partners",
    "lock_settlements",
    "partners_by_id",
    "translate_db_error",
    "update_financed",
    "update_line",
    "update_partner",
    "update_settings",
]
