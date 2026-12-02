"""Exam schedule and seating routes in the cross-module security suites (wave F10; ADR-0074;
FR-EXM-001; SEC-001, SEC-003, SEC-015).

Loaded by ``tests/security/test_authz_matrix.py`` (one request per route for every system role)
and ``tests/security/test_bola.py`` (school B's ids answer 404 to school A). Synthetic data only
(invariant 11).

School A's world gets one exam with a paper of class X in two sessions of one day, a large room,
a draft plan for the afternoon (seat moves, duties, remaking) and a locked plan for the morning
(door lists). Unlocking acts on a fresh exam and locked plan per call. Hall tickets use a section
each role reaches: 9A for the class teacher, 10A for the teacher (class X), the small section 9P
for school-wide roles (per-section limits; ``student_world.small_section``).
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

from app.academics import exam_schedule as exams
from app.academics.exam_schemas import ScheduleEntryIn, ScheduleWrite, SeatingPlanCreate
from app.core.db import tenant_session
from app.exports import hall_tickets

Request = tuple[str, dict[str, Any] | None, dict[str, str]]

# A Monday about seven weeks before the synthetic year ends.
DAY: dt.date = sys.modules["sos_test_api_world"].YEAR_ENDS - dt.timedelta(days=45)
DAY -= dt.timedelta(days=DAY.weekday())
SCHEDULE = "/api/v1/exams/{exam_id}/schedule"
PLANS = "/api/v1/exams/{exam_id}/seating-plans"
ROOMS = "/api/v1/exam-rooms"
ROOM = "/api/v1/exam-rooms/{room_id}"
PLAN = "/api/v1/seating-plans/{seating_plan_id}"
TICKETS = "/api/v1/exams/{exam_id}/sections/{section_id}/hall-tickets"
FILE = "/api/v1/hall-ticket-files/{export_id}"
CHART = "/api/v1/exams/{exam_id}/duty-chart/print"
PEOPLE = "/api/v1/exam-invigilators"
MINE = "/api/v1/invigilation-duties/mine"


def _load(name: str, path: Path) -> ModuleType:
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def _insights() -> ModuleType:
    return _load(
        "sos_test_insights_support", Path(__file__).resolve().parents[1] / "insights" / "support.py"
    )


def _sw() -> ModuleType:
    return _load(
        "sos_test_student_world",
        Path(__file__).resolve().parents[1] / "students" / "student_world.py",
    )


def _principal(school: Any) -> Any:
    return _insights().ctx(school, "principal", school.people["owner"])


def _subject(admin: Engine, school: Any, class_key: str, n: int = 1) -> uuid.UUID:
    key = f"f10_subject_{class_key}_{n}"
    if key not in school.ids:
        sid = uuid.uuid4()
        with admin.begin() as c:
            c.execute(
                text(
                    "INSERT INTO sis.subjects (id, tenant_id, academic_year_id, class_id, code, "
                    "name, created_by, updated_by) VALUES (:i, :t, :y, :c, :code, :name, "
                    ":u, :u)"
                ),
                {
                    "i": sid,
                    "t": school.tenant_id,
                    "y": school.ids["year"],
                    "c": school.ids[class_key],
                    "code": f"F10-EXM{n}",
                    "name": f"F10 Synthetic Paper {n}",
                    "u": school.people["owner"].user_id,
                },
            )
        school.ids[key] = sid
    value: uuid.UUID = school.ids[key]
    return value


def _room(admin: Engine, school: Any, *, rows: int = 40, cols: int = 12, per: int = 3) -> uuid.UUID:
    rid = uuid.uuid4()
    with admin.begin() as c:
        c.execute(
            text(
                "INSERT INTO sis.exam_rooms (id, tenant_id, name, bench_rows, bench_columns, "
                "seats_per_bench, created_by, updated_by) VALUES (:i, :t, :n, :r, :c, :p, :u, :u)"
            ),
            {
                "i": rid,
                "t": school.tenant_id,
                "n": f"Synthetic matrix room {rid.hex[:8]}",
                "r": rows,
                "c": cols,
                "p": per,
                "u": school.people["owner"].user_id,
            },
        )
    return rid


def _exam_with_plans(admin: Engine, school: Any, *, lock_fn: bool) -> dict[str, uuid.UUID]:
    """A fresh exam with a class X paper in both sessions of DAY and a plan for each; the
    morning plan locked when ``lock_fn``."""
    subjects = {
        "FN": _subject(admin, school, "class_x", 1),
        "AN": _subject(admin, school, "class_x", 2),
    }
    room = _room(admin, school)
    actor = _principal(school)
    with tenant_session(school.tenant_id, actor.user_id) as db:
        from app.academics import service as academics
        from app.academics.schemas import ExamCreate

        exam = academics.create_exam(
            db, actor, ExamCreate(name=f"Synthetic F10 {uuid.uuid4().hex[:8]}", held_on=DAY)
        ).id
        exams.save_schedule(
            db,
            actor,
            exam,
            ScheduleWrite(
                entries=[
                    ScheduleEntryIn(
                        class_id=school.ids["class_x"],
                        subject_id=subjects[s],
                        sits_on=DAY,
                        session=s,
                    )
                    for s in ("FN", "AN")
                ]
            ),
        )
        ids: dict[str, uuid.UUID] = {"exam": exam, "room": room}
        for s in ("FN", "AN"):
            plan = exams.create_plan(
                db, actor, exam, SeatingPlanCreate(sits_on=DAY, session=s, room_ids=[room])
            )
            ids[s] = plan.id
            if s == "FN" and lock_fn:
                exams.lock_plan(db, actor, plan.id, expected_version=plan.version)
    return ids


def world_exam(w: Any, admin: Engine) -> dict[str, uuid.UUID]:
    if "f10_exam" not in w.a.ids:
        _sw().ensure_students(w)
        w.a.ids["f10_exam"] = _exam_with_plans(admin, w.a, lock_fn=True)
    value: dict[str, uuid.UUID] = w.a.ids["f10_exam"]
    return value


def _version(admin: Engine, table: str, row_id: uuid.UUID) -> int:
    with admin.connect() as c:
        value: int = c.execute(
            text(f"SELECT version FROM {table} WHERE id = :i"),
            {"i": row_id},
        ).scalar_one()
    return value


def _section_for(w: Any, admin: Engine, role: str) -> uuid.UUID:
    if role == "class_teacher":
        value: uuid.UUID = w.a.ids["section_9a"]
        return value
    if role == "teacher":
        value = w.a.ids["section_10a"]
        return value
    return _sw().small_section(w, admin)[0]  # type: ignore[no-any-return]


def _ticket_file(w: Any, admin: Engine, role: str) -> uuid.UUID:
    section = _section_for(w, admin, role)
    key = f"f10_ticket_file_{section}"
    if key not in w.a.ids:
        ids = world_exam(w, admin)
        actor = _principal(w.a)
        with tenant_session(w.a.tenant_id, actor.user_id) as db:
            out = hall_tickets.request_pdf(db, actor, ids["exam"], section)
        w.a.ids[key] = out.export_id
    value: uuid.UUID = w.a.ids[key]
    return value


def matrix_specs() -> dict[tuple[str, str], Any]:
    """One builder per route (school A)."""

    def exam_path(template: str) -> Any:
        def build(w: Any, r: str, a: Engine) -> Request:
            return template.replace("{exam_id}", str(world_exam(w, a)["exam"])), None, {}

        return build

    def save_schedule(w: Any, r: str, a: Engine) -> Request:
        exam = world_exam(w, a)["exam"]
        with a.connect() as c:
            rows = c.execute(
                text(
                    "SELECT id, version, class_id, subject_id, sits_on, session FROM "
                    "sis.exam_schedule_entries WHERE exam_id = :e"
                ),
                {"e": exam},
            ).all()
        entries = [
            {
                "id": str(x.id),
                "expected_version": x.version,
                "class_id": str(x.class_id),
                "subject_id": str(x.subject_id),
                "sits_on": x.sits_on.isoformat(),
                "session": x.session,
            }
            for x in rows
        ]
        return SCHEDULE.replace("{exam_id}", str(exam)), {"entries": entries}, {}

    def create_room(w: Any, r: str, a: Engine) -> Request:
        body = {
            "name": f"Synthetic room {uuid.uuid4().hex[:8]}",
            "bench_rows": 2,
            "bench_columns": 2,
            "seats_per_bench": 2,
        }
        return ROOMS, body, {"Idempotency-Key": uuid.uuid4().hex}

    def update_room(w: Any, r: str, a: Engine) -> Request:
        rid = _room(a, w.a, rows=2, cols=2, per=1)
        body = {
            "name": f"Synthetic room {uuid.uuid4().hex[:8]}",
            "bench_rows": 2,
            "bench_columns": 3,
            "seats_per_bench": 1,
            "active": True,
        }
        return ROOM.replace("{room_id}", str(rid)), body, {"If-Match": 'W/"1"'}

    def create_plan(w: Any, r: str, a: Engine) -> Request:
        ids = world_exam(w, a)
        body = {"sits_on": DAY.isoformat(), "session": "AN", "room_ids": [str(ids["room"])]}
        return PLANS.replace("{exam_id}", str(ids["exam"])), body, {}

    def plan_path(key: str, suffix: str = "", body: Any = None, *, if_match: bool) -> Any:
        def build(w: Any, r: str, a: Engine) -> Request:
            ids = world_exam(w, a)
            plan = ids[key]
            headers = (
                {"If-Match": f'W/"{_version(a, "sis.seating_plans", plan)}"'} if if_match else {}
            )
            payload = body(w, a, ids) if callable(body) else body
            return PLAN.replace("{seating_plan_id}", str(plan)) + suffix, payload, headers

        return build

    def move_body(w: Any, a: Engine, ids: dict[str, uuid.UUID]) -> dict[str, Any]:
        with a.connect() as c:
            student: uuid.UUID = c.execute(
                text("SELECT student_id FROM sis.seat_assignments WHERE plan_id = :p LIMIT 1"),
                {"p": ids["AN"]},
            ).scalar_one()
        return {
            "student_id": str(student),
            "room_id": str(ids["room"]),
            "bench_row": 40,
            "bench_column": 12,
            "bench_seat": 3,
        }

    def unlock(w: Any, r: str, a: Engine) -> Request:
        ids = _exam_with_plans(a, w.a, lock_fn=True)
        plan = ids["FN"]
        return (
            PLAN.replace("{seating_plan_id}", str(plan)) + "/unlock",
            {"reason": "Synthetic matrix unlock reason"},
            {"If-Match": f'W/"{_version(a, "sis.seating_plans", plan)}"'},
        )

    def tickets(suffix: str) -> Any:
        def build(w: Any, r: str, a: Engine) -> Request:
            exam = world_exam(w, a)["exam"]
            path = TICKETS.replace("{exam_id}", str(exam)).replace(
                "{section_id}", str(_section_for(w, a, r))
            )
            headers = {"Idempotency-Key": uuid.uuid4().hex} if suffix == "/pdf" else {}
            return path + suffix, None, headers

        return build

    def ticket_file(suffix: str) -> Any:
        def build(w: Any, r: str, a: Engine) -> Request:
            return FILE.replace("{export_id}", str(_ticket_file(w, a, r))) + suffix, None, {}

        return build

    return {
        ("GET", SCHEDULE): exam_path(SCHEDULE),
        ("PUT", SCHEDULE): save_schedule,
        ("GET", ROOMS): lambda w, r, a: (ROOMS, None, {}),
        ("POST", ROOMS): create_room,
        ("PUT", ROOM): update_room,
        ("POST", PLANS): create_plan,
        ("GET", PLAN): plan_path("AN", if_match=False),
        ("POST", f"{PLAN}/seat-moves"): plan_path("AN", "/seat-moves", move_body, if_match=True),
        ("POST", f"{PLAN}/lock"): plan_path("FN", "/lock", if_match=True),
        ("POST", f"{PLAN}/unlock"): unlock,
        ("PUT", f"{PLAN}/invigilators"): plan_path(
            "AN", "/invigilators", {"rooms": []}, if_match=True
        ),
        ("GET", f"{PLAN}/door-lists/print"): plan_path("FN", "/door-lists/print", if_match=False),
        ("GET", CHART): exam_path(CHART),
        ("GET", PEOPLE): lambda w, r, a: (PEOPLE, None, {}),
        ("GET", MINE): lambda w, r, a: (MINE, None, {}),
        ("GET", f"{TICKETS}/print"): tickets("/print"),
        ("POST", f"{TICKETS}/pdf"): tickets("/pdf"),
        ("GET", FILE): ticket_file(""),
        ("GET", f"{FILE}/download-url"): ticket_file("/download-url"),
    }


# Guard passed; the service answers: rooms and plans are made (201), the PDF is queued (202)
# and is not made yet in tests (409 export_not_ready).
MATRIX_STATUS: dict[tuple[str, str], int] = {
    ("POST", ROOMS): 201,
    ("POST", PLANS): 201,
    ("POST", f"{TICKETS}/pdf"): 202,
    ("GET", f"{FILE}/download-url"): 409,
}

_ANY_ID = str(uuid.UUID(int=7))
BOLA_BODIES: dict[tuple[str, str], dict[str, Any] | None] = {
    ("PUT", SCHEDULE): {"entries": []},
    ("PUT", ROOM): {
        "name": "Synthetic B room",
        "bench_rows": 1,
        "bench_columns": 1,
        "seats_per_bench": 1,
        "active": True,
    },
    ("POST", PLANS): {"sits_on": DAY.isoformat(), "session": "FN", "room_ids": [_ANY_ID]},
    ("POST", f"{PLAN}/seat-moves"): {
        "student_id": _ANY_ID,
        "room_id": _ANY_ID,
        "bench_row": 1,
        "bench_column": 1,
        "bench_seat": 1,
    },
    ("POST", f"{PLAN}/unlock"): {"reason": "Synthetic BOLA unlock reason"},
    ("PUT", f"{PLAN}/invigilators"): {"rooms": []},
    ("POST", f"{PLAN}/lock"): None,
    ("POST", f"{TICKETS}/pdf"): None,
}
# Not owner permissions (docs/07 §6.2): probe as the principal.
BOLA_ACTOR: dict[tuple[str, str], str] = dict.fromkeys(
    (
        ("GET", SCHEDULE),
        ("PUT", SCHEDULE),
        ("PUT", ROOM),
        ("POST", PLANS),
        ("GET", PLAN),
        ("POST", f"{PLAN}/seat-moves"),
        ("POST", f"{PLAN}/lock"),
        ("POST", f"{PLAN}/unlock"),
        ("PUT", f"{PLAN}/invigilators"),
        ("GET", f"{PLAN}/door-lists/print"),
        ("GET", CHART),
        ("GET", f"{TICKETS}/print"),
        ("POST", f"{TICKETS}/pdf"),
        ("GET", FILE),
        ("GET", f"{FILE}/download-url"),
    ),
    "principal",
)


def b_room(admin: Engine, w: Any) -> uuid.UUID:
    if "f10_room" not in w.b.ids:
        w.b.ids["f10_room"] = _room(admin, w.b, rows=1, cols=1, per=1)
    value: uuid.UUID = w.b.ids["f10_room"]
    return value


def b_plan(admin: Engine, w: Any, exam_id: uuid.UUID) -> uuid.UUID:
    """A draft plan row of school B (no seats needed: school A's callers get 404)."""
    if "f10_plan" not in w.b.ids:
        pid = uuid.uuid4()
        with admin.begin() as c:
            c.execute(
                text(
                    "INSERT INTO sis.seating_plans (id, tenant_id, exam_id, sits_on, session, "
                    "algorithm, created_by, updated_by) VALUES (:i, :t, :e, :d, 'FN', "
                    "'interleave-v1', :u, :u)"
                ),
                {
                    "i": pid,
                    "t": w.b.tenant_id,
                    "e": exam_id,
                    "d": DAY,
                    "u": w.b.people["owner"].user_id,
                },
            )
        w.b.ids["f10_plan"] = pid
    value: uuid.UUID = w.b.ids["f10_plan"]
    return value
