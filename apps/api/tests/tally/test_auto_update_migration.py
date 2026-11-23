"""0142_f16_edge: the agent's automatic-update switch (ADR-0079; FR-TALLY-055; CLAUDE.md §6.12).
Synthetic data only.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url

pytestmark = pytest.mark.db
DB = "schoolos_tally_auto_update_migration"
REVISION = "0142_f16_edge"


def _scalar(engine: Engine, sql: str, **params: Any) -> Any:
    with engine.connect() as c:
        return c.execute(text(sql), params).scalar_one()


def test_FR_TALLY_055_auto_update_defaults_off_and_only_that_column_is_newly_updatable(
    admin_engine: Engine,
) -> None:
    with admin_engine.connect() as c:
        col = c.execute(
            text(
                "SELECT is_nullable, column_default FROM information_schema.columns "
                "WHERE table_schema = 'ops' AND table_name = 'tally_devices' "
                "AND column_name = 'auto_update'"
            )
        ).one()
        updatable: set[str] = set(
            c.execute(
                text(
                    "SELECT column_name FROM information_schema.column_privileges "
                    "WHERE grantee = 'sos_app' AND table_schema = 'ops' "
                    "AND table_name = 'tally_devices' AND privilege_type = 'UPDATE'"
                )
            ).scalars()
        )
    assert col == ("NO", "false")
    assert "auto_update" in updatable
    assert not {"tenant_id", "enrolled_by", "enrolment_code_id", "id"} & updatable


def test_CLAUDE_6_12_auto_update_migration_reversible_with_data(
    test_database: Any, make_alembic_config: Callable[[str], Config]
) -> None:
    url = test_database.create_at_head(DB)
    cfg = make_alembic_config(url)
    admin = create_engine(
        make_url(test_database.admin_url).set(database=DB).render_as_string(hide_password=False)
    )
    try:
        before = ScriptDirectory.from_config(cfg).get_revision(REVISION).down_revision
        assert before == "0141_f14_ports"
        t, user, code, device = (uuid.uuid4() for _ in range(4))
        with admin.begin() as c:
            c.execute(
                text(
                    "INSERT INTO core.tenants (id, code, name, status) "
                    "VALUES (:t, 'auto-update-test', 'Synthetic School', 'active')"
                ),
                {"t": t},
            )
            c.execute(
                text(
                    "INSERT INTO core.users (id, email, idp_subject, display_name) "
                    "VALUES (:u, :e, CAST(:u AS text), 'Synthetic Owner')"
                ),
                {"u": user, "e": f"auto-update-{user}@example.test"},
            )
            c.execute(
                text(
                    "INSERT INTO ops.tally_enrolment_codes (id, tenant_id, code_hash, "
                    "device_name, created_by, expires_at) VALUES (:i, :t, :h, 'PC', :u, "
                    "now() + interval '30 minutes')"
                ),
                {"i": code, "t": t, "h": uuid.uuid4().bytes * 2, "u": user},
            )
            c.execute(
                text(
                    "INSERT INTO ops.tally_devices (id, tenant_id, name, enrolment_code_id, "
                    "key_id, key_ciphertext, enrolled_by, auto_update) VALUES (:i, :t, 'PC', "
                    ":c, 'tdk-abcdefghijklmnopqrst', '\\x01', :u, true)"
                ),
                {"i": device, "t": t, "c": code, "u": user},
            )
        command.downgrade(cfg, before)
        assert (
            _scalar(
                admin,
                "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'ops' "
                "AND table_name = 'tally_devices' AND column_name = 'auto_update'",
            )
            == 0
        )
        assert _scalar(admin, "SELECT count(*) FROM ops.tally_devices") == 1
        command.upgrade(cfg, "head")
        # Back to the safe value: notify only.
        assert _scalar(admin, "SELECT auto_update FROM ops.tally_devices") is False
    finally:
        admin.dispose()
