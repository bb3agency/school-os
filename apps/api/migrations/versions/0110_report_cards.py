"""Assessment schemes per class and year, derived subject results and printed report cards
(FT-03, FT-04; lead decision D89; FR-MRK-041..FR-MRK-060, FR-RC-001..FR-RC-030; docs/05 §6.4).

- ``sis.class_schemes``: the assessment scheme a class follows in one academic year (a key of
  ``app/academics/schemes/*.yaml`` and the file version it was set with) and the school's
  weights per component (bounded by the scheme; no formulas). One row per class and year.
- ``sis.exams.scheme_key`` / ``exam_type`` (new, nullable, both or neither): what an exam is in a
  scheme (e.g. ``bseap-cce`` / ``FA1``); its term and component come from the scheme file. At
  most one exam per scheme and exam type in a year.
- ``sis.subject_results``: DERIVED weighted results per student, catalogue subject and period
  (``T1``..``T4`` or ``annual``): percentage, grade, the components used. Written only by the
  recompute that runs in the same transaction as every marks write, mapping, exam tag or scheme
  change; never typed (no route writes it). C2 (a student's results).
- ``sis.report_card_settings``: one row per school: print a section rank (off by default) and
  the logo document printed on the letterhead.
- ``sis.report_card_remarks``: the class teacher's typed remark per student and period
  (length-limited, Aadhaar-checked by the service; never derived from flags or behaviour notes:
  invariant 14). C2.
- ``sis.report_card_batches`` / ``sis.report_cards``: one batch per section and period; each
  generation freezes every student's card (``content``, its SHA-256) and, once the principal
  approves, each card's PDF is a document (``kb.documents`` purpose ``report_card``, new); a
  regeneration adds a new version to the same document.

Tenant tables like 0106 (``tenant_id`` first, ``UNIQUE (tenant_id, id)``, RLS ENABLE + FORCE with
``tenant_isolation``, composite FKs, offboarding ``offboarding_purge`` and ``sos_purger``
grants; ADR-0029). ``sos_app`` gets the column grants it needs and never TRUNCATE; subject
results may be deleted (a recompute drops a period that no longer has papers).

Expand-only (invariant 12). Downgrade drops the tables and the exam columns (lossy: schemes,
results, remarks, batches; report-card documents stay, the purpose constraint is restored NOT
VALID so they are kept) and removes the new permissions when no role holds them.

Revision ID: 0110_report_cards
Revises: 0109_absence_replies
Create Date: 2026-11-15
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0110_report_cards"
down_revision = "0109_absence_replies"
branch_labels = None
depends_on = None

TABLES = (
    "sis.class_schemes",
    "sis.subject_results",
    "sis.report_card_settings",
    "sis.report_card_remarks",
    "sis.report_card_batches",
    "sis.report_cards",
)
PURPOSES_BEFORE = (
    "('evidence','register_scan','circular','policy','other','import_file','certificate',"
    "'fee_receipt')"
)
PURPOSES_AFTER = (
    "('evidence','register_scan','circular','policy','other','import_file','certificate',"
    "'fee_receipt','report_card')"
)

TABLES_SQL = r"""
CREATE TABLE sis.class_schemes (
  id               uuid PRIMARY KEY,
  tenant_id        uuid NOT NULL,
  academic_year_id uuid NOT NULL,
  class_id         uuid NOT NULL,
  scheme_key       text NOT NULL,
  scheme_version   int NOT NULL CHECK (scheme_version >= 1),
  weights          jsonb NOT NULL,
  created_by       uuid NOT NULL,
  updated_by       uuid NOT NULL,
  created_at       timestamptz NOT NULL DEFAULT now(),
  updated_at       timestamptz NOT NULL DEFAULT now(),
  version          int NOT NULL DEFAULT 1 CHECK (version >= 1),
  CONSTRAINT class_schemes_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT class_schemes_one UNIQUE (tenant_id, academic_year_id, class_id),
  CONSTRAINT class_schemes_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT class_schemes_year_fk FOREIGN KEY (tenant_id, academic_year_id)
    REFERENCES core.academic_years (tenant_id, id),
  CONSTRAINT class_schemes_class_fk FOREIGN KEY (tenant_id, class_id)
    REFERENCES core.classes (tenant_id, id),
  CONSTRAINT class_schemes_created_by_fk FOREIGN KEY (created_by) REFERENCES core.users (id),
  CONSTRAINT class_schemes_updated_by_fk FOREIGN KEY (updated_by) REFERENCES core.users (id),
  CONSTRAINT class_schemes_key_format CHECK (scheme_key ~ '^[a-z][a-z0-9-]{1,31}$'),
  CONSTRAINT class_schemes_weights_object CHECK (jsonb_typeof(weights) = 'object')
);
CREATE TRIGGER class_schemes_set_updated_at BEFORE UPDATE ON sis.class_schemes
  FOR EACH ROW EXECUTE FUNCTION core.tg_set_updated_at();

