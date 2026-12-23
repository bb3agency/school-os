"""Privacy public API: notices, data-principal requests and grievances, access reports, lawful
erasure and record classes (R3-1A; ADR-0048; US-2601..US-2609; FR-DPDP-001..018; NFR-PRV-004,
NFR-PRV-007; PRV-030..PRV-034). Other modules call only these functions.

- **Templates and notices (FR-DPDP-001..003).** The parents' and staff notices are the app copies
  of ``docs/legal/`` (``templates/*.yaml``), filled from school settings (name, letterhead
  address, ``privacy_contact``); unfilled placeholders print ``[not set]``. A filled notice can be
  made into an A4 PDF by the worker (export kind ``privacy_notice``). Notice issues are recorded
  append-only (``privacy.notice.issued``); a newer template version than the last one issued is
  flagged.
- **One register (FR-DPDP-005..007).** Every request has exactly one subject (student, guardian
  or staff member), who asked and how the school checked them, a due date at most 7 days after
  receipt (the school's ``privacy_request_target_days``), a status and an append-only timeline.
  The requester's name and words, notes, the response and nominee details are encrypted with the
  school's key (AAD ``ops.privacy_requests|<column>|<id>``) and never logged or audited.
- **Reach (FR-DPDP-005, SEC-015).** ``privacy.read`` plus the reader's ``student.read_basic``
  reach: requests about a student outside it (or a guardian of none of the reader's students) are
  404; requests about staff members are visible to every ``privacy.read`` holder.
- **Access reports (FR-DPDP-008..010).** Built by the worker from every contributor in
  ``subjects.yaml`` (each module's ``service.subject_report``), per record class with source and
  retention; released by a second person (``privacy.request.decide``, step-up, not the person who
  logged it, verification recorded), then downloadable for 24 hours. SchoolOS sends it nowhere.
- **Correction (FR-DPDP-011).** Links to change requests; closes only when they are decided.
  Nothing is edited because a request says so (invariant 6).
- **Erasure (FR-DPDP-012..014).** The plan lists every record class with its outcome from
  ``record_classes.yaml`` and each eraser's dry run; approval (decide, step-up, maker-checker)
  erases the ticked erasable classes in this transaction and lists manual steps. Official records,
  financial records and the audit log are never erased on request.
- **Audit and logs (invariants 5, 7).** Every step is audited in its transaction with ids, kinds,
  statuses and counts only; free texts never reach logs, audit summaries or events.
"""

from __future__ import annotations

import datetime as dt
import importlib
import uuid
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Final, cast
from zoneinfo import ZoneInfo

from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.audit import service as audit
from app.authz.context import UserContext
from app.authz.http import decode_cursor, encode_cursor
from app.changes import service as changes
from app.core import holds
from app.core import purge as purging
from app.core.crypto import ciphertext_key_version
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
from app.core.pdf import PrintDocument
from app.core.records import RecordTable
from app.core.redaction import contains_full_aadhaar
from app.core.subjects import ErasureOutcome, ReportSection, Subject, SubjectEraser, SubjectReporter
from app.documents import service as documents
from app.exports import service as exports
from app.identity import service as identity
from app.identity.principal import STEP_UP_MAX_AGE
from app.notifications import service as notifications
from app.privacy import config as cfg
from app.privacy import consents_service as consents
from app.privacy import holds_service, render
from app.privacy import readiness_repository as readiness_repo
from app.privacy import repository as repo
from app.privacy.models import PrivacyNotice, PrivacyRequest, PrivacyRequestEvent
from app.privacy.schemas import (
    PrivacyCloseIn,
    PrivacyConsentWithdrawalIn,
    PrivacyDownloadOut,
    PrivacyErasureIn,
    PrivacyErasurePlanOut,
    PrivacyErasurePlanRowOut,
    PrivacyErasureResultOut,
    PrivacyErasureResultRowOut,
    PrivacyEventOut,
    PrivacyLinkIn,
    PrivacyLinkOut,
    PrivacyModuleFileOut,
    PrivacyNomineeOut,
    PrivacyNoticeIn,
    PrivacyNoticeOut,
    PrivacyRecordClassesOut,
    PrivacyRecordClassOut,
    PrivacyRequestCreate,
    PrivacyRequestOut,
    PrivacyRequestPageOut,
    PrivacyRequestPatch,
    PrivacyRequestRowOut,
    PrivacyRequestSearchIn,
    PrivacySubjectIn,
    PrivacyTemplateOut,
)
from app.staff import service as staff
from app.students import crypto
from app.students import rotation as key_rotation
from app.students import service as students
from app.tenancy import service as tenancy

READ: Final = "privacy.read"
MANAGE: Final = "privacy.request.manage"
DECIDE: Final = "privacy.request.decide"
STUDENT_READ: Final = "student.read_basic"
IST: Final = ZoneInfo("Asia/Kolkata")
TABLE: Final = "ops.privacy_requests"
DEFAULT_TARGET_DAYS: Final = 7
REPORT_KEEP: Final = dt.timedelta(hours=24)
DUE_TASK: Final = "privacy.notify_due"
OPEN: Final = repo.OPEN_STATUSES
FINAL: Final = ("closed", "withdrawn")
# Kinds whose closing is a decision (maker-checker, step-up; ADR-0048 decisions 6 and 8).
DECIDE_KINDS: Final = frozenset({"access", "erasure", "grievance"})
CHANGE_DECIDED: Final = frozenset({"approved", "rejected", "cancelled", "expired", "applied"})
ERASURE_WORDS: Final[Mapping[str, str]] = {
    "allowed": "Can be erased on request",
    "allowed_after_retention": "Deleted when its retention ends",
    "refused_legal_obligation": "Kept: required by law",
    "refused_official_record": "Kept: school record",
    "no_personal_data": "No personal data",
}
ERASURE_OUTCOME: Final[Mapping[str, str]] = {
    "allowed": "erasable",
    "allowed_after_retention": "retention_running",
    "refused_legal_obligation": "refused_legal_obligation",
    "refused_official_record": "refused_official_record",
}
# FC-12 (ADR-0059): what an erasure plan, letter and access report say about a legal hold; the
# reason code and reference are never shown there.
LEGAL_HOLD_REASON: Final = (
    "Held for legal reasons: the school must keep these records while a legal hold applies."
)
# Added to the rule of a class a guardian's erasure only partly covers (D107).
HELD_WARD_REASON: Final = "Kept for now: {count} about a student under a legal hold."
LEGAL_HOLD_LETTER: Final = "held for legal reasons"
# The erasure letter of a request closed without erasing anything: (erased, could not erase).
NOTHING_ERASED: Final = ("nothing", "the records you asked about")
TEXT_COLUMNS: Final = (
    "requester_name_ciphertext",
    "request_ciphertext",
    "notes_ciphertext",
    "response_ciphertext",
    "nominee_ciphertext",
)

log = get_logger(__name__)


class SelfApproval(Forbidden):
    code = "self_approval_forbidden"
    title = "Someone other than the person who logged this request must decide it"


class NotVerified(Conflict):
    code = "not_verified"
    title = "Record how you checked who asked first"


# --- plumbing ---------------------------------------------------------------------------------


@contextmanager
def _db_errors() -> Iterator[None]:
    try:
        yield
    except DBAPIError as exc:
        mapped = repo.translate_db_error(exc)
        if mapped is None:
            raise
        raise mapped from exc


def _invalid(field: str, code: str) -> ValidationFailed:
    return ValidationFailed([{"field": field, "code": code, "message_key": f"errors.{code}"}])


def _audit(
    session: Session,
    action: str,
    resource_id: uuid.UUID | None,
    summary: Mapping[str, Any],
    *,
    resource_type: str = "privacy_request",
) -> None:
    request_id = get_context().get("request_id")
    audit.record(
        session,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        summary=summary,
        request_id=request_id if isinstance(request_id, str) else None,
    )


def _today(session: Session) -> dt.date:
    return repo.now(session).astimezone(IST).date()


def _fmt(day: dt.date | None) -> str:
    return day.strftime("%d/%m/%Y") if day is not None else ""


def _require_step_up(ctx: UserContext) -> None:
    if not ctx.mfa or ctx.auth_time is None:
        raise StepUpRequired()
    age = dt.datetime.now(dt.UTC) - ctx.auth_time
    if age > STEP_UP_MAX_AGE or age < -dt.timedelta(seconds=30):
        raise StepUpRequired()


def _need(ctx: UserContext, permission: str) -> None:
    if not ctx.has(permission):
        raise Forbidden()


def _encrypt(session: Session, row_id: uuid.UUID, column: str, value: str | None) -> bytes | None:
    if value is None:
        return None
    blob, _ = crypto.encrypt_value(session, value, table=TABLE, column=column, row_id=row_id)
    return blob


def _decrypt(session: Session, row: PrivacyRequest, column: str) -> str | None:
    blob = getattr(row, column)
    if blob is None:
        return None
    return crypto.decrypt_value(session, bytes(blob), table=TABLE, column=column, row_id=row.id)


def _no_aadhaar(field: str, value: str | None) -> None:
    if value is not None and contains_full_aadhaar(value):
        raise _invalid(field, "aadhaar_full_number_rejected")


