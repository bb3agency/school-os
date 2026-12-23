"""Staff register and staff safety register (FO-07, FC-04; ADR-0067; FR-STF-001..FR-STF-040;
docs/05 §16.12).

A register of the people who work at the school, including those who never sign in (drivers,
conductors, attendants, ayahs, cooks, security): designation, category, appointment type,
joining and leaving dates, the fields the UDISE+ teacher module asks for (``verified: false``),
an encrypted phone and an optional link to their SchoolOS login. Per person, police or character
verification, psychometric evaluation and previous-employer references (status and dates, never
the report's content) with re-verification reminders, and staff trainings (child protection,
POCSO awareness, first aid, fire safety, policy briefings and the wellbeing topics) with who
attended. Explicitly not payroll or HR: no salary, bank, provident fund, Aadhaar, caste or
religion.

- **Switch (FR-STF-001).** The school setting ``staff_register_enabled`` (off by default; the
  privacy review of ADR-0067 is the release gate). While off, every route answers 404
  ``module_hidden`` and the providers below report nothing.
- **Who (FR-STF-002).** ``staff.read`` sees the register and the training log (phone: last four
  digits); ``staff.manage`` adds and corrects people, sees one person's full phone (audited) and
  records trainings; ``staff.safety.read`` sees verification status (C3, every view audited);
  ``staff.safety.manage`` records it. School-wide only. Lead default: principal and office admin.
- **Audit (FR-STF-030).** Every write and every safety view in the same transaction: ids,
  codes, dates and counts, never names, phone numbers or issuers.
- **Elsewhere (FR-STF-031..FR-STF-034).** Counts only (:func:`staff_counts`) for the CBSE
  disclosure and inspection packs; staff wellbeing training (:func:`wellbeing_trainings_since`)
  for the Supreme Court guidelines checklist; policy briefings (:func:`policy_briefed_counts`)
  for the policy library. Never Ask, prints, messages, parent pages or insights.
- **Retention (FR-STF-035).** Verifications of a person who left are deleted
  ``verification_retention_years`` after the leaving date (legal holds respected); the register
  and the training log are school records.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, cast
from zoneinfo import ZoneInfo

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.audit import service as audit
from app.authz.context import UserContext
from app.core import holds
from app.core import purge as purging
from app.core.db import tenant_session
from app.core.errors import (
    Conflict,
    Forbidden,
    NotFound,
    PreconditionFailed,
    ValidationFailed,
)
from app.core.ids import new_id
from app.core.logging import get_context, get_logger
from app.core.records import RecordTable
from app.core.redaction import contains_full_aadhaar
from app.core.report_format import fmt_date, humanise
from app.core.subjects import ReportSection, Subject
from app.documents import service as documents
from app.identity import people
from app.identity import service as identity
from app.notifications import service as notifications
from app.staff import config as cfg
from app.staff import crypto
from app.staff import repository as repo
from app.staff.models import StaffMember, StaffTraining, StaffVerification
from app.staff.schemas import (
    StaffAttendanceWrite,
    StaffBriefOut,
    StaffCatalogueOut,
    StaffCounts,
    StaffCountsOut,
    StaffDocumentRefOut,
    StaffKeyLabelOut,
    StaffKindOut,
    StaffLoginChoiceOut,
    StaffLoginOut,
    StaffMemberWrite,
    StaffRecordOut,
    StaffRegisterOut,
    StaffSafetyCountsOut,
    StaffSafetyKindStateOut,
    StaffSafetyOut,
    StaffSafetyOverviewOut,
    StaffSafetyRowOut,
    StaffSafetyState,
    StaffTopicOut,
    StaffTrainingCreate,
    StaffTrainingDetailOut,
    StaffTrainingOut,
    StaffTrainingsOut,
    StaffVerificationCreate,
    StaffVerificationOut,
    StaffVerificationsOut,
    StaffVerificationWrite,
)
from app.students import rotation as key_rotation
from app.students.definitions import normalize_phone
from app.tenancy import service as tenancy

READ: Final = "staff.read"
MANAGE: Final = "staff.manage"
SAFETY_READ: Final = "staff.safety.read"
SAFETY_MANAGE: Final = "staff.safety.manage"
ALL_PERMISSIONS: Final = (READ, MANAGE, SAFETY_READ, SAFETY_MANAGE)
MODULE: Final = "staff"
SWITCH: Final = "staff_register_enabled"
PURGE_JOB: Final = "staff.purge_verifications"
REMIND_TEMPLATE: Final = "staff.verification_due"
CLASS_REGISTER: Final = "staff_register"
CLASS_SAFETY: Final = "staff_safety_records"
CLASS_TRAINING: Final = "staff_training_attendance"
MASK: Final = "••••"
IST: Final = ZoneInfo("Asia/Kolkata")
STALE: Final = "The record was changed by someone else. Reload it."
TRAINING_LIMIT: Final = 200
SAFETY_MANAGERS = notifications.PermissionSelector(SAFETY_MANAGE)
# Worst first: the state a person shows is the worst of their required checks.
_SEVERITY: Final[dict[str, int]] = {
    "adverse": 0,
    "lapsed": 1,
    "missing": 2,
    "pending": 3,
    "due_soon": 4,
    "clear": 5,
}

log = get_logger(__name__)

# A bad file stops the API at start-up.
cfg.rules()


class ModuleHidden(NotFound):
    code = "module_hidden"

    def __init__(self) -> None:
        super().__init__("The staff register is switched off for this school.")


def _request_id() -> str | None:
    value = get_context().get("request_id")
    return value if isinstance(value, str) else None


def _error(field: str, code: str) -> dict[str, str]:
    return {"field": field, "code": code, "message_key": f"errors.{code}"}


def _refuse(errors: list[dict[str, str]]) -> None:
    if errors:
        raise ValidationFailed(errors[:50])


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


def today_ist() -> dt.date:
    return dt.datetime.now(dt.UTC).astimezone(IST).date()


def enabled(session: Session) -> bool:
    """Whether the school switched the staff register on (``staff_register_enabled``)."""
    return tenancy.module_enabled(session, MODULE)


def _require_enabled(session: Session) -> None:
    if not enabled(session):
        raise ModuleHidden()


# --- shared helpers -----------------------------------------------------------------------------


def _working(row: StaffMember, day: dt.date) -> bool:
    return row.left_on is None or row.left_on > day


def _udise_missing(row: StaffMember) -> list[str]:
    """UDISE+ teacher-module fields still empty (teaching staff only; FR-STF-010)."""
    if row.category != "teaching":
        return []
    missing = []
    for field in cfg.rules().udise_fields:
        value = getattr(row, field)
        if value is None or (isinstance(value, list) and not value):
            missing.append(field)
    return missing


def _brief(row: StaffMember, day: dt.date) -> StaffBriefOut:
    return StaffBriefOut(
        id=row.id,
        full_name=row.full_name,
        designation=row.designation,
        category=cast(Any, row.category),
        working=_working(row, day),
    )


def _kind_state(v: StaffVerification | None, day: dt.date) -> StaffSafetyState:
    if v is None:
        return "missing"
    if v.result == "adverse":
        return "adverse"
    if v.result == "pending":
        return "pending"
    if v.valid_until is None:
        return "clear"
    left = (v.valid_until - day).days
    if left < 0:
        return "lapsed"
    return "due_soon" if left <= cfg.rules().due_soon_days else "clear"


def _latest(rows: Iterable[StaffVerification]) -> dict[tuple[uuid.UUID, str], StaffVerification]:
    """The newest verification per person and kind (``rows`` newest first)."""
    out: dict[tuple[uuid.UUID, str], StaffVerification] = {}
    for v in rows:
        out.setdefault((v.staff_id, v.kind), v)
    return out


def _decided(rows: Iterable[StaffVerification]) -> dict[tuple[uuid.UUID, str], StaffVerification]:
    """The newest verification with a result per person and kind: asking for a renewal does not
    replace what was last found (FR-DDA-167)."""
    return _latest(v for v in rows if v.result != "pending")


def _standing(
    rows: Sequence[StaffVerification], day: dt.date
) -> dict[tuple[uuid.UUID, str], StaffVerification]:
    """What a person's check stands on today: the newest, except that a check still waiting
    for its result does not take away a clear one that is valid (FR-DDA-167), nor hide an
    adverse one (FR-DDA-541)."""
    out = _latest(rows)
    for key, v in _decided(rows).items():
        if out[key].result == "pending" and _kind_state(v, day) in ("adverse", "clear", "due_soon"):
            out[key] = v
    return out


@dataclass(frozen=True, slots=True)
class _Safety:
    state: StaffSafetyState
    next_due: dt.date | None
    checks: list[StaffSafetyKindStateOut]


def _safety(
    row: StaffMember,
    latest: Mapping[tuple[uuid.UUID, str], StaffVerification],
    day: dt.date,
) -> _Safety:
    checks = []
    for kind in cfg.rules().required_kinds():
        v = latest.get((row.id, kind))
        checks.append(
            StaffSafetyKindStateOut(
                kind=cast(Any, kind),
                state=_kind_state(v, day),
                valid_until=v.valid_until if v is not None else None,
            )
        )
    state: StaffSafetyState = min(
        (c.state for c in checks), key=lambda s: _SEVERITY[s], default="clear"
    )
    dues = [c.valid_until for c in checks if c.valid_until is not None]
    return _Safety(state=state, next_due=min(dues) if dues else None, checks=checks)


def _catalogue() -> StaffCatalogueOut:
    r = cfg.rules()

    def pairs(values: Mapping[str, str]) -> list[StaffKeyLabelOut]:
        return [StaffKeyLabelOut(value=k, label=v) for k, v in values.items()]

    return StaffCatalogueOut(
        categories=pairs(r.categories),
        appointment_types=pairs(r.appointment_types),
        genders=pairs(r.genders),
        academic_qualifications=pairs(r.academic_qualifications),
        professional_qualifications=pairs(r.professional_qualifications),
        teaching_levels=pairs(r.teaching_levels),
        verification_kinds=_kinds(r.verification_kinds),
        training_topics=_topics(),
        verified=r.verified,
    )


def _kinds(kinds: Mapping[str, cfg.Kind]) -> list[StaffKindOut]:
    return [
        StaffKindOut(
            value=k, label=v.label, revalidate_months=v.revalidate_months, required=v.required
        )
        for k, v in kinds.items()
    ]


def _topics() -> list[StaffTopicOut]:
    return [
        StaffTopicOut(value=k, label=v.label, wellbeing=v.wellbeing)
        for k, v in cfg.rules().training_topics.items()
    ]


def _document_ref(
    session: Session, ctx: UserContext, document_id: uuid.UUID | None
) -> StaffDocumentRefOut | None:
    if document_id is None:
        return None
    title = (
        documents.get_document(session, ctx, document_id).title
        if documents.is_visible(session, ctx, document_id)
        else None
    )
    return StaffDocumentRefOut(id=document_id, title=title)


def _document_ok(session: Session, ctx: UserContext, document_id: uuid.UUID | None) -> bool:
    return document_id is None or (
        documents.is_visible(session, ctx, document_id)
        and documents.evidence_exists(session, document_id)
    )


# --- register (FR-STF-003..FR-STF-012) ----------------------------------------------------------


def _outs(
    session: Session,
    ctx: UserContext,
    rows: Sequence[StaffMember],
    *,
    reveal_phone: bool = False,
) -> list[StaffRecordOut]:
    day = today_ist()
    links = {r.membership_id for r in rows if r.membership_id is not None}
    names = identity.member_display_names(session, links) if links else {}
    active = {m for m in links if identity.is_active_member(session, m)}
    statuses = identity.member_statuses(session, links) if links - active else {}
    latest: Mapping[tuple[uuid.UUID, str], StaffVerification] = {}
    if ctx.has(SAFETY_READ):
        latest = _standing(repo.verifications(session, [r.id for r in rows]), day)
    out = []
    for r in rows:
        safety = None
        if ctx.has(SAFETY_READ):
            s = _safety(r, latest, day)
            safety = StaffSafetyOut(state=s.state, next_due=s.next_due)
        out.append(
            StaffRecordOut(
                id=r.id,
                full_name=r.full_name,
                designation=r.designation,
                category=cast(Any, r.category),
                appointment_type=cast(Any, r.appointment_type),
                gender=cast(Any, r.gender),
                date_of_birth=r.date_of_birth,
                joined_on=r.joined_on,
                left_on=r.left_on,
                working=_working(r, day),
                works_with_children=r.works_with_children,
                academic_qualification=r.academic_qualification,
                professional_qualification=r.professional_qualification,
                teaching_levels=list(r.teaching_levels or []),
                subjects=list(r.subjects or []),
                phone_last4=r.phone_last4,
                phone=(
                    crypto.decrypt_phone(session, r.phone_ciphertext, r.id)
                    if reveal_phone
                    else None
                ),
                login=(
                    StaffLoginOut(
                        membership_id=r.membership_id,
                        display_name=names.get(r.membership_id),
                        active=r.membership_id in active,
                        invited=statuses.get(r.membership_id) == "invited",
                    )
                    if r.membership_id is not None
                    else None
                ),
                udise_missing=_udise_missing(r),
                safety=safety,
                created_at=r.created_at,
                updated_at=r.updated_at,
                version=r.version,
            )
        )
    return out


def register(session: Session, ctx: UserContext) -> StaffRegisterOut:
    """The register, working people first, then by name (``staff.read``; FR-STF-003). At most
    ``list_limit`` people are listed; the counts and ``total`` count the whole register, so a
    cut list says so (FR-QA5-169)."""
    _require_enabled(session)
    day = today_ist()
    rows = repo.members(session, limit=cfg.rules().list_limit, today=day)
    items = _outs(session, ctx, rows)
    working_now, left = repo.member_counts(session, today=day)
    working_rows = repo.working_members(session, today=day)
    logins: list[StaffLoginChoiceOut] = []
    if ctx.has(MANAGE):
        linked = {r.membership_id for r in rows if r.membership_id is not None}
        logins = sorted(
            (
                StaffLoginChoiceOut(membership_id=m.membership_id, display_name=m.display_name)
                for m in identity.active_members(session)
                if m.membership_id not in linked
            ),
            key=lambda o: o.display_name.casefold(),
        )
    return StaffRegisterOut(
        items=items,
        total=working_now + left,
        counts=StaffCountsOut(
            working=working_now,
            left=left,
            teaching=sum(1 for r in working_rows if r.category == "teaching"),
            without_login=sum(1 for r in working_rows if r.membership_id is None),
            udise_incomplete=sum(1 for r in working_rows if _udise_missing(r)),
        ),
        catalogue=_catalogue(),
        logins=logins,
        can_manage=ctx.has(MANAGE),
        can_read_safety=ctx.has(SAFETY_READ),
        today=today_ist(),
    )


def _load_member(session: Session, staff_id: uuid.UUID, *, lock: bool = False) -> StaffMember:
    row = repo.get_member(session, staff_id, lock=lock)
    if row is None:
        raise NotFound("Person not found in the staff register")
    return row


def get_member(session: Session, ctx: UserContext, staff_id: uuid.UUID) -> StaffRecordOut:
    """One person (``staff.read``). Holders of ``staff.manage`` also see the full phone; that
    view is audited ``staff.contact_viewed`` (FR-STF-006). Another school's: 404."""
    _require_enabled(session)
    row = _load_member(session, staff_id)
    reveal = ctx.has(MANAGE) and row.phone_ciphertext is not None
    (out,) = _outs(session, ctx, [row], reveal_phone=reveal)
    if reveal:
        _audit(session, "staff.contact_viewed", "staff_member", row.id, {"fields": ["phone"]})
    return out


