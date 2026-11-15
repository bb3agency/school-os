"""FT-07 board attendance eligibility (CBSE 75%) and the condonation request register
(FR-ATT-036..FR-ATT-060; US-4201..US-4205; docs/05 §6.4, docs/08 §25).

Two tenant tables (``tenant_id`` first, ``UNIQUE (tenant_id, id)``, RLS ENABLE + FORCE with
``tenant_isolation``, composite FKs, the restrictive ``offboarding_purge`` policy with SELECT and
DELETE for ``sos_purger``; ADR-0013, ADR-0029):

- ``sis.attendance_eligibility_settings``: per academic year and board, the school's counting
  window (``starts_on`` .. ``ends_on``, the board's attendance cut-off) and the classes the rule
  is shown for (the board's classes plus optional ones such as IX and XI). C1: nothing about a
  person. Without a row SchoolOS uses the defaults of ``app/academics/eligibility.yaml``.
- ``sis.attendance_condonations``: the school's register of condonation requests it sends to
  the board: student, section, reason **category** (``medical`` | ``sports`` |
  ``other_serious``, checked by the app against the YAML; format CHECK here), an optional
  supporting document (composite FK into ``kb.documents``, ``ON DELETE SET NULL``; the upload
  purpose is ``evidence``, C3, under the document ACL), an optional typed note (never for
  ``medical``: CHECK; no diagnosis text is ever stored), the figures shown when it was recorded,
  the principal's recommendation (all-or-none CHECK), the status the staff record (``draft`` ->
  ``sent`` -> ``accepted`` | ``rejected``, or ``withdrawn``) with the dates and the board's
  reference. At most one request per student and year that is not withdrawn. C2 (an exam
  eligibility record like the attendance register; ``refused_official_record``).

``sos_app`` may SELECT, INSERT and UPDATE listed columns; never DELETE (only the offboarding
purge removes rows). The permission catalog gets ``attendance_eligibility.read``,
``attendance_eligibility.manage`` and ``attendance_eligibility.recommend`` (sensitive, no
step-up). Role grants of existing schools change only with the post-migration system-role sync
(ADR-0022). No shared CHECK vocabulary changes (reminders reuse the portal calendar's
``portal_calendar`` task source and template).

Expand-only (invariant 12). Downgrade drops both tables (lossy: the school's windows and the
condonation register) and removes the catalog keys when no role holds them.

Revision ID: 0129_attendance_eligibility
Revises: 0128_senior_secondary
Create Date: 2026-11-16
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0129_attendance_eligibility"
down_revision = "0128_senior_secondary"
branch_labels = None
depends_on = None

# Children before parents (the offboarding purge deletes in this order).
TENANT_TABLES = (
    "sis.attendance_condonations",
    "sis.attendance_eligibility_settings",
)

UPGRADE_SQL = r"""
CREATE TABLE sis.attendance_eligibility_settings (
  id               uuid PRIMARY KEY,
  tenant_id        uuid NOT NULL,
  academic_year_id uuid NOT NULL,
  board            text NOT NULL CHECK (board IN ('BSEAP','CBSE','CISCE')),
  starts_on        date NOT NULL,
  ends_on          date NOT NULL,
  class_codes      text[] NOT NULL,
  updated_by       uuid NOT NULL,
  created_at       timestamptz NOT NULL DEFAULT now(),
  updated_at       timestamptz NOT NULL DEFAULT now(),
  version          integer NOT NULL DEFAULT 1 CHECK (version >= 1),
  CONSTRAINT attendance_eligibility_settings_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT attendance_eligibility_settings_one_per_year
    UNIQUE (tenant_id, academic_year_id, board),
  CONSTRAINT attendance_eligibility_settings_window CHECK (ends_on >= starts_on),
  CONSTRAINT attendance_eligibility_settings_classes CHECK (
    cardinality(class_codes) BETWEEN 1 AND 8
    AND array_position(class_codes, NULL) IS NULL),
  CONSTRAINT attendance_eligibility_settings_tenant_fk
    FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT attendance_eligibility_settings_year_fk FOREIGN KEY (tenant_id, academic_year_id)
    REFERENCES core.academic_years (tenant_id, id),
  CONSTRAINT attendance_eligibility_settings_updated_by_fk
    FOREIGN KEY (updated_by) REFERENCES core.users (id)
);
CREATE TRIGGER attendance_eligibility_settings_set_updated_at
  BEFORE UPDATE ON sis.attendance_eligibility_settings
  FOR EACH ROW EXECUTE FUNCTION core.tg_set_updated_at();

