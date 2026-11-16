"""Migration 0135_f9_followups upgrades and downgrades cleanly (invariant 12; wave F10;
FR-FEE-266..275).

Runs on a separate, freshly bootstrapped database so the shared test database is untouched.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

pytestmark = pytest.mark.db
TABLE = "sibling_suggestion_notices"


def _exists(url: str) -> bool:
    engine = create_engine(url)
    try:
        with engine.connect() as c:
            found: object = c.execute(
                text("SELECT to_regclass('fin.sibling_suggestion_notices') IS NOT NULL")
            ).scalar_one()
    finally:
        engine.dispose()
    return bool(found)


def _rls(url: str) -> tuple[bool, bool]:
    engine = create_engine(url)
    try:
        with engine.connect() as c:
            row = c.execute(
                text(
                    "SELECT relrowsecurity, relforcerowsecurity FROM pg_class c JOIN "
                    "pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'fin' AND "
                    "c.relname = :t"
                ),
                {"t": TABLE},
            ).one()
    finally:
        engine.dispose()
    return bool(row[0]), bool(row[1])


def test_0135_upgrade_downgrade_upgrade(
    test_database: object, make_alembic_config: Callable[[str], Config]
) -> None:
    db = "schoolos_migration_0135"
    url = test_database.create_fresh(db)  # type: ignore[attr-defined]
    cfg = make_alembic_config(url)
    admin = (
        make_url(test_database.admin_url)  # type: ignore[attr-defined]
        .set(database=db)
        .render_as_string(hide_password=False)
    )
    command.upgrade(cfg, "0135_f9_followups")
    assert _exists(admin)
    assert _rls(admin) == (True, True)
    command.downgrade(cfg, "0132_followups")
    assert not _exists(admin)
    command.upgrade(cfg, "0135_f9_followups")
    assert _exists(admin)
