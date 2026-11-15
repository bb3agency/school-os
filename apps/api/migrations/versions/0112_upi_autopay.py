"""UPI Autopay: recurring e-mandates for monthly fee instalments (FR-FEE-180..199; ADR-0064,
Accepted (lead) with the privacy review as release gate; lead decision D89, PO to confirm;
docs/05 §15.2).

- ``fin.autopay_settings`` (one row per school): the school switch ``enabled``, ``false`` by
  default (no row = off). ``sos_app``: SELECT, INSERT, UPDATE of the switch columns.
- ``fin.autopay_plans``: the fee plans the office enabled Autopay for (one row per plan; taking
  Autopay off a plan deletes its row). ``sos_app``: SELECT, INSERT, DELETE.
- ``fin.autopay_mandates``: one mandate of one fee account on the school's own payment provider
  account: status (``created``, ``active``, ``paused``, ``cancelled``, ``rejected``,
  ``expired``), the maximum per debit (at most Rs 15,000, the RBI limit without additional
  authentication), the provider's registration link, customer and token ids and hosted page
  URL, who paused or cancelled it and why (codes only). No UPI ID (VPA), bank, phone or email
  is stored (ADR-0064 decision 4). At most one live mandate (``created``/``active``/``paused``)
  per account. The guardian whose parent link started it and that link are kept while they
  exist (``ON DELETE SET NULL``: parent links are purged 30 days after expiry; a guardian may
  be removed).
- ``fin.autopay_debits``: one requested debit (an attempt) for one instalment under a mandate:
  the amount (at least Rs 1, at most Rs 15,000), when the payer's pre-debit notification went
  out and the earliest debit time (at least 24 hours later), the provider's order and payment
  ids, the outcome (``notified``, ``paid`` with its receipt, ``failed`` with a reason code,
  ``cancelled``, ``exception``) and the next attempt's date. At most one open (``notified``)
  debit per account and instalment; attempt numbers unique per mandate and instalment; a paid
  debit names its receipt (composite FK), a receipt at most one debit.
- ``core.public_handles.kind`` also allows ``parent_autopay`` (ADR-0064 amends ADR-0046: a
  guardian-bound parent link of a fee account, 7 days, from which the guardian starts or stops
  the mandate on the provider's hosted page).

Tenant-table rules for the four tables: ``tenant_id`` first, ``UNIQUE (tenant_id, id)``, RLS
ENABLE + FORCE with ``tenant_isolation``, composite FKs, the restrictive ``offboarding_purge``
policy for ``sos_purger`` (ADR-0029), no ``definer_access``, nothing for ``sos_platform``;
``sos_readonly`` may SELECT.

Expand-only (invariant 12). Downgrade (lossy) drops the four tables and deletes every
``parent_autopay`` handle (as the owner, FORCE lifted for that statement and restored in the
same transaction) before narrowing the kind CHECK. Receipts posted for Autopay debits stay (they
are ordinary ``razorpay`` receipts).

Revision ID: 0112_upi_autopay
Revises: 0111_notice_draft_role
Create Date: 2026-11-15
"""

from __future__ import annotations

from alembic import op

revision = "0112_upi_autopay"
down_revision = "0111_notice_draft_role"
branch_labels = None
depends_on = None

TABLES = (
    "fin.autopay_settings",
    "fin.autopay_plans",
    "fin.autopay_mandates",
    "fin.autopay_debits",
)
OLD_KINDS = (
    "'cert_verify','parent_notice','parent_receipt','parent_dues','parent_optin',"
    "'razorpay_route','meta_waba','school_disclosure','parent_closure'"
)
NEW_KINDS = OLD_KINDS + ",'parent_autopay'"

