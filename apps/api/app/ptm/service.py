"""Parent-teacher meetings and the section PTM pack (wave F7; FR-PTM-001..FR-PTM-030; lead
defaults, PO to confirm; docs/05 §5.8a).

- **Who (FR-PTM-001).** ``ptm.manage`` (principal, office admin; school-wide) plans a meeting and
  its slots; ``ptm.attendance`` (also the class teacher for their sections) ticks who came;
  ``ptm.read`` (also the class teacher for their sections) sees meetings, slots, attendance and
  makes the section pack. A meeting none of whose sections the caller reaches, or a section
  outside their reach, is 404.
- **Meeting (FR-PTM-002..FR-PTM-006).** One per date and purpose in the current academic year:
  title, the report-card period it discusses, date, IST time window, slot length (default 10
  minutes), the sections invited and the attendance window the pack summarises (default: the
  year start to the day before the meeting). Cancelling keeps the record; a cancelled meeting
  sends no invitation and takes no attendance.
- **Slots (FR-PTM-007..FR-PTM-010).** Assigned by staff only: "Make slots" gives every student
  of a section a time in roll-number order, spread evenly over the window (several families
  share a slot when the class does not fit); staff move a family to another time of the window.
  Parents never book (ADR-0046: no parent writes); a parent who replies to the invitation is
  answered by the office, who records the new time here by hand.
- **Attendance (FR-PTM-011, FR-PTM-012).** From the meeting day, staff tick came / did not come
  per family; the meeting shows counts per section.
- **Pack (FR-PTM-013..FR-PTM-018).** One PDF per section, made on the Chromium workers (an
  ``app.exports`` module document, kind ``ptm_pack``): the PTM sheet (student, guardian, slot,
  a signature column and an empty column for the teacher's notes), the attendance summary for
  the window (days present out of working days, from the school calendar) and the section's
  approved report cards for the period (``app.academics``; only for holders of
  ``report_card.read`` for the section, else left out and said so on the sheet).
- **Audit and logs (FR-PTM-019).** Every write is audited in its transaction with ids and
  counts; logs carry ids and counts only (invariant 5). Nothing here is sent to an AI provider.
"""

from __future__ import annotations

import datetime as dt
import math
import uuid
from collections import defaultdict
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, cast
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.academics import service as academics
from app.audit import service as audit
from app.authz.context import UserContext
from app.authz.scope import section_visible, visible_sections
from app.core import purge as purging
from app.core.errors import Conflict, NotFound, PreconditionFailed, ValidationFailed
from app.core.ids import new_id
from app.core.logging import get_context, get_logger
from app.core.pdf import PrintDocument
from app.core.records import RecordTable
from app.core.report_format import fmt_date
from app.core.subjects import ReportSection, Subject
from app.exports import service as exports
from app.ptm import pack_page as page
from app.ptm import repository as repo
from app.ptm.config import rules
from app.ptm.models import PtmEvent, PtmSlot
from app.ptm.schemas import (
    PtmAttendanceWrite,
    PtmEventOut,
    PtmEventsOut,
    PtmEventUpdate,
    PtmEventWrite,
    PtmGuardianOut,
    PtmPackDownloadOut,
    PtmPackFileOut,
    PtmPackIn,
    PtmSectionOut,
    PtmSectionSummaryOut,
    PtmSlotsGenerateIn,
    PtmSlotsWrite,
    PtmStudentOut,
)
from app.students import service as students
from app.tenancy import service as tenancy
from app.tenancy.schemas import AcademicYearOut, SectionOut

READ: Final = "ptm.read"
MANAGE: Final = "ptm.manage"
ATTENDANCE: Final = "ptm.attendance"
REPORT_CARD_READ: Final = "report_card.read"
PACK_KIND: Final = "ptm_pack"
CLASS_KEY: Final = "ptm_records"
RESOURCE: Final = "ptm_event"
IST: Final = ZoneInfo("Asia/Kolkata")
PERIOD_NAMES: Final = {
    "T1": "Term 1",
    "T2": "Term 2",
    "T3": "Term 3",
    "T4": "Term 4",
    "annual": "the year",
}

log = get_logger(__name__)

# A bad file stops the API at start-up.
rules()


# --- helpers --------------------------------------------------------------------------------------


def _request_id() -> str | None:
    value = get_context().get("request_id")
    return value if isinstance(value, str) else None


def _audit(
    session: Session, action: str, resource_id: uuid.UUID, summary: Mapping[str, Any]
) -> None:
    audit.record(
        session,
        action=action,
        resource_type=RESOURCE,
        resource_id=resource_id,
        summary=summary,
        request_id=_request_id(),
    )


def _error(field: str, code: str) -> dict[str, str]:
    return {"field": field, "code": code, "message_key": f"errors.{code}"}


def today_ist(now: dt.datetime | None = None) -> dt.date:
    return (now or dt.datetime.now(dt.UTC)).astimezone(IST).date()


def _minutes(value: dt.time) -> int:
    return value.hour * 60 + value.minute


