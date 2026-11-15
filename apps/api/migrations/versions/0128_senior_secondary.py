"""CBSE senior secondary streams and subject combinations (wave F9; ADR-0071;
FR-SNR-001..FR-SNR-040; lead defaults, PO to confirm; docs/05 §16.15).

- ``sis.senior_streams``: the streams a CBSE school defines for Classes XI and XII (for example
  Science, Commerce, Humanities; CBSE itself has none), with an optional starter template key
  and a retired mark. C1 configuration: nothing about one person.
- ``sis.senior_stream_subjects``: the CBSE subject codes a stream offers and whether every
  student of the stream takes the subject (``required``). Codes are checked against
  ``app/students/senior_secondary.yaml`` by the service (three digits here).
- ``sis.senior_student_streams``: the stream one student studies in (one row per student; the
  XI-XII course is one composite course, so the stream carries into XII). C2, not an identity
  field: staff record it without a change request.

The subject choice itself is NOT stored here: it is the FO-10 attribute values
``first_language`` (subject 1) and ``board_subjects`` (subjects 2 onwards, in order), so the
CBSE registration and LOC pre-check profiles, DQ-032 and the FT-10 marks pre-check read the same
values (ADR-0071 decision 2).

Tenant tables like 0124 (``tenant_id`` first, ``UNIQUE (tenant_id, id)``, RLS ENABLE + FORCE
with ``tenant_isolation``, composite FKs, offboarding ``offboarding_purge`` and ``sos_purger``
grants; ADR-0029). ``sos_app`` gets only the column grants it needs and never TRUNCATE. No new
permission (stream setup uses ``tenant.structure.manage``; the choices use the student
permissions). No shared CHECK is rebuilt.

Expand-only (invariant 12). Downgrade is lossy: the three tables are dropped (the subject
choices stay, they are attribute values).

Revision ID: 0128_senior_secondary
Revises: 0127_whatsapp_relay
Create Date: 2026-11-16
"""

from __future__ import annotations

from alembic import op

revision = "0128_senior_secondary"
down_revision = "0127_whatsapp_relay"
branch_labels = None
depends_on = None

TABLES = (
    "sis.senior_streams",
    "sis.senior_stream_subjects",
    "sis.senior_student_streams",
)

