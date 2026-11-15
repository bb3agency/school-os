"""Board internal-assessment pre-check and the CBSE Class X second exam list (FT-10; lead
decision D89; FR-EXP-031..FR-EXP-050; docs/05 §6.4).

- ``sis.subjects.board_codes`` (new, ``text[]``, default empty): the board subject codes a
  catalogue subject stands for (e.g. Mathematics -> ``041``, ``241`` for CBSE standard and
  basic). The marks pre-check maps a candidate's board codes to the class's catalogue subject
  through it, never by guessing from names. Upper case, 2-16 letters, digits or ``_``, at most
  four per subject. ``sos_app`` may update the column (the catalogue edit route).
- ``sis.dq_board_mark_sources``: which exam of an academic year feeds each component of a
  board marks pre-check profile (``app/dq/config/profiles``, e.g. the CBSE Class X internal
  assessment), or each attempt of the CBSE second exam (best-of-two information). One row per
  (year, profile, component). No student data: ids, profile and component keys (C1). Tenant table
  like 0106 (``tenant_id`` first, ``UNIQUE (tenant_id, id)``, RLS ENABLE + FORCE with
  ``tenant_isolation``, composite FKs, ``offboarding_purge`` and ``sos_purger`` grants;
  ADR-0029). ``sos_app``: SELECT, INSERT, UPDATE of the exam and bookkeeping columns, DELETE
  (a component left unset), never TRUNCATE.
- ``sis.attribute_definitions``: two global rows from ``app/students/attributes.yaml``
  (deterministic ids, same namespace as 0008, 0042 and 0104): ``second_exam_opt_in`` (enum
  yes/no) and ``second_exam_subjects`` (board codes). Personal (C2), not identity fields: values
  live in ``value_text`` like any C2 value (no ciphertext, no change request).

Expand-only (invariant 12). Downgrade drops the table (lossy: the schools' component choices),
the column (lossy: the catalogue's board codes) and the two attribute definitions (recorded
values are kept and hidden, as 0104).

Revision ID: 0118_board_marks
Revises: 0117_admissions_enquiries
Create Date: 2026-11-15
"""

from __future__ import annotations

import json
import uuid
from importlib import resources
from typing import Any

import sqlalchemy as sa
import yaml
from alembic import op

revision = "0118_board_marks"
down_revision = "0117_admissions_enquiries"
branch_labels = None
depends_on = None

SOURCES = "sis.dq_board_mark_sources"
ATTRDEF_NAMESPACE = uuid.UUID("5f0c8a52-6f0e-4d8e-9d55-2b8f6b1d0a01")  # as in 0008
KEYS = ("second_exam_opt_in", "second_exam_subjects")

TABLES_SQL = r"""
ALTER TABLE sis.subjects ADD COLUMN board_codes text[] NOT NULL DEFAULT '{}';
ALTER TABLE sis.subjects ADD CONSTRAINT subjects_board_codes_format CHECK (
  cardinality(board_codes) <= 4
  AND array_to_string(board_codes, ',') ~ '^([A-Z0-9][A-Z0-9_]{1,15}(,[A-Z0-9][A-Z0-9_]{1,15}){0,3})?$'
);

CREATE TABLE sis.dq_board_mark_sources (
  id               uuid PRIMARY KEY,
  tenant_id        uuid NOT NULL,
  academic_year_id uuid NOT NULL,
  profile_key      text NOT NULL,
  component_key    text NOT NULL,
  exam_id          uuid NOT NULL,
  created_by       uuid NOT NULL,
  updated_by       uuid NOT NULL,
  created_at       timestamptz NOT NULL DEFAULT now(),
  updated_at       timestamptz NOT NULL DEFAULT now(),
  version          int NOT NULL DEFAULT 1 CHECK (version >= 1),
  CONSTRAINT dq_board_mark_sources_tenant_id_id_key UNIQUE (tenant_id, id),
  CONSTRAINT dq_board_mark_sources_one
    UNIQUE (tenant_id, academic_year_id, profile_key, component_key),
  CONSTRAINT dq_board_mark_sources_tenant_fk FOREIGN KEY (tenant_id) REFERENCES core.tenants (id),
  CONSTRAINT dq_board_mark_sources_year_fk FOREIGN KEY (tenant_id, academic_year_id)
    REFERENCES core.academic_years (tenant_id, id),
  CONSTRAINT dq_board_mark_sources_exam_fk FOREIGN KEY (tenant_id, exam_id)
    REFERENCES sis.exams (tenant_id, id),
  CONSTRAINT dq_board_mark_sources_created_by_fk FOREIGN KEY (created_by)
    REFERENCES core.users (id),
  CONSTRAINT dq_board_mark_sources_updated_by_fk FOREIGN KEY (updated_by)
    REFERENCES core.users (id),
  CONSTRAINT dq_board_mark_sources_profile_format
    CHECK (profile_key ~ '^[a-z0-9][a-z0-9-]{0,63}$'),
  CONSTRAINT dq_board_mark_sources_component_format
    CHECK (component_key ~ '^[a-z][a-z0-9_]{1,31}$')
);
CREATE INDEX dq_board_mark_sources_exam_idx ON sis.dq_board_mark_sources (tenant_id, exam_id);
CREATE TRIGGER dq_board_mark_sources_set_updated_at BEFORE UPDATE ON sis.dq_board_mark_sources
  FOR EACH ROW EXECUTE FUNCTION core.tg_set_updated_at();
"""

