"""Edge agent automatic updates switch (ADR-0079; FR-TALLY-055; wave F16, EXPAND only).

- ``ops.tally_devices.auto_update boolean NOT NULL DEFAULT false``: whether the Tally agent on
  that PC installs a verified, signed update by itself. False (the default, and every existing
  device): the agent only reports that an update is available.
- ``sos_app`` gets UPDATE on the new column only (0036 granted column-level UPDATE on devices).

Backward compatible: an older API image neither reads nor writes the column. Downgrade drops the
column (the switch goes back to "notify only" everywhere, which is the safe value).

Revision ID: 0142_f16_edge
Revises: 0141_f14_ports
Create Date: 2026-11-23
"""

from __future__ import annotations

from alembic import op

revision = "0142_f16_edge"
down_revision = "0141_f14_ports"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE ops.tally_devices ADD COLUMN auto_update boolean NOT NULL DEFAULT false"
    )
    op.execute("GRANT UPDATE (auto_update) ON ops.tally_devices TO sos_app")


def downgrade() -> None:
    op.execute("REVOKE UPDATE (auto_update) ON ops.tally_devices FROM sos_app")
    op.execute("ALTER TABLE ops.tally_devices DROP COLUMN auto_update")
