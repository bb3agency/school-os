"""The "before exams" dues picture (FR-FEE-143..151, FR-FEE-158; lead decision D89, PO to
confirm; internal: other modules use ``app.fees.service``).

- **The exam (FR-FEE-143).** A school exam of the current academic year (``academics``; every
  class) or a board window or the school's own event of the current year's portal calendar
  (``dq.service.board_windows``; the classes the event names). Keys ``exam:<uuid>`` and
  ``calendar:<event key>``; anything else is 404.
- **The picture (FR-FEE-144..146).** For the exam's sections: students, students and families
  with an overdue amount this year by ageing band (the FM-04 bands, ``reports.yaml``
  ``ageing_days``), what falls due between today and the exam, and earlier-year dues apart
  (FM-01: earlier years never go into a reminder). Read from the ledger (``ledger.dues_of``),
  collectable heads only. A family is the students who share a guardian
  (``sis.student_guardians``, as FM-07). Students are those the caller may read in the exam's
  sections (``students.list_students_in_scope``).
- **Who sees what (FR-FEE-147).** ``finance.read`` school-wide (fee permissions are never
  section-scoped, FR-FEE-024); class teachers hold no fee permission and see nothing here. The
  count-only print carries no names and no amounts.
- **Information only (FR-FEE-148, D16).** Nothing here is read by the certificate, exam,
  marks or hall-ticket flows; no score, rank or prediction about a family (invariant 14):
  sections in class order and students by name, never by amount.
- **Prints (FR-FEE-150, FR-FEE-151).** The accountant's A4 list (names, admission numbers,
  amounts) and the principal's count-only summary; audit ``fee.before_exams.printed``.
- **For the reminder wave (FR-FEE-152..157).** :func:`wave_students` gives
  ``app.messaging.sends`` the students, accounts and families of the picture; the wave itself
  lives in messaging.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Final

from sqlalchemy.orm import Session

from app.academics import service as academics
from app.authz.context import UserContext
from app.core.errors import NotFound, ValidationFailed
from app.dq import service as dq
from app.fees import _common as c
from app.fees import arrears, exam_dues_templates, ledger
from app.fees import repository as repo
from app.fees.exam_dues_config import ExamDuesConfig, load_config
from app.fees.exam_dues_schemas import (
    ExamChoiceOut,
    ExamChoicesOut,
    ExamDuesOut,
    ExamDuesSectionRow,
)
from app.fees.money import ZERO, group_indian, total
from app.fees.period_schemas import AgeingBucket
from app.fees.reports_config import load_config as reports_config
from app.fees.templates import format_date
from app.students import service as students
from app.tenancy import service as tenancy

EXAM_PREFIX: Final = "exam:"
CALENDAR_PREFIX: Final = "calendar:"


def settings() -> ExamDuesConfig:
    return load_config()


# --- the exam ------------------------------------------------------------------------------------


def _view(session: Session, ctx: UserContext) -> None:
    c.require_on(session, ctx)
    c.require_school_wide(ctx, c.READ)


def _school_exams(session: Session, ctx: UserContext, today: dt.date) -> list[ExamChoiceOut]:
    since = today - dt.timedelta(days=settings().exam_past_days)
    return [
        ExamChoiceOut(
            key=f"{EXAM_PREFIX}{e.id}",
            kind="exam",
            label=e.name,
            starts_on=e.held_on,
            ends_on=None,
            confirmed=True,
            classes=[],
            past=e.held_on < today,
        )
        for e in academics.list_exams(session, ctx)
        if e.held_on >= since
    ]


def _calendar(session: Session, today: dt.date) -> list[ExamChoiceOut]:
    since = today - dt.timedelta(days=settings().calendar_past_days)
    return [
        ExamChoiceOut(
            key=f"{CALENDAR_PREFIX}{w.event_key}",
            kind="calendar",
            label=w.label_en,
            starts_on=w.opens_on,
            ends_on=w.closes_on,
            confirmed=w.confirmed,
            classes=list(w.classes),
            past=w.opens_on < today,
        )
        for w in dq.board_windows(session)
        if w.closes_on >= since
    ]


def _choices(session: Session, ctx: UserContext, today: dt.date) -> list[ExamChoiceOut]:
    items = _school_exams(session, ctx, today) + _calendar(session, today)
    return sorted(items, key=lambda x: (x.starts_on, x.kind, x.label, x.key))


def exam_choices(session: Session, ctx: UserContext) -> ExamChoicesOut:
    """FR-FEE-143 (``finance.read``): the exams a dues picture can be made for, soonest first."""
    _view(session, ctx)
    today = c.today(session)
    return ExamChoicesOut(as_of=today, items=_choices(session, ctx, today))


def find_exam(session: Session, ctx: UserContext, key: str) -> ExamChoiceOut:
    """The exam behind ``key`` (404 ``Exam not found`` for anything that is not one of the
    current choices). No permission check: callers check theirs first."""
    today = c.today(session)
    if key.startswith(EXAM_PREFIX):
        found = [x for x in _school_exams(session, ctx, today) if x.key == key]
    elif key.startswith(CALENDAR_PREFIX):
        found = [x for x in _calendar(session, today) if x.key == key]
    else:
        found = []
    if not found:
        raise NotFound("Exam not found")
    return found[0]


def _exam_sections(session: Session, exam: ExamChoiceOut) -> list[tuple[uuid.UUID, uuid.UUID, str]]:
    """(section, class, "Class 9 A") of the current year in the exam's classes, class order."""
    year = tenancy.get_current_academic_year(session)
    if year is None:
        return []
    classes = tenancy.list_classes(session, include_archived=False)
    wanted = set(exam.classes)
    picked = {k.id: k for k in classes if not wanted or k.code in wanted}
    out = [
        (s.id, s.class_id, f"{picked[s.class_id].display_en} {s.name}".strip())
        for s in tenancy.list_sections(session, academic_year_id=year.id, include_archived=False)
        if s.class_id in picked
    ]
    order = {k.id: (k.sort_order, k.code) for k in classes}
    return sorted(out, key=lambda x: (order[x[1]], x[2]))


