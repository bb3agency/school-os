"""A school's day-to-day records for ``make seed-synthetic``: recent attendance, exams with
marks, report cards for a locked exam, parent-teacher meetings and TC requests (wave F15,
FR-SEED-024..028). NEVER real data. Local and CI only (:mod:`app.devtools.seed_synthetic` checks
``SOS_ENV`` first).

The demo school (``make seed-demo``) had these and the synthetic schools did not, so the
attendance, marks, report card, PTM and TC screens of a ``make seed-synthetic`` stack were empty.
Every write goes through the owning module's public functions (``academics.service`` with its
scheme and report card services, ``ptm.service``, ``certificates.tc_requests``) in a
``tenant_session`` as a synthetic member holding the permission, so RLS, validation and the school
audit chain apply as for the office. The demo's code paths are reused where they fit
(:func:`app.devtools.demo_modules.section_attendance` and `ensure_ptm`,
:func:`app.devtools.demo.demo_mark`):

- **Attendance** (principal, office admin; FR-SEED-024): the demo's weekly calendar pattern
  (Sundays and the second Saturday off) when the year has no calendar; every section, the
  school's working days of the
  last :data:`ATTENDANCE_DAYS` calendar days up to yesterday (IST); today is left for the class
  teacher. Statuses are a pure function of the school, the child and the day.
- **Exams and marks** (exam coordinator; FR-SEED-025): :data:`EXAMS` of the current year and
  marks for every section of :data:`MARKS_CLASSES` in the first :data:`SUBJECTS_PER_CLASS`
  subjects of the class catalogue (the board's default subjects of FR-SEED-020; the demo's
  subject names when a class has no catalogue); the second exam is left unstarted in the last
  :data:`UNSTARTED_SECTIONS` sections so the completeness page has work.
- **Report cards** (principal, exam coordinator; FR-SEED-026): the board's assessment scheme
  (:data:`BOARD_SCHEMES`) for the marks classes it covers, the first exam tagged with its first
  exam type and locked, and the term's cards generated for the first two sections with marks;
  the principal approves the first batch, the second waits for approval.
- **Parent-teacher meetings** (office admin; FR-SEED-027): :data:`MEETINGS`, each on the first
  working day at least so many days ahead, with a slot for every child.
- **TC requests** (office admin; FR-SEED-028): :data:`TC_REQUESTS` for Class X children, left
  received (one of them overdue), in preparation and cancelled with a reason. Issuing a TC is
  left to be done live (it needs the principal's approval of the certificate).

Steps that need students are skipped when the school has none (``--profile none``). Dates come
from the plan's academic year, attendance and meetings from today's IST date. Idempotent: the
calendar when the year has none, exams by name, marks when the section has none for the exam,
a class scheme when the class has none, the tag and lock when not done, a batch when the
section has none for the term, meetings by title, TC requests when the school has any.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections import Counter
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Final, Literal

from sqlalchemy.orm import Session

from app.academics import report_cards, subject_catalogue
from app.academics import scheme_service as schemes
from app.academics import service as academics
from app.academics.report_card_schemas import ClassSchemeWrite, ExamAssessmentIn
from app.academics.schemas import CalendarPatternIn, ExamCreate, MarkIn, MarksWrite
from app.certificates import service as certificates
from app.certificates import tc_requests
from app.certificates.schemas import TcRequestIn, TcRequestStatusIn
from app.core.db import tenant_session
from app.devtools import academics_seeder, demo, demo_modules, seeder
from app.devtools.finance_seeder import Actor
from app.devtools.plan import TenantPlan
from app.ptm import service as ptm
from app.tenancy import service as tenancy
from app.tenancy.schemas import AcademicYearOut

# FR-SEED-024 attendance
ATTENDANCE_DAYS: Final = 14


# FR-SEED-025 exams and marks
@dataclass(frozen=True, slots=True)
class ExamSpec:
    name: str
    days_after_year_start: int


EXAMS: Final = (
    ExamSpec("Unit test 1 (synthetic)", 49),
    ExamSpec("Quarterly exam (synthetic)", 112),
)
MARKS_CLASSES: Final = ("VI", "VII", "VIII", "IX", "X")
SUBJECTS_PER_CLASS: Final = 5
UNSTARTED_SECTIONS: Final = 2
HUNDRED: Final = Decimal(100)

# FR-SEED-026 report cards: the board's scheme and the first exam's type in it.
BOARD_SCHEMES: Final[dict[str, tuple[str, str]]] = {
    "BSEAP": ("bseap-cce", "FA1"),
    "CISCE": ("cisce", "IA1"),
    "CBSE": ("cbse-secondary", "PT1"),
}
CARD_PERIOD: Final = "T1"
CARD_BATCHES: Final = 2


# FR-SEED-027 parent-teacher meetings
@dataclass(frozen=True, slots=True)
class MeetingSpec:
    title: str
    class_code: str
    days_ahead: int


MEETINGS: Final = (
    MeetingSpec("Term 1 parent-teacher meeting, Class X (synthetic)", "X", 7),
    MeetingSpec("Term 1 parent-teacher meeting, Class V (synthetic)", "V", 14),
)


# FR-SEED-028 TC requests
@dataclass(frozen=True, slots=True)
class TcSpec:
    days_ago: int
    channel: Literal["paper", "phone", "in_person", "other"]
    leaving_reason: Literal["parent_request", "parent_transferred", "course_completed", "other"]
    move_to: Literal["in_preparation", "cancelled"] | None


TC_CLASS: Final = "X"
TC_REQUESTS: Final = (
    TcSpec(12, "paper", "parent_transferred", None),
    TcSpec(9, "in_person", "parent_request", "in_preparation"),
    TcSpec(3, "phone", "parent_transferred", None),
    TcSpec(6, "other", "parent_request", "cancelled"),
)
TC_CANCEL_REASON: Final = "Synthetic: the family decided to stay at the school."


def _year(session: Session) -> AcademicYearOut:
    year = tenancy.get_current_academic_year(session)
    if year is None:
        raise seeder.SeedError("the school has no current academic year")
    return year


def _sections(session: Session, year_id: uuid.UUID, codes: tuple[str, ...]) -> list[uuid.UUID]:
    """The year's sections of ``codes``, in class and section order."""
    order = {code: i for i, code in enumerate(codes)}
    classes = {c.id: c.code for c in tenancy.list_classes(session) if c.code in order}
    found = [
        s
        for s in tenancy.list_sections(session, academic_year_id=year_id, include_archived=False)
        if s.class_id in classes
    ]
    found.sort(key=lambda s: (order[classes[s.class_id]], s.name))
    return [s.id for s in found]


