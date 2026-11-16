"""Fee follow-up log: what the office did about a fee account's dues (calls, visits), promises to
pay and pauses of fee reminders (FM-09; ADR-0073; FR-FEE-246..265; US-4601..; docs/05 §15.1g;
docs/08 §26; lead defaults D93-A, PO to confirm).

One tenant table, ``fin.fee_followups`` (``tenant_id`` first, ``UNIQUE (tenant_id, id)``, RLS
ENABLE + FORCE with ``tenant_isolation``, composite FKs, restrictive ``offboarding_purge`` for
``sos_purger``, no ``definer_access``, nothing for ``sos_platform``; ADR-0013, ADR-0029):

- One row per entry about one fee account (and its student): the day it happened, what staff
  did (``action``: ``call_made`` | ``call_no_answer`` | ``spoke_to_guardian`` |
  ``visited_office`` | ``record_only``), an optional coded outcome (format CHECK; the codes are
  in ``app/fees/followups.yaml``), an optional promise to pay (by a date, amount optional), an
  optional pause of fee reminders until a date with a coded reason (or the lifting of a pause),
  and an optional short note under the school's key (``note_ciphertext`` + ``key_version``,
  AES-256-GCM with AAD ``tenant|fin.fee_followups|note_ciphertext|<id>``; C2).
- **Append-only for the app.** A mistake is corrected by a new entry naming it in
  ``corrects_id`` (at most one correction per entry: UNIQUE); nothing is edited. ``sos_app`` may
  SELECT and INSERT; it may UPDATE only ``note_ciphertext`` and ``key_version`` (DEK rotation
  re-encrypts the same text) and DELETE only for the retention job (``fees.purge_followups``,
  catalogued in ``app/privacy/holds.yaml``: entries older than the retention once the account's
  year has ended, students under a legal hold kept).

Purpose limit (invariant 14): collecting the school's own fees only; never read by insights,
Ask or any parent page. No shared CHECK vocabulary changes. Permission ``fee.followup.record``
(sensitive, no step-up) is added to the catalog; role grants of existing schools change only
with the post-migration system-role sync (ADR-0022).

Expand-only (invariant 12). Downgrade drops the table and the permission (lossy: the school's
follow-up log cannot exist below this revision).

Revision ID: 0136_fee_followups
Revises: 0135_f9_followups
Create Date: 2026-11-16
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0136_fee_followups"
down_revision = "0135_f9_followups"
branch_labels = None
depends_on = None

TABLE = "fin.fee_followups"

UPGRADE_SQL = r"""
CREATE TABLE fin.fee_followups (
  id                uuid PRIMARY KEY,
  tenant_id         uuid NOT NULL,
  account_id        uuid NOT NULL,
  student_id        uuid NOT NULL,
  entry_on          date NOT NULL,
  action            text NOT NULL,
  outcome           text,
  promised_by       date,
  promised_amount   numeric(14,2),
  pause_until       date,
  pause_reason      text,
  pause_lifted      boolean NOT NULL DEFAULT false,
  corrects_id       uuid,
  note_ciphertext   bytea,
  key_version       int,
  recorded_by       uuid NOT NULL,
  created_at        timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT fee_followups_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT fee_followups_corrected_once UNIQUE (tenant_id, corrects_id),
  CONSTRAINT fee_followups_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT fee_followups_account_fk FOREIGN KEY (tenant_id, account_id)
    REFERENCES fin.student_fee_accounts (tenant_id, id),
  CONSTRAINT fee_followups_student_fk FOREIGN KEY (tenant_id, student_id)
    REFERENCES sis.students (tenant_id, id),
  CONSTRAINT fee_followups_recorded_by_fk FOREIGN KEY (tenant_id, recorded_by)
    REFERENCES core.memberships (tenant_id, id),
  CONSTRAINT fee_followups_corrects_fk FOREIGN KEY (tenant_id, corrects_id)
    REFERENCES fin.fee_followups (tenant_id, id),
  CONSTRAINT fee_followups_action_check CHECK (action IN
    ('call_made','call_no_answer','spoke_to_guardian','visited_office','record_only')),
  CONSTRAINT fee_followups_outcome_shape CHECK (outcome IS NULL OR outcome ~ '^[a-z][a-z_]{1,39}$'),
  CONSTRAINT fee_followups_pause_reason_shape
    CHECK (pause_reason IS NULL OR pause_reason ~ '^[a-z][a-z_]{1,39}$'),
  CONSTRAINT fee_followups_promise_shape CHECK (
    promised_amount IS NULL OR (promised_by IS NOT NULL AND promised_amount > 0)),
  CONSTRAINT fee_followups_pause_shape CHECK (
    (pause_until IS NULL) = (pause_reason IS NULL)
    AND NOT (pause_lifted AND pause_until IS NOT NULL)),
  CONSTRAINT fee_followups_note_key CHECK ((note_ciphertext IS NULL) = (key_version IS NULL)),
  CONSTRAINT fee_followups_note_size
    CHECK (note_ciphertext IS NULL OR octet_length(note_ciphertext) <= 2048),
  CONSTRAINT fee_followups_key_version_positive CHECK (key_version IS NULL OR key_version >= 1),
  CONSTRAINT fee_followups_not_self CHECK (corrects_id IS NULL OR corrects_id <> id)
);
CREATE INDEX fee_followups_account_idx
  ON fin.fee_followups (tenant_id, account_id, created_at);
CREATE INDEX fee_followups_student_idx ON fin.fee_followups (tenant_id, student_id);
CREATE INDEX fee_followups_promised_idx
  ON fin.fee_followups (tenant_id, promised_by) WHERE promised_by IS NOT NULL;
CREATE INDEX fee_followups_pause_idx
  ON fin.fee_followups (tenant_id, pause_until) WHERE pause_until IS NOT NULL;
"""

GRANTS_SQL = r"""
-- Append-only for the app: the note text changes only by key rotation; rows are deleted only by
-- the retention job (and the offboarding purge as sos_purger).
REVOKE UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER ON fin.fee_followups FROM sos_app;
GRANT SELECT, INSERT, DELETE ON fin.fee_followups TO sos_app;
GRANT UPDATE (note_ciphertext, key_version) ON fin.fee_followups TO sos_app;
-- Family finances are not for reporting (docs/08 §26).
REVOKE ALL ON fin.fee_followups FROM sos_readonly;
"""

NEW_PERMISSIONS: tuple[dict[str, object], ...] = (
    {
        "key": "fee.followup.record",
        "description": "Log fee follow-ups on a student's dues (calls, visits, promises to pay) "
        "and pause fee reminders until a date, and read the short notes",
        "sensitivity": "sensitive",
        "step_up": False,
        "is_platform": False,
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
    op.execute(GRANTS_SQL)
    bind = op.get_bind()
    for row in NEW_PERMISSIONS:
        bind.execute(UPSERT, row)


def downgrade() -> None:
    # Lossy: the follow-up log cannot exist below this revision.
    bind = op.get_bind()
    for row in NEW_PERMISSIONS:
        savepoint = bind.begin_nested()
        try:
            bind.execute(sa.text("DELETE FROM core.permissions WHERE key = :k"), {"k": row["key"]})
            savepoint.commit()
        except sa.exc.IntegrityError:
            savepoint.rollback()
    op.execute(f"DROP TABLE IF EXISTS {TABLE}")
