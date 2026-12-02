"""Ended sessions stop on the next request, and the caps kept in the database (ADR-0080 "Relation to
ADR-0030"; FR-ACC-022..024; SEC-056)."""

from __future__ import annotations

import sys
import uuid
from collections.abc import Callable
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.authz import kv
from app.core.config import EmailProviderKind, get_settings
from app.identity import accounts, ended_sessions, sign_in
from app.identity.accounts import SYSTEM
from app.notifications import account_emails, email

pytestmark = pytest.mark.db
A = sys.modules["sos_test_auth_support"]
GOOD, OTHER = A.GOOD_PASSWORD, A.OTHER_PASSWORD


class DownKV(kv.InMemoryKV):
    """Valkey that cannot be reached."""

    def get(self, key: str) -> bytes | None:
        raise kv.KVUnavailable(key)

    def set(self, key: str, value: bytes, *, ttl_s: int, nx: bool = False) -> bool:
        raise kv.KVUnavailable(key)


def _refused(res: Any, status: int, code: str) -> None:
    assert (res.status_code, res.json()["code"]) == (status, code), res.text


# --- ended sessions -------------------------------------------------------------------------------


def _change_password(bff: Any, _: Any, tokens: Any) -> None:
    body = {"current_password": GOOD, "new_password": OTHER}
    other = bff.signed_in(_.sign_in_name, GOOD)
    assert bff.post("/me/password", body, token=other["access_token"]).status_code == 204


WAYS: dict[str, Callable[[Any, Any, Any], object]] = {
    "sign out": lambda b, _, t: b.post("/auth/revoke", {"refresh_token": t["refresh_token"]}),
    "everywhere": lambda b, _, t: b.post("/me/sign-out-everywhere", token=t["access_token"]),
    "password changed": _change_password,
    "one-time": lambda _, who, __: accounts.issue_one_time_password(who.id, actor=SYSTEM),
    "two-step reset": lambda _, who, __: accounts.reset_two_step(who.id, actor=SYSTEM),
    "switched off": lambda _, who, __: accounts.disable_account(who.id, actor=SYSTEM),
    "ended by an admin": lambda _, who, __: accounts.end_sessions(who.id, actor=SYSTEM),
    "deleted": lambda _, who, __: accounts.delete_account(who.id, actor=SYSTEM),
}


@pytest.mark.parametrize("way", WAYS)
def test_FR_ACC_022_an_ended_session_stops_on_the_next_request(
    bff: Any, admin_engine: Engine, school: uuid.UUID, way: str
) -> None:
    who = A.person()
    A.link_member(admin_engine, who, school, "teacher")
    tokens = bff.signed_in(who.sign_in_name, GOOD)
    access = tokens["access_token"]
    assert bff.call("GET", "/me", token=access).status_code == 200
    WAYS[way](bff, who, tokens)
    _refused(bff.call("GET", "/me", token=access), 401, "session_ended")
    _refused(bff.call("GET", "/me/security", token=access), 401, "session_ended")


def test_FR_ACC_022_a_reused_refresh_token_stops_the_thiefs_access_token_too(
    bff: Any, admin_engine: Engine, school: uuid.UUID
) -> None:
    who = A.person()
    A.link_member(admin_engine, who, school, "teacher")
    stolen = bff.signed_in(who.sign_in_name, GOOD)["refresh_token"]
    fresh = bff.post("/auth/refresh", {"refresh_token": stolen}).json()
    with admin_engine.begin() as c:
        c.execute(
            text(
                "UPDATE auth.sessions SET rotated_at = rotated_at - interval '1 minute' "
                "WHERE account_id = :a"
            ),
            {"a": who.id},
        )
    _refused(bff.post("/auth/refresh", {"refresh_token": stolen}), 401, "session_ended")
    _refused(bff.call("GET", "/me", token=fresh["access_token"]), 401, "session_ended")


def test_FR_ACC_022_operators_too_and_other_sessions_stay(make_bff: Any) -> None:
    op, a, b = A.person(realm="operator"), make_bff(), make_bff()
    ticket = a.sign_in(op.email, GOOD, "operator").json()["ticket"]
    setup = a.post("/auth/mfa/setup", {"ticket": ticket}).json()
    app = A.App(A.base32_secret(setup["secret"]))
    body = {"ticket": ticket, "code": app.code()}
    one = a.post("/auth/mfa/setup/confirm", body).json()["next"]["tokens"]
    second = b.sign_in(op.email, GOOD, "operator").json()["ticket"]
    two = b.post("/auth/mfa", {"ticket": second, "code": app.code()}).json()["tokens"]
    a.post("/auth/revoke", {"refresh_token": one["refresh_token"]})
    # The platform guard answers 403 not_operator once the token is accepted (no operator row).
    _refused(a.call("GET", "/platform/me", token=one["access_token"]), 401, "session_ended")
    assert b.call("GET", "/platform/me", token=two["access_token"]).json()["code"] == "not_operator"


