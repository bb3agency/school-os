"""Migration 0123_committees upgrades and downgrades cleanly (invariant 12; FC-05; ADR-0068;
FR-CMT-029).

Runs on a separate, freshly bootstrapped database so the shared test database is untouched.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

pytestmark = pytest.mark.db

TABLES = {"committees", "committee_members", "committee_meetings"}


def _state(url: str) -> tuple[set[str], set[tuple[bool, bool]]]:
    engine = create_engine(url)
    with engine.connect() as c:
        tables: set[str] = set(
            c.execute(
                text(
                    "SELECT tablename FROM pg_tables "
                    "WHERE schemaname = 'ops' AND tablename LIKE 'committee%'"
                )
            ).scalars()
        )
        flags = {
            (bool(r[0]), bool(r[1]))
            for r in c.execute(
                text(
                    "SELECT relrowsecurity, relforcerowsecurity FROM pg_class "
                    "WHERE relname IN ('committees', 'committee_members', 'committee_meetings')"
                )
            )
        }
    engine.dispose()
    return tables, flags


def test_FR_CMT_029_upgrade_downgrade_upgrade(
    test_database: object, make_alembic_config: Callable[[str], Config]
) -> None:
    url = test_database.create_fresh("schoolos_migration_0123")  # type: ignore[attr-defined]
    cfg = make_alembic_config(url)
    command.upgrade(cfg, "0123_committees")
    tables, flags = _state(url)
    assert tables == TABLES
    assert flags == {(True, True)}

    command.downgrade(cfg, "0122_ptm_pack")
    assert _state(url) == (set(), set())

    command.upgrade(cfg, "0123_committees")
    assert _state(url)[0] == TABLES
