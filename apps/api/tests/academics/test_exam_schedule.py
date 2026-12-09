"""Internal exam schedule, rooms, seating plans, hall tickets and invigilation (wave F10;
ADR-0074; FR-EXM-001..FR-EXM-045; invariants 1, 3, 4, 5, 7).

A separate synthetic school from ``tests/insights/support.py`` (9A with a1, a2 and its class
teacher ``ct``; 9C with c1 and ``ct9c``; 10A with x1). Synthetic data only (invariant 11).
"""

from __future__ import annotations

import datetime as dt
import logging
import sys
import uuid
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.academics import calendar_service, subject_catalogue
from app.academics.schemas import CalendarEntryIn, CalendarPatternIn
from app.academics.subject_schemas import SubjectCreate, SubjectUpdate
from app.core.db import tenant_session

# One school's story told in order (each test goes on from the last): `make test-order` moves the
# module, not its tests.
pytestmark = [pytest.mark.db, pytest.mark.random_order(disabled=True)]

S = sys.modules["sos_test_insights_support"]
W = S.W

DAY = dt.date(2027, 2, 8)  # a Monday inside the synthetic 2026-27 year
HOLIDAY = dt.date(2027, 2, 9)
AFTER_YEAR: dt.date = W.FIXED_YEAR[1] + dt.timedelta(days=5)


@pytest.fixture(scope="module")
def xs(world: Any, admin_engine: Engine) -> Any:
    """A school of its own (rooms and subjects are school-wide) with English and Maths for
    classes IX and X, a calendar with a holiday, and one exam."""
    s = S.insights_school(admin_engine, W.FIXED_YEAR)
    actor = S.principal_ctx(s)
    with tenant_session(s.tenant_id, actor.user_id) as db:
        for key, klass in (("ix", "class_ix"), ("x", "class_x")):
            for code, name in (("ENG", "English"), ("MAT", "Mathematics")):
                out = subject_catalogue.add_subject(
                    db,
                    S.ctx(s, "owner"),
                    s.ids["year"],
                    SubjectCreate(class_id=s.ids[klass], code=code, name=name),
                )
                s.ids[f"{key}_{code.lower()}"] = out.id
        calendar_service.set_pattern(
            db, actor, s.ids["year"], CalendarPatternIn(weekly_off=[6], saturdays_off=[2])
        )
        calendar_service.add_entry(
            db,
            actor,
            s.ids["year"],
            CalendarEntryIn(
                kind="holiday", name="Synthetic Festival", starts_on=HOLIDAY, ends_on=HOLIDAY
            ),
        )
    s.ids["exam"] = S.exam(s, f"Synthetic Half-yearly {uuid.uuid4().hex[:4]}", DAY)
    return s


def _schedule(s: Any) -> str:
    return f"/api/v1/exams/{s.ids['exam']}/schedule"


def _entry(s: Any, klass: str, subject: str, day: dt.date, session: str = "FN") -> dict[str, Any]:
    return {
        "class_id": str(s.ids[klass]),
        "subject_id": str(s.ids[subject]),
        "sits_on": day.isoformat(),
        "session": session,
    }


def _save(api: Any, s: Any, entries: list[dict[str, Any]], who: str = "principal") -> Any:
    return api.call(s.people[who], "PUT", _schedule(s), json={"entries": entries})


def _room(api: Any, s: Any, rows: int = 2, cols: int = 2, per: int = 2) -> dict[str, Any]:
    res = api.call(
        s.people["principal"],
        "POST",
        "/api/v1/exam-rooms",
        json={
            "name": f"Synthetic Room {uuid.uuid4().hex[:6]}",
            "bench_rows": rows,
            "bench_columns": cols,
            "seats_per_bench": per,
        },
        headers={"Idempotency-Key": uuid.uuid4().hex},
    )
    assert res.status_code == 201, res.text
    out: dict[str, Any] = res.json()
    return out


def _base_schedule(api: Any, s: Any) -> dict[str, Any]:
    res = _save(
        api,
        s,
        [
            _entry(s, "class_ix", "ix_eng", DAY),
            _entry(s, "class_x", "x_eng", DAY),
            _entry(s, "class_ix", "ix_mat", DAY, "AN"),
        ],
    )
    assert res.status_code == 200, res.text
    out: dict[str, Any] = res.json()
    return out


