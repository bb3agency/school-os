"""Migration 0157_q5_records2 upgrades and downgrades (invariant 12; FR-QA5-211, FR-RDY-008).

Runs on a separate, freshly bootstrapped database so the shared test database is untouched.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, make_url, text

pytestmark = pytest.mark.db
REVISION = "0157_q5_records2"
NAME = "schoolos_migration_0157"


def test_FR_QA5_211_reminders_once_per_closing_date_goes_up_and_down(
    test_database: object, make_alembic_config: Callable[[str], Config]
) -> None:
    url = test_database.create_fresh(NAME)  # type: ignore[attr-defined]
    cfg = make_alembic_config(url)
    admin_url = make_url(test_database.admin_url)  # type: ignore[attr-defined]
    admin = create_engine(admin_url.set(database=NAME))

    def columns() -> list[str]:
        with admin.connect() as c:
            return list(
                c.execute(
                    text(
                        "SELECT a.attname FROM pg_constraint k "
                        "JOIN LATERAL unnest(k.conkey) WITH ORDINALITY AS u(n, i) ON true "
                        "JOIN pg_attribute a ON a.attrelid = k.conrelid AND a.attnum = u.n "
                        "WHERE k.conname = 'portal_reminders_once' ORDER BY u.i"
                    )
                ).scalars()
            )

    base = ["tenant_id", "academic_year_id", "event_key", "lead_day"]
    command.upgrade(cfg, REVISION)
    assert columns() == [*base, "closes_on"]
    command.downgrade(cfg, "-1")
    assert columns() == base
    command.upgrade(cfg, REVISION)
    assert columns() == [*base, "closes_on"]
    admin.dispose()
