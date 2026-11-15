"""Sponsor and scheme payers: management scholarships, trust, CSR and alumni sponsors paying part or
all of a student's fees (FM-11; FR-FEE-200..225; US-3901..; docs/05 §15.1e; lead defaults, PO to
confirm).

The fee ledger does not change (ADR-0042 decision 5 and the FM-01 follow-up: a receipt covers one
fee account). A sponsorship only says **who pays a line**: its approved share of the covered
lines is "expected from the sponsor" and leaves the family's dues; a sponsor payment is one
remittance from the sponsor written as one ordinary gap-free receipt per student account, in the
sponsor's name, grouped under the payment.

- ``fin.fee_sponsors``: the school's sponsors (name, type, optional contact as ciphertext under
  the school's key, optional PAN / GSTIN for receipts; never an Aadhaar number).
- ``fin.fee_sponsorships``: one sponsor covering one student fee account (a year): the heads
  (``NULL`` = every collectable head), the instalments due between ``starts_on`` and ``ends_on``
  (``NULL`` = open), a fixed amount or a percentage with an optional cap. Maker-checker like
  concessions (``pending`` -> ``approved`` | ``rejected`` | ``withdrawn``; approver is never the
  requester, DB CHECK); approval freezes the per-line ``targets`` and ``total_amount``; an
  approved sponsorship may be ``ended`` (what the sponsor has not paid goes back to the family).
- ``fin.sponsor_payments`` (append-only): one remittance from a sponsor (date, amount, mode).
- ``fin.sponsor_payment_receipts`` (append-only): the receipts the remittance was written as, each
  for one sponsorship (``UNIQUE receipt_id``).

Tenant-table rules as 0115 (``tenant_id`` first, ``UNIQUE (tenant_id, id)``, RLS ENABLE + FORCE
with ``tenant_isolation``, composite FKs, restrictive ``offboarding_purge`` for ``sos_purger``, no
``definer_access``, nothing for ``sos_platform``). No receipt CHECK is rebuilt: sponsor receipts
use the existing modes (cash, cheque, bank transfer, UPI QR) with the sponsor in ``mode_details``.
No new permission (``fee.manage``, ``fee.concession.request``/``approve``, ``fee.collect``,
``finance.read`` and ``fee.report`` cover it).

Expand-only (invariant 12). Downgrade drops the four tables; it is **irreversible** (refused)
while an approved or ended sponsorship or a sponsor payment exists (financial records).

Revision ID: 0125_fee_sponsors
Revises: 0124_staff_register
Create Date: 2026-11-15
"""

from __future__ import annotations

from alembic import op

revision = "0125_fee_sponsors"
down_revision = "0124_staff_register"
branch_labels = None
depends_on = None

TABLES = (
    "fin.fee_sponsors",
    "fin.fee_sponsorships",
    "fin.sponsor_payments",
    "fin.sponsor_payment_receipts",
)

