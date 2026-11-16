"""Migration 0133_attendance_letters upgrades and downgrades cleanly (invariant 12; FT-07;
FR-ATT-063, FR-ATT-071).

Runs on a separate, freshly bootstrapped database so the shared test database is untouched.
"""

from __future__ import annotations

import re
from collections.abc import Callable

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

pytestmark = pytest.mark.db


def _state(url: str) -> tuple[bool, tuple[bool, bool] | None, set[str], bool]:
    """(table exists, (RLS, FORCE), purpose CHECK values, append-only trigger exists)."""
    engine = create_engine(url)
    with engine.connect() as c:
        exists = bool(
            c.execute(
                text(
                    "SELECT count(*) FROM pg_tables WHERE schemaname = 'sis' "
                    "AND tablename = 'attendance_letters'"
                )
            ).scalar_one()
        )
        flags = c.execute(
            text(
                "SELECT c.relrowsecurity, c.relforcerowsecurity FROM pg_class c "
                "JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = 'sis' AND c.relname = 'attendance_letters'"
            )
        ).one_or_none()
        definition: str = c.execute(
            text(
                "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                "WHERE conname = 'messages_purpose_check'"
            )
        ).scalar_one()
        trigger = bool(
            c.execute(
                text(
                    "SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
                    "WHERE n.nspname = 'sis' AND p.proname = 'tg_attendance_letters_append_only'"
                )
            ).scalar_one()
        )
    engine.dispose()
    return (
        exists,
        (bool(flags[0]), bool(flags[1])) if flags else None,
        set(re.findall(r"'([a-z_]+)'", definition)),
        trigger,
    )


def test_FR_ATT_063_upgrade_downgrade_upgrade(
    test_database: object, make_alembic_config: Callable[[str], Config]
) -> None:
    url = test_database.create_fresh("schoolos_migration_0134")  # type: ignore[attr-defined]
    cfg = make_alembic_config(url)
    command.upgrade(cfg, "0133_attendance_letters")
    exists, flags, purposes, trigger = _state(url)
    assert exists
    assert flags == (True, True)
    assert {"attendance_letter", "ptm_cancelled", "exam_fee_reminder"} <= purposes
    assert trigger

    command.downgrade(cfg, "0132_followups")
    exists, flags, purposes, trigger = _state(url)
    assert not exists
    assert flags is None
    assert "attendance_letter" not in purposes
    assert {"ptm_cancelled", "ptm_invitation", "report_card"} <= purposes
    assert not trigger

    command.upgrade(cfg, "0133_attendance_letters")
    assert _state(url)[0]
    assert "attendance_letter" in _state(url)[2]
