"""Security-suite support for board attendance eligibility (FT-07; FR-ATT-060; SEC-003, SEC-015).

Loaded by ``tests/security/test_authz_matrix.py`` and ``tests/security/test_bola.py``. School A
of the shared world declares no board, so recording a request there is refused after the guard
(422 ``student_not_found``: no board class); the request routes act on a draft row inserted for
the call (synthetic data only).
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import sys
import uuid
from pathlib import Path
from types import ModuleType
from typing import Any

from sqlalchemy import Engine, text

ELIGIBILITY = "/api/v1/attendance-eligibility"
CONDONATIONS = "/api/v1/attendance-condonations"
SETTINGS = "/api/v1/academic-years/{year_id}/attendance-eligibility/settings"
SECTION = "/api/v1/sections/{section_id}/attendance-eligibility"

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


def condonation(
    admin: Engine,
    school: Any,
    student_id: uuid.UUID,
    section_id: uuid.UUID,
    user_id: uuid.UUID,
) -> uuid.UUID:
    """A fresh draft request of the student (any earlier open one is withdrawn first)."""
    cid = uuid.uuid4()
    with admin.begin() as c:
        c.execute(
            text(
                "UPDATE sis.attendance_condonations SET status = 'withdrawn' "
                "WHERE tenant_id = :t AND student_id = :s AND status <> 'withdrawn'"
            ),
            {"t": school.tenant_id, "s": student_id},
        )
        c.execute(
            text(
                "INSERT INTO sis.attendance_condonations (id, tenant_id, academic_year_id, "
                "student_id, section_id, board, reason, rule_version, created_by, updated_by) "
                "VALUES (:i, :t, :y, :s, :sec, 'CBSE', 'sports', 1, :u, :u)"
            ),
            {
                "i": cid,
                "t": school.tenant_id,
                "y": school.ids["year"],
                "s": student_id,
                "sec": section_id,
                "u": user_id,
            },
        )
    return cid


def _settings_version(admin: Engine, school: Any) -> int:
    with admin.connect() as c:
        found = c.execute(
            text(
                "SELECT version FROM sis.attendance_eligibility_settings "
                "WHERE tenant_id = :t AND academic_year_id = :y AND board = 'CBSE'"
            ),
            {"t": school.tenant_id, "y": school.ids["year"]},
        ).scalar_one_or_none()
    return int(found or 0)


def matrix_specs() -> dict[tuple[str, str], Any]:
    """Valid requests for the generated authz matrix (school A)."""

    def settings_path(w: Any) -> str:
        return SETTINGS.replace("{year_id}", str(w.a.ids["year"]))

    def section_path(w: Any, suffix: str = "") -> str:
        return SECTION.replace("{section_id}", str(w.a.ids["section_9a"])) + suffix

    def on_request(suffix: str, body: dict[str, Any] | None, if_match: bool) -> Any:
        def build(w: Any, r: str, a: Engine) -> Request:
            student = _students().ensure_students(w)["s9a"]
            cid = condonation(a, w.a, student, w.a.ids["section_9a"], w.a.people["owner"].user_id)
            headers = {"If-Match": 'W/"1"'} if if_match else {}
            return f"{CONDONATIONS}/{cid}{suffix}", body, headers

        return build

    def save_settings(w: Any, r: str, a: Engine) -> Request:
        year = sys.modules["sos_test_api_world"]
        return (
            settings_path(w),
            {
                "starts_on": year.YEAR_STARTS.isoformat(),
                "ends_on": (year.YEAR_STARTS + dt.timedelta(days=214)).isoformat(),
                "class_codes": ["X", "XII"],
            },
            {"If-Match": f'W/"{_settings_version(a, w.a)}"'},
        )

    return {
        ("GET", SETTINGS): lambda w, r, a: (settings_path(w), None, {}),
        ("PUT", SETTINGS): save_settings,
        ("GET", ELIGIBILITY): lambda w, r, a: (ELIGIBILITY, None, {}),
        ("GET", SECTION): lambda w, r, a: (section_path(w), None, {}),
        ("GET", f"{SECTION}/print"): lambda w, r, a: (section_path(w, "/print"), None, {}),
        ("GET", CONDONATIONS): lambda w, r, a: (CONDONATIONS, None, {}),
        ("GET", f"{CONDONATIONS}/print"): lambda w, r, a: (f"{CONDONATIONS}/print", None, {}),
        ("POST", CONDONATIONS): lambda w, r, a: (
            CONDONATIONS,
            {"student_id": str(_students().ensure_students(w)["s9a"]), "reason": "sports"},
            {},
        ),
        ("GET", f"{CONDONATIONS}/{{condonation_id}}"): on_request("", None, False),
        ("PUT", f"{CONDONATIONS}/{{condonation_id}}"): on_request("", {"reason": "sports"}, True),
        ("POST", f"{CONDONATIONS}/{{condonation_id}}/recommendation"): on_request(
            "/recommendation", {"recommendation": "recommended"}, True
        ),
        ("POST", f"{CONDONATIONS}/{{condonation_id}}/status"): on_request(
            "/status", {"status": "withdrawn"}, True
        ),
    }


# Guard passed; school A has no CBSE class, so the student is not in a board class.
MATRIX_STATUS: dict[tuple[str, str], int] = {("POST", CONDONATIONS): 422}

BOLA_BODIES: dict[tuple[str, str], dict[str, Any] | None] = {
    ("PUT", SETTINGS): {"starts_on": "2026-06-01", "ends_on": "2027-01-01", "class_codes": ["X"]},
    ("PUT", f"{CONDONATIONS}/{{condonation_id}}"): {"reason": "sports"},
    ("POST", f"{CONDONATIONS}/{{condonation_id}}/recommendation"): {
        "recommendation": "recommended"
    },
    ("POST", f"{CONDONATIONS}/{{condonation_id}}/status"): {"status": "withdrawn"},
}
# The owner holds no attendance_eligibility permission: the principal calls these routes.
BOLA_PRINCIPAL: tuple[tuple[str, str], ...] = (
    ("GET", SETTINGS),
    ("PUT", SETTINGS),
    ("GET", SECTION),
    ("GET", f"{SECTION}/print"),
    ("GET", f"{CONDONATIONS}/{{condonation_id}}"),
    ("PUT", f"{CONDONATIONS}/{{condonation_id}}"),
    ("POST", f"{CONDONATIONS}/{{condonation_id}}/recommendation"),
    ("POST", f"{CONDONATIONS}/{{condonation_id}}/status"),
)


def b_condonation(admin: Engine, w: Any) -> uuid.UUID:
    """A draft request of school B (school A's callers get 404)."""
    if "bola_condonation" not in w.b.ids:
        student = _students().ensure_students(w)["b_sb"]
        w.b.ids["bola_condonation"] = condonation(
            admin, w.b, student, w.b.ids["section_9a"], w.b.people["owner"].user_id
        )
    value: uuid.UUID = w.b.ids["bola_condonation"]
    return value
