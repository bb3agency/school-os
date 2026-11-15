"""Wave F5 leftovers (lead decisions D88).

- ``msg.messages.pricing_type`` (FP-11 follow-up; FR-MSG-086): Meta's per-message
  ``pricing.type`` from status webhooks (``regular``, ``free_customer_service``,
  ``free_entry_point``, ...), so the spend view can count messages sent inside and outside the
  parent's 24-hour customer service window. One nullable column (no default, no rewrite) with
  its column ``UPDATE`` grant to ``sos_app`` (as ``claimed_until`` in 0081). RLS unchanged.

Expand only (invariant 12). Downgrade drops what this revision added; the pricing type is a
display aid only (the estimate falls back to the purpose rule).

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

MESSAGES_DOWN = r"""
REVOKE UPDATE (pricing_type) ON msg.messages FROM sos_app;
ALTER TABLE msg.messages DROP COLUMN IF EXISTS pricing_type;
"""


def upgrade() -> None:
    op.execute(MESSAGES_UP)


def downgrade() -> None:
    op.execute(MESSAGES_DOWN)
