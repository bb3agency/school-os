"""Holistic progress cards for Classes I-VIII (FT-05; ADR-0066; lead decision D90;
FR-HPC-001..FR-HPC-040; docs/05 §5.8).

- ``sis.hpc_class_formats``: the HPC format a class follows in one academic year (a key of
  ``app/hpc/formats/*.yaml`` and the file version it was set with). One row per class and year.
  No personal data (record class ``hpc_formats``).
- ``sis.hpc_entries``: one value per student, term, part (teacher, self, peer, parent,
  about_me), domain and item: a descriptor level (1..5) or a short text (at most 300
  characters, Aadhaar-checked by the service). Self, peer and parent values are keyed in by
  staff from paper (no student or parent login); the classmate who gave a peer view is never
  recorded. C2 (record class ``hpc_records``).
- ``sis.hpc_batches`` / ``sis.hpc_cards``: one batch per section and term; each generation
  freezes every student's card (``content``, its SHA-256); once the principal approves, each
  card's PDF is a document (``kb.documents`` purpose ``report_card``, as FT-04) and a
  regeneration adds a new version to the same document.

Tenant tables like 0114 (``tenant_id`` first, ``UNIQUE (tenant_id, id)``, RLS ENABLE + FORCE with
``tenant_isolation``, composite FKs, offboarding ``offboarding_purge`` and ``sos_purger``
grants; ADR-0029). ``sos_app`` gets the column grants it needs and never TRUNCATE; entries may be
deleted (clearing a cell), batches and cards may not.

Expand-only (invariant 12). Downgrade drops the four tables (lossy: formats, entries, batches;
the card documents stay) and removes the new permissions when no role holds them.

Revision ID: 0121_hpc_cards
Revises: 0120_parent_report_card_link
Create Date: 2026-11-15
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0121_hpc_cards"
down_revision = "0120_parent_report_card_link"
branch_labels = None
depends_on = None

TABLES = (
    "sis.hpc_class_formats",
    "sis.hpc_entries",
    "sis.hpc_batches",
    "sis.hpc_cards",
)

TABLES_SQL = r"""
CREATE TABLE sis.hpc_class_formats (
  id               uuid PRIMARY KEY,
  tenant_id        uuid NOT NULL,
  academic_year_id uuid NOT NULL,
  class_id         uuid NOT NULL,
  format_key       text NOT NULL,
  format_version   int NOT NULL CHECK (format_version >= 1),
  created_by       uuid NOT NULL,
  updated_by       uuid NOT NULL,
  created_at       timestamptz NOT NULL DEFAULT now(),
  updated_at       timestamptz NOT NULL DEFAULT now(),
  version          int NOT NULL DEFAULT 1 CHECK (version >= 1),
  CONSTRAINT hpc_class_formats_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT hpc_class_formats_one UNIQUE (tenant_id, academic_year_id, class_id),
  CONSTRAINT hpc_class_formats_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT hpc_class_formats_year_fk FOREIGN KEY (tenant_id, academic_year_id)
    REFERENCES core.academic_years (tenant_id, id),
  CONSTRAINT hpc_class_formats_class_fk FOREIGN KEY (tenant_id, class_id)
    REFERENCES core.classes (tenant_id, id),
  CONSTRAINT hpc_class_formats_created_by_fk FOREIGN KEY (created_by) REFERENCES core.users (id),
  CONSTRAINT hpc_class_formats_updated_by_fk FOREIGN KEY (updated_by) REFERENCES core.users (id),
  CONSTRAINT hpc_class_formats_key_format CHECK (format_key ~ '^[a-z0-9][a-z0-9-]{1,63}$')
);
CREATE TRIGGER hpc_class_formats_set_updated_at BEFORE UPDATE ON sis.hpc_class_formats
  FOR EACH ROW EXECUTE FUNCTION core.tg_set_updated_at();

