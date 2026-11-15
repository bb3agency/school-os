"""Wave F9 follow-ups of waves F7 and F8 (US-4501..US-4504; TRD §3.55).

- ``ops.disclosure_drafts.teacher_count_source`` (FR-DISC-020..023): where the CBSE disclosure
  takes its teacher counts from, ``memberships`` (default, the behaviour so far) or
  ``staff_register`` (``staff.service.staff_counts()`` while the school's register is on).

Expand-only (invariant 12). Downgrade drops the new columns (the choices are lost; the
disclosure falls back to memberships).

Revision ID: 0128_followups
Revises: 0127_whatsapp_relay
Create Date: 2026-11-16
"""

from __future__ import annotations

from alembic import op

revision = "0128_followups"
down_revision = "0127_whatsapp_relay"
branch_labels = None
depends_on = None

DISCLOSURE_SQL = r"""
ALTER TABLE ops.disclosure_drafts
  ADD COLUMN teacher_count_source text NOT NULL DEFAULT 'memberships',
  ADD CONSTRAINT disclosure_drafts_teacher_count_source
    CHECK (teacher_count_source IN ('memberships','staff_register'));
GRANT UPDATE (teacher_count_source) ON ops.disclosure_drafts TO sos_app;
GRANT SELECT (teacher_count_source) ON ops.disclosure_drafts TO sos_readonly;
"""


def upgrade() -> None:
    op.execute(DISCLOSURE_SQL)


def downgrade() -> None:
    op.execute("ALTER TABLE ops.disclosure_drafts DROP COLUMN IF EXISTS teacher_count_source")