# --- families ------------------------------------------------------------------------------------


def families(session: Session, student_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, uuid.UUID]:
    """Student -> family key: students sharing a guardian are one family (union of the
    guardian links among ``student_ids``; FM-07's sibling rule). The key is the smallest student
    id of the family, so it is stable for the same students."""
    ids = sorted(set(student_ids))
    parent = {s: s for s in ids}

    def root(x: uuid.UUID) -> uuid.UUID:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    first: dict[uuid.UUID, uuid.UUID] = {}
    for brief in students.guardians_of_students(session, ids):
        if brief.student_id not in parent:
            continue
        other = first.setdefault(brief.guardian_id, brief.student_id)
        a, b = root(other), root(brief.student_id)
        if a != b:
            parent[max(a, b)] = min(a, b)
    return {s: root(s) for s in ids}


# --- the picture ---------------------------------------------------------------------------------


def _bucket(age: int, days: Sequence[int]) -> int:
    for i, limit in enumerate(days):
        if age <= limit:
            return i
    return len(days)


@dataclass
class StudentDue:
    """One student of the picture: this year's overdue per band, what falls due before the exam,
    earlier-year dues, and the current-year account (``None`` without one)."""

    student_id: uuid.UUID
    section_id: uuid.UUID
    account_id: uuid.UUID | None
    bands: list[Decimal]
    due_before_exam: Decimal = ZERO
    earlier_years: Decimal = ZERO
    oldest_due_on: dt.date | None = None

    @property
    def overdue(self) -> Decimal:
        return total(self.bands)


@dataclass
class Picture:
    exam: ExamChoiceOut
    as_of: dt.date
    days: tuple[int, ...]
    sections: list[tuple[uuid.UUID, uuid.UUID, str]]
    rows: dict[uuid.UUID, StudentDue] = field(default_factory=dict)
    family: dict[uuid.UUID, uuid.UUID] = field(default_factory=dict)
    in_section: dict[uuid.UUID, list[uuid.UUID]] = field(default_factory=dict)


