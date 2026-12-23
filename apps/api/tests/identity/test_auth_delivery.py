"""Account events into the audit chains, notices and link e-mails (ADR-0080 decisions 8, 12;
FR-ACC-017..020; FR-IAM-024, FR-IAM-026..029). Synthetic people only."""

from __future__ import annotations

import json
import sys
import uuid
from typing import Any

import pytest
from sqlalchemy import Engine, text

import app.notifications.service  # noqa: F401  (registers the notices)
from app.audit import service as audit
from app.core.config import EmailProviderKind, get_settings
from app.core.db import auth_session, platform_session, tenant_session
from app.identity import accounts, auth_delivery, sign_in
from app.identity import auth_repository as repo
from app.identity import service as identity
from app.identity.accounts import SYSTEM, Actor
from app.identity.throttle import Lockout
from app.notifications import account_emails, email

pytestmark = pytest.mark.db
A = sys.modules["sos_test_auth_support"]
W = sys.modules["sos_test_api_world"]
GOOD = A.GOOD_PASSWORD


@pytest.fixture(autouse=True)
def _delivered(app_engine: Engine, platform_engine: Engine, auth_engine: Engine) -> None:
    """Nothing is waiting from other tests (they share the database)."""
    del app_engine, platform_engine, auth_engine
    while auth_delivery.deliver_pending(500).delivered:
        pass


def _chain(admin: Engine, tenant: uuid.UUID, like: str = "auth.%") -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = A.rows(
        admin,
        "SELECT action, resource_type, resource_id, actor_type, actor_id, summary "
        "FROM audit.events "
        "WHERE tenant_id = :t AND action LIKE :l ORDER BY seq",
        t=tenant,
        l=like,
    )
    return found


def _notices(admin: Engine, tenant: uuid.UUID) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = A.rows(
        admin,
        "SELECT recipient_membership_id AS who, template_key AS key, params, resource_type, "
        "resource_id FROM ops.notifications WHERE tenant_id = :t AND template_key LIKE 'auth.%' "
        "ORDER BY created_at, id",
        t=tenant,
    )
    return found


def _lock(account: Any) -> None:
    sign_in._record_lock(account.id, Lockout("account", 11, 30), "password", None)


# --- which chain ---------------------------------------------------------------------------------


def test_FR_ACC_017_a_staff_event_reaches_every_school_of_the_person_once(
    admin_engine: Engine, school: uuid.UUID
) -> None:
    second, third = W.provision_school(), W.provision_school()
    who = A.person()
    user_id, m1 = A.link_member(admin_engine, who, school, "teacher")
    m2, m3 = uuid.uuid4(), uuid.uuid4()
    with admin_engine.begin() as c:
        A.add_membership(c, second, user_id, m2, "teacher", "active")
        A.add_membership(c, third, user_id, m3, "teacher", "invited")
    given = accounts.issue_one_time_password(
        who.id, actor=Actor("admin", uuid.uuid4(), tenant_id=school)
    )
    assert auth_delivery.deliver_pending().failed == 0
    [here] = _chain(admin_engine, school, "auth.password.%")
    [there] = _chain(admin_engine, second, "auth.password.%")
    assert (here["resource_type"], here["resource_id"]) == ("membership", m1)
    assert (there["resource_type"], there["resource_id"]) == ("membership", m2)
    assert here["summary"]["by"] == "admin"
    # The other school learns that it happened, not who in the first one did it.
    assert (here["actor_type"], there["actor_type"], there["actor_id"]) == ("user", "system", None)
    # A school they have not accepted learns nothing (DL-09).
    assert _chain(admin_engine, third) == []
    # Again (a crash before delivered_at): nothing twice.
    with admin_engine.begin() as c:
        c.execute(text("ALTER TABLE auth.events DISABLE TRIGGER events_append_only"))
        c.execute(
            text("UPDATE auth.events SET delivered_at = NULL WHERE account_id = :a"), {"a": who.id}
        )
        c.execute(text("ALTER TABLE auth.events ENABLE TRIGGER events_append_only"))
    auth_delivery.deliver_pending()
    assert len(_chain(admin_engine, school, "auth.password.%")) == 1
    assert len(_notices(admin_engine, school)) == len({(n["who"], n["key"]) for n in _notices(
        admin_engine, school
    )})  # fmt: skip
    # Neither the password nor the name is in an event, an audit row or a notice.
    stored = json.dumps(
        [
            _chain(admin_engine, school),
            _notices(admin_engine, school),
            A.rows(admin_engine, "SELECT * FROM auth.events WHERE account_id = :a", a=who.id),
        ],
        default=str,
    )
    for secret in (given.password, given.password.replace("-", ""), who.sign_in_name):
        assert secret not in stored
    with tenant_session(school) as session:
        assert audit.verify_chain(session, school).ok


