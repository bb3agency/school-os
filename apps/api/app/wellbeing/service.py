"""Student wellbeing referral register (ADR-0062; FR-WEL-031..FR-WEL-040; docs/05 §16.11).

A restricted (C3), purpose-limited record of which student was referred to which service (a
counsellor, mental health service, hospital or helpline from the school's wellbeing list,
:func:`app.compliance.service`'s wellbeing records), when, by whom, when to follow up and the
status, with at most a 200-character follow-up note stored encrypted. No diagnosis, no free
notes.

- **Switch (FR-WEL-031).** Off by default in every school; the privacy review of ADR-0062 is
  the release gate. While off, every referral route answers 404 ``module_hidden``; only the
  settings stay readable so the principal can switch it on.
- **Who (FR-WEL-032, FR-WEL-033).** ``wellbeing.referral.manage`` (the principal's by default)
  AND either the ``principal`` role or being the counsellor the principal designated (who gets
  the permission through a custom role; there is no tenth system role, FR-IAM-010). Anyone
  else holding the permission gets 403 ``not_designated_counsellor``. Only the principal
  switches the register and designates, with a recent MFA sign-in. Students outside the
  caller's ``student.read_basic`` reach are 404 (SEC-015).
- **Audit (FR-WEL-034).** Every view (list and detail) is audited ``wellbeing.referral.viewed``
  (ids and counts), every write ``wellbeing.referral.*`` in the same transaction: ids, codes and
  dates, never the note.
- **Never elsewhere (FR-WEL-035).** Not indexed for Ask, not printed, not messaged, not on
  parent pages, not in insights or any export except the school's full export (the note masked
  unless the owner includes restricted values). ``tests/wellbeing/test_boundaries.py`` pins who
  may import this module.
- **Retention (FR-WEL-036).** Daily: referrals of students who left more than
  ``retention_days_after_leaving`` days ago are deleted, except those of a student under a legal
  hold (ADR-0059). Audit ``wellbeing.retention_purged`` (counts).
- **Access report (FR-WEL-037).** A student's access report lists referral dates, the kind of
  service and the status; never the note, the service's name or the staff involved.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import uuid
from collections.abc import Iterable, Mapping, Sequence
from typing import Any, Final, cast
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.audit import service as audit
from app.authz.context import UserContext
from app.compliance import service as compliance
from app.core import holds
from app.core import purge as purging
from app.core.errors import (
    Conflict,
    Forbidden,
    NotFound,
    PreconditionFailed,
    StepUpRequired,
    ValidationFailed,
)
from app.core.ids import new_id
from app.core.logging import get_context, get_logger
from app.core.records import RecordTable
from app.core.redaction import contains_full_aadhaar
from app.core.report_format import fmt_date, humanise
from app.core.subjects import ReportSection, Subject
from app.identity import service as identity
from app.identity.principal import STEP_UP_MAX_AGE
from app.students import rotation as key_rotation
from app.students import service as students
from app.tenancy import service as tenancy
from app.wellbeing import config as cfg
from app.wellbeing import crypto
from app.wellbeing import repository as repo
from app.wellbeing.models import Referral, ReferralSettings
from app.wellbeing.schemas import (
    ReferralCountsOut,
    ReferralCreate,
    ReferralOut,
    ReferralSettingsOut,
    ReferralSettingsUpdate,
    ReferralsOut,
    ReferralUpdate,
    ServiceRefOut,
    StaffRefOut,
    StudentRefOut,
)

MANAGE: Final = "wellbeing.referral.manage"
PRINCIPAL: Final = "principal"
RESOURCE: Final = "wellbeing_referral"
CLASS_KEY: Final = "wellbeing_referrals"
PURGE_JOB: Final = "wellbeing.purge_expired"
GONE: Final = frozenset({"left", "graduated"})
MASK: Final = "••••"
IST: Final = ZoneInfo("Asia/Kolkata")
STALE: Final = "The referral was changed by someone else. Reload it."

log = get_logger(__name__)

# A bad file stops the API at start-up.
cfg.rules()


class ModuleHidden(NotFound):
    code = "module_hidden"

    def __init__(self) -> None:
        super().__init__("The referral register is switched off for this school.")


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


# --- who may use the register (FR-WEL-031..FR-WEL-033) ------------------------------------------


def _designated(ctx: UserContext, settings: ReferralSettings | None) -> bool:
    if not ctx.has(MANAGE):
        return False
    if PRINCIPAL in ctx.roles:
        return True
    return settings is not None and settings.counsellor_membership_id == ctx.membership_id


def _guard(session: Session, ctx: UserContext) -> ReferralSettings:
    """The register is on and the caller is the principal or the designated counsellor."""
    settings = repo.get_settings(session)
    if settings is None or not settings.enabled:
        raise ModuleHidden()
    if not _designated(ctx, settings):
        raise Forbidden(
            "Only the principal and the designated counsellor can open the referral register.",
            code="not_designated_counsellor",
        )
    return settings


def is_enabled(session: Session) -> bool:
    """Whether the school switched the register on (no personal data)."""
    settings = repo.get_settings(session)
    return settings is not None and settings.enabled


def _require_step_up(ctx: UserContext) -> None:
    if not cfg.rules().designate_needs_step_up:
        return
    if not ctx.mfa or ctx.auth_time is None:
        raise StepUpRequired()
    age = dt.datetime.now(dt.UTC) - ctx.auth_time
    if age > STEP_UP_MAX_AGE or age < -dt.timedelta(seconds=30):
        raise StepUpRequired()


def _staff_ref(session: Session, membership_id: uuid.UUID | None) -> StaffRefOut | None:
    if membership_id is None:
        return None
    names = identity.member_display_names(session, [membership_id])
    return StaffRefOut(
        membership_id=membership_id,
        display_name=names.get(membership_id),
        active=identity.is_active_member(session, membership_id),
    )


def get_settings(session: Session, ctx: UserContext) -> ReferralSettingsOut:
    """The switch and the designated counsellor (``wellbeing.referral.manage``)."""
    row = repo.get_settings(session)
    principal = PRINCIPAL in ctx.roles
    staff: list[StaffRefOut] = []
    if principal:
        staff = sorted(
            (
                StaffRefOut(membership_id=m.membership_id, display_name=m.display_name, active=True)
                for m in identity.active_members(session)
            ),
            key=lambda o: (o.display_name or "").casefold(),
        )
    return ReferralSettingsOut(
        enabled=bool(row and row.enabled),
        counsellor=_staff_ref(session, row.counsellor_membership_id) if row else None,
        can_change=principal,
        can_use=bool(row and row.enabled) and _designated(ctx, row),
        staff=staff,
        version=row.version if row is not None else 0,
    )


def update_settings(
    session: Session, ctx: UserContext, data: ReferralSettingsUpdate, *, expected_version: int
) -> ReferralSettingsOut:
    """Switch the register on or off and designate the counsellor (principal only, recent MFA,
    ``If-Match``; FR-WEL-031, FR-WEL-032). Errors: 403 ``principal_only``, 412 stale, 422
    ``counsellor_not_active``, 428 ``step_up_required``. Switching off hides the register; the
    referrals are kept until their retention ends."""
    if PRINCIPAL not in ctx.roles:
        raise Forbidden("Only the principal can change this.", code="principal_only")
    _require_step_up(ctx)
    if data.counsellor_membership_id is not None and not identity.is_active_member(
        session, data.counsellor_membership_id
    ):
        raise ValidationFailed([_error("counsellor_membership_id", "counsellor_not_active")])
    values = {
        "enabled": data.enabled,
        "counsellor_membership_id": data.counsellor_membership_id,
        "changed_by": ctx.user_id,
    }
    row = repo.get_settings(session, lock=True)
    if row is None:
        if expected_version != 0:
            raise PreconditionFailed(STALE)
        row = repo.insert_settings(
            session, id=new_id(), tenant_id=repo.current_tenant_id(session), **values
        )
    else:
        if row.version != expected_version:
            raise PreconditionFailed(STALE)
        updated = repo.update_settings(session, row, values, expected_version=expected_version)
        if updated is None:
            raise PreconditionFailed(STALE)
        row = updated
    _audit(
        session,
        "wellbeing.referral_settings_changed",
        "wellbeing_referral_settings",
        row.id,
        {
            "enabled": row.enabled,
            "counsellor_membership_id": (
                str(row.counsellor_membership_id) if row.counsellor_membership_id else None
            ),
            "version": row.version,
        },
    )
    return get_settings(session, ctx)


# --- outputs ------------------------------------------------------------------------------------


def _service_ref(svc: compliance.ReferralService | None) -> ServiceRefOut | None:
    if svc is None:
        return None
    return ServiceRefOut(
        id=svc.id, kind=svc.kind, kind_label=svc.kind_label, name=svc.name, active=svc.active
    )


def _outs(session: Session, ctx: UserContext, rows: Sequence[Referral]) -> list[ReferralOut]:
    day = today_ist()
    summaries = students.summaries(session, ctx, {r.student_id for r in rows})
    services = compliance.referral_services(session, {r.service_id for r in rows})
    member_ids = {r.referred_by_membership_id for r in rows}
    names = identity.member_display_names(session, member_ids) if member_ids else {}
    active = {m for m in member_ids if identity.is_active_member(session, m)}
    out = []
    for r in rows:
        found = summaries.get(r.student_id)
        out.append(
            ReferralOut(
                id=r.id,
                student=StudentRefOut(
                    id=r.student_id,
                    display_name=found.display_name if found else None,
                    admission_no=found.admission_no if found else None,
                    class_section=found.class_section if found else None,
                ),
                service=_service_ref(services.get(r.service_id)),
                referred_on=r.referred_on,
                referred_by=StaffRefOut(
                    membership_id=r.referred_by_membership_id,
                    display_name=names.get(r.referred_by_membership_id),
                    active=r.referred_by_membership_id in active,
                ),
                follow_up_on=r.follow_up_on,
                follow_up_due=(
                    r.status != "closed" and r.follow_up_on is not None and r.follow_up_on <= day
                ),
                status=cast(Any, r.status),
                note=crypto.decrypt_note(session, r.note_ciphertext, r.id),
                closed_on=r.closed_on,
                created_at=r.created_at,
                updated_at=r.updated_at,
                version=r.version,
            )
        )
    return out


def _digest(ids: Iterable[uuid.UUID]) -> str:
    """The first 16 bytes of SHA-256 over the sorted ids (binds a list view to the chain)."""
    joined = ",".join(sorted(str(i) for i in ids)).encode("ascii")
    return str(uuid.UUID(bytes=hashlib.sha256(joined).digest()[:16]))


def _viewed(session: Session, rows: Sequence[Referral], *, view: str) -> None:
    """FR-WEL-034: every view is audited (ids and counts only)."""
    _audit(
        session,
        "wellbeing.referral.viewed",
        RESOURCE if view == "detail" and len(rows) == 1 else "wellbeing_referrals",
        rows[0].id if view == "detail" and len(rows) == 1 else repo.current_tenant_id(session),
        {
            "view": view,
            "count": len(rows),
            "student_ids": sorted({str(r.student_id) for r in rows})[:200],
            "referral_ids_digest": _digest(r.id for r in rows),
        },
    )


# --- reads --------------------------------------------------------------------------------------


def list_referrals(
    session: Session,
    ctx: UserContext,
    *,
    open_only: bool = False,
    student_id: uuid.UUID | None = None,
) -> ReferralsOut:
    """The register, newest first (at most ``list_limit``; FR-WEL-038). Students outside the
    caller's reach are left out. Audited."""
    _guard(session, ctx)
    rules = cfg.rules()
    if student_id is not None:
        students.ensure_in_scope(session, ctx, student_id)
    rows = repo.referrals(
        session, open_only=open_only, student_id=student_id, limit=rules.list_limit
    )
    reach = students.summaries(session, ctx, {r.student_id for r in rows})
    rows = [r for r in rows if r.student_id in reach]
    items = _outs(session, ctx, rows)
    _viewed(session, rows, view="list")
    services = compliance.referral_services(session)
    return ReferralsOut(
        items=items,
        counts=ReferralCountsOut(
            open=sum(1 for i in items if i.status == "open"),
            followed_up=sum(1 for i in items if i.status == "followed_up"),
            follow_up_due=sum(1 for i in items if i.follow_up_due),
        ),
        services=[
            s for s in (_service_ref(v) for v in services.values() if v.active) if s is not None
        ],
        retention_days_after_leaving=rules.retention_days_after_leaving,
        note_max_chars=rules.note_max_chars,
        today=today_ist(),
    )


