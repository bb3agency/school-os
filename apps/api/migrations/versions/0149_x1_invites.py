"""An unanswered invitation is no hold on somebody else's person (ADR-0080 decision 8; X1 review;
FR-ACC-070, FR-ACC-071, FR-ACC-074, FR-ACC-075).

Any school could stop another school from helping its own staff (a forgotten password, a lost
phone) by inviting them: an open invitation made the account "shared".

- ``core.user_open_membership_count(p_user)`` (0147) counts only schools where the person accepted:
  the current one, plus every other where they are ``active`` or ``suspended``.
- ``core.withdraw_other_invitations(p_user)`` (new definer function, ADR-0013 allowlist): ends the
  person's unanswered invitations to other schools, for the school that changes how they sign in.
  It locks every membership of the person first, so an answer, or an invitation sent again, at the
  same moment is finished before it looks, or waits until the caller's transaction ends. It does
  nothing unless the person is an ``active`` or ``suspended`` member of the current school, and
  returns only which memberships ended (for the audit events in those schools).
- ``core.memberships.invitation_withdrawn_at``: that school may invite the person again. Somebody
  who declined or was removed stays as they are. ``sos_app`` may set this one column more.
- ``core.reopen_invitation(...)`` (new definer function): opens a withdrawn invitation of the current
  school again, counted from that moment. Only a withdrawn one; ``sos_app`` still cannot change who
  invited somebody, when, or whether they need two-step sign-in (0048).

Not possible with the functions there were: ``core.pending_invitations`` leaves out the invitations
of schools that are suspended now and active again later.

Expand only. Downgrade restores the 0147 count, and a withdrawn invitation is a removed member.

Revision ID: 0149_x1_invites
Revises: 0148_i1_operators
"""

from __future__ import annotations

from alembic import op

revision = "0149_x1_invites"
down_revision = "0148_i1_operators"
branch_labels = None
depends_on = None

COUNT = "core.user_open_membership_count(uuid)"
WITHDRAW = "core.withdraw_other_invitations(uuid)"
REOPEN = "core.reopen_invitation(uuid, uuid, text, timestamptz, boolean)"
_COLUMNS = (
    "invitation_withdrawn_at, created_at, created_by, expires_at, mfa_required, "
    "invited_display_name"
)

_COUNT_SQL = r"""
CREATE OR REPLACE FUNCTION core.user_open_membership_count(p_user uuid) RETURNS integer
  LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
  v_tenant uuid := core.current_tenant();
BEGIN
  IF v_tenant IS NULL THEN
    RAISE EXCEPTION 'tenant context is required' USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF p_user IS NULL OR NOT EXISTS (
      SELECT 1 FROM core.memberships AS m
      WHERE m.tenant_id = v_tenant AND m.user_id = p_user) THEN
    RETURN NULL;
  END IF;
  RETURN (SELECT pg_catalog.count(*)::integer FROM core.memberships AS m
          WHERE m.user_id = p_user
            AND (m.tenant_id = v_tenant
                 OR m.status IN ('active', 'suspended')__INVITED__));
END
$$;
"""
_INVITED = """
                 OR (m.status = 'invited'
                     AND m.created_at > pg_catalog.now() - interval '30 days')"""

_WITHDRAW_SQL = r"""
CREATE FUNCTION core.withdraw_other_invitations(p_user uuid)
  RETURNS TABLE (tenant_id uuid, membership_id uuid)
  LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
  v_tenant uuid := core.current_tenant();
BEGIN
  IF v_tenant IS NULL THEN
    RAISE EXCEPTION 'tenant context is required' USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF p_user IS NULL OR NOT EXISTS (
      SELECT 1 FROM core.memberships AS m
      WHERE m.tenant_id = v_tenant AND m.user_id = p_user
        AND m.status IN ('active', 'suspended')) THEN
    RETURN;
  END IF;
  -- Whatever its status: an answer, or an invitation sent again, may be on its way.
  PERFORM 1 FROM core.memberships AS m WHERE m.user_id = p_user ORDER BY m.id FOR UPDATE;
  RETURN QUERY
    UPDATE core.memberships AS m
       SET status = 'removed', invitation_withdrawn_at = pg_catalog.now(),
           updated_at = pg_catalog.now(), version = m.version + 1
     WHERE m.user_id = p_user AND m.tenant_id <> v_tenant AND m.status = 'invited'
    RETURNING m.tenant_id, m.id;
END
$$;
"""


