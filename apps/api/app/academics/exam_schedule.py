"""Internal exam schedule, rooms, seating plans, hall tickets and invigilation duties (wave F10;
ADR-0074; FR-EXM-001..FR-EXM-050; lead defaults, PO to confirm; docs/05 §6.4c).

The school's own exams (``sis.exams``) only. A class timetable stays out of scope (docs/01
§7.3): nothing here plans weekly periods.

- **Who (FR-EXM-001).** ``exam.schedule.manage`` (principal, office admin, exam coordinator;
  school-wide) plans the schedule, rooms, seating plans and duties and unlocks a printed plan.
  ``exam.schedule.read`` also lets class teachers see their classes' papers and print their
  sections' hall tickets, and every holder see their own invigilation duties. Seating plans,
  door lists and the duty chart are school-wide reads (they list many sections).
- **Schedule (FR-EXM-002..FR-EXM-008).** Per class and catalogue subject of the exam's year: a
  date, a session (``FN``, ``AN``) and the IST window. Warnings, never refusals: the same class
  twice in one session (clash), a date the school calendar does not keep as a working day for
  the class (holiday, vacation, weekly off) or outside the academic year.
- **Rooms (FR-EXM-009, FR-EXM-010).** Bench rows x bench columns x seats per bench; archived,
  never deleted.
- **Seating plan (FR-EXM-011..FR-EXM-020).** One per exam session: every student actively
  enrolled in a class with a paper in that session, seated by ``exam_seating.place``
  (``interleave-v1``, documented there and in ADR-0074). Staff move or swap seats while it is a
  draft. Printing locks it (the web locks before it opens the door lists); a change after that
  needs an unlock with a reason (audited; the reason stays on the plan, not in the audit
  summary).
- **Hall tickets (FR-EXM-025..FR-EXM-032).** Per section: one A4 page per student (school, exam,
  name, class and section, roll and admission numbers, the class's papers and the room and seat
  of each session whose plan is locked). As an HTML print view, or one PDF made on the Chromium
  workers (``app.exports.hall_tickets``, kind ``hall_tickets``, builds it from
  :func:`hall_tickets_document`; academics never imports ``app.exports``). No photo (SchoolOS keeps
  none), never an Aadhaar digit, and never a fee check: owner decision D16 says dues are
  information only and never block a hall ticket, so this module never reads ``app.fees``.
- **Invigilation (FR-EXM-033..FR-EXM-040).** Staff memberships per room of a plan (one room per
  person per session); the duty chart and per-room door lists with the seat map.
- **Audit and logs (FR-EXM-041).** Every write and print is audited in its transaction with ids
  and counts; logs carry ids and counts only (invariant 5). Nothing here goes to an AI provider.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import uuid
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, cast
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.academics import calendar_service
from app.academics import exam_pages as page
from app.academics import exam_repository as repo
from app.academics import subject_repository as srepo
from app.academics.exam_config import rules
from app.academics.exam_models import SeatAssignment, SeatingPlan, SeatingPlanRoom
from app.academics.exam_schemas import (
    DutiesWrite,
    ExamClassOut,
    ExamScheduleOut,
    ExamSectionOut,
    ExamSubjectOut,
    InvigilatorOut,
    InvigilatorsOut,
    MyDutiesOut,
    MyDutyOut,
    PlanRoomOut,
    PlanUnlockIn,
    RoomIn,
    RoomOut,
    RoomsOut,
    RoomUpdate,
    ScheduleEntryOut,
    ScheduleWarningOut,
    ScheduleWrite,
    SeatingPlanCreate,
    SeatingPlanOut,
    SeatMoveIn,
    SeatOut,
    SessionOut,
    SessionRuleOut,
)
from app.academics.exam_seating import (
    ALGORITHM,
    NotEnoughSeats,
    Paper,
    RoomGrid,
    Seat,
    Sitter,
    clashes,
    place,
    same_class_neighbours,
    seat_label,
)
from app.academics.models import Exam
from app.audit import service as audit
from app.authz.context import UserContext
from app.authz.scope import section_visible, visible_class_ids
from app.core.errors import Conflict, NotFound, PreconditionFailed, ValidationFailed
from app.core.ids import new_id
from app.core.logging import get_context, get_logger
from app.core.redaction import contains_full_aadhaar
from app.core.report_format import fmt_date
from app.identity import service as identity
from app.students import service as students
from app.tenancy import service as tenancy
from app.tenancy.schemas import ClassOut, SectionOut

READ: Final = "exam.schedule.read"
MANAGE: Final = "exam.schedule.manage"
HALL_TICKETS_KIND: Final = "hall_tickets"
CLASS_KEY: Final = "exam_seating"
IST: Final = ZoneInfo("Asia/Kolkata")
TBA: Final = "To be announced"
LOCKED_CODE: Final = "seating_plan_locked"
NOT_LOCKED_CODE: Final = "seating_plan_not_locked"

log = get_logger(__name__)

# A bad file stops the API at start-up.
rules()


# --- helpers --------------------------------------------------------------------------------------


def _request_id() -> str | None:
    value = get_context().get("request_id")
    return value if isinstance(value, str) else None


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
        request_id=_request_id(),
    )


def _error(field: str, code: str) -> dict[str, str]:
    return {"field": field, "code": code, "message_key": f"errors.{code}"}


def _refuse(field: str, code: str) -> ValidationFailed:
    return ValidationFailed([_error(field, code)])


def today_ist(now: dt.datetime | None = None) -> dt.date:
    return (now or dt.datetime.now(dt.UTC)).astimezone(IST).date()


def _roll_key(roll: str | None) -> tuple[int, int, str]:
    if roll is None:
        return (2, 0, "")
    digits = roll.strip()
    return (0, int(digits), digits) if digits.isdecimal() else (1, 0, digits.casefold())


def _session_label(key: str) -> str:
    return rules().sessions[cast(Any, key)].label


def _session_order(sits_on: dt.date, key: str) -> tuple[dt.date, bool]:
    """The forenoon before the afternoon of a day ("AN" sorts before "FN" as text)."""
    return sits_on, key != "FN"


def _session_text(sits_on: dt.date, key: str) -> str:
    return f"{fmt_date(sits_on)} {_session_label(key)}"


def _exam(session: Session, exam_id: uuid.UUID, *, lock: bool = False) -> Exam:
    from app.academics import repository as arepo  # noqa: PLC0415 - same module, no cycle

    row = repo.lock_exam(session, exam_id) if lock else arepo.get_exam(session, exam_id)
    if row is None:
        raise NotFound("Exam not found")
    return row


def _plan(session: Session, plan_id: uuid.UUID, *, lock: bool = False) -> SeatingPlan:
    row = repo.get_plan(session, plan_id, lock=lock)
    if row is None:
        raise NotFound("Seating plan not found")
    return row


def _check_version(row: SeatingPlan, expected: int) -> None:
    if row.version != expected:
        raise PreconditionFailed("The seating plan was changed by someone else. Reload it.")


def _ensure_draft(row: SeatingPlan) -> None:
    if row.status == "locked":
        raise Conflict(
            "This seating plan was printed and is locked. Unlock it with a reason to change it.",
            code=LOCKED_CODE,
        )


@dataclass(frozen=True, slots=True)
class _Structure:
    classes: dict[uuid.UUID, ClassOut]
    sections: list[SectionOut]

    def label(self, section: SectionOut) -> str:
        klass = self.classes.get(section.class_id)
        return f"{klass.code}-{section.name}" if klass else section.name

    def class_label(self, class_id: uuid.UUID) -> str:
        klass = self.classes.get(class_id)
        return klass.display_en if klass else "-"


def _structure(session: Session, year_id: uuid.UUID) -> _Structure:
    classes = {c.id: c for c in tenancy.list_classes(session, include_archived=False)}
    sections = [
        s
        for s in tenancy.list_sections(session, academic_year_id=year_id, include_archived=False)
        if s.class_id in classes
    ]
    return _Structure(classes=classes, sections=sections)


def _reach(ctx: UserContext, structure: _Structure) -> frozenset[uuid.UUID] | None:
    """Class ids the caller sees papers of (``None``: all)."""
    if ctx.has(MANAGE) and ctx.scope_for(MANAGE).school_wide:
        return None
    return visible_class_ids(ctx, READ, structure.sections)


# --- schedule (FR-EXM-002..FR-EXM-008) ------------------------------------------------------------


def _warnings(
    entries: Sequence[Any], calendar: Any, year_start: dt.date, year_end: dt.date
) -> dict[uuid.UUID, list[ScheduleWarningOut]]:
    papers = [Paper(str(e.id), e.class_id, e.sits_on, e.session) for e in entries]
    clashing = clashes(papers)
    out: dict[uuid.UUID, list[ScheduleWarningOut]] = {}
    for e in entries:
        found: list[ScheduleWarningOut] = []
        if str(e.id) in clashing:
            found.append(
                ScheduleWarningOut(
                    code="clash",
                    detail="The class has another paper in the same session.",
                )
            )
        if not year_start <= e.sits_on <= year_end:
            found.append(
                ScheduleWarningOut(code="outside_year", detail="The date is outside the year.")
            )
        elif calendar is not None:
            info = calendar.day(e.sits_on, e.class_id)
            if info.kind in ("holiday", "vacation"):
                found.append(
                    ScheduleWarningOut(
                        code="holiday", detail=info.name or "A holiday in the school calendar."
                    )
                )
            elif not info.working:
                found.append(
                    ScheduleWarningOut(
                        code="not_working_day",
                        detail="Not a working day in the school calendar.",
                    )
                )
        out[e.id] = found
    return out


def _schedule_version(entries: Iterable[Any]) -> str:
    """A fingerprint of the exam's papers (ids and versions; FR-EXM-051)."""
    papers = ",".join(sorted(f"{e.id}:{e.version}" for e in entries))
    return hashlib.sha256(papers.encode("ascii")).hexdigest()[:32]


