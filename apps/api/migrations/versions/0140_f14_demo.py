"""Repair the permission catalog of databases upgraded through 0106 (wave F14; FR-DEMO-033).

``0106_subject_catalogue`` added three permissions to ``app/authz/permissions.yaml`` and to
``roles.yaml`` (``marks.subject.record``, ``marks.subject.read``, ``subject.allocate``; ADR-0060)
but did not write them into the global catalog ``core.permissions``. A database created after
0106 has them (``0004_authz_seed`` reads the YAML at migration time), but one that was already
past 0004 when 0106 ran does not: there every new school fails while its system roles are
copied (``role_permissions_permission_fk``), so ``make demo-reset`` and school provisioning
broke on the long-lived local database, and ``sync_system_roles`` refuses.

Data migration on the global catalog only (no RLS, no tenant rows): the three rows are written
out here, as every catalog change since 0004 does, and upserted, so a database that already has
them is unchanged. ``tests/migrations/test_permission_catalog_migrations.py`` now fails when a
permission is added to the YAML without a migration that writes it. After upgrading an existing
database, run ``python -m app.identity.sync_system_roles --apply`` so existing schools' system
roles get the grants.

Irreversible on purpose (invariant 12): the downgrade keeps the rows. They belong to 0106's
catalog, a database at 0139 created fresh has them too, and system roles may already hold them.

Revision ID: 0140_f14_demo
Revises: 0139_file_sizes
Create Date: 2026-11-22
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0140_f14_demo"
down_revision = "0139_file_sizes"
branch_labels = None
depends_on = None

PERMISSIONS: tuple[dict[str, object], ...] = (
    {
        "key": "marks.subject.record",
        "description": "Enter and import marks only for the sections and subjects allocated to "
        "you (subject teachers; ADR-0060)",
        "sensitivity": "sensitive",
        "step_up": False,
        "is_platform": False,
    },
    {
        "key": "marks.subject.read",
        "description": "See marks only for the sections and subjects allocated to you (subject "
        "teachers; ADR-0060)",
        "sensitivity": "sensitive",
        "step_up": False,
        "is_platform": False,
    },
    {
        "key": "subject.allocate",
        "description": "Choose which teacher teaches which subject in which section (subject "
        "allocation; not a timetable)",
        "sensitivity": "normal",
        "step_up": False,
        "is_platform": False,
    },
)

UPSERT = sa.text(
    """
    INSERT INTO core.permissions (key, description, sensitivity, step_up, is_platform)
    VALUES (:key, :description, :sensitivity, :step_up, :is_platform)
    ON CONFLICT (key) DO NOTHING
    """
)


def upgrade() -> None:
    bind = op.get_bind()
    for row in PERMISSIONS:
        bind.execute(UPSERT, row)


def downgrade() -> None:
    # Irreversible by design (see the module docstring): the rows are 0106's and stay.
    pass
