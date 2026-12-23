"""A revoked public handle no longer holds its key (FR-DDA-449).

``core.public_handles`` had ``UNIQUE (kind, key_hash)`` over every row. The ``meta_waba`` key is
the school's own WhatsApp Business account id, so after Disconnect the same account could never
be connected again, by this school or another. The constraint becomes a unique index over open
handles only, with the same name. ``core.resolve_public_handle`` already reads open rows only.

Expand-only (invariant 12): it accepts everything the old code writes. Downgrade restores the
constraint, and refuses while a key that was revoked is in use again: the older revoked row
would have to be deleted, which a migration does not do.

Revision ID: 0159_w4e_handle_reuse
Revises: 0158_v1_trial_reminders
Create Date: 2026-12-23
"""

from __future__ import annotations

from alembic import op

revision = "0159_w4e_handle_reuse"
down_revision = "0158_v1_trial_reminders"
branch_labels = None
depends_on = None

UPGRADE_SQL = r"""
ALTER TABLE core.public_handles DROP CONSTRAINT public_handles_kind_key_hash_key;
CREATE UNIQUE INDEX public_handles_kind_key_hash_key
  ON core.public_handles (kind, key_hash) WHERE revoked_at IS NULL;
"""

DOWNGRADE_SQL = r"""
DROP INDEX core.public_handles_kind_key_hash_key;
ALTER TABLE core.public_handles
  ADD CONSTRAINT public_handles_kind_key_hash_key UNIQUE (kind, key_hash);
"""


def upgrade() -> None:
    op.execute(UPGRADE_SQL)


def downgrade() -> None:
    op.execute(DOWNGRADE_SQL)
