"""Generated-file bytes in the daily usage row (FR-PLT-074..079; ADR-0076 amendment of
2026-11-16, wave F12; lead decision D95, PO to confirm).

Schema ``platform`` only (control plane, no RLS, no student data):

- ``platform.usage_daily.generated_file_bytes`` (new, nullable ``bigint``): the part of
  ``storage_bytes`` that is files SchoolOS generated for the school (certificate, fee receipt
  and report card PDFs kept as documents; export, pre-check and print-job files; the full data
  export archive) as opposed to documents the school uploaded. A count of bytes only, counted
  in the school's own ``tenant_session`` by ``app/platform/usage.py`` or sent by a dedicated
  host in its heartbeat. ``NULL`` for days collected before this revision and for heartbeats
  of older hosts (the breakdown is then unknown; ``storage_bytes`` itself is unchanged).

Every generated file the meter counts already records its size at write time
(``kb.document_versions.size_bytes``, ``ops.export_files.size_bytes``,
``ops.tenant_exports.size_bytes``), so no tenant table changes. The parent notice and
disclosure renders (``ops.parent_notices``, ``ops.disclosure_snapshots``) are 7-day cached
copies remade on demand and are not counted (D95).

Expand-only (invariant 12). Downgrade drops the column (lossy: the breakdown of past days is
lost; ``storage_bytes`` is untouched).

Revision ID: 0139_file_sizes
Revises: 0138_invoice_reminders
Create Date: 2026-11-16
"""

from __future__ import annotations

from alembic import op

revision = "0139_file_sizes"
down_revision = "0138_invoice_reminders"
branch_labels = None
depends_on = None

UPGRADE_SQL = r"""
ALTER TABLE platform.usage_daily
  ADD COLUMN generated_file_bytes bigint,
  ADD CONSTRAINT usage_daily_generated_file_bytes CHECK (
    generated_file_bytes IS NULL
    OR (generated_file_bytes >= 0 AND generated_file_bytes <= storage_bytes));
COMMENT ON COLUMN platform.usage_daily.generated_file_bytes IS
  'Bytes of files SchoolOS generated for the school (certificates, receipts, report cards, '
  'exports, print jobs, full data exports), part of storage_bytes; NULL = not known. '
  'A count only (ADR-0076).';
"""

DOWNGRADE_SQL = r"""
ALTER TABLE platform.usage_daily DROP CONSTRAINT usage_daily_generated_file_bytes;
ALTER TABLE platform.usage_daily DROP COLUMN generated_file_bytes;
"""


def upgrade() -> None:
    op.execute(UPGRADE_SQL)


def downgrade() -> None:
    op.execute(DOWNGRADE_SQL)
