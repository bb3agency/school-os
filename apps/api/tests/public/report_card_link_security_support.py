"""Report card parent link routes in the cross-module security suites (FR-PUB-017..FR-PUB-030;
ADR-0046 amendment of 2026-11-15).

Loaded by tests/security/test_authz_matrix.py (one request per route for every system role) and
tests/security/test_bola.py (school B's batch and card answer 404 to school A). Builds on the
FT-04 objects of tests/academics/report_cards_security_support.py (the pending 9A batch and its
card, so the class teacher of 9A reaches them). The school's switch stays off in the shared
world: copying a link and sending answer 409 once the guard passed. Synthetic data only.
"""

from __future__ import annotations

import importlib.util
import sys
import uuid
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

from sqlalchemy import Engine

Request = tuple[str, dict[str, Any] | None, dict[str, str]]
Builder = Callable[[Any, str, Engine], Request]

SETTINGS = "/api/v1/report-cards/settings/parent-links"
BATCH_LINKS = "/api/v1/report-card-batches/{batch_id}/parent-links"
CARD_LINKS = "/api/v1/report-cards/{card_id}/parent-links"
PREVIEW = "/api/v1/report-card-batches/{batch_id}/parent-messages/preview"
SEND = "/api/v1/report-card-batches/{batch_id}/parent-messages"
_TOKEN = "rc_" + "0" * 40


def _rc() -> ModuleType:
    name = "sos_test_report_cards_security_support"
    if name not in sys.modules:
        path = (
            Path(__file__).resolve().parents[1] / "academics" / "report_cards_security_support.py"
        )
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def matrix_specs(student: Callable[[Any], uuid.UUID]) -> dict[tuple[str, str], Builder]:
    """One builder per route (school A). ``student`` gives a 9A student of school A."""

    def batch(w: Any) -> uuid.UUID:
        value: uuid.UUID = _rc().world_pending_batch(w, student(w))
        return value

    def card(w: Any) -> uuid.UUID:
        value: uuid.UUID = _rc().world_card(w, student(w))
        return value

    return {
        ("GET", SETTINGS): lambda w, r, a: (SETTINGS, None, {}),
        # Off, as it is by default (nothing to revoke in the shared world).
        ("PUT", SETTINGS): lambda w, r, a: (SETTINGS, {"enabled": False}, {}),
        ("GET", BATCH_LINKS): lambda w, r, a: (
            f"/api/v1/report-card-batches/{batch(w)}/parent-links",
            None,
            {},
        ),
        ("GET", CARD_LINKS): lambda w, r, a: (
            f"/api/v1/report-cards/{card(w)}/parent-links",
            None,
            {},
        ),
        ("POST", CARD_LINKS): lambda w, r, a: (
            f"/api/v1/report-cards/{card(w)}/parent-links",
            {"guardian_id": str(uuid.UUID(int=7))},
            {},
        ),
        ("POST", PREVIEW): lambda w, r, a: (
            f"/api/v1/report-card-batches/{batch(w)}/parent-messages/preview",
            None,
            {},
        ),
        ("POST", SEND): lambda w, r, a: (
            f"/api/v1/report-card-batches/{batch(w)}/parent-messages",
            {"preview_token": _TOKEN},
            {"Idempotency-Key": uuid.uuid4().hex},
        ),
    }


# Guard passed; the service refuses: the school's switch is off (links_off).
MATRIX_STATUS: dict[tuple[str, str], int] = {("POST", CARD_LINKS): 409, ("POST", SEND): 409}

BOLA_BODIES: dict[tuple[str, str], dict[str, Any] | None] = {
    ("POST", CARD_LINKS): {"guardian_id": str(uuid.UUID(int=7))},
    ("POST", SEND): {"preview_token": _TOKEN},
    ("POST", PREVIEW): None,
}
# report_card.share is not an owner permission (docs/07 §6.2): probe as the principal.
BOLA_ACTOR: dict[tuple[str, str], str] = dict.fromkeys(
    (
        ("GET", BATCH_LINKS),
        ("GET", CARD_LINKS),
        ("POST", CARD_LINKS),
        ("POST", PREVIEW),
        ("POST", SEND),
    ),
    "principal",
)
