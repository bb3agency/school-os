"""Break-glass hand-over (ADR-0080 decision 11, ADR-0030 D7.11; FR-ACC-086..091; SEC-021).

An operator has an account on the control plane only. To use a grant a school approved, they are
handed to the school's own host with an **assertion**: a JWT the control plane signs with the
``SOS_SUPPORT_ASSERTION_KEYS`` ring (ES256, keys used for nothing else) after a fresh step-up. It
names the operator, the grant (the control plane's request), the school and the host, lives 60
seconds and works once.

**Bound to one browser.** Before anything is signed, the browser visits the school's host, which
keeps a random verifier in a sealed cookie and sends only its SHA-256 (the challenge) along. The
assertion carries the challenge, and :func:`redeem` wants the verifier, so a copied assertion opens
nothing in another browser. It travels in a URL fragment, then in a POST body, never in a URL a
server sees.

**The host** (also a dedicated one, with the public keys only) checks signature, names, time and
verifier, spends the assertion's id in the database, and starts a **support session**: a row of
``auth.support_sessions`` and the same 10-minute access token and rotating refresh token as any
session, under the operator issuer and an audience of its own. Holding one opens nothing by itself:
every request is still resolved to the one ``platform_support`` membership of the grant's school
and needs the grant to be active (``authz/resolver.py``), and ``POST
/breakglass/support-session`` records the start in the school's audit chain.

A step-up inside a support session is a new hand-over, because the host knows no password.
"""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import hmac
import json
import re
import time
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Final
from urllib.parse import urlsplit

import jwt
from cryptography.hazmat.primitives.asymmetric import ec
from jwt.algorithms import ECAlgorithm
from jwt.exceptions import PyJWTError

from app.core.config import SUPPORT_AUDIENCE, DeploymentMode, get_settings
from app.core.db import auth_session
from app.core.errors import Conflict, NotFound, Unauthenticated
from app.core.logging import get_logger
from app.identity import auth_repository as repo
from app.identity import ended_sessions
from app.identity.auth_config import auth_config
from app.identity.auth_keys import (
    ALGORITHM,
    dev_private_key,
    key_thumbprint,
    make_token,
    parse_token,
    signing_keys,
    token_matches,
)
from app.identity.auth_models import SupportSession
from app.identity.ended_sessions import SessionEnded

log = get_logger(__name__)

ASSERTION_ISSUER: Final = "schoolos-control-plane"
ASSERTION_TYPE: Final = "sos-support+jwt"
DISPLAY_NAME: Final = "SchoolOS support"
MAX_ASSERTION_CHARS: Final = 2000
_CHALLENGE: Final = re.compile(r"[A-Za-z0-9_-]{43}")
_VERIFIER: Final = re.compile(r"[A-Za-z0-9_-]{43,128}")
_CLAIMS: Final = ("iss", "aud", "sub", "jti", "iat", "exp", "request_id", "tenant_id", "challenge")
_DEV_KEY: Final = b"dev-only break-glass assertion key of a laptop or CI, refused elsewhere"


class AssertionRefused(Unauthenticated):
    """The one answer to every hand-over that is not right."""

    code, title = "support_handover_invalid", "Start again from the admin panel"

    def __init__(self) -> None:
        super().__init__(
            "This hand-over is no longer valid. Open the school again from the admin panel."
        )


# --- keys -----------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, repr=False)
class AssertionKeys:
    """Every entry verifies; the first signs when its private part is here (control plane only)."""

    public: Mapping[str, ec.EllipticCurvePublicKey]
    signer: tuple[str, ec.EllipticCurvePrivateKey] | None

    def __repr__(self) -> str:
        return f"AssertionKeys({', '.join(self.public)})"


def parse_assertion_keys(raw: str) -> AssertionKeys:
    """``ValueError`` names the problem, never a key."""
    problem = "SOS_SUPPORT_ASSERTION_KEYS must be a JWK Set of ES256 (P-256) keys"
    public: dict[str, ec.EllipticCurvePublicKey] = {}
    signer: tuple[str, ec.EllipticCurvePrivateKey] | None = None
    try:
        for position, entry in enumerate(json.loads(raw)["keys"]):
            if entry["kty"] != "EC" or entry["crv"] != "P-256":
                raise ValueError(problem)
            key = ECAlgorithm.from_jwk(entry)
            kid = str(entry.get("kid") or key_thumbprint(entry))
            if isinstance(key, ec.EllipticCurvePrivateKey):
                if position == 0:
                    signer = (kid, key)
                key = key.public_key()
            if kid in public:
                raise ValueError(problem)
            public[kid] = key
    except (ValueError, KeyError, TypeError, AttributeError, PyJWTError):
        raise ValueError(problem) from None
    if not public:
        raise ValueError(problem)
    return AssertionKeys(public, signer)


