"""Synthetic accounts and a BFF for the sign-in tests (ADR-0080). Loaded by path, like ``world.py``.

:class:`Bff` is the web server: it signs each call with a fresh service token and names the
browser's address, and nothing else is replaced: real routes, real tokens, real Argon2.
"""

from __future__ import annotations

import itertools
import time
import uuid
from dataclasses import dataclass
from typing import Any

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app.core.config import get_settings
from app.identity import accounts, two_step
from app.identity.accounts import SYSTEM, AccountInfo
from app.identity.auth_models import Realm
from app.identity.service_token import SERVICE_TOKEN_HEADER, issue_service_token

GOOD_PASSWORD = "velvet-tractor-monsoon-41"
OTHER_PASSWORD = "copper-lantern-parade-88"
_addresses = itertools.count(1)
JSON = dict[str, Any]


def new_address() -> str:
    """A documentation address (RFC 5737, RFC 2544) no other test used."""
    n = next(_addresses)
    return f"198.18.{n // 250}.{n % 250 + 1}"


def base32_secret(text_secret: str) -> bytes:
    import base64

    return base64.b32decode(text_secret + "=" * (-len(text_secret) % 8))


@dataclass
class App:
    """A person's authenticator app. Each call gives a code of a later step, so that a test does not
    wait 30 seconds for the next unspent one (one step of drift is allowed)."""

    secret: bytes
    offset: int = -1

    def code(self) -> str:
        value = two_step.code_at(self.secret, time.time() + self.offset * 30)
        self.offset = min(self.offset + 1, 2)
        return value


@dataclass
class Bff:
    app: Any
    address: str

    def call(
        self, method: str, path: str, *, token: str | None = None, body: JSON | None = None
    ) -> httpx.Response:
        headers = {SERVICE_TOKEN_HEADER: issue_service_token()}
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        client = TestClient(self.app, client=(self.address, 50_000))
        res: httpx.Response = client.request(method, f"/api/v1{path}", json=body, headers=headers)
        return res

    def post(self, path: str, body: JSON | None = None, *, token: str | None = None) -> Any:
        return self.call("POST", path, token=token, body=body)

    def sign_in(self, name: str, password: str, realm: str = "staff") -> httpx.Response:
        res: httpx.Response = self.post(
            "/auth/sign-in", {"realm": realm, "identifier": name, "password": password}
        )
        return res

    def signed_in(self, name: str, password: str, realm: str = "staff") -> JSON:
        """Tokens of someone who needs no second step."""
        res = self.sign_in(name, password, realm)
        assert res.status_code == 200, res.text
        result: JSON = res.json()
        assert result["status"] == "signed_in", result["status"]
        tokens: JSON = result["tokens"]
        return tokens

    def enrol(self, token: str) -> tuple[App, list[str]]:
        """Switch on two-step for a signed-in person."""
        setup = self.post("/me/mfa/setup", token=token)
        assert setup.status_code == 200, setup.text
        app = App(base32_secret(setup.json()["secret"]))
        done = self.post("/me/mfa/setup/confirm", {"code": app.code()}, token=token)
        assert done.status_code == 200, done.text
        return app, done.json()["recovery_codes"]


def person(
    *,
    password: str | None = GOOD_PASSWORD,
    realm: Realm = "staff",
    email: str | None = None,
    confirmed: bool = False,
    name: str | None = None,
) -> AccountInfo:
    """An account with a password of its own (set the way a link sets it)."""
    from app.core.db import auth_session
    from app.identity import auth_repository as repo
    from app.identity.hashing import hash_password

    tag = uuid.uuid4().hex[:10]
    info = accounts.create_account(
        realm=realm,
        display_name="Synthetic Person",
        sign_in_name=(name or f"p{tag}.synth") if realm == "staff" else None,
        email=email or (f"op.{tag}@example.test" if realm == "operator" else None),
        actor=SYSTEM,
    )
    with auth_session() as session:
        row = repo.lock_account(session, info.id)
        assert row is not None
        if password is not None:
            repo.set_credential(session, info.id, hash_password(password))
        if confirmed:
            row.email_confirmed_at = repo.now()
    found = accounts.get_account(info.id)
    assert found is not None
    return found


def link_member(
    admin: Engine, account: AccountInfo, tenant_id: uuid.UUID, role: str, status: str = "active"
) -> tuple[uuid.UUID, uuid.UUID]:
    """``core.users`` and a membership for the account; ``(user id, membership id)``."""
    user_id, membership_id = uuid.uuid4(), uuid.uuid4()
    with admin.begin() as c:
        c.execute(
            text(
                "INSERT INTO core.users (id, idp_issuer, idp_subject, display_name) "
                "VALUES (:u, :i, :s, 'Synthetic Person')"
            ),
            {"u": user_id, "i": get_settings().staff_issuer, "s": account.subject},
        )
        add_membership(c, tenant_id, user_id, membership_id, role, status)
    return user_id, membership_id


def add_membership(  # noqa: PLR0917 - one row, its columns
    c: Any, tenant_id: uuid.UUID, user_id: uuid.UUID, mid: uuid.UUID, role: str, status: str
) -> None:
    c.execute(
        text(
            "INSERT INTO core.memberships (id, tenant_id, user_id, status) VALUES (:m, :t, :u, :s)"
        ),
        {"m": mid, "t": tenant_id, "u": user_id, "s": status},
    )
    c.execute(
        text(
            "INSERT INTO core.membership_roles (tenant_id, membership_id, role_id) "
            "SELECT :t, :m, r.id FROM core.roles r WHERE r.tenant_id = :t AND r.key = :k"
        ),
        {"t": tenant_id, "m": mid, "k": role},
    )


def rows(admin: Engine, sql: str, **params: Any) -> list[JSON]:
    with admin.connect() as c:
        return [dict(r) for r in c.execute(text(sql), params).mappings()]


def events(admin: Engine, account: AccountInfo) -> list[str]:
    return [
        r["action"]
        for r in rows(
            admin, "SELECT action FROM auth.events WHERE account_id = :a ORDER BY seq", a=account.id
        )
    ]
