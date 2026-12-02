"""Test support for the admissions desk (ADR-0061; FR-ENQ-001..FR-ENQ-040). Synthetic data only
(invariant 11): invented children's first names, guardians and 98xxx test numbers.

A school of its own with one member per system role and the desk switched on, enquiries made
through the real service, and the request builders the security suites (authz matrix, BOLA) load.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import importlib.util
import sys
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any

from sqlalchemy import Engine, text

from app.admissions import service
from app.admissions.schemas import EnquiryCreate
from app.authz.context import Scopes, UserContext
from app.core.db import tenant_session

_HERE = Path(__file__).resolve()
TESTS = _HERE.parents[1]


def _load(name: str, path: Path) -> ModuleType:
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


W = _load("sos_test_api_world", TESTS / "api" / "world.py")
ADMITTED: dt.date = W.YEAR_STARTS + dt.timedelta(days=9)
SW = _load("sos_test_student_world", TESTS / "students" / "student_world.py")

BASE = "/api/v1/admissions"
ROLES = (
    "owner",
    "principal",
    "office_admin",
    "office_staff",
    "accountant",
    "exam_coordinator",
    "class_teacher",
    "teacher",
    "auditor_readonly",
)
READERS = frozenset({"principal", "office_admin", "office_staff"})
ADMITTERS = frozenset({"principal", "office_admin"})
REPORTERS = frozenset({"owner", "principal"})


@dataclass
class AdmissionsSchool:
    tenant_id: uuid.UUID
    people: dict[str, Any] = field(default_factory=dict)
    ids: dict[str, uuid.UUID] = field(default_factory=dict)


def set_enabled(admin: Engine, tenant_id: uuid.UUID, on: bool) -> None:
    """The school switch ``admissions_enabled`` (written directly; the settings route is
    tested in tenancy)."""
    with admin.begin() as c:
        c.execute(
            text(
                "UPDATE core.tenants SET settings = settings || "
                "jsonb_build_object('admissions_enabled', CAST(:on AS boolean)) WHERE id = :t"
            ),
            {"on": on, "t": tenant_id},
        )


def set_seats(admin: Engine, tenant_id: uuid.UUID, seats: dict[str, int]) -> None:
    import json

    with admin.begin() as c:
        c.execute(
            text(
                "UPDATE core.tenants SET settings = settings || "
                "jsonb_build_object('admission_seats', CAST(:s AS jsonb)) WHERE id = :t"
            ),
            {"s": json.dumps(seats), "t": tenant_id},
        )


@contextlib.contextmanager
def switched_on(admin: Engine, tenant_id: uuid.UUID) -> Iterator[None]:
    """The desk on for one request (security suites share school A with other modules)."""
    set_enabled(admin, tenant_id, True)
    try:
        yield
    finally:
        set_enabled(admin, tenant_id, False)


def make_school(admin: Engine) -> AdmissionsSchool:
    SW.configure_keyring()
    s = W.School(W.provision_school())
    s.people["owner"] = W.add_member(admin, s.tenant_id, ["owner"])
    W.build_structure(s, s.people["owner"])
    for role in ROLES[1:]:
        scopes: list[tuple[str, uuid.UUID | None]] = []
        if role == "class_teacher":
            scopes = [("section", s.ids["section_9a"])]
        elif role == "teacher":
            scopes = [("class", s.ids["class_x"])]
        s.people[role] = W.add_member(admin, s.tenant_id, [role], scopes=scopes)
    set_enabled(admin, s.tenant_id, True)
    return AdmissionsSchool(tenant_id=s.tenant_id, people=s.people, ids=s.ids)


def setup_ctx(tenant_id: uuid.UUID, person: Any) -> UserContext:
    """Set-up only: the office's admissions permissions as the given member."""
    return UserContext(
        user_id=person.user_id,
        tenant_id=tenant_id,
        membership_id=person.membership_id,
        roles=frozenset({"office_admin"}),
        permissions=frozenset({service.READ, service.MANAGE, service.ADMIT, "student.read_basic"}),
        scopes=Scopes(school=True),
        mfa=True,
        auth_time=None,
    )


