"""Migration 0155_n1_comply upgrades and downgrades on a database with rows (invariant 12;
FR-FIT-100).

Runs on a separate, freshly bootstrapped database so the shared test database is untouched.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, create_engine, make_url, text
from sqlalchemy.exc import IntegrityError

pytestmark = pytest.mark.db
REVISION = "0155_n1_comply"


def _seed(admin: Engine) -> tuple[uuid.UUID, uuid.UUID]:
    tenant, user = uuid.uuid4(), uuid.uuid4()
    with admin.begin() as c:
        c.execute(
            text("INSERT INTO core.tenants (id, code, name) VALUES (:t, :c, 'Synthetic School')"),
            {"t": tenant, "c": f"mig-{tenant.hex[:8]}"},
        )
        c.execute(
            text("INSERT INTO core.users (id, idp_subject, display_name) VALUES (:u, :s, 'U')"),
            {"u": user, "s": f"mig-{user.hex}"},
        )
    return tenant, user


def _add(admin: Engine, tenant: uuid.UUID, user: uuid.UUID, covers: str | None) -> None:
    with admin.begin() as c:
        c.execute(
            text(
                "INSERT INTO ops.compliance_certificates (id, tenant_id, kind, covers, recorded_by)"
                " VALUES (:i, :t, 'fire_noc', :c, :u)"
            ),
            {"i": uuid.uuid4(), "t": tenant, "c": covers, "u": user},
        )


def test_FR_FIT_100_upgrade_downgrade_with_two_papers_of_one_kind(
    test_database: object, make_alembic_config: Callable[[str], Config]
) -> None:
    url = test_database.create_fresh("schoolos_migration_0155")  # type: ignore[attr-defined]
    cfg = make_alembic_config(url)
    before = ScriptDirectory.from_config(cfg).get_revision(REVISION).down_revision
    assert isinstance(before, str)
    command.upgrade(cfg, REVISION)
    admin_url = make_url(test_database.admin_url)  # type: ignore[attr-defined]
    admin = create_engine(admin_url.set(database="schoolos_migration_0155"))
    tenant, user = _seed(admin)
    _add(admin, tenant, user, "Main block")
    _add(admin, tenant, user, "New block")
    with pytest.raises(IntegrityError):
        _add(admin, tenant, user, "new BLOCK")

    command.downgrade(cfg, before)
    with admin.connect() as c:
        rows = c.execute(
            text("SELECT kind, label, status FROM ops.compliance_certificates ORDER BY kind")
        ).all()
        forced: bool = c.execute(
            text(
                "SELECT relforcerowsecurity FROM pg_class "
                "WHERE oid = 'ops.compliance_certificates'::regclass"
            )
        ).scalar_one()
    assert [tuple(r) for r in rows] == [
        ("fire_noc", None, "current"),
        ("other", "fire_noc: Main block", "current"),
    ]
    assert forced is True
    command.upgrade(cfg, REVISION)
    admin.dispose()
