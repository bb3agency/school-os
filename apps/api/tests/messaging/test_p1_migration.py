"""0143_p1_findings: the sent-to number of a message and the evidence indexes (FR-MSG-125,
NFR-PERF-035; CLAUDE.md §6.12). Up, down and up again; no data is touched. Synthetic only."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url

pytestmark = pytest.mark.db
DB = "schoolos_p1_findings_migration"
REVISION = "0143_p1_findings"
NUMBER = {"phone_bidx", "phone_key_version", "phone_last4"}
INDEXES = {"av_evidence", "change_requests_evidence_idx"}


def _updatable(engine: Engine) -> set[str]:
    with engine.connect() as c:
        return set(
            c.execute(
                text(
                    "SELECT column_name FROM information_schema.column_privileges "
                    "WHERE grantee = 'sos_app' AND table_schema = 'msg' "
                    "AND table_name = 'messages' AND privilege_type = 'UPDATE'"
                )
            ).scalars()
        )


def _indexes(engine: Engine) -> set[str]:
    with engine.connect() as c:
        return set(
            c.execute(
                text("SELECT indexname FROM pg_indexes WHERE indexname = ANY(:n)"),
                {"n": sorted(INDEXES)},
            ).scalars()
        )


def test_FR_MSG_125_NFR_PERF_035_upgrade_downgrade_upgrade(
    test_database: Any, make_alembic_config: Callable[[str], Config]
) -> None:
    cfg = make_alembic_config(test_database.create_at_head(DB))
    admin = create_engine(
        make_url(test_database.admin_url).set(database=DB).render_as_string(hide_password=False)
    )
    try:
        before = str(ScriptDirectory.from_config(cfg).get_revision(REVISION).down_revision)
        kept = _updatable(admin)
        assert kept >= NUMBER
        assert _indexes(admin) == INDEXES
        # Who the message is about and what it says stay as they were queued.
        assert not {"tenant_id", "guardian_id", "student_id", "purpose", "source_id"} & kept
        command.downgrade(cfg, before)
        assert _updatable(admin) == kept - NUMBER
        assert _indexes(admin) == set()
        command.upgrade(cfg, "head")
        assert _updatable(admin) == kept
        assert _indexes(admin) == INDEXES
    finally:
        admin.dispose()