def enquiry(
    school: Any,
    *,
    first_name: str = "Anvika",
    guardian: str = "Test Guardian",
    phone: str | None = "9876500001",
    class_key: str = "class_ix",
    source: str = "walk_in",
    **extra: Any,
) -> uuid.UUID:
    """An enquiry of ``school`` recorded through the service (version 1)."""
    SW.configure_keyring()
    person = school.people.get("office_admin") or school.people["owner"]
    actor = setup_ctx(school.tenant_id, person)
    with tenant_session(school.tenant_id, actor.user_id) as db:
        out = service.create(
            db,
            actor,
            EnquiryCreate(
                academic_year_id=school.ids["year"],
                class_id=school.ids[class_key],
                child_first_name=first_name,
                guardian_name=guardian,
                phone=phone,
                source=source,
                **extra,
            ),
        )
    return out.id


def row(admin: Engine, enquiry_id: uuid.UUID) -> dict[str, Any]:
    with admin.connect() as c:
        found = c.execute(
            text("SELECT * FROM sis.admission_enquiries WHERE id = :i"), {"i": enquiry_id}
        ).one()
    return dict(found._mapping)


def events(admin: Engine, enquiry_id: uuid.UUID) -> list[dict[str, Any]]:
    with admin.connect() as c:
        return [
            dict(r._mapping)
            for r in c.execute(
                text(
                    "SELECT * FROM sis.admission_enquiry_events WHERE enquiry_id = :i "
                    "ORDER BY created_at, id"
                ),
                {"i": enquiry_id},
            )
        ]


def fees_support() -> ModuleType:
    """tests/fees/support.py (fees on, heads and the Class IX plan)."""
    return _load("sos_test_fees_support", TESTS / "fees" / "support.py")


def messaging_support() -> ModuleType:
    """tests/messaging/support.py (a connected WhatsApp account with the fake provider)."""
    return _load("sos_test_messaging_support", TESTS / "messaging" / "support.py")


def phone_number() -> str:
    """A fresh synthetic mobile number (98 prefix, never a real family's)."""
    return "98" + str(uuid.uuid4().int)[:8]


# --- security suites (authz matrix, BOLA) -----------------------------------------------------

Request = tuple[str, dict[str, Any] | None, dict[str, str]]
IF_MATCH = {"If-Match": 'W/"1"'}


def is_admissions_path(path: str) -> bool:
    return path.startswith(f"{BASE}/")


def _fields(w: Any) -> dict[str, Any]:
    return {
        "academic_year_id": str(w.a.ids["year"]),
        "class_id": str(w.a.ids["class_ix"]),
        "child_first_name": "Matrix",
        "guardian_name": "Matrix Guardian",
        "phone": phone_number(),
        "source": "phone",
    }


def matrix_specs() -> dict[tuple[str, str], Any]:
    """Valid requests for the generated authz matrix (school A; FR-ENQ-038)."""

    def new(w: Any) -> uuid.UUID:
        return enquiry(w.a, first_name="Matrix", phone=phone_number())

    def on_new(suffix: str, body: Any = None) -> Any:
        def build(w: Any, r: str, a: Engine) -> Request:
            eid = new(w)
            payload = body(w) if callable(body) else body
            return f"{BASE}/enquiries/{eid}{suffix}", payload, dict(IF_MATCH)

        return build

    def admit_body(w: Any) -> dict[str, Any]:
        return {
            "full_name": "Matrix Child",
            "admission_no": f"MX/{uuid.uuid4().hex[:8]}",
            "admission_date": ADMITTED.isoformat(),
        }

    def mark_duplicate(w: Any, r: str, a: Engine) -> Request:
        other = new(w)
        eid = new(w)
        return (
            f"{BASE}/enquiries/{eid}:mark-duplicate",
            {"duplicate_of": str(other)},
            dict(IF_MATCH),
        )

    def admit(w: Any, r: str, a: Engine) -> Request:
        path, body, headers = on_new(":admit", admit_body)(w, r, a)
        return path, body, {**headers, "Idempotency-Key": uuid.uuid4().hex}

    return {
        ("GET", f"{BASE}/overview"): lambda w, r, a: (f"{BASE}/overview", None, {}),
        ("GET", f"{BASE}/reports"): lambda w, r, a: (f"{BASE}/reports", None, {}),
        ("POST", f"{BASE}/enquiries/search"): lambda w, r, a: (
            f"{BASE}/enquiries/search",
            {"open_only": True},
            {},
        ),
        ("POST", f"{BASE}/enquiries/duplicates/search"): lambda w, r, a: (
            f"{BASE}/enquiries/duplicates/search",
            {
                "academic_year_id": str(w.a.ids["year"]),
                "class_id": str(w.a.ids["class_ix"]),
                "child_first_name": "Matrix",
            },
            {},
        ),
        ("POST", f"{BASE}/enquiries"): lambda w, r, a: (
            f"{BASE}/enquiries",
            _fields(w),
            {"Idempotency-Key": uuid.uuid4().hex},
        ),
        ("GET", f"{BASE}/enquiries/{{enquiry_id}}"): on_new(""),
        ("PUT", f"{BASE}/enquiries/{{enquiry_id}}"): on_new("", _fields),
        ("POST", f"{BASE}/enquiries/{{enquiry_id}}:stage"): on_new(
            ":stage", {"stage": "contacted"}
        ),
        ("POST", f"{BASE}/enquiries/{{enquiry_id}}:log-call"): on_new(
            ":log-call", {"outcome": "no_answer"}
        ),
        ("POST", f"{BASE}/enquiries/{{enquiry_id}}:mark-duplicate"): mark_duplicate,
        ("POST", f"{BASE}/enquiries/{{enquiry_id}}:send-confirmation"): on_new(
            ":send-confirmation"
        ),
        ("GET", f"{BASE}/enquiries/{{enquiry_id}}/admit-preview"): on_new("/admit-preview"),
        ("POST", f"{BASE}/enquiries/{{enquiry_id}}:admit"): admit,
    }