# The row lock: a school that changes how the person signs in holds it (WITHDRAW), and the values are
# worked out again after the wait, so ``created_at`` is never older than that change.
_REOPEN_SQL = r"""
CREATE FUNCTION core.reopen_invitation(
    p_membership uuid, p_invited_by uuid, p_display_name text, p_expires_at timestamptz,
    p_mfa_required boolean)
  RETURNS boolean
  LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
  v_tenant uuid := core.current_tenant();
BEGIN
  IF v_tenant IS NULL THEN
    RAISE EXCEPTION 'tenant context is required' USING ERRCODE = 'insufficient_privilege';
  END IF;
  UPDATE core.memberships AS m
     SET status = 'invited', invitation_withdrawn_at = NULL,
         created_at = pg_catalog.clock_timestamp(), updated_at = pg_catalog.now(),
         created_by = COALESCE(p_invited_by, m.created_by),
         invited_display_name = COALESCE(p_display_name, m.invited_display_name),
         expires_at = p_expires_at,
         mfa_required = COALESCE(p_mfa_required, m.mfa_required),
         version = m.version + 1
   WHERE m.tenant_id = v_tenant AND m.id = p_membership AND m.invitation_withdrawn_at IS NOT NULL;
  RETURN FOUND;
END
$$;
"""


def _as_definer(*statements: str) -> None:
    op.execute("GRANT CREATE ON SCHEMA core TO sos_definer")
    op.execute("SET ROLE sos_definer")
    for statement in statements:
        op.execute(statement)
    op.execute("SET ROLE sos_owner")
    op.execute("REVOKE CREATE ON SCHEMA core FROM sos_definer")


def upgrade() -> None:
    op.execute(
        "ALTER TABLE core.memberships ADD COLUMN invitation_withdrawn_at timestamptz, "
        "ADD CONSTRAINT memberships_withdrawn_is_removed "
        "CHECK (invitation_withdrawn_at IS NULL OR status = 'removed')"
    )
    op.execute(
        "COMMENT ON COLUMN core.memberships.invitation_withdrawn_at IS "
        "'SchoolOS ended this invitation before it was answered (FR-ACC-074): the school may "
        "invite the person again. Never says why.'"
    )
    op.execute(f"GRANT UPDATE ({_COLUMNS}) ON core.memberships TO sos_definer")
    op.execute("GRANT UPDATE (invitation_withdrawn_at) ON core.memberships TO sos_app")
    _as_definer(
        _COUNT_SQL.replace("__INVITED__", ""),
        f"COMMENT ON FUNCTION {COUNT} IS "
        "'Schools the person is a member of after accepting, this one included; NULL when not a "
        "member here (ADR-0080)'",
        _WITHDRAW_SQL,
        _REOPEN_SQL,
        f"REVOKE ALL ON FUNCTION {WITHDRAW}, {REOPEN} FROM PUBLIC",
        f"GRANT EXECUTE ON FUNCTION {WITHDRAW}, {REOPEN} TO sos_app",
        f"COMMENT ON FUNCTION {WITHDRAW} IS "
        "'End the unanswered invitations of a member of this school to other schools (ADR-0080)'",
        f"COMMENT ON FUNCTION {REOPEN} IS "
        "'Open a withdrawn invitation of this school again (ADR-0080)'",
    )


def downgrade() -> None:
    _as_definer(
        _COUNT_SQL.replace("__INVITED__", _INVITED),
        f"COMMENT ON FUNCTION {COUNT} IS "
        "'Schools the person works in or can still join; NULL when not a member here (ADR-0080)'",
        f"DROP FUNCTION IF EXISTS {WITHDRAW}",
        f"DROP FUNCTION IF EXISTS {REOPEN}",
    )
    op.execute(f"REVOKE UPDATE ({_COLUMNS}) ON core.memberships FROM sos_definer")
    op.execute(
        "ALTER TABLE core.memberships DROP CONSTRAINT memberships_withdrawn_is_removed, "
        "DROP COLUMN invitation_withdrawn_at"
    )
