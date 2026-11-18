"""The Cognito auth-events Lambda (infra/terraform/modules/cognito/lambda/auth_events.py) and the
API verifier agree on the signed event (ADR-0077; FR-IAM-019, FR-IAM-020, SEC-055).

The Lambda is loaded from its file without AWS: ``send`` is replaced by a recorder, so nothing
leaves the process. Synthetic subjects only.
"""

from __future__ import annotations

import base64
import gzip
import importlib.util
import json
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.identity import auth_events
from app.public.webhooks import WebhookRequest

LAMBDA = (
    Path(__file__).resolve().parents[4]
    / "infra"
    / "terraform"
    / "modules"
    / "cognito"
    / "lambda"
    / "auth_events.py"
)
SECRET = b"synthetic-cognito-auth-events-secret-0123456789"
SUB = "0f7c2a52-3b1e-4c1d-9a51-1b2c3d4e5f60"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("sos_cognito_auth_events_lambda", LAMBDA)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def fn(monkeypatch: pytest.MonkeyPatch) -> tuple[ModuleType, list[tuple[str, str]]]:
    module = _load()
    sent: list[tuple[str, str]] = []

    def record(kind: str, sub: str) -> str:
        sent.append((kind, sub))
        return "http_202"

    monkeypatch.setattr(module, "send", record)
    return module, sent


def test_SEC_055_lambda_body_and_signature_pass_the_api_verifier(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _load()
    body: bytes = module.build_body("sign_in_locked", SUB)
    assert set(json.loads(body)) == {"v", "kind", "sub", "ts", "nonce"}
    monkeypatch.setattr(
        auth_events,
        "get_settings",
        lambda: Settings(cognito_auth_events_secret=SecretStr(SECRET.decode())),
    )
    request = WebhookRequest(
        provider="cognito",
        headers={auth_events.SIGNATURE_HEADER.lower(): module.sign(SECRET, body)},
        body=body,
        path_params={},
        resolve=lambda _k, _v: None,
    )
    verified = auth_events.CognitoAuthEventVerifier().verify(request)
    assert verified.event_id == json.loads(body)["nonce"]
    assert module.SIGNATURE_HEADER == auth_events.SIGNATURE_HEADER


@pytest.mark.parametrize(
    ("source", "kind"),
    [
        ("CustomMessage_ForgotPassword", "password_reset_requested"),
        ("PostConfirmation_ConfirmForgotPassword", "password_reset_completed"),
    ],
)
def test_FR_IAM_019_reset_triggers_send_the_subject_only_and_return_the_event(
    fn: tuple[ModuleType, list[tuple[str, str]]], source: str, kind: str
) -> None:
    module, sent = fn
    event: dict[str, Any] = {
        "triggerSource": source,
        "userName": "synthetic-user",
        "request": {"userAttributes": {"sub": SUB, "email": "someone@example.test"}},
        "response": {},
    }
    assert module.handler(event, None) is event
    assert sent == [(kind, SUB)]


def test_FR_IAM_019_other_triggers_send_nothing(
    fn: tuple[ModuleType, list[tuple[str, str]]],
) -> None:
    module, sent = fn
    event = {"triggerSource": "CustomMessage_AdminCreateUser", "request": {"userAttributes": {}}}
    assert module.handler(event, None) is event
    assert sent == []


def _logs(*records: dict[str, Any]) -> dict[str, Any]:
    payload = {"logEvents": [{"message": json.dumps(r)} for r in records]}
    data = base64.b64encode(gzip.compress(json.dumps(payload).encode())).decode()
    return {"awslogs": {"data": data}}


def test_FR_IAM_023_lockouts_from_logs_need_the_operator_rule(
    fn: tuple[ModuleType, list[tuple[str, str]]], monkeypatch: pytest.MonkeyPatch
) -> None:
    module, sent = fn
    event = _logs({"eventType": "Locked", "userSub": SUB}, {"eventType": "SignIn", "userSub": "x"})
    monkeypatch.delenv("SOS_LOCKOUT_RULE", raising=False)
    module.handler(event, None)
    assert sent == []  # no rule: nothing is guessed
    rule = {"match": {"eventType": "Locked"}, "sub_field": "userSub"}
    monkeypatch.setenv("SOS_LOCKOUT_RULE", json.dumps(rule))
    module.handler(event, None)
    assert sent == [("sign_in_locked", SUB)]