def _load(session: Session, ctx: UserContext, referral_id: uuid.UUID, *, lock: bool) -> Referral:
    row = repo.get_referral(session, referral_id, lock=lock)
    if row is None:
        raise NotFound("Referral not found")
    students.ensure_in_scope(session, ctx, row.student_id)
    return row


def get_referral(session: Session, ctx: UserContext, referral_id: uuid.UUID) -> ReferralOut:
    """One referral (FR-WEL-038). Another school's or a student outside reach: 404. Audited."""
    _guard(session, ctx)
    row = _load(session, ctx, referral_id, lock=False)
    _viewed(session, [row], view="detail")
    (out,) = _outs(session, ctx, [row])
    return out


# --- writes -------------------------------------------------------------------------------------


def _check(
    session: Session,
    *,
    service_id: uuid.UUID,
    referred_on: dt.date,
    follow_up_on: dt.date | None,
    note: str | None,
    current_service: uuid.UUID | None = None,
) -> None:
    rules = cfg.rules()
    errors = []
    svc = compliance.referral_services(session, [service_id]).get(service_id)
    if svc is None or (not svc.active and service_id != current_service):
        errors.append(_error("service_id", "service_not_found"))
    if referred_on > today_ist():
        errors.append(_error("referred_on", "referred_in_future"))
    if follow_up_on is not None and follow_up_on < referred_on:
        errors.append(_error("follow_up_on", "follow_up_before_referral"))
    if note is not None:
        if len(note) > rules.note_max_chars:
            errors.append(_error("note", "note_too_long"))
        if contains_full_aadhaar(note):
            errors.append(_error("note", "aadhaar_full_number_rejected"))
    if errors:
        raise ValidationFailed(errors)