UPGRADE_SQL = r"""
-- Sponsors ----------------------------------------------------------------------------------------

CREATE TABLE fin.fee_sponsors (
  id                  uuid PRIMARY KEY,
  tenant_id           uuid NOT NULL,
  name                text NOT NULL,
  sponsor_type        text NOT NULL,
  contact_ciphertext  bytea,
  key_version         int,
  pan                 text,
  gstin               text,
  active              boolean NOT NULL DEFAULT true,
  created_by          uuid NOT NULL,
  created_at          timestamptz NOT NULL DEFAULT now(),
  updated_at          timestamptz NOT NULL DEFAULT now(),
  version             int NOT NULL DEFAULT 1,
  CONSTRAINT fee_sponsors_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT fee_sponsors_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT fee_sponsors_created_by_fk FOREIGN KEY (tenant_id, created_by)
    REFERENCES core.memberships (tenant_id, id),
  CONSTRAINT fee_sponsors_name_length CHECK (char_length(name) BETWEEN 2 AND 120),
  CONSTRAINT fee_sponsors_type_check CHECK (sponsor_type IN
    ('management_scholarship','trust','csr','alumni','other')),
  CONSTRAINT fee_sponsors_contact_shape
    CHECK ((contact_ciphertext IS NULL) = (key_version IS NULL)),
  CONSTRAINT fee_sponsors_pan_shape CHECK (pan IS NULL OR pan ~ '^[A-Z]{5}[0-9]{4}[A-Z]$'),
  CONSTRAINT fee_sponsors_gstin_shape
    CHECK (gstin IS NULL OR gstin ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$'),
  CONSTRAINT fee_sponsors_version_positive CHECK (version >= 1)
);
CREATE UNIQUE INDEX fee_sponsors_name_once ON fin.fee_sponsors (tenant_id, lower(name));
CREATE INDEX fee_sponsors_key_version_idx ON fin.fee_sponsors (tenant_id, key_version)
  WHERE contact_ciphertext IS NOT NULL;
CREATE TRIGGER fee_sponsors_set_updated_at BEFORE UPDATE ON fin.fee_sponsors
  FOR EACH ROW EXECUTE FUNCTION core.tg_set_updated_at();
CREATE TRIGGER fee_sponsors_append_only BEFORE DELETE ON fin.fee_sponsors
  FOR EACH ROW EXECUTE FUNCTION fin.tg_append_only();

-- Sponsorships (maker-checker) --------------------------------------------------------------------

CREATE TABLE fin.fee_sponsorships (
  id                    uuid PRIMARY KEY,
  tenant_id             uuid NOT NULL,
  sponsor_id            uuid NOT NULL,
  account_id            uuid NOT NULL,
  head_ids              uuid[],
  starts_on             date,
  ends_on               date,
  basis                 text NOT NULL,
  value                 numeric(14,2) NOT NULL,
  cap                   numeric(14,2),
  reason                text NOT NULL,
  evidence_document_id  uuid,
  status                text NOT NULL DEFAULT 'pending',
  targets               jsonb,
  total_amount          numeric(14,2),
  requested_by          uuid NOT NULL,
  requested_at          timestamptz NOT NULL DEFAULT now(),
  decided_by            uuid,
  decided_at            timestamptz,
  decision_note         text,
  ended_by              uuid,
  ended_at              timestamptz,
  end_reason            text,
  created_at            timestamptz NOT NULL DEFAULT now(),
  updated_at            timestamptz NOT NULL DEFAULT now(),
  version               int NOT NULL DEFAULT 1,
  CONSTRAINT fee_sponsorships_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT fee_sponsorships_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT fee_sponsorships_sponsor_fk FOREIGN KEY (tenant_id, sponsor_id)
    REFERENCES fin.fee_sponsors (tenant_id, id),
  CONSTRAINT fee_sponsorships_account_fk FOREIGN KEY (tenant_id, account_id)
    REFERENCES fin.student_fee_accounts (tenant_id, id),
  CONSTRAINT fee_sponsorships_evidence_fk FOREIGN KEY (tenant_id, evidence_document_id)
    REFERENCES kb.documents (tenant_id, id),
  CONSTRAINT fee_sponsorships_requested_by_fk FOREIGN KEY (tenant_id, requested_by)
    REFERENCES core.memberships (tenant_id, id),
  CONSTRAINT fee_sponsorships_decided_by_fk FOREIGN KEY (tenant_id, decided_by)
    REFERENCES core.memberships (tenant_id, id),
  CONSTRAINT fee_sponsorships_ended_by_fk FOREIGN KEY (tenant_id, ended_by)
    REFERENCES core.memberships (tenant_id, id),
  CONSTRAINT fee_sponsorships_basis_check CHECK (basis IN ('amount','percent')),
  CONSTRAINT fee_sponsorships_value_range
    CHECK (value > 0 AND (basis <> 'percent' OR value <= 100)),
  CONSTRAINT fee_sponsorships_cap_positive CHECK (cap IS NULL OR cap > 0),
  CONSTRAINT fee_sponsorships_window CHECK (
    starts_on IS NULL OR ends_on IS NULL OR ends_on >= starts_on),
  CONSTRAINT fee_sponsorships_heads_shape CHECK (
    head_ids IS NULL OR cardinality(head_ids) BETWEEN 1 AND 60),
  CONSTRAINT fee_sponsorships_reason_length CHECK (char_length(reason) BETWEEN 10 AND 1000),
  CONSTRAINT fee_sponsorships_status_check
    CHECK (status IN ('pending','approved','rejected','withdrawn','ended')),
  -- ADR-0010 / 07 §6.3: whoever decides a request never made it.
  CONSTRAINT fee_sponsorships_maker_checker
    CHECK (decided_by IS NULL OR decided_by <> requested_by),
  CONSTRAINT fee_sponsorships_decision CHECK (
    (status IN ('approved','rejected','ended')) = (decided_by IS NOT NULL)
    AND (decided_at IS NULL) = (status IN ('pending','withdrawn'))
    AND (status <> 'rejected' OR decision_note IS NOT NULL)),
  CONSTRAINT fee_sponsorships_frozen_share CHECK (
    (status IN ('approved','ended')) = (targets IS NOT NULL AND total_amount IS NOT NULL)),
  CONSTRAINT fee_sponsorships_targets_shape CHECK (targets IS NULL OR (
    jsonb_typeof(targets) = 'array' AND jsonb_array_length(targets) BETWEEN 1 AND 300)),
  CONSTRAINT fee_sponsorships_total_positive CHECK (total_amount IS NULL OR total_amount > 0),
  CONSTRAINT fee_sponsorships_ended_shape CHECK (
    (status = 'ended') = (ended_by IS NOT NULL AND ended_at IS NOT NULL AND end_reason IS NOT NULL)),
  CONSTRAINT fee_sponsorships_end_reason_length
    CHECK (end_reason IS NULL OR char_length(end_reason) BETWEEN 10 AND 1000),
  CONSTRAINT fee_sponsorships_version_positive CHECK (version >= 1)
);
CREATE INDEX fee_sponsorships_account_idx ON fin.fee_sponsorships (tenant_id, account_id);
CREATE INDEX fee_sponsorships_sponsor_idx ON fin.fee_sponsorships (tenant_id, sponsor_id);
-- FR-FEE-204: one live sponsorship per sponsor and student account.
CREATE UNIQUE INDEX fee_sponsorships_live_once ON fin.fee_sponsorships
  (tenant_id, sponsor_id, account_id) WHERE status IN ('pending','approved');
CREATE INDEX fee_sponsorships_pending_idx ON fin.fee_sponsorships (tenant_id, requested_at)
  WHERE status = 'pending';
CREATE TRIGGER fee_sponsorships_set_updated_at BEFORE UPDATE ON fin.fee_sponsorships
  FOR EACH ROW EXECUTE FUNCTION core.tg_set_updated_at();

-- FR-FEE-205/208: pending -> approved | rejected | withdrawn (decision columns only); approved ->
-- ended (end columns only); nothing else ever changes.
CREATE FUNCTION fin.tg_fee_sponsorships_frozen() RETURNS trigger
  LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
  decided text[] := ARRAY['status','targets','total_amount','decided_by','decided_at',
                          'decision_note','updated_at','version'];
  ended text[] := ARRAY['status','ended_by','ended_at','end_reason','updated_at','version'];
BEGIN
  IF OLD.status = 'pending' AND NEW.status IN ('approved','rejected','withdrawn')
     AND (to_jsonb(NEW) - decided) IS NOT DISTINCT FROM (to_jsonb(OLD) - decided)
  THEN
    RETURN NEW;
  END IF;
  IF OLD.status = 'approved' AND NEW.status = 'ended'
     AND (to_jsonb(NEW) - ended) IS NOT DISTINCT FROM (to_jsonb(OLD) - ended)
  THEN
    RETURN NEW;
  END IF;
  RAISE EXCEPTION 'a sponsorship is only decided while pending and only ended while approved'
    USING ERRCODE = 'check_violation', CONSTRAINT = 'fee_sponsorships_frozen';
END;
$$;
CREATE TRIGGER fee_sponsorships_frozen BEFORE UPDATE ON fin.fee_sponsorships
  FOR EACH ROW EXECUTE FUNCTION fin.tg_fee_sponsorships_frozen();
CREATE TRIGGER fee_sponsorships_append_only BEFORE DELETE ON fin.fee_sponsorships
  FOR EACH ROW EXECUTE FUNCTION fin.tg_append_only();

-- Sponsor payments (append-only) ------------------------------------------------------------------

CREATE TABLE fin.sponsor_payments (
  id             uuid PRIMARY KEY,
  tenant_id      uuid NOT NULL,
  sponsor_id     uuid NOT NULL,
  payment_date   date NOT NULL,
  amount         numeric(14,2) NOT NULL,
  mode           text NOT NULL,
  mode_details   jsonb NOT NULL DEFAULT '{}'::jsonb,
  receipt_count  int NOT NULL,
  recorded_by    uuid NOT NULL,
  created_at     timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT sponsor_payments_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT sponsor_payments_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT sponsor_payments_sponsor_fk FOREIGN KEY (tenant_id, sponsor_id)
    REFERENCES fin.fee_sponsors (tenant_id, id),
  CONSTRAINT sponsor_payments_recorded_by_fk FOREIGN KEY (tenant_id, recorded_by)
    REFERENCES core.memberships (tenant_id, id),
  CONSTRAINT sponsor_payments_amount_positive CHECK (amount > 0),
  CONSTRAINT sponsor_payments_mode_check CHECK (mode IN ('cash','cheque','bank_transfer','upi_qr')),
  CONSTRAINT sponsor_payments_details_shape CHECK (jsonb_typeof(mode_details) = 'object'),
  CONSTRAINT sponsor_payments_receipt_count CHECK (receipt_count BETWEEN 1 AND 200)
);
CREATE INDEX sponsor_payments_sponsor_idx
  ON fin.sponsor_payments (tenant_id, sponsor_id, payment_date DESC);
CREATE INDEX sponsor_payments_date_idx ON fin.sponsor_payments (tenant_id, payment_date);
CREATE TRIGGER sponsor_payments_append_only BEFORE UPDATE OR DELETE ON fin.sponsor_payments
  FOR EACH ROW EXECUTE FUNCTION fin.tg_append_only();

CREATE TABLE fin.sponsor_payment_receipts (
  id              uuid PRIMARY KEY,
  tenant_id       uuid NOT NULL,
  payment_id      uuid NOT NULL,
  sponsorship_id  uuid NOT NULL,
  receipt_id      uuid NOT NULL,
  amount          numeric(14,2) NOT NULL,
  created_at      timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT sponsor_payment_receipts_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT sponsor_payment_receipts_receipt_once UNIQUE (tenant_id, receipt_id),
  CONSTRAINT sponsor_payment_receipts_tenant_fk FOREIGN KEY (tenant_id)
    REFERENCES core.tenants (id),
  CONSTRAINT sponsor_payment_receipts_payment_fk FOREIGN KEY (tenant_id, payment_id)
    REFERENCES fin.sponsor_payments (tenant_id, id),
  CONSTRAINT sponsor_payment_receipts_sponsorship_fk FOREIGN KEY (tenant_id, sponsorship_id)
    REFERENCES fin.fee_sponsorships (tenant_id, id),
  CONSTRAINT sponsor_payment_receipts_receipt_fk FOREIGN KEY (tenant_id, receipt_id)
    REFERENCES fin.receipts (tenant_id, id),
  CONSTRAINT sponsor_payment_receipts_amount_positive CHECK (amount > 0)
);
CREATE INDEX sponsor_payment_receipts_payment_idx
  ON fin.sponsor_payment_receipts (tenant_id, payment_id);
CREATE INDEX sponsor_payment_receipts_sponsorship_idx
  ON fin.sponsor_payment_receipts (tenant_id, sponsorship_id);
CREATE TRIGGER sponsor_payment_receipts_append_only BEFORE UPDATE OR DELETE
  ON fin.sponsor_payment_receipts FOR EACH ROW EXECUTE FUNCTION fin.tg_append_only();
"""

