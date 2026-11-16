"""Cognito sign-in events into the school audit chain (ADR-0077; FR-IAM-019..025, SEC-055).

``POST /api/v1/webhooks/cognito-auth-events`` takes no member: SchoolOS's own Cognito trigger
Lambda (``infra/terraform/modules/cognito/lambda/auth_events.py``) posts one small signed event
per password reset requested or completed, or per sign-in lockout raised by Cognito.
``require_webhook_signature("cognito")`` (public allowlist ``app/public/public_routes.yaml``)
limits the body to 4 KB, runs :class:`CognitoAuthEventVerifier` and drops a nonce seen before
(the guard's replay store, Valkey, kept ``replay_window_hours``). The verifier:

1. answers 404 (``WebhookUnknownRoute``) while ``SOS_COGNITO_AUTH_EVENTS_SECRET`` is unset
   (fail closed);
2. requires ``X-SOS-Auth-Event-Signature: v1=<hex HMAC-SHA256 of the raw body>`` under that
   secret, compared in constant time; otherwise 401 without detail (``WebhookRejected``);
3. requires the body to be exactly ``{"v": 1, "kind", "sub", "ts", "nonce"}`` (no e-mail,
   phone, name or address can even be sent) and ``ts`` within ``clock_skew_s`` of the API's
   clock (401 otherwise); the nonce is the replay key.

The handler maps the Cognito subject to the person's schools (:func:`app.identity.service.
record_idp_event`) and answers 202 whatever it found: an unknown subject does nothing and
looks the same as a known one. Nothing here logs the subject, the secret, a signature, a
header value or the body (invariant 5).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import re
from typing import Annotated, Final, Literal

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.core.config import get_settings
from app.core.logging import get_logger
from app.identity import service as identity
from app.identity.auth_event_rules import AuthEventKind, rules
from app.public.config import WebhookProvider
from app.public.guards import WebhookCaller, forget_event, require_webhook_signature
from app.public.webhooks import (
    VerifiedWebhook,
    WebhookRejected,
    WebhookRequest,
    WebhookUnknownRoute,
    register_webhook_verifier,
    webhook_verifier,
)

log = get_logger(__name__)

PROVIDER: Final[WebhookProvider] = "cognito"
PATH: Final = "/api/v1/webhooks/cognito-auth-events"
SIGNATURE_HEADER: Final = "X-SOS-Auth-Event-Signature"
SIGNATURE_VERSION: Final = "v1"
_SIGNATURE_RE: Final = re.compile(r"^v1=[0-9a-f]{64}$")

router = APIRouter(tags=["webhooks"])
Delivery = Annotated[WebhookCaller, Depends(require_webhook_signature(PROVIDER))]


class CognitoAuthEventIn(BaseModel):
    """The whole signed event (FR-IAM-020): the Cognito subject and the kind, with a timestamp
    and a nonce. Anything else is refused (``extra="forbid"``)."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    v: Literal[1]
    kind: AuthEventKind
    sub: str = Field(pattern=r"^[A-Za-z0-9-]{1,128}$")
    ts: int = Field(ge=0)
    nonce: str = Field(pattern=r"^[0-9a-f]{32}$")


def sign(secret: bytes, body: bytes) -> str:
    """The signature header value of ``body`` (the Lambda computes the same)."""
    return f"{SIGNATURE_VERSION}=" + hmac.new(secret, body, hashlib.sha256).hexdigest()


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def parse_event(body: bytes) -> CognitoAuthEventIn:
    """The event in a body whose signature already checked out (``WebhookRejected`` when it is
    not exactly the expected shape)."""
    try:
        return CognitoAuthEventIn.model_validate(json.loads(body))
    except (ValueError, UnicodeDecodeError, ValidationError):
        raise WebhookRejected("payload_invalid") from None


class CognitoAuthEventVerifier:
    """The ``cognito`` verifier (see the module docstring)."""

    provider: WebhookProvider = PROVIDER

    def verify(self, request: WebhookRequest) -> VerifiedWebhook:
        secret = get_settings().cognito_auth_events_secret
        if secret is None:
            raise WebhookUnknownRoute()
        given = (
            request.headers.get(SIGNATURE_HEADER.lower())
            or request.headers.get(SIGNATURE_HEADER)
            or ""
        ).strip()
        if not given:
            raise WebhookRejected("signature_missing")
        if not _SIGNATURE_RE.fullmatch(given):
            raise WebhookRejected("signature_malformed")
        expected = sign(secret.get_secret_value().encode(), request.body)
        if not hmac.compare_digest(given.encode(), expected.encode()):
            raise WebhookRejected("signature_mismatch")
        event = parse_event(request.body)
        skew = abs(_now().timestamp() - event.ts)
        if skew > rules().clock_skew_s:
            raise WebhookRejected("clock_skew")
        return VerifiedWebhook(event_id=event.nonce)


def install() -> None:
    """Register :class:`CognitoAuthEventVerifier` once per process (the API factory runs it;
    tests may install their own first)."""
    if webhook_verifier(PROVIDER) is None:
        register_webhook_verifier(CognitoAuthEventVerifier())


@router.post(
    PATH,
    status_code=202,
    responses={
        401: {"description": "Bad or missing signature, malformed event or stale timestamp."},
        404: {"description": "Cognito sign-in events are not set up (no shared secret)."},
        413: {"description": "Larger than 4 KB."},
    },
)
def cognito_auth_event(delivery: Delivery) -> Response:
    """A password reset requested or completed, or a sign-in lockout raised by Cognito, from
    SchoolOS's own Cognito trigger (FR-IAM-019..025; ADR-0077). Audited in every school where
    the person is an active member; a lockout also sends the in-app lockout notices. Always 202
    once the signature checks out: an unknown person or a replayed nonce changes nothing and
    looks the same."""
    if delivery.duplicate or delivery.event_id is None:
        return Response(status_code=202)
    event = parse_event(delivery.body)
    try:
        schools = identity.record_idp_event(event.sub, event.kind)
    except Exception:
        # Not recorded: let the Lambda's retry through the replay check again.
        forget_event(PROVIDER, delivery.event_id)
        raise
    log.info(
        "identity.auth_event.recorded",
        resource_type="membership",
        action=event.kind,
        count=schools,
    )
    return Response(status_code=202)


__all__ = [
    "PATH",
    "PROVIDER",
    "SIGNATURE_HEADER",
    "CognitoAuthEventIn",
    "CognitoAuthEventVerifier",
    "install",
    "parse_event",
    "router",
    "sign",
]
