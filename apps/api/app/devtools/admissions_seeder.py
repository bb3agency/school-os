"""Synthetic admission enquiries for ``make seed-synthetic`` (FR-SEED-009; ADR-0061). NEVER real
data: first names and guardian names come from :mod:`app.devtools.names`, and no enquiry has a
phone number (nothing can reach a family).

Only the first seeded school gets the admissions desk. Every write goes through
``app.admissions.service`` (and the switch through ``tenancy.update_tenant_settings``) in a
``tenant_session`` as a synthetic member holding the permission, so RLS, validation and the
school audit chain apply as for the office:

- the owner turns ``admissions_enabled`` on and sets seats for five classes;
- the first office admin records :data:`ENQUIRIES` for the current year, assigns them to the
  office staff, logs calls and moves each one along its path, so the register shows every open
  stage, a closed-lost enquiry and follow-ups that are overdue, due today and upcoming.

Deterministic for a plan and seed (names, classes, sources, stages); follow-up and appointment
dates are relative to the day of the run. Idempotent: an enquiry is found by its child's first
name, class and year, and only the steps it has not reached yet are applied.
"""

from __future__ import annotations

import datetime as dt
import random
import uuid
from collections import Counter
from dataclasses import dataclass
from typing import Final
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.admissions import service as admissions
from app.admissions.schemas import (
    CallLogIn,
    EnquiryCreate,
    EnquiryDetailOut,
    EnquiryOut,
    EnquirySearchIn,
    StageIn,
)
from app.core.db import tenant_session
from app.devtools import seeder
from app.devtools.finance_seeder import Actor
from app.devtools.names import generate_name
from app.devtools.plan import TenantPlan
from app.tenancy import service as tenancy
from app.tenancy.schemas import TenantSettingsPatch

IST: Final = ZoneInfo("Asia/Kolkata")
SEATS: Final[dict[str, int]] = {"NUR": 40, "LKG": 40, "I": 40, "VI": 35, "IX": 30}


@dataclass(frozen=True)
class EnquirySpec:
    class_code: str
    source: str
    path: tuple[str, ...]
    """Stages after ``new``, in order; ``contacted`` is reached by logging a call."""
    follow_up_in_days: int | None
    """Next follow-up relative to today (negative: overdue); ``None``: none."""
    assignee: int | None
    """Office staff ordinal the enquiry is assigned to; ``None``: unassigned."""
    lost_reason: str | None = None

    @property
    def stage(self) -> str:
        return self.path[-1] if self.path else "new"


ENQUIRIES: Final[tuple[EnquirySpec, ...]] = (
    EnquirySpec("NUR", "walk_in", (), 0, 1),
    EnquirySpec("LKG", "phone", (), -2, None),
    EnquirySpec("I", "referral_parent", ("contacted",), 1, 1),
    EnquirySpec("I", "signboard_pamphlet", ("contacted", "visit_scheduled"), 2, 2),
    EnquirySpec("VI", "social_media", ("contacted", "visit_scheduled", "visited"), -1, 2),
    EnquirySpec("VI", "walk_in", ("contacted", "application"), 3, 3),
    EnquirySpec(
        "IX", "referral_staff", ("contacted", "application", "interaction_scheduled"), 4, 1
    ),
    EnquirySpec("IX", "phone", ("contacted", "application", "offered"), 7, 3),
    EnquirySpec("NUR", "whatsapp", ("contacted", "offered", "fee_paid"), 1, 2),
    EnquirySpec("LKG", "other", ("contacted", "closed_lost"), None, None, "chose_other_school"),
)
APPOINTMENT_IN_DAYS: Final = 2
APPOINTMENT_TIME: Final = dt.time(10, 30)


def _names(plan: TenantPlan, seed: int) -> list[tuple[str, str]]:
    """(child first name, guardian name) per enquiry; first names are unique in the list."""
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for n in range(len(ENQUIRIES)):
        rng = random.Random(f"admissions:{seed}:{plan.code}:{n}")  # noqa: S311 - test data
        child = generate_name(rng).given[0]
        while child in seen:
            child = generate_name(rng).given[0]
        seen.add(child)
        out.append((child, generate_name(rng).canonical))
    return out


def _enable(plan: TenantPlan, created: Counter[str]) -> None:
    owner = seeder.actor(plan, "owner")
    with tenant_session(plan.tenant_id, owner.user_id) as session:
        settings = tenancy.session_settings(session)
        changes: dict[str, object] = {}
        if not settings.admissions_enabled:
            changes["admissions_enabled"] = True
        if not settings.admission_seats:
            changes["admission_seats"] = dict(SEATS)
        if changes:
            tenancy.update_tenant_settings(
                session,
                TenantSettingsPatch.model_validate(changes),
                expected_version=tenancy.get_tenant(session).version,
            )
            created["admissions_settings"] += 1


