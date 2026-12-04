"""Half days in the attendance register (wave N1; FR-FIT-080).

``sis.attendance_marks.status`` also allows ``half_day``: the child was in school for the forenoon
or the afternoon only (went home ill at lunch, came after a hospital visit). The paper register has
two marks a day for this; SchoolOS had only present, absent, late and leave.

Expand only: a wider CHECK, added NOT VALID and validated after, so writes wait only for the moment
of the swap. Downgrade (lossy) turns half days into ``present`` (as the owner, FORCE lifted for that
statement and restored in the same transaction) before the CHECK is narrowed: until this revision a
teacher could only mark such a day present.

Revision ID: 0154_n1_daily
Revises: 0153_n1_portals
"""

from __future__ import annotations

from alembic import op

revision = "0154_n1_daily"
down_revision = "0153_n1_portals"
branch_labels = None
depends_on = None

TABLE = "sis.attendance_marks"
NAME = "attendance_marks_status_check"
BEFORE = "'present','absent','late','leave'"
AFTER = "'present','absent','late','half_day','leave'"


def _swap(allowed: str) -> None:
    op.execute(f"ALTER TABLE {TABLE} DROP CONSTRAINT {NAME}")
    op.execute(f"ALTER TABLE {TABLE} ADD CONSTRAINT {NAME} CHECK (status IN ({allowed})) NOT VALID")
    op.execute(f"ALTER TABLE {TABLE} VALIDATE CONSTRAINT {NAME}")


def upgrade() -> None:
    _swap(AFTER)


def downgrade() -> None:
    # nosemgrep: sos-migration-rls-bypass -- owner maps back every school; FORCE is restored below
    op.execute(f"ALTER TABLE {TABLE} NO FORCE ROW LEVEL SECURITY")
    op.execute(f"UPDATE {TABLE} SET status = 'present' WHERE status = 'half_day'")  # noqa: S608
    op.execute(f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY")
    _swap(BEFORE)
