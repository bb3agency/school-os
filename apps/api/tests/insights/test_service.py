"""Early warning, notes and timeline through the service (US-1704..US-1709; FR-EW-*; 08 §4
PRV-003..005; invariants 3, 4, 7, 14). Separate synthetic school from ``support.py``.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
import uuid
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.academics import service as academics
from app.audit import service as audit
from app.core.db import tenant_session
from app.core.errors import Conflict, NotFound, PreconditionFailed, ValidationFailed
from app.core.redaction import verhoeff_check_digit
from app.insights import service as insights
from app.insights.schemas import ActionIn, AssignIn, CloseIn, EraseIn, NoteIn, SettingsIn
from app.students import service as students

pytestmark = pytest.mark.db


def _support() -> Any:
    import sys

    return sys.modules["sos_test_insights_support"]


S = _support()


def _events(admin: Engine, tenant_id: uuid.UUID, action: str) -> list[dict[str, Any]]:
    with admin.connect() as c:
        return [
            dict(r._mapping)
            for r in c.execute(
                text(
                    "SELECT resource_id, summary, actor_type FROM audit.events "
                    "WHERE tenant_id = :t AND action = :a ORDER BY seq"
                ),
                {"t": tenant_id, "a": action},
            )
        ]


def _codes(err: pytest.ExceptionInfo[ValidationFailed]) -> set[str]:
    return {e["code"] for e in err.value.errors}


def _aadhaar() -> str:
    return "23456789012" + verhoeff_check_digit("23456789012")


def _open_flag(admin: Engine, school: Any, student_key: str, rule: str) -> dict[str, Any]:
    flags = [
        f
        for f in S.flags_of(admin, school.tenant_id, school.ids[student_key])
        if f["rule"] == rule and f["status"] != "closed"
    ]
    assert len(flags) == 1, flags
    found: dict[str, Any] = flags[0]
    return found


# --- raising flags (FR-EW-002..006) ---------------------------------------------------------------


def test_FR_EW_002_three_absences_raise_one_flag_for_the_class_teacher(
    school: Any, admin_engine: Engine
) -> None:
    days = S.school_days(4)
    S.record(
        school, "section_9a", {school.ids["a1"]: ["present", "absent", "absent", "absent"]}, days
    )
    raised = S.evaluate(school, [school.ids["a1"]])
    assert raised >= 1
    flag = _open_flag(admin_engine, school, "a1", "attendance_streak")
    assert flag["owner_membership_id"] == school.people["ct"].membership_id
    assert flag["indicator"] == "attendance"
    assert flag["due_on"] == flag["raised_on"] + dt.timedelta(days=7)
    assert flag["evidence"]["days"] == 3
    assert flag["basis"] == f"run:{days[1].isoformat()}"
    assert flag["rules_version"] == 1
    # FR-EW-006: the owner is told, with ids and codes only.
    sent = [
        n
        for n in S.notifications(admin_engine, school.tenant_id, "insights.flag_raised")
        if n["resource_id"] == flag["id"]
    ]
    assert [n["recipient_membership_id"] for n in sent] == [school.people["ct"].membership_id]
    assert sent[0]["params"] == {"flag_id": str(flag["id"]), "rule": "attendance_streak"}
    event = next(
        e
        for e in _events(admin_engine, school.tenant_id, "insights.flag_raised")
        if e["resource_id"] == flag["id"]
    )
    assert event["actor_type"] == "system"
    # FR-EW-003: evaluating again raises nothing new for the same run.
    S.evaluate(school, [school.ids["a1"]])
    assert (
        len(
            [
                f
                for f in S.flags_of(admin_engine, school.tenant_id, school.ids["a1"])
                if f["rule"] == "attendance_streak"
            ]
        )
        == 1
    )


def test_FR_EW_004_no_eligible_class_teacher_leaves_it_unassigned_and_tells_the_principal(
    school: Any, admin_engine: Engine
) -> None:
    days = S.school_days(3)
    S.record(school, "section_9c", {school.ids["c1"]: ["absent"] * 3}, days)
    S.evaluate(school, [school.ids["c1"]])
    flag = _open_flag(admin_engine, school, "c1", "attendance_streak")
    assert flag["owner_membership_id"] is None
    sent = [
        n["recipient_membership_id"]
        for n in S.notifications(admin_engine, school.tenant_id, "insights.flag_raised")
        if n["resource_id"] == flag["id"]
    ]
    assert sent == [school.people["principal"].membership_id]


@pytest.mark.parametrize("status", ["suspended", "removed"])
def test_FR_TEN_014_FR_EW_004_class_teacher_who_left_is_not_the_default_owner(
    world: Any, admin_engine: Engine, status: str
) -> None:
    """Q1-6 (D96) guard: the section still names the class teacher (written past the service);
    the flag is unassigned and the principal is told, never the person who left."""
    s = S.insights_school(admin_engine)
    with admin_engine.begin() as c:
        c.execute(
            text("UPDATE core.memberships SET status = :st WHERE id = :m"),
            {"st": status, "m": s.people["ct"].membership_id},
        )
    S.record(s, "section_9a", {s.ids["a1"]: ["absent"] * 3}, S.school_days(3))
    S.evaluate(s, [s.ids["a1"]])
    flag = _open_flag(admin_engine, s, "a1", "attendance_streak")
    assert flag["owner_membership_id"] is None
    sent = {
        n["recipient_membership_id"]
        for n in S.notifications(admin_engine, s.tenant_id, "insights.flag_raised")
        if n["resource_id"] == flag["id"]
    }
    assert s.people["ct"].membership_id not in sent
    assert s.people["principal"].membership_id in sent


def test_FR_EW_002_course_rules_from_marks(school: Any, admin_engine: Engine) -> None:
    first = S.exam(school, f"Synthetic Q1 {uuid.uuid4().hex[:5]}", S.school_days(30)[0])
    second = S.exam(school, f"Synthetic Q2 {uuid.uuid4().hex[:5]}", S.school_days(2)[0])
    S.marks(school, "section_9c", first, {school.ids["c1"]: [("Maths", 80, 100)]})
    S.marks(school, "section_9c", second, {school.ids["c1"]: [("Maths", 30, 100)]})
    S.evaluate(school, [school.ids["c1"]])
    low = _open_flag(admin_engine, school, "c1", "course_low")
    decline = _open_flag(admin_engine, school, "c1", "course_decline")
    assert low["basis"] == decline["basis"]
    assert decline["evidence"]["drop"] >= 15


def test_FR_EW_002_repeated_concern_notes_raise_a_behaviour_flag(
    school: Any, admin_engine: Engine
) -> None:
    for _ in range(3):
        S.note(school, "a2", "Synthetic concern: upset in class.", category="concern")
    S.evaluate(school, [school.ids["a2"]])
    flag = _open_flag(admin_engine, school, "a2", "behaviour_concerns")
    assert flag["evidence"]["concerns"] >= 3
    assert "text" not in flag["evidence"]


# --- acting on flags (FR-EW-007..009) -------------------------------------------------------------


def test_FR_EW_007_actions_then_close_with_a_reason(school: Any, admin_engine: Engine) -> None:
    flag = S.manual_flag(school, "a1", who=S.ct_ctx(school))
    assert flag.rule == "manual"
    assert flag.status == "open"
    assert flag.actioned is False
    assert [a.kind for a in flag.actions] == ["raised"]
    ct = S.ct_ctx(school)
    with tenant_session(school.tenant_id, ct.user_id) as db:
        acted = insights.add_action(
            db, ct, flag.id, ActionIn(kind="called_parent", note="Synthetic: spoke to mother.")
        )
    assert acted.status == "in_progress"
    assert acted.actioned is True
    assert acted.actions[-1].note == "Synthetic: spoke to mother."
    with tenant_session(school.tenant_id, ct.user_id) as db, pytest.raises(PreconditionFailed):
        insights.close_flag(db, ct, flag.id, CloseIn(reason="improved"), acted.version - 1)
    with tenant_session(school.tenant_id, ct.user_id) as db:
        closed = insights.close_flag(db, ct, flag.id, CloseIn(reason="improved"), acted.version)
    assert closed.status == "closed"
    assert closed.close_reason == "improved"
    with tenant_session(school.tenant_id, ct.user_id) as db, pytest.raises(Conflict) as err:
        insights.add_action(db, ct, flag.id, ActionIn(kind="other"))
    assert err.value.code == "flag_closed"
    event = _events(admin_engine, school.tenant_id, "insights.flag_action_added")[-1]
    assert event["summary"] == {
        "kind": "called_parent",
        "has_note": True,
        "first_action": True,
        "review_on": None,  # FT-13 (FR-EW-024): the planned review date, none here
    }
    # The note is encrypted at rest.
    with admin_engine.connect() as c:
        blob: Any = c.execute(
            text(
                "SELECT note_ciphertext FROM sis.flag_actions WHERE flag_id = :f AND kind = "
                "'called_parent'"
            ),
            {"f": flag.id},
        ).scalar_one()
    assert b"spoke to mother" not in bytes(blob)


def test_FR_EW_007_future_actions_and_aadhaar_are_refused(school: Any) -> None:
    flag = S.manual_flag(school, "a1")
    ct = S.ct_ctx(school)
    future = ActionIn(kind="other", acted_on=insights.today_ist() + dt.timedelta(days=3))
    with tenant_session(school.tenant_id, ct.user_id) as db, pytest.raises(ValidationFailed) as err:
        insights.add_action(db, ct, flag.id, future)
    assert "future_date" in _codes(err)
    with tenant_session(school.tenant_id, ct.user_id) as db, pytest.raises(ValidationFailed) as err:
        insights.add_action(db, ct, flag.id, ActionIn(kind="other", note=f"Card {_aadhaar()}"))
    assert _codes(err) == {"aadhaar_full_number_rejected"}


def test_FR_EW_009_mine_and_all_lists(school: Any, admin_engine: Engine) -> None:
    S.manual_flag(school, "a2", who=S.ct_ctx(school))
    ct = S.ct_ctx(school)
    with tenant_session(school.tenant_id, ct.user_id) as db:
        mine = insights.list_flags(
            db,
            ct,
            view="mine",
            status=None,
            indicator=None,
            section_id=None,
            student_id=None,
            due=None,
            limit=200,
            cursor=None,
        )
        everything = insights.list_flags(
            db,
            ct,
            view="all",
            status=None,
            indicator=None,
            section_id=None,
            student_id=None,
            due=None,
            limit=200,
            cursor=None,
        )
    assert mine.data
    assert all(f.owner and f.owner.membership_id == ct.membership_id for f in mine.data)
    # A class teacher never sees another section's students' flags. Other tests of the shared
    # school may add flagged students to 9A, so check the section of each, not a fixed pair.
    seen = {f.student.id for f in everything.data}
    assert school.ids["a2"] in seen
    with admin_engine.connect() as c:
        rows = c.execute(
            text(
                "SELECT student_id, section_id FROM sis.enrollments "
                "WHERE student_id = ANY(:s) AND status = 'active'"
            ),
            {"s": list(seen)},
        ).all()
    assert {r.student_id for r in rows} == seen
    assert {r.section_id for r in rows} == {school.ids["section_9a"]}
    assert all(f.student.section_label == "IX-A" for f in everything.data)


# --- scope and purpose limits (FR-EW-011, PRV-004) ------------------------------------------------


@pytest.mark.parametrize("role", ["owner", "office_admin", "exam", "teacher", "ct9c"])
def test_FR_EW_011_only_the_class_teacher_and_principal_see_insights(
    school: Any, role: str
) -> None:
    flag = S.manual_flag(school, "a1")
    if role == "ct9c":
        who = S.ct_ctx(school, "ct9c", "section_9c")
    elif role == "teacher":
        who = S.ctx(school, "teacher", class_ids=frozenset({school.ids["class_x"]}))
    elif role == "exam":
        who = S.ctx(school, "exam_coordinator", school.people["exam"])
    else:
        who = S.ctx(school, role)
    with tenant_session(school.tenant_id, who.user_id) as db:
        for call in (
            lambda: insights.get_flag(db, who, flag.id),
            lambda: insights.list_notes(db, who, school.ids["a1"]),
            lambda: insights.timeline(db, who, school.ids["a1"]),
        ):
            with pytest.raises(NotFound):
                call()


def test_FR_EW_011_other_schools_flags_are_not_found(school: Any, world: Any) -> None:
    flag = S.manual_flag(school, "a1")
    principal_b = S.ctx(world.b, "owner")
    with tenant_session(world.b.tenant_id, principal_b.user_id) as db, pytest.raises(NotFound):
        insights.get_flag(db, principal_b, flag.id)


# --- notes (FR-EW-010, invariant 4) ---------------------------------------------------------------


def test_FR_EW_010_notes_are_encrypted_and_readable_only_in_scope(
    school: Any, admin_engine: Engine
) -> None:
    text_ = "Synthetic observation: reads well aloud."
    created = S.note(school, "a1", text_, category="positive")
    with admin_engine.connect() as c:
        blob: Any = c.execute(
            text("SELECT body_ciphertext FROM sis.behaviour_notes WHERE id = :i"),
            {"i": created.id},
        ).scalar_one()
    assert text_.encode() not in bytes(blob)
    ct = S.ct_ctx(school)
    with tenant_session(school.tenant_id, ct.user_id) as db:
        notes = insights.list_notes(db, ct, school.ids["a1"])
    assert text_ in [n.text for n in notes]
    viewed = _events(admin_engine, school.tenant_id, "insights.viewed")[-1]
    assert viewed["summary"]["view"] == "notes"
    assert text_ not in json.dumps(viewed["summary"])


@pytest.mark.parametrize(
    ("body", "noted_on", "code"),
    [
        (
            "Synthetic card " + "23456789012" + verhoeff_check_digit("23456789012"),
            None,
            "aadhaar_full_number_rejected",
        ),
        ("Synthetic", 5, "future_date"),
        ("Synthetic", -120, "too_old"),
    ],
)
def test_FR_EW_010_bad_notes_are_refused(
    school: Any, body: str, noted_on: int | None, code: str
) -> None:
    ct = S.ct_ctx(school)
    day = None if noted_on is None else insights.today_ist() + dt.timedelta(days=noted_on)
    with tenant_session(school.tenant_id, ct.user_id) as db, pytest.raises(ValidationFailed) as err:
        insights.add_note(
            db, ct, school.ids["a1"], NoteIn(category="concern", text=body, noted_on=day)
        )
    assert code in _codes(err)


# --- timeline (FR-EW-013) -------------------------------------------------------------------------


def test_FR_EW_013_timeline_lists_every_kind_newest_first(
    school: Any, admin_engine: Engine
) -> None:
    S.record(school, "section_9a", {school.ids["a2"]: ["present", "late"]}, S.school_days(2))
    exam_id = S.exam(school, f"Synthetic T {uuid.uuid4().hex[:5]}", S.school_days(1)[0])
    S.marks(school, "section_9a", exam_id, {school.ids["a2"]: [("Telugu", 45, 50)]})
    S.note(school, "a2", "Synthetic: good project work.", category="positive")
    S.manual_flag(school, "a2")
    ct = S.ct_ctx(school)
    with tenant_session(school.tenant_id, ct.user_id) as db:
        out = insights.timeline(db, ct, school.ids["a2"])
    kinds = {i.kind for i in out.items}
    assert {"enrolment", "attendance_month", "exam", "note", "flag"} <= kinds
    assert "certificate" not in kinds  # class teachers do not hold certificate.read
    assert [i.on for i in out.items] == sorted((i.on for i in out.items), reverse=True)
    assert out.indicators.course is not None
    assert out.indicators.course.percent is not None
    assert out.student.section_label == "IX-A"
    viewed = _events(admin_engine, school.tenant_id, "insights.viewed")[-1]
    assert viewed["summary"]["view"] == "timeline"
    assert viewed["resource_id"] == school.ids["a2"]


def test_FR_EW_031_timeline_attendance_looks_back_by_date(
    world: Any, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A2-1: the timeline's attendance indicator uses the marks of the last ``history_days``
    (120) calendar days, as the daily rules do, not the last 120 marks: absences of June are not
    a child's attendance "now" in November."""
    school = S.insights_school(admin_engine, S.W.FIXED_YEAR)
    x1 = school.ids["x1"]
    june = [dt.date(2026, 6, d) for d in (8, 9, 10, 11, 12)]
    november = [dt.date(2026, 11, d) for d in (2, 3, 4, 5, 6)]
    S.record(school, "section_10a", {x1: ["absent"] * 5 + ["present"] * 5}, june + november)
    monkeypatch.setattr(insights, "today_ist", lambda: dt.date(2026, 11, 30))
    principal = S.principal_ctx(school)
    with tenant_session(school.tenant_id, principal.user_id) as db:
        out = insights.timeline(db, principal, x1)
    assert out.indicators.attendance is not None
    assert (out.indicators.attendance.days, out.indicators.attendance.rate) == (5, 100.0)
    # The monthly summaries still show the whole period.
    assert {i.on.month for i in out.items if i.kind == "attendance_month"} >= {6, 11}