def _event(
    session: Session,
    ctx: UserContext | None,
    row: PrivacyRequest,
    event: str,
    detail: Mapping[str, Any] | None = None,
) -> None:
    with _db_errors():
        repo.add_event(
            session,
            row.id,
            event,
            detail or {},
            actor_user_id=ctx.user_id if ctx is not None else None,
            actor_membership_id=ctx.membership_id if ctx is not None else None,
        )


# --- settings ---------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class PrivacyContact:
    name: str | None
    phone: str | None
    email: str | None


def _contact(session: Session) -> PrivacyContact:
    settings = tenancy.session_settings(session)
    contact = settings.privacy_contact
    if contact is None:
        return PrivacyContact(None, None, None)
    return PrivacyContact(contact.name, contact.phone, contact.email)


def target_days(session: Session) -> int:
    value = tenancy.session_settings(session).privacy_request_target_days
    return max(1, min(DEFAULT_TARGET_DAYS, value))


def _letterhead(session: Session) -> render.Letterhead:
    settings = tenancy.session_settings(session)
    contact = _contact(session)
    bits = [
        contact.name or render.NOT_SET,
        contact.phone or render.NOT_SET,
        contact.email or render.NOT_SET,
    ]
    address = settings.certificate_letterhead.address_en or None
    return render.Letterhead(
        school=tenancy.school_display_name(session),
        address=address,
        contact_line="Privacy contact: " + " · ".join(bits),
    )


def _school_values(session: Session) -> dict[str, str | None]:
    settings = tenancy.session_settings(session)
    contact = _contact(session)
    name = tenancy.school_display_name(session)
    return {
        "school_legal_name": name,
        "school_short_name": name,
        "school_address": settings.certificate_letterhead.address_en or None,
        "school_affiliation": settings.certificate_letterhead.affiliation or None,
        "privacy_contact_name": contact.name,
        "privacy_contact_phone": contact.phone,
        "privacy_contact_email": contact.email,
    }


# --- templates and notices (FR-DPDP-001..003) -------------------------------------------------


def _audience(key: cfg.TemplateKey) -> str:
    return cfg.notice_template(key).audience


def list_templates(session: Session) -> list[PrivacyTemplateOut]:
    """The two notice templates with their versions, the placeholders the school has not filled
    and whether a newer version exists than the last one issued (``privacy.read``)."""
    values = _school_values(session)
    issued = repo.list_notices(session)
    out = []
    for key in cfg.TEMPLATE_KEYS:
        template = cfg.notice_template(key)
        last = next((n for n in issued if n.audience == template.audience), None)
        unfilled = [
            p
            for p in template.placeholders
            if p in values and not values[p] and p != "optional_sections"
        ]
        out.append(
            PrivacyTemplateOut(
                key=key,
                template_version=template.template_version,
                audience=template.audience,
                languages=["en"],
                placeholders=list(template.placeholders),
                unfilled=unfilled,
                last_issued_version=last.template_version if last else None,
                newer_version_available=last is not None
                and _version_tuple(last.template_version)
                < _version_tuple(template.template_version),
            )
        )
    return out


def _version_tuple(value: str) -> tuple[int, ...]:
    return tuple(int(p) for p in value.split("."))


def _filled_notice(session: Session, key: cfg.TemplateKey) -> tuple[str, str]:
    template = cfg.notice_template(key)
    values = {
        **_school_values(session),
        "effective_date": _fmt(_today(session)),
        "template_version": template.template_version,
        "optional_sections": "",
    }
    title = "Privacy notice for parents" if key == "notice_parents" else "Privacy notice for staff"
    markdown = render.fill(template.body_markdown, {**values, "optional_sections": " "})
    return title, markdown


def preview_template(session: Session, key: cfg.TemplateKey) -> str:
    """The notice filled from school settings as an A4 HTML page (FR-DPDP-002)."""
    title, markdown = _filled_notice(session, key)
    return render.notice_page(title, _letterhead(session), markdown)


def _notice_document(
    session: Session, ctx: UserContext, scope: Mapping[str, Any]
) -> exports.ModuleDocument:
    key = str(scope.get("template_key"))
    if key not in cfg.TEMPLATE_KEYS:
        raise NotFound("Unknown template")
    page = preview_template(session, key)
    return exports.ModuleDocument(
        document=PrintDocument(html=page), filename=f"privacy-{key.replace('_', '-')}.pdf"
    )


def _file_out(state: exports.ModuleDocumentState) -> PrivacyModuleFileOut:
    status = "expired" if state.files_deleted and state.status == "ready" else state.status
    return PrivacyModuleFileOut(
        export_id=state.id,
        status=cast(Any, status),
        error_code=state.error_code,
        created_at=state.created_at,
        finished_at=state.finished_at,
        expires_at=state.expires_at,
    )


def request_notice_pdf(
    session: Session, ctx: UserContext, key: cfg.TemplateKey
) -> PrivacyModuleFileOut:
    """Queue the filled notice as an A4 PDF (worker queue ``pdf``; ``privacy.read``)."""
    state = exports.request_module_document(
        session,
        ctx,
        kind=exports.PRIVACY_NOTICE,
        scope={"template_key": key},
        details={"template_key": key},
    )
    return _file_out(state)


def notice_pdf_state(session: Session, export_id: uuid.UUID) -> PrivacyModuleFileOut:
    state = exports.module_document_state(session, export_id, kind=exports.PRIVACY_NOTICE)
    if state is None:
        raise NotFound("File not found")
    return _file_out(state)


def notice_pdf_download(session: Session, export_id: uuid.UUID) -> PrivacyDownloadOut:
    out = exports.module_document_download_url(
        session, export_id, kind=exports.PRIVACY_NOTICE, filename_stem="privacy-notice"
    )
    return PrivacyDownloadOut(
        url=out.url, expires_at=out.expires_at, filename=out.filename, content_type=out.content_type
    )


def _notice_out(row: PrivacyNotice, names: Mapping[uuid.UUID, str]) -> PrivacyNoticeOut:
    return PrivacyNoticeOut(
        id=row.id,
        template_key=cast(Any, row.template_key),
        template_version=row.template_version,
        audience=cast(Any, row.audience),
        language=cast(Any, row.language),
        issued_on=row.issued_on,
        channel=cast(Any, row.channel),
        document_id=row.document_id,
        parent_notice_id=row.parent_notice_id,
        broadcast_id=row.broadcast_id,
        recorded_by_name=names.get(row.recorded_by_membership),
        recorded_at=row.recorded_at,
    )


def list_notices(session: Session) -> list[PrivacyNoticeOut]:
    rows = repo.list_notices(session)
    names = identity.member_display_names(session, {r.recorded_by_membership for r in rows})
    return [_notice_out(r, names) for r in rows]


def notice_out(session: Session, row: PrivacyNotice) -> PrivacyNoticeOut:
    """One notice record as returned by the API (FP-13 delivery view)."""
    names = identity.member_display_names(session, {row.recorded_by_membership})
    return _notice_out(row, names)


def school_values(session: Session) -> dict[str, str | None]:
    """The school's name and privacy contact as filled into notices (FC-03, FP-13)."""
    return _school_values(session)


def today(session: Session) -> dt.date:
    """Today in IST from the database clock."""
    return _today(session)


def record_notice(session: Session, ctx: UserContext, data: PrivacyNoticeIn) -> PrivacyNoticeOut:
    """Record that the school issued a notice (FR-DPDP-003; ``privacy.request.manage``).
    Append-only. Audit ``privacy.notice.issued``."""
    template = cfg.notice_template(data.template_key)
    errors = []
    if data.audience != template.audience:
        errors.append({"field": "audience", "code": "audience_mismatch"})
    if _version_tuple(data.template_version) > _version_tuple(template.template_version):
        errors.append({"field": "template_version", "code": "unknown_version"})
    if data.issued_on > _today(session):
        errors.append({"field": "issued_on", "code": "date_in_future"})
    if data.document_id is not None and not documents.evidence_exists(session, data.document_id):
        errors.append({"field": "document_id", "code": "not_found"})
    if errors:
        raise ValidationFailed([{**e, "message_key": f"errors.{e['code']}"} for e in errors])
    row = repo.insert_notice(
        session,
        {
            "id": new_id(),
            "tenant_id": ctx.tenant_id,
            "template_key": data.template_key,
            "template_version": data.template_version,
            "audience": data.audience,
            "language": data.language,
            "issued_on": data.issued_on,
            "channel": data.channel,
            "document_id": data.document_id,
            "recorded_by": ctx.user_id,
            "recorded_by_membership": ctx.membership_id,
        },
    )
    _audit(
        session,
        "privacy.notice.issued",
        row.id,
        {
            "template_key": data.template_key,
            "template_version": data.template_version,
            "audience": data.audience,
            "channel": data.channel,
            "has_document": data.document_id is not None,
        },
        resource_type="privacy_notice",
    )
    names = identity.member_display_names(session, {ctx.membership_id})
    return _notice_out(row, names)


# --- record classes (FR-DPDP-017) -------------------------------------------------------------


