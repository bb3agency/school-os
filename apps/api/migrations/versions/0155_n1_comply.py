"""Several current certificates of one kind, and what each covers (N1-6; FR-FIT-100; docs/05 §16.9).

- ``ops.compliance_certificates.covers`` (text, 1..200, null): what the paper covers as printed
  (building, floors, rooms, which lift). C1: the school's own paper, no personal data.
- The one-current-per-kind index becomes one current row per kind **and** covers text, so a
  school with two buildings or two lifts holds both papers side by side. Existing rows
  (``covers`` null) keep the old rule.

Expand-only (invariant 12): the running version never writes ``covers``, so it still sees one
current row per kind until the new version is used. Downgrade: of a kind with several current
rows the newest stays as it is; the others become ``other`` certificates named after the kind
and what they cover (nothing is deleted), then the old index returns and the column is dropped.

Revision ID: 0155_n1_comply
Revises: 0154_n1_daily
Create Date: 2026-12-03
"""

from __future__ import annotations

from alembic import op

revision = "0155_n1_comply"
down_revision = "0154_n1_daily"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE ops.compliance_certificates ADD COLUMN covers text, "
        "ADD CONSTRAINT compliance_certificates_covers_len "
        "CHECK (covers IS NULL OR char_length(covers) BETWEEN 1 AND 200)"
    )
    op.execute("GRANT UPDATE (covers) ON ops.compliance_certificates TO sos_app")
    op.execute(
        "CREATE UNIQUE INDEX compliance_certificates_one_current_cover "
        "ON ops.compliance_certificates (tenant_id, kind, lower(coalesce(covers, ''))) "
        "WHERE status = 'current' AND kind <> 'other'"
    )
    op.execute("DROP INDEX ops.compliance_certificates_one_current")


def downgrade() -> None:
    # The schema owner is subject to FORCE ROW LEVEL SECURITY and would see no row here.
    # nosemgrep: sos-migration-rls-bypass -- owner renames for every school; FORCE is restored below
    op.execute("ALTER TABLE ops.compliance_certificates NO FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        UPDATE ops.compliance_certificates c
        SET label = left(c.kind || ': ' || coalesce(c.covers, 'second paper'), 120),
            kind = 'other'
        FROM (
          SELECT id, row_number() OVER (
            PARTITION BY tenant_id, kind ORDER BY created_at DESC, id DESC) AS n
          FROM ops.compliance_certificates WHERE status = 'current' AND kind <> 'other'
        ) ranked
        WHERE ranked.id = c.id AND ranked.n > 1
        """
    )
    op.execute("ALTER TABLE ops.compliance_certificates FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE UNIQUE INDEX compliance_certificates_one_current "
        "ON ops.compliance_certificates (tenant_id, kind) "
        "WHERE status = 'current' AND kind <> 'other'"
    )
    op.execute("DROP INDEX ops.compliance_certificates_one_current_cover")
    op.execute("ALTER TABLE ops.compliance_certificates DROP COLUMN covers")