def _add_lines(
    row: StudentDue, d: ledger.Dues, today: dt.date, days: Sequence[int], exam_on: dt.date
) -> None:
    """This year's collectable lines: overdue ones by age, the others due by the exam."""
    for _, line in d.lines:
        if not line.collectable or line.due <= 0:
            continue
        if line.overdue and line.due_on is not None:
            row.bands[_bucket((today - line.due_on).days, days)] += line.due
        elif line.due_on is not None and line.due_on <= exam_on:
            row.due_before_exam += line.due
    row.oldest_due_on = d.oldest_due_on


def _picture(session: Session, ctx: UserContext, exam: ExamChoiceOut) -> Picture:
    today = c.today(session)
    days = reports_config().ageing_days
    sections = _exam_sections(session, exam)
    pic = Picture(exam=exam, as_of=today, days=days, sections=sections)
    years = arrears.years_in_view(session)
    if years is None or not sections:
        return pic
    section_ids = [s[0] for s in sections]
    ids = students.list_students_in_scope(session, ctx, section_ids=section_ids)
    enrolments = students.active_enrolments(session, ids)
    wanted = set(section_ids)
    where: dict[uuid.UUID, uuid.UUID] = {}
    for sid, rows in enrolments.items():
        for e in rows:
            if e.academic_year_id == years.current_id and e.section_id in wanted:
                where[sid] = e.section_id
    for sid, section_id in where.items():
        pic.in_section.setdefault(section_id, []).append(sid)
    accounts = arrears.accounts_of(session, years, list(where))
    dues = ledger.dues_of(session, accounts, today)
    n = len(days) + 1
    for a in accounts:
        if a.student_id not in where:
            continue
        row = pic.rows.setdefault(
            a.student_id,
            StudentDue(
                student_id=a.student_id,
                section_id=where[a.student_id],
                account_id=None,
                bands=[ZERO] * n,
            ),
        )
        d = dues[a.id]
        if years.earlier(a.academic_year_id):
            if a.status == "open" and d.overdue > 0:
                row.earlier_years += d.overdue
            continue
        row.account_id = a.id
        _add_lines(row, d, today, days, exam.starts_on)
    pic.family = families(session, where)
    return pic


def _band_out(days: Sequence[int]) -> list[AgeingBucket]:
    return [
        AgeingBucket(
            from_days=(days[i - 1] + 1 if i else 0), to_days=days[i] if i < len(days) else None
        )
        for i in range(len(days) + 1)
    ]


@dataclass(frozen=True, slots=True)
class _Numbers:
    students: int
    students_with_dues: int
    families_with_dues: int
    band_students: list[int]
    bands: list[Decimal]
    overdue: Decimal
    due_before_exam_students: int
    due_before_exam: Decimal
    earlier_years_students: int
    earlier_years: Decimal


def _summarise(pic: Picture, ids: Sequence[uuid.UUID]) -> _Numbers:
    n = len(pic.days) + 1
    rows = [pic.rows[s] for s in ids if s in pic.rows]
    owing = [r for r in rows if r.overdue > 0]
    before = [r for r in rows if r.due_before_exam > 0]
    earlier = [r for r in rows if r.earlier_years > 0]
    return _Numbers(
        students=len(ids),
        students_with_dues=len(owing),
        families_with_dues=len({pic.family[r.student_id] for r in owing}),
        band_students=[sum(1 for r in owing if r.bands[i] > 0) for i in range(n)],
        bands=[total(r.bands[i] for r in owing) for i in range(n)],
        overdue=total(r.overdue for r in owing),
        due_before_exam_students=len(before),
        due_before_exam=total(r.due_before_exam for r in before),
        earlier_years_students=len(earlier),
        earlier_years=total(r.earlier_years for r in earlier),
    )