def record_classes() -> PrivacyRecordClassesOut:
    catalogue = cfg.record_classes()
    return PrivacyRecordClassesOut(
        version=catalogue.version,
        data=[
            PrivacyRecordClassOut(
                key=key,
                label=c.label,
                owner=c.owner,
                tables=list(c.tables),
                classification=c.classification,
                retention=c.retention,
                basis=c.basis,
                erasure=c.erasure,
                source=c.source,
            )
            for key, c in catalogue.classes.items()
        ],
    )


# --- subjects and reach -----------------------------------------------------------------------


def _subject(row: PrivacyRequest) -> Subject | None:
    if row.subject_kind == "student" and row.student_id is not None:
        return Subject("student", row.student_id)
    if row.subject_kind == "guardian" and row.guardian_id is not None:
        return Subject("guardian", row.guardian_id)
    if row.subject_kind == "member" and row.membership_id is not None:
        return Subject("member", row.membership_id)
    if row.subject_kind == "staff" and row.staff_member_id is not None:
        return Subject("staff", row.staff_member_id)
    return None


@dataclass(frozen=True, slots=True)
class _Reach:
    """``None``: the whole school."""

    students: frozenset[uuid.UUID] | None
    guardians: frozenset[uuid.UUID] | None


def _reach(session: Session, ctx: UserContext, *permissions: str) -> _Reach:
    """Whose requests the caller may see or act on: the students reached with
    ``student.read_basic`` AND one of ``permissions`` (what the action needs), so a school-wide
    student read from another role does not widen a privacy grant (FR-IAM-038)."""
    held = [p for p in permissions if ctx.has(p)] if ctx.has(STUDENT_READ) else []
    if ctx.has_school_wide(STUDENT_READ) and any(ctx.has_school_wide(p) for p in held):
        return _Reach(None, None)
    ids = frozenset(
        sid for p in held for sid in students.list_students_in_scope(session, ctx, permissions=(p,))
    )
    guardians = frozenset(g.guardian_id for g in students.guardians_of_students(session, ids))
    return _Reach(ids, guardians)


def _guardian_reachable(session: Session, reach: _Reach, guardian_id: uuid.UUID) -> bool:
    linked = students.guardian_student_ids(session, guardian_id)
    return reach.students is None or bool(set(linked) & reach.students)


def _can_see(
    session: Session, ctx: UserContext, row: PrivacyRequest, permissions: Sequence[str]
) -> bool:
    if row.subject_kind in ("member", "staff"):
        return True
    reach = _reach(session, ctx, *permissions)
    if row.subject_kind == "student" and row.student_id is not None:
        return reach.students is None or row.student_id in reach.students
    if row.guardian_id is None:
        return reach.students is None  # a former guardian: only school-wide readers
    return _guardian_reachable(session, reach, row.guardian_id)


def _load(
    session: Session,
    ctx: UserContext,
    request_id: uuid.UUID,
    *permissions: str,
    lock: bool = False,
) -> PrivacyRequest:
    """The request, when one of ``permissions`` (what the action needs) reaches its subject."""
    row = repo.get_request(session, request_id, lock=lock)
    if row is None or not _can_see(session, ctx, row, permissions):
        raise NotFound("Request not found")
    return row


def _labels(
    session: Session, ctx: UserContext, rows: Sequence[PrivacyRequest]
) -> dict[uuid.UUID, str]:
    student_ids = {r.student_id for r in rows if r.student_id is not None}
    member_ids = {r.membership_id for r in rows if r.membership_id is not None}
    staff_ids = {r.staff_member_id for r in rows if r.staff_member_id is not None}
    summaries = students.summaries(session, ctx, student_ids) if student_ids else {}
    members = identity.member_display_names(session, member_ids) if member_ids else {}
    register = staff.subject_names(session, staff_ids) if staff_ids else {}
    out: dict[uuid.UUID, str] = {}
    for r in rows:
        if r.student_id is not None:
            s = summaries.get(r.student_id)
            name = s.display_name if s is not None and s.display_name else "Student"
            adm = f" ({s.admission_no})" if s is not None and s.admission_no else ""
            out[r.id] = f"{name}{adm}"
        elif r.membership_id is not None:
            out[r.id] = members.get(r.membership_id, "Staff member")
        elif r.staff_member_id is not None:
            out[r.id] = register.get(r.staff_member_id, "Staff member")
        elif r.subject_kind == "staff":
            out[r.id] = "Former staff member"
        elif r.guardian_id is not None:
            out[r.id] = _guardian_label(session, r.guardian_id)
        else:
            out[r.id] = "Former guardian"
    return out


def _guardian_label(session: Session, guardian_id: uuid.UUID) -> str:
    linked = students.guardian_student_ids(session, guardian_id)
    for brief in students.guardians_of_students(session, linked):
        if brief.guardian_id == guardian_id:
            return brief.full_name
    return "Former guardian"


def _subject_name(session: Session, ctx: UserContext, row: PrivacyRequest) -> str:
    return _labels(session, ctx, [row])[row.id]


def _days_left(today: dt.date, row: PrivacyRequest) -> int:
    return (row.due_on - today).days


# --- requests (FR-DPDP-005..007) --------------------------------------------------------------


def _check_subject(session: Session, ctx: UserContext, subject: PrivacySubjectIn) -> Subject:
    given = [
        ("student", subject.student_id),
        ("guardian", subject.guardian_id),
        ("member", subject.membership_id),
        ("staff", subject.staff_member_id),
    ]
    chosen = [(k, v) for k, v in given if v is not None]
    if len(chosen) != 1:
        raise _invalid("subject", "subject_required")
    kind, value = chosen[0]
    if kind == "student":
        try:
            students.ensure_in_scope(session, ctx, value, MANAGE)
        except NotFound as exc:
            raise _invalid("subject.student_id", "not_found") from exc
        return Subject("student", value)
    if kind == "guardian":
        if not students.guardian_student_ids(session, value) or not _guardian_reachable(
            session, _reach(session, ctx, MANAGE), value
        ):
            raise _invalid("subject.guardian_id", "not_found")
        return Subject("guardian", value)
    if kind == "staff":
        # Wave F9 (FR-STF-041): a person in the staff register, with or without a login.
        if staff.subject_entry(session, value) is None:
            raise _invalid("subject.staff_member_id", "not_found")
        return Subject("staff", value)
    if value not in identity.member_display_names(session, {value}):
        raise _invalid("subject.membership_id", "not_found")
    return Subject("member", value)


def _nominee_text(data: PrivacyRequestCreate) -> str | None:
    if data.kind != "nomination":
        return None
    if not data.nominee_name:
        raise _invalid("nominee_name", "required")
    return "\n".join(
        [data.nominee_name, data.nominee_relationship or "", data.nominee_contact or ""]
    )


def create_request(
    session: Session, ctx: UserContext, data: PrivacyRequestCreate
) -> PrivacyRequestOut:
    """Log a request or grievance (FR-DPDP-005..007; ``privacy.request.manage``). Due date =
    received + the school's target (1-7 days, NFR-PRV-004). Texts encrypted. Audit
    ``privacy.request.logged`` (ids, kind, subject kind only)."""
    subject = _check_subject(session, ctx, data.subject)
    if data.kind == "nomination" and subject.kind == "student":
        raise _invalid("kind", "nomination_adults_only")
    if data.verification_method == "staff_sign_in" and subject.kind != "member":
        raise _invalid("verification_method", "staff_sign_in_staff_only")
    if data.verification_method == "guardian_phone_on_record" and subject.kind in (
        "member",
        "staff",
    ):
        raise _invalid("verification_method", "guardian_phone_guardians_only")
    for field, value in (
        ("request_text", data.request_text),
        ("requester_name", data.requester_name),
        ("nominee_name", data.nominee_name),
        ("nominee_relationship", data.nominee_relationship),
        ("nominee_contact", data.nominee_contact),
    ):
        _no_aadhaar(field, value)
    today = _today(session)
    received = data.received_on or today
    if received > today:
        raise _invalid("received_on", "date_in_future")
    if received < today - dt.timedelta(days=366):
        raise _invalid("received_on", "too_old")
    nominee = _nominee_text(data)
    year = received.year
    with _db_errors():
        number = repo.next_number(session, year)
    row_id = new_id()
    now = repo.now(session)
    row = repo.insert_request(
        session,
        {
            "id": row_id,
            "tenant_id": ctx.tenant_id,
            "reference": f"PR-{year}-{number:04d}",
            "year": year,
            "number": number,
            "kind": data.kind,
            "subject_kind": subject.kind,
            "student_id": subject.id if subject.kind == "student" else None,
            "guardian_id": subject.id if subject.kind == "guardian" else None,
            "membership_id": subject.id if subject.kind == "member" else None,
            "staff_member_id": subject.id if subject.kind == "staff" else None,
            "requester_relationship": data.requester_relationship,
            "verification_method": data.verification_method,
            "verified_at": now if data.verification_method else None,
            "received_on": received,
            "due_on": received + dt.timedelta(days=target_days(session)),
            "status": "received",
            "requester_name_ciphertext": _encrypt(
                session, row_id, "requester_name_ciphertext", data.requester_name
            ),
            "request_ciphertext": _encrypt(
                session, row_id, "request_ciphertext", data.request_text
            ),
            "nominee_ciphertext": _encrypt(session, row_id, "nominee_ciphertext", nominee),
            "logged_by": ctx.user_id,
            "logged_by_membership": ctx.membership_id,
        },
    )
    _event(session, ctx, row, "logged", {"kind": data.kind, "subject_kind": subject.kind})
    if data.verification_method:
        _event(session, ctx, row, "verified", {"method": data.verification_method})
    _audit(
        session,
        "privacy.request.logged",
        row.id,
        {
            "kind": data.kind,
            "subject_kind": subject.kind,
            "verified": data.verification_method is not None,
            "due_in_days": (row.due_on - received).days,
        },
    )
    log.info("privacy.request.logged", resource_type="privacy_request", resource_id=row.id)
    return _out(session, ctx, row)


