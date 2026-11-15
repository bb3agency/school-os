"""The "before exams" dues routes for the authorization matrix and BOLA (FR-FEE-143..157; D89;
synthetic data only).

Loaded by path from ``tests/security/test_authz_matrix.py`` and ``tests/security/test_bola.py``.
School A gets one school exam of the current year (created once, by its principal); the routes
take it as ``?exam=exam:<uuid>`` (no object id in the path). Another school's exam key answers
404 like an unknown one (BOLA). Fees are switched on for school A only around each call (the
paths start with ``/api/v1/fees/``), builders included. The reminder wave routes declare
``message.send`` and the fees service also needs ``finance.read`` (the matrix's
``REMINDER_ROUTES``); the send answers 409 (a digest that is not the preview's, or WhatsApp not
connected in the matrix school).
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import sys
import uuid
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

from sqlalchemy import Engine

from app.academics import service as academics
from app.academics.schemas import ExamCreate

_HERE = Path(__file__).resolve()
BASE = "/api/v1/fees/before-exams"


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


def exam_key(school: Any, admin: Engine) -> str:
    """``exam:<uuid>`` of the school's matrix exam (once per school)."""
    key = "fees_matrix_exam"
    if key not in school.ids:
        S.ensure_people(admin, school)
        out = F.call(
            school,
            "principal",
            academics.create_exam,
            ExamCreate(
                name=f"Synthetic matrix exam {uuid.uuid4().hex[:6]}",
                held_on=F.today() + dt.timedelta(days=20),
            ),
        )
        school.ids[key] = out.id
    return f"exam:{school.ids[key]}"


ROUTES = frozenset(
    {
        ("GET", f"{BASE}/exams"),
        ("GET", BASE),
        ("GET", f"{BASE}/print"),
        ("GET", f"{BASE}/summary/print"),
        ("POST", f"{BASE}/reminders/preview"),
        ("POST", f"{BASE}/reminders"),
    }
)
WAVE_ROUTES = frozenset({("POST", f"{BASE}/reminders/preview"), ("POST", f"{BASE}/reminders")})


def matrix_specs() -> dict[tuple[str, str], Builder]:
    def get(path: str) -> Builder:
        return lambda w, r, a: (f"{path}?exam={exam_key(w.a, a)}", None, {})

    return {
        ("GET", f"{BASE}/exams"): lambda w, r, a: (f"{BASE}/exams", None, {}),
        ("GET", BASE): get(BASE),
        ("GET", f"{BASE}/print"): get(f"{BASE}/print"),
        ("GET", f"{BASE}/summary/print"): get(f"{BASE}/summary/print"),
        ("POST", f"{BASE}/reminders/preview"): lambda w, r, a: (
            f"{BASE}/reminders/preview",
            {"exam": exam_key(w.a, a)},
            {},
        ),
        ("POST", f"{BASE}/reminders"): lambda w, r, a: (
            f"{BASE}/reminders",
            {"exam": exam_key(w.a, a), "preview_token": "ew_" + "0" * 40},
            {"Idempotency-Key": str(uuid.uuid4())},
        ),
    }


def bola_cases(world: Any, admin: Engine) -> list[tuple[str, str, dict[str, Any] | None]]:
    """School A's principal asks with school B's exam key: 404 like an unknown exam."""
    other = exam_key(world.b, admin)
    return [
        ("GET", f"{BASE}?exam={other}", None),
        ("GET", f"{BASE}/print?exam={other}", None),
        ("GET", f"{BASE}/summary/print?exam={other}", None),
        ("POST", f"{BASE}/reminders/preview", {"exam": other}),
    ]


__all__ = ["ROUTES", "WAVE_ROUTES", "bola_cases", "exam_key", "matrix_specs"]
