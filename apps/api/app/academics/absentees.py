"""The day's attendance across classes: the strength of each class and who is away (FR-FIT-084).

The office writes this every morning: so many on the roll, so many present, and the names of the
children to ask after. Until now it meant opening every class's register. ``attendance.read`` in
the caller's scope (a class teacher sees their sections); a student is named only to someone who
also holds ``student.read_basic`` for them, as on the register itself. Read only, nothing stored,
no phone number; logs carry counts.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections import Counter
from typing import Final

from sqlalchemy.orm import Session

from app.academics import calendar_service as cal_service
from app.academics import repository as repo
from app.academics.absentees_schemas import AwayStudentOut, DayAttendanceOut, DaySectionOut
from app.academics.completeness import _current_year, _error, _today
from app.academics.config import HALF_DAY
from app.academics.schemas import RosterStudentOut
from app.authz.context import UserContext
from app.authz.scope import visible_sections
from app.core.errors import ValidationFailed
from app.core.logging import get_logger
from app.students import service as students
from app.tenancy import service as tenancy

ATTENDANCE_READ: Final = "attendance.read"
AWAY: Final = ("absent", "leave", HALF_DAY, "late")
STREAK_LOOKBACK_DAYS: Final = 60
"""How far back "absent N days in a row" looks; a longer run shows the days found there."""

log = get_logger(__name__)


def _roll_key(roll: str | None) -> tuple[int, int, str]:
    if roll is None:
        return (2, 0, "")
    digits = roll.strip()
    return (0, int(digits), digits) if digits.isdecimal() else (1, 0, digits.casefold())


def _runs(session: Session, absent: list[uuid.UUID], day: dt.date) -> dict[uuid.UUID, int]:
    """Student -> marked days absent in a row up to ``day``."""
    marks: dict[uuid.UUID, dict[dt.date, str]] = {}
    since = day - dt.timedelta(days=STREAK_LOOKBACK_DAYS)
    for sid, on_date, status in cal_service.working_marks(session, absent, since=since):
        if on_date <= day:
            marks.setdefault(sid, {})[on_date] = status
    out: dict[uuid.UUID, int] = {}
    for sid, days in marks.items():
        run = 0
        for on_date in sorted(days, reverse=True):
            if days[on_date] != "absent":
                break
            run += 1
        out[sid] = run
    return out


def day_attendance(
    session: Session, ctx: UserContext, on_date: dt.date | None = None
) -> DayAttendanceOut:
    """Per section of the current year the caller reaches: on the roll, present, late, half day,
    absent, on leave, not marked; and every student who is not simply present, with how many
    days in a row they are absent. 409 ``no_current_year``; 422 ``future_date`` /
    ``date_out_of_range``."""
    year = _current_year(session)
    day = on_date or _today()
    if day > _today():
        raise ValidationFailed([_error("date", "future_date")])
    if not year.starts_on <= day <= year.ends_on:
        raise ValidationFailed([_error("date", "date_out_of_range")])
    classes = {c.id: c for c in tenancy.list_classes(session)}
    sections = sorted(
        visible_sections(
            ctx,
            ATTENDANCE_READ,
            tenancy.list_sections(session, academic_year_id=year.id, include_archived=False),
        ),
        key=lambda s: (classes[s.class_id].sort_order if s.class_id in classes else 0, s.name),
    )
    labels = {
        s.id: f"{classes[s.class_id].code if s.class_id in classes else '?'}-{s.name}"
        for s in sections
    }
    reach = (
        set(
            students.list_students_in_scope(
                session, ctx, section_ids=list(labels), permissions=(ATTENDANCE_READ,)
            )
        )
        if labels
        else set()
    )
    rolls: dict[uuid.UUID, dict[uuid.UUID, str | None]] = {sid: {} for sid in labels}
    for e in (
        students.enrolled_in_sections(
            session, academic_year_id=year.id, section_ids=list(labels), promoted=False
        )
        if labels
        else []
    ):
        starts = e.started_on if e.started_on_explicit else None
        if e.student_id in reach and (starts is None or starts <= day):
            rolls[e.section_id][e.student_id] = e.roll_no
    marks = {
        (m.section_id, m.student_id): m.status
        for m in repo.day_marks(session, day, list(labels))
        if m.student_id in rolls.get(m.section_id, {})
    }
    cal = cal_service.year_calendar(session, year)
    rows: list[DaySectionOut] = []
    for s in sections:
        roll = rolls[s.id]
        by = Counter(marks[(s.id, sid)] for sid in roll if (s.id, sid) in marks)
        rows.append(
            DaySectionOut(
                section_id=s.id,
                label=labels[s.id],
                students=len(roll),
                present=by["present"],
                late=by["late"],
                half_day=by[HALF_DAY],
                absent=by["absent"],
                leave=by["leave"],
                not_marked=len(roll) - by.total(),
                working=cal.day(day, s.class_id).working if cal is not None else None,
            )
        )
    away = {key: status for key, status in marks.items() if status in AWAY}
    values = students.canonical_values(
        session, [sid for _, sid in away], ["full_name", "admission_no"]
    )
    runs = _runs(session, [sid for (_, sid), status in away.items() if status == "absent"], day)
    order = {section_id: i for i, section_id in enumerate(labels)}
    people: list[AwayStudentOut] = []
    for (section_id, sid), status in away.items():
        vals = values.get(sid, {})
        name, adm = vals.get("full_name"), vals.get("admission_no")
        people.append(
            AwayStudentOut(
                student=RosterStudentOut(
                    student_id=sid,
                    full_name=name.value if name else None,
                    admission_no=adm.value if adm else None,
                    roll_no=rolls[section_id][sid],
                ),
                section_id=section_id,
                section_label=labels[section_id],
                status=status,
                days_in_a_row=runs.get(sid, 0),
            )
        )
    people.sort(
        key=lambda p: (
            order[p.section_id],
            _roll_key(p.student.roll_no),
            (p.student.full_name or "").casefold(),
        )
    )
    log.info("academics.day_attendance_read", count=len(people))
    return DayAttendanceOut(
        on_date=day,
        school_name=tenancy.school_display_name(session),
        sections=rows,
        away=people,
    )