@lru_cache(maxsize=4)
def _keys(raw: str | None) -> AssertionKeys:
    if raw is not None:
        return parse_assertion_keys(raw)
    kid, key = dev_private_key(_DEV_KEY)
    return AssertionKeys({kid: key.public_key()}, (kid, key))


def assertion_keys() -> AssertionKeys | None:
    """``None``: break-glass cannot be used on this deployment (no keys; fail closed)."""
    settings = get_settings()
    raw = settings.support_assertion_keys
    if raw is None:
        return None if settings.is_production_like else _keys(None)
    return _keys(raw.get_secret_value())


# --- the control plane: signing -------------------------------------------------------------------


def origin_of(url: str) -> str:
    """``https://school.example`` (lower case, no path): the name of a host in an assertion."""
    parts = urlsplit(url.strip())
    return f"{parts.scheme}://{parts.netloc}".lower()


def challenge_of(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


@dataclass(frozen=True, slots=True)
class Handover:
    assertion: str = field(repr=False)
    assertion_id: uuid.UUID
    expires_in_s: int


def sign_assertion(
    *, subject: str, request_id: uuid.UUID, tenant_id: uuid.UUID, host: str, challenge: str
) -> Handover:
    """The caller checked the operator, the step-up and the request (``platform.breakglass``). 409
    ``support_handover_off``: no private assertion key here."""
    keys = assertion_keys()
    if keys is None or keys.signer is None:
        raise Conflict(
            "Opening a school is not switched on here: the assertion keys are not set.",
            code="support_handover_off",
        )
    if not _CHALLENGE.fullmatch(challenge):
        raise ValueError("challenge must be a base64url SHA-256")
    kid, key = keys.signer
    lifetime = auth_config().support.assertion_s
    now = int(time.time())
    assertion_id = uuid.uuid4()
    token = jwt.encode(
        {
            "iss": ASSERTION_ISSUER,
            "aud": origin_of(host),
            "sub": subject,
            "jti": str(assertion_id),
            "iat": now,
            "exp": now + lifetime,
            "request_id": str(request_id),
            "tenant_id": str(tenant_id),
            "challenge": challenge,
        },
        key,
        algorithm=ALGORITHM,
        headers={"kid": kid, "typ": ASSERTION_TYPE},
    )
    return Handover(token, assertion_id, lifetime)


# --- the school's host: checking ------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class CheckedAssertion:
    id: uuid.UUID
    subject: uuid.UUID
    request_id: uuid.UUID
    tenant_id: uuid.UUID
    issued_at: dt.datetime


def _refuse(reason: str) -> AssertionRefused:
    log.warning("security.support.handover_refused", error_code=reason)
    return AssertionRefused()


def _uuid(value: Any) -> uuid.UUID:
    found = uuid.UUID(value)
    if str(found) != value:
        raise ValueError("not a canonical uuid")
    return found


def check_assertion(assertion: str, verifier: str) -> CheckedAssertion:
    """Everything but single use. ``NotFound``: no keys are pinned here."""
    settings = get_settings()
    keys = assertion_keys()
    if keys is None:
        raise NotFound()
    if len(assertion) > MAX_ASSERTION_CHARS or not _VERIFIER.fullmatch(verifier):
        raise _refuse("malformed")
    numbers = auth_config().support
    try:
        header = jwt.get_unverified_header(assertion)
        if header.get("alg") != ALGORITHM or header.get("typ") != ASSERTION_TYPE:
            raise _refuse("wrong_type")
        key = keys.public.get(str(header.get("kid")))
        if key is None:
            raise _refuse("unknown_key")
        claims = jwt.decode(
            assertion,
            key=key,
            algorithms=[ALGORITHM],
            issuer=ASSERTION_ISSUER,
            audience=origin_of(settings.app_origin),
            leeway=numbers.leeway_s,
            options={"require": list(_CLAIMS), "strict_aud": True},
        )
        if not 0 < claims["exp"] - claims["iat"] <= numbers.assertion_s:
            raise _refuse("lifetime")
        found = CheckedAssertion(
            id=_uuid(claims["jti"]),
            subject=_uuid(claims["sub"]),
            request_id=_uuid(claims["request_id"]),
            tenant_id=_uuid(claims["tenant_id"]),
            issued_at=dt.datetime.fromtimestamp(claims["iat"], tz=dt.UTC),
        )
        challenge = str(claims["challenge"])
    except PyJWTError as exc:
        raise _refuse(type(exc).__name__) from None
    except (ValueError, TypeError, AttributeError, OverflowError):
        raise _refuse("malformed") from None
    if not hmac.compare_digest(challenge.encode(), challenge_of(verifier).encode()):
        # Not spent: whoever holds a copy cannot use it up for the operator it belongs to.
        raise _refuse("other_browser")
    if (
        settings.deployment_mode is not DeploymentMode.SHARED
        and str(found.tenant_id) != settings.dedicated_tenant_id
    ):
        raise _refuse("other_school")
    return found


# --- the support session --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SupportTokens:
    """The fields of ``sign_in.Tokens``, and which grant they are for."""

    access_token: str = field(repr=False)
    access_expires_at: dt.datetime
    refresh_token: str = field(repr=False)
    subject: str
    display_name: str
    auth_time: dt.datetime
    mfa: bool
    request_id: uuid.UUID
    tenant_id: uuid.UUID


def _tokens(row: SupportSession, moment: dt.datetime) -> SupportTokens:
    settings = get_settings()
    issued = int(moment.timestamp())
    expires = min(issued + auth_config().tokens.access_s, int(row.expires_at.timestamp()))
    access = signing_keys(settings).sign(
        {
            "iss": settings.operator_issuer,
            "aud": SUPPORT_AUDIENCE,
            "sub": str(row.subject),
            "sid": str(row.id),
            "auth_time": int(row.auth_time.timestamp()),
            "iat": issued,
            "exp": expires,
            "token_use": "access",
            "sos:mfa": True,  # every operator signs in and steps up with two steps (FR-IAM-002)
            "sos:tenant": str(row.tenant_id),
        }
    )
    return SupportTokens(
        access_token=access,
        access_expires_at=dt.datetime.fromtimestamp(expires, tz=dt.UTC),
        refresh_token=make_token("support", row.id, row.salt, row.generation),
        subject=str(row.subject),
        display_name=DISPLAY_NAME,
        auth_time=row.auth_time,
        mfa=True,
        request_id=row.request_id,
        tenant_id=row.tenant_id,
    )


def redeem(assertion: str, verifier: str) -> SupportTokens:
    """``POST /auth/support/redeem``: an assertion once, for a support session of at most 8 hours
    (no grant is longer). An open session of the same operator and grant ends (step-up)."""
    found = check_assertion(assertion, verifier)
    with auth_session() as session:
        if get_settings().deployment_mode is DeploymentMode.SHARED:
            # The operator's account is here too: one switched off since the assertion was signed
            # gets nothing. (A school's own host knows no operators; the 60 seconds bound it.)
            operator = repo.lock_account(session, found.subject)
            if operator is None or operator.realm != "operator" or operator.status != "active":
                raise _refuse("operator_gone")
        moment = repo.now()
        row = repo.add_support_session(
            session,
            assertion_id=found.id,
            subject=found.subject,
            request_id=found.request_id,
            tenant_id=found.tenant_id,
            # When the control plane confirmed it's them: it signs only after a fresh step-up.
            auth_time=min(found.issued_at, moment),
            hours=auth_config().support.session_hours,
            moment=moment,
        )
        if row is None:
            raise _refuse("used")
        ended_sessions.mark(
            repo.end_support_sessions(
                session, found.subject, "replaced", request_id=found.request_id, keep=row.id
            )
        )
        return _tokens(row, moment)


def is_support_token(token: str) -> bool:
    return parse_token("support", token) is not None


def refresh(token: str) -> SupportTokens:
    """As for any session (``sign_in.refresh``): the token is replaced every time, and one that
    comes back after the grace ends the session."""
    parsed = parse_token("support", token)
    if parsed is None:
        raise SessionEnded()
    result: SupportTokens | None = None
    with auth_session() as session:
        row = repo.lock_support_session(session, parsed.id)
        moment = repo.now()
        if (
            row is None
            or not token_matches(parsed, row.salt)
            or row.ended_at is not None
            or row.expires_at <= moment
        ):
            raise SessionEnded()
        grace = dt.timedelta(seconds=auth_config().tokens.refresh_grace_s)
        if parsed.generation == row.generation:
            row.generation += 1
            row.rotated_at = moment
            session.flush()
            result = _tokens(row, moment)
        elif parsed.generation == row.generation - 1 and moment - row.rotated_at <= grace:
            result = _tokens(row, moment)  # the answer was lost: the same token again
        else:
            row.ended_at, row.end_reason = moment, "refresh_reuse"
            ended_sessions.mark([row.id], required=False)
            session.flush()
    if result is None:
        log.warning("security.auth.refresh_reuse", resource_id=parsed.id)
        raise SessionEnded()
    return result


def revoke(token: str) -> None:
    """Sign out of a support session; nothing is told."""
    parsed = parse_token("support", token)
    if parsed is None:
        return
    with auth_session() as session:
        row = repo.lock_support_session(session, parsed.id)
        if row is not None and token_matches(parsed, row.salt) and row.ended_at is None:
            row.ended_at, row.end_reason = repo.now(), "signed_out"
            ended_sessions.mark([row.id])


__all__ = [
    "ASSERTION_ISSUER",
    "ASSERTION_TYPE",
    "AssertionKeys",
    "AssertionRefused",
    "CheckedAssertion",
    "Handover",
    "SupportTokens",
    "assertion_keys",
    "challenge_of",
    "check_assertion",
    "is_support_token",
    "origin_of",
    "parse_assertion_keys",
    "redeem",
    "refresh",
    "revoke",
    "sign_assertion",
]
