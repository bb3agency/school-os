"""Creating and looking after people (ADR-0080 decisions 6 to 8; FR-ACC-060..071; SEC-003).

Real accounts, passwords and tokens through the real sign-in routes (``A.Bff``); the admin calls are
made by a synthetic person whose last confirmation is a minute old (``W.Api``).
"""

from __future__ import annotations

import datetime as dt
import sys
import threading
import uuid
from collections.abc import Callable
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.core.db import tenant_session
from app.core.errors import ServiceUnavailable
from app.identity import accounts, auth_delivery, hashing, people
from app.identity import service as identity
from app.identity.schemas import BATCH_MAX, CredentialOut, PersonIn
from app.staff import service as staff

pytestmark = pytest.mark.db
W = sys.modules["sos_test_api_world"]
A = sys.modules["sos_test_auth_support"]
USERS = "/api/v1/users"
JSON = dict[str, Any]

api = W.api


class Office:
    """A school with an owner and an office admin, and the calls they make."""

    def __init__(self, api: Any, admin: Engine) -> None:
        self.api, self.admin = api, admin
        self.tenant_id: uuid.UUID = W.provision_school()
        self.owner = W.add_member(admin, self.tenant_id, ["owner"])
        self.clerk = W.add_member(admin, self.tenant_id, ["office_admin"])
        with admin.connect() as c:
            self.code = str(
                c.execute(
                    text("SELECT code FROM core.tenants WHERE id = :t"), {"t": self.tenant_id}
                ).scalar_one()
            )

    def call(self, method: str, path: str, body: JSON | None = None, **kw: Any) -> Any:
        who = kw.pop("who", self.clerk)
        return self.api.call(who, method, path, json=body, **kw)

    def add(self, name: str = "Synthetic Lakshmi", status: int = 201, **body: Any) -> JSON:
        who = body.pop("who", self.clerk)
        res = self.call(
            "POST", USERS, {"display_name": name, "roles": ["teacher"], **body}, who=who
        )
        assert res.status_code == status, res.text
        out: JSON = res.json()
        return out

    def join(self, account: Any, role: str = "teacher", status: str = "active") -> uuid.UUID:
        """Put somebody's account in this school without the office."""
        with self.admin.begin() as c:
            user_id: Any = c.execute(
                text("SELECT id FROM core.users WHERE idp_subject = :s"), {"s": str(account)}
            ).scalar_one()
            A.add_membership(c, self.tenant_id, user_id, uuid.uuid4(), role, status)
        return uuid.UUID(str(user_id))

    def events(self, action: str) -> list[JSON]:
        auth_delivery.deliver_pending()
        out: list[JSON] = W.audit_events(self.admin, self.tenant_id, action)
        return out


@pytest.fixture
def office(api: Any, admin_engine: Engine) -> Office:
    return Office(api, admin_engine)


@pytest.fixture
def other(api: Any, admin_engine: Engine) -> Office:
    return Office(api, admin_engine)


def own_password(bff: Any, credential: JSON) -> JSON:
    """The person's first sign-in: the one-time password, then one of their own."""
    res = bff.sign_in(credential["sign_in_name"], credential["one_time_password"])
    assert res.status_code == 200, res.text
    assert res.json()["status"] == "password_change_required"
    done = bff.post(
        "/auth/password/first",
        {"ticket": res.json()["ticket"], "new_password": A.GOOD_PASSWORD},
    )
    assert done.status_code == 200, done.text
    result: JSON = done.json()
    return result


def account_of(admin: Engine, user_id: str) -> uuid.UUID:
    return uuid.UUID(W.subject_of(admin, user_id))


def accounts_called(admin: Engine, name: str) -> int:
    rows = A.rows(admin, "SELECT id FROM auth.accounts WHERE display_name = :n", n=name)
    return len(rows)


# --- adding somebody (FR-ACC-060..063) -----------------------------------------------------------


