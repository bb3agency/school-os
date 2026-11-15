"""Wave F5 leftovers (lead decisions D88).

- ``msg.messages.pricing_type`` (FP-11 follow-up; FR-MSG-086): Meta's per-message
  ``pricing.type`` from status webhooks (``regular``, ``free_customer_service``,
  ``free_entry_point``, ...), so the spend view can count messages sent inside and outside the
  parent's 24-hour customer service window. One nullable column (no default, no rewrite) with
  its column ``UPDATE`` grant to ``sos_app`` (as ``claimed_until`` in 0081). RLS unchanged.
- ``platform.offboarding_runs`` hold override (FC-12 follow-up; FR-PLT-031..034; ADR-0059):
  the deletion job does not start while the school has legal holds in force, unless two
  operators recorded an override with a reason. Columns for the request (operator, time,
  reason, the number of holds seen) and the approval (a different operator, CHECKs as the
  offboarding request in 0005). Schema ``platform`` (no RLS, no student data; ``sos_platform``
  already has SELECT, INSERT, UPDATE on the table).
- ``ops.exports`` kinds (FC-07/FO-11/FO-12 follow-up; FR-COMP-071..074): ``inspection_pack``
  (a compliance module document: an inspection pack's parts printed as one PDF) and
  ``scheme_attendance`` (a print job: a scheme's attendance lists of several sections as one
  PDF). Both are PDF only and carry no profile or columns. The three CHECKs are redefined with
  the new kinds; RLS and grants unchanged.

Expand only (invariant 12). Downgrade drops what this revision added; the pricing type is a
display aid only (the estimate falls back to the purpose rule) and a recorded hold override is
lost (the deletion job then waits for the holds to be lifted again, fail closed). The export
rows of the two new kinds (print jobs, kept at most the export retention) are deleted with their
files' rows before the 0067 CHECKs are restored.

Revision ID: 0106_f5_leftovers
Revises: 0105_invoice_payment_links
Create Date: 2026-11-15
"""

from __future__ import annotations

from alembic import op

revision = "0106_f5_leftovers"
down_revision = "0105_invoice_payment_links"
branch_labels = None
depends_on = None

MESSAGES_UP = r"""
ALTER TABLE msg.messages ADD COLUMN pricing_type text
  CONSTRAINT messages_pricing_type_shape CHECK (pricing_type ~ '^[a-z0-9_]{1,40}$');
GRANT UPDATE (pricing_type) ON msg.messages TO sos_app;
"""

RUNS_UP = r"""
ALTER TABLE platform.offboarding_runs
  ADD COLUMN hold_override_requested_by uuid REFERENCES platform.operators (id),
  ADD COLUMN hold_override_requested_at timestamptz,
  ADD COLUMN hold_override_reason text,
  ADD COLUMN hold_override_holds int,
  ADD COLUMN hold_override_approved_by uuid REFERENCES platform.operators (id),
  ADD COLUMN hold_override_approved_at timestamptz,
  ADD CONSTRAINT offboarding_runs_hold_override_request CHECK (
    (hold_override_requested_by IS NULL) = (hold_override_requested_at IS NULL)
    AND (hold_override_requested_by IS NULL) = (hold_override_reason IS NULL)
    AND (hold_override_requested_by IS NULL) = (hold_override_holds IS NULL)),
  ADD CONSTRAINT offboarding_runs_hold_override_reason CHECK (
    char_length(hold_override_reason) BETWEEN 10 AND 500),
  ADD CONSTRAINT offboarding_runs_hold_override_holds CHECK (hold_override_holds >= 1),
  ADD CONSTRAINT offboarding_runs_hold_override_approval CHECK (
    (hold_override_approved_by IS NULL) = (hold_override_approved_at IS NULL)
    AND (hold_override_approved_by IS NULL
         OR (hold_override_requested_by IS NOT NULL
             AND hold_override_approved_by <> hold_override_requested_by)));
COMMENT ON COLUMN platform.offboarding_runs.hold_override_reason IS
  'Why the school''s data may be deleted although legal holds are in force (operator text; '
  'no student data; FR-PLT-033, 0106).';
"""

RUNS_DOWN = r"""
ALTER TABLE platform.offboarding_runs
  DROP CONSTRAINT IF EXISTS offboarding_runs_hold_override_approval,
  DROP CONSTRAINT IF EXISTS offboarding_runs_hold_override_holds,
  DROP CONSTRAINT IF EXISTS offboarding_runs_hold_override_reason,
  DROP CONSTRAINT IF EXISTS offboarding_runs_hold_override_request,
  DROP COLUMN IF EXISTS hold_override_approved_at,
  DROP COLUMN IF EXISTS hold_override_approved_by,
  DROP COLUMN IF EXISTS hold_override_holds,
  DROP COLUMN IF EXISTS hold_override_reason,
  DROP COLUMN IF EXISTS hold_override_requested_at,
  DROP COLUMN IF EXISTS hold_override_requested_by;
"""

