"""FP-06 contact update requests: a new phone number proposed from WhatsApp, decided by staff
(FR-MSG-076..085; ADR-0043 amendment of 2026-11-15, status Proposed pending privacy review;
lead decision D88, PO to confirm; docs/05 §15.3).

- ``msg.settings`` gains ``contact_changes_enabled`` (``NOT NULL DEFAULT false``): the school's
  switch for change-of-number slips and requests. Off by default: nothing changes for a school
  until it turns the switch on.
- New tenant table ``msg.contact_changes``: one row per printed "change of number" slip and, once
  the parent sends ``JOIN <code>`` from the new number, the request it became. The code is kept
  as its SHA-256 only (``UNIQUE (tenant_id, code_hash)``, single use, ``expires_at``). The old
  number is kept as its blind index, key version and last four digits (to see at decision time
  that the guardian's number did not change meanwhile); the new number from WhatsApp is encrypted
  with the school's key (``new_phone_ciphertext``, C3 like ``sis.guardians.phone_ciphertext``)
  only while the request is pending, and erased when it is decided, superseded or expires (the
  last four digits stay). Statuses: ``issued`` -> ``pending`` -> ``approved`` / ``rejected``;
  ``issued`` / ``pending`` -> ``superseded`` (a newer slip or request for the guardian) or
  ``expired`` (the retention job). A request changes the guardian record only on approval
  (the open question of the research report, answered by the lead default).
- Standard tenant table: ``tenant_id`` first, ``UNIQUE (tenant_id, id)``, RLS ENABLE + FORCE with
  ``tenant_isolation``, composite FK ``(tenant_id, guardian_id)`` into ``sis.guardians`` (ON
  DELETE CASCADE, like ``msg.join_codes``), the restrictive ``offboarding_purge`` policy with
  ``SELECT, DELETE`` for ``sos_purger`` (ADR-0029), no ``definer_access``, nothing for
  ``sos_platform`` and nothing for ``sos_readonly`` (code hashes and the encrypted number).
  ``sos_app`` may update only the decision columns and delete for the retention job.

No permission changes: slips and decisions use ``messaging.optin.record`` and the guardian edit
permission ``student.update_nonidentity`` (checked by the students service on approval); the
"numbers to check" list uses ``message.read``.

Expand-only (invariant 12). Downgrade (lossy: printed codes and open requests) drops the table and
the column.

Revision ID: 0106_contact_changes
Revises: 0105_invoice_payment_links
Create Date: 2026-11-15
"""

from __future__ import annotations

from alembic import op

revision = "0106_contact_changes"
down_revision = "0105_invoice_payment_links"
branch_labels = None
depends_on = None

TABLE = "msg.contact_changes"
CODE = r"'^[a-z][a-z0-9_]{1,39}$'"

