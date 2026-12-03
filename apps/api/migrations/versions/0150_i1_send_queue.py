"""Waiting WhatsApp messages are found oldest first without the school's history (NFR-PERF-036).

The sender asks for the oldest waiting messages. With many of them waiting (a notice to every
family) PostgreSQL could choose ``messages_queued_idx``, which starts at the school's first
message ever, and read all its history before it reached one that waits. ``messages_to_send_idx``
holds only waiting messages, in the order they are sent. ``messages_due_idx`` stays: the count of
claimed messages uses it.

Expand only.

Revision ID: 0150_i1_send_queue
Revises: 0149_x1_invites
"""

from __future__ import annotations

from alembic import op

revision = "0150_i1_send_queue"
down_revision = "0149_x1_invites"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "CREATE INDEX messages_to_send_idx ON msg.messages (tenant_id, queued_at, id) "
        "WHERE status = 'queued'"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS msg.messages_to_send_idx")
