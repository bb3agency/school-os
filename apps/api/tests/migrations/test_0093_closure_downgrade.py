"""Migration 0093_msg_reach_closure downgrades on a database that holds closure messages
(FR-DDA-474; invariant 12). Runs on a separate, freshly bootstrapped database. Synthetic ids only.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

pytestmark = pytest.mark.db

DB = "schoolos_migration_0093"


def test_FR_DDA_474_downgrade_with_closure_messages(
    test_database: object, make_alembic_config: Callable[[str], Config]
) -> None:
    url = test_database.create_fresh(DB)  # type: ignore[attr-defined]
    cfg = make_alembic_config(url)
    command.upgrade(cfg, "0093_msg_reach_closure")
    admin = create_engine(
        make_url(test_database.admin_url).set(database=DB)  # type: ignore[attr-defined]
    )
    with admin.begin() as c:
        # One queued closure message. Foreign keys are not what is tested, so they are skipped.
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(
            text(
                "INSERT INTO msg.messages (id, tenant_id, purpose, kind, template_key, "
                "template_version, language, source_type, source_id, dedupe_key) "
                "VALUES (:i, :t, 'school_closure', 'template', 'school_closure', 1, 'en', "
                "'closure', :s, 'synthetic')"
            ),
            {"i": uuid.uuid4(), "t": uuid.uuid4(), "s": uuid.uuid4()},
        )

    command.downgrade(cfg, "0092_udise_corrections")

    with admin.connect() as c:
        assert c.execute(text("SELECT count(*) FROM msg.messages")).scalar_one() == 0
        forced: bool = c.execute(
            text("SELECT relforcerowsecurity FROM pg_class WHERE oid = 'msg.messages'::regclass")
        ).scalar_one()
    admin.dispose()
    assert forced
    command.upgrade(cfg, "0093_msg_reach_closure")