def test_FR_ACC_017_someone_who_has_not_answered_yet_and_someone_without_a_school(
    admin_engine: Engine, school: uuid.UUID
) -> None:
    invited, nobody = A.person(), A.person()
    _, membership = A.link_member(admin_engine, invited, school, "teacher", status="invited")
    for who in (invited, nobody):
        accounts.end_sessions(who.id, actor=SYSTEM)
    assert auth_delivery.deliver_pending().failed == 0
    ended = _chain(admin_engine, school, "auth.sessions.ended")
    assert [e["resource_id"] for e in ended] == [membership]
    waiting = A.rows(admin_engine, "SELECT 1 FROM auth.events WHERE delivered_at IS NULL")
    assert waiting == []


def test_FR_ACC_017_operator_events_reach_the_platform_chain(admin_engine: Engine) -> None:
    op = A.person(realm="operator")
    colleague = uuid.uuid4()
    accounts.reset_two_step(op.id, actor=Actor("operator", colleague))
    auth_delivery.deliver_pending()
    rows = A.rows(
        admin_engine,
        "SELECT actor_type, actor_id, resource_id FROM platform.audit_events "
        "WHERE action = 'auth.two_step.reset' AND resource_id = :a",
        a=op.id,
    )
    assert rows == [{"actor_type": "operator", "actor_id": colleague, "resource_id": op.id}]
    with platform_session() as session:
        assert audit.verify_platform_chain(session).ok


