"""The break-glass hand-over, from the operator console to a school page (ADR-0080 decision 11,
ADR-0030 D7.11; FR-ACC-086..091; SEC-021, SEC-029, T17).

Real keys, real tokens, real guards: the console signs, the school's host checks, and the session
that starts reaches exactly what the school approved. Replay, expiry, wrong school, wrong host,
wrong key, a stolen hand-over, a grant that ended in between and rotated keys each open nothing."""

from __future__ import annotations

import json
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any

import httpx
import jwt
import pytest
from fastapi.testclient import TestClient
from jwt.algorithms import ECAlgorithm
from pydantic import SecretStr
from sqlalchemy import Engine, text

from app.authz.kv import InMemoryKV, set_kv_store
from app.breakglass import service
from app.core.config import OPERATOR_AUDIENCE, DeploymentMode, get_settings
from app.core.db import platform_session, tenant_session
from app.core.errors import Conflict
from app.identity import accounts, support_access
from app.identity.accounts import SYSTEM
from app.identity.auth_keys import signing_keys
from app.identity.make_keys import key_set, new_signing_key, public_key_set, rotate
from app.identity.service_token import SERVICE_TOKEN_HEADER, issue_service_token

from .conftest import Campus, W, build_campus, make_operator_row, platform_audit, raise_request

pytestmark = pytest.mark.db
VERIFIER = "v" * 43
CHALLENGE = support_access.challenge_of(VERIFIER)
REDEEM = "/api/v1/auth/support/redeem"
SESSION = "/api/v1/breakglass/support-session"
JSON = dict[str, Any]


@dataclass
class Host:
    """One deployment as the BFF calls it."""

    client: TestClient

    def call(
        self,
        method: str,
        path: str,
        *,
        token: str | None = None,
        body: JSON | None = None,
        **h: str,
    ) -> httpx.Response:
        headers = {SERVICE_TOKEN_HEADER: issue_service_token()}
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        headers.update({k.replace("_", "-"): v for k, v in h.items()})
        res: httpx.Response = self.client.request(method, path, headers=headers, json=body)
        return res

    def redeem(self, assertion: str, verifier: str = VERIFIER) -> httpx.Response:
        return self.call("POST", REDEEM, body={"assertion": assertion, "verifier": verifier})


@pytest.fixture
def host(app_engine: Engine, platform_engine: Engine, auth_engine: Engine) -> Iterator[Host]:
    from app.main import create_app

    set_kv_store(InMemoryKV())
    with TestClient(create_app()) as client:
        yield Host(client)
    set_kv_store(None)


@dataclass
class Grant:
    operator: Any
    request_id: uuid.UUID
    grant_id: uuid.UUID
    campus: Campus


def new_operator(*roles: str) -> Any:
    account = accounts.create_account(
        realm="operator",
        display_name="Synthetic Operator",
        email=f"op.{uuid.uuid4().hex[:10]}@ops.example.test",
        actor=SYSTEM,
    )
    return make_operator_row(*(roles or ("support_agent",)), subject=account.subject)


@pytest.fixture
def grant(campus: Campus, api: Any) -> Grant:
    """An approved request of an operator with an account."""
    return approved(campus, api)


def approved(campus: Campus, api: Any, operator: Any = None) -> Grant:
    operator = operator or new_operator()
    request_id = raise_request(campus.tenant_id, operator, minutes=60)
    service.sync_school(campus.tenant_id)
    with tenant_session(campus.tenant_id) as s:
        grant_id: uuid.UUID = s.execute(
            text("SELECT id FROM ops.break_glass_grants WHERE platform_request_id = :r"),
            {"r": request_id},
        ).scalar_one()
    res = api.call(
        campus.person("owner"), "POST", f"/api/v1/breakglass/requests/{grant_id}/approve"
    )
    assert res.status_code == 200, res.text
    set_kv_store(InMemoryKV())
    return Grant(operator, request_id, grant_id, campus)


def console_token(subject: str, *, auth_age: int = 30) -> str:
    now = int(time.time())
    return signing_keys().sign(
        {
            "iss": get_settings().operator_issuer,
            "aud": OPERATOR_AUDIENCE,
            "sub": subject,
            "sid": str(uuid.uuid4()),
            "token_use": "access",
            "iat": now,
            "exp": now + 600,
            "auth_time": now - auth_age,
            "sos:mfa": True,
        }
    )


