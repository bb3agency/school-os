"""Nothing secret or personal of a sign-in is in a log line, an answer it does not belong in or an
event (ADR-0080; FR-ACC-004, FR-ACC-005; SEC-008, SEC-056)."""

from __future__ import annotations

import json
import sys
import uuid
from typing import Any

import pytest
from sqlalchemy import Engine

from app.core.redaction import redact_log
from app.identity import accounts, auth_keys, auth_schemas, sign_in, two_step
from app.identity import auth_repository as repo
from app.identity.accounts import SYSTEM
from app.identity.password_screen import load_config

A = sys.modules["sos_test_auth_support"]
GOOD, OTHER = A.GOOD_PASSWORD, A.OTHER_PASSWORD


@pytest.mark.db
def test_FR_ACC_005_a_whole_sign_in_leaves_no_secret_in_logs_or_events(
    bff: Any, admin_engine: Engine, school: uuid.UUID, capsys: pytest.CaptureFixture[str]
) -> None:
    from app.identity import auth_delivery

    email = f"quiet.{uuid.uuid4().hex[:8]}@example.test"
    who = A.person(password=None, email=email, confirmed=True)
    A.link_member(admin_engine, who, school, "owner")
    capsys.readouterr()
    secrets: list[str] = [str(who.sign_in_name), email]
    given = accounts.issue_one_time_password(who.id, actor=SYSTEM)
    secrets += [given.password, given.password.replace("-", "")]
    first = bff.sign_in(who.sign_in_name, given.password).json()["ticket"]
    refused = bff.post("/auth/password/first", {"ticket": first, "new_password": "qwertyuiop12"})
    setup_ticket = bff.post(
        "/auth/password/first", {"ticket": first, "new_password": GOOD}
    ).json()["ticket"]  # fmt: skip
    setup = bff.post("/auth/mfa/setup", {"ticket": setup_ticket}).json()
    app = A.App(A.base32_secret(setup["secret"]))
    code = app.code()
    done = bff.post("/auth/mfa/setup/confirm", {"ticket": setup_ticket, "code": code}).json()
    tokens = done["next"]["tokens"]
    secrets += [first, setup_ticket, setup["secret"], *done["recovery_codes"], GOOD, "qwertyuiop12"]
    secrets += [tokens["access_token"], tokens["refresh_token"]]
    bff.post("/auth/refresh", {"refresh_token": tokens["refresh_token"]})
    bff.sign_in(email, OTHER)
    ticket = bff.sign_in(who.sign_in_name, GOOD).json()["ticket"]
    bff.post("/auth/mfa", {"ticket": ticket, "code": "not-a-code-at-all"})
    url, _ = accounts.make_setup_link(who.id, actor=SYSTEM)
    link = url.split("#token=")[1]
    bff.post("/auth/links/inspect", {"token": link})
    # Wrong shapes: the validation answer names fields, never values.
    bad = bff.post("/auth/sign-in", {"realm": "x", "identifier": email, "password": [GOOD], "z": 1})
    assert bad.status_code == 422
    secrets += [OTHER, ticket, link, "not-a-code-at-all"]
    auth_delivery.deliver_pending(500)
    logs = "".join(capsys.readouterr())
    assert logs.count("http.request") >= 10, "the log lines were captured"
    stored = json.dumps(
        [
            A.rows(admin_engine, "SELECT * FROM auth.events WHERE account_id = :a", a=who.id),
            A.rows(
                admin_engine,
                "SELECT action, summary FROM audit.events WHERE tenant_id = :t",
                t=school,
            ),
            A.rows(
                admin_engine, "SELECT params FROM ops.notifications WHERE tenant_id = :t", t=school
            ),
        ],
        default=str,
    )
    for secret in secrets:
        assert secret not in logs, secret[:6]
        assert secret not in stored, secret[:6]
        assert secret not in bad.text
        assert secret not in refused.text


@pytest.mark.db
def test_FR_ACC_005_no_token_is_stored_anywhere(bff: Any, admin_engine: Engine) -> None:
    who = A.person()
    bff.enrol(bff.signed_in(who.sign_in_name, GOOD)["access_token"])
    ticket = bff.sign_in(who.sign_in_name, GOOD).json()["ticket"]
    url, _ = accounts.make_setup_link(who.id, actor=SYSTEM)
    tables = ("tickets", "links", "sessions", "authenticators", "recovery_codes", "credentials")
    stored = b"".join(
        bytes(v)
        for t in tables
        for row in A.rows(admin_engine, f"SELECT * FROM auth.{t} WHERE account_id = :a", a=who.id)
        for v in row.values()
        if isinstance(v, bytes | memoryview)
    )
    for token in (ticket, url.split("#token=")[1]):
        kind: auth_keys.TokenKind = "ticket" if token.startswith("st_") else "link"
        parsed = auth_keys.parse_token(kind, token)
        assert parsed is not None
        assert parsed.mac not in stored


def test_FR_ACC_005_values_and_log_masking_show_no_secret() -> None:
    password, token = "velvet-tractor-41", "sr_" + "Ab3" * 20
    body = auth_schemas.SignInIn.model_validate(
        {"realm": "staff", "identifier": "lakshmi.synth", "password": password}
    )
    assert password not in repr(body) + str(body) + body.model_dump_json()
    tokens = sign_in.Tokens(token, repo.now(), token, "s", "Name", repo.now(), True)
    assert token not in repr(tokens)
    assert "Name" not in repr(tokens)
    for line in (
        f"new_password={password}",
        f"current_password: {password}",
        f"one_time_password={password}",
        f"ticket={token}",
        f"refresh_token={token}",
        f"went wrong at {token} today",
    ):
        masked = redact_log(line)
        assert password not in masked, line
        assert token not in masked, line


def test_FR_ACC_004_every_chosen_password_goes_through_the_screen() -> None:
    import inspect

    assert load_config().min_length == 12
    for flow in (sign_in.choose_first_password, sign_in.redeem_link, sign_in.change_password):
        source = inspect.getsource(flow)
        assert "_screen(" in source, flow.__name__
        assert source.index("_screen(") < source.index("hash_password("), flow.__name__
    # Nothing else stores a password but the generated one-time one.
    assert len(two_step.new_one_time_password().replace("-", "")) == 16
