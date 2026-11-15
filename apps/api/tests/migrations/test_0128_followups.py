"""Migration 0128_followups upgrades and downgrades cleanly (invariant 12; wave F9;
FR-DISC-020).

Runs on a separate, freshly bootstrapped database so the shared test database is untouched.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

pytestmark = pytest.mark.db


def _columns(url: str, schema: str, table: str) -> set[str]:
    engine = create_engine(url)
    with engine.connect() as c:
        names: set[str] = set(
            c.execute(
                text(
                    "SELECT a.attname FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid "
                    "JOIN pg_namespace n ON n.oid = c.relnamespace "
                    "WHERE n.nspname = :s AND c.relname = :t AND a.attnum > 0 "
                    "AND NOT a.attisdropped"
                ),
                {"s": schema, "t": table},
            ).scalars()
        )
    engine.dispose()
    return names


def test_0128_upgrade_downgrade_upgrade(
    test_database: object, make_alembic_config: Callable[[str], Config]
) -> None:
    url = test_database.create_fresh("schoolos_migration_0128")  # type: ignore[attr-defined]
    cfg = make_alembic_config(url)
    command.upgrade(cfg, "0128_followups")
    assert "teacher_count_source" in _columns(url, "ops", "disclosure_drafts")

    command.downgrade(cfg, "0127_whatsapp_relay")
    assert "teacher_count_source" not in _columns(url, "ops", "disclosure_drafts")

    command.upgrade(cfg, "0128_followups")
    assert "teacher_count_source" in _columns(url, "ops", "disclosure_drafts")