def test_FR_ACC_022_without_valkey_nothing_is_let_through_and_nothing_looks_done(
    bff: Any, admin_engine: Engine, school: uuid.UUID
) -> None:
    who = A.person()
    A.link_member(admin_engine, who, school, "teacher")
    tokens = bff.signed_in(who.sign_in_name, GOOD)
    working = kv.kv_store()
    kv.set_kv_store(DownKV())
    _refused(bff.call("GET", "/me", token=tokens["access_token"]), 503, "service_unavailable")
    res = bff.post("/auth/revoke", {"refresh_token": tokens["refresh_token"]})
    _refused(res, 503, "service_unavailable")
    with pytest.raises(Exception, match="temporarily unavailable"):
        accounts.disable_account(who.id, actor=SYSTEM)
    info = accounts.get_account(who.id)
    assert info is not None
    assert (info.status, info.open_sessions) == ("active", 1), "rolled back, to be tried again"
    ended_sessions.mark([uuid.uuid4()], required=False)  # the reuse path: ended in the database
    kv.set_kv_store(working)
    assert bff.call("GET", "/me", token=tokens["access_token"]).status_code == 200
    assert bff.post(
        "/auth/revoke", {"refresh_token": tokens["refresh_token"]}
    ).status_code == 204  # fmt: skip


def test_FR_ACC_022_the_mark_outlives_every_token_of_the_session() -> None:
    from app.identity.auth_config import auth_config
    from app.identity.tokens import DEFAULT_LEEWAY

    seen: list[int] = []

    class Recording(kv.InMemoryKV):
        def set(self, key: str, value: bytes, *, ttl_s: int, nx: bool = False) -> bool:
            seen.append(ttl_s)
            return super().set(key, value, ttl_s=ttl_s, nx=nx)

    kv.set_kv_store(Recording())
    try:
        ended_sessions.mark([uuid.uuid4()])
    finally:
        kv.set_kv_store(None)
    assert seen[0] >= auth_config().tokens.access_s + 2 * DEFAULT_LEEWAY.total_seconds()


# --- caps in the database -------------------------------------------------------------------------


def _set(admin: Engine, sql: str, account: Any) -> None:
    with admin.begin() as c:
        c.execute(text(sql), {"a": account.id})


def test_FR_ACC_023_after_100_wrong_passwords_in_a_row_only_a_known_address_or_a_reset_helps(
    make_bff: Any, admin_engine: Engine
) -> None:
    who, office = A.person(), make_bff()
    office.signed_in(who.sign_in_name, GOOD)
    make_bff().sign_in(who.sign_in_name, OTHER)
    counted = "SELECT consecutive_failures AS n FROM auth.accounts WHERE id = :a"
    assert A.rows(admin_engine, counted, a=who.id) == [{"n": 1}]
    _set(admin_engine, "UPDATE auth.accounts SET consecutive_failures = 99 WHERE id = :a", who)
    make_bff().sign_in(who.sign_in_name, OTHER)
    locked = A.rows(
        admin_engine,
        "SELECT summary ->> 'scope' AS scope FROM auth.events WHERE account_id = :a "
        "AND action = 'auth.login.locked'",
        a=who.id,
    )
    assert locked == [{"scope": "until_reset"}]
    # The right password from elsewhere: the usual answer, nothing told.
    _refused(make_bff().sign_in(who.sign_in_name, GOOD), 401, "invalid_credentials")
    # From the office it works, and clears the count for everywhere.
    office.signed_in(who.sign_in_name, GOOD)
    make_bff().signed_in(who.sign_in_name, GOOD)
    # So does a new password.
    _set(admin_engine, "UPDATE auth.accounts SET consecutive_failures = 100 WHERE id = :a", who)
    _refused(make_bff().sign_in(who.sign_in_name, GOOD), 401, "invalid_credentials")
    given = accounts.reset_password_by_admin(who.id, actor=SYSTEM)
    assert make_bff().sign_in(who.sign_in_name, given.password).status_code == 200


def test_SEC_056_signing_in_makes_no_address_known_for_someone_elses_email(
    make_bff: Any, admin_engine: Engine
) -> None:
    """An account that only claims an address (unconfirmed) must not lift the limits of whoever
    confirmed it."""
    address = f"victim.{uuid.uuid4().hex[:8]}@example.test"
    victim = A.person(email=address, confirmed=True)
    attacker, browser = A.person(email=address), make_bff()
    app, _ = browser.enrol(browser.signed_in(attacker.sign_in_name, GOOD)["access_token"])
    ticket = browser.sign_in(attacker.sign_in_name, GOOD).json()["ticket"]
    assert browser.post("/auth/mfa", {"ticket": ticket, "code": app.code()}).status_code == 200
    _set(admin_engine, "UPDATE auth.accounts SET consecutive_failures = 100 WHERE id = :a", victim)
    _refused(browser.sign_in(address, GOOD), 401, "invalid_credentials")


