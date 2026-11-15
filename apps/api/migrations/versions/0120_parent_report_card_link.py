"""Read-only parent link for an approved report card (FR-PUB-017..FR-PUB-030; ADR-0046 and
ADR-0047 amendments of 2026-11-15, lead; PO to confirm; docs/05 §6.4, §15.3, §15.5).

- ``core.public_handles.kind`` also allows ``parent_report_card``: a guardian-bound parent link
  (ADR-0046) to one student's approved report card (target type ``report_card``, target id
  ``sis.report_cards.id``). It expires ``lifetimes_days.parent_report_card`` days after it is
  issued and is revoked when the card's batch is generated again or the school turns the
  switch off. The resolver is unchanged (active schools only).
- ``msg.messages.purpose`` also allows ``report_card``: the "report card is ready" WhatsApp
  message (catalogue template ``report_card_ready`` v1, utility, notices opt-ins) with the
  link in its URL button. The list also carries ``exam_fee_reminder`` again (0110), which
  0117's purpose list left out (it must stay allowed).
- ``sis.report_card_settings.parent_links_enabled`` (new, ``boolean NOT NULL DEFAULT false``):
  the school's switch, off by default; only ``report_card.approve`` changes it. ``sos_app`` may
  update the column.
- New permission ``report_card.share`` (principal and office admin school-wide, class teacher
  in their sections; granted to existing schools by the post-migration system-role sync,
  ADR-0022).

Expand-only (invariant 12). Downgrade is lossy: the ``report_card`` messages and the
``parent_report_card`` links are deleted (as the owner, FORCE lifted for those statements and
restored in the same transaction) before the CHECKs are narrowed; the column is dropped; the
permission is removed when no role holds it.

Revision ID: 0120_parent_report_card_link
Revises: 0119_report_card_remark_drafts
Create Date: 2026-11-15
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0120_parent_report_card_link"
down_revision = "0119_report_card_remark_drafts"
branch_labels = None
depends_on = None

# What 0117 left (exam_fee_reminder from 0110 is missing there); the downgrade restores the
# list with exam_fee_reminder so the reminder rows written since 0110 stay valid.
BEFORE_PURPOSES = (
    "'optin_confirm','school_notice','absence_alert','fee_reminder','fee_receipt',"
    "'optin_stopped','school_closure','school_reopening','late_arrival','admission_appointment',"
    "'exam_fee_reminder'"
)
NEW_PURPOSES = BEFORE_PURPOSES + ",'report_card'"
OLD_KINDS = (
    "'cert_verify','parent_notice','parent_receipt','parent_dues','parent_optin',"
    "'razorpay_route','meta_waba','school_disclosure','parent_closure','parent_autopay'"
)
NEW_KINDS = OLD_KINDS + ",'parent_report_card'"

PERMISSION = {
    "key": "report_card.share",
    "description": "Share approved report cards with parents: WhatsApp messages with a "
    "read-only link, copy or print a link (class teachers: their sections)",
    "sensitivity": "sensitive",
    "step_up": False,
    "is_platform": False,
}
# The shape later revisions' tests read (tests/exports/test_access_migration.py _later_keys).
NEW_PERMISSIONS = (PERMISSION,)
UPSERT = sa.text(
    """
    INSERT INTO core.permissions (key, description, sensitivity, step_up, is_platform)
    VALUES (:key, :description, :sensitivity, :step_up, :is_platform)
    ON CONFLICT (key) DO UPDATE SET
      description = EXCLUDED.description,
      sensitivity = EXCLUDED.sensitivity,
      step_up = EXCLUDED.step_up,
      is_platform = EXCLUDED.is_platform
    """
)

UNFORCE_MESSAGES = "ALTER TABLE msg.messages NO FORCE ROW LEVEL SECURITY"  # nosemgrep: sos-migration-rls-bypass -- owner deletes every school's report_card messages on downgrade before narrowing the purpose CHECK; FORCE is restored in the same transaction
REFORCE_MESSAGES = "ALTER TABLE msg.messages FORCE ROW LEVEL SECURITY"
UNFORCE_HANDLES = "ALTER TABLE core.public_handles NO FORCE ROW LEVEL SECURITY"  # nosemgrep: sos-migration-rls-bypass -- owner deletes every school's parent_report_card links on downgrade before narrowing the kind CHECK; FORCE is restored in the same transaction
REFORCE_HANDLES = "ALTER TABLE core.public_handles FORCE ROW LEVEL SECURITY"


def _purposes(values: str) -> None:
    op.execute("ALTER TABLE msg.messages DROP CONSTRAINT messages_purpose_check")
    op.execute(
        "ALTER TABLE msg.messages ADD CONSTRAINT messages_purpose_check "
        f"CHECK (purpose IN ({values}))"
    )


def _kinds(values: str) -> None:
    op.execute("ALTER TABLE core.public_handles DROP CONSTRAINT public_handles_kind_check")
    op.execute(
        "ALTER TABLE core.public_handles ADD CONSTRAINT public_handles_kind_check "
        f"CHECK (kind IN ({values}))"
    )


def upgrade() -> None:
    _purposes(NEW_PURPOSES)
    _kinds(NEW_KINDS)
    op.execute(
        "ALTER TABLE sis.report_card_settings "
        "ADD COLUMN parent_links_enabled boolean NOT NULL DEFAULT false"
    )
    op.execute("GRANT UPDATE (parent_links_enabled) ON sis.report_card_settings TO sos_app")
    op.get_bind().execute(UPSERT, PERMISSION)


def downgrade() -> None:
    bind = op.get_bind()
    savepoint = bind.begin_nested()
    try:
        bind.execute(
            sa.text("DELETE FROM core.permissions WHERE key = :k"), {"k": PERMISSION["key"]}
        )
        savepoint.commit()
    except sa.exc.IntegrityError:
        savepoint.rollback()
    op.execute("ALTER TABLE sis.report_card_settings DROP COLUMN IF EXISTS parent_links_enabled")
    # Lossy: report card messages and links cannot exist below this revision.
    op.execute(UNFORCE_MESSAGES)
    op.execute("DELETE FROM msg.messages WHERE purpose = 'report_card'")
    op.execute(REFORCE_MESSAGES)
    # msg.messages.public_handle_id is ON DELETE SET NULL (0057).
    op.execute(UNFORCE_HANDLES)
    op.execute("DELETE FROM core.public_handles WHERE kind = 'parent_report_card'")
    op.execute(REFORCE_HANDLES)
    _kinds(OLD_KINDS)
    _purposes(BEFORE_PURPOSES)
