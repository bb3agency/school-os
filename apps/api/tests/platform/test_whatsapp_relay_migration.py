"""Migration 0127_whatsapp_relay upgrades and downgrades cleanly (invariant 12; ADR-0070).

Runs on a separate, freshly bootstrapped database so the shared test database is untouched.
The downgrade refuses while any relay route is switched on (pending sealed deliveries would be
lost without the operator choosing it).
"""

from __future__ import annotations

import uuid
from collections.abc import Callable

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

pytestmark = pytest.mark.db

DB = "schoolos_migration_0123"
TABLES = {"whatsapp_relay_routes", "whatsapp_relay_envelopes"}
ENVELOPE = (
    "INSERT INTO platform.whatsapp_relay_envelopes (id, route_id, deployment_id, key_fp, "
    "body_sha256, sealed, expires_at) SELECT :i, id, deployment_id, 'aaaa-bbbb-cccc-dddd', "
    "repeat('a', 64), :sealed, now() + make_interval(days => :days) "
    "FROM platform.whatsapp_relay_routes"
)


def _tables(url: str) -> set[str]:
    engine = create_engine(url)
    with engine.connect() as c:
        found: set[str] = set(
            c.execute(
                text(
                    "SELECT tablename FROM pg_tables "
                    "WHERE schemaname = 'platform' AND tablename LIKE 'whatsapp_relay_%'"
                )
            ).scalars()
        )
    engine.dispose()
    return found


def _enabled_route(url: str) -> None:
    """Rows written as sos_platform, the only role that writes the control plane."""
    engine = create_engine(url)
    op, dep, tenant = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    with engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO platform.operators (id, idp_subject, email, display_name, status, "
                "mfa_enrolled) VALUES (:i, :s, :e, 'Synthetic Operator', 'active', true)"
            ),
            {"i": op, "s": f"op-{op}", "e": f"op-{op.hex[:10]}@example.test"},
        )
        c.execute(
            text(
                "INSERT INTO platform.deployments (id, tenant_id, tenant_code, school_name, mode, "
                "tenant_status, status, heartbeat_key_id, heartbeat_key_ciphertext) VALUES "
                "(:i, :t, 'relay-migration', 'Synthetic School', 'dedicated', 'active', "
                "'healthy', 'hb-1', :k)"
            ),
            {"i": dep, "t": tenant, "k": b"\x01" * 16},
        )
        c.execute(
            text(
                "INSERT INTO platform.whatsapp_relay_routes (id, deployment_id, tenant_id, "
                "route_key, waba_id, enabled, created_by) VALUES (:i, :d, :t, :r, '700000001', "
                "true, :o)"
            ),
            {"i": uuid.uuid4(), "d": dep, "t": tenant, "r": "r" * 32, "o": op},
        )
    # A stored envelope must look sealed (version byte 1) and expire within 7 days.
    for sealed, days in ((b"x" * 80, 1), (b"\x01" + b"x" * 80, 8)):
        with pytest.raises(DBAPIError, match="whatsapp_relay_envelopes"), engine.begin() as c:
            c.execute(text(ENVELOPE), {"i": uuid.uuid4(), "sealed": sealed, "days": days})
    with engine.begin() as c:
        c.execute(text(ENVELOPE), {"i": uuid.uuid4(), "sealed": b"\x01" + b"x" * 80, "days": 1})
    engine.dispose()


def _switch_off(url: str) -> None:  # as sos_platform
    engine = create_engine(url)
    with engine.begin() as c:
        c.execute(text("UPDATE platform.whatsapp_relay_routes SET enabled = false"))
    engine.dispose()


def test_ADR_0070_upgrade_downgrade_upgrade(
    test_database: object, make_alembic_config: Callable[[str], Config]
) -> None:
    url = test_database.create_fresh(DB)  # type: ignore[attr-defined]
    cfg = make_alembic_config(url)
    command.upgrade(cfg, "0127_whatsapp_relay")
    assert _tables(url) == TABLES
    writer = test_database.url_for("sos_platform", "test-platform-pw", DB)  # type: ignore[attr-defined]
    _enabled_route(writer)
    with pytest.raises(DBAPIError, match="switch the WhatsApp relay off"):
        command.downgrade(cfg, "0122_ptm_pack")
    _switch_off(writer)
    command.downgrade(cfg, "0122_ptm_pack")
    assert _tables(url) == set()
    command.upgrade(cfg, "0127_whatsapp_relay")
    assert _tables(url) == TABLES
