"""School groups: trusts and societies running several schools (FA-09; ADR-0069;
FR-PLT-035..FR-PLT-060).

Schema ``platform`` only (control plane, no RLS, no student data; written by ``sos_platform``
through default privileges, nothing for ``sos_app`` or ``sos_readonly``). ``sos_definer`` keeps
its 0005 SELECT on ``platform.invoices`` and nothing on the new tables.

- ``platform.school_groups`` (new): a trust, society or company that runs several schools. Its
  name, legal name, kind, GSTIN or PAN and a status (``active`` or ``archived``).
- ``platform.school_group_members`` (new): which schools an operator attached to a group. A
  school belongs to at most one group (primary key ``tenant_id``); the school must exist in
  ``platform.deployments``. Detaching deletes the row; the platform audit chain keeps the history.
- ``platform.billing_accounts``: an account belongs to exactly one school (``tenant_id``) or one
  group (``group_id``), never both; at most one account per group.
- ``platform.invoices``: a consolidated invoice of a group has ``group_id`` and no ``tenant_id``
  or ``subscription_id`` (a school invoice the other way round). ``consolidated_into_id`` marks a
  school's draft that a consolidated invoice bills: it stays a draft (so it keeps blocking a
  second invoice for its period and its one-time fee and AI overage months) and can never be
  issued while it is marked.
- ``platform.invoice_lines``: ``tenant_id`` and ``source_invoice_id`` say which school (and which
  of its drafts) a line of a consolidated invoice bills (one block of lines per school).
- ``platform.payments`` and ``platform.invoice_payment_links``: a payment or link of a group
  invoice carries ``group_id`` instead of ``tenant_id``. Manual payment references stay unique per
  group as they are per school.
- Permissions ``platform.groups.read`` and ``platform.groups.manage`` (step-up).

Expand-only (invariant 12). Downgrade is **irreversible** (refused) once a consolidated invoice,
a group billing account or a group payment exists; otherwise it drops the new tables and columns
and restores the NOT NULL columns.

Revision ID: 0126_school_groups
Revises: 0125_fee_sponsors
Create Date: 2026-11-15
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0126_school_groups"
down_revision = "0125_fee_sponsors"
branch_labels = None
depends_on = None

UPGRADE_SQL = r"""
CREATE TABLE platform.school_groups (
  id           uuid PRIMARY KEY,
  name         text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 200),
  legal_name   text NOT NULL CHECK (char_length(legal_name) BETWEEN 1 AND 200),
  kind         text NOT NULL CHECK (kind IN ('trust','society','company','other')),
  gstin        text CHECK (gstin ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$'),
  pan          text CHECK (pan ~ '^[A-Z]{5}[0-9]{4}[A-Z]$'),
  notes        text CHECK (char_length(notes) <= 1000),
  status       text NOT NULL DEFAULT 'active' CHECK (status IN ('active','archived')),
  created_by   uuid NOT NULL REFERENCES platform.operators (id),
  created_at   timestamptz NOT NULL DEFAULT now(),
  updated_at   timestamptz NOT NULL DEFAULT now(),
  version      int NOT NULL DEFAULT 1 CHECK (version >= 1),
  CONSTRAINT school_groups_gstin_pan
    CHECK (gstin IS NULL OR pan IS NULL OR substr(gstin, 3, 10) = pan)
);
CREATE UNIQUE INDEX school_groups_name ON platform.school_groups (lower(name));
CREATE TRIGGER school_groups_set_updated_at BEFORE UPDATE ON platform.school_groups
  FOR EACH ROW EXECUTE FUNCTION platform.tg_set_updated_at();
REVOKE ALL ON platform.school_groups FROM PUBLIC;
COMMENT ON TABLE platform.school_groups IS
  'Trusts and societies that run several schools (FA-09, ADR-0069). Business contact data '
  'only, no student data.';

