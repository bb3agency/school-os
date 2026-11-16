"""Staff register test support (ADR-0067; FR-STF-001..FR-STF-040; SEC-001, SEC-003, SEC-015).

Loaded by tests/staff/conftest.py and by tests/security/test_authz_matrix.py (one request per
route for every system role) and tests/security/test_bola.py (school B's ids answer 404 to
school A). Synthetic data only (invariant 11): invented names, ``9`` + nine digits phones.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import importlib.util
import sys
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

from sqlalchemy import Engine, text

from app.authz.context import Scopes, UserContext
from app.core.db import tenant_session
from app.staff import service
from app.staff.schemas import StaffMemberWrite, StaffTrainingCreate, StaffVerificationCreate

Request = tuple[str, dict[str, Any] | None, dict[str, str]]
Builder = Callable[[Any, str, Engine], Request]

BASE = "/api/v1/staff-register"
MEMBER = BASE + "/{staff_id}"
VERIFICATIONS = MEMBER + "/verifications"
VERIFICATION = BASE + "/verifications/{verification_id}"
SAFETY = BASE + "/safety"
TRAININGS = BASE + "/trainings"
TRAINING = TRAININGS + "/{training_id}"
ATTENDANCE = TRAINING + "/attendance"
REMOVE = TRAINING + "/remove"

# Lead default (docs/07 §6.2): principal and office admin hold every staff key.
HOLDERS = frozenset({"principal", "office_admin"})


def _load(name: str, path: Path) -> ModuleType:
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


SW = _load(
    "sos_test_student_world", Path(__file__).resolve().parents[1] / "students" / "student_world.py"
)
# Phones are encrypted under the synthetic CI wrapper that provisioned the schools.
SW.configure_keyring()


# --- the switch ----------------------------------------------------------------------------------


def set_enabled(admin: Engine, tenant_id: uuid.UUID, on: bool) -> None:
    """The school switch ``staff_register_enabled`` (written directly; the settings route is
    tested in tests/staff)."""
    with admin.begin() as c:
        c.execute(
            text(
                "UPDATE core.tenants SET settings = settings || "
                "jsonb_build_object('staff_register_enabled', CAST(:on AS boolean)) WHERE id = :t"
            ),
            {"on": on, "t": tenant_id},
        )


@contextlib.contextmanager
def switched_on(admin: Engine, tenant_id: uuid.UUID) -> Iterator[None]:
    """The register on for one request (security suites share school A with other modules)."""
    set_enabled(admin, tenant_id, True)
    try:
        yield
    finally:
        set_enabled(admin, tenant_id, False)


def is_staff_path(path: str) -> bool:
    return path.startswith(BASE)


# --- data ----------------------------------------------------------------------------------------


def setup_ctx(tenant_id: uuid.UUID, person: Any) -> UserContext:
    """Set-up only: every staff permission as the given member."""
    return UserContext(
        user_id=person.user_id,
        tenant_id=tenant_id,
        membership_id=person.membership_id,
        roles=frozenset({"principal"}),
        permissions=frozenset({*service.ALL_PERMISSIONS, "document.read"}),
        scopes=Scopes(school=True),
        mfa=True,
        auth_time=None,
    )


def person_body(**extra: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "full_name": "Synthetic Driver Ramesh",
        "designation": "Bus driver",
        "category": "transport",
        "works_with_children": True,
        "joined_on": "2024-06-01",
        "phone": "9000000101",
    }
    body.update(extra)
    return body


def is_enabled(admin: Engine, tenant_id: uuid.UUID) -> bool:
    with admin.connect() as c:
        value: object = c.execute(
            text(
                "SELECT coalesce((settings->>'staff_register_enabled')::boolean, false) "
                "FROM core.tenants WHERE id = :t"
            ),
            {"t": tenant_id},
        ).scalar_one()
    return bool(value)


def _with_switch(admin: Engine, tenant_id: uuid.UUID, fn: Callable[[], Any]) -> Any:
    """Run ``fn`` with the register on, then restore the school's previous setting."""
    before = is_enabled(admin, tenant_id)
    set_enabled(admin, tenant_id, True)
    try:
        return fn()
    finally:
        if not before:
            set_enabled(admin, tenant_id, False)


