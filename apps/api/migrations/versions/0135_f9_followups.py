"""Wave F10 follow-ups of wave F9 (US-4801..US-4804; TRD §3.58).

Only item 4 needs the schema; the other three (sponsor ledgers in the ledger-vs-Tally check,
the disclosure's staff by category from the staff register, policy acknowledgements and
wellbeing training in a staff subject's access report) read existing tables.

- ``fin.sibling_suggestion_notices`` (FR-FEE-266..275, append-only): one row per family, school
  year and version of the school's sibling rule whose new suggestion was told to the holders of
  ``fee.concession.request`` (an in-app notification with counts only). It only keeps the same
  family from being notified twice for the same rule version; nothing is requested or applied
  from it. ``family_key`` is the family's first student id (the smallest id among its live
  children, FM-07's family; no family identity is stored); ``trigger`` says what made the
  suggestion (``admission`` or ``plan_applied``). Ids and codes only, no names.

Tenant-table rules as 0131 (``tenant_id`` first, ``UNIQUE (tenant_id, id)``, RLS ENABLE + FORCE
with ``tenant_isolation``, composite FKs, restrictive ``offboarding_purge`` for ``sos_purger``,
no ``definer_access``, nothing for ``sos_platform``); ``sos_app`` may only SELECT and INSERT.
Record class ``financial_records`` (with the rule it belongs to); in the full data export and
the offboarding purge. No new permission.

Expand-only (invariant 12). Downgrade drops the table: the notices are only a memory of what
was told (losing it means a family may be told once more), so it is reversible.

Revision ID: 0135_f9_followups
Revises: 0134_exam_seating
Create Date: 2026-11-16
"""

from __future__ import annotations

from alembic import op

revision = "0135_f9_followups"
down_revision = "0134_exam_seating"
branch_labels = None
depends_on = None

TABLE = "fin.sibling_suggestion_notices"

UPGRADE_SQL = r"""
CREATE TABLE fin.sibling_suggestion_notices (
  id                uuid PRIMARY KEY,
  tenant_id         uuid NOT NULL,
  rule_id           uuid NOT NULL,
  rule_version      int NOT NULL,
  academic_year_id  uuid NOT NULL,
  family_key        uuid NOT NULL,
  children          int NOT NULL,
  trigger           text NOT NULL,
  created_at        timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT sibling_suggestion_notices_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT sibling_suggestion_notices_once
    UNIQUE (tenant_id, rule_id, rule_version, academic_year_id, family_key),
  CONSTRAINT sibling_suggestion_notices_tenant_fk FOREIGN KEY (tenant_id)
    REFERENCES core.tenants (id),
  CONSTRAINT sibling_suggestion_notices_rule_fk FOREIGN KEY (tenant_id, rule_id)
    REFERENCES fin.sibling_rules (tenant_id, id),
  CONSTRAINT sibling_suggestion_notices_year_fk FOREIGN KEY (tenant_id, academic_year_id)
    REFERENCES core.academic_years (tenant_id, id),
  CONSTRAINT sibling_suggestion_notices_family_fk FOREIGN KEY (tenant_id, family_key)
    REFERENCES sis.students (tenant_id, id),
  CONSTRAINT sibling_suggestion_notices_rule_version CHECK (rule_version >= 1),
  CONSTRAINT sibling_suggestion_notices_children CHECK (children BETWEEN 1 AND 50),
  CONSTRAINT sibling_suggestion_notices_trigger_check
    CHECK (trigger IN ('admission','plan_applied'))
);
CREATE TRIGGER sibling_suggestion_notices_append_only BEFORE UPDATE OR DELETE
  ON fin.sibling_suggestion_notices FOR EACH ROW EXECUTE FUNCTION fin.tg_append_only();
"""

GRANTS_SQL = """
REVOKE UPDATE, DELETE, TRUNCATE ON fin.sibling_suggestion_notices FROM sos_app;
"""


def upgrade() -> None:
    op.execute(UPGRADE_SQL)
    op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON {TABLE} "
        "USING (tenant_id = core.current_tenant()) "
        "WITH CHECK (tenant_id = core.current_tenant())"
    )
    # ADR-0029: the offboarding purge deletes these rows as sos_purger (restrictive policy).
    op.execute(f"GRANT SELECT, DELETE ON {TABLE} TO sos_purger")
    op.execute(
        f"CREATE POLICY offboarding_purge ON {TABLE} AS RESTRICTIVE FOR ALL TO sos_purger "
        "USING (core.tenant_purge_allowed())"
    )
    op.execute(f"REVOKE ALL ON {TABLE} FROM sos_readonly")
    op.execute(f"GRANT SELECT ON {TABLE} TO sos_readonly")
    op.execute(GRANTS_SQL)


def downgrade() -> None:
    op.execute(f"DROP TABLE IF EXISTS {TABLE}")
