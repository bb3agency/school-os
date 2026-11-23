"""The edge agent's signed update channel, server side (ADR-0079; FR-TALLY-046, FR-TALLY-055..058).

``GET /api/v1/edge/tally/release`` relays the offered envelope (device-signed route, notify only
by default) and ``PUT /api/v1/tally/devices/{id}/auto-update`` switches automatic updates for one
PC (``tally.device.manage`` with step-up, audited). Keys are throwaway Ed25519 keys generated
here; the real private key exists only in the release pipeline's secrets.
"""

from __future__ import annotations

import base64
import json
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlalchemy import Engine, text

from app.tally import agent_auth, release

from .conftest import T

pytestmark = pytest.mark.db
KEY_ID = "rel-test-1"


@pytest.fixture(autouse=True)
def fresh_stores() -> Iterator[None]:
    agent_auth.get_agent_stores.cache_clear()
    release.offered.cache_clear()
    yield
    agent_auth.get_agent_stores.cache_clear()
    release.offered.cache_clear()


def _key() -> tuple[Ed25519PrivateKey, dict[str, str]]:
    key = Ed25519PrivateKey.generate()
    raw = key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw
    )
    return key, {KEY_ID: base64.b64encode(raw).decode()}


def _envelope(key: Ed25519PrivateKey, version: str = "0.2.0", **extra: Any) -> dict[str, str]:
    manifest = json.dumps(
        {
            "product": "schoolos-tally-agent",
            "version": version,
            "release": "2026.12.1",
            "msi_url": "https://downloads.synthetic.test/tally-agent/2026.12.1/"
            "schoolos-tally-agent-2026.12.1-x64.msi",
            "sha256": "0" * 64,
            "size": 1024,
            "released_at": "2026-12-01T05:00:00+00:00",
            **extra,
        }
    ).encode()
    return {
        "format": "sos-agent-release-v1",
        "key_id": KEY_ID,
        "manifest": base64.b64encode(manifest).decode(),
        "signature": base64.b64encode(key.sign(release.SIGNING_CONTEXT + manifest)).decode(),
    }


def _offer(monkeypatch: pytest.MonkeyPatch, envelope: Any, keys: dict[str, str]) -> None:
    monkeypatch.setattr(release, "offered", lambda: release.verify(envelope, keys))


def _if(version: int) -> dict[str, str]:
    return {"If-Match": f'W/"{version}"'}


def _scalar(admin: Engine, sql: str, **params: Any) -> Any:
    with admin.connect() as c:
        return c.execute(text(sql), params).scalar_one()


# --- pure ---------------------------------------------------------------------------------------


def test_FR_TALLY_046_only_an_envelope_signed_with_a_pinned_key_is_offered() -> None:
    key, keys = _key()
    good = _envelope(key)
    offered = release.verify(good, keys)
    assert offered is not None
    assert (offered.version, offered.release) == ("0.2.0", "2026.12.1")
    tampered = dict(good, manifest=_envelope(key, version="9.9.9")["manifest"])
    assert release.verify(tampered, keys) is None
    other, _ = _key()
    assert release.verify(_envelope(other), keys) is None  # wrong key
    assert release.verify(good, {}) is None  # no key pinned: nothing offered
    assert release.verify(_envelope(key, product="x"), keys) is None  # another product
    assert release.verify(None, keys) is None


def test_ADR_0079_the_server_and_agent_sign_the_same_bytes_and_ship_no_release() -> None:
    from sos_edge_agent import updates

    assert release.SIGNING_CONTEXT == updates.SIGNING_CONTEXT
    assert release.RELEASE_FORMAT == updates.RELEASE_FORMAT
    assert release.PRODUCT == updates.PRODUCT
    # The committed file offers a release only once a key is pinned and it verifies.
    envelope = release.load_envelope()
    if envelope is not None:
        assert release.offered() is not None, "agent_release.json does not verify"


def test_FR_TALLY_057_update_available_is_newer_only() -> None:
    key, keys = _key()
    offered = release.verify(_envelope(key), keys)
    assert offered is not None
    release.offered.cache_clear()
    import app.tally.release as module

    original = module.offered
    try:
        module.offered = lambda: offered  # type: ignore[assignment]
        assert module.update_available("0.1.0") == "0.2.0"
        assert module.update_available("0.2.0") is None
        assert module.update_available("0.3.0") is None  # never a downgrade
        assert module.update_available(None) is None
    finally:
        module.offered = original  # type: ignore[assignment]


# --- the agent route ------------------------------------------------------------------------------


def test_FR_TALLY_046_the_agent_gets_no_release_and_notify_only_by_default(
    api: Any, admin_engine: Engine
) -> None:
    school = T.fresh_school(admin_engine)
    agent = T.enrol(api, school)
    res = agent.call(api, "GET", "/api/v1/edge/tally/release")
    assert res.status_code == 200, res.text
    assert res.json() == {"release": None, "auto_update": False, "check_interval_hours": 24}
    # Unsigned or wrongly signed calls are refused like every agent route.
    forged = agent.call(api, "GET", "/api/v1/edge/tally/release", secret=b"x" * 32)
    assert forged.status_code == 401