def _write_audit(session: Session, action: str, row: Referral) -> None:
    _audit(
        session,
        action,
        RESOURCE,
        row.id,
        {
            "student_id": str(row.student_id),
            "service_id": str(row.service_id),
            "status": row.status,
            "referred_on": row.referred_on.isoformat(),
            "follow_up_on": row.follow_up_on.isoformat() if row.follow_up_on else None,
            "has_note": row.note_ciphertext is not None,
        },
    )


def create_referral(session: Session, ctx: UserContext, data: ReferralCreate) -> ReferralOut:
    """Record a referral (FR-WEL-039). Errors: 404 student outside reach, 422
    ``service_not_found``, ``referred_in_future``, ``follow_up_before_referral``,
    ``note_too_long``, ``aadhaar_full_number_rejected``. Audited ``wellbeing.referral.created``."""
    _guard(session, ctx)
    students.ensure_in_scope(session, ctx, data.student_id)
    _check(
        session,
        service_id=data.service_id,
        referred_on=data.referred_on,
        follow_up_on=data.follow_up_on,
        note=data.note,
    )
    referral_id = new_id()
    blob, version = crypto.encrypt_note(session, data.note, referral_id)
    row = repo.insert_referral(
        session,
        id=referral_id,
        tenant_id=repo.current_tenant_id(session),
        student_id=data.student_id,
        service_id=data.service_id,
        referred_on=data.referred_on,
        referred_by_membership_id=ctx.membership_id,
        follow_up_on=data.follow_up_on,
        note_ciphertext=blob,
        key_version=version,
        created_by=ctx.user_id,
    )
    _write_audit(session, "wellbeing.referral.created", row)
    (out,) = _outs(session, ctx, [row])
    return out


