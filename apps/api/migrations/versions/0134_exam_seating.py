"""Internal exam schedule, exam rooms, seating plans, hall tickets and invigilation duties (wave
F10; FR-EXM-001..FR-EXM-050; ADR-0074; lead defaults, PO to confirm; docs/05 §6.4c).

The school's own exams only (``sis.exams``). The class timetable stays out of scope (docs/01
§7.3): nothing here is a weekly period plan.

- ``sis.exam_schedule_entries``: one paper of an exam for one class and catalogue subject: the
  date, the session (``FN`` forenoon or ``AN`` afternoon) and the IST time window. Clashes (the
  same class twice in one session) and holidays are warnings, never refused by the database.
- ``sis.exam_rooms``: the school's rooms with their bench grid (rows x columns) and seats per
  bench. Archived, never deleted (``active``).
- ``sis.seating_plans``: one plan per exam session (exam, date, session), ``draft`` or
  ``locked`` (once printed); the last unlock and its reason stay on the row.
- ``sis.seating_plan_rooms``: the rooms of a plan in order, with the grid as it was when the
  plan was made (a later room change never moves a planned seat).
- ``sis.seat_assignments``: one seat (room, bench row, bench column, seat on the bench) per
  sitting student. A seat holds one student (deferrable unique, so two students swap in one
  transaction). C2.
- ``sis.invigilation_duties``: staff memberships on duty in a plan's room; one room per person
  per session.

Tenant tables like 0122 (``tenant_id`` first, ``UNIQUE (tenant_id, id)``, RLS ENABLE + FORCE with
``tenant_isolation``, composite FKs, offboarding ``offboarding_purge`` and ``sos_purger``
grants; ADR-0029). ``sos_app`` gets only the column grants it needs and never TRUNCATE.

Also:
- ``ops.exports.kind`` allows ``hall_tickets`` (a module document: one section's hall tickets
  as one PDF).
- Two permissions: ``exam.schedule.read`` and ``exam.schedule.manage``.

Expand-only (invariant 12). Downgrade is lossy: the six tables are dropped, ``hall_tickets``
print jobs are deleted (as the owner, FORCE lifted for that statement and restored in the same
transaction) before the CHECKs are narrowed, and the permissions are removed when no role holds
them.

Revision ID: 0134_exam_seating
Revises: 0133_attendance_letters
Create Date: 2026-11-16
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0134_exam_seating"
down_revision = "0133_attendance_letters"
branch_labels = None
depends_on = None

TABLES = (
    "sis.exam_schedule_entries",
    "sis.exam_rooms",
    "sis.seating_plans",
    "sis.seating_plan_rooms",
    "sis.seat_assignments",
    "sis.invigilation_duties",
)

# The kind lists as 0122_ptm_pack left them.
KINDS_BEFORE = (
    "'board_precheck','portal_precheck','student_list','readiness_slips','apaar_consent_forms',"
    "'subject_report','privacy_notice','consent_forms','scheme_attendance','inspection_pack',"
    "'ptm_pack'"
)
KINDS_AFTER = KINDS_BEFORE + ",'hall_tickets'"
PRINT_BEFORE = (
    "'apaar_consent_forms','subject_report','privacy_notice','consent_forms',"
    "'scheme_attendance','inspection_pack','ptm_pack'"
)
PRINT_AFTER = PRINT_BEFORE + ",'hall_tickets'"
PDF_ONLY_BEFORE = (
    "'readiness_slips','apaar_consent_forms','subject_report','privacy_notice',"
    "'consent_forms','scheme_attendance','inspection_pack','ptm_pack'"
)
PDF_ONLY_AFTER = PDF_ONLY_BEFORE + ",'hall_tickets'"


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


TABLES_SQL = r"""
CREATE TABLE sis.exam_schedule_entries (
  id               uuid PRIMARY KEY,
  tenant_id        uuid NOT NULL,
  exam_id          uuid NOT NULL,
  class_id         uuid NOT NULL,
  subject_id       uuid NOT NULL,
  sits_on          date NOT NULL,
  session          text NOT NULL,
  starts_at        time NOT NULL,
  ends_at          time NOT NULL,
  created_by       uuid NOT NULL,
  updated_by       uuid NOT NULL,
  created_at       timestamptz NOT NULL DEFAULT now(),
  updated_at       timestamptz NOT NULL DEFAULT now(),
  version          int NOT NULL DEFAULT 1 CHECK (version >= 1),
  CONSTRAINT exam_schedule_entries_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT exam_schedule_entries_one UNIQUE (tenant_id, exam_id, class_id, subject_id),
  CONSTRAINT exam_schedule_entries_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT exam_schedule_entries_exam_fk FOREIGN KEY (tenant_id, exam_id)
    REFERENCES sis.exams (tenant_id, id),
  CONSTRAINT exam_schedule_entries_class_fk FOREIGN KEY (tenant_id, class_id)
    REFERENCES core.classes (tenant_id, id),
  CONSTRAINT exam_schedule_entries_subject_fk FOREIGN KEY (tenant_id, subject_id)
    REFERENCES sis.subjects (tenant_id, id),
  CONSTRAINT exam_schedule_entries_created_by_fk FOREIGN KEY (created_by) REFERENCES core.users (id),
  CONSTRAINT exam_schedule_entries_updated_by_fk FOREIGN KEY (updated_by) REFERENCES core.users (id),
  CONSTRAINT exam_schedule_entries_session_check CHECK (session IN ('FN','AN')),
  CONSTRAINT exam_schedule_entries_window CHECK (ends_at > starts_at)
);
CREATE INDEX exam_schedule_entries_session_idx
  ON sis.exam_schedule_entries (tenant_id, exam_id, sits_on, session);