def _clean_phone(raw: str | None) -> str | None:
    if raw is None or not raw.strip():
        return None
    return normalize_phone(raw, field_name="phone")


def _check_member(  # noqa: PLR0912 - one check per field reads best
    session: Session, data: StaffMemberWrite, current: StaffMember | None = None
) -> None:
    rules = cfg.rules()
    day = today_ist()
    errors = []
    if data.left_on is not None and data.joined_on is not None and data.left_on < data.joined_on:
        errors.append(_error("left_on", "left_before_joining"))
    if data.date_of_birth is not None and not (
        dt.date(day.year - 100, 1, 1) <= data.date_of_birth <= dt.date(day.year - 14, 12, 31)
    ):
        errors.append(_error("date_of_birth", "date_of_birth_out_of_range"))
    if data.left_on is not None and data.left_on > day + dt.timedelta(days=366):
        errors.append(_error("left_on", "date_too_far_ahead"))
    if (
        data.academic_qualification is not None
        and data.academic_qualification not in rules.academic_qualifications
    ):
        errors.append(_error("academic_qualification", "unknown_code"))
    if (
        data.professional_qualification is not None
        and data.professional_qualification not in rules.professional_qualifications
    ):
        errors.append(_error("professional_qualification", "unknown_code"))
    if any(level not in rules.teaching_levels for level in data.teaching_levels):
        errors.append(_error("teaching_levels", "unknown_code"))
    for field in ("full_name", "designation"):
        if contains_full_aadhaar(getattr(data, field)):
            errors.append(_error(field, "aadhaar_full_number_rejected"))
    if any(contains_full_aadhaar(s) for s in data.subjects):
        errors.append(_error("subjects", "aadhaar_full_number_rejected"))
    if data.membership_id is not None and (
        current is None or current.membership_id != data.membership_id
    ):
        if not identity.is_active_member(session, data.membership_id):
            errors.append(_error("membership_id", "login_not_active"))
        else:
            other = repo.member_for_membership(session, data.membership_id)
            if other is not None and (current is None or other.id != current.id):
                errors.append(_error("membership_id", "login_already_linked"))
    _refuse(errors)