def _plan(api: Any, s: Any, room_ids: list[str], day: dt.date = DAY, session: str = "FN") -> Any:
    return api.call(
        s.people["principal"],
        "POST",
        f"/api/v1/exams/{s.ids['exam']}/seating-plans",
        json={"sits_on": day.isoformat(), "session": session, "room_ids": room_ids},
    )


# --- schedule -------------------------------------------------------------------------------------


def test_FR_EXM_003_save_and_read_the_schedule_with_audit(
    xs: Any, api: Any, admin_engine: Engine
) -> None:
    out = _base_schedule(api, xs)
    assert len(out["entries"]) == 3
    fn = next(e for e in out["entries"] if e["session"] == "FN" and e["class_label"] == "Class IX")
    assert (fn["starts_at"], fn["ends_at"]) == ("09:30:00", "12:30:00")
    assert {(x["sits_on"], x["session"], x["classes"]) for x in out["sessions"]} == {
        (DAY.isoformat(), "FN", 2),
        (DAY.isoformat(), "AN", 1),
    }
    assert out["can_manage"] is True
    event = W.audit_events(admin_engine, xs.tenant_id, "exam.schedule.saved")[-1]
    assert event["summary"]["papers"] == 3


def test_FR_EXM_005_clash_and_holiday_are_warnings_not_refusals(xs: Any, api: Any) -> None:
    res = _save(
        api,
        xs,
        [
            _entry(xs, "class_ix", "ix_eng", DAY),
            _entry(xs, "class_ix", "ix_mat", DAY),
            _entry(xs, "class_x", "x_eng", HOLIDAY),
            _entry(xs, "class_x", "x_mat", AFTER_YEAR),
        ],
    )
    assert res.status_code == 200, res.text
    codes = {
        (e["class_label"], e["sits_on"]): {w["code"] for w in e["warnings"]}
        for e in res.json()["entries"]
    }
    assert codes[("Class IX", DAY.isoformat())] == {"clash"}
    assert codes[("Class X", HOLIDAY.isoformat())] == {"holiday"}
    assert codes[("Class X", AFTER_YEAR.isoformat())] == {"outside_year"}
    assert res.json()["warnings"] == 4
    _base_schedule(api, xs)


def test_FR_EXM_004_subject_must_be_in_the_class_catalogue(xs: Any, api: Any) -> None:
    res = _save(api, xs, [_entry(xs, "class_ix", "x_eng", DAY)])
    assert res.status_code == 422
    assert res.json()["errors"][0]["code"] == "subject_not_in_catalogue"
    twice = _save(api, xs, [_entry(xs, "class_ix", "ix_eng", DAY)] * 2)
    assert twice.json()["errors"][0]["code"] == "duplicate_paper"
    window = _save(
        api,
        xs,
        [{**_entry(xs, "class_ix", "ix_eng", DAY), "starts_at": "12:00", "ends_at": "11:00"}],
    )
    assert window.json()["errors"][0]["code"] == "invalid_window"


def test_FR_EXM_051_a_paper_someone_else_added_is_never_lost(xs: Any, api: Any) -> None:
    """The save replaces the whole date sheet, so the server compares what it was made from."""
    exam = S.exam(xs, f"Synthetic Unit {uuid.uuid4().hex[:4]}", DAY)
    url = f"/api/v1/exams/{exam}/schedule"
    who = xs.people["principal"]

    def put(version: str | None, *entries: dict[str, Any]) -> Any:
        body: dict[str, Any] = {"entries": list(entries)}
        if version is not None:
            body["expected_schedule_version"] = version
        return api.call(who, "PUT", url, json=body)

    opened = api.call(who, "GET", url).json()["schedule_version"]  # two people open the empty sheet
    first = put(opened, _entry(xs, "class_ix", "ix_eng", DAY))
    assert first.status_code == 200, first.text
    second = put(opened, _entry(xs, "class_x", "x_eng", DAY))
    assert (second.status_code, second.json()["code"]) == (412, "schedule_changed")
    stored = api.call(who, "GET", url).json()
    assert [e["subject_name"] for e in stored["entries"]] == ["English"]
    assert stored["schedule_version"] == first.json()["schedule_version"] != opened
    # Someone removed the paper meanwhile: also a 412, not "entry_not_found".
    assert put(stored["schedule_version"]).status_code == 200
    gone = put(
        stored["schedule_version"],
        {
            **_entry(xs, "class_ix", "ix_eng", DAY),
            "id": stored["entries"][0]["id"],
            "expected_version": stored["entries"][0]["version"],
        },
    )
    assert gone.status_code == 412
    # An older client sends no version and works as before.
    assert put(None, _entry(xs, "class_x", "x_eng", DAY)).status_code == 200


