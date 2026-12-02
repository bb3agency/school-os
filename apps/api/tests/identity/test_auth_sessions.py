"""Sessions and your own account (ADR-0080; FR-ACC-012, FR-ACC-015, FR-ACC-016; SEC-056)."""

from __future__ import annotations

import sys
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest
from pydantic import SecretStr
from sqlalchemy import Engine, text

from app.core.config import DEV_AUTH_SECRET, get_settings
from app.core.db import auth_session
from app.identity import accounts, auth_keys, sign_in, two_step
from app.identity import auth_repository as repo
from app.identity.accounts import SYSTEM

pytestmark = pytest.mark.db
A = sys.modules["sos_test_auth_support"]
GOOD, OTHER = A.GOOD_PASSWORD, A.OTHER_PASSWORD


def _sql(engine: Engine, statement: str, **params: Any) -> None:
    with engine.begin() as c:
        c.execute(text(statement), params)


def _refused(res: Any, status: int, code: str) -> None:
    assert (res.status_code, res.json()["code"]) == (status, code), res.text


def _session(admin: Engine, account: Any) -> dict[str, Any]:
    row: dict[str, Any] = A.rows(
        admin,
        "SELECT * FROM auth.sessions WHERE account_id = :a ORDER BY created_at DESC LIMIT 1",
        a=account.id,
    )[0]
    return row


# --- refresh -------------------------------------------------------------------------------------


def test_FR_ACC_012_refresh_replaces_the_token_and_keeps_the_session(
    bff: Any, admin_engine: Engine
) -> None:
    who = A.person()
    first = bff.signed_in(who.sign_in_name, GOOD)
    second = bff.post("/auth/refresh", {"refresh_token": first["refresh_token"]})
    assert second.status_code == 200, second.text
    tokens = second.json()
    assert tokens["refresh_token"] != first["refresh_token"]
    assert tokens["auth_time"] == first["auth_time"], "refreshing is not confirming it's you"
    row = _session(admin_engine, who)
    assert row["generation"] == 2
    # A lost answer: the old token within a few seconds gives the current one, not another.
    lost = bff.post("/auth/refresh", {"refresh_token": first["refresh_token"]}).json()
    assert lost["refresh_token"] == tokens["refresh_token"]
    assert _session(admin_engine, who)["generation"] == 2