def _cursor(cursor: str | None) -> tuple[int, dt.date, str] | None:
    value = decode_cursor(cursor)
    if value is None:
        return None
    try:
        return int(value["c"]), dt.date.fromisoformat(str(value["d"])), str(value["r"])
    except (KeyError, ValueError) as exc:
        raise ValidationFailed(
            [{"field": "cursor", "code": "invalid", "message_key": "errors.invalid_cursor"}]
        ) from exc


def search_requests(
    session: Session, ctx: UserContext, data: PrivacyRequestSearchIn
) -> PrivacyRequestPageOut:
    """Requests the caller may see (``privacy.read`` and student reach), open first, then by
    due date (FR-DPDP-006)."""
    reach = _reach(session, ctx, READ)
    today = _today(session)
    subject = data.subject
    student_ids = guardian_ids = None
    membership_id = staff_member_id = None
    if subject is not None:
        student_ids = [subject.student_id] if subject.student_id else None
        guardian_ids = [subject.guardian_id] if subject.guardian_id else None
        membership_id = subject.membership_id
        staff_member_id = subject.staff_member_id
    rows = repo.search_requests(
        session,
        kinds=data.kind,
        statuses=data.status,
        overdue_before=today if data.overdue else None,
        student_ids=student_ids,
        guardian_ids=guardian_ids,
        membership_id=membership_id,
        staff_member_id=staff_member_id,
        reach_students=reach.students,
        reach_guardians=reach.guardians,
        after=_cursor(data.cursor),
        limit=data.limit + 1,
    )
    page = rows[: data.limit]
    labels = _labels(session, ctx, page)
    next_cursor = None
    if len(rows) > data.limit and page:
        last = page[-1]
        next_cursor = encode_cursor(
            {
                "c": 1 if last.status in FINAL else 0,
                "d": last.due_on.isoformat(),
                "r": last.reference,
            }
        )
    return PrivacyRequestPageOut(
        data=[
            PrivacyRequestRowOut(
                id=r.id,
                reference=r.reference,
                kind=cast(Any, r.kind),
                subject_kind=cast(Any, r.subject_kind),
                subject_label=labels[r.id],
                status=cast(Any, r.status),
                received_on=r.received_on,
                due_on=r.due_on,
                days_left=_days_left(today, r),
                overdue=r.status in OPEN and r.due_on < today,
            )
            for r in page
        ],
        next_cursor=next_cursor,
    )


def _report_state(session: Session, row: PrivacyRequest) -> PrivacyModuleFileOut | None:
    if row.report_export_id is None:
        return None
    state = exports.module_document_state(
        session, row.report_export_id, kind=exports.SUBJECT_REPORT
    )
    return _file_out(state) if state is not None else None


def _out(session: Session, ctx: UserContext, row: PrivacyRequest) -> PrivacyRequestOut:
    today = _today(session)
    events = repo.events_of(session, row.id)
    links = repo.links_of(session, row.id)
    members = {e.actor_membership_id for e in events if e.actor_membership_id is not None}
    members.add(row.logged_by_membership)
    names = identity.member_display_names(session, members)
    decided_name = None
    if row.decided_by is not None:
        found = identity.members_for_users(session, [row.decided_by]).get(row.decided_by)
        decided_name = found[1] if found is not None else None
    nominee = None
    if row.kind == "nomination":
        text = _decrypt(session, row, "nominee_ciphertext") or ""
        parts = [*text.split("\n"), "", "", ""][:3]
        nominee = PrivacyNomineeOut(
            name=parts[0] or None,
            relationship=parts[1] or None,
            contact=parts[2] or None,
            withdrawn_at=row.nomination_withdrawn_at,
        )
    change_status: dict[uuid.UUID, str] = {}
    for link in links:
        if link.link_kind == "change_request":
            info = changes.request_link(session, link.target_id)
            if info is not None:
                change_status[link.target_id] = info.status
    return PrivacyRequestOut(
        id=row.id,
        reference=row.reference,
        kind=cast(Any, row.kind),
        subject_kind=cast(Any, row.subject_kind),
        student_id=row.student_id,
        guardian_id=row.guardian_id,
        membership_id=row.membership_id,
        staff_member_id=row.staff_member_id,
        subject_label=_subject_name(session, ctx, row),
        requester_relationship=cast(Any, row.requester_relationship),
        requester_name=_decrypt(session, row, "requester_name_ciphertext"),
        verification_method=cast(Any, row.verification_method),
        verified_at=row.verified_at,
        received_on=row.received_on,
        due_on=row.due_on,
        days_left=_days_left(today, row),
        overdue=row.status in OPEN and row.due_on < today,
        status=cast(Any, row.status),
        request_text=_decrypt(session, row, "request_ciphertext"),
        notes=_decrypt(session, row, "notes_ciphertext"),
        response_text=_decrypt(session, row, "response_ciphertext"),
        responded_on=row.responded_on,
        nominee=nominee,
        logged_by_name=names.get(row.logged_by_membership),
        logged_by_me=row.logged_by == ctx.user_id,
        decided_by_name=decided_name,
        decided_at=row.decided_at,
        closed_at=row.closed_at,
        report=_report_state(session, row),
        report_released_at=row.report_released_at,
        can_decide=ctx.has(DECIDE) and row.logged_by != ctx.user_id,
        events=[
            PrivacyEventOut(
                seq=e.seq,
                event=e.event,
                detail=dict(e.detail or {}),
                actor_name=names.get(e.actor_membership_id) if e.actor_membership_id else None,
                at=e.at,
            )
            for e in events
        ],
        links=[
            PrivacyLinkOut(
                link_kind=link.link_kind,
                target_id=link.target_id,
                created_at=link.created_at,
                status=change_status.get(link.target_id),
            )
            for link in links
        ],
        version=row.version,
    )


def get_request(session: Session, ctx: UserContext, request_id: uuid.UUID) -> PrivacyRequestOut:
    """One request with its texts, timeline and links (``privacy.read``; 404 outside reach)."""
    return _out(session, ctx, _load(session, ctx, request_id, READ))


def _check_version(row: PrivacyRequest, expected: int | None) -> None:
    if expected is not None and expected != row.version:
        raise PreconditionFailed("Someone else changed this request just now. Reload it.")


def _open(row: PrivacyRequest) -> None:
    if row.status in FINAL:
        raise Conflict("This request is closed.", code="request_closed")


def _check_withdrawal(ctx: UserContext, row: PrivacyRequest, data: PrivacyRequestPatch) -> None:
    """Withdrawing an access, erasure or grievance request ends it without a decision: it needs
    a written note of how the requester withdrew and a recent MFA sign-in, and a grievance is
    not withdrawn by the person who logged it (the rule of closing it; YP-03, FR-DPDP-016).
    Other kinds keep the plain status change."""
    withdrawing = data.status == "withdrawn" and row.status != "withdrawn"
    if withdrawing and row.status == "decided":
        return  # update_request answers 409 request_decided
    if data.withdrawal_note is not None and not withdrawing:
        raise _invalid("withdrawal_note", "only_when_withdrawing")
    if not withdrawing or row.kind not in DECIDE_KINDS:
        return
    if data.withdrawal_note is None:
        raise _invalid("withdrawal_note", "required")
    if data.response_text is not None:
        raise _invalid("response_text", "use_withdrawal_note")
    _require_step_up(ctx)
    if row.kind == "grievance" and row.logged_by == ctx.user_id:
        raise SelfApproval()