def ask(host: Host, grant: Grant, operator: Any = None, *, auth_age: int = 30) -> httpx.Response:
    who = operator or grant.operator
    return host.call(
        "POST",
        f"/api/v1/platform/break-glass-requests/{grant.request_id}/handover",
        token=console_token(who.subject, auth_age=auth_age),
        body={"challenge": CHALLENGE},
    )


def assertion_for(host: Host, grant: Grant) -> str:
    res = ask(host, grant)
    assert res.status_code == 200, res.text
    assert res.headers["Cache-Control"] == "no-store"
    value: str = res.json()["assertion"]
    return value


def refused(res: httpx.Response) -> None:
    assert res.status_code == 401, res.text
    assert res.json()["code"] == "support_handover_invalid"


def start(host: Host, grant: Grant, tokens: JSON) -> httpx.Response:
    return host.call(
        "POST",
        SESSION,
        token=tokens["access_token"],
        body={"platform_request_id": str(grant.request_id)},
        X_Active_Tenant=str(grant.campus.tenant_id),
    )


# --- the whole way ----------------------------------------------------------------------------


def test_FR_ACC_086_hand_over_starts_the_read_only_support_session(
    host: Host, grant: Grant, admin_engine: Engine
) -> None:
    asked = ask(host, grant).json()
    assert asked["redeem_url"] == f"{get_settings().app_origin}/support-sign-in"
    assert asked["expires_in_s"] == 60
    claims = jwt.decode(asked["assertion"], options={"verify_signature": False})
    assert claims == {
        "iss": "schoolos-control-plane",
        "aud": get_settings().app_origin,
        "sub": grant.operator.subject,
        "jti": claims["jti"],
        "iat": claims["iat"],
        "exp": claims["iat"] + 60,
        "request_id": str(grant.request_id),
        "tenant_id": str(grant.campus.tenant_id),
        "challenge": CHALLENGE,
    }

    res = host.redeem(asked["assertion"])
    assert res.status_code == 200, res.text
    tokens = res.json()
    assert tokens["request_id"] == str(grant.request_id)
    assert tokens["tenant_id"] == str(grant.campus.tenant_id)
    assert tokens["display_name"] == "SchoolOS support"  # never the operator's name or address
    started = start(host, grant, tokens)
    assert started.status_code == 200, started.text

    # The same reach as before: reads, no writes, no console.
    token = tokens["access_token"]
    tenant = str(grant.campus.tenant_id)
    assert host.call("GET", "/api/v1/me", token=token, X_Active_Tenant=tenant).status_code == 200
    write = host.call(
        "POST",
        "/api/v1/classes",
        token=token,
        body={"code": "ZZ", "display_en": "Z"},
        X_Active_Tenant=tenant,
    )
    assert write.status_code == 403
    assert host.call("GET", "/api/v1/platform/me", token=token).status_code == 401
    assert host.call("GET", "/api/v1/me/security", token=token).status_code == 401

    # Both chains know, with ids only.
    assert "breakglass.session_started" in platform_audit(admin_engine, grant.request_id)
    assert "breakglass.handover_issued" in platform_audit(admin_engine, grant.request_id)
    events = W.audit_events(admin_engine, grant.campus.tenant_id, "breakglass.session_started")
    assert events[-1]["summary"]["platform_request_id"] == str(grant.request_id)
    with admin_engine.connect() as c:
        stored: Any = c.execute(
            text("SELECT summary::text FROM platform.audit_events WHERE resource_id = :r"),
            {"r": grant.request_id},
        ).scalars()
        assert all(asked["assertion"] not in s and CHALLENGE not in s for s in stored)


def test_FR_ACC_086_the_list_offers_the_address_only_to_who_asked(host: Host, grant: Grant) -> None:
    other = new_operator()

    def open_url(operator: Any) -> str | None:
        res = host.call(
            "GET",
            f"/api/v1/platform/break-glass-requests?tenant_id={grant.campus.tenant_id}",
            token=console_token(operator.subject),
        )
        rows = {r["id"]: r for r in res.json()["data"]}
        value: str | None = rows[str(grant.request_id)]["open_url"]
        return value

    assert open_url(grant.operator) == (
        f"{get_settings().app_origin}/bff/auth/support/start"
        f"?request={grant.request_id}&tenant={grant.campus.tenant_id}"
    )
    assert open_url(other) is None


# --- who may ask ------------------------------------------------------------------------------


