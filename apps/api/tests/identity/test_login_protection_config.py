"""The BFF's sign-in limits and the API's agree (FR-IAM-005, FR-IAM-015; ADR-0075).

The BFF keeps its numbers in apps/web/src/server/auth/login-protection.json (invariant 13); the
per-account backoff must equal ``auth_failures.subject`` in app/core/rate_limits.yaml and the
per-address one ``auth_failures.subject_ip``, so a person waits the same whichever layer refused.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.core import ratelimit as rl

BFF = Path(__file__).resolve().parents[4] / "apps/web/src/server/auth/login-protection.json"


def _same(bff: dict[str, int], api: rl.Backoff) -> None:
    assert bff == {
        "free": api.free_failures,
        "baseDelayS": api.base_delay_s,
        "maxDelayS": api.max_delay_s,
        "resetAfterS": api.reset_after_s,
    }


@pytest.mark.skipif(not BFF.exists(), reason="web sources not in this checkout")
def test_FR_IAM_015_bff_and_api_backoffs_are_equal() -> None:
    bff = json.loads(BFF.read_text(encoding="utf-8"))
    failures = rl.load_config().auth_failures
    _same(bff["accountFailures"], failures.subject)
    _same(bff["failures"], failures.subject_ip)


def test_FR_IAM_015_account_backoff_is_milder_than_per_address() -> None:
    """More free failures across addresses than from one address: one office's retries hit the
    per-address delay first, and the account delay catches address rotation."""
    failures = rl.load_config().auth_failures
    assert failures.subject.free_failures > failures.subject_ip.free_failures
    assert failures.subject.max_delay_s <= 3600
