"""The other columns of the admission register, and who a guardian is (wave N1-1; FR-FIT-001,
FR-FIT-002, FR-FIT-004, FR-FIT-006).

``sis.attribute_definitions`` (existing table; RLS, grants and policies unchanged): ten global
rows from ``app/students/attributes.yaml`` (deterministic ids, same namespace as 0008):

- C2: ``admission_class``, ``identification_mark_1``, ``identification_mark_2``,
  ``previous_school``, ``previous_class``, ``previous_tc_no``, ``previous_tc_date``, ``village``;
- C3 (encrypted like every C3 value): ``community``, ``blood_group``;
- ``exam_medium`` (0104) is seeded again: its label loses "(board)" and the admission register may
  record it. No value changes.

``sis.student_profiles.village_norm``: the search key of ``village`` (C2 projection, maintained with
every value write like ``father_name_norm``), with a trigram index like the name columns.

``sis.student_guardians.relation_detail``: who a ``guardian`` is to the child ("Grandmother",
"Uncle"), only beside the relationship ``guardian``. C2, covered by the table's policies and grants
(table level), the full export and the offboarding purge.

Expand only. Downgrade deletes the new definitions (recorded values are kept and hidden, as in 0104),
restores 0104's ``exam_medium`` and drops the two columns (lossy: relation details).

Revision ID: 0151_n1_records
Revises: 0150_i1_send_queue
"""

from __future__ import annotations

import json
import uuid
from importlib import resources
from typing import Any

import sqlalchemy as sa
import yaml
from alembic import op

revision = "0151_n1_records"
down_revision = "0150_i1_send_queue"
branch_labels = None
depends_on = None

ATTRDEF_NAMESPACE = uuid.UUID("5f0c8a52-6f0e-4d8e-9d55-2b8f6b1d0a01")  # as in 0008
NEW_KEYS = (
    "admission_class",
    "identification_mark_1",
    "identification_mark_2",
    "previous_school",
    "previous_class",
    "previous_tc_no",
    "previous_tc_date",
    "village",
    "community",
    "blood_group",
)
MEDIUM = "exam_medium"
MEDIUM_0104: dict[str, Any] = {
    "validation": {
        "sources": ["parent_form", "board_registration", "manual_entry"],
        "values": ["english", "telugu", "urdu", "hindi", "tamil", "kannada", "odia"],
    },
    "canonical_policy": {
        "precedence": ["board_registration", "manual_entry", "parent_form"],
        "require_verified": False,
        "show_conflicts_from": [],
    },
    "label_en": "Medium of instruction (board)",
    "label_te": "బోధనా మాధ్యమం (బోర్డు)",
}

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

COLUMNS_UP = """
ALTER TABLE sis.student_profiles ADD COLUMN village_norm text;
CREATE INDEX sp_village_trgm ON sis.student_profiles USING gin (village_norm gin_trgm_ops);
ALTER TABLE sis.student_guardians ADD COLUMN relation_detail text;
ALTER TABLE sis.student_guardians ADD CONSTRAINT student_guardians_relation_detail
  CHECK (relation_detail IS NULL
         OR (relationship = 'guardian' AND char_length(relation_detail) BETWEEN 1 AND 40));
"""
COLUMNS_DOWN = """
ALTER TABLE sis.student_guardians DROP CONSTRAINT IF EXISTS student_guardians_relation_detail;
ALTER TABLE sis.student_guardians DROP COLUMN IF EXISTS relation_detail;
DROP INDEX IF EXISTS sis.sp_village_trgm;
ALTER TABLE sis.student_profiles DROP COLUMN IF EXISTS village_norm;
"""


def attribute_id(key: str) -> uuid.UUID:
    return uuid.uuid5(ATTRDEF_NAMESPACE, f"sis.attribute_definitions:{key}")


def _row(key: str, spec: dict[str, Any]) -> dict[str, Any]:
    return {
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


def _catalogue() -> dict[str, dict[str, Any]]:
    raw: dict[str, Any] = yaml.safe_load(
        resources.files("app.students").joinpath("attributes.yaml").read_text("utf-8")
    )
    attributes: dict[str, dict[str, Any]] = raw["attributes"]
    return attributes


def upgrade() -> None:
    bind = op.get_bind()
    attributes = _catalogue()
    op.execute(UNFORCE)
    for key in (*NEW_KEYS, MEDIUM):
        bind.execute(SEED, _row(key, attributes[key]))
    op.execute(REFORCE)
    op.execute(COLUMNS_UP)


def downgrade() -> None:
    op.execute(COLUMNS_DOWN)
    bind = op.get_bind()
    op.execute(UNFORCE)
    bind.execute(
        sa.text("DELETE FROM sis.attribute_definitions WHERE tenant_id IS NULL AND id = ANY(:ids)"),
        {"ids": [attribute_id(k) for k in NEW_KEYS]},
    )
    bind.execute(SEED, _row(MEDIUM, {**_catalogue()[MEDIUM], **MEDIUM_0104}))
    op.execute(REFORCE)
