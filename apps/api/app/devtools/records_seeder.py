"""Synthetic school records for ``make seed-synthetic`` (T1, FR-SEED-017..019). NEVER real data.
Local and CI only (:mod:`app.devtools.seed_synthetic` checks ``SOS_ENV`` first).

Fills the first school's staff register, compliance register and committees, which a fresh local
stack left empty. Every write goes through the owning module's public functions
(``app.staff.service``, ``app.compliance.service``, ``app.compliance.committees``) in a
``tenant_session`` as a synthetic member holding the permission, so RLS, validation and the
school audit chain apply as for the office:

- **Staff register** (FR-SEED-017): the owner turns ``staff_register_enabled`` on; the first
  office admin adds :data:`STAFF`: four people linked to synthetic logins (principal, two
  teachers, an office staff member) and five without a login (driver, bus attendant, ayah,
  security guard through an agency, and a cook who left), with UDISE+ fields complete for one
  teacher only; police and psychometric verifications in every state the safety register shows
  (clear, due soon, lapsed, pending, missing); and :data:`TRAININGS` with who attended. No phone
  numbers.
- **Compliance register** (FR-SEED-018): the office admin records :data:`CERTIFICATES`: one
  valid, one expiring within the catalogue's ``expiring_days``, one expired and one with no
  expiry (synthetic reference numbers and issuers); the other catalogue kinds stay missing.
- **Committees** (FR-SEED-019): the office admin sets up :data:`COMMITTEES`: a School Safety
  Committee with a recent meeting, typed minutes and an action point, and a PTA whose term ends
  soon and whose only meeting is overdue. Staff members are synthetic logins; parent members
  are typed synthetic names (adults, no phone).

Names come from the plan's staff or :mod:`app.devtools.names` (deterministic per seed); dates are
relative to the day of the run. Idempotent: people by name (linked people by their login),
verifications only for a person with none of that kind, trainings by topic and provider,
certificates when the kind has no current one, committees by kind, members by login or name,
meetings when the committee has none.
"""

from __future__ import annotations

import datetime as dt
import random
import uuid
from collections import Counter
from dataclasses import dataclass
from typing import Final, Literal

from sqlalchemy.orm import Session

from app.compliance import committees
from app.compliance import service as compliance
from app.compliance.committees_schemas import (
    CommitteeActionIn,
    CommitteeCreate,
    CommitteeMeetingIn,
    CommitteeMemberCreate,
)
from app.compliance.schemas import CertificateCreate
from app.core.db import tenant_session
from app.devtools import seeder
from app.devtools.finance_seeder import Actor
from app.devtools.names import generate_name
from app.devtools.plan import StaffSpec, TenantPlan
from app.staff import service as staff
from app.staff.schemas import (
    StaffMemberWrite,
    StaffRecordOut,
    StaffTrainingCreate,
    StaffVerificationCreate,
)
from app.tenancy import service as tenancy
from app.tenancy.schemas import TenantSettingsPatch

Category = Literal["teaching", "non_teaching", "transport", "support"]
Check = Literal["clear", "due_soon", "lapsed", "pending"]


@dataclass(frozen=True)
class PersonSpec:
    designation: str
    category: Category
    login: str | None = None
    """Plan staff key (``role.ordinal``) of the login this person is linked to; ``None``: none."""
    appointment_type: str | None = None
    udise_complete: bool = False
    subjects: tuple[str, ...] = ()
    works_with_children: bool = True
    joined_years_ago: int = 3
    left_days_ago: int | None = None
    checks: tuple[tuple[str, Check], ...] = ()
    """(verification kind, state to seed); kinds not listed stay missing."""


STAFF: Final[tuple[PersonSpec, ...]] = (
    PersonSpec("Principal", "teaching", "principal.1", "regular", checks=(("police", "clear"),)),
    PersonSpec(
        "PGT Mathematics",
        "teaching",
        "teacher.1",
        "regular",
        udise_complete=True,
        subjects=("Mathematics",),
        checks=(("police", "clear"), ("psychometric", "clear")),
    ),
    PersonSpec(
        "TGT English",
        "teaching",
        "teacher.2",
        "contract",
        subjects=("English",),
        joined_years_ago=1,
    ),
    PersonSpec(
        "Senior assistant",
        "non_teaching",
        "office_staff.1",
        "regular",
        works_with_children=False,
    ),
    PersonSpec(
        "Driver",
        "transport",
        appointment_type="regular",
        checks=(("police", "clear"), ("psychometric", "pending")),
    ),
    PersonSpec(
        "Bus attendant",
        "transport",
        appointment_type="contract",
        checks=(("police", "due_soon"), ("psychometric", "clear")),
    ),
    PersonSpec("Ayah", "support", appointment_type="regular", checks=(("police", "lapsed"),)),
    PersonSpec("Security guard", "support", appointment_type="outsourced", joined_years_ago=1),
    PersonSpec("Cook", "support", appointment_type="part_time", left_days_ago=60),
)