ALTER TABLE sis.exams ADD COLUMN scheme_key text, ADD COLUMN exam_type text;
ALTER TABLE sis.exams
  ADD CONSTRAINT exams_scheme_pair CHECK ((scheme_key IS NULL) = (exam_type IS NULL)),
  ADD CONSTRAINT exams_scheme_key_format
    CHECK (scheme_key IS NULL OR scheme_key ~ '^[a-z][a-z0-9-]{1,31}$'),
  ADD CONSTRAINT exams_exam_type_format CHECK (exam_type IS NULL OR exam_type ~ '^[A-Z][A-Z0-9]{0,7}$');
CREATE UNIQUE INDEX exams_scheme_type_key ON sis.exams (tenant_id, academic_year_id, scheme_key, exam_type)
  WHERE scheme_key IS NOT NULL;

CREATE TABLE sis.subject_results (
  id               uuid PRIMARY KEY,
  tenant_id        uuid NOT NULL,
  academic_year_id uuid NOT NULL,
  class_id         uuid NOT NULL,
  student_id       uuid NOT NULL,
  subject_id       uuid NOT NULL,
  period           text NOT NULL,
  scheme_key       text NOT NULL,
  scheme_version   int NOT NULL,
  percent          numeric(5,2),
  grade            text,
  points           smallint,
  components       jsonb NOT NULL,
  exam_ids         uuid[] NOT NULL DEFAULT '{}',
  computed_at      timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT subject_results_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT subject_results_one UNIQUE (tenant_id, academic_year_id, student_id, subject_id, period),
  CONSTRAINT subject_results_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT subject_results_year_fk FOREIGN KEY (tenant_id, academic_year_id)
    REFERENCES core.academic_years (tenant_id, id),
  CONSTRAINT subject_results_class_fk FOREIGN KEY (tenant_id, class_id)
    REFERENCES core.classes (tenant_id, id),
  CONSTRAINT subject_results_student_fk FOREIGN KEY (tenant_id, student_id)
    REFERENCES sis.students (tenant_id, id),
  CONSTRAINT subject_results_subject_fk FOREIGN KEY (tenant_id, subject_id)
    REFERENCES sis.subjects (tenant_id, id),
  CONSTRAINT subject_results_period_check CHECK (period ~ '^(T[1-4]|annual)$'),
  CONSTRAINT subject_results_percent_range CHECK (percent IS NULL OR percent BETWEEN 0 AND 100),
  CONSTRAINT subject_results_grade_len CHECK (grade IS NULL OR char_length(grade) BETWEEN 1 AND 4),
  CONSTRAINT subject_results_components_array CHECK (jsonb_typeof(components) = 'array')
);
CREATE INDEX subject_results_class_idx
  ON sis.subject_results (tenant_id, academic_year_id, class_id, period);
CREATE INDEX subject_results_student_idx ON sis.subject_results (tenant_id, student_id);

CREATE TABLE sis.report_card_settings (
  id               uuid PRIMARY KEY,
  tenant_id        uuid NOT NULL,
  print_rank       boolean NOT NULL DEFAULT false,
  logo_document_id uuid,
  updated_by       uuid NOT NULL,
  created_at       timestamptz NOT NULL DEFAULT now(),
  updated_at       timestamptz NOT NULL DEFAULT now(),
  version          int NOT NULL DEFAULT 1 CHECK (version >= 1),
  CONSTRAINT report_card_settings_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT report_card_settings_one UNIQUE (tenant_id),
  CONSTRAINT report_card_settings_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT report_card_settings_logo_fk FOREIGN KEY (tenant_id, logo_document_id)
    REFERENCES kb.documents (tenant_id, id),
  CONSTRAINT report_card_settings_updated_by_fk FOREIGN KEY (updated_by) REFERENCES core.users (id)
);
CREATE TRIGGER report_card_settings_set_updated_at BEFORE UPDATE ON sis.report_card_settings
  FOR EACH ROW EXECUTE FUNCTION core.tg_set_updated_at();

