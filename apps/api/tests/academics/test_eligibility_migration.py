"""Migration 0128_attendance_eligibility upgrades and downgrades cleanly (invariant 12; FT-07;
FR-ATT-054).

Runs on a separate, freshly bootstrapped database so the shared test database is untouched.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

pytestmark = pytest.mark.db

TABLES = {"attendance_condonations", "attendance_eligibility_settings"}


def _state(url: str) -> tuple[set[str], set[tuple[bool, bool]]]:
    engine = create_engine(url)
    with engine.connect() as c:
        tables: set[str] = set(
            c.execute(
                text(
                    "SELECT tablename FROM pg_tables WHERE schemaname = 'sis' "
                    "AND tablename IN ('attendance_condonations', "
                    "'attendance_eligibility_settings')"
                )
            ).scalars()
        )
        flags = {
            (bool(r[0]), bool(r[1]))
            for r in c.execute(
                text(
                    "SELECT relrowsecurity, relforcerowsecurity FROM pg_class "
                    "WHERE relname IN ('attendance_condonations', "
                    "'attendance_eligibility_settings')"
                )
            )
        }
    engine.dispose()
    return tables, flags


def test_FR_ATT_054_upgrade_downgrade_upgrade(
    test_database: object, make_alembic_config: Callable[[str], Config]
) -> None:
    url = test_database.create_fresh("schoolos_migration_0128")  # type: ignore[attr-defined]
    cfg = make_alembic_config(url)
    command.upgrade(cfg, "0128_attendance_eligibility")
    tables, flags = _state(url)
    assert tables == TABLES
    assert flags == {(True, True)}

    command.downgrade(cfg, "0127_whatsapp_relay")
    assert _state(url) == (set(), set())

    command.upgrade(cfg, "0128_attendance_eligibility")
    assert _state(url)[0] == TABLES