@dataclass(frozen=True)
class TrainingSpec:
    topic: str
    provider: str
    days_ago: int
    attendees: str
    """``all`` working people, ``children``: those who work with children, ``teaching``."""


TRAININGS: Final[tuple[TrainingSpec, ...]] = (
    TrainingSpec("child_protection", "Synthetic district child protection unit", 30, "children"),
    TrainingSpec("fire_safety", "Synthetic fire services office", 75, "all"),
    TrainingSpec("first_aid", "Synthetic first aid trainers", 120, "teaching"),
)


@dataclass(frozen=True)
class CertificateSpec:
    kind: str
    issued_by: str
    valid_until_days: int | None
    """Days from today to the last valid day (negative: expired); ``None``: no expiry."""
    valid_for_days: int = 365


CERTIFICATES: Final[tuple[CertificateSpec, ...]] = (
    CertificateSpec("fire_noc", "Synthetic district fire office", 300),
    CertificateSpec("building_safety", "Synthetic municipal engineer", 30, 730),
    CertificateSpec("water_safety", "Synthetic public health laboratory", -20, 180),
    CertificateSpec("trust_registration", "Synthetic registrar of societies", None),
)


@dataclass(frozen=True)
class MemberSpec:
    role: str
    login: str | None = None
    """Plan staff key for a staff member; ``None``: a typed parent member."""


@dataclass(frozen=True)
class CommitteeSpec:
    kind: str
    term_started_days_ago: int
    term_months: int
    members: tuple[MemberSpec, ...]
    meeting_days_ago: int
    minutes: str | None
    action: str | None


COMMITTEES: Final[tuple[CommitteeSpec, ...]] = (
    CommitteeSpec(
        "school_safety_committee",
        200,
        12,
        (
            MemberSpec("chairperson", "principal.1"),
            MemberSpec("member", "teacher.1"),
            MemberSpec("parent_member"),
        ),
        20,
        "Synthetic minutes: reviewed the fire drill log and the bus route safety walk.",
        "Synthetic action: replace two fire extinguishers on the first floor.",
    ),
    CommitteeSpec(
        "parent_teacher_association",
        340,
        12,
        (
            MemberSpec("chairperson", "principal.1"),
            MemberSpec("teacher_member", "teacher.2"),
            MemberSpec("parent_member"),
            MemberSpec("parent_member"),
        ),
        110,
        "Synthetic minutes: agreed the dates of the annual day and the term meetings.",
        None,
    ),
)


def _today() -> dt.date:
    return staff.today_ist()


def _spec(plan: TenantPlan, key: str) -> StaffSpec:
    return next(s for s in plan.staff if s.key == key)


def _typed_names(plan: TenantPlan, seed: int, label: str, n: int) -> list[str]:
    """``n`` distinct synthetic adult names for ``label`` (deterministic per plan and seed)."""
    rng = random.Random(f"records:{label}:{seed}:{plan.code}")  # noqa: S311 - test data
    out: list[str] = []
    while len(out) < n:
        name = generate_name(rng).canonical
        if name not in out:
            out.append(name)
    return out


def _enable(plan: TenantPlan, created: Counter[str]) -> None:
    owner = seeder.actor(plan, "owner")
    with tenant_session(plan.tenant_id, owner.user_id) as session:
        if tenancy.session_settings(session).staff_register_enabled:
            return
        tenancy.update_tenant_settings(
            session,
            TenantSettingsPatch(staff_register_enabled=True),
            expected_version=tenancy.get_tenant(session).version,
        )
        created["staff_register_settings"] += 1


# --- staff register ------------------------------------------------------------------------------


def _write(
    person: PersonSpec, name: str, membership_id: uuid.UUID | None, today: dt.date
) -> StaffMemberWrite:
    joined = today.replace(month=6, day=1) - dt.timedelta(days=365 * person.joined_years_ago)
    teaching = person.category == "teaching"
    full = teaching and person.udise_complete
    return StaffMemberWrite(
        full_name=name,
        designation=person.designation,
        category=person.category,
        appointment_type=person.appointment_type,
        gender="female" if full else None,
        date_of_birth=dt.date(today.year - 38, 3, 14) if full else None,
        joined_on=joined,
        left_on=today - dt.timedelta(days=person.left_days_ago) if person.left_days_ago else None,
        works_with_children=person.works_with_children,
        academic_qualification="post_graduate" if full else ("graduate" if teaching else None),
        professional_qualification="b_ed" if full else None,
        teaching_levels=["secondary", "higher_secondary"] if full else [],
        subjects=list(person.subjects),
        membership_id=membership_id,
    )


