"""Access-token verification for the API (FR-IAM-001, FR-IAM-004, SEC-004; threat T2).

The API trusts nothing from the BFF except a valid user access token plus the internal service
token (docs/09 §1, TB2). Every access token is SchoolOS's own (ADR-0080): ``sign_in.py`` and
``support_access.py`` sign them, and this module checks them against this process's public keys
(``auth_keys.SigningKeys``). Nothing is fetched from anywhere.

Three families, told apart by issuer and audience, so that none is accepted in two places:

* staff: the staff issuer, audience ``schoolos-staff``; school routes;
* operators: the operator issuer, audience ``schoolos-operator``; ``/api/v1/platform/*`` only;
* SchoolOS support during break-glass: the operator issuer (the identity the school approved),
  audience ``schoolos-support``; school routes, and there only an active grant.

Checked: ES256 with a key of ours (never ``none``, HS* or another algorithm), the type ``at+jwt``
(RFC 9068) and ``token_use = access``, the required claims, issuer and the one audience, 30 s of
clock leeway, and a lifetime of at most 15 minutes.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from types import MappingProxyType
from typing import Any, Final, Protocol
from urllib.parse import urlsplit

import jwt
from jwt.exceptions import ExpiredSignatureError, PyJWTError

from app.core.config import (
    OPERATOR_AUDIENCE,
    STAFF_AUDIENCE,
    SUPPORT_AUDIENCE,
    Settings,
    get_settings,
)
from app.core.errors import Unauthenticated
from app.identity.auth_keys import ALGORITHM, signing_keys

logger = logging.getLogger(__name__)

REQUIRED_CLAIMS: Final[tuple[str, ...]] = ("exp", "iat", "iss", "sub", "aud", "token_use")
DEFAULT_LEEWAY: Final = timedelta(seconds=30)
# FR-IAM-004 says ≤ 10 min; anything above 15 min is not one of ours.
DEFAULT_MAX_LIFETIME: Final = timedelta(minutes=15)
MAX_TOKEN_BYTES: Final = 8 * 1024
ACCESS_TOKEN_TYPE: Final = "at+jwt"  # noqa: S105 (a header value, not a secret)
ACCESS_TOKEN_USE: Final = "access"  # noqa: S105 (claim value, not a secret)
DEV_ISSUER_HOSTS: Final[frozenset[str]] = frozenset(
    {"localhost", "127.0.0.1", "::1", "0.0.0.0"}  # noqa: S104
)

_GENERIC_REJECTION = "The access token is not valid. Sign in again."


def is_dev_issuer(issuer: str) -> bool:
    """True for issuer names that must never be trusted in staging/prod (loopback, http)."""
    parts = urlsplit(issuer)
    host = (parts.hostname or "").lower()
    return (
        parts.scheme != "https"
        or host in DEV_ISSUER_HOSTS
        or host.endswith(".localhost")
        or host.startswith("127.")
    )


@dataclass(frozen=True, slots=True)
class VerifiedToken:
    subject: str
    issuer: str
    issued_at: datetime
    expires_at: datetime
    auth_time: datetime | None
    mfa: bool
    session_id: str | None
    # Read-only view of every claim; excluded from repr so tokens never end up in logs.
    claims: Mapping[str, Any] = field(repr=False, compare=False)


def _utc(value: float) -> datetime:
    return datetime.fromtimestamp(value, tz=UTC)


def _is_number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


class KeySource(Protocol):
    """Where a verifier gets the public key of a ``kid`` (unknown: 401)."""

    def get(self, kid: str) -> jwt.PyJWK: ...


class TokenVerifier:
    """Verifies the access tokens of one issuer for one audience."""

    def __init__(
        self,
        *,
        issuer: str,
        audience: str,
        production_like: bool,
        keys: KeySource,
        leeway: timedelta = DEFAULT_LEEWAY,
        max_lifetime: timedelta = DEFAULT_MAX_LIFETIME,
    ) -> None:
        if not issuer.strip():
            raise ValueError("the issuer must be set")
        if not audience.strip():
            raise ValueError("the audience must be set")
        if production_like and is_dev_issuer(issuer):
            raise ValueError(
                "the issuer is a development name or not https; refusing to trust it in "
                "staging/prod"
            )
        self.issuer = issuer
        self.audience = audience
        self._keys = keys
        self._leeway = leeway
        self._max_lifetime = max_lifetime.total_seconds()

    def __repr__(self) -> str:
        return f"TokenVerifier(issuer={self.issuer!r}, audience={self.audience!r})"

    def verify(self, token: str) -> VerifiedToken:
        """Return the verified token or raise ``Unauthenticated``."""
        if not isinstance(token, str) or not token or len(token) > MAX_TOKEN_BYTES:
            raise Unauthenticated(_GENERIC_REJECTION)
        try:
            header = jwt.get_unverified_header(token)
        except PyJWTError:
            raise Unauthenticated(_GENERIC_REJECTION) from None
        kid = header.get("kid")
        if (
            header.get("alg") != ALGORITHM
            or header.get("typ") != ACCESS_TOKEN_TYPE
            or not isinstance(kid, str)
            or not kid
        ):
            raise Unauthenticated(_GENERIC_REJECTION)
        key = self._keys.get(kid)
        if key.algorithm_name != ALGORITHM:
            raise Unauthenticated(_GENERIC_REJECTION)
        try:
            claims = jwt.decode(
                token,
                key=key.key,
                algorithms=[ALGORITHM],
                issuer=self.issuer,
                audience=self.audience,
                leeway=self._leeway,
                # One audience, as a string: a list could name two families at once.
                options={"require": list(REQUIRED_CLAIMS), "strict_aud": True},
            )
        except ExpiredSignatureError:
            raise Unauthenticated(_GENERIC_REJECTION, code="token_expired") from None
        except (PyJWTError, ValueError, TypeError):
            raise Unauthenticated(_GENERIC_REJECTION) from None
        return self._build(claims)

    def _build(self, claims: dict[str, Any]) -> VerifiedToken:
        sub, iat, exp = claims["sub"], claims["iat"], claims["exp"]
        if claims["token_use"] != ACCESS_TOKEN_USE or not isinstance(sub, str) or not sub.strip():
            raise Unauthenticated(_GENERIC_REJECTION)
        if not (_is_number(iat) and _is_number(exp)) or exp <= iat:
            raise Unauthenticated(_GENERIC_REJECTION)
        if exp - iat > self._max_lifetime:
            logger.warning("identity.token.lifetime_too_long", extra={"lifetime_s": exp - iat})
            raise Unauthenticated(_GENERIC_REJECTION)

        auth_time: datetime | None = None
        raw_auth_time = claims.get("auth_time")
        if raw_auth_time is not None:
            if not _is_number(raw_auth_time):
                raise Unauthenticated(_GENERIC_REJECTION)
            if raw_auth_time > time.time() + self._leeway.total_seconds():
                raise Unauthenticated(_GENERIC_REJECTION)
            auth_time = _utc(raw_auth_time)

        session_id = claims.get("sid")
        return VerifiedToken(
            subject=sub,
            issuer=self.issuer,
            issued_at=_utc(iat),
            expires_at=_utc(exp),
            auth_time=auth_time,
            mfa=claims.get("sos:mfa") is True,
            session_id=session_id if isinstance(session_id, str) else None,
            claims=MappingProxyType(claims),
        )


def _verifier(settings: Settings, issuer: str, audience: str) -> TokenVerifier:
    return TokenVerifier(
        issuer=issuer,
        audience=audience,
        production_like=settings.is_production_like,
        keys=signing_keys(settings),
    )


def build_tenant_verifier(settings: Settings) -> TokenVerifier:
    """Verifier for school staff."""
    return _verifier(settings, settings.staff_issuer, STAFF_AUDIENCE)


def build_platform_verifier(settings: Settings) -> TokenVerifier:
    """Verifier for platform operators. Support tokens are refused here by their audience
    (ADR-0023: they never reach ``/api/v1/platform/*``)."""
    return _verifier(settings, settings.operator_issuer, OPERATOR_AUDIENCE)


def build_support_verifier(settings: Settings) -> TokenVerifier:
    """Verifier for SchoolOS support sessions (break-glass, ``support_access.py``): the operator
    issuer with an audience of its own, so an operator's console token opens no school."""
    return _verifier(settings, settings.operator_issuer, SUPPORT_AUDIENCE)


@lru_cache(maxsize=1)
def get_tenant_token_verifier() -> TokenVerifier:
    """FastAPI dependency: process-wide verifier."""
    return build_tenant_verifier(get_settings())


@lru_cache(maxsize=1)
def get_platform_token_verifier() -> TokenVerifier:
    return build_platform_verifier(get_settings())


@lru_cache(maxsize=1)
def get_support_token_verifier() -> TokenVerifier:
    return build_support_verifier(get_settings())


def unverified_issuer(token: str) -> str | None:
    """The ``iss`` claim of a JWT WITHOUT verifying it, only to pick which verifier checks it.

    The chosen verifier checks the signature and the issuer again, so a forged ``iss`` merely
    selects a verifier that then refuses the token."""
    if not isinstance(token, str) or not token or len(token) > MAX_TOKEN_BYTES:
        return None
    try:
        # Only picks the verifier, which re-checks signature and issuer (see docstring).
        # nosemgrep: python.jwt.security.unverified-jwt-decode.unverified-jwt-decode
        claims = jwt.decode(token, options={"verify_signature": False})
    except (PyJWTError, ValueError, TypeError):
        return None
    issuer = claims.get("iss") if isinstance(claims, dict) else None
    return issuer if isinstance(issuer, str) else None