CREATE TRIGGER exam_schedule_entries_set_updated_at BEFORE UPDATE ON sis.exam_schedule_entries
  FOR EACH ROW EXECUTE FUNCTION core.tg_set_updated_at();

CREATE TABLE sis.exam_rooms (
  id               uuid PRIMARY KEY,
  tenant_id        uuid NOT NULL,
  name             text NOT NULL,
  bench_rows       smallint NOT NULL,
  bench_columns    smallint NOT NULL,
  seats_per_bench  smallint NOT NULL,
  active           boolean NOT NULL DEFAULT true,
  created_by       uuid NOT NULL,
  updated_by       uuid NOT NULL,
  created_at       timestamptz NOT NULL DEFAULT now(),
  updated_at       timestamptz NOT NULL DEFAULT now(),
  version          int NOT NULL DEFAULT 1 CHECK (version >= 1),
  CONSTRAINT exam_rooms_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT exam_rooms_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT exam_rooms_created_by_fk FOREIGN KEY (created_by) REFERENCES core.users (id),
  CONSTRAINT exam_rooms_updated_by_fk FOREIGN KEY (updated_by) REFERENCES core.users (id),
  CONSTRAINT exam_rooms_name_len CHECK (char_length(name) BETWEEN 1 AND 60),
  CONSTRAINT exam_rooms_rows CHECK (bench_rows BETWEEN 1 AND 40),
  CONSTRAINT exam_rooms_columns CHECK (bench_columns BETWEEN 1 AND 12),
  CONSTRAINT exam_rooms_seats CHECK (seats_per_bench BETWEEN 1 AND 3)
);
CREATE UNIQUE INDEX exam_rooms_name_key ON sis.exam_rooms (tenant_id, lower(name));
CREATE TRIGGER exam_rooms_set_updated_at BEFORE UPDATE ON sis.exam_rooms
  FOR EACH ROW EXECUTE FUNCTION core.tg_set_updated_at();