def test_FR_EXM_052_a_paper_of_a_retired_subject_is_shown_and_can_be_removed(
    xs: Any, api: Any
) -> None:
    owner = S.ctx(xs, "owner")
    with tenant_session(xs.tenant_id, owner.user_id) as db:
        art = subject_catalogue.add_subject(
            db,
            owner,
            xs.ids["year"],
            SubjectCreate(class_id=xs.ids["class_ix"], code="ART", name="Synthetic Art"),
        )
    xs.ids["ix_art"] = art.id
    exam = S.exam(xs, f"Synthetic Term {uuid.uuid4().hex[:4]}", DAY)
    url = f"/api/v1/exams/{exam}/schedule"
    who = xs.people["principal"]

    def subjects(out: dict[str, Any]) -> dict[str, bool]:
        ix = next(c for c in out["classes"] if c["class_id"] == str(xs.ids["class_ix"]))
        return {s["name"]: s["retired"] for s in ix["subjects"]}

    body = {"entries": [_entry(xs, "class_ix", "ix_art", DAY)]}
    paper = api.call(who, "PUT", url, json=body).json()["entries"][0]
    with tenant_session(xs.tenant_id, owner.user_id) as db:
        subject_catalogue.update_subject(
            db, owner, art.id, SubjectUpdate(retired=True), expected_version=None
        )
    shown = api.call(who, "GET", url).json()
    assert subjects(shown)["Synthetic Art"] is True
    assert subjects(shown)["English"] is False
    # Saving something else keeps the paper (it was refused before), and so does its own change.
    kept = {
        **_entry(xs, "class_ix", "ix_art", DAY, "AN"),
        "id": paper["id"],
        "expected_version": paper["version"],
    }
    both = api.call(
        who, "PUT", url, json={"entries": [kept, _entry(xs, "class_ix", "ix_eng", DAY)]}
    )
    assert both.status_code == 200, both.text
    assert len(both.json()["entries"]) == 2
    # Removed: the retired subject is no longer offered, and a new paper of it is refused.
    eng = next(e for e in both.json()["entries"] if e["subject_name"] == "English")
    rest = {**_entry(xs, "class_ix", "ix_eng", DAY), "id": eng["id"]}
    out = api.call(who, "PUT", url, json={"entries": [rest]})
    assert out.status_code == 200, out.text
    assert "Synthetic Art" not in subjects(out.json())
    again = api.call(who, "PUT", url, json={"entries": [rest, body["entries"][0]]})
    assert again.json()["errors"][0]["code"] == "subject_not_in_catalogue"


def test_FR_EXM_002_class_teacher_sees_only_their_class(xs: Any, api: Any) -> None:
    _base_schedule(api, xs)
    res = api.call(xs.people["ct"], "GET", _schedule(xs))
    assert res.status_code == 200
    body = res.json()
    assert {e["class_label"] for e in body["entries"]} == {"Class IX"}
    assert body["can_manage"] is False
    assert _save(api, xs, [], who="ct").status_code == 403


# --- rooms ----------------------------------------------------------------------------------------


def test_FR_EXM_009_rooms_with_capacity_and_unique_names(xs: Any, api: Any) -> None:
    room = _room(api, xs, rows=3, cols=4, per=2)
    assert room["capacity"] == 24
    again = api.call(
        xs.people["principal"],
        "POST",
        "/api/v1/exam-rooms",
        json={
            "name": room["name"].upper(),
            "bench_rows": 1,
            "bench_columns": 1,
            "seats_per_bench": 1,
        },
        headers={"Idempotency-Key": uuid.uuid4().hex},
    )
    assert again.status_code == 409
    assert again.json()["code"] == "room_name_taken"
    archived = api.call(
        xs.people["principal"],
        "PUT",
        f"/api/v1/exam-rooms/{room['id']}",
        json={
            "name": room["name"],
            "bench_rows": 3,
            "bench_columns": 4,
            "seats_per_bench": 2,
            "active": False,
        },
        headers={"If-Match": f'W/"{room["version"]}"'},
    )
    assert archived.status_code == 200, archived.text
    assert archived.json()["active"] is False
    assert _plan(api, xs, [room["id"]]).json()["errors"][0]["code"] == "room_archived"