def update_referral(
    session: Session,
    ctx: UserContext,
    referral_id: uuid.UUID,
    data: ReferralUpdate,
    *,
    expected_version: int,
) -> ReferralOut:
    """Record a follow-up or close the referral (every field; ``If-Match``; FR-WEL-040). Errors:
    404, 409 ``referral_closed``, 412 stale, 422 as when recording. Audited
    ``wellbeing.referral.updated`` / ``.closed``."""
    _guard(session, ctx)
    row = _load(session, ctx, referral_id, lock=True)
    if row.version != expected_version:
        raise PreconditionFailed(STALE)
    if row.status == "closed":
        raise Conflict("This referral is closed.", code="referral_closed")
    _check(
        session,
        service_id=data.service_id,
        referred_on=row.referred_on,
        follow_up_on=data.follow_up_on,
        note=data.note,
        current_service=row.service_id,
    )
    blob, version = crypto.encrypt_note(session, data.note, row.id)
    updated = repo.update_referral(
        session,
        row,
        {
            "service_id": data.service_id,
            "follow_up_on": data.follow_up_on,
            "status": data.status,
            "note_ciphertext": blob,
            "key_version": version,
            "closed_on": max(today_ist(), row.referred_on) if data.status == "closed" else None,
        },
        expected_version=expected_version,
    )
    if updated is None:
        raise PreconditionFailed(STALE)
    action = (
        "wellbeing.referral.closed" if data.status == "closed" else "wellbeing.referral.updated"
    )
    _write_audit(session, action, updated)
    (out,) = _outs(session, ctx, [updated])
    return out


# --- retention (FR-WEL-036) ---------------------------------------------------------------------


