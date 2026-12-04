"""Board attendance eligibility (CBSE 75%) and the condonation request register (FT-07;
FR-ATT-036..FR-ATT-060; US-4201..US-4205).

**Information only (owner decision D16).** SchoolOS shows each board-class student's attendance
against the board's threshold over the school's counting window, lists those below it, prints an
A4 sheet and keeps the school's register of condonation requests. Nothing here blocks an admit
card, an exam, a report card or a TC, and nothing feeds the early-warning scores (invariant 14;
``app.insights`` never reads these tables). The school and the board decide (PRV-005).

**Rules.** ``eligibility.yaml`` (``verified: false``, D3): the threshold, the reported relaxation
(shown, never applied), the board's classes and optional ones, the default cut-off and the reason
categories. The school sets its own window and classes per year
(``sis.attendance_eligibility_settings``); without a row the defaults apply. A class follows the
rule when its code is one of the chosen classes and its board is CBSE (the class -> board map, or
the school's only board; FR-TEN-020/021).

**Figures.** Working days come from the school calendar (FT-06) for the student's class, from
the window start (or the day the student joined the school, FT-09) to today or the cut-off,
over every enrolment of the year (FR-YEAR-006); days present or late count as attended. Without a
calendar the days the section's register was marked are counted and nothing is projected
(``short`` is never shown).

**Scope (SEC-015, invariant 3).** Reads need ``attendance_eligibility.read`` (class teachers:
their sections; 404 for any other section, never 403) and the roster is the students the caller
may read (``student.read_basic``). Writes are school-wide: ``attendance_eligibility.manage`` (the
window and the register) and ``attendance_eligibility.recommend`` (the principal's
recommendation).

**Condonation register.** One request per student and year that is not withdrawn: reason
category, an optional supporting document (an ``evidence`` upload the caller can see: C3 under
the document ACL), an optional typed note (refused for a sensitive category such as medical: no
diagnosis text is ever stored; refused anywhere with a full Aadhaar number), the figures shown
when it was recorded, the principal's recommendation, then the status the staff record:
``draft`` -> ``sent`` (needs ``recommended``) -> ``accepted`` | ``rejected``, or ``withdrawn``.
Every write is audited in the same transaction with ids and codes only (the reason category of a
sensitive request is never in the audit summary). Logs carry ids and counts only (invariant 5).
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Final
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.academics import eligibility_page as page
from app.academics import eligibility_repository as erepo
from app.academics.calendar_service import Stay, enrolled_on, stays_in_year, year_calendar
from app.academics.config import HALF_DAY, whole_days
from app.academics.eligibility_config import (
    BELOW,
    Assessment,
    BoardRule,
    EligibilityRules,
    assess,
    load_rules,
    window_for,
)
from app.academics.eligibility_schemas import (
    CondonationDocumentOut,
    CondonationIn,
    CondonationOut,
    CondonationRecommendIn,
    CondonationRefOut,
    CondonationsOut,
    CondonationStatusIn,
    CondonationUpdate,
    EligibilityCountsOut,
    EligibilityOverviewOut,
    EligibilityReasonOut,
    EligibilityRuleOut,
    EligibilitySectionOut,
    EligibilitySectionSummaryOut,
    EligibilitySettingsIn,
    EligibilitySettingsOut,
    EligibilityStudentOut,
)
from app.academics.models import CondonationRow, EligibilitySettingsRow
from app.academics.schemas import RecordSectionOut, RosterStudentOut
from app.audit import service as audit
from app.authz.context import UserContext
from app.authz.scope import ensure_section_visible, visible_sections
from app.core.errors import Conflict, NotFound, PreconditionFailed, ValidationFailed
from app.core.ids import new_id
from app.core.logging import get_context, get_logger
from app.core.redaction import contains_full_aadhaar
from app.documents import service as documents
from app.identity import service as identity
from app.students import service as students
from app.tenancy import service as tenancy
from app.tenancy.schemas import AcademicYearOut
from app.tenancy.schemas import SectionOut as TenancySection

log = get_logger(__name__)

READ: Final = "attendance_eligibility.read"
MANAGE: Final = "attendance_eligibility.manage"
RECOMMEND: Final = "attendance_eligibility.recommend"
BOARD: Final = "CBSE"
IST: Final = ZoneInfo("Asia/Kolkata")
RESOURCE: Final = "attendance_condonation"
OPEN_STATUSES: Final = ("draft", "sent", "accepted", "rejected")
_TRANSITIONS: Final[dict[str, frozenset[str]]] = {
    "draft": frozenset({"sent", "withdrawn"}),
    "sent": frozenset({"accepted", "rejected", "withdrawn"}),
}


def rules() -> EligibilityRules:
    return load_rules()


def board_rule() -> BoardRule:
    return rules().boards[BOARD]


def today_ist() -> dt.date:
    return dt.datetime.now(dt.UTC).astimezone(IST).date()


def _request_id() -> str | None:
    value = get_context().get("request_id")
    return value if isinstance(value, str) else None


def _error(field: str, code: str) -> dict[str, str]:
    return {"field": field, "code": code, "message_key": f"errors.{code}"}


def _audit(
    session: Session,
    action: str,
    resource_type: str,
    resource_id: uuid.UUID,
    summary: Mapping[str, Any],
) -> None:
    audit.record(
        session,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        summary=summary,
        actor_type="user",
        request_id=_request_id(),
    )


def _year(session: Session, year_id: uuid.UUID) -> AcademicYearOut:
    try:
        return tenancy.get_academic_year(session, year_id)
    except NotFound:
        raise NotFound("Academic year not found") from None


def _current_year(session: Session) -> AcademicYearOut:
    year = tenancy.get_current_academic_year(session)
    if year is None:
        raise Conflict("Set the current academic year first.", code="no_current_year")
    return year


def _fmt(day: dt.date) -> str:
    return day.strftime("%d %b %Y")


# --- the window and the classes -------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Window:
    starts_on: dt.date
    ends_on: dt.date
    class_codes: tuple[str, ...]
    set_up: bool
    version: int


def _window(
    session: Session, year: AcademicYearOut, *, row: EligibilitySettingsRow | None = None
) -> _Window:
    row = row or erepo.get_settings(session, year.id, BOARD)
    if row is not None:
        return _Window(row.starts_on, row.ends_on, tuple(row.class_codes), True, row.version)
    starts, ends = window_for(board_rule(), year.starts_on, year.ends_on)
    return _Window(starts, ends, board_rule().classes, False, 0)


def _board_class_codes(session: Session) -> set[str]:
    """Codes of the school's classes whose board is CBSE (map, or the only board)."""
    boards, class_boards = tenancy.school_boards(session)
    out: set[str] = set()
    for klass in tenancy.list_classes(session):
        board = class_boards.get(klass.code)
        if board is None and len(boards) == 1:
            board = boards[0]
        if board == BOARD:
            out.add(klass.code)
    return out


