"""The first owner's invite takes the identity issuer (ADR-0023 contract item, EXPAND step; F14).

``core.create_owner_invite(uuid, text, text, citext, text)`` (0005) writes ``core.users`` without
``idp_issuer``, so the first owner of every new school got the column DEFAULT, which 0027 froze
to the ``SOS_OIDC_ISSUER`` of the environment that ran that migration. Wherever the staff issuer
later differs from that snapshot (locally: the dev OIDC stub on another port, ``SOS_OIDC_PORT``)
the owner cannot accept the invite or sign in: ``core.accept_invitations`` and
``core.resolve_login`` match the issuer of the token.

Expand (this revision, backward compatible):

- ``core.create_owner_invite(p_tenant, p_subject, p_display_name, p_email, p_language,
  p_issuer)``: the same checks and writes as the 0005 function, but the user row carries
  ``p_issuer`` and the lookup is issuer-qualified. If the subject already belongs to an identity
  of ANOTHER issuer it fails with ``unique_violation`` and never hands that identity out (the
  rule ``core.create_user_for_invite`` follows since 0027). ``p_issuer`` has no default, so the
  five-argument call is never ambiguous. Owned by ``sos_definer``, EXECUTE for ``sos_platform``
  only, ``search_path`` pinned, like the 0005 function. This is the change ADR-0023 lists for its
  contract step ("give core.create_owner_invite the issuer"); no new definer function name, no
  new ``definer_access`` policy (it reaches the tables 0005 already granted).
- The five-argument function and the column DEFAULT stay, for an older API image during a
  rolling deploy or after a rollback (CLAUDE.md §6.12). The contract migration drops both.

Downgrade drops the six-argument function (owners already invited keep their issuer).

Revision ID: 0141_f14_ports
Revises: 0140_f14_demo
Create Date: 2026-11-22
"""

from __future__ import annotations

from alembic import op

revision = "0141_f14_ports"
down_revision = "0140_f14_demo"
branch_labels = None
depends_on = None

SIGNATURE = "core.create_owner_invite(uuid, text, text, public.citext, text, text)"

# UUIDv7 in SQL (docs/05 §1), as in 0005/0027.
_UUID7 = """pg_catalog.encode(pg_catalog.set_bit(pg_catalog.set_bit(
            overlay(pg_catalog.uuid_send(pg_catalog.gen_random_uuid())
                    PLACING substring(pg_catalog.int8send(
                      (extract(epoch FROM pg_catalog.clock_timestamp()) * 1000)::bigint) FROM 3)
                    FROM 1 FOR 6),
            52, 1), 53, 1), 'hex')::uuid"""

FUNCTION_SQL = r"""
CREATE FUNCTION core.create_owner_invite(
    p_tenant uuid, p_subject text, p_display_name text, p_email public.citext, p_language text,
    p_issuer text)
  RETURNS TABLE (user_id uuid, membership_id uuid, owner_role_assigned boolean)
  LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
  v_status     text;
  v_user       uuid;
  v_user_state text;
  v_membership uuid := __UUID7__;
  v_role       uuid;
BEGIN
  IF p_tenant IS NULL OR p_subject IS NULL OR p_display_name IS NULL THEN
    RAISE EXCEPTION 'tenant, subject and display name are required'
      USING ERRCODE = 'invalid_parameter_value';
  END IF;
  IF p_issuer IS NULL OR pg_catalog.char_length(p_issuer) NOT BETWEEN 1 AND 255 THEN
    RAISE EXCEPTION 'an identity issuer is required' USING ERRCODE = 'invalid_parameter_value';
  END IF;
  SELECT t.status INTO v_status FROM core.tenants AS t WHERE t.id = p_tenant FOR UPDATE;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'tenant not found' USING ERRCODE = 'no_data_found';
  END IF;
  IF v_status <> 'provisioning' THEN
    RAISE EXCEPTION 'owner invites are only created while a school is being provisioned'
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  IF EXISTS (SELECT 1 FROM core.memberships AS m WHERE m.tenant_id = p_tenant) THEN
    RAISE EXCEPTION 'the school already has members'
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  INSERT INTO core.users AS u (id, idp_issuer, idp_subject, display_name, email,
                               preferred_language, status)
  VALUES (__UUID7__, p_issuer, p_subject, p_display_name, p_email, COALESCE(p_language, 'en'),
          'active')
  ON CONFLICT DO NOTHING
  RETURNING u.id INTO v_user;
  IF v_user IS NULL THEN
    SELECT u.id, u.status INTO v_user, v_user_state FROM core.users AS u
    WHERE u.idp_issuer = p_issuer AND u.idp_subject = p_subject;
    IF v_user IS NULL THEN
      -- The subject belongs to an identity of another issuer: never hand that identity out.
      RAISE EXCEPTION 'this sign-in belongs to another identity provider'
        USING ERRCODE = 'unique_violation', CONSTRAINT = 'users_idp_subject_key';
    END IF;
    IF v_user_state <> 'active' THEN
      RAISE EXCEPTION 'this sign-in is disabled' USING ERRCODE = 'object_not_in_prerequisite_state';
    END IF;
  END IF;
  INSERT INTO core.memberships (id, tenant_id, user_id, status, mfa_required)
  VALUES (v_membership, p_tenant, v_user, 'invited', true);
  INSERT INTO core.membership_scopes (id, tenant_id, membership_id, scope_type, scope_ref)
  VALUES (__UUID7__, p_tenant, v_membership, 'school', NULL);
  SELECT r.id INTO v_role FROM core.roles AS r WHERE r.tenant_id = p_tenant AND r.key = 'owner';
  IF FOUND THEN
    INSERT INTO core.membership_roles (tenant_id, membership_id, role_id)
    VALUES (p_tenant, v_membership, v_role);
  END IF;
  RETURN QUERY SELECT v_user, v_membership, (v_role IS NOT NULL);
END
$$;
""".replace("__UUID7__", _UUID7)


def upgrade() -> None:
    op.execute("GRANT CREATE ON SCHEMA core TO sos_definer")
    op.execute("SET ROLE sos_definer")
    op.execute(FUNCTION_SQL)
    op.execute(f"REVOKE ALL ON FUNCTION {SIGNATURE} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {SIGNATURE} TO sos_platform")
    op.execute(
        f"COMMENT ON FUNCTION {SIGNATURE} IS "
        "'First owner invite with the identity issuer (ADR-0023, migration 0141)'"
    )
    op.execute("SET ROLE sos_owner")
    op.execute("REVOKE CREATE ON SCHEMA core FROM sos_definer")


def downgrade() -> None:
    op.execute(f"DROP FUNCTION IF EXISTS {SIGNATURE}")
