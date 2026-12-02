"""Operators and platform roles with accounts of their own, the first operator, emergency
break-glass (FR-PLT-028, FR-ACC-080..083, SEC-029; ADR-0080)."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.core.config import DeploymentMode, get_settings
from app.core.db import platform_session
from app.identity import accounts, bootstrap_operator, recover_operator
from app.identity.accounts import SYSTEM
from app.platform import operators
from app.platform import repository as repo

from .conftest import Api, MakeOperator, Operator, provision_payload

pytestmark = pytest.mark.db


def test_FR_PLT_028_invite_assign_roles_and_deactivate(
    api: Api, owner: Operator, make_operator: MakeOperator, email_on: None
) -> None:
    body = {
        "email": f"new-{uuid.uuid4().hex[:6]}@example.test",
        "display_name": "Synthetic New Operator",
        "roles": ["support_agent"],
    }
    invited = api.call("POST", "/operators", owner, json=body)
    assert invited.status_code == 201, invited.text
    op_id = invited.json()["id"]
    assert (invited.json()["status"], invited.json()["roles"]) == ("invited", ["support_agent"])
    roles = api.call(
        "PUT",
        f"/operators/{op_id}/roles",
        owner,
        json={"roles": ["billing_admin", "platform_viewer"]},
    )
    assert roles.json()["roles"] == ["billing_admin", "platform_viewer"]
    own = api.call(
        "PUT", f"/operators/{owner.id}/roles", owner, json={"roles": ["platform_viewer"]}
    )
    assert (own.status_code, own.json()["code"]) == (409, "own_roles")
    gone = api.call("POST", f"/operators/{op_id}/deactivate", owner)
    assert gone.json()["status"] == "deactivated"
    # The shared test database can hold more than one page of operators in a full run: follow
    # the cursor so the deactivated operator is found wherever its UUIDv7 id sorts.
    listed: list[str] = []
    cursor: str | None = None
    while True:
        query = "/operators?limit=200" + (f"&cursor={cursor}" if cursor else "")
        page = api.call("GET", query, owner).json()
        listed += [o["id"] for o in page["data"]]
        cursor = page.get("next_cursor")
        if not cursor:
            break
    assert op_id in listed
    stale = api.call("POST", "/operators", owner, json=body, fresh=False)
    assert stale.status_code == 428


def test_FR_PLT_028_last_platform_owner_cannot_be_removed(
    make_operator: MakeOperator, monkeypatch: pytest.MonkeyPatch
) -> None:
    only, admin = make_operator("platform_owner"), make_operator("platform_owner")
    monkeypatch.setattr(repo, "active_owner_ids", lambda _s, lock=False: [only.id])
    from app.core.errors import Conflict

    with pytest.raises(Conflict, match="owner"):
        operators.set_roles(admin.actor, only.id, ["platform_viewer"])
    with pytest.raises(Conflict, match="owner"):
        operators.deactivate(admin.actor, only.id)


# --- accounts of their own (ADR-0080) -----------------------------------------------------------


def _subject(operator_id: str) -> uuid.UUID:
    with platform_session() as s:
        value: Any = s.execute(
            text("SELECT idp_subject FROM platform.operators WHERE id = :i"), {"i": operator_id}
        ).scalar_one()
    return uuid.UUID(value)


def _links(admin: Engine, account_id: uuid.UUID) -> list[tuple[str, str, bool]]:
    with admin.connect() as c:
        rows = c.execute(
            text(
                "SELECT purpose, delivery, used_at IS NULL AS live FROM auth.links "
                "WHERE account_id = :a ORDER BY created_at"
            ),
            {"a": account_id},
        )
        return [(r.purpose, r.delivery, r.live) for r in rows]


def _invite(api: Api, owner: Operator, **changes: Any) -> Any:
    body = {
        "email": f"new-{uuid.uuid4().hex[:10]}@example.test",
        "display_name": "Synthetic New Operator",
        "roles": ["support_agent"],
        **changes,
    }
    return api.call("POST", "/operators", owner, json=body)


def test_FR_ACC_081_an_invited_operator_gets_an_account_and_a_set_up_link(
    api: Api, owner: Operator, email_on: None, admin_engine: Engine
) -> None:
    invited = _invite(api, owner)
    assert invited.status_code == 201, invited.text
    account = accounts.get_account(_subject(invited.json()["id"]))
    assert account is not None
    assert (account.realm, account.email, account.has_password) == (
        "operator",
        invited.json()["email"],
        False,
    )
    assert _links(admin_engine, account.id) == [("setup", "queued", True)]
    assert "token" not in invited.text
    assert "idp_subject" not in invited.text
    # No id is ever typed: the old field is refused.
    assert _invite(api, owner, idp_subject="sub-1").status_code == 422
    # The address is taken, and a refused invitation leaves no account behind.
    twice = _invite(api, owner, email=invited.json()["email"])
    assert (twice.status_code, twice.json()["code"]) == (409, "email_taken")


def test_FR_ACC_081_without_email_nobody_is_added(
    api: Api, owner: Operator, admin_engine: Engine
) -> None:
    email = f"none-{uuid.uuid4().hex[:8]}@example.test"
    res = _invite(api, owner, email=email)
    assert (res.status_code, res.json()["code"]) == (409, "email_disabled")
    with admin_engine.connect() as c:
        found = c.execute(text("SELECT count(*) FROM auth.accounts WHERE email = :e"), {"e": email})
        assert found.scalar_one() == 0


def _session(account_id: uuid.UUID) -> None:
    from app.core.db import auth_session
    from app.identity import auth_repository as auth_repo

    with auth_session() as s:
        auth_repo.add_session(s, account_id, mfa=True, hours=1, moment=auth_repo.now())


def test_FR_ACC_082_changed_roles_end_sessions_and_deactivating_deletes_the_account(
    api: Api, owner: Operator, email_on: None
) -> None:
    op_id = _invite(api, owner).json()["id"]
    account_id = _subject(op_id)

    def sessions() -> int | None:
        found = accounts.get_account(account_id)
        return found.open_sessions if found is not None else None

    _session(account_id)
    same = api.call("PUT", f"/operators/{op_id}/roles", owner, json={"roles": ["support_agent"]})
    assert (same.status_code, sessions()) == (200, 1)
    changed = api.call(
        "PUT", f"/operators/{op_id}/roles", owner, json={"roles": ["platform_viewer"]}
    )
    assert (changed.status_code, sessions()) == (200, 0)
    _session(account_id)
    assert api.call("POST", f"/operators/{op_id}/deactivate", owner).status_code == 200
    assert accounts.get_account(account_id) is None
    # Coming back is a new account, never the old password.
    email = next(
        o["email"]
        for o in api.call("GET", "/operators?limit=200", owner).json()["data"]
        if o["id"] == op_id
    )
    back = _invite(api, owner, email=email)
    assert (back.status_code, back.json()["id"]) == (201, op_id)
    assert _subject(op_id) != account_id


def test_FR_ACC_083_a_colleague_gets_a_link_to_their_own_address(
    api: Api, owner: Operator, email_on: None, admin_engine: Engine, make_operator: MakeOperator
) -> None:
    op_id = _invite(api, owner).json()["id"]
    account_id = _subject(op_id)
    again = api.call("POST", f"/operators/{op_id}/send-link", owner)
    assert (again.status_code, again.json()["purpose"]) == (200, "setup")
    assert [live for _, _, live in _links(admin_engine, account_id)] == [False, True]
    with platform_session() as s:
        s.execute(
            text(
                "UPDATE platform.operators SET status = 'active', mfa_enrolled = true WHERE id = :i"
            ),
            {"i": op_id},
        )
    reset = api.call("POST", f"/operators/{op_id}/send-link", owner)
    assert reset.json()["purpose"] == "reset"
    assert _links(admin_engine, account_id)[-1] == ("reset", "queued", True)
    own = api.call("POST", f"/operators/{owner.id}/send-link", owner)
    assert (own.status_code, own.json()["code"]) == (409, "own_account")
    assert api.call("POST", f"/operators/{op_id}/send-link", owner, fresh=False).status_code == 428
    for role in ("platform_engineer", "support_agent"):
        res = api.call("POST", f"/operators/{op_id}/send-link", make_operator(role))
        assert res.status_code == 403


def _bootstrap(email: str) -> int:
    return bootstrap_operator.main(["--email", email, "--name", "Synthetic Founder"])


def test_FR_ACC_080_a_schools_own_server_has_no_operators(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    here = get_settings().model_copy(update={"deployment_mode": DeploymentMode.DEDICATED})
    monkeypatch.setattr(operators, "get_settings", lambda: here)
    assert _bootstrap("founder@example.test") == 1
    assert recover_operator.main(["--email", "founder@example.test"]) == 1
    assert capsys.readouterr().err.count("dedicated_host") == 2


def test_FR_ACC_080_the_first_owner_gets_one_link_and_then_never_again(
    platform_engine: object,
    auth_engine: object,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The shared test database has owners already: only those of this test count here."""
    email = f"founder-{uuid.uuid4().hex[:8]}@example.test"
    real = operators._owners_with_a_password
    monkeypatch.setattr(operators, "_owners_with_a_password", lambda _s: 0)
    assert _bootstrap(email) == 0
    first = capsys.readouterr()
    assert first.out.count("/set-password#token=") == 1
    assert "token" not in first.err
    with platform_session() as s:
        row = s.execute(
            text("SELECT id, status, idp_subject FROM platform.operators WHERE email = :e"),
            {"e": email},
        ).one()
        role = s.execute(
            text("SELECT role_key, granted_by FROM platform.operator_roles WHERE operator_id = :i"),
            {"i": row.id},
        ).one()
    assert (row.status, tuple(role)) == ("invited", ("platform_owner", None))

    assert _bootstrap(email) == 0  # not used yet: a new link, the old one is dead
    second = capsys.readouterr().out
    assert second != first.out
    assert _bootstrap("someone") == 2
    assert "refused" in capsys.readouterr().err

    # They chose a password: from now on nobody can make a link, not even for another address.
    from app.core.db import auth_session
    from app.identity import auth_repository as auth_repo
    from app.identity.hashing import hash_password

    with auth_session() as s:
        auth_repo.set_credential(s, uuid.UUID(row.idp_subject), hash_password("velvet-tractor-41x"))
    monkeypatch.setattr(operators, "_owners_with_a_password", real)
    for address in (email, f"other-{uuid.uuid4().hex[:8]}@example.test"):
        assert _bootstrap(address) == 1
        refused = capsys.readouterr()
        assert "owner_exists" in refused.err
        assert "token" not in refused.out + refused.err
    accounts.delete_account(uuid.UUID(row.idp_subject), actor=SYSTEM)
    with platform_session() as s:  # leave no owner with a password for other tests
        s.execute(
            text(
                "UPDATE platform.operators SET status = 'deactivated', deactivated_at = now() "
                "WHERE id = :i"
            ),
            {"i": row.id},
        )