def _schedule_out(session: Session, ctx: UserContext, exam: Exam) -> ExamScheduleOut:
    year = tenancy.get_academic_year(session, exam.academic_year_id)
    structure = _structure(session, year.id)
    allowed = _reach(ctx, structure)
    with_sections = {s.class_id for s in structure.sections}
    classes = sorted(
        (
            c
            for c in structure.classes.values()
            if c.id in with_sections and (allowed is None or c.id in allowed)
        ),
        key=lambda c: (c.sort_order, c.code),
    )
    catalogue = srepo.list_subjects(session, year.id, [c.id for c in classes])
    by_class: dict[uuid.UUID, list[ExamSubjectOut]] = defaultdict(list)
    every = repo.entries_of_exam(session, exam.id)
    with_paper = {(e.class_id, e.subject_id) for e in every}
    for s in catalogue:
        # A retired subject stays in the grid while it has a paper, so it can be removed.
        if s.retired_at is None or (s.class_id, s.id) in with_paper:
            by_class[s.class_id].append(
                ExamSubjectOut(id=s.id, code=s.code, name=s.name, retired=s.retired_at is not None)
            )
    calendar = calendar_service.year_calendar(session, year)
    warnings = _warnings(every, calendar, year.starts_on, year.ends_on)
    names = {
        k: v.name for k, v in srepo.subjects_by_id(session, {e.subject_id for e in every}).items()
    }
    shown = [e for e in every if allowed is None or e.class_id in allowed]
    entries = [
        ScheduleEntryOut(
            id=e.id,
            class_id=e.class_id,
            class_label=structure.class_label(e.class_id),
            subject_id=e.subject_id,
            subject_name=names.get(e.subject_id, "-"),
            sits_on=e.sits_on,
            session=cast(Any, e.session),
            starts_at=e.starts_at,
            ends_at=e.ends_at,
            warnings=warnings.get(e.id, []),
            version=e.version,
        )
        for e in shown
    ]
    plans = {(p.sits_on, p.session): p for p in repo.plans_of_exam(session, exam.id)}
    slots: dict[tuple[dt.date, str], set[uuid.UUID]] = defaultdict(set)
    for e in shown:
        slots[(e.sits_on, e.session)].add(e.class_id)
    sessions = [
        SessionOut(
            sits_on=day,
            session=cast(Any, key),
            classes=len(class_ids),
            plan_id=plans[(day, key)].id if (day, key) in plans else None,
            plan_status=cast(Any, plans[(day, key)].status) if (day, key) in plans else None,
            seated=plans[(day, key)].students if (day, key) in plans else 0,
        )
        for (day, key), class_ids in sorted(slots.items(), key=lambda s: _session_order(*s[0]))
    ]
    return ExamScheduleOut(
        exam_id=exam.id,
        exam_name=exam.name,
        academic_year_id=exam.academic_year_id,
        entries=entries,
        sessions=sessions,
        classes=[
            ExamClassOut(
                class_id=c.id,
                class_label=c.display_en,
                subjects=by_class[c.id],
                sections=[
                    ExamSectionOut(id=x.id, label=f"{c.display_en} {x.name}")
                    for x in sorted(structure.sections, key=lambda x: x.name)
                    if x.class_id == c.id and section_visible(ctx, READ, x)
                ],
            )
            for c in classes
        ],
        session_rules=[
            SessionRuleOut(session=k, label=v.label, starts_at=v.starts_at, ends_at=v.ends_at)
            for k, v in rules().sessions.items()
        ],
        warnings=sum(1 for e in entries if e.warnings),
        schedule_version=_schedule_version(every),
        can_manage=ctx.has(MANAGE) and ctx.scope_for(MANAGE).school_wide,
    )


def get_schedule(session: Session, ctx: UserContext, exam_id: uuid.UUID) -> ExamScheduleOut:
    """The exam's papers of the classes the caller reaches, with warnings, the sessions and
    their plans (``exam.schedule.read``; FR-EXM-002). 404 for another school's exam."""
    return _schedule_out(session, ctx, _exam(session, exam_id))


def _locked_sessions(session: Session, exam_id: uuid.UUID) -> set[tuple[dt.date, str]]:
    return {
        (p.sits_on, p.session) for p in repo.plans_of_exam(session, exam_id) if p.status == "locked"
    }


