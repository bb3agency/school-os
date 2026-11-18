"""Cognito sign-in events: rules, verifier and the secret's start-up guard, without a database
(ADR-0077; FR-IAM-019..030, SEC-055)."""

from __future__ import annotations

import datetime as dt
import json
import secrets
from typing import Any

import pytest
from pydantic import SecretStr

from app.core.config import Environment, Settings
from app.identity import auth_events
from app.identity.auth_event_rules import AUTH_EVENT_KINDS, rules
from app.notifications import templates
from app.public.webhooks import WebhookRejected, WebhookRequest, WebhookUnknownRoute

SECRET = "synthetic-cognito-auth-events-secret-0123456789"
NOW = dt.datetime(2026, 11, 16, 10, 0, tzinfo=dt.UTC)


def _guard_error(**fields: Any) -> str:
    s = Settings.model_construct(**{**Settings().model_dump(), **fields})
    try:
        s._guard_cognito_auth_events()
    except ValueError as exc:
        return str(exc)
    return ""


def test_SEC_055_secret_guard() -> None:
    assert Settings().cognito_auth_events_secret is None
    assert _guard_error(env=Environment.PROD, cognito_auth_events_secret=None) == ""
    assert _guard_error(env=Environment.PROD, cognito_auth_events_secret=SecretStr(SECRET)) == ""
    for bad in ("short", "dev-only-cognito-auth-events-secret-0123456789"):
        message = _guard_error(env=Environment.STAGING, cognito_auth_events_secret=SecretStr(bad))
        assert "SOS_COGNITO_AUTH_EVENTS_SECRET" in message
    # Local and CI may use anything.
    assert _guard_error(env=Environment.CI, cognito_auth_events_secret=SecretStr("short")) == ""


def test_FR_IAM_019_rules_list_every_kind_with_an_auth_action() -> None:
    cfg = rules()
    assert set(cfg.kinds) == set(AUTH_EVENT_KINDS)
    assert cfg.kinds["sign_in_locked"] == "auth.login.locked"  # same action as ADR-0075
    assert 30 <= cfg.clock_skew_s <= 900


def _request(raw: bytes, signature: str | None) -> WebhookRequest:
    headers = {} if signature is None else {auth_events.SIGNATURE_HEADER.lower(): signature}
    return WebhookRequest(
        provider="cognito",
        headers=headers,
        body=raw,
        path_params={},
        resolve=lambda _k, _v: None,
    )


def _raw(**fields: Any) -> bytes:
    event: dict[str, Any] = {
        "v": 1,
        "kind": "password_reset_requested",
        "sub": "0f7c2a52-3b1e-4c1d-9a51-1b2c3d4e5f60",
        "ts": int(NOW.timestamp()),
        "nonce": secrets.token_hex(16),
    }
    event.update(fields)
    return json.dumps(event).encode()


@pytest.fixture
def verifier(monkeypatch: pytest.MonkeyPatch) -> auth_events.CognitoAuthEventVerifier:
    monkeypatch.setattr(
        auth_events,
        "get_settings",
        lambda: Settings(cognito_auth_events_secret=SecretStr(SECRET)),
    )
    monkeypatch.setattr(auth_events, "_now", lambda: NOW)
    return auth_events.CognitoAuthEventVerifier()


def test_SEC_055_verifier_accepts_a_signed_fresh_event(
    verifier: auth_events.CognitoAuthEventVerifier,
) -> None:
    raw = _raw()
    out = verifier.verify(_request(raw, auth_events.sign(SECRET.encode(), raw)))
    assert out.event_id == json.loads(raw)["nonce"]
    assert out.handles == ()


@pytest.mark.parametrize(
    ("fields", "reason"),
    [
        ({"ts": int(NOW.timestamp()) - 3600}, "clock_skew"),
        ({"ts": int(NOW.timestamp()) + 3600}, "clock_skew"),
        ({"nonce": "short"}, "payload_invalid"),
        ({"v": 2}, "payload_invalid"),
        ({"ts": "1763287200"}, "payload_invalid"),
        ({"phone": "9000000000"}, "payload_invalid"),
        ({"sub": "a b"}, "payload_invalid"),
    ],
)
def test_SEC_055_verifier_refuses_bad_events(
    verifier: auth_events.CognitoAuthEventVerifier, fields: dict[str, Any], reason: str
) -> None:
    raw = _raw(**fields)
    with pytest.raises(WebhookRejected) as refused:
        verifier.verify(_request(raw, auth_events.sign(SECRET.encode(), raw)))
    assert refused.value.reason == reason


def test_SEC_055_verifier_signature_reasons(
    verifier: auth_events.CognitoAuthEventVerifier,
) -> None:
    raw = _raw()
    for signature, reason in (
        (None, "signature_missing"),
        ("v1=" + "g" * 64, "signature_malformed"),
        (auth_events.sign(b"another-secret", raw), "signature_mismatch"),
    ):
        with pytest.raises(WebhookRejected) as refused:
            verifier.verify(_request(raw, signature))
        assert refused.value.reason == reason


def test_SEC_055_verifier_is_404_without_a_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(auth_events, "get_settings", Settings)
    raw = _raw()
    with pytest.raises(WebhookUnknownRoute):
        auth_events.CognitoAuthEventVerifier().verify(
            _request(raw, auth_events.sign(SECRET.encode(), raw))
        )


def test_FR_IAM_028_member_name_is_filled_at_read_time_only() -> None:
    t = templates.get("auth.member_sign_in_locked")
    assert t.member_name is not None
    assert "member_name" not in t.params
    assert t.resource_type == "staff_account"
    named = templates.render(t.key, {"source": "schoolos"}, "en", member_name="Synthetic Staff")
    assert "Synthetic Staff" in named.title
    fallback = templates.render(t.key, {"source": "cognito"}, "en")
    assert fallback.title == "Sign-in paused for a staff member"


def test_FR_IAM_028_member_name_needs_a_staff_account_resource() -> None:
    spec = {
        "params": [],
        "member_name": {"en": "a staff member", "te": "x"},
        "en": {"title": "{member_name}", "body": "b"},
        "te": {"title": "{member_name}", "body": "b"},
    }
    with pytest.raises(templates.TemplateError, match="staff_account"):
        templates._parse_template("x.y", spec)
    spec["resource_type"] = "staff_account"
    assert templates._parse_template("x.y", spec).member_name is not None
    with pytest.raises(templates.TemplateError, match="read time"):
        templates._parse_template("x.y", {**spec, "params": ["member_name"]})
