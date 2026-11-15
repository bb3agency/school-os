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

Expand only (invariant 12). Downgrade drops what this revision added; the pricing type is a
display aid only (the estimate falls back to the purpose rule) and a recorded hold override is
lost (the deletion job then waits for the holds to be lifted again, fail closed).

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

MESSAGES_DOWN = r"""
REVOKE UPDATE (pricing_type) ON msg.messages FROM sos_app;
ALTER TABLE msg.messages DROP COLUMN IF EXISTS pricing_type;
"""


def upgrade() -> None:
    op.execute(MESSAGES_UP)
    op.execute(RUNS_UP)


def downgrade() -> None:
    op.execute(RUNS_DOWN)
    op.execute(MESSAGES_DOWN)