def save_schedule(  # noqa: PLR0912, PLR0915 - one pass validates and diffs the grid
    session: Session, ctx: UserContext, exam_id: uuid.UUID, data: ScheduleWrite
) -> ExamScheduleOut:
    """Replace the exam's schedule (``exam.schedule.manage``; FR-EXM-003, FR-EXM-004): papers
    with an ``id`` are updated (``expected_version``, 412 when changed), papers without are
    added, saved papers left out are removed. With ``expected_schedule_version`` a
    paper someone else added or removed since is a 412 too (FR-EXM-051). Clashes and holidays
    are warnings. Errors: 409
    ``seating_plan_locked`` (a paper of a session whose plan is printed changes); 412
    ``schedule_changed``; 422 ``class_not_found``, ``subject_not_in_catalogue``,
    ``duplicate_paper``, ``invalid_window``, ``entry_not_found``, ``class_changed``,
    ``too_many``. Audit ``exam.schedule.saved`` (counts)."""
    exam = _exam(session, exam_id, lock=True)
    limits = rules().limits
    if len(data.entries) > limits.max_entries:
        raise _refuse("entries", "too_many")
    structure = _structure(session, exam.academic_year_id)
    with_sections = {s.class_id for s in structure.sections}
    subjects = srepo.subjects_by_id(session, {e.subject_id for e in data.entries})
    existing = {e.id: e for e in repo.entries_of_exam(session, exam.id)}
    if data.expected_schedule_version not in (None, _schedule_version(existing.values())):
        raise PreconditionFailed(
            "The schedule was changed by someone else. Reload it.", code="schedule_changed"
        )
    locked = _locked_sessions(session, exam.id)
    seen: set[tuple[uuid.UUID, uuid.UUID]] = set()
    errors: list[dict[str, str]] = []
    inserts: list[dict[str, Any]] = []
    updates: list[tuple[uuid.UUID, int, dict[str, Any]]] = []
    touched: set[tuple[dt.date, str]] = set()
    for i, item in enumerate(data.entries):
        field = f"entries[{i}]"
        rule = rules().sessions[item.session]
        starts = item.starts_at or rule.starts_at
        ends = item.ends_at or rule.ends_at
        subject = subjects.get(item.subject_id)
        if item.class_id not in with_sections:
            errors.append(_error(f"{field}.class_id", "class_not_found"))
            continue
        stored = existing.get(item.id) if item.id is not None else None
        if (
            subject is None
            or subject.class_id != item.class_id
            or subject.academic_year_id != exam.academic_year_id
            # A paper already saved may stay when its subject is retired (FR-EXM-052).
            or (
                subject.retired_at is not None
                and (stored is None or stored.subject_id != subject.id)
            )
        ):
            errors.append(_error(f"{field}.subject_id", "subject_not_in_catalogue"))
            continue
        if (item.class_id, item.subject_id) in seen:
            errors.append(_error(f"{field}.subject_id", "duplicate_paper"))
            continue
        seen.add((item.class_id, item.subject_id))
        if ends <= starts:
            errors.append(_error(f"{field}.ends_at", "invalid_window"))
            continue
        values = {
            "subject_id": item.subject_id,
            "sits_on": item.sits_on,
            "session": item.session,
            "starts_at": starts,
            "ends_at": ends,
        }
        if item.id is None:
            inserts.append(
                {
                    "id": new_id(),
                    "tenant_id": ctx.tenant_id,
                    "exam_id": exam.id,
                    "class_id": item.class_id,
                    "created_by": ctx.user_id,
                    "updated_by": ctx.user_id,
                    **values,
                }
            )
            touched.add((item.sits_on, item.session))
            continue
        old = existing.get(item.id)
        if old is None:
            errors.append(_error(f"{field}.id", "entry_not_found"))
            continue
        if old.class_id != item.class_id:
            errors.append(_error(f"{field}.class_id", "class_changed"))
            continue
        if item.expected_version is not None and item.expected_version != old.version:
            raise PreconditionFailed(
                "The schedule was changed by someone else. Reload it.", code="schedule_changed"
            )
        if any(getattr(old, k) != v for k, v in values.items()):
            updates.append((old.id, old.version, values))
            touched.add((old.sits_on, old.session))
            touched.add((item.sits_on, item.session))
    if errors:
        raise ValidationFailed(errors)
    kept = {item.id for item in data.entries if item.id is not None}
    removed = [e for i, e in existing.items() if i not in kept]
    touched |= {(e.sits_on, e.session) for e in removed}
    if touched & locked:
        raise Conflict(
            "A session whose seating plan is printed would change. Unlock its plan first.",
            code=LOCKED_CODE,
        )
    repo.delete_entries(session, [e.id for e in removed])
    for entry_id, version, values in updates:
        if not repo.update_entry(
            session, entry_id, {**values, "updated_by": ctx.user_id}, expected_version=version
        ):
            raise PreconditionFailed(
                "The schedule was changed by someone else. Reload it.", code="schedule_changed"
            )
    repo.insert_entries(session, inserts)
    out = _schedule_out(session, ctx, exam)
    _audit(
        session,
        "exam.schedule.saved",
        "exam",
        exam.id,
        {
            "added": len(inserts),
            "changed": len(updates),
            "removed": len(removed),
            "papers": len(data.entries),
            "with_warnings": out.warnings,
        },
    )
    log.info("academics.exam_schedule_saved", resource_id=exam.id, count=len(data.entries))
    return out


# --- rooms (FR-EXM-009, FR-EXM-010) ---------------------------------------------------------------


def _room_out(row: Any) -> RoomOut:
    return RoomOut(
        id=row.id,
        name=row.name,
        bench_rows=row.bench_rows,
        bench_columns=row.bench_columns,
        seats_per_bench=row.seats_per_bench,
        capacity=row.bench_rows * row.bench_columns * row.seats_per_bench,
        active=row.active,
        version=row.version,
    )


def list_rooms(session: Session, ctx: UserContext) -> RoomsOut:
    """The school's exam rooms by name (``exam.schedule.read``; FR-EXM-009)."""
    return RoomsOut(items=[_room_out(r) for r in repo.list_rooms(session)])


def _check_room_name(session: Session, data: RoomIn, skip: uuid.UUID | None = None) -> None:
    if contains_full_aadhaar(data.name):
        raise _refuse("name", "aadhaar_full_number_rejected")
    if repo.room_name_taken(session, data.name, skip=skip):
        raise Conflict("Another room already has this name.", code="room_name_taken")


def create_room(session: Session, ctx: UserContext, data: RoomIn) -> RoomOut:
    """Add a room (``exam.schedule.manage``; FR-EXM-009). Errors: 409 ``room_name_taken``; 422
    ``too_many``. Audit ``exam.room.created``."""
    if repo.room_count(session) >= rules().limits.max_rooms:
        raise _refuse("name", "too_many")
    _check_room_name(session, data)
    row = repo.insert_room(
        session,
        id=new_id(),
        tenant_id=ctx.tenant_id,
        name=data.name,
        bench_rows=data.bench_rows,
        bench_columns=data.bench_columns,
        seats_per_bench=data.seats_per_bench,
        created_by=ctx.user_id,
        updated_by=ctx.user_id,
    )
    out = _room_out(row)
    _audit(session, "exam.room.created", "exam_room", row.id, {"capacity": out.capacity})
    return out


