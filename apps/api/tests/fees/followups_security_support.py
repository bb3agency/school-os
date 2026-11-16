"""Fee follow-up log routes for the security suites (authorization matrix, BOLA): request
builders for school A (FM-09; ADR-0073; FR-FEE-246..265; synthetic data only).

Loaded by path from ``tests/security/test_authz_matrix.py`` and ``tests/security/test_bola.py``.
The account routes take school A's shared matrix fee account; school B's accounts come from the
generic ``account_id`` BOLA object (``tests/fees/security_support.py``). Fees are switched on for
a school only around each call (the paths start with ``/api/v1/fees/``).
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

_HERE = Path(__file__).resolve()
LOG = "/api/v1/fees/accounts/{account_id}/followups"
PROMISES = "/api/v1/fees/followups/promises"


def _load(name: str, path: Path) -> ModuleType:
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


F = _load("sos_test_fees_support", _HERE.with_name("support.py"))
S = _load("sos_test_fees_security_support", _HERE.with_name("security_support.py"))

Request = tuple[str, dict[str, Any] | None, dict[str, str]]
Builder = Callable[[Any, str, Engine], Request]


def _account(w: Any, admin: Engine) -> uuid.UUID:
    if "followups_matrix_account" not in w.a.ids:
        S.ensure_people(admin, w.a)
        w.a.ids["followups_matrix_account"] = F.account(w.a)
    value: uuid.UUID = w.a.ids["followups_matrix_account"]
    return value


def matrix_specs() -> dict[tuple[str, str], Builder]:
    def get_log(w: Any, r: str, a: Engine) -> Request:
        return LOG.format(account_id=_account(w, a)), None, {}

    def post_log(w: Any, r: str, a: Engine) -> Request:
        body = {"action": "call_no_answer"}
        return (
            LOG.format(account_id=_account(w, a)),
            body,
            {"Idempotency-Key": uuid.uuid4().hex},
        )

    return {
        ("GET", LOG): get_log,
        ("POST", LOG): post_log,
        ("GET", PROMISES): lambda w, r, a: (f"{PROMISES}?status=open", None, {}),
    }


MATRIX_CREATES = frozenset({LOG})

BOLA_BODIES: dict[tuple[str, str], dict[str, Any] | None] = {
    ("POST", "/api/v1/fees/accounts/{account_id}/followups"): {"action": "call_made"},
}

__all__ = ["BOLA_BODIES", "MATRIX_CREATES", "matrix_specs"]
