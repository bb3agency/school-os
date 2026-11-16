"""Cognito sign-in events into the school audit chain, and lockout notices (ADR-0077;
FR-IAM-019..030, SEC-055; ADR-0075).

``POST /api/v1/webhooks/cognito-auth-events`` is SchoolOS's own Cognito trigger's machine route:
HMAC-signed body, clock window, nonce replay store, 202 for every signed event whether the
subject is known or not. A lockout (from Cognito, or from SchoolOS at ``/me/login-event``)
sends one in-app notice to the person and one to the school's user admins per lockout window.
Synthetic schools and people only.
"""

from __future__ import annotations

import datetime as dt
import io
import json
import secrets
import sys
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from pydantic import SecretStr
from sqlalchemy import Engine, text

from app.core import config as core_config
from app.core import ratelimit as rl
from app.core.config import Environment, Settings
from app.core.db import tenant_session
from app.core.logging import ALLOWED_FIELDS, clear_context, setup_logging
from app.identity import auth_events
from app.identity import service as identity_service
from app.identity.auth_event_rules import lockout_notice_key, rules

pytestmark = pytest.mark.db
W = sys.modules["sos_test_api_world"]
ROUTE = auth_events.PATH
SECRET = "synthetic-cognito-auth-events-secret-0123456789"
NOW = dt.datetime(2026, 11, 16, 10, 0, tzinfo=dt.UTC)


def enable(monkeypatch: pytest.MonkeyPatch) -> None:
    """The route on with a synthetic secret, and the API's clock at NOW."""

    def settings() -> core_config.Settings:
        return core_config.get_settings().model_copy(
            update={"cognito_auth_events_secret": SecretStr(SECRET)}
        )

    monkeypatch.setattr(auth_events, "get_settings", settings)
    monkeypatch.setattr(auth_events, "_now", lambda: NOW)


@pytest.fixture
def events_on(monkeypatch: pytest.MonkeyPatch) -> None:
    enable(monkeypatch)


@pytest.fixture
def lines() -> Iterator[io.StringIO]:
    stream = io.StringIO()
    setup_logging(Settings(env=Environment.CI, log_level="INFO"), stream=stream)
    clear_context()
    yield stream
    clear_context()
    setup_logging(Settings(env=Environment.CI, log_level="INFO"))


@pytest.fixture
def school(admin_engine: Engine) -> Any:
    """A fresh school: owner and office admin (user.manage), a teacher, a viewer."""
    tid = W.provision_school()
    people = {
        "owner": W.add_member(admin_engine, tid, ["owner"]),
        "office_admin": W.add_member(admin_engine, tid, ["office_admin"]),
        "teacher": W.add_member(admin_engine, tid, ["teacher"]),
    }
    return type("S", (), {"tenant_id": tid, "people": people})


def body(
    sub: str, kind: str, *, ts: dt.datetime = NOW, nonce: str | None = None, **extra: Any
) -> bytes:
    event: dict[str, Any] = {
        "v": 1,
        "kind": kind,
        "sub": sub,
        "ts": int(ts.timestamp()),
        "nonce": nonce or secrets.token_hex(16),
    }
    event.update(extra)
    return json.dumps(event, separators=(",", ":")).encode()


def post(api: Any, raw: bytes, *, signature: str | None = None) -> Any:
    sig = auth_events.sign(SECRET.encode(), raw) if signature is None else signature
    headers = {"Content-Type": "application/json"}
    if sig:
        headers[auth_events.SIGNATURE_HEADER] = sig
    return api.client.post(ROUTE, content=raw, headers=headers)


def audits(admin: Engine, tenant: uuid.UUID, action: str, person: Any) -> list[dict[str, Any]]:
    return [
        e for e in W.audit_events(admin, tenant, action) if e["resource_id"] == person.membership_id
    ]


def notices(admin: Engine, tenant: uuid.UUID) -> list[dict[str, Any]]:
    with admin.connect() as c:
        rows = c.execute(
            text(
                "SELECT recipient_membership_id, template_key, params, resource_type, resource_id,"
                " dedupe_key FROM ops.notifications WHERE tenant_id = :t"
                " AND template_key LIKE 'auth.%' ORDER BY created_at"
            ),
            {"t": tenant},
        )
        return [dict(r._mapping) for r in rows]


