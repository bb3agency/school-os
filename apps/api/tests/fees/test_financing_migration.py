"""0115_fee_financing: downgrade and upgrade round trip (CLAUDE.md §6.12; ADR-0063; docs/05
§15.1d).

A fresh database is migrated to head, walked down to ``0109_absence_replies`` (the financing
tables go, the 0058 receipt-mode and cancellation-reason checks come back) and up again. The
downgrade guard (refused while a ``financing`` receipt or a ``financing_clawback`` cancellation
exists) is exercised by ``test_INV_12_downgrade_guard_refuses_financing_rows``.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError

pytestmark = pytest.mark.db
DB = "schoolos_fees_financing_migration"
PREVIOUS = "0109_absence_replies"
TABLES = {
    "financing_settings",
    "financing_partners",
    "financed_payments",
    "financing_settlement_imports",
    "financing_settlement_lines",
    "financing_cost_entries",
}


def _tables(url: str) -> set[str]:
    engine = create_engine(url)
    try:
        with engine.connect() as c:
            rows = c.execute(text("SELECT tablename FROM pg_tables WHERE schemaname = 'fin'"))
            return set(rows.scalars()) & TABLES
    finally:
        engine.dispose()


def test_INV_12_financing_round_trip(
    test_database: Any, make_alembic_config: Callable[[str], Config]
) -> None:
    url = test_database.create_fresh(DB)
    cfg = make_alembic_config(url)
    admin_url = (
        make_url(test_database.admin_url).set(database=DB).render_as_string(hide_password=False)
    )
    command.upgrade(cfg, "head")
    assert _tables(admin_url) == TABLES
    command.downgrade(cfg, PREVIOUS)
    assert _tables(admin_url) == set()
    engine = create_engine(admin_url)
    try:
        with engine.connect() as c:
            check: Any = c.execute(
                text(
                    "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                    "WHERE conname = 'receipts_mode_check'"
                )
            ).scalar_one()
        assert "financing" not in check
    finally:
        engine.dispose()
    command.upgrade(cfg, "head")
    assert _tables(admin_url) == TABLES


def test_INV_12_downgrade_guard_refuses_financing_rows(admin_engine: Any) -> None:
    """The guard's own SQL, run against the shared test database inside a rolled-back
    transaction with one financing receipt visible to it."""
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[2] / "migrations" / "versions" / "0115_fee_financing.py"
    spec = importlib.util.spec_from_file_location("sos_migration_0110", path)
    assert spec is not None
    assert spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    with admin_engine.connect() as c:
        trans = c.begin()
        try:
            c.execute(text("CREATE TEMP TABLE receipts (mode text) ON COMMIT DROP"))
            c.execute(text("INSERT INTO receipts VALUES ('financing')"))
            guard = migration.DOWNGRADE_GUARD.replace("fin.receipts", "pg_temp.receipts")
            with pytest.raises(DBAPIError, match="irreversible"):
                c.execute(text(guard))
        finally:
            trans.rollback()