@dataclass(frozen=True, slots=True)
class _Structure:
    year: AcademicYearOut
    window: _Window
    applied_codes: frozenset[str]
    class_code: dict[uuid.UUID, str]
    sections: list[TenancySection]

    def label(self, section: TenancySection) -> str:
        return f"{self.class_code.get(section.class_id, '?')}-{section.name}"

    def section_out(self, section: TenancySection) -> RecordSectionOut:
        return RecordSectionOut(
            id=section.id,
            class_id=section.class_id,
            academic_year_id=section.academic_year_id,
            label=self.label(section),
        )

    def applies(self, section: TenancySection) -> bool:
        return self.class_code.get(section.class_id) in self.applied_codes

    def applied_sections(self) -> list[TenancySection]:
        return [s for s in self.sections if self.applies(s)]


def _structure(session: Session, year: AcademicYearOut) -> _Structure:
    window = _window(session, year)
    codes = {c.id: c.code for c in tenancy.list_classes(session)}
    applied = frozenset(set(window.class_codes) & _board_class_codes(session))
    sections = tenancy.list_sections(session, academic_year_id=year.id, include_archived=False)
    order = {
        c.id: (c.sort_order, c.code) for c in tenancy.list_classes(session, include_archived=True)
    }
    sections.sort(key=lambda s: (order.get(s.class_id, (0, "")), s.name))
    return _Structure(year, window, applied, codes, sections)


def _rule_out() -> EligibilityRuleOut:
    rule, all_rules = board_rule(), rules()
    return EligibilityRuleOut(
        board=BOARD,
        label=rule.label,
        threshold_percent=rule.threshold_percent,
        relaxation_points=rule.relaxation_points,
        classes=list(rule.classes),
        optional_classes=list(rule.optional_classes),
        verified=rule.verified,
        sources=list(rule.sources),
        source_note=rule.source_note,
        rule_version=all_rules.rule_version,
        attended_statuses=list(all_rules.attended_statuses),
        watch_margin_points=all_rules.watch_margin_points,
    )


def _reasons_out() -> list[EligibilityReasonOut]:
    return [
        EligibilityReasonOut(code=r.key, label=r.label, sensitive=r.sensitive)
        for r in rules().reasons
    ]


def _settings_out(
    session: Session, year: AcademicYearOut, window: _Window
) -> EligibilitySettingsOut:
    return EligibilitySettingsOut(
        academic_year_id=year.id,
        board=BOARD,
        starts_on=window.starts_on,
        ends_on=window.ends_on,
        class_codes=list(window.class_codes),
        set_up=window.set_up,
        calendar_set_up=year_calendar(session, year) is not None,
        rule=_rule_out(),
        reasons=_reasons_out(),
        version=window.version,
    )


def get_settings(session: Session, ctx: UserContext, year_id: uuid.UUID) -> EligibilitySettingsOut:
    """The counting window, the classes and the rule of a year (FR-ATT-037, FR-ATT-038). Before
    the school saves its own, the defaults (``set_up`` false, ``version`` 0)."""
    year = _year(session, year_id)
    return _settings_out(session, year, _window(session, year))