UPGRADE_SQL = """
CREATE TABLE fin.autopay_settings (
  id          uuid PRIMARY KEY,
  tenant_id   uuid NOT NULL,
  enabled     boolean NOT NULL DEFAULT false,
  updated_by  uuid,
  created_at  timestamptz NOT NULL DEFAULT now(),
  updated_at  timestamptz NOT NULL DEFAULT now(),
  version     int NOT NULL DEFAULT 1,
  CONSTRAINT autopay_settings_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT autopay_settings_one_per_school UNIQUE (tenant_id),
  CONSTRAINT autopay_settings_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT autopay_settings_updated_by_fk FOREIGN KEY (tenant_id, updated_by)
    REFERENCES core.memberships (tenant_id, id),
  CONSTRAINT autopay_settings_version_positive CHECK (version >= 1)
);
CREATE TRIGGER autopay_settings_set_updated_at BEFORE UPDATE ON fin.autopay_settings
  FOR EACH ROW EXECUTE FUNCTION core.tg_set_updated_at();

CREATE TABLE fin.autopay_plans (
  id          uuid PRIMARY KEY,
  tenant_id   uuid NOT NULL,
  plan_id     uuid NOT NULL,
  enabled_by  uuid NOT NULL,
  enabled_at  timestamptz NOT NULL DEFAULT now(),
  created_at  timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT autopay_plans_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT autopay_plans_one_per_plan UNIQUE (tenant_id, plan_id),
  CONSTRAINT autopay_plans_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT autopay_plans_plan_fk FOREIGN KEY (tenant_id, plan_id)
    REFERENCES fin.fee_plans (tenant_id, id),
  CONSTRAINT autopay_plans_enabled_by_fk FOREIGN KEY (tenant_id, enabled_by)
    REFERENCES core.memberships (tenant_id, id)
);

CREATE TABLE fin.autopay_mandates (
  id                    uuid PRIMARY KEY,
  tenant_id             uuid NOT NULL,
  account_id            uuid NOT NULL,
  connection_id         uuid NOT NULL,
  mandate_code          text NOT NULL,
  status                text NOT NULL DEFAULT 'created',
  max_amount            numeric(14,2) NOT NULL,
  provider_link_id      text NOT NULL,
  provider_customer_id  text NOT NULL,
  provider_token_id     text,
  short_url             text NOT NULL,
  link_expires_at       timestamptz NOT NULL,
  mandate_expires_at    timestamptz NOT NULL,
  guardian_id           uuid,
  public_handle_id      uuid,
  created_via           text NOT NULL DEFAULT 'parent_page',
  activated_at          timestamptz,
  paused_at             timestamptz,
  pause_source          text,
  paused_by             uuid,
  cancelled_at          timestamptz,
  cancel_source         text,
  cancel_reason         text,
  cancelled_by          uuid,
  failure_code          text,
  last_checked_at       timestamptz,
  created_at            timestamptz NOT NULL DEFAULT now(),
  updated_at            timestamptz NOT NULL DEFAULT now(),
  version               int NOT NULL DEFAULT 1,
  CONSTRAINT autopay_mandates_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT autopay_mandates_account_key UNIQUE (tenant_id, id, account_id),
  CONSTRAINT autopay_mandates_link_unique UNIQUE (tenant_id, provider_link_id),
  CONSTRAINT autopay_mandates_code_unique UNIQUE (tenant_id, mandate_code),
  CONSTRAINT autopay_mandates_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT autopay_mandates_account_fk FOREIGN KEY (tenant_id, account_id)
    REFERENCES fin.student_fee_accounts (tenant_id, id),
  CONSTRAINT autopay_mandates_connection_fk FOREIGN KEY (tenant_id, connection_id)
    REFERENCES fin.payment_connections (tenant_id, id),
  CONSTRAINT autopay_mandates_guardian_fk FOREIGN KEY (tenant_id, guardian_id)
    REFERENCES sis.guardians (tenant_id, id) ON DELETE SET NULL (guardian_id),
  CONSTRAINT autopay_mandates_public_handle_fk FOREIGN KEY (tenant_id, public_handle_id)
    REFERENCES core.public_handles (tenant_id, id) ON DELETE SET NULL (public_handle_id),
  CONSTRAINT autopay_mandates_paused_by_fk FOREIGN KEY (tenant_id, paused_by)
    REFERENCES core.memberships (tenant_id, id),
  CONSTRAINT autopay_mandates_cancelled_by_fk FOREIGN KEY (tenant_id, cancelled_by)
    REFERENCES core.memberships (tenant_id, id),
  CONSTRAINT autopay_mandates_code_shape CHECK (mandate_code ~ '^[A-Z0-9]{8}$'),
  CONSTRAINT autopay_mandates_status_check
    CHECK (status IN ('created','active','paused','cancelled','rejected','expired')),
  -- RBI/DPSS/2026-27/396 para 8: at most Rs 15,000 per debit without additional authentication.
  CONSTRAINT autopay_mandates_max_amount_range CHECK (max_amount >= 1 AND max_amount <= 15000),
  CONSTRAINT autopay_mandates_link_shape CHECK (provider_link_id ~ '^[A-Za-z0-9_]{1,40}$'),
  CONSTRAINT autopay_mandates_customer_shape
    CHECK (provider_customer_id ~ '^[A-Za-z0-9_]{1,40}$'),
  CONSTRAINT autopay_mandates_token_shape
    CHECK (provider_token_id IS NULL OR provider_token_id ~ '^[A-Za-z0-9_]{1,40}$'),
  CONSTRAINT autopay_mandates_short_url_shape
    CHECK (short_url ~ '^https://' AND char_length(short_url) <= 300),
  CONSTRAINT autopay_mandates_created_via_check CHECK (created_via IN ('parent_page')),
  CONSTRAINT autopay_mandates_active_token
    CHECK (status NOT IN ('active','paused') OR (provider_token_id IS NOT NULL
      AND activated_at IS NOT NULL)),
  CONSTRAINT autopay_mandates_paused CHECK ((status = 'paused') = (paused_at IS NOT NULL)
    AND (paused_at IS NULL) = (pause_source IS NULL)
    AND (pause_source IS NULL OR pause_source IN ('school','payer'))
    AND (paused_by IS NULL OR pause_source = 'school')),
  CONSTRAINT autopay_mandates_cancelled
    CHECK ((status = 'cancelled') = (cancelled_at IS NOT NULL)
    AND (cancelled_at IS NULL) = (cancel_source IS NULL)
    AND (cancel_source IS NULL OR cancel_source IN ('payer','school','provider'))
    AND (cancelled_by IS NULL OR cancel_source = 'school')),
  CONSTRAINT autopay_mandates_cancel_reason_shape
    CHECK (cancel_reason IS NULL OR cancel_reason ~ '^[a-z][a-z0-9_]{0,39}$'),
  CONSTRAINT autopay_mandates_failure_shape
    CHECK (failure_code IS NULL OR failure_code ~ '^[a-z][a-z0-9_]{0,59}$'),
  CONSTRAINT autopay_mandates_version_positive CHECK (version >= 1)
);
-- FR-FEE-183: at most one live mandate per fee account.
CREATE UNIQUE INDEX autopay_mandates_one_live ON fin.autopay_mandates (tenant_id, account_id)
  WHERE status IN ('created','active','paused');
CREATE INDEX autopay_mandates_status_idx ON fin.autopay_mandates
  (tenant_id, status, created_at DESC, id DESC);
CREATE INDEX autopay_mandates_customer_idx ON fin.autopay_mandates
  (tenant_id, provider_customer_id);
CREATE TRIGGER autopay_mandates_set_updated_at BEFORE UPDATE ON fin.autopay_mandates
  FOR EACH ROW EXECUTE FUNCTION core.tg_set_updated_at();

CREATE TABLE fin.autopay_debits (
  id                   uuid PRIMARY KEY,
  tenant_id            uuid NOT NULL,
  mandate_id           uuid NOT NULL,
  account_id           uuid NOT NULL,
  instalment_no        int NOT NULL,
  due_on               date NOT NULL,
  attempt_no           int NOT NULL,
  amount               numeric(14,2) NOT NULL,
  status               text NOT NULL DEFAULT 'notified',
  provider_order_id    text NOT NULL,
  provider_payment_id  text,
  notified_at          timestamptz NOT NULL,
  debit_after          timestamptz NOT NULL,
  outcome_at           timestamptz,
  failure_code         text,
  receipt_id           uuid,
  next_attempt_on      date,
  created_at           timestamptz NOT NULL DEFAULT now(),
  updated_at           timestamptz NOT NULL DEFAULT now(),
  version              int NOT NULL DEFAULT 1,
  CONSTRAINT autopay_debits_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT autopay_debits_order_unique UNIQUE (tenant_id, provider_order_id),
  CONSTRAINT autopay_debits_attempt_unique UNIQUE (tenant_id, mandate_id, instalment_no, attempt_no),
  CONSTRAINT autopay_debits_receipt_unique UNIQUE (tenant_id, receipt_id),
  CONSTRAINT autopay_debits_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT autopay_debits_mandate_fk FOREIGN KEY (tenant_id, mandate_id, account_id)
    REFERENCES fin.autopay_mandates (tenant_id, id, account_id),
  CONSTRAINT autopay_debits_account_fk FOREIGN KEY (tenant_id, account_id)
    REFERENCES fin.student_fee_accounts (tenant_id, id),
  CONSTRAINT autopay_debits_receipt_fk FOREIGN KEY (tenant_id, receipt_id)
    REFERENCES fin.receipts (tenant_id, id),
  CONSTRAINT autopay_debits_instalment_range CHECK (instalment_no BETWEEN 1 AND 24),
  CONSTRAINT autopay_debits_attempt_range CHECK (attempt_no BETWEEN 1 AND 5),
  CONSTRAINT autopay_debits_amount_range CHECK (amount >= 1 AND amount <= 15000),
  CONSTRAINT autopay_debits_status_check
    CHECK (status IN ('notified','paid','failed','cancelled','exception')),
  CONSTRAINT autopay_debits_order_shape CHECK (provider_order_id ~ '^[A-Za-z0-9_]{1,40}$'),
  CONSTRAINT autopay_debits_payment_shape
    CHECK (provider_payment_id IS NULL OR provider_payment_id ~ '^[A-Za-z0-9_]{1,40}$'),
  -- RBI/DPSS/2026-27/396 para 6(a): the notice reaches the payer at least 24 hours before.
  CONSTRAINT autopay_debits_notice CHECK (debit_after >= notified_at + interval '24 hours'),
  CONSTRAINT autopay_debits_paid CHECK ((status = 'paid') = (receipt_id IS NOT NULL)
    AND (status <> 'paid' OR provider_payment_id IS NOT NULL)),
  CONSTRAINT autopay_debits_outcome CHECK ((status = 'notified') = (outcome_at IS NULL)),
  CONSTRAINT autopay_debits_failure_shape
    CHECK (failure_code IS NULL OR failure_code ~ '^[a-z][a-z0-9_]{0,59}$'),
  CONSTRAINT autopay_debits_next_attempt CHECK (next_attempt_on IS NULL OR status = 'failed'),
  CONSTRAINT autopay_debits_version_positive CHECK (version >= 1)
);
-- FR-FEE-187: at most one open debit per account and instalment.
CREATE UNIQUE INDEX autopay_debits_one_open ON fin.autopay_debits
  (tenant_id, account_id, instalment_no) WHERE status = 'notified';
CREATE INDEX autopay_debits_mandate_idx ON fin.autopay_debits
  (tenant_id, mandate_id, instalment_no, attempt_no);
CREATE INDEX autopay_debits_open_idx ON fin.autopay_debits (tenant_id, status, notified_at);
CREATE TRIGGER autopay_debits_set_updated_at BEFORE UPDATE ON fin.autopay_debits
  FOR EACH ROW EXECUTE FUNCTION core.tg_set_updated_at();

ALTER TABLE core.public_handles DROP CONSTRAINT public_handles_kind_check;
ALTER TABLE core.public_handles ADD CONSTRAINT public_handles_kind_check
  CHECK (kind IN (__NEW_KINDS__));
""".replace("__NEW_KINDS__", NEW_KINDS)