def purge_expired(session: Session, *, today: dt.date | None = None) -> int:
    """Daily, one school: delete the referrals of students who left more than
    ``retention_days_after_leaving`` days ago, keeping those of held students (ADR-0059)."""
    day = today or today_ist()
    keep_days = cfg.rules().retention_days_after_leaving
    ids = repo.student_ids(session)
    if not ids:
        return 0
    statuses = students.record_statuses(session, ids)
    gone = [sid for sid in ids if statuses.get(sid) in GONE]
    left_on = students.leaving_dates(session, gone)
    expired = [sid for sid, when in left_on.items() if when + dt.timedelta(days=keep_days) < day]
    if not expired:
        return 0
    held = holds.check(session, job="wellbeing.purge_expired", record_class="wellbeing_referrals")
    releasable = held.releasable(expired)
    deleted = repo.delete_for_students(session, releasable)
    if deleted:
        _audit(
            session,
            "wellbeing.retention_purged",
            "tenant",
            repo.current_tenant_id(session),
            {"referrals": deleted, "students": len(releasable)},
            system=True,
        )
    return deleted


# --- access report (FR-WEL-037) -----------------------------------------------------------------


def subject_report(session: Session, subject: Subject) -> list[ReportSection]:
    """A student's referrals: date, kind of service, status, follow-up and closing dates; never
    the note, the service's name or the staff involved ([] for other kinds)."""
    if subject.kind != "student":
        return []
    rows = repo.referrals_of(session, subject.id)
    if not rows:
        return []
    services = compliance.referral_services(session, {r.service_id for r in rows})
    return [
        ReportSection(
            class_key=CLASS_KEY,
            title="Wellbeing referrals",
            columns=("Referred on", "Kind of service", "Status", "Follow-up on", "Closed on"),
            rows=tuple(
                (
                    fmt_date(r.referred_on),
                    services[r.service_id].kind_label if r.service_id in services else "-",
                    humanise(r.status),
                    fmt_date(r.follow_up_on),
                    fmt_date(r.closed_on),
                )
                for r in rows
            ),
        )
    ]


# --- full export and offboarding ----------------------------------------------------------------

EXPORT_COLUMNS: Final = (
    "id",
    "student_id",
    "service_id",
    "referred_on",
    "referred_by_membership_id",
    "follow_up_on",
    "status",
    "note",
    "closed_on",
    "created_by",
    "created_at",
    "updated_at",
)


def export_records(session: Session, *, include_sensitive: bool) -> list[RecordTable]:
    """Worker only: the switch and the referrals for the school's full data export
    (``app.admin``; the caller checked ``tenant.export_all`` and audits the export). The note is
    ``••••`` unless the owner explicitly included restricted values; ciphertext never leaves."""
    rows: list[tuple[object, ...]] = [
        (
            r.id,
            r.student_id,
            r.service_id,
            r.referred_on,
            r.referred_by_membership_id,
            r.follow_up_on,
            r.status,
            (
                crypto.decrypt_note(session, r.note_ciphertext, r.id)
                if include_sensitive
                else (MASK if r.note_ciphertext is not None else None)
            ),
            r.closed_on,
            r.created_by,
            r.created_at,
            r.updated_at,
        )
        for r in repo.all_referrals(session)
    ]
    return [
        repo.export_settings(session),
        RecordTable(
            name="wellbeing_referrals",
            columns=EXPORT_COLUMNS,
            rows=rows,
            notes=() if include_sensitive else ("c3_masked",),
        ),
    ]


_PURGE = purging.PurgeTables(
    deleted=("sis.wellbeing_referrals", "sis.wellbeing_referral_settings"),
)


def tenant_data_counts(session: Session) -> dict[str, int]:
    """Rows of the current school in this module's tables (offboarding inventory)."""
    return _PURGE.count(session)


def purge_tenant_data(session: Session) -> dict[str, int]:
    """Delete the current school's referral register (offboarding only; ADR-0029)."""
    return _PURGE.delete(session)


tenancy.register_data_owner(
    tenancy.TenantDataOwner(name="wellbeing", count=tenant_data_counts, purge=purge_tenant_data)
)
key_rotation.register_reencryptor("wellbeing_referrals", crypto.reencrypt_batch)


__all__ = [
    "CLASS_KEY",
    "MANAGE",
    "PURGE_JOB",
    "create_referral",
    "export_records",
    "get_referral",
    "get_settings",
    "is_enabled",
    "list_referrals",
    "purge_expired",
    "purge_tenant_data",
    "subject_report",
    "tenant_data_counts",
    "update_referral",
    "update_settings",
]
