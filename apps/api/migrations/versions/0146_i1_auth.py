"""Wave I1 (ADR-0080; lead decision D112): SchoolOS's own accounts and sign-in (SEC-056).

Schema ``auth`` (made by ``infra/db/bootstrap.sql``, owner ``sos_owner``) holds what signs people
in. One database role reaches it, ``sos_auth``, and that role reaches nothing else: ``sos_app``,
``sos_platform``, ``sos_readonly``, ``sos_purger`` and ``sos_definer`` have no privilege on the
schema or its tables, so a mistake in a school query cannot read a password hash. Row-level
security is enabled and forced with one policy, for ``sos_auth``.

- ``auth.accounts``: one person in one realm (``staff`` or ``operator``). ``core.users`` (and
  ``platform.operators``) point at it: issuer = the realm's issuer, subject = ``accounts.id``.
- ``auth.credentials``: the Argon2id PHC string, which entry of ``SOS_AUTH_SECRET`` peppered it, and
  whether it is a one-time password (then it ends, and must be changed at the next sign-in).
- ``auth.authenticators``: the encrypted TOTP secret; ``last_step`` spends each code once. At most
  one active and one unconfirmed per account.
- ``auth.recovery_codes``: keyed digests, spent once.
- ``auth.sessions``: one row per sign-in: the refresh token's generation (an older one that comes
  back ends the session) and the absolute end.
- ``auth.tickets``: the state between the steps of one sign-in (10 minutes, one step each).
- ``auth.links``: set-up, reset and e-mail confirmation links and their e-mail's delivery state
  (and the notice to an old address, which holds no link: ``email_changed``).
  Tickets, links and refresh tokens are derived (HMAC of the row under ``SOS_AUTH_SECRET``), so no
  token is stored anywhere.
- ``auth.events``: what happened, IDs and codes only. Append-only: a row changes only in its
  delivery state, and only a delivered row older than 180 days may be deleted (trigger, every
  role). Delivered from here into the schools' audit chains or the platform chain
  (``app/identity/auth_delivery.py``). No foreign key: events outlive a deleted account.

Expand only: new tables, nothing else changes. Downgrade drops them, with every account.

``bootstrap.sql`` must have run again before this migration (role ``sos_auth``, schema ``auth``);
without it this migration stops with a message that says so.

Revision ID: 0146_i1_auth
Revises: 0145_b1_jobs
Create Date: 2026-12-03
"""

from __future__ import annotations

from alembic import op
from sqlalchemy import text

revision = "0146_i1_auth"
down_revision = "0145_b1_jobs"
branch_labels = None
depends_on = None

TABLES = (
    "events",
    "links",
    "tickets",
    "sessions",
    "recovery_codes",
    "authenticators",
    "credentials",
    "accounts",
)

