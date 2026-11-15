"""Parent-teacher meetings: events, section slots, attendance, the section pack and the WhatsApp
invitation (wave F7; FR-PTM-001..FR-PTM-030; lead defaults, PO to confirm; docs/05 §5.8a).

- ``sis.ptm_events``: one parent-teacher meeting of the school in an academic year (title, the
  report-card period it discusses, date, time window, slot length, the attendance window the
  pack summarises, ``planned`` or ``cancelled``).
- ``sis.ptm_sections``: the sections invited to a meeting (one row per meeting and section).
- ``sis.ptm_slots``: one row per student of an invited section: the slot time staff assigned
  (never a parent; ADR-0046 allows no parent writes) and whether the family came (ticked by
  staff on the day). C2.

Tenant tables like 0114 (``tenant_id`` first, ``UNIQUE (tenant_id, id)``, RLS ENABLE + FORCE with
``tenant_isolation``, composite FKs, offboarding ``offboarding_purge`` and ``sos_purger``
grants; ADR-0029). ``sos_app`` gets only the column grants it needs and never TRUNCATE.

Also:
- ``msg.messages.purpose`` allows ``ptm_invitation`` (utility template, notice opt-ins). It also
  lists ``exam_fee_reminder`` again: 0117 rebuilt the CHECK from a list without it (FR-FEE-153
  messages could not be stored after 0117); this revision repairs that.
- ``ops.exports.kind`` allows ``ptm_pack`` (a module document: one section's PTM pack PDF).
- Three permissions: ``ptm.read``, ``ptm.manage``, ``ptm.attendance``.

Expand-only (invariant 12). Downgrade is lossy: the three tables are dropped, ``ptm_invitation``
messages and ``ptm_pack`` print jobs are deleted (as the owner, FORCE lifted for each statement
and restored in the same transaction) before the CHECKs are narrowed (``exam_fee_reminder``
stays allowed), and the permissions are removed when no role holds them.

Revision ID: 0122_ptm_pack
Revises: 0121_hpc_cards
Create Date: 2026-11-15
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0122_ptm_pack"
down_revision = "0121_hpc_cards"
branch_labels = None
depends_on = None

TABLES = ("sis.ptm_events", "sis.ptm_sections", "sis.ptm_slots")

BASE_PURPOSES = (
    "'optin_confirm','school_notice','absence_alert','fee_reminder','fee_receipt',"
    "'optin_stopped','school_closure','school_reopening','late_arrival','exam_fee_reminder',"
    "'admission_appointment','report_card'"
)
NEW_PURPOSES = BASE_PURPOSES + ",'ptm_invitation'"

KINDS_BEFORE = (
    "'board_precheck','portal_precheck','student_list','readiness_slips','apaar_consent_forms',"
    "'subject_report','privacy_notice','consent_forms','scheme_attendance','inspection_pack'"
)
KINDS_AFTER = KINDS_BEFORE + ",'ptm_pack'"
PRINT_BEFORE = (
    "'apaar_consent_forms','subject_report','privacy_notice','consent_forms',"
    "'scheme_attendance','inspection_pack'"
)
PRINT_AFTER = PRINT_BEFORE + ",'ptm_pack'"
PDF_ONLY_BEFORE = (
    "'readiness_slips','apaar_consent_forms','subject_report','privacy_notice',"
    "'consent_forms','scheme_attendance','inspection_pack'"
)
PDF_ONLY_AFTER = PDF_ONLY_BEFORE + ",'ptm_pack'"


def _exports_sql(kinds: str, print_kinds: str, pdf_only: str) -> str:
    return f"""
ALTER TABLE ops.exports DROP CONSTRAINT exports_kind_check;
ALTER TABLE ops.exports ADD CONSTRAINT exports_kind_check CHECK (kind IN ({kinds}));
ALTER TABLE ops.exports DROP CONSTRAINT exports_kind_shape;
ALTER TABLE ops.exports ADD CONSTRAINT exports_kind_shape CHECK (
  (kind = 'student_list' AND profile_key IS NULL AND profile_version IS NULL
     AND columns IS NOT NULL AND cardinality(columns) BETWEEN 1 AND 60)
  OR (kind IN ('board_precheck','portal_precheck','readiness_slips')
     AND profile_key IS NOT NULL AND profile_version IS NOT NULL AND columns IS NULL)
  OR (kind IN ({print_kinds})
     AND profile_key IS NULL AND profile_version IS NULL AND columns IS NULL));
ALTER TABLE ops.exports DROP CONSTRAINT exports_print_formats;
ALTER TABLE ops.exports ADD CONSTRAINT exports_print_formats CHECK (
  kind NOT IN ({pdf_only}) OR formats = ARRAY['pdf']::text[]);
