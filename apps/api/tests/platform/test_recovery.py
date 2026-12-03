"""Somebody is locked out: two different operators help (ADR-0080 decision 8, ADR-0030 D7.7;
FR-ACC-084, FR-ACC-085, FR-ACC-092..094; SEC-029). Synthetic schools and people only."""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.authz.kv import InMemoryKV, set_kv_store
from app.core.config import DeploymentMode, get_settings
from app.core.db import platform_session
from app.identity import (
    accounts,
    auth_delivery,
    owner_access,
    recover_operator,
    recover_owner,
)
from app.identity.accounts import SYSTEM, AccountInfo
from app.platform import tenant_audit
from app.tenancy import service as tenancy

from .conftest import Api, MakeOperator, Operator, letters, provision_payload

pytestmark = pytest.mark.db
PASSWORD = "velvet-tractor-monsoon-41"


@pytest.fixture(autouse=True)
def kv() -> Iterator[None]:
    set_kv_store(InMemoryKV())
    yield
    set_kv_store(None)


def account(
    *, realm: Any = "staff", password: bool = True, two_step: bool = True, name: str = "Owner"
) -> AccountInfo:
    """An account that signs in with a password and an authenticator."""
    from app.core.db import auth_session
    from app.core.ids import new_id
    from app.identity import auth_repository as repo
    from app.identity.auth_models import Authenticator
    from app.identity.hashing import hash_password

    tag = letters(10)
    made = accounts.create_account(
        realm=realm,
        display_name=f"Synthetic {name}",
        sign_in_name=f"o{tag}.synth" if realm == "staff" else None,
        email=f"{tag}@ops.example.test" if realm == "operator" else None,
        actor=SYSTEM,
    )
    with auth_session() as s:
        if password:
            repo.set_credential(s, made.id, hash_password(PASSWORD))
        if two_step:
            s.add(
                Authenticator(
                    id=new_id(),
                    account_id=made.id,
                    status="active",
                    secret_ciphertext=b"x" * 40,
                    key_id="00000000",
                    setup_ref=new_id(),
                    last_step=0,
                    confirmed_at=dt.datetime.now(dt.UTC),
                )
            )
        repo.add_session(s, made.id, mfa=True, hours=1, moment=repo.now())
    found = accounts.get_account(made.id)
    assert found is not None
    return found


def with_account(op: Operator) -> AccountInfo:
    """Give a synthetic operator an account of their own."""
    made = account(realm="operator", name="Operator")
    with platform_session() as s:
        s.execute(
            text("UPDATE platform.operators SET idp_subject = :s, email = :e WHERE id = :i"),
            {"s": made.subject, "e": made.email, "i": op.id},
        )
    return made


class School:
    def __init__(self, api: Api, admin: Engine, owner: Operator, plan: uuid.UUID) -> None:
        self.admin = admin
        res = api.call("POST", "/tenants", owner, json=provision_payload(plan))
        assert res.status_code == 201, res.text
        self.tenant_id = uuid.UUID(res.json()["tenant_id"])
        with platform_session() as s:
            tenancy.activate_tenant(s, self.tenant_id)

    def member(self, role: str, person: AccountInfo | None = None) -> uuid.UUID:
        uid, mid = uuid.uuid4(), uuid.uuid4()
        with self.admin.begin() as c:
            c.execute(
                text(
                    "INSERT INTO core.users (id, idp_issuer, idp_subject, display_name) "
                    "VALUES (:u, :i, :s, :n)"
                ),
                {
                    "u": uid,
                    "i": get_settings().staff_issuer,
                    "s": person.subject if person else f"sub-{uid}",
                    "n": f"Synthetic {role}",
                },
            )
            c.execute(
                text(
                    "INSERT INTO core.memberships (id, tenant_id, user_id, status) "
                    "VALUES (:m, :t, :u, 'active')"
                ),
                {"m": mid, "t": self.tenant_id, "u": uid},
            )
            c.execute(
                text(
                    "INSERT INTO core.membership_roles (tenant_id, membership_id, role_id) "
                    "SELECT :t, :m, id FROM core.roles WHERE tenant_id = :t AND key = :r"
                ),
                {"t": self.tenant_id, "m": mid, "r": role},
            )
        return mid

    def rows(self, sql: str, **params: Any) -> list[Any]:
        with self.admin.connect() as c:
            return list(c.execute(text(sql), {"t": self.tenant_id, **params}))

    def audit(self, prefix: str) -> list[tuple[str, dict[str, Any]]]:
        found = self.rows(
            "SELECT action, summary FROM audit.events WHERE tenant_id = :t AND action LIKE :p "
            "ORDER BY seq",
            p=f"{prefix}%",
        )
        return [(r.action, r.summary) for r in found]

    def notices(self, membership_id: uuid.UUID) -> list[tuple[str, dict[str, Any]]]:
        found = self.rows(
            "SELECT template_key, params FROM ops.notifications WHERE tenant_id = :t "
            "AND recipient_membership_id = :m ORDER BY created_at, id",
            m=membership_id,
        )
        return [(r.template_key, r.params) for r in found]