def test_FR_UI_023_timeline_months_list_each_marked_day_oldest_first(
    world: Any, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The year calendar draws the marked days of each month; unmarked days are left out and
    nobody who may not see the attendance gets them (the month itself is withheld)."""
    school = S.insights_school(admin_engine, S.W.FIXED_YEAR)
    x1 = school.ids["x1"]
    days = [dt.date(2026, 11, d) for d in (2, 3, 5)]
    S.record(school, "section_10a", {x1: ["present", "late", "absent"]}, days)
    monkeypatch.setattr(insights, "today_ist", lambda: dt.date(2026, 11, 30))
    principal = S.principal_ctx(school)
    with tenant_session(school.tenant_id, principal.user_id) as db:
        out = insights.timeline(db, principal, x1)
    month = next(
        i.attendance for i in out.items if i.attendance and i.attendance.month == "2026-11"
    )
    assert [(m.on, m.status) for m in month.marks] == list(
        zip(days, ["present", "late", "absent"], strict=True)
    )
    assert len(month.marks) == month.days
    monkeypatch.setattr(insights, "_reaches", lambda *args: False)
    with tenant_session(school.tenant_id, principal.user_id) as db:
        hidden = insights.timeline(db, principal, x1)
    assert [i for i in hidden.items if i.kind == "attendance_month"] == []


def test_FR_EW_031_timeline_shows_the_whole_run_of_absences(
    school: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A run of absences that fills the window is shown from its real first day, as in the
    rules (FR-EW-003)."""
    x1 = school.ids["x1"]
    days = [dt.date(2026, 7, 1), dt.date(2026, 8, 20), dt.date(2026, 9, 1)]
    marks = [academics.DayMark(d, "absent") for d in days]
    monkeypatch.setattr(insights, "today_ist", lambda: dt.date(2026, 11, 30))
    monkeypatch.setattr(academics, "attendance_history", lambda db, ids, since=None: {x1: marks})
    principal = S.principal_ctx(school)
    with tenant_session(school.tenant_id, principal.user_id) as db:
        found = insights.timeline(db, principal, x1).indicators.attendance
    assert found is not None
    assert found.streak == 3


def _timeline_with_attendance_and_marks(school: Any) -> None:
    S.record(school, "section_9a", {school.ids["a2"]: ["present", "absent"]}, S.school_days(2))
    exam_id = S.exam(school, f"Synthetic T {uuid.uuid4().hex[:5]}", S.school_days(1)[0])
    S.marks(school, "section_9a", exam_id, {school.ids["a2"]: [("Maths", 30, 50)]})


def test_AA_17_timeline_shows_attendance_and_exams_only_with_their_read_permissions(
    school: Any,
) -> None:
    """A custom role holding insights.read (and the student reads it needs) but neither
    attendance.read nor marks.read sees the timeline without attendance months or exams."""
    _timeline_with_attendance_and_marks(school)
    ct = S.ct_ctx(school)
    kinds: dict[frozenset[str], set[str]] = {}
    for dropped in (
        frozenset({"attendance.read", "marks.read"}),
        frozenset({"attendance.read"}),
        frozenset({"marks.read"}),
    ):
        custom = dataclasses.replace(ct, permissions=ct.permissions - dropped)
        assert custom.has("insights.read")
        with tenant_session(school.tenant_id, custom.user_id) as db:
            out = insights.timeline(db, custom, school.ids["a2"])
        kinds[dropped] = {i.kind for i in out.items}
    both = frozenset({"attendance.read", "marks.read"})
    assert "attendance_month" not in kinds[both]
    assert "exam" not in kinds[both]
    assert "enrolment" in kinds[both]
    assert "attendance_month" not in kinds[frozenset({"attendance.read"})]
    assert "exam" in kinds[frozenset({"attendance.read"})]
    assert "attendance_month" in kinds[frozenset({"marks.read"})]
    assert "exam" not in kinds[frozenset({"marks.read"})]


def test_AA_17_timeline_indicators_follow_attendance_and_marks_read(school: Any) -> None:
    """The attendance indicator (rate, streak) and the course indicator (exam percentages) are
    left out (null) for a caller without attendance.read / marks.read reach, like the months
    and exams; the behaviour indicator stays (it is the insights record itself)."""
    _timeline_with_attendance_and_marks(school)
    ct = S.ct_ctx(school)
    seen: dict[frozenset[str], Any] = {}
    for dropped in (
        frozenset({"attendance.read", "marks.read"}),
        frozenset({"attendance.read"}),
        frozenset({"marks.read"}),
        frozenset(),
    ):
        custom = dataclasses.replace(ct, permissions=ct.permissions - dropped)
        with tenant_session(school.tenant_id, custom.user_id) as db:
            seen[dropped] = insights.timeline(db, custom, school.ids["a2"]).indicators
    none = seen[frozenset({"attendance.read", "marks.read"})]
    assert none.attendance is None
    assert none.course is None
    assert none.behaviour is not None
    assert seen[frozenset({"attendance.read"})].attendance is None
    assert seen[frozenset({"attendance.read"})].course is not None
    assert seen[frozenset({"marks.read"})].attendance is not None
    assert seen[frozenset({"marks.read"})].course is None
    full = seen[frozenset()]
    assert full.attendance is not None
    assert full.attendance.days >= 1
    assert full.course is not None


def test_AA_17_timeline_needs_attendance_and_marks_read_in_scope_for_the_student(
    school: Any,
) -> None:
    """insights.read school-wide, attendance.read and marks.read only for another section:
    the 9A student's timeline has no attendance months or exams."""
    _timeline_with_attendance_and_marks(school)
    principal = S.principal_ctx(school)
    custom = dataclasses.replace(
        principal,
        scopes=dataclasses.replace(
            principal.scopes, school=False, section_ids=frozenset({school.ids["section_9c"]})
        ),
        scoped_permissions=frozenset({"attendance.read", "marks.read"}),
    )
    with tenant_session(school.tenant_id, custom.user_id) as db:
        kinds = {i.kind for i in insights.timeline(db, custom, school.ids["a2"]).items}
    assert "enrolment" in kinds
    assert not kinds & {"attendance_month", "exam"}
    with tenant_session(school.tenant_id, principal.user_id) as db:
        kinds = {i.kind for i in insights.timeline(db, principal, school.ids["a2"]).items}
    assert {"attendance_month", "exam"} <= kinds


# --- the principal (FR-EW-014, FR-EW-015) ---------------------------------------------------------


def test_FR_EW_014_reassign_only_to_eligible_staff(school: Any, admin_engine: Engine) -> None:
    flag = S.manual_flag(school, "a1")
    principal = S.principal_ctx(school)
    with tenant_session(school.tenant_id, principal.user_id) as db:
        owners = {o.membership_id for o in insights.owners(db, principal, flag.id)}
    assert school.people["ct"].membership_id in owners
    assert school.people["principal"].membership_id in owners
    assert school.people["ct9c"].membership_id not in owners
    assert school.people["owner"].membership_id not in owners
    with (
        tenant_session(school.tenant_id, principal.user_id) as db,
        pytest.raises(ValidationFailed) as err,
    ):
        insights.assign_flag(
            db,
            principal,
            flag.id,
            AssignIn(owner_membership_id=school.people["ct9c"].membership_id),
            flag.version,
        )
    assert _codes(err) == {"owner_not_eligible"}
    with tenant_session(school.tenant_id, principal.user_id) as db:
        moved = insights.assign_flag(
            db,
            principal,
            flag.id,
            AssignIn(owner_membership_id=school.people["principal"].membership_id),
            flag.version,
        )
    assert moved.owner is not None
    assert moved.owner.membership_id == school.people["principal"].membership_id


def test_FR_EW_014_settings_stay_within_bounds(school: Any, admin_engine: Engine) -> None:
    principal = S.principal_ctx(school)
    with tenant_session(school.tenant_id, principal.user_id) as db:
        current = insights.get_settings(db, principal)
    rules = {r.key: r for r in current.rules}
    assert rules["attendance_streak"].can_disable is False
    bad = [
        ({"attendance_streak": {"threshold": 9}}, "threshold_out_of_bounds"),
        ({"attendance_streak": {"enabled": False}}, "rule_required"),
        ({"no_such_rule": {"threshold": 3}}, "unknown_rule"),
    ]
    for body, code in bad:
        with (
            tenant_session(school.tenant_id, principal.user_id) as db,
            pytest.raises(ValidationFailed) as err,
        ):
            insights.update_settings(
                db, principal, SettingsIn.model_validate({"rules": body}), current.version
            )
        assert code in _codes(err)
    with tenant_session(school.tenant_id, principal.user_id) as db:
        saved = insights.update_settings(
            db,
            principal,
            SettingsIn.model_validate(
                {"rules": {"course_low": {"threshold": 40, "enabled": True}}}
            ),
            current.version,
        )
    assert {r.key: r.threshold for r in saved.rules}["course_low"] == 40
    assert saved.version == current.version + 1
    event = _events(admin_engine, school.tenant_id, "insights.settings_updated")[-1]
    assert event["summary"]["changes"] == [
        {"rule": "course_low", "field": "threshold", "from": 35, "to": 40}
    ]
    with (
        tenant_session(school.tenant_id, principal.user_id) as db,
        pytest.raises(PreconditionFailed),
    ):
        insights.update_settings(db, principal, SettingsIn(rules={}), current.version)
    # Back to the default: only differences are stored.
    with tenant_session(school.tenant_id, principal.user_id) as db:
        back = insights.update_settings(
            db,
            principal,
            SettingsIn.model_validate({"rules": {"course_low": {"threshold": 35}}}),
            saved.version,
        )
    assert {r.key: r.threshold for r in back.rules}["course_low"] == 35


def test_FR_EW_014_concurrent_first_saves_refuse_the_second_not_overwrite(
    school: Any, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two first saves (``If-Match: 0``) race: there is no row to lock, so the second one's
    upsert used to overwrite the first one's change silently (lost update). It is a 412."""
    principal = S.principal_ctx(school)
    clear = text("DELETE FROM sis.insight_settings WHERE tenant_id = :t")
    with admin_engine.begin() as c:
        c.execute(clear, {"t": school.tenant_id})
    from app.insights import repository as insights_repo

    real = insights_repo.get_settings

    def racing(session: Any, *, lock: bool = False) -> Any:
        row = real(session, lock=lock)
        if lock and row is None:  # the other office PC saves first, between our read and write
            monkeypatch.setattr(insights_repo, "get_settings", real)
            with tenant_session(school.tenant_id, principal.user_id) as other:
                insights.update_settings(
                    other,
                    principal,
                    SettingsIn.model_validate({"rules": {"course_low": {"threshold": 40}}}),
                    0,
                )
        return row

    monkeypatch.setattr(insights_repo, "get_settings", racing)
    try:
        with (
            pytest.raises(PreconditionFailed),
            tenant_session(school.tenant_id, principal.user_id) as db,
        ):
            insights.update_settings(
                db,
                principal,
                SettingsIn.model_validate({"rules": {"course_low": {"threshold": 45}}}),
                0,
            )
        with tenant_session(school.tenant_id, principal.user_id) as db:
            kept = insights.get_settings(db, principal)
        assert {r.key: r.threshold for r in kept.rules}["course_low"] == 40
        assert kept.version == 1
    finally:
        with admin_engine.begin() as c:
            c.execute(clear, {"t": school.tenant_id})


def test_FR_EW_014_erasing_a_note_and_a_flag_keeps_only_the_reason(
    school: Any, admin_engine: Engine
) -> None:
    created = S.note(school, "a1", "Synthetic: entered for the wrong child.")
    flag = S.manual_flag(school, "a1")
    principal = S.principal_ctx(school)
    ct = S.ct_ctx(school)
    with tenant_session(school.tenant_id, ct.user_id) as db, pytest.raises(NotFound):
        # The class teacher may not erase (no insights.manage): nothing is found for them.
        insights.erase_note(db, ct, created.id, EraseIn(reason="entered_in_error"))
    with tenant_session(school.tenant_id, principal.user_id) as db:
        insights.erase_note(db, principal, created.id, EraseIn(reason="entered_in_error"))
        insights.erase_flag(db, principal, flag.id, EraseIn(reason="parent_request"))
    with admin_engine.connect() as c:
        assert (
            c.execute(
                text("SELECT count(*) FROM sis.behaviour_notes WHERE id = :i"), {"i": created.id}
            ).scalar_one()
            == 0
        )
        assert (
            c.execute(
                text("SELECT count(*) FROM sis.flag_actions WHERE flag_id = :i"), {"i": flag.id}
            ).scalar_one()
            == 0
        )
    erased = _events(admin_engine, school.tenant_id, "insights.note_erased")[-1]
    assert erased["summary"]["reason"] == "entered_in_error"
    assert "wrong child" not in json.dumps(erased["summary"])


def test_FR_EW_015_summary_counts_only(school: Any) -> None:
    principal = S.principal_ctx(school)
    with tenant_session(school.tenant_id, principal.user_id) as db:
        out = insights.summary(db, principal)
    assert out.raised >= 1
    assert out.raised == out.actioned_on_time + out.actioned_late + out.not_actioned
    assert set(out.model_dump()) == {
        "since",
        "raised",
        "actioned_on_time",
        "actioned_late",
        "not_actioned",
        "overdue",
        "open",
        "review_due",  # FT-13 (FR-EW-023)
    }


# --- reminders and retention (FR-EW-006, FR-EW-017) -----------------------------------------------


def test_FR_EW_006_overdue_reminder_is_sent_once(school: Any, admin_engine: Engine) -> None:
    flag = S.manual_flag(school, "a2", who=S.ct_ctx(school))
    later = insights.today_ist() + dt.timedelta(days=30)
    with tenant_session(school.tenant_id) as db:
        first = insights.send_reminders(db, today=later)
    with tenant_session(school.tenant_id) as db:
        again = insights.send_reminders(db, today=later)
    assert first >= 1
    assert again == 0
    sent = [
        n
        for n in S.notifications(admin_engine, school.tenant_id, "insights.flag_overdue")
        if n["resource_id"] == flag.id
    ]
    assert [n["recipient_membership_id"] for n in sent] == [school.people["ct"].membership_id]


def test_FR_EW_017_old_notes_and_long_closed_flags_are_purged(
    school: Any, admin_engine: Engine
) -> None:
    old = S.note(school, "x1", "Synthetic: old note.", who=S.principal_ctx(school))
    kept_open = S.manual_flag(school, "x1")
    closed = S.manual_flag(school, "x1")
    principal = S.principal_ctx(school)
    with tenant_session(school.tenant_id, principal.user_id) as db:
        insights.close_flag(db, principal, closed.id, CloseIn(reason="no_concern"), closed.version)
    with admin_engine.begin() as c:
        c.execute(
            text("UPDATE sis.behaviour_notes SET noted_on = noted_on - 400 WHERE id = :i"),
            {"i": old.id},
        )
        c.execute(
            text(
                "UPDATE sis.insight_flags SET closed_at = closed_at - interval '400 days' "
                "WHERE id = :i"
            ),
            {"i": closed.id},
        )
    with tenant_session(school.tenant_id) as db:
        purged = insights.purge_expired(db)
    assert purged["notes"] >= 1
    assert purged["flags"] >= 1
    with admin_engine.connect() as c:
        remaining: set[uuid.UUID] = set(
            c.execute(
                text("SELECT id FROM sis.insight_flags WHERE id IN (:a, :b)"),
                {"a": kept_open.id, "b": closed.id},
            ).scalars()
        )
    assert remaining == {kept_open.id}


def test_FR_DPDP_043_a_held_students_old_notes_are_kept(school: Any, admin_engine: Engine) -> None:
    """FC-12 (ADR-0059): the nightly purge keeps the notes of a student under an active legal
    hold and still deletes everyone else's."""
    principal = S.principal_ctx(school)
    held = S.note(school, "a1", "Synthetic: note under hold.", who=principal)
    free = S.note(school, "a2", "Synthetic: note without hold.", who=principal)
    hold_id = uuid.uuid4()
    with admin_engine.begin() as c:
        c.execute(
            text("UPDATE sis.behaviour_notes SET noted_on = noted_on - 400 WHERE id IN (:a, :b)"),
            {"a": held.id, "b": free.id},
        )
        c.execute(
            text(
                "INSERT INTO ops.legal_holds (id, tenant_id, scope, student_id, reason_code, "
                "review_on, status, placed_by, approved_by, approved_at) VALUES (:i, :t, "
                "'student', :s, 'court_case', current_date + 30, 'active', :p, :a, now())"
            ),
            {
                "i": hold_id,
                "t": school.tenant_id,
                "s": held.student_id,
                "p": school.people["owner"].user_id,
                "a": principal.user_id,
            },
        )
    try:
        with tenant_session(school.tenant_id) as db:
            insights.purge_expired(db)
        with admin_engine.connect() as c:
            left: set[uuid.UUID] = set(
                c.execute(
                    text("SELECT id FROM sis.behaviour_notes WHERE id IN (:a, :b)"),
                    {"a": held.id, "b": free.id},
                ).scalars()
            )
        assert left == {held.id}
    finally:
        with admin_engine.begin() as c:
            c.execute(
                text(
                    "UPDATE ops.legal_holds SET status = 'lift_pending', lift_requested_by = :p, "
                    "lift_requested_at = now() WHERE id = :i"
                ),
                {"i": hold_id, "p": school.people["owner"].user_id},
            )
            c.execute(
                text(
                    "UPDATE ops.legal_holds SET status = 'lifted', lifted_by = :a, "
                    "lifted_at = now() WHERE id = :i"
                ),
                {"i": hold_id, "a": principal.user_id},
            )


def test_FR_EW_017_retention_also_runs_for_a_suspended_school(
    school: Any, admin_engine: Engine
) -> None:
    """A suspended school's C3 notes are still deleted when their year is over (retention is
    data minimisation, not a service to the school; docs/05 §13)."""
    from app.insights import tasks as insights_tasks

    old = S.note(school, "x1", "Synthetic: old note while suspended.", who=S.principal_ctx(school))
    with admin_engine.begin() as c:
        c.execute(
            text("UPDATE sis.behaviour_notes SET noted_on = noted_on - 400 WHERE id = :i"),
            {"i": old.id},
        )
        c.execute(
            text("UPDATE core.tenants SET status = 'suspended' WHERE id = :t"),
            {"t": school.tenant_id},
        )
    try:
        insights_tasks.purge_expired()
    finally:
        with admin_engine.begin() as c:
            c.execute(
                text("UPDATE core.tenants SET status = 'active' WHERE id = :t"),
                {"t": school.tenant_id},
            )
    with admin_engine.connect() as c:
        left: int = c.execute(
            text("SELECT count(*) FROM sis.behaviour_notes WHERE id = :i"), {"i": old.id}
        ).scalar_one()
    assert left == 0


def test_FR_EW_018_full_export_masks_restricted_text_unless_included(school: Any) -> None:
    S.note(school, "a1", "Synthetic export note.")
    with tenant_session(school.tenant_id) as db:
        masked = {t.name: t for t in insights.export_records(db, include_sensitive=False)}
        shown = {t.name: t for t in insights.export_records(db, include_sensitive=True)}
    notes_masked = masked["behaviour_notes"]
    col = notes_masked.columns.index("text")
    assert {r[col] for r in notes_masked.rows} == {"••••"}
    assert notes_masked.notes == ("c3_masked",)
    col = shown["behaviour_notes"].columns.index("text")
    assert "Synthetic export note." in {r[col] for r in shown["behaviour_notes"].rows}
    assert set(masked) == {"behaviour_notes", "insight_flags", "flag_actions", "insight_settings"}
    for table in masked.values():
        assert "tenant_id" not in table.columns
        assert not any(c.endswith("ciphertext") for c in table.columns)


def test_FR_EW_003_a_run_longer_than_the_history_window_keeps_its_first_day(
    world: Any, admin_engine: Engine
) -> None:
    """A child absent for longer than ``evaluation.history_days`` (a long-term absentee) keeps
    one basis per run: the run's real first day, not the first day of the sliding window. Else
    every daily evaluation after the flag is closed raises a new flag for the same run."""
    school = S.insights_school(admin_engine, S.W.FIXED_YEAR)
    sid = S.SW.create(school, name="Synthetica Long Kumar", section_key=None, admission_no="SYN-L1")
    with tenant_session(school.tenant_id, school.people["owner"].user_id) as db:
        S.students.enrol(
            db,
            S.SW.admin_ctx(school),
            sid,
            S.EnrollmentIn(section_id=school.ids["section_10a"], roll_no="9"),
        )
    days = S.school_days(100, end=dt.date(2026, 11, 27))
    last = days[-1]
    assert (last - days[0]).days > 125  # the run starts before the 120-day history window
    S.record(school, "section_10a", {sid: ["absent"] * len(days)}, days)
    with tenant_session(school.tenant_id) as db:
        insights.evaluate(db, [sid], today=last)
    flags = [
        f
        for f in S.flags_of(admin_engine, school.tenant_id, sid)
        if f["rule"] == "attendance_streak"
    ]
    assert [f["basis"] for f in flags] == [f"run:{days[0].isoformat()}"]
    assert flags[0]["evidence"]["days"] == len(days)
    principal = S.principal_ctx(school)
    with tenant_session(school.tenant_id, principal.user_id) as db:
        insights.close_flag(
            db, principal, flags[0]["id"], CloseIn(reason="parent_informed"), flags[0]["version"]
        )
    # A week later the window has slid on; the run is the same, so nothing new is raised.
    with tenant_session(school.tenant_id) as db:
        raised = insights.evaluate(db, [sid], today=last + dt.timedelta(days=7))
    assert raised == 0


def test_FR_DDA_250_reminders_of_a_flag_its_owner_cannot_open_go_to_the_principal(
    world: Any, admin_engine: Engine
) -> None:
    """The class teacher left the school, or the child did: the reminder went to somebody who
    could not open the flag, and nobody else heard of it."""
    own = S.insights_school(admin_engine)  # a school of its own: a person and a child leave it
    gone_child = S.manual_flag(own, "a1", who=S.ct_ctx(own))
    gone_owner = S.manual_flag(own, "c1", who=S.ct_ctx(own, "ct9c", "section_9c"))
    still_there = S.manual_flag(own, "a2", who=S.ct_ctx(own))
    owner_ctx = S.SW.admin_ctx(own)
    with tenant_session(own.tenant_id, own.people["owner"].user_id) as db:
        version = students.get_profile(db, owner_ctx, own.ids["a1"]).version
        students.update_student_status(
            db, owner_ctx, own.ids["a1"], "left", expected_version=version
        )
    with admin_engine.begin() as c:
        c.execute(
            text("UPDATE core.memberships SET status = 'removed' WHERE id = :i"),
            {"i": own.people["ct9c"].membership_id},
        )
    later = insights.today_ist() + dt.timedelta(days=30)
    with tenant_session(own.tenant_id) as db:
        insights.send_reminders(db, today=later)
    told = {
        n["resource_id"]: n["recipient_membership_id"]
        for n in S.notifications(admin_engine, own.tenant_id, "insights.flag_overdue")
    }
    assert told == {
        gone_child.id: own.people["principal"].membership_id,
        gone_owner.id: own.people["principal"].membership_id,
        still_there.id: own.people["ct"].membership_id,
    }


# --- the daily run and the rest of the school (FR-DDA-473) ---------------------------------------


def test_FR_DDA_473_others_can_save_while_the_daily_run_raises_flags(
    world: Any, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The school-wide run takes minutes in a large school; it must not hold the audit chain."""
    own = S.insights_school(admin_engine)
    days = S.school_days(4)
    absent = ["present", "absent", "absent", "absent"]
    S.record(own, "section_9a", {own.ids["a1"]: absent, own.ids["a2"]: absent}, days)
    saved: list[str] = []
    real = insights._notify_raised

    def then_somebody_saves(*args: Any, **kwargs: Any) -> None:
        real(*args, **kwargs)
        try:
            with tenant_session(
                own.tenant_id, own.people["owner"].user_id, statement_timeout_ms=2000
            ) as other:
                audit.record(other, action="section.created", resource_type="section", summary={})
        except Exception as exc:  # the lock it could not get
            saved.append(type(exc).__name__)
        else:
            saved.append("saved")

    monkeypatch.setattr(insights, "_notify_raised", then_somebody_saves)
    raised = S.evaluate(own)
    assert raised >= 2
    assert saved == ["saved"] * raised
    assert len(_events(admin_engine, own.tenant_id, "insights.flag_raised")) == raised
    with tenant_session(own.tenant_id) as db:
        assert audit.verify_chain(db, own.tenant_id).ok
