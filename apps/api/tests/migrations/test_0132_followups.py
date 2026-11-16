"""Migration 0132_followups upgrades and downgrades cleanly (invariant 12; wave F9;
FR-DISC-020, FR-PTM-031, FR-TALLY-031, FR-STF-041).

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


def _columns(url: str, schema: str, table: str) -> set[str]:
    engine = create_engine(url)
    with engine.connect() as c:
        names: set[str] = set(
            c.execute(
                text(
                    "SELECT a.attname FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid "
                    "JOIN pg_namespace n ON n.oid = c.relnamespace "
                    "WHERE n.nspname = :s AND c.relname = :t AND a.attnum > 0 "
                    "AND NOT a.attisdropped"
                ),
                {"s": schema, "t": table},
            ).scalars()
        )
    engine.dispose()
    return names


def _purpose_check(url: str) -> set[str]:
    engine = create_engine(url)
    with engine.connect() as c:
        definition: str = c.execute(
            text(
                "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                "WHERE conname = 'messages_purpose_check'"
            )
        ).scalar_one()
    engine.dispose()
    return set(re.findall(r"'([a-z_]+)'", definition))


def test_0132_upgrade_downgrade_upgrade(
    test_database: object, make_alembic_config: Callable[[str], Config]
) -> None:
    url = test_database.create_fresh("schoolos_migration_0132")  # type: ignore[attr-defined]
    cfg = make_alembic_config(url)
    command.upgrade(cfg, "0132_followups")
    assert "teacher_count_source" in _columns(url, "ops", "disclosure_drafts")
    assert {"sponsor_party", "sponsor_ledgers"} <= _columns(url, "ops", "tally_export_settings")
    assert "staff_member_id" in _columns(url, "ops", "privacy_requests")
    assert "ptm_cancelled" in _purpose_check(url)

    command.downgrade(cfg, "0127_whatsapp_relay")
    assert "teacher_count_source" not in _columns(url, "ops", "disclosure_drafts")
    assert not {"sponsor_party", "sponsor_ledgers"} & _columns(url, "ops", "tally_export_settings")
    assert "staff_member_id" not in _columns(url, "ops", "privacy_requests")
    check = _purpose_check(url)
    assert "ptm_cancelled" not in check
    assert {"exam_fee_reminder", "admission_appointment", "report_card", "ptm_invitation"} <= check

    command.upgrade(cfg, "0132_followups")
    assert "teacher_count_source" in _columns(url, "ops", "disclosure_drafts")