def update_room(
    session: Session,
    ctx: UserContext,
    room_id: uuid.UUID,
    data: RoomUpdate,
    *,
    expected_version: int,
) -> RoomOut:
    """Change or archive a room (``exam.schedule.manage``; ``If-Match``; FR-EXM-010). Plans
    already made keep the grid they were made with. Errors: 409 ``room_name_taken``; 412."""
    row = repo.get_room(session, room_id)
    if row is None:
        raise NotFound("Room not found")
    if row.version != expected_version:
        raise PreconditionFailed("The room was changed by someone else. Reload it.")
    _check_room_name(session, data, skip=row.id)
    values = {
        "name": data.name,
        "bench_rows": data.bench_rows,
        "bench_columns": data.bench_columns,
        "seats_per_bench": data.seats_per_bench,
        "active": data.active,
    }
    changed = sorted(k for k, v in values.items() if getattr(row, k) != v)
    updated = repo.update_room(
        session, row.id, {**values, "updated_by": ctx.user_id}, expected_version=expected_version
    )
    if updated is None:
        raise PreconditionFailed("The room was changed by someone else. Reload it.")
    _audit(session, "exam.room.updated", "exam_room", row.id, {"fields": changed})
    return _room_out(updated)


# --- seating plans (FR-EXM-011..FR-EXM-020) ------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Pupil:
    student_id: uuid.UUID
    section: SectionOut
    full_name: str | None
    admission_no: str | None
    roll_no: str | None


def _pupils(
    session: Session, structure: _Structure, year_id: uuid.UUID, sections: Sequence[SectionOut]
) -> list[_Pupil]:
    """Students actively enrolled in ``sections``, by class order, section, roll and name."""
    by_id = {s.id: s for s in sections}
    enrolments = students.enrolled_in_sections(
        session, academic_year_id=year_id, section_ids=list(by_id)
    )
    values = students.canonical_values(
        session, [e.student_id for e in enrolments], ["full_name", "admission_no"]
    )
    out: list[_Pupil] = []
    for e in enrolments:
        vals = values.get(e.student_id, {})
        name = vals.get("full_name")
        adm = vals.get("admission_no")
        out.append(
            _Pupil(
                student_id=e.student_id,
                section=by_id[e.section_id],
                full_name=name.value if name else None,
                admission_no=adm.value if adm else None,
                roll_no=e.roll_no,
            )
        )

    def order(p: _Pupil) -> tuple[Any, ...]:
        klass = structure.classes.get(p.section.class_id)
        return (
            klass.sort_order if klass else 0,
            p.section.name.casefold(),
            _roll_key(p.roll_no),
            (p.full_name or "").casefold(),
            str(p.student_id),
        )

    return sorted(out, key=order)


def _sitting(
    session: Session, exam: Exam, structure: _Structure, sits_on: dt.date, key: str
) -> list[_Pupil]:
    class_ids = {
        e.class_id
        for e in repo.entries_of_exam(session, exam.id)
        if e.sits_on == sits_on and e.session == key
    }
    sections = [s for s in structure.sections if s.class_id in class_ids]
    return _pupils(session, structure, exam.academic_year_id, sections)


def _grids(rooms: Sequence[SeatingPlanRoom]) -> list[RoomGrid]:
    return [RoomGrid(r.room_id, r.bench_rows, r.bench_columns, r.seats_per_bench) for r in rooms]


def _plan_out(session: Session, plan: SeatingPlan) -> SeatingPlanOut:
    exam = _exam(session, plan.exam_id)
    structure = _structure(session, exam.academic_year_id)
    rooms = repo.plan_rooms(session, [plan.id])
    names = {k: v.name for k, v in repo.rooms_by_id(session, [r.room_id for r in rooms]).items()}
    seats = repo.seats_of(session, [plan.id])
    sitting = _sitting(session, exam, structure, plan.sits_on, plan.session)
    pupils = {p.student_id: p for p in sitting}
    missing = [s.student_id for s in seats if s.student_id not in pupils]
    if missing:
        # Seated earlier but no longer sitting (moved section, left): still shown by id.
        extra_values = students.canonical_values(session, missing, ["full_name", "admission_no"])
    else:
        extra_values = {}
    sections = {s.id: s for s in structure.sections}
    duties = repo.duties_of(session, [plan.id])
    people = identity.member_display_names(session, {d.membership_id for d in duties})
    by_room: dict[uuid.UUID, list[SeatOut]] = defaultdict(list)
    per_bench = {r.room_id: r.seats_per_bench for r in rooms}
    for s in seats:
        p = pupils.get(s.student_id)
        section = sections.get(s.section_id)
        vals = extra_values.get(s.student_id, {})
        name = p.full_name if p else (vals["full_name"].value if "full_name" in vals else None)
        adm = (
            p.admission_no
            if p
            else (vals["admission_no"].value if "admission_no" in vals else None)
        )
        by_room[s.room_id].append(
            SeatOut(
                student_id=s.student_id,
                full_name=name,
                roll_no=p.roll_no if p else None,
                admission_no=adm,
                class_id=section.class_id if section else uuid.UUID(int=0),
                section_id=s.section_id,
                section_label=structure.label(section) if section else "-",
                bench_row=s.bench_row,
                bench_column=s.bench_column,
                bench_seat=s.bench_seat,
                label=seat_label(
                    Seat(s.room_id, s.bench_row, s.bench_column, s.bench_seat),
                    per_bench.get(s.room_id, 1),
                ),
                version=s.version,
            )
        )
    on_duty: dict[uuid.UUID, list[InvigilatorOut]] = defaultdict(list)
    for d in duties:
        on_duty[d.room_id].append(
            InvigilatorOut(
                membership_id=d.membership_id, display_name=people.get(d.membership_id, "-")
            )
        )
    seated = {s.student_id for s in seats}
    return SeatingPlanOut(
        id=plan.id,
        exam_id=exam.id,
        exam_name=exam.name,
        sits_on=plan.sits_on,
        session=cast(Any, plan.session),
        status=cast(Any, plan.status),
        algorithm=plan.algorithm,
        students=plan.students,
        same_class_neighbours=plan.same_class_neighbours,
        sitting_now=len(sitting),
        not_seated=sum(1 for p in sitting if p.student_id not in seated),
        locked_at=plan.locked_at,
        unlocked_at=plan.unlocked_at,
        unlock_reason=plan.unlock_reason,
        rooms=[
            PlanRoomOut(
                room_id=r.room_id,
                name=names.get(r.room_id, "-"),
                position=r.position,
                bench_rows=r.bench_rows,
                bench_columns=r.bench_columns,
                seats_per_bench=r.seats_per_bench,
                capacity=r.bench_rows * r.bench_columns * r.seats_per_bench,
                seats=by_room.get(r.room_id, []),
                invigilators=on_duty.get(r.room_id, []),
            )
            for r in rooms
        ],
        version=plan.version,
    )


