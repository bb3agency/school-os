"""Wave N1-5: half days, the register's totals and the day across classes (FR-FIT-080..FR-FIT-084).
Synthetic data only."""

from __future__ import annotations

import datetime as dt
import sys
from collections.abc import Callable
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, text

from app.academics import absentees
from app.academics import service as academics
from app.academics.config import load_config, whole_days
from app.academics.eligibility_config import assess
from app.academics.school_calendar import load_calendar_config
from app.core.db import tenant_session
from app.core.errors import ValidationFailed
from app.insights import engine as rules
from app.ptm import pack_page


def _support() -> Any:
    return sys.modules["sos_test_insights_support"]


S = _support()


@pytest.fixture(scope="module")
def own(world: Any, admin_engine: Engine) -> Any:
    return S.insights_school(admin_engine, S.W.FIXED_YEAR)


# --- pure ----------------------------------------------------------------------------------------


def test_FR_FIT_081_two_half_days_are_one_day_and_one_left_over_counts() -> None:
    assert [whole_days(10, half) for half in (0, 1, 2, 3)] == [10, 11, 11, 12]
    summary = academics.AttendanceSummary(
        first_day=dt.date(2026, 6, 12),
        last_day=dt.date(2026, 7, 31),
        working_days=20,
        present=10,
        late=2,
        leave=1,
        absent=4,
        not_marked=0,
        marks_on_days_off=0,
        half_day=3,
    )
    assert summary.marked == 20
    assert summary.days_present({"present", "late"}) == 14


def test_FR_FIT_081_the_board_percentage_counts_a_half_day_as_half() -> None:
    """74 full days and 2 half days of 100 reach the 75% of the board's rule; 74 alone do not."""

    def status(full: int, half: int) -> str:
        return assess(
            attended=whole_days(full, half),
            counted_days=100,
            window_days=100,
            threshold=75,
            relaxation=15,
            margin=0,
        ).status

    assert status(74, 2) == "eligible"
    assert status(74, 0) == "short"


def test_FR_FIT_081_early_warning_counts_half_and_a_half_day_ends_a_run() -> None:
    day = dt.date(2026, 9, 1)
    marks = [
        rules.Mark(day + dt.timedelta(days=i), status)
        for i, status in enumerate(["present", "half_day", "absent", "absent"])
    ]
    assert rules._rate(marks) == (37.5, 4)
    assert rules._streak(marks)[0] == 2
    assert rules._streak([*marks, rules.Mark(day + dt.timedelta(days=9), "half_day")])[0] == 0


def test_FR_FIT_081_the_ptm_pack_prints_half_days_as_the_register_does() -> None:
    row = pack_page.AttendanceRow(
        roll_no="1",
        student_name="Synthetica",
        working_days=20,
        present=10,
        late=1,
        absent=4,
        leave=0,
        half_day=3,
    )
    assert pack_page._days_present(row) == "12½"
    assert pack_page._pct(row) == "62.5%"  # FR-QA5-060: as the register, not rounded to 62


def test_FR_FIT_080_the_sheet_reads_the_registers_ways_of_writing_a_half_day() -> None:
    codes = load_config().attendance.codes
    assert {codes[c] for c in ("hd", "half day", "1/2", "½", "p/a", "a/p")} == {"half_day"}
    assert "h" not in codes  # many registers write H for a holiday


def test_FR_FIT_087_vacations_as_reported_for_2026_27_and_the_minority_schools_set() -> None:
    sets = {g.key: {i.key: i for i in g.items} for g in load_calendar_config().suggestions.sets}
    ap, minority = sets["andhra_pradesh"], sets["andhra_pradesh_minority"]
    dasara, sankranti = ap["dasara_vacation_2026"], ap["sankranti_vacation_2027"]
    assert (dasara.starts_on, dasara.ends_on) == (dt.date(2026, 10, 12), dt.date(2026, 10, 21))
    assert (sankranti.starts_on, sankranti.ends_on) == (dt.date(2027, 1, 11), dt.date(2027, 1, 17))
    christmas = minority["christmas_vacation_minority_2026"]
    assert (christmas.starts_on, christmas.ends_on) == (
        dt.date(2026, 12, 20),
        dt.date(2026, 12, 27),
    )
    assert load_calendar_config().suggestions.verified is False


# --- with the database ---------------------------------------------------------------------------


