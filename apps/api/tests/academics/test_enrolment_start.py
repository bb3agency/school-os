"""Real enrolment start dates and attendance before them (FT-09, audit YA-06; lead decision D84;
FR-ATT-010..FR-ATT-016; invariant 6: the admission register itself is never changed).
Synthetic school from ``tests/insights/support.py``, built for this module.
"""

from __future__ import annotations

import datetime as dt
import uuid
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.academics import service as academics
from app.academics.schemas import AttendanceEntryIn, AttendanceWrite, SheetIn
from app.core.db import tenant_session
from app.core.errors import NotFound, PreconditionFailed, ValidationFailed
from app.students import service as students
from app.students.schemas import EnrollmentEnd, EnrollmentIn, StudentCreate, ValueIn

pytestmark = pytest.mark.db

YEAR = SimpleNamespace(starts_on=dt.date(2026, 6, 1), ends_on=dt.date(2027, 3, 31))


def _support() -> Any:
    import sys

    return sys.modules["sos_test_insights_support"]


S = _support()
SW = S.SW


@pytest.fixture(scope="module")
def own(world: Any, admin_engine: Engine) -> Any:
    return S.insights_school(admin_engine)


@pytest.mark.parametrize(
    ("admitted", "onboarding", "expected"),
    [
        (dt.date(2026, 11, 2), False, (dt.date(2026, 11, 2), True)),
        (dt.date(2026, 11, 2), True, (dt.date(2026, 11, 2), True)),
        (dt.date(2026, 6, 1), True, (dt.date(2026, 6, 1), True)),
        (dt.date(2019, 6, 12), True, (dt.date(2026, 6, 1), False)),
        (dt.date(2019, 6, 12), False, (dt.date(2026, 6, 1), False)),
        (None, True, (dt.date(2026, 6, 1), False)),
        (None, False, (None, False)),
    ],
)
def test_FR_ATT_010_initial_start_rule(
    admitted: dt.date | None, onboarding: bool, expected: tuple[dt.date | None, bool]
) -> None:
    assert students.initial_start(YEAR, admitted, onboarding=onboarding) == expected


def _create(
    school: Any, key: str, *, admitted: dt.date | None, onboarding: bool, section: str
) -> uuid.UUID:
    SW.configure_keyring()
    values = SW.identity_values(
        f"Synthetica {key} Rao", "2012-03-14", "Synthetic Father", "Synthetic Mother"
    )
    values.append(
        ValueIn(attribute_key="admission_no", source="admission_register", value=f"SYN-{key}")
    )
    if admitted is not None:
        values.append(
            ValueIn(
                attribute_key="admission_date",
                source="admission_register",
                value=admitted.isoformat(),
            )
        )
    with tenant_session(school.tenant_id, school.people["owner"].user_id) as db:
        out = students.create_student(
            db,
            SW.admin_ctx(school),
            StudentCreate(values=values, section_id=school.ids[section]),
            onboarding=onboarding,
        )
    return out.id


def _enrolment(school: Any, student_id: uuid.UUID) -> Any:
    with tenant_session(school.tenant_id, school.people["owner"].user_id) as db:
        rows = students.list_enrollments(db, SW.admin_ctx(school), student_id)
    return next(e for e in rows if e.status == "active")


def _mark(school: Any, section: str, student_id: uuid.UUID, day: dt.date) -> Any:
    actor = S.principal_ctx(school)
    body = AttendanceWrite(
        entries=[AttendanceEntryIn(student_id=student_id, on_date=day, status="present")]
    )
    with tenant_session(school.tenant_id, actor.user_id) as db:
        return academics.record_attendance(db, actor, school.ids[section], body)


def test_FR_ATT_011_an_admission_date_inside_the_year_is_an_explicit_start(own: Any) -> None:
    days = S.school_days(12)
    admitted = days[5]
    sid = _create(own, "ADM1", admitted=admitted, onboarding=False, section="section_10a")
    enrolment = _enrolment(own, sid)
    assert (enrolment.started_on, enrolment.started_on_explicit) == (admitted, True)
    with pytest.raises(ValidationFailed) as err:
        _mark(own, "section_10a", sid, days[0])
    assert [e["code"] for e in err.value.errors] == ["before_enrolment"]
    assert _mark(own, "section_10a", sid, admitted).written == 1


