"""Student wellbeing guidelines checklist (Sukdeb Saha v. State of Andhra Pradesh, 2025 INSC 893;
FR-WEL-001..FR-WEL-030; docs/05 §16.11; lead decision D89, PO to confirm).

School-level records only: no student data. The per-student referral register is a separate
module (``app.wellbeing``, ADR-0062) and never feeds this checklist.

- **Duties (FR-WEL-001..FR-WEL-004).** ``wellbeing.yaml`` (``verified: false``) lists the duties
  of guidelines 1-14 with the evidence SchoolOS looks for; hostel duties only for a residential
  school. Each duty is ``met``, ``due_soon`` (its evidence lapses within ``due_soon_days``) or
  ``not_met``, with a one-line detail (dates and counts only).
- **Policy (FR-WEL-005, FR-WEL-006).** The mental health policy is a policy-library entry
  (FC-10: document, yearly review, staff acknowledgement); ``policies.yaml`` carries the
  printable template.
- **Counsellor and referral links (FR-WEL-007..FR-WEL-010).** Services: in-house counsellor
  (optionally a staff member), external counsellors, mental health services, hospitals,
  helplines: name, public phone, the day the number was checked, on the helpline notice or not.
  At or above ``student_threshold`` students the school needs its own counsellor.
- **Training and parents (FR-WEL-011..FR-WEL-015).** Staff sessions list signed-in staff
  members who attended; parent sessions only a head count. At least ``per_year`` staff sessions
  in 12 months and the latest within ``every_months``; daily in-app reminders to the holders of
  ``compliance.manage`` before and after the next session is due (the safety-check rules).
  Trainings on a wellbeing topic logged in the staff register (ADR-0067, FR-STF-032; staff
  without a login too) count as staff sessions for the training and topic duties.
- **Confirmations (FR-WEL-016, FR-WEL-017).** Duties SchoolOS cannot see are confirmed with a
  date (and optionally a document and a short note); a confirmation counts for
  ``confirm_valid_months``. Append-only.
- **Print (FR-WEL-018..FR-WEL-020).** The checklist (A4, for inspection), the helpline notice and
  the policy template, each a self-contained page with one hashed style block.
- **Audit (FR-WEL-021).** ``compliance.wellbeing.*`` in the same transaction: ids, kinds, dates
  and counts, never names, phone numbers or typed notes.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, cast

from sqlalchemy.orm import Session

from app.audit import service as audit
from app.authz.context import UserContext
from app.compliance import repository as cert_repo
from app.compliance import safety_config as safety_cfg
from app.compliance import safety_repository as safety_repo
from app.compliance import wellbeing_config as cfg
from app.compliance import wellbeing_page as page
from app.compliance import wellbeing_repository as repo
from app.compliance.checks import today
from app.compliance.config import due_reminder
from app.compliance.safety_models import CompliancePolicy
from app.compliance.schemas import ComplianceOwnerOut, DocumentRefOut
from app.compliance.wellbeing_models import WellbeingConfirmation, WellbeingProfile
from app.compliance.wellbeing_models import WellbeingService as ServiceRow
from app.compliance.wellbeing_models import WellbeingSession as SessionRow
from app.compliance.wellbeing_schemas import (
    ConfirmationCreate,
    DutyCountsOut,
    DutyState,
    DutyStatusOut,
    HelplineSuggestionOut,
    KeyLabelOut,
    PolicyRefOut,
    ProfileUpdate,
    ServiceCreate,
    ServiceUpdate,
    SessionCreate,
    TrainingStateOut,
    WellbeingConfirmationOut,
    WellbeingOverviewOut,
    WellbeingProfileOut,
    WellbeingServiceOut,
    WellbeingSessionOut,
    WellbeingSessionsOut,
    WellbeingSummaryOut,
)
from app.core.db import tenant_session
from app.core.errors import Conflict, NotFound, PreconditionFailed, ValidationFailed
from app.core.ids import new_id
from app.core.logging import get_context, get_logger
from app.core.redaction import contains_full_aadhaar
from app.core.report_format import fmt_date
from app.core.subjects import ReportSection, Subject
from app.documents import service as documents
from app.identity import service as identity
from app.notifications import service as notifications
from app.staff import service as staff_register
from app.students import service as students
from app.tenancy import service as tenancy

READ: Final = "compliance.read"
MANAGE: Final = "compliance.manage"
TEMPLATE: Final = "compliance.wellbeing.training_due"
TRAINING_CLASS: Final = "wellbeing_training_attendance"
MANAGERS = notifications.PermissionSelector(MANAGE)
STALE: Final = "The record was changed by someone else. Reload it."

log = get_logger(__name__)

# A bad file stops the API at start-up (FR-WEL-001).
cfg.rules()


def _error(field: str, code: str) -> dict[str, str]:
    return {"field": field, "code": code, "message_key": f"errors.{code}"}


def _request_id() -> str | None:
    value = get_context().get("request_id")
    return value if isinstance(value, str) else None


def _audit(
    session: Session,
    action: str,
    resource_type: str,
    resource_id: uuid.UUID,
    summary: Mapping[str, Any],
    *,
    system: bool = False,
) -> None:
    audit.record(
        session,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        summary=dict(summary),
        actor_type="system" if system else "user",
        request_id=None if system else _request_id(),
    )


def _year_ago(day: dt.date) -> dt.date:
    return safety_cfg.add_months(day, -12)


# --- names and lookups --------------------------------------------------------------------------


@dataclass(slots=True)
class _Names:
    names: dict[uuid.UUID, str]
    active: set[uuid.UUID]
    recorders: dict[uuid.UUID, tuple[uuid.UUID, str]]
    docs: dict[uuid.UUID, str | None]

    def member(self, membership_id: uuid.UUID | None) -> ComplianceOwnerOut | None:
        if membership_id is None:
            return None
        return ComplianceOwnerOut(
            membership_id=membership_id,
            display_name=self.names.get(membership_id),
            active=membership_id in self.active,
        )

    def doc(self, document_id: uuid.UUID | None) -> DocumentRefOut | None:
        if document_id is None:
            return None
        return DocumentRefOut(id=document_id, title=self.docs.get(document_id))


def _names(
    session: Session,
    ctx: UserContext,
    *,
    members: Iterable[uuid.UUID | None] = (),
    users: Iterable[uuid.UUID] = (),
    docs: Iterable[uuid.UUID | None] = (),
) -> _Names:
    member_ids = {m for m in members if m is not None}
    names = identity.member_display_names(session, member_ids) if member_ids else {}
    active = {m for m in member_ids if identity.is_active_member(session, m)}
    user_ids = set(users)
    recorders = identity.members_for_users(session, user_ids) if user_ids else {}
    doc_ids = [d for d in docs if d is not None]
    visible = documents.visible_document_ids(session, ctx, doc_ids) if doc_ids else set()
    titles: dict[uuid.UUID, str | None] = {
        d: (documents.get_document(session, ctx, d).title if d in visible else None)
        for d in doc_ids
    }
    return _Names(names=names, active=active, recorders=recorders, docs=titles)


def _service_out(row: ServiceRow, names: _Names) -> WellbeingServiceOut:
    rules = cfg.rules()
    return WellbeingServiceOut(
        id=row.id,
        kind=cast(Any, row.kind),
        kind_label=rules.service_kinds.get(row.kind, row.kind),
        name=row.name,
        phone=row.phone,
        counsellor=names.member(row.membership_id),
        verified_on=row.verified_on,
        display=row.display,
        status="removed" if row.status == "removed" else "active",
        version=row.version,
    )


def _services_out(
    session: Session, ctx: UserContext, rows: Sequence[ServiceRow]
) -> list[WellbeingServiceOut]:
    names = _names(session, ctx, members=(r.membership_id for r in rows))
    return [_service_out(r, names) for r in rows]


def _topic_label(row: SessionRow) -> str:
    if row.topic == cfg.OTHER and row.label:
        return row.label
    return cfg.rules().topics.get(row.topic, row.topic)


def _sessions_out(
    session: Session, ctx: UserContext, rows: Sequence[SessionRow]
) -> list[WellbeingSessionOut]:
    attendees = repo.attendees_of(session, [r.id for r in rows])
    names = _names(
        session,
        ctx,
        members=(m for ids in attendees.values() for m in ids),
        users=(r.recorded_by for r in rows),
        docs=(r.document_id for r in rows),
    )
    out = []
    for r in rows:
        people = [names.member(m) for m in attendees.get(r.id, [])]
        out.append(
            WellbeingSessionOut(
                id=r.id,
                audience="parents" if r.audience == "parents" else "staff",
                held_on=r.held_on,
                topic=r.topic,
                topic_label=_topic_label(r),
                label=r.label,
                trainer=r.trainer,
                mode="online" if r.mode == "online" else "in_person",
                attendees=sorted(
                    (p for p in people if p is not None),
                    key=lambda o: (o.display_name or "").casefold(),
                ),
                parents_count=r.parents_count,
                document=names.doc(r.document_id),
                status="removed" if r.status == "removed" else "recorded",
                recorded_by_name=names.recorders.get(r.recorded_by, (None, None))[1],
                created_at=r.created_at,
                version=r.version,
            )
        )
    return out


def _confirmation_out(
    row: WellbeingConfirmation, names: _Names, valid_until: dt.date
) -> WellbeingConfirmationOut:
    return WellbeingConfirmationOut(
        id=row.id,
        duty=row.duty,
        confirmed_on=row.confirmed_on,
        valid_until=valid_until,
        document=names.doc(row.document_id),
        note=row.note,
        confirmed_by_name=names.recorders.get(row.confirmed_by, (None, None))[1],
        created_at=row.created_at,
    )


# --- evaluation (FR-WEL-002..FR-WEL-004) --------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _SessionFact:
    """A recorded session for the checklist: audience, date and topic (no names)."""

    audience: str
    held_on: dt.date
    topic: str


def _fact(row: SessionRow) -> _SessionFact:
    return _SessionFact(audience=row.audience, held_on=row.held_on, topic=row.topic)


@dataclass(slots=True)
class _Facts:
    """What SchoolOS holds today for the checklist (school-level, read once per request)."""

    day: dt.date
    profile: WellbeingProfile | None
    policy: CompliancePolicy | None
    services: list[ServiceRow]
    # Recorded, in the last 12 months, newest first; staff register trainings on a wellbeing
    # topic included (FR-STF-032).
    sessions: list[_SessionFact]
    latest_staff: _SessionFact | None
    confirmations: dict[str, WellbeingConfirmation]
    student_count: int
    grievance_active: bool

    @property
    def residential(self) -> bool:
        return bool(self.profile and self.profile.residential)


def _facts(session: Session) -> _Facts:
    day = today(session)
    profile = repo.get_profile(session)
    policy = (
        safety_repo.get_policy(session, profile.policy_id)
        if profile is not None and profile.policy_id is not None
        else None
    )
    grievance = profile.grievance_membership_id if profile is not None else None
    year_ago = _year_ago(day)
    register = [
        _SessionFact(audience="staff", held_on=t.held_on, topic=t.topic)
        for t in staff_register.wellbeing_trainings_since(session, safety_cfg.add_months(day, -36))
    ]
    sessions = sorted(
        [_fact(r) for r in repo.sessions_since(session, year_ago)]
        + [t for t in register if t.held_on >= year_ago],
        key=lambda f: f.held_on,
        reverse=True,
    )
    latest = repo.latest_staff_session(session)
    candidates = ([_fact(latest)] if latest is not None else []) + register[:1]
    return _Facts(
        day=day,
        profile=profile,
        policy=policy,
        services=repo.services(session),
        sessions=sessions,
        latest_staff=max(candidates, key=lambda f: f.held_on) if candidates else None,
        confirmations=repo.latest_confirmations(session),
        student_count=students.live_student_count(session),
        grievance_active=grievance is not None and identity.is_active_member(session, grievance),
    )


def _state(valid_until: dt.date | None, day: dt.date, *, ok: bool) -> DutyState:
    if not ok:
        return "not_met"
    if valid_until is None:
        return "met"
    left = (valid_until - day).days
    if left < 0:
        return "not_met"
    return "due_soon" if left <= cfg.rules().due_soon_days else "met"


def _confirmed_until(row: WellbeingConfirmation | None) -> dt.date | None:
    if row is None:
        return None
    return safety_cfg.add_months(row.confirmed_on, cfg.rules().confirm_valid_months)


def _day(value: dt.date | None) -> str:
    return value.strftime("%d %b %Y") if value is not None else "-"


def _earliest(*days: dt.date | None) -> dt.date | None:
    found = [d for d in days if d is not None]
    return min(found) if found else None


def _evaluate(  # noqa: PLR0911, PLR0912 - one answer per evidence kind reads best
    duty: cfg.Duty, facts: _Facts, confirmation: WellbeingConfirmation | None
) -> tuple[bool, dt.date | None, str]:
    """``(evidence present, valid until, detail)`` of one duty (dates and counts only)."""
    rules = cfg.rules()
    day = facts.day
    confirmed = _confirmed_until(confirmation)
    confirmed_ok = confirmed is not None and confirmed >= day
    confirmed_text = (
        f"Confirmed {_day(confirmation.confirmed_on)}" if confirmation else "Not confirmed yet"
    )
    if duty.evidence == "policy":
        p = facts.policy
        if p is None:
            return False, None, "No policy chosen from the policy library"
        if p.status != safety_repo.ACTIVE:
            return False, None, "The chosen policy is retired"
        if p.document_id is None:
            return False, None, "The policy has no document"
        return True, p.review_due, f"Next review {_day(p.review_due)}"
    if duty.evidence == "counsellor":
        own = sum(1 for s in facts.services if s.kind == "in_house_counsellor")
        outside = sum(
            1
            for s in facts.services
            if s.kind in cfg.COUNSELLOR_KINDS and s.kind != "in_house_counsellor"
        )
        big = facts.student_count >= rules.student_threshold
        text = (
            f"{facts.student_count} students; {own} in-house counsellor(s), "
            f"{outside} outside service(s)"
        )
        return (own > 0 if big else own + outside > 0), None, text
    if duty.evidence == "referral":
        checked = [
            s.verified_on
            for s in facts.services
            if s.kind in cfg.REFERRAL_KINDS and s.verified_on is not None
        ]
        if not checked:
            return False, None, "No mental health service or hospital with a checked number"
        until = safety_cfg.add_months(max(checked), rules.referral_valid_months)
        return True, until, f"{len(checked)} service(s); last number check {_day(max(checked))}"
    if duty.evidence == "helplines":
        shown = sum(1 for s in facts.services if s.kind == "helpline" and s.display)
        if shown == 0:
            return False, None, "No helpline on the notice"
        return confirmed_ok, confirmed, f"{shown} helpline(s) on the notice; {confirmed_text}"
    staff = [s for s in facts.sessions if s.audience == "staff"]
    if duty.evidence == "training":
        latest = facts.latest_staff
        if latest is None:
            return False, None, "No staff training recorded"
        due = safety_cfg.add_months(latest.held_on, rules.training.every_months)
        text = f"{len(staff)} session(s) in 12 months; last {_day(latest.held_on)}"
        if len(staff) < rules.training.per_year:
            return False, due, text
        drop = safety_cfg.add_months(staff[rules.training.per_year - 1].held_on, 12)
        return True, _earliest(due, drop), text
    if duty.evidence == "topic":
        on_topic = [s for s in staff if s.topic == duty.topic]
        if not on_topic:
            return False, None, "No staff session on this topic in 12 months"
        return (
            True,
            safety_cfg.add_months(on_topic[0].held_on, 12),
            f"Last session {_day(on_topic[0].held_on)}",
        )
    if duty.evidence == "parents":
        parents = [s for s in facts.sessions if s.audience == "parents"]
        if not parents:
            return False, None, "No parent session in 12 months"
        return (
            True,
            safety_cfg.add_months(parents[0].held_on, 12),
            f"{len(parents)} session(s) in 12 months; last {_day(parents[0].held_on)}",
        )
    if duty.evidence == "grievance":
        if not facts.grievance_active:
            return False, None, "No grievance contact chosen"
        return confirmed_ok, confirmed, f"Contact chosen; {confirmed_text}"
    return confirmed_ok, confirmed, confirmed_text


def _duties(session: Session, ctx: UserContext, facts: _Facts) -> list[DutyStatusOut]:
    rules = cfg.rules()
    applicable = rules.duties_for(residential=facts.residential)
    rows = [facts.confirmations.get(k) for k in applicable]
    names = _names(
        session,
        ctx,
        users=(r.confirmed_by for r in rows if r is not None),
        docs=(r.document_id for r in rows if r is not None),
    )
    out = []
    for key, duty in applicable.items():
        confirmation = facts.confirmations.get(key)
        ok, until, detail = _evaluate(duty, facts, confirmation)
        needs = duty.evidence in cfg.CONFIRMED
        confirmed_until = _confirmed_until(confirmation)
        out.append(
            DutyStatusOut(
                duty=key,
                guideline=duty.guideline,
                label=duty.label,
                note=duty.note,
                fix_by=duty.fix_by,
                evidence=duty.evidence,
                state=_state(until, facts.day, ok=ok),
                detail=detail,
                valid_until=until,
                needs_confirmation=needs,
                confirmation=(
                    _confirmation_out(confirmation, names, confirmed_until)
                    if needs and confirmation is not None and confirmed_until is not None
                    else None
                ),
            )
        )
    return out


def _counts(duties: Sequence[DutyStatusOut]) -> DutyCountsOut:
    states = [d.state for d in duties]
    return DutyCountsOut(
        met=states.count("met"),
        due_soon=states.count("due_soon"),
        not_met=states.count("not_met"),
        applicable=len(states),
    )


def _policy_ref(row: CompliancePolicy) -> PolicyRefOut:
    return PolicyRefOut(
        id=row.id,
        title=row.title,
        review_due=row.review_due,
        status="retired" if row.status == "retired" else "active",
    )


def _profile_out(session: Session, ctx: UserContext, facts: _Facts) -> WellbeingProfileOut:
    p = facts.profile
    names = _names(session, ctx, members=[p.grievance_membership_id] if p else [])
    return WellbeingProfileOut(
        residential=facts.residential,
        policy=_policy_ref(facts.policy) if facts.policy is not None else None,
        grievance_contact=names.member(p.grievance_membership_id) if p else None,
        version=p.version if p is not None else 0,
    )


def _training(facts: _Facts) -> TrainingStateOut:
    rules = cfg.rules().training
    latest = facts.latest_staff
    return TrainingStateOut(
        last_held_on=latest.held_on if latest else None,
        next_due=safety_cfg.add_months(latest.held_on, rules.every_months) if latest else None,
        sessions_last_year=sum(1 for s in facts.sessions if s.audience == "staff"),
        per_year=rules.per_year,
        every_months=rules.every_months,
    )


def overview(session: Session, ctx: UserContext) -> WellbeingOverviewOut:
    """The checklist with each duty's state and evidence, the school's records and the catalogue
    (``compliance.read``; FR-WEL-002, FR-WEL-003)."""
    rules = cfg.rules()
    facts = _facts(session)
    duties = _duties(session, ctx, facts)
    phones = {s.phone for s in facts.services if s.kind == "helpline" and s.phone}
    staff: list[ComplianceOwnerOut] = []
    policies: list[PolicyRefOut] = []
    if ctx.has(MANAGE):
        staff = sorted(
            (
                ComplianceOwnerOut(
                    membership_id=m.membership_id, display_name=m.display_name, active=True
                )
                for m in identity.active_members(session)
            ),
            key=lambda o: (o.display_name or "").casefold(),
        )
        policies = [_policy_ref(p) for p in safety_repo.policies(session, active_only=True)]
    return WellbeingOverviewOut(
        duties=duties,
        counts=_counts(duties),
        profile=_profile_out(session, ctx, facts),
        services=_services_out(session, ctx, facts.services),
        sessions=_sessions_out(session, ctx, repo.sessions(session, limit=50)),
        training=_training(facts),
        student_count=facts.student_count,
        student_threshold=rules.student_threshold,
        topics=[KeyLabelOut(value=k, label=v) for k, v in rules.topics.items()],
        service_kinds=[KeyLabelOut(value=k, label=v) for k, v in rules.service_kinds.items()],
        helplines=[
            HelplineSuggestionOut(
                code=h.key,
                name=h.name,
                phone=h.phone,
                verified=h.verified,
                source=h.source,
                added=h.phone in phones,
            )
            for h in rules.helplines
        ],
        policies=policies,
        staff=staff,
        verified=rules.verified,
        source=rules.source,
        today=facts.day,
    )


def summary(session: Session, ctx: UserContext) -> WellbeingSummaryOut:
    """Counts only, for the home card and the inspection packs (FR-WEL-022, FR-WEL-023)."""
    counts = _counts(_duties(session, ctx, _facts(session)))
    return WellbeingSummaryOut(
        met=counts.met + counts.due_soon,
        open=counts.not_met + counts.due_soon,
        applicable=counts.applicable,
    )


def open_count(session: Session, ctx: UserContext) -> int:
    """Duties not met or due soon (the compliance home card, FR-WEL-022)."""
    return summary(session, ctx).open


# --- profile (FR-WEL-006, FR-WEL-014) -----------------------------------------------------------


def update_profile(
    session: Session, ctx: UserContext, data: ProfileUpdate, *, expected_version: int
) -> WellbeingProfileOut:
    """Save whether the school is residential, its mental health policy and its grievance
    contact (``compliance.manage``, ``If-Match``; ``W/"0"`` before the first save). Errors: 412
    stale, 422 ``policy_not_found``, ``grievance_contact_not_active``."""
    errors = []
    if data.policy_id is not None:
        found = safety_repo.get_policy(session, data.policy_id)
        if found is None or found.status != safety_repo.ACTIVE:
            errors.append(_error("policy_id", "policy_not_found"))
    if data.grievance_membership_id is not None and not identity.is_active_member(
        session, data.grievance_membership_id
    ):
        errors.append(_error("grievance_membership_id", "grievance_contact_not_active"))
    if errors:
        raise ValidationFailed(errors)
    values = {
        "residential": data.residential,
        "policy_id": data.policy_id,
        "grievance_membership_id": data.grievance_membership_id,
        "updated_by": ctx.user_id,
    }
    row = repo.get_profile(session, lock=True)
    if row is None:
        if expected_version != 0:
            raise PreconditionFailed(STALE)
        row = repo.insert_profile(
            session, id=new_id(), tenant_id=cert_repo.current_tenant_id(session), **values
        )
    else:
        if row.version != expected_version:
            raise PreconditionFailed(STALE)
        updated = repo.update_profile(session, row, values, expected_version=expected_version)
        if updated is None:
            raise PreconditionFailed(STALE)
        row = updated
    _audit(
        session,
        "compliance.wellbeing.profile_updated",
        "wellbeing_profile",
        row.id,
        {
            "residential": row.residential,
            "policy_id": str(row.policy_id) if row.policy_id else None,
            "grievance_membership_id": (
                str(row.grievance_membership_id) if row.grievance_membership_id else None
            ),
            "version": row.version,
        },
    )
    return _profile_out(session, ctx, _facts(session))


# --- services (FR-WEL-007..FR-WEL-010) ----------------------------------------------------------


def _check_service(
    session: Session, kind: str, data: ServiceCreate | ServiceUpdate, day: dt.date
) -> None:
    errors = []
    if data.membership_id is not None:
        if kind != "in_house_counsellor":
            errors.append(_error("membership_id", "counsellor_member_not_allowed"))
        elif not identity.is_active_member(session, data.membership_id):
            errors.append(_error("membership_id", "counsellor_not_active"))
    if data.verified_on is not None and data.verified_on > day:
        errors.append(_error("verified_on", "date_in_future"))
    if kind not in {"in_house_counsellor", "other"} and data.phone is None:
        errors.append(_error("phone", "phone_required"))
    if contains_full_aadhaar(data.name):
        errors.append(_error("name", "aadhaar_full_number_rejected"))
    if errors:
        raise ValidationFailed(errors)


def _service_audit(session: Session, action: str, row: ServiceRow) -> None:
    _audit(
        session,
        action,
        "wellbeing_service",
        row.id,
        {
            "kind": row.kind,
            "display": row.display,
            "verified_on": row.verified_on.isoformat() if row.verified_on else None,
            "membership_id": str(row.membership_id) if row.membership_id else None,
            "status": row.status,
        },
    )


def add_service(session: Session, ctx: UserContext, data: ServiceCreate) -> WellbeingServiceOut:
    """Add a counsellor, service, hospital or helpline (``compliance.manage``; FR-WEL-007).
    Errors (422): ``counsellor_member_not_allowed``, ``counsellor_not_active``,
    ``date_in_future``, ``phone_required``, ``aadhaar_full_number_rejected``."""
    _check_service(session, data.kind, data, today(session))
    row = repo.insert_service(
        session,
        id=new_id(),
        tenant_id=cert_repo.current_tenant_id(session),
        kind=data.kind,
        name=data.name,
        phone=data.phone,
        membership_id=data.membership_id,
        verified_on=data.verified_on,
        display=data.display,
        created_by=ctx.user_id,
    )
    _service_audit(session, "compliance.wellbeing.service_added", row)
    (out,) = _services_out(session, ctx, [row])
    return out


def _load_service(session: Session, service_id: uuid.UUID, expected_version: int) -> ServiceRow:
    row = repo.get_service(session, service_id, lock=True)
    if row is None:
        raise NotFound("Service not found")
    if row.version != expected_version:
        raise PreconditionFailed(STALE)
    if row.status != repo.ACTIVE:
        raise Conflict("This service was removed.", code="service_removed")
    return row


def update_service(
    session: Session,
    ctx: UserContext,
    service_id: uuid.UUID,
    data: ServiceUpdate,
    *,
    expected_version: int,
) -> WellbeingServiceOut:
    """Correct a service (``compliance.manage``, ``If-Match``; FR-WEL-009). Errors: 404, 409
    ``service_removed``, 412 stale, 422 as when adding."""
    row = _load_service(session, service_id, expected_version)
    _check_service(session, row.kind, data, today(session))
    updated = repo.update_service(
        session,
        row,
        {
            "name": data.name,
            "phone": data.phone,
            "membership_id": data.membership_id,
            "verified_on": data.verified_on,
            "display": data.display,
        },
        expected_version=expected_version,
    )
    if updated is None:
        raise PreconditionFailed(STALE)
    _service_audit(session, "compliance.wellbeing.service_updated", updated)
    (out,) = _services_out(session, ctx, [updated])
    return out


def remove_service(
    session: Session, ctx: UserContext, service_id: uuid.UUID, *, expected_version: int
) -> WellbeingServiceOut:
    """Remove a service the school no longer uses (kept as ``removed``; referrals that name it
    keep their link; ``compliance.manage``, ``If-Match``). Errors: 404, 409 ``service_removed``,
    412 stale."""
    row = _load_service(session, service_id, expected_version)
    updated = repo.update_service(
        session,
        row,
        {"status": "removed", "removed_at": cert_repo.now(session), "removed_by": ctx.user_id},
        expected_version=expected_version,
    )
    if updated is None:
        raise PreconditionFailed(STALE)
    _service_audit(session, "compliance.wellbeing.service_removed", updated)
    (out,) = _services_out(session, ctx, [updated])
    return out


@dataclass(frozen=True, slots=True)
class ReferralService:
    """A service a referral may name (for ``app.wellbeing``; no personal data)."""

    id: uuid.UUID
    kind: str
    kind_label: str
    name: str
    active: bool


def referral_services(
    session: Session, ids: Iterable[uuid.UUID] | None = None
) -> dict[uuid.UUID, ReferralService]:
    """The school's services by id: every active one, plus the given ids even when removed
    (the referral register's picker and labels, ADR-0062). System read, school-level data."""
    labels = cfg.rules().service_kinds
    rows = {s.id: s for s in repo.services(session)}
    wanted = set(ids or ())
    rows.update(repo.services_by_id(session, wanted - set(rows)))
    return {
        r.id: ReferralService(
            id=r.id,
            kind=r.kind,
            kind_label=labels.get(r.kind, r.kind),
            name=r.name,
            active=r.status == repo.ACTIVE,
        )
        for r in rows.values()
    }


# --- sessions (FR-WEL-011..FR-WEL-015) ----------------------------------------------------------


def sessions(
    session: Session, ctx: UserContext, *, audience: str | None = None
) -> WellbeingSessionsOut:
    """The training and parent session log, newest first (at most 200; ``compliance.read``)."""
    return WellbeingSessionsOut(
        items=_sessions_out(session, ctx, repo.sessions(session, audience=audience))
    )


def record_session(session: Session, ctx: UserContext, data: SessionCreate) -> WellbeingSessionOut:
    """Log a staff training or parent session (``compliance.manage``; FR-WEL-011). Errors
    (422): ``unknown_topic``, ``topic_label_required``, ``topic_label_not_allowed``,
    ``held_in_future``, ``attendees_not_allowed``, ``parents_count_not_allowed``,
    ``attendee_not_active``, ``document_not_found``, ``aadhaar_full_number_rejected``."""
    rules = cfg.rules()
    day = today(session)
    errors = []
    if data.topic not in rules.topics:
        errors.append(_error("topic", "unknown_topic"))
    if data.topic == cfg.OTHER and (data.label is None or len(data.label) < 3):
        errors.append(_error("label", "topic_label_required"))
    if data.topic != cfg.OTHER and data.label is not None:
        errors.append(_error("label", "topic_label_not_allowed"))
    if data.held_on > day:
        errors.append(_error("held_on", "held_in_future"))
    if data.audience == "parents" and data.attendee_membership_ids:
        errors.append(_error("attendee_membership_ids", "attendees_not_allowed"))
    if data.audience == "staff" and data.parents_count is not None:
        errors.append(_error("parents_count", "parents_count_not_allowed"))
    for m in dict.fromkeys(data.attendee_membership_ids):
        if not identity.is_active_member(session, m):
            errors.append(_error("attendee_membership_ids", "attendee_not_active"))
            break
    for field in ("label", "trainer"):
        value = getattr(data, field)
        if value and contains_full_aadhaar(value):
            errors.append(_error(field, "aadhaar_full_number_rejected"))
    if data.document_id is not None and not (
        documents.is_visible(session, ctx, data.document_id)
        and documents.evidence_exists(session, data.document_id)
    ):
        errors.append(_error("document_id", "document_not_found"))
    if errors:
        raise ValidationFailed(errors)
    tenant_id = cert_repo.current_tenant_id(session)
    row = repo.insert_session(
        session,
        id=new_id(),
        tenant_id=tenant_id,
        audience=data.audience,
        held_on=data.held_on,
        topic=data.topic,
        label=data.label if data.topic == cfg.OTHER else None,
        trainer=data.trainer,
        mode=data.mode,
        parents_count=data.parents_count,
        document_id=data.document_id,
        recorded_by=ctx.user_id,
    )
    repo.insert_attendees(session, tenant_id, row.id, data.attendee_membership_ids)
    _audit(
        session,
        "compliance.wellbeing.session_recorded",
        "wellbeing_session",
        row.id,
        {
            "audience": row.audience,
            "topic": row.topic,
            "held_on": row.held_on.isoformat(),
            "attendees": len(set(data.attendee_membership_ids)),
            "parents_count": row.parents_count,
            "document_id": str(row.document_id) if row.document_id else None,
        },
    )
    (out,) = _sessions_out(session, ctx, [row])
    return out


def remove_session(
    session: Session, ctx: UserContext, session_id: uuid.UUID, *, expected_version: int
) -> WellbeingSessionOut:
    """Remove a session logged by mistake (kept as ``removed``; ``compliance.manage``,
    ``If-Match``). Errors: 404, 409 ``session_removed``, 412 stale."""
    row = repo.get_session(session, session_id, lock=True)
    if row is None:
        raise NotFound("Session not found")
    if row.version != expected_version:
        raise PreconditionFailed(STALE)
    if row.status != repo.RECORDED:
        raise Conflict("This session was already removed.", code="session_removed")
    updated = repo.update_session(
        session,
        row,
        {"status": "removed", "removed_at": cert_repo.now(session), "removed_by": ctx.user_id},
        expected_version=expected_version,
    )
    if updated is None:
        raise PreconditionFailed(STALE)
    _audit(
        session,
        "compliance.wellbeing.session_removed",
        "wellbeing_session",
        updated.id,
        {"audience": updated.audience, "held_on": updated.held_on.isoformat()},
    )
    (out,) = _sessions_out(session, ctx, [updated])
    return out


# --- confirmations (FR-WEL-016, FR-WEL-017) -----------------------------------------------------


def confirm(session: Session, ctx: UserContext, data: ConfirmationCreate) -> DutyStatusOut:
    """Confirm a duty SchoolOS cannot see (``compliance.manage``; append-only). Errors (422):
    ``unknown_duty``, ``confirmation_not_needed``, ``confirmed_in_future``,
    ``document_not_found``, ``aadhaar_full_number_rejected``."""
    day = today(session)
    facts = _facts(session)
    duty = cfg.rules().duties_for(residential=facts.residential).get(data.duty)
    errors = []
    if duty is None:
        errors.append(_error("duty", "unknown_duty"))
    elif duty.evidence not in cfg.CONFIRMED:
        errors.append(_error("duty", "confirmation_not_needed"))
    if data.confirmed_on > day:
        errors.append(_error("confirmed_on", "confirmed_in_future"))
    if data.note and contains_full_aadhaar(data.note):
        errors.append(_error("note", "aadhaar_full_number_rejected"))
    if data.document_id is not None and not (
        documents.is_visible(session, ctx, data.document_id)
        and documents.evidence_exists(session, data.document_id)
    ):
        errors.append(_error("document_id", "document_not_found"))
    if errors:
        raise ValidationFailed(errors)
    row = repo.insert_confirmation(
        session,
        id=new_id(),
        tenant_id=cert_repo.current_tenant_id(session),
        duty=data.duty,
        confirmed_on=data.confirmed_on,
        document_id=data.document_id,
        note=data.note,
        confirmed_by=ctx.user_id,
    )
    _audit(
        session,
        "compliance.wellbeing.confirmed",
        "wellbeing_confirmation",
        row.id,
        {
            "duty": row.duty,
            "confirmed_on": row.confirmed_on.isoformat(),
            "document_id": str(row.document_id) if row.document_id else None,
        },
    )
    (out,) = [d for d in _duties(session, ctx, _facts(session)) if d.duty == data.duty]
    return out


# --- print views (FR-WEL-018..FR-WEL-020) -------------------------------------------------------


def _school(session: Session) -> tuple[str, str]:
    tenant = tenancy.get_tenant(session)
    return tenant.name, tenant.settings.certificate_letterhead.address_en


def checklist_page(session: Session, ctx: UserContext) -> str:
    """The checklist as an A4 page for inspection: each duty, its state and evidence, the
    services, the training log (dates, topics and head counts; no names) and sign-offs."""
    view = overview(session, ctx)
    name, address = _school(session)
    _audit(
        session,
        "compliance.wellbeing.printed",
        "tenant",
        cert_repo.current_tenant_id(session),
        {"page": "checklist", "met": view.counts.met, "not_met": view.counts.not_met},
    )
    return page.checklist(page.ChecklistData(school_name=name, school_address=address, view=view))


def helplines_page(session: Session) -> str:
    """The helpline notice for notice boards (the helplines and services marked for it)."""
    rows = [s for s in repo.services(session) if s.display and s.phone]
    name, address = _school(session)
    return page.helplines(
        page.HelplineData(
            school_name=name,
            school_address=address,
            lines=[(s.name, s.phone or "") for s in rows],
        )
    )


def policy_template_page(session: Session, key: str = "mental_health") -> str:
    """The mental health policy template (``policies.yaml``; ``verified: false``)."""
    template = safety_cfg.policies().outlines.get(key)
    if template is None:  # pragma: no cover - the shipped file has it
        raise NotFound("Template not found")
    name, address = _school(session)
    labels = cfg.rules().service_kinds
    services = [(labels.get(s.kind, s.kind), s.name, s.phone) for s in repo.services(session)]
    return page.policy_template(
        page.TemplateData(
            school_name=name, school_address=address, template=template, services=services
        )
    )


# --- reminders (FR-WEL-013) ---------------------------------------------------------------------


def send_reminders(tenant_id: uuid.UUID, *, day: dt.date | None = None) -> int:
    """Daily, one school: an in-app reminder when the next staff training is due soon or
    overdue, to the holders of ``compliance.manage``. Only once a session was logged;
    idempotent per session and lead day. Returns 1 when reminded, else 0."""
    rules = cfg.rules().training
    with tenant_session(tenant_id) as session:
        on = day or today(session)
        row = repo.latest_staff_session(session, lock=True)
        if row is None:
            return 0
        due_on = safety_cfg.add_months(row.held_on, rules.every_months)
        due = due_reminder(
            due_on,
            on,
            lead_days=rules.reminders.lead_days,
            expired_every_days=rules.reminders.overdue_every_days,
            last_lead=row.last_reminded_lead,
            last_on=row.last_reminded_on,
        )
        if due is None:
            return 0
        notified = notifications.notify(
            session,
            tenant_id=tenant_id,
            recipients=MANAGERS,
            template_key=TEMPLATE,
            params={"days": due.days, "state": "overdue" if due.expired else "due"},
            resource_id=row.id,
            dedupe_key=f"{TEMPLATE}:{row.id}:{due.lead}:{on.isoformat()}",
        )
        repo.mark_session_reminded(session, row.id, due.lead, on)
        _audit(
            session,
            "compliance.wellbeing.training_reminded",
            "wellbeing_session",
            row.id,
            {"lead_day": due.lead, "notified": notified, "due_on": due_on.isoformat()},
            system=True,
        )
    log.info("compliance.wellbeing_reminders_sent", count=1)
    return 1


# --- access report (FR-WEL-029) -----------------------------------------------------------------


def subject_report(session: Session, subject: Subject) -> list[ReportSection]:
    """A staff member's own training attendance: date and topic ([] for other kinds). Wave F10
    (FR-STF-048): a staff register subject (kind ``staff``) sees the sessions of the login
    linked to their entry; a session without a login is recorded as a register training,
    which the register reports itself."""
    membership_id = staff_register.subject_login(session, subject)
    if membership_id is None:
        return []
    rows = repo.sessions_of_member(session, membership_id)
    if not rows:
        return []
    return [
        ReportSection(
            class_key=TRAINING_CLASS,
            title="Wellbeing training attended",
            columns=("Date", "Topic"),
            rows=tuple((fmt_date(r.held_on), _topic_label(r)) for r in rows),
        )
    ]


__all__ = [
    "MANAGE",
    "READ",
    "TEMPLATE",
    "TRAINING_CLASS",
    "ReferralService",
    "add_service",
    "checklist_page",
    "confirm",
    "helplines_page",
    "open_count",
    "overview",
    "policy_template_page",
    "record_session",
    "referral_services",
    "remove_service",
    "remove_session",
    "send_reminders",
    "sessions",
    "subject_report",
    "summary",
    "update_profile",
    "update_service",
]
