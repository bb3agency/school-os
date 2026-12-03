"""An independent attack on SchoolOS's own accounts (ADR-0080; SEC-056): each test is an attack that
worked once, or one that was tried and did not. FR-ACC-025..029."""

from __future__ import annotations

import sys
import threading
import uuid
from collections.abc import Callable
from functools import partial
from typing import Any

import pytest
from sqlalchemy import Engine

from app.core.config import EmailProviderKind, get_settings
from app.core.db import auth_session
from app.identity import accounts, sign_in
from app.identity import auth_repository as repo
from app.identity.accounts import SYSTEM

pytestmark = pytest.mark.db
A = sys.modules["sos_test_auth_support"]
GOOD, OTHER = A.GOOD_PASSWORD, A.OTHER_PASSWORD
THIRD = "walnut-harbour-sitar-27"


@pytest.fixture
def mail_on(monkeypatch: pytest.MonkeyPatch) -> None:
    on = get_settings().model_copy(update={"email_provider": EmailProviderKind.FAKE})
    for module in (accounts, sign_in):
        monkeypatch.setattr(module, "get_settings", lambda: on)


def _address() -> str:
    return f"x{uuid.uuid4().hex[:10]}@example.test"


def _newest_link(admin: Engine, account_id: uuid.UUID, purpose: str) -> str:
    """The link as its e-mail has it, whatever happened to it since."""
    [row, *_] = A.rows(
        admin,
        "SELECT id FROM auth.links WHERE account_id = :a AND purpose = :p ORDER BY created_at DESC",
        a=account_id,
        p=purpose,
    )
    with auth_session() as session:
        link = repo.get_link(session, row["id"])
        assert link is not None
        return accounts.link_url(link).split("#token=")[1]


def _choose(bff: Any, given: accounts.OneTimePassword, password: str) -> Any:
    ticket = bff.sign_in(given.sign_in_name, given.password).json()["ticket"]
    done = bff.post("/auth/password/first", {"ticket": ticket, "new_password": password})
    assert done.status_code == 200, done.text
    return done.json()


