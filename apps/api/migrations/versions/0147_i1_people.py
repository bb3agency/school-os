"""Creating and looking after people (ADR-0080 decisions 7 and 8; FR-ACC-060..079; wave I1-4).

- ``core.user_open_membership_count(p_user)`` (new definer function, ADR-0013 allowlist): in how many
  schools the person works or can still accept an invitation, the current school included; ``NULL``
  when they are not a member of the current school. A school may change how somebody signs in only
  while this is 1. ``core.user_membership_count`` (0028) also counts schools the person has left,
  which is right for what a profile may show, but would leave a teacher who changed schools without
  anyone who can give them a new password.
- ``platform.provisioning_runs`` keeps how the first owner signs in until the run completes: the
  chosen sign-in name and whether they get a one-time password or a link. Never a password.

Expand only: an API image from before this migration writes ``NULL`` and reads neither column.

Revision ID: 0147_i1_people
Revises: 0146_i1_auth
"""

from __future__ import annotations

from alembic import op

revision = "0147_i1_people"
down_revision = "0146_i1_auth"
branch_labels = None
depends_on = None

SIGNATURE = "core.user_open_membership_count(uuid)"

# An invitation can be answered for 30 days (0078): after that it opens nothing.
FUNCTION_SQL = r"""
CREATE FUNCTION core.user_open_membership_count(p_user uuid) RETURNS integer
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
                 OR m.status IN ('active', 'suspended')
                 OR (m.status = 'invited'
                     AND m.created_at > pg_catalog.now() - interval '30 days')));
END
$$;
"""

_CLEAN = """state <> 'completed' OR (completed_at IS NOT NULL AND lease_id IS NULL
      AND owner_subject IS NULL AND owner_display_name IS NULL AND owner_email IS NULL
      AND owner_language IS NULL{extra})"""


def _clean_constraint(extra: str) -> None:
    op.execute(
        "ALTER TABLE platform.provisioning_runs DROP CONSTRAINT provisioning_runs_completed_clean"
    )
    op.execute(
        "ALTER TABLE platform.provisioning_runs ADD CONSTRAINT provisioning_runs_completed_clean "
        f"CHECK ({_CLEAN.format(extra=extra)})"
    )


def upgrade() -> None:
    op.execute("GRANT CREATE ON SCHEMA core TO sos_definer")
    op.execute("SET ROLE sos_definer")
    op.execute(FUNCTION_SQL)
    op.execute(f"REVOKE ALL ON FUNCTION {SIGNATURE} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {SIGNATURE} TO sos_app")
    op.execute(
        f"COMMENT ON FUNCTION {SIGNATURE} IS "
        "'Schools the person works in or can still join; NULL when not a member here (ADR-0080)'"
    )
    op.execute("SET ROLE sos_owner")
    op.execute("REVOKE CREATE ON SCHEMA core FROM sos_definer")
    op.execute(
        "ALTER TABLE platform.provisioning_runs "
        "ADD COLUMN owner_sign_in_name text CHECK (char_length(owner_sign_in_name) <= 64), "
        "ADD COLUMN owner_delivery text "
        "CHECK (owner_delivery IN ('one_time_password', 'email_link'))"
    )
    op.execute(
        "COMMENT ON COLUMN platform.provisioning_runs.owner_delivery IS "
        "'How a new owner gets their first password; NULL for someone who already has a sign-in. "
        "Cleared when the run completes.'"
    )
    _clean_constraint("\n      AND owner_sign_in_name IS NULL AND owner_delivery IS NULL")


def downgrade() -> None:
    _clean_constraint("")
    op.execute(
        "ALTER TABLE platform.provisioning_runs "
        "DROP COLUMN owner_sign_in_name, DROP COLUMN owner_delivery"
    )
    op.execute(f"DROP FUNCTION IF EXISTS {SIGNATURE}")
