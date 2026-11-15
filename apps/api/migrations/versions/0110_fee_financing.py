"""Fee financing partner settlements (FR-FEE-160..179; ADR-0063; docs/05 §15.1).

A financing partner (Jodo, GrayQuest, LEO1 and the like) pays the school upfront and the parent
repays the partner in EMIs. The partner is the merchant and the lender for the EMI; SchoolOS
never lends, never holds money, never scores a family and shares no data with the partner (the
parent applies with the partner directly). SchoolOS only records the partner's settlement to the
school, as a receipt on the student's fee ledger.

- ``fin.financing_settings`` (one row per school): the per-school switch ``enabled`` (default
  off: no row means off).
- ``fin.financing_partners``: the school's partners, named from the catalogue
  (``app/fees/financing.yaml``, ``verified: false``) with a free settlement account reference
  (text only; never an account number in full is asked for).
- ``fin.financed_payments``: what the school expects a partner to settle for one student fee
  account (the instalments and heads it covers, the partner's own reference); ``awaiting`` ->
  ``settled`` (with the receipt) or ``withdrawn`` (the loan was not taken).
- ``fin.financing_settlement_imports`` (append-only) and ``fin.financing_settlement_lines``: the
  partner's settlement report (CSV upload or a manual entry), one line per settlement reference
  (``UNIQUE (tenant_id, partner_id, reference)``: a re-upload never posts twice). A line is
  ``posted`` (its receipt), ``needs_review`` (with the reason; never forced) or ``ignored``.
  Only ``needs_review`` lines change (trigger ``financing_settlement_lines_frozen``).
- ``fin.financing_cost_entries`` (append-only): the school's financing cost (the partner's fee
  or subvention deducted from the settlement) as an expense line of its own, never on the
  student's fee ledger and never a concession; a clawback (the receipt's approved cancellation)
  adds the reversal.
- ``fin.receipts.mode`` also allows ``financing`` (its ``mode_details`` carry the partner and
  ``method`` ``financing:<partner key>``); ``fin.receipt_cancellations.reason_code`` also allows
  ``financing_clawback``.

Tenant-table rules as 0103 (``tenant_id`` first, ``UNIQUE (tenant_id, id)``, RLS ENABLE + FORCE
with ``tenant_isolation``, composite FKs, restrictive ``offboarding_purge`` for ``sos_purger``,
no ``definer_access``, nothing for ``sos_platform``). No new permission: ``fee.manage`` (settings
and partners), ``fee.collect`` (financed payments), ``fee.reconcile`` (settlements and review)
and ``fee.report`` cover it.

Expand-only (invariant 12). Downgrade drops the new tables (lossy: financing records) and
restores the 0058 checks; it is **irreversible** (refused) while a ``financing`` receipt or a
``financing_clawback`` cancellation exists, because the old checks cannot hold such rows.

Revision ID: 0110_fee_financing
Revises: 0109_absence_replies
Create Date: 2026-11-15
"""

from __future__ import annotations

from alembic import op

revision = "0110_fee_financing"
down_revision = "0109_absence_replies"
branch_labels = None
depends_on = None

TABLES = (
    "fin.financing_settings",
    "fin.financing_partners",
    "fin.financed_payments",
    "fin.financing_settlement_imports",
    "fin.financing_settlement_lines",
    "fin.financing_cost_entries",
)

_REF = "'^[A-Za-z0-9][A-Za-z0-9/_.-]{0,39}$'"