"""


def _purposes_sql(values: str) -> str:
    return (
        "ALTER TABLE msg.messages DROP CONSTRAINT messages_purpose_check;\n"
        "ALTER TABLE msg.messages ADD CONSTRAINT messages_purpose_check "
        f"CHECK (purpose IN ({values}));"
    )


TABLES_SQL = r"""
CREATE TABLE sis.ptm_events (
  id               uuid PRIMARY KEY,
  tenant_id        uuid NOT NULL,
  academic_year_id uuid NOT NULL,
  title            text NOT NULL,
  period           text NOT NULL,
  held_on          date NOT NULL,
  starts_at        time NOT NULL,
  ends_at          time NOT NULL,
  slot_minutes     smallint NOT NULL,
  attendance_from  date NOT NULL,
  attendance_to    date NOT NULL,
  status           text NOT NULL DEFAULT 'planned',
  created_by       uuid NOT NULL,
  updated_by       uuid NOT NULL,
  created_at       timestamptz NOT NULL DEFAULT now(),
  updated_at       timestamptz NOT NULL DEFAULT now(),
  version          int NOT NULL DEFAULT 1 CHECK (version >= 1),
  CONSTRAINT ptm_events_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT ptm_events_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT ptm_events_year_fk FOREIGN KEY (tenant_id, academic_year_id)
    REFERENCES core.academic_years (tenant_id, id),
  CONSTRAINT ptm_events_created_by_fk FOREIGN KEY (created_by) REFERENCES core.users (id),
  CONSTRAINT ptm_events_updated_by_fk FOREIGN KEY (updated_by) REFERENCES core.users (id),
  CONSTRAINT ptm_events_title_len CHECK (char_length(title) BETWEEN 1 AND 120),
  CONSTRAINT ptm_events_period_check CHECK (period ~ '^(T[1-4]|annual)$'),
  CONSTRAINT ptm_events_window CHECK (ends_at > starts_at),
  CONSTRAINT ptm_events_slot_minutes CHECK (slot_minutes BETWEEN 5 AND 60),
  CONSTRAINT ptm_events_attendance_window CHECK (attendance_from <= attendance_to),
  CONSTRAINT ptm_events_status_check CHECK (status IN ('planned','cancelled'))
);
CREATE INDEX ptm_events_year_idx ON sis.ptm_events (tenant_id, academic_year_id, held_on);
CREATE TRIGGER ptm_events_set_updated_at BEFORE UPDATE ON sis.ptm_events
  FOR EACH ROW EXECUTE FUNCTION core.tg_set_updated_at();

CREATE TABLE sis.ptm_sections (
  id               uuid PRIMARY KEY,
  tenant_id        uuid NOT NULL,
  ptm_id           uuid NOT NULL,
  section_id       uuid NOT NULL,
  created_at       timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT ptm_sections_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT ptm_sections_one UNIQUE (tenant_id, ptm_id, section_id),
  CONSTRAINT ptm_sections_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT ptm_sections_event_fk FOREIGN KEY (tenant_id, ptm_id)
    REFERENCES sis.ptm_events (tenant_id, id),
  CONSTRAINT ptm_sections_section_fk FOREIGN KEY (tenant_id, section_id)
    REFERENCES core.sections (tenant_id, id)
);
CREATE INDEX ptm_sections_section_idx ON sis.ptm_sections (tenant_id, section_id);

CREATE TABLE sis.ptm_slots (
  id               uuid PRIMARY KEY,
  tenant_id        uuid NOT NULL,
  ptm_id           uuid NOT NULL,
  section_id       uuid NOT NULL,
  student_id       uuid NOT NULL,
  starts_at        time NOT NULL,
  assigned_by      uuid NOT NULL,
  attended         boolean,
  attendance_by    uuid,
  attendance_at    timestamptz,
  created_at       timestamptz NOT NULL DEFAULT now(),
  updated_at       timestamptz NOT NULL DEFAULT now(),
  version          int NOT NULL DEFAULT 1 CHECK (version >= 1),
  CONSTRAINT ptm_slots_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT ptm_slots_one UNIQUE (tenant_id, ptm_id, student_id),
  CONSTRAINT ptm_slots_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT ptm_slots_section_fk FOREIGN KEY (tenant_id, ptm_id, section_id)
    REFERENCES sis.ptm_sections (tenant_id, ptm_id, section_id),
  CONSTRAINT ptm_slots_student_fk FOREIGN KEY (tenant_id, student_id)
    REFERENCES sis.students (tenant_id, id),
  CONSTRAINT ptm_slots_assigned_by_fk FOREIGN KEY (assigned_by) REFERENCES core.users (id),
  CONSTRAINT ptm_slots_attendance_by_fk FOREIGN KEY (attendance_by) REFERENCES core.users (id),
  CONSTRAINT ptm_slots_attendance_pair
    CHECK ((attended IS NULL) = (attendance_by IS NULL AND attendance_at IS NULL))
);
CREATE INDEX ptm_slots_section_idx ON sis.ptm_slots (tenant_id, ptm_id, section_id, starts_at);
CREATE INDEX ptm_slots_student_idx ON sis.ptm_slots (tenant_id, student_id);
CREATE TRIGGER ptm_slots_set_updated_at BEFORE UPDATE ON sis.ptm_slots
  FOR EACH ROW EXECUTE FUNCTION core.tg_set_updated_at();