UP = r"""
CREATE TABLE auth.accounts (
  id uuid PRIMARY KEY,
  realm text NOT NULL CHECK (realm IN ('staff', 'operator')),
  sign_in_name text CHECK (sign_in_name ~ '^[a-z0-9][a-z0-9.-]{1,62}[a-z0-9]$'),
  email public.citext CHECK (char_length(email::text) BETWEEN 3 AND 254),
  email_confirmed_at timestamptz,
  display_name text NOT NULL CHECK (char_length(display_name) BETWEEN 1 AND 200),
  status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'disabled')),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  last_sign_in_at timestamptz,
  -- NIST SP 800-63B-4 3.2.2: see auth.yaml sign_in.failure_cap. A right or new password clears it.
  consecutive_failures integer NOT NULL DEFAULT 0 CHECK (consecutive_failures >= 0),
  CONSTRAINT accounts_staff_name CHECK ((realm = 'staff') = (sign_in_name IS NOT NULL)),
  CONSTRAINT accounts_operator_email CHECK (realm = 'staff' OR email IS NOT NULL),
  CONSTRAINT accounts_confirmed_email CHECK (email_confirmed_at IS NULL OR email IS NOT NULL)
);
CREATE UNIQUE INDEX accounts_sign_in_name_key ON auth.accounts (sign_in_name);
CREATE UNIQUE INDEX accounts_operator_email_key ON auth.accounts (email) WHERE realm = 'operator';
-- Anyone may type any address; only the one who confirmed it signs in with it.
CREATE UNIQUE INDEX accounts_staff_email_key ON auth.accounts (email)
  WHERE realm = 'staff' AND email_confirmed_at IS NOT NULL;

CREATE TABLE auth.credentials (
  account_id uuid PRIMARY KEY REFERENCES auth.accounts (id) ON DELETE CASCADE,
  password_hash text NOT NULL CHECK (password_hash LIKE '$argon2id$%'),
  key_id text NOT NULL CHECK (key_id ~ '^[0-9a-f]{8}$'),
  one_time boolean NOT NULL DEFAULT false,
  expires_at timestamptz,
  set_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT credentials_one_time_ends CHECK (one_time = (expires_at IS NOT NULL))
);

CREATE TABLE auth.authenticators (
  id uuid PRIMARY KEY,
  account_id uuid NOT NULL REFERENCES auth.accounts (id) ON DELETE CASCADE,
  status text NOT NULL CHECK (status IN ('pending', 'active')),
  secret_ciphertext bytea NOT NULL,
  key_id text NOT NULL CHECK (key_id ~ '^[0-9a-f]{8}$'),
  setup_ref uuid NOT NULL,
  last_step bigint NOT NULL DEFAULT 0,
  consecutive_failures integer NOT NULL DEFAULT 0 CHECK (consecutive_failures >= 0),
  created_at timestamptz NOT NULL DEFAULT now(),
  confirmed_at timestamptz,
  CONSTRAINT authenticators_confirmed CHECK ((status = 'active') = (confirmed_at IS NOT NULL)),
  CONSTRAINT authenticators_account_status_key UNIQUE (account_id, status)
);

CREATE TABLE auth.recovery_codes (
  id uuid PRIMARY KEY,
  account_id uuid NOT NULL REFERENCES auth.accounts (id) ON DELETE CASCADE,
  digest bytea NOT NULL CHECK (octet_length(digest) = 32),
  key_id text NOT NULL CHECK (key_id ~ '^[0-9a-f]{8}$'),
  created_at timestamptz NOT NULL DEFAULT now(),
  used_at timestamptz,
  CONSTRAINT recovery_codes_account_digest_key UNIQUE (account_id, digest)
);

CREATE TABLE auth.sessions (
  id uuid PRIMARY KEY,
  account_id uuid NOT NULL REFERENCES auth.accounts (id) ON DELETE CASCADE,
  salt bytea NOT NULL CHECK (octet_length(salt) = 32),
  generation integer NOT NULL DEFAULT 1 CHECK (generation >= 1),
  mfa boolean NOT NULL,
  auth_time timestamptz NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  rotated_at timestamptz NOT NULL DEFAULT now(),
  expires_at timestamptz NOT NULL,
  ended_at timestamptz,
  end_reason text CHECK (end_reason ~ '^[a-z_]{1,40}$'),
  CONSTRAINT sessions_end CHECK ((ended_at IS NULL) = (end_reason IS NULL)),
  CONSTRAINT sessions_absolute_limit CHECK (expires_at <= created_at + interval '24 hours')
);
CREATE INDEX sessions_open_idx ON auth.sessions (account_id) WHERE ended_at IS NULL;
CREATE INDEX sessions_expires_idx ON auth.sessions (expires_at);

CREATE TABLE auth.tickets (
  id uuid PRIMARY KEY,
  account_id uuid NOT NULL REFERENCES auth.accounts (id) ON DELETE CASCADE,
  step text NOT NULL CHECK (step IN ('mfa', 'mfa_setup', 'password_first')),
  salt bytea NOT NULL CHECK (octet_length(salt) = 32),
  mfa_done boolean NOT NULL DEFAULT false,
  failures integer NOT NULL DEFAULT 0 CHECK (failures >= 0),
  created_at timestamptz NOT NULL DEFAULT now(),
  expires_at timestamptz NOT NULL,
  used_at timestamptz
);
CREATE INDEX tickets_account_idx ON auth.tickets (account_id);
CREATE INDEX tickets_expires_idx ON auth.tickets (expires_at);

CREATE TABLE auth.links (
  id uuid PRIMARY KEY,
  account_id uuid NOT NULL REFERENCES auth.accounts (id) ON DELETE CASCADE,
  purpose text NOT NULL CHECK (purpose IN ('setup', 'reset', 'verify_email', 'email_changed')),
  salt bytea NOT NULL CHECK (octet_length(salt) = 32),
  email public.citext,
  created_at timestamptz NOT NULL DEFAULT now(),
  expires_at timestamptz NOT NULL,
  used_at timestamptz,
  delivery text NOT NULL DEFAULT 'none'
    CHECK (delivery IN ('none', 'queued', 'sending', 'sent', 'failed')),
  attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
  next_attempt_at timestamptz,
  CONSTRAINT links_email_sent_somewhere CHECK (delivery = 'none' OR email IS NOT NULL),
  CONSTRAINT links_verify_email CHECK (purpose <> 'verify_email' OR email IS NOT NULL)
);
CREATE INDEX links_account_idx ON auth.links (account_id);
CREATE INDEX links_expires_idx ON auth.links (expires_at);
CREATE INDEX links_queued_idx ON auth.links (next_attempt_at) WHERE delivery = 'queued';

CREATE TABLE auth.events (
  seq bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  id uuid NOT NULL UNIQUE,
  occurred_at timestamptz NOT NULL DEFAULT now(),
  realm text NOT NULL CHECK (realm IN ('staff', 'operator')),
  account_id uuid NOT NULL,
  action text NOT NULL CHECK (action ~ '^auth\.[a-z_]+(\.[a-z_]+)*$'),
  summary jsonb NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(summary) = 'object'),
  actor_type text NOT NULL CHECK (actor_type IN ('self', 'admin', 'operator', 'system')),
  actor_id uuid,
  tenant_id uuid,
  request_id text CHECK (char_length(request_id) <= 128),
  delivered_at timestamptz,
  attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
  last_error text CHECK (char_length(last_error) <= 64),
  next_attempt_at timestamptz,
  CONSTRAINT events_actor CHECK ((actor_type IN ('self', 'system')) = (actor_id IS NULL))
);
CREATE INDEX events_undelivered_idx ON auth.events (seq) WHERE delivered_at IS NULL;
CREATE INDEX events_occurred_idx ON auth.events (occurred_at);

CREATE FUNCTION auth.tg_events_append_only() RETURNS trigger
  LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF TG_OP = 'TRUNCATE' THEN
    RAISE EXCEPTION 'sign-in events are append-only'
      USING ERRCODE = 'object_not_in_prerequisite_state', CONSTRAINT = 'events_append_only';
  END IF;
  IF TG_OP = 'DELETE' THEN
    IF OLD.delivered_at IS NULL OR OLD.occurred_at > now() - interval '180 days' THEN
      RAISE EXCEPTION 'only delivered sign-in events older than 180 days may be deleted'
        USING ERRCODE = 'object_not_in_prerequisite_state', CONSTRAINT = 'events_append_only';
    END IF;
    RETURN OLD;
  END IF;
  IF (NEW.seq, NEW.id, NEW.occurred_at, NEW.realm, NEW.account_id, NEW.action, NEW.summary,
      NEW.actor_type, NEW.actor_id, NEW.tenant_id, NEW.request_id)
     IS DISTINCT FROM
     (OLD.seq, OLD.id, OLD.occurred_at, OLD.realm, OLD.account_id, OLD.action, OLD.summary,
      OLD.actor_type, OLD.actor_id, OLD.tenant_id, OLD.request_id)
     OR (OLD.delivered_at IS NOT NULL AND NEW.delivered_at IS DISTINCT FROM OLD.delivered_at) THEN
    RAISE EXCEPTION 'sign-in events are append-only'
      USING ERRCODE = 'object_not_in_prerequisite_state', CONSTRAINT = 'events_append_only';
  END IF;
  RETURN NEW;
END
$$;
REVOKE ALL ON FUNCTION auth.tg_events_append_only() FROM PUBLIC;
CREATE TRIGGER events_append_only BEFORE UPDATE OR DELETE ON auth.events
  FOR EACH ROW EXECUTE FUNCTION auth.tg_events_append_only();
CREATE TRIGGER events_no_truncate BEFORE TRUNCATE ON auth.events
  FOR EACH STATEMENT EXECUTE FUNCTION auth.tg_events_append_only();
"""

_CHECK = text(
    "SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sos_auth') "
    "AND EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = 'auth')"
)


def upgrade() -> None:
    if not op.get_bind().execute(_CHECK).scalar_one():
        raise RuntimeError(
            "role sos_auth or schema auth is missing: run infra/db/bootstrap.sql again as the "
            "database admin (docs/10 section 8), then this migration"
        )
    op.execute(UP)
    for table in TABLES:
        op.execute(f"REVOKE ALL ON auth.{table} FROM PUBLIC")
        op.execute(f"ALTER TABLE auth.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE auth.{table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY sign_in_only ON auth.{table} TO sos_auth USING (true) WITH CHECK (true)"
        )
        if table != "events":
            op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON auth.{table} TO sos_auth")
    op.execute("GRANT SELECT, INSERT, DELETE ON auth.events TO sos_auth")
    op.execute(
        "GRANT UPDATE (delivered_at, attempts, last_error, next_attempt_at) ON auth.events "
        "TO sos_auth"
    )


def downgrade() -> None:
    for table in TABLES:
        op.execute(f"DROP TABLE IF EXISTS auth.{table}")
    op.execute("DROP FUNCTION IF EXISTS auth.tg_events_append_only()")