def test_FR_ATT_014_implicit_starts_are_not_checked(own: Any) -> None:
    early = S.school_days(30)[0]
    by_hand = _create(own, "HAND", admitted=None, onboarding=False, section="section_10a")
    enrolment = _enrolment(own, by_hand)
    assert (enrolment.started_on, enrolment.started_on_explicit) == (
        academics.today_ist(),
        False,
    )
    assert _mark(own, "section_10a", by_hand, early).written == 1

    onboarded = _create(own, "ONB", admitted=None, onboarding=True, section="section_10a")
    enrolment = _enrolment(own, onboarded)
    assert (enrolment.started_on, enrolment.started_on_explicit) == (dt.date(2026, 6, 1), False)

    old = _create(own, "OLD", admitted=dt.date(2019, 6, 12), onboarding=True, section="section_10a")
    enrolment = _enrolment(own, old)
    assert (enrolment.started_on, enrolment.started_on_explicit) == (dt.date(2026, 6, 1), False)
    assert _mark(own, "section_10a", old, early).written == 1


def test_FR_ATT_011_a_move_keeps_its_date_and_is_checked(own: Any) -> None:
    days = S.school_days(10)
    sid = _create(own, "MOVE", admitted=None, onboarding=True, section="section_10a")
    moved_on = days[4]
    with tenant_session(own.tenant_id, own.people["owner"].user_id) as db:
        out = students.enrol(
            db,
            SW.admin_ctx(own),
            sid,
            EnrollmentIn(section_id=own.ids["section_9c"], started_on=moved_on),
        )
    assert (out.started_on, out.started_on_explicit) == (moved_on, True)
    with pytest.raises(ValidationFailed) as err:
        _mark(own, "section_9c", sid, days[0])
    assert [e["code"] for e in err.value.errors] == ["before_enrolment"]
    assert _mark(own, "section_9c", sid, days[-1]).written == 1


def test_FR_ATT_013_sheet_lists_dates_before_the_start_per_row(
    own: Any, admin_engine: Engine
) -> None:
    days = S.school_days(8)
    sid = _create(own, "SHEET", admitted=days[3], onboarding=False, section="section_10a")
    assert sid
    data = (
        "Adm No," + ",".join(d.strftime("%d/%m/%Y") for d in (days[0], days[5])) + "\n"
        "SYN-SHEET,P,P\n"
    ).encode()
    doc = S.sheet_document(admin_engine, own, data, section_key="section_10a", uploader="principal")
    out = academics.preview_attendance_sheet(
        S.principal_ctx(own), own.ids["section_10a"], SheetIn(document_id=doc)
    )
    assert [(i.row, i.column, i.code) for i in out.issues] == [(2, 2, "before_enrolment")]
    assert [(e.student_id, e.on_date) for e in out.entries] == [(sid, days[5])]


# --- after a student left the section (wave A2, D107; FR-ATT-089..FR-ATT-091) ---------------------


def _leave(school: Any, student_id: uuid.UUID, last_day: dt.date) -> None:
    enrolment = _enrolment(school, student_id)
    with tenant_session(school.tenant_id, school.people["owner"].user_id) as db:
        students.end_enrollment(
            db,
            SW.admin_ctx(school),
            student_id,
            enrolment.id,
            EnrollmentEnd(status="transferred", ended_on=last_day),
            expected_version=enrolment.version,
        )


def _day(school: Any, section: str, day: dt.date, actor: Any | None = None) -> dict[uuid.UUID, Any]:
    who = actor or S.principal_ctx(school)
    with tenant_session(school.tenant_id, who.user_id) as db:
        out = academics.attendance_day(db, who, school.ids[section], day)
    return {s.student.student_id: s for s in out.students}


def _save(school: Any, section: str, actor: Any, *entries: AttendanceEntryIn) -> Any:
    with tenant_session(school.tenant_id, actor.user_id) as db:
        return academics.record_attendance(
            db, actor, school.ids[section], AttendanceWrite(entries=list(entries))
        )


def _entry(
    student_id: uuid.UUID, day: dt.date, status: Any, version: int | None = None
) -> AttendanceEntryIn:
    return AttendanceEntryIn(
        student_id=student_id, on_date=day, status=status, expected_version=version
    )