def test_FR_ACC_060_a_clerk_adds_a_teacher_who_signs_in_with_the_slip(
    office: Office, bff: Any, admin_engine: Engine
) -> None:
    name = "Synthetic Lakshmi Devi"
    offered = office.call("POST", f"{USERS}/sign-in-name-suggestion", {"display_name": name})
    assert offered.status_code == 200, offered.text
    assert offered.json()["suffix"] == f".{office.code}"
    assert offered.json()["same_name"] is False
    added = office.add(name)
    given = added["credential"]
    assert given["sign_in_name"] == offered.json()["sign_in_name"] == added["sign_in_name"]
    assert added["status"] == "invited"
    until = dt.datetime.fromisoformat(given["expires_at"]) - dt.datetime.now(dt.UTC)
    assert dt.timedelta(days=6, hours=23) < until <= dt.timedelta(days=7)

    result = own_password(bff, given)
    assert result["status"] == "signed_in"
    token = result["tokens"]["access_token"]
    assert bff.post("/me/accept-invitations", token=token).json()["accepted"] == [
        str(office.tenant_id)
    ]
    assert bff.call("GET", "/me", token=token).json()["display_name"] == name
    assert bff.sign_in(given["sign_in_name"], given["one_time_password"]).status_code == 401
    # The list shows the name, so the office can tell somebody who forgot it.
    (row,) = [u for u in office.call("GET", USERS).json()["data"] if u["id"] == added["id"]]
    assert row["sign_in_name"] == given["sign_in_name"]
    again = office.call("POST", f"{USERS}/sign-in-name-suggestion", {"display_name": name.upper()})
    assert again.json()["same_name"] is True
    assert again.json()["sign_in_name"] != given["sign_in_name"]


def test_FR_ACC_060_a_chosen_name_ends_in_the_schools_code_and_is_free(
    office: Office, admin_engine: Engine
) -> None:
    mine = f"lakshmi.{office.code}"
    assert office.add(sign_in_name=mine.upper())["sign_in_name"] == mine
    before = len(A.rows(admin_engine, "SELECT id FROM auth.accounts"))
    taken = office.add("Synthetic Second", 409, sign_in_name=mine)
    assert taken["code"] == "sign_in_name_taken"
    # Another school's ending: refused before anything is looked up, so nothing can be probed.
    wrong = office.add("Synthetic Second", 422, sign_in_name="lakshmi.another-school")
    assert wrong["errors"][0]["code"] == "sign_in_name_suffix"
    bad = office.add("Synthetic Second", 422, sign_in_name=f"-x y.{office.code}")
    assert bad["errors"][0]["code"] == "sign_in_name_invalid"
    # Nothing is left behind: no account, no membership, no audit event of the refused ones.
    assert len(A.rows(admin_engine, "SELECT id FROM auth.accounts")) == before
    assert len(office.events("user.invited")) == 1