@pytest.fixture
def school(api: Api, admin_engine: Engine, owner: Operator, make_plan: Any) -> School:
    return School(api, admin_engine, owner, make_plan())


def deliver_all() -> None:
    """Everything waiting, also what earlier tests of the run left (a run takes one batch)."""
    while auth_delivery.deliver_pending().delivered:
        pass


def ask(
    api: Api,
    op: Operator,
    school: School,
    membership: uuid.UUID,
    what: str = "password",
    **changes: Any,
) -> Any:
    body = {
        "membership_id": str(membership),
        "what": what,
        "written_request": True,
        "called_back": True,
        **changes,
    }
    return api.call("POST", f"/tenants/{school.tenant_id}/owner-recoveries", op, json=body)


# --- a school's owner --------------------------------------------------------------------------


def test_FR_ACC_092_two_operators_give_a_locked_out_owner_a_new_password(
    api: Api, owner: Operator, make_operator: MakeOperator, school: School, admin_engine: Engine
) -> None:
    person = account()
    owner_m, principal_m = school.member("owner", person), school.member("principal")
    second = make_operator("platform_owner")

    listed = api.call("GET", f"/tenants/{school.tenant_id}/owners", owner)
    assert listed.status_code == 200, listed.text
    assert listed.json()["data"] == [
        {
            "membership_id": str(owner_m),
            "display_name": "Synthetic owner",
            "two_step": True,
            "has_password": True,
            "email_confirmed": False,
            "works_elsewhere": False,
            "last_sign_in_at": None,
        }
    ]
    asked = ask(api, owner, school, owner_m)
    assert asked.status_code == 201, asked.text
    rid = asked.json()["id"]
    assert (asked.json()["owner_name"], asked.json()["status"]) == ("Synthetic owner", "requested")
    again = ask(api, second, school, owner_m)
    assert (again.status_code, again.json()["code"]) == (409, "recovery_open")
    # Nothing happened to the account yet, and the school knows that somebody asked.
    before = accounts.get_account(person.id)
    assert before is not None
    assert (before.has_password, before.open_sessions) == (True, 1)
    assert [a for a, _ in school.audit("tenant.owner_recovery")] == [
        "tenant.owner_recovery_requested"
    ]
    told = ("auth.owner_recovery", {"stage": "requested", "what": "password"})
    assert told in school.notices(owner_m)
    assert told in school.notices(principal_m)

    mine = api.call("POST", f"/recoveries/{rid}/confirm", owner)
    assert (mine.status_code, mine.json()["code"]) == (409, "same_operator")
    done = api.call("POST", f"/recoveries/{rid}/confirm", second)
    assert done.status_code == 200, done.text
    assert done.headers["Cache-Control"] == "no-store"
    credential = done.json()["credential"]
    assert credential["sign_in_name"] == person.sign_in_name
    after = accounts.get_account(person.id)
    assert after is not None
    assert (after.has_password, after.two_step, after.open_sessions) == (False, True, 0)
    twice = api.call("POST", f"/recoveries/{rid}/confirm", make_operator("platform_owner"))
    assert (twice.status_code, twice.json()["code"]) == (409, "invalid_state")

    deliver_all()
    tenant_audit.deliver_pending(tenant_id=school.tenant_id)
    # The first owner of a new school got a one-time password too (FR-ACC-072): not this person.
    issued = [s for _, s in school.audit("auth.password.one_time_issued")]
    assert [s["by"] for s in issued if s.get("membership_id") == str(owner_m)] == ["operator"]
    assert "tenant.owner_recovery_done" in [a for a, _ in school.audit("tenant.owner_recovery")]
    assert ("auth.owner_recovery", {"stage": "done", "what": "password"}) in school.notices(
        principal_m
    )
    assert ("auth.account_changed", {"change": "admin_password"}) in school.notices(owner_m)
    # Neither chain nor the request holds a name, an address or the password.
    with admin_engine.connect() as c:
        chain = c.execute(
            text(
                "SELECT action, summary::text AS s FROM platform.audit_events "
                "WHERE resource_id = :m ORDER BY seq"
            ),
            {"m": owner_m},
        ).all()
    assert [r.action for r in chain] == ["owner_recovery.requested", "owner_recovery.done"]
    written = (
        " ".join(r.s for r in chain) + str(school.audit("tenant.")) + str(school.audit("auth."))
    )
    for secret in (credential["one_time_password"], person.sign_in_name or "", "Synthetic owner"):
        assert secret not in written


