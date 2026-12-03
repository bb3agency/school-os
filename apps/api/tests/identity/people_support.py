"""A school's office and what it does to its people: shared by the tests of people management
(FR-ACC-060..075). Loaded by path, like ``auth_support.py``."""

from __future__ import annotations

import datetime as dt
import sys
import uuid
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.identity import accounts, auth_delivery, people

W = sys.modules["sos_test_api_world"]
A = sys.modules["sos_test_auth_support"]
USERS = "/api/v1/users"
JSON = dict[str, Any]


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