UPGRADE_SQL = (
    r"""
-- Receipts and cancellations ----------------------------------------------------------------------

ALTER TABLE fin.receipts DROP CONSTRAINT receipts_mode_check;
ALTER TABLE fin.receipts ADD CONSTRAINT receipts_mode_check
  CHECK (mode IN ('cash','cheque','bank_transfer','upi_qr','razorpay','financing'));
ALTER TABLE fin.receipts ADD CONSTRAINT receipts_financing_details
  CHECK (mode <> 'financing'
    OR (mode_details ? 'partner_id' AND mode_details ? 'method' AND mode_details ? 'reference'));
ALTER TABLE fin.receipt_cancellations DROP CONSTRAINT receipt_cancellations_reason_code_check;
ALTER TABLE fin.receipt_cancellations ADD CONSTRAINT receipt_cancellations_reason_code_check
  CHECK (reason_code IN ('wrong_student','wrong_amount','cheque_dishonoured','duplicate_entry',
    'other','financing_clawback'));

-- The per-school switch ----------------------------------------------------------------------------

CREATE TABLE fin.financing_settings (
  id          uuid PRIMARY KEY,
  tenant_id   uuid NOT NULL,
  enabled     boolean NOT NULL DEFAULT false,
  updated_by  uuid NOT NULL,
  created_at  timestamptz NOT NULL DEFAULT now(),
  updated_at  timestamptz NOT NULL DEFAULT now(),
  version     int NOT NULL DEFAULT 1,
  CONSTRAINT financing_settings_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT financing_settings_one_per_school UNIQUE (tenant_id),
  CONSTRAINT financing_settings_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT financing_settings_updated_by_fk FOREIGN KEY (tenant_id, updated_by)
    REFERENCES core.memberships (tenant_id, id),
  CONSTRAINT financing_settings_version_positive CHECK (version >= 1)
);
CREATE TRIGGER financing_settings_set_updated_at BEFORE UPDATE ON fin.financing_settings
  FOR EACH ROW EXECUTE FUNCTION core.tg_set_updated_at();

-- Partners ---------------------------------------------------------------------------------------

CREATE TABLE fin.financing_partners (
  id                      uuid PRIMARY KEY,
  tenant_id               uuid NOT NULL,
  partner_key             text NOT NULL,
  display_name            text NOT NULL,
  settlement_account_ref  text,
  active                  boolean NOT NULL DEFAULT true,
  created_by              uuid NOT NULL,
  created_at              timestamptz NOT NULL DEFAULT now(),
  updated_at              timestamptz NOT NULL DEFAULT now(),
  version                 int NOT NULL DEFAULT 1,
  CONSTRAINT financing_partners_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT financing_partners_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT financing_partners_created_by_fk FOREIGN KEY (tenant_id, created_by)
    REFERENCES core.memberships (tenant_id, id),
  CONSTRAINT financing_partners_key_shape CHECK (partner_key ~ '^[a-z][a-z0-9_]{0,39}$'),
  CONSTRAINT financing_partners_name_length
    CHECK (char_length(display_name) BETWEEN 1 AND 80),
  CONSTRAINT financing_partners_account_ref_length
    CHECK (settlement_account_ref IS NULL OR char_length(settlement_account_ref) BETWEEN 1 AND 120),
  CONSTRAINT financing_partners_version_positive CHECK (version >= 1)
);
-- One row per catalogue partner; "other" partners differ by name.
CREATE UNIQUE INDEX financing_partners_key_once ON fin.financing_partners (tenant_id, partner_key)
  WHERE partner_key <> 'other';
CREATE UNIQUE INDEX financing_partners_name_once
  ON fin.financing_partners (tenant_id, lower(display_name));
CREATE TRIGGER financing_partners_set_updated_at BEFORE UPDATE ON fin.financing_partners
  FOR EACH ROW EXECUTE FUNCTION core.tg_set_updated_at();

-- Financed payments --------------------------------------------------------------------------------

CREATE TABLE fin.financed_payments (
  id            uuid PRIMARY KEY,
  tenant_id     uuid NOT NULL,
  account_id    uuid NOT NULL,
  partner_id    uuid NOT NULL,
  partner_ref   text,
  amount        numeric(14,2) NOT NULL,
  allocations   jsonb NOT NULL,
  status        text NOT NULL DEFAULT 'awaiting',
  receipt_id    uuid,
  requested_by  uuid NOT NULL,
  requested_at  timestamptz NOT NULL DEFAULT now(),
  decided_by    uuid,
  decided_at    timestamptz,
  created_at    timestamptz NOT NULL DEFAULT now(),
  updated_at    timestamptz NOT NULL DEFAULT now(),
  version       int NOT NULL DEFAULT 1,
  CONSTRAINT financed_payments_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT financed_payments_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT financed_payments_account_fk FOREIGN KEY (tenant_id, account_id)
    REFERENCES fin.student_fee_accounts (tenant_id, id),
  CONSTRAINT financed_payments_partner_fk FOREIGN KEY (tenant_id, partner_id)
    REFERENCES fin.financing_partners (tenant_id, id),
  CONSTRAINT financed_payments_receipt_fk FOREIGN KEY (tenant_id, receipt_id)
    REFERENCES fin.receipts (tenant_id, id),
  CONSTRAINT financed_payments_requested_by_fk FOREIGN KEY (tenant_id, requested_by)
    REFERENCES core.memberships (tenant_id, id),
  CONSTRAINT financed_payments_decided_by_fk FOREIGN KEY (tenant_id, decided_by)
    REFERENCES core.memberships (tenant_id, id),
  CONSTRAINT financed_payments_ref_shape CHECK (partner_ref IS NULL OR partner_ref ~ __REF__),
  CONSTRAINT financed_payments_amount_positive CHECK (amount > 0),
  CONSTRAINT financed_payments_allocations_shape
    CHECK (jsonb_typeof(allocations) = 'array' AND jsonb_array_length(allocations) BETWEEN 1 AND 60),
  CONSTRAINT financed_payments_status_check
    CHECK (status IN ('awaiting','settled','withdrawn')),
  CONSTRAINT financed_payments_settled_shape CHECK ((status = 'settled') = (receipt_id IS NOT NULL)),
  CONSTRAINT financed_payments_decided_shape
    CHECK ((status = 'awaiting') = (decided_by IS NULL AND decided_at IS NULL)),
  CONSTRAINT financed_payments_version_positive CHECK (version >= 1)
);
CREATE INDEX financed_payments_account_idx ON fin.financed_payments (tenant_id, account_id);
CREATE INDEX financed_payments_open_idx ON fin.financed_payments (tenant_id, partner_id)
  WHERE status = 'awaiting';
CREATE UNIQUE INDEX financed_payments_ref_once ON fin.financed_payments
  (tenant_id, partner_id, partner_ref) WHERE partner_ref IS NOT NULL AND status <> 'withdrawn';
CREATE UNIQUE INDEX financed_payments_receipt_once ON fin.financed_payments (tenant_id, receipt_id)
  WHERE receipt_id IS NOT NULL;
CREATE TRIGGER financed_payments_set_updated_at BEFORE UPDATE ON fin.financed_payments
  FOR EACH ROW EXECUTE FUNCTION core.tg_set_updated_at();

-- FR-FEE-165: only awaiting -> settled | withdrawn; nothing else changes.
CREATE FUNCTION fin.tg_financed_payments_frozen() RETURNS trigger
  LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF (to_jsonb(NEW) - ARRAY['status','receipt_id','decided_by','decided_at','updated_at','version'])
     IS DISTINCT FROM
     (to_jsonb(OLD) - ARRAY['status','receipt_id','decided_by','decided_at','updated_at','version'])
     OR OLD.status <> 'awaiting'
  THEN
    RAISE EXCEPTION 'a financed payment is only settled or withdrawn while awaiting'
      USING ERRCODE = 'check_violation', CONSTRAINT = 'financed_payments_frozen';
  END IF;
  RETURN NEW;
END;
$$;
CREATE TRIGGER financed_payments_frozen BEFORE UPDATE ON fin.financed_payments
  FOR EACH ROW EXECUTE FUNCTION fin.tg_financed_payments_frozen();
CREATE TRIGGER financed_payments_append_only BEFORE DELETE ON fin.financed_payments
  FOR EACH ROW EXECUTE FUNCTION fin.tg_append_only();

-- Settlement imports and lines ----------------------------------------------------------------------

CREATE TABLE fin.financing_settlement_imports (
  id               uuid PRIMARY KEY,
  tenant_id        uuid NOT NULL,
  partner_id       uuid NOT NULL,
  source           text NOT NULL,
  file_sha256      bytea,
  line_count       int NOT NULL,
  posted_count     int NOT NULL,
  review_count     int NOT NULL,
  duplicate_count  int NOT NULL,
  imported_by      uuid NOT NULL,
  imported_at      timestamptz NOT NULL DEFAULT now(),
  file_deleted_at  timestamptz,
  created_at       timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT financing_settlement_imports_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT financing_settlement_imports_tenant_fk FOREIGN KEY (tenant_id)
    REFERENCES core.tenants (id),
  CONSTRAINT financing_settlement_imports_partner_fk FOREIGN KEY (tenant_id, partner_id)
    REFERENCES fin.financing_partners (tenant_id, id),
  CONSTRAINT financing_settlement_imports_imported_by_fk FOREIGN KEY (tenant_id, imported_by)
    REFERENCES core.memberships (tenant_id, id),
  CONSTRAINT financing_settlement_imports_source_check CHECK (source IN ('csv','manual')),
  CONSTRAINT financing_settlement_imports_file_shape CHECK (
    (source = 'csv') = (file_sha256 IS NOT NULL AND file_deleted_at IS NOT NULL)
    AND (file_sha256 IS NULL OR octet_length(file_sha256) = 32)),
  CONSTRAINT financing_settlement_imports_counts CHECK (
    line_count BETWEEN 0 AND 5000 AND posted_count >= 0 AND review_count >= 0
    AND duplicate_count >= 0 AND posted_count + review_count + duplicate_count = line_count)
);
CREATE INDEX financing_settlement_imports_list_idx
  ON fin.financing_settlement_imports (tenant_id, imported_at DESC, id DESC);
CREATE TRIGGER financing_settlement_imports_append_only BEFORE UPDATE OR DELETE
  ON fin.financing_settlement_imports FOR EACH ROW EXECUTE FUNCTION fin.tg_append_only();

CREATE TABLE fin.financing_settlement_lines (
  id                   uuid PRIMARY KEY,
  tenant_id            uuid NOT NULL,
  import_id            uuid NOT NULL,
  partner_id           uuid NOT NULL,
  line_no              int NOT NULL,
  settlement_date      date NOT NULL,
  reference            text NOT NULL,
  admission_no         text,
  partner_student_ref  text,
  amount               numeric(14,2) NOT NULL,
  deduction            numeric(14,2) NOT NULL DEFAULT 0,
  gross_amount         numeric(14,2) NOT NULL GENERATED ALWAYS AS (amount + deduction) STORED,
  status               text NOT NULL,
  review_reason        text,
  financed_payment_id  uuid,
  receipt_id           uuid,
  ignore_reason        text,
  decided_by           uuid,
  decided_at           timestamptz,
  created_at           timestamptz NOT NULL DEFAULT now(),
  updated_at           timestamptz NOT NULL DEFAULT now(),
  version              int NOT NULL DEFAULT 1,
  CONSTRAINT financing_settlement_lines_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT financing_settlement_lines_reference_once UNIQUE (tenant_id, partner_id, reference),
  CONSTRAINT financing_settlement_lines_tenant_fk FOREIGN KEY (tenant_id)
    REFERENCES core.tenants (id),
  CONSTRAINT financing_settlement_lines_import_fk FOREIGN KEY (tenant_id, import_id)
    REFERENCES fin.financing_settlement_imports (tenant_id, id),
  CONSTRAINT financing_settlement_lines_partner_fk FOREIGN KEY (tenant_id, partner_id)
    REFERENCES fin.financing_partners (tenant_id, id),
  CONSTRAINT financing_settlement_lines_financed_fk FOREIGN KEY (tenant_id, financed_payment_id)
    REFERENCES fin.financed_payments (tenant_id, id),
  CONSTRAINT financing_settlement_lines_receipt_fk FOREIGN KEY (tenant_id, receipt_id)
    REFERENCES fin.receipts (tenant_id, id),
  CONSTRAINT financing_settlement_lines_decided_by_fk FOREIGN KEY (tenant_id, decided_by)
    REFERENCES core.memberships (tenant_id, id),
  CONSTRAINT financing_settlement_lines_line_no_range CHECK (line_no BETWEEN 1 AND 100000),
  CONSTRAINT financing_settlement_lines_reference_shape CHECK (reference ~ __REF__),
  CONSTRAINT financing_settlement_lines_admission_shape
    CHECK (admission_no IS NULL OR char_length(admission_no) BETWEEN 1 AND 32),
  CONSTRAINT financing_settlement_lines_student_ref_shape
    CHECK (partner_student_ref IS NULL OR partner_student_ref ~ __REF__),
  CONSTRAINT financing_settlement_lines_amounts CHECK (amount > 0 AND deduction >= 0),
  CONSTRAINT financing_settlement_lines_status_check
    CHECK (status IN ('posted','needs_review','ignored')),
  CONSTRAINT financing_settlement_lines_review_reason_check CHECK (review_reason IS NULL
    OR review_reason IN ('no_student','several_students','no_account','account_closed',
      'no_financed_payment','several_financed_payments','amount_differs','exceeds_due',
      'not_collectable')),
  CONSTRAINT financing_settlement_lines_ignore_reason_check CHECK (ignore_reason IS NULL
    OR ignore_reason IN ('not_a_fee','paid_otherwise','partner_error','other')),
  CONSTRAINT financing_settlement_lines_posted_shape CHECK (
    (status = 'posted') = (receipt_id IS NOT NULL)
    AND (status <> 'posted' OR financed_payment_id IS NOT NULL)),
  CONSTRAINT financing_settlement_lines_review_shape
    CHECK (status <> 'needs_review' OR (review_reason IS NOT NULL AND decided_by IS NULL)),
  CONSTRAINT financing_settlement_lines_ignored_shape
    CHECK ((status = 'ignored') = (ignore_reason IS NOT NULL)),
  CONSTRAINT financing_settlement_lines_version_positive CHECK (version >= 1)
);
CREATE INDEX financing_settlement_lines_import_idx
  ON fin.financing_settlement_lines (tenant_id, import_id, line_no);
CREATE INDEX financing_settlement_lines_review_idx
  ON fin.financing_settlement_lines (tenant_id, settlement_date) WHERE status = 'needs_review';
CREATE UNIQUE INDEX financing_settlement_lines_receipt_once
  ON fin.financing_settlement_lines (tenant_id, receipt_id) WHERE receipt_id IS NOT NULL;
CREATE UNIQUE INDEX financing_settlement_lines_financed_once
  ON fin.financing_settlement_lines (tenant_id, financed_payment_id) WHERE status = 'posted';
CREATE TRIGGER financing_settlement_lines_set_updated_at
  BEFORE UPDATE ON fin.financing_settlement_lines
  FOR EACH ROW EXECUTE FUNCTION core.tg_set_updated_at();

-- FR-FEE-170: the partner's facts are never edited; only a line waiting for review is decided.
CREATE FUNCTION fin.tg_financing_settlement_lines_frozen() RETURNS trigger
  LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  -- gross_amount is generated (NULL in NEW of a BEFORE trigger); amount and deduction decide it.
  IF (to_jsonb(NEW) - ARRAY['status','financed_payment_id','receipt_id','ignore_reason',
        'decided_by','decided_at','updated_at','version','gross_amount'])
     IS DISTINCT FROM
     (to_jsonb(OLD) - ARRAY['status','financed_payment_id','receipt_id','ignore_reason',
        'decided_by','decided_at','updated_at','version','gross_amount'])
     OR OLD.status <> 'needs_review'
  THEN
    RAISE EXCEPTION 'a settlement line is never edited; only a line waiting for review is decided'
      USING ERRCODE = 'check_violation', CONSTRAINT = 'financing_settlement_lines_frozen';
  END IF;
  RETURN NEW;
END;
$$;
CREATE TRIGGER financing_settlement_lines_frozen BEFORE UPDATE ON fin.financing_settlement_lines
  FOR EACH ROW EXECUTE FUNCTION fin.tg_financing_settlement_lines_frozen();
CREATE TRIGGER financing_settlement_lines_append_only BEFORE DELETE
  ON fin.financing_settlement_lines FOR EACH ROW EXECUTE FUNCTION fin.tg_append_only();

-- The school's financing cost (expense, never on the student's fee ledger) -------------------------

CREATE TABLE fin.financing_cost_entries (
  id               uuid PRIMARY KEY,
  tenant_id        uuid NOT NULL,
  line_id          uuid NOT NULL,
  receipt_id       uuid NOT NULL,
  partner_id       uuid NOT NULL,
  entry_kind       text NOT NULL,
  amount           numeric(14,2) NOT NULL,
  entry_date       date NOT NULL,
  cancellation_id  uuid,
  posted_by        uuid NOT NULL,
  posted_at        timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT financing_cost_entries_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT financing_cost_entries_once UNIQUE (tenant_id, line_id, entry_kind),
  CONSTRAINT financing_cost_entries_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT financing_cost_entries_line_fk FOREIGN KEY (tenant_id, line_id)
    REFERENCES fin.financing_settlement_lines (tenant_id, id),
  CONSTRAINT financing_cost_entries_receipt_fk FOREIGN KEY (tenant_id, receipt_id)
    REFERENCES fin.receipts (tenant_id, id),
  CONSTRAINT financing_cost_entries_partner_fk FOREIGN KEY (tenant_id, partner_id)
    REFERENCES fin.financing_partners (tenant_id, id),
  CONSTRAINT financing_cost_entries_cancellation_fk FOREIGN KEY (tenant_id, cancellation_id)
    REFERENCES fin.receipt_cancellations (tenant_id, id),
  CONSTRAINT financing_cost_entries_posted_by_fk FOREIGN KEY (tenant_id, posted_by)
    REFERENCES core.memberships (tenant_id, id),
  CONSTRAINT financing_cost_entries_kind_check
    CHECK (entry_kind IN ('subvention','subvention_reversal')),
  CONSTRAINT financing_cost_entries_sign CHECK (CASE entry_kind
    WHEN 'subvention' THEN amount > 0 AND cancellation_id IS NULL
    ELSE amount < 0 AND cancellation_id IS NOT NULL END)
);
CREATE INDEX financing_cost_entries_date_idx
  ON fin.financing_cost_entries (tenant_id, entry_date);
CREATE INDEX financing_cost_entries_receipt_idx
  ON fin.financing_cost_entries (tenant_id, receipt_id);
CREATE TRIGGER financing_cost_entries_append_only BEFORE UPDATE OR DELETE
  ON fin.financing_cost_entries FOR EACH ROW EXECUTE FUNCTION fin.tg_append_only();
"""
).replace("__REF__", _REF)