GRANTS_SQL = """
REVOKE UPDATE, DELETE, TRUNCATE ON fin.fee_sponsors FROM sos_app;
GRANT UPDATE (name, sponsor_type, contact_ciphertext, key_version, pan, gstin, active,
  updated_at, version) ON fin.fee_sponsors TO sos_app;
REVOKE UPDATE, DELETE, TRUNCATE ON fin.fee_sponsorships FROM sos_app;
GRANT UPDATE (status, targets, total_amount, decided_by, decided_at, decision_note, ended_by,
  ended_at, end_reason, updated_at, version) ON fin.fee_sponsorships TO sos_app;
REVOKE UPDATE, DELETE, TRUNCATE ON fin.sponsor_payments FROM sos_app;
REVOKE UPDATE, DELETE, TRUNCATE ON fin.sponsor_payment_receipts FROM sos_app;
"""

DOWNGRADE_GUARD = r"""
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM fin.fee_sponsorships WHERE status IN ('approved','ended'))
     OR EXISTS (SELECT 1 FROM fin.sponsor_payments)
  THEN
    RAISE EXCEPTION 'irreversible: approved sponsorships or sponsor payments exist'
      USING ERRCODE = 'check_violation';
  END IF;
END;
$$;
"""

DOWNGRADE_SQL = r"""
DROP TABLE IF EXISTS fin.sponsor_payment_receipts;
DROP TABLE IF EXISTS fin.sponsor_payments;
DROP TABLE IF EXISTS fin.fee_sponsorships;
DROP FUNCTION IF EXISTS fin.tg_fee_sponsorships_frozen();
DROP TABLE IF EXISTS fin.fee_sponsors;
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