TABLES_SQL = r"""
CREATE TABLE sis.senior_streams (
  id            uuid PRIMARY KEY,
  tenant_id     uuid NOT NULL,
  name          text NOT NULL,
  template_key  text,
  sort_order    int NOT NULL DEFAULT 0,
  retired_at    timestamptz,
  retired_by    uuid,
  created_by    uuid NOT NULL,
  updated_by    uuid NOT NULL,
  created_at    timestamptz NOT NULL DEFAULT now(),
  updated_at    timestamptz NOT NULL DEFAULT now(),
  version       int NOT NULL DEFAULT 1 CHECK (version >= 1),
  CONSTRAINT senior_streams_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT senior_streams_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT senior_streams_created_by_fk FOREIGN KEY (created_by) REFERENCES core.users (id),
  CONSTRAINT senior_streams_updated_by_fk FOREIGN KEY (updated_by) REFERENCES core.users (id),
  CONSTRAINT senior_streams_retired_by_fk FOREIGN KEY (retired_by) REFERENCES core.users (id),
  CONSTRAINT senior_streams_name_len CHECK (char_length(name) BETWEEN 2 AND 80),
  CONSTRAINT senior_streams_template CHECK (
    template_key IS NULL OR template_key ~ '^[a-z][a-z0-9_]{1,39}$'),
  CONSTRAINT senior_streams_sort CHECK (sort_order BETWEEN 0 AND 999),
  CONSTRAINT senior_streams_retired CHECK ((retired_at IS NULL) = (retired_by IS NULL))
);
CREATE UNIQUE INDEX senior_streams_name_once ON sis.senior_streams (tenant_id, lower(name))
  WHERE retired_at IS NULL;
CREATE TRIGGER senior_streams_set_updated_at BEFORE UPDATE ON sis.senior_streams
  FOR EACH ROW EXECUTE FUNCTION core.tg_set_updated_at();

CREATE TABLE sis.senior_stream_subjects (
  id          uuid PRIMARY KEY,
  tenant_id   uuid NOT NULL,
  stream_id   uuid NOT NULL,
  code        text NOT NULL,
  required    boolean NOT NULL DEFAULT false,
  position    int NOT NULL DEFAULT 0,
  created_at  timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT senior_stream_subjects_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT senior_stream_subjects_once UNIQUE (tenant_id, stream_id, code),
  CONSTRAINT senior_stream_subjects_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT senior_stream_subjects_stream_fk FOREIGN KEY (tenant_id, stream_id)
    REFERENCES sis.senior_streams (tenant_id, id),
  CONSTRAINT senior_stream_subjects_code CHECK (code ~ '^[0-9]{3}$'),
  CONSTRAINT senior_stream_subjects_position CHECK (position BETWEEN 0 AND 199)
);
CREATE INDEX senior_stream_subjects_stream_idx
  ON sis.senior_stream_subjects (tenant_id, stream_id, position);

CREATE TABLE sis.senior_student_streams (
  id           uuid PRIMARY KEY,
  tenant_id    uuid NOT NULL,
  student_id   uuid NOT NULL,
  stream_id    uuid NOT NULL,
  recorded_by  uuid NOT NULL,
  updated_by   uuid NOT NULL,
  created_at   timestamptz NOT NULL DEFAULT now(),
  updated_at   timestamptz NOT NULL DEFAULT now(),
  version      int NOT NULL DEFAULT 1 CHECK (version >= 1),
  CONSTRAINT senior_student_streams_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT senior_student_streams_once UNIQUE (tenant_id, student_id),
  CONSTRAINT senior_student_streams_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT senior_student_streams_student_fk FOREIGN KEY (tenant_id, student_id)
    REFERENCES sis.students (tenant_id, id),
  CONSTRAINT senior_student_streams_stream_fk FOREIGN KEY (tenant_id, stream_id)
    REFERENCES sis.senior_streams (tenant_id, id),
  CONSTRAINT senior_student_streams_recorded_by_fk
    FOREIGN KEY (recorded_by) REFERENCES core.users (id),
  CONSTRAINT senior_student_streams_updated_by_fk
    FOREIGN KEY (updated_by) REFERENCES core.users (id)
);
CREATE INDEX senior_student_streams_stream_idx
  ON sis.senior_student_streams (tenant_id, stream_id);
CREATE TRIGGER senior_student_streams_set_updated_at BEFORE UPDATE ON sis.senior_student_streams
  FOR EACH ROW EXECUTE FUNCTION core.tg_set_updated_at();
"""

GRANTS_SQL = r"""
REVOKE UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER ON sis.senior_streams FROM sos_app;
GRANT SELECT, INSERT ON sis.senior_streams TO sos_app;
GRANT UPDATE (name, sort_order, retired_at, retired_by, updated_by, updated_at, version)
  ON sis.senior_streams TO sos_app;
REVOKE UPDATE, TRUNCATE, REFERENCES, TRIGGER ON sis.senior_stream_subjects FROM sos_app;
GRANT SELECT, INSERT, DELETE ON sis.senior_stream_subjects TO sos_app;
REVOKE UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER ON sis.senior_student_streams FROM sos_app;
GRANT SELECT, INSERT ON sis.senior_student_streams TO sos_app;
GRANT UPDATE (stream_id, updated_by, updated_at, version)
  ON sis.senior_student_streams TO sos_app;
"""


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


def downgrade() -> None:
    # Lossy: the school's streams and the students' streams cannot exist below this revision.
    for table in reversed(TABLES):
        op.execute(f"DROP TABLE IF EXISTS {table}")
