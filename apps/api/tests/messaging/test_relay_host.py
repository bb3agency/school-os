"""A dedicated host's WhatsApp through the signed relay (FP-12; ADR-0070; FR-MSG-089..110).

End to end on one database (it plays the control plane and the host): Meta posts a delivery
status for the school's WABA to the relay route, the relay stores it sealed, the host pulls it
with its heartbeat key, opens it with its relay key and stores it in the school's own inbox,
and the inbox sweep applies it to the message. Also: the host's settings and switches, and the
WABA callback override given to Meta when the school connects. Synthetic data only.
"""

from __future__ import annotations

import json
import sys
import time
import uuid
from typing import Any

import pytest
from pydantic import SecretStr, ValidationError
from sqlalchemy import Engine
from tests.platform import relay_support

from app.core import sealed
from app.core.config import DeploymentMode, Environment, KeyWrapperKind, Settings
from app.core.crypto import LocalDevKeyWrapper
from app.core.db import tenant_session
from app.messaging import relay_sync, runtime, service
from app.messaging.providers.fake import STATE
from app.platform import fleet
from app.platform import whatsapp_relay_client as client

pytestmark = pytest.mark.db
M = sys.modules["sos_test_messaging_support"]
R = relay_support
TODAY = "2026-11-15"


def _sent_alert(world: Any, api: Any) -> tuple[uuid.UUID, str, str]:
    _, waba = M.connect(world.a)
    student, guardian, mobile = M.guardian(world.a)
    assert M.opt_in(api, world.person("office_staff"), guardian, "attendance").status_code == 201
    with tenant_session(world.a.tenant_id) as db:
        queued = service.queue_message(
            db,
            purpose="absence_alert",
            guardian_id=guardian,
            student_id=student,
            source_type="attendance_day",
            source_id=uuid.uuid4(),
            dedupe_key=TODAY,
            variables={
                "school_name": "Synthetic Model School",
                "child_first_name": "Synthetica",
                "date": TODAY,
            },
        )
    assert queued is not None
    assert service.deliver(world.a.tenant_id, queued.message_id) == "sent"
    sent = next(s for s in reversed(STATE.sent) if s["to"] == "91" + mobile)
    return queued.message_id, waba, sent["id"]