def create_plan(  # noqa: PLR0912 - each refusal is one plain check
    session: Session, ctx: UserContext, exam_id: uuid.UUID, data: SeatingPlanCreate
) -> SeatingPlanOut:
    """Make the session's seating plan, or remake it while it is a draft
    (``exam.schedule.manage``; FR-EXM-011..FR-EXM-016): every student of the classes with a
    paper in the session, seated by ``interleave-v1`` over the rooms in the order given.
    Invigilators of rooms that stay are kept. Errors: 409 ``seating_plan_locked``; 422
    ``session_not_scheduled``, ``room_not_found``, ``room_archived``, ``duplicate_room``,
    ``no_students``, ``too_many_students``, ``not_enough_seats``. Audit
    ``exam.seating_plan.generated`` (counts)."""
    exam = _exam(session, exam_id, lock=True)
    limits = rules().limits
    if not any(
        e.sits_on == data.sits_on and e.session == data.session
        for e in repo.entries_of_exam(session, exam.id)
    ):
        raise _refuse("sits_on", "session_not_scheduled")
    if len(set(data.room_ids)) != len(data.room_ids):
        raise _refuse("room_ids", "duplicate_room")
    if len(data.room_ids) > limits.max_plan_rooms:
        raise _refuse("room_ids", "too_many")
    rooms = repo.rooms_by_id(session, data.room_ids)
    for i, room_id in enumerate(data.room_ids):
        room = rooms.get(room_id)
        if room is None:
            raise _refuse(f"room_ids[{i}]", "room_not_found")
        if not room.active:
            raise _refuse(f"room_ids[{i}]", "room_archived")
    existing = repo.plan_of_session(session, exam.id, data.sits_on, data.session)
    if existing is not None:
        _ensure_draft(existing)
    structure = _structure(session, exam.academic_year_id)
    pupils = _sitting(session, exam, structure, data.sits_on, data.session)
    if not pupils:
        raise _refuse("sits_on", "no_students")
    if len(pupils) > limits.max_plan_students:
        raise _refuse("sits_on", "too_many_students")
    ranks = {c.id: c.sort_order for c in structure.classes.values()}
    sitters = [
        Sitter(p.student_id, p.section.class_id, ranks.get(p.section.class_id, 0), p.section.id)
        for p in pupils
    ]
    grids = [
        RoomGrid(r, rooms[r].bench_rows, rooms[r].bench_columns, rooms[r].seats_per_bench)
        for r in data.room_ids
    ]
    try:
        placed = place(sitters, grids)
    except NotEnoughSeats as err:
        raise ValidationFailed(
            [_error("room_ids", "not_enough_seats")],
            detail=f"{err.students} students sit this session but the rooms seat {err.seats}.",
        ) from None
    values = {
        "status": "draft",
        "algorithm": ALGORITHM,
        "students": len(placed.seats),
        "same_class_neighbours": placed.same_class_neighbours,
        "updated_by": ctx.user_id,
    }
    kept_duties: list[tuple[uuid.UUID, uuid.UUID]] = []
    if existing is None:
        plan = repo.insert_plan(
            session,
            id=new_id(),
            tenant_id=ctx.tenant_id,
            exam_id=exam.id,
            sits_on=data.sits_on,
            session=data.session,
            created_by=ctx.user_id,
            **values,
        )
    else:
        kept_duties = [
            d for d in repo.clear_plan(session, existing.id) if d[0] in set(data.room_ids)
        ]
        updated = repo.update_plan(session, existing.id, values, expected_version=existing.version)
        if updated is None:
            raise PreconditionFailed("The seating plan was changed by someone else. Reload it.")
        plan = updated
    repo.insert_plan_rooms(
        session,
        [
            {
                "id": new_id(),
                "tenant_id": ctx.tenant_id,
                "plan_id": plan.id,
                "room_id": g.room_id,
                "position": i,
                "bench_rows": g.bench_rows,
                "bench_columns": g.bench_columns,
                "seats_per_bench": g.seats_per_bench,
            }
            for i, g in enumerate(grids, start=1)
        ],
    )
    section_of = {s.student_id: s.section_id for s in sitters}
    repo.insert_seats(
        session,
        [
            {
                "id": new_id(),
                "tenant_id": ctx.tenant_id,
                "plan_id": plan.id,
                "room_id": seat.room_id,
                "student_id": sid,
                "section_id": section_of[sid],
                "bench_row": seat.bench_row,
                "bench_column": seat.bench_column,
                "bench_seat": seat.bench_seat,
                "updated_by": ctx.user_id,
            }
            for sid, seat in placed.seats.items()
        ],
    )
    repo.replace_duties(
        session,
        plan.id,
        [
            {
                "id": new_id(),
                "tenant_id": ctx.tenant_id,
                "plan_id": plan.id,
                "room_id": room_id,
                "membership_id": membership_id,
                "created_by": ctx.user_id,
            }
            for room_id, membership_id in kept_duties
        ],
    )
    used = {s.room_id for s in placed.seats.values()}
    _audit(
        session,
        "exam.seating_plan.generated",
        "seating_plan",
        plan.id,
        {
            "exam_id": str(exam.id),
            "remade": existing is not None,
            "rooms": len(grids),
            "rooms_used": len(used),
            "students": len(placed.seats),
            "same_class_neighbours": placed.same_class_neighbours,
            "algorithm": ALGORITHM,
        },
    )
    log.info("academics.seating_plan_generated", resource_id=plan.id, count=len(placed.seats))
    return _plan_out(session, plan)


def get_plan(session: Session, ctx: UserContext, plan_id: uuid.UUID) -> SeatingPlanOut:
    """One seating plan with its rooms, seats and invigilators (``exam.schedule.read``,
    school-wide; FR-EXM-017)."""
    return _plan_out(session, _plan(session, plan_id))


def _bump(
    session: Session, ctx: UserContext, plan: SeatingPlan, values: Mapping[str, Any]
) -> SeatingPlan:
    updated = repo.update_plan(
        session, plan.id, {**values, "updated_by": ctx.user_id}, expected_version=plan.version
    )
    if updated is None:
        raise PreconditionFailed("The seating plan was changed by someone else. Reload it.")
    return updated