CREATE TABLE sis.seating_plans (
  id                    uuid PRIMARY KEY,
  tenant_id             uuid NOT NULL,
  exam_id               uuid NOT NULL,
  sits_on               date NOT NULL,
  session               text NOT NULL,
  status                text NOT NULL DEFAULT 'draft',
  algorithm             text NOT NULL,
  students              int NOT NULL DEFAULT 0 CHECK (students >= 0),
  same_class_neighbours int NOT NULL DEFAULT 0 CHECK (same_class_neighbours >= 0),
  locked_at             timestamptz,
  locked_by             uuid,
  unlocked_at           timestamptz,
  unlocked_by           uuid,
  unlock_reason         text,
  created_by            uuid NOT NULL,
  updated_by            uuid NOT NULL,
  created_at            timestamptz NOT NULL DEFAULT now(),
  updated_at            timestamptz NOT NULL DEFAULT now(),
  version               int NOT NULL DEFAULT 1 CHECK (version >= 1),
  CONSTRAINT seating_plans_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT seating_plans_one UNIQUE (tenant_id, exam_id, sits_on, session),
  CONSTRAINT seating_plans_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT seating_plans_exam_fk FOREIGN KEY (tenant_id, exam_id)
    REFERENCES sis.exams (tenant_id, id),
  CONSTRAINT seating_plans_locked_by_fk FOREIGN KEY (locked_by) REFERENCES core.users (id),
  CONSTRAINT seating_plans_unlocked_by_fk FOREIGN KEY (unlocked_by) REFERENCES core.users (id),
  CONSTRAINT seating_plans_created_by_fk FOREIGN KEY (created_by) REFERENCES core.users (id),
  CONSTRAINT seating_plans_updated_by_fk FOREIGN KEY (updated_by) REFERENCES core.users (id),
  CONSTRAINT seating_plans_session_check CHECK (session IN ('FN','AN')),
  CONSTRAINT seating_plans_status_check CHECK (status IN ('draft','locked')),
  CONSTRAINT seating_plans_algorithm_check CHECK (algorithm ~ '^[a-z][a-z0-9-]{1,30}$'),
  CONSTRAINT seating_plans_lock_pair
    CHECK ((status = 'locked') = (locked_at IS NOT NULL AND locked_by IS NOT NULL)),
  CONSTRAINT seating_plans_unlock_triple
    CHECK ((unlocked_at IS NULL) = (unlocked_by IS NULL AND unlock_reason IS NULL)),
  CONSTRAINT seating_plans_reason_len
    CHECK (unlock_reason IS NULL OR char_length(unlock_reason) BETWEEN 1 AND 500)
);
CREATE TRIGGER seating_plans_set_updated_at BEFORE UPDATE ON sis.seating_plans
  FOR EACH ROW EXECUTE FUNCTION core.tg_set_updated_at();

CREATE TABLE sis.seating_plan_rooms (
  id               uuid PRIMARY KEY,
  tenant_id        uuid NOT NULL,
  plan_id          uuid NOT NULL,
  room_id          uuid NOT NULL,
  position         smallint NOT NULL,
  bench_rows       smallint NOT NULL,
  bench_columns    smallint NOT NULL,
  seats_per_bench  smallint NOT NULL,
  created_at       timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT seating_plan_rooms_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT seating_plan_rooms_one UNIQUE (tenant_id, plan_id, room_id),
  CONSTRAINT seating_plan_rooms_position_key UNIQUE (tenant_id, plan_id, position),
  CONSTRAINT seating_plan_rooms_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT seating_plan_rooms_plan_fk FOREIGN KEY (tenant_id, plan_id)
    REFERENCES sis.seating_plans (tenant_id, id),
  CONSTRAINT seating_plan_rooms_room_fk FOREIGN KEY (tenant_id, room_id)
    REFERENCES sis.exam_rooms (tenant_id, id),
  CONSTRAINT seating_plan_rooms_position CHECK (position BETWEEN 1 AND 60),
  CONSTRAINT seating_plan_rooms_rows CHECK (bench_rows BETWEEN 1 AND 40),
  CONSTRAINT seating_plan_rooms_columns CHECK (bench_columns BETWEEN 1 AND 12),
  CONSTRAINT seating_plan_rooms_seats CHECK (seats_per_bench BETWEEN 1 AND 3)
);
CREATE INDEX seating_plan_rooms_room_idx ON sis.seating_plan_rooms (tenant_id, room_id);