def test_FR_ACC_061_a_refused_person_leaves_no_account(
    office: Office, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    name = f"Synthetic Refused {uuid.uuid4().hex}"
    refused = office.add(name, 403, roles=["owner"])
    assert refused["code"] == "role_not_grantable"
    assert accounts_called(admin_engine, name) == 0

    def busy(*_a: object, **_k: object) -> None:
        raise ServiceUnavailable(code="busy")

    monkeypatch.setattr(accounts, "issue_one_time_password", busy)
    office.add(name, 503)
    assert accounts_called(admin_engine, name) == 0
    with admin_engine.connect() as c:
        found: int = c.execute(
            text("SELECT count(*) FROM core.users WHERE display_name = :n"), {"n": name}
        ).scalar_one()
    assert found == 0


def test_FR_ACC_061_the_account_goes_when_the_membership_does_not_commit(
    office: Office, admin_engine: Engine
) -> None:
    """The account commits first (another database role); a transaction of the school that fails
    afterwards takes it back."""
    name = f"Synthetic Uncommitted {uuid.uuid4().hex}"
    ctx = context(office, office.owner)
    with (  # noqa: PT012 - the failure comes after the person was made
        pytest.raises(RuntimeError, match="synthetic"),
        tenant_session(office.tenant_id, office.owner.user_id) as session,
    ):
        made = people.create_person(session, ctx, PersonIn(display_name=name, roles=["teacher"]))
        assert made.credential is not None
        assert accounts_called(admin_engine, name) == 1
        raise RuntimeError("synthetic failure of the commit")
    assert accounts_called(admin_engine, name) == 0


def test_FR_ACC_061_a_savepoint_rolled_back_later_does_not_take_the_account(
    office: Office, admin_engine: Engine
) -> None:
    name = f"Synthetic Savepoint {uuid.uuid4().hex}"
    with tenant_session(office.tenant_id, office.owner.user_id) as session:
        people.create_person(
            session,
            context(office, office.owner),
            PersonIn(display_name=name, roles=["teacher"]),
        )
        session.begin_nested().rollback()
        session.begin_nested().commit()
        assert accounts_called(admin_engine, name) == 1
    assert accounts_called(admin_engine, name) == 1


def context(office: Office, who: Any) -> Any:
    from app.authz.resolver import AuthzResolver
    from app.identity.principal import Principal

    now = dt.datetime.now(dt.UTC)
    principal = Principal(
        subject=who.subject,
        issuer=W.ISSUER,
        kind="user",
        auth_time=now,
        mfa=True,
        session_id="synthetic",
        expires_at=now + dt.timedelta(minutes=5),
    )
    return AuthzResolver().resolve(
        principal, tenant_hint=office.tenant_id, request_id="synthetic-request"
    )


def test_FR_ACC_062_a_person_with_an_e_mail_gets_one_link_and_no_password(
    office: Office, admin_engine: Engine, mail_on: None
) -> None:
    address = f"{uuid.uuid4().hex[:10]}@example.test"
    added = office.add(email=address, delivery="email_link")
    assert added["credential"]["one_time_password"] is None
    account = account_of(admin_engine, added["id"])
    links = A.rows(
        admin_engine,
        "SELECT purpose, delivery, email FROM auth.links WHERE account_id = :a",
        a=account,
    )
    assert [(r["purpose"], r["delivery"], r["email"]) for r in links] == [
        ("setup", "queued", address)
    ]
    # The link is the invitation: no second e-mail about the same thing.
    assert office.events("notification.email_requested") == []
    without = office.add("Synthetic Second", 422, delivery="email_link")
    assert without["errors"][0]["code"] == "email_missing"


def test_FR_ACC_062_a_link_needs_e_mail_to_be_switched_on(office: Office) -> None:
    body = office.add(status=409, email="a@example.test", delivery="email_link")
    assert body["code"] == "email_disabled"


def test_FR_ACC_063_the_one_time_password_is_nowhere_but_in_the_first_answer(
    office: Office, admin_engine: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    capsys.readouterr()
    added = office.add()
    new = office.call("POST", f"{USERS}/{added['id']}/password-reset", {})
    assert new.status_code == 200, new.text
    auth_delivery.deliver_pending()
    secrets = [added["credential"]["one_time_password"], new.json()["one_time_password"]]
    assert secrets[0] != secrets[1]
    said = capsys.readouterr()
    stored = [
        str(r)
        for sql in (
            "SELECT summary FROM audit.events",
            "SELECT summary FROM auth.events",
            "SELECT payload FROM ops.outbox",
            "SELECT params FROM ops.notifications",
            "SELECT password_hash FROM auth.credentials",
        )
        for r in A.rows(admin_engine, sql)
    ]
    for secret in (*secrets, *(s.replace("-", "") for s in secrets)):
        assert secret not in said.out + said.err
        assert not any(secret in s for s in stored)
    assert "one_time_password" not in repr(CredentialOut(**new.json()))
    for path in (USERS, f"{USERS}/{added['id']}", f"{USERS}/{added['id']}/sign-in"):
        assert secrets[1] not in office.call("GET", path).text


# --- somebody who already works in another school (FR-ACC-061) -----------------------------------


def test_FR_ACC_061_an_existing_sign_in_joins_and_says_nothing_about_other_schools(
    office: Office, other: Office, bff: Any, admin_engine: Engine
) -> None:
    added = office.add("Synthetic Kavitha", email="kavitha@example.test")
    name = added["credential"]["sign_in_name"]
    own_password(bff, added["credential"])
    joined = other.add("Kavitha K", existing_sign_in_name=f" {name.upper()} ")
    assert joined["credential"] is None
    assert joined["id"] == added["id"]
    assert (joined["display_name"], joined["status"]) == ("Kavitha K", "invited")
    assert (joined["email"], joined["sign_in_name"], joined["profile_shared"]) == (
        None,
        None,
        False,
    )
    assert "Synthetic Kavitha" not in str(joined)
    again = other.add("Kavitha K", 409, existing_sign_in_name=name)
    assert again["code"] == "duplicate"
    unknown = other.add("Nobody", 404, existing_sign_in_name=f"nobody.{office.code}")
    assert unknown["code"] == "sign_in_not_found"
    # After they accept, this school still never learns the name the other school made.
    with admin_engine.begin() as c:
        c.execute(
            text("UPDATE core.memberships SET status = 'active' WHERE id = :m"),
            {"m": joined["membership_id"]},
        )
    seen = other.call("GET", f"{USERS}/{added['id']}").json()
    assert (seen["status"], seen["sign_in_name"]) == ("active", None)
    assert office.call("GET", f"{USERS}/{added['id']}").json()["sign_in_name"] == name


def test_FR_ACC_061_nobody_joins_with_a_password_their_first_school_still_holds(
    office: Office, other: Office, bff: Any, admin_engine: Engine, mail_on: None
) -> None:
    added = office.add("Synthetic Waiting", email="waiting@example.test")
    name = added["credential"]["sign_in_name"]
    refused = other.add("Waiting W", 409, existing_sign_in_name=name)
    assert refused["code"] == "sign_in_not_set_up"
    own_password(bff, added["credential"])
    # A link the first school had sent (to an address it chose) stops when they join another school.
    sent = office.call("POST", f"{USERS}/{added['id']}/password-reset", {"delivery": "email_link"})
    assert sent.status_code == 200, sent.text
    other.add("Waiting W", existing_sign_in_name=name)
    open_links = A.rows(
        admin_engine,
        "SELECT id FROM auth.links WHERE account_id = :a AND used_at IS NULL",
        a=account_of(admin_engine, added["id"]),
    )
    assert open_links == []


def test_FR_ACC_061_operators_and_switched_off_accounts_are_not_found(office: Office) -> None:
    account = A.person()
    accounts.disable_account(account.id, actor=accounts.SYSTEM)
    res = office.add("Off", 404, existing_sign_in_name=account.sign_in_name)
    assert res["code"] == "sign_in_not_found"
    operator = A.person(realm="operator")
    res = office.add("Op", 404, existing_sign_in_name=operator.email)
    assert res["code"] == "sign_in_not_found"


def test_FR_ACC_061_a_request_names_one_way_only(office: Office) -> None:
    office.add(status=422, existing_sign_in_name="a.b-c", sign_in_name=f"x.{office.code}")
    office.add(status=422, existing_sign_in_name="a.b-c", email="a@example.test")
    office.add(status=422, idp_subject="sub-anything")


# --- a list of people (FR-ACC-064, FR-ACC-065) ---------------------------------------------------


def test_FR_ACC_064_a_list_adds_who_can_be_added_and_says_why_not(
    office: Office, bff: Any, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    hashes: list[int] = []
    real = hashing.hash_password

    def counted(password: str) -> Any:
        hashes.append(1)
        return real(password)

    monkeypatch.setattr(accounts, "hash_password", counted)
    rows = [
        {"display_name": "Synthetic Anitha", "roles": ["teacher"]},
        {"display_name": "Synthetic Anitha", "roles": ["teacher"]},
        {"display_name": "Synthetic Boss", "roles": ["owner"]},
        {
            "display_name": "Synthetic Chandra",
            "roles": ["class_teacher"],
            "scopes": [{"type": "section", "ref": str(uuid.uuid4())}],
        },
        {"display_name": "Synthetic Divya", "roles": ["office_staff"]},
    ]
    res = office.call("POST", f"{USERS}/batch", {"people": rows})
    assert res.status_code == 200, res.text
    results = res.json()["results"]
    assert [r["code"] for r in results] == [
        None,
        "name_in_use",
        "role_not_grantable",
        "not_found",
        None,
    ]
    assert len(hashes) == 2, "nobody is hashed for a refused row"
    names = {r["credential"]["sign_in_name"] for r in results if r["credential"]}
    assert names == {f"anitha.{office.code}", f"divya.{office.code}"} or len(names) == 2
    assert own_password(bff, results[0]["credential"])["status"] == "signed_in"
    assert accounts_called(admin_engine, "Synthetic Boss") == 0
    assert accounts_called(admin_engine, "Synthetic Chandra") == 0
    # The same list again after a lost answer: nobody is added twice.
    again = office.call("POST", f"{USERS}/batch", {"people": [rows[0], rows[4]]}).json()["results"]
    assert [r["code"] for r in again] == ["name_in_use", "name_in_use"]


def test_FR_ACC_064_a_list_is_bounded_and_one_failure_keeps_the_others(
    office: Office, monkeypatch: pytest.MonkeyPatch
) -> None:
    many = [{"display_name": f"Person {n}", "roles": ["teacher"]} for n in range(BATCH_MAX + 1)]
    assert office.call("POST", f"{USERS}/batch", {"people": many}).status_code == 422
    real = people.first_credential

    def second_fails(*args: Any, **kw: Any) -> Any:
        if args[3].startswith("beena"):
            raise RuntimeError("synthetic failure")
        return real(*args, **kw)

    monkeypatch.setattr(people, "first_credential", second_fails)
    three = [{"display_name": n, "roles": ["teacher"]} for n in ("Asha", "Beena", "Chitra")]
    res = office.call("POST", f"{USERS}/batch", {"people": three}).json()["results"]
    assert [r["code"] for r in res] == [None, "failed", None]
    assert res[0]["credential"]["one_time_password"]
    assert res[2]["credential"]["one_time_password"]


def register_person(office: Office, name: str, **extra: Any) -> JSON:
    res = office.call(
        "POST",
        "/api/v1/staff-register",
        {"full_name": name, "designation": "TGT", "category": "teaching", **extra},
    )
    assert res.status_code == 201, res.text
    out: JSON = res.json()
    return out


def switch_register(admin: Engine, tenant_id: uuid.UUID, on: bool = True) -> None:
    with admin.begin() as c:
        c.execute(
            text(
                "UPDATE core.tenants SET settings = settings || "
                "jsonb_build_object('staff_register_enabled', CAST(:on AS boolean)) WHERE id = :t"
            ),
            {"on": on, "t": tenant_id},
        )


def test_FR_ACC_065_a_person_of_the_staff_register_gets_a_sign_in(
    office: Office, admin_engine: Engine
) -> None:
    switch_register(admin_engine, office.tenant_id)
    row = register_person(office, "Synthetic Registered")
    added = office.add("Synthetic Registered", staff_id=row["id"])
    after = office.call("GET", f"/api/v1/staff-register/{row['id']}").json()
    assert after["login"] == {
        "membership_id": added["membership_id"],
        "display_name": "Synthetic Registered",
        "active": False,
        "invited": True,
    }
    assert after["version"] == row["version"] + 1
    taken = office.add("Synthetic Twice", 409, staff_id=row["id"])
    assert taken["code"] == "login_already_linked"
    assert accounts_called(admin_engine, "Synthetic Twice") == 0
    gone = register_person(office, "Synthetic Left", joined_on="2019-06-01", left_on="2020-03-31")
    assert office.add("Synthetic Left", 409, staff_id=gone["id"])["code"] == "staff_left"
    # The owner may add people but holds no staff.manage (docs/07 6.2).
    office.add("Synthetic By Owner", 403, staff_id=row["id"], who=office.owner)
    in_list = office.call(
        "POST",
        f"{USERS}/batch",
        {
            "people": [
                {
                    "display_name": "Synthetic Listed",
                    "roles": ["teacher"],
                    "staff_id": register_person(office, "Synthetic Listed")["id"],
                }
            ]
        },
    )
    assert in_list.json()["results"][0]["code"] is None
    assert staff.link_sign_in in people.STAFF_LINKS


def test_FR_ACC_065_another_schools_register_is_not_found(
    office: Office, other: Office, admin_engine: Engine
) -> None:
    switch_register(admin_engine, office.tenant_id)
    switch_register(admin_engine, other.tenant_id)
    row = register_person(other, "Synthetic Elsewhere")
    office.add("Synthetic Elsewhere", 404, staff_id=row["id"])
    switch_register(admin_engine, office.tenant_id, on=False)
    office.add("Synthetic Elsewhere", 404, staff_id=row["id"])


# --- changing how somebody signs in (FR-ACC-066..071) --------------------------------------------

CHANGES = ("password-reset", "mfa-reset", "sign-out")


def change(office: Office, what: str, user_id: Any, **kw: Any) -> Any:
    body: JSON | None = {} if what == "password-reset" else None
    return office.call("POST", f"{USERS}/{user_id}/{what}", body, **kw)


def settled(office: Office, bff: Any, name: str = "Synthetic Teacher") -> tuple[JSON, JSON]:
    """Somebody who signed in once and works in the school: ``(person, tokens)``."""
    added = office.add(name)
    tokens = own_password(bff, added["credential"])["tokens"]
    accepted = bff.post("/me/accept-invitations", token=tokens["access_token"])
    assert accepted.status_code == 200, accepted.text
    return added, tokens


def test_FR_ACC_067_a_new_one_time_password_ends_the_old_one_and_every_session(
    office: Office, bff: Any, make_bff: Callable[..., Any], admin_engine: Engine
) -> None:
    person, tokens = settled(office, bff)
    name = person["credential"]["sign_in_name"]
    status = office.call("GET", f"{USERS}/{person['id']}/sign-in").json()
    assert status == {
        "password": "own",
        "one_time_until": None,
        "two_step": False,
        "can_change": True,
        "reason": None,
        "email_link": False,
    }
    res = change(office, "password-reset", person["id"])
    assert res.status_code == 200, res.text
    assert res.json()["sign_in_name"] == name
    assert bff.call("GET", "/me", token=tokens["access_token"]).status_code == 401
    assert make_bff().sign_in(name, A.GOOD_PASSWORD).status_code == 401
    status = office.call("GET", f"{USERS}/{person['id']}/sign-in").json()
    assert status["password"] == "one_time"
    assert status["one_time_until"] == res.json()["expires_at"]
    signed = make_bff().sign_in(name, res.json()["one_time_password"].replace("-", " ").upper())
    assert signed.json()["status"] == "password_change_required"
    # Audited in the school's chain, by the clerk; the person and the owner hear of it.
    (*_, last) = office.events("auth.password.one_time_issued")
    assert last["actor_id"] == office.clerk.user_id
    assert last["summary"]["by"] == "admin"
    notices = A.rows(
        admin_engine,
        "SELECT template_key, recipient_membership_id AS m FROM ops.notifications "
        "WHERE tenant_id = :t AND template_key LIKE 'auth.%'",
        t=office.tenant_id,
    )
    told = {(n["template_key"], str(n["m"])) for n in notices}
    assert ("auth.account_changed", person["membership_id"]) in told
    assert ("auth.member_account_reset", str(office.owner.membership_id)) in told


def test_FR_ACC_067_a_link_keeps_the_old_password_until_it_is_used(
    office: Office, bff: Any, make_bff: Callable[..., Any], admin_engine: Engine, mail_on: None
) -> None:
    added = office.add(email="linked@example.test")
    own_password(bff, added["credential"])
    res = office.call("POST", f"{USERS}/{added['id']}/password-reset", {"delivery": "email_link"})
    assert res.status_code == 200, res.text
    assert res.json()["one_time_password"] is None
    (link,) = A.rows(
        admin_engine,
        "SELECT purpose FROM auth.links WHERE account_id = :a AND used_at IS NULL",
        a=account_of(admin_engine, added["id"]),
    )
    assert link["purpose"] == "reset"
    name = added["credential"]["sign_in_name"]
    assert make_bff().sign_in(name, A.GOOD_PASSWORD).json()["status"] == "signed_in"
    nothing = office.add("Synthetic No Mail")
    bad = office.call("POST", f"{USERS}/{nothing['id']}/password-reset", {"delivery": "email_link"})
    assert (bad.status_code, bad.json()["errors"][0]["code"]) == (422, "email_missing")


def test_FR_ACC_067_a_late_first_password_still_opens_the_school(
    office: Office, bff: Any, admin_engine: Engine
) -> None:
    """The invitation ends after 30 days; a password given on day 25 works for 7."""
    added = office.add()
    early = change(office, "password-reset", added["id"])
    assert early.status_code == 200
    assert office.call("GET", f"{USERS}/{added['id']}").json()["status"] == "invited"
    with admin_engine.begin() as c:
        c.execute(
            text(
                "UPDATE core.memberships SET created_at = now() - interval '25 days' WHERE id = :m"
            ),
            {"m": added["membership_id"]},
        )
    late = change(office, "password-reset", added["id"])
    assert office.call("GET", f"{USERS}/{added['id']}").json()["status"] == "active"
    token = own_password(bff, late.json())["tokens"]["access_token"]
    assert bff.call("GET", "/me", token=token).status_code == 200


def test_FR_ACC_068_a_lost_phone_is_taken_off(
    office: Office, bff: Any, make_bff: Callable[..., Any]
) -> None:
    person, tokens = settled(office, bff)
    bff.enrol(tokens["access_token"])
    name = person["credential"]["sign_in_name"]
    assert make_bff().sign_in(name, A.GOOD_PASSWORD).json()["status"] == "mfa_required"
    assert office.call("GET", f"{USERS}/{person['id']}/sign-in").json()["two_step"] is True
    res = change(office, "mfa-reset", person["id"])
    assert (res.status_code, res.json()) == (200, {"was_on": True})
    assert make_bff().sign_in(name, A.GOOD_PASSWORD).json()["status"] == "signed_in"
    (done,) = office.events("auth.two_step.reset")
    assert done["actor_id"] == office.clerk.user_id


def test_FR_ACC_069_signed_out_everywhere(office: Office, bff: Any) -> None:
    person, tokens = settled(office, bff)
    res = change(office, "sign-out", person["id"])
    assert (res.status_code, res.json()) == (200, {"sessions_ended": 1})
    assert bff.call("GET", "/me", token=tokens["access_token"]).status_code == 401
    refreshed = bff.post("/auth/refresh", {"refresh_token": tokens["refresh_token"]})
    assert refreshed.status_code == 401


@pytest.mark.parametrize("what", CHANGES)
def test_FR_ACC_070_every_way_around_the_rule_is_refused(
    what: str, office: Office, other: Office, bff: Any, admin_engine: Engine
) -> None:
    """One function decides (``people._manageable``); here each way around it, for each change."""
    person, tokens = settled(office, bff)
    account = account_of(admin_engine, person["id"])

    def refused(expected: tuple[int, str], user_id: Any = person["id"], **kw: Any) -> None:
        res = change(office, what, user_id, **kw)
        assert (res.status_code, res.json()["code"]) == expected, what

    refused((404, "not_found"), uuid.uuid4())
    refused((404, "not_found"), other.owner.user_id)  # a person of another school
    refused((428, "step_up_required"), auth_age_s=600)
    staff_member = W.add_member(admin_engine, office.tenant_id, ["office_staff"])
    refused((403, "forbidden"), who=staff_member)
    refused((409, "own_account"), office.clerk.user_id)
    # More access than the caller's own: an office admin and the owner, the principal, a colleague.
    for role in ("owner", "principal", "office_admin"):
        above = W.add_member(admin_engine, office.tenant_id, [role])
        W.give_sign_in(admin_engine, above)
        refused((403, "role_not_grantable"), above.user_id)
    # SchoolOS support, and somebody without an account of ours.
    none = W.add_member(admin_engine, office.tenant_id, ["teacher"])
    refused((409, "no_sign_in"), none.user_id)
    operator = W.add_member(admin_engine, office.tenant_id, ["teacher"])
    W.give_sign_in(admin_engine, operator)
    with admin_engine.begin() as c:
        c.execute(
            text("UPDATE core.users SET idp_issuer = :i WHERE id = :u"),
            {"i": identity.operator_issuer(), "u": operator.user_id},
        )
    refused((409, "no_sign_in"), operator.user_id)
    # The account opens another school: active, suspended or invited there.
    other.join(account)
    for status in ("active", "suspended", "invited"):
        with admin_engine.begin() as c:
            c.execute(
                text(
                    "UPDATE core.memberships SET status = :s WHERE user_id = :u AND tenant_id = :t"
                ),
                {"s": status, "u": person["id"], "t": other.tenant_id},
            )
        refused((409, "works_elsewhere"))
    shown = office.call("GET", f"{USERS}/{person['id']}/sign-in").json()
    assert shown == {
        "password": None,
        "one_time_until": None,
        "two_step": None,
        "can_change": False,
        "reason": "works_elsewhere",
        "email_link": False,
    }
    # The other school, which invited them, may not either, and learns no more.
    theirs = change(other, what, person["id"])
    assert (theirs.status_code, theirs.json()["code"]) == (409, "invitation_needs_consent")
    assert bff.call("GET", "/me", token=tokens["access_token"]).status_code == 200, "untouched"
    # They left the other school (or the invitation there is dead): this one may again.
    with admin_engine.begin() as c:
        c.execute(
            text(
                "UPDATE core.memberships SET created_at = now() - interval '31 days' "
                "WHERE user_id = :u AND tenant_id = :t"
            ),
            {"u": person["id"], "t": other.tenant_id},
        )
    assert office.call("GET", f"{USERS}/{person['id']}/sign-in").json()["can_change"] is True
    with admin_engine.begin() as c:
        c.execute(
            text(
                "UPDATE core.memberships SET status = 'removed', created_at = now() "
                "WHERE user_id = :u AND tenant_id = :t"
            ),
            {"u": person["id"], "t": other.tenant_id},
        )
    assert change(office, what, person["id"]).status_code == 200
    # A removed member, and an account SchoolOS switched off.
    accounts.disable_account(account, actor=accounts.SYSTEM)
    refused((409, "account_disabled"))
    with admin_engine.begin() as c:
        c.execute(
            text("UPDATE core.memberships SET status = 'removed' WHERE id = :m"),
            {"m": person["membership_id"]},
        )
    refused((409, "invalid_state"))


def test_FR_ACC_070_the_owner_may_for_an_office_admin(office: Office, bff: Any) -> None:
    clerk = office.add("Synthetic Second Clerk", roles=["office_admin"], who=office.owner)
    res = change(office, "password-reset", clerk["id"], who=office.owner)
    assert res.status_code == 200, res.text


# --- races (FR-ACC-071) --------------------------------------------------------------------------


@pytest.mark.parametrize("what", ["password-reset", "mfa-reset"])
def test_FR_ACC_071_a_school_that_invites_at_this_moment_waits_for_the_reset(
    what: str, office: Office, other: Office, bff: Any, admin_engine: Engine
) -> None:
    """The reset has checked that the person is here alone, and has not committed: the other
    school's invitation waits, and then refuses a password this school holds."""
    person, _ = settled(office, bff)
    name = person["credential"]["sign_in_name"]
    ctx = context(office, office.clerk)
    later: dict[str, Any] = {}

    def invite() -> None:
        later["res"] = other.call(
            "POST",
            USERS,
            {"display_name": "Racing", "roles": ["teacher"], "existing_sign_in_name": name},
        )

    with tenant_session(office.tenant_id, office.clerk.user_id) as session:
        if what == "password-reset":
            people.reset_password(session, ctx, uuid.UUID(person["id"]), "one_time_password")
        else:
            people.reset_two_step(session, ctx, uuid.UUID(person["id"]))
        thread = threading.Thread(target=invite)
        thread.start()
        thread.join(1.5)
        assert thread.is_alive(), "the invitation waits for the reset"
    thread.join(20)
    res = later["res"]
    if what == "password-reset":
        assert (res.status_code, res.json()["code"]) == (409, "sign_in_not_set_up")
    else:
        assert res.status_code == 201, res.text


def test_FR_ACC_071_a_reset_that_comes_second_sees_the_invitation(
    office: Office, other: Office, bff: Any, admin_engine: Engine
) -> None:
    person, tokens = settled(office, bff)
    name = person["credential"]["sign_in_name"]
    ctx = context(other, other.clerk)
    body = PersonIn(display_name="Racing", roles=["teacher"], existing_sign_in_name=name)
    later: dict[str, Any] = {}

    def reset() -> None:
        later["res"] = change(office, "password-reset", person["id"])

    with tenant_session(other.tenant_id, other.clerk.user_id) as session:
        people.create_person(session, ctx, body)
        thread = threading.Thread(target=reset)
        thread.start()
        thread.join(1.5)
        assert thread.is_alive(), "the reset waits for the invitation"
    thread.join(20)
    assert (later["res"].status_code, later["res"].json()["code"]) == (409, "works_elsewhere")
    assert bff.call("GET", "/me", token=tokens["access_token"]).status_code == 200


def test_FR_ACC_071_a_promotion_at_this_moment_waits_for_the_reset(
    office: Office, bff: Any, admin_engine: Engine
) -> None:
    """A clerk may give a teacher a new password, not an owner: the owner's promotion of that
    teacher comes after the reset, or the reset sees it."""
    person, _ = settled(office, bff)
    path = f"{USERS}/{person['id']}/roles"
    later: dict[str, Any] = {}

    def promote() -> None:
        later["res"] = office.call("PUT", path, {"roles": ["owner"]}, who=office.owner)

    with tenant_session(office.tenant_id, office.clerk.user_id) as session:
        people.reset_password(
            session, context(office, office.clerk), uuid.UUID(person["id"]), "one_time_password"
        )
        thread = threading.Thread(target=promote)
        thread.start()
        thread.join(1.5)
        assert thread.is_alive()
    thread.join(20)
    assert later["res"].status_code == 200, later["res"].text
    refused = change(office, "password-reset", person["id"])
    assert (refused.status_code, refused.json()["code"]) == (403, "role_not_grantable")


def test_FR_ACC_071_two_clerks_add_the_same_name_at_once(
    office: Office, admin_engine: Engine
) -> None:
    """Both get somebody, with different sign-in names."""
    start, results = threading.Barrier(2), []

    def add() -> None:
        start.wait(10)
        results.append(
            office.call("POST", USERS, {"display_name": "Synthetic Twin", "roles": ["teacher"]})
        )

    threads = [threading.Thread(target=add) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert [r.status_code for r in results] == [201, 201], [r.text for r in results]
    assert len({r.json()["sign_in_name"] for r in results}) == 2


@pytest.fixture
def mail_on(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.config import EmailProviderKind, get_settings

    on = get_settings().model_copy(
        update={
            "email_provider": EmailProviderKind.FAKE,
            "email_from": "SchoolOS <no-reply@example.test>",
            "email_app_url": "https://app.example.test",
        }
    )
    assert on.email_enabled
    for module in (accounts, people):
        monkeypatch.setattr(module, "get_settings", lambda: on)
