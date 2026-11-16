"""Migration 0134_exam_seating upgrades and downgrades cleanly (invariant 12; ADR-0074;
FR-EXM-042).

Runs on a separate, freshly bootstrapped database so the shared test database is untouched.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

pytestmark = pytest.mark.db

REVISION = "0134_exam_seating"
PREVIOUS = "0132_followups"
TABLES = {
    "exam_schedule_entries",
    "exam_rooms",
    "seating_plans",
    "seating_plan_rooms",
    "seat_assignments",
    "invigilation_duties",
}
_IN = "(" + ", ".join(f"'{t}'" for t in sorted(TABLES)) + ")"


def _state(url: str) -> tuple[set[str], set[tuple[bool, bool]], bool]:
    engine = create_engine(url)
    with engine.connect() as c:
        tables: set[str] = set(
            c.execute(
                text(
                    "SELECT tablename FROM pg_tables WHERE schemaname = 'sis' "
                    f"AND tablename IN {_IN}"
                )
            ).scalars()
        )
        flags = {
            (bool(r[0]), bool(r[1]))
            for r in c.execute(
                text(
                    "SELECT c.relrowsecurity, c.relforcerowsecurity FROM pg_class c "
                    "JOIN pg_namespace n ON n.oid = c.relnamespace "
                    f"WHERE n.nspname = 'sis' AND c.relname IN {_IN}"
                )
            )
        }
        kind = bool(
            c.execute(
                text(
                    "SELECT pg_get_constraintdef(oid) LIKE '%hall_tickets%' FROM pg_constraint "
                    "WHERE conname = 'exports_kind_check'"
                )
            ).scalar_one()
        )
    engine.dispose()
    return tables, flags, kind


def test_FR_EXM_042_upgrade_downgrade_upgrade(
    test_database: object, make_alembic_config: Callable[[str], Config]
) -> None:
    url = test_database.create_fresh("schoolos_migration_0134")  # type: ignore[attr-defined]
    cfg = make_alembic_config(url)
    command.upgrade(cfg, REVISION)
    tables, flags, kind = _state(url)
    assert tables == TABLES
    assert flags == {(True, True)}
    assert kind is True

    command.downgrade(cfg, PREVIOUS)
    assert _state(url) == (set(), set(), False)

    command.upgrade(cfg, REVISION)
    assert _state(url)[0] == TABLES