def test_FR_ACC_028_operators_see_that_an_owners_sign_in_opens_another_school(
    api: Api,
    owner: Operator,
    school: School,
    make_plan: Any,
    admin_engine: Engine,
) -> None:
    """A school makes a teacher who also works elsewhere its owner, then asks for "their" new
    password, with its own number on the contract: the operators must see what else it opens."""
    person = account()
    mine = school.member("owner", person)
    other = School(api, admin_engine, owner, make_plan())
    with admin_engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO core.memberships (id, tenant_id, user_id, status) "
                "SELECT :m, :t, id, 'active' FROM core.users WHERE idp_subject = :s"
            ),
            {"m": uuid.uuid4(), "t": other.tenant_id, "s": person.subject},
        )
    [row] = api.call("GET", f"/tenants/{school.tenant_id}/owners", owner).json()["data"]
    assert (row["membership_id"], row["works_elsewhere"]) == (str(mine), True)
    assert ask(api, owner, school, mine).status_code == 201
    with admin_engine.connect() as c:
        summary: Any = c.execute(
            text(
                "SELECT summary FROM platform.audit_events "
                "WHERE resource_id = :m AND action = 'owner_recovery.requested'"
            ),
            {"m": mine},
        ).scalar_one()
    assert summary["works_elsewhere"] is True


def test_FR_ACC_092_or_remove_the_lost_authenticator(
    api: Api, owner: Operator, make_operator: MakeOperator, school: School
) -> None:
    person = account()
    membership = school.member("owner", person)
    rid = ask(api, owner, school, membership, "two_step").json()["id"]
    done = api.call("POST", f"/recoveries/{rid}/confirm", make_operator("platform_owner"))
    assert done.status_code == 200, done.text
    assert done.json()["credential"] is None
    after = accounts.get_account(person.id)
    assert after is not None
    assert (after.has_password, after.two_step, after.open_sessions) == (True, False, 0)
    none_left = ask(api, owner, school, membership, "two_step")
    assert (none_left.status_code, none_left.json()["code"]) == (409, "two_step_off")


def test_FR_ACC_092_only_owners_of_that_school_only_after_the_check_and_step_up(
    api: Api, owner: Operator, make_operator: MakeOperator, school: School
) -> None:
    membership = school.member("owner", account())
    principal = school.member("principal", account())
    assert ask(api, owner, school, principal).json()["code"] == "owner_not_found"
    assert ask(api, owner, school, uuid.uuid4()).status_code == 404
    for skipped in ({"called_back": False}, {"written_request": False}, {"what": "everything"}):
        assert ask(api, owner, school, membership, **skipped).status_code == 422, skipped
    paths: tuple[tuple[str, str, Any], ...] = (
        ("GET", f"/tenants/{school.tenant_id}/owners", None),
        ("POST", f"/tenants/{school.tenant_id}/owner-recoveries", {}),
        ("POST", f"/recoveries/{uuid.uuid4()}/confirm", None),
        ("POST", f"/recoveries/{uuid.uuid4()}/withdraw", None),
    )
    for role in ("platform_engineer", "support_agent", "billing_admin", "platform_viewer"):
        for method, path, body in paths:
            res = api.call(method, path, make_operator(role), json=body)
            assert res.status_code == 403, (role, path)
        assert api.call("GET", "/recoveries", make_operator(role)).status_code == 403
    for method, path, body in paths[:1] + paths[2:]:
        assert api.call(method, path, owner, json=body, fresh=False).status_code == 428, path
    gone = api.call("GET", f"/tenants/{uuid.uuid4()}/owners", owner)
    assert gone.status_code == 404


