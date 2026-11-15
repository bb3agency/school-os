"""Migration 0128_senior_secondary upgrades and downgrades cleanly (invariant 12; FR-SNR-039).

Runs on a separate, freshly bootstrapped database so the shared test database is untouched.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

pytestmark = pytest.mark.db

TABLES = {"senior_streams", "senior_stream_subjects", "senior_student_streams"}


def _state(url: str) -> tuple[set[str], set[tuple[bool, bool]], set[str], set[str]]:
    engine = create_engine(url)
    with engine.connect() as c:
        rows = c.execute(
            text(
                "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity FROM pg_class c "
                "JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = 'sis' AND c.relkind = 'r' AND c.relname LIKE 'senior_%'"
            )
        ).all()
        policies: set[str] = set(
            c.execute(
                text(
                    "SELECT tablename FROM pg_policies "
                    "WHERE schemaname = 'sis' AND tablename LIKE 'senior_%'"
                )
            ).scalars()
        )
        grants: set[str] = set(
            c.execute(
                text(
                    "SELECT c.relname || ':' || a.privilege_type FROM pg_class c "
                    "JOIN pg_namespace n ON n.oid = c.relnamespace "
                    "CROSS JOIN LATERAL aclexplode(c.relacl) a "
                    "JOIN pg_roles r ON r.oid = a.grantee "
                    "WHERE n.nspname = 'sis' AND c.relname LIKE 'senior_%' "
                    "AND r.rolname = 'sos_app'"
                )
            ).scalars()
        )
    engine.dispose()
    return {r[0] for r in rows}, {(r[1], r[2]) for r in rows}, policies, grants


def test_FR_SNR_039_upgrade_downgrade_upgrade(
    test_database: object, make_alembic_config: Callable[[str], Config]
) -> None:
    url = test_database.create_fresh("schoolos_migration_0128")  # type: ignore[attr-defined]
    cfg = make_alembic_config(url)
    command.upgrade(cfg, "0128_senior_secondary")
    tables, flags, policies, grants = _state(url)
    assert tables == TABLES
    assert flags == {(True, True)}  # RLS ENABLE + FORCE on each
    assert policies == TABLES  # tenant_isolation and offboarding_purge on each
    # sos_app never truncates; streams and students' streams are never deleted by the app.
    assert not {g for g in grants if g.endswith(":TRUNCATE")}
    assert "senior_streams:DELETE" not in grants
    assert "senior_student_streams:DELETE" not in grants
    assert "senior_stream_subjects:DELETE" in grants

    command.downgrade(cfg, "0127_whatsapp_relay")
    tables, _flags, policies, _grants = _state(url)
    assert tables == set()
    assert policies == set()

    command.upgrade(cfg, "0128_senior_secondary")
    assert _state(url)[0] == TABLES
