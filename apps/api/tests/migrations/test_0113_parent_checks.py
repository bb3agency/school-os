"""Migration 0113_parent_checks upgrades and downgrades cleanly (invariant 12; FR-DPDP-073,
lead decision D89).

Runs on a separate, freshly bootstrapped database so the shared test database is untouched.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

pytestmark = pytest.mark.db

TABLES = ("consents", "apaar_consents")


OID = "(SELECT oid FROM pg_class WHERE relname = :t AND relnamespace = 'sis'::regnamespace)"


def _state(url: str, table: str) -> tuple[bool, bool, dict[str, str], set[str]]:
    """(column exists, column nullable, parent_check CHECKs by name, append-only guards: user
    trigger names plus ``sos_app:<privilege>`` for each change privilege the app holds)."""
    engine = create_engine(url)
    with engine.connect() as c:
        column = c.execute(
            text(
                "SELECT NOT attnotnull FROM pg_attribute WHERE attname = 'parent_check' "
                f"AND NOT attisdropped AND attrelid = {OID}"
            ),
            {"t": table},
        ).one_or_none()
        checks = {
            str(r[0]): str(r[1])
            for r in c.execute(
                text(
                    "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint "
                    f"WHERE conrelid = {OID} AND conname LIKE '%parent_check%'"
                ),
                {"t": table},
            )
        }
        triggers = {
            str(r[0])
            for r in c.execute(
                text(f"SELECT tgname FROM pg_trigger WHERE NOT tgisinternal AND tgrelid = {OID}"),
                {"t": table},
            )
        }
        for privilege in ("UPDATE", "DELETE", "TRUNCATE"):
            held: bool = c.execute(
                text(f"SELECT has_table_privilege('sos_app', {OID}, '{privilege}')"),
                {"t": table},
            ).scalar_one()
            if held:
                triggers.add(f"sos_app:{privilege}")
    engine.dispose()
    return column is not None, column is not None and bool(column[0]), checks, triggers


def test_FR_DPDP_073_parent_check_column_upgrade_downgrade(
    test_database: object, make_alembic_config: Callable[[str], Config]
) -> None:
    url = test_database.create_fresh("schoolos_migration_0113")  # type: ignore[attr-defined]
    cfg = make_alembic_config(url)
    command.upgrade(cfg, "0112_upi_autopay")
    before = {t: _state(url, t)[3] for t in TABLES}
    # Append-only before 0113: no change privilege for the app; sis.consents also has a trigger.
    assert not any(g.startswith("sos_app:") for g in set().union(*before.values())), before
    assert "consents_append_only" in before["consents"]

    command.upgrade(cfg, "0113_parent_checks")
    for table in TABLES:
        exists, nullable, checks, triggers = _state(url, table)
        assert exists, table
        assert nullable, table
        known = checks[f"{table}_parent_check_known"]
        assert "guardian_on_record" in known
        assert "identity_document_seen" in known
        assert "guardian_id IS NOT NULL" in checks[f"{table}_parent_check_guardian"]
        assert triggers == before[table], "the append-only triggers are unchanged"

    command.downgrade(cfg, "0112_upi_autopay")
    for table in TABLES:
        exists, _, checks, triggers = _state(url, table)
        assert not exists, table
        assert checks == {}, table
        assert triggers == before[table]
