"""In-school go-live checklist (FA-11 school side; FR-ONB-001..FR-ONB-020; lead decision D93-D).

What the school's owner, principal and office admin (holders of ``tenant.structure.manage``,
the people who set the school up) see while they bring SchoolOS into use: one line per step of
``steps.yaml``, each **derived live** from the school's own records and shown as counts only.

- **Sources** (:data:`SOURCES`): each step's counts come from the owning module's ``service.py``
  public functions (CLAUDE.md §4), in the caller's own ``tenant_session`` (RLS). Nothing is
  stored: the checklist is stateless (lead default D93-D; a school-chosen "not needed" with a
  coded reason is an owner question).
- **Counts only** (invariants 5 and 14): no names, no student ids, no child-level values and no
  early-warning (``insights``) data; no LLM (import-linter ``golive-counts-only``).
- **Not applicable**: a step whose module is switched off for the school (fees off, WhatsApp
  not offered on this deployment, AI features off, staff register off) is ``not_applicable``
  and takes no counts.
- **Not opened** (FR-WALK-014): fees and Ask also wait for SchoolOS to open them for the school.
  Until then their step says so (``opened`` false), whatever the school's own switch says, so the
  office asks for it instead of setting up something that stays hidden.
- **Per-reader**: a step is ``restricted`` (no counts) when the reader holds none of the
  permissions of the screen behind it, so the checklist never widens what a person can see.
- **Control plane**: nothing here is sent to or read by ``app.platform`` (ADR-0020; the
  operator half of FA-11 waits for an owner decision on an ADR-0020 amendment).
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Final
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.authz.context import UserContext
from app.certificates import service as certificates
from app.dq import service as dq
from app.fees import service as fees
from app.golive.config import StepConfig, Switch, load_config
from app.golive.schemas import GoLiveOut, GoLiveStepOut, StepStatus
from app.identity import service as identity
from app.knowledge import service as knowledge
from app.messaging import service as messaging
from app.privacy import service as privacy
from app.staff import service as staff_register
from app.students import service as students
from app.tenancy import service as tenancy

READ: Final = "tenant.structure.manage"
IST: Final = ZoneInfo("Asia/Kolkata")
LETTERHEAD_FIELDS: Final = ("address_en", "affiliation", "place")


@dataclass(frozen=True, slots=True)
class StepCounts:
    """What one source found: the counts behind the step and whether it is done."""

    counts: dict[str, int]
    done: bool


Source = Callable[[Session, StepConfig, dt.date], StepCounts]


def today_ist(now: dt.datetime | None = None) -> dt.date:
    return (now or dt.datetime.now(dt.UTC)).astimezone(IST).date()


def _min(step: StepConfig, default: int) -> int:
    return default if step.min is None else step.min


def _current_sections(session: Session) -> tuple[int, int]:
    """(current year set 0/1, live sections of the current year)."""
    year = tenancy.get_current_academic_year(session)
    if year is None:
        return 0, 0
    sections = tenancy.list_sections(session, academic_year_id=year.id, include_archived=False)
    return 1, len(sections)


# --- the sources (one per step; FR-ONB-004..FR-ONB-013) --------------------------------------


def structure_source(session: Session, step: StepConfig, today: dt.date) -> StepCounts:
    """FR-ONB-004: a current academic year, live classes and the current year's sections."""
    del step, today
    year, sections = _current_sections(session)
    classes = len(tenancy.list_classes(session, include_archived=False))
    counts = {"current_year": year, "classes": classes, "sections": sections}
    return StepCounts(counts, year == 1 and classes > 0 and sections > 0)


def students_source(session: Session, step: StepConfig, today: dt.date) -> StepCounts:
    """FR-ONB-005: live students (active or provisional), at least ``min``."""
    del today
    live = students.live_student_count(session)
    return StepCounts({"students": live}, live >= max(_min(step, 1), 1))


