"""Signing in step by step: password, codes, first password, links (ADR-0080; FR-ACC-006..014,
SEC-056). Real routes, tokens and Argon2 against PostgreSQL; each attack has its test."""

from __future__ import annotations

import datetime as dt
import sys
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id
from sqlalchemy import Engine, text

from app.core.config import get_settings
from app.identity import accounts, hashing, sign_in
from app.identity import auth_repository as repo
from app.identity.accounts import SYSTEM, Actor
from app.identity.auth_keys import key_ring
from app.identity.service_token import SERVICE_TOKEN_HEADER, issue_service_token

pytestmark = pytest.mark.db
A = sys.modules["sos_test_auth_support"]
GOOD, OTHER = A.GOOD_PASSWORD, A.OTHER_PASSWORD


@pytest.fixture
def argon(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The PHC string of every Argon2 check made (the time of an answer, counted)."""
    calls: list[str] = []
    real = hashing._verify

    def counted(material: bytes, phc: str) -> bool:
        calls.append(phc)
        return real(material, phc)

    monkeypatch.setattr(hashing, "_verify", counted)
    return calls


def _ticket(res: Any, status: str) -> str:
    assert res.status_code == 200, res.text
    body = res.json()
    assert (body["status"], body["tokens"]) == (status, None)
    ticket: str = body["ticket"]
    return ticket


def _refused(res: Any, status: int, code: str) -> dict[str, Any]:
    body: dict[str, Any] = res.json()
    assert (res.status_code, body["code"]) == (status, code), res.text
    return body


def _admin_sql(engine: Engine, sql: str, **params: Any) -> None:
    with engine.begin() as c:
        c.execute(text(sql), params)


# --- password -------------------------------------------------------------------------------------


def test_FR_ACC_006_right_password_signs_in_with_our_own_token(bff: Any) -> None:
    who = A.person()
    tokens = bff.signed_in(who.sign_in_name, GOOD)
    claims = jwt.decode(tokens["access_token"], options={"verify_signature": False})
    header = jwt.get_unverified_header(tokens["access_token"])
    assert (header["alg"], header["typ"]) == ("ES256", "at+jwt")
    assert set(claims) == {
        "iss", "aud", "sub", "sid", "auth_time", "iat", "exp", "token_use", "sos:mfa"
    }  # fmt: skip
    assert claims["iss"] == get_settings().staff_issuer
    assert (claims["aud"], claims["sub"]) == ("schoolos-staff", who.subject)
    assert (claims["token_use"], claims["sos:mfa"]) == ("access", False)
    assert claims["exp"] - claims["iat"] == 600
    assert tokens["subject"] == who.subject
    assert tokens["display_name"] == "Synthetic Person"
    me = bff.call("GET", "/me/security", token=tokens["access_token"])
    assert me.status_code == 200, me.text
    assert me.json()["sign_in_name"] == who.sign_in_name


def test_FR_ACC_006_names_are_not_case_sensitive_and_a_confirmed_email_works(bff: Any) -> None:
    mine = f"k{uuid.uuid4().hex[:8]}@example.test"
    who = A.person(email=mine, confirmed=True)
    bff.signed_in(f"  {who.sign_in_name.upper()} ", GOOD)
    bff.signed_in(mine.upper(), GOOD)
    unconfirmed = A.person(email=f"x{mine}")
    _refused(bff.sign_in(f"x{mine}", GOOD), 401, "invalid_credentials")
    bff.signed_in(unconfirmed.sign_in_name, GOOD)


def test_SEC_056_every_refused_sign_in_is_the_same_answer_after_one_argon2_check(
    make_bff: Any, argon: list[str], admin_engine: Engine
) -> None:
    wrong, off, late, empty = A.person(), A.person(), A.person(), A.person(password=None)
    accounts.disable_account(off.id, actor=SYSTEM)
    given = accounts.issue_one_time_password(late.id, actor=SYSTEM)
    _admin_sql(
        admin_engine,
        "UPDATE auth.credentials SET expires_at = now() - interval '1 second' "
        "WHERE account_id = :a",
        a=late.id,
    )
    cases = {
        "unknown": (f"nobody.{uuid.uuid4().hex[:8]}", GOOD),
        "wrong": (wrong.sign_in_name, OTHER),
        "switched off": (off.sign_in_name, GOOD),
        "expired one-time password": (late.sign_in_name, given.password),
        "no password yet": (empty.sign_in_name, GOOD),
        "a staff name on the operator page": (wrong.sign_in_name, GOOD),
    }
    answers = []
    for case, (name, password) in cases.items():
        argon.clear()
        realm = "operator" if "operator" in case else "staff"
        res = make_bff().sign_in(name, password, realm)
        body = {k: v for k, v in res.json().items() if k != "request_id"}
        answers.append((res.status_code, body))
        assert len(argon) == 1, f"{case}: {len(argon)} Argon2 checks"
        assert argon[0].startswith("$argon2id$v=19$m=19456,t=2,p=1$"), case
    assert answers[0][1]["code"] == "invalid_credentials"
    assert all(a == answers[0] for a in answers)


def test_FR_ACC_009_unknown_and_known_names_wait_alike(make_bff: Any, admin_engine: Engine) -> None:
    """The wait says nothing about the name, and a known person's schools learn of it."""
    known = A.person()
    seen = []
    for name in (known.sign_in_name, f"nobody.{uuid.uuid4().hex[:8]}"):
        browser = make_bff()
        codes = [browser.sign_in(name, OTHER).json()["code"] for _ in range(6)]
        waiting = browser.sign_in(name, GOOD)  # the right password does not help while waiting
        body = _refused(waiting, 429, "too_many_attempts")
        assert body["retry_after_s"] == body["retry_after"] == int(waiting.headers["Retry-After"])
        seen.append((codes, body["retry_after_s"], body["title"]))
    assert seen[0] == seen[1]
    [locked] = A.rows(
        admin_engine,
        "SELECT summary FROM auth.events WHERE account_id = :a AND action = 'auth.login.locked'",
        a=known.id,
    )
    assert locked["summary"]["scope"] == "account_address"


def test_FR_ACC_009_an_outsider_cannot_keep_someone_out_of_their_own_office(make_bff: Any) -> None:
    who = A.person()
    office = make_bff()
    office.signed_in(who.sign_in_name, GOOD)
    for _ in range(11):  # guesses from many addresses
        make_bff().sign_in(who.sign_in_name, OTHER)
    _refused(make_bff().sign_in(who.sign_in_name, GOOD), 429, "too_many_attempts")
    office.signed_in(who.sign_in_name, GOOD)


def test_FR_ACC_009_one_address_trying_many_names_waits(make_bff: Any) -> None:
    browser = make_bff()
    codes = [browser.sign_in(f"n{i}.{uuid.uuid4().hex[:6]}", OTHER).status_code for i in range(62)]
    assert codes[:61] == [401] * 61
    assert codes[61] == 429


def test_SEC_056_a_burst_of_parallel_guesses_is_bounded(make_bff: Any, argon: list[str]) -> None:
    who = A.person()

    def guess(_: int) -> int:
        status: int = make_bff().sign_in(who.sign_in_name, OTHER).status_code
        return status

    with ThreadPoolExecutor(16) as pool:
        codes = list(pool.map(guess, range(30)))
    assert len(argon) <= 10, "at most 10 checks a minute per name, however parallel"
    assert set(codes) <= {401, 429}


def test_SEC_056_argon2_checks_at_once_are_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    gate = hashing.HashGate(at_once=2, waiting=1, wait_s=0.05)
    running, release = threading.Semaphore(0), threading.Event()

    def hold() -> None:
        with gate.slot():
            running.release()
            release.wait(5)

    threads = [threading.Thread(target=hold) for _ in range(2)]
    for t in threads:
        t.start()
    for _ in threads:
        running.acquire()
    with pytest.raises(Exception, match="Many people are signing in") as waited, gate.slot():
        pass
    assert getattr(waited.value, "code", "") == "busy"
    release.set()
    for t in threads:
        t.join()
    with gate.slot():
        pass  # places are given back
    del monkeypatch


def test_FR_ACC_003_old_numbers_or_pepper_are_replaced_at_the_next_sign_in(
    bff: Any, admin_engine: Engine
) -> None:
    who = A.person()
    before = A.rows(admin_engine, "SELECT * FROM auth.credentials WHERE account_id = :a", a=who.id)
    weak = Argon2id(
        salt=b"s" * 16, length=32, iterations=1, lanes=1, memory_cost=8192
    ).derive_phc_encoded(hashing._peppered(GOOD, key_ring().current("password-pepper")))
    _admin_sql(
        admin_engine,
        "UPDATE auth.credentials SET password_hash = :h WHERE account_id = :a",
        h=weak,
        a=who.id,
    )
    bff.signed_in(who.sign_in_name, GOOD)
    after = A.rows(admin_engine, "SELECT * FROM auth.credentials WHERE account_id = :a", a=who.id)
    assert after[0]["password_hash"].startswith("$argon2id$v=19$m=19456,t=2,p=1$")
    assert after[0]["set_at"] == before[0]["set_at"], "the person did not change it"
    bff.signed_in(who.sign_in_name, GOOD)


def test_SEC_056_a_password_changed_during_the_check_does_not_sign_in(
    bff: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    who = A.person()
    real = hashing.check_password

    def slow(password: str, stored: Any) -> Any:
        result = real(password, stored)
        accounts.issue_one_time_password(who.id, actor=SYSTEM)
        return result

    monkeypatch.setattr(sign_in, "check_password", slow)
    _refused(bff.sign_in(who.sign_in_name, GOOD), 401, "invalid_credentials")


# --- the surface ----------------------------------------------------------------------------------


def test_FR_ACC_006_without_a_service_token_there_is_no_sign_in(bff: Any, auth_app: Any) -> None:
    from fastapi.testclient import TestClient

    client = TestClient(auth_app)
    body = {"realm": "staff", "identifier": "a.b", "password": "x"}
    used = issue_service_token()
    assert (
        client.post(
            "/api/v1/auth/sign-in", json=body, headers={SERVICE_TOKEN_HEADER: used}
        ).status_code
        == 401
    )
    for headers in (
        {},
        {SERVICE_TOKEN_HEADER: "junk"},
        {SERVICE_TOKEN_HEADER: used},  # replayed
        {SERVICE_TOKEN_HEADER: issue_service_token(), "Authorization": "Bearer x"},
    ):
        res = client.post("/api/v1/auth/sign-in", json=body, headers=headers)
        assert (res.status_code, res.json()["code"]) == (404, "not_found")
        assert "detail" not in res.json()


# --- two-step -------------------------------------------------------------------------------------


def test_FR_ACC_010_two_step_needs_the_code_and_spends_it(bff: Any) -> None:
    who = A.person()
    app, _ = bff.enrol(bff.signed_in(who.sign_in_name, GOOD)["access_token"])
    ticket = _ticket(bff.sign_in(who.sign_in_name, GOOD), "mfa_required")
    code = app.code()
    done = bff.post("/auth/mfa", {"ticket": ticket, "code": code})
    assert done.json()["status"] == "signed_in"
    claims = jwt.decode(done.json()["tokens"]["access_token"], options={"verify_signature": False})
    assert claims["sos:mfa"] is True
    # The ticket is spent, and so is the code.
    _refused(bff.post("/auth/mfa", {"ticket": ticket, "code": app.code()}), 401, "ticket_invalid")
    again = _ticket(bff.sign_in(who.sign_in_name, GOOD), "mfa_required")
    _refused(bff.post("/auth/mfa", {"ticket": again, "code": code}), 401, "invalid_code")


def test_SEC_056_one_code_typed_twice_at_once_signs_in_once(make_bff: Any) -> None:
    who, browser = A.person(), make_bff()
    app, _ = browser.enrol(browser.signed_in(who.sign_in_name, GOOD)["access_token"])
    tickets = [_ticket(browser.sign_in(who.sign_in_name, GOOD), "mfa_required") for _ in range(4)]
    code = app.code()
    with ThreadPoolExecutor(4) as pool:
        codes = list(
            pool.map(
                lambda t: make_bff().post("/auth/mfa", {"ticket": t, "code": code}).status_code,
                tickets,
            )
        )
    assert sorted(codes) == [200, 401, 401, 401]


def test_FR_ACC_011_recovery_codes_work_once_each(bff: Any, admin_engine: Engine) -> None:
    who = A.person()
    _, codes = bff.enrol(bff.signed_in(who.sign_in_name, GOOD)["access_token"])
    assert len(codes) == len(set(codes)) == 10
    for typed, status in ((codes[0].upper().replace("-", " "), 200), (codes[0], 401)):
        ticket = _ticket(bff.sign_in(who.sign_in_name, GOOD), "mfa_required")
        assert bff.post("/auth/mfa", {"ticket": ticket, "code": typed}).status_code == status
    assert "auth.recovery_code.used" in A.events(admin_engine, who)
    stored = A.rows(
        admin_engine,
        "SELECT digest, used_at FROM auth.recovery_codes WHERE account_id = :a",
        a=who.id,
    )
    assert sum(r["used_at"] is not None for r in stored) == 1
    assert all(len(r["digest"]) == 32 for r in stored)


def test_FR_ACC_009_wrong_codes_wait_per_account_and_kill_the_ticket(
    make_bff: Any, admin_engine: Engine
) -> None:
    who, browser = A.person(), make_bff()
    app, _ = browser.enrol(browser.signed_in(who.sign_in_name, GOOD)["access_token"])
    ticket = _ticket(browser.sign_in(who.sign_in_name, GOOD), "mfa_required")
    for _ in range(6):
        res = make_bff().post("/auth/mfa", {"ticket": ticket, "code": "000000"})
        _refused(res, 401, "invalid_code")
    # Another address and another ticket do not help: the wait is the account's.
    fresh = _ticket(browser.sign_in(who.sign_in_name, GOOD), "mfa_required")
    _refused(
        make_bff().post("/auth/mfa", {"ticket": fresh, "code": app.code()}),
        429,
        "too_many_attempts",
    )
    assert "auth.login.locked" in A.events(admin_engine, who)
    _admin_sql(
        admin_engine, "UPDATE auth.tickets SET failures = 10 WHERE account_id = :a", a=who.id
    )
    _refused(
        make_bff().post("/auth/mfa", {"ticket": ticket, "code": "000000"}), 401, "ticket_invalid"
    )


def test_FR_ACC_008_a_role_that_needs_two_step_sets_it_up_before_the_session(
    bff: Any, admin_engine: Engine, school: uuid.UUID
) -> None:
    who = A.person()
    A.link_member(admin_engine, who, school, "principal")
    ticket = _ticket(bff.sign_in(who.sign_in_name, GOOD), "mfa_setup_required")
    # A ticket is for its own step only.
    _refused(bff.post("/auth/mfa", {"ticket": ticket, "code": "123456"}), 401, "ticket_invalid")
    first = bff.post("/auth/mfa/setup", {"ticket": ticket}).json()
    second = bff.post("/auth/mfa/setup", {"ticket": ticket}).json()
    assert first["secret"] != second["secret"]
    assert second["otpauth_uri"].startswith("otpauth://totp/SchoolOS:")
    assert second["qr_svg"].startswith("<svg ")
    old = A.App(A.base32_secret(first["secret"]))
    _refused(
        bff.post("/auth/mfa/setup/confirm", {"ticket": ticket, "code": old.code()}),
        401,
        "invalid_code",
    )
    app = A.App(A.base32_secret(second["secret"]))
    done = bff.post("/auth/mfa/setup/confirm", {"ticket": ticket, "code": app.code()})
    assert done.status_code == 200, done.text
    assert len(done.json()["recovery_codes"]) == 10
    assert done.json()["next"]["tokens"]["mfa"] is True
    _ticket(bff.sign_in(who.sign_in_name, GOOD), "mfa_required")


def test_FR_ACC_008_an_open_invitation_to_a_privileged_role_counts(
    bff: Any, admin_engine: Engine, school: uuid.UUID
) -> None:
    who = A.person()
    A.link_member(admin_engine, who, school, "owner", status="invited")
    _ticket(bff.sign_in(who.sign_in_name, GOOD), "mfa_setup_required")
    teacher = A.person()
    A.link_member(admin_engine, teacher, school, "teacher")
    bff.signed_in(teacher.sign_in_name, GOOD)


def test_FR_ACC_008_every_operator_needs_two_step(bff: Any) -> None:
    op = A.person(realm="operator")
    ticket = _ticket(bff.sign_in(op.email, GOOD, "operator"), "mfa_setup_required")
    setup = bff.post("/auth/mfa/setup", {"ticket": ticket}).json()
    app = A.App(A.base32_secret(setup["secret"]))
    done = bff.post("/auth/mfa/setup/confirm", {"ticket": ticket, "code": app.code()}).json()
    claims = jwt.decode(done["next"]["tokens"]["access_token"], options={"verify_signature": False})
    assert (claims["iss"], claims["aud"]) == (get_settings().operator_issuer, "schoolos-operator")


def test_SEC_056_an_old_setup_ticket_cannot_replace_a_new_authenticator(
    bff: Any, admin_engine: Engine, school: uuid.UUID
) -> None:
    """Two sign-ins before two-step is on give two set-up tickets: once one of them set it up, the
    other (someone who knows the password) must not."""
    who = A.person()
    A.link_member(admin_engine, who, school, "owner")
    mine = _ticket(bff.sign_in(who.sign_in_name, GOOD), "mfa_setup_required")
    theirs = _ticket(bff.sign_in(who.sign_in_name, GOOD), "mfa_setup_required")
    app = A.App(A.base32_secret(bff.post("/auth/mfa/setup", {"ticket": mine}).json()["secret"]))
    # The other ticket cannot confirm the authenticator this one was shown.
    _refused(
        bff.post("/auth/mfa/setup/confirm", {"ticket": theirs, "code": app.code()}),
        401,
        "invalid_code",
    )
    assert (
        bff.post("/auth/mfa/setup/confirm", {"ticket": mine, "code": app.code()}).status_code == 200
    )
    _refused(bff.post("/auth/mfa/setup", {"ticket": theirs}), 401, "ticket_invalid")
    _refused(
        bff.post("/auth/mfa/setup/confirm", {"ticket": theirs, "code": app.code()}),
        401,
        "ticket_invalid",
    )


def test_SEC_056_tickets_end_after_ten_minutes_and_are_not_forged_or_mixed(
    bff: Any, admin_engine: Engine
) -> None:
    who, other = A.person(), A.person()
    app, _ = bff.enrol(bff.signed_in(who.sign_in_name, GOOD)["access_token"])
    bff.enrol(bff.signed_in(other.sign_in_name, GOOD)["access_token"])
    ticket = _ticket(bff.sign_in(who.sign_in_name, GOOD), "mfa_required")
    theirs = _ticket(bff.sign_in(other.sign_in_name, GOOD), "mfa_required")
    # My code with someone else's ticket is nothing.
    _refused(bff.post("/auth/mfa", {"ticket": theirs, "code": app.code()}), 401, "invalid_code")
    flipped = ticket[:-2] + ("AA" if ticket[-2:] != "AA" else "BB")
    for junk in (flipped, "st_", "x" * 90, ticket.replace("st_", "sl_"), "st_é" + "a" * 60):
        _refused(bff.post("/auth/mfa", {"ticket": junk, "code": "123456"}), 401, "ticket_invalid")
    _admin_sql(
        admin_engine, "UPDATE auth.tickets SET expires_at = now() WHERE account_id = :a", a=who.id
    )
    _refused(bff.post("/auth/mfa", {"ticket": ticket, "code": app.code()}), 401, "ticket_invalid")


def test_SEC_056_a_new_password_or_a_switched_off_account_kills_open_tickets(bff: Any) -> None:
    for change in (
        lambda a: accounts.issue_one_time_password(a, actor=SYSTEM),
        lambda a: accounts.disable_account(a, actor=SYSTEM),
        lambda a: accounts.reset_two_step(a, actor=SYSTEM),
    ):
        who = A.person()
        app, _ = bff.enrol(bff.signed_in(who.sign_in_name, GOOD)["access_token"])
        ticket = _ticket(bff.sign_in(who.sign_in_name, GOOD), "mfa_required")
        change(who.id)
        _refused(
            bff.post("/auth/mfa", {"ticket": ticket, "code": app.code()}), 401, "ticket_invalid"
        )


# --- one-time password ----------------------------------------------------------------------------


def test_FR_ACC_007_a_one_time_password_must_be_changed_first(
    bff: Any, admin_engine: Engine
) -> None:
    who = A.person(password=None)
    given = accounts.issue_one_time_password(who.id, actor=Actor("admin", uuid.uuid4()))
    assert given.sign_in_name == who.sign_in_name
    assert given.password not in repr(given)
    assert given.expires_at - repo.now() > dt.timedelta(days=6, hours=23)
    typed = given.password.replace("-", "").upper()
    ticket = _ticket(bff.sign_in(who.sign_in_name, typed), "password_change_required")
    for bad, reason in (
        ("short-one", "too_short"),
        ("password123456", "common_password"),
        (f"garden {who.sign_in_name.split('.')[0]} 77 fig", "context_word"),
        (given.password, "same_as_before"),
    ):
        res = bff.post("/auth/password/first", {"ticket": ticket, "new_password": bad})
        assert reason in _refused(res, 422, "password_not_allowed")["reasons"], bad
        assert bad not in res.text
    done = bff.post("/auth/password/first", {"ticket": ticket, "new_password": GOOD})
    assert done.json()["status"] == "signed_in"
    _refused(
        bff.post("/auth/password/first", {"ticket": ticket, "new_password": OTHER}),
        401,
        "ticket_invalid",
    )
    _refused(bff.sign_in(who.sign_in_name, given.password), 401, "invalid_credentials")
    bff.signed_in(who.sign_in_name, GOOD)


def test_SEC_056_an_admins_new_password_does_not_skip_two_step(bff: Any) -> None:
    """The code comes before the new password: whoever read the slip changes nothing without it."""
    who = A.person()
    app, _ = bff.enrol(bff.signed_in(who.sign_in_name, GOOD)["access_token"])
    given = accounts.issue_one_time_password(who.id, actor=SYSTEM)
    ticket = _ticket(bff.sign_in(who.sign_in_name, given.password), "mfa_required")
    _refused(
        bff.post("/auth/password/first", {"ticket": ticket, "new_password": OTHER}),
        401,
        "ticket_invalid",
    )
    change = _ticket(
        bff.post("/auth/mfa", {"ticket": ticket, "code": app.code()}), "password_change_required"
    )
    done = bff.post("/auth/password/first", {"ticket": change, "new_password": OTHER}).json()
    assert done["tokens"]["mfa"] is True


# --- links ----------------------------------------------------------------------------------------


def _link(account: Any) -> str:
    url, _ = accounts.make_setup_link(account.id, actor=SYSTEM)
    assert "/set-password#token=" in url
    return url.split("#token=")[1]


def test_FR_ACC_013_a_setup_link_sets_the_password_once(bff: Any, admin_engine: Engine) -> None:
    who = A.person(password=None)
    token = _link(who)
    for _ in range(2):  # a mail scanner opening it uses nothing
        seen = bff.post("/auth/links/inspect", {"token": token})
        assert seen.json() == {
            "purpose": "setup",
            "realm": "staff",
            "sign_in_name": who.sign_in_name,
        }
    bad = bff.post("/auth/links/redeem", {"token": token, "new_password": "qwertyuiop12"})
    _refused(bad, 422, "password_not_allowed")
    done = bff.post("/auth/links/redeem", {"token": token, "new_password": GOOD})
    assert done.json()["status"] == "signed_in", done.text
    _refused(
        bff.post("/auth/links/redeem", {"token": token, "new_password": OTHER}), 404, "link_invalid"
    )
    _refused(bff.post("/auth/links/inspect", {"token": token}), 404, "link_invalid")
    bff.signed_in(who.sign_in_name, GOOD)
    assert "auth.password.set" in A.events(admin_engine, who)
    # A link handed over in person proves no address.
    assert "auth.email.confirmed" not in A.events(admin_engine, who)


def test_SEC_056_of_two_concurrent_redeems_one_wins(make_bff: Any) -> None:
    who = A.person(password=None)
    token = _link(who)
    passwords = [f"{GOOD}-{i}" for i in range(6)]

    def redeem(password: str) -> tuple[int, str]:
        body = {"token": token, "new_password": password}
        return make_bff().post("/auth/links/redeem", body).status_code, password

    with ThreadPoolExecutor(6) as pool:
        results = list(pool.map(redeem, passwords))
    winners = [p for status, p in results if status == 200]
    assert len(winners) == 1, results
    assert {status for status, _ in results} == {200, 404}
    make_bff().signed_in(who.sign_in_name, winners[0])


def test_SEC_056_old_replaced_foreign_and_switched_off_links_are_404(
    bff: Any, admin_engine: Engine
) -> None:
    who = A.person()
    first, second = _link(who), _link(who)
    _refused(bff.post("/auth/links/inspect", {"token": first}), 404, "link_invalid")
    _admin_sql(
        admin_engine, "UPDATE auth.links SET expires_at = now() WHERE account_id = :a", a=who.id
    )
    _refused(bff.post("/auth/links/inspect", {"token": second}), 404, "link_invalid")
    third = _link(who)
    accounts.disable_account(who.id, actor=SYSTEM)
    _refused(
        bff.post("/auth/links/redeem", {"token": third, "new_password": OTHER}), 404, "link_invalid"
    )
    # A link is not a ticket and a ticket is not a link.
    _refused(
        bff.post("/auth/links/inspect", {"token": "sl_" + third[3:][::-1]}), 404, "link_invalid"
    )


def test_SEC_056_a_reset_never_skips_two_step_and_ends_every_session(bff: Any) -> None:
    who = A.person()
    tokens = bff.signed_in(who.sign_in_name, GOOD)
    app, _ = bff.enrol(tokens["access_token"])
    done = bff.post("/auth/links/redeem", {"token": _link(who), "new_password": OTHER})
    ticket = _ticket(done, "mfa_required")
    _refused(
        bff.post("/auth/refresh", {"refresh_token": tokens["refresh_token"]}), 401, "session_ended"
    )
    ok = bff.post("/auth/mfa", {"ticket": ticket, "code": app.code()}).json()
    assert ok["tokens"]["mfa"] is True


def test_FR_ACC_013_forgot_password_answers_alike_and_mails_only_a_confirmed_address(
    bff: Any, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.core.config import EmailProviderKind

    on = get_settings().model_copy(update={"email_provider": EmailProviderKind.FAKE})
    monkeypatch.setattr(sign_in, "get_settings", lambda: on)
    tag = uuid.uuid4().hex[:8]
    good = A.person(email=f"good.{tag}@example.test", confirmed=True)
    unconfirmed = A.person(email=f"typo.{tag}@example.test")
    off = A.person(email=f"off.{tag}@example.test", confirmed=True)
    accounts.disable_account(off.id, actor=SYSTEM)
    answers = []
    for name in (
        good.email, good.sign_in_name, unconfirmed.sign_in_name, unconfirmed.email, off.email,
        f"nobody.{tag}",
    ):  # fmt: skip
        res = bff.post("/auth/password/forgot", {"realm": "staff", "identifier": name})
        answers.append((res.status_code, res.json()))
    assert answers == [(202, {"status": "accepted", "email_enabled": False})] * 6

    def links(account: Any) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = A.rows(
            admin_engine,
            "SELECT * FROM auth.links WHERE account_id = :a ORDER BY created_at",
            a=account.id,
        )
        return found

    mine = links(good)
    assert [(r["purpose"], r["delivery"], r["used_at"] is None) for r in mine] == [
        ("reset", "queued", False),  # replaced by the next one
        ("reset", "queued", True),
    ]
    assert mine[1]["expires_at"] - mine[1]["created_at"] == dt.timedelta(minutes=30)
    assert links(unconfirmed) == links(off) == []
    # Nobody's mailbox is flooded: three in fifteen minutes per typed name, then silence.
    for _ in range(4):
        res = bff.post("/auth/password/forgot", {"realm": "staff", "identifier": good.email})
        assert res.status_code == 202
    assert len(links(good)) == 4


def test_FR_QA5_015_forgot_password_says_when_no_link_is_ever_sent_here(
    bff: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.core.config import EmailProviderKind
    from app.identity import auth_api

    known, unknown = A.person(email=f"k{uuid.uuid4().hex[:8]}@example.test", confirmed=True), "x.y"

    def asked(name: str) -> bool:
        res = bff.post("/auth/password/forgot", {"realm": "staff", "identifier": name})
        assert res.status_code == 202
        enabled: bool = res.json()["email_enabled"]
        return enabled

    assert [asked(known.sign_in_name), asked(unknown)] == [False, False]
    on = get_settings().model_copy(update={"email_provider": EmailProviderKind.FAKE})
    monkeypatch.setattr(auth_api, "get_settings", lambda: on)
    # It is about this deployment, never about the name.
    assert [asked(known.sign_in_name), asked(unknown)] == [True, True]


# --- local convenience ----------------------------------------------------------------------------


def test_FR_ACC_014_assumed_two_step_is_for_local_and_ci_only(
    bff: Any, admin_engine: Engine, school: uuid.UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.core.config import Environment

    who = A.person()
    A.link_member(admin_engine, who, school, "owner")
    assumed = get_settings().model_copy(update={"auth_local_mfa": "assumed"})
    monkeypatch.setattr(sign_in, "get_settings", lambda: assumed)
    assert bff.signed_in(who.sign_in_name, GOOD)["mfa"] is True
    # Even settings built around their guard do not count in production.
    prod = assumed.model_copy(update={"env": Environment.PROD})
    monkeypatch.setattr(sign_in, "get_settings", lambda: prod)
    assert sign_in._mfa_assumed() is False