def _values(data: StaffMemberWrite) -> dict[str, Any]:
    return {
        "full_name": data.full_name,
        "designation": data.designation,
        "category": data.category,
        "appointment_type": data.appointment_type,
        "gender": data.gender,
        "date_of_birth": data.date_of_birth,
        "joined_on": data.joined_on,
        "left_on": data.left_on,
        "works_with_children": data.works_with_children,
        "academic_qualification": data.academic_qualification,
        "professional_qualification": data.professional_qualification,
        "teaching_levels": list(dict.fromkeys(data.teaching_levels)),
        "subjects": list(data.subjects),
        "membership_id": data.membership_id,
    }


def add_member(session: Session, ctx: UserContext, data: StaffMemberWrite) -> StaffRecordOut:
    """Add a person, with or without a login (``staff.manage``; FR-STF-004). Errors (422):
    ``invalid_phone``, ``left_before_joining``, ``date_of_birth_out_of_range``,
    ``date_too_far_ahead``, ``unknown_code``, ``login_not_active``, ``login_already_linked``,
    ``aadhaar_full_number_rejected``. Audited ``staff.member.added``."""
    _require_enabled(session)
    phone = _clean_phone(data.phone)
    _check_member(session, data)
    staff_id = new_id()
    blob, version, last4 = crypto.encrypt_phone(session, phone, staff_id)
    row = repo.insert_member(
        session,
        id=staff_id,
        tenant_id=repo.current_tenant_id(session),
        **_values(data),
        phone_ciphertext=blob,
        phone_last4=last4,
        key_version=version,
        created_by=ctx.user_id,
        updated_by=ctx.user_id,
    )
    _audit(
        session,
        "staff.member.added",
        "staff_member",
        row.id,
        {
            "category": row.category,
            "works_with_children": row.works_with_children,
            "fields": sorted(
                k
                for k, v in {**_values(data), "phone": phone}.items()
                if v not in (None, [], False) and k != "membership_id"
            ),
            "membership_id": str(row.membership_id) if row.membership_id else None,
        },
    )
    (out,) = _outs(session, ctx, [row])
    return out