def register_source(session: Session, step: StepConfig, today: dt.date) -> StepCounts:
    """FR-ONB-007: the records were checked (a finished check run) and no blocker is open."""
    del step, today
    progress = dq.check_progress(session)
    counts = {
        "checked": int(progress.checked),
        "blockers": progress.blockers,
        "warnings": progress.warnings,
    }
    return StepCounts(counts, progress.checked and progress.blockers == 0)


def staff_source(session: Session, step: StepConfig, today: dt.date) -> StepCounts:
    """FR-ONB-006: active members (at least ``min``, the owner included), none without a role."""
    del today
    staff = identity.staff_counts(session)
    counts = {"active": staff.active, "invited": staff.invited, "without_role": staff.without_role}
    return StepCounts(counts, staff.active >= _min(step, 2) and staff.without_role == 0)


def staff_register_source(session: Session, step: StepConfig, today: dt.date) -> StepCounts:
    """FR-ONB-031 (F13; ADR-0067): at least ``min`` people working at the school are on the
    staff register. Counts only, through ``staff.service.staff_counts``; the count of people
    without a clear check (verification status, ``staff.safety.read``) is not passed on."""
    del today
    found = staff_register.staff_counts(session)
    counts = {"working": found.working, "teaching": found.by_category.get("teaching", 0)}
    return StepCounts(counts, found.enabled and found.working >= max(_min(step, 1), 1))


def class_teachers_source(session: Session, step: StepConfig, today: dt.date) -> StepCounts:
    """FR-ONB-007: every section of the current year has a class teacher."""
    del step, today
    year = tenancy.get_current_academic_year(session)
    live = (
        tenancy.list_sections(session, academic_year_id=year.id, include_archived=False)
        if year is not None
        else []
    )
    # Q1: a class teacher who left (or whose membership expired) is no class teacher any more;
    # the section keeps the link until someone changes it.
    active = {m.membership_id for m in identity.active_members(session)} if live else set()
    sections = len(live)
    with_teacher = sum(1 for s in live if s.class_teacher_membership_id in active)
    counts = {"sections": sections, "with_class_teacher": with_teacher}
    return StepCounts(counts, sections > 0 and with_teacher == sections)


def whatsapp_source(session: Session, step: StepConfig, today: dt.date) -> StepCounts:
    """FR-ONB-008: WhatsApp connected and at least ``min`` percent of the guardians with a
    mobile number opted in to at least one category."""
    del today
    share = messaging.optin_share(session)
    percent = (
        (share.opted_in * 100) // share.guardians_with_phone if share.guardians_with_phone else 0
    )
    counts = {
        "connected": int(share.connected),
        "guardians_with_phone": share.guardians_with_phone,
        "opted_in": share.opted_in,
        "share_percent": percent,
    }
    return StepCounts(counts, share.connected and percent >= _min(step, 50))


def fees_source(session: Session, step: StepConfig, today: dt.date) -> StepCounts:
    """FR-ONB-009: at least one fee head and one active fee plan."""
    del step, today
    heads, plans = fees.setup_counts(session)
    return StepCounts({"heads": heads, "active_plans": plans}, heads > 0 and plans > 0)


def certificates_source(session: Session, step: StepConfig, today: dt.date) -> StepCounts:
    """FR-ONB-010: the letterhead lines every certificate prints (address, affiliation, place)
    and a current academic year (serial numbers run per type and year, FR-CERT-006)."""
    del step
    letterhead = tenancy.session_settings(session).certificate_letterhead
    filled = sum(1 for name in LETTERHEAD_FIELDS if str(getattr(letterhead, name)).strip())
    year = tenancy.get_current_academic_year(session)
    issued = 0
    if year is not None:
        start = dt.datetime.combine(year.starts_on, dt.time(0, 0), tzinfo=IST)
        end = dt.datetime.combine(
            min(year.ends_on, today) + dt.timedelta(days=1), dt.time(0, 0), tzinfo=IST
        )
        issued = certificates.issued_count(session, start, end) if end > start else 0
    counts = {
        "letterhead_filled": filled,
        "letterhead_fields": len(LETTERHEAD_FIELDS),
        "current_year": int(year is not None),
        "issued_this_year": issued,
    }
    return StepCounts(counts, filled == len(LETTERHEAD_FIELDS) and year is not None)