def test_FR_ACC_023_after_100_wrong_codes_only_a_recovery_code_helps(
    bff: Any, admin_engine: Engine
) -> None:
    who = A.person()
    app, codes = bff.enrol(bff.signed_in(who.sign_in_name, GOOD)["access_token"])

    def answer(code: str) -> int:
        ticket = bff.sign_in(who.sign_in_name, GOOD).json()["ticket"]
        status: int = bff.post("/auth/mfa", {"ticket": ticket, "code": code}).status_code
        return status

    assert answer("000000") == 401
    counted = "SELECT consecutive_failures AS n FROM auth.authenticators WHERE account_id = :a"
    assert A.rows(admin_engine, counted, a=who.id) == [{"n": 1}]
    _set(
        admin_engine,
        "UPDATE auth.authenticators SET consecutive_failures = 100 WHERE account_id = :a",
        who,
    )
    assert answer(app.code()) == 401
    assert answer(codes[0]) == 200
    assert answer(app.code()) == 200


def test_FR_ACC_024_digits_of_other_scripts_are_a_wrong_code_not_an_error(bff: Any) -> None:
    who = A.person()
    app, _ = bff.enrol(bff.signed_in(who.sign_in_name, GOOD)["access_token"])
    code = app.code()
    telugu = "".join(chr(0x0C66 + int(d)) for d in code)
    fullwidth = "".join(chr(0xFF10 + int(d)) for d in code)
    for typed in (telugu, fullwidth, "²" * 6, "1" * 7, "12345"):
        ticket = bff.sign_in(who.sign_in_name, GOOD).json()["ticket"]
        _refused(bff.post("/auth/mfa", {"ticket": ticket, "code": typed}), 401, "invalid_code")


def test_FR_ACC_024_the_oldest_session_makes_room(make_bff: Any, admin_engine: Engine) -> None:
    who, browser = A.person(), make_bff()
    sessions = [make_bff().signed_in(who.sign_in_name, GOOD) for _ in range(10)]
    for tokens in sessions:
        assert browser.call("GET", "/me/security", token=tokens["access_token"]).status_code == 200
    from app.core import ratelimit

    ratelimit.get_rate_limiter().clear_failures("password", "x")
    limiter = ratelimit.get_rate_limiter()
    assert isinstance(limiter.store, ratelimit.InMemoryRateLimitStore)
    limiter.store.reset()  # a minute later
    make_bff().signed_in(who.sign_in_name, GOOD)
    _refused(
        browser.call("GET", "/me/security", token=sessions[0]["access_token"]), 401, "session_ended"
    )
    assert browser.call(
        "GET", "/me/security", token=sessions[1]["access_token"]
    ).status_code == 200  # fmt: skip
    reasons = A.rows(
        admin_engine,
        "SELECT end_reason FROM auth.sessions WHERE account_id = :a AND ended_at IS NOT NULL",
        a=who.id,
    )
    assert reasons == [{"end_reason": "too_many_sessions"}]


def test_FR_ACC_024_the_old_address_hears_of_a_change(
    bff: Any, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    on = get_settings().model_copy(update={"email_provider": EmailProviderKind.FAKE})
    for module in (accounts, account_emails, sign_in):
        monkeypatch.setattr(module, "get_settings", lambda: on)
    with admin_engine.begin() as c:
        c.execute(text("UPDATE auth.links SET delivery = 'failed' WHERE delivery = 'queued'"))
    fake = email.fake_sender()
    fake.clear()
    old, new = (f"{w}.{uuid.uuid4().hex[:8]}@example.test" for w in ("old", "new"))
    who = A.person(email=old, confirmed=True)
    access = bff.signed_in(who.sign_in_name, GOOD)["access_token"]
    assert bff.post("/me/email/verify", {"email": new}, token=access).status_code == 202
    account_emails.send_pending()
    [asked] = fake.sent
    assert asked.to == new, "nothing changes before the link is opened"
    token = asked.text.split("#token=")[1].split()[0]
    assert bff.post("/auth/links/redeem", {"token": token}).json()["status"] == "email_verified"
    account_emails.send_pending()
    notice = fake.sent[-1]
    assert (notice.to, notice.template_key) == (old, "account.email_changed")
    assert "#token=" not in notice.text
    assert new not in notice.text
    # The notice's row is not a link anybody can redeem.
    [row] = A.rows(
        admin_engine,
        "SELECT id, salt FROM auth.links WHERE account_id = :a AND purpose = 'email_changed'",
        a=who.id,
    )
    from app.identity import auth_keys

    forged = auth_keys.make_token("link", row["id"], bytes(row["salt"]))
    _refused(bff.post("/auth/links/inspect", {"token": forged}), 404, "link_invalid")
