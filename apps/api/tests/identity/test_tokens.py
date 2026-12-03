"""Access-token verification (FR-IAM-001, FR-IAM-003, FR-IAM-004, SEC-004, SEC-005; threat T2).

Every token is SchoolOS's own (ADR-0080): ES256, ``typ at+jwt``, one audience, checked with this
process's public keys. Keys, subjects and claims are synthetic; nothing is fetched from anywhere."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from jwt.algorithms import ECAlgorithm

from app.core.config import Environment, KeyWrapperKind, Settings
from app.core.errors import Unauthenticated
from app.identity.auth_keys import SigningKeys, parse_signing_keys
from app.identity.tokens import (
    TokenVerifier,
    build_platform_verifier,
    build_support_verifier,
    build_tenant_verifier,
    is_dev_issuer,
)

ISSUER = "https://app.synthetic.test/auth/staff"
AUDIENCE = "schoolos-staff"
SUBJECT = "00000000-0000-4000-8000-000000000001"


def new_keys(kid: str, private: ec.EllipticCurvePrivateKey | None = None) -> SigningKeys:
    key = private or ec.generate_private_key(ec.SECP256R1())
    jwk = {**ECAlgorithm.to_jwk(key, as_dict=True), "kid": kid, "alg": "ES256"}
    return parse_signing_keys(json.dumps({"keys": [jwk]}))


PRIVATE = ec.generate_private_key(ec.SECP256R1())
KEYS = new_keys("key-1", PRIVATE)


def verifier(**overrides: Any) -> TokenVerifier:
    values: dict[str, Any] = {
        "issuer": ISSUER,
        "audience": AUDIENCE,
        "production_like": True,
        "keys": KEYS,
    }
    return TokenVerifier(**{**values, **overrides})


def claims(**overrides: Any) -> dict[str, Any]:
    now = int(time.time())
    base: dict[str, Any] = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "sub": SUBJECT,
        "sid": "00000000-0000-4000-8000-0000000000aa",
        "token_use": "access",
        "iat": now,
        "exp": now + 600,
        "auth_time": now - 30,
        "sos:mfa": True,
    }
    merged = {**base, **overrides}
    return {k: v for k, v in merged.items() if v is not None}


def signed(headers: dict[str, Any] | None = None, **overrides: Any) -> str:
    merged = {"kid": "key-1", "typ": "at+jwt", **(headers or {})}
    return jwt.encode(
        claims(**overrides),
        PRIVATE,
        algorithm="ES256",
        headers={k: v for k, v in merged.items() if v is not None},
    )


def refused(token: Any, code: str = "unauthenticated", **kwargs: Any) -> None:
    with pytest.raises(Unauthenticated) as err:
        verifier(**kwargs).verify(token)
    assert err.value.code == code
    if isinstance(token, str) and token:
        assert token not in str(err.value.detail)


def test_FR_IAM_001_our_own_access_token_is_accepted() -> None:
    out = verifier().verify(signed())
    assert (out.subject, out.issuer, out.mfa) == (SUBJECT, ISSUER, True)
    assert out.session_id == "00000000-0000-4000-8000-0000000000aa"
    assert out.auth_time is not None
    assert "sub" not in repr(out).replace("subject", "")
    with pytest.raises(TypeError):
        out.claims["sub"] = "someone else"  # type: ignore[index]


@pytest.mark.parametrize("value", ["", "x", "a.b.c", "x" * 9000, None, 5])
def test_SEC_004_garbage_is_refused(value: Any) -> None:
    refused(value)


@pytest.mark.parametrize("claim", ["iss", "aud", "sub", "iat", "exp", "token_use"])
def test_SEC_004_every_required_claim_is_required(claim: str) -> None:
    refused(signed(**{claim: None}))


@pytest.mark.parametrize(
    "overrides",
    [
        {"iss": "https://evil.example.test/auth/staff"},
        {"iss": ISSUER + "/"},
        {"aud": "schoolos-operator"},
        {"aud": [AUDIENCE]},  # a list could name two families at once
        {"aud": [AUDIENCE, "schoolos-support"]},
        {"aud": None, "client_id": AUDIENCE},  # the shape of another provider's tokens
        {"token_use": "id"},
        {"sub": " "},
        {"sub": 7},
        {"auth_time": "yesterday"},
        {"auth_time": 4_000_000_000},  # the year 2096: a suite may run longer than an hour
    ],
)
def test_SEC_004_a_wrong_claim_is_refused(overrides: dict[str, Any]) -> None:
    refused(signed(**overrides))


@pytest.mark.parametrize("typ", [None, "JWT", "jwt", "id+jwt", "sos-support+jwt"])
def test_SEC_004_only_the_access_token_type_is_accepted(typ: str | None) -> None:
    """RFC 9068; a break-glass hand-over (``sos-support+jwt``) is never an access token."""
    refused(signed({"typ": typ}))


def test_SEC_004_unknown_and_missing_kid_are_refused() -> None:
    refused(signed({"kid": "key-2"}))
    refused(signed({"kid": None}))
    refused(signed(), keys=new_keys("key-1"))  # the same name, another key


def test_SEC_004_unsigned_and_symmetric_tokens_are_refused() -> None:
    """``none``, and HS256 with our public key as the secret (key confusion)."""

    def part(value: dict[str, Any]) -> str:
        return base64.urlsafe_b64encode(json.dumps(value).encode()).rstrip(b"=").decode()

    head = {"typ": "at+jwt", "kid": "key-1"}
    refused(f"{part({**head, 'alg': 'none'})}.{part(claims())}.")
    public = PRIVATE.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    body = f"{part({**head, 'alg': 'HS256'})}.{part(claims())}"
    mac = hmac.new(public, body.encode(), hashlib.sha256).digest()
    refused(f"{body}.{base64.urlsafe_b64encode(mac).rstrip(b'=').decode()}")


def test_SEC_004_other_algorithms_are_refused() -> None:
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    token = jwt.encode(
        claims(), other, algorithm="RS256", headers={"kid": "key-1", "typ": "at+jwt"}
    )
    refused(token)


def test_FR_IAM_004_expiry_has_30_seconds_of_leeway_and_its_own_code() -> None:
    now = int(time.time())
    assert verifier().verify(signed(iat=now - 600, exp=now - 5)).subject == SUBJECT
    refused(signed(iat=now - 700, exp=now - 60), code="token_expired")


def test_FR_IAM_004_a_token_that_lives_too_long_is_refused() -> None:
    now = int(time.time())
    refused(signed(iat=now, exp=now + 901))


def test_SEC_005_mfa_is_true_only_when_the_claim_is_true() -> None:
    for value in (False, None, "true", 1):
        changed: dict[str, Any] = {"sos:mfa": value}
        assert verifier().verify(signed(None, **changed)).mfa is False


def test_SEC_004_development_issuers_are_refused_in_production() -> None:
    for issuer in ("http://localhost:3000/auth/staff", "https://localhost/x", "http://app.test/x"):
        assert is_dev_issuer(issuer)
        with pytest.raises(ValueError, match="development"):
            verifier(issuer=issuer)
        verifier(issuer=issuer, production_like=False)
    for name in ("issuer", "audience"):
        with pytest.raises(ValueError, match=name):
            verifier(**{name: " "})


def test_SEC_004_the_three_families_share_no_issuer_and_audience_pair() -> None:
    settings = Settings(env=Environment.CI, key_wrapper=KeyWrapperKind.LOCAL_DEV)
    pairs = {
        (v.issuer, v.audience)
        for v in (
            build_tenant_verifier(settings),
            build_platform_verifier(settings),
            build_support_verifier(settings),
        )
    }
    assert pairs == {
        (settings.staff_issuer, "schoolos-staff"),
        (settings.operator_issuer, "schoolos-operator"),
        (settings.operator_issuer, "schoolos-support"),
    }
