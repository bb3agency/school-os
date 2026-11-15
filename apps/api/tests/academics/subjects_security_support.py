"""Subject catalogue, allocation and mapping routes in the cross-module security suites (FT-02;
ADR-0060; FR-MRK-026..FR-MRK-040).

Loaded by tests/security/test_authz_matrix.py (one request per route for every system role) and
tests/security/test_bola.py (school B's ids answer 404 to school A; a subject teacher reaches
only their allocated section and subject). Synthetic data only (invariant 11).

School A's world gets one catalogue subject in class X (``Maths``, code ``MATHS``) and the
world's ``teacher`` allocated to section 10A for it: the subject teacher's request in the
matrix for the marks routes goes to 10A with that subject. Class IX keeps no catalogue, so the
free-text marks other suites write to 9A are unchanged.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any

from sqlalchemy import Engine

from app.academics import subject_catalogue as catalogue
from app.academics.subject_schemas import AllocationIn, SectionAllocationsWrite, SubjectCreate
from app.authz.context import Scopes, UserContext
from app.core.db import tenant_session

Request = tuple[str, dict[str, Any] | None, dict[str, str]]
Builder = Callable[[Any, str, Engine], Request]

YEAR_SUBJECTS = "/api/v1/academic-years/{year_id}/subjects"
DEFAULTS = f"{YEAR_SUBJECTS}/defaults"
SUBJECT = "/api/v1/subjects/{subject_id}"
TEACHERS = "/api/v1/subject-allocations/teachers"
MINE = "/api/v1/subject-allocations/mine"
SECTION_ALLOCATIONS = "/api/v1/sections/{section_id}/subject-allocations"
MAPPING = "/api/v1/academic-years/{year_id}/subject-mapping"
PREVIEW = f"{MAPPING}/preview"

WORLD_SUBJECT = "Maths"
_RANDOM = "01920000-0000-7000-8000-000000000001"


def _setup_ctx(tenant_id: uuid.UUID, person: Any) -> UserContext:
    """Set-up only: school-wide catalogue and allocation permissions as the given member."""
    return UserContext(
        user_id=person.user_id,
        tenant_id=tenant_id,
        membership_id=person.membership_id,
        roles=frozenset({"principal"}),
        permissions=frozenset(
            {"tenant.structure.manage", "subject.allocate", "student.read_basic"}
        ),
        scopes=Scopes(school=True),
        mfa=True,
        auth_time=None,
    )


def _subject(school: Any, person: Any, class_key: str, code: str, name: str) -> uuid.UUID:
    actor = _setup_ctx(school.tenant_id, person)
    with tenant_session(school.tenant_id, actor.user_id) as db:
        out = catalogue.add_subject(
            db,
            actor,
            school.ids["year"],
            SubjectCreate(class_id=school.ids[class_key], code=code, name=name),
        )
    return out.id


def world_subject(w: Any) -> uuid.UUID:
    """School A's class X subject ``Maths`` with the world's teacher allocated in 10A."""
    if "ft02_subject" not in w.a.ids:
        owner = w.a.people["owner"]
        subject = _subject(w.a, owner, "class_x", "MATHS", WORLD_SUBJECT)
        actor = _setup_ctx(w.a.tenant_id, owner)
        with tenant_session(w.a.tenant_id, actor.user_id) as db:
            catalogue.set_section_allocations(
                db,
                actor,
                w.a.ids["section_10a"],
                SectionAllocationsWrite(
                    allocations=[
                        AllocationIn(
                            subject_id=subject, membership_id=w.a.people["teacher"].membership_id
                        )
                    ]
                ),
            )
        w.a.ids["ft02_subject"] = subject
    value: uuid.UUID = w.a.ids["ft02_subject"]
    return value


def world_other_subject(w: Any) -> uuid.UUID:
    """A class X subject of school A NOT allocated to the world's teacher."""
    if "ft02_other_subject" not in w.a.ids:
        world_subject(w)
        w.a.ids["ft02_other_subject"] = _subject(
            w.a, w.a.people["owner"], "class_x", "SCIX", "Synthetic Science"
        )
    value: uuid.UUID = w.a.ids["ft02_other_subject"]
    return value


def b_subject(w: Any) -> uuid.UUID:
    """School B's catalogue subject (created once per world)."""
    if "ft02_subject" not in w.b.ids:
        w.b.ids["ft02_subject"] = _subject(w.b, w.b.people["owner"], "class_x", "MATHS", "Maths")
    value: uuid.UUID = w.b.ids["ft02_subject"]
    return value


