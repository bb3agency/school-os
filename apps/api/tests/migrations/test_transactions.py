"""An upgrade commits each migration, a downgrade is one transaction (NFR-MNT-009; docs/05 §14).

The real ``migrations/env.py`` runs three made-up migrations placed on top of the head: an index
built ``CONCURRENTLY``, one that writes, and one that fails.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, create_engine, text

pytestmark = pytest.mark.db

TEMPLATE = """
from alembic import op

revision = "{revision}"
down_revision = "{down}"
branch_labels = None
depends_on = None


def upgrade() -> None:
    {up}


def downgrade() -> None:
    {down_sql}
"""
INDEX = """with op.get_context().autocommit_block():
        op.execute("SET lock_timeout = 0")
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS ops.zz_synthetic")
        op.execute("CREATE INDEX CONCURRENTLY zz_synthetic ON ops.outbox (tenant_id, seen_at)")
        op.execute("SET lock_timeout = '5s'")"""
FAIL = 'op.execute("CREATE TABLE ops.zz_three (id int); SELECT 1 / 0")'


@pytest.fixture
def extended(tmp_path: Path, make_alembic_config: Callable[[str], Config]) -> Callable[..., Config]:
    """The project's Alembic configuration with more migrations after the head."""

    def build(url: str, *migrations: tuple[str, str, str]) -> Config:
        cfg = make_alembic_config(url)
        down = ScriptDirectory.from_config(cfg).get_current_head()
        for revision, up, down_sql in migrations:
            body = TEMPLATE.format(revision=revision, down=down, up=up, down_sql=down_sql)
            (tmp_path / f"{revision}.py").write_text(body, encoding="utf-8")
            down = revision
        own = Path(str(cfg.get_main_option("script_location"))) / "versions"
        cfg.set_main_option("path_separator", "newline")
        cfg.set_main_option("version_locations", f"{own}\n{tmp_path}")
        return cfg

    return build


def _state(engine: Engine) -> tuple[str, bool, bool, bool]:
    """The revision the database is at, and whether the index and the tables two and three exist."""
    with engine.connect() as c:
        c.execute(text("SET ROLE sos_owner"))
        return tuple(
            c.execute(
                text(
                    "SELECT (SELECT version_num FROM ops.alembic_version), "
                    "to_regclass('ops.zz_synthetic') IS NOT NULL, "
                    "to_regclass('ops.zz_two') IS NOT NULL, to_regclass('ops.zz_three') IS NOT NULL"
                )
            ).one()
        )


def test_NFR_MNT_009_upgrade_keeps_what_it_finished_and_downgrade_is_all_or_nothing(
    test_database: object, extended: Callable[..., Config]
) -> None:
    url = test_database.create_at_head("schoolos_per_migration")  # type: ignore[attr-defined]
    cfg = extended(
        url,
        ("zz_one", INDEX, 'op.execute("DROP INDEX ops.zz_synthetic")'),
        ("zz_two", 'op.execute("CREATE TABLE ops.zz_two (id int)")', "raise RuntimeError('no')"),
        ("zz_three", FAIL, "pass"),
    )
    engine = create_engine(url)
    try:
        with pytest.raises(Exception, match="division by zero"):
            command.upgrade(cfg, "head")
        # The two finished migrations stay, the failed one left nothing, and it is tried again.
        assert _state(engine) == ("zz_two", True, True, False)
        with pytest.raises(Exception, match="division by zero"):
            command.upgrade(cfg, "head")
        assert _state(engine) == ("zz_two", True, True, False)

        script = ScriptDirectory.from_config(cfg)
        head = script.get_revision("zz_one").down_revision
        command.stamp(cfg, "zz_three")
        with pytest.raises(RuntimeError, match="no"):
            command.downgrade(cfg, str(head))  # zz_three goes down, zz_two refuses
        assert _state(engine) == ("zz_three", True, True, False)

        with engine.connect() as c:
            c.execute(text("SET ROLE sos_owner"))
            privileges = text(
                "SELECT has_table_privilege('sos_app', 'ops.alembic_version', 'SELECT')"
            )
            assert c.execute(privileges).scalar_one() is False
    finally:
        engine.dispose()