def set_settings(
    session: Session,
    ctx: UserContext,
    year_id: uuid.UUID,
    data: EligibilitySettingsIn,
    *,
    expected_version: int,
) -> EligibilitySettingsOut:
    """Save the window and the classes (``attendance_eligibility.manage``; FR-ATT-038). 412
    ``eligibility_settings_changed`` on a stale ``If-Match`` (0 before the first save); 422
    ``window_outside_year``, ``window_end_before_start``, ``class_not_allowed`` (a class that is
    neither the board's nor an optional one), ``board_class_required`` (the board's own classes
    are always included). Audit ``attendance_eligibility.settings_saved``."""
    year = _year(session, year_id)
    rule = board_rule()
    errors: list[dict[str, str]] = []
    if data.ends_on < data.starts_on:
        errors.append(_error("ends_on", "window_end_before_start"))
    if not (year.starts_on <= data.starts_on and data.ends_on <= year.ends_on):
        errors.append(_error("starts_on", "window_outside_year"))
    codes = list(dict.fromkeys(data.class_codes))
    if any(c not in rule.allowed_classes for c in codes):
        errors.append(_error("class_codes", "class_not_allowed"))
    if not set(rule.classes) <= set(codes):
        errors.append(_error("class_codes", "board_class_required"))
    if errors:
        raise ValidationFailed(errors)
    ordered = [c for c in rule.allowed_classes if c in codes]
    row = erepo.get_settings(session, year.id, BOARD, for_update=True)
    current = row.version if row is not None else 0
    if expected_version != current:
        raise PreconditionFailed(
            "Someone else changed these settings since you opened them. Reload, then save again.",
            code="eligibility_settings_changed",
        )
    values = {
        "starts_on": data.starts_on,
        "ends_on": data.ends_on,
        "class_codes": ordered,
        "updated_by": ctx.user_id,
    }
    if row is None:
        row = erepo.insert_settings(
            session, {"id": new_id(), "academic_year_id": year.id, "board": BOARD, **values}
        )
        if row is None:
            raise PreconditionFailed(
                "Someone else saved these settings at the same time. Reload, then save again.",
                code="eligibility_settings_changed",
            )
    else:
        row = erepo.update_settings(session, row.id, values)
    _audit(
        session,
        "attendance_eligibility.settings_saved",
        "academic_year",
        year.id,
        {
            "board": BOARD,
            "starts_on": data.starts_on.isoformat(),
            "ends_on": data.ends_on.isoformat(),
            "class_codes": ordered,
        },
    )
    log.info("academics.eligibility_settings_saved", resource_id=year.id)
    return _settings_out(session, year, _window(session, year, row=row))


# --- figures --------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Counts:
    first_day: dt.date
    counted: int
    attended: int
    window_days: int | None


def _roster(
    session: Session, ctx: UserContext, section: TenancySection, permission: str
) -> list[RosterStudentOut]:
    ids = students.list_students_in_scope(
        session, ctx, section_ids=[section.id], permissions=(permission,)
    )
    return _roster_of(session, ids, section.id)


def _roll_key(roll: str | None, name: str | None) -> tuple[int, int, str, str]:
    folded = (name or "").casefold()
    if roll is None:
        return (2, 0, "", folded)
    digits = roll.strip()
    if digits.isdecimal():
        return (0, int(digits), digits, folded)
    return (1, 0, digits.casefold(), folded)


def _roster_of(
    session: Session, ids: Sequence[uuid.UUID], section_id: uuid.UUID
) -> list[RosterStudentOut]:
    """Students (names and admission numbers) the caller already reached, in roll order; the roll
    number is the one in ``section_id``, also when they moved on since (FR-QA5-068)."""
    if not ids:
        return []
    enrolments = students.enrolment_histories(session, ids)
    values = students.canonical_values(session, ids, ["full_name", "admission_no"])
    out: list[RosterStudentOut] = []
    for sid in ids:
        roll = next(
            (e.roll_no for e in reversed(enrolments.get(sid, [])) if e.section_id == section_id),
            None,
        )
        vals = values.get(sid, {})
        name = vals.get("full_name")
        adm = vals.get("admission_no")
        out.append(
            RosterStudentOut(
                student_id=sid,
                full_name=name.value if name else None,
                admission_no=adm.value if adm else None,
                roll_no=roll,
            )
        )
    return sorted(out, key=lambda s: _roll_key(s.roll_no, s.full_name))


def _counted_to(window: _Window, year: AcademicYearOut, today: dt.date) -> dt.date:
    return min(window.ends_on, year.ends_on, today)


def _first_day(window: _Window, stays: Sequence[Stay] | None) -> dt.date:
    """The first day counted: the window's, or the day the student joined the school if later."""
    return max(window.starts_on, min((s.first_day for s in stays or ()), default=window.starts_on))


def _days_present(
    own: Mapping[dt.date, str], counted: Sequence[dt.date], statuses: Collection[str]
) -> int:
    marks = [own.get(d) for d in counted]
    return whole_days(sum(1 for m in marks if m in statuses), marks.count(HALF_DAY))


