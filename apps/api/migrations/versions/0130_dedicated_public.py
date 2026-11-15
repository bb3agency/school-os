"""Parent link pages on dedicated hosts: the origin a URL-button template points at (ADR-0072;
FR-DED-018..FR-DED-022).

Meta keeps a template's URL button as it was created: ``<origin>/p/{{1}}``. A school whose parent
origin changes (a dedicated host that gets its parent host after it connected WhatsApp, a school
that moved from the shared tier to its own host, a renamed parent host) still has templates
pointing at the old origin, and a parent would get a link that host no longer serves. The
template row therefore records the origin it was created with:

- ``msg.templates.url_origin``: ``scheme://host[:port]`` (lower case) of ``SOS_PUBLIC_BASE_URL``
  when a template with a URL button was created; NULL for templates without one, for rows not
  created yet and for rows created before this revision (unknown, accepted as before). The
  sender refuses a URL-button template whose recorded origin is not the current one
  (``template_origin_changed``). Business routing data, no personal data.

Expand-only (invariant 12): a nullable column, a shape CHECK and one more column in the app's
UPDATE grant. Downgrade drops the column (the recorded origins are lost; rows behave as before
this revision).

Revision ID: 0130_dedicated_public
Revises: 0129_attendance_eligibility
Create Date: 2026-11-16
"""

from __future__ import annotations

from alembic import op

revision = "0130_dedicated_public"
down_revision = "0129_attendance_eligibility"
branch_labels = None
depends_on = None

UPGRADE_SQL = r"""
ALTER TABLE msg.templates ADD COLUMN url_origin text;
ALTER TABLE msg.templates ADD CONSTRAINT templates_url_origin_format
  CHECK (url_origin IS NULL OR url_origin ~ '^https?://[a-z0-9.-]{1,253}(:[0-9]{1,5})?$');
COMMENT ON COLUMN msg.templates.url_origin IS
  'ADR-0072: origin of SOS_PUBLIC_BASE_URL a URL-button template was created with (NULL: none or unknown)';
GRANT UPDATE (url_origin) ON msg.templates TO sos_app;
"""

DOWNGRADE_SQL = r"""
REVOKE UPDATE (url_origin) ON msg.templates FROM sos_app;
ALTER TABLE msg.templates DROP CONSTRAINT templates_url_origin_format;
ALTER TABLE msg.templates DROP COLUMN url_origin;
"""


def upgrade() -> None:
    op.execute(UPGRADE_SQL)


def downgrade() -> None:
    op.execute(DOWNGRADE_SQL)
