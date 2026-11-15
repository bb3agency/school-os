"""Sibling concessions: a school rule that suggests a concession for the second and later child of
a family, requested and approved through the existing maker-checker concession flow (FR-FEE-226..
245; US-4301..; docs/05 §15.1f; lead defaults D92-C, PO to confirm).

The fee ledger does not change (ADR-0042): a sibling concession is an ordinary
``fin.concessions`` row of type ``sibling`` (pending -> approved by another person with step-up,
whose approval posts the ``concession`` ledger entries as before). Ending one is an ordinary
``concession_reversal`` adjustment request, approved by another person. Nothing is applied or
ended automatically. These tables only remember the school's rule and which requests the rule
suggested, so suggestions are not made twice and the report can say "given by rule".

- ``fin.sibling_rules``: the school's rule, at most one per school (off by default; no row =
  no rule): the order of the children (date of birth or admission date), the heads it covers,
  the tiers (from which child on, percent or fixed amount) and an optional cap per child and
  year. Changes are audited; never deleted (append-only on DELETE).
- ``fin.sibling_concession_links`` (append-only): one concession request made from a
  suggestion, with the rule version, the child's position and the family size at that moment
  (ids and counts only; no names).
- ``fin.sibling_concession_ends`` (append-only): one reversal adjustment requested when a
  sibling left and the child no longer qualifies (or falls into another tier).

Family detection is FM-07's: students sharing a guardian on their records
(``sis.student_guardians``); no new family identity is stored.

Tenant-table rules as 0125 (``tenant_id`` first, ``UNIQUE (tenant_id, id)``, RLS ENABLE + FORCE
with ``tenant_isolation``, composite FKs, restrictive ``offboarding_purge`` for ``sos_purger``,
no ``definer_access``, nothing for ``sos_platform``). No new permission.

Expand-only (invariant 12). Downgrade drops the three tables; it is **irreversible** (refused)
while a link exists (financial records reference it).

Revision ID: 0131_sibling_concessions
Revises: 0130_dedicated_public
Create Date: 2026-11-16
"""

from __future__ import annotations

from alembic import op

revision = "0131_sibling_concessions"
down_revision = "0130_dedicated_public"
branch_labels = None
depends_on = None

TABLES = (
    "fin.sibling_rules",
    "fin.sibling_concession_links",
    "fin.sibling_concession_ends",
)

