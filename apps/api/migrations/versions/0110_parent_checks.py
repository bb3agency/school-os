"""DPDP Rule 10: how the school checked the parent who gave consent (FR-DPDP-067..FR-DPDP-080;
docs/privacy/dpdp-rule10-gap-check.md; lead decision D89, PO to confirm).

- ``sis.consents`` (optional purposes, ADR-0049) and ``sis.apaar_consents`` (APAAR, ADR-0039)
  gain ``parent_check text NULL``: how the school checked that the person who signed is the
  child's parent or guardian and an adult (DPDP Rules 2025, Rule 10(1)):
  ``guardian_on_record`` (the signer is a guardian on the student's admission record, the
  school's own reliable details, Rule 10(1)(a); needs ``guardian_id``, CHECK) or
  ``identity_document_seen`` (staff saw an identity document of the signer showing an adult,
  Rule 10(1)(b)(i); no document number is ever recorded). NULL: recorded before this revision,
  or a decision that is not a consent. The service requires it for every new ``given``.
- Both registers stay append-only (their triggers are unchanged); ``sos_app`` keeps table-level
  SELECT and INSERT, so the new column is insertable and never updatable. No new table, no new
  data class (the value is a code), nothing for ``sos_platform``.

Expand-only (invariant 12). Downgrade (lossy) drops the two columns with their CHECKs.

Revision ID: 0110_parent_checks
Revises: 0109_absence_replies
Create Date: 2026-11-15
"""

from __future__ import annotations

from alembic import op

revision = "0110_parent_checks"
down_revision = "0109_absence_replies"
branch_labels = None
depends_on = None

TABLES = ("sis.consents", "sis.apaar_consents")
CHECKS = "'guardian_on_record','identity_document_seen'"


def upgrade() -> None:
    for table in TABLES:
        name = table.split(".")[1]
        op.execute(
            f"""
ALTER TABLE {table} ADD COLUMN parent_check text;
ALTER TABLE {table} ADD CONSTRAINT {name}_parent_check_known
  CHECK (parent_check IS NULL OR parent_check IN ({CHECKS}));
ALTER TABLE {table} ADD CONSTRAINT {name}_parent_check_guardian
  CHECK (parent_check IS DISTINCT FROM 'guardian_on_record' OR guardian_id IS NOT NULL);
COMMENT ON COLUMN {table}.parent_check IS
  'DPDP Rule 10: how the signer was checked as the parent or guardian and an adult (code only)';
"""
        )


def downgrade() -> None:
    for table in TABLES:
        name = table.split(".")[1]
        op.execute(
            f"""
ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {name}_parent_check_guardian;
ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {name}_parent_check_known;
ALTER TABLE {table} DROP COLUMN IF EXISTS parent_check;
"""
        )