CREATE TABLE sis.report_card_remarks (
  id               uuid PRIMARY KEY,
  tenant_id        uuid NOT NULL,
  academic_year_id uuid NOT NULL,
  student_id       uuid NOT NULL,
  section_id       uuid NOT NULL,
  period           text NOT NULL,
  remark           text NOT NULL,
  written_by       uuid NOT NULL,
  created_at       timestamptz NOT NULL DEFAULT now(),
  updated_at       timestamptz NOT NULL DEFAULT now(),
  version          int NOT NULL DEFAULT 1 CHECK (version >= 1),
  CONSTRAINT report_card_remarks_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT report_card_remarks_one UNIQUE (tenant_id, academic_year_id, student_id, period),
  CONSTRAINT report_card_remarks_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT report_card_remarks_year_fk FOREIGN KEY (tenant_id, academic_year_id)
    REFERENCES core.academic_years (tenant_id, id),
  CONSTRAINT report_card_remarks_student_fk FOREIGN KEY (tenant_id, student_id)
    REFERENCES sis.students (tenant_id, id),
  CONSTRAINT report_card_remarks_section_fk FOREIGN KEY (tenant_id, section_id)
    REFERENCES core.sections (tenant_id, id),
  CONSTRAINT report_card_remarks_written_by_fk FOREIGN KEY (written_by) REFERENCES core.users (id),
  CONSTRAINT report_card_remarks_period_check CHECK (period ~ '^(T[1-4]|annual)$'),
  CONSTRAINT report_card_remarks_len CHECK (char_length(remark) BETWEEN 1 AND 600)
);
CREATE INDEX report_card_remarks_section_idx
  ON sis.report_card_remarks (tenant_id, section_id, period);
CREATE TRIGGER report_card_remarks_set_updated_at BEFORE UPDATE ON sis.report_card_remarks
  FOR EACH ROW EXECUTE FUNCTION core.tg_set_updated_at();

CREATE TABLE sis.report_card_batches (
  id               uuid PRIMARY KEY,
  tenant_id        uuid NOT NULL,
  academic_year_id uuid NOT NULL,
  section_id       uuid NOT NULL,
  period           text NOT NULL,
  scheme_key       text NOT NULL,
  scheme_version   int NOT NULL,
  status           text NOT NULL DEFAULT 'pending_approval',
  generation       int NOT NULL DEFAULT 1 CHECK (generation >= 1),
  print_rank       boolean NOT NULL DEFAULT false,
  generated_by     uuid NOT NULL,
  generated_at     timestamptz NOT NULL DEFAULT now(),
  approved_by      uuid,
  approved_at      timestamptz,
  created_at       timestamptz NOT NULL DEFAULT now(),
  updated_at       timestamptz NOT NULL DEFAULT now(),
  version          int NOT NULL DEFAULT 1 CHECK (version >= 1),
  CONSTRAINT report_card_batches_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT report_card_batches_one UNIQUE (tenant_id, academic_year_id, section_id, period),
  CONSTRAINT report_card_batches_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT report_card_batches_year_fk FOREIGN KEY (tenant_id, academic_year_id)
    REFERENCES core.academic_years (tenant_id, id),
  CONSTRAINT report_card_batches_section_fk FOREIGN KEY (tenant_id, section_id)
    REFERENCES core.sections (tenant_id, id),
  CONSTRAINT report_card_batches_generated_by_fk FOREIGN KEY (generated_by) REFERENCES core.users (id),
  CONSTRAINT report_card_batches_approved_by_fk FOREIGN KEY (approved_by) REFERENCES core.users (id),
  CONSTRAINT report_card_batches_period_check CHECK (period ~ '^(T[1-4]|annual)$'),
  CONSTRAINT report_card_batches_status_check CHECK (status IN ('pending_approval','approved')),
  CONSTRAINT report_card_batches_approval_pair
    CHECK ((status = 'approved') = (approved_by IS NOT NULL AND approved_at IS NOT NULL))
);
CREATE TRIGGER report_card_batches_set_updated_at BEFORE UPDATE ON sis.report_card_batches
  FOR EACH ROW EXECUTE FUNCTION core.tg_set_updated_at();

CREATE TABLE sis.report_cards (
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
  CONSTRAINT report_cards_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT report_cards_one UNIQUE (tenant_id, batch_id, student_id),
  CONSTRAINT report_cards_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT report_cards_batch_fk FOREIGN KEY (tenant_id, batch_id)
    REFERENCES sis.report_card_batches (tenant_id, id),
  CONSTRAINT report_cards_student_fk FOREIGN KEY (tenant_id, student_id)
    REFERENCES sis.students (tenant_id, id),
  CONSTRAINT report_cards_document_fk FOREIGN KEY (tenant_id, document_id)
    REFERENCES kb.documents (tenant_id, id),
  CONSTRAINT report_cards_content_object CHECK (jsonb_typeof(content) = 'object'),
  CONSTRAINT report_cards_pdf_status_check CHECK (pdf_status IN ('none','queued','ready','failed')),
  CONSTRAINT report_cards_pdf_ready CHECK (pdf_status <> 'ready' OR document_id IS NOT NULL),
  CONSTRAINT report_cards_pdf_error_len CHECK (pdf_error IS NULL OR char_length(pdf_error) <= 64)
);
CREATE INDEX report_cards_student_idx ON sis.report_cards (tenant_id, student_id);
CREATE INDEX report_cards_document_idx ON sis.report_cards (tenant_id, document_id)
  WHERE document_id IS NOT NULL;