def add_person(admin: Engine, school: Any, **extra: Any) -> uuid.UUID:
    actor = setup_ctx(school.tenant_id, school.people["owner"])

    def run() -> uuid.UUID:
        with tenant_session(school.tenant_id, actor.user_id) as db:
            out = service.add_member(db, actor, StaffMemberWrite(**person_body(**extra)))
        return out.id

    value: uuid.UUID = _with_switch(admin, school.tenant_id, run)
    return value


def add_verification(admin: Engine, school: Any, staff_id: uuid.UUID, **extra: Any) -> uuid.UUID:
    actor = setup_ctx(school.tenant_id, school.people["owner"])
    body: dict[str, Any] = {
        "kind": "police",
        "requested_on": "2026-01-05",
        "received_on": "2026-02-01",
        "issuer": "Synthetic Town police station",
        "result": "clear",
    }
    body.update(extra)

    def run() -> uuid.UUID:
        with tenant_session(school.tenant_id, actor.user_id) as db:
            out = service.record_verification(db, actor, staff_id, StaffVerificationCreate(**body))
        return out.id

    value: uuid.UUID = _with_switch(admin, school.tenant_id, run)
    return value


def add_training(
    admin: Engine,
    school: Any,
    staff_ids: list[uuid.UUID],
    **extra: Any,
) -> uuid.UUID:
    actor = setup_ctx(school.tenant_id, school.people["owner"])
    body: dict[str, Any] = {
        "held_on": (service.today_ist() - dt.timedelta(days=3)).isoformat(),
        "topic": "child_protection",
        "provider": "Synthetic District Child Protection Unit",
        "staff_ids": [str(s) for s in staff_ids],
    }
    body.update(extra)

    def run() -> uuid.UUID:
        with tenant_session(school.tenant_id, actor.user_id) as db:
            out = service.record_training(db, actor, StaffTrainingCreate(**body))
        return out.id

    value: uuid.UUID = _with_switch(admin, school.tenant_id, run)
    return value


def version(admin: Engine, table: str, row_id: uuid.UUID) -> int:
    assert table in {"ops.staff_members", "ops.staff_verifications", "ops.staff_trainings"}
    with admin.connect() as c:
        value: int = c.execute(
            text(f"SELECT version FROM {table} WHERE id = :i"),
            {"i": row_id},
        ).scalar_one()
    return value


# --- school A / B objects for the security suites ----------------------------------------------


def _ids(admin: Engine, school: Any, prefix: str) -> dict[str, uuid.UUID]:
    if f"{prefix}_person" not in school.ids:
        person = add_person(admin, school)
        school.ids[f"{prefix}_person"] = person
        school.ids[f"{prefix}_verification"] = add_verification(admin, school, person)
        school.ids[f"{prefix}_training"] = add_training(admin, school, [person])
    return {
        "staff_id": school.ids[f"{prefix}_person"],
        "verification_id": school.ids[f"{prefix}_verification"],
        "training_id": school.ids[f"{prefix}_training"],
    }


def a_ids(admin: Engine, w: Any) -> dict[str, uuid.UUID]:
    return _ids(admin, w.a, "f8_staff")


def b_ids(admin: Engine, w: Any) -> dict[str, uuid.UUID]:
    return _ids(admin, w.b, "f8_staff")


_ANY_ID = str(uuid.UUID(int=7))
BOLA_BODIES: dict[tuple[str, str], dict[str, Any] | None] = {
    ("PUT", MEMBER): person_body(),
    ("POST", VERIFICATIONS): {"kind": "police", "result": "pending"},
    ("PUT", VERIFICATION): {"result": "pending"},
    ("PUT", ATTENDANCE): {"staff_ids": [_ANY_ID]},
    ("POST", REMOVE): None,
}
# The owner holds no staff key (docs/07 §6.2): probe as the principal.
BOLA_ACTOR: dict[tuple[str, str], str] = dict.fromkeys(
    (
        ("GET", MEMBER),
        ("PUT", MEMBER),
        ("GET", VERIFICATIONS),
        ("POST", VERIFICATIONS),
        ("PUT", VERIFICATION),
        ("GET", TRAINING),
        ("PUT", ATTENDANCE),
        ("POST", REMOVE),
    ),
    "principal",
)