# --- seating plans --------------------------------------------------------------------------------


def test_FR_EXM_013_generate_interleaves_and_respects_capacity(
    xs: Any, api: Any, admin_engine: Engine
) -> None:
    _base_schedule(api, xs)
    tiny = _room(api, xs, rows=1, cols=1, per=1)
    short = _plan(api, xs, [tiny["id"]])
    assert short.status_code == 422
    assert short.json()["errors"][0]["code"] == "not_enough_seats"
    room = _room(api, xs, rows=2, cols=2, per=2)
    res = _plan(api, xs, [room["id"]])
    assert res.status_code == 201, res.text
    plan = res.json()
    # FN: class IX (a1, a2 in 9A, c1 in 9C) and class X (x1) sit together.
    assert plan["students"] == 4
    assert plan["sitting_now"] == 4
    assert plan["not_seated"] == 0
    assert plan["algorithm"] == "interleave-v1"
    seats = plan["rooms"][0]["seats"]
    assert len({(s["bench_row"], s["bench_column"], s["bench_seat"]) for s in seats}) == 4
    first = next(s for s in seats if s["label"] == "R1-B1-A")
    second = next(s for s in seats if s["label"] == "R1-B1-B")
    assert first["class_id"] != second["class_id"]
    event = W.audit_events(admin_engine, xs.tenant_id, "exam.seating_plan.generated")[-1]
    assert event["summary"]["students"] == 4
    # Remaking a draft keeps the same deterministic plan.
    again = _plan(api, xs, [room["id"]]).json()
    assert [s["student_id"] for s in again["rooms"][0]["seats"]] == [s["student_id"] for s in seats]
    xs.ids["plan"] = plan["id"]
    xs.ids["room"] = room["id"]


def _get_plan(api: Any, s: Any, who: str = "principal") -> Any:
    return api.call(s.people[who], "GET", f"/api/v1/seating-plans/{s.ids['plan']}")


def test_FR_EXM_018_swap_two_students(xs: Any, api: Any, admin_engine: Engine) -> None:
    if "plan" not in xs.ids:
        test_FR_EXM_013_generate_interleaves_and_respects_capacity(xs, api, admin_engine)
    plan = _get_plan(api, xs).json()
    seats = plan["rooms"][0]["seats"]
    a, b = seats[0], seats[-1]
    res = api.call(
        xs.people["principal"],
        "POST",
        f"/api/v1/seating-plans/{plan['id']}/seat-moves",
        json={
            "student_id": a["student_id"],
            "room_id": xs.ids["room"],
            "bench_row": b["bench_row"],
            "bench_column": b["bench_column"],
            "bench_seat": b["bench_seat"],
        },
        headers={"If-Match": f'W/"{plan["version"]}"'},
    )
    assert res.status_code == 200, res.text
    after = {s["student_id"]: s["label"] for s in res.json()["rooms"][0]["seats"]}
    assert after[a["student_id"]] == b["label"]
    assert after[b["student_id"]] == a["label"]
    stale = api.call(
        xs.people["principal"],
        "POST",
        f"/api/v1/seating-plans/{plan['id']}/seat-moves",
        json={
            "student_id": a["student_id"],
            "room_id": xs.ids["room"],
            "bench_row": 1,
            "bench_column": 1,
            "bench_seat": 1,
        },
        headers={"If-Match": f'W/"{plan["version"]}"'},
    )
    assert stale.status_code == 412
    outside = api.call(
        xs.people["principal"],
        "POST",
        f"/api/v1/seating-plans/{plan['id']}/seat-moves",
        json={
            "student_id": a["student_id"],
            "room_id": xs.ids["room"],
            "bench_row": 9,
            "bench_column": 1,
            "bench_seat": 1,
        },
        headers={"If-Match": f'W/"{res.json()["version"]}"'},
    )
    assert outside.status_code == 422
    assert outside.json()["errors"][0]["code"] == "seat_not_in_room"


