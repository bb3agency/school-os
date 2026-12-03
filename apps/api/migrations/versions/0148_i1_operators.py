"""Wave I1-5 (ADR-0080 decisions 8, 11 and 13; FR-ACC-080..094): operators and break-glass.

- ``auth.support_sessions``: a SchoolOS operator inside one school during break-glass, on the host
  that school runs on. ``assertion_id`` is UNIQUE, so a signed hand-over works once; ``subject`` is
  the operator's account on the control plane and has no foreign key, because a school's own host
  has no operator accounts. Same access as the rest of schema ``auth``: ``sos_auth`` only, row-level
  security enabled and forced.
- ``platform.account_recoveries``: two different operators help somebody who is locked out: a
  colleague who lost the phone (``operator_two_step``) or a school's owner (``owner_password``,
  ``owner_two_step``). IDs only, no name and no address. The database refuses one operator taking
  both steps and, for a colleague's account, the colleague taking any.
- The permission ``platform.identity.recover`` (step-up, two persons).

Expand only. Downgrade drops both tables and the permission.

Revision ID: 0148_i1_operators
Revises: 0147_i1_people
Create Date: 2026-12-03
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0148_i1_operators"
down_revision = "0147_i1_people"
branch_labels = None
depends_on = None

UP = r"""
CREATE TABLE auth.support_sessions (
  id uuid PRIMARY KEY,
  assertion_id uuid NOT NULL,
  subject uuid NOT NULL,
  request_id uuid NOT NULL,
  tenant_id uuid NOT NULL,
  salt bytea NOT NULL CHECK (octet_length(salt) = 32),
  generation integer NOT NULL DEFAULT 1 CHECK (generation >= 1),
  auth_time timestamptz NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  rotated_at timestamptz NOT NULL DEFAULT now(),
  expires_at timestamptz NOT NULL,
  ended_at timestamptz,
  end_reason text CHECK (end_reason ~ '^[a-z_]{1,40}$'),
  CONSTRAINT support_sessions_assertion_key UNIQUE (assertion_id),
  CONSTRAINT support_sessions_end CHECK ((ended_at IS NULL) = (end_reason IS NULL)),
  CONSTRAINT support_sessions_absolute_limit CHECK (expires_at <= created_at + interval '8 hours')
);
CREATE INDEX support_sessions_open_idx ON auth.support_sessions (subject) WHERE ended_at IS NULL;
CREATE INDEX support_sessions_expires_idx ON auth.support_sessions (expires_at);
REVOKE ALL ON auth.support_sessions FROM PUBLIC;
ALTER TABLE auth.support_sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE auth.support_sessions FORCE ROW LEVEL SECURITY;
CREATE POLICY sign_in_only ON auth.support_sessions TO sos_auth USING (true) WITH CHECK (true);
GRANT SELECT, INSERT, UPDATE, DELETE ON auth.support_sessions TO sos_auth;

CREATE TABLE platform.account_recoveries (
  id uuid PRIMARY KEY,
  kind text NOT NULL CHECK (kind IN ('operator_two_step', 'owner_password', 'owner_two_step')),
  operator_id uuid REFERENCES platform.operators (id),
  tenant_id uuid,
  membership_id uuid,
  status text NOT NULL DEFAULT 'requested'
    CHECK (status IN ('requested', 'done', 'withdrawn', 'expired')),
  requested_by uuid NOT NULL REFERENCES platform.operators (id),
  confirmed_by uuid REFERENCES platform.operators (id),
  confirmed_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  version int NOT NULL DEFAULT 1 CHECK (version >= 1),
  CONSTRAINT account_recoveries_whose CHECK (
    (kind = 'operator_two_step' AND operator_id IS NOT NULL
      AND tenant_id IS NULL AND membership_id IS NULL)
    OR (kind <> 'operator_two_step' AND operator_id IS NULL
      AND tenant_id IS NOT NULL AND membership_id IS NOT NULL)),
  -- SEC-029: two different operators, and never the colleague whose account it is.
  CONSTRAINT account_recoveries_two_person CHECK (confirmed_by IS NULL OR confirmed_by <> requested_by),
  CONSTRAINT account_recoveries_not_own CHECK (
    operator_id IS NULL
    OR (operator_id <> requested_by AND (confirmed_by IS NULL OR confirmed_by <> operator_id))),
  CONSTRAINT account_recoveries_done CHECK (
    (status = 'done') = (confirmed_by IS NOT NULL)
    AND (confirmed_by IS NULL) = (confirmed_at IS NULL))
);
CREATE UNIQUE INDEX account_recoveries_open_operator ON platform.account_recoveries (operator_id)
  WHERE status = 'requested' AND operator_id IS NOT NULL;
CREATE UNIQUE INDEX account_recoveries_open_owner ON platform.account_recoveries (membership_id)
  WHERE status = 'requested' AND membership_id IS NOT NULL;
CREATE INDEX account_recoveries_tenant_idx ON platform.account_recoveries (tenant_id, id DESC);
CREATE TRIGGER account_recoveries_set_updated_at BEFORE UPDATE ON platform.account_recoveries
  FOR EACH ROW EXECUTE FUNCTION platform.tg_set_updated_at();
REVOKE ALL ON platform.account_recoveries FROM PUBLIC, sos_app, sos_readonly, sos_platform;
GRANT SELECT, INSERT ON platform.account_recoveries TO sos_platform;
GRANT UPDATE (status, confirmed_by, confirmed_at, updated_at, version)
  ON platform.account_recoveries TO sos_platform;
"""

NEW_PERMISSIONS: tuple[dict[str, object], ...] = (
    {
        "key": "platform.identity.recover",
        "description": "Help a school's owner who is locked out: new password or authenticator "
        "removed (two-person)",
        "sensitivity": "critical",
        "step_up": True,
        "is_platform": True,
    },
)
UPSERT = sa.text(
    """
    INSERT INTO core.permissions (key, description, sensitivity, step_up, is_platform)
    VALUES (:key, :description, :sensitivity, :step_up, :is_platform)
    ON CONFLICT (key) DO UPDATE SET
      description = EXCLUDED.description,
      sensitivity = EXCLUDED.sensitivity,
      step_up = EXCLUDED.step_up,
      is_platform = EXCLUDED.is_platform
    """
)


def upgrade() -> None:
    op.execute(UP)
    for row in NEW_PERMISSIONS:
        op.get_bind().execute(UPSERT, row)


def downgrade() -> None:
    for row in NEW_PERMISSIONS:
        op.get_bind().execute(
            sa.text("DELETE FROM core.permissions WHERE key = :k"), {"k": row["key"]}
        )
    op.execute("DROP TABLE IF EXISTS platform.account_recoveries")
    op.execute("DROP TABLE IF EXISTS auth.support_sessions")