GRANTS_SQL = r"""
GRANT UPDATE (board_codes) ON sis.subjects TO sos_app;
REVOKE UPDATE, TRUNCATE ON sis.dq_board_mark_sources FROM sos_app;
GRANT SELECT, INSERT, DELETE ON sis.dq_board_mark_sources TO sos_app;
GRANT UPDATE (exam_id, updated_by, updated_at, version) ON sis.dq_board_mark_sources TO sos_app;
"""

# The owner lifts FORCE for these statements only; the block's own rollback restores it.
UNFORCE = "ALTER TABLE sis.attribute_definitions NO FORCE ROW LEVEL SECURITY"  # nosemgrep: sos-migration-rls-bypass -- owner writes global catalogue rows; FORCE is restored in the same transaction
REFORCE = "ALTER TABLE sis.attribute_definitions FORCE ROW LEVEL SECURITY"

SEED = sa.text(
    """
    INSERT INTO sis.attribute_definitions
      (id, tenant_id, key, data_type, classification, is_identity, validation, canonical_policy,
       label_en, label_te, sort_order)
    VALUES (:id, NULL, :key, :data_type, :classification, :is_identity,
            CAST(:validation AS jsonb), CAST(:canonical_policy AS jsonb), :label_en, :label_te,
            :sort_order)
    ON CONFLICT (id) DO UPDATE SET
      data_type = EXCLUDED.data_type, classification = EXCLUDED.classification,
      is_identity = EXCLUDED.is_identity, validation = EXCLUDED.validation,
      canonical_policy = EXCLUDED.canonical_policy, label_en = EXCLUDED.label_en,
      label_te = EXCLUDED.label_te, sort_order = EXCLUDED.sort_order
    """
)


def attribute_id(key: str) -> uuid.UUID:
    return uuid.uuid5(ATTRDEF_NAMESPACE, f"sis.attribute_definitions:{key}")


def _rows() -> list[dict[str, Any]]:
    raw: dict[str, Any] = yaml.safe_load(
        resources.files("app.students").joinpath("attributes.yaml").read_text("utf-8")
    )
    rows: list[dict[str, Any]] = []
    for key in KEYS:
        spec = raw["attributes"][key]
        rows.append(
            {
                "id": attribute_id(key),
                "key": key,
                "data_type": spec["data_type"],
                "classification": spec["classification"],
                "is_identity": bool(spec.get("is_identity", False)),
                "validation": json.dumps(spec.get("validation", {}), sort_keys=True),
                "canonical_policy": json.dumps(spec["canonical_policy"], sort_keys=True),
                "label_en": spec["label_en"],
                "label_te": spec["label_te"],
                "sort_order": int(spec.get("sort_order", 1000)),
            }
        )
    return rows


def upgrade() -> None:
    op.execute(TABLES_SQL)
    op.execute(f"ALTER TABLE {SOURCES} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {SOURCES} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON {SOURCES} "
        "USING (tenant_id = core.current_tenant()) "
        "WITH CHECK (tenant_id = core.current_tenant())"
    )
    # ADR-0029: the offboarding purge deletes these rows as sos_purger, only while the school is
    # offboarding and the transaction-local purge flag names it.
    op.execute(f"GRANT SELECT, DELETE ON {SOURCES} TO sos_purger")
    op.execute(
        f"CREATE POLICY offboarding_purge ON {SOURCES} AS RESTRICTIVE FOR ALL TO sos_purger "
        "USING (core.tenant_purge_allowed())"
    )
    op.execute(GRANTS_SQL)
    bind = op.get_bind()
    op.execute(UNFORCE)
    for row in _rows():
        bind.execute(SEED, row)
    op.execute(REFORCE)


def downgrade() -> None:
    bind = op.get_bind()
    op.execute(UNFORCE)
    bind.execute(
        sa.text("DELETE FROM sis.attribute_definitions WHERE tenant_id IS NULL AND id = ANY(:ids)"),
        {"ids": [attribute_id(k) for k in KEYS]},
    )
    op.execute(REFORCE)
    op.execute(f"DROP TABLE IF EXISTS {SOURCES}")
    op.execute("REVOKE UPDATE (board_codes) ON sis.subjects FROM sos_app")
    op.execute("ALTER TABLE sis.subjects DROP CONSTRAINT IF EXISTS subjects_board_codes_format")
    op.execute("ALTER TABLE sis.subjects DROP COLUMN IF EXISTS board_codes")