def matrix_specs() -> dict[tuple[str, str], Builder]:
    """One builder per route (school A). Each write builds on a fresh row where a repeat by the
    next role would otherwise conflict."""

    def ids(w: Any, a: Engine) -> dict[str, uuid.UUID]:
        return a_ids(a, w)

    def put_member(w: Any, r: str, a: Engine) -> Request:
        staff_id = ids(w, a)["staff_id"]
        return (
            f"{BASE}/{staff_id}",
            person_body(designation="Senior bus driver"),
            {"If-Match": f'W/"{version(a, "ops.staff_members", staff_id)}"'},
        )

    def put_verification(w: Any, r: str, a: Engine) -> Request:
        v = ids(w, a)["verification_id"]
        return (
            f"{BASE}/verifications/{v}",
            {"result": "clear", "received_on": "2026-02-01", "requested_on": "2026-01-05"},
            {"If-Match": f'W/"{version(a, "ops.staff_verifications", v)}"'},
        )

    def put_attendance(w: Any, r: str, a: Engine) -> Request:
        got = ids(w, a)
        t = got["training_id"]
        return (
            f"{TRAININGS}/{t}/attendance",
            {"staff_ids": [str(got["staff_id"])]},
            {"If-Match": f'W/"{version(a, "ops.staff_trainings", t)}"'},
        )

    def remove(w: Any, r: str, a: Engine) -> Request:
        t = add_training(a, w.a, [ids(w, a)["staff_id"]])
        return (f"{TRAININGS}/{t}/remove", None, {"If-Match": 'W/"1"'})

    return {
        ("GET", BASE): lambda w, r, a: (BASE, None, {}),
        ("POST", BASE): lambda w, r, a: (
            BASE,
            person_body(full_name=f"Synthetic Ayah {uuid.uuid4().hex[:6]}", phone=None),
            {"Idempotency-Key": uuid.uuid4().hex},
        ),
        ("GET", SAFETY): lambda w, r, a: (SAFETY, None, {}),
        ("GET", TRAININGS): lambda w, r, a: (TRAININGS, None, {}),
        ("POST", TRAININGS): lambda w, r, a: (
            TRAININGS,
            {
                "held_on": service.today_ist().isoformat(),
                "topic": "first_aid",
                "provider": "Synthetic Red Cross unit",
                "staff_ids": [str(ids(w, a)["staff_id"])],
            },
            {"Idempotency-Key": uuid.uuid4().hex},
        ),
        ("GET", TRAINING): lambda w, r, a: (f"{TRAININGS}/{ids(w, a)['training_id']}", None, {}),
        ("PUT", ATTENDANCE): put_attendance,
        ("POST", REMOVE): remove,
        ("PUT", VERIFICATION): put_verification,
        ("GET", MEMBER): lambda w, r, a: (f"{BASE}/{ids(w, a)['staff_id']}", None, {}),
        ("PUT", MEMBER): put_member,
        ("GET", VERIFICATIONS): lambda w, r, a: (
            f"{BASE}/{ids(w, a)['staff_id']}/verifications",
            None,
            {},
        ),
        ("POST", VERIFICATIONS): lambda w, r, a: (
            f"{BASE}/{ids(w, a)['staff_id']}/verifications",
            {"kind": "psychometric", "result": "pending", "requested_on": "2026-03-01"},
            {"Idempotency-Key": uuid.uuid4().hex},
        ),
    }


MATRIX_STATUS: dict[tuple[str, str], int] = {
    ("POST", BASE): 201,
    ("POST", TRAININGS): 201,
    ("POST", VERIFICATIONS): 201,
}