def update_request(  # noqa: PLR0912, PLR0915 - one branch per optional field of the PATCH
    session: Session,
    ctx: UserContext,
    request_id: uuid.UUID,
    data: PrivacyRequestPatch,
    *,
    expected_version: int,
) -> PrivacyRequestOut:
    """Change status, notes, verification, response or withdraw a nomination
    (``privacy.request.manage``; ``If-Match``). Withdrawing an access, erasure or grievance
    request needs ``withdrawal_note`` and step-up, and a grievance someone other than the
    person who logged it (:func:`_check_withdrawal`). Audit ``privacy.request.updated`` with
    the field names only."""
    row = _load(session, ctx, request_id, MANAGE, lock=True)
    _check_version(row, expected_version)
    _open(row)
    values: dict[str, Any] = {}
    changed: list[str] = []
    for field, value in (
        ("notes", data.notes),
        ("response_text", data.response_text),
        ("withdrawal_note", data.withdrawal_note),
    ):
        _no_aadhaar(field, value)
    _check_withdrawal(ctx, row, data)
    # Sent as null: the note is taken out (a left-out field stays as it is).
    if "notes" in data.model_fields_set and (data.notes is not None or row.notes_ciphertext):
        values["notes_ciphertext"] = _encrypt(session, row.id, "notes_ciphertext", data.notes)
        changed.append("notes")
    # A withdrawal note is stored as the request's written response, like the answer of a
    # decided close (the two never come together: _check_withdrawal).
    response = data.response_text if data.withdrawal_note is None else data.withdrawal_note
    if response is not None:
        values["response_ciphertext"] = _encrypt(session, row.id, "response_ciphertext", response)
        values["responded_on"] = _today(session)
        changed.append("response_text" if data.withdrawal_note is None else "withdrawal_note")
    if data.verification_method is not None and data.verification_method != (
        row.verification_method
    ):
        if data.verification_method == "staff_sign_in" and row.subject_kind != "member":
            raise _invalid("verification_method", "staff_sign_in_staff_only")
        if data.verification_method == "guardian_phone_on_record" and row.subject_kind in (
            "member",
            "staff",
        ):
            raise _invalid("verification_method", "guardian_phone_guardians_only")
        values["verification_method"] = data.verification_method
        values["verified_at"] = repo.now(session)
        changed.append("verification_method")
    if data.nomination_withdrawn:
        if row.kind != "nomination":
            raise _invalid("nomination_withdrawn", "not_a_nomination")
        if row.nomination_withdrawn_at is None:
            values["nomination_withdrawn_at"] = repo.now(session)
            changed.append("nomination_withdrawn")
    if data.status is not None and data.status != row.status:
        if row.status == "decided":
            # A released report or an executed erasure cannot be reopened or withdrawn: the
            # decision stands and the request can only be closed (FR-DPDP-010, FR-DPDP-013).
            raise Conflict(
                "This request was already decided. Close it instead.", code="request_decided"
            )
        values["status"] = data.status
        if data.status == "withdrawn":
            values["closed_at"] = repo.now(session)
        changed.append("status")
    if not values:
        return _out(session, ctx, row)
    with _db_errors():
        row = repo.update_request(session, row, values)
    if "verification_method" in changed:
        _event(session, ctx, row, "verified", {"method": row.verification_method})
    if "notes" in changed:
        _event(session, ctx, row, "notes_changed")
    if "response_text" in changed or "withdrawal_note" in changed:
        _event(session, ctx, row, "responded")
    if "nomination_withdrawn" in changed:
        _event(session, ctx, row, "nomination_withdrawn")
    if "status" in changed:
        _event(session, ctx, row, "status_changed", {"status": row.status})
    _audit(
        session,
        "privacy.request.updated",
        row.id,
        {"fields": changed, "status": row.status, "kind": row.kind},
    )
    return _out(session, ctx, row)


def add_link(
    session: Session, ctx: UserContext, request_id: uuid.UUID, data: PrivacyLinkIn
) -> PrivacyRequestOut:
    """Link a change request to a correction request (FR-DPDP-011; ``privacy.request.manage``).
    The change request must be about this request's student."""
    row = _load(session, ctx, request_id, MANAGE, lock=True)
    _open(row)
    if row.kind != "correction":
        raise _invalid("kind", "not_a_correction")
    info = changes.request_link(session, data.target_id)
    if info is None or row.student_id is None or info.student_id != row.student_id:
        raise _invalid("target_id", "not_found")
    if repo.add_link(session, row.id, data.kind, data.target_id, created_by=ctx.user_id):
        _event(session, ctx, row, "change_request_linked", {"change_request_id": data.target_id})
        if row.status == "received":
            with _db_errors():
                row = repo.update_request(session, row, {"status": "in_progress"})
        _audit(
            session,
            "privacy.request.linked",
            row.id,
            {"link_kind": data.kind, "target_id": data.target_id},
        )
    return _out(session, ctx, row)


# --- consent withdrawals (R3-1B; FR-DPDP-026, ADR-0049 decision 6) ----------------------------

# Re-exported for other modules: the only way to check an optional purpose (FR-DPDP-024), and
# the withdrawal a consent_withdrawal request records.
consent_state = consents.consent_state
record_withdrawal_from_request = consents.record_withdrawal_from_request


def withdraw_consent(
    session: Session,
    ctx: UserContext,
    request_id: uuid.UUID,
    data: PrivacyConsentWithdrawalIn,
) -> PrivacyRequestOut:
    """Record the withdrawal a ``consent_withdrawal`` request asks for (FR-DPDP-026;
    ``privacy.request.manage`` and ``consent.record``, else 403). The decision is appended to
    the consent register with the request's id, and the request links the decision: both ways.
    409 ``not_a_consent_withdrawal``, ``not_verified``, ``request_closed``; the register's own
    409 ``consent_not_given`` when the purpose was not given. Audit ``privacy.request.linked``."""
    if not ctx.has(consents.RECORD):
        raise Forbidden("You cannot record consent decisions.")
    row = _load(session, ctx, request_id, MANAGE, lock=True)
    _open(row)
    if row.kind != "consent_withdrawal" or row.student_id is None:
        raise Conflict(
            "Only a consent withdrawal request about a student records a withdrawal.",
            code="not_a_consent_withdrawal",
        )
    if row.verification_method is None:
        raise NotVerified("Record how you checked who asked before acting on the request.")
    out = consents.record_withdrawal_from_request(
        session,
        ctx,
        row.student_id,
        data.purpose_id,
        privacy_request_id=row.id,
        relationship=data.relationship,
        decided_on=data.decided_on,
    )
    state = next(p for p in out.purposes if p.purpose_id == data.purpose_id)
    if state.current is None:  # pragma: no cover - the decision was just recorded
        raise NotFound("Consent decision not found")
    consent_id = state.current.id
    repo.add_link(session, row.id, "consent", consent_id, created_by=ctx.user_id)
    _event(
        session,
        ctx,
        row,
        "consent_withdrawn",
        {"consent_id": consent_id, "purpose_id": data.purpose_id},
    )
    if row.status == "received":
        with _db_errors():
            row = repo.update_request(session, row, {"status": "in_progress"})
    _audit(
        session,
        "privacy.request.linked",
        row.id,
        {"link_kind": "consent", "target_id": consent_id},
    )
    return _out(session, ctx, row)


# --- letters ----------------------------------------------------------------------------------


def _event_detail(events: Sequence[PrivacyRequestEvent], name: str) -> Mapping[str, Any]:
    for e in reversed(events):
        if e.event == name:
            return e.detail or {}
    return {}


def _recorded_withdrawals(
    session: Session, events: Sequence[PrivacyRequestEvent]
) -> tuple[str, str] | None:
    """The purposes whose withdrawal this request recorded, and the day or days written on the
    forms (FR-DDA-521); ``None`` when it has recorded none."""
    labels: dict[uuid.UUID, str] = {}
    days: set[dt.date] = set()
    for event in events:
        if event.event != "consent_withdrawn" or not event.detail:
            continue
        found = consents.withdrawal(session, uuid.UUID(str(event.detail["consent_id"])))
        if found is not None:
            labels[uuid.UUID(str(event.detail["purpose_id"]))] = found[0]
            days.add(found[1])
    if not labels:
        return None
    return "; ".join(labels.values()), " and ".join(_fmt(d) for d in sorted(days))


