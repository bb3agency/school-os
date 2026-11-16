"""Cognito sign-in events for the school audit chain (ADR-0077; FR-IAM-019..025, SEC-055).

One Lambda, two entry shapes, staff pool only:

1. **Cognito triggers** (``triggerSource``): ``CustomMessage_ForgotPassword`` (a password reset
   was requested) and ``PostConfirmation_ConfirmForgotPassword`` (a reset was completed). The
   event is returned unchanged: this function never changes a message or blocks a sign-in, and
   any failure here is swallowed (logged as an outcome code) so the person's reset still works.
2. **CloudWatch Logs subscription** (``awslogs``), only on the PLUS plan with user auth event
   export (ADR-0075 decision 6): records matching ``SOS_LOCKOUT_RULE`` (a JSON object
   ``{"match": {field: value, ...}, "sub_field": field}``, set by the operator after reading
   real records in AUDIT mode; unset = this path does nothing) are sent as ``sign_in_locked``.

What is sent to ``SOS_AUTH_EVENTS_URL`` (SchoolOS's own API, ``POST
/api/v1/webhooks/cognito-auth-events``) is only ``{"v": 1, "kind", "sub", "ts", "nonce"}``: the
Cognito subject, never an e-mail, phone, name, IP or user name. The body is signed with
HMAC-SHA256 under the shared secret read from Secrets Manager (``SOS_AUTH_EVENTS_SECRET_ARN``,
cached per container) and sent in ``X-SOS-Auth-Event-Signature: v1=<hex>``. Nothing personal is
logged: only the kind and an outcome code.

Standard library plus the Lambda runtime's own boto3 (for Secrets Manager); nothing packaged.
"""

from __future__ import annotations

import base64
import gzip
import hashlib
import hmac
import json
import logging
import os
import secrets
import time
import urllib.error
import urllib.request
from typing import Any

logger = logging.getLogger()
logger.setLevel(logging.INFO)

SIGNATURE_HEADER = "X-SOS-Auth-Event-Signature"
TIMEOUT_S = 3
TRIGGER_KINDS = {
    "CustomMessage_ForgotPassword": "password_reset_requested",
    "PostConfirmation_ConfirmForgotPassword": "password_reset_completed",
}
_secret_cache: dict[str, bytes] = {}


def _secret() -> bytes:
    arn = os.environ["SOS_AUTH_EVENTS_SECRET_ARN"]
    cached = _secret_cache.get(arn)
    if cached is None:
        import boto3  # noqa: PLC0415 (the runtime SDK, lazily: unit tests need no AWS)

        value = boto3.client("secretsmanager").get_secret_value(SecretId=arn)["SecretString"]
        cached = _secret_cache[arn] = value.encode()
    return cached


def build_body(kind: str, sub: str, *, now: float | None = None) -> bytes:
    """The whole event: kind, subject, timestamp (seconds) and a fresh 128-bit nonce."""
    event = {
        "v": 1,
        "kind": kind,
        "sub": sub,
        "ts": int(time.time() if now is None else now),
        "nonce": secrets.token_hex(16),
    }
    return json.dumps(event, separators=(",", ":")).encode()


def sign(secret: bytes, body: bytes) -> str:
    return "v1=" + hmac.new(secret, body, hashlib.sha256).hexdigest()


def send(kind: str, sub: str) -> str:
    """POST one event; returns an outcome code (never raises)."""
    try:
        body = build_body(kind, sub)
        request = urllib.request.Request(  # noqa: S310 (https URL from configuration)
            os.environ["SOS_AUTH_EVENTS_URL"],
            data=body,
            method="POST",
            headers={"Content-Type": "application/json", SIGNATURE_HEADER: sign(_secret(), body)},
        )
        with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:  # noqa: S310
            return f"http_{response.status}"
    except urllib.error.HTTPError as exc:
        return f"http_{exc.code}"
    except Exception as exc:  # never break the person's reset or sign-in
        return f"error_{type(exc).__name__}"


def _sub_of_trigger(event: dict[str, Any]) -> str | None:
    attributes = (event.get("request") or {}).get("userAttributes") or {}
    sub = attributes.get("sub")
    return sub if isinstance(sub, str) and sub else None


def _lockout_rule() -> dict[str, Any] | None:
    raw = os.environ.get("SOS_LOCKOUT_RULE")
    if not raw:
        return None
    rule = json.loads(raw)
    if not isinstance(rule.get("match"), dict) or not isinstance(rule.get("sub_field"), str):
        return None
    return rule


def lockout_subjects(payload: dict[str, Any], rule: dict[str, Any]) -> list[str]:
    """Subjects of the log records that match the operator's lockout rule."""
    data = gzip.decompress(base64.b64decode(payload["awslogs"]["data"]))
    out: list[str] = []
    for item in json.loads(data).get("logEvents", []):
        try:
            record = json.loads(item.get("message", ""))
        except ValueError:
            continue
        if not isinstance(record, dict):
            continue
        if all(record.get(k) == v for k, v in rule["match"].items()):
            sub = record.get(rule["sub_field"])
            if isinstance(sub, str) and sub:
                out.append(sub)
    return out


def handler(event: dict[str, Any], _context: object) -> dict[str, Any]:
    if "awslogs" in event:
        rule = _lockout_rule()
        if rule is None:
            logger.info("auth_events kind=sign_in_locked outcome=rule_unset")
            return {}
        for sub in lockout_subjects(event, rule):
            logger.info("auth_events kind=sign_in_locked outcome=%s", send("sign_in_locked", sub))
        return {}
    kind = TRIGGER_KINDS.get(str(event.get("triggerSource")))
    sub = _sub_of_trigger(event)
    if kind is not None and sub is not None:
        logger.info("auth_events kind=%s outcome=%s", kind, send(kind, sub))
    # Triggers must hand the event back unchanged (no message or flow change).
    return event