# --- signature, clock, nonce (SEC-055) --------------------------------------------------------


def test_SEC_055_route_is_404_until_the_secret_is_set(api: Any, world: Any) -> None:
    raw = body(world.a.people["teacher"].subject, "password_reset_requested")
    assert post(api, raw).status_code == 404


@pytest.mark.parametrize(
    "signature",
    ["", "v1=" + "0" * 64, "sha256=" + "0" * 64, "v1=XYZ"],
    ids=["missing", "wrong", "other_scheme", "malformed"],
)
def test_SEC_055_bad_signatures_are_401_without_detail(  # noqa: PLR0917 (fixtures)
    api: Any,
    world: Any,
    admin_engine: Engine,
    events_on: None,
    lines: io.StringIO,
    signature: str,
) -> None:
    person = world.a.people["target"]
    before = len(audits(admin_engine, world.a.tenant_id, "auth.password_reset.requested", person))
    raw = body(person.subject, "password_reset_requested")
    res = post(api, raw, signature=signature)
    assert res.status_code == 401
    assert person.subject not in res.text
    assert (
        len(audits(admin_engine, world.a.tenant_id, "auth.password_reset.requested", person))
        == before
    )
    logged = lines.getvalue()
    assert person.subject not in logged
    assert SECRET not in logged
    for line in logged.splitlines():
        assert set(json.loads(line)) <= set(ALLOWED_FIELDS)


@pytest.mark.parametrize("offset_s", [-(rules().clock_skew_s + 5), rules().clock_skew_s + 5])
def test_SEC_055_timestamps_outside_the_clock_window_are_refused(
    api: Any, world: Any, events_on: None, offset_s: int
) -> None:
    raw = body(
        world.a.people["target"].subject,
        "password_reset_requested",
        ts=NOW + dt.timedelta(seconds=offset_s),
    )
    assert post(api, raw).status_code == 401


@pytest.mark.parametrize(
    "extra",
    [{"email": "someone@example.test"}, {"ip": "198.51.100.9"}, {"name": "Synthetic"}],
    ids=["email", "ip", "name"],
)
def test_FR_IAM_020_events_carrying_anything_more_are_refused(
    api: Any, world: Any, events_on: None, extra: dict[str, Any]
) -> None:
    raw = body(world.a.people["target"].subject, "password_reset_requested", **extra)
    assert post(api, raw).status_code == 401


def test_FR_IAM_020_unknown_kinds_are_refused(api: Any, world: Any, events_on: None) -> None:
    raw = body(world.a.people["target"].subject, "password_changed")
    assert post(api, raw).status_code == 401


def test_SEC_055_a_nonce_is_accepted_once(
    api: Any, world: Any, admin_engine: Engine, events_on: None
) -> None:
    person = world.a.people["target"]
    action = "auth.password_reset.completed"
    before = len(audits(admin_engine, world.a.tenant_id, action, person))
    raw = body(person.subject, "password_reset_completed")
    assert post(api, raw).status_code == 202
    assert post(api, raw).status_code == 202  # replay: acknowledged, nothing recorded
    assert len(audits(admin_engine, world.a.tenant_id, action, person)) == before + 1


# --- mapping to schools and audit (FR-IAM-021..025) -------------------------------------------


def test_FR_IAM_021_password_reset_is_audited_in_every_school_of_the_person(
    api: Any, world: Any, admin_engine: Engine, events_on: None, lines: io.StringIO
) -> None:
    person = W.add_member(admin_engine, world.a.tenant_id, ["teacher"])
    # The same person is also a member of school B.
    mid_b = uuid.uuid4()
    with admin_engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO core.memberships (id, tenant_id, user_id, status) "
                "VALUES (:m, :t, :u, 'active')"
            ),
            {"m": mid_b, "t": world.b.tenant_id, "u": person.user_id},
        )
    for kind, action in (
        ("password_reset_requested", "auth.password_reset.requested"),
        ("password_reset_completed", "auth.password_reset.completed"),
    ):
        assert post(api, body(person.subject, kind)).status_code == 202
        [event] = audits(admin_engine, world.a.tenant_id, action, person)
        assert event["actor_id"] is None
        assert event["summary"]["source"] == "cognito"
        assert person.subject not in json.dumps(event["summary"], default=str)
        in_b = [
            e
            for e in W.audit_events(admin_engine, world.b.tenant_id, action)
            if e["resource_id"] == mid_b
        ]
        assert len(in_b) == 1
    # Reset events send no notice.
    assert [
        n
        for n in notices(admin_engine, world.a.tenant_id)
        if n["recipient_membership_id"] == person.membership_id
    ] == []
    [line, *_] = [
        json.loads(x) for x in lines.getvalue().splitlines() if "auth_event.recorded" in x
    ]
    assert line["count"] == 2
    assert person.subject not in lines.getvalue()