# --- FR-SEED-024 attendance ----------------------------------------------------------------------


def _ensure_calendar(plan: TenantPlan, actor: Actor, created: Counter[str]) -> None:
    """The demo's weekly pattern (Sundays and the second Saturday off) when the year has no
    calendar: attendance is taken on the calendar's working days only (FR-CAL-010)."""
    with tenant_session(plan.tenant_id, actor.user_id) as session:
        year = _year(session)
        if academics.get_calendar(session, actor.ctx, year.id).set_up:
            return
        academics.set_pattern(
            session,
            actor.ctx,
            year.id,
            CalendarPatternIn(
                weekly_off=list(demo.CALENDAR_WEEKLY_OFF),
                saturdays_off=list(demo.CALENDAR_SATURDAYS_OFF),
            ),
            expected_version=0,
        )
        created["calendars"] += 1


def _ensure_attendance(plan: TenantPlan, actor: Actor, created: Counter[str]) -> None:
    with tenant_session(plan.tenant_id, actor.user_id) as session:
        year = _year(session)
        sections = _sections(session, year.id, tuple(c.code for c in tenancy.list_classes(session)))
    yesterday = min(academics.today_ist() - dt.timedelta(days=1), year.ends_on)
    since = yesterday - dt.timedelta(days=ATTENDANCE_DAYS - 1)
    if yesterday < year.starts_on:
        return
    for section_id in sections:
        with tenant_session(plan.tenant_id, actor.user_id) as session:
            created["attendance_marks"] += demo_modules.section_attendance(
                session, plan, actor, section_id, year, yesterday, board_class=False, since=since
            )


# --- FR-SEED-025 exams and marks -----------------------------------------------------------------


def _ensure_exams(session: Session, actor: Actor, created: Counter[str]) -> list[uuid.UUID]:
    year = _year(session)
    held = {e.name: e.id for e in academics.list_exams(session, actor.ctx, year.id)}
    out: list[uuid.UUID] = []
    for spec in EXAMS:
        if spec.name not in held:
            held_on = min(
                year.starts_on + dt.timedelta(days=spec.days_after_year_start), year.ends_on
            )
            held[spec.name] = academics.create_exam(
                session, actor.ctx, ExamCreate(name=spec.name, held_on=held_on)
            ).id
            created["exams"] += 1
        out.append(held[spec.name])
    return out


def _class_subjects(
    session: Session, actor: Actor, year_id: uuid.UUID
) -> dict[uuid.UUID, list[tuple[str, Decimal]]]:
    """Per class: the first catalogue subjects (name, maximum marks) that are not optional."""
    out: dict[uuid.UUID, list[tuple[str, Decimal]]] = {}
    for row in subject_catalogue.catalogue(session, actor.ctx, year_id).classes:
        usable = [
            s
            for s in sorted(row.subjects, key=lambda s: s.position)
            if not s.optional and not s.retired
        ]
        out[row.class_id] = [(s.name, s.max_marks) for s in usable[:SUBJECTS_PER_CLASS]]
    return out