EXPORTS_UP = r"""
ALTER TABLE ops.exports DROP CONSTRAINT exports_kind_check;
ALTER TABLE ops.exports ADD CONSTRAINT exports_kind_check CHECK (kind IN (
  'board_precheck','portal_precheck','student_list','readiness_slips','apaar_consent_forms',
  'subject_report','privacy_notice','consent_forms','scheme_attendance','inspection_pack'));
ALTER TABLE ops.exports DROP CONSTRAINT exports_kind_shape;
ALTER TABLE ops.exports ADD CONSTRAINT exports_kind_shape CHECK (
  (kind = 'student_list' AND profile_key IS NULL AND profile_version IS NULL
     AND columns IS NOT NULL AND cardinality(columns) BETWEEN 1 AND 60)
  OR (kind IN ('board_precheck','portal_precheck','readiness_slips')
     AND profile_key IS NOT NULL AND profile_version IS NOT NULL AND columns IS NULL)
  OR (kind IN ('apaar_consent_forms','subject_report','privacy_notice','consent_forms',
               'scheme_attendance','inspection_pack')
     AND profile_key IS NULL AND profile_version IS NULL AND columns IS NULL));
ALTER TABLE ops.exports DROP CONSTRAINT exports_print_formats;
ALTER TABLE ops.exports ADD CONSTRAINT exports_print_formats CHECK (
  kind NOT IN ('readiness_slips','apaar_consent_forms','subject_report','privacy_notice',
               'consent_forms','scheme_attendance','inspection_pack')
  OR formats = ARRAY['pdf']::text[]);
-- An inspection pack's PDF is about no one student (its registers are read when it prints).
ALTER TABLE ops.exports DROP CONSTRAINT exports_students_count;
ALTER TABLE ops.exports ADD CONSTRAINT exports_students_count CHECK (
  student_count = cardinality(student_ids) AND (
    (kind IN ('subject_report','privacy_notice') AND student_count BETWEEN 0 AND 1)
    OR (kind = 'inspection_pack' AND student_count = 0)
    OR (kind NOT IN ('subject_report','privacy_notice','inspection_pack')
        AND student_count BETWEEN 1 AND 5000)));
"""

# Exactly 0067_consents_breach's definitions (students count: 0066_privacy_requests').
EXPORTS_DOWN = r"""
ALTER TABLE ops.exports DROP CONSTRAINT exports_students_count;
ALTER TABLE ops.exports ADD CONSTRAINT exports_students_count CHECK (
  student_count = cardinality(student_ids) AND (
    (kind IN ('subject_report','privacy_notice') AND student_count BETWEEN 0 AND 1)
    OR (kind NOT IN ('subject_report','privacy_notice') AND student_count BETWEEN 1 AND 5000)));
ALTER TABLE ops.exports DROP CONSTRAINT exports_print_formats;
ALTER TABLE ops.exports ADD CONSTRAINT exports_print_formats CHECK (
  kind NOT IN ('readiness_slips','apaar_consent_forms','subject_report','privacy_notice',
               'consent_forms')
  OR formats = ARRAY['pdf']::text[]);
ALTER TABLE ops.exports DROP CONSTRAINT exports_kind_shape;
ALTER TABLE ops.exports ADD CONSTRAINT exports_kind_shape CHECK (
  (kind = 'student_list' AND profile_key IS NULL AND profile_version IS NULL
     AND columns IS NOT NULL AND cardinality(columns) BETWEEN 1 AND 60)
  OR (kind IN ('board_precheck','portal_precheck','readiness_slips')
     AND profile_key IS NOT NULL AND profile_version IS NOT NULL AND columns IS NULL)
  OR (kind IN ('apaar_consent_forms','subject_report','privacy_notice','consent_forms')
     AND profile_key IS NULL AND profile_version IS NULL AND columns IS NULL));
ALTER TABLE ops.exports DROP CONSTRAINT exports_kind_check;
ALTER TABLE ops.exports ADD CONSTRAINT exports_kind_check CHECK (kind IN (
  'board_precheck','portal_precheck','student_list','readiness_slips','apaar_consent_forms',
  'subject_report','privacy_notice','consent_forms'));
"""

# The owner lifts FORCE for the one DELETE (print-job rows of every school; their file rows go
# by ON DELETE CASCADE); FORCE is restored before the constraints change, in the same
# transaction (as 0067).
UNFORCE = "ALTER TABLE ops.exports NO FORCE ROW LEVEL SECURITY"  # nosemgrep: sos-migration-rls-bypass -- owner deletes the new print-job kinds of every school on downgrade; FORCE is restored in the same transaction
REFORCE = "ALTER TABLE ops.exports FORCE ROW LEVEL SECURITY"
DELETE_PRINT_JOBS = "DELETE FROM ops.exports WHERE kind IN ('scheme_attendance', 'inspection_pack')"

MESSAGES_DOWN = r"""
REVOKE UPDATE (pricing_type) ON msg.messages FROM sos_app;
ALTER TABLE msg.messages DROP COLUMN IF EXISTS pricing_type;
"""


def upgrade() -> None:
    op.execute(MESSAGES_UP)
    op.execute(RUNS_UP)
    op.execute(EXPORTS_UP)


def downgrade() -> None:
    op.execute(UNFORCE)
    op.execute(DELETE_PRINT_JOBS)
    op.execute(REFORCE)
    op.execute(EXPORTS_DOWN)
    op.execute(RUNS_DOWN)
    op.execute(MESSAGES_DOWN)