def _verification(kind: str, state: Check, today: dt.date) -> StaffVerificationCreate:
    issuer = "Synthetic police station" if kind == "police" else "Synthetic assessment agency"
    if state == "pending":
        return StaffVerificationCreate(
            kind=kind,
            requested_on=today - dt.timedelta(days=10),
            issuer=issuer,
            result="pending",
        )
    received = {
        "clear": today - dt.timedelta(days=200),
        "due_soon": today - dt.timedelta(days=3 * 365 - 15),
        "lapsed": today - dt.timedelta(days=3 * 365 + 40),
    }[state]
    valid_until = {
        "clear": None,
        "due_soon": today + dt.timedelta(days=15),
        "lapsed": today - dt.timedelta(days=40),
    }[state]
    return StaffVerificationCreate(
        kind=kind,
        requested_on=received - dt.timedelta(days=21),
        received_on=received,
        issuer=issuer,
        result="clear",
        valid_until=valid_until,
    )


def _seed_staff(plan: TenantPlan, seed: int, created: Counter[str]) -> None:
    actor = seeder.actor(plan, "office_admin")
    with tenant_session(plan.tenant_id) as session:
        logins = seeder.members_by_email(session)
    typed = iter(_typed_names(plan, seed, "staff", len(STAFF)))
    with tenant_session(plan.tenant_id, actor.user_id) as session:
        today = _today()
        register = staff.register(session, actor.ctx)
        by_name = {r.full_name: r for r in register.items}
        by_login = {r.login.membership_id: r for r in register.items if r.login}
        people: list[tuple[PersonSpec, StaffRecordOut]] = []
        for person in STAFF:
            name = next(typed)  # drawn for every person, so names stay stable per position
            membership_id: uuid.UUID | None = None
            if person.login is not None:
                spec = _spec(plan, person.login)
                member = logins.get(spec.email)
                if member is None:
                    continue
                membership_id, name = member.membership_id, spec.display_name
            row = (by_login.get(membership_id) if membership_id else None) or by_name.get(name)
            if row is None:
                row = staff.add_member(
                    session, actor.ctx, _write(person, name, membership_id, today)
                )
                created["staff_members"] += 1
            people.append((person, row))
        _seed_checks(session, actor, people, today, created)
        _seed_trainings(session, actor, people, today, created)


def _seed_checks(
    session: Session,
    actor: Actor,
    people: list[tuple[PersonSpec, StaffRecordOut]],
    today: dt.date,
    created: Counter[str],
) -> None:
    for person, row in people:
        if not person.checks:
            continue
        have = {v.kind for v in staff.verifications(session, actor.ctx, row.id).items}
        for kind, state in person.checks:
            if kind in have:
                continue
            staff.record_verification(session, actor.ctx, row.id, _verification(kind, state, today))
            created["staff_verifications"] += 1


def _seed_trainings(
    session: Session,
    actor: Actor,
    people: list[tuple[PersonSpec, StaffRecordOut]],
    today: dt.date,
    created: Counter[str],
) -> None:
    have = {
        (t.topic, t.provider)
        for t in staff.trainings(session, actor.ctx).items
        if t.status == "recorded"
    }
    working = [(p, r) for p, r in people if r.working]
    for spec in TRAININGS:
        if (spec.topic, spec.provider) in have:
            continue
        ids = [
            r.id
            for p, r in working
            if spec.attendees == "all"
            or (spec.attendees == "children" and p.works_with_children)
            or (spec.attendees == "teaching" and p.category == "teaching")
        ]
        staff.record_training(
            session,
            actor.ctx,
            StaffTrainingCreate(
                held_on=today - dt.timedelta(days=spec.days_ago),
                topic=spec.topic,
                provider=spec.provider,
                staff_ids=ids,
            ),
        )
        created["staff_trainings"] += 1


# --- compliance register -------------------------------------------------------------------------