def _out(session: Session, pic: Picture) -> ExamDuesOut:
    sections = []
    for section_id, class_id, label in pic.sections:
        x = _summarise(pic, pic.in_section.get(section_id, []))
        sections.append(
            ExamDuesSectionRow(
                section_id=section_id,
                class_id=class_id,
                class_section=label,
                students=x.students,
                students_with_dues=x.students_with_dues,
                families_with_dues=x.families_with_dues,
                band_students=x.band_students,
                bands=x.bands,
                overdue=x.overdue,
                due_before_exam_students=x.due_before_exam_students,
                due_before_exam=x.due_before_exam,
                earlier_years_students=x.earlier_years_students,
                earlier_years=x.earlier_years,
            )
        )
    w = _summarise(pic, [s for ids in pic.in_section.values() for s in ids])
    settings_row = repo.get_settings(session)
    return ExamDuesOut(
        exam=pic.exam,
        as_of=pic.as_of,
        bands=_band_out(pic.days),
        sections=sections,
        students=w.students,
        students_with_dues=w.students_with_dues,
        families_with_dues=w.families_with_dues,
        band_students=w.band_students,
        bands_total=w.bands,
        overdue_total=w.overdue,
        due_before_exam_students=w.due_before_exam_students,
        due_before_exam_total=w.due_before_exam,
        earlier_years_students=w.earlier_years_students,
        earlier_years_total=w.earlier_years,
        min_reminder_amount=(
            settings_row.min_reminder_amount if settings_row is not None else ZERO
        ),
    )


def exam_dues(session: Session, ctx: UserContext, exam_key: str) -> ExamDuesOut:
    """FR-FEE-144..147 (``finance.read``): the dues picture before one exam. 404 for an exam
    key that is not one of the current choices."""
    _view(session, ctx)
    exam = find_exam(session, ctx, exam_key)
    return _out(session, _picture(session, ctx, exam))


# --- prints (FR-FEE-150, FR-FEE-151) -------------------------------------------------------------


def _band_title(b: AgeingBucket) -> str:
    if b.to_days is None:
        return f"Over {b.from_days - 1} days"
    return f"{b.from_days}-{b.to_days} days"


def _label(exam: ExamChoiceOut) -> str:
    return f"{exam.label} ({format_date(exam.starts_on)})"


def _audit_print(session: Session, exam: ExamChoiceOut, kind: str, students_count: int) -> None:
    c.record(
        session,
        action="fee.before_exams.printed",
        resource_type="fee_report",
        resource_id=None,
        summary={"print": kind, "exam_kind": exam.kind, "students": students_count},
    )


def _name(people: dict[uuid.UUID, Any], student_id: uuid.UUID) -> str:
    p = people.get(student_id)
    return (p.display_name if p is not None else None) or ""


def dues_list_page(session: Session, ctx: UserContext, exam_key: str) -> str:
    """FR-FEE-150 (``finance.read``): the accountant's A4 list of students with fees overdue
    this year (or earlier-year dues) before the exam, by class and section, then by name.
    Audit ``fee.before_exams.printed`` (``print: list``; counts only)."""
    _view(session, ctx)
    exam = find_exam(session, ctx, exam_key)
    pic = _picture(session, ctx, exam)
    owing = {s for s, r in pic.rows.items() if r.overdue > 0 or r.earlier_years > 0}
    people = students.summaries(session, ctx, owing)
    g = group_indian
    limit = settings().print_max_rows
    listed = 0
    parts: list[tuple[str, list[list[str]], list[str]]] = []
    for section_id, _, label in pic.sections:
        mine = [pic.rows[s] for s in pic.in_section.get(section_id, []) if s in owing]
        mine.sort(key=lambda r: (_name(people, r.student_id), str(r.student_id)))
        rows: list[list[str]] = []
        for r in mine:
            if listed >= limit:
                break
            listed += 1
            p = people.get(r.student_id)
            rows.append(
                [
                    str(listed),
                    (p.display_name if p else None) or "—",
                    (p.admission_no if p else None) or "",
                    *(g(v) for v in r.bands),
                    g(r.due_before_exam),
                    g(r.earlier_years),
                    g(r.overdue),
                ]
            )
        if not mine:
            continue
        sums = [
            *(g(total(r.bands[i] for r in mine)) for i in range(len(pic.days) + 1)),
            g(total(r.due_before_exam for r in mine)),
            g(total(r.earlier_years for r in mine)),
            g(total(r.overdue for r in mine)),
        ]
        if rows:
            parts.append((label, rows, sums))
    every = [pic.rows[s] for s in owing]
    totals = [
        *(g(total(r.bands[i] for r in every)) for i in range(len(pic.days) + 1)),
        g(total(r.due_before_exam for r in every)),
        g(total(r.earlier_years for r in every)),
        g(total(r.overdue for r in every)),
    ]
    page = exam_dues_templates.render_dues_list(
        school_name=tenancy.get_tenant(session).name,
        exam_label=_label(exam),
        as_of=format_date(pic.as_of),
        band_titles=[_band_title(b) for b in _band_out(pic.days)],
        sections=parts,
        totals=totals,
        students=len(owing),
        truncated=len(owing) > listed,
    )
    _audit_print(session, exam, "list", len(owing))
    return page