def _scaled(value: Decimal, max_marks: Decimal) -> Decimal:
    if max_marks == HUNDRED:
        return value
    return (value * max_marks / HUNDRED).quantize(Decimal(1), rounding=ROUND_HALF_UP)


def _ensure_marks(plan: TenantPlan, actor: Actor, created: Counter[str]) -> None:
    with tenant_session(plan.tenant_id, actor.user_id) as session:
        year = _year(session)
        exam_ids = _ensure_exams(session, actor, created)
        sections = _sections(session, year.id, MARKS_CLASSES)
        by_class = _class_subjects(session, actor, year.id)
        class_of = {
            s.id: s.class_id
            for s in tenancy.list_sections(session, academic_year_id=year.id, include_archived=True)
        }
    default = [(name, demo.MARKS_MAX) for name in demo.MARKS_SUBJECTS]
    for exam_index, exam_id in enumerate(exam_ids):
        for position, section_id in enumerate(sections):
            if exam_index > 0 and position >= len(sections) - UNSTARTED_SECTIONS:
                continue  # the second exam is not started here yet (completeness)
            subjects = by_class.get(class_of[section_id]) or default
            with tenant_session(plan.tenant_id, actor.user_id) as session:
                grid = academics.section_marks(session, actor.ctx, section_id, exam_id)
                if grid.subjects or not grid.students or grid.exam.locked:
                    continue  # entered on an earlier run, or no children
                entries: list[MarkIn] = []
                for row in grid.students:
                    pupil = row.student
                    key = f"{plan.tenant_id}:{pupil.admission_no or pupil.student_id}"
                    for name, max_marks in subjects:
                        mark = demo.demo_mark(key, exam_index, name)
                        entries.append(
                            MarkIn(
                                student_id=pupil.student_id,
                                subject=name,
                                max_marks=max_marks,
                                marks=None
                                if mark.marks is None
                                else _scaled(mark.marks, max_marks),
                                absent=mark.absent,
                            )
                        )
                out = academics.record_marks(
                    session, actor.ctx, section_id, exam_id, MarksWrite(entries=entries)
                )
                created["marks"] += out.written


# --- FR-SEED-026 report cards --------------------------------------------------------------------


def _board_scheme(plan: TenantPlan) -> tuple[str, str] | None:
    return next((BOARD_SCHEMES[b] for b in plan.boards if b in BOARD_SCHEMES), None)


def _ensure_schemes(plan: TenantPlan, actor: Actor, scheme_key: str, created: Counter[str]) -> None:
    with tenant_session(plan.tenant_id, actor.user_id) as session:
        year = _year(session)
        wanted = {c.id for c in tenancy.list_classes(session) if c.code in MARKS_CLASSES}
        for row in schemes.class_schemes(session, actor.ctx, year.id).classes:
            if row.scheme_key or row.class_id not in wanted or scheme_key not in row.suggested:
                continue
            schemes.set_class_scheme(
                session,
                actor.ctx,
                year.id,
                row.class_id,
                ClassSchemeWrite(scheme_key=scheme_key),
                expected_version=row.version or None,
            )
            created["class_schemes"] += 1


def _ensure_card_exam(
    plan: TenantPlan, actor: Actor, scheme: tuple[str, str], created: Counter[str]
) -> None:
    scheme_key, exam_type = scheme
    with tenant_session(plan.tenant_id, actor.user_id) as session:
        year = _year(session)
        exam = next(
            e for e in academics.list_exams(session, actor.ctx, year.id) if e.name == EXAMS[0].name
        )
        if exam.exam_type is None and not exam.locked:
            exam = academics.set_exam_assessment(
                session,
                actor.ctx,
                exam.id,
                ExamAssessmentIn(scheme_key=scheme_key, exam_type=exam_type),
                expected_version=exam.version,
            )
            created["exam_tags"] += 1
        if not exam.locked:
            academics.lock_exam(session, actor.ctx, exam.id)
            created["exam_locks"] += 1


def _marked_sections(session: Session, actor: Actor, year_id: uuid.UUID) -> list[uuid.UUID]:
    """Sections of the marks classes with marks in the first exam, in class and section order."""
    exam = next(
        (e for e in academics.list_exams(session, actor.ctx, year_id) if e.name == EXAMS[0].name),
        None,
    )
    if exam is None:
        return []
    return [
        sid
        for sid in _sections(session, year_id, MARKS_CLASSES)
        if academics.section_marks(session, actor.ctx, sid, exam.id).subjects
    ]