def update_member(
    session: Session,
    ctx: UserContext,
    staff_id: uuid.UUID,
    data: StaffMemberWrite,
    *,
    expected_version: int,
) -> StaffRecordOut:
    """Correct a person (every field; ``If-Match``; FR-STF-005). An omitted ``phone`` keeps the
    stored number, ``null`` removes it. Errors: 404, 412 stale, 422 as when adding. Audited
    ``staff.member.updated`` with the changed field names (and ``staff.member.left`` when a
    leaving date is set)."""
    _require_enabled(session)
    row = _load_member(session, staff_id, lock=True)
    if row.version != expected_version:
        raise PreconditionFailed(STALE)
    phone_given = "phone" in data.model_fields_set
    phone = _clean_phone(data.phone) if phone_given else None
    _check_member(session, data, current=row)
    values = _values(data)
    changed = sorted(k for k, v in values.items() if getattr(row, k) != v)
    if phone_given:
        old = crypto.decrypt_phone(session, row.phone_ciphertext, row.id)
        if old != phone:
            blob, version, last4 = crypto.encrypt_phone(session, phone, row.id)
            values.update(phone_ciphertext=blob, key_version=version, phone_last4=last4)
            changed.append("phone")
    values["updated_by"] = ctx.user_id
    left_now = row.left_on is None and data.left_on is not None
    updated = repo.update_member(session, row, values, expected_version=expected_version)
    if updated is None:
        raise PreconditionFailed(STALE)
    _audit(session, "staff.member.updated", "staff_member", updated.id, {"fields": changed})
    if left_now and updated.left_on is not None:
        _audit(
            session,
            "staff.member.left",
            "staff_member",
            updated.id,
            {"left_on": updated.left_on.isoformat()},
        )
    (out,) = _outs(session, ctx, [updated])
    return out


def link_sign_in(
    session: Session, ctx: UserContext, staff_id: uuid.UUID, membership_id: uuid.UUID
) -> None:
    """``people.STAFF_LINKS`` (FR-ACC-065): a sign-in was just made for this person of the register,
    in the same transaction. Needs ``staff.manage`` school-wide. 404 another school's or
    ``module_hidden``; 409 ``login_already_linked`` (they have a sign-in) or ``staff_left``. Audited
    ``staff.member.updated``."""
    if not ctx.has_school_wide(MANAGE):
        raise Forbidden()
    _require_enabled(session)
    row = _load_member(session, staff_id, lock=True)
    if row.membership_id is not None:
        raise Conflict(
            "This person of the staff register already has a sign-in.", code="login_already_linked"
        )
    if not _working(row, today_ist()):
        raise Conflict("This person has left the school.", code="staff_left")
    values = {"membership_id": membership_id, "updated_by": ctx.user_id}
    if repo.update_member(session, row, values, expected_version=row.version) is None:
        raise PreconditionFailed(STALE)  # pragma: no cover - the row is locked
    _audit(session, "staff.member.updated", "staff_member", staff_id, {"fields": ["membership_id"]})


if link_sign_in not in people.STAFF_LINKS:
    people.STAFF_LINKS.append(link_sign_in)


# --- verifications (FR-STF-013..FR-STF-020) -----------------------------------------------------


def _verification_outs(
    session: Session, ctx: UserContext, rows: Sequence[StaffVerification]
) -> list[StaffVerificationOut]:
    day = today_ist()
    kinds = cfg.rules().verification_kinds
    latest = _standing(rows, day)  # as the register reads them (FR-DDA-253)
    out = []
    for v in rows:
        current = latest.get((v.staff_id, v.kind)) is v
        state = _kind_state(v, day)
        if not current and state in ("clear", "due_soon"):
            state = "clear"
        out.append(
            StaffVerificationOut(
                id=v.id,
                staff_id=v.staff_id,
                kind=cast(Any, v.kind),
                kind_label=kinds[v.kind].label,
                requested_on=v.requested_on,
                received_on=v.received_on,
                issuer=v.issuer,
                result=cast(Any, v.result),
                valid_until=v.valid_until,
                state=state,
                document=_document_ref(session, ctx, v.document_id),
                created_at=v.created_at,
                updated_at=v.updated_at,
                version=v.version,
            )
        )
    return out


def _safety_viewed(session: Session, resource_id: uuid.UUID, view: str, count: int) -> None:
    """FR-STF-016: every view of verification status is audited (ids and counts only)."""
    _audit(
        session,
        "staff.safety.viewed",
        "staff_member" if view == "person" else "staff_register",
        resource_id,
        {"view": view, "count": count},
    )


def verifications(session: Session, ctx: UserContext, staff_id: uuid.UUID) -> StaffVerificationsOut:
    """One person's verifications, newest first (``staff.safety.read``). Audited."""
    _require_enabled(session)
    row = _load_member(session, staff_id)
    rows = repo.verifications(session, [row.id])
    _safety_viewed(session, row.id, "person", len(rows))
    return StaffVerificationsOut(
        staff=_brief(row, today_ist()),
        items=_verification_outs(session, ctx, rows),
        can_manage=ctx.has(SAFETY_MANAGE),
    )


def _check_verification(session: Session, ctx: UserContext, data: StaffVerificationWrite) -> None:
    day = today_ist()
    errors = []
    if data.result != "pending" and data.received_on is None:
        errors.append(_error("received_on", "received_on_required"))
    for field in ("requested_on", "received_on"):
        value = getattr(data, field)
        if value is not None and value > day:
            errors.append(_error(field, "date_in_future"))
    if (
        data.requested_on is not None
        and data.received_on is not None
        and data.received_on < data.requested_on
    ):
        errors.append(_error("received_on", "received_before_requested"))
    if (
        data.valid_until is not None
        and data.received_on is not None
        and data.valid_until < data.received_on
    ):
        errors.append(_error("valid_until", "valid_until_before_received"))
    if data.issuer is not None:
        if len(data.issuer) < 2:
            errors.append(_error("issuer", "issuer_too_short"))
        if contains_full_aadhaar(data.issuer):
            errors.append(_error("issuer", "aadhaar_full_number_rejected"))
    if not _document_ok(session, ctx, data.document_id):
        errors.append(_error("document_id", "document_not_found"))
    _refuse(errors)


def _valid_until(kind: str, data: StaffVerificationWrite) -> dt.date | None:
    """The given date, else for a clear result the default re-verification period."""
    if data.valid_until is not None:
        return data.valid_until
    months = cfg.rules().verification_kinds[kind].revalidate_months
    if data.result == "clear" and data.received_on is not None and months is not None:
        return cfg.add_months(data.received_on, months)
    return None


def _verification_audit(session: Session, action: str, v: StaffVerification) -> None:
    _audit(
        session,
        action,
        "staff_verification",
        v.id,
        {
            "staff_id": str(v.staff_id),
            "kind": v.kind,
            "result": v.result,
            "valid_until": v.valid_until.isoformat() if v.valid_until else None,
            "has_document": v.document_id is not None,
        },
    )