def letter_html(
    session: Session, ctx: UserContext, request_id: uuid.UUID, letter: cfg.LetterKey
) -> str:
    """A response letter for printing (``privacy.read``). Audit ``privacy.letter.printed``."""
    row = _load(session, ctx, request_id, READ)
    templates = cfg.letter_templates()
    template = templates.letters[letter]
    classes = cfg.record_classes().classes
    events = repo.events_of(session, row.id)
    erased = _event_detail(events, "erasure_executed")
    decision_lines = ""
    refusal_lines = ""
    if letter == "erasure":
        counts = cast(Mapping[str, int], erased.get("counts", {}))
        decision_lines = (
            "; ".join(f"{classes[k].label} ({v})" for k, v in counts.items() if k in classes)
            or "nothing yet"
        )
        refused = cast(Sequence[str], erased.get("refused", []))
        held = set(cast(Sequence[str], erased.get("held", [])))
        refusal_lines = (
            "; ".join(
                f"{classes[k].label} ({LEGAL_HOLD_LETTER})" if k in held else classes[k].label
                for k in refused
                if k in classes
            )
            or "none"
        )
        # Rows about a child under a legal hold, of classes that were erased otherwise.
        partly = [k for k in erased.get("held_rows", {}) if k in classes]
        if partly:
            some = "; ".join(f"some {classes[k].label} ({LEGAL_HOLD_LETTER})" for k in partly)
            refusal_lines = some if refusal_lines == "none" else f"{refusal_lines}; {some}"
    withdrawn = _recorded_withdrawals(session, events) if letter == "consent_withdrawn" else None
    if letter == "erasure" and not erased and row.status == "closed":
        decision_lines, refusal_lines = NOTHING_ERASED
    # A withdrawn request's response is the office's note of how it was withdrawn, not an answer.
    response = None if row.status == "withdrawn" else _decrypt(session, row, "response_ciphertext")
    nominee = (_decrypt(session, row, "nominee_ciphertext") or "").split("\n")
    contact = _contact(session)
    school = tenancy.school_display_name(session)
    values: dict[str, str | None] = {
        "school_short_name": school,
        "privacy_contact_name": contact.name,
        "privacy_contact_phone": contact.phone,
        "privacy_contact_email": contact.email,
        "request_reference": row.reference,
        "received_on": _fmt(row.received_on),
        "due_on": _fmt(row.due_on),
        "subject_name": _subject_name(session, ctx, row),
        "requester_name": _decrypt(session, row, "requester_name_ciphertext"),
        "decision_lines": decision_lines,
        "refusal_lines": refusal_lines,
        "next_steps": response,
        "decided_on": _fmt(row.decided_at.astimezone(IST).date()) if row.decided_at else None,
        "nominee_name": nominee[0] if nominee and nominee[0] else None,
        "nominee_relationship": nominee[1] if len(nominee) > 1 and nominee[1] else None,
        "purpose_label": None,
    }
    if withdrawn is not None:
        values["purpose_label"], values["decided_on"] = withdrawn
    text = template.body
    # What may rightly be left out is left out of the sentence, not shown as a hole (FR-DDA-523).
    if not values["nominee_relationship"]:
        text = text.replace(" ({{nominee_relationship}})", "")
    if letter == "correction" and row.status == "closed" and not response:
        text = text.replace(" {{next_steps}}", "")
    body = render.fill(text, values)
    # "It is printed on the answer letter": a letter with no place of its own for the answer
    # ends with it (FR-DDA-137). The acknowledgement says only that the request arrived.
    if response and letter != "acknowledgement" and "{{next_steps}}" not in template.body:
        body = f"{body.rstrip()}\n\nOur answer: {response}"
    _audit(
        session,
        "privacy.letter.printed",
        row.id,
        {"letter": letter, "template_version": templates.template_version},
    )
    return render.letter_page(
        template.title.split(" (")[0],
        _letterhead(session),
        reference=row.reference,
        date_line=_fmt(_today(session)),
        body=body,
    )


# --- contributors (FR-DPDP-008) ---------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Contributor:
    module: str
    classes: tuple[str, ...]
    report: SubjectReporter
    eraser: SubjectEraser | None


# R3-1B registers its two purge owners of the privacy package under their own services.
SERVICE_MODULES: Final[dict[str, str]] = {
    "privacy_consents": "app.privacy.consents_service",
    "privacy_breach": "app.privacy.breach_service",
}


def contributors() -> list[_Contributor]:
    """Every registered contributor, resolved from ``subjects.yaml`` (fail closed: a listed
    module without its functions raises at first use; the registry test catches it in CI)."""
    out = []
    for module, entry in cfg.subjects_registry().contributors.items():
        if module == "privacy":
            out.append(_Contributor(module, entry.classes, subject_report, None))
            continue
        svc = importlib.import_module(SERVICE_MODULES.get(module, f"app.{module}.service"))
        report = cast(SubjectReporter, svc.subject_report)
        eraser = cast(SubjectEraser, svc.erase_for_subject) if entry.eraser else None
        out.append(_Contributor(module, entry.classes, report, eraser))
    return out


def subject_report(session: Session, subject: Subject) -> list[ReportSection]:
    """This module's own contribution: the requests and complaints about the subject (no texts:
    they may name other people)."""
    sections = _hold_sections(session, subject)
    rows = repo.requests_about(
        session,
        student_id=subject.id if subject.kind == "student" else None,
        guardian_id=subject.id if subject.kind == "guardian" else None,
        membership_id=subject.id if subject.kind == "member" else None,
        staff_member_id=subject.id if subject.kind == "staff" else None,
    )
    if subject.kind == "student":
        given = readiness_repo.admission_notices_of(session, subject.id)
        if given:
            sections.append(
                ReportSection(
                    class_key="privacy_admission_notices",
                    title="Privacy notice given at admission",
                    columns=("Given on", "How"),
                    rows=tuple(
                        (_fmt(g.given_on), g.channel.replace("_", " ").capitalize()) for g in given
                    ),
                )
            )
    if not rows:
        return sections
    return [
        *sections,
        ReportSection(
            class_key="privacy_requests",
            title="Privacy requests and complaints",
            columns=("Reference", "Kind", "Received", "Status"),
            rows=tuple(
                (
                    r.reference,
                    r.kind.replace("_", " ").capitalize(),
                    _fmt(r.received_on),
                    r.status.replace("_", " ").capitalize(),
                )
                for r in rows
            ),
        ),
    ]


def _hold_sections(session: Session, subject: Subject) -> list[ReportSection]:
    """FC-12 (ADR-0059, FR-DPDP-046): "Held: yes" when an active legal hold covers the student;
    never the reason code, the reference or who placed it."""
    if subject.kind != "student" or not holds_service.student_held(session, subject.id):
        return []
    return [
        ReportSection(
            class_key="legal_holds",
            title="Legal hold",
            columns=("Held",),
            rows=(("Yes",),),
            note="The school must keep this student's records for a legal reason for now.",
        )
    ]


def _report_blocks(session: Session, subject: Subject) -> list[render.ReportBlock]:
    classes = cfg.record_classes().classes
    by_class: dict[str, list[ReportSection]] = {}
    for contributor in contributors():
        allowed = set(contributor.classes)
        for section in contributor.report(session, subject):
            if section.class_key not in allowed:
                log.warning(
                    "privacy.report.section_dropped",
                    action=contributor.module,
                    error_code="class_not_owned",
                )
                continue
            by_class.setdefault(section.class_key, []).append(section)
    blocks = []
    for key, cls in classes.items():
        sections = by_class.get(key)
        if not sections:
            continue
        blocks.append(
            render.ReportBlock(
                label=cls.label,
                source=cls.source,
                retention=cls.retention.replace("**", ""),
                erasure_words=ERASURE_WORDS[cls.erasure],
                sections=[(s.title, s.columns, s.rows, s.note) for s in sections],
            )
        )
    return blocks


def _report_document(
    session: Session, ctx: UserContext, scope: Mapping[str, Any]
) -> exports.ModuleDocument:
    request_id = uuid.UUID(str(scope.get("privacy_request_id")))
    row = repo.get_request(session, request_id)
    if row is None:
        raise NotFound("Request not found")
    subject = _subject(row)
    if subject is None:
        raise NotFound("Subject not found")
    blocks = _report_blocks(session, subject)
    page = render.report_page(
        _letterhead(session),
        subject_name=_subject_name(session, ctx, row),
        reference=row.reference,
        date_line=_fmt(_today(session)),
        blocks=blocks,
    )
    return exports.ModuleDocument(
        document=PrintDocument(html=page),
        filename=f"access-report-{row.reference.lower()}.pdf",
        keep=REPORT_KEEP,
    )


def build_report(session: Session, ctx: UserContext, request_id: uuid.UUID) -> PrivacyRequestOut:
    """Queue the access report (FR-DPDP-009; ``privacy.request.manage``). Any earlier report of
    the request is replaced (it must be released again). A request whose report was released
    is decided (FR-DPDP-010) and keeps its released report: 409 ``request_decided`` (log a new
    access request for a fresh report)."""
    row = _load(session, ctx, request_id, MANAGE, lock=True)
    _open(row)
    if row.kind != "access":
        raise _invalid("kind", "not_an_access_request")
    if row.status == "decided" or row.report_released_at is not None:
        raise Conflict(
            "This report was already released. Log a new access request for a fresh report.",
            code="request_decided",
        )
    if _subject(row) is None:
        raise Conflict(
            "The person this request is about is no longer on record.", code="no_subject"
        )
    state = exports.request_module_document(
        session,
        ctx,
        kind=exports.SUBJECT_REPORT,
        scope={"privacy_request_id": str(row.id)},
        student_ids=[row.student_id] if row.student_id else [],
        details={"privacy_request_id": row.id, "subject_kind": row.subject_kind},
    )
    values: dict[str, Any] = {
        "report_export_id": state.id,
        "report_released_by": None,
        "report_released_at": None,
    }
    if row.status == "received":
        values["status"] = "in_progress"
    with _db_errors():
        row = repo.update_request(session, row, values)
    repo.add_link(session, row.id, "export", state.id, created_by=ctx.user_id)
    _event(session, ctx, row, "report_built", {"export_id": state.id})
    _audit(session, "privacy.report.requested", row.id, {"export_id": state.id})
    return _out(session, ctx, row)


def _decider(ctx: UserContext, row: PrivacyRequest) -> None:
    _need(ctx, DECIDE)
    _require_step_up(ctx)
    if row.logged_by == ctx.user_id:
        raise SelfApproval()