CREATE TABLE sis.attendance_condonations (
  id                 uuid PRIMARY KEY,
  tenant_id          uuid NOT NULL,
  academic_year_id   uuid NOT NULL,
  student_id         uuid NOT NULL,
  section_id         uuid NOT NULL,
  board              text NOT NULL CHECK (board IN ('BSEAP','CBSE','CISCE')),
  reason             text NOT NULL,
  document_id        uuid,
  note               text,
  days_requested     smallint CHECK (days_requested IS NULL OR days_requested BETWEEN 1 AND 366),
  percent_shown      numeric(4,1)
    CHECK (percent_shown IS NULL OR percent_shown BETWEEN 0 AND 100),
  attended_shown     smallint CHECK (attended_shown IS NULL OR attended_shown BETWEEN 0 AND 366),
  counted_shown      smallint CHECK (counted_shown IS NULL OR counted_shown BETWEEN 0 AND 366),
  rule_version       integer NOT NULL CHECK (rule_version >= 1),
  recommendation     text CHECK (recommendation IS NULL
                                 OR recommendation IN ('recommended','not_recommended')),
  recommended_by     uuid,
  recommended_at     timestamptz,
  status             text NOT NULL DEFAULT 'draft',
  sent_on            date,
  decided_on         date,
  board_reference    text CHECK (board_reference IS NULL
                                 OR char_length(board_reference) BETWEEN 1 AND 100),
  created_by         uuid NOT NULL,
  updated_by         uuid NOT NULL,
  created_at         timestamptz NOT NULL DEFAULT now(),
  updated_at         timestamptz NOT NULL DEFAULT now(),
  version            integer NOT NULL DEFAULT 1 CHECK (version >= 1),
  CONSTRAINT attendance_condonations_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT attendance_condonations_reason_format CHECK (reason ~ '^[a-z][a-z0-9_]{1,30}$'),
  CONSTRAINT attendance_condonations_note CHECK (
    note IS NULL OR (char_length(note) BETWEEN 1 AND 500 AND reason <> 'medical')),
  CONSTRAINT attendance_condonations_status
    CHECK (status IN ('draft','sent','accepted','rejected','withdrawn')),
  CONSTRAINT attendance_condonations_recommended CHECK (
    (recommendation IS NULL) = (recommended_by IS NULL)
    AND (recommendation IS NULL) = (recommended_at IS NULL)),
  CONSTRAINT attendance_condonations_sent CHECK (
    status NOT IN ('sent','accepted','rejected') OR sent_on IS NOT NULL),
  CONSTRAINT attendance_condonations_decided CHECK (
    (status IN ('accepted','rejected')) = (decided_on IS NOT NULL)
    AND (decided_on IS NULL OR decided_on >= sent_on)),
  CONSTRAINT attendance_condonations_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT attendance_condonations_year_fk FOREIGN KEY (tenant_id, academic_year_id)
    REFERENCES core.academic_years (tenant_id, id),
  CONSTRAINT attendance_condonations_student_fk FOREIGN KEY (tenant_id, student_id)
    REFERENCES sis.students (tenant_id, id),
  CONSTRAINT attendance_condonations_section_fk FOREIGN KEY (tenant_id, section_id)
    REFERENCES core.sections (tenant_id, id),
  CONSTRAINT attendance_condonations_document_fk FOREIGN KEY (tenant_id, document_id)
    REFERENCES kb.documents (tenant_id, id) ON DELETE SET NULL (document_id),
  CONSTRAINT attendance_condonations_recommended_by_fk
    FOREIGN KEY (recommended_by) REFERENCES core.users (id),
  CONSTRAINT attendance_condonations_created_by_fk FOREIGN KEY (created_by) REFERENCES core.users (id),
  CONSTRAINT attendance_condonations_updated_by_fk FOREIGN KEY (updated_by) REFERENCES core.users (id)
);
CREATE UNIQUE INDEX attendance_condonations_one_open
  ON sis.attendance_condonations (tenant_id, academic_year_id, student_id)
  WHERE status <> 'withdrawn';