CREATE TABLE sis.seat_assignments (
  id               uuid PRIMARY KEY,
  tenant_id        uuid NOT NULL,
  plan_id          uuid NOT NULL,
  room_id          uuid NOT NULL,
  student_id       uuid NOT NULL,
  section_id       uuid NOT NULL,
  bench_row        smallint NOT NULL,
  bench_column     smallint NOT NULL,
  bench_seat       smallint NOT NULL,
  updated_by       uuid NOT NULL,
  created_at       timestamptz NOT NULL DEFAULT now(),
  updated_at       timestamptz NOT NULL DEFAULT now(),
  version          int NOT NULL DEFAULT 1 CHECK (version >= 1),
  CONSTRAINT seat_assignments_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT seat_assignments_student_one UNIQUE (tenant_id, plan_id, student_id),
  CONSTRAINT seat_assignments_seat_one
    UNIQUE (tenant_id, plan_id, room_id, bench_row, bench_column, bench_seat)
    DEFERRABLE INITIALLY IMMEDIATE,
  CONSTRAINT seat_assignments_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT seat_assignments_room_fk FOREIGN KEY (tenant_id, plan_id, room_id)
    REFERENCES sis.seating_plan_rooms (tenant_id, plan_id, room_id),
  CONSTRAINT seat_assignments_student_fk FOREIGN KEY (tenant_id, student_id)
    REFERENCES sis.students (tenant_id, id),
  CONSTRAINT seat_assignments_section_fk FOREIGN KEY (tenant_id, section_id)
    REFERENCES core.sections (tenant_id, id),
  CONSTRAINT seat_assignments_updated_by_fk FOREIGN KEY (updated_by) REFERENCES core.users (id),
  CONSTRAINT seat_assignments_row CHECK (bench_row BETWEEN 1 AND 40),
  CONSTRAINT seat_assignments_column CHECK (bench_column BETWEEN 1 AND 12),
  CONSTRAINT seat_assignments_seat CHECK (bench_seat BETWEEN 1 AND 3)
);
CREATE INDEX seat_assignments_student_idx ON sis.seat_assignments (tenant_id, student_id);
CREATE INDEX seat_assignments_section_idx ON sis.seat_assignments (tenant_id, plan_id, section_id);
CREATE TRIGGER seat_assignments_set_updated_at BEFORE UPDATE ON sis.seat_assignments
  FOR EACH ROW EXECUTE FUNCTION core.tg_set_updated_at();

CREATE TABLE sis.invigilation_duties (
  id               uuid PRIMARY KEY,
  tenant_id        uuid NOT NULL,
  plan_id          uuid NOT NULL,
  room_id          uuid NOT NULL,
  membership_id    uuid NOT NULL,
  created_by       uuid NOT NULL,
  created_at       timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT invigilation_duties_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT invigilation_duties_one UNIQUE (tenant_id, plan_id, membership_id),
  CONSTRAINT invigilation_duties_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT invigilation_duties_room_fk FOREIGN KEY (tenant_id, plan_id, room_id)
    REFERENCES sis.seating_plan_rooms (tenant_id, plan_id, room_id),
  CONSTRAINT invigilation_duties_membership_fk FOREIGN KEY (tenant_id, membership_id)
    REFERENCES core.memberships (tenant_id, id),
  CONSTRAINT invigilation_duties_created_by_fk FOREIGN KEY (created_by) REFERENCES core.users (id)
);
CREATE INDEX invigilation_duties_membership_idx
  ON sis.invigilation_duties (tenant_id, membership_id);