def test_FR_EXM_019_lock_print_unlock_with_reason(xs: Any, api: Any, admin_engine: Engine) -> None:
    if "plan" not in xs.ids:
        test_FR_EXM_013_generate_interleaves_and_respects_capacity(xs, api, admin_engine)
    plan = _get_plan(api, xs).json()
    path = f"/api/v1/seating-plans/{plan['id']}"
    draft_print = api.call(xs.people["principal"], "GET", f"{path}/door-lists/print")
    assert draft_print.status_code == 409
    assert draft_print.json()["code"] == "seating_plan_not_locked"
    locked = api.call(
        xs.people["principal"],
        "POST",
        f"{path}/lock",
        headers={"If-Match": f'W/"{plan["version"]}"'},
    )
    assert locked.status_code == 200, locked.text
    assert locked.json()["status"] == "locked"
    page = api.call(xs.people["principal"], "GET", f"{path}/door-lists/print")
    assert page.status_code == 200
    assert "Front of the room" in page.text
    assert "default-src 'none'" in page.headers["Content-Security-Policy"]
    version = locked.json()["version"]
    refused = _plan(api, xs, [xs.ids["room"]])
    assert refused.status_code == 409
    assert refused.json()["code"] == "seating_plan_locked"
    schedule = _save(api, xs, [_entry(xs, "class_ix", "ix_mat", DAY, "AN")])
    assert schedule.status_code == 409
    short = api.call(
        xs.people["principal"],
        "POST",
        f"{path}/unlock",
        json={"reason": "fix"},
        headers={"If-Match": f'W/"{version}"'},
    )
    assert short.json()["errors"][0]["code"] == "reason_too_short"
    reason = "A synthetic pupil needs a front seat"
    unlocked = api.call(
        xs.people["principal"],
        "POST",
        f"{path}/unlock",
        json={"reason": reason},
        headers={"If-Match": f'W/"{version}"'},
    )
    assert unlocked.status_code == 200, unlocked.text
    assert unlocked.json()["status"] == "draft"
    assert unlocked.json()["unlock_reason"] == reason
    event = W.audit_events(admin_engine, xs.tenant_id, "exam.seating_plan.unlocked")[-1]
    assert event["summary"]["reason_chars"] == len(reason)
    assert reason not in str(event["summary"])


def test_FR_EXM_017_seating_plan_is_school_wide_only(
    xs: Any, api: Any, admin_engine: Engine
) -> None:
    if "plan" not in xs.ids:
        test_FR_EXM_013_generate_interleaves_and_respects_capacity(xs, api, admin_engine)
    assert _get_plan(api, xs, "ct").status_code == 403
    assert _get_plan(api, xs, "office_admin").status_code == 200


# --- invigilation ---------------------------------------------------------------------------------


def test_FR_EXM_034_duties_one_room_per_person_and_my_duties(
    xs: Any, api: Any, admin_engine: Engine
) -> None:
    if "plan" not in xs.ids:
        test_FR_EXM_013_generate_interleaves_and_respects_capacity(xs, api, admin_engine)
    people = api.call(xs.people["principal"], "GET", "/api/v1/exam-invigilators")
    assert people.status_code == 200
    ids = {p["membership_id"] for p in people.json()["items"]}
    teacher = str(xs.people["teacher"].membership_id)
    assert teacher in ids
    plan = _get_plan(api, xs).json()
    path = f"/api/v1/seating-plans/{plan['id']}/invigilators"
    twice = api.call(
        xs.people["principal"],
        "PUT",
        path,
        json={"rooms": [{"room_id": xs.ids["room"], "membership_ids": [teacher, teacher]}]},
        headers={"If-Match": f'W/"{plan["version"]}"'},
    )
    assert twice.json()["errors"][0]["code"] == "invigilator_twice"
    stranger = api.call(
        xs.people["principal"],
        "PUT",
        path,
        json={"rooms": [{"room_id": xs.ids["room"], "membership_ids": [str(uuid.uuid4())]}]},
        headers={"If-Match": f'W/"{plan["version"]}"'},
    )
    assert stranger.json()["errors"][0]["code"] == "invigilator_not_eligible"
    ok = api.call(
        xs.people["principal"],
        "PUT",
        path,
        json={"rooms": [{"room_id": xs.ids["room"], "membership_ids": [teacher]}]},
        headers={"If-Match": f'W/"{plan["version"]}"'},
    )
    assert ok.status_code == 200, ok.text
    assert [i["membership_id"] for i in ok.json()["rooms"][0]["invigilators"]] == [teacher]
    mine = api.call(xs.people["teacher"], "GET", "/api/v1/invigilation-duties/mine")
    assert mine.status_code == 200
    assert [d["plan_id"] for d in mine.json()["items"]] == [plan["id"]]
    chart = api.call(
        xs.people["principal"], "GET", f"/api/v1/exams/{xs.ids['exam']}/duty-chart/print"
    )
    assert chart.status_code == 200
    assert "Invigilation duty chart" in chart.text


