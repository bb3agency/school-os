"""Wave F9 follow-ups of waves F7 and F8 (US-4501..US-4504; TRD §3.55).

- ``ops.disclosure_drafts.teacher_count_source`` (FR-DISC-020..023): where the CBSE disclosure
  takes its teacher counts from, ``memberships`` (default, the behaviour so far) or
  ``staff_register`` (``staff.service.staff_counts()`` while the school's register is on).
- ``msg.messages.purpose`` allows ``ptm_cancelled`` (FR-PTM-031..038: the utility message that a
  parent-teacher meeting the family was invited to is cancelled). The CHECK is rebuilt from the
  list as 0122 left it (it includes ``exam_fee_reminder``, ``admission_appointment``,
  ``report_card`` and ``ptm_invitation``; memory 6b73b87c) plus the new value.

Expand-only (invariant 12). Downgrade drops the new columns (the choices are lost; the
disclosure falls back to memberships) and deletes ``ptm_cancelled`` messages (as the owner, FORCE
lifted for that statement and restored in the same transaction) before narrowing the CHECK.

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

# The purposes as 0122_ptm_pack left them (no later revision rebuilt the CHECK before 0128).
PURPOSES_0127 = (
    "'optin_confirm','school_notice','absence_alert','fee_reminder','fee_receipt',"
    "'optin_stopped','school_closure','school_reopening','late_arrival','exam_fee_reminder',"
    "'admission_appointment','report_card','ptm_invitation'"
)
PURPOSES_0128 = PURPOSES_0127 + ",'ptm_cancelled'"

UNFORCE_MESSAGES = "ALTER TABLE msg.messages NO FORCE ROW LEVEL SECURITY"  # nosemgrep: sos-migration-rls-bypass -- owner deletes every school's ptm_cancelled messages on downgrade before narrowing the purpose CHECK; FORCE is restored in the same transaction
REFORCE_MESSAGES = "ALTER TABLE msg.messages FORCE ROW LEVEL SECURITY"


def _purposes_sql(values: str) -> str:
    return (
        "ALTER TABLE msg.messages DROP CONSTRAINT messages_purpose_check;\n"
        "ALTER TABLE msg.messages ADD CONSTRAINT messages_purpose_check "
        f"CHECK (purpose IN ({values}));"
    )


def upgrade() -> None:
    op.execute(DISCLOSURE_SQL)
    op.execute(_purposes_sql(PURPOSES_0128))


def downgrade() -> None:
    op.execute(UNFORCE_MESSAGES)
    op.execute("DELETE FROM msg.messages WHERE purpose = 'ptm_cancelled'")
    op.execute(REFORCE_MESSAGES)
    op.execute(_purposes_sql(PURPOSES_0127))
    op.execute("ALTER TABLE ops.disclosure_drafts DROP COLUMN IF EXISTS teacher_count_source")