def _counts(
    session: Session,
    struct: _Structure,
    section: TenancySection,
    student_ids: Sequence[uuid.UUID],
    today: dt.date,
) -> tuple[dict[uuid.UUID, _Counts], bool]:
    """Counts per student of the section, and whether a calendar was used."""
    window, year = struct.window, struct.year
    last = _counted_to(window, year, today)
    stays = stays_in_year(session, student_ids, year)
    attended_statuses = set(rules().attended_statuses)
    marks: dict[uuid.UUID, dict[dt.date, str]] = {sid: {} for sid in student_ids}
    for sid, on_date, status in erepo.marks_between(session, student_ids, window.starts_on, last):
        marks.setdefault(sid, {})[on_date] = status
    cal = year_calendar(session, year)
    out: dict[uuid.UUID, _Counts] = {}
    if cal is not None:
        open_days = [
            d.on_date
            for d in cal.days(window.starts_on, window.ends_on, section.class_id)
            if d.working
        ]
        for sid in student_ids:
            mine = [d for d in open_days if enrolled_on(stays.get(sid), d)]
            first = _first_day(window, stays.get(sid))
            counted = [d for d in mine if d <= last]
            own = marks.get(sid, {})
            out[sid] = _Counts(
                first_day=first,
                counted=len(counted),
                attended=_days_present(own, counted, attended_statuses),
                window_days=len(mine),
            )
        return out, True
    dates = erepo.section_dates(session, section.id, window.starts_on, last)
    for sid in student_ids:
        first = _first_day(window, stays.get(sid))
        own = marks.get(sid, {})
        # The section's marked days, and the ones the student was marked in another section.
        counted = [d for d in sorted({*dates, *own}) if enrolled_on(stays.get(sid), d)]
        out[sid] = _Counts(
            first_day=first,
            counted=len(counted),
            attended=_days_present(own, counted, attended_statuses),
            window_days=None,
        )
    return out, False


def _assess(c: _Counts) -> Assessment:
    rule = board_rule()
    return assess(
        attended=c.attended,
        counted_days=c.counted,
        window_days=c.window_days,
        threshold=rule.threshold_percent,
        relaxation=rule.relaxation_points,
        margin=rules().watch_margin_points,
    )


def _tally(statuses: Iterable[str], open_count: int) -> EligibilityCountsOut:
    found = list(statuses)
    return EligibilityCountsOut(
        students=len(found),
        eligible=found.count("eligible"),
        watch=found.count("watch"),
        at_risk=found.count("at_risk"),
        short=found.count("short"),
        no_data=found.count("no_data"),
        condonations_open=open_count,
    )


@dataclass(frozen=True, slots=True)
class _SectionView:
    roster: list[RosterStudentOut]
    counts: dict[uuid.UUID, _Counts]
    assessed: dict[uuid.UUID, Assessment]
    open: dict[uuid.UUID, CondonationRow]
    calendar: bool


def _section_view(
    session: Session,
    ctx: UserContext,
    struct: _Structure,
    section: TenancySection,
    today: dt.date,
) -> _SectionView:
    roster = _roster(session, ctx, section, READ) if struct.applies(section) else []
    ids = [s.student_id for s in roster]
    counts, calendar = _counts(session, struct, section, ids, today)
    assessed = {sid: _assess(c) for sid, c in counts.items()}
    open_rows = erepo.open_condonations(session, struct.year.id, ids)
    if not ids:
        calendar = year_calendar(session, struct.year) is not None
    return _SectionView(roster, counts, assessed, open_rows, calendar)


def overview(
    session: Session, ctx: UserContext, year_id: uuid.UUID | None = None
) -> EligibilityOverviewOut:
    """Counts per section of the classes the rule is shown for, for the sections the caller
    reaches (FR-ATT-039; class teachers: their own). 409 ``no_current_year`` without a year."""
    year = _year(session, year_id) if year_id else _current_year(session)
    struct = _structure(session, year)
    today = today_ist()
    rows: list[EligibilitySectionSummaryOut] = []
    statuses: list[str] = []
    open_total = 0
    for section in visible_sections(ctx, READ, struct.applied_sections()):
        view = _section_view(session, ctx, struct, section, today)
        found = [a.status for a in view.assessed.values()]
        statuses.extend(found)
        open_total += len(view.open)
        rows.append(
            EligibilitySectionSummaryOut(
                section=struct.section_out(section),
                class_code=struct.class_code.get(section.class_id, "?"),
                counts=_tally(found, len(view.open)),
            )
        )
    return EligibilityOverviewOut(
        academic_year_id=year.id,
        applies=bool(struct.applied_codes),
        starts_on=struct.window.starts_on,
        ends_on=struct.window.ends_on,
        counted_to=_counted_to(struct.window, year, today),
        calendar_set_up=year_calendar(session, year) is not None,
        threshold_percent=board_rule().threshold_percent,
        verified=board_rule().verified,
        sections=rows,
        totals=_tally(statuses, open_total),
    )


def _section(
    session: Session, ctx: UserContext, section_id: uuid.UUID
) -> tuple[TenancySection, AcademicYearOut]:
    try:
        section = tenancy.get_section(session, section_id)
    except NotFound:
        raise NotFound("Section not found") from None
    ensure_section_visible(ctx, READ, section)
    return section, tenancy.get_academic_year(session, section.academic_year_id)


def _student_out(
    student: RosterStudentOut, c: _Counts, a: Assessment, row: CondonationRow | None
) -> EligibilityStudentOut:
    remaining = None if c.window_days is None else max(0, c.window_days - c.counted)
    return EligibilityStudentOut(
        student=student,
        first_day=c.first_day,
        counted_days=c.counted,
        attended=min(c.attended, c.counted),
        percent=a.percent,
        window_days=c.window_days,
        remaining_days=remaining,
        max_percent=a.max_percent,
        days_needed=a.days_needed,
        shortfall_points=a.shortfall_points,
        beyond_relaxation=a.beyond_relaxation,
        status=a.status,
        condonation=CondonationRefOut(id=row.id, status=row.status, reason=row.reason)
        if row is not None
        else None,
    )