def test_FR_IAM_022_unknown_subject_is_202_and_does_nothing(
    api: Any, world: Any, admin_engine: Engine, events_on: None
) -> None:
    def total() -> int:
        with admin_engine.connect() as c:
            return int(
                c.execute(
                    text(
                        "SELECT count(*) FROM audit.events"
                        " WHERE action LIKE 'auth.password_reset.%'"
                    )
                ).scalar_one()
            )

    before = total()
    known = post(api, body(world.a.people["target"].subject, "password_reset_requested"))
    after_known = total()
    unknown = post(api, body(f"sub-{uuid.uuid4().hex}", "password_reset_requested"))
    assert (known.status_code, unknown.status_code) == (202, 202)
    assert known.content == unknown.content == b""
    assert after_known == before + 1
    assert total() == after_known


def test_FR_IAM_022_removed_or_suspended_members_are_not_audited(
    api: Any, world: Any, admin_engine: Engine, events_on: None
) -> None:
    person = W.add_member(admin_engine, world.a.tenant_id, ["teacher"], status="suspended")
    assert post(api, body(person.subject, "sign_in_locked")).status_code == 202
    assert audits(admin_engine, world.a.tenant_id, "auth.login.locked", person) == []


def test_FR_IAM_024_audit_and_notices_share_one_transaction(
    api: Any,
    school: Any,
    admin_engine: Engine,
    events_on: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    person = school.people["teacher"]

    def broken(*_args: Any) -> None:
        raise RuntimeError("synthetic notice failure")

    monkeypatch.setattr(identity_service, "LOCKED_HOOKS", [broken])
    raw = body(person.subject, "sign_in_locked")
    try:
        failed = post(api, raw)
    except RuntimeError:
        pass
    else:
        assert failed.status_code == 500
    assert audits(admin_engine, school.tenant_id, "auth.login.locked", person) == []
    # The nonce was released: the Lambda's retry of the same event goes through.
    monkeypatch.undo()
    enable(monkeypatch)
    assert post(api, raw).status_code == 202
    assert len(audits(admin_engine, school.tenant_id, "auth.login.locked", person)) == 1


# --- lockout notices (FR-IAM-026..028; D95) ---------------------------------------------------


def test_FR_IAM_026_cognito_lockout_notifies_the_person_and_user_admins_once_per_window(
    api: Any, school: Any, admin_engine: Engine, events_on: None
) -> None:
    person = school.people["teacher"]
    assert post(api, body(person.subject, "sign_in_locked")).status_code == 202
    [locked] = audits(admin_engine, school.tenant_id, "auth.login.locked", person)
    assert locked["summary"]["scope"] == "cognito"

    rows = notices(admin_engine, school.tenant_id)
    by_recipient = {r["recipient_membership_id"]: r for r in rows}
    assert set(by_recipient) == {
        person.membership_id,
        school.people["owner"].membership_id,
        school.people["office_admin"].membership_id,
    }
    own = by_recipient[person.membership_id]
    assert own["template_key"] == "auth.sign_in_locked"
    assert own["params"] == {"source": "cognito"}
    admin_row = by_recipient[school.people["owner"].membership_id]
    assert admin_row["template_key"] == "auth.member_sign_in_locked"
    assert admin_row["resource_type"] == "staff_account"
    assert admin_row["resource_id"] == person.user_id
    # Names are never stored: params hold the source code only.
    assert person.display_name not in json.dumps(rows, default=str)

    # A second lockout in the same window is audited again but sends no second notice.
    assert post(api, body(person.subject, "sign_in_locked")).status_code == 202
    assert len(audits(admin_engine, school.tenant_id, "auth.login.locked", person)) == 2
    assert len(notices(admin_engine, school.tenant_id)) == len(rows)


def test_FR_IAM_028_admin_notice_names_the_member_at_read_time(
    api: Any, school: Any, admin_engine: Engine, events_on: None
) -> None:
    person = school.people["teacher"]
    assert post(api, body(person.subject, "sign_in_locked")).status_code == 202
    admin = school.people["office_admin"]
    res = api.call(admin, "GET", "/api/v1/notifications", tenant=school.tenant_id)
    assert res.status_code == 200
    [item] = [n for n in res.json()["data"] if n["template_key"] == "auth.member_sign_in_locked"]
    assert item["title"] == f"Sign-in paused for {person.display_name}"
    assert item["resource_id"] == str(person.user_id)
    # The person's own notice does not name anyone and links nowhere.
    own = api.call(person, "GET", "/api/v1/notifications", tenant=school.tenant_id).json()["data"]
    [mine] = [n for n in own if n["template_key"] == "auth.sign_in_locked"]
    assert mine["resource_id"] is None
    assert "typed wrongly" in mine["body"]


def test_FR_IAM_027_notice_window_key_is_per_person_and_window() -> None:
    a, b = uuid.uuid4(), uuid.uuid4()
    window = dt.timedelta(minutes=rules().lockout_notice_window_minutes)
    start = dt.datetime(2026, 11, 16, 9, 0, tzinfo=dt.UTC)
    assert lockout_notice_key(a, start) != lockout_notice_key(b, start)
    assert lockout_notice_key(a, start) != lockout_notice_key(a, start + window)
    assert str(a) in lockout_notice_key(a, start)


def test_FR_IAM_026_schoolos_lockout_sends_the_same_notices(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    rl.set_rate_limiter(
        rl.RateLimiter(rl.load_config(), rl.InMemoryRateLimitStore(), hash_key=b"synthetic-key")
    )
    try:
        person = W.add_member(admin_engine, school.tenant_id, ["principal"])
        free = rl.load_config().auth_failures.subject_ip.free_failures
        for _ in range(free + 1):
            res = api.call(person, "POST", "/api/v1/me/login-event", mfa=False)
            assert res.status_code == 403
    finally:
        rl.set_rate_limiter(None)
    assert len(audits(admin_engine, school.tenant_id, "auth.login.locked", person)) == 1
    rows = [
        r
        for r in notices(admin_engine, school.tenant_id)
        if r["recipient_membership_id"] == person.membership_id
        or r["resource_id"] == person.user_id
    ]
    assert {r["template_key"] for r in rows} == {
        "auth.sign_in_locked",
        "auth.member_sign_in_locked",
    }
    assert all(r["params"] == {"source": "schoolos"} for r in rows)
    admins = {
        r["recipient_membership_id"]
        for r in rows
        if r["template_key"] == "auth.member_sign_in_locked"
    }
    # user.manage holders, never the locked person (a principal holds user.manage too).
    assert person.membership_id not in admins
    assert {
        school.people["owner"].membership_id,
        school.people["office_admin"].membership_id,
    } <= admins
    assert school.people["teacher"].membership_id not in admins


def test_FR_IAM_026_break_glass_members_get_no_lockout_notice(
    api: Any, school: Any, admin_engine: Engine, events_on: None
) -> None:
    # A break-glass membership that (synthetically) also holds office_admin's user.manage must
    # still never be notified (identity.active_holders leaves platform_support out).
    with tenant_session(school.tenant_id) as session:
        identity_service._ensure_breakglass_role(session)
    support = W.add_member(admin_engine, school.tenant_id, ["office_admin", "platform_support"])
    with admin_engine.connect() as c:
        held: int = c.execute(
            text(
                "SELECT count(*) FROM core.membership_roles mr JOIN core.roles r"
                " ON r.id = mr.role_id WHERE mr.membership_id = :m AND r.key = 'platform_support'"
            ),
            {"m": support.membership_id},
        ).scalar_one()
    assert held == 1
    person = school.people["teacher"]
    assert post(api, body(person.subject, "sign_in_locked")).status_code == 202
    recipients = {r["recipient_membership_id"] for r in notices(admin_engine, school.tenant_id)}
    assert support.membership_id not in recipients
    assert school.people["office_admin"].membership_id in recipients