def test_FR_ATT_089_past_attendance_can_be_corrected_after_the_student_left(
    own: Any, admin_engine: Engine
) -> None:
    days = S.school_days(10)
    sid = _create(own, "LEFT", admitted=None, onboarding=True, section="section_9a")
    _mark(own, "section_9a", sid, days[2])
    _leave(own, sid, days[4])
    ct = S.ct_ctx(own)

    shown = _day(own, "section_9a", days[2], ct)[sid]
    assert (shown.status, shown.version, shown.left_on) == ("present", 1, days[4])
    assert shown.student.full_name == "Synthetica LEFT Rao"
    # The same permission, version check, lock and audit as any correction.
    with pytest.raises(PreconditionFailed):
        _save(own, "section_9a", ct, _entry(sid, days[2], "absent", 0))
    assert _save(own, "section_9a", ct, _entry(sid, days[2], "absent", 1)).written == 1
    assert _day(own, "section_9a", days[2], ct)[sid].status == "absent"
    with admin_engine.connect() as c:
        summary: Any = c.execute(
            text(
                "SELECT summary FROM audit.events WHERE tenant_id = :t "
                "AND action = 'attendance.recorded' ORDER BY seq DESC LIMIT 1"
            ),
            {"t": own.tenant_id},
        ).scalar_one()
    assert (summary["corrected"], summary["first_date"]) == (1, days[2].isoformat())
    # The leaving date is the last day; a later day is refused and does not list the student.
    assert _save(own, "section_9a", ct, _entry(sid, days[4], "present", 0)).written == 1
    with pytest.raises(ValidationFailed) as err:
        _save(own, "section_9a", ct, _entry(sid, days[5], "present"))
    assert [e["code"] for e in err.value.errors] == ["not_in_section"]
    assert sid not in _day(own, "section_9a", days[5], ct)
    # Another section's teacher reaches nothing, and another section is still refused.
    ct9c = S.ct_ctx(own, "ct9c", "section_9c")
    with pytest.raises(NotFound):
        _save(own, "section_9a", ct9c, _entry(sid, days[2], "present"))
    with pytest.raises(ValidationFailed):
        _save(own, "section_9c", ct9c, _entry(sid, days[2], "present"))


def test_FR_ATT_090_after_a_move_each_section_keeps_its_own_days(own: Any) -> None:
    days = S.school_days(10)
    sid = _create(own, "MOVED", admitted=None, onboarding=True, section="section_9a")
    _mark(own, "section_9a", sid, days[1])
    with tenant_session(own.tenant_id, own.people["owner"].user_id) as db:
        students.enrol(
            db,
            SW.admin_ctx(own),
            sid,
            EnrollmentIn(section_id=own.ids["section_9c"], started_on=days[4]),
        )
    principal = S.principal_ctx(own)
    assert _save(own, "section_9a", principal, _entry(sid, days[1], "late", 1)).written == 1
    assert _day(own, "section_9a", days[1])[sid].left_on == days[4] - dt.timedelta(days=1)
    # The day of the move belongs to the new section.
    assert sid not in _day(own, "section_9a", days[4])
    with pytest.raises(ValidationFailed) as err:
        _save(own, "section_9a", principal, _entry(sid, days[4], "present"))
    assert [e["code"] for e in err.value.errors] == ["not_in_section"]
    assert _day(own, "section_9c", days[4])[sid].left_on is None


def test_FR_ATT_091_a_day_before_the_explicit_start_does_not_list_the_student(own: Any) -> None:
    """The day screen saves every unmarked student it lists, so a later admission on an earlier
    day's list made every correction of that day fail with ``before_enrolment``."""
    days = S.school_days(10)
    sid = _create(own, "LATER", admitted=days[5], onboarding=False, section="section_10a")
    assert sid not in _day(own, "section_10a", days[4])
    assert sid in _day(own, "section_10a", days[5])
    x1 = own.ids["x1"]
    listed = _day(own, "section_10a", days[4])
    assert x1 in listed
    out = _save(
        own,
        "section_10a",
        S.principal_ctx(own),
        *(_entry(s, days[4], "present") for s, row in listed.items() if row.status is None),
    )
    assert out.written >= 1


def test_FR_ATT_089_a_student_who_left_before_an_implicit_start_keeps_marked_days(own: Any) -> None:
    """Keyed in by hand today (implicit start), marked on earlier days, then left: the marked
    days can be corrected; unmarked days before the start are not the student's days here."""
    days = S.school_days(12)
    sid = _create(own, "IMPL", admitted=None, onboarding=False, section="section_10a")
    _mark(own, "section_10a", sid, days[1])
    _leave(own, sid, academics.today_ist())
    principal = S.principal_ctx(own)
    assert sid not in _day(own, "section_10a", academics.today_ist())  # left today, not marked
    assert _day(own, "section_10a", days[1])[sid].status == "present"
    assert sid not in _day(own, "section_10a", days[2])
    assert _save(own, "section_10a", principal, _entry(sid, days[1], "absent", 1)).written == 1
    with pytest.raises(ValidationFailed):
        _save(own, "section_10a", principal, _entry(sid, days[2], "present"))