def test_SEC_056_a_spent_refresh_token_that_comes_back_ends_the_session(
    bff: Any, admin_engine: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    who = A.person()
    stolen = bff.signed_in(who.sign_in_name, GOOD)["refresh_token"]
    current = bff.post("/auth/refresh", {"refresh_token": stolen}).json()["refresh_token"]
    _sql(
        admin_engine,
        "UPDATE auth.sessions SET rotated_at = rotated_at - interval '11 seconds' "
        "WHERE account_id = :a",
        a=who.id,
    )
    capsys.readouterr()
    _refused(bff.post("/auth/refresh", {"refresh_token": stolen}), 401, "session_ended")
    out = capsys.readouterr()
    assert "security.auth.refresh_reuse" in out.out + out.err
    _refused(bff.post("/auth/refresh", {"refresh_token": current}), 401, "session_ended")
    assert _session(admin_engine, who)["end_reason"] == "refresh_reuse"
    assert "auth.session.reuse_detected" in A.events(admin_engine, who)


def test_SEC_056_a_token_two_generations_old_is_reuse_even_at_once(
    bff: Any, admin_engine: Engine
) -> None:
    who = A.person()
    first = bff.signed_in(who.sign_in_name, GOOD)["refresh_token"]
    second = bff.post("/auth/refresh", {"refresh_token": first}).json()["refresh_token"]
    bff.post("/auth/refresh", {"refresh_token": second})
    _refused(bff.post("/auth/refresh", {"refresh_token": first}), 401, "session_ended")
    assert _session(admin_engine, who)["end_reason"] == "refresh_reuse"


def test_FR_ACC_012_parallel_refreshes_rotate_once(make_bff: Any, admin_engine: Engine) -> None:
    who = A.person()
    token = make_bff().signed_in(who.sign_in_name, GOOD)["refresh_token"]
    with ThreadPoolExecutor(6) as pool:
        answers = list(
            pool.map(
                lambda _: make_bff().post("/auth/refresh", {"refresh_token": token}).json(),
                range(6),
            )
        )
    assert len({a["refresh_token"] for a in answers}) == 1
    assert _session(admin_engine, who)["generation"] == 2


def test_SEC_056_forged_tokens_do_not_end_anyones_session(bff: Any, admin_engine: Engine) -> None:
    """The session id is in every access token; knowing it must not sign anyone out."""
    who = A.person()
    tokens = bff.signed_in(who.sign_in_name, GOOD)
    row = _session(admin_engine, who)
    for generation in (0, 1, 7):
        forged = auth_keys.make_token("refresh", row["id"], b"x" * 32, generation)
        _refused(bff.post("/auth/refresh", {"refresh_token": forged}), 401, "session_ended")
        assert bff.post("/auth/revoke", {"refresh_token": forged}).status_code == 204
    assert bff.post(
        "/auth/refresh", {"refresh_token": tokens["refresh_token"]}
    ).status_code == 200  # fmt: skip


def test_FR_ACC_012_a_session_ends_after_12_hours_and_at_sign_out(
    bff: Any, admin_engine: Engine
) -> None:
    who = A.person()
    tokens = bff.signed_in(who.sign_in_name, GOOD)
    row = _session(admin_engine, who)
    assert (row["expires_at"] - row["created_at"]).total_seconds() == 12 * 3600
    _sql(
        admin_engine,
        "UPDATE auth.sessions SET expires_at = now() + interval '90 seconds' WHERE account_id = :a",
        a=who.id,
    )
    late = bff.post("/auth/refresh", {"refresh_token": tokens["refresh_token"]}).json()
    claims = auth_keys.jwt.decode(late["access_token"], options={"verify_signature": False})
    assert claims["exp"] - claims["iat"] <= 90, "no token outlives the session's absolute end"
    _sql(
        admin_engine, "UPDATE auth.sessions SET expires_at = now() WHERE account_id = :a", a=who.id
    )
    _refused(
        bff.post("/auth/refresh", {"refresh_token": late["refresh_token"]}), 401, "session_ended"
    )
    again = bff.signed_in(who.sign_in_name, GOOD)["refresh_token"]
    for _ in range(2):
        assert bff.post("/auth/revoke", {"refresh_token": again}).status_code == 204
    _refused(bff.post("/auth/refresh", {"refresh_token": again}), 401, "session_ended")
    assert bff.post("/auth/revoke", {"refresh_token": "junk"}).status_code == 204


def test_FR_ACC_012_switching_an_account_off_ends_its_sessions(bff: Any) -> None:
    who = A.person()
    tokens = bff.signed_in(who.sign_in_name, GOOD)
    accounts.disable_account(who.id, actor=SYSTEM)
    _refused(
        bff.post("/auth/refresh", {"refresh_token": tokens["refresh_token"]}), 401, "session_ended"
    )
    # The access token may live up to 10 minutes longer, but changes nothing here.
    res = bff.call("GET", "/me/security", token=tokens["access_token"])
    _refused(res, 401, "session_ended")
    accounts.enable_account(who.id, actor=SYSTEM)
    bff.signed_in(who.sign_in_name, GOOD)


# --- confirm it's you ----------------------------------------------------------------------------


def _age(admin: Engine, account: Any, minutes: int = 6) -> None:
    _sql(
        admin,
        "UPDATE auth.sessions SET auth_time = auth_time - make_interval(mins => :m) "
        "WHERE account_id = :a",
        m=minutes,
        a=account.id,
    )


def test_FR_ACC_015_step_up_gives_the_same_session_a_fresh_auth_time(
    bff: Any, admin_engine: Engine
) -> None:
    who = A.person()
    tokens = bff.signed_in(who.sign_in_name, GOOD)
    app, _ = bff.enrol(tokens["access_token"])
    _age(admin_engine, who)
    access = tokens["access_token"]
    _refused(bff.post("/me/mfa/recovery-codes", token=access), 428, "step_up_required")
    _refused(bff.post("/auth/step-up", {"password": GOOD}, token=access), 422, "code_required")
    # Without a code a wrong password is not told apart from the right one.
    _refused(bff.post("/auth/step-up", {"password": OTHER}, token=access), 422, "code_required")
    wrong = {"password": OTHER, "code": app.code()}
    _refused(bff.post("/auth/step-up", wrong, token=access), 401, "invalid_credentials")
    bad_code = {"password": GOOD, "code": "000000"}
    _refused(bff.post("/auth/step-up", bad_code, token=access), 401, "invalid_code")
    done = bff.post("/auth/step-up", {"password": GOOD, "code": app.code()}, token=access)
    assert done.status_code == 200, done.text
    fresh = done.json()
    old, new = (
        auth_keys.jwt.decode(t, options={"verify_signature": False})
        for t in (access, fresh["access_token"])
    )
    assert new["sid"] == old["sid"]
    assert new["auth_time"] > old["auth_time"] - 360
    assert new["sos:mfa"] is True
    assert bff.post("/me/mfa/recovery-codes", token=fresh["access_token"]).status_code == 200
    refreshed = bff.post("/auth/refresh", {"refresh_token": fresh["refresh_token"]})
    assert refreshed.status_code == 200


def test_FR_ACC_015_someone_without_two_step_confirms_with_the_password(
    bff: Any, admin_engine: Engine
) -> None:
    """Otherwise a teacher could never change a password or switch two-step on."""
    who = A.person()
    access = bff.signed_in(who.sign_in_name, GOOD)["access_token"]
    _age(admin_engine, who)
    _refused(bff.post("/me/mfa/setup", token=access), 428, "step_up_required")
    fresh = bff.post("/auth/step-up", {"password": GOOD}, token=access).json()
    assert fresh["mfa"] is False
    bff.enrol(fresh["access_token"])


def test_SEC_056_a_session_from_before_two_step_must_give_a_code(
    make_bff: Any, admin_engine: Engine
) -> None:
    who, a, b = A.person(), make_bff(), make_bff()
    old = b.signed_in(who.sign_in_name, GOOD)
    a.enrol(a.signed_in(who.sign_in_name, GOOD)["access_token"])
    # Fresh, but this session never gave a code.
    _refused(b.post("/me/mfa/setup", token=old["access_token"]), 428, "step_up_required")
    body = {"current_password": GOOD, "new_password": OTHER}
    _refused(b.post("/me/password", body, token=old["access_token"]), 428, "step_up_required")


def test_SEC_056_a_stolen_session_cannot_guess_the_password_freely(
    make_bff: Any, admin_engine: Engine
) -> None:
    who, browser = A.person(), make_bff()
    access = browser.signed_in(who.sign_in_name, GOOD)["access_token"]
    codes = [
        browser.post("/auth/step-up", {"password": OTHER}, token=access).status_code
        for _ in range(7)
    ]
    assert codes == [401] * 6 + [429]
    body = {"current_password": GOOD, "new_password": OTHER}
    _refused(browser.post("/me/password", body, token=access), 429, "too_many_attempts")
    # The person themselves still signs in.
    make_bff().signed_in(who.sign_in_name, GOOD)


# --- your account ---------------------------------------------------------------------------------


def test_FR_ACC_016_changing_the_password_ends_the_other_sessions_only(
    make_bff: Any, admin_engine: Engine
) -> None:
    who, mine, theirs = A.person(), make_bff(), make_bff()
    keep = mine.signed_in(who.sign_in_name, GOOD)
    other = theirs.signed_in(who.sign_in_name, GOOD)
    url, _ = accounts.make_setup_link(who.id, actor=SYSTEM)
    link = url.split("#token=")[1]
    access = keep["access_token"]

    def change(current: str, new: str) -> Any:
        body = {"current_password": current, "new_password": new}
        return mine.post("/me/password", body, token=access)

    _refused(change(OTHER, GOOD), 401, "invalid_credentials")
    _refused(change(GOOD, GOOD), 422, "password_not_allowed")
    _refused(change(GOOD, "aaaaaaaaaaaaaa"), 422, "password_not_allowed")
    assert change(GOOD, OTHER).status_code == 204
    _refused(
        theirs.post("/auth/refresh", {"refresh_token": other["refresh_token"]}),
        401,
        "session_ended",
    )
    assert mine.post(
        "/auth/refresh", {"refresh_token": keep["refresh_token"]}
    ).status_code == 200  # fmt: skip
    _refused(theirs.post("/auth/links/inspect", {"token": link}), 404, "link_invalid")
    _refused(theirs.sign_in(who.sign_in_name, GOOD), 401, "invalid_credentials")
    theirs.signed_in(who.sign_in_name, OTHER)


def test_FR_ACC_016_a_new_phone_replaces_the_old_one_only_when_confirmed(bff: Any) -> None:
    who = A.person()
    access = bff.signed_in(who.sign_in_name, GOOD)["access_token"]
    old, old_codes = bff.enrol(access)
    setup = bff.post("/me/mfa/setup", token=access).json()
    new = A.App(A.base32_secret(setup["secret"]))
    ticket = bff.sign_in(who.sign_in_name, GOOD).json()["ticket"]
    assert bff.post("/auth/mfa", {"ticket": ticket, "code": old.code()}).status_code == 200
    done = bff.post("/me/mfa/setup/confirm", {"code": new.code()}, token=access)
    assert done.status_code == 200
    assert not set(done.json()["recovery_codes"]) & set(old_codes)
    for code, status in ((old.code(), 401), (old_codes[0], 401), (new.code(), 200)):
        ticket = bff.sign_in(who.sign_in_name, GOOD).json()["ticket"]
        assert bff.post("/auth/mfa", {"ticket": ticket, "code": code}).status_code == status


def test_FR_ACC_016_two_step_stays_on_for_roles_that_need_it(
    bff: Any, admin_engine: Engine, school: uuid.UUID
) -> None:
    who = A.person()
    tokens = bff.signed_in(who.sign_in_name, GOOD)
    bff.enrol(tokens["access_token"])
    other = A.rows(admin_engine, "SELECT count(*) AS n FROM auth.sessions", a=0)[0]["n"]
    assert other
    _, membership = A.link_member(admin_engine, who, school, "office_admin")
    res = bff.call("DELETE", "/me/mfa", token=tokens["access_token"])
    _refused(res, 409, "two_step_required")
    seen = bff.call("GET", "/me/security", token=tokens["access_token"]).json()
    assert (seen["mfa_enabled"], seen["mfa_required"], seen["recovery_codes_left"]) == (
        True,
        True,
        10,
    )
    _sql(admin_engine, "UPDATE core.memberships SET status = 'removed' WHERE id = :m", m=membership)
    assert bff.call("DELETE", "/me/mfa", token=tokens["access_token"]).status_code == 204
    res = bff.post("/me/mfa/recovery-codes", token=tokens["access_token"])
    _refused(res, 409, "two_step_off")
    bff.signed_in(who.sign_in_name, GOOD)


def test_FR_ACC_016_sign_out_everywhere_ends_this_one_too(make_bff: Any) -> None:
    who, a, b = A.person(), make_bff(), make_bff()
    mine, theirs = a.signed_in(who.sign_in_name, GOOD), b.signed_in(who.sign_in_name, GOOD)
    assert a.post("/me/sign-out-everywhere", token=mine["access_token"]).status_code == 204
    for tokens in (mine, theirs):
        res = a.post("/auth/refresh", {"refresh_token": tokens["refresh_token"]})
        _refused(res, 401, "session_ended")


def test_FR_ACC_016_an_address_is_yours_once_you_open_its_link(
    bff: Any, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.core.config import EmailProviderKind

    who, taken = A.person(), A.person(email=f"t{uuid.uuid4().hex[:8]}@example.test", confirmed=True)
    access = bff.signed_in(who.sign_in_name, GOOD)["access_token"]
    mine = f"M{uuid.uuid4().hex[:8]}@example.test"
    _refused(bff.post("/me/email/verify", {"email": mine}, token=access), 409, "email_disabled")
    on = get_settings().model_copy(update={"email_provider": EmailProviderKind.FAKE})
    monkeypatch.setattr(sign_in, "get_settings", lambda: on)

    def token_for(address: str) -> str:
        assert bff.post("/me/email/verify", {"email": address}, token=access).status_code == 202
        with auth_session() as session:
            [row] = A.rows(
                admin_engine,
                "SELECT id FROM auth.links WHERE account_id = :a AND used_at IS NULL",
                a=who.id,
            )
            link = repo.get_link(session, row["id"])
            assert link is not None
            return accounts.link_url(link).split("#token=")[1]

    # Asking for someone else's confirmed address looks the same; opening its link says no.
    token = token_for(str(taken.email))
    assert bff.call("GET", "/me/security", token=access).json()["email"] is None
    _refused(bff.post("/auth/links/redeem", {"token": token}), 409, "email_in_use")
    done = bff.post("/auth/links/redeem", {"token": token_for(mine)})
    assert done.json() == {"status": "email_verified", "tokens": None, "ticket": None}
    seen = bff.call("GET", "/me/security", token=access).json()
    assert (seen["email"], seen["email_verified"]) == (mine.lower(), True)
    bff.signed_in(mine, GOOD)


def test_FR_ACC_015_operators_use_the_same_account_routes_and_nothing_crosses(
    bff: Any, auth_app: Any
) -> None:
    op = A.person(realm="operator")
    ticket = bff.sign_in(op.email, GOOD, "operator").json()["ticket"]
    setup = bff.post("/auth/mfa/setup", {"ticket": ticket}).json()
    app = A.App(A.base32_secret(setup["secret"]))
    done = bff.post("/auth/mfa/setup/confirm", {"ticket": ticket, "code": app.code()}).json()
    access = done["next"]["tokens"]["access_token"]
    seen = bff.call("GET", "/me/security", token=access).json()
    assert (seen["realm"], seen["sign_in_name"], seen["mfa_required"]) == ("operator", None, True)
    _refused(bff.call("DELETE", "/me/mfa", token=access), 409, "two_step_required")
    # An operator's token opens no school route, and a staff token no operator route.
    assert bff.call("GET", "/me", token=access).status_code == 401
    staff = bff.signed_in(A.person().sign_in_name, GOOD)["access_token"]
    assert bff.call("GET", "/platform/me", token=staff).status_code == 401


# --- rotation of the secret -----------------------------------------------------------------------


def test_SEC_056_rotating_the_secret_signs_nobody_out_and_moves_what_it_can(
    bff: Any, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    who = A.person()
    tokens = bff.signed_in(who.sign_in_name, GOOD)
    app, codes = bff.enrol(tokens["access_token"])
    new = "n" * 40
    ring = auth_keys.KeyRing((new, DEV_AUTH_SECRET))
    for module in (auth_keys, two_step, sign_in, sys.modules["app.identity.hashing"]):
        monkeypatch.setattr(module, "key_ring", lambda: ring)
    assert bff.post(
        "/auth/refresh", {"refresh_token": tokens["refresh_token"]}
    ).status_code == 200  # fmt: skip
    for code in (app.code(), codes[0]):
        ticket = bff.sign_in(who.sign_in_name, GOOD).json()["ticket"]
        assert bff.post("/auth/mfa", {"ticket": ticket, "code": code}).status_code == 200
    current = auth_keys.key_id(new)
    for table in ("credentials", "authenticators"):
        [row] = A.rows(
            admin_engine, f"SELECT key_id FROM auth.{table} WHERE account_id = :a", a=who.id
        )
        assert row["key_id"] == current, table
    # The old entry gone: what was moved works, an unused recovery code does not.
    alone = auth_keys.KeyRing((new,))
    for module in (auth_keys, two_step, sign_in, sys.modules["app.identity.hashing"]):
        monkeypatch.setattr(module, "key_ring", lambda: alone)
    ticket = bff.sign_in(who.sign_in_name, GOOD).json()["ticket"]
    assert bff.post("/auth/mfa", {"ticket": ticket, "code": codes[1]}).status_code == 401


def test_SEC_056_signing_keys_first_signs_every_one_verifies() -> None:
    import json

    from cryptography.hazmat.primitives.asymmetric import ec
    from jwt.algorithms import ECAlgorithm

    def jwk(kid: str) -> dict[str, Any]:
        key = ECAlgorithm.to_jwk(ec.generate_private_key(ec.SECP256R1()), as_dict=True)
        return {**key, "kid": kid, "alg": "ES256", "use": "sig"}

    old, new = jwk("old"), jwk("new")
    before = auth_keys.parse_signing_keys(json.dumps({"keys": [old, new]}))
    after = auth_keys.parse_signing_keys(json.dumps({"keys": [new, old]}))
    token = before.sign({"iss": "x"})
    assert auth_keys.jwt.get_unverified_header(token)["kid"] == "old"
    assert after.get("old").key.public_numbers() == before.get("old").key.public_numbers()
    assert auth_keys.jwt.get_unverified_header(after.sign({}))["kid"] == "new"
    assert "d" not in str(after.get("old"))
    for bad in ("{}", "x", '{"keys": []}', json.dumps({"keys": [{**old, "d": None}]})):
        with pytest.raises(ValueError, match="SOS_AUTH_SIGNING_KEYS") as caught:
            auth_keys.parse_signing_keys(bad)
        assert old["d"] not in str(caught.value)
    assert SecretStr("x")
