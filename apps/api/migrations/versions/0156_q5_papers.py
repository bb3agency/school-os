"""A second transfer certificate for a pupil who came back (Q5-5; FR-QA5-061; docs/05 §5.7).

- ``sis.certificates.tc_stay`` (integer, default 1): which stay in the school a transfer certificate
  ends. A pupil who left with a TC, came back and leaves again gets a second one; the first stays
  issued, because another school holds it.
- The one-live-TC-per-student index becomes one live TC per student **and** stay. Existing rows are
  stay 1 and keep the old rule.

Expand-only (invariant 12): the running version never writes ``tc_stay``, so for it there is one
live TC per student as before. ``sos_app`` gets no UPDATE on it: what was requested never changes.

Downgrade: the old index returns, so it is refused (unique violation, nothing changed) once a pupil
has two live transfer certificates: an issued certificate is a register entry and is never removed.

Revision ID: 0156_q5_papers
Revises: 0155_n1_comply
Create Date: 2026-12-03
"""

from __future__ import annotations

from alembic import op

revision = "0156_q5_papers"
down_revision = "0155_n1_comply"
branch_labels = None
depends_on = None

_LIVE = (
    "WHERE certificate_type = 'transfer' AND original_certificate_id IS NULL "
    "AND status IN ('pending','issued')"
)


def upgrade() -> None:
    op.execute(
        "ALTER TABLE sis.certificates ADD COLUMN tc_stay integer NOT NULL DEFAULT 1, "
        "ADD CONSTRAINT certificates_tc_stay_range CHECK (tc_stay BETWEEN 1 AND 50)"
    )
    op.execute(
        "CREATE UNIQUE INDEX certificates_one_live_tc_per_stay "
        f"ON sis.certificates (tenant_id, student_id, tc_stay) {_LIVE}"
    )
    op.execute("DROP INDEX sis.certificates_one_live_tc")


def downgrade() -> None:
    op.execute(
        "CREATE UNIQUE INDEX certificates_one_live_tc "
        f"ON sis.certificates (tenant_id, student_id) {_LIVE}"
    )
    op.execute("DROP INDEX sis.certificates_one_live_tc_per_stay")
    op.execute("ALTER TABLE sis.certificates DROP COLUMN tc_stay")
