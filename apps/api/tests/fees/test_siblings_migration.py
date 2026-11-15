"""0131_sibling_concessions: downgrade and upgrade round trip (CLAUDE.md §6.12; FR-FEE-226..245;
docs/05 §15.1f).

A fresh database is migrated to head, walked down to ``0127_whatsapp_relay`` (the three sibling
tables go) and up again. The downgrade guard (refused while a sibling concession request exists)
is exercised against the shared test database in a rolled-back transaction.
"""

from __future__ import annotations

import importlib.util
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError

pytestmark = pytest.mark.db
DB = "schoolos_fees_siblings_migration"
PREVIOUS = "0127_whatsapp_relay"
TABLES = {"sibling_rules", "sibling_concession_links", "sibling_concession_ends"}


def _tables(url: str) -> set[str]:
    engine = create_engine(url)
    try:
        with engine.connect() as c:
            rows = c.execute(text("SELECT tablename FROM pg_tables WHERE schemaname = 'fin'"))
            return set(rows.scalars()) & TABLES
    finally:
        engine.dispose()


def test_INV_12_sibling_concessions_round_trip(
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
    command.upgrade(cfg, "head")
    assert _tables(admin_url) == TABLES


def _migration() -> Any:
    path = (
        Path(__file__).resolve().parents[2]
        / "migrations"
        / "versions"
        / "0131_sibling_concessions.py"
    )
    spec = importlib.util.spec_from_file_location("sos_migration_0131", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_INV_12_downgrade_guard_refuses_sibling_requests(admin_engine: Any) -> None:
    migration = _migration()
    with admin_engine.connect() as c:
        trans = c.begin()
        try:
            c.execute(text("CREATE TEMP TABLE sibling_concession_links (id int) ON COMMIT DROP"))
            c.execute(text("INSERT INTO pg_temp.sibling_concession_links VALUES (1)"))
            guard = migration.DOWNGRADE_GUARD.replace("fin.", "pg_temp.")
            with pytest.raises(DBAPIError, match="irreversible"):
                c.execute(text(guard))
        finally:
            trans.rollback()