def move_seat(
    session: Session,
    ctx: UserContext,
    plan_id: uuid.UUID,
    data: SeatMoveIn,
    *,
    expected_version: int,
) -> SeatingPlanOut:
    """Move a seated student to another seat of the plan; a student already there takes the
    first one's seat (``exam.schedule.manage``; ``If-Match``; FR-EXM-018). Errors: 409
    ``seating_plan_locked``; 412; 422 ``student_not_seated``, ``seat_not_in_room``. Audit
    ``exam.seating_plan.seat_moved``."""
    plan = _plan(session, plan_id, lock=True)
    _check_version(plan, expected_version)
    _ensure_draft(plan)
    rooms = repo.plan_rooms(session, [plan.id])
    grids = {g.room_id: g for g in _grids(rooms)}
    target = Seat(data.room_id, data.bench_row, data.bench_column, data.bench_seat)
    grid = grids.get(data.room_id)
    if grid is None or not grid.contains(target):
        raise _refuse("bench_row", "seat_not_in_room")
    seats = repo.seats_of(session, [plan.id])
    mover = next((s for s in seats if s.student_id == data.student_id), None)
    if mover is None:
        raise _refuse("student_id", "student_not_seated")
    here = Seat(mover.room_id, mover.bench_row, mover.bench_column, mover.bench_seat)
    occupant = next(
        (s for s in seats if Seat(s.room_id, s.bench_row, s.bench_column, s.bench_seat) == target),
        None,
    )
    swapped = occupant is not None and occupant.id != mover.id
    if here != target:
        repo.defer_seat_check(session)
        repo.move_seat(session, mover.id, _seat_values(target, ctx))
        if occupant is not None and swapped:
            repo.move_seat(session, occupant.id, _seat_values(here, ctx))
    after = repo.seats_of(session, [plan.id])
    year_id = _exam(session, plan.exam_id).academic_year_id
    sections = {s.id: s.class_id for s in tenancy.list_sections(session, academic_year_id=year_id)}
    class_of = {s.student_id: sections.get(s.section_id, s.section_id) for s in after}
    count = same_class_neighbours(
        {s.student_id: Seat(s.room_id, s.bench_row, s.bench_column, s.bench_seat) for s in after},
        class_of,
        list(grids.values()),
    )
    updated = _bump(session, ctx, plan, {"same_class_neighbours": count})
    _audit(
        session,
        "exam.seating_plan.seat_moved",
        "seating_plan",
        plan.id,
        {"swapped": swapped, "same_class_neighbours": count},
    )
    return _plan_out(session, updated)


def _seat_values(seat: Seat, ctx: UserContext) -> dict[str, Any]:
    return {
        "room_id": seat.room_id,
        "bench_row": seat.bench_row,
        "bench_column": seat.bench_column,
        "bench_seat": seat.bench_seat,
        "updated_by": ctx.user_id,
    }


def lock_plan(
    session: Session, ctx: UserContext, plan_id: uuid.UUID, *, expected_version: int
) -> SeatingPlanOut:
    """Lock the plan for printing (``exam.schedule.manage``; ``If-Match``; FR-EXM-019). A plan
    that is already locked is answered as it is. Audit ``exam.seating_plan.locked``."""
    plan = _plan(session, plan_id, lock=True)
    if plan.status == "locked":
        return _plan_out(session, plan)
    _check_version(plan, expected_version)
    updated = _bump(
        session,
        ctx,
        plan,
        {"status": "locked", "locked_at": dt.datetime.now(dt.UTC), "locked_by": ctx.user_id},
    )
    _audit(
        session,
        "exam.seating_plan.locked",
        "seating_plan",
        plan.id,
        {"students": plan.students, "relock": plan.unlocked_at is not None},
    )
    return _plan_out(session, updated)


def unlock_plan(
    session: Session,
    ctx: UserContext,
    plan_id: uuid.UUID,
    data: PlanUnlockIn,
    *,
    expected_version: int,
) -> SeatingPlanOut:
    """Unlock a printed plan so seats can change (``exam.schedule.manage``; ``If-Match``;
    FR-EXM-020) with a reason (at least ``min_unlock_reason_chars``; no Aadhaar numbers). The
    reason stays on the plan; the audit summary carries its length. Errors: 409
    ``seating_plan_not_locked``; 412; 422 ``reason_too_short``. Audit
    ``exam.seating_plan.unlocked``."""
    if contains_full_aadhaar(data.reason):
        raise _refuse("reason", "aadhaar_full_number_rejected")
    if len(data.reason) < rules().min_unlock_reason_chars:
        raise _refuse("reason", "reason_too_short")
    plan = _plan(session, plan_id, lock=True)
    _check_version(plan, expected_version)
    if plan.status != "locked" or plan.locked_at is None:
        raise Conflict("This seating plan is not locked.", code=NOT_LOCKED_CODE)
    locked_at = plan.locked_at
    updated = _bump(
        session,
        ctx,
        plan,
        {
            "status": "draft",
            "locked_at": None,
            "locked_by": None,
            "unlocked_at": dt.datetime.now(dt.UTC),
            "unlocked_by": ctx.user_id,
            "unlock_reason": data.reason,
        },
    )
    _audit(
        session,
        "exam.seating_plan.unlocked",
        "seating_plan",
        plan.id,
        {"locked_at": locked_at.isoformat(), "reason_chars": len(data.reason)},
    )
    log.info("academics.seating_plan_unlocked", resource_id=plan.id)
    return _plan_out(session, updated)


# --- invigilation (FR-EXM-033..FR-EXM-040) --------------------------------------------------------


def _candidates(session: Session) -> dict[uuid.UUID, str]:
    ids = identity.active_holders(session, READ)
    return dict(identity.member_display_names(session, ids))


def invigilators(session: Session, ctx: UserContext) -> InvigilatorsOut:
    """Staff who can be put on duty: active members whose roles grant ``exam.schedule.read``
    (so they can see their duties), by name (``exam.schedule.manage``; FR-EXM-033)."""
    people = _candidates(session)
    return InvigilatorsOut(
        items=sorted(
            (InvigilatorOut(membership_id=m, display_name=n) for m, n in people.items()),
            key=lambda p: (p.display_name.casefold(), str(p.membership_id)),
        )
    )


def set_duties(
    session: Session,
    ctx: UserContext,
    plan_id: uuid.UUID,
    data: DutiesWrite,
    *,
    expected_version: int,
) -> SeatingPlanOut:
    """Replace the plan's invigilators, room by room (``exam.schedule.manage``; ``If-Match``;
    FR-EXM-034): rooms left out keep nobody. Allowed on a locked plan too (duties are not
    seats). Errors: 412; 422 ``room_not_in_plan``, ``invigilator_not_eligible``,
    ``invigilator_twice``, ``too_many``. Audit ``exam.invigilation.assigned`` (counts)."""
    plan = _plan(session, plan_id, lock=True)
    _check_version(plan, expected_version)
    in_plan = {r.room_id for r in repo.plan_rooms(session, [plan.id])}
    people = _candidates(session)
    seen_rooms: set[uuid.UUID] = set()
    seen: set[uuid.UUID] = set()
    rows: list[dict[str, Any]] = []
    for i, room in enumerate(data.rooms):
        if room.room_id not in in_plan or room.room_id in seen_rooms:
            raise _refuse(f"rooms[{i}].room_id", "room_not_in_plan")
        seen_rooms.add(room.room_id)
        if len(room.membership_ids) > rules().limits.max_invigilators_per_room:
            raise _refuse(f"rooms[{i}].membership_ids", "too_many")
        for j, membership_id in enumerate(room.membership_ids):
            field = f"rooms[{i}].membership_ids[{j}]"
            if membership_id not in people:
                raise _refuse(field, "invigilator_not_eligible")
            if membership_id in seen:
                raise _refuse(field, "invigilator_twice")
            seen.add(membership_id)
            rows.append(
                {
                    "id": new_id(),
                    "tenant_id": ctx.tenant_id,
                    "plan_id": plan.id,
                    "room_id": room.room_id,
                    "membership_id": membership_id,
                    "created_by": ctx.user_id,
                }
            )
    repo.replace_duties(session, plan.id, rows)
    updated = _bump(session, ctx, plan, {})
    _audit(
        session,
        "exam.invigilation.assigned",
        "seating_plan",
        plan.id,
        {"rooms": len(seen_rooms), "invigilators": len(rows)},
    )
    return _plan_out(session, updated)