def test_FR_ACC_092_the_second_operator_rules_of_every_two_person_action(
    api: Api, owner: Operator, make_operator: MakeOperator, school: School
) -> None:
    membership = school.member("owner", account())
    rid = ask(api, owner, school, membership).json()["id"]

    def confirm(op: Operator) -> str:
        code: str = api.call("POST", f"/recoveries/{rid}/confirm", op).json()["code"]
        return code

    assert confirm(make_operator("platform_owner", role_age_days=1)) == "approver_not_eligible"
    assert confirm(make_operator("platform_owner", granted_by=owner.id)) == "approver_not_eligible"
    with platform_session() as s:
        s.execute(
            text(
                "UPDATE platform.operators SET status = 'deactivated', deactivated_at = now() "
                "WHERE id = :i"
            ),
            {"i": owner.id},
        )
    assert confirm(make_operator("platform_owner")) == "requester_not_authorised"


def test_FR_ACC_092_a_request_is_withdrawn_or_expires(
    api: Api, owner: Operator, make_operator: MakeOperator, school: School, admin_engine: Engine
) -> None:
    membership = school.member("owner", account())
    second = make_operator("platform_owner")
    first = ask(api, owner, school, membership).json()["id"]
    assert api.call("POST", f"/recoveries/{first}/withdraw", second).status_code == 404
    assert api.call("POST", f"/recoveries/{first}/withdraw", owner).json()["status"] == "withdrawn"
    assert (
        api.call("POST", f"/recoveries/{first}/confirm", second).json()["code"] == "invalid_state"
    )

    old = ask(api, owner, school, membership).json()["id"]
    with admin_engine.begin() as c:
        c.execute(
            text(
                "UPDATE platform.account_recoveries SET created_at = now() - interval '73 hours' "
                "WHERE id = :i"
            ),
            {"i": old},
        )
    assert (
        api.call("POST", f"/recoveries/{old}/confirm", second).json()["code"] == "request_expired"
    )
    listed = api.call(
        "GET", "/recoveries", owner, params={"tenant_id": str(school.tenant_id)}
    ).json()["data"]
    assert [(r["id"], r["status"]) for r in listed] == [(old, "expired"), (first, "withdrawn")]
    assert ask(api, second, school, membership).status_code == 201  # an expired one is in no way


