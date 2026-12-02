"""Wave B1: the audit events of one bulk action in one statement (lead decision D110).

``audit.append_events(jsonb)`` writes the events of one bulk action in the order given, moving the
chain head with each, exactly as ``audit.record`` does one by one (NFR-PERF-038). A message to
2,500 families writes 2,500 audit events; as single statements that is 5,000 round trips while the
school's chain is locked and nobody else there can save anything.

SECURITY INVOKER: it runs with the caller's own grants and under RLS, so it can do nothing that the
caller's single INSERT and UPDATE statements cannot. The guards of 0046 (``events_append_guard``,
``chain_heads_advance_guard``) check every event and every step of the head as before, and the
hashes still come from the application (``app.audit.hashing``), never from the database.

Expand only (invariant 12): the previous release does not call it and works unchanged.

Revision ID: 0144_b1_sends
Revises: 0143_p1_findings
Create Date: 2026-12-02
"""

from __future__ import annotations

from alembic import op

revision = "0144_b1_sends"
down_revision = "0143_p1_findings"
branch_labels = None
depends_on = None

APPEND_EVENTS = """
    CREATE FUNCTION audit.append_events(p_events jsonb) RETURNS void
      LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp
      AS $$
      DECLARE
        v_event record;
      BEGIN
        FOR v_event IN
          SELECT e.*
            FROM jsonb_to_recordset(p_events) AS e(
              id uuid, tenant_id uuid, seq bigint, occurred_at timestamptz, actor_type text,
              actor_id uuid, action text, resource_type text, resource_id uuid, summary jsonb,
              request_id text, ip_hash text, prev_hash text, hash text)
           ORDER BY e.seq
        LOOP
          INSERT INTO audit.events (id, tenant_id, seq, occurred_at, actor_type, actor_id, action,
                                    resource_type, resource_id, summary, request_id, ip_hash,
                                    prev_hash, hash)
          VALUES (v_event.id, v_event.tenant_id, v_event.seq, v_event.occurred_at,
                  v_event.actor_type, v_event.actor_id, v_event.action, v_event.resource_type,
                  v_event.resource_id, v_event.summary, v_event.request_id,
                  decode(v_event.ip_hash, 'hex'), decode(v_event.prev_hash, 'hex'),
                  decode(v_event.hash, 'hex'));
          UPDATE audit.chain_heads
             SET last_seq = v_event.seq, last_hash = decode(v_event.hash, 'hex'),
                 updated_at = now()
           WHERE tenant_id = v_event.tenant_id;
        END LOOP;
      END
      $$
"""


def upgrade() -> None:
    op.execute(APPEND_EVENTS)
    op.execute("REVOKE ALL ON FUNCTION audit.append_events(jsonb) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION audit.append_events(jsonb) TO sos_app")


def downgrade() -> None:
    op.execute("DROP FUNCTION audit.append_events(jsonb)")
