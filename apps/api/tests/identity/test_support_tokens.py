"""Token confusion between the three families, and the assertion keys' start-up guards (ADR-0023,
ADR-0080 decision 11; SEC-004, SEC-005, SEC-021, FR-IAM-001, FR-IAM-002, FR-ACC-089; T1, T2).

School routes accept staff tokens and break-glass support tokens; operator routes accept operators'
console tokens only. Everything else is refused, whatever it is signed with."""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Iterator
from typing import Annotated, Any

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError

from app.core.config import (
    OPERATOR_AUDIENCE,
    STAFF_AUDIENCE,
    SUPPORT_AUDIENCE,
    DeploymentMode,
    Settings,
    get_settings,
)
from app.core.errors import install_error_handlers
from app.identity.auth_keys import signing_keys
from app.identity.make_keys import key_set, new_signing_key, public_key_set
from app.identity.principal import Principal, get_operator_principal, get_principal
from app.identity.service_token import SERVICE_TOKEN_HEADER, issue_service_token
from app.identity.tokens import unverified_issuer

SUBJECT = "00000000-0000-4000-8000-0000000051a1"
SCHOOL = "00000000-0000-4000-8000-00000000000a"


def mint(issuer: str, audience: str, **overrides: Any) -> str:
    now = int(time.time())
    claims: dict[str, Any] = {
        "iss": issuer,
        "aud": audience,
        "sub": SUBJECT,
        "sid": str(uuid.uuid4()),
        "token_use": "access",
        "iat": now,
        "exp": now + 600,
        "auth_time": now - 30,
        "sos:mfa": True,
        "sos:tenant": SCHOOL,
        **overrides,
    }
    return signing_keys().sign({k: v for k, v in claims.items() if v is not None})


@pytest.fixture
def client() -> Iterator[TestClient]:
    from app.authz.kv import InMemoryKV, set_kv_store

    app = FastAPI()
    install_error_handlers(app)

    @app.get("/school")
    def school(p: Annotated[Principal, Depends(get_principal)]) -> dict[str, Any]:
        return {"kind": p.kind, "tenant": str(p.support_tenant_id)}

    @app.get("/ops")
    def ops(p: Annotated[Principal, Depends(get_operator_principal)]) -> dict[str, Any]:
        return {"kind": p.kind}

    set_kv_store(InMemoryKV())
    with TestClient(app) as c:
        yield c
    set_kv_store(None)


def call(client: TestClient, path: str, token: str) -> Any:
    return client.get(
        path,
        headers={SERVICE_TOKEN_HEADER: issue_service_token(), "Authorization": f"Bearer {token}"},
    )


@pytest.mark.parametrize(
    ("realm", "audience", "school", "ops"),
    [
        ("staff", STAFF_AUDIENCE, "user", None),
        ("staff", OPERATOR_AUDIENCE, None, None),
        ("staff", SUPPORT_AUDIENCE, None, None),
        ("operator", STAFF_AUDIENCE, None, None),
        ("operator", OPERATOR_AUDIENCE, None, "operator"),
        ("operator", SUPPORT_AUDIENCE, "support", None),
    ],
)
def test_SEC_021_each_token_family_works_in_one_place_only(
    client: TestClient, realm: str, audience: str, school: str | None, ops: str | None
) -> None:
    settings = get_settings()
    issuer = settings.staff_issuer if realm == "staff" else settings.operator_issuer
    token = mint(issuer, audience)
    for path, kind in (("/school", school), ("/ops", ops)):
        res = call(client, path, token)
        assert res.status_code == (200 if kind else 401), (path, res.text)
        if kind:
            assert res.json()["kind"] == kind


def test_SEC_021_a_support_token_names_its_one_school_and_two_step(client: TestClient) -> None:
    issuer = get_settings().operator_issuer
    ok = call(client, "/school", mint(issuer, SUPPORT_AUDIENCE))
    assert ok.json() == {"kind": "support", "tenant": SCHOOL}
    for wrong in (None, "everywhere", 5):
        res = call(client, "/school", mint(issuer, SUPPORT_AUDIENCE, **{"sos:tenant": wrong}))
        assert res.status_code == 401, wrong
    weak = call(client, "/school", mint(issuer, SUPPORT_AUDIENCE, **{"sos:mfa": False}))
    assert (weak.status_code, weak.json()["code"]) == (403, "mfa_required")
    # A staff token with the same claim is nobody's support session.
    staff = call(client, "/school", mint(get_settings().staff_issuer, STAFF_AUDIENCE))
    assert staff.json() == {"kind": "user", "tenant": "None"}


def test_unverified_issuer_reads_junk_safely() -> None:
    assert unverified_issuer("not a token") is None
    assert unverified_issuer("x" * 9000) is None
    assert unverified_issuer(mint("https://who.example.test", "x")) == "https://who.example.test"


# --- settings ---------------------------------------------------------------------------------


def keys(value: str, mode: DeploymentMode) -> Settings:
    return Settings(support_assertion_keys=SecretStr(value), deployment_mode=mode)


def test_FR_ACC_089_a_schools_own_host_refuses_private_assertion_keys() -> None:
    private = key_set([new_signing_key(), new_signing_key()])
    public = public_key_set(private)
    keys(private, DeploymentMode.SHARED)
    keys(public, DeploymentMode.DEDICATED)
    for value, mode, message in (
        (private, DeploymentMode.DEDICATED, "public keys only"),
        (public, DeploymentMode.SHARED, "private part"),
        ("{}", DeploymentMode.SHARED, "JWK Set"),
        ('{"keys": []}', DeploymentMode.DEDICATED, "JWK Set"),
        ("nonsense", DeploymentMode.SHARED, "JWK Set"),
    ):
        with pytest.raises(ValidationError, match=message) as err:
            keys(value, mode)
        for jwk in json.loads(private)["keys"]:
            assert jwk["d"] not in str(err.value)
