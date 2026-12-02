"""Login protection: per-account sign-in lockout, its audit, and the office admin unlock
(FR-IAM-005, FR-IAM-015..017; ADR-0075; SEC-054; ASVS 4.0.3 2.2.1).

Refused sign-ins are those the API sees at ``POST /me/login-event`` after the IdP accepted the
credentials (here: a principal without MFA). The limiter is an in-memory one on a test clock.
Synthetic schools and people only.
"""

from __future__ import annotations

import io
import json
import sys
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import Engine

from app.core import ratelimit as rl
from app.core.config import Environment, Settings
from app.core.logging import ALLOWED_FIELDS, clear_context, setup_logging
from app.identity import service as identity_service

pytestmark = pytest.mark.db
W = sys.modules["sos_test_api_world"]
LOGIN = "/api/v1/me/login-event"


class Clock:
    def __init__(self) -> None:
        self.ms = 7_000_000.0

    def __call__(self) -> float:
        return self.ms

    def advance(self, seconds: float) -> None:
        self.ms += seconds * 1000


@pytest.fixture
def clock() -> Iterator[Clock]:
    now = Clock()
    rl.set_rate_limiter(
        rl.RateLimiter(
            rl.load_config(), rl.InMemoryRateLimitStore(clock=now), hash_key=b"synthetic-key"
        )
    )
    yield now
    rl.set_rate_limiter(None)


@pytest.fixture
def lines() -> Iterator[io.StringIO]:
    stream = io.StringIO()
    setup_logging(Settings(env=Environment.CI, log_level="INFO"), stream=stream)
    clear_context()
    yield stream
    clear_context()
    setup_logging(Settings(env=Environment.CI, log_level="INFO"))