def _time(minutes: int) -> dt.time:
    return dt.time(minutes // 60, minutes % 60)


def slot_times(starts_at: dt.time, ends_at: dt.time, slot_minutes: int) -> list[dt.time]:
    """Every slot start in the window: ``starts_at`` and each ``slot_minutes`` after it, as long
    as the slot ends by ``ends_at`` (FR-PTM-007)."""
    first, last = _minutes(starts_at), _minutes(ends_at)
    return [_time(m) for m in range(first, last - slot_minutes + 1, slot_minutes)]


def spread(count: int, times: Sequence[dt.time]) -> list[dt.time]:
    """The time of each of ``count`` families in order, spread evenly over ``times`` (several
    families share a slot when there are more families than slots; FR-PTM-008)."""
    if count <= 0 or not times:
        return []
    per = math.ceil(count / len(times))
    return [times[i // per] for i in range(count)]


def _roll_key(roll: str | None) -> tuple[int, int, str]:
    if roll is None:
        return (2, 0, "")
    digits = roll.strip()
    return (0, int(digits), digits) if digits.isdecimal() else (1, 0, digits.casefold())


@dataclass(frozen=True, slots=True)
class _Student:
    student_id: uuid.UUID
    full_name: str | None
    admission_no: str | None
    roll_no: str | None


def _roster(session: Session, section: SectionOut) -> list[_Student]:
    """Students actively enrolled in the section in its year, in roll-number order (the caller
    reached the section with a PTM permission)."""
    enrolments = students.enrolled_in_sections(
        session, academic_year_id=section.academic_year_id, section_ids=[section.id]
    )
    ids = [e.student_id for e in enrolments]
    values = students.canonical_values(session, ids, ["full_name", "admission_no"])
    out: list[_Student] = []
    for e in enrolments:
        vals = values.get(e.student_id, {})
        name = vals.get("full_name")
        adm = vals.get("admission_no")
        out.append(
            _Student(
                student_id=e.student_id,
                full_name=name.value if name else None,
                admission_no=adm.value if adm else None,
                roll_no=e.roll_no,
            )
        )
    return sorted(out, key=lambda s: (_roll_key(s.roll_no), (s.full_name or "").casefold()))


def _label(session: Session, section: SectionOut) -> str:
    klass = tenancy.get_class(session, section.class_id)
    return f"{klass.display_en} {section.name}"


def _event(session: Session, ptm_id: uuid.UUID, *, lock: bool = False) -> PtmEvent:
    row = repo.get_event(session, ptm_id, lock=lock)
    if row is None:
        raise NotFound("Meeting not found")
    return row


def _event_sections(session: Session, event: PtmEvent) -> list[SectionOut]:
    ids = repo.sections_of(session, [event.id]).get(event.id, [])
    out: list[SectionOut] = []
    for section_id in ids:
        try:
            out.append(tenancy.get_section(session, section_id))
        except NotFound:
            continue
    return out


def _reachable(
    ctx: UserContext, sections: Sequence[SectionOut], permissions: Sequence[str]
) -> list[SectionOut]:
    seen: dict[uuid.UUID, SectionOut] = {}
    for permission in permissions:
        for s in visible_sections(ctx, permission, sections):
            seen.setdefault(s.id, s)
    return [s for s in sections if s.id in seen]


_ANY: Final = (READ, MANAGE, ATTENDANCE)


def _visible_event(
    session: Session, ctx: UserContext, ptm_id: uuid.UUID, *, lock: bool = False
) -> tuple[PtmEvent, list[SectionOut]]:
    """The meeting and the sections of it the caller reaches; 404 when none (not revealed)."""
    event = _event(session, ptm_id, lock=lock)
    sections = _reachable(ctx, _event_sections(session, event), _ANY)
    if not sections:
        raise NotFound("Meeting not found")
    return event, sections


def _event_section(
    session: Session,
    ctx: UserContext,
    ptm_id: uuid.UUID,
    section_id: uuid.UUID,
    permissions: Sequence[str],
    *,
    lock: bool = False,
) -> tuple[PtmEvent, SectionOut]:
    """The meeting and one of its sections the caller reaches with one of ``permissions``."""
    event = _event(session, ptm_id, lock=lock)
    found = next((s for s in _event_sections(session, event) if s.id == section_id), None)
    if found is None or not any(section_visible(ctx, p, found) for p in permissions):
        raise NotFound("Section not found")
    return event, found


def _summaries(
    session: Session,
    events: Sequence[PtmEvent],
    visible: Mapping[uuid.UUID, list[SectionOut]],
) -> dict[uuid.UUID, list[PtmSectionSummaryOut]]:
    counts = repo.slot_counts(session, [e.id for e in events])
    enrolled: dict[uuid.UUID, int] = defaultdict(int)
    by_year: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    for e in events:
        by_year[e.academic_year_id] |= {s.id for s in visible.get(e.id, [])}
    for year_id, section_ids in by_year.items():
        for row in students.enrolled_in_sections(
            session, academic_year_id=year_id, section_ids=section_ids
        ):
            enrolled[row.section_id] += 1
    out: dict[uuid.UUID, list[PtmSectionSummaryOut]] = {}
    for e in events:
        rows: list[PtmSectionSummaryOut] = []
        for s in visible.get(e.id, []):
            slots, came, missed = counts.get((e.id, s.id), (0, 0, 0))
            rows.append(
                PtmSectionSummaryOut(
                    section_id=s.id,
                    label=_label(session, s),
                    students=enrolled.get(s.id, 0),
                    slots=slots,
                    came=came,
                    did_not_come=missed,
                    not_marked=slots - came - missed,
                )
            )
        out[e.id] = rows
    return out


def _event_out(row: PtmEvent, sections: list[PtmSectionSummaryOut]) -> PtmEventOut:
    return PtmEventOut(
        id=row.id,
        academic_year_id=row.academic_year_id,
        title=row.title,
        period=row.period,
        held_on=row.held_on,
        starts_at=row.starts_at,
        ends_at=row.ends_at,
        slot_minutes=row.slot_minutes,
        attendance_from=row.attendance_from,
        attendance_to=row.attendance_to,
        status=cast(Any, row.status),
        sections=sections,
        created_at=row.created_at,
        updated_at=row.updated_at,
        version=row.version,
    )


def _one_out(session: Session, ctx: UserContext, row: PtmEvent) -> PtmEventOut:
    sections = _reachable(ctx, _event_sections(session, row), _ANY)
    return _event_out(row, _summaries(session, [row], {row.id: sections})[row.id])


# --- meetings (FR-PTM-002..FR-PTM-006) -----------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Plan:
    year: AcademicYearOut
    slot_minutes: int
    sections: list[SectionOut]
    attendance_from: dt.date
    attendance_to: dt.date


def _plan(session: Session, data: PtmEventWrite, year: AcademicYearOut) -> _Plan:
    cfg = rules()
    errors: list[dict[str, str]] = []
    minutes = data.slot_minutes or cfg.default_slot_minutes
    if not cfg.min_slot_minutes <= minutes <= cfg.max_slot_minutes:
        errors.append(_error("slot_minutes", "value_out_of_range"))
    if not year.starts_on <= data.held_on <= year.ends_on:
        errors.append(_error("held_on", "date_out_of_range"))
    if data.ends_at <= data.starts_at:
        errors.append(_error("ends_at", "invalid_window"))
    elif not slot_times(data.starts_at, data.ends_at, minutes):
        errors.append(_error("ends_at", "window_too_short"))
    if data.starts_at.second or data.ends_at.second:
        errors.append(_error("starts_at", "whole_minutes_only"))
    first = data.attendance_from or year.starts_on
    last = data.attendance_to or max(first, min(data.held_on - dt.timedelta(days=1), year.ends_on))
    if not year.starts_on <= first <= year.ends_on:
        errors.append(_error("attendance_from", "date_out_of_range"))
    if not year.starts_on <= last <= year.ends_on:
        errors.append(_error("attendance_to", "date_out_of_range"))
    if first > last:
        errors.append(_error("attendance_to", "invalid_period"))
    wanted = list(dict.fromkeys(data.section_ids))
    if len(wanted) > cfg.max_sections:
        errors.append(_error("section_ids", "too_many"))
    year_sections = {
        s.id: s
        for s in tenancy.list_sections(session, academic_year_id=year.id, include_archived=False)
    }
    sections = [year_sections[i] for i in wanted if i in year_sections]
    if len(sections) != len(wanted):
        errors.append(_error("section_ids", "section_not_found"))
    if errors:
        raise ValidationFailed(errors, detail="Some details need attention. Fix them and save.")
    return _Plan(year, minutes, sections, first, last)


def _current_year(session: Session) -> AcademicYearOut:
    year = tenancy.get_current_academic_year(session)
    if year is None:
        raise Conflict("Set the current academic year first.", code="no_current_year")
    return year


def list_events(session: Session, ctx: UserContext) -> PtmEventsOut:
    """Meetings of the current academic year, newest first, with the sections the caller
    reaches and their counts (``ptm.read``; FR-PTM-005). A meeting with none of the caller's
    sections is left out."""
    year = tenancy.get_current_academic_year(session)
    if year is None:
        return PtmEventsOut(items=[])
    rows = repo.events_of_year(session, year.id, rules().list_limit)
    sections_of = repo.sections_of(session, [r.id for r in rows])
    all_sections = {s.id: s for s in tenancy.list_sections(session, academic_year_id=year.id)}
    visible: dict[uuid.UUID, list[SectionOut]] = {}
    for row in rows:
        mine = [all_sections[i] for i in sections_of.get(row.id, []) if i in all_sections]
        reach = _reachable(ctx, mine, _ANY)
        if reach:
            visible[row.id] = reach
    shown = [r for r in rows if r.id in visible]
    summaries = _summaries(session, shown, visible)
    return PtmEventsOut(items=[_event_out(r, summaries[r.id]) for r in shown])


def get_event(session: Session, ctx: UserContext, ptm_id: uuid.UUID) -> PtmEventOut:
    """One meeting with the caller's sections and their counts (``ptm.read``; 404 outside)."""
    event, sections = _visible_event(session, ctx, ptm_id)
    return _event_out(event, _summaries(session, [event], {event.id: sections})[event.id])


def create_event(session: Session, ctx: UserContext, data: PtmEventWrite) -> PtmEventOut:
    """Plan a meeting in the current academic year (``ptm.manage``, school-wide; FR-PTM-002).
    Errors: 409 ``no_current_year``; 422 ``date_out_of_range``, ``invalid_window``,
    ``window_too_short``, ``invalid_period``, ``section_not_found``, ``too_many``. Audit
    ``ptm.event.created``."""
    year = _current_year(session)
    plan = _plan(session, data, year)
    row = repo.insert_event(
        session,
        id=new_id(),
        tenant_id=ctx.tenant_id,
        academic_year_id=year.id,
        title=data.title,
        period=data.period,
        held_on=data.held_on,
        starts_at=data.starts_at,
        ends_at=data.ends_at,
        slot_minutes=plan.slot_minutes,
        attendance_from=plan.attendance_from,
        attendance_to=plan.attendance_to,
        created_by=ctx.user_id,
        updated_by=ctx.user_id,
    )
    for s in plan.sections:
        repo.insert_section(
            session, id=new_id(), tenant_id=ctx.tenant_id, ptm_id=row.id, section_id=s.id
        )
    _audit(
        session,
        "ptm.event.created",
        row.id,
        {"period": row.period, "sections": len(plan.sections), "slot_minutes": row.slot_minutes},
    )
    log.info("ptm.event_created", resource_type=RESOURCE, resource_id=row.id)
    return _one_out(session, ctx, row)


SectionGuard = Callable[[Session, uuid.UUID, Sequence[uuid.UUID]], str | None]
SECTION_REMOVAL_GUARDS: list[SectionGuard] = []
"""``guard(session, ptm_id, slot_ids)`` returns an error code to keep a section in the meeting
(messaging: its families were invited and would not hear that their time is gone, FR-PTM-042)."""


def _removable(session: Session, event: PtmEvent, section: SectionOut) -> None:
    slots = repo.slots_of(session, event.id, section.id)
    if any(x.attended is not None for x in slots):
        raise Conflict(
            "Attendance was ticked for this section, so it stays in the meeting.",
            code="attendance_recorded",
        )
    if event.held_on < today_ist():
        return
    for guard in SECTION_REMOVAL_GUARDS:
        code = guard(session, event.id, [x.id for x in slots])
        if code is not None:
            raise Conflict(
                "Families of this section were already invited, so it stays in the meeting.",
                code=code,
            )


def _respread(
    session: Session, ctx: UserContext, event: PtmEvent, section: SectionOut, times: list[dt.time]
) -> int:
    """Give the section's slots new times on a changed grid, keeping their order (FR-PTM-004).
    Refused once attendance is ticked in the section."""
    slots = repo.slots_of(session, event.id, section.id, lock=True)
    if any(s.attended is not None for s in slots):
        raise Conflict(
            "Attendance was ticked for a section of this meeting, so its times stay as they are.",
            code="attendance_recorded",
        )
    new = spread(len(slots), times)
    moved = 0
    for slot, time in zip(slots, new, strict=True):
        if slot.starts_at != time:
            repo.update_slot(session, slot.id, {"starts_at": time, "assigned_by": ctx.user_id})
            moved += 1
    return moved


def update_event(
    session: Session,
    ctx: UserContext,
    ptm_id: uuid.UUID,
    data: PtmEventUpdate,
    *,
    expected_version: int,
) -> PtmEventOut:
    """Change a meeting (``ptm.manage``; ``If-Match``; FR-PTM-004). A new window or slot length
    moves the slots onto the new times in the same order; removing a section deletes its slots.
    Errors: 409 ``attendance_recorded`` (a section with ticked attendance cannot be removed or
    moved), ``families_invited`` (a section whose families were invited on WhatsApp and not told
    that it is off cannot be removed before the meeting day is over, FR-PTM-042); 412 when changed
    by someone else; 422 as when planning. Audit ``ptm.event.updated``."""
    event = _event(session, ptm_id, lock=True)
    if event.version != expected_version:
        raise PreconditionFailed("The meeting was changed by someone else. Reload it.")
    year = tenancy.get_academic_year(session, event.academic_year_id)
    plan = _plan(session, data, year)
    before = {s.id: s for s in _event_sections(session, event)}
    wanted = {s.id: s for s in plan.sections}
    removed = [s for i, s in before.items() if i not in wanted]
    added = [s for i, s in wanted.items() if i not in before]
    for s in removed:
        _removable(session, event, s)
        repo.delete_section(session, event.id, s.id)
    for s in added:
        repo.insert_section(
            session, id=new_id(), tenant_id=ctx.tenant_id, ptm_id=event.id, section_id=s.id
        )
    old_times = slot_times(event.starts_at, event.ends_at, event.slot_minutes)
    new_times = slot_times(data.starts_at, data.ends_at, plan.slot_minutes)
    moved = 0
    if old_times != new_times:
        for s in before.values():
            if s.id in wanted:
                moved += _respread(session, ctx, event, s, new_times)
    values = {
        "title": data.title,
        "period": data.period,
        "held_on": data.held_on,
        "starts_at": data.starts_at,
        "ends_at": data.ends_at,
        "slot_minutes": plan.slot_minutes,
        "attendance_from": plan.attendance_from,
        "attendance_to": plan.attendance_to,
        "status": data.status,
        "updated_by": ctx.user_id,
    }
    changed = sorted(k for k, v in values.items() if k != "updated_by" and getattr(event, k) != v)
    row = repo.update_event(session, event.id, values, expected_version=expected_version)
    if row is None:
        raise PreconditionFailed("The meeting was changed by someone else. Reload it.")
    _audit(
        session,
        "ptm.event.updated",
        row.id,
        {
            "fields": changed,
            "sections_added": len(added),
            "sections_removed": len(removed),
            "slots_moved": moved,
            "status": row.status,
        },
    )
    return _one_out(session, ctx, row)


# --- one section (FR-PTM-007..FR-PTM-012) --------------------------------------------------------


def _guardians(
    session: Session, student_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, list[PtmGuardianOut]]:
    out: dict[uuid.UUID, list[PtmGuardianOut]] = defaultdict(list)
    briefs = sorted(
        students.guardians_of_students(session, list(student_ids)),
        key=lambda b: (not b.is_primary, b.full_name.casefold()),
    )
    for b in briefs:
        out[b.student_id].append(PtmGuardianOut(name=b.full_name, relationship=b.relationship))
    return out


def _section_out(
    session: Session, ctx: UserContext, event: PtmEvent, section: SectionOut
) -> PtmSectionOut:
    roster = _roster(session, section)
    slots = {s.student_id: s for s in repo.slots_of(session, event.id, section.id)}
    on_roll = {s.student_id for s in roster}
    # Families with a slot who left the section since stay on the list (their attendance).
    extra_ids = [sid for sid in slots if sid not in on_roll]
    names = students.canonical_values(session, extra_ids, ["full_name", "admission_no"])
    people = list(roster) + [
        _Student(
            student_id=sid,
            full_name=(v.value if (v := names.get(sid, {}).get("full_name")) else None),
            admission_no=(a.value if (a := names.get(sid, {}).get("admission_no")) else None),
            roll_no=None,
        )
        for sid in extra_ids
    ]
    guardians = _guardians(session, [p.student_id for p in people])
    rows: list[PtmStudentOut] = []
    for p in people:
        slot = slots.get(p.student_id)
        rows.append(
            PtmStudentOut(
                student_id=p.student_id,
                full_name=p.full_name,
                admission_no=p.admission_no,
                roll_no=p.roll_no,
                guardians=guardians.get(p.student_id, []),
                slot_id=slot.id if slot else None,
                starts_at=slot.starts_at if slot else None,
                attended=slot.attended if slot else None,
                slot_version=slot.version if slot else None,
            )
        )
    return PtmSectionOut(
        ptm_id=event.id,
        section_id=section.id,
        label=_label(session, section),
        title=event.title,
        period=event.period,
        held_on=event.held_on,
        starts_at=event.starts_at,
        ends_at=event.ends_at,
        slot_minutes=event.slot_minutes,
        status=cast(Any, event.status),
        slot_times=slot_times(event.starts_at, event.ends_at, event.slot_minutes),
        students=rows,
        can_manage=section_visible(ctx, MANAGE, section),
        can_mark=section_visible(ctx, ATTENDANCE, section),
    )


def get_section(
    session: Session, ctx: UserContext, ptm_id: uuid.UUID, section_id: uuid.UUID
) -> PtmSectionOut:
    """A section of the meeting: every student in roll order with guardian names, slot time
    and attendance (``ptm.read`` in the section's scope; 404 outside it; FR-PTM-009)."""
    event, section = _event_section(session, ctx, ptm_id, section_id, _ANY)
    return _section_out(session, ctx, event, section)


def _planned(event: PtmEvent) -> None:
    if event.status != "planned":
        raise Conflict("This meeting was cancelled.", code="ptm_cancelled")


def generate_slots(
    session: Session,
    ctx: UserContext,
    ptm_id: uuid.UUID,
    section_id: uuid.UUID,
    data: PtmSlotsGenerateIn,
) -> PtmSectionOut:
    """Give the section's students slots in roll order, spread over the window (``ptm.manage``;
    FR-PTM-008). Students who have a slot keep it unless ``replace``. Errors: 409
    ``ptm_cancelled``, ``attendance_recorded`` (replace after ticking); 422
    ``too_many_students``. Audit ``ptm.slots.generated``."""
    event, section = _event_section(session, ctx, ptm_id, section_id, (MANAGE,), lock=True)
    _planned(event)
    roster = _roster(session, section)
    if len(roster) > rules().max_students_per_section:
        raise ValidationFailed([_error("section_id", "too_many_students")])
    existing = {s.student_id: s for s in repo.slots_of(session, event.id, section.id, lock=True)}
    if data.replace and any(s.attended is not None for s in existing.values()):
        raise Conflict(
            "Attendance was ticked for this section, so its slots stay as they are.",
            code="attendance_recorded",
        )
    times = spread(len(roster), slot_times(event.starts_at, event.ends_at, event.slot_minutes))
    created = replaced = 0
    for student, time in zip(roster, times, strict=True):
        current = existing.get(student.student_id)
        if current is None:
            repo.insert_slot(
                session,
                id=new_id(),
                tenant_id=ctx.tenant_id,
                ptm_id=event.id,
                section_id=section.id,
                student_id=student.student_id,
                starts_at=time,
                assigned_by=ctx.user_id,
            )
            created += 1
        elif data.replace and current.starts_at != time:
            repo.update_slot(session, current.id, {"starts_at": time, "assigned_by": ctx.user_id})
            replaced += 1
    session.flush()
    _audit(
        session,
        "ptm.slots.generated",
        event.id,
        {"section_id": section.id, "created": created, "replaced": replaced},
    )
    return _section_out(session, ctx, event, section)


def _check_version(slot: PtmSlot, expected: int | None, errors: list[dict[str, str]]) -> None:
    if expected is not None and slot.version != expected:
        errors.append(_error("entries", "slots_changed"))


def assign_slots(
    session: Session,
    ctx: UserContext,
    ptm_id: uuid.UUID,
    section_id: uuid.UUID,
    data: PtmSlotsWrite,
) -> PtmSectionOut:
    """Move families to other times of the window, all or nothing (``ptm.manage``; FR-PTM-010).
    A student of the section without a slot gets one. Errors: 409 ``ptm_cancelled``; 412
    ``slots_changed``; 422 ``not_in_section``, ``slot_not_in_window``. Audit
    ``ptm.slots.assigned``."""
    event, section = _event_section(session, ctx, ptm_id, section_id, (MANAGE,), lock=True)
    _planned(event)
    grid = set(slot_times(event.starts_at, event.ends_at, event.slot_minutes))
    slots = {s.student_id: s for s in repo.slots_of(session, event.id, section.id, lock=True)}
    on_roll = {s.student_id for s in _roster(session, section)}
    errors: list[dict[str, str]] = []
    stale = False
    for entry in data.entries:
        if entry.student_id not in slots and entry.student_id not in on_roll:
            errors.append(_error("entries", "not_in_section"))
        if entry.starts_at not in grid:
            errors.append(_error("entries", "slot_not_in_window"))
        slot = slots.get(entry.student_id)
        if slot is not None and entry.expected_version is not None:
            stale = stale or slot.version != entry.expected_version
    if errors:
        raise ValidationFailed(errors[:50], detail="Some times cannot be saved. Fix them and save.")
    if stale:
        raise PreconditionFailed(
            "Someone else changed these slots. Reload the section.", code="slots_changed"
        )
    changed = 0
    for entry in data.entries:
        slot = slots.get(entry.student_id)
        if slot is None:
            repo.insert_slot(
                session,
                id=new_id(),
                tenant_id=ctx.tenant_id,
                ptm_id=event.id,
                section_id=section.id,
                student_id=entry.student_id,
                starts_at=entry.starts_at,
                assigned_by=ctx.user_id,
            )
            changed += 1
        elif slot.starts_at != entry.starts_at:
            repo.update_slot(
                session, slot.id, {"starts_at": entry.starts_at, "assigned_by": ctx.user_id}
            )
            changed += 1
    session.flush()
    _audit(session, "ptm.slots.assigned", event.id, {"section_id": section.id, "changed": changed})
    return _section_out(session, ctx, event, section)


def record_attendance(
    session: Session,
    ctx: UserContext,
    ptm_id: uuid.UUID,
    section_id: uuid.UUID,
    data: PtmAttendanceWrite,
) -> PtmSectionOut:
    """Tick which families came, all or nothing (``ptm.attendance`` in the section's scope;
    FR-PTM-011). From the meeting day only. Errors: 409 ``ptm_cancelled``; 412
    ``slots_changed``; 422 ``meeting_not_held``, ``no_slot``. Audit
    ``ptm.attendance.recorded`` (counts)."""
    event, section = _event_section(session, ctx, ptm_id, section_id, (ATTENDANCE,), lock=True)
    _planned(event)
    if today_ist() < event.held_on:
        raise ValidationFailed(
            [_error("entries", "meeting_not_held")],
            detail="You can tick who came from the day of the meeting.",
        )
    slots = {s.student_id: s for s in repo.slots_of(session, event.id, section.id, lock=True)}
    errors: list[dict[str, str]] = []
    stale = False
    for entry in data.entries:
        slot = slots.get(entry.student_id)
        if slot is None:
            errors.append(_error("entries", "no_slot"))
        elif entry.expected_version is not None and slot.version != entry.expected_version:
            stale = True
    if errors:
        raise ValidationFailed(errors[:50], detail="Give these families a slot first.")
    if stale:
        raise PreconditionFailed(
            "Someone else changed this list. Reload the section.", code="slots_changed"
        )
    now = dt.datetime.now(dt.UTC)
    came = missed = cleared = 0
    for entry in data.entries:
        slot = slots[entry.student_id]
        if slot.attended == entry.attended:
            continue
        if entry.attended is None:
            values: dict[str, Any] = {
                "attended": None,
                "attendance_by": None,
                "attendance_at": None,
            }
            cleared += 1
        else:
            values = {
                "attended": entry.attended,
                "attendance_by": ctx.user_id,
                "attendance_at": now,
            }
            if entry.attended:
                came += 1
            else:
                missed += 1
        repo.update_slot(session, slot.id, values)
    _audit(
        session,
        "ptm.attendance.recorded",
        event.id,
        {"section_id": section.id, "came": came, "did_not_come": missed, "cleared": cleared},
    )
    return _section_out(session, ctx, event, section)


# --- the section pack (FR-PTM-013..FR-PTM-018) ---------------------------------------------------


def _file_out(state: exports.ModuleDocumentState) -> PtmPackFileOut:
    status = "expired" if state.files_deleted and state.status == "ready" else state.status
    return PtmPackFileOut(
        export_id=state.id,
        status=cast(Any, status),
        error_code=state.error_code,
        created_at=state.created_at,
        finished_at=state.finished_at,
        expires_at=state.expires_at,
    )


def request_pack(
    session: Session,
    ctx: UserContext,
    ptm_id: uuid.UUID,
    section_id: uuid.UUID,
    data: PtmPackIn,
) -> PtmPackFileOut:
    """Queue the section's pack as one PDF (``ptm.read`` in the section's scope; FR-PTM-013).
    Errors: 404 outside the caller's reach; 409 ``ptm_cancelled``; 422 ``no_students``. Audit
    ``export.requested`` in this transaction."""
    event, section = _event_section(session, ctx, ptm_id, section_id, (READ,))
    _planned(event)
    roster = _roster(session, section)
    if not roster:
        raise ValidationFailed([_error("section_id", "no_students")])
    cards = data.include_report_cards and section_visible(ctx, REPORT_CARD_READ, section)
    state = exports.request_module_document(
        session,
        ctx,
        kind=PACK_KIND,
        scope={"ptm_id": str(event.id), "section_id": str(section.id), "report_cards": cards},
        student_ids=[s.student_id for s in roster],
        details={"ptm_id": str(event.id), "section_id": str(section.id), "report_cards": cards},
    )
    return _file_out(state)


def _pack_file(
    session: Session, ctx: UserContext, export_id: uuid.UUID
) -> exports.ModuleDocumentState:
    state = exports.module_document_state(session, export_id, kind=PACK_KIND)
    if state is None:
        raise NotFound("File not found")
    scope = exports.module_document_scope(session, export_id)
    try:
        ptm_id = uuid.UUID(str(scope.get("ptm_id")))
        section_id = uuid.UUID(str(scope.get("section_id")))
        _event_section(session, ctx, ptm_id, section_id, (READ,))
    except (ValueError, NotFound):
        raise NotFound("File not found") from None
    return state


def pack_state(session: Session, ctx: UserContext, export_id: uuid.UUID) -> PtmPackFileOut:
    """The pack PDF's state (``ptm.read`` for its section; FR-PTM-017)."""
    return _file_out(_pack_file(session, ctx, export_id))


def pack_download(session: Session, ctx: UserContext, export_id: uuid.UUID) -> PtmPackDownloadOut:
    """A link (5 minutes) to a ready pack PDF (``ptm.read`` for its section; FR-PTM-017).
    Errors: 409 ``export_not_ready``, ``export_failed``, ``export_expired``. Audit
    ``export.downloaded``."""
    _pack_file(session, ctx, export_id)
    out = exports.module_document_download_url(
        session, export_id, kind=PACK_KIND, filename_stem="ptm-pack"
    )
    return PtmPackDownloadOut(
        url=out.url, expires_at=out.expires_at, filename=out.filename, content_type=out.content_type
    )


def _window_attendance(
    session: Session, event: PtmEvent, student_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, page.AttendanceRow]:
    """Counts over the meeting's attendance window: the year-to-``attendance_to`` summary less
    the year-to-the-day-before-``attendance_from`` one (both from the school calendar)."""
    upto = academics.attendance_summary(
        session, student_ids, event.academic_year_id, until=event.attendance_to
    )
    year = tenancy.get_academic_year(session, event.academic_year_id)
    before = (
        academics.attendance_summary(
            session,
            student_ids,
            event.academic_year_id,
            until=event.attendance_from - dt.timedelta(days=1),
        )
        if event.attendance_from > year.starts_on
        else {}
    )
    out: dict[uuid.UUID, page.AttendanceRow] = {}
    for sid in student_ids:
        a = upto.get(sid)
        if a is None:
            continue
        b = before.get(sid)
        working = a.working_days
        if working is not None and b is not None and b.working_days is not None:
            working -= b.working_days
        out[sid] = page.AttendanceRow(
            roll_no=None,
            student_name=None,
            working_days=working,
            present=a.present - (b.present if b else 0),
            late=a.late - (b.late if b else 0),
            absent=a.absent - (b.absent if b else 0),
            leave=a.leave - (b.leave if b else 0),
            half_day=a.half_day - (b.half_day if b else 0),
        )
    return out


def _pack_document(
    session: Session, ctx: UserContext, scope: Mapping[str, Any]
) -> exports.ModuleDocument:
    """Worker: the PTM sheet, the attendance summary and the approved cards (FR-PTM-014..016)."""
    try:
        event, section = _event_section(
            session,
            ctx,
            uuid.UUID(str(scope.get("ptm_id"))),
            uuid.UUID(str(scope.get("section_id"))),
            (READ,),
        )
    except (ValueError, NotFound):
        raise exports.ModuleDocumentStop("not_found") from None
    view = _section_out(session, ctx, event, section)
    head = page.PackHeader(
        school_name=tenancy.school_display_name(session),
        section_label=view.label,
        title=event.title,
        held_on=event.held_on,
        starts_at=event.starts_at,
        ends_at=event.ends_at,
        printed_on=today_ist(),
    )
    by_slot = sorted(
        view.students,
        key=lambda s: (s.starts_at or dt.time(23, 59), _roll_key(s.roll_no), s.full_name or ""),
    )
    sheet_rows = [
        page.SheetRow(
            roll_no=s.roll_no,
            student_name=s.full_name,
            admission_no=s.admission_no,
            guardians=", ".join(f"{g.name} ({g.relationship})" for g in s.guardians) or "-",
            slot=s.starts_at,
        )
        for s in by_slot
    ]
    ids = [s.student_id for s in view.students]
    counts = _window_attendance(session, event, ids)
    attendance_rows = [
        page.AttendanceRow(
            roll_no=s.roll_no,
            student_name=s.full_name,
            working_days=counts[s.student_id].working_days,
            present=counts[s.student_id].present,
            late=counts[s.student_id].late,
            absent=counts[s.student_id].absent,
            leave=counts[s.student_id].leave,
            half_day=counts[s.student_id].half_day,
        )
        for s in view.students
        if s.student_id in counts
    ]
    parts = [
        PrintDocument(
            html=page.attendance_page(
                head, attendance_rows, event.attendance_from, event.attendance_to
            )
        )
    ]
    period = PERIOD_NAMES.get(event.period, event.period)
    contents = ["Attendance summary"]
    if scope.get("report_cards") and section_visible(ctx, REPORT_CARD_READ, section):
        cards = academics.approved_report_cards_page(session, ctx, section.id, event.period)
        if cards is None:
            contents.append(f"Report cards for {period}: not approved yet, not included")
        else:
            parts.append(PrintDocument(html=cards))
            contents.append(f"Report cards for {period}")
    else:
        contents.append("Report cards: not included")
    sheet = page.sheet_page(head, sheet_rows, contents)
    stem = "".join(c if c.isalnum() else "-" for c in view.label).strip("-").lower()
    return exports.ModuleDocument(
        document=PrintDocument(html=sheet), parts=tuple(parts), filename=f"ptm-pack-{stem}.pdf"
    )


exports.register_module_document(PACK_KIND, permissions=(READ,), builder=_pack_document)


# --- the invitation's audience (read by app.messaging.sends.ptm_invites; FR-PTM-020..026) -------


@dataclass(frozen=True, slots=True)
class InvitationItem:
    slot_id: uuid.UUID
    student_id: uuid.UUID
    section_id: uuid.UUID
    starts_at: dt.time


@dataclass(frozen=True, slots=True)
class InvitationAudience:
    ptm_id: uuid.UUID
    status: str
    held_on: dt.date
    section_ids: tuple[uuid.UUID, ...]
    items: tuple[InvitationItem, ...]
    without_slot: int
    left_section: int
    all_slot_ids: tuple[uuid.UUID, ...]


def invitation_audience(
    session: Session,
    ctx: UserContext,
    ptm_id: uuid.UUID,
    section_ids: Sequence[uuid.UUID] | None,
) -> InvitationAudience:
    """The families an invitation would go to: each student on the section's roll who has a
    slot, in the chosen sections of the meeting the caller reaches with ``ptm.read`` (all of
    them by default). Students without a slot and slots of students who left the section are
    counted. 404 when the meeting is outside the caller's reach; 422 ``not_in_meeting``."""
    event = _event(session, ptm_id)
    reach = _reachable(ctx, _event_sections(session, event), (READ,))
    if not reach:
        raise NotFound("Meeting not found")
    chosen = reach
    if section_ids is not None:
        wanted = list(dict.fromkeys(section_ids))
        by_id = {s.id: s for s in reach}
        if any(i not in by_id for i in wanted):
            raise ValidationFailed([_error("section_ids", "not_in_meeting")])
        chosen = [by_id[i] for i in wanted]
    chosen_ids = {s.id for s in chosen}
    items: list[InvitationItem] = []
    without = left = 0
    all_ids: list[uuid.UUID] = []
    for s in reach:
        slots = {x.student_id: x for x in repo.slots_of(session, event.id, s.id)}
        all_ids += [x.id for x in slots.values()]
        if s.id not in chosen_ids:
            continue
        roster = _roster(session, s)
        on_roll = {r.student_id for r in roster}
        left += sum(1 for sid in slots if sid not in on_roll)
        for r in roster:
            slot = slots.get(r.student_id)
            if slot is None:
                without += 1
                continue
            items.append(InvitationItem(slot.id, r.student_id, s.id, slot.starts_at))
    return InvitationAudience(
        ptm_id=event.id,
        status=event.status,
        held_on=event.held_on,
        section_ids=tuple(s.id for s in chosen),
        items=tuple(items),
        without_slot=without,
        left_section=left,
        all_slot_ids=tuple(all_ids),
    )


# --- a waiting message's meeting (read by app.messaging.sends.recheck; FR-PTM-039, FR-PTM-040) ---


@dataclass(frozen=True, slots=True)
class SlotForMessage:
    status: str
    held_on: dt.date
    starts_at: dt.time


@dataclass(frozen=True, slots=True)
class MeetingForMessage:
    status: str
    held_on: dt.date
    slot_ids: tuple[uuid.UUID, ...]


def slot_for_message(session: Session, slot_id: uuid.UUID) -> SlotForMessage | None:
    """System read for the sender of a queued invitation: the family's slot and its meeting as
    they are now. The meeting is share-locked first, so a change waits for the sender's
    transaction or is seen by it. ``None`` when the slot is gone (its section left the meeting)."""
    slot = repo.get_slot(session, slot_id)
    event = repo.get_event(session, slot.ptm_id, share=True) if slot is not None else None
    slot = repo.get_slot(session, slot_id)  # again: it may have moved while we waited
    if slot is None or event is None:
        return None
    return SlotForMessage(status=event.status, held_on=event.held_on, starts_at=slot.starts_at)


def meeting_for_message(session: Session, ptm_id: uuid.UUID) -> MeetingForMessage | None:
    """System read for the sender of a queued cancellation message: the meeting as it is now
    (share-locked) and its slots."""
    event = repo.get_event(session, ptm_id, share=True)
    if event is None:
        return None
    return MeetingForMessage(
        status=event.status,
        held_on=event.held_on,
        slot_ids=tuple(repo.slot_ids_of(session, event.id)),
    )


# --- access report, full export, offboarding ------------------------------------------------------


def subject_report(session: Session, subject: Subject) -> list[ReportSection]:
    """A student's parent-teacher meeting slots: meeting, date, time and whether the family
    came ([] for other kinds; FR-PTM-028)."""
    if subject.kind != "student":
        return []
    rows = repo.slots_of_student(session, subject.id)
    if not rows:
        return []
    return [
        ReportSection(
            class_key=CLASS_KEY,
            title="Parent-teacher meetings",
            columns=("Meeting", "Date", "Slot", "Came"),
            rows=tuple(
                (
                    event.title,
                    fmt_date(event.held_on),
                    slot.starts_at.strftime("%H:%M"),
                    "-" if slot.attended is None else ("Yes" if slot.attended else "No"),
                )
                for slot, event in rows
            ),
        )
    ]


def export_records(session: Session) -> list[RecordTable]:
    """Worker only: the meetings, their sections and slots for the school's full data export
    (``app.admin``; the caller checked ``tenant.export_all`` and audits the export)."""
    return repo.export_tables(session)


_PURGE = purging.PurgeTables(deleted=("sis.ptm_slots", "sis.ptm_sections", "sis.ptm_events"))


def tenant_data_counts(session: Session) -> dict[str, int]:
    """Rows of the current school in this module's tables (offboarding inventory)."""
    return _PURGE.count(session)


def purge_tenant_data(session: Session) -> dict[str, int]:
    """Delete the current school's meetings (offboarding only; ADR-0029)."""
    return _PURGE.delete(session)


tenancy.register_data_owner(
    tenancy.TenantDataOwner(name="ptm", count=tenant_data_counts, purge=purge_tenant_data)
)


__all__ = [
    "ATTENDANCE",
    "CLASS_KEY",
    "MANAGE",
    "PACK_KIND",
    "READ",
    "InvitationAudience",
    "InvitationItem",
    "MeetingForMessage",
    "SlotForMessage",
    "assign_slots",
    "create_event",
    "export_records",
    "generate_slots",
    "get_event",
    "get_section",
    "invitation_audience",
    "list_events",
    "meeting_for_message",
    "pack_download",
    "pack_state",
    "purge_tenant_data",
    "record_attendance",
    "request_pack",
    "slot_for_message",
    "slot_times",
    "spread",
    "subject_report",
    "tenant_data_counts",
    "today_ist",
    "update_event",
]