CREATE TABLE platform.school_group_members (
  tenant_id    uuid PRIMARY KEY REFERENCES platform.deployments (tenant_id),
  group_id     uuid NOT NULL REFERENCES platform.school_groups (id),
  attached_by  uuid NOT NULL REFERENCES platform.operators (id),
  attached_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX school_group_members_group ON platform.school_group_members (group_id, attached_at);
REVOKE ALL ON platform.school_group_members FROM PUBLIC;
COMMENT ON TABLE platform.school_group_members IS
  'Schools an operator attached to a group (at most one group per school; ADR-0069).';

ALTER TABLE platform.billing_accounts
  ALTER COLUMN tenant_id DROP NOT NULL,
  ADD COLUMN group_id uuid UNIQUE REFERENCES platform.school_groups (id),
  ADD CONSTRAINT billing_accounts_owner CHECK (num_nonnulls(tenant_id, group_id) = 1);

ALTER TABLE platform.invoices
  ALTER COLUMN tenant_id DROP NOT NULL,
  ALTER COLUMN subscription_id DROP NOT NULL,
  ADD COLUMN group_id uuid REFERENCES platform.school_groups (id),
  ADD COLUMN consolidated_into_id uuid REFERENCES platform.invoices (id),
  ADD CONSTRAINT invoices_owner CHECK (
    (group_id IS NULL AND tenant_id IS NOT NULL AND subscription_id IS NOT NULL)
    OR (group_id IS NOT NULL AND tenant_id IS NULL AND subscription_id IS NULL)),
  ADD CONSTRAINT invoices_consolidated_draft CHECK (
    consolidated_into_id IS NULL
    OR (status = 'draft' AND group_id IS NULL AND consolidated_into_id <> id));
CREATE INDEX invoices_group ON platform.invoices (group_id, period_start DESC)
  WHERE group_id IS NOT NULL;
CREATE INDEX invoices_consolidated_into ON platform.invoices (consolidated_into_id)
  WHERE consolidated_into_id IS NOT NULL;

ALTER TABLE platform.invoice_lines
  ADD COLUMN tenant_id uuid,
  ADD COLUMN source_invoice_id uuid REFERENCES platform.invoices (id),
  ADD CONSTRAINT invoice_lines_source CHECK (source_invoice_id IS NULL OR tenant_id IS NOT NULL);

ALTER TABLE platform.payments
  ALTER COLUMN tenant_id DROP NOT NULL,
  ADD COLUMN group_id uuid REFERENCES platform.school_groups (id),
  ADD CONSTRAINT payments_owner CHECK (num_nonnulls(tenant_id, group_id) = 1);
CREATE UNIQUE INDEX payments_group_reference
  ON platform.payments (group_id, method, reference) WHERE group_id IS NOT NULL;

ALTER TABLE platform.invoice_payment_links
  ALTER COLUMN tenant_id DROP NOT NULL,
  ADD COLUMN group_id uuid REFERENCES platform.school_groups (id),
  ADD CONSTRAINT invoice_payment_links_owner CHECK (num_nonnulls(tenant_id, group_id) = 1);
"""

DOWNGRADE_GUARD = r"""
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM platform.invoices WHERE group_id IS NOT NULL)
     OR EXISTS (SELECT 1 FROM platform.billing_accounts WHERE group_id IS NOT NULL)
     OR EXISTS (SELECT 1 FROM platform.payments WHERE group_id IS NOT NULL) THEN
    RAISE EXCEPTION 'irreversible: consolidated group invoices or group billing accounts exist'
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
END
$$;
"""

DOWNGRADE_SQL = r"""
ALTER TABLE platform.invoice_payment_links
  DROP CONSTRAINT invoice_payment_links_owner,
  DROP COLUMN group_id,
  ALTER COLUMN tenant_id SET NOT NULL;
DROP INDEX platform.payments_group_reference;
ALTER TABLE platform.payments
  DROP CONSTRAINT payments_owner,
  DROP COLUMN group_id,
  ALTER COLUMN tenant_id SET NOT NULL;
ALTER TABLE platform.invoice_lines
  DROP CONSTRAINT invoice_lines_source,
  DROP COLUMN source_invoice_id,
  DROP COLUMN tenant_id;
-- Drafts marked as billed by a (draft) consolidated invoice cannot exist below this revision.
UPDATE platform.invoices SET consolidated_into_id = NULL WHERE consolidated_into_id IS NOT NULL;
DROP INDEX platform.invoices_consolidated_into;
DROP INDEX platform.invoices_group;
ALTER TABLE platform.invoices
  DROP CONSTRAINT invoices_consolidated_draft,
  DROP CONSTRAINT invoices_owner,
  DROP COLUMN consolidated_into_id,
  DROP COLUMN group_id,
  ALTER COLUMN subscription_id SET NOT NULL,
  ALTER COLUMN tenant_id SET NOT NULL;
ALTER TABLE platform.billing_accounts
  DROP CONSTRAINT billing_accounts_owner,
  DROP COLUMN group_id,
  ALTER COLUMN tenant_id SET NOT NULL;
DROP TABLE platform.school_group_members;
DROP TABLE platform.school_groups;
"""

NEW_PERMISSIONS: tuple[dict[str, object], ...] = (
    {
        "key": "platform.groups.read",
        "description": "See school groups (trusts and societies) and their schools",
        "sensitivity": "normal",
        "step_up": False,
        "is_platform": True,
    },
    {
        "key": "platform.groups.manage",
        "description": "Create school groups, attach and detach schools, set the group's "
        "billing account",
        "sensitivity": "critical",
        "step_up": True,
        "is_platform": True,
    },
)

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


def upgrade() -> None:
    op.execute(UPGRADE_SQL)
    bind = op.get_bind()
    for row in NEW_PERMISSIONS:
        bind.execute(UPSERT, row)


def downgrade() -> None:
    op.execute(DOWNGRADE_GUARD)
    bind = op.get_bind()
    for row in NEW_PERMISSIONS:
        savepoint = bind.begin_nested()
        try:
            bind.execute(sa.text("DELETE FROM core.permissions WHERE key = :k"), {"k": row["key"]})
            savepoint.commit()
        except sa.exc.IntegrityError:
            savepoint.rollback()
    op.execute(DOWNGRADE_SQL)