def test_FR_TALLY_046_the_offered_envelope_is_relayed_unchanged(
    api: Any, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    key, keys = _key()
    envelope = _envelope(key)
    _offer(monkeypatch, envelope, keys)
    school = T.fresh_school(admin_engine)
    agent = T.enrol(api, school)
    res = agent.call(api, "GET", "/api/v1/edge/tally/release")
    assert res.status_code == 200, res.text
    assert res.json()["release"] == envelope
    owner = school.people["owner"]
    (device,) = api.call(owner, "GET", "/api/v1/tally/devices").json()
    assert (device["update_available"], device["auto_update"]) == ("0.2.0", False)


def test_FR_TALLY_046_a_bad_envelope_is_never_offered(
    api: Any, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    _key_unused, keys = _key()
    other, _ = _key()
    _offer(monkeypatch, _envelope(other), keys)
    school = T.fresh_school(admin_engine)
    agent = T.enrol(api, school)
    assert agent.call(api, "GET", "/api/v1/edge/tally/release").json()["release"] is None
    owner = school.people["owner"]
    assert api.call(owner, "GET", "/api/v1/tally/devices").json()[0]["update_available"] is None


# --- the switch -----------------------------------------------------------------------------------


def test_FR_TALLY_055_the_owner_switches_automatic_updates_with_step_up_and_audit(
    api: Any, admin_engine: Engine
) -> None:
    school = T.fresh_school(admin_engine)
    agent = T.enrol(api, school)
    owner = school.people["owner"]
    (device,) = api.call(owner, "GET", "/api/v1/tally/devices").json()
    path = f"/api/v1/tally/devices/{device['id']}/auto-update"
    stale = api.call(
        owner,
        "PUT",
        path,
        json={"auto_update": True},
        headers=_if(device["version"]),
        auth_age_s=301,
    )
    assert stale.status_code == 428
    wrong = api.call(owner, "PUT", path, json={"auto_update": True}, headers=_if(99))
    assert wrong.status_code == 412
    res = api.call(owner, "PUT", path, json={"auto_update": True}, headers=_if(device["version"]))
    assert res.status_code == 200, res.text
    out = res.json()
    assert out["auto_update"] is True
    assert res.headers["ETag"] == f'W/"{out["version"]}"'
    assert agent.call(api, "GET", "/api/v1/edge/tally/release").json()["auto_update"] is True
    assert (
        _scalar(
            admin_engine,
            "SELECT count(*) FROM audit.events WHERE tenant_id = :t "
            "AND action = 'tally.device.auto_update_changed' AND resource_id = :d",
            t=school.tenant_id,
            d=uuid.UUID(device["id"]),
        )
        == 1
    )
    # The same value again changes nothing and records nothing.
    same = api.call(owner, "PUT", path, json={"auto_update": True}, headers=_if(out["version"]))
    assert same.status_code == 200
    assert same.json()["version"] == out["version"]


def test_FR_TALLY_055_other_roles_are_refused_and_other_schools_get_404(
    api: Any, admin_engine: Engine, world: Any
) -> None:
    school = T.fresh_school(admin_engine)
    T.enrol(api, school)
    owner = school.people["owner"]
    (device,) = api.call(owner, "GET", "/api/v1/tally/devices").json()
    path = f"/api/v1/tally/devices/{device['id']}/auto-update"
    for role in ("accountant", "office_admin", "teacher"):
        who = school.people.get(role)
        if who is None:
            continue
        res = api.call(who, "PUT", path, json={"auto_update": True}, headers=_if(1))
        assert res.status_code == 403, (role, res.text)
    T.set_flag(admin_engine, world.b.tenant_id, enabled=True)
    b_owner = world.b.people["owner"]
    res = api.call(b_owner, "PUT", path, json={"auto_update": True}, headers=_if(1))
    assert res.status_code == 404
    assert api.call(owner, "GET", "/api/v1/tally/devices").json()[0]["auto_update"] is False
    bad = api.call(owner, "PUT", path, json={"auto_update": "yes"}, headers=_if(1))
    assert bad.status_code == 422


def test_FR_TALLY_055_a_revoked_agent_cannot_be_switched(api: Any, admin_engine: Engine) -> None:
    school = T.fresh_school(admin_engine)
    T.enrol(api, school)
    owner = school.people["owner"]
    (device,) = api.call(owner, "GET", "/api/v1/tally/devices").json()
    res = api.call(
        owner,
        "POST",
        f"/api/v1/tally/devices/{device['id']}/revoke",
        headers=_if(device["version"]),
    )
    assert res.status_code == 200, res.text
    out = api.call(
        owner,
        "PUT",
        f"/api/v1/tally/devices/{device['id']}/auto-update",
        json={"auto_update": True},
        headers=_if(res.json()["version"]),
    )
    assert out.status_code == 409