GRANTS_SQL = """
REVOKE UPDATE, DELETE, TRUNCATE ON fin.financing_settings FROM sos_app;
GRANT UPDATE (enabled, updated_by, updated_at, version) ON fin.financing_settings TO sos_app;
REVOKE UPDATE, DELETE, TRUNCATE ON fin.financing_partners FROM sos_app;
GRANT UPDATE (display_name, settlement_account_ref, active, updated_at, version)
  ON fin.financing_partners TO sos_app;
REVOKE UPDATE, DELETE, TRUNCATE ON fin.financed_payments FROM sos_app;
GRANT UPDATE (status, receipt_id, decided_by, decided_at, updated_at, version)
  ON fin.financed_payments TO sos_app;
REVOKE UPDATE, DELETE, TRUNCATE ON fin.financing_settlement_imports FROM sos_app;
REVOKE UPDATE, DELETE, TRUNCATE ON fin.financing_settlement_lines FROM sos_app;
GRANT UPDATE (status, financed_payment_id, receipt_id, ignore_reason, decided_by, decided_at,
  updated_at, version) ON fin.financing_settlement_lines TO sos_app;
REVOKE UPDATE, DELETE, TRUNCATE ON fin.financing_cost_entries FROM sos_app;
"""

DOWNGRADE_GUARD = r"""
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM fin.receipts WHERE mode = 'financing')
     OR EXISTS (SELECT 1 FROM fin.receipt_cancellations WHERE reason_code = 'financing_clawback')
  THEN
    RAISE EXCEPTION 'irreversible: financing receipts or clawbacks exist'
      USING ERRCODE = 'check_violation';
  END IF;
END;
$$;
"""

