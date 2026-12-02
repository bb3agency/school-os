"""Migrations upgrade, downgrade and re-upgrade cleanly (CLAUDE.md §6.12, docs/12 §2).

Runs on a separate, freshly bootstrapped database so the shared test database is untouched.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

pytestmark = pytest.mark.db


def _tables(url: str) -> set[str]:
    engine = create_engine(url)
    with engine.connect() as conn:
        rows: list[str] = list(
            conn.execute(
                text(
                    "SELECT schemaname || '.' || tablename FROM pg_tables "
                    "WHERE schemaname IN ('core','sis','kb','audit','ops','platform') "
                    "AND tablename <> 'alembic_version'"
                )
            )
            .scalars()
            .all()
        )
        result = set(rows)
    engine.dispose()
    return result


def test_upgrade_downgrade_upgrade_roundtrip(
    test_database: object, make_alembic_config: Callable[[str], Config]
) -> None:
    url = test_database.create_fresh("schoolos_migrations")  # type: ignore[attr-defined]
    cfg = make_alembic_config(url)
    command.upgrade(cfg, "head")
    at_head = _tables(url)
    command.downgrade(cfg, "base")
    assert _tables(url) == set(), "downgrade to base must remove every migrated table"
    command.upgrade(cfg, "head")
    assert _tables(url) == at_head


def test_every_step_is_reversible(
    test_database: object, make_alembic_config: Callable[[str], Config]
) -> None:
    url = test_database.create_fresh("schoolos_migrations_steps")  # type: ignore[attr-defined]
    cfg = make_alembic_config(url)
    revisions = [
        r.revision for r in reversed(list(ScriptDirectory.from_config(cfg).walk_revisions()))
    ]
    previous = "base"
    for rev in revisions:
        command.upgrade(cfg, rev)
        command.downgrade(cfg, previous)
        command.upgrade(cfg, rev)
        previous = rev


def test_revision_chain_is_linear(make_alembic_config: Callable[[str], Config]) -> None:
    script = ScriptDirectory.from_config(make_alembic_config("postgresql+psycopg://unused"))
    assert len(script.get_heads()) == 1, "migrations must form one linear chain"


CONCURRENT_INDEX = """
from alembic import op

revision = "9999_concurrent_index"
down_revision = "{head}"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("CREATE INDEX CONCURRENTLY synthetic_idx ON sis.students (created_at)")


def downgrade() -> None:
    op.execute("DROP INDEX sis.synthetic_idx")
"""


def test_NFR_PERF_020_each_migration_has_its_own_transaction(
    test_database: Any, make_alembic_config: Callable[[str], Config], tmp_path: Path
) -> None:
    """A release of several migrations does not hold the locks of the first until the last is
    done, and an index of a large table can be built with CONCURRENTLY, as docs/05 §14 asks."""
    name = "schoolos_migrations_own_transaction"
    cfg = make_alembic_config(test_database.create_fresh(name))
    command.upgrade(cfg, "head")
    admin = create_engine(make_url(test_database.admin_url).set(database=name))
    try:
        with admin.connect() as conn:
            writers: int = conn.execute(
                text("SELECT count(DISTINCT xmin::text) FROM core.permissions")
            ).scalar_one()
        assert writers > 5  # the permissions many revisions added: one transaction each
        script = ScriptDirectory.from_config(cfg)
        body = CONCURRENT_INDEX.format(head=script.get_current_head())
        (tmp_path / "9999_concurrent_index.py").write_text(body, encoding="utf-8")
        cfg.set_main_option("path_separator", "newline")
        cfg.set_main_option("version_locations", f"{script.versions}\n{tmp_path}")
        command.upgrade(cfg, "head")
        with admin.connect() as conn:
            valid: bool = conn.execute(
                text(
                    "SELECT indisvalid FROM pg_index "
                    "WHERE indexrelid = CAST('sis.synthetic_idx' AS regclass)"
                )
            ).scalar_one()
        assert valid is True
    finally:
        admin.dispose()
