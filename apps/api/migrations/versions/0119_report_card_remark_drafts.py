"""The ``remark_draft`` model role and the ``report_cards`` feature in the metering checks
(ADR-0065; FR-RC-031..FR-RC-050; D90, lead default, PO to confirm; docs/05 §6, docs/06 §10.7).

"Draft remarks" on the report-card remarks grid may call the new gateway role ``remark_draft``,
metered under the new feature ``report_cards``, so ``kb.llm_calls.role`` and ``.feature`` must
accept them. No new table, column or grant: drafts are never stored (the teacher saves a remark
through the existing remarks route, whose audit event records which remarks started from a
draft), and the call's ledger row is the same shape as every other model call (ids, codes and
token counts only). The school's setting ``remark_drafts`` lives in ``core.tenants.settings``.

Expand-only (invariant 12). Downgrade restores the previous checks as ``NOT VALID`` (rows already
metered for ``remark_draft`` stay; new ones are refused, and the previous code never writes them).

Revision ID: 0119_report_card_remark_drafts
Revises: 0118_board_marks
Create Date: 2026-11-15
"""

from __future__ import annotations

from alembic import op

revision = "0119_report_card_remark_drafts"
down_revision = "0118_board_marks"
branch_labels = None
depends_on = None

OLD_ROLES = (
    "'answer','router','metadata','translation','extraction','eval_judge','circular','notice',"
    "'followups','summary','memory_screen','query_rewrite','contextualize','notice_draft'"
)
NEW_ROLES = OLD_ROLES + ",'remark_draft'"
OLD_FEATURES = (
    "'ask','metadata','translation','extraction','embeddings','eval','circulars','notices',"
    "'contextualize'"
)
NEW_FEATURES = OLD_FEATURES + ",'report_cards'"


def _check(column: str, values: str, *, not_valid: bool) -> None:
    suffix = " NOT VALID" if not_valid else ""
    op.execute(f"ALTER TABLE kb.llm_calls DROP CONSTRAINT llm_calls_{column}_check")
    op.execute(
        f"ALTER TABLE kb.llm_calls ADD CONSTRAINT llm_calls_{column}_check "
        f"CHECK ({column} IN ({values})){suffix}"
    )


def upgrade() -> None:
    _check("role", NEW_ROLES, not_valid=False)
    _check("feature", NEW_FEATURES, not_valid=False)


def downgrade() -> None:
    _check("feature", OLD_FEATURES, not_valid=True)
    _check("role", OLD_ROLES, not_valid=True)