CREATE TABLE sis.hpc_entries (
  id               uuid PRIMARY KEY,
  tenant_id        uuid NOT NULL,
  academic_year_id uuid NOT NULL,
  student_id       uuid NOT NULL,
  section_id       uuid NOT NULL,
  term             text NOT NULL,
  format_key       text NOT NULL,
  format_version   int NOT NULL CHECK (format_version >= 1),
  part             text NOT NULL,
  domain_key       text NOT NULL,
  item_key         text NOT NULL,
  level            smallint,
  text_value       text,
  recorded_by      uuid NOT NULL,
  created_at       timestamptz NOT NULL DEFAULT now(),
  updated_at       timestamptz NOT NULL DEFAULT now(),
  version          int NOT NULL DEFAULT 1 CHECK (version >= 1),
  CONSTRAINT hpc_entries_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT hpc_entries_one
    UNIQUE (tenant_id, academic_year_id, student_id, term, part, domain_key, item_key),
  CONSTRAINT hpc_entries_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT hpc_entries_year_fk FOREIGN KEY (tenant_id, academic_year_id)
    REFERENCES core.academic_years (tenant_id, id),
  CONSTRAINT hpc_entries_student_fk FOREIGN KEY (tenant_id, student_id)
    REFERENCES sis.students (tenant_id, id),
  CONSTRAINT hpc_entries_section_fk FOREIGN KEY (tenant_id, section_id)
    REFERENCES core.sections (tenant_id, id),
  CONSTRAINT hpc_entries_recorded_by_fk FOREIGN KEY (recorded_by) REFERENCES core.users (id),
  CONSTRAINT hpc_entries_term_check CHECK (term ~ '^T[1-4]$'),
  CONSTRAINT hpc_entries_part_check
    CHECK (part IN ('teacher','self','peer','parent','about_me')),
  CONSTRAINT hpc_entries_keys_format CHECK (
    domain_key ~ '^[a-z][a-z0-9_]{0,39}$' AND item_key ~ '^[a-z][a-z0-9_]{0,39}$'),
  CONSTRAINT hpc_entries_level_range CHECK (level IS NULL OR level BETWEEN 1 AND 5),
  CONSTRAINT hpc_entries_text_len
    CHECK (text_value IS NULL OR char_length(text_value) BETWEEN 1 AND 300),
  CONSTRAINT hpc_entries_one_value CHECK ((level IS NULL) <> (text_value IS NULL))
);
CREATE INDEX hpc_entries_section_idx ON sis.hpc_entries (tenant_id, section_id, term);
CREATE INDEX hpc_entries_student_idx ON sis.hpc_entries (tenant_id, student_id);
CREATE TRIGGER hpc_entries_set_updated_at BEFORE UPDATE ON sis.hpc_entries
  FOR EACH ROW EXECUTE FUNCTION core.tg_set_updated_at();

CREATE TABLE sis.hpc_batches (
  id               uuid PRIMARY KEY,
  tenant_id        uuid NOT NULL,
  academic_year_id uuid NOT NULL,
  section_id       uuid NOT NULL,
  term             text NOT NULL,
  format_key       text NOT NULL,
  format_version   int NOT NULL CHECK (format_version >= 1),
  status           text NOT NULL DEFAULT 'pending_approval',
  generation       int NOT NULL DEFAULT 1 CHECK (generation >= 1),
  generated_by     uuid NOT NULL,
  generated_at     timestamptz NOT NULL DEFAULT now(),
  approved_by      uuid,
  approved_at      timestamptz,
  created_at       timestamptz NOT NULL DEFAULT now(),
  updated_at       timestamptz NOT NULL DEFAULT now(),
  version          int NOT NULL DEFAULT 1 CHECK (version >= 1),
  CONSTRAINT hpc_batches_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT hpc_batches_one UNIQUE (tenant_id, academic_year_id, section_id, term),
  CONSTRAINT hpc_batches_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT hpc_batches_year_fk FOREIGN KEY (tenant_id, academic_year_id)
    REFERENCES core.academic_years (tenant_id, id),
  CONSTRAINT hpc_batches_section_fk FOREIGN KEY (tenant_id, section_id)
    REFERENCES core.sections (tenant_id, id),
  CONSTRAINT hpc_batches_generated_by_fk FOREIGN KEY (generated_by) REFERENCES core.users (id),
  CONSTRAINT hpc_batches_approved_by_fk FOREIGN KEY (approved_by) REFERENCES core.users (id),
  CONSTRAINT hpc_batches_term_check CHECK (term ~ '^T[1-4]$'),
  CONSTRAINT hpc_batches_status_check CHECK (status IN ('pending_approval','approved')),
  CONSTRAINT hpc_batches_approval_pair
    CHECK ((status = 'approved') = (approved_by IS NOT NULL AND approved_at IS NOT NULL))
);
CREATE TRIGGER hpc_batches_set_updated_at BEFORE UPDATE ON sis.hpc_batches
  FOR EACH ROW EXECUTE FUNCTION core.tg_set_updated_at();

