"""WhatsApp relay for dedicated-tier schools: the control plane side (FP-12; ADR-0070;
FR-MSG-089..110; SEC-053). Synthetic data only.

Meta's deliveries for a dedicated school arrive at ``/api/v1/webhooks/meta-relay/{route}``
(Meta's signature with the app secret), are sealed to the host's public key and stored only
sealed; the host pulls them with a signed request (heartbeat key, relay direction labels,
timestamp and nonce) and acknowledges what it stored. Expired envelopes are deleted unread.
"""

from __future__ import annotations

import datetime as dt
import json
import time
import uuid
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from sqlalchemy import text

from app.core import config as core_config
from app.core import sealed
from app.core.db import platform_session
from app.identity.service_token import InMemoryReplayStore
from app.platform import fleet
from app.platform import whatsapp_relay as relay
from app.platform import whatsapp_relay_client as client
from app.platform.whatsapp_relay_schemas import RelayPullOut

from . import relay_support
from .conftest import Api, Operator, provision_payload

pytestmark = pytest.mark.db
R = relay_support


@pytest.fixture(autouse=True)
def _server(monkeypatch: pytest.MonkeyPatch, api: Api) -> None:
    R.server_on(monkeypatch)
    stores = fleet.FleetStores(InMemoryReplayStore(), InMemoryReplayStore())
    api.client.app.dependency_overrides[relay.get_relay_stores] = lambda: stores  # type: ignore[attr-defined]


@pytest.fixture
def host(api: Api, owner: Operator, make_plan: Callable[..., uuid.UUID]) -> R.Host:
    body = provision_payload(make_plan(tier="dedicated"), tier="dedicated", owner=None)
    res = api.call("POST", "/tenants", owner, json=body)
    assert res.status_code == 201, res.text
    return R.host_from_provisioning(res.json())


def _activate(api: Api, owner: Operator, host: R.Host, waba_id: str) -> dict[str, Any]:
    res = api.call(
        "POST", f"/deployments/{host.deployment_id}/whatsapp-relay:activate", owner,
        json={"waba_id": waba_id},
    )  # fmt: skip
    assert res.status_code == 200, res.text
    out: dict[str, Any] = res.json()
    host.route_key = str(out["callback_url"]).rsplit("/", 1)[-1]
    return out


def _pull(api: Api, host: R.Host, ack: list[uuid.UUID] | None = None) -> client.PullResult:
    result = client.pull_once(host.settings(), ack or [], client=api.client)
    assert result is not None
    return result


def _audit(action: str, resource_id: uuid.UUID) -> list[dict[str, Any]]:
    with platform_session() as s:
        return [
            dict(r._mapping)
            for r in s.execute(
                text(
                    "SELECT action, summary FROM platform.audit_events "
                    "WHERE action = :a AND resource_id = :r"
                ),
                {"a": action, "r": resource_id},
            )
        ]


# --- operator --------------------------------------------------------------------------------


def test_FR_MSG_094_operator_switches_the_relay_on_and_off(
    api: Api, owner: Operator, host: R.Host
) -> None:
    path = f"/deployments/{host.deployment_id}/whatsapp-relay"
    off = api.call("GET", path, owner)
    assert off.status_code == 200, off.text
    assert off.json()["enabled"] is False
    waba_id = R.waba()
    out = _activate(api, owner, host, waba_id)
    assert out["enabled"] is True
    assert out["waba_id"] == waba_id
    assert out["callback_url"].endswith(f"/api/v1/webhooks/meta-relay/{host.route_key}")
    assert out["host_key_fingerprint"] is None
    assert _audit("deployment.whatsapp_relay_activated", host.deployment_id)
    # Step-up is required to switch it (platform.fleet.manage).
    stale = api.call("POST", f"{path}:deactivate", owner, fresh=False)
    assert stale.status_code == 428
    gone = api.call("POST", f"{path}:deactivate", owner)
    assert gone.status_code == 200, gone.text
    assert gone.json()["enabled"] is False
    assert _audit("deployment.whatsapp_relay_deactivated", host.deployment_id)
    # On again: the same route key (the WABA's callback override stays valid).
    again = _activate(api, owner, host, waba_id)
    assert again["callback_url"] == out["callback_url"]


