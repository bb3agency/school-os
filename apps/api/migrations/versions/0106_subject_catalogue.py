"""Subject catalogue and subject-teacher allocations (FT-02; lead decision D88; ADR-0060;
FR-MRK-026..FR-MRK-040; docs/05 §6.4).

- ``sis.subjects``: the subjects a class studies in one academic year: a short ``code``
  (upper case, unique per class and year), an English ``name`` (unique per class and year,
  whatever its case), the default ``max_marks``, an ``optional`` (elective) flag and an optional
  ``language_group`` key (``first_language``...). ``source`` says whether the row came from the
  versioned board defaults (``app/academics/subjects.yaml``, ``verified: false``) or was added
  by the school. A subject is never deleted by the app: ``retired_at`` hides it from new marks
  (marks keep pointing at it).
- ``sis.subject_allocations``: teacher membership x section x subject (who teaches what; NOT a
  timetable: no periods, rooms or days). The reach of ``marks.subject.record`` /
  ``marks.subject.read`` (ADR-0060). The service checks the subject belongs to the section's
  class and year.
- ``sis.exam_marks.subject_id`` (new, nullable): the catalogue subject a paper is for. New
  papers of a class with a catalogue carry it; older free-text papers get it only through the
  audited one-off mapping (FR-MRK-036), never silently. ``sos_app`` may now also update
  ``subject`` and ``subject_id`` (the mapping renames a paper to its catalogue name).

No student data in the two new tables: subject names, class and section ids, membership ids
(who teaches what, like ``core.sections.class_teacher_membership_id``). Tenant tables like
0089 (``tenant_id`` first, ``UNIQUE (tenant_id, id)``, RLS ENABLE + FORCE with
``tenant_isolation``, composite FKs, offboarding ``offboarding_purge`` and ``sos_purger`` grants;
ADR-0029). ``sos_app``: subjects SELECT, INSERT and UPDATE of the editable columns; allocations
SELECT, INSERT and DELETE (a mistaken allocation is removed, audited), never UPDATE or TRUNCATE.

Expand-only (invariant 12). Downgrade drops the column (lossy: the papers' catalogue links)
and both tables (lossy: the schools' catalogues and allocations).

Revision ID: 0106_subject_catalogue
Revises: 0105_invoice_payment_links
Create Date: 2026-11-15
"""

from __future__ import annotations

from alembic import op

revision = "0106_subject_catalogue"
down_revision = "0105_invoice_payment_links"
branch_labels = None
depends_on = None

SUBJECTS = "sis.subjects"
ALLOCATIONS = "sis.subject_allocations"