def test_FR_ACC_094_a_school_on_its_own_server_is_helped_there(
    api: Api,
    owner: Operator,
    school: School,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    person = account()
    owner_m = school.member("owner", person)
    other = account()
    school.member("principal", other)
    with platform_session() as s:
        s.execute(
            text(
                "UPDATE platform.deployments SET mode = 'dedicated', heartbeat_key_id = 'k1', "
                "heartbeat_key_ciphertext = '\\x00' WHERE tenant_id = :t"
            ),
            {"t": school.tenant_id},
        )
    res = api.call("GET", f"/tenants/{school.tenant_id}/owners", owner)
    assert (res.status_code, res.json()["code"]) == (409, "dedicated_host")

    args = ["--sign-in-name", person.sign_in_name or "", "--what", "password"]
    assert recover_owner.main(args) == 1  # the shared platform: use the console
    assert "use_console" in capsys.readouterr().err
    here = get_settings().model_copy(
        update={
            "deployment_mode": DeploymentMode.DEDICATED,
            "dedicated_tenant_id": str(school.tenant_id),
        }
    )
    monkeypatch.setattr(recover_owner, "get_settings", lambda: here)
    assert recover_owner.main(["--sign-in-name", other.sign_in_name or "", *args[2:]]) == 1
    assert "owner_not_found" in capsys.readouterr().err
    assert recover_owner.main(args) == 0
    given = capsys.readouterr().out.strip()
    assert len(given) >= 16
    assert recover_owner.main([*args[:3], "two-step"]) == 0
    after = accounts.get_account(person.id)
    assert after is not None
    assert (after.has_password, after.two_step, after.open_sessions) == (False, False, 0)
    deliver_all()
    theirs = [a for a, s in school.audit("auth.") if s.get("membership_id") == str(owner_m)]
    done = [a for a in theirs if a != "auth.account.created"]
    assert done == ["auth.password.one_time_issued", "auth.two_step.reset"]


# --- a colleague -------------------------------------------------------------------------------


def test_FR_ACC_084_a_colleagues_lost_authenticator_needs_two_others(
    api: Api, owner: Operator, make_operator: MakeOperator, admin_engine: Engine
) -> None:
    colleague, second = make_operator("support_agent"), make_operator("platform_owner")
    theirs = with_account(colleague)
    path = f"/operators/{colleague.id}/two-step-reset"
    own = api.call("POST", f"/operators/{owner.id}/two-step-reset", owner)
    assert (own.status_code, own.json()["code"]) == (409, "own_account")
    asked = api.call("POST", path, owner)
    assert asked.status_code == 201, asked.text
    rid = asked.json()["id"]
    assert asked.json()["operator_name"] == "Synthetic Operator"
    assert api.call("POST", path, second).json()["code"] == "recovery_open"
    assert api.call("POST", f"/recoveries/{rid}/confirm", owner).json()["code"] == "same_operator"
    with platform_session() as s:  # the colleague is an owner too: still not for themselves
        s.execute(
            text(
                "INSERT INTO platform.operator_roles (operator_id, role_key, granted_at) "
                "VALUES (:o, 'platform_owner', now() - interval '60 days')"
            ),
            {"o": colleague.id},
        )
    themselves = Operator(colleague.id, theirs.subject, ())
    assert (
        api.call("POST", f"/recoveries/{rid}/confirm", themselves).json()["code"] == "own_account"
    )
    done = api.call("POST", f"/recoveries/{rid}/confirm", second)
    assert done.status_code == 200, done.text
    after = accounts.get_account(theirs.id)
    assert after is not None
    assert (after.two_step, after.has_password, after.open_sessions) == (False, True, 0)
    with admin_engine.connect() as c:
        actions: list[str] = list(
            c.execute(
                text(
                    "SELECT action FROM platform.audit_events WHERE resource_id = :o ORDER BY seq"
                ),
                {"o": colleague.id},
            ).scalars()
        )
    assert actions == ["operator.two_step_reset_requested", "operator.two_step_reset"]


def test_FR_ACC_084_the_database_refuses_one_operator_twice(
    platform_engine: Engine, make_operator: MakeOperator
) -> None:
    from sqlalchemy.exc import IntegrityError

    a, b = make_operator("platform_owner"), make_operator("platform_owner")
    insert = text(
        "INSERT INTO platform.account_recoveries (id, kind, operator_id, status, requested_by, "
        "confirmed_by, confirmed_at) VALUES (gen_random_uuid(), 'operator_two_step', :o, 'done', "
        ":r, :c, now())"
    )
    for target, asked, confirmed in ((a, b, b), (a, a, b), (a, b, a)):
        with pytest.raises(IntegrityError), platform_session() as s:
            s.execute(insert, {"o": target.id, "r": asked.id, "c": confirmed.id})


def test_FR_ACC_085_the_only_owner_is_helped_in_the_admin_shell(
    make_operator: MakeOperator, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from app.platform import repository as repo

    only, second, third = (make_operator("platform_owner") for _ in range(3))
    theirs = with_account(only)
    monkeypatch.setattr(
        repo, "active_owner_ids", lambda _s, lock=False: [only.id, second.id, third.id]
    )
    assert recover_operator.main(["--email", theirs.email or ""]) == 1
    assert "use_console" in capsys.readouterr().err
    monkeypatch.setattr(repo, "active_owner_ids", lambda _s, lock=False: [only.id, second.id])
    assert recover_operator.main(["--email", "nobody@example.test"]) == 1
    assert recover_operator.main(["--email", theirs.email or ""]) == 0
    after = accounts.get_account(theirs.id)
    assert after is not None
    assert (after.two_step, after.has_password, after.open_sessions) == (False, True, 0)


def test_FR_ACC_093_owner_access_reads_no_student_table() -> None:
    """The module the control plane reaches a school through names no school table itself."""
    from pathlib import Path

    source = Path(owner_access.__file__).read_text("utf-8")
    assert "app.students" not in source
    assert "sis." not in source
    assert "text(" not in source