@pytest.fixture
def rotating_ip(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Each request comes from the address at the end of the list (tests append new ones)."""
    addresses = ["198.51.100.1"]
    monkeypatch.setattr(rl, "client_ip_of", lambda _request: addresses[-1])
    return addresses


def events(stream: io.StringIO, name: str) -> list[dict[str, Any]]:
    out = [json.loads(line) for line in stream.getvalue().splitlines() if line.strip()]
    return [line for line in out if line.get("event") == name]


def mine(admin: Engine, tenant: uuid.UUID, action: str, person: Any) -> list[dict[str, Any]]:
    return [
        e for e in W.audit_events(admin, tenant, action) if e["resource_id"] == person.membership_id
    ]


def test_FR_IAM_016_lockout_from_one_address_is_audited_with_the_denial(
    world: Any, api: Any, admin_engine: Engine, clock: Clock, lines: io.StringIO
) -> None:
    person = W.add_member(admin_engine, world.a.tenant_id, ["principal"])
    backoff = rl.load_config().auth_failures.subject_ip
    for _ in range(backoff.free_failures):
        assert api.call(person, "POST", LOGIN, mfa=False).status_code == 403
    assert mine(admin_engine, world.a.tenant_id, "auth.login.locked", person) == []

    # The refusal that starts the delay writes the denial and the lockout together.
    assert api.call(person, "POST", LOGIN, mfa=False).status_code == 403
    locked = mine(admin_engine, world.a.tenant_id, "auth.login.locked", person)
    assert len(locked) == 1
    summary = locked[0]["summary"]
    assert summary["scope"] == "account_address"
    assert summary["failures"] == backoff.free_failures + 1
    assert summary["retry_after_s"] == backoff.base_delay_s
    assert summary["reason"] == "mfa_required"
    assert locked[0]["actor_id"] == person.user_id
    denied = mine(admin_engine, world.a.tenant_id, "auth.login.denied", person)
    assert len(denied) == backoff.free_failures + 1

    # IDs, codes and hashes only in the security log (invariant 5).
    [line] = events(lines, "security.auth.locked")
    assert line["outcome"] == "account_address"
    assert set(line) <= set(ALLOWED_FIELDS)
    assert person.subject not in json.dumps(line)

    # Waiting: 429, and further waits do not audit a second lockout.
    assert api.call(person, "POST", LOGIN, mfa=True).status_code == 429
    assert len(mine(admin_engine, world.a.tenant_id, "auth.login.locked", person)) == 1


def test_FR_IAM_015_account_lockout_follows_the_person_across_addresses(
    world: Any, api: Any, admin_engine: Engine, clock: Clock, rotating_ip: list[str]
) -> None:
    person = W.add_member(admin_engine, world.a.tenant_id, ["principal"])
    other = W.add_member(admin_engine, world.a.tenant_id, ["principal"])
    account = rl.load_config().auth_failures.subject
    for n in range(account.free_failures + 1):
        rotating_ip.append(f"198.51.100.{n + 10}")  # a fresh address every attempt
        assert api.call(person, "POST", LOGIN, mfa=False).status_code == 403
        clock.advance(7)  # stay inside the login_event budget (10 per minute)
    locked = mine(admin_engine, world.a.tenant_id, "auth.login.locked", person)
    assert [e["summary"]["scope"] for e in locked] == ["account"]
    assert locked[0]["summary"]["failures"] == account.free_failures + 1

    # A new address does not help: the account waits.
    rotating_ip.append("203.0.113.7")
    refused = api.call(person, "POST", LOGIN, mfa=True)
    assert refused.status_code == 429
    assert 0 < int(refused.headers["Retry-After"]) <= account.base_delay_s
    # Nobody else is locked out, from the same address either.
    assert api.call(other, "POST", LOGIN, mfa=True).status_code == 200

    clock.advance(account.base_delay_s + 1)
    assert api.call(person, "POST", LOGIN, mfa=True).status_code == 200


def test_FR_IAM_017_office_admin_unlocks_and_it_is_audited(
    world: Any, api: Any, admin_engine: Engine, clock: Clock, rotating_ip: list[str]
) -> None:
    person = W.add_member(admin_engine, world.a.tenant_id, ["class_teacher"])
    # The person's partition as the API derives it from their stored identity (in production
    # the tokens' issuer is the staff issuer; the synthetic test tokens carry another one, so
    # the lockout is set up on the limiter directly).
    limiter = rl.get_rate_limiter()
    key = rl.principal_key("user", identity_service.staff_issuer(), person.subject)
    here = f"{key}:{limiter.ip_hash(rotating_ip[-1])}"
    for _ in range(rl.load_config().auth_failures.subject.free_failures + 1):
        limiter.count_failure("subject", key)
        limiter.count_failure("subject_ip", here)
    assert limiter.blocked_for("subject", key) > 0
    assert limiter.blocked_for("subject_ip", here) > 0

    admin = world.person("office_admin")
    res = api.call(admin, "POST", f"/api/v1/users/{person.user_id}/sign-in-unlock")
    assert res.status_code == 200, res.text
    assert res.json() == {"user_id": str(person.user_id), "was_locked": True}
    unlocked = mine(admin_engine, world.a.tenant_id, "auth.login.unlocked", person)
    assert len(unlocked) == 1
    assert unlocked[0]["actor_id"] == admin.user_id
    assert unlocked[0]["summary"]["was_locked"] is True

    assert limiter.blocked_for("subject", key) == 0
    assert limiter.blocked_for("subject_ip", here) == 0
    # Nothing locked any more: still audited, was_locked false.
    again = api.call(admin, "POST", f"/api/v1/users/{person.user_id}/sign-in-unlock")
    assert again.json()["was_locked"] is False


def test_FR_IAM_017_unlock_needs_user_manage_step_up_and_this_school(
    world: Any, api: Any, admin_engine: Engine, clock: Clock
) -> None:
    person = W.add_member(admin_engine, world.a.tenant_id, ["teacher"])
    path = f"/api/v1/users/{person.user_id}/sign-in-unlock"
    assert api.call(world.person("teacher"), "POST", path).status_code == 403
    stale = api.call(world.person("office_admin"), "POST", path, auth_age_s=3600)
    assert stale.status_code == 428
    # Another school's member is not found (no existence leak).
    other = W.add_member(admin_engine, world.b.tenant_id, ["teacher"])
    cross = api.call(
        world.person("office_admin"), "POST", f"/api/v1/users/{other.user_id}/sign-in-unlock"
    )
    assert cross.status_code == 404
    assert mine(admin_engine, world.b.tenant_id, "auth.login.unlocked", other) == []