def section_eligibility(
    session: Session, ctx: UserContext, section_id: uuid.UUID, *, below_only: bool = False
) -> EligibilitySectionOut:
    """Every student of the section with the figures and the status (FR-ATT-040..FR-ATT-042;
    ``below_only``: ``at_risk`` and ``short`` only, the "below threshold" list). A section of a
    class outside the rule answers ``applies`` false with no students. 404 for a section the
    caller does not reach."""
    section, year = _section(session, ctx, section_id)
    struct = _structure(session, year)
    today = today_ist()
    view = _section_view(session, ctx, struct, section, today)
    items = [
        _student_out(
            s, view.counts[s.student_id], view.assessed[s.student_id], view.open.get(s.student_id)
        )
        for s in view.roster
        if not below_only or view.assessed[s.student_id].status in BELOW
    ]
    return EligibilitySectionOut(
        section=struct.section_out(section),
        class_code=struct.class_code.get(section.class_id, "?"),
        applies=struct.applies(section),
        starts_on=struct.window.starts_on,
        ends_on=struct.window.ends_on,
        counted_to=_counted_to(struct.window, year, today),
        calendar_set_up=view.calendar,
        threshold_percent=board_rule().threshold_percent,
        verified=board_rule().verified,
        counts=_tally((a.status for a in view.assessed.values()), len(view.open)),
        students=items,
    )


def _pct_text(value: float | Decimal | None) -> str:
    if value is None:
        return "-"
    return f"{float(value):.1f}"


def _unverified_note() -> str:
    rule = board_rule()
    return (
        f"Unverified (not read on the board's own pages): {rule.threshold_percent}% attendance, "
        f"up to {rule.relaxation_points} points condoned by the board for listed reasons with "
        "documents, and the dates. Confirm them with the board's circular. " + rule.source_note
    )


def sheet_page(
    session: Session, ctx: UserContext, section_id: uuid.UUID, *, below_only: bool = False
) -> str:
    """The section's A4 eligibility sheet (FR-ATT-043). Audited
    ``attendance_eligibility.sheet_printed`` (ids and counts only)."""
    view = section_eligibility(session, ctx, section_id, below_only=below_only)
    reasons = {r.key: r.label for r in rules().reasons}
    rows = [
        page.SheetRow(
            roll=s.student.roll_no or "",
            student=s.student.full_name or "",
            admission_no=s.student.admission_no or "",
            counted=str(s.counted_days),
            attended=str(s.attended),
            percent=_pct_text(s.percent),
            best=_pct_text(s.max_percent),
            needed="-" if s.days_needed is None else str(s.days_needed),
            status=s.status,
            condonation=(
                f"{page.CONDONATION_TEXT.get(s.condonation.status, s.condonation.status)} "
                f"({reasons.get(s.condonation.reason, s.condonation.reason)})"
                if s.condonation
                else ""
            ),
        )
        for s in view.students[: rules().limits.max_sheet_students]
    ]
    html = page.render_sheet(
        page.SheetData(
            school_name=tenancy.school_display_name(session),
            board_label=board_rule().label,
            section_label=view.section.label,
            threshold=view.threshold_percent,
            window=f"{_fmt(view.starts_on)} to {_fmt(view.ends_on)}",
            counted_to=_fmt(view.counted_to),
            below_only=below_only,
            calendar_set_up=view.calendar_set_up,
            unverified_note=_unverified_note(),
            rows=rows,
            printed_on=_fmt(today_ist()),
            rule_version=rules().rule_version,
        )
    )
    _audit(
        session,
        "attendance_eligibility.sheet_printed",
        "section",
        view.section.id,
        {"below_only": below_only, "students": len(rows)},
    )
    log.info("academics.eligibility_sheet_printed", resource_id=view.section.id, count=len(rows))
    return html


# --- the condonation register ---------------------------------------------------------------------


def _check_texts(note: str | None, reference: str | None = None) -> list[dict[str, str]]:
    errors: list[dict[str, str]] = []
    if note and contains_full_aadhaar(note):
        errors.append(_error("note", "aadhaar_full_number_rejected"))
    if reference and contains_full_aadhaar(reference):
        errors.append(_error("board_reference", "aadhaar_full_number_rejected"))
    return errors


def _check_request(
    session: Session, ctx: UserContext, data: CondonationIn | CondonationUpdate
) -> list[dict[str, str]]:
    errors: list[dict[str, str]] = []
    reason = rules().reason(data.reason)
    if reason is None:
        errors.append(_error("reason", "unknown_reason"))
    elif reason.sensitive and data.note is not None:
        errors.append(_error("note", "note_not_allowed"))
    errors += _check_texts(data.note)
    if data.document_id is not None and not (
        documents.is_visible(session, ctx, data.document_id)
        and documents.evidence_exists(session, data.document_id)
    ):
        errors.append(_error("document_id", "document_not_found"))
    return errors


