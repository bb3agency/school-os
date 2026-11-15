"""The reminder wave before an exam: a new WhatsApp message purpose (FR-FEE-152..157; lead
decision D89, PO to confirm).

- ``msg.messages.purpose`` also allows ``exam_fee_reminder``: the polite fee reminder sent by a
  person before a chosen exam (catalogue template ``exam_fee_reminder`` v1, utility, fee
  opt-ins). One per student, guardian and exam (dedupe key ``be:<exam key>``, inside the
  existing ``messages_once`` unique constraint). No new table: the "before exams" dues picture
  is read from the fee ledger, and the waves are the messages themselves.

Downgrade is lossy: the ``exam_fee_reminder`` messages are deleted (as the owner, FORCE lifted
for the statement and restored in the same transaction) before the purpose CHECK is narrowed.

Revision ID: 0110_exam_fee_reminders
Revises: 0109_absence_replies
Create Date: 2026-11-15
"""

from __future__ import annotations

from alembic import op

revision = "0110_exam_fee_reminders"
down_revision = "0109_absence_replies"
branch_labels = None
depends_on = None

OLD_PURPOSES = (
    "'optin_confirm','school_notice','absence_alert','fee_reminder','fee_receipt',"
    "'optin_stopped','school_closure','school_reopening','late_arrival'"
)
NEW_PURPOSES = OLD_PURPOSES + ",'exam_fee_reminder'"

UNFORCE_MESSAGES = "ALTER TABLE msg.messages NO FORCE ROW LEVEL SECURITY"  # nosemgrep: sos-migration-rls-bypass -- owner deletes every school's exam_fee_reminder messages on downgrade before narrowing the purpose CHECK; FORCE is restored in the same transaction
REFORCE_MESSAGES = "ALTER TABLE msg.messages FORCE ROW LEVEL SECURITY"


def _purposes(values: str) -> None:
    op.execute("ALTER TABLE msg.messages DROP CONSTRAINT messages_purpose_check")
    op.execute(
        "ALTER TABLE msg.messages ADD CONSTRAINT messages_purpose_check "
        f"CHECK (purpose IN ({values}))"
    )


def upgrade() -> None:
    _purposes(NEW_PURPOSES)


def downgrade() -> None:
    # Lossy: exam fee reminder messages cannot exist below this revision.
    op.execute(UNFORCE_MESSAGES)
    op.execute("DELETE FROM msg.messages WHERE purpose = 'exam_fee_reminder'")
    op.execute(REFORCE_MESSAGES)
    _purposes(OLD_PURPOSES)