MATRIX_CREATES = frozenset({f"{BASE}/enquiries", f"{BASE}/enquiries/{{enquiry_id}}:admit"})
# Guard passed: the family did not agree to WhatsApp (409 whatsapp_not_agreed).
MATRIX_STATUS: dict[tuple[str, str], int] = {
    ("POST", f"{BASE}/enquiries/{{enquiry_id}}:send-confirmation"): 409,
}


def b_enquiry(admin: Engine, w: Any) -> uuid.UUID:
    """An enquiry of school B (BOLA: school A's callers get 404). School B's desk is on only
    while it is recorded."""
    if "bola_admission_enquiry" not in w.b.ids:
        with switched_on(admin, w.b.tenant_id):
            w.b.ids["bola_admission_enquiry"] = enquiry(w.b, first_name="Bschool", phone=None)
    value: uuid.UUID = w.b.ids["bola_admission_enquiry"]
    return value


# BOLA: valid bodies for the writes on school B's enquiry.
BOLA_BODIES: dict[tuple[str, str], dict[str, Any] | None] = {
    ("PUT", f"{BASE}/enquiries/{{enquiry_id}}"): {
        "academic_year_id": "01920000-0000-7000-8000-000000000001",
        "class_id": "01920000-0000-7000-8000-000000000001",
        "child_first_name": "Changed",
        "guardian_name": "Changed by A",
        "source": "phone",
    },
    ("POST", f"{BASE}/enquiries/{{enquiry_id}}:stage"): {"stage": "contacted"},
    ("POST", f"{BASE}/enquiries/{{enquiry_id}}:log-call"): {"outcome": "no_answer"},
    ("POST", f"{BASE}/enquiries/{{enquiry_id}}:mark-duplicate"): {
        "duplicate_of": "01920000-0000-7000-8000-000000000001"
    },
    ("POST", f"{BASE}/enquiries/{{enquiry_id}}:send-confirmation"): None,
    ("POST", f"{BASE}/enquiries/{{enquiry_id}}:admit"): {
        "full_name": "Changed by A",
        "admission_no": "BOLA/1",
        "admission_date": ADMITTED.isoformat(),
    },
}
# The admit routes need admissions.admit: the principal calls them.
BOLA_PRINCIPAL = frozenset(
    {
        ("GET", f"{BASE}/enquiries/{{enquiry_id}}/admit-preview"),
        ("POST", f"{BASE}/enquiries/{{enquiry_id}}:admit"),
        ("GET", f"{BASE}/enquiries/{{enquiry_id}}"),
        ("PUT", f"{BASE}/enquiries/{{enquiry_id}}"),
        ("POST", f"{BASE}/enquiries/{{enquiry_id}}:stage"),
        ("POST", f"{BASE}/enquiries/{{enquiry_id}}:log-call"),
        ("POST", f"{BASE}/enquiries/{{enquiry_id}}:mark-duplicate"),
        ("POST", f"{BASE}/enquiries/{{enquiry_id}}:send-confirmation"),
    }
)