def _audit_summary(row: CondonationRow, **extra: Any) -> dict[str, Any]:
    reason = rules().reason(row.reason)
    summary: dict[str, Any] = {
        "status": row.status,
        "student_id": str(row.student_id),
        "has_document": row.document_id is not None,
        "has_note": row.note is not None,
    }
    if reason is not None and not reason.sensitive:
        summary["reason"] = row.reason
    summary.update(extra)
    return summary


def _condonation_out(
    session: Session, ctx: UserContext, rows: Sequence[CondonationRow]
) -> list[CondonationOut]:
    if not rows:
        return []
    sections = {s.id: s for s in tenancy.list_sections(session, include_archived=True)}
    codes = {c.id: c.code for c in tenancy.list_classes(session)}
    by_section: dict[uuid.UUID, list[uuid.UUID]] = {}
    for r in rows:
        by_section.setdefault(r.section_id, []).append(r.student_id)
    roster: dict[uuid.UUID, RosterStudentOut] = {}
    for section_id, ids in by_section.items():
        for s in _roster_of(session, list(dict.fromkeys(ids)), section_id):
            roster[s.student_id] = s
    users = {r.recommended_by for r in rows if r.recommended_by is not None}
    names = {u: ref[1] for u, ref in identity.members_for_users(session, users).items()}
    doc_ids = [r.document_id for r in rows if r.document_id is not None]
    visible = documents.visible_document_ids(session, ctx, doc_ids) if doc_ids else set()
    titles: dict[uuid.UUID, str | None] = {
        d: documents.get_document(session, ctx, d).title if d in visible else None
        for d in dict.fromkeys(doc_ids)
    }
    reasons = {r.key: r for r in rules().reasons}
    out: list[CondonationOut] = []
    for r in rows:
        section = sections.get(r.section_id)
        label = f"{codes.get(section.class_id, '?')}-{section.name}" if section is not None else "?"
        reason = reasons.get(r.reason)
        student = roster.get(r.student_id) or RosterStudentOut(
            student_id=r.student_id, full_name=None, admission_no=None, roll_no=None
        )
        out.append(
            CondonationOut(
                id=r.id,
                academic_year_id=r.academic_year_id,
                student=student,
                section=RecordSectionOut(
                    id=r.section_id,
                    class_id=section.class_id if section is not None else r.section_id,
                    academic_year_id=r.academic_year_id,
                    label=label,
                ),
                board=BOARD,
                reason=r.reason,
                reason_label=reason.label if reason is not None else r.reason,
                sensitive=reason.sensitive if reason is not None else True,
                document=CondonationDocumentOut(id=r.document_id, title=titles.get(r.document_id))
                if r.document_id is not None
                else None,
                note=r.note,
                days_requested=r.days_requested,
                percent_shown=float(r.percent_shown) if r.percent_shown is not None else None,
                attended_shown=r.attended_shown,
                counted_shown=r.counted_shown,
                recommendation=r.recommendation,
                recommended_by_name=names.get(r.recommended_by) if r.recommended_by else None,
                recommended_at=r.recommended_at,
                status=r.status,
                sent_on=r.sent_on,
                decided_on=r.decided_on,
                board_reference=r.board_reference,
                created_at=r.created_at,
                version=r.version,
            )
        )
    return out


def _reachable_section_ids(
    ctx: UserContext, struct: _Structure, permission: str
) -> set[uuid.UUID] | None:
    """None when the caller reaches every section with ``permission``."""
    if ctx.scope_for(permission).school_wide:
        return None
    return {s.id for s in visible_sections(ctx, permission, struct.sections)}


def list_condonations(
    session: Session,
    ctx: UserContext,
    year_id: uuid.UUID | None = None,
    statuses: Collection[str] | None = None,
) -> CondonationsOut:
    """The year's condonation requests, newest first (FR-ATT-047; class teachers: their
    sections). 409 ``no_current_year`` without a year."""
    year = _year(session, year_id) if year_id else _current_year(session)
    struct = _structure(session, year)
    reach = _reachable_section_ids(ctx, struct, READ)
    limit = rules().limits.max_condonations_listed
    rows, total = erepo.condonations(
        session, year.id, section_ids=reach, statuses=statuses, limit=limit
    )
    return CondonationsOut(
        academic_year_id=year.id,
        items=_condonation_out(session, ctx, rows),
        total=total,
        truncated=total > len(rows),
        reasons=_reasons_out(),
    )


def _student_in_board_class(
    session: Session, ctx: UserContext, struct: _Structure, student_id: uuid.UUID
) -> TenancySection | None:
    sections = struct.applied_sections()
    if not sections:
        return None
    ids = students.list_students_in_scope(
        session, ctx, section_ids=[s.id for s in sections], permissions=(MANAGE,)
    )
    if student_id not in ids:
        return None
    by_id = {s.id: s for s in sections}
    for e in students.active_enrolments(session, [student_id]).get(student_id, []):
        if e.academic_year_id == struct.year.id and e.section_id in by_id:
            return by_id[e.section_id]
    return None  # pragma: no cover - list_students_in_scope found the enrolment