CREATE INDEX attendance_condonations_year_idx
  ON sis.attendance_condonations (tenant_id, academic_year_id, status);
CREATE INDEX attendance_condonations_student_idx
  ON sis.attendance_condonations (tenant_id, student_id);
CREATE INDEX attendance_condonations_document_idx
  ON sis.attendance_condonations (tenant_id, document_id) WHERE document_id IS NOT NULL;
CREATE TRIGGER attendance_condonations_set_updated_at BEFORE UPDATE ON sis.attendance_condonations
  FOR EACH ROW EXECUTE FUNCTION core.tg_set_updated_at();
"""

GRANTS_SQL = r"""
REVOKE UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER
  ON sis.attendance_eligibility_settings FROM sos_app;
GRANT SELECT, INSERT ON sis.attendance_eligibility_settings TO sos_app;
GRANT UPDATE (starts_on, ends_on, class_codes, updated_by, updated_at, version)
  ON sis.attendance_eligibility_settings TO sos_app;
REVOKE UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER ON sis.attendance_condonations FROM sos_app;
GRANT SELECT, INSERT ON sis.attendance_condonations TO sos_app;
GRANT UPDATE (reason, document_id, note, days_requested, recommendation, recommended_by,
  recommended_at, status, sent_on, decided_on, board_reference, updated_by, updated_at, version)
  ON sis.attendance_condonations TO sos_app;
"""

NEW_PERMISSIONS: tuple[dict[str, object], ...] = (
    {
        "key": "attendance_eligibility.read",
        "description": "See board attendance eligibility (attendance % against the board's "
        "threshold, the below-threshold list and sheet) and the condonation register (class "
        "teachers: their sections)",
        "sensitivity": "sensitive",
        "step_up": False,
        "is_platform": False,
    },
    {
        "key": "attendance_eligibility.manage",
        "description": "Set the attendance counting window and classes, and keep the "
        "condonation request register (reason category, supporting document, sent, accepted "
        "or rejected by the board)",
        "sensitivity": "sensitive",
        "step_up": False,
        "is_platform": False,
    },
    {
        "key": "attendance_eligibility.recommend",
        "description": "Record the principal's recommendation on a condonation request",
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
    for table in TENANT_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {table} "
            "USING (tenant_id = core.current_tenant()) "
            "WITH CHECK (tenant_id = core.current_tenant())"
        )
        # ADR-0029: the offboarding purge deletes these rows as sos_purger, only while the
        # school is offboarding and the transaction-local purge flag names it.
        op.execute(f"GRANT SELECT, DELETE ON {table} TO sos_purger")
        op.execute(
            f"CREATE POLICY offboarding_purge ON {table} AS RESTRICTIVE FOR ALL TO sos_purger "
            "USING (core.tenant_purge_allowed())"
        )
    op.execute(GRANTS_SQL)
    bind = op.get_bind()
    for row in NEW_PERMISSIONS:
        bind.execute(UPSERT, row)


def downgrade() -> None:
    # Lossy: the counting windows and the condonation register cannot exist below this revision.
    bind = op.get_bind()
    for row in NEW_PERMISSIONS:
        savepoint = bind.begin_nested()
        try:
            bind.execute(sa.text("DELETE FROM core.permissions WHERE key = :k"), {"k": row["key"]})
            savepoint.commit()
        except sa.exc.IntegrityError:
            savepoint.rollback()
    for table in TENANT_TABLES:
        op.execute(f"DROP TABLE IF EXISTS {table}")