UPGRADE_SQL = rf"""
ALTER TABLE msg.settings ADD COLUMN contact_changes_enabled boolean NOT NULL DEFAULT false;

CREATE TABLE msg.contact_changes (
  id                     uuid PRIMARY KEY,
  tenant_id              uuid NOT NULL,
  guardian_id            uuid NOT NULL,
  code_hash              bytea NOT NULL CHECK (octet_length(code_hash) = 32),
  categories             text[] NOT NULL,
  status                 text NOT NULL DEFAULT 'issued',
  expires_at             timestamptz NOT NULL,
  old_phone_bidx         bytea CHECK (old_phone_bidx IS NULL OR octet_length(old_phone_bidx) = 32),
  old_phone_key_version  int CHECK (old_phone_key_version IS NULL OR old_phone_key_version >= 1),
  old_last4              text CHECK (old_last4 IS NULL OR old_last4 ~ '^[0-9]{{4}}$'),
  new_phone_ciphertext   bytea,
  new_last4              text CHECK (new_last4 IS NULL OR new_last4 ~ '^[0-9]{{4}}$'),
  requested_at           timestamptz,
  decide_by              timestamptz,
  decided_by             uuid,
  decided_by_membership  uuid,
  decided_at             timestamptz,
  reject_reason          text CHECK (reject_reason IS NULL OR reject_reason ~ {CODE}),
  created_by             uuid,
  created_at             timestamptz NOT NULL DEFAULT now(),
  updated_at             timestamptz NOT NULL DEFAULT now(),
  version                int NOT NULL DEFAULT 1 CHECK (version >= 1),
  CONSTRAINT contact_changes_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT contact_changes_code_key UNIQUE (tenant_id, code_hash),
  CONSTRAINT contact_changes_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT contact_changes_guardian_fk FOREIGN KEY (tenant_id, guardian_id)
    REFERENCES sis.guardians (tenant_id, id) ON DELETE CASCADE,
  CONSTRAINT contact_changes_created_by_fk FOREIGN KEY (created_by) REFERENCES core.users (id),
  CONSTRAINT contact_changes_decided_by_fk FOREIGN KEY (decided_by) REFERENCES core.users (id),
  CONSTRAINT contact_changes_categories_check CHECK (cardinality(categories) BETWEEN 1 AND 3
    AND categories <@ ARRAY['notices','attendance','fees']::text[]),
  CONSTRAINT contact_changes_status_check CHECK (status IN ('issued','pending','approved',
    'rejected','superseded','expired')),
  CONSTRAINT contact_changes_expiry CHECK (expires_at > created_at),
  -- The old number is all three or nothing (a guardian without a number may add one).
  CONSTRAINT contact_changes_old_phone CHECK ((old_phone_bidx IS NULL) =
    (old_phone_key_version IS NULL) AND (old_phone_bidx IS NULL) = (old_last4 IS NULL)),
  -- The new number exists from the parent's request on; its ciphertext only while pending.
  CONSTRAINT contact_changes_requested CHECK (CASE status
    WHEN 'issued' THEN requested_at IS NULL
    WHEN 'superseded' THEN true
    WHEN 'expired' THEN true
    ELSE requested_at IS NOT NULL END),
  CONSTRAINT contact_changes_new_phone CHECK (CASE status
    WHEN 'issued' THEN new_last4 IS NULL AND new_phone_ciphertext IS NULL
    WHEN 'pending' THEN new_last4 IS NOT NULL AND new_phone_ciphertext IS NOT NULL
      AND decide_by IS NOT NULL
    ELSE new_phone_ciphertext IS NULL END),
  CONSTRAINT contact_changes_decided CHECK ((status IN ('approved','rejected')) =
    (decided_at IS NOT NULL AND decided_by IS NOT NULL)),
  CONSTRAINT contact_changes_reject_reason CHECK ((status = 'rejected') =
    (reject_reason IS NOT NULL))
);
CREATE INDEX contact_changes_guardian_idx
  ON msg.contact_changes (tenant_id, guardian_id, created_at DESC);
CREATE INDEX contact_changes_open_idx ON msg.contact_changes (tenant_id, status, created_at)
  WHERE status IN ('issued','pending');
CREATE TRIGGER contact_changes_set_updated_at BEFORE UPDATE ON msg.contact_changes
  FOR EACH ROW EXECUTE FUNCTION core.tg_set_updated_at();
"""

GRANTS_SQL = r"""
GRANT UPDATE (contact_changes_enabled) ON msg.settings TO sos_app;
REVOKE UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER ON msg.contact_changes FROM sos_app;
GRANT SELECT, INSERT ON msg.contact_changes TO sos_app;
GRANT UPDATE (status, new_phone_ciphertext, new_last4, requested_at,
  decide_by, decided_by, decided_by_membership, decided_at, reject_reason, updated_at, version)
  ON msg.contact_changes TO sos_app;
GRANT DELETE ON msg.contact_changes TO sos_app;
REVOKE ALL ON msg.contact_changes FROM sos_readonly;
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
    # ADR-0029: the offboarding purge deletes these rows as sos_purger, only while the school
    # is offboarding and the transaction-local purge flag names it.
    op.execute(f"GRANT SELECT, DELETE ON {TABLE} TO sos_purger")
    op.execute(
        f"CREATE POLICY offboarding_purge ON {TABLE} AS RESTRICTIVE FOR ALL TO sos_purger "
        "USING (core.tenant_purge_allowed())"
    )
    op.execute(GRANTS_SQL)


def downgrade() -> None:
    # Lossy: printed change-of-number codes and open requests are dropped with the table.
    op.execute(f"DROP TABLE IF EXISTS {TABLE}")
    op.execute("ALTER TABLE msg.settings DROP COLUMN IF EXISTS contact_changes_enabled")
