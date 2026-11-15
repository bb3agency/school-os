"""WhatsApp relay for dedicated-tier schools (FP-12; ADR-0070; FR-MSG-089..110; SEC-053).

Schema ``platform`` only (control plane, no RLS; written by ``sos_platform`` through default
privileges, nothing for ``sos_app``, ``sos_definer`` or ``sos_readonly``). Neither table holds
readable student or parent data (CLAUDE.md §11, invariant 1 as explained in ADR-0070 §3):

- ``platform.whatsapp_relay_routes``: one row per dedicated deployment whose school's Meta
  events come through the relay. The opaque ``route_key`` is the last segment of the callback
  URL the school's WABA is subscribed with (Meta's per-WABA override); ``waba_id`` is the
  WhatsApp Business Account id (a business identifier, not personal data) that every entry of a
  delivery on that URL must carry; ``enabled`` is the operator's switch (off by default); the
  host's X25519 **public** key and its fingerprint are registered by the host's signed pull.
- ``platform.whatsapp_relay_envelopes``: one Meta delivery for one host, **sealed** to that
  host's public key (``app.core.sealed``: ephemeral X25519, HKDF-SHA256, AES-256-GCM, bound to
  ``deployment id | envelope id``). The control plane never has the private key, so it cannot
  open what it stores. Rows live until the host acknowledges them or ``expires_at``
  (``billing.yaml`` ``whatsapp_relay.ttl_hours``) and are then deleted; ``body_sha256`` (of the
  delivery as received) deduplicates Meta's retries while a row is pending.

Expand-only (invariant 12). Downgrade drops both tables: pending envelopes are lost (Meta does
not resend events it was answered 200 for), which is acceptable only with the relay switched
off for every deployment, so the downgrade refuses while any route is enabled.

Revision ID: 0127_whatsapp_relay
Revises: 0126_school_groups
Create Date: 2026-11-15
"""

from __future__ import annotations

from alembic import op

revision = "0127_whatsapp_relay"
down_revision = "0126_school_groups"
branch_labels = None
depends_on = None

UPGRADE_SQL = r"""
CREATE TABLE platform.whatsapp_relay_routes (
  id                      uuid PRIMARY KEY,
  deployment_id           uuid NOT NULL UNIQUE REFERENCES platform.deployments (id),
  tenant_id               uuid NOT NULL,
  route_key               text NOT NULL UNIQUE CHECK (route_key ~ '^[A-Za-z0-9_-]{22,64}$'),
  waba_id                 text NOT NULL UNIQUE CHECK (waba_id ~ '^[0-9]{5,32}$'),
  enabled                 boolean NOT NULL DEFAULT false,
  host_public_key         bytea CHECK (octet_length(host_public_key) = 32),
  host_key_fp             text CHECK (host_key_fp ~ '^[0-9a-f]{4}(-[0-9a-f]{4}){3}$'),
  host_key_registered_at  timestamptz,
  last_pull_at            timestamptz,
  created_by              uuid NOT NULL REFERENCES platform.operators (id),
  created_at              timestamptz NOT NULL DEFAULT now(),
  updated_at              timestamptz NOT NULL DEFAULT now(),
  version                 int NOT NULL DEFAULT 1 CHECK (version >= 1),
  CONSTRAINT whatsapp_relay_routes_host_key
    CHECK ((host_public_key IS NULL) = (host_key_fp IS NULL)
           AND (host_public_key IS NULL) = (host_key_registered_at IS NULL))
);
CREATE TRIGGER whatsapp_relay_routes_set_updated_at BEFORE UPDATE
  ON platform.whatsapp_relay_routes
  FOR EACH ROW EXECUTE FUNCTION platform.tg_set_updated_at();
REVOKE ALL ON platform.whatsapp_relay_routes FROM PUBLIC;
COMMENT ON TABLE platform.whatsapp_relay_routes IS
  'WhatsApp relay route of one dedicated deployment (ADR-0070): the opaque callback route key, '
  'the WABA id its deliveries must carry, the operator switch and the host''s public key. No '
  'student or parent data.';

CREATE TABLE platform.whatsapp_relay_envelopes (
  id             uuid PRIMARY KEY,
  route_id       uuid NOT NULL REFERENCES platform.whatsapp_relay_routes (id) ON DELETE CASCADE,
  deployment_id  uuid NOT NULL REFERENCES platform.deployments (id),
  key_fp         text NOT NULL CHECK (key_fp ~ '^[0-9a-f]{4}(-[0-9a-f]{4}){3}$'),
  body_sha256    text NOT NULL CHECK (body_sha256 ~ '^[0-9a-f]{64}$'),
  sealed         bytea NOT NULL
                   CHECK (octet_length(sealed) BETWEEN 62 AND 4194304
                          AND get_byte(sealed, 0) = 1),
  received_at    timestamptz NOT NULL DEFAULT now(),
  expires_at     timestamptz NOT NULL,
  CONSTRAINT whatsapp_relay_envelopes_ttl
    CHECK (expires_at > received_at AND expires_at <= received_at + interval '7 days'),
  UNIQUE (route_id, body_sha256)
);
CREATE INDEX whatsapp_relay_envelopes_pending
  ON platform.whatsapp_relay_envelopes (deployment_id, received_at, id);
CREATE INDEX whatsapp_relay_envelopes_expiry
  ON platform.whatsapp_relay_envelopes (expires_at);
REVOKE ALL ON platform.whatsapp_relay_envelopes FROM PUBLIC;
COMMENT ON TABLE platform.whatsapp_relay_envelopes IS
  'Meta deliveries for one dedicated host, sealed to its X25519 public key (ADR-0070). The '
  'control plane cannot open them; deleted on acknowledgement or expiry. No readable personal '
  'data.';
COMMENT ON COLUMN platform.whatsapp_relay_envelopes.sealed IS
  'app.core.sealed v1: 0x01 | ephemeral X25519 public key | nonce | AES-256-GCM ciphertext, '
  'AAD = deployment id | envelope id. The private key exists only on the host.';
"""

DOWNGRADE_GUARD = r"""
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM platform.whatsapp_relay_routes WHERE enabled) THEN
    RAISE EXCEPTION 'switch the WhatsApp relay off for every deployment before downgrading'
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
END
$$;
"""

DOWNGRADE_SQL = r"""
DROP TABLE platform.whatsapp_relay_envelopes;
DROP TABLE platform.whatsapp_relay_routes;
"""


def upgrade() -> None:
    op.execute(UPGRADE_SQL)


def downgrade() -> None:
    op.execute(DOWNGRADE_GUARD)
    op.execute(DOWNGRADE_SQL)