def record_verification(
    session: Session, ctx: UserContext, staff_id: uuid.UUID, data: StaffVerificationCreate
) -> StaffVerificationOut:
    """Record a verification of one person (``staff.safety.manage``; FR-STF-013). Errors (422):
    ``received_on_required``, ``date_in_future``, ``received_before_requested``,
    ``valid_until_before_received``, ``issuer_too_short``, ``document_not_found``,
    ``aadhaar_full_number_rejected``. Audited ``staff.verification.recorded``."""
    _require_enabled(session)
    row = _load_member(session, staff_id)
    _check_verification(session, ctx, data)
    v = repo.insert_verification(
        session,
        id=new_id(),
        tenant_id=repo.current_tenant_id(session),
        staff_id=row.id,
        kind=data.kind,
        requested_on=data.requested_on,
        received_on=data.received_on,
        issuer=data.issuer,
        result=data.result,
        valid_until=_valid_until(data.kind, data),
        document_id=data.document_id,
        recorded_by=ctx.user_id,
        updated_by=ctx.user_id,
    )
    _verification_audit(session, "staff.verification.recorded", v)
    (out,) = _verification_outs(session, ctx, [v])
    return out


def update_verification(
    session: Session,
    ctx: UserContext,
    verification_id: uuid.UUID,
    data: StaffVerificationWrite,
    *,
    expected_version: int,
) -> StaffVerificationOut:
    """Correct a verification or record its result (every field; ``If-Match``; FR-STF-014).
    A new re-verification date restarts the reminders. Errors: 404, 412, 422 as when recording.
    Audited ``staff.verification.updated``."""
    _require_enabled(session)
    v = repo.get_verification(session, verification_id, lock=True)
    if v is None:
        raise NotFound("Verification not found")
    if v.version != expected_version:
        raise PreconditionFailed(STALE)
    _check_verification(session, ctx, data)
    until = _valid_until(v.kind, data)
    values: dict[str, Any] = {
        "requested_on": data.requested_on,
        "received_on": data.received_on,
        "issuer": data.issuer,
        "result": data.result,
        "valid_until": until,
        "document_id": data.document_id,
        "updated_by": ctx.user_id,
    }
    if until != v.valid_until:
        values.update(last_reminded_lead=None, last_reminded_on=None)
    updated = repo.update_verification(session, v, values, expected_version=expected_version)
    if updated is None:
        raise PreconditionFailed(STALE)
    _verification_audit(session, "staff.verification.updated", updated)
    (out,) = _verification_outs(session, ctx, [updated])
    return out


def safety_overview(session: Session, ctx: UserContext) -> StaffSafetyOverviewOut:
    """Every working person's required checks, the worst first (``staff.safety.read``;
    FR-STF-017): who works with children without a current clear result. Audited."""
    _require_enabled(session)
    day = today_ist()
    rules = cfg.rules()
    rows = repo.working_members(session, today=day)
    latest = _standing(repo.verifications(session, [r.id for r in rows]), day)
    items = []
    for r in rows:
        s = _safety(r, latest, day)
        items.append(
            StaffSafetyRowOut(
                staff=_brief(r, day),
                works_with_children=r.works_with_children,
                state=s.state,
                checks=s.checks,
            )
        )
    items.sort(key=lambda i: (_SEVERITY[i.state], not i.works_with_children))
    states = [c.state for i in items for c in i.checks]
    with_children = [i for i in items if i.works_with_children]
    _safety_viewed(session, repo.current_tenant_id(session), "overview", len(items))
    return StaffSafetyOverviewOut(
        items=items,
        counts=StaffSafetyCountsOut(
            working_with_children=len(with_children),
            without_clear_checks=sum(
                1 for i in with_children if i.state not in ("clear", "due_soon")
            ),
            due_soon=states.count("due_soon"),
            lapsed=states.count("lapsed"),
            pending=states.count("pending"),
            adverse=states.count("adverse"),
        ),
        required_kinds=_kinds({k: v for k, v in rules.verification_kinds.items() if v.required}),
        due_soon_days=rules.due_soon_days,
        can_manage=ctx.has(SAFETY_MANAGE),
        today=day,
    )


# --- trainings (FR-STF-021..FR-STF-027) ---------------------------------------------------------


def _training_outs(
    session: Session, ctx: UserContext, rows: Sequence[StaffTraining]
) -> list[StaffTrainingOut]:
    topics = cfg.rules().training_topics
    counts = repo.attendees(session, [r.id for r in rows])
    out = []
    for r in rows:
        topic = topics.get(r.topic)
        out.append(
            StaffTrainingOut(
                id=r.id,
                held_on=r.held_on,
                topic=r.topic,
                topic_label=topic.label if topic is not None else humanise(r.topic),
                label=r.label,
                provider=r.provider,
                policy_id=r.policy_id,
                document=_document_ref(session, ctx, r.document_id),
                attendees=len(counts.get(r.id, [])),
                counts_for_wellbeing=topic is not None and topic.wellbeing,
                status=cast(Any, r.status),
                created_at=r.created_at,
                updated_at=r.updated_at,
                version=r.version,
            )
        )
    return out


def trainings(session: Session, ctx: UserContext) -> StaffTrainingsOut:
    """The training log, newest first (at most 200; ``staff.read``; FR-STF-021)."""
    _require_enabled(session)
    rows = repo.trainings(session, limit=TRAINING_LIMIT)
    return StaffTrainingsOut(
        items=_training_outs(session, ctx, rows), topics=_topics(), can_manage=ctx.has(MANAGE)
    )


def _load_training(
    session: Session, training_id: uuid.UUID, *, lock: bool = False
) -> StaffTraining:
    row = repo.get_training(session, training_id, lock=lock)
    if row is None:
        raise NotFound("Training not found")
    return row


def _detail(session: Session, ctx: UserContext, row: StaffTraining) -> StaffTrainingDetailOut:
    (base,) = _training_outs(session, ctx, [row])
    ids = repo.attendees(session, [row.id]).get(row.id, [])
    people = repo.members_by_ids(session, ids)
    day = today_ist()
    attendees = sorted(
        (_brief(people[i], day) for i in ids if i in people),
        key=lambda b: b.full_name.casefold(),
    )
    return StaffTrainingDetailOut(**base.model_dump(), attendee_list=attendees)


def get_training(
    session: Session, ctx: UserContext, training_id: uuid.UUID
) -> StaffTrainingDetailOut:
    """One training with who attended (``staff.read``). Another school's: 404."""
    _require_enabled(session)
    return _detail(session, ctx, _load_training(session, training_id))


