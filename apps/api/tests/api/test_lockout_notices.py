"""Lockout notices (FR-IAM-026..029; lead decision D95): whoever started the lockout, the person and
the school's user admins hear in the app, once per window. Locks by wrong passwords and codes on the
sign-in pages arrive through ``auth.events`` (tests/identity/test_auth_delivery.py); here SchoolOS's
own refusals at ``/me/login-event`` (ADR-0075), what the admins see, and who is left out."""

from __future__ import annotations

import datetime as dt
import sys
import uuid
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.core import ratelimit as rl
from app.core.db import tenant_session
from app.identity import service as identity_service
from app.identity.auth_config import auth_config, lockout_notice_key
from app.notifications import templates

pytestmark = pytest.mark.db
W = sys.modules["sos_test_api_world"]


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


def lock(school: Any, person: Any) -> None:
    """What every lockout runs in the school's transaction (identity.LOCKED_HOOKS)."""
    with tenant_session(school.tenant_id, person.user_id) as session:
        for hook in identity_service.LOCKED_HOOKS:
            hook(session, school.tenant_id, person.user_id, person.membership_id, "password")


def test_FR_IAM_028_admin_notice_names_the_member_at_read_time(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    person = school.people["teacher"]
    lock(school, person)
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
    window = dt.timedelta(minutes=auth_config().lockout_notice_window_minutes)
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
    api: Any, school: Any, admin_engine: Engine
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
    lock(school, person)
    recipients = {r["recipient_membership_id"] for r in notices(admin_engine, school.tenant_id)}
    assert support.membership_id not in recipients
    assert school.people["office_admin"].membership_id in recipients


def test_FR_IAM_029_lockout_notices_send_no_email() -> None:
    from app.notifications import email

    assert not [k for k in email.email_catalog() if "lock" in k]


def test_FR_IAM_028_member_name_is_filled_at_read_time_only() -> None:
    for key, code in (
        ("auth.member_sign_in_locked", "password"),
        ("auth.member_account_reset", "x"),
    ):
        t = templates.get(key)
        assert t.member_name is not None
        assert "member_name" not in t.params
        assert t.resource_type == "staff_account"
        params = {next(iter(t.params)): code}
        named = templates.render(t.key, params, "en", member_name="Synthetic Staff")
        assert "Synthetic Staff" in named.title
        assert "a staff member" in templates.render(t.key, params, "en").title


def test_FR_IAM_028_member_name_needs_a_staff_account_resource() -> None:
    spec: dict[str, Any] = {
        "params": [],
        "member_name": {"en": "a staff member", "te": "x"},
        "en": {"title": "{member_name}", "body": "b"},
        "te": {"title": "{member_name}", "body": "b"},
    }
    with pytest.raises(templates.TemplateError, match="staff_account"):
        templates._parse_template("x.y", spec)
    spec["resource_type"] = "staff_account"
    assert templates._parse_template("x.y", spec).member_name is not None
    with pytest.raises(templates.TemplateError, match="read time"):
        templates._parse_template("x.y", {**spec, "params": ["member_name"]})