GRANTS_SQL = """
REVOKE UPDATE, DELETE, TRUNCATE ON fin.autopay_settings FROM sos_app;
GRANT UPDATE (enabled, updated_by, updated_at, version) ON fin.autopay_settings TO sos_app;
REVOKE UPDATE, DELETE, TRUNCATE ON fin.autopay_plans FROM sos_app;
GRANT DELETE ON fin.autopay_plans TO sos_app;
REVOKE UPDATE, DELETE, TRUNCATE ON fin.autopay_mandates FROM sos_app;
GRANT UPDATE (status, provider_token_id, activated_at, paused_at, pause_source, paused_by,
  cancelled_at, cancel_source, cancel_reason, cancelled_by, failure_code, last_checked_at,
  updated_at, version) ON fin.autopay_mandates TO sos_app;
REVOKE UPDATE, DELETE, TRUNCATE ON fin.autopay_debits FROM sos_app;
GRANT UPDATE (status, provider_payment_id, outcome_at, failure_code, receipt_id,
  next_attempt_on, updated_at, version) ON fin.autopay_debits TO sos_app;
"""

UNFORCE_HANDLES = "ALTER TABLE core.public_handles NO FORCE ROW LEVEL SECURITY"  # nosemgrep: sos-migration-rls-bypass -- owner deletes every school's parent_autopay links on downgrade before narrowing the kind CHECK; FORCE is restored in the same transaction
REFORCE_HANDLES = "ALTER TABLE core.public_handles FORCE ROW LEVEL SECURITY"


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
        # ADR-0029: the offboarding purge deletes these rows as sos_purger.
        op.execute(f"GRANT SELECT, DELETE ON {table} TO sos_purger")
        op.execute(
            f"CREATE POLICY offboarding_purge ON {table} AS RESTRICTIVE FOR ALL TO sos_purger "
            "USING (core.tenant_purge_allowed())"
        )
        op.execute(f"REVOKE ALL ON {table} FROM sos_readonly")
        op.execute(f"GRANT SELECT ON {table} TO sos_readonly")
    op.execute(GRANTS_SQL)


def downgrade() -> None:
    # Lossy: mandates, debits and Autopay parent links cannot exist under the old schema.
    for table in reversed(TABLES):
        op.execute(f"DROP TABLE IF EXISTS {table}")
    op.execute(UNFORCE_HANDLES)
    op.execute("DELETE FROM core.public_handles WHERE kind = 'parent_autopay'")
    op.execute(REFORCE_HANDLES)
    op.execute("ALTER TABLE core.public_handles DROP CONSTRAINT public_handles_kind_check")
    op.execute(
        "ALTER TABLE core.public_handles ADD CONSTRAINT public_handles_kind_check "
        f"CHECK (kind IN ({OLD_KINDS}))"
    )