def dpdp_source(session: Session, step: StepConfig, today: dt.date) -> StepCounts:
    """FR-ONB-011: every applicable item of the DPDP readiness checklist is done (FC-03)."""
    del step, today
    done, applicable = privacy.readiness_progress(session)
    return StepCounts(
        {"done": done, "applicable": applicable}, applicable > 0 and done >= applicable
    )


def calendar_source(session: Session, step: StepConfig, today: dt.date) -> StepCounts:
    """FR-ONB-012: every board or portal window still open and opening within ``min`` days
    carries the school's confirmed dates."""
    review = dq.calendar_review(session, today, _min(step, 60))
    counts = {"upcoming": review.upcoming, "confirmed": review.confirmed}
    return StepCounts(counts, review.confirmed >= review.upcoming)


def documents_source(session: Session, step: StepConfig, today: dt.date) -> StepCounts:
    """FR-ONB-013: at least ``min`` documents Ask can search."""
    del today
    indexed = knowledge.indexed_document_count(session)
    return StepCounts({"indexed": indexed}, indexed >= max(_min(step, 3), 1))


SOURCES: Final[Mapping[str, Source]] = {
    "structure": structure_source,
    "students": students_source,
    "register": register_source,
    "staff": staff_source,
    "staff_register": staff_register_source,
    "class_teachers": class_teachers_source,
    "whatsapp": whatsapp_source,
    "fees": fees_source,
    "certificates": certificates_source,
    "dpdp": dpdp_source,
    "calendar": calendar_source,
    "documents": documents_source,
}


def switch_on(session: Session, ctx: UserContext, switch: Switch) -> bool:
    """FR-ONB-003: whether the module behind a step is on for the school."""
    if switch == "fees":
        return fees.enabled(session, ctx.tenant_id)
    if switch == "messaging":
        return messaging.available()
    if switch == "staff":
        return staff_register.enabled(session)
    return tenancy.session_settings(session).ai_features_enabled


def opened(session: Session, ctx: UserContext, switch: Switch) -> bool:
    """FR-WALK-014: whether SchoolOS opened the module behind a step for the school."""
    if switch == "fees":
        return fees.opened(session, ctx.tenant_id)
    if switch == "ask":
        return knowledge.ask_opened(session, ctx.tenant_id)
    return True


def checklist(session: Session, ctx: UserContext, *, today: dt.date | None = None) -> GoLiveOut:
    """The go-live checklist for ``ctx`` (FR-ONB-001; ``tenant.structure.manage``). Read-only;
    every count comes from the school's own records in this ``tenant_session``."""
    cfg = load_config()
    day = today or today_ist()
    steps: list[GoLiveStepOut] = []
    for step in cfg.steps:
        status: StepStatus
        counts: dict[str, int] = {}
        is_open = step.module is None or opened(session, ctx, step.module)
        if not is_open or (step.module is not None and not switch_on(session, ctx, step.module)):
            status = "not_applicable"
        elif not any(ctx.has(p) for p in step.see):
            status = "restricted"
        else:
            found = SOURCES[step.source](session, step, day)
            counts = found.counts
            status = "done" if found.done else "todo"
        steps.append(
            GoLiveStepOut(
                key=step.key,
                status=status,
                counts=counts,
                threshold=step.min,
                href=step.href,
                opened=is_open,
            )
        )
    tally = {s: sum(1 for x in steps if x.status == s) for s in ("done", "todo")}
    not_applicable = sum(1 for x in steps if x.status == "not_applicable")
    restricted = sum(1 for x in steps if x.status == "restricted")
    return GoLiveOut(
        version=cfg.version,
        steps=steps,
        done=tally["done"],
        todo=tally["todo"],
        not_applicable=not_applicable,
        restricted=restricted,
        complete=tally["todo"] == 0 and restricted == 0,
    )


__all__ = [
    "READ",
    "SOURCES",
    "Source",
    "StepCounts",
    "checklist",
    "opened",
    "switch_on",
    "today_ist",
]