def count_summary_page(session: Session, ctx: UserContext, exam_key: str) -> str:
    """FR-FEE-151 (``finance.read``): the principal's count-only summary per section (no names,
    no amounts). Audit ``fee.before_exams.printed`` (``print: summary``)."""
    out = exam_dues(session, ctx, exam_key)

    def line(x: ExamDuesSectionRow | ExamDuesOut) -> list[str]:
        return [
            str(x.students),
            str(x.students_with_dues),
            str(x.families_with_dues),
            *(str(v) for v in x.band_students),
            str(x.due_before_exam_students),
            str(x.earlier_years_students),
        ]

    page = exam_dues_templates.render_count_summary(
        school_name=tenancy.get_tenant(session).name,
        exam_label=_label(out.exam),
        as_of=format_date(out.as_of),
        band_titles=[_band_title(b) for b in out.bands],
        rows=[[s.class_section, *line(s)] for s in out.sections],
        totals=line(out),
    )
    _audit_print(session, out.exam, "summary", out.students_with_dues)
    return page


# --- for the reminder wave (app.messaging.sends; FR-FEE-152..157) --------------------------------


@dataclass(frozen=True, slots=True)
class WaveStudent:
    """A student of the picture with this year's overdue amount (earlier years never count,
    FM-01). ``account_id`` is the current-year account (the parent dues page's target)."""

    student_id: uuid.UUID
    section_id: uuid.UUID
    family: uuid.UUID
    account_id: uuid.UUID | None
    overdue: Decimal
    oldest_due_on: dt.date | None
    live: bool


@dataclass(frozen=True, slots=True)
class WaveAudience:
    exam: ExamChoiceOut
    minimum: Decimal
    students: list[WaveStudent]


def wave_students(
    session: Session,
    ctx: UserContext,
    exam_key: str,
    section_ids: Sequence[uuid.UUID] | None,
) -> WaveAudience:
    """The students of the exam's dues picture (``finance.read`` school-wide; 404 exam, 422
    ``section_ids`` ``not_in_exam``), optionally narrowed to ``section_ids``. Each with this
    year's overdue amount only, the family key and whether the student is still at the school
    (FR-FEE-034). Nothing is written."""
    _view(session, ctx)
    exam = find_exam(session, ctx, exam_key)
    pic = _picture(session, ctx, exam)
    if section_ids is not None:
        known = {s[0] for s in pic.sections}
        if any(s not in known for s in section_ids):
            raise ValidationFailed([c.error("section_ids", "not_in_exam")])
        keep = set(section_ids)
    else:
        keep = {s[0] for s in pic.sections}
    rows = [r for r in pic.rows.values() if r.section_id in keep]
    live = arrears.live_student_ids(session, [r.student_id for r in rows])
    row = repo.get_settings(session)
    return WaveAudience(
        exam=exam,
        minimum=row.min_reminder_amount if row is not None else ZERO,
        students=[
            WaveStudent(
                student_id=r.student_id,
                section_id=r.section_id,
                family=pic.family[r.student_id],
                account_id=r.account_id,
                overdue=r.overdue,
                oldest_due_on=r.oldest_due_on,
                live=r.student_id in live,
            )
            for r in sorted(rows, key=lambda x: str(x.student_id))
        ],
    )


__all__ = [
    "WaveAudience",
    "WaveStudent",
    "count_summary_page",
    "dues_list_page",
    "exam_choices",
    "exam_dues",
    "families",
    "find_exam",
    "wave_students",
]