def _check_attendees(session: Session, staff_ids: Sequence[uuid.UUID]) -> list[dict[str, str]]:
    found = repo.members_by_ids(session, set(staff_ids))
    if any(s not in found for s in staff_ids):
        return [_error("staff_ids", "staff_not_found")]
    return []


def record_training(
    session: Session, ctx: UserContext, data: StaffTrainingCreate
) -> StaffTrainingDetailOut:
    """Log a training with who attended (``staff.manage``; FR-STF-022). Errors (422):
    ``unknown_topic``, ``topic_label_required``, ``topic_label_not_allowed``,
    ``policy_required``, ``policy_not_allowed``, ``policy_not_found``, ``held_in_future``,
    ``staff_not_found``, ``document_not_found``, ``aadhaar_full_number_rejected``. Audited
    ``staff.training.recorded``."""
    _require_enabled(session)
    rules = cfg.rules()
    errors = []
    if data.topic not in rules.training_topics:
        errors.append(_error("topic", "unknown_topic"))
    if data.topic == "other" and data.label is None:
        errors.append(_error("label", "topic_label_required"))
    if data.topic != "other" and data.label is not None:
        errors.append(_error("label", "topic_label_not_allowed"))
    if data.label is not None and len(data.label) < 3:
        errors.append(_error("label", "topic_label_required"))
    if data.topic == "policy_briefing" and data.policy_id is None:
        errors.append(_error("policy_id", "policy_required"))
    if data.topic != "policy_briefing" and data.policy_id is not None:
        errors.append(_error("policy_id", "policy_not_allowed"))
    if data.held_on > today_ist():
        errors.append(_error("held_on", "held_in_future"))
    for field in ("label", "provider"):
        value = getattr(data, field)
        if value and contains_full_aadhaar(value):
            errors.append(_error(field, "aadhaar_full_number_rejected"))
    if not _document_ok(session, ctx, data.document_id):
        errors.append(_error("document_id", "document_not_found"))
    errors += _check_attendees(session, data.staff_ids)
    _refuse(errors)
    tenant_id = repo.current_tenant_id(session)
    nested = session.begin_nested()
    try:
        row = repo.insert_training(
            session,
            id=new_id(),
            tenant_id=tenant_id,
            held_on=data.held_on,
            topic=data.topic,
            label=data.label,
            provider=data.provider,
            policy_id=data.policy_id,
            document_id=data.document_id,
            recorded_by=ctx.user_id,
        )
        nested.commit()
    except IntegrityError:
        # The only foreign key a caller chooses without a check above: the library policy
        # (its owner is app.compliance, which reads this module, so no import back).
        nested.rollback()
        raise ValidationFailed([_error("policy_id", "policy_not_found")]) from None
    added, _ = repo.set_attendees(session, tenant_id, row.id, data.staff_ids)
    _audit(
        session,
        "staff.training.recorded",
        "staff_training",
        row.id,
        {
            "topic": row.topic,
            "held_on": row.held_on.isoformat(),
            "attendees": added,
            "policy_id": str(row.policy_id) if row.policy_id else None,
        },
    )
    return _detail(session, ctx, row)


def set_attendance(
    session: Session,
    ctx: UserContext,
    training_id: uuid.UUID,
    data: StaffAttendanceWrite,
    *,
    expected_version: int,
) -> StaffTrainingDetailOut:
    """Replace who attended (ticks; ``staff.manage``; ``If-Match``; FR-STF-023). Errors: 404,
    409 ``training_removed``, 412, 422 ``staff_not_found``. Audited
    ``staff.training.attendance_set``."""
    _require_enabled(session)
    row = _load_training(session, training_id, lock=True)
    if row.version != expected_version:
        raise PreconditionFailed(STALE)
    if row.status == repo.REMOVED:
        raise Conflict("This training was removed.", code="training_removed")
    _refuse(_check_attendees(session, data.staff_ids))
    added, removed = repo.set_attendees(
        session, repo.current_tenant_id(session), row.id, data.staff_ids
    )
    if not repo.touch_training(session, row, expected_version=expected_version):
        raise PreconditionFailed(STALE)
    _audit(
        session,
        "staff.training.attendance_set",
        "staff_training",
        row.id,
        {"added": added, "removed": removed, "attendees": len(set(data.staff_ids))},
    )
    return _detail(session, ctx, _load_training(session, training_id))


def remove_training(
    session: Session, ctx: UserContext, training_id: uuid.UUID, *, expected_version: int
) -> StaffTrainingDetailOut:
    """Remove a training logged by mistake (kept as ``removed``, no longer counted;
    ``If-Match``; FR-STF-024). Errors: 404, 409 ``training_removed``, 412."""
    _require_enabled(session)
    row = _load_training(session, training_id, lock=True)
    if row.version != expected_version:
        raise PreconditionFailed(STALE)
    if row.status == repo.REMOVED:
        raise Conflict("This training was removed.", code="training_removed")
    updated = repo.update_training(
        session,
        row,
        {
            "status": repo.REMOVED,
            "removed_by": ctx.user_id,
            "removed_at": dt.datetime.now(dt.UTC),
        },
        expected_version=expected_version,
    )
    if updated is None:
        raise PreconditionFailed(STALE)
    _audit(
        session,
        "staff.training.removed",
        "staff_training",
        updated.id,
        {"topic": updated.topic, "held_on": updated.held_on.isoformat()},
    )
    return _detail(session, ctx, updated)


# --- providers for other modules (FR-STF-031..FR-STF-034) ---------------------------------------


@dataclass(frozen=True, slots=True)
class TrainingFact:
    """A recorded staff training: date and topic only (no names)."""

    held_on: dt.date
    topic: str


def wellbeing_trainings_since(session: Session, since: dt.date) -> list[TrainingFact]:
    """Recorded register trainings on a wellbeing topic held on or after ``since``, newest
    first (the Supreme Court guidelines checklist, FR-STF-032). ``[]`` while the register is
    off. School-level facts only."""
    if not enabled(session):
        return []
    topics = cfg.rules().wellbeing_topics()
    return [
        TrainingFact(held_on=r.held_on, topic=r.topic)
        for r in repo.trainings(session, since=since, recorded_only=True, limit=500)
        if r.topic in topics
    ]


def policy_briefed_counts(
    session: Session, since_by_policy: Mapping[uuid.UUID, dt.date]
) -> dict[uuid.UUID, int]:
    """Policy -> how many people of the register without a login, still working, attended a
    recorded briefing on it on or after the given day (the policy library's paper
    acknowledgement, FR-STF-033). Zero while the register is off. Counts only."""
    if not since_by_policy or not enabled(session):
        return dict.fromkeys(since_by_policy, 0)
    return {
        policy_id: repo.briefed_without_login(session, policy_id, since)
        for policy_id, since in since_by_policy.items()
    }