TABLES_SQL = r"""
CREATE TABLE sis.subjects (
  id               uuid PRIMARY KEY,
  tenant_id        uuid NOT NULL,
  academic_year_id uuid NOT NULL,
  class_id         uuid NOT NULL,
  code             text NOT NULL,
  name             text NOT NULL,
  max_marks        numeric(6,2) NOT NULL DEFAULT 100,
  optional         boolean NOT NULL DEFAULT false,
  language_group   text,
  position         smallint NOT NULL DEFAULT 0,
  source           text NOT NULL DEFAULT 'school',
  retired_at       timestamptz,
  created_by       uuid NOT NULL,
  updated_by       uuid NOT NULL,
  created_at       timestamptz NOT NULL DEFAULT now(),
  updated_at       timestamptz NOT NULL DEFAULT now(),
  version          int NOT NULL DEFAULT 1 CHECK (version >= 1),
  CONSTRAINT subjects_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT subjects_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT subjects_year_fk FOREIGN KEY (tenant_id, academic_year_id)
    REFERENCES core.academic_years (tenant_id, id),
  CONSTRAINT subjects_class_fk FOREIGN KEY (tenant_id, class_id)
    REFERENCES core.classes (tenant_id, id),
  CONSTRAINT subjects_created_by_fk FOREIGN KEY (created_by) REFERENCES core.users (id),
  CONSTRAINT subjects_updated_by_fk FOREIGN KEY (updated_by) REFERENCES core.users (id),
  CONSTRAINT subjects_code_format CHECK (code ~ '^[A-Z0-9][A-Z0-9-]{0,11}$'),
  CONSTRAINT subjects_name_len CHECK (char_length(name) BETWEEN 1 AND 60),
  CONSTRAINT subjects_max_range CHECK (max_marks > 0 AND max_marks <= 1000),
  CONSTRAINT subjects_language_group_format
    CHECK (language_group IS NULL OR language_group ~ '^[a-z][a-z0-9_]{1,31}$'),
  CONSTRAINT subjects_position_range CHECK (position BETWEEN 0 AND 999),
  CONSTRAINT subjects_source_check CHECK (source IN ('default','school'))
);
CREATE UNIQUE INDEX subjects_code_key
  ON sis.subjects (tenant_id, academic_year_id, class_id, code);
CREATE UNIQUE INDEX subjects_name_key
  ON sis.subjects (tenant_id, academic_year_id, class_id, lower(name));
CREATE TRIGGER subjects_set_updated_at BEFORE UPDATE ON sis.subjects
  FOR EACH ROW EXECUTE FUNCTION core.tg_set_updated_at();

CREATE TABLE sis.subject_allocations (
  id            uuid PRIMARY KEY,
  tenant_id     uuid NOT NULL,
  membership_id uuid NOT NULL,
  section_id    uuid NOT NULL,
  subject_id    uuid NOT NULL,
  created_by    uuid NOT NULL,
  created_at    timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT subject_allocations_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT subject_allocations_one UNIQUE (tenant_id, membership_id, section_id, subject_id),
  CONSTRAINT subject_allocations_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT subject_allocations_membership_fk FOREIGN KEY (tenant_id, membership_id)
    REFERENCES core.memberships (tenant_id, id),
  CONSTRAINT subject_allocations_section_fk FOREIGN KEY (tenant_id, section_id)
    REFERENCES core.sections (tenant_id, id),
  CONSTRAINT subject_allocations_subject_fk FOREIGN KEY (tenant_id, subject_id)
    REFERENCES sis.subjects (tenant_id, id),
  CONSTRAINT subject_allocations_created_by_fk FOREIGN KEY (created_by) REFERENCES core.users (id)
);
CREATE INDEX subject_allocations_section_idx
  ON sis.subject_allocations (tenant_id, section_id);
CREATE INDEX subject_allocations_subject_idx
  ON sis.subject_allocations (tenant_id, subject_id);

ALTER TABLE sis.exam_marks ADD COLUMN subject_id uuid;
ALTER TABLE sis.exam_marks ADD CONSTRAINT exam_marks_subject_fk FOREIGN KEY (tenant_id, subject_id)
  REFERENCES sis.subjects (tenant_id, id);
CREATE INDEX exam_marks_subject_idx ON sis.exam_marks (tenant_id, subject_id)
  WHERE subject_id IS NOT NULL;
"""

GRANTS_SQL = r"""
REVOKE UPDATE, DELETE, TRUNCATE ON sis.subjects FROM sos_app;
GRANT SELECT, INSERT ON sis.subjects TO sos_app;
GRANT UPDATE (code, name, max_marks, optional, language_group, position, retired_at, updated_by,
              updated_at, version)
  ON sis.subjects TO sos_app;
REVOKE UPDATE, TRUNCATE ON sis.subject_allocations FROM sos_app;
GRANT SELECT, INSERT, DELETE ON sis.subject_allocations TO sos_app;
GRANT UPDATE (subject, subject_id) ON sis.exam_marks TO sos_app;
"""


def upgrade() -> None:
    op.execute(TABLES_SQL)
    for table in (SUBJECTS, ALLOCATIONS):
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


def downgrade() -> None:
    op.execute("REVOKE UPDATE (subject, subject_id) ON sis.exam_marks FROM sos_app")
    op.execute("DROP INDEX IF EXISTS sis.exam_marks_subject_idx")
    op.execute("ALTER TABLE sis.exam_marks DROP CONSTRAINT IF EXISTS exam_marks_subject_fk")
    op.execute("ALTER TABLE sis.exam_marks DROP COLUMN IF EXISTS subject_id")
    op.execute(f"DROP TABLE IF EXISTS {ALLOCATIONS}")
    op.execute(f"DROP TABLE IF EXISTS {SUBJECTS}")
