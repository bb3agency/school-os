"""A portal's extended closing date gets its reminders again (Q5-15; FR-QA5-211; FR-RDY-008).

- ``ops.portal_reminders``: the once-only rule ``portal_reminders_once`` becomes one reminder per
  (school, year, event, lead day, **closing date**). When a portal extends its window (UDISE+ does
  most years) and the school confirms the new date, the 30/14/7/1-day steps run again for that
  date; the steps already sent for the old date stay as the record (the table is append-only).

Expand-only (invariant 12): the constraint is wider, so every row the running version writes is
still accepted; the running version reads the sent steps without the date and so never sends a
step twice for one event, as before. The constraint keeps its name: the reminder job recognises a
concurrent run by it.

Downgrade: the narrower constraint returns, so it is refused (unique violation, nothing changed)
once an event has had a step for two closing dates: reminders are append-only and are never
removed.

Revision ID: 0157_q5_records2
Revises: 0156_q5_papers
Create Date: 2026-12-09
"""

from __future__ import annotations

from alembic import op

revision = "0157_q5_records2"
down_revision = "0156_q5_papers"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE ops.portal_reminders DROP CONSTRAINT portal_reminders_once, "
        "ADD CONSTRAINT portal_reminders_once "
        "UNIQUE (tenant_id, academic_year_id, event_key, lead_day, closes_on)"
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE ops.portal_reminders DROP CONSTRAINT portal_reminders_once, "
        "ADD CONSTRAINT portal_reminders_once "
        "UNIQUE (tenant_id, academic_year_id, event_key, lead_day)"
    )