def test_FR_EXM_045_access_report_shows_seats_and_invigilation_duties(
    xs: Any, api: Any, admin_engine: Engine
) -> None:
    """DPDP access report (ADR-0048): a student's exam seats; a staff member's invigilation
    duties (F14, lead decision D101), by their login (kind ``member``). Never another person."""
    from app.academics import service as academics
    from app.core.subjects import Subject

    if "plan" not in xs.ids:
        test_FR_EXM_013_generate_interleaves_and_respects_capacity(xs, api, admin_engine)
    test_FR_EXM_034_duties_one_room_per_person_and_my_duties(xs, api, admin_engine)
    with tenant_session(xs.tenant_id, xs.people["owner"].user_id) as db:
        student = academics.subject_report(db, Subject("student", xs.ids["a1"]))
        teacher = academics.subject_report(
            db, Subject("member", xs.people["teacher"].membership_id)
        )
        other = academics.subject_report(db, Subject("member", xs.people["ct"].membership_id))
    (seats,) = [s for s in student if s.title == "Exam seats"]
    assert seats.class_key == "exam_seating"
    assert len(seats.rows) >= 1
    (duties,) = teacher
    assert duties.class_key == "exam_seating"
    assert duties.title == "Invigilation duties"
    assert duties.columns == ("Exam", "Date", "Session", "Room")
    assert len(duties.rows) == 1
    assert duties.rows[0][3].startswith("Synthetic Room")
    assert "Synthetica" not in repr(duties)  # no student is named
    assert other == []