@pytest.mark.db
def test_FR_FIT_080_half_day_is_saved_and_FR_FIT_083_the_register_totals_up_to_the_month(
    own: Any,
) -> None:
    july = [dt.date(2026, 7, d) for d in (1, 2, 3)]
    august = [dt.date(2026, 8, 3), dt.date(2026, 8, 4)]
    S.record(own, "section_9a", {own.ids["a1"]: ["present", "half_day", "absent"]}, july)
    S.record(own, "section_9a", {own.ids["a1"]: ["half_day", "late"]}, august)
    actor = S.ct_ctx(own)
    with tenant_session(own.tenant_id, actor.user_id) as db:
        day = academics.attendance_day(db, actor, own.ids["section_9a"], july[1])
        first = academics.attendance_month(db, actor, own.ids["section_9a"], "2026-07")
        second = academics.attendance_month(db, actor, own.ids["section_9a"], "2026-08")
        summary = academics.attendance_summary(db, [own.ids["a1"]], own.ids["year"])
        period = academics.attendance_period(
            db, actor, own.ids["section_9a"], july[0], august[-1]
        ).students[0]
    assert day.counts["half_day"] == 1

    def a1(out: Any) -> Any:
        return next(s for s in out.students if s.student.student_id == own.ids["a1"])

    assert a1(first).counts == {
        "present": 1,
        "absent": 1,
        "late": 0,
        "half_day": 1,
        "leave": 0,
    }
    assert a1(first).to_date.days_present == 1.5
    assert a1(second).to_date.days_present == 3.0  # July's 1½ and August's 1½
    assert a1(second).to_date.working_days is None  # no calendar yet
    assert summary[own.ids["a1"]].days_present({"present", "late"}) == 3
    assert period.half_day == 2


@pytest.mark.db
def test_FR_FIT_084_the_day_across_classes_names_who_is_away_in_scope(own: Any) -> None:
    days = [dt.date(2026, 9, d) for d in (7, 8, 9)]
    S.record(
        own,
        "section_9a",
        {own.ids["a1"]: ["absent", "absent", "absent"], own.ids["a2"]: ["present"] * 3},
        days,
    )
    S.record(own, "section_9c", {own.ids["c1"]: ["half_day"]}, days[-1:])
    principal = S.principal_ctx(own)
    with tenant_session(own.tenant_id, principal.user_id) as db:
        out = absentees.day_attendance(db, principal, days[-1])
    by = {s.label: s for s in out.sections}
    nine_a = next(s for s in out.sections if s.section_id == own.ids["section_9a"])
    assert (nine_a.students, nine_a.present, nine_a.absent, nine_a.not_marked) == (2, 1, 1, 0)
    ten = next(s for s in out.sections if s.section_id == own.ids["section_10a"])
    assert (ten.students, ten.not_marked) == (1, 1)
    assert len(by) == len(out.sections)
    assert [(p.student.student_id, p.status, p.days_in_a_row) for p in out.away] == [
        (own.ids["a1"], "absent", 3),
        (own.ids["c1"], "half_day", 0),
    ]
    assert out.away[0].student.full_name
    # A class teacher: their own section only.
    teacher = S.ct_ctx(own)
    with tenant_session(own.tenant_id, teacher.user_id) as db:
        mine = absentees.day_attendance(db, teacher, days[-1])
    assert [s.section_id for s in mine.sections] == [own.ids["section_9a"]]
    assert [p.student.student_id for p in mine.away] == [own.ids["a1"]]
    with (
        tenant_session(own.tenant_id, principal.user_id) as db,
        pytest.raises(ValidationFailed) as err,
    ):
        absentees.day_attendance(db, principal, S.W.FIXED_YEAR[0] - dt.timedelta(days=1))
    assert [e["code"] for e in err.value.errors] == ["date_out_of_range"]


@pytest.mark.db
def test_FR_FIT_084_route_is_for_attendance_readers_and_never_shows_another_school(
    own: Any, school: Any, api: Any
) -> None:
    path = "/api/v1/attendance/day"
    params = {"date": "2026-09-09"}
    # Its own record of the day, not the one the test above may have made first (FR-QA5-135).
    S.record(own, "section_9a", {own.ids["a1"]: ["absent"]}, [dt.date(2026, 9, 9)])
    mine = api.call(own.people["office_admin"], "GET", path, params=params)
    assert mine.status_code == 200, mine.text
    ids = {p["student"]["student_id"] for p in mine.json()["away"]}
    assert str(own.ids["a1"]) in ids
    assert api.call(own.people["teacher"], "GET", path, params=params).status_code == 403
    other = api.call(school.people["principal"], "GET", path)
    assert other.status_code in {200, 422}
    assert str(own.ids["a1"]) not in other.text


@pytest.mark.db
def test_FR_FIT_080_migration_goes_up_and_down(
    test_database: object, make_alembic_config: Callable[[str], Config]
) -> None:
    url = test_database.create_fresh("schoolos_migration_n1_daily")  # type: ignore[attr-defined]
    cfg = make_alembic_config(url)

    def check() -> str:
        engine = create_engine(url)
        with engine.connect() as c:
            row = c.execute(
                text(
                    "SELECT pg_get_constraintdef(con.oid), con.convalidated, t.relforcerowsecurity "
                    "FROM pg_constraint con JOIN pg_class t ON t.oid = con.conrelid "
                    "WHERE con.conname = 'attendance_marks_status_check'"
                )
            ).one()
        engine.dispose()
        assert row[1]
        assert row[2]
        return str(row[0])

    command.upgrade(cfg, "0154_n1_daily")
    assert "half_day" in check()
    command.downgrade(cfg, "-1")
    assert "half_day" not in check()
    command.upgrade(cfg, "0154_n1_daily")
    assert "half_day" in check()
