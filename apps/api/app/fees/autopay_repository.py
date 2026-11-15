"""Database access for UPI Autopay (``fin.autopay_*``; migration 0110_upi_autopay; ADR-0064). Only
``app.fees`` modules call this module.

Every function runs in the caller's ``tenant_session``: RLS limits each statement to the current
school. Fee permissions are school-wide (FR-FEE-024), so there is no per-object scope filter here;
the service decides who may call what.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Collection, Mapping, Sequence
from typing import Any

from sqlalchemy import Table, delete, func, insert, or_, select, text, tuple_, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.errors import Conflict, DomainError
from app.core.record_tables import dump_table
from app.core.records import RecordTable
from app.fees.autopay_models import (
    AUTOPAY_MODELS,
    AutopayDebit,
    AutopayMandate,
    AutopayPlan,
    AutopaySettings,
)
from app.fees.models import StudentFeeAccount

LIVE: tuple[str, ...] = ("created", "active", "paused")

_CONFLICTS: dict[str, tuple[str, str]] = {
    "autopay_settings_one_per_school": (
        "autopay_settings_exist",
        "Reload the Autopay settings and try again.",
    ),
    "autopay_plans_one_per_plan": ("autopay_plan_enabled", "Autopay is already on for this plan."),
    "autopay_mandates_one_live": (
        "autopay_mandate_exists",
        "This fee account already has an Autopay mandate. Stop it first to start a new one.",
    ),
    "autopay_debits_one_open": (
        "autopay_debit_open",
        "A debit for this instalment is already waiting.",
    ),
}


def translate_db_error(exc: DBAPIError) -> DomainError | None:
    constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", None) or ""
    if constraint in _CONFLICTS:
        code, message = _CONFLICTS[constraint]
        return Conflict(message, code=code)
    return None


def now(session: Session) -> dt.datetime:
    value: dt.datetime = session.execute(select(func.now())).scalar_one()
    return value


def lock_account(session: Session, account_id: uuid.UUID) -> None:
    """Serialise mandate starts and debit requests of one account (FR-FEE-183, FR-FEE-187)."""
    session.execute(
        text(
            "SELECT pg_advisory_xact_lock(hashtextextended('fees.autopay:' || "
            "core.current_tenant() || ':' || :a, 0))"
        ),
        {"a": str(account_id)},
    )


def _bump(model: Any, values: Mapping[str, Any]) -> dict[str, Any]:
    out = dict(values)
    if hasattr(model, "version"):
        out["version"] = model.version + 1
    return out


def _update(session: Session, model: Any, row_id: uuid.UUID, values: Mapping[str, Any]) -> Any:
    stmt = (
        update(model)
        .where(model.id == row_id)
        .values(**_bump(model, values))
        .returning(model)
        .execution_options(synchronize_session=False)
    )
    return session.scalars(stmt, execution_options={"populate_existing": True}).one()


def _get(session: Session, model: Any, row_id: uuid.UUID, *, lock: bool = False) -> Any:
    stmt = select(model).where(model.id == row_id)
    if lock:
        stmt = stmt.with_for_update()
    return session.scalars(stmt, execution_options={"populate_existing": True}).one_or_none()


def _insert(session: Session, model: Any, values: Mapping[str, Any]) -> Any:
    stmt = insert(model).values(**values).returning(model)
    return session.scalars(stmt, execution_options={"populate_existing": True}).one()


# --- settings and plans ---------------------------------------------------------------------------


def get_settings(session: Session, *, lock: bool = False) -> AutopaySettings | None:
    stmt = select(AutopaySettings)
    if lock:
        stmt = stmt.with_for_update()
    row: AutopaySettings | None = session.scalars(
        stmt, execution_options={"populate_existing": True}
    ).one_or_none()
    return row


def insert_settings(session: Session, **values: Any) -> AutopaySettings:
    row: AutopaySettings = _insert(session, AutopaySettings, values)
    return row


def update_settings(
    session: Session, row_id: uuid.UUID, values: Mapping[str, Any]
) -> AutopaySettings:
    row: AutopaySettings = _update(session, AutopaySettings, row_id, values)
    return row


def enabled_plans(session: Session) -> dict[uuid.UUID, AutopayPlan]:
    return {r.plan_id: r for r in session.scalars(select(AutopayPlan))}


def insert_plan(session: Session, **values: Any) -> AutopayPlan:
    row: AutopayPlan = _insert(session, AutopayPlan, values)
    return row


def delete_plan(session: Session, plan_id: uuid.UUID) -> int:
    result = session.execute(delete(AutopayPlan).where(AutopayPlan.plan_id == plan_id))
    return int(getattr(result, "rowcount", 0) or 0)


# --- mandates -------------------------------------------------------------------------------------


def insert_mandate(session: Session, **values: Any) -> AutopayMandate:
    row: AutopayMandate = _insert(session, AutopayMandate, values)
    return row


def get_mandate(
    session: Session, mandate_id: uuid.UUID, *, lock: bool = False
) -> AutopayMandate | None:
    row: AutopayMandate | None = _get(session, AutopayMandate, mandate_id, lock=lock)
    return row


def update_mandate(
    session: Session, mandate_id: uuid.UUID, values: Mapping[str, Any]
) -> AutopayMandate:
    row: AutopayMandate = _update(session, AutopayMandate, mandate_id, values)
    return row


def live_mandate(
    session: Session, account_id: uuid.UUID, *, lock: bool = False
) -> AutopayMandate | None:
    stmt = select(AutopayMandate).where(
        AutopayMandate.account_id == account_id, AutopayMandate.status.in_(LIVE)
    )
    if lock:
        stmt = stmt.with_for_update()
    row: AutopayMandate | None = session.scalars(
        stmt, execution_options={"populate_existing": True}
    ).one_or_none()
    return row


def latest_mandate(session: Session, account_id: uuid.UUID) -> AutopayMandate | None:
    stmt = (
        select(AutopayMandate)
        .where(AutopayMandate.account_id == account_id)
        .order_by(AutopayMandate.created_at.desc(), AutopayMandate.id.desc())
        .limit(1)
    )
    row: AutopayMandate | None = session.scalars(stmt).first()
    return row


def mandate_for_token(
    session: Session, token_id: str | None, customer_id: str | None
) -> AutopayMandate | None:
    """The mandate a provider token event names (by token, else by the mandate's own customer),
    locked."""
    conditions = []
    if token_id:
        conditions.append(AutopayMandate.provider_token_id == token_id)
    if customer_id:
        conditions.append(AutopayMandate.provider_customer_id == customer_id)
    if not conditions:
        return None
    stmt = (
        select(AutopayMandate)
        .where(or_(*conditions))
        .order_by(AutopayMandate.created_at.desc())
        .limit(1)
        .with_for_update()
    )
    row: AutopayMandate | None = session.scalars(
        stmt, execution_options={"populate_existing": True}
    ).first()
    return row


def mandates_with_status(session: Session, statuses: Collection[str]) -> list[AutopayMandate]:
    stmt = (
        select(AutopayMandate)
        .where(AutopayMandate.status.in_(list(statuses)))
        .order_by(AutopayMandate.created_at, AutopayMandate.id)
    )
    return list(session.scalars(stmt))


def list_mandates(
    session: Session,
    *,
    statuses: Collection[str] | None,
    account_ids: Collection[uuid.UUID] | None,
    after: tuple[dt.datetime, uuid.UUID] | None,
    limit: int,
) -> list[AutopayMandate]:
    stmt = select(AutopayMandate)
    if statuses:
        stmt = stmt.where(AutopayMandate.status.in_(list(statuses)))
    if account_ids is not None:
        stmt = stmt.where(AutopayMandate.account_id.in_(list(account_ids)))
    if after is not None:
        stmt = stmt.where(
            tuple_(AutopayMandate.created_at, AutopayMandate.id) < tuple_(after[0], after[1])
        )
    stmt = stmt.order_by(AutopayMandate.created_at.desc(), AutopayMandate.id.desc()).limit(limit)
    return list(session.scalars(stmt))


def accounts_by_id(
    session: Session, account_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, StudentFeeAccount]:
    if not account_ids:
        return {}
    stmt = select(StudentFeeAccount).where(StudentFeeAccount.id.in_(list(account_ids)))
    return {a.id: a for a in session.scalars(stmt)}


def account_ids_of_students(
    session: Session, student_ids: Collection[uuid.UUID]
) -> list[uuid.UUID]:
    if not student_ids:
        return []
    stmt = select(StudentFeeAccount.id).where(StudentFeeAccount.student_id.in_(list(student_ids)))
    return list(session.scalars(stmt))


def mandates_of_accounts(
    session: Session, account_ids: Collection[uuid.UUID]
) -> list[AutopayMandate]:
    if not account_ids:
        return []
    stmt = (
        select(AutopayMandate)
        .where(AutopayMandate.account_id.in_(list(account_ids)))
        .order_by(AutopayMandate.created_at.desc(), AutopayMandate.id.desc())
    )
    return list(session.scalars(stmt))


def mandates_of_guardian(session: Session, guardian_id: uuid.UUID) -> list[AutopayMandate]:
    stmt = (
        select(AutopayMandate)
        .where(AutopayMandate.guardian_id == guardian_id)
        .order_by(AutopayMandate.created_at.desc(), AutopayMandate.id.desc())
    )
    return list(session.scalars(stmt))


# --- debits ---------------------------------------------------------------------------------------


def insert_debit(session: Session, **values: Any) -> AutopayDebit:
    row: AutopayDebit = _insert(session, AutopayDebit, values)
    return row


def get_debit(session: Session, debit_id: uuid.UUID, *, lock: bool = False) -> AutopayDebit | None:
    row: AutopayDebit | None = _get(session, AutopayDebit, debit_id, lock=lock)
    return row


def update_debit(session: Session, debit_id: uuid.UUID, values: Mapping[str, Any]) -> AutopayDebit:
    row: AutopayDebit = _update(session, AutopayDebit, debit_id, values)
    return row


def debit_by_order(session: Session, order_id: str, *, lock: bool = False) -> AutopayDebit | None:
    stmt = select(AutopayDebit).where(AutopayDebit.provider_order_id == order_id)
    if lock:
        stmt = stmt.with_for_update()
    row: AutopayDebit | None = session.scalars(
        stmt, execution_options={"populate_existing": True}
    ).one_or_none()
    return row


def debits_of_mandates(
    session: Session, mandate_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, list[AutopayDebit]]:
    out: dict[uuid.UUID, list[AutopayDebit]] = {m: [] for m in mandate_ids}
    if not mandate_ids:
        return out
    stmt = (
        select(AutopayDebit)
        .where(AutopayDebit.mandate_id.in_(list(mandate_ids)))
        .order_by(AutopayDebit.instalment_no, AutopayDebit.attempt_no)
    )
    for row in session.scalars(stmt):
        out.setdefault(row.mandate_id, []).append(row)
    return out


def open_debits(session: Session, mandate_id: uuid.UUID) -> list[AutopayDebit]:
    stmt = (
        select(AutopayDebit)
        .where(AutopayDebit.mandate_id == mandate_id, AutopayDebit.status == "notified")
        .with_for_update()
    )
    return list(session.scalars(stmt, execution_options={"populate_existing": True}))


def stale_debits(session: Session, before: dt.datetime) -> list[AutopayDebit]:
    stmt = (
        select(AutopayDebit)
        .where(AutopayDebit.status == "notified", AutopayDebit.notified_at < before)
        .order_by(AutopayDebit.notified_at)
    )
    return list(session.scalars(stmt))


def debit_ids_of_receipts(session: Session, receipt_ids: Collection[uuid.UUID]) -> set[uuid.UUID]:
    if not receipt_ids:
        return set()
    stmt = select(AutopayDebit.receipt_id).where(AutopayDebit.receipt_id.in_(list(receipt_ids)))
    return {v for v in session.scalars(stmt) if v is not None}


# --- export ---------------------------------------------------------------------------------------


def export_tables(session: Session) -> list[RecordTable]:
    """The Autopay tables for the full data export (FR-FEE-027, FR-FEE-198): every column (no
    secret or payer detail is stored)."""
    out: list[RecordTable] = []
    for model in AUTOPAY_MODELS:
        table = model.__table__
        if not isinstance(table, Table):  # pragma: no cover - declarative tables
            raise TypeError(model.__name__)
        out.append(
            dump_table(session, table, name=f"fees_{table.name}", order_by=("created_at", "id"))
        )
    return out


def account_debits(session: Session, account_ids: Sequence[uuid.UUID]) -> list[AutopayDebit]:
    if not account_ids:
        return []
    stmt = (
        select(AutopayDebit)
        .where(AutopayDebit.account_id.in_(list(account_ids)))
        .order_by(AutopayDebit.due_on.desc(), AutopayDebit.attempt_no.desc())
    )
    return list(session.scalars(stmt))


__all__ = ["LIVE", "translate_db_error"]
