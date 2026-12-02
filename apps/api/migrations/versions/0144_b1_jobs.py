"""Wave B1 (lead decision D110): queued work whose message was lost is sent again (FR-OPS-030).

``ops.outbox`` already records that an event was relayed to the queue (``dispatched_at``) and,
for e-mails, that its consumer acted (``consumed_at``, 0082). Every consumer now stamps
``consumed_at`` when it has finished, and a sweep relays again what nobody finished. It needs:

- ``redeliveries``: how often the sweep sent the event again. **NULL for rows written before
  this release** (their consumers never stamped them, so nothing is known about them and the
  sweep leaves them alone), 0 for every row written from now on;
- ``seen_at``: the last time a worker had the event in hand, or when its next attempt is planned;
- a partial index on the events nobody finished yet (empty when it is built).

Expand only (invariant 12): nullable columns, no rewrite, no row changes; the previous release
writes and reads the table as before. ``sos_app`` gets ``UPDATE`` on the two new columns only: it
still cannot change an event's type, payload or ``dispatched_at``, and RLS is unchanged.

Downgrade: drops the index, the grant and the columns. Lost events then stay lost, as before.

Revision ID: 0144_b1_jobs
Revises: 0143_p1_findings
Create Date: 2026-12-02
"""

from __future__ import annotations

from alembic import op

revision = "0144_b1_jobs"
down_revision = "0143_p1_findings"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE ops.outbox ADD COLUMN redeliveries smallint CHECK (redeliveries >= 0), "
        "ADD COLUMN seen_at timestamptz"
    )
    # After the column exists, so that existing rows keep NULL.
    op.execute("ALTER TABLE ops.outbox ALTER COLUMN redeliveries SET DEFAULT 0")
    op.execute(
        "CREATE INDEX outbox_unfinished ON ops.outbox (tenant_id, dispatched_at) "
        "WHERE consumed_at IS NULL AND redeliveries IS NOT NULL"
    )
    op.execute("GRANT UPDATE (redeliveries, seen_at) ON ops.outbox TO sos_app")


def downgrade() -> None:
    op.execute("REVOKE UPDATE (redeliveries, seen_at) ON ops.outbox FROM sos_app")
    op.execute("DROP INDEX IF EXISTS ops.outbox_unfinished")
    op.execute(
        "ALTER TABLE ops.outbox DROP COLUMN IF EXISTS seen_at, DROP COLUMN IF EXISTS redeliveries"
    )
