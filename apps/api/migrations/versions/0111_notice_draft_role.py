"""The ``notice_draft`` model role in the metering checks (FR-KB-108..FR-KB-117; D89, lead
default, PO to confirm; docs/05 §6, docs/06 §10.6).

"Draft with AI" in the notice editor calls the new gateway role ``notice_draft`` (metered under
the existing feature ``notices``), so ``kb.llm_calls.role`` must accept it. No new table, column
or grant: the call's ledger row is the same shape as every other model call (ids, codes and
token counts only).

Expand-only (invariant 12). Downgrade restores the previous role check as ``NOT VALID`` (rows
already metered for ``notice_draft`` stay; new ones are refused, and the previous code never
writes them).

Revision ID: 0111_notice_draft_role
Revises: 0110_exam_fee_reminders
Create Date: 2026-11-15
"""

from __future__ import annotations

from alembic import op

revision = "0111_notice_draft_role"
down_revision = "0110_exam_fee_reminders"
branch_labels = None
depends_on = None

OLD_ROLES = (
    "'answer','router','metadata','translation','extraction','eval_judge','circular','notice',"
    "'followups','summary','memory_screen','query_rewrite','contextualize'"
)
NEW_ROLES = OLD_ROLES + ",'notice_draft'"


def _role_check(roles: str, *, not_valid: bool) -> None:
    suffix = " NOT VALID" if not_valid else ""
    op.execute("ALTER TABLE kb.llm_calls DROP CONSTRAINT llm_calls_role_check")
    op.execute(
        "ALTER TABLE kb.llm_calls ADD CONSTRAINT llm_calls_role_check "
        f"CHECK (role IN ({roles})){suffix}"
    )


def upgrade() -> None:
    _role_check(NEW_ROLES, not_valid=False)


def downgrade() -> None:
    _role_check(OLD_ROLES, not_valid=True)