"""

GRANTS_SQL = r"""
REVOKE UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER ON sis.ptm_events FROM sos_app;
GRANT SELECT, INSERT ON sis.ptm_events TO sos_app;
GRANT UPDATE (title, period, held_on, starts_at, ends_at, slot_minutes, attendance_from,
              attendance_to, status, updated_by, updated_at, version)
  ON sis.ptm_events TO sos_app;
REVOKE UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER ON sis.ptm_sections FROM sos_app;
GRANT SELECT, INSERT, DELETE ON sis.ptm_sections TO sos_app;
REVOKE UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER ON sis.ptm_slots FROM sos_app;
GRANT SELECT, INSERT, DELETE ON sis.ptm_slots TO sos_app;
GRANT UPDATE (starts_at, assigned_by, attended, attendance_by, attendance_at, updated_at, version)
  ON sis.ptm_slots TO sos_app;
"""

NEW_PERMISSIONS: tuple[dict[str, object], ...] = (
    {
        "key": "ptm.read",
        "description": "See parent-teacher meetings, their slots and attendance, and download "
        "a section's PTM pack (class teachers: their sections)",
        "sensitivity": "sensitive",
        "step_up": False,
        "is_platform": False,
    },
    {
        "key": "ptm.manage",
        "description": "Plan parent-teacher meetings: date, time window, sections and the "
        "families' slots",
        "sensitivity": "sensitive",
        "step_up": False,
        "is_platform": False,
    },
    {
        "key": "ptm.attendance",
        "description": "Tick which families came to a parent-teacher meeting (class teachers: "
        "their sections)",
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

UNFORCE_MESSAGES = "ALTER TABLE msg.messages NO FORCE ROW LEVEL SECURITY"  # nosemgrep: sos-migration-rls-bypass -- owner deletes every school's ptm_invitation messages on downgrade before narrowing the purpose CHECK; FORCE is restored in the same transaction
REFORCE_MESSAGES = "ALTER TABLE msg.messages FORCE ROW LEVEL SECURITY"
UNFORCE_EXPORTS = "ALTER TABLE ops.exports NO FORCE ROW LEVEL SECURITY"  # nosemgrep: sos-migration-rls-bypass -- owner deletes every school's ptm_pack print jobs on downgrade before narrowing the kind CHECKs; FORCE is restored in the same transaction
REFORCE_EXPORTS = "ALTER TABLE ops.exports FORCE ROW LEVEL SECURITY"


def _protect(table: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON {table} "
        "USING (tenant_id = core.current_tenant()) "
        "WITH CHECK (tenant_id = core.current_tenant())"
    )
    # ADR-0029: the offboarding purge deletes these rows as sos_purger, only while the school
    # is offboarding and the transaction-local purge flag names it.
    op.execute(f"GRANT SELECT, DELETE ON {table} TO sos_purger")
    op.execute(
        f"CREATE POLICY offboarding_purge ON {table} AS RESTRICTIVE FOR ALL TO sos_purger "
        "USING (core.tenant_purge_allowed())"
    )


def upgrade() -> None:
    op.execute(TABLES_SQL)
    for table in TABLES:
        _protect(table)
    op.execute(GRANTS_SQL)
    op.execute(_purposes_sql(NEW_PURPOSES))
    op.execute(_exports_sql(KINDS_AFTER, PRINT_AFTER, PDF_ONLY_AFTER))
    bind = op.get_bind()
    for row in NEW_PERMISSIONS:
        bind.execute(UPSERT, row)


def downgrade() -> None:
    # Lossy: meetings, slots, invitations and pack print jobs cannot exist below this revision.
    bind = op.get_bind()
    for row in NEW_PERMISSIONS:
        savepoint = bind.begin_nested()
        try:
            bind.execute(sa.text("DELETE FROM core.permissions WHERE key = :k"), {"k": row["key"]})
            savepoint.commit()
        except sa.exc.IntegrityError:
            savepoint.rollback()
    op.execute(UNFORCE_EXPORTS)
    op.execute("DELETE FROM ops.exports WHERE kind = 'ptm_pack'")
    op.execute(REFORCE_EXPORTS)
    op.execute(_exports_sql(KINDS_BEFORE, PRINT_BEFORE, PDF_ONLY_BEFORE))
    op.execute(UNFORCE_MESSAGES)
    op.execute("DELETE FROM msg.messages WHERE purpose = 'ptm_invitation'")
    op.execute(REFORCE_MESSAGES)
    op.execute(_purposes_sql(BASE_PURPOSES))
    for table in reversed(TABLES):
        op.execute(f"DROP TABLE IF EXISTS {table}")