def category_labels() -> dict[str, str]:
    """The register's categories in their order with their English labels (``config.yaml``),
    for counts shown elsewhere (the CBSE disclosure's staff by category, FR-DISC-024)."""
    return dict(cfg.rules().categories)


def staff_counts(session: Session) -> StaffCounts:
    """Counts only (never names) of the people working at the school now, for the CBSE
    disclosure's teacher counts and inspection packs (FR-STF-031). ``enabled`` is false and
    every count zero while the register is off."""
    if not enabled(session):
        return StaffCounts(
            enabled=False,
            working=0,
            by_category={},
            teaching_by_professional_qualification={},
            teaching_by_academic_qualification={},
            working_with_children=0,
            without_clear_checks=0,
        )
    day = today_ist()
    rows = repo.working_members(session, today=day)
    latest = _standing(repo.verifications(session, [r.id for r in rows]), day)
    by_category: dict[str, int] = {}
    professional: dict[str, int] = {}
    academic: dict[str, int] = {}
    for r in rows:
        by_category[r.category] = by_category.get(r.category, 0) + 1
        if r.category == "teaching":
            p = r.professional_qualification or "not_recorded"
            a = r.academic_qualification or "not_recorded"
            professional[p] = professional.get(p, 0) + 1
            academic[a] = academic.get(a, 0) + 1
    children = [r for r in rows if r.works_with_children]
    return StaffCounts(
        enabled=True,
        working=len(rows),
        by_category=by_category,
        teaching_by_professional_qualification=professional,
        teaching_by_academic_qualification=academic,
        working_with_children=len(children),
        without_clear_checks=sum(
            1 for r in children if _safety(r, latest, day).state not in ("clear", "due_soon")
        ),
    )


# --- reminders (FR-STF-018) ---------------------------------------------------------------------


def send_reminders(tenant_id: uuid.UUID, *, day: dt.date | None = None) -> int:
    """Daily, one school: an in-app reminder to the holders of ``staff.safety.manage`` when a
    person's current clear verification is due for re-verification soon or has lapsed (lead
    days, then every ``overdue_every_days``). Idempotent per verification and lead day. Nothing
    while the register is off or for people who left. Returns how many were reminded."""
    rules = cfg.rules()
    sent = 0
    with tenant_session(tenant_id) as session:
        if not enabled(session):
            return 0
        on = day or today_ist()
        rows = repo.dated_verifications(session, lock=True)
        people = repo.members_by_ids(session, {v.staff_id for v in rows})
        latest = _decided(repo.verifications(session, list(people)))
        for v in rows:
            person = people.get(v.staff_id)
            if (
                person is None
                or not _working(person, on)
                or v.result != "clear"
                or latest.get((v.staff_id, v.kind)) is not v
            ):
                continue
            due = cfg.due_reminder(
                v.valid_until,
                on,
                lead_days=rules.reminders.lead_days,
                expired_every_days=rules.reminders.overdue_every_days,
                last_lead=v.last_reminded_lead,
                last_on=v.last_reminded_on,
            )
            if due is None:
                continue
            notified = notifications.notify(
                session,
                tenant_id=tenant_id,
                recipients=SAFETY_MANAGERS,
                template_key=REMIND_TEMPLATE,
                params={
                    "days": due.days,
                    "state": "lapsed" if due.expired else "due",
                    "kind": v.kind,
                },
                resource_id=v.staff_id,
                dedupe_key=f"{REMIND_TEMPLATE}:{v.id}:{due.lead}:{on.isoformat()}",
            )
            repo.mark_reminded(session, v.id, due.lead, on)
            _audit(
                session,
                "staff.verification.reminded",
                "staff_verification",
                v.id,
                {"lead_day": due.lead, "notified": notified, "kind": v.kind},
                system=True,
            )
            sent += 1
    if sent:
        log.info("staff.reminders_sent", count=sent)
    return sent


# --- retention (FR-STF-035) ---------------------------------------------------------------------


def purge_verifications(session: Session, *, today: dt.date | None = None) -> int:
    """Daily, one school: delete the verification records of people who left more than
    ``verification_retention_years`` ago (a legal hold on the class keeps them; ADR-0059)."""
    day = today or today_ist()
    years = cfg.rules().verification_retention_years
    try:
        cutoff = day.replace(year=day.year - years)
    except ValueError:  # 29 February
        cutoff = day.replace(year=day.year - years, day=28)
    staff_ids = repo.left_before(session, cutoff)
    if not staff_ids:
        return 0
    if holds.check(
        session, job="staff.purge_verifications", record_class="staff_safety_records"
    ).whole_class:
        return 0
    deleted = repo.delete_verifications_of(session, staff_ids)
    if deleted:
        _audit(
            session,
            "staff.retention_purged",
            "tenant",
            repo.current_tenant_id(session),
            {"verifications": deleted, "people": len(staff_ids)},
            system=True,
        )
    return deleted


# --- access report (FR-STF-036) -----------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class StaffSubject:
    """A person in the staff register as a data principal (wave F9, FR-STF-041): the entry's
    id, the name to show on the request and the login linked to it, if any."""

    id: uuid.UUID
    full_name: str
    membership_id: uuid.UUID | None


def subject_entry(session: Session, staff_id: uuid.UUID) -> StaffSubject | None:
    """The register entry a privacy request is about (FR-STF-041), whether or not the register
    is switched on now: the person's data is held either way. ``None`` when unknown."""
    row = repo.get_member(session, staff_id)
    if row is None:
        return None
    return StaffSubject(id=row.id, full_name=row.full_name, membership_id=row.membership_id)


def subject_login(session: Session, subject: Subject) -> uuid.UUID | None:
    """The login a privacy subject's staff data is filed under (FR-STF-044, FR-STF-047..049):
    a ``member`` subject's own membership, a ``staff`` subject's login linked to the register
    entry (``None`` when the entry has none or is gone), ``None`` for other kinds. Contributors
    holding staff data by login (committees, policy acknowledgements, wellbeing training) use
    it, so a person without a login never matches anyone's rows."""
    if subject.kind == "member":
        return subject.id
    if subject.kind != "staff":
        return None
    entry = subject_entry(session, subject.id)
    return entry.membership_id if entry is not None else None


def subject_names(session: Session, staff_ids: Collection[uuid.UUID]) -> dict[uuid.UUID, str]:
    """Names of register entries, for the privacy requests list (FR-STF-042)."""
    out: dict[uuid.UUID, str] = {}
    for staff_id in set(staff_ids):
        found = subject_entry(session, staff_id)
        if found is not None:
            out[staff_id] = found.full_name
    return out