def test_SEC_029_emergency_breakglass_needs_two_different_operators(
    api: Api, make_operator: MakeOperator, owner: Operator, make_plan: Callable[..., uuid.UUID]
) -> None:
    agent = make_operator("support_agent")
    first, second = make_operator("platform_owner"), make_operator("platform_owner")
    tid = api.call("POST", "/tenants", owner, json=provision_payload(make_plan())).json()[
        "tenant_id"
    ]
    req = api.call(
        "POST",
        "/break-glass-requests",
        agent,
        json={
            "tenant_id": tid,
            "reason_code": "security_incident",
            "reason": "Suspected account takeover under investigation",
            "scope": {},  # the whole school (DL-10: only section_id/class_id narrow)
            "duration_minutes": 60,
            "emergency": True,
        },
    )
    assert req.status_code == 201, req.text
    rid = req.json()["id"]
    assert (
        api.call("POST", f"/break-glass-requests/{rid}/emergency-confirm", agent).status_code == 403
    )
    one = api.call("POST", f"/break-glass-requests/{rid}/emergency-confirm", first)
    assert one.json()["status"] == "requested"
    same = api.call("POST", f"/break-glass-requests/{rid}/emergency-confirm", first)
    assert (same.status_code, same.json()["code"]) == (409, "same_operator")
    two = api.call("POST", f"/break-glass-requests/{rid}/emergency-confirm", second)
    assert two.json()["status"] == "approved"
    # Filter by school: the unfiltered list is shared by every test using this database and
    # pages at 50, so a long run can push this request off the first page.
    listed = api.call(
        "GET", "/break-glass-requests", make_operator("platform_viewer"), params={"tenant_id": tid}
    ).json()["data"]
    assert [r["id"] for r in listed] == [rid]
    too_long = api.call(
        "POST",
        "/break-glass-requests",
        agent,
        json={
            "tenant_id": tid,
            "reason_code": "support_request",
            "reason": "Needs a long window here",
            "scope": {},
            "duration_minutes": 481,
        },
    )
    assert too_long.status_code == 422


