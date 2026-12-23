"""Synthetic students for student-module and security tests (synthetic data only).

Loaded by path (pytest runs with ``--import-mode=importlib``) from ``tests/students`` and from
the security suites. Builds on ``tests/api/world.py``: school A (sections 9A, 9C, 10A; one
member per role; class teacher scoped to 9A, teacher scoped to class X) and school B.

:func:`ensure_students` creates, once per process and school, through the real service:

    school A  s9a    enrolled in 9A: identity values (admission register), mother tongue,
                     health notes (C3), Aadhaar last 4 (C3), one guardian with phone + address
              s9c    enrolled in 9C (outside the class teacher's scope)
              s10a   enrolled in 10A (the subject teacher's class X)
              mover  enrolled in 9A, moved between sections by the authz matrix
    school B  sb     enrolled in 9A of school B, with a value and a guardian (cross-tenant ids)
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import itertools
import sys
import uuid
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

from sqlalchemy import Engine, text

from app.authz.catalog import implicit_permissions, system_roles
from app.authz.context import Scopes, UserContext
from app.core.db import tenant_session
from app.students import crypto
from app.students import service as students
from app.students.schemas import GuardianCreate, StudentCreate, ValueIn


def load_world() -> ModuleType:
    name = "sos_test_api_world"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "api" / "world.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


W = load_world()
_CACHE: dict[uuid.UUID, dict[str, uuid.UUID]] = {}
_configured = False

# The date of birth create() records unless the caller says otherwise.
DOB = "2012-03-14"
# Set by a suite that makes hundreds of students in one school (the authz matrix): create() then
# takes the next date from here. See spread_birthdays().
BIRTHDAYS: Iterator[str] | None = None


def spread_birthdays() -> Iterator[str]:
    """The days of one school year, round and round. With one date for everybody, DQ-008 compares
    every student with every other one, which no real school does, and each data check of the
    authz matrix took minutes."""
    first = dt.date(2011, 6, 1)
    for n in itertools.count():
        yield (first + dt.timedelta(days=n % 365)).isoformat()


def _birthday(extra: list[ValueIn]) -> str:
    # A caller that records a date of birth from another source compares it with DOB.
    if BIRTHDAYS is None or any("dob" in value.attribute_key for value in extra):
        return DOB
    return next(BIRTHDAYS)


def configure_keyring() -> None:
    """Point the process keyring at the synthetic CI wrapper that provisioned the schools."""
    global _configured  # noqa: PLW0603 - test process setup
    if not _configured:
        crypto.set_key_wrapper(W.wrapper())
        _configured = True


def ctx_for(
    tenant_id: uuid.UUID,
    person: Any,
    role: str,
    *,
    section_ids: frozenset[uuid.UUID] = frozenset(),
    class_ids: frozenset[uuid.UUID] = frozenset(),
) -> UserContext:
    """A UserContext with exactly the permissions of one system role (like the resolver)."""
    template = system_roles()[role]
    perms = set(template.permission_keys) | set(implicit_permissions())
    scoped = {p for p in template.permission_keys if (g := template.grant(p)) and g.scoped}
    return UserContext(
        user_id=person.user_id,
        tenant_id=tenant_id,
        membership_id=person.membership_id,
        roles=frozenset({role}),
        permissions=frozenset(perms),
        scopes=Scopes(
            school=not section_ids and not class_ids,
            class_ids=class_ids,
            section_ids=section_ids,
        ),
        mfa=True,
        auth_time=None,
        scoped_permissions=frozenset(scoped),
    )


def admin_ctx(school: Any) -> UserContext:
    """Office-admin permissions acting as the school's owner account (setup only)."""
    return ctx_for(school.tenant_id, school.people["owner"], "office_admin")


def identity_values(name: str, dob: str, father: str, mother: str) -> list[ValueIn]:
    src = "admission_register"
    return [
        ValueIn(attribute_key="full_name", source=src, value=name),
        ValueIn(attribute_key="dob", source=src, value=dob),
        ValueIn(attribute_key="gender", source=src, value="male"),
        ValueIn(attribute_key="father_name", source=src, value=father),
        ValueIn(attribute_key="mother_name", source=src, value=mother),
    ]


def create(
    school: Any,
    *,
    name: str,
    section_key: str | None,
    extra: list[ValueIn] | None = None,
    admission_no: str | None = None,
    dob: str | None = None,
) -> uuid.UUID:
    configure_keyring()
    born = dob or _birthday(extra or [])
    values = identity_values(name, born, "Kommineni Ramana", "Kommineni Sarada")
    if admission_no:
        values.append(
            ValueIn(attribute_key="admission_no", source="admission_register", value=admission_no)
        )
    values.extend(extra or [])
    section_id = school.ids[section_key] if section_key else None
    with tenant_session(school.tenant_id, school.people["owner"].user_id) as db:
        out = students.create_student(
            db, admin_ctx(school), StudentCreate(values=values, section_id=section_id)
        )
    return out.id


def add_guardian(school: Any, student_id: uuid.UUID, **fields: Any) -> uuid.UUID:
    configure_keyring()
    with tenant_session(school.tenant_id, school.people["owner"].user_id) as db:
        out = students.add_guardian(
            db,
            admin_ctx(school),
            student_id,
            GuardianCreate(**{"relationship": "father", **fields}),
        )
    return out.id