def my_duties(session: Session, ctx: UserContext) -> MyDutiesOut:
    """The caller's own invigilation duties, by date (``exam.schedule.read``; FR-EXM-036)."""
    found = repo.duties_of_member(session, ctx.membership_id, scheduled=True)
    names = {
        k: v.name for k, v in repo.rooms_by_id(session, {d.room_id for d, _, _ in found}).items()
    }
    return MyDutiesOut(
        items=[
            MyDutyOut(
                exam_id=exam.id,
                exam_name=exam.name,
                plan_id=plan.id,
                sits_on=plan.sits_on,
                session=cast(Any, plan.session),
                room_id=duty.room_id,
                room_name=names.get(duty.room_id, "-"),
            )
            for duty, plan, exam in found
        ]
    )


# --- prints (FR-EXM-025..FR-EXM-040) --------------------------------------------------------------


def door_lists_page(session: Session, ctx: UserContext, plan_id: uuid.UUID) -> str:
    """Per-room door lists with the seat map of a locked plan (``exam.schedule.read``,
    school-wide; FR-EXM-037). 409 ``seating_plan_not_locked`` (lock it to print). Audit
    ``exam.seating_plan.printed``."""
    plan = _plan(session, plan_id)
    if plan.status != "locked":
        raise Conflict("Lock the seating plan before printing it.", code=NOT_LOCKED_CODE)
    out = _plan_out(session, plan)
    exam = _exam(session, plan.exam_id)
    structure = _structure(session, exam.academic_year_id)
    papers = _papers_of_session(session, exam, structure, plan.sits_on, plan.session)
    data = page.DoorListsData(
        school_name=tenancy.school_display_name(session),
        exam_name=exam.name,
        session_label=_session_text(plan.sits_on, plan.session),
        papers=papers,
        rooms=[
            page.DoorRoom(
                name=r.name,
                bench_rows=r.bench_rows,
                bench_columns=r.bench_columns,
                seats_per_bench=r.seats_per_bench,
                invigilators=[i.display_name for i in r.invigilators],
                seats=[
                    page.DoorSeat(
                        bench_row=s.bench_row,
                        bench_column=s.bench_column,
                        bench_seat=s.bench_seat,
                        label=s.label,
                        student_name=s.full_name or "-",
                        class_section=s.section_label,
                        roll_no=s.roll_no or "-",
                    )
                    for s in r.seats
                ],
            )
            for r in out.rooms
        ],
        printed_on=fmt_date(today_ist()),
    )
    _audit(
        session,
        "exam.seating_plan.printed",
        "seating_plan",
        plan.id,
        {"rooms": len(out.rooms), "students": out.students},
    )
    return page.render_door_lists(data)


def _papers_of_session(
    session: Session, exam: Exam, structure: _Structure, sits_on: dt.date, key: str
) -> list[str]:
    entries = [
        e
        for e in repo.entries_of_exam(session, exam.id)
        if e.sits_on == sits_on and e.session == key
    ]
    names = {
        k: v.name for k, v in srepo.subjects_by_id(session, {e.subject_id for e in entries}).items()
    }
    return [f"{structure.class_label(e.class_id)}: {names.get(e.subject_id, '-')}" for e in entries]


def duty_chart_page(session: Session, ctx: UserContext, exam_id: uuid.UUID) -> str:
    """The exam's invigilation duty chart (``exam.schedule.read``, school-wide; FR-EXM-038).
    Audit ``exam.duty_chart.printed``."""
    exam = _exam(session, exam_id)
    # A draft plan stays behind when its papers move to another day: nobody sits then (FR-QA5-058).
    held = {(e.sits_on, e.session) for e in repo.entries_of_exam(session, exam.id)}
    plans = [p for p in repo.plans_of_exam(session, exam.id) if (p.sits_on, p.session) in held]
    rooms = repo.plan_rooms(session, [p.id for p in plans])
    names = {k: v.name for k, v in repo.rooms_by_id(session, {r.room_id for r in rooms}).items()}
    duties = repo.duties_of(session, [p.id for p in plans])
    people = identity.member_display_names(session, {d.membership_id for d in duties})
    seated: dict[tuple[uuid.UUID, uuid.UUID], int] = defaultdict(int)
    for s in repo.seats_of(session, [p.id for p in plans]):
        seated[(s.plan_id, s.room_id)] += 1
    on_duty: dict[tuple[uuid.UUID, uuid.UUID], list[str]] = defaultdict(list)
    for d in duties:
        on_duty[(d.plan_id, d.room_id)].append(people.get(d.membership_id, "-"))
    by_plan = {p.id: p for p in plans}
    rows = [
        page.DutyRow(
            session_label=_session_text(by_plan[r.plan_id].sits_on, by_plan[r.plan_id].session),
            room=names.get(r.room_id, "-"),
            students=str(seated.get((r.plan_id, r.room_id), 0)),
            invigilators=", ".join(on_duty.get((r.plan_id, r.room_id), [])) or "Not assigned",
            status="Locked" if by_plan[r.plan_id].status == "locked" else "Draft",
        )
        for r in sorted(
            rooms,
            key=lambda r: (
                _session_order(by_plan[r.plan_id].sits_on, by_plan[r.plan_id].session),
                r.position,
            ),
        )
    ]
    data = page.DutyChartData(
        school_name=tenancy.school_display_name(session),
        exam_name=exam.name,
        rows=rows,
        printed_on=fmt_date(today_ist()),
    )
    _audit(
        session,
        "exam.duty_chart.printed",
        "exam",
        exam.id,
        {"sessions": len(plans), "rows": len(rows)},
    )
    return page.render_duty_chart(data)


# --- hall tickets (FR-EXM-025..FR-EXM-032) --------------------------------------------------------


def _exam_section(
    session: Session, ctx: UserContext, exam_id: uuid.UUID, section_id: uuid.UUID
) -> tuple[Exam, SectionOut]:
    exam = _exam(session, exam_id)
    try:
        section = tenancy.get_section(session, section_id)
    except NotFound:
        raise NotFound("Section not found") from None
    if section.academic_year_id != exam.academic_year_id or not section_visible(ctx, READ, section):
        raise NotFound("Section not found")
    return exam, section


