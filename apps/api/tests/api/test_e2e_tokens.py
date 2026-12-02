"""End to end through real token checks: BFF service token + access token (ES256, the process's own
keys) -> principal -> membership resolution -> require() (SEC-003..005, FR-IAM-001,
FR-IAM-002). Synthetic keys and identities only."""

from __future__ import annotations

import sys
import time
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from app.authz.kv import InMemoryKV, set_kv_store
from app.core.config import STAFF_AUDIENCE, get_settings
from app.identity.auth_keys import signing_keys
from app.identity.service_token import (
    SERVICE_TOKEN_HEADER,
    InMemoryReplayStore,
    ServiceTokenVerifier,
    get_service_token_verifier,
)
from app.main import create_app

pytestmark = pytest.mark.db
W = sys.modules["sos_test_api_world"]

SERVICE_KEY = "synthetic-e2e-service-token-key-0123456789"


class Idp:
    def mint(self, subject: str, *, auth_age: int = 30, mfa: bool = True) -> str:
        now = int(time.time())
        claims: dict[str, Any] = {
            "iss": get_settings().staff_issuer,
            "sub": subject,
            "aud": STAFF_AUDIENCE,
            "token_use": "access",
            "iat": now,
            "exp": now + 600,
            "auth_time": now - auth_age,
            "sid": str(uuid.uuid4()),
            "sos:mfa": mfa,
        }
        return signing_keys().sign(claims)


@pytest.fixture
def e2e(app_engine: Engine, platform_engine: Engine) -> Iterator[tuple[TestClient, Idp, Any]]:
    idp = Idp()
    service = ServiceTokenVerifier(SERVICE_KEY, replay_store=InMemoryReplayStore())
    set_kv_store(InMemoryKV())
    app = create_app()
    app.dependency_overrides[get_service_token_verifier] = lambda: service
    with TestClient(app) as client:
        yield client, idp, service
    set_kv_store(None)


def _headers(service: ServiceTokenVerifier, token: str) -> dict[str, str]:
    return {SERVICE_TOKEN_HEADER: service.issue(), "Authorization": f"Bearer {token}"}


def test_SEC_003_real_tokens_end_to_end(
    world: Any, e2e: tuple[TestClient, Idp, Any], admin_engine: Engine
) -> None:
    client, idp, service = e2e
    owner = world.person("owner")
    res = client.get("/api/v1/me", headers=_headers(service, idp.mint(owner.subject)))
    assert res.status_code == 200, res.text
    assert res.json()["user_id"] == str(owner.user_id)

    # Step-up (SEC-005): stale auth_time -> 428, fresh -> 201.
    body = {
        "idp_subject": f"sub-{uuid.uuid4().hex}",
        "display_name": "Synthetic E2E Invitee",
        "roles": ["teacher"],
    }
    stale = client.post(
        "/api/v1/users", json=body, headers=_headers(service, idp.mint(owner.subject, auth_age=900))
    )
    assert stale.status_code == 428
    assert stale.json()["code"] == "step_up_required"
    fresh = client.post(
        "/api/v1/users", json=body, headers=_headers(service, idp.mint(owner.subject))
    )
    assert fresh.status_code == 201, fresh.text

    # FR-IAM-002: a privileged role without the MFA claim is refused.
    no_mfa = client.get("/api/v1/me", headers=_headers(service, idp.mint(owner.subject, mfa=False)))
    assert no_mfa.status_code == 403
    assert no_mfa.json()["code"] == "mfa_required"

    # Permission denial with real tokens.
    staff = world.person("office_staff")
    denied = client.get("/api/v1/users", headers=_headers(service, idp.mint(staff.subject)))
    assert denied.status_code == 403

    # Missing service token -> 401 before any membership lookup.
    anon = client.get("/api/v1/me", headers={"Authorization": f"Bearer {idp.mint(owner.subject)}"})
    assert anon.status_code == 401
