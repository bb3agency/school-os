"""Assessment scheme, results and report-card routes in the cross-module security suites (FT-03,
FT-04; lead decision D89; FR-MRK-041..FR-MRK-050, FR-RC-001..FR-RC-025).

Loaded by tests/security/test_authz_matrix.py (one request per route for every system role) and
tests/security/test_bola.py (school B's ids answer 404 to school A). Synthetic data only
(invariant 11).

School A's world gets the ``bseap-cce`` scheme for class IX (no exam carries a scheme type, so
other suites' marks and results are unchanged), one pending batch for 9A (term 1, approved by
the matrix's approve request and put back each call) and one approved batch for 9C (term 1)
whose card's PDF is not stored yet. Remarks in the matrix are written for term 2, so the
approved term-1 batch never blocks them.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import uuid
from collections.abc import Callable
from typing import Any

from sqlalchemy import Engine, text

from app.academics import scheme_service as schemes
from app.academics import service as academics
from app.academics.models import ReportCard, ReportCardBatch
from app.academics.report_card_schemas import ClassSchemeWrite, ReportCardContent
from app.academics.schemas import ExamCreate
from app.authz.context import Scopes, UserContext
from app.core.db import tenant_session

Request = tuple[str, dict[str, Any] | None, dict[str, str]]
Builder = Callable[[Any, str, Engine], Request]

SCHEMES = "/api/v1/assessment-schemes"
YEAR_SCHEMES = "/api/v1/academic-years/{year_id}/assessment-schemes"
CLASS_SCHEME = "/api/v1/academic-years/{year_id}/classes/{class_id}/assessment-scheme"
EXAM_ASSESSMENT = "/api/v1/exams/{exam_id}/assessment"
RESULTS = "/api/v1/sections/{section_id}/results"
SETTINGS = "/api/v1/report-cards/settings"
REMARKS = "/api/v1/sections/{section_id}/report-card-remarks"
DRAFTS = f"{REMARKS}/drafts"  # ADR-0065 remark drafts (FR-RC-031..FR-RC-050)
READINESS = "/api/v1/sections/{section_id}/report-cards/readiness"
GENERATE = "/api/v1/sections/{section_id}/report-cards"
BATCHES = "/api/v1/report-card-batches"
BATCH = "/api/v1/report-card-batches/{batch_id}"
APPROVE = f"{BATCH}/approve"
BATCH_PRINT = f"{BATCH}/print"
CARD_PRINT = "/api/v1/report-cards/{card_id}/print"
DOWNLOAD = "/api/v1/report-cards/{card_id}/download-url"
RENDER = "/api/v1/report-cards/{card_id}/render"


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


def _setup_ctx(tenant_id: uuid.UUID, person: Any) -> UserContext:
    """Set-up only: school-wide exam permissions as the given member."""
    return UserContext(
        user_id=person.user_id,
        tenant_id=tenant_id,
        membership_id=person.membership_id,
        roles=frozenset({"principal"}),
        permissions=frozenset({"exam.manage", "student.read_basic", "marks.read"}),
        scopes=Scopes(school=True),
        mfa=True,
        auth_time=None,
    )


def _content(roll: str = "1") -> dict[str, Any]:
    return ReportCardContent(
        template="cce",
        school_name="Synthetic School",
        school_address="",
        school_affiliation="",
        school_place="",
        title="Progress report card",
        period="T1",
        period_name="Term 1",
        year_label="2026-27",
        class_label="Class IX A",
        student_name="Synthetica Matrix",
        admission_no="SYN-M1",
        roll_no=roll,
        scheme_key="bseap-cce",
        scheme_name="AP State Board CCE (FA and SA)",
        scheme_version=1,
        columns=[],
        subjects=[],
        overall_percent=None,
        overall_grade=None,
        rank=None,
        rank_of=None,
        attendance=None,
        remark=None,
        grades=[],
        generated_on=dt.date(2026, 10, 1),
        generation=1,
    ).model_dump(mode="json")


def _batch(
    school: Any, section_key: str, student_id: uuid.UUID, *, approved: bool
) -> tuple[uuid.UUID, uuid.UUID]:
    """A batch for ``section_key`` (term 1) with one card, written as the generation writes it."""
    owner = school.people["owner"]
    batch_id, card_id = uuid.uuid4(), uuid.uuid4()
    content = _content()
    digest = hashlib.sha256(json.dumps(content, sort_keys=True).encode()).digest()
    now = dt.datetime.now(dt.UTC)
    with tenant_session(school.tenant_id, owner.user_id) as db:
        db.add(
            ReportCardBatch(
                id=batch_id,
                tenant_id=school.tenant_id,
                academic_year_id=school.ids["year"],
                section_id=school.ids[section_key],
                period="T1",
                scheme_key="bseap-cce",
                scheme_version=1,
                status="approved" if approved else "pending_approval",
                generation=1,
                print_rank=False,
                generated_by=owner.user_id,
                approved_by=owner.user_id if approved else None,
                approved_at=now if approved else None,
            )
        )
        db.flush()
        db.add(
            ReportCard(
                id=card_id,
                tenant_id=school.tenant_id,
                batch_id=batch_id,
                student_id=student_id,
                generation=1,
                content=content,
                content_sha256=digest,
                pdf_status="none",
            )
        )
    return batch_id, card_id


def world_scheme(w: Any) -> None:
    """Class IX of school A follows ``bseap-cce`` (no exam is tagged, nothing else changes)."""
    if "ft03_scheme" in w.a.ids:
        return
    actor = _setup_ctx(w.a.tenant_id, w.a.people["owner"])
    with tenant_session(w.a.tenant_id, actor.user_id) as db:
        schemes.set_class_scheme(
            db,
            actor,
            w.a.ids["year"],
            w.a.ids["class_ix"],
            ClassSchemeWrite(scheme_key="bseap-cce"),
            expected_version=None,
        )
    w.a.ids["ft03_scheme"] = w.a.ids["class_ix"]


def world_pending_batch(w: Any, student_id: uuid.UUID) -> uuid.UUID:
    if "ft04_batch" not in w.a.ids:
        world_scheme(w)
        w.a.ids["ft04_batch"], w.a.ids["ft04_card"] = _batch(
            w.a, "section_9a", student_id, approved=False
        )
    value: uuid.UUID = w.a.ids["ft04_batch"]
    return value


def world_card(w: Any, student_id: uuid.UUID) -> uuid.UUID:
    world_pending_batch(w, student_id)
    value: uuid.UUID = w.a.ids["ft04_card"]
    return value


def world_approved_card(w: Any, student_id: uuid.UUID) -> uuid.UUID:
    """A card of an approved 9C batch whose PDF is not stored (render: 200, download: 409)."""
    if "ft04_approved_card" not in w.a.ids:
        world_scheme(w)
        _, w.a.ids["ft04_approved_card"] = _batch(w.a, "section_9c", student_id, approved=True)
    value: uuid.UUID = w.a.ids["ft04_approved_card"]
    return value


def world_exam(w: Any) -> uuid.UUID:
    """An unlocked exam of school A whose scheme tag the matrix clears each call."""
    if "ft03_exam" not in w.a.ids:
        actor = _setup_ctx(w.a.tenant_id, w.a.people["owner"])
        day = min(academics.today_ist(), dt.date(2027, 3, 31))
        with tenant_session(w.a.tenant_id, actor.user_id) as db:
            out = academics.create_exam(
                db, actor, ExamCreate(name=f"Synthetic FT-03 {uuid.uuid4().hex[:6]}", held_on=day)
            )
        w.a.ids["ft03_exam"] = out.id
    value: uuid.UUID = w.a.ids["ft03_exam"]
    return value


def _reset_pending(admin: Engine, batch_id: uuid.UUID) -> None:
    with admin.begin() as c:
        c.execute(
            text(
                "UPDATE sis.report_card_batches SET status = 'pending_approval', "
                "approved_by = NULL, approved_at = NULL WHERE id = :b"
            ),
            {"b": batch_id},
        )


# --- school B (BOLA) ------------------------------------------------------------------------------


def b_card(w: Any, student_id: uuid.UUID) -> uuid.UUID:
    if "ft04_card" not in w.b.ids:
        w.b.ids["ft04_batch"], w.b.ids["ft04_card"] = _batch(
            w.b, "section_9a", student_id, approved=True
        )
    value: uuid.UUID = w.b.ids["ft04_card"]
    return value


def b_batch(w: Any, student_id: uuid.UUID) -> uuid.UUID:
    b_card(w, student_id)
    value: uuid.UUID = w.b.ids["ft04_batch"]
    return value


BOLA_BODIES: dict[tuple[str, str], dict[str, Any] | None] = {
    ("PUT", CLASS_SCHEME): {"scheme_key": "bseap-cce"},
    ("PUT", EXAM_ASSESSMENT): {"scheme_key": None, "exam_type": None},
    ("PUT", REMARKS): {
        "period": "T2",
        "entries": [{"student_id": str(uuid.UUID(int=7)), "remark": "Synthetic"}],
    },
    ("POST", GENERATE): {"period": "T1"},
    ("POST", DRAFTS): {"period": "T1"},
    ("POST", APPROVE): None,
    ("POST", RENDER): None,
}
BOLA_QUERY: dict[tuple[str, str], dict[str, str]] = {
    ("GET", REMARKS): {"period": "T1"},
    ("GET", READINESS): {"period": "T1"},
}
# Not owner permissions (docs/07 §6.2): probe as the principal; remarks as the class teacher.
BOLA_ACTOR: dict[tuple[str, str], str] = {
    **dict.fromkeys(
        (
            ("PUT", CLASS_SCHEME),
            ("PUT", EXAM_ASSESSMENT),
            ("GET", YEAR_SCHEMES),
            ("GET", RESULTS),
            ("GET", REMARKS),
            ("GET", READINESS),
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
    ("PUT", REMARKS): "class_teacher",
    ("POST", DRAFTS): "class_teacher",
}


def matrix_specs(student: Callable[[Any], uuid.UUID]) -> dict[tuple[str, str], Builder]:
    """One builder per route (school A). ``student`` gives a 9A student of school A."""

    def section(w: Any, key: str = "section_9a", suffix: str = "") -> str:
        world_scheme(w)
        return f"/api/v1/sections/{w.a.ids[key]}{suffix}"

    def approve(w: Any, r: str, a: Engine) -> Request:
        batch = world_pending_batch(w, student(w))
        _reset_pending(a, batch)
        return (f"/api/v1/report-card-batches/{batch}/approve", None, {})

    return {
        ("GET", SCHEMES): lambda w, r, a: (SCHEMES, None, {}),
        ("GET", YEAR_SCHEMES): lambda w, r, a: (
            f"/api/v1/academic-years/{w.a.ids['year']}/assessment-schemes",
            None,
            {},
        ),
        ("PUT", CLASS_SCHEME): lambda w, r, a: (
            f"/api/v1/academic-years/{w.a.ids['year']}/classes/{w.a.ids['class_x']}"
            "/assessment-scheme",
            {"scheme_key": "bseap-cce"},
            {},
        ),
        ("PUT", EXAM_ASSESSMENT): lambda w, r, a: (
            f"/api/v1/exams/{world_exam(w)}/assessment",
            {"scheme_key": None, "exam_type": None},
            {},
        ),
        ("GET", RESULTS): lambda w, r, a: (section(w, suffix="/results?period=T1"), None, {}),
        ("GET", SETTINGS): lambda w, r, a: (SETTINGS, None, {}),
        ("PUT", SETTINGS): lambda w, r, a: (SETTINGS, {"print_rank": False}, {}),
        ("GET", REMARKS): lambda w, r, a: (
            section(w, suffix="/report-card-remarks?period=T2"),
            None,
            {},
        ),
        ("PUT", REMARKS): lambda w, r, a: (
            section(w, suffix="/report-card-remarks"),
            {
                "period": "T2",
                "entries": [{"student_id": str(student(w)), "remark": "Synthetic remark."}],
            },
            {},
        ),
        # ADR-0065: school A keeps remark drafts off, so the guard passes and the service
        # answers 409 remark_drafts_off.
        ("POST", DRAFTS): lambda w, r, a: (
            section(w, suffix="/report-card-remarks/drafts"),
            {"period": "T2"},
            {},
        ),
        ("GET", READINESS): lambda w, r, a: (
            section(w, suffix="/report-cards/readiness?period=T1"),
            None,
            {},
        ),
        # The small section 9P (one student): the shared 9A may pass the 120-student batch limit.
        ("POST", GENERATE): lambda w, r, a: (
            (_sw().small_section(w, a), section(w, "section_9p", "/report-cards"))[1],
            {"period": "T2"},
            {"Idempotency-Key": uuid.uuid4().hex},
        ),
        ("GET", BATCHES): lambda w, r, a: (BATCHES, None, {}),
        ("GET", BATCH): lambda w, r, a: (
            f"/api/v1/report-card-batches/{world_pending_batch(w, student(w))}",
            None,
            {},
        ),
        ("POST", APPROVE): approve,
        ("GET", BATCH_PRINT): lambda w, r, a: (
            f"/api/v1/report-card-batches/{world_pending_batch(w, student(w))}/print",
            None,
            {},
        ),
        ("GET", CARD_PRINT): lambda w, r, a: (
            f"/api/v1/report-cards/{world_card(w, student(w))}/print",
            None,
            {},
        ),
        ("GET", DOWNLOAD): lambda w, r, a: (
            f"/api/v1/report-cards/{world_card(w, student(w))}/download-url",
            None,
            {},
        ),
        ("POST", RENDER): lambda w, r, a: (
            f"/api/v1/report-cards/{world_approved_card(w, student(w))}/render",
            None,
            {},
        ),
    }


# Guard passed; the service refuses: no exam of term 2 has marks (generate), the PDF is not
# stored yet (download).
# ADR-0065: remark drafts are off in school A (409 remark_drafts_off).
MATRIX_STATUS: dict[tuple[str, str], int] = {
    ("POST", GENERATE): 409,
    ("GET", DOWNLOAD): 409,
    ("POST", DRAFTS): 409,
}
