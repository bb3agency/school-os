"""The "before exams" dues picture and its prints (FR-FEE-143..151, FR-FEE-158; lead decision
D89, PO to confirm). Synthetic data only.

The fees school is shared by the whole fees suite, so the counts are compared before and after
this test's own students are added (each test adds its own students to 9A).
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Engine

from app.academics import service as academics
from app.academics.schemas import ExamCreate
from app.core.db import tenant_session
from app.core.errors import Forbidden, NotFound
from app.dq import calendar_service
from app.dq import service as dq
from app.dq.schemas import CalendarEventIn
from app.fees import exam_dues
from app.fees import service as fees
from app.fees.exam_dues_schemas import ExamDuesOut

pytestmark = pytest.mark.db

F: Any = __import__("sys").modules["sos_test_fees_support"]
W = F.W
SW = F.SW
D = Decimal
TERM = D("3500.00")  # Term 1 collectable (tuition + exam fee; transport is taxable)


def _exam(school: Any, days: int = 40) -> str:
    held = F.today() + dt.timedelta(days=days)
    out = F.call(
        school,
        "principal",
        academics.create_exam,
        ExamCreate(name=f"Synthetic exam {uuid.uuid4().hex[:6]}", held_on=held),
    )
    return f"exam:{out.id}"


def _view(school: Any, key: str, role: str = "accountant") -> ExamDuesOut:
    out: ExamDuesOut = F.call(school, role, fees.exam_dues_view, key)
    return out


def _row(out: ExamDuesOut, school: Any, key: str = "section_9a") -> Any:
    return next(s for s in out.sections if s.section_id == school.ids[key])


def _family(school: Any, size: int) -> list[uuid.UUID]:
    kids = [F.student(school) for _ in range(size)]
    guardian = SW.add_guardian(school, kids[0], full_name="Synthetica Exam Guardian")
    for kid in kids[1:]:
        SW.add_guardian(school, kid, guardian_id=guardian)
    for kid in kids:
        F.account(school, kid)
    return kids


def test_FR_FEE_143_choices_are_school_exams_and_calendar_events(school: Any) -> None:
    key = _exam(school)
    year = school.ids["year"]
    opens = F.today() + dt.timedelta(days=50)
    event = F.call(
        school,
        "principal",
        calendar_service.add_event,
        CalendarEventIn(
            academic_year_id=year,
            label="Synthetic board exam sitting",
            opens_on=opens,
            closes_on=opens + dt.timedelta(days=10),
            source_kind="circular",
        ),
    )
    out = F.call(school, "accountant", fees.exam_choices)
    keys = [x.key for x in out.items]
    assert key in keys
    cal = next(x for x in out.items if x.key == f"calendar:{event.event_key}")
    assert (cal.kind, cal.starts_on, cal.ends_on, cal.classes) == (
        "calendar",
        opens,
        opens + dt.timedelta(days=10),
        [],
    )
    assert [x.starts_on for x in out.items] == sorted(x.starts_on for x in out.items)
    # The calendar event's picture covers every class (an own event names none).
    picture = _view(school, cal.key)
    assert {s.section_id for s in picture.sections} >= {
        school.ids["section_9a"],
        school.ids["section_10a"],
    }
    for bad in ("exam:" + str(uuid.uuid4()), "calendar:no_such_event", "something"):
        with pytest.raises(NotFound):
            _view(school, bad)


def test_FR_FEE_144_counts_students_families_and_bands(school: Any) -> None:
    key = _exam(school, days=40)  # after Term 2 (due in 30 days)
    before = _row(_view(school, key), school)
    family = _family(school, 2)
    single = _family(school, 1)
    paid = _family(school, 1)
    F.issue(school, F.account(school, paid[0]), TERM)  # Term 1 paid: nothing overdue
    out = _view(school, key)
    after = _row(out, school)
    assert after.students - before.students == 4
    assert after.students_with_dues - before.students_with_dues == 3
    assert after.families_with_dues - before.families_with_dues == 2  # siblings are one family
    assert after.band_students[0] - before.band_students[0] == 3  # 30 days overdue
    assert after.bands[0] - before.bands[0] == 3 * TERM
    assert after.overdue - before.overdue == 3 * TERM
    # Term 2 falls due before the exam: every new student, paid or not.
    assert after.due_before_exam_students - before.due_before_exam_students == 4
    assert after.due_before_exam - before.due_before_exam == 4 * TERM
    assert [b.to_days for b in out.bands] == [30, 90, None]
    assert out.students_with_dues == sum(s.students_with_dues for s in out.sections)
    assert out.overdue_total == sum((s.overdue for s in out.sections), D("0"))
    # Sections in class order, never by amount (invariant 14).
    order = [s.class_section for s in out.sections]
    assert order.index("Class IX A") < order.index("Class X A")
    assert len(family) == 2
    assert len(single) == 1


def test_FR_FEE_144_exam_before_the_next_instalment_has_nothing_due_before(school: Any) -> None:
    key = _exam(school, days=10)
    before = _row(_view(school, key), school)
    _family(school, 1)
    after = _row(_view(school, key), school)
    assert after.due_before_exam - before.due_before_exam == D("0")
    assert after.overdue - before.overdue == TERM


def test_FR_FEE_146_a_board_window_covers_only_its_classes(
    school: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    opens = F.today() + dt.timedelta(days=60)
    window = dq.BoardWindow(
        event_key="bseap_ssc_synthetic",
        portal="bseap",
        label_en="Synthetic SSC window",
        opens_on=opens,
        closes_on=opens + dt.timedelta(days=5),
        confirmed=False,
        verified=False,
        own=False,
        classes=("X",),
    )
    monkeypatch.setattr(dq, "board_windows", lambda session: [window])
    out = _view(school, "calendar:bseap_ssc_synthetic")
    assert out.exam.confirmed is False
    assert [s.section_id for s in out.sections] == [school.ids["section_10a"]]


def test_FR_FEE_147_who_may_see_the_picture(school: Any, admin_engine: Engine) -> None:
    key = _exam(school)
    for role in ("principal", "accountant", "auditor_readonly", "owner"):
        assert _view(school, key, role).exam.key == key
    for role in ("class_teacher", "office_staff", "office_admin"):
        with pytest.raises(Forbidden):
            _view(school, key, role)
    F.set_setting(admin_engine, school.tenant_id, enabled=False)
    try:
        with pytest.raises(NotFound) as caught:
            _view(school, key)
    finally:
        F.set_setting(admin_engine, school.tenant_id, enabled=True)
    assert getattr(caught.value, "code", None) == "module_hidden"


def test_FR_FEE_150_151_prints(school: Any, api: Any, admin_engine: Engine) -> None:
    key = _exam(school)
    _family(school, 1)
    accountant = school.people["accountant"]
    page = api.call(accountant, "GET", f"/api/v1/fees/before-exams/print?exam={key}")
    assert page.status_code == 200, page.text
    assert page.headers["content-type"].startswith("text/html")
    assert "style-src 'sha256-" in page.headers["Content-Security-Policy"]
    assert page.headers["Cache-Control"] == "no-store"
    assert "Information only" in page.text
    assert "Synthetica Fee Student" in page.text
    summary = api.call(
        school.people["principal"], "GET", f"/api/v1/fees/before-exams/summary/print?exam={key}"
    )
    assert summary.status_code == 200, summary.text
    assert "Synthetica Fee Student" not in summary.text
    assert "₹" not in summary.text
    assert "Families with dues" in summary.text
    events = W.audit_events(admin_engine, school.tenant_id, "fee.before_exams.printed")
    assert [e["summary"]["print"] for e in events[-2:]] == ["list", "summary"]
    assert "Synthetica" not in str(events[-2:])
    teacher = api.call(
        school.people["class_teacher"], "GET", f"/api/v1/fees/before-exams/print?exam={key}"
    )
    assert teacher.status_code == 403


def test_FR_FEE_143_api_view_and_bad_keys(school: Any, api: Any) -> None:
    key = _exam(school)
    accountant = school.people["accountant"]
    res = api.call(accountant, "GET", f"/api/v1/fees/before-exams?exam={key}")
    assert res.status_code == 200, res.text
    assert res.headers["Cache-Control"] == "no-store"
    assert res.json()["exam"]["kind"] == "exam"
    assert api.call(accountant, "GET", "/api/v1/fees/before-exams?exam=nope").status_code == 422
    unknown = f"/api/v1/fees/before-exams?exam=exam:{uuid.uuid4()}"
    assert api.call(accountant, "GET", unknown).status_code == 404
    choices = api.call(accountant, "GET", "/api/v1/fees/before-exams/exams")
    assert key in [x["key"] for x in choices.json()["items"]]


def test_FR_FEE_158_families_join_students_sharing_a_guardian(school: Any) -> None:
    a, b, c = (F.student(school) for _ in range(3))
    g1 = SW.add_guardian(school, a, full_name="Synthetica Link One")
    SW.add_guardian(school, b, guardian_id=g1)
    g2 = SW.add_guardian(school, b, full_name="Synthetica Link Two")
    SW.add_guardian(school, c, guardian_id=g2)  # a-b by g1, b-c by g2: one family
    lone = F.student(school)
    with tenant_session(school.tenant_id) as s:
        out = exam_dues.families(s, [a, b, c, lone])
    assert out[a] == out[b] == out[c] == min(a, b, c)
    assert out[lone] == lone
