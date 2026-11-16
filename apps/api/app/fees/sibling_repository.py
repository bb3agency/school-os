"""Database access for sibling concessions (FR-FEE-226..245). Only ``app.fees`` modules call this
module.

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

from sqlalchemy import Table, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.errors import Conflict, DomainError
from app.core.record_tables import dump_table
from app.core.records import RecordTable
from app.fees.models import Adjustment, Concession, LedgerEntry
from app.fees.money import ZERO
from app.fees.sibling_models import (
    SIBLING_MODELS,
    SiblingConcessionEnd,
    SiblingConcessionLink,
    SiblingRule,
    SiblingSuggestionNotice,
)

Key = tuple[int, uuid.UUID]

_CONFLICTS: dict[str, tuple[str, str]] = {
    "sibling_rules_one_per_school": (
        "sibling_rule_exists",
        "The school's sibling rule was just saved by someone else. Reload it and try again.",
    ),
    "sibling_concession_links_concession_once": (
        "already_linked",
        "This concession request already came from a sibling suggestion.",
    ),
}


def translate_db_error(exc: DBAPIError) -> DomainError | None:
    """Map a PostgreSQL error to a domain error (never echoes values); ``None`` if unexpected."""
    constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", None) or ""
    if constraint in _CONFLICTS:
        code, message = _CONFLICTS[constraint]
        return Conflict(message, code=code)
    return None


def _tenant(session: Session) -> uuid.UUID:
    value: object = session.execute(text("SELECT core.current_tenant()")).scalar_one()
    return uuid.UUID(str(value))


def _insert(session: Session, model: Any, values: Mapping[str, Any]) -> Any:
    return session.scalars(
        pg_insert(model).values(tenant_id=_tenant(session), **values).returning(model)
    ).one()


# --- the rule ------------------------------------------------------------------------------------


def get_rule(session: Session, *, lock: bool = False) -> SiblingRule | None:
    stmt = select(SiblingRule)
    if lock:
        stmt = stmt.with_for_update()
    return session.scalars(stmt, execution_options={"populate_existing": True}).one_or_none()


def insert_rule(session: Session, values: Mapping[str, Any]) -> SiblingRule:
    row: SiblingRule = _insert(session, SiblingRule, values)
    return row


def update_rule(session: Session, row_id: uuid.UUID, values: Mapping[str, Any]) -> SiblingRule:
    stmt = (
        update(SiblingRule)
        .where(SiblingRule.id == row_id)
        .values(**values, version=SiblingRule.version + 1)
        .returning(SiblingRule)
        .execution_options(synchronize_session=False)
    )
    row: SiblingRule = session.scalars(stmt, execution_options={"populate_existing": True}).one()
    return row


# --- links and ends ------------------------------------------------------------------------------


def insert_link(session: Session, values: Mapping[str, Any]) -> SiblingConcessionLink:
    row: SiblingConcessionLink = _insert(session, SiblingConcessionLink, values)
    return row


def insert_end(session: Session, values: Mapping[str, Any]) -> SiblingConcessionEnd:
    row: SiblingConcessionEnd = _insert(session, SiblingConcessionEnd, values)
    return row


def links_of_accounts(
    session: Session, account_ids: Collection[uuid.UUID]
) -> list[SiblingConcessionLink]:
    if not account_ids:
        return []
    stmt = (
        select(SiblingConcessionLink)
        .where(SiblingConcessionLink.account_id.in_(list(account_ids)))
        .order_by(SiblingConcessionLink.created_at, SiblingConcessionLink.id)
    )
    return list(session.scalars(stmt))


def ends_of_links(
    session: Session, link_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, list[tuple[SiblingConcessionEnd, Adjustment]]]:
    """Per link, its reversal requests with their adjustments."""
    if not link_ids:
        return {}
    stmt = (
        select(SiblingConcessionEnd, Adjustment)
        .join(
            Adjustment,
            (Adjustment.tenant_id == SiblingConcessionEnd.tenant_id)
            & (Adjustment.id == SiblingConcessionEnd.adjustment_id),
        )
        .where(SiblingConcessionEnd.link_id.in_(list(link_ids)))
        .order_by(SiblingConcessionEnd.created_at, SiblingConcessionEnd.id)
    )
    out: dict[uuid.UUID, list[tuple[SiblingConcessionEnd, Adjustment]]] = defaultdict(list)
    for end, adjustment in session.execute(stmt).all():
        out[end.link_id].append((end, adjustment))
    return dict(out)


def sibling_concessions_of_accounts(
    session: Session, account_ids: Collection[uuid.UUID]
) -> list[Concession]:
    """Every ``sibling`` concession (by rule or by hand) of the accounts, newest first."""
    if not account_ids:
        return []
    stmt = (
        select(Concession)
        .where(
            Concession.account_id.in_(list(account_ids)),
            Concession.concession_type == "sibling",
        )
        .order_by(Concession.requested_at.desc(), Concession.id.desc())
    )
    return list(session.scalars(stmt))


def conceded_lines(
    session: Session, concession_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, dict[Key, Decimal]]:
    """Per approved concession, what its ledger entries took off each (instalment, head) line
    (positive amounts)."""
    if not concession_ids:
        return {}
    stmt = select(
        LedgerEntry.concession_id,
        LedgerEntry.instalment_no,
        LedgerEntry.head_id,
        LedgerEntry.amount,
    ).where(
        LedgerEntry.concession_id.in_(list(concession_ids)),
        LedgerEntry.entry_kind == "concession",
    )
    out: dict[uuid.UUID, dict[Key, Decimal]] = defaultdict(lambda: defaultdict(lambda: ZERO))
    for concession_id, instalment_no, head_id, amount in session.execute(stmt).all():
        if concession_id is None or head_id is None:
            continue
        out[concession_id][(int(instalment_no), head_id)] += -Decimal(amount)
    return {k: dict(v) for k, v in out.items()}


# --- notices of new suggestions (FR-FEE-266..275) -------------------------------------------------


def record_notices(session: Session, rows: list[Mapping[str, Any]]) -> set[uuid.UUID]:
    """Insert one notice per family not told yet for its rule version and year; returns the
    family keys inserted now (a concurrent run that told a family first wins, the other skips
    it: ``ON CONFLICT DO NOTHING`` on ``sibling_suggestion_notices_once``)."""
    if not rows:
        return set()
    tenant = _tenant(session)
    stmt = (
        pg_insert(SiblingSuggestionNotice)
        .values([{"tenant_id": tenant, **r} for r in rows])
        .on_conflict_do_nothing(constraint="sibling_suggestion_notices_once")
        .returning(SiblingSuggestionNotice.family_key)
    )
    return set(session.scalars(stmt))


# --- export --------------------------------------------------------------------------------------


def export_tables(session: Session) -> list[RecordTable]:
    """The sibling concession tables for the full data export (FR-FEE-027)."""
    out: list[RecordTable] = []
    for model in SIBLING_MODELS:
        table = model.__table__
        if not isinstance(table, Table):  # pragma: no cover - declarative tables
            raise TypeError(model.__name__)
        out.append(
            dump_table(session, table, name=f"fees_{table.name}", order_by=("created_at", "id"))
        )
    return out


__all__ = [
    "conceded_lines",
    "ends_of_links",
    "export_tables",
    "get_rule",
    "insert_end",
    "insert_link",
    "insert_rule",
    "links_of_accounts",
    "record_notices",
    "sibling_concessions_of_accounts",
    "translate_db_error",
    "update_rule",
]
