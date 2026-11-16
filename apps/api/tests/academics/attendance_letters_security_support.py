"""Security-suite support for the attendance-shortage parent letters (FT-07; FR-ATT-080; SEC-003,
SEC-015).

Loaded by ``tests/security/test_authz_matrix.py`` and ``tests/security/test_bola.py``. School A
of the shared world declares no board, so issuing letters there is refused after the guard (422
``eligibility_not_applied``); the read, print and message routes act on a letter of 9A inserted
for the call (synthetic data only).
"""

from __future__ import annotations

import importlib.util
import sys
import uuid
from pathlib import Path
from types import ModuleType
from typing import Any

from sqlalchemy import Engine, text

ISSUE = "/api/v1/sections/{section_id}/attendance-letters"
LETTERS = "/api/v1/attendance-letters"
LETTER = LETTERS + "/{letter_id}"
BATCH = "/api/v1/attendance-letter-batches/{letter_batch_id}"
WHATSAPP_PREVIEW = BATCH + "/whatsapp/preview"
WHATSAPP = BATCH + "/whatsapp"

Request = tuple[str, dict[str, Any] | None, dict[str, str]]


def _students() -> ModuleType:
    name = "sos_test_student_world"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "students" / "student_world.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def letter(
    admin: Engine,
    school: Any,
    student_id: uuid.UUID,
    section_id: uuid.UUID,
    user_id: uuid.UUID,
    *,
    delivery: str = "whatsapp",
) -> tuple[uuid.UUID, uuid.UUID]:
    """A fresh letter of the student in its own batch: (letter id, batch id)."""
    lid, bid = uuid.uuid4(), uuid.uuid4()
    with admin.begin() as c:
        c.execute(
            text(
                "INSERT INTO sis.attendance_letters (id, tenant_id, academic_year_id, batch_id, "
                "student_id, section_id, board, kind, delivery, as_of, percent, attended_days, "
                "counted_days, threshold_percent, window_starts_on, cutoff_on, status, "
                "rule_version, text_version, issued_by) VALUES (:i, :t, :y, :b, :s, :sec, "
                "'CBSE', 'below_threshold', :d, '2026-11-13', 68.4, 61, 89, 75, '2026-06-01', "
                "'2027-01-01', 'at_risk', 1, 1, :u)"
            ),
            {
                "i": lid,
                "t": school.tenant_id,
                "y": school.ids["year"],
                "b": bid,
                "s": student_id,
                "sec": section_id,
                "d": delivery,
                "u": user_id,
            },
        )
    return lid, bid


def matrix_specs() -> dict[tuple[str, str], Any]:
    """Valid requests for the generated authz matrix (school A)."""

    def made(w: Any, a: Engine) -> tuple[uuid.UUID, uuid.UUID]:
        student = _students().ensure_students(w)["s9a"]
        return letter(a, w.a, student, w.a.ids["section_9a"], w.a.people["owner"].user_id)

    def on_letter(suffix: str) -> Any:
        def build(w: Any, r: str, a: Engine) -> Request:
            lid, _ = made(w, a)
            return f"{LETTERS}/{lid}{suffix}", None, {}

        return build

    def on_batch(suffix: str, body: dict[str, Any] | None, idem: bool) -> Any:
        def build(w: Any, r: str, a: Engine) -> Request:
            _, bid = made(w, a)
            headers = {"Idempotency-Key": uuid.uuid4().hex} if idem else {}
            return f"/api/v1/attendance-letter-batches/{bid}{suffix}", body, headers

        return build

    def issue(w: Any, r: str, a: Engine) -> Request:
        student = _students().ensure_students(w)["s9a"]
        return (
            ISSUE.replace("{section_id}", str(w.a.ids["section_9a"])),
            {"student_ids": [str(student)], "kind": "below_threshold", "delivery": "handed"},
            {"Idempotency-Key": uuid.uuid4().hex},
        )

    return {
        ("POST", ISSUE): issue,
        ("GET", LETTERS): lambda w, r, a: (LETTERS, None, {}),
        ("GET", LETTER): on_letter(""),
        ("GET", f"{LETTER}/print"): on_letter("/print"),
        ("GET", f"{BATCH}/print"): on_batch("/print", None, False),
        ("POST", WHATSAPP_PREVIEW): on_batch("/whatsapp/preview", None, False),
        ("POST", WHATSAPP): on_batch("/whatsapp", {"preview_token": "al_" + "0" * 40}, True),
    }


# Guard passed: school A has no CBSE class (issuing), and a made-up preview token (sending).
MATRIX_STATUS: dict[tuple[str, str], int] = {("POST", ISSUE): 422, ("POST", WHATSAPP): 409}

BOLA_BODIES: dict[tuple[str, str], dict[str, Any] | None] = {
    ("POST", ISSUE): {
        "student_ids": [str(uuid.UUID(int=7))],
        "kind": "below_threshold",
        "delivery": "handed",
    },
    ("POST", WHATSAPP_PREVIEW): None,
    ("POST", WHATSAPP): {"preview_token": "al_" + "0" * 40},
}
# The owner holds no attendance_eligibility permission: the principal calls these routes.
BOLA_PRINCIPAL: tuple[tuple[str, str], ...] = (
    ("POST", ISSUE),
    ("GET", LETTER),
    ("GET", f"{LETTER}/print"),
    ("GET", f"{BATCH}/print"),
    ("POST", WHATSAPP_PREVIEW),
    ("POST", WHATSAPP),
)


def _b_letter(admin: Engine, w: Any) -> tuple[uuid.UUID, uuid.UUID]:
    if "bola_attendance_letter" not in w.b.ids:
        student = _students().ensure_students(w)["b_sb"]
        lid, bid = letter(admin, w.b, student, w.b.ids["section_9a"], w.b.people["owner"].user_id)
        w.b.ids["bola_attendance_letter"] = lid
        w.b.ids["bola_attendance_letter_batch"] = bid
    return w.b.ids["bola_attendance_letter"], w.b.ids["bola_attendance_letter_batch"]


def b_letter(admin: Engine, w: Any) -> uuid.UUID:
    """A letter of school B (school A's callers get 404)."""
    return _b_letter(admin, w)[0]


def b_batch(admin: Engine, w: Any) -> uuid.UUID:
    """The batch of school B's letter."""
    return _b_letter(admin, w)[1]
