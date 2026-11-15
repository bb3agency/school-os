"""Test support for holistic progress cards (FT-05; ADR-0066; FR-HPC-001..FR-HPC-040).
Synthetic data only (invariant 11).

- :func:`hpc_school`: a school of its own built by ``tests/insights/support.insights_school``
  (class IX: 9A with a1, a2 and its class teacher ``ct``; 9C with c1 and ``ct9c``; an exam
  coordinator ``exam``; a subject teacher ``teacher``), with the HPC switch on.
- the request builders the security suites (authz matrix, BOLA) load for the shared world:
  school A gets ``parakh-preparatory`` for class IX, one pending batch for 9A (term 1, approved
  by the matrix's approve request and put back each call) and one approved batch for 9C whose
  card's PDF is not stored yet. Entries in the matrix are written for term 2.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import importlib.util
import json
import sys
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

from sqlalchemy import Engine, text

from app.authz.context import Scopes, UserContext
from app.core.db import tenant_session
from app.hpc import service
from app.hpc.models import HpcBatch, HpcCard
from app.hpc.schemas import HpcCardContent, HpcClassFormatWrite

TESTS = Path(__file__).resolve().parents[1]
FORMAT = "parakh-preparatory"
DOMAIN = "mathematics"

Request = tuple[str, dict[str, Any] | None, dict[str, str]]
Builder = Callable[[Any, str, Engine], Request]


def _sw() -> Any:
    """tests/students/student_world.py, as the security suites load it (one module instance)."""
    import importlib.util
    import sys
    from pathlib import Path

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


def _load(name: str, path: Path) -> ModuleType:
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def insights_support() -> ModuleType:
    return _load("sos_test_insights_support", TESTS / "insights" / "support.py")


# --- the switch ----------------------------------------------------------------------------------


def set_enabled(admin: Engine, tenant_id: uuid.UUID, on: bool) -> None:
    """The school switch ``hpc_enabled`` (written directly; the settings route is tested in
    tenancy)."""
    with admin.begin() as c:
        c.execute(
            text(
                "UPDATE core.tenants SET settings = settings || "
                "jsonb_build_object('hpc_enabled', CAST(:on AS boolean)) WHERE id = :t"
            ),
            {"on": on, "t": tenant_id},
        )


@contextlib.contextmanager
def switched_on(admin: Engine, tenant_id: uuid.UUID) -> Iterator[None]:
    """HPC on for one request (security suites share school A with other modules)."""
    set_enabled(admin, tenant_id, True)
    try:
        yield
    finally:
        set_enabled(admin, tenant_id, False)


def is_hpc_path(path: str) -> bool:
    return "/hpc" in path


# --- own school ----------------------------------------------------------------------------------


def hpc_school(admin: Engine) -> Any:
    s = insights_support().insights_school(admin)
    set_enabled(admin, s.tenant_id, True)
    return s


def setup_ctx(tenant_id: uuid.UUID, person: Any) -> UserContext:
    """Set-up only: school-wide HPC permissions as the given member."""
    return UserContext(
        user_id=person.user_id,
        tenant_id=tenant_id,
        membership_id=person.membership_id,
        roles=frozenset({"principal"}),
        permissions=frozenset({*service.ALL_PERMISSIONS, "student.read_basic", "attendance.read"}),
        scopes=Scopes(school=True),
        mfa=True,
        auth_time=None,
    )


def set_format(school: Any, class_key: str = "class_ix", key: str = FORMAT) -> None:
    actor = setup_ctx(school.tenant_id, school.people["owner"])
    with tenant_session(school.tenant_id, actor.user_id) as db:
        service.set_class_format(
            db,
            actor,
            school.ids["year"],
            school.ids[class_key],
            HpcClassFormatWrite(format_key=key),
            expected_version=None,
        )


def content(roll: str = "1") -> dict[str, Any]:
    return HpcCardContent(
        school_name="Synthetic School",
        school_address="",
        school_affiliation="",
        title="Holistic progress card",
        stage="preparatory",
        format_key=FORMAT,
        format_version=1,
        verified=False,
        term="T1",
        term_name="Term 1",
        year_label="2026-27",
        class_label="Class IX A",
        student_name="Synthetica Matrix",
        admission_no="SYN-M1",
        roll_no=roll,
        attendance=None,
        parts=[],
        generated_on=dt.date(2026, 10, 1),
        generation=1,
    ).model_dump(mode="json")


def batch(
    school: Any, section_key: str, student_id: uuid.UUID, *, approved: bool, term: str = "T1"
) -> tuple[uuid.UUID, uuid.UUID]:
    """A batch for ``section_key`` with one card, written as the generation writes it."""
    owner = school.people["owner"]
    batch_id, card_id = uuid.uuid4(), uuid.uuid4()
    data = content()
    digest = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).digest()
    now = dt.datetime.now(dt.UTC)
    with tenant_session(school.tenant_id, owner.user_id) as db:
        db.add(
            HpcBatch(
                id=batch_id,
                tenant_id=school.tenant_id,
                academic_year_id=school.ids["year"],
                section_id=school.ids[section_key],
                term=term,
                format_key=FORMAT,
                format_version=1,
                status="approved" if approved else "pending_approval",
                generation=1,
                generated_by=owner.user_id,
                approved_by=owner.user_id if approved else None,
                approved_at=now if approved else None,
            )
        )
        db.flush()
        db.add(
            HpcCard(
                id=card_id,
                tenant_id=school.tenant_id,
                batch_id=batch_id,
                student_id=student_id,
                generation=1,
                content=data,
                content_sha256=digest,
                pdf_status="none",
            )
        )
    return batch_id, card_id


# --- shared world (security suites) --------------------------------------------------------------

FORMATS = "/api/v1/hpc/formats"
YEAR_FORMATS = "/api/v1/academic-years/{year_id}/hpc-formats"
CLASS_FORMAT = "/api/v1/academic-years/{year_id}/classes/{class_id}/hpc-format"
ENTRIES = "/api/v1/sections/{section_id}/hpc/entries"
PROGRESS = "/api/v1/sections/{section_id}/hpc/progress"
GENERATE = "/api/v1/sections/{section_id}/hpc-cards"
BATCHES = "/api/v1/hpc-batches"
BATCH = "/api/v1/hpc-batches/{hpc_batch_id}"
APPROVE = f"{BATCH}/approve"
BATCH_PRINT = f"{BATCH}/print"
CARD_PRINT = "/api/v1/hpc-cards/{hpc_card_id}/print"
DOWNLOAD = "/api/v1/hpc-cards/{hpc_card_id}/download-url"
RENDER = "/api/v1/hpc-cards/{hpc_card_id}/render"


def world_format(w: Any) -> None:
    """Class IX of school A follows ``parakh-preparatory`` (nothing else changes)."""
    if "hpc_format" in w.a.ids:
        return
    set_format(w.a)
    w.a.ids["hpc_format"] = w.a.ids["class_ix"]


def world_pending_batch(w: Any, student_id: uuid.UUID) -> uuid.UUID:
    if "hpc_batch" not in w.a.ids:
        world_format(w)
        w.a.ids["hpc_batch"], w.a.ids["hpc_card"] = batch(
            w.a, "section_9a", student_id, approved=False
        )
    value: uuid.UUID = w.a.ids["hpc_batch"]
    return value


def world_card(w: Any, student_id: uuid.UUID) -> uuid.UUID:
    world_pending_batch(w, student_id)
    value: uuid.UUID = w.a.ids["hpc_card"]
    return value


def world_approved_card(w: Any, student_id: uuid.UUID) -> uuid.UUID:
    """A card of an approved 9C batch whose PDF is not stored (render: 200)."""
    if "hpc_approved_card" not in w.a.ids:
        world_format(w)
        _, w.a.ids["hpc_approved_card"] = batch(w.a, "section_9c", student_id, approved=True)
    value: uuid.UUID = w.a.ids["hpc_approved_card"]
    return value


def _reset_pending(admin: Engine, batch_id: uuid.UUID) -> None:
    with admin.begin() as c:
        c.execute(
            text(
                "UPDATE sis.hpc_batches SET status = 'pending_approval', "
                "approved_by = NULL, approved_at = NULL WHERE id = :b"
            ),
            {"b": batch_id},
        )


def b_card(w: Any, student_id: uuid.UUID) -> uuid.UUID:
    if "hpc_card" not in w.b.ids:
        w.b.ids["hpc_batch"], w.b.ids["hpc_card"] = batch(
            w.b, "section_9a", student_id, approved=True
        )
    value: uuid.UUID = w.b.ids["hpc_card"]
    return value


def b_batch(w: Any, student_id: uuid.UUID) -> uuid.UUID:
    b_card(w, student_id)
    value: uuid.UUID = w.b.ids["hpc_batch"]
    return value


BOLA_BODIES: dict[tuple[str, str], dict[str, Any] | None] = {
    ("PUT", CLASS_FORMAT): {"format_key": FORMAT},
    ("PUT", ENTRIES): {
        "term": "T2",
        "part": "teacher",
        "domain": DOMAIN,
        "entries": [{"student_id": str(uuid.UUID(int=7)), "item_key": "numbers", "level": 2}],
    },
    ("POST", GENERATE): {"term": "T1"},
    ("POST", APPROVE): None,
    ("POST", RENDER): None,
}
BOLA_QUERY: dict[tuple[str, str], dict[str, str]] = {
    ("GET", ENTRIES): {"term": "T1", "part": "teacher", "domain": DOMAIN},
    ("GET", PROGRESS): {"term": "T1"},
}
# Not owner permissions: probe as the principal; entries are written by the class teacher.
BOLA_ACTOR: dict[tuple[str, str], str] = {
    **dict.fromkeys(
        (
            ("PUT", CLASS_FORMAT),
            ("GET", YEAR_FORMATS),
            ("GET", ENTRIES),
            ("GET", PROGRESS),
            ("POST", GENERATE),
            ("GET", BATCH),
            ("POST", APPROVE),
            ("GET", BATCH_PRINT),
            ("GET", CARD_PRINT),
            ("GET", DOWNLOAD),
            ("POST", RENDER),
        ),
        "principal",
    ),
    ("PUT", ENTRIES): "class_teacher",
}


def matrix_specs(student: Callable[[Any], uuid.UUID]) -> dict[tuple[str, str], Builder]:
    """One builder per route (school A). ``student`` gives a 9A student of school A."""

    def section(w: Any, suffix: str, key: str = "section_9a") -> str:
        world_format(w)
        return f"/api/v1/sections/{w.a.ids[key]}{suffix}"

    def approve(w: Any, r: str, a: Engine) -> Request:
        found = world_pending_batch(w, student(w))
        _reset_pending(a, found)
        return (f"/api/v1/hpc-batches/{found}/approve", None, {})

    return {
        ("GET", FORMATS): lambda w, r, a: (FORMATS, None, {}),
        ("GET", YEAR_FORMATS): lambda w, r, a: (
            f"/api/v1/academic-years/{w.a.ids['year']}/hpc-formats",
            None,
            {},
        ),
        ("PUT", CLASS_FORMAT): lambda w, r, a: (
            f"/api/v1/academic-years/{w.a.ids['year']}/classes/{w.a.ids['class_x']}/hpc-format",
            {"format_key": "parakh-middle"},
            {},
        ),
        ("GET", ENTRIES): lambda w, r, a: (
            section(w, f"/hpc/entries?term=T1&part=teacher&domain={DOMAIN}"),
            None,
            {},
        ),
        ("PUT", ENTRIES): lambda w, r, a: (
            section(w, "/hpc/entries"),
            {
                "term": "T2",
                "part": "teacher",
                "domain": DOMAIN,
                "entries": [{"student_id": str(student(w)), "item_key": "numbers", "level": 3}],
            },
            {},
        ),
        ("GET", PROGRESS): lambda w, r, a: (section(w, "/hpc/progress?term=T1"), None, {}),
        # The small section 9P (one student): the shared 9A may pass the 120-student batch limit.
        ("POST", GENERATE): lambda w, r, a: (
            (_sw().small_section(w, a), section(w, "/hpc-cards", "section_9p"))[1],
            {"term": "T2"},
            {"Idempotency-Key": uuid.uuid4().hex},
        ),
        ("GET", BATCHES): lambda w, r, a: (BATCHES, None, {}),
        ("GET", BATCH): lambda w, r, a: (
            f"/api/v1/hpc-batches/{world_pending_batch(w, student(w))}",
            None,
            {},
        ),
        ("POST", APPROVE): approve,
        ("GET", BATCH_PRINT): lambda w, r, a: (
            f"/api/v1/hpc-batches/{world_pending_batch(w, student(w))}/print",
            None,
            {},
        ),
        ("GET", CARD_PRINT): lambda w, r, a: (
            f"/api/v1/hpc-cards/{world_card(w, student(w))}/print",
            None,
            {},
        ),
        ("GET", DOWNLOAD): lambda w, r, a: (
            f"/api/v1/hpc-cards/{world_card(w, student(w))}/download-url",
            None,
            {},
        ),
        ("POST", RENDER): lambda w, r, a: (
            f"/api/v1/hpc-cards/{world_approved_card(w, student(w))}/render",
            None,
            {},
        ),
    }


# Guard passed; the service refuses: the PDF is not stored yet (download).
MATRIX_STATUS: dict[tuple[str, str], int] = {("GET", DOWNLOAD): 409}
