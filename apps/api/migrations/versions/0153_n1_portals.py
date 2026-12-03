"""Name match class PARTIAL: one record leaves out part of the name (FR-FIT-060).

``sis.dq_findings.match_class`` takes one more value. Expand only: every stored row stays valid.
A finding gets the new class when its student is checked again; nothing is rewritten here.

Downgrade: the old code knows no PARTIAL, so those findings become what they were before it
(DIFFERENT, the same explanation code in ``details``); the next check sets their severity again.

Revision ID: 0153_n1_portals
Revises: 0149_x1_invites
"""

from __future__ import annotations

from alembic import op

revision = "0153_n1_portals"
down_revision = "0149_x1_invites"
branch_labels = None
depends_on = None

OLD = ("EXACT", "ORDER", "SPACING", "INITIALS", "VARIANT", "TYPO", "DIFFERENT", "MISSING")
NEW = (
    "EXACT",
    "ORDER",
    "SPACING",
    "INITIALS",
    "VARIANT",
    "PARTIAL",
    "TYPO",
    "DIFFERENT",
    "MISSING",
)

# The owner lifts FORCE for the one statement over every school's rows (as 0049_open_items does);
# FORCE is restored in the same transaction.
UNFORCE = "ALTER TABLE sis.dq_findings NO FORCE ROW LEVEL SECURITY"  # nosemgrep: sos-migration-rls-bypass -- owner maps a match class back on downgrade; FORCE is restored in the same transaction
REFORCE = "ALTER TABLE sis.dq_findings FORCE ROW LEVEL SECURITY"
MAP_BACK = """
UPDATE sis.dq_findings
   SET match_class = 'DIFFERENT',
       details = CASE WHEN details #>> '{match,explanation_code}' = 'NM-PARTIAL'
                      THEN jsonb_set(details, '{match,explanation_code}', '"NM-DIFFERENT"')
                      ELSE details END,
       version = version + 1, updated_at = now()
 WHERE match_class = 'PARTIAL'
"""


def _allow(classes: tuple[str, ...]) -> None:
    values = ", ".join(f"'{c}'" for c in classes)
    op.execute("ALTER TABLE sis.dq_findings DROP CONSTRAINT dq_findings_match_class_check")
    op.execute(
        "ALTER TABLE sis.dq_findings ADD CONSTRAINT dq_findings_match_class_check "
        f"CHECK (match_class IN ({values}))"
    )


def upgrade() -> None:
    _allow(NEW)


def downgrade() -> None:
    op.execute(UNFORCE)
    op.execute(MAP_BACK)
    op.execute(REFORCE)
    _allow(OLD)