def record_condonation(session: Session, ctx: UserContext, data: CondonationIn) -> CondonationOut:
    """Record a condonation request as a draft (``attendance_eligibility.manage``;
    FR-ATT-045, FR-ATT-046). The figures of today are kept with it. 422 ``student_not_found``
    (not a student of a board class this year that the caller reaches), ``unknown_reason``,
    ``note_not_allowed`` (a sensitive category: no typed note), ``document_not_found``,
    ``aadhaar_full_number_rejected``; 409 ``condonation_exists`` (the student has one that is
    not withdrawn), ``no_current_year``. Audit ``attendance_condonation.recorded``."""
    year = _current_year(session)
    struct = _structure(session, year)
    section = _student_in_board_class(session, ctx, struct, data.student_id)
    errors = [] if section is not None else [_error("student_id", "student_not_found")]
    errors += _check_request(session, ctx, data)
    if errors or section is None:
        raise ValidationFailed(errors)
    counts, _ = _counts(session, struct, section, [data.student_id], today_ist())
    c = counts[data.student_id]
    a = _assess(c)
    row = erepo.insert_condonation(
        session,
        {
            "id": new_id(),
            "academic_year_id": year.id,
            "student_id": data.student_id,
            "section_id": section.id,
            "board": BOARD,
            "reason": data.reason,
            "document_id": data.document_id,
            "note": data.note,
            "days_requested": data.days_requested,
            "percent_shown": Decimal(str(a.percent)) if a.percent is not None else None,
            "attended_shown": min(c.attended, 366),
            "counted_shown": min(c.counted, 366),
            "rule_version": rules().rule_version,
            "created_by": ctx.user_id,
            "updated_by": ctx.user_id,
        },
    )
    if row is None:
        raise Conflict(
            "This student already has a condonation request this year. Open it instead.",
            code="condonation_exists",
        )
    _audit(session, "attendance_condonation.recorded", RESOURCE, row.id, _audit_summary(row))
    log.info("academics.condonation_recorded", resource_id=row.id)
    return _condonation_out(session, ctx, [row])[0]


def _locked(
    session: Session, ctx: UserContext, condonation_id: uuid.UUID, expected_version: int
) -> CondonationRow:
    row = erepo.get_condonation(session, condonation_id, for_update=True)
    if row is None:
        raise NotFound("Condonation request not found")
    struct_sections = tenancy.list_sections(
        session, academic_year_id=row.academic_year_id, include_archived=True
    )
    section = next((s for s in struct_sections if s.id == row.section_id), None)
    if section is None:  # pragma: no cover - composite FK
        raise NotFound("Condonation request not found")
    ensure_section_visible(ctx, READ, section)
    if row.version != expected_version:
        raise PreconditionFailed(
            "Someone else changed this request since you opened it. Reload, then try again.",
            code="condonation_changed",
        )
    return row


def get_condonation(
    session: Session, ctx: UserContext, condonation_id: uuid.UUID
) -> CondonationOut:
    """One request (FR-ATT-047). 404 for another school's or a section the caller does not
    reach."""
    row = erepo.get_condonation(session, condonation_id)
    if row is None:
        raise NotFound("Condonation request not found")
    sections = tenancy.list_sections(
        session, academic_year_id=row.academic_year_id, include_archived=True
    )
    section = next((s for s in sections if s.id == row.section_id), None)
    if section is None:  # pragma: no cover - composite FK
        raise NotFound("Condonation request not found")
    ensure_section_visible(ctx, READ, section)
    return _condonation_out(session, ctx, [row])[0]


def update_condonation(
    session: Session,
    ctx: UserContext,
    condonation_id: uuid.UUID,
    data: CondonationUpdate,
    *,
    expected_version: int,
) -> CondonationOut:
    """Change a draft's reason, document, note and days (``attendance_eligibility.manage``;
    FR-ATT-048). 409 ``condonation_not_draft``; 412 ``condonation_changed``; 422 as for
    recording. A changed reason clears the principal's recommendation. Audit
    ``attendance_condonation.updated``."""
    row = _locked(session, ctx, condonation_id, expected_version)
    if row.status != "draft":
        raise Conflict(
            "Only a request being prepared can be changed.", code="condonation_not_draft"
        )
    errors = _check_request(session, ctx, data)
    if errors:
        raise ValidationFailed(errors)
    values: dict[str, Any] = {
        "reason": data.reason,
        "document_id": data.document_id,
        "note": data.note,
        "days_requested": data.days_requested,
        "updated_by": ctx.user_id,
    }
    if data.reason != row.reason:
        values.update(recommendation=None, recommended_by=None, recommended_at=None)
    updated = erepo.update_condonation(session, row.id, values)
    if updated is None:  # pragma: no cover - the status does not change here
        raise Conflict("This student already has a condonation request.", code="condonation_exists")
    _audit(session, "attendance_condonation.updated", RESOURCE, row.id, _audit_summary(updated))
    log.info("academics.condonation_updated", resource_id=row.id)
    return _condonation_out(session, ctx, [updated])[0]


