"""0136_fee_followups: downgrade and upgrade round trip (CLAUDE.md §6.12; FR-FEE-246..265;
docs/05 §15.1g).

A fresh database is migrated to head, walked down to ``0132_followups`` (the follow-up table and
the ``fee.followup.record`` permission go) and up again.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

pytestmark = pytest.mark.db
DB = "schoolos_fees_followups_migration"
PREVIOUS = "0132_followups"


def _shape(url: str) -> tuple[bool, bool]:
    engine = create_engine(url)
    try:
        with engine.connect() as c:
            table: Any = c.execute(
                text(
                    "SELECT count(*) FROM pg_tables WHERE schemaname = 'fin' "
                    "AND tablename = 'fee_followups'"
                )
            ).scalar_one()
            permission: Any = c.execute(
                text("SELECT count(*) FROM core.permissions WHERE key = 'fee.followup.record'")
            ).scalar_one()
            return bool(table), bool(permission)
    finally:
        engine.dispose()


def test_INV_12_fee_followups_round_trip(
    test_database: Any, make_alembic_config: Callable[[str], Config]
) -> None:
    url = test_database.create_fresh(DB)
    cfg = make_alembic_config(url)
    admin_url = (
        make_url(test_database.admin_url).set(database=DB).render_as_string(hide_password=False)
    )
    command.upgrade(cfg, "head")
    assert _shape(admin_url) == (True, True)
    command.downgrade(cfg, PREVIOUS)
    assert _shape(admin_url) == (False, False)
    command.upgrade(cfg, "head")
    assert _shape(admin_url) == (True, True)