def _seed_certificates(plan: TenantPlan, created: Counter[str]) -> None:
    actor = seeder.actor(plan, "office_admin")
    with tenant_session(plan.tenant_id, actor.user_id) as session:
        today = compliance.today(session)
        held = {
            r.kind
            for r in compliance.register(session, actor.ctx).rows
            if r.certificate is not None
        }
        for n, spec in enumerate(CERTIFICATES, start=1):
            if spec.kind in held:
                continue
            until = (
                today + dt.timedelta(days=spec.valid_until_days)
                if spec.valid_until_days is not None
                else None
            )
            compliance.record(
                session,
                actor.ctx,
                CertificateCreate(
                    kind=spec.kind,
                    reference_no=f"SYNTH-{spec.kind.upper().replace('_', '-')}-{n:03d}",
                    issued_by=spec.issued_by,
                    valid_from=(
                        until - dt.timedelta(days=spec.valid_for_days)
                        if until
                        else today - dt.timedelta(days=5 * 365)
                    ),
                    valid_until=until,
                    owner_membership_id=actor.ctx.membership_id,
                    notes="Synthetic certificate for local demos.",
                ),
            )
            created["compliance_certificates"] += 1


# --- committees ----------------------------------------------------------------------------------


def _seed_committees(plan: TenantPlan, seed: int, created: Counter[str]) -> None:
    actor = seeder.actor(plan, "office_admin")
    with tenant_session(plan.tenant_id) as session:
        logins = seeder.members_by_email(session)
    with tenant_session(plan.tenant_id, actor.user_id) as session:
        today = committees.today(session)
        active = {c.kind: c for c in committees.overview(session, actor.ctx).items}
        for spec in COMMITTEES:
            start = today - dt.timedelta(days=spec.term_started_days_ago)
            if spec.kind in active:
                committee_id = active[spec.kind].id
            else:
                committee_id = committees.create(
                    session,
                    actor.ctx,
                    CommitteeCreate(
                        kind=spec.kind,
                        term_start=start,
                        term_end=start + dt.timedelta(days=round(spec.term_months * 30.44)),
                    ),
                ).id
                created["committees"] += 1
            parents = iter(
                _typed_names(plan, seed, spec.kind, sum(1 for m in spec.members if not m.login))
            )
            detail = committees.detail(session, actor.ctx, committee_id)
            by_login = {m.membership_id for m in detail.members if m.membership_id}
            by_name = {m.display_name for m in detail.members if m.category != "staff"}
            for member in spec.members:
                if member.login is not None:
                    found = logins.get(_spec(plan, member.login).email)
                    if found is None or found.membership_id in by_login:
                        continue
                    data = CommitteeMemberCreate(
                        category="staff",
                        membership_id=found.membership_id,
                        role=member.role,
                        from_on=start,
                    )
                else:
                    name = next(parents)
                    if name in by_name:
                        continue
                    data = CommitteeMemberCreate(
                        category="parent", name=name, role=member.role, from_on=start
                    )
                detail = committees.add_member(session, actor.ctx, committee_id, data)
                created["committee_members"] += 1
            if detail.meetings:
                continue
            members = [m.id for m in detail.members if m.status == "active"]
            committees.record_meeting(
                session,
                actor.ctx,
                committee_id,
                CommitteeMeetingIn(
                    held_on=today - dt.timedelta(days=spec.meeting_days_ago),
                    attendee_ids=members,
                    minutes_text=spec.minutes,
                    action_points=(
                        [
                            CommitteeActionIn(
                                text=spec.action,
                                owner_member_id=members[0],
                                due_on=today + dt.timedelta(days=14),
                            )
                        ]
                        if spec.action
                        else []
                    ),
                ),
            )
            created["committee_meetings"] += 1


# --- entry points --------------------------------------------------------------------------------


def seed_records(plan: TenantPlan, *, seed: int) -> dict[str, int]:
    """Seed the staff register, compliance register and committees. Returns what was created."""
    created: Counter[str] = Counter()
    _enable(plan, created)
    _seed_staff(plan, seed, created)
    _seed_certificates(plan, created)
    _seed_committees(plan, seed, created)
    return dict(created)


def counts(plan: TenantPlan) -> dict[str, int]:
    """Counts only, for the JSON summary."""
    actor = seeder.actor(plan, "office_admin")
    out: Counter[str] = Counter()
    with tenant_session(plan.tenant_id, actor.user_id) as session:
        if staff.enabled(session):
            register = staff.register(session, actor.ctx).counts
            out["staff.working"] = register.working
            out["staff.left"] = register.left
            out["staff.without_login"] = register.without_login
            out["staff_trainings"] = sum(
                1 for t in staff.trainings(session, actor.ctx).items if t.status == "recorded"
            )
        certs = compliance.register(session, actor.ctx)
        out.update(f"compliance.{r.state}" for r in certs.rows if r.certificate is not None)
        cmt = committees.overview(session, actor.ctx)
        out["committees"] = cmt.counts.committees
        out["committees.meetings_due"] = cmt.counts.meetings_due
    return dict(out)