def ensure_students(w: Any) -> dict[str, uuid.UUID]:
    """Ids of the shared synthetic students (created once per process)."""
    configure_keyring()
    a = _CACHE.get(w.a.tenant_id)
    if a is None:
        sensitive = [
            ValueIn(attribute_key="mother_tongue", source="parent_form", value="Telugu"),
            ValueIn(
                attribute_key="health_notes", source="parent_form", value="Synthetic asthma note"
            ),
            ValueIn(attribute_key="aadhaar_last4", source="aadhaar_as_printed", value="4821"),
        ]
        a = {
            "s9a": create(
                w.a,
                name="Synthetica Venkata Sai",
                section_key="section_9a",
                extra=sensitive,
                dob=DOB,
            ),
            "s9c": create(w.a, name="Synthetica Lakshmi Devi", section_key="section_9c", dob=DOB),
            "s10a": create(
                w.a,
                name="Synthetica Ravi Teja",
                section_key="section_10a",
                extra=sensitive,
                dob=DOB,
            ),
            "mover": create(w.a, name="Synthetica Mover Kumar", section_key="section_9a", dob=DOB),
        }
        a["g9a"] = add_guardian(
            w.a,
            a["s9a"],
            full_name="Synthetica Ramana",
            phone="9876501234",
            address="Synthetic street 1",
        )
        _CACHE[w.a.tenant_id] = a
    b = _CACHE.get(w.b.tenant_id)
    if b is None:
        sb = create(
            w.b,
            name="Synthetica Other School",
            section_key="section_9a",
            extra=[ValueIn(attribute_key="mother_tongue", source="parent_form", value="Telugu")],
            dob=DOB,
        )
        b = {
            "sb": sb,
            "gb": add_guardian(w.b, sb, full_name="Synthetica Guardian B", phone="9876505678"),
        }
        _CACHE[w.b.tenant_id] = b
    return {**a, **{f"b_{k}": v for k, v in b.items()}}


def current_value_id(admin: Engine, student_id: uuid.UUID, key: str, source: str) -> uuid.UUID:
    with admin.connect() as c:
        return uuid.UUID(
            str(
                c.execute(
                    text(
                        "SELECT id FROM sis.attribute_values WHERE student_id = :s "
                        "AND attribute_key = :k AND source = :src AND superseded_by IS NULL"
                    ),
                    {"s": student_id, "k": key, "src": source},
                ).scalar_one()
            )
        )


def version(admin: Engine, table: str, row_id: uuid.UUID) -> int:
    assert table in {"sis.students", "sis.guardians", "sis.enrollments"}
    with admin.connect() as c:
        return int(
            c.execute(
                text(f"SELECT version FROM {table} WHERE id = :i"), {"i": row_id}
            ).scalar_one()
        )


def active_section(admin: Engine, student_id: uuid.UUID) -> uuid.UUID | None:
    with admin.connect() as c:
        value = c.execute(
            text(
                "SELECT section_id FROM sis.enrollments "
                "WHERE student_id = :s AND status = 'active' "
                "ORDER BY created_at DESC LIMIT 1"
            ),
            {"s": student_id},
        ).scalar_one_or_none()
    return uuid.UUID(str(value)) if value is not None else None


def small_section(w: Any, admin: Engine) -> tuple[uuid.UUID, uuid.UUID]:
    """School A's ``section_9p``: a class IX section of its own with one synthetic student, for
    matrix requests that a per-section limit (120 students) would refuse once other suites have
    filled the shared 9A. Returns ``(section_id, student_id)``; created once per process."""
    if "section_9p" not in w.a.ids:
        section_id = uuid.uuid4()
        with admin.begin() as c:
            c.execute(
                text(
                    "INSERT INTO core.sections (id, tenant_id, class_id, academic_year_id, name) "
                    "VALUES (:s, :t, :c, :y, 'P')"
                ),
                {
                    "s": section_id,
                    "t": w.a.tenant_id,
                    "c": w.a.ids["class_ix"],
                    "y": w.a.ids["year"],
                },
            )
        w.a.ids["section_9p"] = section_id
        w.a.ids["s9p"] = create(w.a, name="Synthetica Matrix Pupil", section_key="section_9p")
    return w.a.ids["section_9p"], w.a.ids["s9p"]


def senior_section(w: Any, admin: Engine) -> tuple[uuid.UUID, uuid.UUID]:
    """School A's class XI and its section ``section_11a`` with one synthetic student, for the
    CBSE senior secondary suites (ADR-0071; school A declares no board, so every scheme applies,
    FR-TEN-020). Returns ``(section_id, student_id)``; created once per process."""
    if "section_11a" not in w.a.ids:
        class_id, section_id = uuid.uuid4(), uuid.uuid4()
        with admin.begin() as c:
            c.execute(
                text(
                    "INSERT INTO core.classes (id, tenant_id, code, display_en, display_te, "
                    "sort_order) VALUES (:c, :t, 'XI', 'Class XI', '11వ తరగతి', 140)"
                ),
                {"c": class_id, "t": w.a.tenant_id},
            )
            c.execute(
                text(
                    "INSERT INTO core.sections (id, tenant_id, class_id, academic_year_id, name) "
                    "VALUES (:s, :t, :c, :y, 'A')"
                ),
                {"s": section_id, "t": w.a.tenant_id, "c": class_id, "y": w.a.ids["year"]},
            )
        w.a.ids["class_xi"] = class_id
        w.a.ids["section_11a"] = section_id
        w.a.ids["s11a"] = create(w.a, name="Synthetica Senior Pupil", section_key="section_11a")
    return w.a.ids["section_11a"], w.a.ids["s11a"]