CREATE TABLE sis.hpc_cards (
  id               uuid PRIMARY KEY,
  tenant_id        uuid NOT NULL,
  batch_id         uuid NOT NULL,
  student_id       uuid NOT NULL,
  generation       int NOT NULL CHECK (generation >= 1),
  content          jsonb NOT NULL,
  content_sha256   bytea NOT NULL CHECK (octet_length(content_sha256) = 32),
  document_id      uuid,
  pdf_generation   int,
  pdf_status       text NOT NULL DEFAULT 'none',
  pdf_error        text,
  created_at       timestamptz NOT NULL DEFAULT now(),
  updated_at       timestamptz NOT NULL DEFAULT now(),
  version          int NOT NULL DEFAULT 1 CHECK (version >= 1),
  CONSTRAINT hpc_cards_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT hpc_cards_one UNIQUE (tenant_id, batch_id, student_id),
  CONSTRAINT hpc_cards_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT hpc_cards_batch_fk FOREIGN KEY (tenant_id, batch_id)
    REFERENCES sis.hpc_batches (tenant_id, id),
  CONSTRAINT hpc_cards_student_fk FOREIGN KEY (tenant_id, student_id)
    REFERENCES sis.students (tenant_id, id),
  CONSTRAINT hpc_cards_document_fk FOREIGN KEY (tenant_id, document_id)
    REFERENCES kb.documents (tenant_id, id),
  CONSTRAINT hpc_cards_content_object CHECK (jsonb_typeof(content) = 'object'),
  CONSTRAINT hpc_cards_pdf_status_check CHECK (pdf_status IN ('none','queued','ready','failed')),
  CONSTRAINT hpc_cards_pdf_ready CHECK (pdf_status <> 'ready' OR document_id IS NOT NULL),
  CONSTRAINT hpc_cards_pdf_error_len CHECK (pdf_error IS NULL OR char_length(pdf_error) <= 64)
);
CREATE INDEX hpc_cards_student_idx ON sis.hpc_cards (tenant_id, student_id);
CREATE INDEX hpc_cards_document_idx ON sis.hpc_cards (tenant_id, document_id)
  WHERE document_id IS NOT NULL;
CREATE TRIGGER hpc_cards_set_updated_at BEFORE UPDATE ON sis.hpc_cards
  FOR EACH ROW EXECUTE FUNCTION core.tg_set_updated_at();
"""

GRANTS_SQL = r"""
REVOKE UPDATE, DELETE, TRUNCATE ON sis.hpc_class_formats FROM sos_app;
GRANT SELECT, INSERT ON sis.hpc_class_formats TO sos_app;
GRANT UPDATE (format_key, format_version, updated_by, updated_at, version)
  ON sis.hpc_class_formats TO sos_app;
REVOKE UPDATE, TRUNCATE ON sis.hpc_entries FROM sos_app;
GRANT SELECT, INSERT, DELETE ON sis.hpc_entries TO sos_app;
GRANT UPDATE (section_id, format_key, format_version, level, text_value, recorded_by, updated_at,
              version)
  ON sis.hpc_entries TO sos_app;
REVOKE UPDATE, DELETE, TRUNCATE ON sis.hpc_batches FROM sos_app;
GRANT SELECT, INSERT ON sis.hpc_batches TO sos_app;
GRANT UPDATE (format_key, format_version, status, generation, generated_by, generated_at,
              approved_by, approved_at, updated_at, version)
  ON sis.hpc_batches TO sos_app;
REVOKE UPDATE, DELETE, TRUNCATE ON sis.hpc_cards FROM sos_app;
GRANT SELECT, INSERT ON sis.hpc_cards TO sos_app;
GRANT UPDATE (generation, content, content_sha256, document_id, pdf_generation, pdf_status,
              pdf_error, updated_at, version)
  ON sis.hpc_cards TO sos_app;
"""

NEW_PERMISSIONS: tuple[dict[str, object], ...] = (
    {
        "key": "hpc.read",
        "description": "See holistic progress card entries, batches and print previews and "
        "download card PDFs (class teachers: their sections)",
        "sensitivity": "sensitive",
        "step_up": False,
        "is_platform": False,
    },
    {
        "key": "hpc.record",
        "description": "Key in holistic progress card entries from the paper sheets, including "
        "the self, peer and parent sections (class teachers: their sections)",
        "sensitivity": "sensitive",
        "step_up": False,
        "is_platform": False,
    },
    {
        "key": "hpc.setup",
        "description": "Choose the holistic progress card format each class follows",
        "sensitivity": "normal",
        "step_up": False,
        "is_platform": False,
    },
    {
        "key": "hpc.generate",
        "description": "Generate and regenerate a section's holistic progress cards",
        "sensitivity": "sensitive",
        "step_up": False,
        "is_platform": False,
    },
    {
        "key": "hpc.approve",
        "description": "Approve and release a section's holistic progress cards for printing",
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
    op.execute(TABLES_SQL)
    for table in TABLES:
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
    bind = op.get_bind()
    for row in NEW_PERMISSIONS:
        savepoint = bind.begin_nested()
        try:
            bind.execute(sa.text("DELETE FROM core.permissions WHERE key = :k"), {"k": row["key"]})
            savepoint.commit()
        except sa.exc.IntegrityError:
            savepoint.rollback()
    for table in reversed(TABLES):
        op.execute(f"DROP TABLE IF EXISTS {table}")