def test_FR_EXM_036_duties_keep_the_newest_when_there_are_more_than_the_limit(
    xs: Any, api: Any, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Wave T2 audit: the duties read kept the OLDEST rows (ascending, then ``LIMIT``), so once a
    long-serving invigilator passed the limit, "My duties" (FR-EXM-036) lost the upcoming duties
    and the access report (FR-EXM-045, "newest first") the recent ones. The newest are kept:
    "My duties" stays by date, the access report newest first."""
    from app.academics import exam_repository
    from app.academics import service as academics
    from app.core.subjects import Subject

    if "plan" not in xs.ids:
        test_FR_EXM_013_generate_interleaves_and_respects_capacity(xs, api, admin_engine)
    test_FR_EXM_034_duties_one_room_per_person_and_my_duties(xs, api, admin_engine)
    current = _get_plan(api, xs).json()
    teacher = xs.people["teacher"]
    by = xs.people["principal"].user_id
    old_plan, old_room, old_duty = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    old_day = dt.date.fromisoformat(current["sits_on"]) - dt.timedelta(days=30)
    with admin_engine.begin() as conn:
        # A duty is listed while a paper is held in its session (FR-QA5-058).
        conn.execute(
            text(
                "INSERT INTO sis.exam_schedule_entries (id, tenant_id, exam_id, class_id, "
                "subject_id, sits_on, session, starts_at, ends_at, created_by, updated_by) "
                "VALUES (:i, :t, :e, :c, :s, :d, 'FN', '09:30', '12:30', :u, :u)"
            ),
            {
                "i": old_plan,
                "t": xs.tenant_id,
                "e": xs.ids["exam"],
                "c": xs.ids["class_x"],
                "s": xs.ids["x_mat"],
                "d": old_day,
                "u": by,
            },
        )
        conn.execute(
            text(
                "INSERT INTO sis.seating_plans (id, tenant_id, exam_id, sits_on, session, "
                "algorithm, created_by, updated_by) VALUES (:p, :t, :e, :d, 'FN', 'manual', :u, :u)"
            ),
            {
                "p": old_plan,
                "t": xs.tenant_id,
                "e": xs.ids["exam"],
                "d": old_day,
                "u": by,
            },
        )
        conn.execute(
            text(
                "INSERT INTO sis.seating_plan_rooms (id, tenant_id, plan_id, room_id, position, "
                "bench_rows, bench_columns, seats_per_bench) VALUES (:i, :t, :p, :r, 1, 1, 1, 1)"
            ),
            {"i": old_room, "t": xs.tenant_id, "p": old_plan, "r": xs.ids["room"]},
        )
        conn.execute(
            text(
                "INSERT INTO sis.invigilation_duties (id, tenant_id, plan_id, room_id, "
                "membership_id, created_by) VALUES (:i, :t, :p, :r, :m, :u)"
            ),
            {
                "i": old_duty,
                "t": xs.tenant_id,
                "p": old_plan,
                "r": xs.ids["room"],
                "m": teacher.membership_id,
                "u": by,
            },
        )
    try:

        def mine() -> list[str]:
            res = api.call(teacher, "GET", "/api/v1/invigilation-duties/mine")
            assert res.status_code == 200, res.text
            return [d["plan_id"] for d in res.json()["items"]]

        def report_dates() -> list[str]:
            with tenant_session(xs.tenant_id, xs.people["owner"].user_id) as db:
                (duties,) = academics.subject_report(db, Subject("member", teacher.membership_id))
            return [row[1] for row in duties.rows]

        newest = dt.date.fromisoformat(current["sits_on"]).strftime("%d/%m/%Y")
        assert mine() == [str(old_plan), current["id"]]  # by date
        assert report_dates()[0] == newest  # newest first
        monkeypatch.setattr(exam_repository, "DUTIES_LIMIT", 1)
        assert mine() == [current["id"]]
        assert report_dates() == [newest]
    finally:
        with admin_engine.begin() as conn:
            conn.execute(text("DELETE FROM sis.invigilation_duties WHERE id = :i"), {"i": old_duty})
            conn.execute(text("DELETE FROM sis.seating_plan_rooms WHERE id = :i"), {"i": old_room})
            conn.execute(text("DELETE FROM sis.seating_plans WHERE id = :i"), {"i": old_plan})
            conn.execute(
                text("DELETE FROM sis.exam_schedule_entries WHERE id = :i"), {"i": old_plan}
            )


# --- hall tickets ---------------------------------------------------------------------------------


def _tickets(api: Any, s: Any, who: str, section: str = "section_9a") -> Any:
    return api.call(
        s.people[who],
        "GET",
        f"/api/v1/exams/{s.ids['exam']}/sections/{s.ids[section]}/hall-tickets/print",
    )


def test_FR_EXM_025_hall_tickets_show_papers_and_locked_seats_only(
    xs: Any, api: Any, admin_engine: Engine
) -> None:
    if "plan" not in xs.ids:
        test_FR_EXM_013_generate_interleaves_and_respects_capacity(xs, api, admin_engine)
    page = _tickets(api, xs, "ct")
    assert page.status_code == 200, page.text
    body = page.text
    assert "Synthetica A1 Kumar" in body
    assert "Synthetica A2 Kumar" in body
    assert "Synthetica C1 Kumar" not in body
    assert "Hall ticket" in body
    assert "English" in body
    plan = _get_plan(api, xs).json()
    if plan["status"] == "draft":
        assert "To be announced" in body
        api.call(
            xs.people["principal"],
            "POST",
            f"/api/v1/seating-plans/{plan['id']}/lock",
            headers={"If-Match": f'W/"{plan["version"]}"'},
        )
    locked = _tickets(api, xs, "ct").text
    assert "R1-B" in locked
    # D16: nothing about fees is ever printed; no Aadhaar either.
    assert "fee" not in locked.casefold()
    assert "aadhaar" not in locked.casefold()
    event = W.audit_events(admin_engine, xs.tenant_id, "exam.hall_tickets.printed")[-1]
    assert event["summary"]["students"] == 2


def test_FR_EXM_026_hall_tickets_outside_reach_are_404(xs: Any, api: Any) -> None:
    assert _tickets(api, xs, "ct", "section_9c").status_code == 404
    assert _tickets(api, xs, "office_admin", "section_9c").status_code == 200


def test_FR_EXM_030_hall_tickets_pdf_is_queued(xs: Any, api: Any, admin_engine: Engine) -> None:
    res = api.call(
        xs.people["ct"],
        "POST",
        f"/api/v1/exams/{xs.ids['exam']}/sections/{xs.ids['section_9a']}/hall-tickets/pdf",
        headers={"Idempotency-Key": uuid.uuid4().hex},
    )
    assert res.status_code == 202, res.text
    file_id = res.json()["export_id"]
    with admin_engine.connect() as c:
        kind = c.execute(
            text("SELECT kind, student_count FROM ops.exports WHERE id = :i"), {"i": file_id}
        ).one()
    assert tuple(kind) == ("hall_tickets", 2)
    state = api.call(xs.people["ct"], "GET", f"/api/v1/hall-ticket-files/{file_id}")
    assert state.status_code == 200
    assert (
        api.call(xs.people["ct9c"], "GET", f"/api/v1/hall-ticket-files/{file_id}").status_code
        == 404
    )


def test_FR_EXM_041_logs_carry_no_names(
    xs: Any, api: Any, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    room = _room(api, xs, rows=2, cols=2, per=2)
    plan = _get_plan(api, xs).json() if "plan" in xs.ids else None
    if plan is not None and plan["status"] == "locked":
        api.call(
            xs.people["principal"],
            "POST",
            f"/api/v1/seating-plans/{plan['id']}/unlock",
            json={"reason": "Synthetic correction of a seat"},
            headers={"If-Match": f'W/"{plan["version"]}"'},
        )
    _base_schedule(api, xs)
    _plan(api, xs, [room["id"]])
    _tickets(api, xs, "principal")
    joined = "\n".join(r.getMessage() + str(r.__dict__) for r in caplog.records)
    for name in ("Synthetica A1 Kumar", "Synthetica C1 Kumar", "SYN-A1"):
        assert name not in joined


def test_FR_QA5_058_forenoon_comes_first_and_a_moved_paper_leaves_no_duty_behind(
    xs: Any, api: Any
) -> None:
    """ "AN" sorts before "FN" as text, so a hall ticket printed the afternoon paper first. And a
    paper moved to another day left the teacher a duty on a day nobody sits."""
    exam = S.exam(xs, f"Synthetic Two papers {uuid.uuid4().hex[:4]}", DAY)
    who = xs.people["principal"]
    url = f"/api/v1/exams/{exam}/schedule"

    def put(*entries: dict[str, Any]) -> Any:
        res = api.call(who, "PUT", url, json={"entries": list(entries)})
        assert res.status_code == 200, res.text
        return res.json()

    out = put(
        _entry(xs, "class_ix", "ix_mat", DAY, "AN"), _entry(xs, "class_ix", "ix_eng", DAY, "FN")
    )
    assert [e["session"] for e in out["entries"]] == ["FN", "AN"]
    assert [s["session"] for s in out["sessions"]] == ["FN", "AN"]
    ticket = api.call(
        who, "GET", f"/api/v1/exams/{exam}/sections/{xs.ids['section_9a']}/hall-tickets/print"
    ).text
    assert ticket.index("Forenoon") < ticket.index("Afternoon")

    room = _room(api, xs)
    plan = api.call(
        who,
        "POST",
        f"/api/v1/exams/{exam}/seating-plans",
        json={"sits_on": DAY.isoformat(), "session": "AN", "room_ids": [room["id"]]},
    ).json()
    teacher = xs.people["teacher"]
    duty = {"room_id": room["id"], "membership_ids": [str(teacher.membership_id)]}
    api.call(
        who,
        "PUT",
        f"/api/v1/seating-plans/{plan['id']}/invigilators",
        json={"rooms": [duty]},
        headers={"If-Match": f'W/"{plan["version"]}"'},
    )

    def duties() -> list[str]:
        mine = api.call(teacher, "GET", "/api/v1/invigilation-duties/mine").json()["items"]
        return [d["plan_id"] for d in mine if d["exam_id"] == str(exam)]

    def chart() -> str:
        text: str = api.call(who, "GET", f"/api/v1/exams/{exam}/duty-chart/print").text
        return text

    assert duties() == [plan["id"]]
    assert "Afternoon" in chart()
    later = DAY + dt.timedelta(days=1)
    english, maths = (next(e for e in out["entries"] if e["session"] == s) for s in ("FN", "AN"))
    moved = {**_entry(xs, "class_ix", "ix_mat", later, "AN"), "id": maths["id"]}
    put({**_entry(xs, "class_ix", "ix_eng", DAY, "FN"), "id": english["id"]}, moved)
    assert duties() == []
    assert "Afternoon" not in chart()
    # Moved back, the plan and its duty are there again.
    put(
        {**_entry(xs, "class_ix", "ix_eng", DAY, "FN"), "id": english["id"]},
        {**moved, "sits_on": DAY.isoformat()},
    )
    assert duties() == [plan["id"]]
