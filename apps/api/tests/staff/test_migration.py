"""Migration 0123_staff_register upgrades and downgrades cleanly (invariant 12; FR-STF-038).

Runs on a separate, freshly bootstrapped database so the shared test database is untouched.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

pytestmark = pytest.mark.db

TABLES = {"staff_members", "staff_verifications", "staff_trainings", "staff_training_attendees"}


def _state(url: str) -> tuple[set[str], set[tuple[bool, bool]], set[str]]:
    engine = create_engine(url)
    with engine.connect() as c:
        rows = c.execute(
            text(
                "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity FROM pg_class c "
                "JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = 'ops' AND c.relkind = 'r' AND c.relname LIKE 'staff_%'"
            )
        ).all()
        policies: set[str] = set(
            c.execute(
                text("SELECT tablename FROM pg_policies WHERE tablename LIKE 'staff_%'")
            ).scalars()
        )
    engine.dispose()
    return {r[0] for r in rows}, {(r[1], r[2]) for r in rows}, policies


def test_FR_STF_038_upgrade_downgrade_upgrade(
    test_database: object, make_alembic_config: Callable[[str], Config]
) -> None:
    url = test_database.create_fresh("schoolos_migration_0123")  # type: ignore[attr-defined]
    cfg = make_alembic_config(url)
    command.upgrade(cfg, "0123_staff_register")
    tables, flags, policies = _state(url)
    assert tables == TABLES
    assert flags == {(True, True)}
    assert policies == TABLES  # tenant_isolation and offboarding_purge on each

    command.downgrade(cfg, "0122_ptm_pack")
    tables, _flags, policies = _state(url)
    assert tables == set()
    assert policies == set()

    command.upgrade(cfg, "0123_staff_register")
    assert _state(url)[0] == TABLES