def test_FR_MSG_094_a_waba_routes_to_one_deployment_and_only_dedicated_ones(
    api: Api, owner: Operator, host: R.Host, make_plan: Callable[..., uuid.UUID]
) -> None:
    waba_id = R.waba()
    _activate(api, owner, host, waba_id)
    other = api.call(
        "POST", "/tenants", owner,
        json=provision_payload(make_plan(tier="dedicated"), tier="dedicated", owner=None),
    )  # fmt: skip
    assert other.status_code == 201
    taken = api.call(
        "POST", f"/deployments/{other.json()['deployment_id']}/whatsapp-relay:activate", owner,
        json={"waba_id": waba_id},
    )  # fmt: skip
    assert (taken.status_code, taken.json()["code"]) == (409, "waba_in_use")
    shared = api.call("POST", "/tenants", owner, json=provision_payload(make_plan()))
    assert shared.status_code == 201, shared.text
    with platform_session() as s:
        shared_dep: uuid.UUID = s.execute(
            text("SELECT id FROM platform.deployments WHERE tenant_id = :t"),
            {"t": shared.json()["tenant_id"]},
        ).scalar_one()
    refused = api.call(
        "POST", f"/deployments/{shared_dep}/whatsapp-relay:activate", owner,
        json={"waba_id": R.waba()},
    )  # fmt: skip
    assert (refused.status_code, refused.json()["code"]) == (409, "not_dedicated")
    bad = api.call(
        "POST", f"/deployments/{host.deployment_id}/whatsapp-relay:activate", owner,
        json={"waba_id": "12ab"},
    )  # fmt: skip
    assert bad.status_code == 422


# --- receive ---------------------------------------------------------------------------------


def test_FR_MSG_093_a_delivery_is_stored_only_sealed_to_the_host(
    api: Api, owner: Operator, host: R.Host
) -> None:
    waba_id = R.waba()
    _activate(api, owner, host, waba_id)
    first = _pull(api, host)  # registers the host's public key
    assert first.envelopes == ()
    body = R.meta_body(waba_id, wamid="wamid.SYNTHSEALED01")
    res = R.post_meta(api.client, host.route_key, body)
    assert res.status_code == 200, res.text
    rows = R.envelope_rows(host.deployment_id)
    assert len(rows) == 1
    stored = bytes(rows[0]["sealed"])
    for clear in (waba_id.encode(), b"919000000000", b"wamid.SYNTHSEALED01", b"statuses"):
        assert clear not in stored
    assert rows[0]["key_fp"] == sealed.fingerprint(sealed.public_key_of(host.private))
    assert rows[0]["expires_at"] - rows[0]["received_at"] == dt.timedelta(hours=72)
    opened = sealed.open_sealed(
        host.private, stored, relay.envelope_aad(host.deployment_id, rows[0]["id"])
    )
    assert opened == body
    # The route screen shows counts and the fingerprint, never content.
    view = api.call("GET", f"/deployments/{host.deployment_id}/whatsapp-relay", owner).json()
    assert view["pending"] == 1
    assert view["host_key_fingerprint"] == sealed.display_fingerprint(rows[0]["key_fp"])
    assert "statuses" not in json.dumps(view)