CREATE TRIGGER report_cards_set_updated_at BEFORE UPDATE ON sis.report_cards
  FOR EACH ROW EXECUTE FUNCTION core.tg_set_updated_at();
"""

GRANTS_SQL = r"""
REVOKE UPDATE, DELETE, TRUNCATE ON sis.class_schemes FROM sos_app;
GRANT SELECT, INSERT ON sis.class_schemes TO sos_app;
GRANT UPDATE (scheme_key, scheme_version, weights, updated_by, updated_at, version)
  ON sis.class_schemes TO sos_app;
GRANT UPDATE (scheme_key, exam_type, updated_at, version) ON sis.exams TO sos_app;
REVOKE UPDATE, TRUNCATE ON sis.subject_results FROM sos_app;
GRANT SELECT, INSERT, DELETE ON sis.subject_results TO sos_app;
GRANT UPDATE (class_id, scheme_key, scheme_version, percent, grade, points, components, exam_ids,
              computed_at)
  ON sis.subject_results TO sos_app;
REVOKE UPDATE, DELETE, TRUNCATE ON sis.report_card_settings FROM sos_app;
GRANT SELECT, INSERT ON sis.report_card_settings TO sos_app;
GRANT UPDATE (print_rank, logo_document_id, updated_by, updated_at, version)
  ON sis.report_card_settings TO sos_app;
REVOKE UPDATE, TRUNCATE ON sis.report_card_remarks FROM sos_app;
GRANT SELECT, INSERT, DELETE ON sis.report_card_remarks TO sos_app;
GRANT UPDATE (section_id, remark, written_by, updated_at, version)
  ON sis.report_card_remarks TO sos_app;
REVOKE UPDATE, DELETE, TRUNCATE ON sis.report_card_batches FROM sos_app;
GRANT SELECT, INSERT ON sis.report_card_batches TO sos_app;
GRANT UPDATE (scheme_key, scheme_version, status, generation, print_rank, generated_by,
              generated_at, approved_by, approved_at, updated_at, version)
  ON sis.report_card_batches TO sos_app;
REVOKE UPDATE, DELETE, TRUNCATE ON sis.report_cards FROM sos_app;
GRANT SELECT, INSERT ON sis.report_cards TO sos_app;
GRANT UPDATE (generation, content, content_sha256, document_id, pdf_generation, pdf_status,
              pdf_error, updated_at, version)
  ON sis.report_cards TO sos_app;
"""

NEW_PERMISSIONS: tuple[dict[str, object], ...] = (
    {
        "key": "report_card.read",
        "description": "See report-card batches, print previews and download report-card PDFs "
        "(class teachers: their sections)",
        "sensitivity": "sensitive",
        "step_up": False,
        "is_platform": False,
    },
    {
        "key": "report_card.remark",
        "description": "Write the class teacher's remark on report cards (class teachers: their "
        "sections)",
        "sensitivity": "sensitive",
        "step_up": False,
        "is_platform": False,
    },
    {
        "key": "report_card.generate",
        "description": "Generate and regenerate a section's report cards from locked exams",
        "sensitivity": "sensitive",
        "step_up": False,
        "is_platform": False,
    },
    {
        "key": "report_card.approve",
        "description": "Approve and release a section's report cards for printing",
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
    # FR-RC-018: report-card PDFs are generated documents.
    op.execute("ALTER TABLE kb.documents DROP CONSTRAINT documents_purpose_check")
    op.execute(
        "ALTER TABLE kb.documents ADD CONSTRAINT documents_purpose_check CHECK (purpose IN "
        f"{PURPOSES_AFTER})"
    )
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
    op.execute("ALTER TABLE kb.documents DROP CONSTRAINT documents_purpose_check")
    op.execute(
        "ALTER TABLE kb.documents ADD CONSTRAINT documents_purpose_check CHECK (purpose IN "
        f"{PURPOSES_BEFORE}) NOT VALID"
    )
    for table in reversed(TABLES):
        op.execute(f"DROP TABLE IF EXISTS {table}")
    op.execute("REVOKE UPDATE (scheme_key, exam_type) ON sis.exams FROM sos_app")
    op.execute("DROP INDEX IF EXISTS sis.exams_scheme_type_key")
    op.execute(
        "ALTER TABLE sis.exams DROP CONSTRAINT IF EXISTS exams_scheme_pair, "
        "DROP CONSTRAINT IF EXISTS exams_scheme_key_format, "
        "DROP CONSTRAINT IF EXISTS exams_exam_type_format"
    )
    op.execute(
        "ALTER TABLE sis.exams DROP COLUMN IF EXISTS exam_type, DROP COLUMN IF EXISTS scheme_key"
    )