def release_report(session: Session, ctx: UserContext, request_id: uuid.UUID) -> PrivacyRequestOut:
    """Release a ready access report (FR-DPDP-010; ``privacy.request.decide``, step-up, not the
    person who logged it; verification recorded). The file is kept for 24 hours from now. 409
    ``report_expired`` when it has expired (build it again). Audit
    ``privacy.report.released``."""
    row = _load(session, ctx, request_id, DECIDE, lock=True)
    _decider(ctx, row)
    _open(row)
    if row.verification_method is None:
        raise NotVerified()
    state = _report_state(session, row)
    if state is None or row.report_export_id is None or state.status != "ready":
        raise Conflict("Build the report and wait until it is ready.", code="report_not_ready")
    if row.report_released_at is not None:
        raise Conflict("This report was already released.", code="report_already_released")
    now = repo.now(session)
    # The 24 hours to download start now, not when the file was built. The file may be gone (or
    # due to go): releasing would decide the request with nothing to hand over, and a decided
    # request can no longer be rebuilt (A1-8).
    if not exports.keep_module_document(
        session, row.report_export_id, kind=exports.SUBJECT_REPORT, until=now + REPORT_KEEP
    ):
        raise Conflict(
            "This report file has expired. Build the report again, then release it.",
            code="report_expired",
        )
    with _db_errors():
        row = repo.update_request(
            session,
            row,
            {
                "report_released_by": ctx.user_id,
                "report_released_at": now,
                "status": "decided",
                "decided_by": ctx.user_id,
                "decided_at": now,
            },
        )
    _event(session, ctx, row, "report_released", {"export_id": row.report_export_id})
    _audit(session, "privacy.report.released", row.id, {"export_id": row.report_export_id})
    return _out(session, ctx, row)


def report_download(
    session: Session, ctx: UserContext, request_id: uuid.UUID
) -> PrivacyDownloadOut:
    """A presigned link (<= 5 minutes) to the released report, for 24 hours after release
    (``privacy.request.manage`` or ``privacy.request.decide``, step-up). Audit
    ``privacy.report.downloaded``; SchoolOS sends it nowhere."""
    row = _load(session, ctx, request_id, MANAGE, DECIDE)
    if not (ctx.has(MANAGE) or ctx.has(DECIDE)):
        raise Forbidden()
    _require_step_up(ctx)
    if row.status == "withdrawn" or (row.status in FINAL and row.report_released_at is None):
        # A withdrawn request, or one closed without a release, has no report to hand over.
        raise Conflict("This request is closed.", code="request_closed")
    if row.report_export_id is None or row.report_released_at is None:
        raise Conflict("The report has not been released yet.", code="report_not_released")
    if repo.now(session) > row.report_released_at + REPORT_KEEP:
        raise Conflict(
            "The report was released more than 24 hours ago. Log a new access request for a "
            "fresh report.",
            code="export_expired",
        )
    out = exports.module_document_download_url(
        session,
        row.report_export_id,
        kind=exports.SUBJECT_REPORT,
        filename_stem=f"access-report-{row.reference.lower()}",
        summary={"privacy_request_id": row.id},
    )
    _event(session, ctx, row, "report_downloaded", {"export_id": row.report_export_id})
    _audit(session, "privacy.report.downloaded", row.id, {"export_id": row.report_export_id})
    return PrivacyDownloadOut(
        url=out.url, expires_at=out.expires_at, filename=out.filename, content_type=out.content_type
    )


# --- erasure (FR-DPDP-012..014) ---------------------------------------------------------------


def _hold_outcome(
    code: str, reason: str, found: ErasureOutcome | None, *, held: bool
) -> tuple[str, str, int | None]:
    """The plan's outcome, reason and count of one class once legal holds are applied (FC-12;
    ADR-0059, FR-DPDP-045): nothing held is erased, and the hold's own reason is never shown
    (C3), only that the school must keep these records for a legal reason. A guardian's erasure
    while their child is held keeps the rows about the child and erases the others
    (FR-DPDP-081, D107)."""
    count = found.count if found is not None else None
    if code not in ("erasable", "retention_running"):
        return code, reason, count
    kept = found.held if found is not None and code == "erasable" else 0
    if held or (kept and not count):
        return "legal_hold", LEGAL_HOLD_REASON, None if count is None else count + kept
    if kept:
        reason = f"{reason} {HELD_WARD_REASON.format(count=kept)}"
    return code, reason, count


def _plan(
    session: Session, subject: Subject
) -> tuple[list[PrivacyErasurePlanRowOut], dict[str, _Contributor]]:
    classes = cfg.record_classes().classes
    registry = cfg.subjects_registry().contributors
    owners = {c.module: c for c in contributors()}
    dry: dict[str, ErasureOutcome] = {}
    for contributor in owners.values():
        if contributor.eraser is None:
            continue
        erasable = [k for k in contributor.classes if classes[k].erasure == "allowed"]
        if not erasable:
            continue
        for outcome in contributor.eraser(session, subject, erasable, dry_run=True):
            if outcome.class_key in erasable:
                dry[outcome.class_key] = outcome
    rows = []
    held_student = subject.kind == "student" and holds_service.student_held(session, subject.id)
    held_classes = holds_service.held_classes(session)
    for key, cls in classes.items():
        if cls.erasure == "no_personal_data":
            continue
        entry = registry.get(cls.owner)
        # Classes of modules that are not contributors (the audit log) apply to everyone.
        if entry is not None and subject.kind not in entry.subjects:
            continue
        code = ERASURE_OUTCOME[cls.erasure]
        found = dry.get(key)
        if code == "erasable" and found is None:
            # The owner's eraser holds nothing of this class for this kind of subject (opt-ins
            # are a guardian's, not a student's): not offered, so an erasure can never report
            # success for a class nobody erased (R3-2F).
            continue
        reason = cls.basis
        if code == "retention_running":
            reason = f"Kept until its retention ends ({cls.retention.replace('**', '')}). {reason}"
        code, reason, count = _hold_outcome(
            code, reason, found, held=held_student or key in held_classes
        )
        rows.append(
            PrivacyErasurePlanRowOut(
                class_key=key,
                label=cls.label,
                outcome=cast(Any, code),
                reason=reason,
                count=count,
                manual_steps=list(found.manual_steps) if found is not None else [],
            )
        )
    return rows, owners


def erasure_plan(
    session: Session, ctx: UserContext, request_id: uuid.UUID
) -> PrivacyErasurePlanOut:
    """What can and cannot be erased for an erasure request (``privacy.read``)."""
    row = _load(session, ctx, request_id, READ)
    if row.kind != "erasure":
        raise _invalid("kind", "not_an_erasure_request")
    subject = _subject(row)
    if subject is None:
        return PrivacyErasurePlanOut(request_id=row.id, rows=[])
    rows, _ = _plan(session, subject)
    return PrivacyErasurePlanOut(request_id=row.id, rows=rows)


def execute_erasure(
    session: Session, ctx: UserContext, request_id: uuid.UUID, data: PrivacyErasureIn
) -> PrivacyErasureResultOut:
    """Erase the chosen erasable classes in this transaction (FR-DPDP-013;
    ``privacy.request.decide``, step-up, maker-checker, verification recorded). Audit
    ``privacy.erasure.executed`` with counts per class."""
    row = _load(session, ctx, request_id, DECIDE, lock=True)
    _decider(ctx, row)
    _open(row)
    if row.kind != "erasure":
        raise _invalid("kind", "not_an_erasure_request")
    if row.decided_by is not None:
        raise Conflict("This erasure was already decided.", code="erasure_already_decided")
    if row.verification_method is None:
        raise NotVerified()
    subject = _subject(row)
    if subject is None:
        raise Conflict(
            "The person this request is about is no longer on record.", code="no_subject"
        )
    plan, owners = _plan(session, subject)
    erasable = {p.class_key for p in plan if p.outcome == "erasable"}
    wanted = list(dict.fromkeys(data.class_keys))
    refused = [k for k in wanted if k not in erasable]
    if refused:
        raise Conflict(
            "Some of these records cannot be erased on request.", code="class_not_erasable"
        )
    classes = cfg.record_classes().classes
    counts: dict[str, int] = {}
    steps: dict[str, list[str]] = {}
    held_rows: dict[str, int] = {}
    for module, contributor in owners.items():
        mine = [k for k in wanted if classes[k].owner == module]
        if not mine or contributor.eraser is None:
            continue
        for outcome in contributor.eraser(session, subject, mine, dry_run=False):
            if outcome.class_key not in mine:
                continue
            counts[outcome.class_key] = counts.get(outcome.class_key, 0) + outcome.count
            if outcome.held:
                held_rows[outcome.class_key] = held_rows.get(outcome.class_key, 0) + outcome.held
            if outcome.manual_steps:
                steps.setdefault(outcome.class_key, []).extend(outcome.manual_steps)
    if "early_warning" in wanted:
        # Lead decision (R3-1A review): attendance and marks stay as school records, so the
        # daily early-warning rules may raise a new flag later; tell the person who decided.
        steps.setdefault("early_warning", []).append(
            "Attendance and marks are kept as school records, so the daily early-warning check "
            "may raise a new flag for this student later. Close it with a note if it is not "
            "needed."
        )
    kept = [p.class_key for p in plan if p.outcome != "erasable"]
    held = [p.class_key for p in plan if p.outcome == "legal_hold"]
    now = repo.now(session)
    with _db_errors():
        row = repo.update_request(
            session,
            row,
            {"status": "decided", "decided_by": ctx.user_id, "decided_at": now},
        )
    detail = {
        "counts": counts,
        "refused": kept,
        "held": held,
        "held_rows": held_rows,
        "manual_steps": sum(len(v) for v in steps.values()),
    }
    _event(session, ctx, row, "erasure_executed", detail)
    _audit(session, "privacy.erasure.executed", row.id, detail)
    return PrivacyErasureResultOut(
        request_id=row.id,
        erased=[
            PrivacyErasureResultRowOut(
                class_key=k, count=counts.get(k, 0), manual_steps=steps.get(k, [])
            )
            for k in wanted
        ],
        manual_steps=[s for v in steps.values() for s in v],
    )


