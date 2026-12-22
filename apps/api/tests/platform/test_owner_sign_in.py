"""A new school's first owner and their sign-in (ADR-0080 decision 7; FR-ACC-072; FR-PLT-002).

The operator's "new school" makes the account; the one-time password is answered once and is in no
platform row, audit event, idempotency record or log. Once anybody of the school has signed in, no
operator can make another.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.identity import accounts
from app.identity.accounts import SYSTEM
from app.platform import tenant_audit, tenants

from .conftest import Api, MakeOperator, Operator, owner_subject, provision_payload

pytestmark = pytest.mark.db


@pytest.fixture
def body(make_plan: Callable[..., uuid.UUID]) -> dict[str, Any]:
    return provision_payload(make_plan())


def _provision(api: Api, owner: Operator, body: dict[str, Any], **kw: Any) -> dict[str, Any]:
    res = api.call("POST", "/tenants", owner, json=body, **kw)
    assert res.status_code == 201, res.text
    out: dict[str, Any] = res.json()
    return out


def _rows(admin: Engine, sql: str, **params: Any) -> list[str]:
    with admin.connect() as c:
        return [str(tuple(r)) for r in c.execute(text(sql), params)]


def test_FR_ACC_072_the_owners_password_is_answered_once_and_stored_nowhere(
    api: Api,
    owner: Operator,
    body: dict[str, Any],
    admin_engine: Engine,
    capsys: pytest.CaptureFixture[str],
) -> None:
    key = f"owner-slip-{uuid.uuid4().hex}"
    capsys.readouterr()
    out = _provision(api, owner, body, idem=key)
    given = out["owner_credential"]
    assert given["sign_in_name"] == f"synthetic.{body['code']}" or given["sign_in_name"].endswith(
        f".{body['code']}"
    )
    account = accounts.account_for_subject(owner_subject(admin_engine, out["tenant_id"]))
    assert account is not None
    assert (account.sign_in_name, account.has_password) == (given["sign_in_name"], False)
    # The same request again (a lost answer): the school, and no password.
    again = _provision(api, owner, body, idem=key)
    assert again["tenant_id"] == out["tenant_id"]
    assert again["owner_credential"] is None
    said = capsys.readouterr()
    kept = [
        *_rows(admin_engine, "SELECT * FROM platform.provisioning_runs"),
        *_rows(admin_engine, "SELECT summary FROM platform.audit_events"),
        *_rows(admin_engine, "SELECT summary FROM audit.events"),
        *_rows(admin_engine, "SELECT payload FROM ops.outbox"),
        said.out + said.err,
    ]
    assert not any(given["one_time_password"] in row for row in kept)
    (run,) = _rows(
        admin_engine,
        "SELECT owner_sign_in_name, owner_delivery, owner_subject FROM platform.provisioning_runs "
        "WHERE tenant_code = :c",
        c=body["code"],
    )
    assert run == "(None, None, None)", "cleared when the run completes"


def test_FR_ACC_072_a_taken_or_foreign_name_is_refused_before_the_school_exists(
    api: Api, owner: Operator, body: dict[str, Any], admin_engine: Engine
) -> None:
    mine = f"boss.{body['code']}"
    for name, status, code in (
        ("boss.another-school", 422, "validation_error"),
        (f"-.{body['code']}", 422, "validation_error"),
    ):
        refused = dict(body, owner=dict(body["owner"], sign_in_name=name))
        res = api.call("POST", "/tenants", owner, json=refused)
        assert (res.status_code, res.json()["code"]) == (status, code)
    accounts.create_account(realm="staff", display_name="X", sign_in_name=mine, actor=SYSTEM)
    res = api.call(
        "POST", "/tenants", owner, json=dict(body, owner=dict(body["owner"], sign_in_name=mine))
    )
    assert (res.status_code, res.json()["code"]) == (409, "sign_in_name_taken")
    found = _rows(admin_engine, "SELECT id FROM core.tenants WHERE code = :c", c=body["code"])
    assert found == []
    free = f"boss2.{body['code']}"
    out = _provision(api, owner, dict(body, owner=dict(body["owner"], sign_in_name=free)))
    assert out["owner_credential"]["sign_in_name"] == free


def test_FR_ACC_072_an_owner_of_another_school_keeps_their_sign_in(
    api: Api,
    owner: Operator,
    body: dict[str, Any],
    make_plan: Callable[..., uuid.UUID],
    admin_engine: Engine,
) -> None:
    first = _provision(api, owner, body)
    name = first["owner_credential"]["sign_in_name"]
    second = provision_payload(make_plan())
    second["owner"] = {"display_name": "The Same Owner", "existing_sign_in_name": name}
    # Their first password is still the operator's slip: not yet.
    res = api.call("POST", "/tenants", owner, json=second)
    assert (res.status_code, res.json()["code"]) == (409, "sign_in_not_set_up")
    with admin_engine.begin() as c:
        c.execute(text("UPDATE auth.credentials SET one_time = false, expires_at = NULL"))
    done = api.call("POST", "/tenants", owner, json=second)
    assert done.status_code == 201, done.text
    assert done.json()["owner_credential"] is None
    both = {owner_subject(admin_engine, t["tenant_id"]) for t in (first, done.json())}
    assert len(both) == 1
    unknown = provision_payload(make_plan())
    unknown["owner"] = {"display_name": "Nobody", "existing_sign_in_name": "nobody.nowhere"}
    res = api.call("POST", "/tenants", owner, json=unknown)
    assert (res.status_code, res.json()["code"]) == (404, "sign_in_not_found")


def test_FR_DDA_225_an_owner_who_is_not_ready_is_refused_before_the_school_exists(
    api: Api,
    owner: Operator,
    body: dict[str, Any],
    make_plan: Callable[..., uuid.UUID],
    admin_engine: Engine,
) -> None:
    """The refusal came after the school was registered: the code was used up, the school stayed
    "provisioning" with a subscription, and no other owner could be given for that code."""
    first = _provision(api, owner, body)
    name = first["owner_credential"]["sign_in_name"]
    second = provision_payload(make_plan())
    second["owner"] = {"display_name": "The Same Owner", "existing_sign_in_name": name}
    res = api.call("POST", "/tenants", owner, json=second)
    assert (res.status_code, res.json()["code"]) == (409, "sign_in_not_set_up")
    schools = _rows(admin_engine, "SELECT id FROM core.tenants WHERE code = :c", c=second["code"])
    assert schools == []
    second["owner"] = {
        "display_name": "Another Owner",
        "sign_in_name": f"other.{second['code']}",
    }
    out = _provision(api, owner, second)
    assert out["owner_credential"]["sign_in_name"] == f"other.{second['code']}"


def test_FR_ACC_072_a_lost_first_password_until_somebody_signs_in(
    api: Api,
    owner: Operator,
    make_operator: MakeOperator,
    body: dict[str, Any],
    admin_engine: Engine,
) -> None:
    out = _provision(api, owner, body)
    path = f"/tenants/{out['tenant_id']}/owner-password"
    viewer = make_operator("platform_viewer")
    assert api.call("POST", path, viewer).status_code == 403
    res = api.call("POST", path, owner)
    assert res.status_code == 200, res.text
    assert res.json()["sign_in_name"] == out["owner_credential"]["sign_in_name"]
    assert res.json()["one_time_password"] != out["owner_credential"]["one_time_password"]
    actions = _rows(
        admin_engine,
        "SELECT action FROM platform.audit_events WHERE subject_tenant_id = :t",
        t=out["tenant_id"],
    )
    assert "('tenant.owner_password_issued',)" in actions
    # A second person, or a first sign-in: from then on the school looks after itself.
    with admin_engine.begin() as c:
        c.execute(
            text(
                "UPDATE core.users SET last_login_at = now() WHERE id IN "
                "(SELECT user_id FROM core.memberships WHERE tenant_id = :t)"
            ),
            {"t": out["tenant_id"]},
        )
    late = api.call("POST", path, owner)
    assert (late.status_code, late.json()["code"]) == (409, "owner_signed_in")
    after = _rows(
        admin_engine,
        "SELECT action FROM platform.audit_events WHERE subject_tenant_id = :t",
        t=out["tenant_id"],
    )
    assert after.count("('tenant.owner_password_issued',)") == 1, "a refusal issues nothing"
    assert api.call("POST", f"/tenants/{uuid.uuid4()}/owner-password", owner).status_code == 404


def test_FR_ACC_072_a_failed_provisioning_leaves_no_account(
    api: Api,
    owner: Operator,
    body: dict[str, Any],
    admin_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(*_a: object, **_k: object) -> None:
        raise RuntimeError("synthetic failure after the account was made")

    name = f"Owner {uuid.uuid4().hex}"
    body["owner"]["display_name"] = name
    with monkeypatch.context() as m:
        m.setattr(tenant_audit, "enqueue_owner_invited", broken)
        assert api.call("POST", "/tenants", owner, json=body).status_code == 503
    made = "SELECT id FROM auth.accounts WHERE display_name = :n"
    assert _rows(admin_engine, made, n=name) == []
    assert _provision(api, owner, body)["owner_credential"]["one_time_password"]
    assert len(_rows(admin_engine, made, n=name)) == 1
    assert callable(tenants.renew_owner_password)
