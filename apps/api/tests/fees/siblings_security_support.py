"""Sibling concession routes for the authorization matrix (FR-FEE-226..245; synthetic data only).

Loaded by path from ``tests/security/test_authz_matrix.py``. No route takes an object id in its
path (the rule is one per school; suggestions, requests and ends name accounts and concessions in
the body or the query and are re-read under RLS, so another school's ids are simply skipped:
``tests/fees/test_siblings.py``). School A's rule is switched on once (tuition, 10 % from the
second child) so a request call answers 201 for every allowed role. Fees are switched on for
school A only around each call (the paths start with ``/api/v1/fees/``), builders included.
"""

from __future__ import annotations

import importlib.util
import sys
import uuid
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from typing import Any

from sqlalchemy import Engine

from app.fees import service as fees
from app.fees.sibling_schemas import SiblingRuleIn, SiblingTierIn

_HERE = Path(__file__).resolve()
RULE = "/api/v1/fees/sibling-rule"
SUGGESTIONS = "/api/v1/fees/sibling-concessions"
REQUESTS = f"{SUGGESTIONS}/requests"
ENDS = f"{SUGGESTIONS}/end-requests"
REPORT = "/api/v1/fees/reports/sibling-concessions"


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


def _rule_body(w: Any) -> dict[str, Any]:
    tui = F.ensure_setup(w.a).tui
    return {
        "enabled": True,
        "order_by": "date_of_birth",
        "head_ids": [str(tui)],
        "tiers": [{"from_position": 2, "basis": "percent", "value": "10.00"}],
        "cap": None,
    }


def _rule_on(w: Any, admin: Engine) -> None:
    if "sibling_matrix_rule" not in w.a.ids:
        S.ensure_people(admin, w.a)
        current = F.call(w.a, "accountant", fees.get_sibling_rule)
        F.call(
            w.a,
            "accountant",
            fees.save_sibling_rule,
            SiblingRuleIn(
                enabled=True,
                order_by="date_of_birth",
                head_ids=[F.ensure_setup(w.a).tui],
                tiers=[SiblingTierIn(from_position=2, basis="percent", value=Decimal("10.00"))],
            ),
            expected_version=current.version,
        )
        w.a.ids["sibling_matrix_rule"] = True


def matrix_specs() -> dict[tuple[str, str], Builder]:
    def year(w: Any) -> str:
        return str(w.a.ids["year"])

    def put_rule(w: Any, r: str, a: Engine) -> Request:
        return RULE, _rule_body(w), {}

    def post_requests(w: Any, r: str, a: Engine) -> Request:
        _rule_on(w, a)
        body = {"academic_year_id": year(w), "account_ids": [str(uuid.uuid4())]}
        return REQUESTS, body, {"Idempotency-Key": uuid.uuid4().hex}

    def post_ends(w: Any, r: str, a: Engine) -> Request:
        body = {"academic_year_id": year(w), "concession_ids": [str(uuid.uuid4())]}
        return ENDS, body, {"Idempotency-Key": uuid.uuid4().hex}

    return {
        ("GET", RULE): lambda w, r, a: (RULE, None, {}),
        ("PUT", RULE): put_rule,
        ("GET", SUGGESTIONS): lambda w, r, a: (
            f"{SUGGESTIONS}?academic_year_id={year(w)}",
            None,
            {},
        ),
        ("POST", REQUESTS): post_requests,
        ("POST", ENDS): post_ends,
        ("GET", REPORT): lambda w, r, a: (f"{REPORT}?academic_year_id={year(w)}", None, {}),
    }


MATRIX_CREATES = frozenset({REQUESTS, ENDS})

__all__ = ["MATRIX_CREATES", "matrix_specs"]