def test_SEC_053_signature_route_and_switch_are_checked_before_anything_is_stored(
    api: Api, owner: Operator, host: R.Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    waba_id = R.waba()
    _activate(api, owner, host, waba_id)
    body = R.meta_body(waba_id)
    # No host key registered yet: nothing could be sealed -> 404.
    assert R.post_meta(api.client, host.route_key, body).status_code == 404
    _pull(api, host)
    wrong = R.meta_signature(body, b"not-the-app-secret")
    assert R.post_meta(api.client, host.route_key, body, signature=wrong).status_code == 401
    assert R.post_meta(api.client, host.route_key, body, signature="").status_code == 401
    tampered = body.replace(b"delivered", b"read")
    sig = R.meta_signature(body)
    assert R.post_meta(api.client, host.route_key, tampered, signature=sig).status_code == 401
    assert R.post_meta(api.client, "x" * 30, body).status_code == 404
    assert R.envelope_rows(host.deployment_id) == []
    R.server_on(monkeypatch, enabled=False)
    assert R.post_meta(api.client, host.route_key, body).status_code == 404
    R.server_on(monkeypatch)
    assert R.post_meta(api.client, host.route_key, body).status_code == 200
    assert len(R.envelope_rows(host.deployment_id)) == 1


def test_FR_MSG_092_replays_and_foreign_entries_are_not_forwarded(
    api: Api, owner: Operator, host: R.Host
) -> None:
    waba_id = R.waba()
    _activate(api, owner, host, waba_id)
    _pull(api, host)
    body = R.meta_body(waba_id)
    for _ in range(3):
        assert R.post_meta(api.client, host.route_key, body).status_code == 200
    assert len(R.envelope_rows(host.deployment_id)) == 1
    # Another WABA's events on this school's URL never reach its host.
    foreign = R.meta_body(R.waba())
    assert R.post_meta(api.client, host.route_key, foreign).status_code == 200
    assert len(R.envelope_rows(host.deployment_id)) == 1
    # A mixed delivery keeps only the route's entries.
    mixed = json.loads(R.meta_body(waba_id))
    mixed["entry"].append(json.loads(foreign)["entry"][0])
    raw = json.dumps(mixed).encode()
    assert R.post_meta(api.client, host.route_key, raw).status_code == 200
    rows = R.envelope_rows(host.deployment_id)
    assert len(rows) == 2
    opened = json.loads(
        sealed.open_sealed(
            host.private, bytes(rows[1]["sealed"]),
            relay.envelope_aad(host.deployment_id, rows[1]["id"]),
        )
    )  # fmt: skip
    assert [e["id"] for e in opened["entry"]] == [waba_id]


def test_FR_MSG_092_a_full_backlog_answers_503_so_meta_retries(
    api: Api, owner: Operator, host: R.Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    waba_id = R.waba()
    _activate(api, owner, host, waba_id)
    _pull(api, host)
    assert R.post_meta(api.client, host.route_key, R.meta_body(waba_id)).status_code == 200
    cfg = dict(relay.relay_cfg(), max_pending=1)
    monkeypatch.setattr(relay, "relay_cfg", lambda: cfg)
    body = R.meta_body(waba_id)
    assert R.post_meta(api.client, host.route_key, body).status_code == 503
    monkeypatch.setattr(relay, "relay_cfg", lambda: dict(cfg, max_pending=10))
    # The refused body was released from the replay check: Meta's retry is stored.
    assert R.post_meta(api.client, host.route_key, body).status_code == 200
    assert len(R.envelope_rows(host.deployment_id)) == 2


# --- pull ------------------------------------------------------------------------------------


def test_FR_MSG_097_the_host_opens_what_it_pulls_and_acknowledged_envelopes_are_deleted(
    api: Api, owner: Operator, host: R.Host
) -> None:
    waba_id = R.waba()
    _activate(api, owner, host, waba_id)
    _pull(api, host)
    bodies = [R.meta_body(waba_id) for _ in range(3)]
    for body in bodies:
        assert R.post_meta(api.client, host.route_key, body).status_code == 200
    got = _pull(api, host)
    assert [e.body for e in got.envelopes] == bodies
    again = _pull(api, host)  # nothing acknowledged yet: handed out again
    assert len(again.envelopes) == 3
    done = _pull(api, host, [e.id for e in got.envelopes])
    assert done.acknowledged == 3
    assert done.envelopes == ()
    assert R.envelope_rows(host.deployment_id) == []
    stored: list[bytes] = []
    for body in bodies[:2]:
        R.post_meta(api.client, host.route_key, body.replace(b"1763200000", b"1763200001"))
    totals = client.pull_and_store(stored.append, settings=host.settings(), client=api.client)
    assert totals["stored"] == 2
    assert len(stored) == 2
    assert R.envelope_rows(host.deployment_id) == []


def _raw_pull(api: Api, host: R.Host, **change: Any) -> httpx.Response:
    headers, body, _ = client.build_request(host.settings())
    if "body" in change:
        body = change["body"]
    headers.update(change.get("headers", {}))
    res: httpx.Response = api.client.post(R.PULL_URL, content=body, headers=headers)
    return res


def _digit_shaped_private_key() -> str:
    """A private key whose stored hex fingerprint the redactor reads as a phone or Aadhaar
    number (about 0.8% of keys; found deterministically from a fixed seed)."""
    import random

    from app.core.redaction import redact

    rng = random.Random(53)
    while True:
        private = rng.randbytes(32)
        fp = sealed.fingerprint(sealed.public_key_of(private))
        if redact(fp) != fp:
            return sealed.b64encode(private)


def test_NFR_SEC_013_a_digit_shaped_key_fingerprint_registers_and_is_audited(
    api: Api, owner: Operator, host: R.Host
) -> None:
    """Regression: the hex fingerprint went into the audit summary as is, and a key whose
    groups looked like an Aadhaar or mobile number failed the summary check with a 500
    (``error_type ValidationError``), so the pull tests failed about once in 40 runs."""
    _activate(api, owner, host, R.waba())
    host.private_b64 = _digit_shaped_private_key()
    res = _raw_pull(api, host)
    assert res.status_code == 200, res.text
    stored = sealed.fingerprint(sealed.public_key_of(host.private))
    shown = sealed.display_fingerprint(stored)
    assert res.json()["key_fingerprint"] == shown
    assert not any(c.isdigit() for c in shown)
    events = _audit("deployment.whatsapp_relay_key_registered", host.deployment_id)
    assert [e["summary"]["key_fingerprint"] for e in events] == [shown]
    view = api.call("GET", f"/deployments/{host.deployment_id}/whatsapp-relay", owner).json()
    assert view["host_key_fingerprint"] == shown


def test_SEC_053_pull_signature_clock_nonce_and_identity_are_checked(
    api: Api, owner: Operator, host: R.Host, make_plan: Callable[..., uuid.UUID]
) -> None:
    _activate(api, owner, host, R.waba())
    headers, body, _ = client.build_request(host.settings())
    assert api.client.post(R.PULL_URL, content=body, headers=headers).status_code == 200
    # The same nonce again is a replay.
    replay = api.client.post(R.PULL_URL, content=body, headers=headers)
    assert (replay.status_code, replay.json()["code"]) == (409, "replay")
    # A heartbeat-labelled signature (``req``) is not a pull signature.
    headers, body, _ = client.build_request(host.settings())
    ts = headers[fleet.HEADER_TIMESTAMP]
    key = sealed.b64decode(host.key_b64)
    req = fleet.sign_v2(key, fleet.REQUEST, ts, body)
    assert _raw_pull(api, host, headers={fleet.HEADER_SIGNATURE_V2: req}).status_code == 401
    assert _raw_pull(api, host, headers={fleet.HEADER_SIGNATURE_V2: ""}).status_code == 401
    old = str(int(time.time()) - 3600)
    assert _raw_pull(api, host, headers={fleet.HEADER_TIMESTAMP: old}).status_code == 401
    # Wrong host: another deployment's key cannot pull for this one, and a body naming another
    # deployment fails even with the right key.
    other = api.call(
        "POST", "/tenants", owner,
        json=provision_payload(make_plan(tier="dedicated"), tier="dedicated", owner=None),
    )  # fmt: skip
    intruder = R.host_from_provisioning(other.json())
    h2, b2, _ = client.build_request(intruder.settings())
    h2[fleet.HEADER_DEPLOYMENT] = str(host.deployment_id)
    assert api.client.post(R.PULL_URL, content=b2, headers=h2).status_code == 401
    mixed = intruder.settings(deployment_id=str(host.deployment_id))
    h3, b3, _ = client.build_request(
        mixed.model_copy(
            update={"heartbeat_key_id": host.key_id, "heartbeat_key": host.settings().heartbeat_key}
        )
    )
    assert api.client.post(R.PULL_URL, content=b3, headers=h3).status_code == 401  # tenant id
    # FR-PLT-107, FR-PLT-109: an unknown field of a newer host is ignored when the host signed
    # it; added after signing (the raw body changed), the pull is refused.
    h4, b4, _ = client.build_request(host.settings())
    newer = json.loads(b4)
    newer["extra"] = 1
    raw = json.dumps(newer).encode()
    assert api.client.post(R.PULL_URL, content=raw, headers=h4).status_code == 401
    h4[fleet.HEADER_SIGNATURE_V2] = fleet.sign_v2(key, "rlq", h4[fleet.HEADER_TIMESTAMP], raw)
    assert api.client.post(R.PULL_URL, content=raw, headers=h4).status_code == 200


def test_FR_MSG_095_pull_answers_404_while_the_relay_is_off(
    api: Api, owner: Operator, host: R.Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    res = _raw_pull(api, host)
    assert (res.status_code, res.json()["code"]) == (404, "whatsapp_relay_off")
    _activate(api, owner, host, R.waba())
    assert _raw_pull(api, host).status_code == 200
    R.server_on(monkeypatch, enabled=False)
    assert _raw_pull(api, host).status_code == 404


def test_SEC_053_the_host_refuses_an_answer_that_is_not_signed_for_its_nonce(
    api: Api, owner: Operator, host: R.Host
) -> None:
    _activate(api, owner, host, R.waba())
    settings = host.settings()
    headers, body, nonce = client.build_request(settings)
    res = api.client.post(R.PULL_URL, content=body, headers=headers)
    assert res.status_code == 200
    answer = client.verify_answer(settings, res.headers, res.content, request_nonce=nonce)
    assert isinstance(answer, RelayPullOut)
    with pytest.raises(client.RelayAnswerRejected, match="nonce_mismatch"):
        client.verify_answer(settings, res.headers, res.content, request_nonce=uuid.uuid4())
    forged = res.content.replace(b'"more":false', b'"more":true')
    with pytest.raises(client.RelayAnswerRejected, match="bad_signature"):
        client.verify_answer(settings, res.headers, forged, request_nonce=nonce)
    unsigned = {k: v for k, v in res.headers.items() if k.lower() != "x-sos-signature-v2"}
    with pytest.raises(client.RelayAnswerRejected, match="unsigned"):
        client.verify_answer(settings, unsigned, res.content, request_nonce=nonce)
    with pytest.raises(client.RelayAnswerRejected, match="stale"):
        client.verify_answer(
            settings, res.headers, res.content, request_nonce=nonce, now=time.time() + 3600
        )


def test_FR_MSG_096_a_new_host_key_discards_envelopes_sealed_to_the_old_one(
    api: Api, owner: Operator, host: R.Host
) -> None:
    waba_id = R.waba()
    _activate(api, owner, host, waba_id)
    _pull(api, host)
    assert R.post_meta(api.client, host.route_key, R.meta_body(waba_id)).status_code == 200
    host.private_b64 = R.new_private_b64()
    result = _pull(api, host)
    assert result.envelopes == ()
    assert R.envelope_rows(host.deployment_id) == []
    events = _audit("deployment.whatsapp_relay_key_registered", host.deployment_id)
    assert len(events) == 2
    assert any(e["summary"]["discarded"] == 1 for e in events)


def test_FR_MSG_100_expired_envelopes_are_deleted_unread(
    api: Api, owner: Operator, host: R.Host
) -> None:
    waba_id = R.waba()
    _activate(api, owner, host, waba_id)
    _pull(api, host)
    R.post_meta(api.client, host.route_key, R.meta_body(waba_id))
    R.post_meta(api.client, host.route_key, R.meta_body(waba_id))
    rows = R.envelope_rows(host.deployment_id)
    with platform_session() as s:
        s.execute(
            text(
                "UPDATE platform.whatsapp_relay_envelopes SET received_at = now() - interval "
                "'80 hours', expires_at = now() - interval '8 hours' WHERE id = :i"
            ),
            {"i": rows[0]["id"]},
        )
    # Expired envelopes are not handed out, and the purge deletes them.
    assert len(_pull(api, host).envelopes) == 1
    assert relay.purge_expired() >= 1
    assert [r["id"] for r in R.envelope_rows(host.deployment_id)] == [rows[1]["id"]]


def test_FR_MSG_095_switching_off_deletes_what_waits(
    api: Api, owner: Operator, host: R.Host
) -> None:
    waba_id = R.waba()
    _activate(api, owner, host, waba_id)
    _pull(api, host)
    R.post_meta(api.client, host.route_key, R.meta_body(waba_id))
    res = api.call("POST", f"/deployments/{host.deployment_id}/whatsapp-relay:deactivate", owner)
    assert res.status_code == 200
    assert R.envelope_rows(host.deployment_id) == []
    events = _audit("deployment.whatsapp_relay_deactivated", host.deployment_id)
    assert events[0]["summary"]["purged"] == 1
    assert R.post_meta(api.client, host.route_key, R.meta_body(waba_id)).status_code == 404


def test_FR_MSG_091_meta_challenge_for_the_callback_override(
    api: Api, owner: Operator, host: R.Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    from pydantic import SecretStr

    from app.public import guards

    token = "synthetic-relay-verify-token-0123456789"
    base = core_config.get_settings()
    monkeypatch.setattr(
        guards,
        "get_settings",
        lambda: base.model_copy(update={"meta_webhook_verify_token": SecretStr(token)}),
    )
    _activate(api, owner, host, R.waba())
    query = {"hub.mode": "subscribe", "hub.verify_token": token, "hub.challenge": "c123"}
    ok = api.client.get(R.WEBHOOK + host.route_key, params=query)
    assert (ok.status_code, ok.text) == (200, "c123")
    bad = api.client.get(
        R.WEBHOOK + host.route_key, params=dict(query, **{"hub.verify_token": "x"})
    )
    assert bad.status_code == 403
    assert api.client.get(R.WEBHOOK + "y" * 30, params=query).status_code == 404