def recommend_condonation(
    session: Session,
    ctx: UserContext,
    condonation_id: uuid.UUID,
    data: CondonationRecommendIn,
    *,
    expected_version: int,
) -> CondonationOut:
    """The principal's recommendation on a draft (``attendance_eligibility.recommend``;
    FR-ATT-049). 409 ``condonation_not_draft``; 412 ``condonation_changed``. Audit
    ``attendance_condonation.recommended``."""
    row = _locked(session, ctx, condonation_id, expected_version)
    if row.status != "draft":
        raise Conflict(
            "The recommendation can be changed only before the request is sent.",
            code="condonation_not_draft",
        )
    updated = erepo.update_condonation(
        session,
        row.id,
        {
            "recommendation": data.recommendation,
            "recommended_by": ctx.user_id,
            "recommended_at": dt.datetime.now(dt.UTC),
            "updated_by": ctx.user_id,
        },
    )
    if updated is None:  # pragma: no cover - the status does not change here
        raise Conflict("This student already has a condonation request.", code="condonation_exists")
    _audit(
        session,
        "attendance_condonation.recommended",
        RESOURCE,
        row.id,
        _audit_summary(updated, recommendation=data.recommendation),
    )
    log.info("academics.condonation_recommended", resource_id=row.id)
    return _condonation_out(session, ctx, [updated])[0]


def set_condonation_status(
    session: Session,
    ctx: UserContext,
    condonation_id: uuid.UUID,
    data: CondonationStatusIn,
    *,
    expected_version: int,
) -> CondonationOut:
    """Record what happened to a request (``attendance_eligibility.manage``; FR-ATT-050,
    FR-ATT-051): ``sent`` (from a draft the principal recommended), ``accepted`` or
    ``rejected`` by the board (from sent), or ``withdrawn``. SchoolOS sends nothing to the
    board; staff record what they did. 409 ``invalid_transition``, ``recommendation_missing``;
    412 ``condonation_changed``; 422 ``future_date``, ``decided_before_sent``,
    ``aadhaar_full_number_rejected``. Audit ``attendance_condonation.status_changed``."""
    row = _locked(session, ctx, condonation_id, expected_version)
    target = data.status
    if target not in _TRANSITIONS.get(row.status, frozenset()):
        raise Conflict(
            f"A request that is {row.status} cannot become {target}.", code="invalid_transition"
        )
    if target == "sent" and row.recommendation != "recommended":
        raise Conflict(
            "The principal recommends the request before it is sent.",
            code="recommendation_missing",
        )
    today = today_ist()
    on = data.on or today
    errors = _check_texts(None, data.board_reference)
    if on > today:
        errors.append(_error("on", "future_date"))
    if target in ("accepted", "rejected") and row.sent_on is not None and on < row.sent_on:
        errors.append(_error("on", "decided_before_sent"))
    if errors:
        raise ValidationFailed(errors)
    values: dict[str, Any] = {"status": target, "updated_by": ctx.user_id}
    if target == "sent":
        values["sent_on"] = on
    elif target in ("accepted", "rejected"):
        values["decided_on"] = on
    if data.board_reference is not None and target != "withdrawn":
        values["board_reference"] = data.board_reference
    updated = erepo.update_condonation(session, row.id, values)
    if updated is None:  # pragma: no cover - no transition reopens a request
        raise Conflict("This student already has a condonation request.", code="condonation_exists")
    _audit(
        session,
        "attendance_condonation.status_changed",
        RESOURCE,
        row.id,
        _audit_summary(updated, previous=row.status),
    )
    log.info("academics.condonation_status_changed", resource_id=row.id)
    return _condonation_out(session, ctx, [updated])[0]


def register_page(session: Session, ctx: UserContext, year_id: uuid.UUID | None = None) -> str:
    """The year's condonation register as an A4 page (FR-ATT-055). Audited
    ``attendance_condonation.register_printed``."""
    listed = list_condonations(session, ctx, year_id)
    year = _year(session, listed.academic_year_id)
    rows = [
        page.RegisterRow(
            student=c.student.full_name or "",
            admission_no=c.student.admission_no or "",
            section=c.section.label,
            reason=c.reason_label,
            percent=_pct_text(c.percent_shown),
            days_requested="" if c.days_requested is None else str(c.days_requested),
            document="Kept" if c.document is not None else "",
            recommendation=page.RECOMMENDATION_TEXT.get(c.recommendation or "", ""),
            status=page.CONDONATION_TEXT.get(c.status, c.status),
            sent_on=_fmt(c.sent_on) if c.sent_on else "",
            decided_on=_fmt(c.decided_on) if c.decided_on else "",
            reference=c.board_reference or "",
        )
        for c in listed.items
    ]
    html = page.render_register(
        page.RegisterData(
            school_name=tenancy.school_display_name(session),
            board_label=board_rule().label,
            year_label=year.label,
            unverified_note=_unverified_note(),
            rows=rows,
            truncated=listed.truncated,
            printed_on=_fmt(today_ist()),
        )
    )
    _audit(
        session,
        "attendance_condonation.register_printed",
        "academic_year",
        year.id,
        {"requests": len(rows)},
    )
    return html


# --- other modules --------------------------------------------------------------------------------


def export_tables(session: Session) -> list[Any]:
    """Worker only: this feature's tables for the full data export (``app.admin``)."""
    return erepo.export_tables(session)


__all__ = [
    "BOARD",
    "MANAGE",
    "READ",
    "RECOMMEND",
    "board_rule",
    "export_tables",
    "get_condonation",
    "get_settings",
    "list_condonations",
    "overview",
    "recommend_condonation",
    "record_condonation",
    "register_page",
    "rules",
    "section_eligibility",
    "set_condonation_status",
    "set_settings",
    "sheet_page",
    "update_condonation",
]