def _find(
    session: Session, actor: Actor, year_id: uuid.UUID, class_id: uuid.UUID, child: str
) -> EnquiryOut | None:
    page = admissions.search(
        session,
        actor.ctx,
        EnquirySearchIn(academic_year_id=year_id, class_id=class_id, query=child, limit=50),
    )
    return next((e for e in page.data if e.child_first_name == child), None)


def _appointment(today: dt.date) -> dt.datetime:
    day = today + dt.timedelta(days=APPOINTMENT_IN_DAYS)
    return dt.datetime.combine(day, APPOINTMENT_TIME, IST)


def _follow_up(spec: EnquirySpec, today: dt.date) -> dt.date | None:
    if spec.follow_up_in_days is None:
        return None
    return today + dt.timedelta(days=spec.follow_up_in_days)


def _advance(
    session: Session,
    actor: Actor,
    *,
    enquiry: EnquiryOut | EnquiryDetailOut,
    spec: EnquirySpec,
    today: dt.date,
    created: Counter[str],
) -> None:
    """Apply the path steps after the enquiry's current stage."""
    current = enquiry.stage
    steps = list(spec.path)
    if current != "new":
        if current not in steps:
            return  # moved by someone else; leave it
        steps = steps[steps.index(current) + 1 :]
    follow = _follow_up(spec, today)
    version = enquiry.version
    for stage in steps:
        if stage == "contacted":
            out = admissions.log_call(
                session,
                actor.ctx,
                enquiry.id,
                CallLogIn(outcome="reached", note="Synthetic call.", next_follow_up_on=follow),
                expected_version=version,
            )
        else:
            appointment = _appointment(today) if stage.endswith("_scheduled") else None
            out = admissions.move_stage(
                session,
                actor.ctx,
                enquiry.id,
                StageIn(
                    stage=stage,
                    lost_reason=spec.lost_reason if stage == "closed_lost" else None,
                    appointment_at=appointment,
                    note="Synthetic stage change.",
                    next_follow_up_on=None if stage == "closed_lost" else follow,
                ),
                expected_version=version,
            )
        version = out.version
        created["admission_steps"] += 1


def seed_enquiries(plan: TenantPlan, *, seed: int) -> dict[str, int]:
    """Turn the desk on and record :data:`ENQUIRIES` (idempotent). Returns what was created."""
    created: Counter[str] = Counter()
    _enable(plan, created)
    actor = seeder.actor(plan, "office_admin")
    with tenant_session(plan.tenant_id) as session:
        staff = seeder.members_by_email(session)
    assignees = {
        s.ordinal: staff[s.email].membership_id
        for s in plan.staff
        if s.role == "office_staff" and s.email in staff
    }
    with tenant_session(plan.tenant_id, actor.user_id) as session:
        year = next(y for y in tenancy.list_academic_years(session) if y.is_current)
        classes = {c.code: c.id for c in tenancy.list_classes(session)}
        today = admissions.today(session)
        for spec, (child, guardian) in zip(ENQUIRIES, _names(plan, seed), strict=True):
            class_id = classes[spec.class_code]
            enquiry: EnquiryOut | EnquiryDetailOut | None = _find(
                session, actor, year.id, class_id, child
            )
            if enquiry is None:
                enquiry = admissions.create(
                    session,
                    actor.ctx,
                    EnquiryCreate(
                        academic_year_id=year.id,
                        class_id=class_id,
                        child_first_name=child,
                        guardian_name=guardian,
                        source=spec.source,
                        assigned_membership_id=(
                            assignees.get(spec.assignee) if spec.assignee else None
                        ),
                        next_follow_up_on=_follow_up(spec, today),
                        notes="Synthetic enquiry.",
                    ),
                )
                created["enquiries"] += 1
            if enquiry.stage != spec.stage:
                _advance(session, actor, enquiry=enquiry, spec=spec, today=today, created=created)
    return dict(created)


def counts(plan: TenantPlan) -> dict[str, int]:
    """Enquiries by stage in the school's current year (counts only)."""
    actor = seeder.actor(plan, "office_admin")
    with tenant_session(plan.tenant_id, actor.user_id) as session:
        if not admissions.enabled(session):
            return {}
        year = next(y for y in tenancy.list_academic_years(session) if y.is_current)
        page = admissions.search(
            session, actor.ctx, EnquirySearchIn(academic_year_id=year.id, limit=200)
        )
    out: Counter[str] = Counter(f"enquiries.{e.stage}" for e in page.data)
    out["enquiries"] = page.total
    out["enquiries_with_follow_up"] = sum(1 for e in page.data if e.next_follow_up_on)
    return dict(out)