def test_FR_MSG_099_a_relayed_delivery_status_updates_the_message(
    world: Any, api: Any, admin_engine: Engine, fake_state: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    R.server_on(monkeypatch)
    message_id, waba, wamid = _sent_alert(world, api)
    wrapper = LocalDevKeyWrapper(
        Settings(
            env=Environment.CI,
            key_wrapper=KeyWrapperKind.LOCAL_DEV,
            local_dev_master_key=SecretStr("synthetic-ci-relay-master-key-0123456789"),
        )
    )
    overrides = api.client.app.dependency_overrides
    monkeypatch.setitem(overrides, fleet.get_fleet_key_wrapper, lambda: wrapper)
    host = R.activate(R.make_host(wrapper), waba)
    settings = host.settings()
    # The host's first pull registers its public key; the relay can seal from then on.
    assert client.pull_once(settings, client=api.client) is not None
    payload = M.status(waba, wamid, "delivered", ts=int(time.time()))
    body = json.dumps(payload).encode()
    res = R.post_meta(api.client, host.route_key, body)
    assert res.status_code == 200, res.text
    # Nothing readable reached the platform schema.
    rows = R.envelope_rows(host.deployment_id)
    assert len(rows) == 1
    assert wamid.encode() not in bytes(rows[0]["sealed"])
    assert waba.encode() not in bytes(rows[0]["sealed"])
    totals = client.pull_and_store(service.ingest_meta_body, settings=settings, client=api.client)
    assert totals["stored"] == 1, totals
    assert R.envelope_rows(host.deployment_id) == []  # acknowledged and deleted
    service.process_inbox(world.a.tenant_id)
    row = M.rows(
        admin_engine, "SELECT status, delivered_at FROM msg.messages WHERE id = :i", i=message_id
    )[0]
    assert row["status"] == "delivered"
    assert row["delivered_at"] is not None
    # The same delivery pulled again (Meta retried after a lost answer) changes nothing.
    assert service.ingest_meta_body(body) == 0


def test_FR_MSG_099_a_host_stores_only_its_own_schools_events(
    world: Any, api: Any, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The opened body goes through the same routing as the shared webhook: an entry whose
    WABA is not a live handle on this deployment is dropped."""
    unknown = M.status("9" + M.digits(14), "wamid.SYNTHX", "delivered")
    assert service.ingest_meta_body(json.dumps(unknown).encode()) == 0


def test_FR_MSG_091_connecting_on_a_relay_host_subscribes_with_the_callback_override(
    world: Any, api: Any, fake_state: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    callback = "https://relay.example.test/api/v1/webhooks/meta-relay/" + "r" * 32
    patched = {
        "deployment_mode": DeploymentMode.DEDICATED,
        "whatsapp_relay_enabled": True,
        "whatsapp_relay_callback_url": callback,
        "meta_webhook_verify_token": SecretStr("synthetic-relay-verify-token-0123456789"),
    }
    base = runtime.settings()
    monkeypatch.setattr(service, "messaging_settings", lambda: base.model_copy(update=patched))
    assert service.relay_callback() == (callback, "synthetic-relay-verify-token-0123456789")
    M.disconnect(world.b)
    _, waba = M.connect(world.b)
    assert STATE.overrides[waba] == callback
    monkeypatch.setattr(service, "messaging_settings", lambda: base)
    assert service.relay_callback() is None


# --- settings and switches (no database needed, kept with the feature) -----------------------


def _host_settings(**extra: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "env": Environment.CI,
        "deployment_mode": DeploymentMode.DEDICATED,
        "messaging_enabled": True,
        "whatsapp_relay_enabled": True,
        "control_plane_url": "https://control.example.test",
        "deployment_id": str(uuid.uuid4()),
        "dedicated_tenant_id": str(uuid.uuid4()),
        "heartbeat_key_id": "hb-synthetic",
        "heartbeat_key": SecretStr(sealed.b64encode(b"k" * 32)),
        "whatsapp_relay_private_key": SecretStr(sealed.b64encode(sealed.generate_private_key())),
        "whatsapp_relay_callback_url": "https://relay.example.test/api/v1/webhooks/meta-relay/"
        + "r" * 32,
        "meta_webhook_verify_token": SecretStr("synthetic-relay-verify-token-0123456789"),
    }
    values.update(extra)
    return values


def test_FR_MSG_090_relay_settings_guards() -> None:
    ok = Settings(**_host_settings())
    assert service.available(ok)
    assert relay_sync.relay_host(ok)
    assert relay_sync.beat_schedule(ok) == {
        "messaging-relay-pull": {"task": "messaging.relay_pull", "schedule": 30.0}
    }
    # Messaging on a dedicated host needs the relay (D24 kept otherwise).
    with pytest.raises(ValidationError, match="needs SOS_WHATSAPP_RELAY_ENABLED"):
        Settings(**_host_settings(whatsapp_relay_enabled=False))
    # The Meta app secret never goes to a dedicated host.
    with pytest.raises(ValidationError, match="never set on a dedicated host"):
        Settings(**_host_settings(meta_app_secret=SecretStr("x" * 32)))
    with pytest.raises(ValidationError, match="SOS_WHATSAPP_RELAY_PRIVATE_KEY"):
        Settings(**_host_settings(whatsapp_relay_private_key=None))
    with pytest.raises(ValidationError, match="32 bytes"):
        Settings(**_host_settings(whatsapp_relay_private_key=SecretStr("c2hvcnQ")))
    with pytest.raises(ValidationError, match="SOS_WHATSAPP_RELAY_CALLBACK_URL must be"):
        Settings(**_host_settings(whatsapp_relay_callback_url="https://relay.example.test/x"))
    with pytest.raises(ValidationError, match="SOS_HEARTBEAT_KEY"):
        Settings(**_host_settings(heartbeat_key=None))
    # The relay host is dedicated only; the relay server is shared only.
    with pytest.raises(ValidationError, match="dedicated hosts only"):
        Settings(**_host_settings(deployment_mode=DeploymentMode.SHARED, messaging_enabled=False))
    with pytest.raises(ValidationError, match="shared tier only"):
        Settings(**_host_settings(whatsapp_relay_server_enabled=True))
    shared = Settings(env=Environment.CI, whatsapp_relay_server_enabled=True)
    assert shared.whatsapp_relay_server_enabled
    assert relay_sync.beat_schedule(shared) == {}
    assert not relay_sync.relay_host(shared)


def test_FR_MSG_090_relay_settings_in_production() -> None:
    prod = {
        "env": Environment.PROD,
        "messaging_provider_mode": "live",
        "whatsapp_relay_callback_url": "http://localhost/api/v1/webhooks/meta-relay/" + "r" * 32,
    }
    with pytest.raises(ValidationError, match="public https"):
        Settings(**_host_settings(**prod))