def _ensure_report_cards(plan: TenantPlan, created: Counter[str]) -> None:
    scheme = _board_scheme(plan)
    if scheme is None:
        return
    principal = seeder.actor(plan, "principal")
    coordinator = seeder.actor(plan, "exam_coordinator")
    with tenant_session(plan.tenant_id, coordinator.user_id) as session:
        if not _marked_sections(session, coordinator, _year(session).id):
            return  # no students (--profile none): nothing to tag, lock or print
    _ensure_schemes(plan, principal, scheme[0], created)
    _ensure_card_exam(plan, coordinator, scheme, created)
    with tenant_session(plan.tenant_id, coordinator.user_id) as session:
        year = _year(session)
        with_scheme = {
            row.class_id
            for row in schemes.class_schemes(session, coordinator.ctx, year.id).classes
            if row.scheme_key == scheme[0]
        }
        class_of = {
            s.id: s.class_id
            for s in tenancy.list_sections(session, academic_year_id=year.id, include_archived=True)
        }
        picked = [
            sid
            for sid in _marked_sections(session, coordinator, year.id)
            if class_of[sid] in with_scheme
        ][:CARD_BATCHES]
        batches = {
            b.section.id: b
            for b in report_cards.list_batches(session, coordinator.ctx, year.id).batches
            if b.period == CARD_PERIOD
        }
    for position, section_id in enumerate(picked):
        batch = batches.get(section_id)
        if batch is None:
            with tenant_session(plan.tenant_id, coordinator.user_id) as session:
                detail = report_cards.generate(session, coordinator.ctx, section_id, CARD_PERIOD)
            created["report_card_batches"] += 1
            status, batch_id, version = detail.status, detail.id, detail.version
        else:
            status, batch_id, version = batch.status, batch.id, batch.version
        if position == 0 and status != "approved":
            with tenant_session(plan.tenant_id, principal.user_id) as session:
                report_cards.approve(session, principal.ctx, batch_id, expected_version=version)
            created["report_card_approvals"] += 1


# --- FR-SEED-027 parent-teacher meetings ---------------------------------------------------------


def _ensure_meetings(plan: TenantPlan, actor: Actor, created: Counter[str]) -> None:
    for spec in MEETINGS:
        demo_modules.ensure_ptm(
            plan,
            actor,
            created,
            title=spec.title,
            class_code=spec.class_code,
            days_ahead=spec.days_ahead,
        )


# --- FR-SEED-028 TC requests ---------------------------------------------------------------------


def _ensure_tc_requests(plan: TenantPlan, actor: Actor, created: Counter[str]) -> None:
    with tenant_session(plan.tenant_id, actor.user_id) as session:
        if tc_requests.list_requests(session, actor.ctx, limit=1).data:
            return
        year = _year(session)
        pupils = [
            sid
            for _, ids in academics_seeder._sections_with_students(session, year.id, (TC_CLASS,))
            for sid in ids
        ]
        today = academics.today_ist()
        for spec, student_id in zip(TC_REQUESTS, list(reversed(pupils)), strict=False):
            row = tc_requests.log_request(
                session,
                actor.ctx,
                TcRequestIn(
                    student_id=student_id,
                    received_on=today - dt.timedelta(days=spec.days_ago),
                    channel=spec.channel,
                    leaving_reason=spec.leaving_reason,
                ),
            )
            created["tc_requests"] += 1
            if spec.move_to is not None:
                tc_requests.change_status(
                    session,
                    actor.ctx,
                    row.id,
                    TcRequestStatusIn(
                        status=spec.move_to,
                        reason=TC_CANCEL_REASON if spec.move_to == "cancelled" else None,
                    ),
                    expected_version=row.version,
                )


# --- entry points --------------------------------------------------------------------------------


def seed_activity(plan: TenantPlan) -> dict[str, int]:
    """Seed attendance, marks, report cards, meetings and TC requests. Returns what was created.
    Run after :func:`app.devtools.academics_seeder.seed_academics` (its subject catalogue names
    the papers)."""
    created: Counter[str] = Counter()
    office = seeder.actor(plan, "office_admin")
    _ensure_calendar(plan, seeder.actor(plan, "principal"), created)
    _ensure_attendance(plan, office, created)
    _ensure_marks(plan, seeder.actor(plan, "exam_coordinator"), created)
    _ensure_report_cards(plan, created)
    _ensure_meetings(plan, office, created)
    _ensure_tc_requests(plan, office, created)
    return {k: v for k, v in sorted(created.items()) if v}


def counts(plan: TenantPlan) -> dict[str, int]:
    """Rows of the modules this seed writes (their offboarding counters; counts only)."""
    with tenant_session(plan.tenant_id) as session:
        found: dict[str, int] = {
            **academics.tenant_data_counts(session),
            **ptm.tenant_data_counts(session),
            **certificates.tenant_data_counts(session),
        }
    return {table: n for table, n in sorted(found.items()) if n}
