"""Breached and common password screening (FR-IAM-018, ADR-0075, SEC-054; NIST SP 800-63B
§5.1.1.2). Synthetic values only; no external call."""

from __future__ import annotations

import pytest

from app.identity import password_screen as ps


@pytest.mark.parametrize(
    "password",
    [
        "password1234",
        "Password@123",
        "P@ssw0rd2024!",
        "Welcome@2024",
        "welcome12345",
        "India@123456",
        "Krishna@1234",
        "OmSaiRam@2024",
        "passwordpassword",
        "Qwerty@12345",
        "iloveyou1234",
        "admin@123456",
        "123456789012",
    ],
)
def test_FR_IAM_018_common_and_breached_bases_are_refused(password: str) -> None:
    result = ps.screen_password(password)
    assert not result.accepted
    assert result.reasons  # codes only


@pytest.mark.parametrize(
    "password",
    [
        "correct horse battery staple",
        "mango-rain-tractor-41",
        "Blue kettle near the gate",
        "vxq7-tamarind-ledge",
    ],
)
def test_FR_IAM_018_long_uncommon_passphrases_pass(password: str) -> None:
    assert ps.screen_password(password) == ps.ScreenResult(True, ())


def test_FR_IAM_018_reasons_are_specific() -> None:
    assert ps.screen_password("short").reasons[0] == "too_short"
    assert ps.screen_password("x" * 300).reasons == ("too_long",)
    assert "low_variety" in ps.screen_password("aaaaaaaaaaaa").reasons
    assert "repeated_pattern" in ps.screen_password("abcabcabcabc").reasons
    assert "sequence" in ps.screen_password("qwertyuiop12").reasons
    assert "sequence" in ps.screen_password("9876543210987").reasons
    assert "common_password" in ps.screen_password("Password@123").reasons


def test_FR_IAM_018_school_and_person_context_is_refused() -> None:
    context = ["Synthetic Model School", "SYN-0042", "Ravi Synthetic", "ravi.k@example.test"]
    assert "context_word" in ps.screen_password("Synthetic#River77", context=context).reasons
    assert "context_word" in ps.screen_password("my-model-garden-9", context=context).reasons
    # The always-context words apply without any context given.
    assert "context_word" in ps.screen_password("schoolos-forever-1").reasons
    # Short context words (under min_context_word) are ignored.
    assert ps.screen_password("raw ginger tea pot", context=["Ra", "Gi"]).accepted


def test_FR_IAM_018_config_matches_the_cognito_policy_and_list_loads() -> None:
    config = ps.load_config()
    # Equal to infra/terraform/modules/cognito/main.tf password_policy.minimum_length.
    assert config.min_length == 12
    bases = ps.common_bases()
    assert {"password", "qwerty", "123456", "schoolos", "krishna"} <= bases
    assert all(base == base.strip().casefold() and not base.startswith("#") for base in bases)


def test_FR_IAM_018_result_never_holds_the_password() -> None:
    secret = "Password@123"
    result = ps.screen_password(secret)
    assert secret not in repr(result)
    assert set(result.reasons) <= {
        "too_short",
        "too_long",
        "common_password",
        "context_word",
        "low_variety",
        "repeated_pattern",
        "sequence",
    }