def test_FR_ACC_086_only_the_operator_who_asked_after_a_fresh_step_up(
    host: Host, grant: Grant, campus: Campus
) -> None:
    stale = ask(host, grant, auth_age=301)
    assert (stale.status_code, stale.json()["code"]) == (428, "step_up_required")
    assert ask(host, grant, new_operator()).status_code == 404
    assert ask(host, grant, new_operator("platform_owner")).status_code == 404
    assert ask(host, grant, new_operator("billing_admin")).status_code == 403
    waiting = Grant(
        grant.operator, raise_request(campus.tenant_id, grant.operator), uuid.uuid4(), campus
    )
    res = ask(host, waiting)
    assert (res.status_code, res.json()["code"]) == (409, "breakglass_grant_inactive")
    bad = host.call(
        "POST",
        f"/api/v1/platform/break-glass-requests/{grant.request_id}/handover",
        token=console_token(grant.operator.subject),
        body={"challenge": "short"},
    )
    assert bad.status_code == 422


# --- what opens nothing -----------------------------------------------------------------------


def test_FR_ACC_087_a_hand_over_works_once_also_at_the_same_moment(
    host: Host, grant: Grant
) -> None:
    assertion = assertion_for(host, grant)
    answers: list[int] = []
    gate = threading.Barrier(4)

    def go() -> None:
        gate.wait()
        answers.append(host.redeem(assertion).status_code)

    threads = [threading.Thread(target=go) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(answers) == [200, 401, 401, 401]
    refused(host.redeem(assertion))


def test_FR_ACC_087_a_copied_hand_over_opens_nothing_in_another_browser(
    host: Host, grant: Grant
) -> None:
    assertion = assertion_for(host, grant)
    refused(host.redeem(assertion, "w" * 43))
    # And the thief did not use it up for the operator.
    assert host.redeem(assertion).status_code == 200


def forge(claims: JSON | None = None, headers: JSON | None = None, key: Any = None) -> str:
    """An assertion signed with the local key (or ``key``), with anything changed."""
    now = int(time.time())
    keys = support_access.assertion_keys()
    assert keys is not None
    assert keys.signer is not None
    kid, private = keys.signer
    base = {
        "iss": "schoolos-control-plane",
        "aud": get_settings().app_origin,
        "sub": str(uuid.uuid4()),
        "jti": str(uuid.uuid4()),
        "iat": now,
        "exp": now + 60,
        "request_id": str(uuid.uuid4()),
        "tenant_id": str(uuid.uuid4()),
        "challenge": CHALLENGE,
        **(claims or {}),
    }
    return jwt.encode(
        {k: v for k, v in base.items() if v is not None},
        key or private,
        algorithm="ES256",
        headers={"kid": kid, "typ": "sos-support+jwt", **(headers or {})},
    )


def test_FR_ACC_087_expired_wrong_host_wrong_key_and_malformed_are_one_answer(
    host: Host, grant: Grant
) -> None:
    now = int(time.time())
    mine = {"sub": grant.operator.subject}
    other_key = ECAlgorithm.from_jwk(new_signing_key())
    cases = {
        "right": forge(mine),
        "expired": forge({**mine, "iat": now - 70, "exp": now - 10}),
        "lives too long": forge({**mine, "exp": now + 61}),
        "from the future": forge({**mine, "iat": now + 30, "exp": now + 60}),
        "another host": forge({**mine, "aud": "https://office.other.example"}),
        "two hosts": forge({**mine, "aud": [get_settings().app_origin]}),
        "another issuer": forge({**mine, "iss": "someone"}),
        "another key": forge(mine, key=other_key),
        "an unknown key id": forge(mine, {"kid": "nobody"}),
        "an access token's type": forge(mine, {"typ": "at+jwt"}),
        "no challenge": forge({**mine, "challenge": None}),
        "no operator": forge({"sub": "someone"}),
        "an operator without an account": forge(),
        "a console token": console_token(grant.operator.subject),
        "junk": "x.y.z",
    }
    for name, token in cases.items():
        res = host.redeem(token)
        if name == "right":
            assert res.status_code == 200, res.text
        else:
            refused(res)
    # The route exists for the web server only.
    assert (
        host.client.post(REDEEM, json={"assertion": "x", "verifier": VERIFIER}).status_code == 404
    )


def test_FR_ACC_088_wrong_school_and_no_grant_open_nothing(
    host: Host, grant: Grant, api: Any, admin_engine: Engine
) -> None:
    """Right signature, right operator, but another school or request than the grant's: the session
    that starts reaches no school. Two open grants do not mix either."""
    second = approved(build_campus(admin_engine), api, grant.operator)
    for claims in (
        {"tenant_id": str(uuid.uuid4()), "request_id": str(grant.request_id)},
        {"tenant_id": str(second.campus.tenant_id), "request_id": str(grant.request_id)},
        {"tenant_id": str(grant.campus.tenant_id), "request_id": str(uuid.uuid4())},
    ):
        tokens = host.redeem(forge({"sub": grant.operator.subject, **claims})).json()
        assert start(
            host, Grant(**{**vars(grant), "request_id": uuid.UUID(claims["request_id"])}), tokens
        ).status_code in (403, 404), claims
    tokens = host.redeem(assertion_for(host, grant)).json()
    elsewhere = host.call(
        "GET",
        "/api/v1/me",
        token=tokens["access_token"],
        X_Active_Tenant=str(second.campus.tenant_id),
    )
    assert (elsewhere.status_code, elsewhere.json()["code"]) == (403, "breakglass_only")


def test_FR_ACC_088_a_grant_that_ended_in_between_opens_nothing(
    host: Host, grant: Grant, api: Any
) -> None:
    assertion = assertion_for(host, grant)
    revoke = api.call(
        grant.campus.person("owner"), "POST", f"/api/v1/breakglass/grants/{grant.grant_id}/revoke"
    )
    assert revoke.status_code == 200, revoke.text
    set_kv_store(InMemoryKV())
    tokens = host.redeem(assertion).json()
    assert start(host, grant, tokens).status_code == 403
    res = ask(host, grant)
    assert (res.status_code, res.json()["code"]) == (409, "breakglass_grant_inactive")


def test_FR_ACC_090_an_operator_switched_off_gets_nothing_and_loses_open_sessions(
    host: Host, grant: Grant
) -> None:
    tokens = host.redeem(assertion_for(host, grant)).json()
    assert start(host, grant, tokens).status_code == 200
    late = assertion_for(host, grant)
    accounts.delete_account(uuid.UUID(grant.operator.subject), actor=SYSTEM)
    refused(host.redeem(late))
    res = start(host, grant, tokens)
    assert (res.status_code, res.json()["code"]) == (401, "session_ended")
    again = host.call(
        "POST", "/api/v1/auth/refresh", body={"refresh_token": tokens["refresh_token"]}
    )
    assert again.status_code == 401


# --- the session ------------------------------------------------------------------------------


def test_FR_ACC_090_refresh_rotates_reuse_ends_and_sign_out_ends(
    host: Host, grant: Grant, admin_engine: Engine
) -> None:
    first = host.redeem(assertion_for(host, grant)).json()

    def refresh(token: str) -> httpx.Response:
        return host.call("POST", "/api/v1/auth/refresh", body={"refresh_token": token})

    second = refresh(first["refresh_token"]).json()
    assert second["refresh_token"] != first["refresh_token"]
    assert start(host, grant, second).status_code == 200
    third = refresh(second["refresh_token"]).json()
    refused_copy = refresh(first["refresh_token"])  # two generations old: somebody's copy
    assert (refused_copy.status_code, refused_copy.json()["code"]) == (401, "session_ended")
    assert refresh(third["refresh_token"]).status_code == 401
    assert start(host, grant, third).json()["code"] == "session_ended"

    again = host.redeem(assertion_for(host, grant)).json()
    out = host.call("POST", "/api/v1/auth/revoke", body={"refresh_token": again["refresh_token"]})
    assert out.status_code == 204
    assert start(host, grant, again).json()["code"] == "session_ended"
    with admin_engine.connect() as c:
        row = c.execute(
            text(
                "SELECT count(*) AS n, max(expires_at - created_at) AS longest "
                "FROM auth.support_sessions WHERE request_id = :r"
            ),
            {"r": grant.request_id},
        ).one()
    assert row.n == 2
    assert row.longest.total_seconds() <= 8 * 3600


def test_FR_ACC_091_a_step_up_is_a_new_hand_over_and_replaces_the_session(
    host: Host, grant: Grant
) -> None:
    old = host.redeem(assertion_for(host, grant)).json()
    new = host.redeem(assertion_for(host, grant)).json()
    assert start(host, grant, new).status_code == 200
    assert start(host, grant, old).json()["code"] == "session_ended"
    assert (
        host.call(
            "POST", "/api/v1/auth/step-up", token=new["access_token"], body={"password": "x" * 12}
        ).status_code
        == 401
    )


# --- keys, and a school's own host ------------------------------------------------------------


@pytest.fixture
def settings_as(monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """This process as another deployment: its own name, mode and keys."""
    real = get_settings()

    def use(**changes: Any) -> None:
        changed = real.model_copy(update=changes)
        monkeypatch.setattr(support_access, "get_settings", lambda: changed)

    return use


def test_FR_ACC_089_rotated_keys_old_ones_until_dropped(
    host: Host, grant: Grant, settings_as: Callable[..., None]
) -> None:
    ring = key_set([new_signing_key()])
    settings_as(support_assertion_keys=SecretStr(ring))
    before = assertion_for(host, grant)
    name = "SOS_SUPPORT_ASSERTION_KEYS"
    rotated = rotate(name, rotate(name, ring, "add"), "use")
    settings_as(support_assertion_keys=SecretStr(rotated))
    assert host.redeem(before).status_code == 200, "the old key is still accepted"
    old = forge(
        {"sub": grant.operator.subject},
        {"kid": json.loads(ring)["keys"][0]["kid"]},
        ECAlgorithm.from_jwk(json.loads(ring)["keys"][0]),
    )
    after = assertion_for(host, grant)
    assert jwt.get_unverified_header(after)["kid"] != jwt.get_unverified_header(before)["kid"]
    settings_as(support_assertion_keys=SecretStr(rotate(name, rotated, "drop")))
    refused(host.redeem(old))
    assert host.redeem(after).status_code == 200


def test_FR_ACC_089_a_dedicated_host_checks_with_public_keys_only(
    host: Host, grant: Grant, settings_as: Callable[..., None], admin_engine: Engine
) -> None:
    """The school's own server: another name, no operator accounts, public keys. It starts the same
    session for its own school, and for no other."""
    tenant = grant.campus.tenant_id
    with platform_session() as s:
        s.execute(
            text(
                "UPDATE platform.deployments SET mode = 'dedicated', hostname = :h, "
                "heartbeat_key_id = 'k1', heartbeat_key_ciphertext = '\\x00' WHERE tenant_id = :t"
            ),
            {"h": "office.synthetic.example", "t": tenant},
        )
    private = key_set([new_signing_key()])
    settings_as(support_assertion_keys=SecretStr(private))
    asked = ask(host, grant).json()
    assert asked["redeem_url"] == "https://office.synthetic.example/support-sign-in"
    refused(host.redeem(asked["assertion"]))  # for the school's host, not for this one

    at_school: JSON = {
        "deployment_mode": DeploymentMode.DEDICATED,
        "dedicated_tenant_id": str(tenant),
        "email_app_url": "https://office.synthetic.example/",
        # As deploy/dedicated/compose.yaml: the control plane's name, whatever the host is called.
        "auth_operator_issuer": get_settings().operator_issuer,
        "support_assertion_keys": SecretStr(public_key_set(private)),
    }
    settings_as(**{**at_school, "dedicated_tenant_id": str(uuid.uuid4())})
    refused(host.redeem(asked["assertion"]))
    settings_as(**at_school)
    with pytest.raises(Conflict):
        support_access.sign_assertion(
            subject="x", request_id=tenant, tenant_id=tenant, host="https://x", challenge=CHALLENGE
        )
    # The host has no row for the operator and needs none.
    accounts.delete_account(uuid.UUID(grant.operator.subject), actor=SYSTEM)
    tokens = host.redeem(asked["assertion"])
    assert tokens.status_code == 200, tokens.text
    assert start(host, grant, tokens.json()).status_code == 200
    events = W.audit_events(admin_engine, tenant, "breakglass.session_started")
    assert len(events) == 1


def test_FR_ACC_089_without_keys_break_glass_is_off(
    host: Host, grant: Grant, monkeypatch: pytest.MonkeyPatch
) -> None:
    assertion = assertion_for(host, grant)
    monkeypatch.setattr(support_access, "assertion_keys", lambda: None)
    assert host.redeem(assertion).status_code == 404
    res = ask(host, grant)
    assert (res.status_code, res.json()["code"]) == (409, "support_handover_off")
