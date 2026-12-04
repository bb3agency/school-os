"""Migration 0156_q5_papers upgrades and downgrades (invariant 12; FR-QA5-061).

Runs on a separate, freshly bootstrapped database so the shared test database is untouched.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, make_url, text

pytestmark = pytest.mark.db
REVISION = "0156_q5_papers"
NAME = "schoolos_migration_0156"


def test_FR_QA5_061_one_live_tc_per_stay_goes_up_and_down(
    test_database: object, make_alembic_config: Callable[[str], Config]
) -> None:
    url = test_database.create_fresh(NAME)  # type: ignore[attr-defined]
    cfg = make_alembic_config(url)
    admin_url = make_url(test_database.admin_url)  # type: ignore[attr-defined]
    admin = create_engine(admin_url.set(database=NAME))

    def indexes() -> set[str]:
        with admin.connect() as c:
            return set(
                c.execute(
                    text(
                        "SELECT indexname FROM pg_indexes WHERE schemaname = 'sis' "
                        "AND indexname LIKE 'certificates_one_live_tc%'"
                    )
                ).scalars()
            )

    def may_update() -> bool:
        with admin.connect() as c:
            return bool(
                c.execute(
                    text(
                        "SELECT has_column_privilege('sos_app', 'sis.certificates', 'tc_stay', "
                        "'UPDATE')"
                    )
                ).scalar_one()
            )

    command.upgrade(cfg, REVISION)
    assert indexes() == {"certificates_one_live_tc_per_stay"}
    assert may_update() is False  # what was requested never changes
    command.downgrade(cfg, "-1")
    assert indexes() == {"certificates_one_live_tc"}
    command.upgrade(cfg, REVISION)
    assert indexes() == {"certificates_one_live_tc_per_stay"}
    admin.dispose()