def test_DL_10_breakglass_scope_must_really_narrow_the_grant(
    api: Api, make_operator: MakeOperator, owner: Operator, make_plan: Callable[..., uuid.UUID]
) -> None:
    """Only ``section_id`` and ``class_id`` narrow a grant (they become membership scopes);
    any other key would read as narrow on the approval screen but grant the whole school, so
    it is refused (422). An empty scope is the whole school, said as such."""
    agent = make_operator("support_agent")
    tid = api.call("POST", "/tenants", owner, json=provision_payload(make_plan())).json()[
        "tenant_id"
    ]

    def ask(scope: dict[str, object]) -> Any:
        return api.call(
            "POST",
            "/break-glass-requests",
            agent,
            json={
                "tenant_id": tid,
                "reason_code": "support_request",
                "reason": "The school asked for help with an import that failed",
                "scope": scope,
                "duration_minutes": 60,
            },
        )

    wide_scopes: tuple[dict[str, object], ...] = (
        {"student_id": str(uuid.uuid4())},
        {"import_batch_id": str(uuid.uuid4())},
        {"document_id": str(uuid.uuid4())},
        {"access": "read"},
        {"area": "imports"},
        {"section_id": "not-a-uuid"},
        {"section_id": str(uuid.uuid4()), "student_id": str(uuid.uuid4())},
    )
    for wide in wide_scopes:
        res = ask(wide)
        assert res.status_code == 422, (wide, res.text)
    whole = ask({})
    assert whole.status_code == 201, whole.text
    assert whole.json()["scope"] == {}
    section = str(uuid.uuid4())
    narrow = ask({"section_id": section})
    assert narrow.status_code == 201, narrow.text
    assert narrow.json()["scope"] == {"section_id": section}