# --- closing ----------------------------------------------------------------------------------


def close_request(
    session: Session, ctx: UserContext, request_id: uuid.UUID, data: PrivacyCloseIn
) -> PrivacyRequestOut:
    """Close a request (access, erasure and grievance: ``privacy.request.decide``, step-up, not
    the person who logged it; others: ``privacy.request.manage``). A grievance needs a written
    response (FR-DPDP-016); a correction closes only when its change requests are decided
    (FR-DPDP-011). Audit ``privacy.request.closed``."""
    row = _load(session, ctx, request_id, MANAGE, DECIDE, lock=True)
    _open(row)
    decide = row.kind in DECIDE_KINDS
    if decide:
        _decider(ctx, row)
    else:
        _need(ctx, MANAGE)
    _no_aadhaar("response_text", data.response_text)
    values: dict[str, Any] = {}
    if data.response_text is not None:
        values["response_ciphertext"] = _encrypt(
            session, row.id, "response_ciphertext", data.response_text
        )
        values["responded_on"] = _today(session)
    if row.kind == "grievance" and data.response_text is None and row.response_ciphertext is None:
        raise _invalid("response_text", "response_required")
    if row.kind == "correction":
        pending = []
        for link in repo.links_of(session, row.id):
            if link.link_kind != "change_request":
                continue
            info = changes.request_link(session, link.target_id)
            if info is not None and info.status not in CHANGE_DECIDED:
                pending.append(link.target_id)
        if pending:
            raise Conflict(
                "Wait until the linked change requests are decided.", code="changes_pending"
            )
    if decide and row.verification_method is None and row.kind != "grievance":
        raise NotVerified()
    now = repo.now(session)
    values.update({"status": "closed", "closed_at": now})
    if decide and row.decided_by is None:
        values.update({"decided_by": ctx.user_id, "decided_at": now})
    with _db_errors():
        row = repo.update_request(session, row, values)
    if data.response_text is not None:
        _event(session, ctx, row, "responded")
    _event(session, ctx, row, "closed", {"kind": row.kind})
    _audit(session, "privacy.request.closed", row.id, {"kind": row.kind})
    return _out(session, ctx, row)


# --- due-date reminders (FR-DPDP-006) ---------------------------------------------------------


def notify_due(session: Session) -> int:
    """Daily (07:00 IST): tell ``privacy.request.manage`` holders how many open requests are
    due today or tomorrow, or overdue (counts only). Idempotent per school and day."""
    today = _today(session)
    rows = repo.due_open_requests(session, today + dt.timedelta(days=1))
    if not rows:
        return 0
    overdue = sum(1 for r in rows if r.due_on < today)
    due = len(rows) - overdue
    recipients = identity.active_holders(session, MANAGE)
    if not recipients:
        return 0
    tenant_id = repo.current_tenant_id(session)
    return notifications.notify(
        session,
        tenant_id=tenant_id,
        recipients=recipients,
        template_key="privacy.requests_due",
        params={"due": due, "overdue": overdue},
        # A list notice (no one request): the school id, so the reminder carries resource type
        # privacy_request_list and opens Privacy > Requests (Q3; the DB keeps type and id
        # together, so without an id the link was dropped).
        resource_id=tenant_id,
        dedupe_key=f"privacy-due:{today.isoformat()}",
    )


# --- export, key rotation, offboarding --------------------------------------------------------


def export_records(session: Session, *, include_sensitive: bool = False) -> list[RecordTable]:
    """The register for the school's full data export (FR-DPDP-018). Free texts only with
    ``include_sensitive``, decrypted, as a separate table."""
    tables = [
        *repo.export_tables(session),
        *readiness_repo.export_tables(session),
        *holds_service.export_records(session),
    ]
    if include_sensitive:
        rows = []
        for r in repo.all_requests(session):
            rows.append(
                (
                    str(r.id),
                    _decrypt(session, r, "requester_name_ciphertext") or "",
                    _decrypt(session, r, "request_ciphertext") or "",
                    _decrypt(session, r, "notes_ciphertext") or "",
                    _decrypt(session, r, "response_ciphertext") or "",
                    _decrypt(session, r, "nominee_ciphertext") or "",
                )
            )
        tables.append(
            RecordTable(
                name="privacy_request_texts",
                columns=("id", "requester_name", "request", "notes", "response", "nominee"),
                rows=list(rows),
            )
        )
    return tables


def reencrypt_batch(
    session: Session, keyring: crypto.TenantKeyring, target_version: int, limit: int
) -> int:
    """DEK rotation (SEC-012): request texts under another key version are re-encrypted with
    the same associated data."""
    done = 0
    for row in repo.all_requests(session):
        values: dict[str, bytes] = {}
        for column in TEXT_COLUMNS:
            blob = getattr(row, column)
            if blob is None or ciphertext_key_version(bytes(blob)) == target_version:
                continue
            values[column] = crypto.reencrypt_value(
                session,
                bytes(blob),
                table=TABLE,
                column=column,
                row_id=row.id,
                key_version=target_version,
                keyring=keyring,
            )
        if values:
            repo.set_texts(session, row.id, values)
            done += 1
            if done >= limit:
                break
    return done


key_rotation.register_reencryptor("privacy_requests", reencrypt_batch)

exports.register_module_document(
    exports.SUBJECT_REPORT, permissions=(MANAGE,), builder=_report_document
)
exports.register_module_document(
    exports.PRIVACY_NOTICE, permissions=(READ,), builder=_notice_document
)

_PURGE = purging.PurgeTables(
    deleted=(
        # FC-03 (0086_dpdp_readiness): admission notices reference notices, so they go first.
        "ops.privacy_admission_notices",
        "ops.privacy_readiness_marks",
        "ops.legal_holds",
        "ops.privacy_request_links",
        "ops.privacy_request_events",
        "ops.privacy_requests",
        "ops.privacy_request_counters",
        "ops.privacy_notices",
    )
)


# --- legal holds: the one check (FC-12; ADR-0059; FR-DPDP-043..FR-DPDP-045) ------------------


def hold_scope(session: Session, record_class: str) -> holds.HoldScope:
    """What retention and erasure must keep of ``record_class`` in the current school: the
    whole class (a hold on the class) and the students under an active hold. The one public
    hold check: retention jobs reach it through :func:`app.core.holds.check` (registered below),
    because the modules that own them sit below ``app.privacy`` in the import graph; the
    erasure plan calls the hold service directly."""
    whole, student_ids = holds_service.effective(session, record_class)
    return holds.HoldScope(whole_class=whole, student_ids=student_ids)


holds.register_provider(hold_scope)
# Offboarding asks only how many holds are in force (FR-PLT-031; ADR-0059 follow-up, D88).
holds.register_counter(holds_service.active_count)


def tenant_data_counts(session: Session) -> dict[str, int]:
    return _PURGE.count(session)


def purge_tenant_data(session: Session) -> dict[str, int]:
    return _PURGE.delete(session)


tenancy.register_data_owner(
    tenancy.TenantDataOwner(name="privacy", count=tenant_data_counts, purge=purge_tenant_data)
)


def readiness_progress(session: Session) -> tuple[int, int]:
    """``(done, applicable)`` items of the school's DPDP readiness checklist (FC-03), the same
    numbers as ``GET /privacy/readiness``, for the go-live checklist (FR-ONB-011). Counts only;
    no permission check (the caller decides who sees them). Not legal advice."""
    from app.privacy import readiness_service  # noqa: PLC0415 - it imports this module

    out = readiness_service.checklist(session)
    return out.done, out.applicable


__all__ = [
    "DECIDE",
    "MANAGE",
    "READ",
    "SERVICE_MODULES",
    "add_link",
    "build_report",
    "close_request",
    "consent_state",
    "contributors",
    "create_request",
    "erasure_plan",
    "execute_erasure",
    "export_records",
    "get_request",
    "hold_scope",
    "letter_html",
    "list_notices",
    "list_templates",
    "notify_due",
    "preview_template",
    "readiness_progress",
    "record_classes",
    "record_notice",
    "record_withdrawal_from_request",
    "release_report",
    "report_download",
    "request_notice_pdf",
    "search_requests",
    "subject_report",
    "update_request",
    "withdraw_consent",
]