DOWNGRADE_SQL = r"""
DROP TABLE IF EXISTS fin.financing_cost_entries;
DROP TABLE IF EXISTS fin.financing_settlement_lines;
DROP FUNCTION IF EXISTS fin.tg_financing_settlement_lines_frozen();
DROP TABLE IF EXISTS fin.financing_settlement_imports;
DROP TABLE IF EXISTS fin.financed_payments;
DROP FUNCTION IF EXISTS fin.tg_financed_payments_frozen();
DROP TABLE IF EXISTS fin.financing_partners;
DROP TABLE IF EXISTS fin.financing_settings;
ALTER TABLE fin.receipt_cancellations DROP CONSTRAINT receipt_cancellations_reason_code_check;
ALTER TABLE fin.receipt_cancellations ADD CONSTRAINT receipt_cancellations_reason_code_check
  CHECK (reason_code IN ('wrong_student','wrong_amount','cheque_dishonoured','duplicate_entry',
    'other'));
ALTER TABLE fin.receipts DROP CONSTRAINT IF EXISTS receipts_financing_details;
ALTER TABLE fin.receipts DROP CONSTRAINT receipts_mode_check;
ALTER TABLE fin.receipts ADD CONSTRAINT receipts_mode_check
  CHECK (mode IN ('cash','cheque','bank_transfer','upi_qr','razorpay'));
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