def _tickets(
    session: Session, exam: Exam, section: SectionOut
) -> tuple[page.HallTicketsData, list[uuid.UUID]]:
    structure = _structure(session, exam.academic_year_id)
    pupils = _pupils(session, structure, exam.academic_year_id, [section])
    if len(pupils) > rules().limits.max_hall_tickets:
        raise _refuse("section_id", "too_many_students")
    entries = [e for e in repo.entries_of_exam(session, exam.id) if e.class_id == section.class_id]
    names = {
        k: v.name for k, v in srepo.subjects_by_id(session, {e.subject_id for e in entries}).items()
    }
    locked = {
        (p.sits_on, p.session): p
        for p in repo.plans_of_exam(session, exam.id)
        if p.status == "locked"
    }
    plan_ids = [p.id for p in locked.values()]
    seats: dict[tuple[uuid.UUID, uuid.UUID], SeatAssignment] = {
        (s.plan_id, s.student_id): s
        for s in repo.seats_of_students(session, plan_ids, [p.student_id for p in pupils])
    }
    plan_rooms = repo.plan_rooms(session, plan_ids)
    per_bench = {(r.plan_id, r.room_id): r.seats_per_bench for r in plan_rooms}
    room_names = {
        k: v.name for k, v in repo.rooms_by_id(session, {r.room_id for r in plan_rooms}).items()
    }
    label = f"{structure.class_label(section.class_id)} {section.name}"
    tickets: list[page.HallTicket] = []
    for p in pupils:
        papers: list[page.TicketPaper] = []
        for e in entries:
            plan = locked.get((e.sits_on, e.session))
            seat = seats.get((plan.id, p.student_id)) if plan is not None else None
            papers.append(
                page.TicketPaper(
                    date=fmt_date(e.sits_on),
                    session=_session_label(e.session),
                    time=f"{e.starts_at.strftime('%H:%M')}-{e.ends_at.strftime('%H:%M')}",
                    subject=names.get(e.subject_id, "-"),
                    room=room_names.get(seat.room_id, TBA) if seat else TBA,
                    seat=(
                        seat_label(
                            Seat(seat.room_id, seat.bench_row, seat.bench_column, seat.bench_seat),
                            per_bench.get((seat.plan_id, seat.room_id), 1),
                        )
                        if seat
                        else TBA
                    ),
                )
            )
        tickets.append(
            page.HallTicket(
                student_name=p.full_name or "-",
                class_section=label,
                roll_no=p.roll_no or "-",
                admission_no=p.admission_no or "-",
                papers=papers,
            )
        )
    data = page.HallTicketsData(
        school_name=tenancy.school_display_name(session),
        exam_name=exam.name,
        section_label=label,
        note=rules().hall_ticket_note,
        tickets=tickets,
        printed_on=fmt_date(today_ist()),
    )
    return data, [p.student_id for p in pupils]


def hall_tickets_page(
    session: Session, ctx: UserContext, exam_id: uuid.UUID, section_id: uuid.UUID
) -> str:
    """The section's hall tickets as one A4 print view (``exam.schedule.read`` in the section's
    scope; FR-EXM-025..FR-EXM-029). Never checks fees (D16). Errors: 404 outside the caller's
    reach; 422 ``too_many_students``. Audit ``exam.hall_tickets.printed`` (counts)."""
    exam, section = _exam_section(session, ctx, exam_id, section_id)
    data, ids = _tickets(session, exam, section)
    _audit(
        session,
        "exam.hall_tickets.printed",
        "exam",
        exam.id,
        {"section_id": str(section.id), "students": len(ids)},
    )
    return page.render_hall_tickets(data)


def hall_ticket_students(
    session: Session, ctx: UserContext, exam_id: uuid.UUID, section_id: uuid.UUID
) -> list[uuid.UUID]:
    """The students on the section's hall tickets, for the PDF print job (``app.exports``
    queues it; FR-EXM-030). Errors: 404 outside the caller's reach; 422 ``no_students``,
    ``too_many_students``."""
    exam, section = _exam_section(session, ctx, exam_id, section_id)
    structure = _structure(session, exam.academic_year_id)
    pupils = _pupils(session, structure, exam.academic_year_id, [section])
    if not pupils:
        raise _refuse("section_id", "no_students")
    if len(pupils) > rules().limits.max_hall_tickets:
        raise _refuse("section_id", "too_many_students")
    return [p.student_id for p in pupils]


def hall_tickets_document(
    session: Session, ctx: UserContext, exam_id: uuid.UUID, section_id: uuid.UUID
) -> tuple[str, str]:
    """The section's hall tickets page and a file name for the PDF worker (the caller's reach
    is checked again; FR-EXM-030). Errors as :func:`hall_tickets_page`."""
    exam, section = _exam_section(session, ctx, exam_id, section_id)
    data, _ = _tickets(session, exam, section)
    stem = "".join(c if c.isalnum() else "-" for c in data.section_label).strip("-").lower()
    return page.render_hall_tickets(data), f"hall-tickets-{stem}.pdf"


# --- the student's seats (access report; FR-EXM-045) ----------------------------------------------


@dataclass(frozen=True, slots=True)
class StudentSeat:
    exam_name: str
    sits_on: dt.date
    session_label: str
    room_name: str
    seat: str


def seats_of_student(session: Session, student_id: uuid.UUID) -> list[StudentSeat]:
    """A student's exam seats, newest first (the DPDP access report; no permission check: the
    privacy module checked its own)."""
    found = repo.seats_of_student(session, student_id)
    rooms = repo.plan_rooms(session, {plan.id for _, (plan, _) in found})
    per_bench = {(r.plan_id, r.room_id): r.seats_per_bench for r in rooms}
    names = {k: v.name for k, v in repo.rooms_by_id(session, {s.room_id for s, _ in found}).items()}
    return [
        StudentSeat(
            exam_name=str(exam_name),
            sits_on=plan.sits_on,
            session_label=_session_label(plan.session),
            room_name=names.get(seat.room_id, "-"),
            seat=seat_label(
                Seat(seat.room_id, seat.bench_row, seat.bench_column, seat.bench_seat),
                per_bench.get((plan.id, seat.room_id), 1),
            ),
        )
        for seat, (plan, exam_name) in found
    ]


@dataclass(frozen=True, slots=True)
class MemberDuty:
    exam_name: str
    sits_on: dt.date
    session_label: str
    room_name: str


def duties_of_member_report(session: Session, membership_id: uuid.UUID) -> list[MemberDuty]:
    """A staff member's invigilation duties, newest first (the DPDP access report, F14 lead
    decision D101; no permission check: the privacy module checked its own)."""
    found = repo.duties_of_member(session, membership_id)
    names = {
        k: v.name for k, v in repo.rooms_by_id(session, {d.room_id for d, _, _ in found}).items()
    }
    return [
        MemberDuty(
            exam_name=exam.name,
            sits_on=plan.sits_on,
            session_label=_session_label(plan.session),
            room_name=names.get(duty.room_id, "-"),
        )
        for duty, plan, exam in reversed(found)
    ]


__all__ = [
    "CLASS_KEY",
    "HALL_TICKETS_KIND",
    "MANAGE",
    "READ",
    "MemberDuty",
    "StudentSeat",
    "create_plan",
    "create_room",
    "door_lists_page",
    "duties_of_member_report",
    "duty_chart_page",
    "get_plan",
    "get_schedule",
    "hall_ticket_students",
    "hall_tickets_document",
    "hall_tickets_page",
    "invigilators",
    "list_rooms",
    "lock_plan",
    "move_seat",
    "my_duties",
    "save_schedule",
    "seats_of_student",
    "set_duties",
    "today_ist",
    "unlock_plan",
    "update_room",
]