UPGRADE_SQL = r"""
-- The school's rule (at most one per school) ------------------------------------------------------

CREATE TABLE fin.sibling_rules (
  id          uuid PRIMARY KEY,
  tenant_id   uuid NOT NULL,
  enabled     boolean NOT NULL DEFAULT false,
  order_by    text NOT NULL,
  head_ids    uuid[] NOT NULL,
  tiers       jsonb NOT NULL,
  cap         numeric(14,2),
  updated_by  uuid NOT NULL,
  created_at  timestamptz NOT NULL DEFAULT now(),
  updated_at  timestamptz NOT NULL DEFAULT now(),
  version     int NOT NULL DEFAULT 1,
  CONSTRAINT sibling_rules_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT sibling_rules_one_per_school UNIQUE (tenant_id),
  CONSTRAINT sibling_rules_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT sibling_rules_updated_by_fk FOREIGN KEY (tenant_id, updated_by)
    REFERENCES core.memberships (tenant_id, id),
  CONSTRAINT sibling_rules_order_by_check
    CHECK (order_by IN ('date_of_birth','admission_date')),
  CONSTRAINT sibling_rules_heads_shape CHECK (cardinality(head_ids) BETWEEN 1 AND 40),
  CONSTRAINT sibling_rules_tiers_shape CHECK (
    jsonb_typeof(tiers) = 'array' AND jsonb_array_length(tiers) BETWEEN 1 AND 6),
  CONSTRAINT sibling_rules_cap_positive CHECK (cap IS NULL OR cap > 0),
  CONSTRAINT sibling_rules_version_positive CHECK (version >= 1)
);
CREATE TRIGGER sibling_rules_set_updated_at BEFORE UPDATE ON fin.sibling_rules
  FOR EACH ROW EXECUTE FUNCTION core.tg_set_updated_at();
CREATE TRIGGER sibling_rules_append_only BEFORE DELETE ON fin.sibling_rules
  FOR EACH ROW EXECUTE FUNCTION fin.tg_append_only();

-- Concession requests made from a suggestion (append-only) ---------------------------------------

CREATE TABLE fin.sibling_concession_links (
  id             uuid PRIMARY KEY,
  tenant_id      uuid NOT NULL,
  concession_id  uuid NOT NULL,
  account_id     uuid NOT NULL,
  student_id     uuid NOT NULL,
  rule_id        uuid NOT NULL,
  rule_version   int NOT NULL,
  position       int NOT NULL,
  family_size    int NOT NULL,
  order_by       text NOT NULL,
  created_at     timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT sibling_concession_links_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT sibling_concession_links_concession_once UNIQUE (tenant_id, concession_id),
  CONSTRAINT sibling_concession_links_tenant_fk FOREIGN KEY (tenant_id)
    REFERENCES core.tenants (id),
  CONSTRAINT sibling_concession_links_concession_fk FOREIGN KEY (tenant_id, concession_id)
    REFERENCES fin.concessions (tenant_id, id),
  CONSTRAINT sibling_concession_links_account_fk FOREIGN KEY (tenant_id, account_id)
    REFERENCES fin.student_fee_accounts (tenant_id, id),
  CONSTRAINT sibling_concession_links_student_fk FOREIGN KEY (tenant_id, student_id)
    REFERENCES sis.students (tenant_id, id),
  CONSTRAINT sibling_concession_links_rule_fk FOREIGN KEY (tenant_id, rule_id)
    REFERENCES fin.sibling_rules (tenant_id, id),
  CONSTRAINT sibling_concession_links_rule_version CHECK (rule_version >= 1),
  CONSTRAINT sibling_concession_links_position CHECK (position BETWEEN 2 AND 50),
  CONSTRAINT sibling_concession_links_family_size
    CHECK (family_size BETWEEN 2 AND 50 AND family_size >= position),
  CONSTRAINT sibling_concession_links_order_by_check
    CHECK (order_by IN ('date_of_birth','admission_date'))
);
CREATE INDEX sibling_concession_links_account_idx
  ON fin.sibling_concession_links (tenant_id, account_id);
CREATE INDEX sibling_concession_links_student_idx
  ON fin.sibling_concession_links (tenant_id, student_id);
CREATE TRIGGER sibling_concession_links_append_only BEFORE UPDATE OR DELETE
  ON fin.sibling_concession_links FOR EACH ROW EXECUTE FUNCTION fin.tg_append_only();

-- Reversal adjustments requested when a child no longer qualifies (append-only) ------------------

CREATE TABLE fin.sibling_concession_ends (
  id             uuid PRIMARY KEY,
  tenant_id      uuid NOT NULL,
  link_id        uuid NOT NULL,
  adjustment_id  uuid NOT NULL,
  reason_code    text NOT NULL,
  requested_by   uuid NOT NULL,
  created_at     timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT sibling_concession_ends_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT sibling_concession_ends_adjustment_once UNIQUE (tenant_id, adjustment_id),
  CONSTRAINT sibling_concession_ends_tenant_fk FOREIGN KEY (tenant_id)
    REFERENCES core.tenants (id),
  CONSTRAINT sibling_concession_ends_link_fk FOREIGN KEY (tenant_id, link_id)
    REFERENCES fin.sibling_concession_links (tenant_id, id),
  CONSTRAINT sibling_concession_ends_adjustment_fk FOREIGN KEY (tenant_id, adjustment_id)
    REFERENCES fin.adjustments (tenant_id, id),
  CONSTRAINT sibling_concession_ends_requested_by_fk FOREIGN KEY (tenant_id, requested_by)
    REFERENCES core.memberships (tenant_id, id),
  CONSTRAINT sibling_concession_ends_reason_check
    CHECK (reason_code IN ('no_longer_qualifies','tier_changed'))
);
CREATE INDEX sibling_concession_ends_link_idx ON fin.sibling_concession_ends (tenant_id, link_id);
CREATE TRIGGER sibling_concession_ends_append_only BEFORE UPDATE OR DELETE
  ON fin.sibling_concession_ends FOR EACH ROW EXECUTE FUNCTION fin.tg_append_only();
"""

GRANTS_SQL = """
REVOKE UPDATE, DELETE, TRUNCATE ON fin.sibling_rules FROM sos_app;
GRANT UPDATE (enabled, order_by, head_ids, tiers, cap, updated_by, updated_at, version)
  ON fin.sibling_rules TO sos_app;
REVOKE UPDATE, DELETE, TRUNCATE ON fin.sibling_concession_links FROM sos_app;
REVOKE UPDATE, DELETE, TRUNCATE ON fin.sibling_concession_ends FROM sos_app;
"""

DOWNGRADE_GUARD = r"""
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM fin.sibling_concession_links) THEN
    RAISE EXCEPTION 'irreversible: sibling concession requests exist'
      USING ERRCODE = 'check_violation';
  END IF;
END;
$$;
"""

DOWNGRADE_SQL = r"""
DROP TABLE IF EXISTS fin.sibling_concession_ends;
DROP TABLE IF EXISTS fin.sibling_concession_links;
DROP TABLE IF EXISTS fin.sibling_rules;
"""


def upgrade() -> None:
    op.execute(UPGRADE_SQL)
    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {table} "
            "USING (tenant_id = core.current_tenant()) "
            "WITH CHECK (tenant_id = core.current_tenant())"
        )
        # ADR-0029: the offboarding purge deletes these rows as sos_purger (restrictive policy).
        op.execute(f"GRANT SELECT, DELETE ON {table} TO sos_purger")
        op.execute(
            f"CREATE POLICY offboarding_purge ON {table} AS RESTRICTIVE FOR ALL TO sos_purger "
            "USING (core.tenant_purge_allowed())"
        )
        op.execute(f"REVOKE ALL ON {table} FROM sos_readonly")
        op.execute(f"GRANT SELECT ON {table} TO sos_readonly")
    op.execute(GRANTS_SQL)


def downgrade() -> None:
    op.execute(DOWNGRADE_GUARD)
    op.execute(DOWNGRADE_SQL)