"""

GRANTS_SQL = r"""
REVOKE UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER ON sis.exam_schedule_entries FROM sos_app;
GRANT SELECT, INSERT, DELETE ON sis.exam_schedule_entries TO sos_app;
GRANT UPDATE (subject_id, sits_on, session, starts_at, ends_at, updated_by, updated_at, version)
  ON sis.exam_schedule_entries TO sos_app;
REVOKE UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER ON sis.exam_rooms FROM sos_app;
GRANT SELECT, INSERT ON sis.exam_rooms TO sos_app;
GRANT UPDATE (name, bench_rows, bench_columns, seats_per_bench, active, updated_by, updated_at,
              version)
  ON sis.exam_rooms TO sos_app;
REVOKE UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER ON sis.seating_plans FROM sos_app;
GRANT SELECT, INSERT ON sis.seating_plans TO sos_app;
GRANT UPDATE (status, algorithm, students, same_class_neighbours, locked_at, locked_by,
              unlocked_at, unlocked_by, unlock_reason, updated_by, updated_at, version)
  ON sis.seating_plans TO sos_app;
REVOKE UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER ON sis.seating_plan_rooms FROM sos_app;
GRANT SELECT, INSERT, DELETE ON sis.seating_plan_rooms TO sos_app;
REVOKE UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER ON sis.seat_assignments FROM sos_app;
GRANT SELECT, INSERT, DELETE ON sis.seat_assignments TO sos_app;
GRANT UPDATE (room_id, bench_row, bench_column, bench_seat, updated_by, updated_at, version)
  ON sis.seat_assignments TO sos_app;
REVOKE UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER ON sis.invigilation_duties FROM sos_app;
GRANT SELECT, INSERT, DELETE ON sis.invigilation_duties TO sos_app;
"""

NEW_PERMISSIONS: tuple[dict[str, object], ...] = (
    {
        "key": "exam.schedule.read",
        "description": "See the exam schedule, your invigilation duties and print hall tickets "
        "(class teachers: their sections); seating plans, door lists and the duty chart "
        "school-wide",
        "sensitivity": "sensitive",
        "step_up": False,
        "is_platform": False,
    },
    {
        "key": "exam.schedule.manage",
        "description": "Plan the exam schedule, rooms, seating plans and invigilation duties, "
        "and unlock a printed seating plan with a reason",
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

UNFORCE_EXPORTS = "ALTER TABLE ops.exports NO FORCE ROW LEVEL SECURITY"  # nosemgrep: sos-migration-rls-bypass -- owner deletes every school's hall_tickets print jobs on downgrade before narrowing the kind CHECKs; FORCE is restored in the same transaction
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
    op.execute(_exports_sql(KINDS_AFTER, PRINT_AFTER, PDF_ONLY_AFTER))
    bind = op.get_bind()
    for row in NEW_PERMISSIONS:
        bind.execute(UPSERT, row)


def downgrade() -> None:
    # Lossy: schedules, rooms, seating plans, duties and hall-ticket print jobs cannot exist
    # below this revision.
    bind = op.get_bind()
    for row in NEW_PERMISSIONS:
        savepoint = bind.begin_nested()
        try:
            bind.execute(sa.text("DELETE FROM core.permissions WHERE key = :k"), {"k": row["key"]})
            savepoint.commit()
        except sa.exc.IntegrityError:
            savepoint.rollback()
    op.execute(UNFORCE_EXPORTS)
    op.execute("DELETE FROM ops.exports WHERE kind = 'hall_tickets'")
    op.execute(REFORCE_EXPORTS)
    op.execute(_exports_sql(KINDS_BEFORE, PRINT_BEFORE, PDF_ONLY_BEFORE))
    for table in reversed(TABLES):
        op.execute(f"DROP TABLE IF EXISTS {table}")