def marks_section_key(role: str) -> str:
    """The section a role's marks request in the matrix goes to: the subject teacher's
    allocated 10A, everyone else 9A (the class teacher's section)."""
    return "section_10a" if role == "teacher" else "section_9a"


def marks_student_key(role: str) -> str:
    return "s10a" if role == "teacher" else "s9a"


BOLA_BODIES: dict[tuple[str, str], dict[str, Any] | None] = {
    ("POST", YEAR_SUBJECTS): {"class_id": _RANDOM, "code": "ZZ", "name": "Synthetic subject"},
    ("POST", DEFAULTS): {},
    ("PATCH", SUBJECT): {"max_marks": "90"},
    ("PUT", SECTION_ALLOCATIONS): {"allocations": []},
    ("POST", PREVIEW): {"class_id": _RANDOM, "subject_text": "Maths", "subject_id": _RANDOM},
    ("POST", MAPPING): {
        "class_id": _RANDOM,
        "subject_text": "Maths",
        "subject_id": _RANDOM,
        "expected_papers": 1,
    },
}
# subject.allocate and exam.manage are not owner permissions (docs/07 §6.2).
BOLA_PRINCIPAL = (
    ("GET", SECTION_ALLOCATIONS),
    ("PUT", SECTION_ALLOCATIONS),
    ("GET", MAPPING),
    ("POST", PREVIEW),
    ("POST", MAPPING),
)


def _year(w: Any, suffix: str = "") -> str:
    return f"/api/v1/academic-years/{w.a.ids['year']}{suffix}"


def _mapping_body(w: Any, **extra: Any) -> dict[str, Any]:
    return {
        "class_id": str(w.a.ids["class_x"]),
        "subject_text": "Synthetic free text",
        "subject_id": str(world_subject(w)),
        **extra,
    }


def matrix_specs() -> dict[tuple[str, str], Builder]:
    """One builder per route (school A)."""
    return {
        ("GET", YEAR_SUBJECTS): lambda w, r, a: (_year(w, "/subjects"), None, {}),
        ("POST", YEAR_SUBJECTS): lambda w, r, a: (
            _year(w, "/subjects"),
            {
                "class_id": str(w.a.ids["class_x"]),
                "code": f"Z{uuid.uuid4().hex[:6].upper()}",
                "name": f"Synthetic subject {uuid.uuid4().hex[:8]}",
            },
            {},
        ),
        # Class X only: class IX keeps no catalogue (free-text marks of other suites).
        ("POST", DEFAULTS): lambda w, r, a: (
            _year(w, "/subjects/defaults"),
            {"class_ids": [str(w.a.ids["class_x"])], "board": "BSEAP"},
            {},
        ),
        ("PATCH", SUBJECT): lambda w, r, a: (
            f"/api/v1/subjects/{world_other_subject(w)}",
            {"max_marks": "100"},
            {},
        ),
        ("GET", TEACHERS): lambda w, r, a: (TEACHERS, None, {}),
        ("GET", MINE): lambda w, r, a: (MINE, None, {}),
        ("GET", SECTION_ALLOCATIONS): lambda w, r, a: (
            f"/api/v1/sections/{w.a.ids['section_10a']}/subject-allocations",
            None,
            {},
        ),
        # 9C: an empty list each time (10A keeps the teacher's allocation for the marks specs).
        ("PUT", SECTION_ALLOCATIONS): lambda w, r, a: (
            f"/api/v1/sections/{w.a.ids['section_9c']}/subject-allocations",
            {"allocations": []},
            {},
        ),
        ("GET", MAPPING): lambda w, r, a: (_year(w, "/subject-mapping"), None, {}),
        ("POST", PREVIEW): lambda w, r, a: (
            _year(w, "/subject-mapping/preview"),
            _mapping_body(w),
            {},
        ),
        ("POST", MAPPING): lambda w, r, a: (
            _year(w, "/subject-mapping"),
            _mapping_body(w, expected_papers=1),
            {},
        ),
    }


MATRIX_CREATES = frozenset({YEAR_SUBJECTS})
# Guard passed; there is no free-text paper with that subject to map.
MATRIX_STATUS: dict[tuple[str, str], int] = {("POST", MAPPING): 409}