def subject_report(session: Session, subject: Subject) -> list[ReportSection]:
    """A staff member's own register entry, verification status and trainings attended: the
    entry linked to their login (kind ``member``) or the entry itself (kind ``staff``, wave F9
    FR-STF-043: also people without a login); [] for other kinds. The phone shows its last four
    digits."""
    if subject.kind == "member":
        row = repo.member_for_membership(session, subject.id)
    elif subject.kind == "staff":
        row = repo.get_member(session, subject.id)
    else:
        return []
    if row is None:
        return []
    rules = cfg.rules()
    sections = [
        ReportSection(
            class_key=CLASS_REGISTER,
            title="Staff register entry",
            columns=("Field", "Value"),
            rows=(
                ("Name", row.full_name),
                ("Designation", row.designation),
                ("Category", rules.categories.get(row.category, row.category)),
                (
                    "Appointment",
                    rules.appointment_types.get(row.appointment_type, "-")
                    if row.appointment_type
                    else "-",
                ),
                ("Date of birth", fmt_date(row.date_of_birth)),
                ("Joined on", fmt_date(row.joined_on)),
                ("Left on", fmt_date(row.left_on)),
                (
                    "Academic qualification",
                    rules.academic_qualifications.get(row.academic_qualification, "-")
                    if row.academic_qualification
                    else "-",
                ),
                (
                    "Professional qualification",
                    rules.professional_qualifications.get(row.professional_qualification, "-")
                    if row.professional_qualification
                    else "-",
                ),
                ("Subjects", ", ".join(row.subjects or []) or "-"),
                ("Phone", f"ends in {row.phone_last4}" if row.phone_last4 else "-"),
            ),
        )
    ]
    checks = repo.verifications(session, [row.id])
    if checks:
        sections.append(
            ReportSection(
                class_key=CLASS_SAFETY,
                title="Staff verifications",
                columns=("Kind", "Requested on", "Received on", "Result", "Re-verify by"),
                rows=tuple(
                    (
                        rules.verification_kinds[v.kind].label,
                        fmt_date(v.requested_on),
                        fmt_date(v.received_on),
                        humanise(v.result),
                        fmt_date(v.valid_until),
                    )
                    for v in checks
                ),
            )
        )
    attended = repo.trainings_of(session, row.id)
    if attended:
        topics = rules.training_topics
        sections.append(
            ReportSection(
                class_key=CLASS_TRAINING,
                title="Staff trainings attended",
                columns=("Date", "Topic"),
                rows=tuple(
                    (
                        fmt_date(t.held_on),
                        t.label or (topics[t.topic].label if t.topic in topics else t.topic),
                    )
                    for t in attended
                ),
            )
        )
    return sections


# --- full export and offboarding ----------------------------------------------------------------

MEMBER_COLUMNS: Final = (
    "id",
    "full_name",
    "designation",
    "category",
    "appointment_type",
    "gender",
    "date_of_birth",
    "joined_on",
    "left_on",
    "works_with_children",
    "academic_qualification",
    "professional_qualification",
    "teaching_levels",
    "subjects",
    "phone",
    "membership_id",
    "created_by",
    "created_at",
    "updated_at",
)
VERIFICATION_COLUMNS: Final = (
    "id",
    "staff_id",
    "kind",
    "requested_on",
    "received_on",
    "issuer",
    "result",
    "valid_until",
    "document_id",
    "recorded_by",
    "created_at",
    "updated_at",
)


def export_records(session: Session, *, include_sensitive: bool) -> list[RecordTable]:
    """Worker only: the register, verifications, trainings and attendance for the school's full
    data export (``app.admin``; the caller checked ``tenant.export_all`` and audits it). The
    phone is ``••••`` unless the owner included restricted values; ciphertext never leaves."""
    members = [
        (
            r.id,
            r.full_name,
            r.designation,
            r.category,
            r.appointment_type,
            r.gender,
            r.date_of_birth,
            r.joined_on,
            r.left_on,
            r.works_with_children,
            r.academic_qualification,
            r.professional_qualification,
            ";".join(r.teaching_levels or []),
            ";".join(r.subjects or []),
            (
                crypto.decrypt_phone(session, r.phone_ciphertext, r.id)
                if include_sensitive
                else (MASK if r.phone_ciphertext is not None else None)
            ),
            r.membership_id,
            r.created_by,
            r.created_at,
            r.updated_at,
        )
        for r in repo.all_members(session)
    ]
    checks = [
        (
            v.id,
            v.staff_id,
            v.kind,
            v.requested_on,
            v.received_on,
            v.issuer,
            v.result,
            v.valid_until,
            v.document_id,
            v.recorded_by,
            v.created_at,
            v.updated_at,
        )
        for v in repo.verifications(session)
    ]
    return [
        RecordTable(
            name="staff_members",
            columns=MEMBER_COLUMNS,
            rows=cast(list[tuple[object, ...]], members),
            notes=() if include_sensitive else ("c3_masked",),
        ),
        RecordTable(
            name="staff_verifications",
            columns=VERIFICATION_COLUMNS,
            rows=cast(list[tuple[object, ...]], checks),
        ),
        *repo.export_tables(session),
    ]


_PURGE = purging.PurgeTables(
    deleted=(
        "ops.staff_training_attendees",
        "ops.staff_trainings",
        "ops.staff_verifications",
        "ops.staff_members",
    ),
)


def tenant_data_counts(session: Session) -> dict[str, int]:
    """Rows of the current school in this module's tables (offboarding inventory)."""
    return _PURGE.count(session)


def purge_tenant_data(session: Session) -> dict[str, int]:
    """Delete the current school's staff register (offboarding only; ADR-0029)."""
    return _PURGE.delete(session)


tenancy.register_data_owner(
    tenancy.TenantDataOwner(name="staff", count=tenant_data_counts, purge=purge_tenant_data)
)
key_rotation.register_reencryptor("staff_phones", crypto.reencrypt_batch)


__all__ = [
    "ALL_PERMISSIONS",
    "CLASS_REGISTER",
    "CLASS_SAFETY",
    "CLASS_TRAINING",
    "MANAGE",
    "MODULE",
    "PURGE_JOB",
    "READ",
    "SAFETY_MANAGE",
    "SAFETY_READ",
    "SWITCH",
    "ModuleHidden",
    "StaffSubject",
    "TrainingFact",
    "add_member",
    "category_labels",
    "enabled",
    "export_records",
    "get_member",
    "get_training",
    "policy_briefed_counts",
    "purge_tenant_data",
    "purge_verifications",
    "record_training",
    "record_verification",
    "register",
    "remove_training",
    "safety_overview",
    "send_reminders",
    "set_attendance",
    "staff_counts",
    "subject_entry",
    "subject_login",
    "subject_names",
    "subject_report",
    "tenant_data_counts",
    "today_ist",
    "trainings",
    "update_member",
    "update_verification",
    "verifications",
    "wellbeing_trainings_since",
]
