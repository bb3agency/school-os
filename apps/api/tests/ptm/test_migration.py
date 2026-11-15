"""Migration 0119_ptm_pack upgrades and downgrades cleanly (invariant 12; FR-PTM-027).

Runs on a separate, freshly bootstrapped database so the shared test database is untouched.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

pytestmark = pytest.mark.db

TABLES = ("ptm_events", "ptm_sections", "ptm_slots")


def _state(url: str) -> tuple[set[str], str, str]:
    engine = create_engine(url)
    with engine.connect() as c:
        tables: set[str] = set(
            c.execute(
                text(
                    "SELECT tablename FROM pg_tables "
                    "WHERE schemaname = 'sis' AND tablename LIKE 'ptm_%'"
                )
            ).scalars()
        )
        purposes: str = c.execute(
            text(
                "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                "WHERE conname = 'messages_purpose_check'"
            )
        ).scalar_one()
        kinds: str = c.execute(
            text(
                "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                "WHERE conname = 'exports_kind_check'"
            )
        ).scalar_one()
    engine.dispose()
    return tables, purposes, kinds


def test_FR_PTM_027_upgrade_downgrade_upgrade(
    test_database: object, make_alembic_config: Callable[[str], Config]
) -> None:
    url = test_database.create_fresh("schoolos_migration_0119")  # type: ignore[attr-defined]
    cfg = make_alembic_config(url)
    command.upgrade(cfg, "0119_ptm_pack")
    tables, purposes, kinds = _state(url)
    assert tables == set(TABLES)
    assert "ptm_invitation" in purposes
    assert "exam_fee_reminder" in purposes  # repaired: 0117 had left it out
    assert "ptm_pack" in kinds
    engine = create_engine(url)
    with engine.connect() as c:
        flags = c.execute(
            text(
                "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class "
                "WHERE relname IN ('ptm_events', 'ptm_sections', 'ptm_slots')"
            )
        ).all()
    engine.dispose()
    assert {(r[1], r[2]) for r in flags} == {(True, True)}

    command.downgrade(cfg, "0118_board_marks")
    tables, purposes, kinds = _state(url)
    assert tables == set()
    assert "ptm_invitation" not in purposes
    assert "exam_fee_reminder" in purposes
    assert "ptm_pack" not in kinds

    command.upgrade(cfg, "0119_ptm_pack")
    assert _state(url)[0] == set(TABLES)