def _at_once(*calls: Callable[[], Any]) -> list[Any]:
    gate = threading.Barrier(len(calls))
    out: list[Any] = [None] * len(calls)

    def run(i: int, call: Callable[[], Any]) -> None:
        gate.wait()
        out[i] = call()

    threads = [threading.Thread(target=run, args=(i, c)) for i, c in enumerate(calls)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return out


# --- keeping a foothold through the account's e-mail address --------------------------------------


def _own_password(bff: Any, who: Any, _access: str) -> None:
    mine = bff.signed_in(who.sign_in_name, GOOD)["access_token"]
    body = {"current_password": GOOD, "new_password": OTHER}
    assert bff.post("/me/password", body, token=mine).status_code == 204


OUT: dict[str, Callable[[Any, Any, str], object]] = {
    "a new password": _own_password,
    "sign out everywhere": lambda b, _, t: b.post("/me/sign-out-everywhere", token=t),
    "a one-time password": lambda _, who, __: accounts.issue_one_time_password(
        who.id, actor=SYSTEM
    ),
    "signed out by the office": lambda _, who, __: accounts.end_sessions(who.id, actor=SYSTEM),
    "another school": lambda _, who, __: accounts.check_ready_for_another_school(who.id),
}


@pytest.mark.parametrize("way", OUT)
def test_FR_ACC_025_an_address_asked_for_before_does_not_come_after(
    way: str, make_bff: Any, admin_engine: Engine, mail_on: None
) -> None:
    """Somebody who was in the account asks to confirm their own address and waits. The person gets
    the account back; the link must not give it away again."""
    who, thief = A.person(), _address()
    stolen = make_bff().signed_in(who.sign_in_name, GOOD)["access_token"]
    sent = make_bff().post("/me/email/verify", {"email": thief}, token=stolen)
    assert sent.status_code == 202
    link = _newest_link(admin_engine, who.id, "verify_email")
    OUT[way](make_bff(), who, stolen)
    late = make_bff().post("/auth/links/redeem", {"token": link})
    assert (late.status_code, late.json().get("code")) == (404, "link_invalid")
    sign_in.request_reset("staff", thief, request_id=None)
    sql = "SELECT id FROM auth.links WHERE account_id = :a AND purpose = 'reset'"
    assert A.rows(admin_engine, sql, a=who.id) == []


def test_FR_ACC_026_a_one_time_password_makes_the_address_unconfirmed(
    make_bff: Any, admin_engine: Engine, mail_on: None
) -> None:
    """An office adds a teacher with a mailbox of its own, opens the link itself and then hands the
    teacher a slip. The teacher later joins another school, where that mailbox must open nothing."""
    planted = _address()
    who = A.person(password=None, email=planted)
    accounts.send_setup_link(who.id, actor=SYSTEM)
    link = _newest_link(admin_engine, who.id, "setup")
    opened = make_bff().post("/auth/links/redeem", {"token": link, "new_password": GOOD})
    assert opened.json()["status"] == "signed_in"
    given = accounts.issue_one_time_password(who.id, actor=SYSTEM)
    assert _choose(make_bff(), given, OTHER)["status"] == "signed_in"
    accounts.check_ready_for_another_school(who.id)

    sign_in.request_reset("staff", given.sign_in_name, request_id=None)
    sign_in.request_reset("staff", planted, request_id=None)
    sql = "SELECT id FROM auth.links WHERE account_id = :a AND purpose = 'reset'"
    assert A.rows(admin_engine, sql, a=who.id) == []
    assert make_bff().sign_in(planted, OTHER).status_code == 401
    seen = accounts.get_account(who.id)
    assert seen is not None
    assert (seen.email, seen.email_confirmed) == (planted, False)


# --- tickets, links, codes: mixed, replayed and raced ---------------------------------------------


def test_SEC_056_no_secret_of_one_step_opens_another(
    make_bff: Any, admin_engine: Engine, mail_on: None
) -> None:
    bff = make_bff()
    teacher, waiting, boss = A.person(), A.person(password=None), A.person(realm="operator")
    tokens = bff.signed_in(teacher.sign_in_name, GOOD)
    given = accounts.issue_one_time_password(waiting.id, actor=SYSTEM)
    first = bff.sign_in(given.sign_in_name, given.password).json()["ticket"]
    setup = bff.sign_in(boss.email, GOOD, "operator").json()["ticket"]
    assert bff.post("/me/email/verify", {"email": _address()}, token=tokens["access_token"])
    link = _newest_link(admin_engine, teacher.id, "verify_email")
    ticket_routes = {
        "/auth/mfa": ({"code": "123456"}, None),
        "/auth/mfa/setup": ({}, setup),
        "/auth/mfa/setup/confirm": ({"code": "123456"}, setup),
        "/auth/password/first": ({"new_password": THIRD}, first),
    }
    secrets = [first, setup, link, tokens["refresh_token"]]
    for path, (body, own) in ticket_routes.items():
        for secret in secrets:
            # The same 52 bytes under the prefix the route wants are not ours either.
            for tried in {secret, "st_" + secret[3:]} - {own}:
                res = make_bff().post(path, {**body, "ticket": tried})
                assert (res.status_code, res.json()["code"]) == (401, "ticket_invalid"), path
    for secret in [first, setup, tokens["refresh_token"]]:
        for tried in (secret, "sl_" + secret[3:]):
            res = make_bff().post("/auth/links/redeem", {"token": tried, "new_password": THIRD})
            assert res.status_code == 404
    for secret in [first, setup, link]:
        for prefix in (secret[:3], "sr_", "ss_"):
            res = make_bff().post("/auth/refresh", {"refresh_token": prefix + secret[3:]})
            assert (res.status_code, res.json()["code"]) == (401, "session_ended")
    # A token of one kind is no bearer token, and nothing above hurt the real ones.
    for secret in secrets:
        assert bff.call("GET", "/me/security", token=secret).status_code == 401
    assert bff.post("/auth/refresh", {"refresh_token": tokens["refresh_token"]}).status_code == 200


def test_SEC_056_one_recovery_code_at_once_in_two_places_works_once(make_bff: Any) -> None:
    who = A.person()
    bff = make_bff()
    access = bff.signed_in(who.sign_in_name, GOOD)["access_token"]
    _, codes = bff.enrol(access)
    ticket = make_bff().sign_in(who.sign_in_name, GOOD).json()["ticket"]
    one, two = make_bff(), make_bff()
    out = _at_once(
        lambda: one.post("/auth/mfa", {"ticket": ticket, "code": codes[0]}).status_code,
        lambda: (
            two.post(
                "/auth/step-up", {"password": GOOD, "code": codes[0]}, token=access
            ).status_code
        ),
    )
    assert sorted(out) == [200, 401]


def test_SEC_056_a_one_time_password_used_twice_at_once_gives_one_password(make_bff: Any) -> None:
    """Whoever finds the slip and the person, at the same moment."""
    given = accounts.issue_one_time_password(A.person(password=None).id, actor=SYSTEM)
    tickets = [
        make_bff().sign_in(given.sign_in_name, given.password).json()["ticket"] for _ in range(2)
    ]
    one, two = make_bff(), make_bff()

    def choose(bff: Any, ticket: str, password: str) -> int:
        body = {"ticket": ticket, "new_password": password}
        return int(bff.post("/auth/password/first", body).status_code)

    out = _at_once(
        lambda: choose(one, tickets[0], OTHER),
        lambda: choose(two, tickets[1], THIRD),
    )
    assert sorted(out) == [200, 401]
    works = [make_bff().sign_in(given.sign_in_name, p).status_code for p in (OTHER, THIRD)]
    assert sorted(works) == [200, 401]


def test_SEC_056_a_refresh_at_the_moment_of_a_reset_leaves_no_session(
    make_bff: Any, admin_engine: Engine
) -> None:
    for _ in range(5):
        who, bff = A.person(), make_bff()
        tokens = bff.signed_in(who.sign_in_name, GOOD)
        body = {"refresh_token": tokens["refresh_token"]}
        refreshed, _given = _at_once(
            partial(bff.post, "/auth/refresh", body),
            partial(accounts.issue_one_time_password, who.id, actor=SYSTEM),
        )
        if refreshed.status_code == 200:
            newer = refreshed.json()
            assert bff.call("GET", "/me/security", token=newer["access_token"]).status_code == 401
            again = bff.post("/auth/refresh", {"refresh_token": newer["refresh_token"]})
            assert again.status_code == 401
        sql = "SELECT id FROM auth.sessions WHERE account_id = :a AND ended_at IS NULL"
        assert A.rows(admin_engine, sql, a=who.id) == []


@pytest.mark.parametrize("odd", ["\x00", "\u202e", "%", "' OR 1=1 --", "\ufdfa" * 200, "a" * 254])
def test_SEC_056_odd_characters_say_nothing_about_a_name(odd: str, make_bff: Any) -> None:
    who = A.person()
    known = make_bff().sign_in((who.sign_in_name + odd)[:254], GOOD)
    unknown = make_bff().sign_in((f"n{uuid.uuid4().hex[:10]}.synth" + odd)[:254], GOOD)
    assert known.status_code == unknown.status_code != 500
    assert known.json()["code"] == unknown.json()["code"]
    asked = [
        make_bff().post("/auth/password/forgot", {"realm": "staff", "identifier": (n + odd)[:254]})
        for n in (who.sign_in_name, "nobody.synth")
    ]
    assert asked[0].status_code == asked[1].status_code != 500


# --- addresses ------------------------------------------------------------------------------------


def test_FR_ACC_027_one_ipv6_network_is_one_address(make_bff: Any) -> None:
    """A home or a rented server has 2^64 IPv6 addresses. Trying one password on many names from a
    new one each time must wait like trying it from one address."""
    net = f"2001:db8:{uuid.uuid4().hex[:4]}:{uuid.uuid4().hex[:4]}"
    codes = []
    for n in range(64):
        bff = make_bff(f"{net}::{n + 1:x}")
        codes.append(bff.sign_in(f"n{uuid.uuid4().hex[:10]}.synth", GOOD).status_code)
    assert codes[0] == 401
    assert codes[-1] == 429
    neighbour = make_bff("2001:db8:ffff:1::1").sign_in(f"n{uuid.uuid4().hex[:10]}.synth", GOOD)
    assert neighbour.status_code == 401