# --- a paper month that includes a student who left (wave P1, D108; FR-ATT-096) -------------------


def _read_sheet(admin: Engine, school: Any, section: str, text_: str) -> Any:
    doc = S.sheet_document(admin, school, text_.encode(), section_key=section, uploader="principal")
    return academics.preview_attendance_sheet(
        S.principal_ctx(school), school.ids[section], SheetIn(document_id=doc)
    )


def test_FR_ATT_096_a_sheet_matches_a_student_who_left_for_their_days_here(
    own: Any, admin_engine: Engine
) -> None:
    days = S.school_days(8)
    sid = _create(own, "SLEFT", admitted=None, onboarding=True, section="section_10a")
    _leave(own, sid, days[3])
    head = "Adm No," + ",".join(d.strftime("%d/%m/%Y") for d in (days[1], days[3], days[5]))
    out = _read_sheet(admin_engine, own, "section_10a", f"{head}\nSYN-SLEFT,P,A,P\n")
    assert [(i.row, i.column, i.code) for i in out.issues] == [(2, 4, "not_in_section_then")]
    assert [(e.student_id, e.on_date, e.status) for e in out.entries] == [
        (sid, days[1], "present"),
        (sid, days[3], "absent"),
    ]
    # What the preview returns is what the save takes.
    assert _save(own, "section_10a", S.principal_ctx(own), *out.entries).written == 2
    # Another section's sheet still does not know the student.
    other = _read_sheet(admin_engine, own, "section_9c", f"{head}\nSYN-SLEFT,P,A,P\n")
    assert [i.code for i in other.issues] == ["unknown_student"]


# --- the month register after a student left (wave A2, D107; FR-ATT-095) --------------------------


def _month(school: Any, section: str, day: dt.date) -> dict[uuid.UUID, Any]:
    who = S.principal_ctx(school)
    with tenant_session(school.tenant_id, who.user_id) as db:
        out = academics.attendance_month(db, who, school.ids[section], day.strftime("%Y-%m"))
    return {s.student.student_id: s for s in out.students}


def test_FR_ATT_095_the_month_register_lists_a_student_who_left(own: Any) -> None:
    days = S.school_days(10)
    sid = _create(own, "MLEFT", admitted=None, onboarding=True, section="section_9a")
    for day in days[:6]:
        _mark(own, "section_9a", sid, day)
    _save(own, "section_9a", S.ct_ctx(own), _entry(sid, days[1], "absent", 1))
    _leave(own, sid, days[4])  # marked on days[5] too, before the leaving date was entered
    shown = _month(own, "section_9a", days[1])[sid]
    assert shown.left_on == days[4]
    assert shown.student.full_name == "Synthetica MLEFT Rao"
    here = [d for d in days[:5] if d.strftime("%Y-%m") == days[1].strftime("%Y-%m")]
    assert set(shown.days) == {d.isoformat() for d in here}  # nothing after the leaving date
    assert (shown.counts["absent"], shown.counts["present"]) == (1, len(here) - 1)
    assert _month(own, "section_9a", days[1])[own.ids["a1"]].left_on is None
    # A month that starts after they left does not list them.
    assert sid not in _month(own, "section_9a", days[4] + dt.timedelta(days=62))


def test_FR_ATT_095_a_move_shows_the_student_in_both_registers_without_overlap(own: Any) -> None:
    days = S.school_days(10)
    sid = _create(own, "MMOVE", admitted=None, onboarding=True, section="section_9a")
    _mark(own, "section_9a", sid, days[1])
    with tenant_session(own.tenant_id, own.people["owner"].user_id) as db:
        students.enrol(
            db,
            SW.admin_ctx(own),
            sid,
            EnrollmentIn(section_id=own.ids["section_9c"], started_on=days[4]),
        )
    _mark(own, "section_9c", sid, days[4])
    old, new = _month(own, "section_9a", days[1])[sid], _month(own, "section_9c", days[4])[sid]
    assert old.left_on == days[4] - dt.timedelta(days=1)
    assert list(old.days) == [days[1].isoformat()]
    assert (new.left_on, list(new.days)) == (None, [days[4].isoformat()])
