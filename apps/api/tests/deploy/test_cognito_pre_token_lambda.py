"""The Cognito pre-token-generation Lambda (infra/terraform/modules/cognito/lambda/
pre_token_generation.py) and the API agree on the MFA claim (SEC-005, SEC-027, ADR-0018).

The API refuses owner, principal and office_admin without ``sos:mfa == "true"``; on Cognito that
claim exists only because this Lambda adds it. These tests load the Lambda from its file with a
fake ``boto3`` (nothing leaves the process) and check: the claim follows the user's MFA
settings on both tokens, the API's own claim policy reads it the same way, a failed lookup
issues no token (fail closed), and the log line carries no user name. Synthetic users only.
"""

from __future__ import annotations

import importlib.util
import logging
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

from app.identity.tokens import MfaClaimPolicy

LAMBDA = (
    Path(__file__).resolve().parents[4]
    / "infra"
    / "terraform"
    / "modules"
    / "cognito"
    / "lambda"
    / "pre_token_generation.py"
)
POOL = "ap-south-1_SynthPool"
USER = "synthetic.clerk@example.test"


class FakeIdp:
    def __init__(self, mfa_settings: list[str] | None, *, fail: bool = False) -> None:
        self.mfa_settings = mfa_settings
        self.fail = fail
        self.calls: list[tuple[str, str]] = []

    def admin_get_user(self, *, UserPoolId: str, Username: str) -> dict[str, Any]:  # noqa: N803 - boto3 names
        self.calls.append((UserPoolId, Username))
        if self.fail:
            raise RuntimeError("cognito-idp unavailable")
        user: dict[str, Any] = {"Username": Username}
        if self.mfa_settings is not None:
            user["UserMFASettingList"] = self.mfa_settings
        return user


def _load(monkeypatch: pytest.MonkeyPatch, idp: FakeIdp) -> ModuleType:
    monkeypatch.setitem(sys.modules, "boto3", SimpleNamespace(client=lambda _name: idp))
    spec = importlib.util.spec_from_file_location("sos_cognito_pre_token_lambda", LAMBDA)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _event(trigger: str = "TokenGeneration_Authentication") -> dict[str, Any]:
    return {
        "version": "2",
        "triggerSource": trigger,
        "userPoolId": POOL,
        "userName": USER,
        "request": {"userAttributes": {"email": USER}},
        "response": {},
    }


def _claims(event: dict[str, Any], token: str) -> dict[str, Any]:
    details = event["response"]["claimsAndScopeOverrideDetails"]
    claims: dict[str, Any] = details[token]["claimsToAddOrOverride"]
    return claims


@pytest.mark.parametrize(
    "trigger", ["TokenGeneration_Authentication", "TokenGeneration_RefreshTokens"]
)
def test_SEC_005_user_with_mfa_gets_the_claim_the_api_accepts(
    monkeypatch: pytest.MonkeyPatch, trigger: str
) -> None:
    idp = FakeIdp(["SOFTWARE_TOKEN_MFA"])
    out = _load(monkeypatch, idp).handler(_event(trigger), None)
    assert idp.calls == [(POOL, USER)]
    for token in ("accessTokenGeneration", "idTokenGeneration"):
        claims = _claims(out, token)
        assert claims == {"sos:mfa": "true"}
        assert MfaClaimPolicy().evaluate(claims) is True


@pytest.mark.parametrize("settings", [None, []], ids=["no_setting_list", "empty_list"])
def test_SEC_005_user_without_mfa_gets_false_and_the_api_refuses_it(
    monkeypatch: pytest.MonkeyPatch, settings: list[str] | None
) -> None:
    out = _load(monkeypatch, FakeIdp(settings)).handler(_event(), None)
    for token in ("accessTokenGeneration", "idTokenGeneration"):
        claims = _claims(out, token)
        assert claims == {"sos:mfa": "false"}
        assert MfaClaimPolicy().evaluate(claims) is False


def test_SEC_005_lambda_claim_name_is_the_one_the_api_reads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lambda_claim = _load(monkeypatch, FakeIdp([])).CLAIM
    assert lambda_claim == MfaClaimPolicy().flag_claim


def test_SEC_005_failed_mfa_lookup_issues_no_token(monkeypatch: pytest.MonkeyPatch) -> None:
    """Cognito refuses the sign-in when the trigger raises: never a token without the check."""
    event = _event()
    with pytest.raises(RuntimeError):
        _load(monkeypatch, FakeIdp(None, fail=True)).handler(event, None)
    assert "claimsAndScopeOverrideDetails" not in event["response"]


def test_SEC_008_pre_token_log_line_has_no_user_name(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    module = _load(monkeypatch, FakeIdp(["SOFTWARE_TOKEN_MFA"]))
    with caplog.at_level(logging.INFO):
        module.handler(_event(), None)
    text = caplog.text
    assert "pre_token_generation" in text
    assert USER not in text
    assert POOL not in text