def test_FR_ACC_017_a_failing_event_waits_and_does_not_hold_up_the_others(
    admin_engine: Engine,
    school: uuid.UUID,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    bad, good = A.person(), A.person()
    A.link_member(admin_engine, bad, school, "teacher")
    A.link_member(admin_engine, good, school, "teacher")
    auth_delivery.deliver_pending()
    real = identity.schools_of_account

    def broken(subject: str, **kw: Any) -> Any:
        if subject == bad.subject:
            raise RuntimeError("synthetic failure")
        return real(subject, **kw)

    monkeypatch.setattr(identity, "schools_of_account", broken)
    for who in (bad, good):
        accounts.end_sessions(who.id, actor=SYSTEM)
    capsys.readouterr()
    result = auth_delivery.deliver_pending()
    assert (result.delivered, result.failed) == (1, 1)
    out = capsys.readouterr()
    assert "security.auth.event_delivery_failed" in out.out + out.err
    [row] = A.rows(
        admin_engine, "SELECT * FROM auth.events WHERE delivered_at IS NULL AND account_id = :a",
        a=bad.id,
    )  # fmt: skip
    assert (row["attempts"], row["last_error"]) == (1, "delivery_failed")
    assert row["next_attempt_at"] is not None
    assert auth_delivery.deliver_pending().failed == 0, "not again before its time"
    monkeypatch.setattr(identity, "schools_of_account", real)
    with admin_engine.begin() as c:
        c.execute(
            text("UPDATE auth.events SET next_attempt_at = now() WHERE account_id = :a"),
            {"a": bad.id},
        )
    assert auth_delivery.deliver_pending().delivered == 1


# --- notices --------------------------------------------------------------------------------------


def test_FR_ACC_019_the_person_and_the_owner_hear_of_an_admins_reset(
    admin_engine: Engine, school: uuid.UUID
) -> None:
    owner = W.add_member(admin_engine, school, ["owner"])
    clerk = W.add_member(admin_engine, school, ["office_admin"])
    who = A.person()
    user_id, membership = A.link_member(admin_engine, who, school, "teacher")
    actor = Actor("admin", clerk.user_id, tenant_id=school)
    accounts.reset_password_by_admin(who.id, actor=actor)
    accounts.reset_mfa_by_admin(who.id, actor=actor)
    auth_delivery.deliver_pending()
    seen = [(n["who"], n["key"], n["params"]["change"]) for n in _notices(admin_engine, school)]
    assert seen == [
        (membership, "auth.account_changed", "admin_password"),
        (owner.membership_id, "auth.member_account_reset", "admin_password"),
        (membership, "auth.account_changed", "admin_two_step"),
        (owner.membership_id, "auth.member_account_reset", "admin_two_step"),
    ]
    owners = [n for n in _notices(admin_engine, school) if n["who"] == owner.membership_id]
    assert all((n["resource_type"], n["resource_id"]) == ("staff_account", user_id) for n in owners)
    assert _chain(admin_engine, school, "auth.password.%")[-1]["actor_id"] == clerk.user_id


def test_FR_ACC_029_the_person_hears_of_an_address_that_now_gets_their_links(
    bff: Any, admin_engine: Engine, school: uuid.UUID, mailbox: email.FakeEmailSender
) -> None:
    """Also an account that had no address before, whose old address can therefore not be told."""
    who = A.person()
    _, membership = A.link_member(admin_engine, who, school, "teacher")
    with auth_session() as session:
        account = repo.lock_account(session, who.id)
        assert account is not None
        address = f"new.{uuid.uuid4().hex[:8]}@example.test"
        by = Actor("self")
        accounts.add_link(session, account, "verify_email", by, email=address, send=True)
    account_emails.send_pending()
    token = mailbox.sent[0].text.split("#token=")[1].split()[0]
    assert bff.post("/auth/links/redeem", {"token": token}).json()["status"] == "email_verified"
    auth_delivery.deliver_pending()
    seen = [(n["who"], n["params"]["change"]) for n in _notices(admin_engine, school)]
    assert seen == [(membership, "email")]


def test_FR_IAM_026_a_lock_notifies_the_person_and_the_user_admins_once_per_window(
    admin_engine: Engine, school: uuid.UUID
) -> None:
    owner = W.add_member(admin_engine, school, ["owner"])
    clerk = W.add_member(admin_engine, school, ["office_admin"])
    who = A.person()
    user_id, membership = A.link_member(admin_engine, who, school, "teacher")
    _lock(who)
    _lock(who)
    auth_delivery.deliver_pending()
    locked = _chain(admin_engine, school, "auth.login.locked")
    assert len(locked) == 2, "every lock is audited"
    assert locked[0]["actor_type"] == "system"
    assert {k: locked[0]["summary"][k] for k in ("scope", "failures", "reason")} == {
        "scope": "account",
        "failures": 11,
        "reason": "password",
    }
    rows = _notices(admin_engine, school)
    assert {(n["who"], n["key"]) for n in rows} == {
        (membership, "auth.sign_in_locked"),
        (owner.membership_id, "auth.member_sign_in_locked"),
        (clerk.membership_id, "auth.member_sign_in_locked"),
    }
    assert len(rows) == 3, "one notice per window"
    assert all(n["params"] == {"source": "password"} for n in rows)
    assert {n["resource_id"] for n in rows} == {None, user_id}


def test_FR_IAM_024_the_audit_event_and_its_notices_share_one_transaction(
    admin_engine: Engine, school: uuid.UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    who = A.person()
    A.link_member(admin_engine, who, school, "teacher")
    auth_delivery.deliver_pending()

    def broken(*_: Any) -> None:
        raise RuntimeError("synthetic notice failure")

    monkeypatch.setattr(identity, "LOCKED_HOOKS", [broken])
    _lock(who)
    assert auth_delivery.deliver_pending().failed == 1
    assert _chain(admin_engine, school, "auth.login.locked") == []


# --- e-mails --------------------------------------------------------------------------------------


@pytest.fixture
def mailbox(monkeypatch: pytest.MonkeyPatch) -> email.FakeEmailSender:
    on = get_settings().model_copy(
        update={
            "email_provider": EmailProviderKind.FAKE,
            "email_app_url": "https://app.example.test",
        }
    )
    for module in (accounts, account_emails, sign_in):
        monkeypatch.setattr(module, "get_settings", lambda: on)
    with auth_session() as session:
        session.execute(text("UPDATE auth.links SET delivery = 'failed' WHERE delivery = 'queued'"))
    fake = email.fake_sender()
    fake.clear()
    return fake


def test_FR_ACC_018_a_setup_link_is_mailed_once_and_proves_the_address(
    bff: Any,
    admin_engine: Engine,
    mailbox: email.FakeEmailSender,
    capsys: pytest.CaptureFixture[str],
) -> None:
    address = f"New.{uuid.uuid4().hex[:8]}@example.test"
    who = A.person(password=None, email=address)
    accounts.send_setup_link(who.id, actor=Actor("admin", uuid.uuid4()))
    capsys.readouterr()
    assert account_emails.send_pending() == 1
    assert account_emails.send_pending() == 0
    [mail] = mailbox.sent
    assert (mail.to, mail.template_key) == (address.lower(), "account.setup_link")
    assert "72 hours" in mail.text
    url = next(line for line in mail.text.splitlines() if line.startswith("https://"))
    assert url.startswith("https://app.example.test/set-password#token=sl_")
    token = url.split("#token=")[1]
    logs = "".join(capsys.readouterr())
    assert "notifications.account_email.sent" in logs
    assert address.lower() not in logs.lower()
    assert token not in logs
    done = bff.post("/auth/links/redeem", {"token": token, "new_password": GOOD})
    assert done.json()["status"] == "signed_in", done.text
    bff.signed_in(address, GOOD)  # the address is confirmed: it signs in
    assert "auth.email.confirmed" in A.events(admin_engine, who)
    [row] = A.rows(
        admin_engine, "SELECT salt, delivery FROM auth.links WHERE account_id = :a", a=who.id
    )
    assert row["delivery"] == "sent"


def test_SEC_056_a_setup_link_to_a_confirmed_address_of_someone_else_claims_nothing(
    bff: Any, mailbox: email.FakeEmailSender
) -> None:
    address = f"shared.{uuid.uuid4().hex[:8]}@example.test"
    first = A.person(email=address, confirmed=True)
    second = A.person(password=None, email=address)
    accounts.send_setup_link(second.id, actor=SYSTEM)
    account_emails.send_pending()
    token = mailbox.sent[0].text.split("#token=")[1].split()[0]
    other = A.OTHER_PASSWORD
    assert bff.post(
        "/auth/links/redeem", {"token": token, "new_password": other}
    ).status_code == 200  # fmt: skip
    info = accounts.get_account(second.id)
    assert info is not None
    assert info.email_confirmed is False
    assert bff.signed_in(address, GOOD)["subject"] == first.subject
    assert bff.sign_in(address, other).status_code == 401


def test_FR_ACC_018_an_unreachable_provider_is_asked_again_an_unknown_outcome_is_not(
    admin_engine: Engine, mailbox: email.FakeEmailSender, monkeypatch: pytest.MonkeyPatch
) -> None:
    def state(account: Any) -> tuple[str, int]:
        [row] = A.rows(
            admin_engine, "SELECT delivery, attempts FROM auth.links WHERE account_id = :a",
            a=account.id,
        )  # fmt: skip
        return row["delivery"], row["attempts"]

    class Sender:
        def __init__(self, error: Exception) -> None:
            self.error = error

        def send(self, _: Any) -> str:
            raise self.error

    for error, expected in (
        (email.EmailUnavailable("x"), "queued"),
        (email.EmailOutcomeUnknown("x"), "failed"),
        (email.EmailRejected("x"), "failed"),
    ):
        who = A.person(password=None, email=f"r.{uuid.uuid4().hex[:8]}@example.test")
        accounts.send_setup_link(who.id, actor=SYSTEM)
        with monkeypatch.context() as patched:
            patched.setattr(email, "get_sender", lambda _, e=error: Sender(e))
            account_emails.send_pending()
        assert state(who) == (expected, 1)
        assert account_emails.send_pending() == 0, "not before its time"
        with admin_engine.begin() as c:
            c.execute(
                text("UPDATE auth.links SET next_attempt_at = now() WHERE account_id = :a"),
                {"a": who.id},
            )
        assert account_emails.send_pending() == (1 if expected == "queued" else 0)


def test_FR_ACC_018_no_mail_when_email_is_off(mailbox: email.FakeEmailSender) -> None:
    from app.core.errors import Conflict

    who = A.person(password=None)
    with pytest.raises(Conflict, match="Add an e-mail address") as missing:
        accounts.send_setup_link(who.id, actor=SYSTEM)
    assert missing.value.code == "email_missing"
    assert mailbox.sent == []


# --- accounts of people who leave, and their profile ----------------------------------------------


def test_FR_ACC_020_offboarding_deletes_the_accounts_only_that_school_had(
    admin_engine: Engine, school: uuid.UUID
) -> None:
    other = W.provision_school()
    sole, shared = A.person(), A.person()
    A.link_member(admin_engine, sole, school, "teacher")
    user_id, _ = A.link_member(admin_engine, shared, school, "teacher")
    with admin_engine.begin() as c:
        A.add_membership(c, other, user_id, uuid.uuid4(), "teacher", "active")
    with tenant_session(school) as session:
        assert identity.clear_sole_profiles(session) == 1
    assert accounts.get_account(sole.id) is None
    assert accounts.get_account(shared.id) is not None


def test_FR_ACC_020_a_profile_edit_reaches_the_account_and_unconfirms_the_address(
    admin_engine: Engine, school: uuid.UUID
) -> None:
    who = A.person(email=f"old.{uuid.uuid4().hex[:8]}@example.test", confirmed=True)
    with tenant_session(school) as session:
        identity._sync_account_on_commit(session, who.subject, {"display_name": "New Synthetic"})
    info = accounts.get_account(who.id)
    assert info is not None
    assert (info.display_name, info.email_confirmed) == ("New Synthetic", True)
    with tenant_session(school) as session:
        identity._sync_account_on_commit(session, who.subject, {"email": "new@example.test"})
    info = accounts.get_account(who.id)
    assert info is not None
    assert (info.email, info.email_confirmed) == ("new@example.test", False)
    with pytest.raises(RuntimeError), tenant_session(school) as session:  # noqa: PT012
        identity._sync_account_on_commit(session, who.subject, {"email": "lost@example.test"})
        raise RuntimeError  # rolled back
    info = accounts.get_account(who.id)
    assert info is not None
    assert info.email == "new@example.test"


def test_FR_ACC_020_expired_state_is_deleted_after_a_week_and_old_events_after_400_days(
    bff: Any, admin_engine: Engine
) -> None:
    who = A.person()
    bff.enrol(bff.signed_in(who.sign_in_name, GOOD)["access_token"])
    bff.sign_in(who.sign_in_name, GOOD)
    accounts.make_setup_link(who.id, actor=SYSTEM)
    auth_delivery.deliver_pending()

    def counts() -> list[int]:
        return [
            A.rows(
                admin_engine, f"SELECT count(*) AS n FROM auth.{t} WHERE account_id = :a", a=who.id
            )[0]["n"]
            for t in ("tickets", "links", "sessions", "events")
        ]

    auth_delivery.purge()
    before = counts()
    assert min(before) >= 1
    with admin_engine.begin() as c:
        for table in ("tickets", "links", "sessions"):
            c.execute(
                text(
                    f"UPDATE auth.{table} SET created_at = created_at - interval '11 days', "
                    "expires_at = expires_at - interval '11 days' WHERE account_id = :a"
                ),
                {"a": who.id},
            )
        c.execute(text("ALTER TABLE auth.events DISABLE TRIGGER events_append_only"))
        c.execute(
            text(
                "UPDATE auth.events SET occurred_at = now() - interval '401 days' "
                "WHERE account_id = :a"
            ),
            {"a": who.id},
        )
        c.execute(text("ALTER TABLE auth.events ENABLE TRIGGER events_append_only"))
    auth_delivery.purge()
    assert counts() == [0, 0, 0, 0]


# --- for the second half --------------------------------------------------------------------------


def test_FR_ACC_021_suggested_names_are_free_and_valid(auth_engine: Engine) -> None:
    code = f"c{uuid.uuid4().hex[:8]}"
    assert accounts.suggest_sign_in_name("Lakshmi Devi Rao", code) == f"lakshmi.{code}"
    A.person(password=None, name=f"lakshmi.{code}")
    assert accounts.suggest_sign_in_name("Lakshmi Devi Rao", code) == f"lakshmidevi.{code}"
    A.person(password=None, name=f"lakshmidevi.{code}")
    A.person(password=None, name=f"lakshmidevirao.{code}")
    assert accounts.suggest_sign_in_name("Lakshmi Devi Rao", code) == f"lakshmi2.{code}"
    for name in ("లక్ష్మి", "K. V. S.", "  ", "Renée O'Neil"):
        suggested = accounts.suggest_sign_in_name(name, "Demo G6/A")
        assert accounts.SIGN_IN_NAME.fullmatch(suggested), suggested
        assert suggested.endswith(".demo-g6-a")


def test_FR_ACC_021_a_taken_name_is_409_and_a_failed_addition_leaves_no_account(
    auth_engine: Engine,
) -> None:
    from app.core.errors import Conflict, ValidationFailed

    who = A.person(password=None)
    with pytest.raises(Conflict) as taken:
        A.person(password=None, name=str(who.sign_in_name).upper())
    assert taken.value.code == "sign_in_name_taken"
    with pytest.raises(ValidationFailed):
        A.person(password=None, name="someone@example.test")
    name = f"gone.{uuid.uuid4().hex[:8]}"
    made = []
    with (  # noqa: PT012
        pytest.raises(RuntimeError),
        accounts.new_account(
            realm="staff", display_name="Synthetic", sign_in_name=name, actor=SYSTEM
        ) as account,
    ):
        made.append(account.id)
        raise RuntimeError("the membership was refused")
    assert accounts.get_account(made[0]) is None
    found = accounts.account_by_sign_in_name(f" {str(who.sign_in_name).upper()}")
    assert found is not None
    assert found.id == who.id
    assert repr(found).count(str(who.sign_in_name)) == 0
    with auth_session() as session:
        assert repo.account_by_name(session, name) is None


def test_FR_IAM_017_an_admins_unlock_ends_the_wait_after_wrong_passwords(
    make_bff: Any, admin_engine: Engine, school: uuid.UUID, auth_app: Any
) -> None:
    from app.identity.principal import get_principal

    owner = W.add_member(admin_engine, school, ["owner"])
    who = A.person()
    user_id, _ = A.link_member(admin_engine, who, school, "teacher")
    from app.core import ratelimit

    limiter = ratelimit.get_rate_limiter()
    key = accounts.identifier_partition("staff", str(who.sign_in_name))
    for _ in range(11):  # more than one minute's worth of wrong passwords from many addresses
        limiter.count_failure("password", key)
    assert make_bff().sign_in(who.sign_in_name, GOOD).status_code == 429
    assert limiter.blocked_for("password", key) > 0
    auth_app.dependency_overrides[get_principal] = W.fake_principal
    try:
        from fastapi.testclient import TestClient

        res = W.Api(TestClient(auth_app)).call(
            owner, "POST", f"/api/v1/users/{user_id}/sign-in-unlock"
        )
    finally:
        del auth_app.dependency_overrides[get_principal]
    assert res.status_code == 200, res.text
    assert res.json()["was_locked"] is True
    assert limiter.blocked_for("password", key) == 0
    make_bff().signed_in(who.sign_in_name, GOOD)


def test_FR_DDA_462_a_stopped_run_leaves_the_emails_not_yet_tried_in_the_queue(
    admin_engine: Engine, mailbox: email.FakeEmailSender, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A run that dies part way (a restart, the database away while it records the result) used
    to strand every e-mail it had taken: ``sending`` is never picked up again."""
    people = [
        A.person(password=None, email=f"q.{uuid.uuid4().hex[:8]}@example.test") for _ in range(3)
    ]
    for who in people:
        accounts.send_setup_link(who.id, actor=SYSTEM)
    real = mailbox.send

    def dies(message: email.EmailMessage) -> str:
        raise RuntimeError("synthetic: the worker stopped")

    monkeypatch.setattr(mailbox, "send", dies)
    with pytest.raises(RuntimeError):
        account_emails.send_pending()
    monkeypatch.setattr(mailbox, "send", real)
    assert account_emails.send_pending() == 2, "the two never tried are still queued"
    assert len(mailbox.sent) == 2
    states = [
        A.rows(admin_engine, "SELECT delivery FROM auth.links WHERE account_id = :a", a=who.id)
        for who in people
    ]
    assert sorted(r[0]["delivery"] for r in states) == ["sending", "sent", "sent"]
