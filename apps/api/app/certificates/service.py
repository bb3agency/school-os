"""Certificates and registers public API (M3; US-1101..US-1108; FR-CERT-001..014,
FR-REG-001..005; BR-01, BR-04, BR-11, BR-12). *(Proposed from the roadmap scope; PO to
confirm.)*

- **From the checked record (FR-CERT-002).** Printed values are the canonical values of the
  student record (``students.canonical_values``: the admission register anchors identity
  fields, BR-01). Issuing (and approving) is refused with 409 ``certificate_blocked`` while an
  open blocker finding of a base rule concerns a printed field or the student as a whole
  (``dq.open_blockers``), or a required printed value is empty. Nothing here corrects a record
  (invariant 6): the fix is a change request or a waiver (US-502), then the certificate.
- **Maker-checker (FR-CERT-004, 07 §6.3).** Types with ``requires_approval`` (TC) wait for a
  holder of ``certificate.approve`` (step-up, ``If-Match``) who is not the requester (service
  check + DB ``CHECK``). Other types are issued at once by ``certificate.issue``.
- **Issue (FR-CERT-003/005/006).** One transaction: the next serial number of (school, type,
  current academic year) from the locked counter row, the printed values frozen with their
  SHA-256, the register entry, and for a TC the withdrawal (``students
  .withdraw_for_transfer_certificate``: active enrolments end, status ``left``). The PDF is
  rendered on queue ``pdf`` (outbox ``certificate.render_requested``) and stored as a document.
- **Duplicates (FR-CERT-007)** copy the original's frozen content with a copy number and a
  reason; **cancellation (FR-CERT-008)** keeps the number and archives the document.
- **Registers (FR-REG-001..004)**: A4 print pages of the TC register, the certificate issue
  register and the admission and withdrawal register (``register.read``, step-up, school-wide).
- **Scope (SEC-015).** Certificates are reached through their student: scoped holders see only
  their students; anything else is 404.
- Audit summaries, outbox payloads, notification params and logs hold IDs, codes and serial
  numbers only; never names or printed values.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import re
import uuid
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from typing import Any, Final
from zoneinfo import ZoneInfo

from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.academics import service as academics
from app.apaar import service as apaar
from app.audit import service as audit
from app.authz.context import UserContext
from app.authz.http import Page, decode_cursor, encode_cursor
from app.certificates import codes, paper, qr, study, tc_request_hooks, templates
from app.certificates import formats as tc_formats
from app.certificates import repository as repo
from app.certificates.config import (
    CertificatesConfig,
    InputSpec,
    TypeSpec,
    format_serial,
    load_config,
)
from app.certificates.models import Certificate, CertificateVerification
from app.certificates.schemas import (
    ApproveIn,
    Blocker,
    CertificateContent,
    CertificateFormatOut,
    CertificateOut,
    CertificatePreview,
    CertificateRequest,
    CertificateTypeOut,
    ChoiceOut,
    ContentLine,
    DownloadUrlOut,
    DuplicateRequest,
    FormatLineOut,
    FormatSourceOut,
    InputOut,
    OfficeNoteOut,
    PreviewWarning,
    PrintedField,
    PublicCertificateOut,
    PublicDuplicate,
    ReasonIn,
    SerialNumberOut,
    SerialStartIn,
    StudyYearOut,
    TcFeeNote,
    TcInputSuggestion,
    VerificationOut,
    VerificationReasonIn,
)
from app.certificates.subjects import certificate_ids_of_student, subject_report
from app.changes import service as changes
from app.core import purge as purging
from app.core.config import get_settings
from app.core.db import tenant_session
from app.core.errors import (
    Conflict,
    Forbidden,
    NotFound,
    PreconditionFailed,
    StepUpRequired,
    ValidationFailed,
)
from app.core.ids import new_id
from app.core.languages import telugu_enabled, telugu_text
from app.core.logging import get_context, get_logger
from app.core.pdf import PdfRenderer, get_renderer
from app.core.records import RecordTable
from app.core.redaction import contains_full_aadhaar
from app.core.textnorm import nfc
from app.documents import service as documents
from app.dq import service as dq
from app.fees import service as fees
from app.identity import service as identity
from app.identity.principal import STEP_UP_MAX_AGE
from app.notifications import service as notifications
from app.ops import service as ops
from app.public import service as public
from app.students import service as students
from app.students.schemas import EnrollmentOut
from app.tenancy import service as tenancy
from app.tenancy.schemas import AcademicYearOut, ClassOut, SectionOut

READ: Final = "certificate.read"
ISSUE: Final = "certificate.issue"
APPROVE: Final = "certificate.approve"
REGISTER: Final = "register.read"
STUDENT_READ: Final = "student.read_basic"
STUDENT_SENSITIVE: Final = "student.read_sensitive"
VERIFY_KIND: Final = "cert_verify"
VERIFY_TARGET: Final = "certificate"
RENDER_EVENT: Final = "certificate.render_requested"
RENDER_TASK: Final = "certificates.render"
DOCUMENT_PURPOSE: Final = "certificate"
AADHAAR_CODE: Final = "aadhaar_full_number_rejected"
AADHAAR_DETAIL: Final = "Don't enter Aadhaar numbers. Enter only the last 4 digits."
IST: Final = ZoneInfo("Asia/Kolkata")
# Hashed in place of the issue date and serial number, which a draft does not have yet (A-11).
DRAFT_DAY: Final = dt.date(2000, 1, 1)
DRAFT_SERIAL: Final = "—"
LIVE_ENROLMENT: Final = "active"
ISSUABLE_STATUSES: Final = frozenset({"active", "provisional"})
_FILENAME_RE: Final = re.compile(r"[^A-Za-z0-9._-]+")
# The admission and withdrawal register prints these canonical values (all C2).
REGISTER_KEYS: Final = (
    "full_name",
    "father_name",
    "mother_name",
    "dob",
    "admission_no",
    "admission_date",
)
ADMISSION_DATE_KEY: Final = "admission_date"
ADMISSION_CLASS: Final = "admission_class"
# Community codes as the offices write them.
COMMUNITY_LABELS: Final = {
    "oc": "OC",
    "sc": "SC",
    "st": "ST",
    **{f"bc_{group}": f"BC-{group.upper()}" for group in "abcde"},
}
DATE_KEYS: Final = frozenset({"dob", ADMISSION_DATE_KEY})
GENDER_LABELS: Final = {
    "male": "Male / పురుషుడు",
    "female": "Female / స్త్రీ",
    "transgender": "Transgender / ట్రాన్స్‌జెండర్",
}
# English first (ADR-0036): printed while Telugu is hidden.
GENDER_LABELS_EN: Final = {
    "male": "Male",
    "female": "Female",
    "transgender": "Transgender",
}

ops.register_outbox_route(RENDER_EVENT, RENDER_TASK)

log = get_logger(__name__)


# --- errors (docs/09 certificates) ---------------------------------------------------------------


class CertificateBlocked(Conflict):
    code = "certificate_blocked"

    def __init__(self) -> None:
        super().__init__(
            "This certificate cannot be issued yet. Open the preview to see what needs fixing "
            "(a finding to resolve or a field to correct through a change request)."
        )


class ChangeRequestPending(Conflict):
    code = "change_request_pending"

    def __init__(self) -> None:
        super().__init__(
            "A correction to a detail this certificate prints is waiting for approval. Decide "
            "the correction request first, then issue the certificate."
        )


class DraftChanged(Conflict):
    code = "certificate_draft_changed"

    def __init__(self) -> None:
        super().__init__(
            "What this certificate prints changed after you opened it. Reload the page, check "
            "the draft again and then approve."
        )


class RequesterInactive(Conflict):
    code = "requester_inactive"

    def __init__(self) -> None:
        super().__init__(
            "The person who prepared this certificate is no longer an active member of the "
            "school. Reject it; someone active must prepare it again."
        )


class CertificateNotPending(Conflict):
    code = "certificate_not_pending"

    def __init__(self) -> None:
        super().__init__("This certificate was already decided or issued. Reload to see it.")


class CertificateNotIssued(Conflict):
    code = "certificate_not_issued"

    def __init__(self) -> None:
        super().__init__("Only an issued certificate can be printed again, copied or cancelled.")


class SelfApprovalForbidden(Forbidden):
    code = "self_approval_forbidden"

    def __init__(self) -> None:
        super().__init__("You prepared this certificate, so someone else must approve it.")


class NotRequester(Forbidden):
    code = "not_requester"

    def __init__(self) -> None:
        super().__init__("Only the person who prepared this certificate can withdraw it.")


class FormatChanged(Conflict):
    code = "certificate_format_changed"

    def __init__(self) -> None:
        super().__init__(
            "The transfer certificate format changed after this request was prepared. Reject it "
            "and prepare the certificate again."
        )


class VerificationExists(Conflict):
    code = "verification_exists"

    def __init__(self) -> None:
        super().__init__(
            "This certificate already has a verification code (or had one that was withdrawn). "
            "Issue a duplicate to give the paper a new code."
        )


class VerificationNotActive(Conflict):
    code = "verification_not_active"

    def __init__(self) -> None:
        super().__init__("This certificate has no verification code to withdraw. Reload it.")


class SerialStartTaken(Conflict):
    code = "serial_start_taken"

    def __init__(self) -> None:
        super().__init__(
            "Certificates of this type were already given numbers this academic year, so the "
            "first number can no longer be changed."
        )


class OldLayout(Conflict):
    code = "certificate_old_layout"

    def __init__(self) -> None:
        super().__init__(
            "Some of these certificates were issued in an earlier layout. Open each of those and "
            "print it by itself."
        )


class NoCurrentYear(Conflict):
    code = "no_current_academic_year"

    def __init__(self) -> None:
        super().__init__(
            "Set the current academic year first (School admin > School structure): serial numbers "
            "run per academic year."
        )


# --- plumbing ------------------------------------------------------------------------------------


def settings() -> CertificatesConfig:
    return load_config()


def _now(session: Session) -> dt.datetime:
    """Transaction time (tests move the clock by patching this function)."""
    return repo.now(session)


def _today(session: Session) -> dt.date:
    return _now(session).astimezone(IST).date()


@contextmanager
def _db_errors() -> Iterator[None]:
    try:
        yield
    except DBAPIError as exc:
        mapped = repo.translate_db_error(exc)
        if mapped is None:
            raise
        raise mapped from exc


def _audit(
    session: Session,
    *,
    action: str,
    resource_id: uuid.UUID | None,
    summary: Mapping[str, Any],
    system: bool = False,
    resource_type: str = "certificate",
) -> None:
    request_id = get_context().get("request_id")
    audit.record(
        session,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        summary=summary,
        actor_type="system" if system else "user",
        request_id=request_id if isinstance(request_id, str) else None,
    )


def _error(field: str, code: str, message_key: str | None = None) -> dict[str, str]:
    return {"field": field, "code": code, "message_key": message_key or f"errors.{code}"}


def _clean_reason(field: str, value: str | None, *, required: bool) -> str | None:
    """Reasons and notes: NFC, trimmed, 10..1000 characters, never a full Aadhaar number."""
    if value is None or not value.strip():
        if required:
            raise ValidationFailed([_error(field, "missing")])
        return None
    text = nfc(value).strip()
    if contains_full_aadhaar(text):
        raise ValidationFailed(
            [_error(field, AADHAAR_CODE, "errors.aadhaar_last4_only")], detail=AADHAAR_DETAIL
        )
    cfg = settings()
    if len(text) < cfg.reason_min_length:
        raise ValidationFailed([_error(field, "too_short")])
    if len(text) > cfg.reason_max_length:
        raise ValidationFailed([_error(field, "too_long")])
    return text


def _require_recent_mfa(ctx: UserContext) -> None:
    """Defence in depth for step-up routes: MFA sign-in within 5 minutes, else 428."""
    if not ctx.mfa or ctx.auth_time is None:
        raise StepUpRequired()
    age = dt.datetime.now(dt.UTC) - ctx.auth_time
    if age > STEP_UP_MAX_AGE or age < -dt.timedelta(seconds=30):
        raise StepUpRequired()


def _reach(
    session: Session, ctx: UserContext, permissions: Iterable[str]
) -> frozenset[uuid.UUID] | None:
    """Students the caller reaches through any of ``permissions`` (and ``student.read_basic``);
    ``None`` means the whole school."""
    held = [p for p in dict.fromkeys(permissions) if ctx.has(p)]
    if not held or not ctx.has(STUDENT_READ):
        return frozenset()
    read_school = ctx.scope_for(STUDENT_READ).school_wide
    reached: set[uuid.UUID] = set()
    for permission in held:
        grant = ctx.scope_for(permission)
        if grant.school_wide:
            if read_school:
                return None
            reached.update(students.list_students_in_scope(session, ctx))
            continue
        if grant.section_ids:
            reached.update(
                students.list_students_in_scope(session, ctx, section_ids=grant.section_ids)
            )
        if grant.class_ids:
            reached.update(students.list_students_in_scope(session, ctx, class_ids=grant.class_ids))
    return frozenset(reached)


def _in_reach(reach: frozenset[uuid.UUID] | None, student_id: uuid.UUID) -> bool:
    return reach is None or student_id in reach


def _load(
    session: Session,
    ctx: UserContext,
    certificate_id: uuid.UUID,
    *,
    permissions: Iterable[str],
    lock: bool = False,
) -> Certificate:
    """The certificate if the caller reaches its student through ``permissions``; else 404."""
    row = repo.get_certificate(session, certificate_id, lock=lock)
    if row is None or not _in_reach(_reach(session, ctx, permissions), row.student_id):
        raise NotFound("Certificate not found")
    return row


def _check_version(row: Certificate, expected_version: int) -> None:
    if row.version != expected_version:
        raise PreconditionFailed("This certificate was changed by someone else. Reload it.")


def _notify(
    session: Session, row: Certificate, template_key: str, recipients: notifications.Recipients
) -> None:
    notifications.notify(
        session,
        tenant_id=row.tenant_id,
        recipients=recipients,
        template_key=template_key,
        params={
            "certificate_id": str(row.id),
            "student_id": str(row.student_id),
            "certificate_type": row.certificate_type,
        },
        resource_id=row.id,
        dedupe_key=f"{template_key}:{row.id}",
    )


# --- structure and record ------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Structure:
    years: dict[uuid.UUID, AcademicYearOut]
    sections: dict[uuid.UUID, SectionOut]
    classes: dict[uuid.UUID, ClassOut]
    current: AcademicYearOut | None

    @classmethod
    def load(cls, session: Session) -> _Structure:
        years = {y.id: y for y in tenancy.list_academic_years(session)}
        return cls(
            years=years,
            sections={s.id: s for s in tenancy.list_sections(session)},
            classes={c.id: c for c in tenancy.list_classes(session)},
            current=next((y for y in years.values() if y.is_current), None),
        )

    def class_labels(self, section_id: uuid.UUID) -> tuple[str, str]:
        section = self.sections.get(section_id)
        klass = self.classes.get(section.class_id) if section is not None else None
        if section is None or klass is None:
            return ("—", "—")
        return (f"{klass.display_en} {section.name}", f"{klass.display_te} {section.name}")

    def year_label(self, year_id: uuid.UUID | None) -> str:
        year = self.years.get(year_id) if year_id is not None else None
        return year.label if year is not None else "—"


def _format_value(key: str, value: str | None) -> str | None:
    if value is None or value == "":
        return None
    if key in DATE_KEYS:
        try:
            return templates.format_date(dt.date.fromisoformat(value))
        except ValueError:
            return value
    if key == "gender":
        labels = GENDER_LABELS if telugu_enabled() else GENDER_LABELS_EN
        return labels.get(value, value)
    return value


@dataclass(frozen=True, slots=True)
class _Layout:
    """What a certificate of one type prints and asks for: the type's own lists, or for a TC
    the school's format (``generic-v1`` = ``config.yaml``; a file format = ``fmt``)."""

    certificate_type: str
    format_key: str | None
    format_version: int | None
    fmt: tc_formats.TcFormat | None
    inputs: Mapping[str, InputSpec]
    printed: tuple[str, ...]
    required: tuple[str, ...]


def _layout(certificate_type: str, format_key: str | None) -> _Layout:
    """The layout of ``certificate_type`` in format ``format_key`` (only TCs have formats)."""
    spec = settings().spec(certificate_type)
    if certificate_type != "transfer":
        return _Layout(certificate_type, None, None, None, spec.inputs, spec.printed, spec.required)
    fmt = (
        None if format_key in (None, tc_formats.GENERIC_KEY) else tc_formats.get_format(format_key)
    )
    if fmt is None:
        if format_key not in (None, tc_formats.GENERIC_KEY):
            raise FormatChanged()  # a format file that no longer exists
        return _Layout(
            certificate_type,
            tc_formats.GENERIC_KEY,
            tc_formats.GENERIC_VERSION,
            None,
            spec.inputs,
            spec.printed,
            spec.required,
        )
    return _Layout(
        certificate_type, fmt.key, fmt.version, fmt, fmt.inputs, fmt.attributes, fmt.required
    )


def _school_layout(session: Session, certificate_type: str) -> _Layout:
    """The layout a new certificate of ``certificate_type`` gets in this school (FR-CERT-015)."""
    if certificate_type != "transfer":
        return _layout(certificate_type, None)
    return _layout(
        certificate_type, tenancy.get_tenant(session).settings.certificate_format.transfer
    )


def _row_layout(row: Certificate) -> _Layout:
    """The layout a request was prepared in; 409 when that format version is gone."""
    if row.certificate_type != "transfer":
        return _layout(row.certificate_type, None)
    layout = _layout(row.certificate_type, row.format_key or tc_formats.GENERIC_KEY)
    if row.format_version is not None and layout.format_version != row.format_version:
        raise FormatChanged()
    return layout


@dataclass(frozen=True, slots=True)
class _Record:
    """What a certificate needs from the student record, read once."""

    spec: TypeSpec
    certificate_type: str
    student_id: uuid.UUID
    student_status: str
    fields: list[PrintedField]
    raw: dict[str, str | None]
    enrolments: list[EnrollmentOut]
    structure: _Structure
    blockers: list[Blocker]
    warnings: list[PreviewWarning]
    layout: _Layout
    # Format TCs only (FR-CERT-017, FR-CERT-018): printable identifiers (``None`` = not
    # printed) with their verification, and the restricted values (read only when printed).
    identifiers: dict[str, PrintedField]
    restricted: dict[str, str | None]
    print_restricted: bool
    # The admission register's date, for what the certificate may say about the first class.
    admitted_on: dt.date | None = None
    # The day the last class is about: today, or the leaving date of a TC (FR-YEAR-007).
    as_of: dt.date = dt.date.max
    # Study certificates: every academic year in this school (FR-FIT-022).
    study_years: list[StudyYearOut] = field(default_factory=list)
    # The class of admission written in the student's record (FR-FIT-022), where the school has it.
    register_class: str | None = None

    @property
    def current_enrolment(self) -> EnrollmentOut | None:
        """The student's class of the current year; between the promotion and the new year, the
        class they have just finished."""
        year = self.structure.current
        mine = [e for e in self.enrolments if year is not None and e.academic_year_id == year.id]
        live = [e for e in mine if e.status == LIVE_ENROLMENT]
        if live:
            return self._sat_in_before(live[-1]) or live[-1]
        promoted = [e for e in mine if e.status == "completed"]
        return promoted[-1] if promoted and self.active_enrolments else None

    def _sat_in_before(self, coming: EnrollmentOut) -> EnrollmentOut | None:
        """The class still being sat in while ``coming`` has not begun (FR-DDA-237): the new year
        made current in the holidays, or a change of section dated ahead. Not the class of a child
        who left long ago and is coming back."""
        if coming.started_on is None or coming.started_on <= self.as_of:
            return None
        sat = [
            e
            for e in students.attended_enrolments(self.enrolments, self.as_of)
            if e.started_on is None or e.started_on <= self.as_of
        ]
        if not sat:
            return None
        last = sat[-1]
        if last.status == "transferred" and (
            last.ended_on is None or last.ended_on < coming.started_on
        ):
            return None
        return last

    @property
    def active_enrolments(self) -> list[EnrollmentOut]:
        return [e for e in self.enrolments if e.status == LIVE_ENROLMENT]

    @property
    def last_enrolment(self) -> EnrollmentOut | None:
        seen = students.attended_enrolments(self.enrolments, self.as_of)
        active = [e for e in seen if e.status == LIVE_ENROLMENT]
        return active[-1] if active else (seen[-1] if seen else None)


def _identifiers(
    session: Session, student_id: uuid.UUID, catalog: Mapping[str, Any]
) -> dict[str, PrintedField]:
    """The UDISE+ PEN and APAAR ID as a format TC may print them (FR-CERT-017, ADR-0039): the
    PEN only from a verified value; the APAAR ID only verified AND with the parent's current
    consent ``given`` (never refused, withdrawn or pending). Anything else is ``None``."""
    keys = [k for k in sorted(tc_formats.IDENTIFIERS) if k in catalog]
    values = students.canonical_values(session, [student_id], keys).get(student_id, {})
    consent = apaar.consent_statuses(session, [student_id]).get(student_id)
    out: dict[str, PrintedField] = {}
    for key in keys:
        v = values.get(key)
        ok = v is not None and v.value is not None and v.verified
        if key == "apaar_id" and consent != "given":
            ok = False
        out[key] = PrintedField(
            key=key,
            label_en=catalog[key].label_en,
            label_te=telugu_text(catalog[key].label_te) or "",
            value=v.value if ok and v is not None else None,
            source=v.source if ok and v is not None else None,
            verified=ok,
            provisional=False,
            fill="identifier",
        )
    return out


def _restricted(
    session: Session, layout: _Layout, student_id: uuid.UUID
) -> tuple[bool, dict[str, str | None]]:
    """Whether the school prints the restricted TC fields and, only then, their values
    (FR-CERT-018; owner decision D15). The values are C3: never logged or audited."""
    if layout.fmt is None or not layout.fmt.restricted:
        return False, {}
    on = tenancy.get_tenant(session).settings.print_restricted_tc_fields
    if not on:
        return False, {}
    values = students.canonical_values(
        session, [student_id], layout.fmt.restricted, include_sensitive=True
    ).get(student_id, {})
    found = {k: (v.value if (v := values.get(k)) else None) for k in layout.fmt.restricted}
    community = found.get("community")
    if community is not None:
        found["community"] = COMMUNITY_LABELS.get(community, community)
    return True, found


def _record(
    session: Session,
    ctx: UserContext,
    student_id: uuid.UUID,
    certificate_type: str,
    layout: _Layout | None = None,
) -> _Record:
    """Read the printed values, enrolments and blockers of one student the caller reaches, for
    ``layout`` (default: what a new certificate of the type gets in this school)."""
    cfg = settings()
    spec = cfg.spec(certificate_type)
    layout = layout or _school_layout(session, certificate_type)
    profile = students.get_profile(session, ctx, student_id)  # 404 outside READ scope
    catalog = {a.key: a for a in students.attribute_catalog(session)}
    # FR-CERT-009: never a restricted (C3) attribute, whatever the configuration says.
    keys = [k for k in layout.printed if k in catalog and catalog[k].classification != "C3"]
    canonical = students.canonical_values(
        session, [student_id], list({*keys, ADMISSION_DATE_KEY, ADMISSION_CLASS})
    ).get(student_id, {})
    joined = canonical.get(ADMISSION_DATE_KEY)
    fields: list[PrintedField] = []
    raw: dict[str, str | None] = {}
    blockers: list[Blocker] = []
    warnings: list[PreviewWarning] = []
    # A child with one recorded parent: the mother's name stands where the father's is asked for
    # (FR-FIT-023); the father's line then prints "—", never an empty one to fill in.
    mother = canonical.get("mother_name")
    mother_only = mother is not None and bool(mother.value)
    for key in keys:
        value = canonical.get(key)
        raw[key] = value.value if value is not None else None
        stands_in = key == "father_name" and raw[key] is None and mother_only
        fields.append(
            PrintedField(
                key=key,
                label_en=catalog[key].label_en,
                label_te=telugu_text(catalog[key].label_te) or "",  # ADR-0036
                value=NOT_PRINTED if stands_in else _format_value(key, raw[key]),
                source=value.source if value is not None else None,
                verified=bool(value and value.verified),
                provisional=bool(value and value.provisional),
            )
        )
        if stands_in:
            continue
        if raw[key] is None and key in layout.required:
            blockers.append(Blocker(code="missing_value", attribute_key=key))
        elif value is not None and value.provisional:
            warnings.append(PreviewWarning(code="provisional_value", attribute_key=key))
    for missing in (k for k in layout.required if k not in catalog):
        blockers.append(Blocker(code="missing_value", attribute_key=missing))
    blockers.extend(
        Blocker(
            code="dq_blocker",
            attribute_key=b.attribute_key,
            finding_id=b.finding_id,
            rule_id=b.rule_id,
        )
        for b in dq.open_blockers(session, student_id, layout.printed)
    )
    # A correction waiting for approval would change a printed value (audit 2026-10-05).
    blockers.extend(
        Blocker(code="change_request_pending", attribute_key=key)
        for key in sorted(changes.pending_attribute_keys(session, student_id, keys))
    )
    structure = _Structure.load(session)
    enrolments = students.enrolment_histories(session, [student_id]).get(student_id, [])
    print_restricted, restricted = _restricted(session, layout, student_id)
    record = _Record(
        spec=spec,
        certificate_type=certificate_type,
        student_id=student_id,
        student_status=profile.status,
        fields=fields,
        raw=raw,
        enrolments=enrolments,
        structure=structure,
        blockers=blockers,
        warnings=warnings,
        layout=layout,
        identifiers=_identifiers(session, student_id, catalog) if layout.fmt is not None else {},
        restricted=restricted,
        print_restricted=print_restricted,
        admitted_on=_iso_date(joined.value if joined is not None else None),
        as_of=_today(session),
    )
    written = canonical.get(ADMISSION_CLASS)
    if written is not None and written.value:
        record = replace(record, register_class=_class_name(structure, written.value))
    if certificate_type == "study":
        record = replace(record, study_years=_study_years(record))
    if structure.current is None:
        blockers.append(Blocker(code="no_current_year"))
    if spec.needs_enrolment:
        if profile.status not in ISSUABLE_STATUSES:
            blockers.append(Blocker(code="student_not_active"))
        elif record.current_enrolment is None:
            blockers.append(Blocker(code="no_enrolment"))
    elif certificate_type in ("study", "conduct") and not enrolments:
        blockers.append(Blocker(code="no_enrolment"))
    return record


def _class_name(structure: _Structure, value: str) -> str:
    """A class written in the record as the school names it (``VI`` -> ``Class VI``)."""
    wanted = value.strip().casefold()
    named = next(
        (c.display_en for c in structure.classes.values() if c.code.casefold() == wanted), None
    )
    # A class the school no longer runs is still a class.
    return named or (f"Class {value.strip()}" if study.class_in_words(value) else value)


def _study_years(record: _Record) -> list[StudyYearOut]:
    structure = record.structure
    return study.study_years(
        students.attended_enrolments(record.enrolments, record.as_of),
        years=structure.years,
        labels={sid: structure.class_labels(sid)[0] for sid in structure.sections},
        class_ids={sid: s.class_id for sid, s in structure.sections.items()},
        classes=list(structure.classes.values()),
        admitted=record.admitted_on,
        admission_class=record.register_class,
    )


def _refuse_blocked(record: _Record) -> None:
    """409 when anything stops issuing: the most specific reason first."""
    if not record.blockers:
        return
    found = {b.code for b in record.blockers}
    if "no_current_year" in found:
        raise NoCurrentYear()
    if found == {"change_request_pending"}:
        raise ChangeRequestPending()
    raise CertificateBlocked()


def _format_preview(record: _Record, *, sensitive: bool) -> list[PrintedField]:
    """A format TC's lines in print order, each with its value now or as a TC input to type
    (US-2001 AC1). A restricted value the school prints is shown only when the caller's
    ``student.read_sensitive`` reaches the student (``sensitive``; ``masked`` otherwise)."""
    fmt = record.layout.fmt
    if fmt is None:  # pragma: no cover - callers check
        return record.fields
    by_key = {f.key: f for f in record.fields}
    out: list[PrintedField] = []
    for line in fmt.lines:
        base: dict[str, Any] = {
            "key": line.key,
            "label_en": line.label_en,
            "label_te": telugu_text(line.label_te) or "",
            "value": None,
            "source": None,
            "verified": False,
            "provisional": False,
        }
        if line.fill == "attribute" and line.attribute in by_key:
            field = by_key[line.attribute]
            out.append(field.model_copy(update={"key": line.key, "label_en": line.label_en}))
            continue
        if line.fill == "input":
            out.append(PrintedField(**base, fill="input"))
        elif line.fill == "derived" and line.derived is not None:
            out.append(
                PrintedField(**{**base, "value": _derived(record, line.derived)}, fill="derived")
            )
        elif line.fill == "identifier" and line.identifier in record.identifiers:
            ident = record.identifiers[line.identifier]
            out.append(ident.model_copy(update={"key": line.key, "label_en": line.label_en}))
        elif line.fill == "restricted" and line.attribute is not None:
            value = record.restricted.get(line.attribute)
            shown = record.print_restricted and sensitive
            out.append(
                PrintedField(
                    **{**base, "value": value if shown else None},
                    fill="restricted",
                    masked=record.print_restricted and value is not None and not shown,
                )
            )
    return out


def _class_shown(record: _Record) -> EnrollmentOut | None:
    """The class a certificate names: where a leaver last studied, else the current class."""
    if record.spec.ends_enrolment:
        return record.last_enrolment
    return record.current_enrolment or record.last_enrolment


def _year_of_class(record: _Record, shown: EnrollmentOut | None, current: str) -> str:
    """The year a bonafide names beside the class: that class's own (FR-DDA-237). ``current``
    (the year of issue) for the other types."""
    if record.certificate_type != "bonafide" or shown is None:
        return current
    return record.structure.year_label(shown.academic_year_id)


def _preview_out(record: _Record, *, sensitive: bool) -> CertificatePreview:
    current = _class_shown(record)
    label = record.structure.class_labels(current.section_id)[0] if current else None
    year = record.structure.current
    layout = record.layout
    return CertificatePreview(
        student_id=record.student_id,
        certificate_type=record.certificate_type,
        requires_approval=record.spec.requires_approval,
        fields=_format_preview(record, sensitive=sensitive)
        if layout.fmt is not None
        else record.fields,
        class_label=label,
        academic_year_label=_year_of_class(record, current, year.label)
        if year is not None
        else None,
        blockers=record.blockers,
        warnings=record.warnings,
        can_issue=not record.blockers,
        format_key=layout.format_key,
        format_version=layout.format_version,
        study_years=record.study_years,
        ask_admission_class=_asks_admission_class(record),
    )


def _asks_admission_class(record: _Record) -> bool:
    return (
        record.certificate_type == "transfer"
        and record.register_class is None
        and _admitted_before_records(record)
    )


def _office_note(choice: str) -> OfficeNoteOut | None:
    note = settings().office_notes.get(choice)
    return OfficeNoteOut(text=note.text, verified=note.verified) if note is not None else None


def _note_input(layout: _Layout, choice: str) -> str | None:
    """The text input that must be filled with ``choice`` ("other": the words that are printed),
    when the layout has it (FR-FIT-023)."""
    key = settings().note_required.get(choice)
    return key if key is not None and key in layout.inputs else None


def _choice_label(layout: _Layout, value: str) -> tuple[str, str]:
    label = (
        layout.fmt.choice_label(value)
        if layout.fmt is not None
        else settings().choice_labels.get(value)
    )
    return (label.en, label.te) if label is not None else (value, value)


def _inputs_out(layout: _Layout) -> list[InputOut]:
    labels: dict[str, tuple[str, str]] = {}
    if layout.fmt is not None:
        labels = {
            ln.input: (ln.label_en, ln.label_te) for ln in layout.fmt.lines if ln.input is not None
        }
    else:
        labels = {k: (v.en, v.te) for k, v in settings().detail_labels.items()}
    out: list[InputOut] = []
    for name, inp in layout.inputs.items():
        en, te = labels.get(name, (name, name))
        out.append(
            InputOut(
                key=name,
                label_en=en,
                label_te=telugu_text(te) or "",
                kind=inp.kind,
                required=inp.required,
                max_length=inp.max_length,
                max_value=inp.max_value,
                choices=[
                    ChoiceOut(
                        value=c,
                        label_en=_choice_label(layout, c)[0],
                        label_te=telugu_text(_choice_label(layout, c)[1]) or "",
                        office_note=_office_note(c),
                        note_required=_note_input(layout, c) is not None,
                    )
                    for c in inp.choices
                ],
            )
        )
    return out


def types_catalog(session: Session) -> list[CertificateTypeOut]:
    """Certificate types with their inputs and labels (``config.yaml``); the transfer
    certificate in the school's chosen format (FR-CERT-015)."""
    cfg = settings()
    out: list[CertificateTypeOut] = []
    for key, spec in cfg.types.items():
        layout = _school_layout(session, key)
        out.append(
            CertificateTypeOut(
                key=key,
                label_en=spec.label_en,
                label_te=telugu_text(spec.label_te) or "",  # empty while hidden (ADR-0036)
                requires_approval=spec.requires_approval,
                ends_enrolment=spec.ends_enrolment,
                printed=list(layout.printed),
                inputs=_inputs_out(layout),
                format_key=layout.format_key,
                format_version=layout.format_version,
                format_verified=(
                    None
                    if layout.format_key is None
                    else (layout.fmt.verified if layout.fmt is not None else True)
                ),
            )
        )
    return out


def formats_catalog() -> list[CertificateFormatOut]:
    """Every TC format a school may choose, with its lines, inputs, sources and whether a school
    confirmed it (``GET /certificates/formats``; FR-CERT-015, owner decision D3)."""
    cfg = settings()
    spec = cfg.spec("transfer")
    generic = _layout("transfer", tc_formats.GENERIC_KEY)
    out = [
        CertificateFormatOut(
            key=tc_formats.GENERIC_KEY,
            version=tc_formats.GENERIC_VERSION,
            certificate_type="transfer",
            label_en="Generic transfer certificate",
            label_te=telugu_text("సాధారణ బదిలీ ధృవీకరణ పత్రం") or "",
            builtin=True,
            verified=True,
            sources=[],
            notes="The SchoolOS layout: the record's values, the details typed when the "
            "certificate is prepared, then blank lines to fill by hand.",
            lines=[
                *(
                    FormatLineOut(
                        key=k, label_en=k, label_te="", fill="attribute", restricted=False
                    )
                    for k in spec.printed
                ),
                *(
                    FormatLineOut(
                        key=k,
                        label_en=cfg.detail_labels[k].en,
                        label_te=telugu_text(cfg.detail_labels[k].te) or "",
                        fill="input",
                        restricted=False,
                    )
                    for k in spec.inputs
                ),
                *(
                    FormatLineOut(
                        key=k,
                        label_en=cfg.blank_labels[k].en,
                        label_te=telugu_text(cfg.blank_labels[k].te) or "",
                        fill="blank",
                        restricted=False,
                    )
                    for k in spec.official_format_todo
                ),
            ],
            inputs=_inputs_out(generic),
        )
    ]
    for fmt in tc_formats.formats().values():
        out.append(
            CertificateFormatOut(
                key=fmt.key,
                version=fmt.version,
                certificate_type=fmt.certificate_type,
                label_en=fmt.label_en,
                label_te=telugu_text(fmt.label_te) or "",
                builtin=False,
                verified=fmt.verified,
                sources=[FormatSourceOut(title=s.title, url=s.url) for s in fmt.sources],
                notes=fmt.notes,
                lines=[
                    FormatLineOut(
                        key=ln.key,
                        label_en=ln.label_en,
                        label_te=telugu_text(ln.label_te) or "",
                        fill=ln.fill,
                        restricted=ln.fill == "restricted",
                    )
                    for ln in fmt.lines
                ],
                inputs=_inputs_out(_layout("transfer", fmt.key)),
            )
        )
    return out


def preview(
    session: Session, ctx: UserContext, student_id: uuid.UUID, certificate_type: str
) -> CertificatePreview:
    """What the certificate would print now, with blockers and warnings (US-1101 AC1-AC4;
    permission ``certificate.issue``; 404 outside scope). Nothing is written or audited."""
    if not _in_reach(_reach(session, ctx, [ISSUE]), student_id):
        raise NotFound("Student not found")
    record = _record(session, ctx, student_id, certificate_type)
    # SEC-015: restricted values only where the caller's read_sensitive reaches this student.
    sensitive = record.print_restricted and _in_reach(
        _reach(session, ctx, [STUDENT_SENSITIVE]), student_id
    )
    out = _preview_out(record, sensitive=sensitive)
    if certificate_type == "transfer":
        out = out.model_copy(
            update={
                "fee_note": _fee_note(session, ctx, student_id),
                "input_suggestions": _input_suggestions(session, record, student_id),
            }
        )
    return out


def _input_suggestions(
    session: Session, record: _Record, student_id: uuid.UUID
) -> list[TcInputSuggestion]:
    """FT-08 (FR-YRE-014..FR-YRE-016): "From SchoolOS" values for the TC inputs the school's
    format asks for (AP TC: qualified for promotion, working days, days attended), from the
    confirmed annual result and the attendance register. Only inputs the layout has, and only
    choices it accepts; the person may change them, and nothing is filled in silently."""
    inputs = record.layout.inputs
    today = _today(session)
    # FO-09 (FR-CERT-028, FR-CERT-029): the open TC request and the latest conduct certificate.
    asked = tc_request_hooks.suggestions(session, student_id, today)
    # The result and the days are of the year the child left in (FR-YEAR-007).
    leaving = next((_iso_date(value) for key, value, _ in asked if key == "leaving_date"), None)
    found_all: list[tuple[str, str, str]] = [
        (f.key, f.value, f.source)
        for f in academics.tc_suggestions(session, student_id, today=leaving or today)
    ]
    found_all.extend(asked)
    found_all.extend(_class_suggestions(session, record, found_all, today))
    out: list[TcInputSuggestion] = []
    for key, value, source in found_all:
        spec = inputs.get(key)
        if spec is None or (spec.kind == "choice" and value not in spec.choices):
            continue
        out.append(TcInputSuggestion.model_validate({"key": key, "value": value, "source": source}))
    return out


# What a whole class has in common on its transfer certificates (FR-FIT-027). Never conduct, marks
# of identification or attendance: those are about one child.
_CLASS_INPUTS: Final = ("languages_studied", "medium", "subjects_studied")
# Record attribute -> TC input; an attribute the school's records do not have is simply absent.
_OWN_INPUTS: Final = {
    "identification_mark_1": "identification_mark_1",
    "identification_mark_2": "identification_mark_2",
    "exam_medium": "medium",
}
_CLASS_LOOK_BACK: Final = dt.timedelta(days=120)
_CLASS_ROWS: Final = 30


def _class_suggestions(
    session: Session, record: _Record, found: Sequence[tuple[str, str, str]], today: dt.date
) -> list[tuple[str, str, str]]:
    """The rest a clerk would type again and again in May (FR-FIT-027): the class's languages,
    medium and subjects from the last TC prepared for that class; the next class after a
    confirmed promotion; today as the day of application when no request was logged. The leaving
    date and reason are the class's own only when the class finished the course together."""
    have = {key for key, _, _ in found}
    out: list[tuple[str, str, str]] = []
    # What the child's own record already says, where the school keeps it.
    own = students.canonical_values(session, [record.student_id], _OWN_INPUTS).get(
        record.student_id, {}
    )
    for key, target in _OWN_INPUTS.items():
        value = own.get(key)
        if value is not None and value.value and target not in have:
            text = f"medium_{value.value}" if target == "medium" else value.value
            out.append((target, text, "record"))
            have.add(target)
    last = record.last_enrolment
    section = record.structure.sections.get(last.section_id) if last is not None else None
    if last is not None and section is not None:
        rows = [
            r
            for r in repo.recent_transfers(
                session,
                record.layout.format_key or tc_formats.GENERIC_KEY,
                since=_now(session) - _CLASS_LOOK_BACK,
                limit=_CLASS_ROWS,
            )
            if r.student_id != record.student_id
        ]
        histories = students.enrolment_histories(session, {r.student_id for r in rows})
        for row in rows:
            theirs = histories.get(row.student_id, [])
            sections = [
                record.structure.sections.get(e.section_id)
                for e in theirs
                if e.academic_year_id == last.academic_year_id
            ]
            if not any(s is not None and s.class_id == section.class_id for s in sections):
                continue
            typed = {str(k): str(v) for k, v in (row.inputs or {}).items()}
            keys: tuple[str, ...] = _CLASS_INPUTS
            if typed.get("leaving_reason") == "course_completed":
                keys = (*keys, "leaving_date", "leaving_reason", "last_exam_result")
            out.extend((k, typed[k], "same_class") for k in keys if typed.get(k) and k not in have)
            break
        if ("promotion", "promoted", "year_result") in found:
            order = sorted(
                (c for c in record.structure.classes.values() if c.archived_at is None),
                key=lambda c: c.sort_order,
            )
            at = next((n for n, c in enumerate(order) if c.id == section.class_id), None)
            if at is not None and at + 1 < len(order):
                out.append(("promoted_to_class", order[at + 1].display_en, "year_result"))
    if "application_date" not in have:
        out.append(("application_date", today.isoformat(), "today"))
    return out


FINANCE_READ: Final = "finance.read"


def _fee_note(session: Session, ctx: UserContext, student_id: uuid.UUID) -> TcFeeNote | None:
    """FR-CERT-025 (US-2005; ADR-0042 decision 13; D16): the outstanding balance as a note for
    a caller holding ``finance.read`` school-wide while fees are on; ``None`` otherwise or
    without a fee account. Information only: it never enters ``fields``, ``blockers`` or the
    frozen content, so it is never printed and never stops issue or approval (FR-FEE-030)."""
    if not (ctx.has(FINANCE_READ) and ctx.scope_for(FINANCE_READ).school_wide):
        return None
    if not fees.enabled(session, ctx.tenant_id):
        return None
    found = fees.student_position(session, student_id)  # every year (FR-FYR-006)
    if found is None or found.balance <= 0:
        return None
    return TcFeeNote(
        balance=found.balance,
        overdue=found.overdue,
        oldest_due_on=found.oldest_due_on,
        last_payment_on=found.last_payment_on,
        account_id=found.account_id,
    )


# --- inputs --------------------------------------------------------------------------------------


def _clean_date(value: str, today: dt.date) -> tuple[str | None, str | None]:
    try:
        day = dt.date.fromisoformat(value)
    except ValueError:
        return None, "invalid_date"
    return (None, "date_in_future") if day > today else (day.isoformat(), None)


def _clean_number(inp: InputSpec, value: str) -> tuple[str | None, str | None]:
    """A whole number 0..max_value (format TC inputs such as working days)."""
    if not value.isascii() or not value.isdigit() or len(value) > 6:
        return None, "invalid_number"
    number = int(value)
    if inp.max_value is not None and number > inp.max_value:
        return None, "too_large"
    return str(number), None


def _clean_input(inp: InputSpec, value: str, today: dt.date) -> tuple[str | None, str | None]:
    """One input (NFC-normalised): (clean value, None) or (None, error code)."""
    value = nfc(value)
    if contains_full_aadhaar(value):
        return None, AADHAAR_CODE
    if inp.kind == "choice":
        return (value, None) if value in inp.choices else (None, "invalid_choice")
    if inp.kind == "date":
        return _clean_date(value, today)
    if inp.kind == "number":
        return _clean_number(inp, value)
    if inp.max_length is not None and len(value) > inp.max_length:
        return None, "too_long"
    return value, None


def _clean_inputs(
    session: Session, inputs: Mapping[str, InputSpec], raw: Mapping[str, str], record: _Record
) -> dict[str, str]:
    """The type's (or the TC format's) inputs, checked against their spec (field-level 422
    codes; FR-CERT-016: lengths, dates, choices, Aadhaar refusal)."""
    inputs = {**inputs, **study.earlier_inputs(record.study_years)}  # FR-FIT-022
    if _asks_admission_class(record):
        inputs[ADMISSION_CLASS] = study.EARLIER_INPUT
    errors = [_error(f"inputs.{key}", "unknown_input") for key in raw if key not in inputs]
    clean: dict[str, str] = {}
    today = _today(session)
    for key, inp in inputs.items():
        value = (raw.get(key) or "").strip()
        if not value:
            if inp.required:
                errors.append(_error(f"inputs.{key}", "missing"))
            continue
        good, code = _clean_input(inp, value, today)
        if code is not None:
            key_msg = "errors.aadhaar_last4_only" if code == AADHAAR_CODE else None
            errors.append(_error(f"inputs.{key}", code, key_msg))
        elif good is not None:
            clean[key] = good
            note = _note_input(record.layout, good) if inp.kind == "choice" else None
            if note is not None and not (raw.get(note) or "").strip():
                errors.append(_error(f"inputs.{note}", "missing"))
    leaving = clean.get("leaving_date")
    if leaving is not None:
        day = dt.date.fromisoformat(leaving)
        admitted = record.raw.get("admission_date")
        classes = record.enrolments
        if record.spec.ends_enrolment:
            stay = transfer_stay(session, record.student_id)
            cancelled = repo.cancelled_leaving_dates(session, record.student_id, stay)
            classes = students.as_before_cancelled_tc(classes, cancelled)
        if (
            admitted is not None and day < dt.date.fromisoformat(admitted)
        ) or students.left_before_joining(classes, day, today=today):
            errors.append(_error("inputs.leaving_date", "leaving_date_before_enrolment"))
    worked, attended = clean.get("working_days"), clean.get("days_attended")
    if worked is not None and attended is not None and int(attended) > int(worked):
        # FR-CERT-016: a frozen TC never prints more days attended than working days.
        errors.append(_error("inputs.days_attended", "too_large"))
    if errors:
        raise ValidationFailed(errors)
    return clean


# --- content (frozen at issue) -------------------------------------------------------------------


def _letterhead(session: Session) -> dict[str, str]:
    tenant = tenancy.get_tenant(session)
    head = tenant.settings.certificate_letterhead
    return {
        "school_name_en": tenant.name,
        "school_name_te": head.school_name_te,
        "school_address_en": head.address_en,
        "school_address_te": head.address_te,
        "school_affiliation": head.affiliation,
        "school_place": head.place,
        "school_contact": head.contact,
    }


def _iso_date(value: str | None) -> dt.date | None:
    try:
        return dt.date.fromisoformat(value) if value else None
    except ValueError:
        return None


def _before_first_year(
    structure: _Structure, first: EnrollmentOut | None, admitted: dt.date | None
) -> bool:
    """The child joined the school in a year SchoolOS has no enrolment of (FR-LIVE-014): the
    admission date is before the academic year of the earliest enrolment. The class the child was
    admitted to is then not known here, and is never guessed from the first imported class."""
    year = structure.years.get(first.academic_year_id) if first is not None else None
    return year is not None and admitted is not None and admitted < year.starts_on


def _admitted_before_records(record: _Record) -> bool:
    first = record.enrolments[0] if record.enrolments else None
    return _before_first_year(record.structure, first, record.admitted_on)


def _both(en: str, te: str) -> str:
    """``English / Telugu``; English only while Telugu is hidden (ADR-0036)."""
    return en if not te or te == en or not telugu_enabled() else f"{en} / {te}"


def _class_and_year(record: _Record, enrolment: EnrollmentOut | None) -> tuple[str, str]:
    if enrolment is None:
        return ("—", "—")
    en, te = record.structure.class_labels(enrolment.section_id)
    year = record.structure.year_label(enrolment.academic_year_id)
    return (f"{en} ({year})", f"{te} ({year})")


def _details(
    record: _Record, inputs: Mapping[str, str], cfg: CertificatesConfig
) -> list[ContentLine]:
    labels = cfg.detail_labels
    lines: list[ContentLine] = []

    def add(key: str, value: str | None) -> None:
        label = labels.get(key)
        lines.append(
            ContentLine(
                key=key,
                label_en=label.en if label else key,
                label_te=label.te if label else key,
                value=value,
            )
        )

    first = record.enrolments[0] if record.enrolments else None
    last = _class_shown(record)
    first_en, first_te = _class_and_year(record, first)
    last_en, last_te = _class_and_year(record, last)
    if record.certificate_type == "transfer":
        known = first is not None and not _admitted_before_records(record)
        add(
            ADMISSION_CLASS,
            _both(first_en, first_te)
            if known
            else record.register_class or inputs.get(ADMISSION_CLASS) or None,
        )
        add("class_at_leaving", _both(last_en, last_te) if last else None)
        dob = record.raw.get("dob")
        add("dob_in_words", templates.date_in_words(dt.date.fromisoformat(dob)) if dob else None)
        add("leaving_date", templates.format_date(dt.date.fromisoformat(inputs["leaving_date"])))
        for key in ("leaving_reason", "promotion", "conduct"):
            choice = cfg.choice_labels[inputs[key]]
            add(key, _both(choice.en, choice.te))
        add("remarks", inputs.get("remarks") or "—")
        return lines
    # Promoted and waiting for the new year: still studying here.
    studying = last is not None and bool(record.active_enrolments)
    if _admitted_before_records(record) and record.admitted_on is not None:
        # From the admission date of the register, not from the first class SchoolOS knows.
        first_en = first_te = templates.format_date(record.admitted_on)
    add("study_from", first_en)
    add("study_to", f"{last_en}, still studying" if studying else last_en)
    lines.append(ContentLine(key="study_from_te", label_en="", label_te="", value=first_te))
    lines.append(
        ContentLine(
            key="study_to_te",
            label_en="",
            label_te="",
            value=f"{last_te}, ప్రస్తుతం చదువుతున్నారు" if studying else last_te,
        )
    )
    # v3 (FR-FIT-020): what the sentence says beside the printed fields.
    relation = {"male": "son", "female": "daughter"}.get(record.raw.get("gender") or "")
    if relation is not None:
        lines.append(ContentLine(key="relation", label_en="", label_te="", value=relation))
    born = _iso_date(record.raw.get("dob"))
    if born is not None:
        add("dob_in_words", templates.date_in_words(born))
    if record.certificate_type == "bonafide":
        purpose = cfg.choice_labels[inputs["purpose"]]
        note = inputs.get("purpose_note")
        if note and _note_input(record.layout, inputs["purpose"]) is not None:
            purpose, note = purpose.model_copy(update={"en": note, "te": note}), None
        add("purpose", f"{purpose.en} ({note})" if note else purpose.en)
        lines.append(
            ContentLine(
                key="purpose_te",
                label_en="",
                label_te="",
                value=f"{purpose.te} ({note})" if note else purpose.te,
            )
        )
        return lines
    if inputs.get("conduct"):  # a conduct certificate, or a study and conduct certificate
        conduct = cfg.choice_labels[inputs["conduct"]]
        add("conduct", conduct.en.lower())
        lines.append(ContentLine(key="conduct_te", label_en="", label_te="", value=conduct.te))
    if inputs.get("purpose_note"):
        add("purpose_note", inputs["purpose_note"])
    return lines


def _derived(record: _Record, name: str) -> str | None:
    """A value worked out from the record for a format line (dob_in_words, admission_class,
    class_at_leaving)."""
    if name == "dob_in_words":
        dob = record.raw.get("dob")
        return templates.date_in_words(dt.date.fromisoformat(dob)) if dob else None
    if name == "admission_class" and _admitted_before_records(record):
        return record.register_class
    enrolment = (
        (record.enrolments[0] if record.enrolments else None)
        if name == "admission_class"
        else record.last_enrolment
    )
    if enrolment is None:
        return None
    if name == "class_at_leaving_words":
        section = record.structure.sections.get(enrolment.section_id)
        klass = record.structure.classes.get(section.class_id) if section is not None else None
        return (study.class_in_words(klass.code) or klass.display_en) if klass else None
    en, te = _class_and_year(record, enrolment)
    return _both(en, te)


def _input_text(layout: _Layout, key: str, value: str | None) -> str | None:
    """A typed input as printed: a choice's label, a date as DD/MM/YYYY, text as typed."""
    if value is None or value == "":
        return None
    spec = layout.inputs.get(key)
    if spec is not None and spec.kind == "choice":
        return _both(*_choice_label(layout, value))
    if spec is not None and spec.kind == "date":
        return templates.format_date(dt.date.fromisoformat(value))
    return value


NOT_PRINTED: Final = "—"
# A restricted value the school prints, on a draft print view for a reader whose
# ``student.read_sensitive`` does not reach the student (SEC-015; D56).
RESTRICTED_MASK: Final = "••••• (restricted)"


def _format_lines(
    record: _Record, inputs: Mapping[str, str], *, mask_restricted: bool = False
) -> list[ContentLine]:
    """The printed lines of a format TC in order (FR-CERT-015..018). Optional inputs left empty
    and restricted lines the school does not print stay ``None`` (a labelled blank to fill by
    hand); an identifier that may not be printed is "—" (never a blank to fill in). With
    ``mask_restricted`` (a draft print view outside the reader's ``read_sensitive`` reach) a
    printed restricted value is shown as ``RESTRICTED_MASK``, never its value."""
    fmt = record.layout.fmt
    if fmt is None:  # pragma: no cover - callers check
        return []
    by_key = {f.key: f for f in record.fields}
    out: list[ContentLine] = []
    for line in fmt.lines:
        value: str | None = None
        if line.fill == "attribute" and line.attribute in by_key:
            value = by_key[line.attribute].value
        elif line.fill == "input" and line.input is not None:
            value = _input_text(record.layout, line.input, inputs.get(line.input))
        elif line.fill == "derived" and line.derived is not None:
            value = _derived(record, line.derived)
            if value is None and line.derived == ADMISSION_CLASS:
                value = inputs.get(ADMISSION_CLASS) or None
        elif line.fill == "identifier" and line.identifier is not None:
            ident = record.identifiers.get(line.identifier)
            value = ident.value if ident is not None and ident.value else NOT_PRINTED
        elif line.fill == "restricted" and line.attribute is not None and record.print_restricted:
            value = record.restricted.get(line.attribute)
            if mask_restricted and value is not None:
                value = RESTRICTED_MASK
        out.append(
            ContentLine(key=line.key, label_en=line.label_en, label_te=line.label_te, value=value)
        )
    return out


def _known_blank(session: Session, key: str) -> str | None:
    """A line of the official form the school can write once in its letterhead (FR-FIT-022)."""
    if key != "place_of_study_district_mandal":
        return None
    return tenancy.get_tenant(session).settings.certificate_letterhead.mandal_district or None


def _build_content(
    session: Session,
    record: _Record,
    inputs: Mapping[str, str],
    *,
    serial: str,
    year: AcademicYearOut,
    issued_on: dt.date,
    mask_restricted: bool = False,
) -> CertificateContent:
    cfg = settings()
    spec = record.spec
    fmt = record.layout.fmt
    leaving = _iso_date(inputs.get("leaving_date")) if spec.ends_enrolment else None
    if leaving is not None:
        record = replace(record, as_of=min(leaving, record.as_of))
    current = _class_shown(record)
    class_en, class_te = (
        record.structure.class_labels(current.section_id) if current else (None, None)
    )
    details: list[ContentLine]
    blanks: list[ContentLine]
    if fmt is not None:
        # A format TC prints every line in the format's order (FR-CERT-015/016).
        fields = _format_lines(record, inputs, mask_restricted=mask_restricted)
        details, blanks = [], []
        title_en, title_te = fmt.title_en, fmt.title_te
    else:
        fields = [
            ContentLine(key=f.key, label_en=f.label_en, label_te=f.label_te, value=f.value)
            for f in record.fields
        ]
        details = _details(record, inputs, cfg)
        blanks = [
            ContentLine(
                key=key,
                label_en=cfg.blank_labels[key].en,
                label_te=cfg.blank_labels[key].te,
                value=_known_blank(session, key),
            )
            for key in spec.official_format_todo
        ]
        title_en, title_te = spec.label_en, spec.label_te
        for key, title in spec.title_with.items():
            if inputs.get(key):
                title_en, title_te = title.en, title.te
    content = CertificateContent(
        certificate_type=record.certificate_type,
        title_en=title_en,
        title_te=title_te,
        serial=serial,
        academic_year_label=_year_of_class(record, current, year.label),
        issued_on=issued_on,
        student_name=record.raw.get("full_name") or "—",
        admission_no=record.raw.get("admission_no") or "—",
        class_label_en=class_en,
        class_label_te=class_te,
        fields=fields,
        details=details,
        blanks=blanks,
        study_years=study.printed_years(record.study_years, inputs),
        logo_document_id=academics.letterhead_logo_id(session),
        **_letterhead(session),
    )
    # English first (ADR-0036): a certificate issued while Telugu is hidden is English only,
    # and that is what is frozen and hashed.
    return templates.shown(content)


def _content_json(content: CertificateContent) -> tuple[dict[str, Any], bytes]:
    data: dict[str, Any] = content.model_dump(mode="json")
    canonical = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return data, hashlib.sha256(canonical.encode("utf-8")).digest()


def _content_of(row: Certificate) -> CertificateContent | None:
    return CertificateContent.model_validate(row.content) if row.content is not None else None


def _draft_digest(
    session: Session,
    row: Certificate,
    *,
    record: _Record | None,
    original: Certificate | None,
) -> str | None:
    """SHA-256 (hex) of what the pending ``row`` would print if approved now, with the serial
    number and issue date left out (A-11): a duplicate prints its original's frozen content; an
    original is built from ``record``. ``None`` when it cannot be built (no current year)."""
    if original is not None:
        return original.content_sha256.hex() if original.content_sha256 is not None else None
    if record is None or record.structure.current is None:
        return None
    content = _build_content(
        session,
        record,
        {str(k): str(v) for k, v in (row.inputs or {}).items()},
        serial=DRAFT_SERIAL,
        year=record.structure.current,
        issued_on=DRAFT_DAY,
    )
    return _content_json(content)[1].hex()


def _draft_content(
    session: Session, ctx: UserContext, row: Certificate, record: _Record
) -> CertificateContent | None:
    """What a pending request would print now, for a person to read. SEC-015 (D56): a draft shows
    the restricted values the school prints only where the reader's ``read_sensitive`` reaches
    this student, as the preview does."""
    if record.structure.current is None:
        return None
    sensitive = record.print_restricted and _in_reach(
        _reach(session, ctx, [STUDENT_SENSITIVE]), row.student_id
    )
    return _build_content(
        session,
        record,
        {str(k): str(v) for k, v in (row.inputs or {}).items()},
        serial=DRAFT_SERIAL,
        year=record.structure.current,
        issued_on=_today(session),
        mask_restricted=not sensitive,
    )


def _draft(
    session: Session, ctx: UserContext, row: Certificate
) -> tuple[str | None, CertificateContent | None]:
    """The draft fingerprint of a pending request and what it would print, for ``GET
    /certificates/{id}`` (A-11, FR-FIT-026)."""
    if row.status != "pending":
        return None, None
    if row.original_certificate_id is not None:
        original = repo.get_certificate(session, row.original_certificate_id)
        content = _content_of(original) if original is not None else None
        return (
            _draft_digest(session, row, record=None, original=original),
            templates.shown(content) if content is not None else None,
        )
    record = _record(session, ctx, row.student_id, row.certificate_type, _row_layout(row))
    return (
        _draft_digest(session, row, record=record, original=None),
        _draft_content(session, ctx, row, record),
    )


# --- outputs -------------------------------------------------------------------------------------


def _names(
    session: Session, rows: Sequence[Certificate]
) -> dict[uuid.UUID, tuple[str | None, str | None]]:
    """(name, admission number) per student: the frozen content for issued certificates, the
    current canonical values for requests (C2)."""
    out: dict[uuid.UUID, tuple[str | None, str | None]] = {}
    wanted = {r.student_id for r in rows if r.content is None}
    if wanted:
        values = students.canonical_values(session, wanted, ["full_name", "admission_no"])
        for sid, per in values.items():
            name = per.get("full_name")
            adm = per.get("admission_no")
            out[sid] = (name.value if name else None, adm.value if adm else None)
    return out


def _out(
    ctx: UserContext,
    row: Certificate,
    names: Mapping[uuid.UUID, tuple[str | None, str | None]],
    *,
    draft_sha256: str | None = None,
    draft: CertificateContent | None = None,
) -> CertificateOut:
    spec = settings().spec(row.certificate_type)
    content = _content_of(row)
    pending = row.status == "pending"
    mine = row.requested_by == ctx.membership_id
    name: str | None
    adm: str | None
    if content is not None:
        name, adm = content.student_name, content.admission_no
    else:
        name, adm = names.get(row.student_id, (None, None))
    return CertificateOut(
        id=row.id,
        student_id=row.student_id,
        certificate_type=row.certificate_type,
        status=row.status,
        requires_approval=spec.requires_approval,
        inputs={str(k): str(v) for k, v in (row.inputs or {}).items()},
        format_key=(row.format_key or tc_formats.GENERIC_KEY)
        if row.certificate_type == "transfer"
        else None,
        format_version=(row.format_version or tc_formats.GENERIC_VERSION)
        if row.certificate_type == "transfer"
        else None,
        original_certificate_id=row.original_certificate_id,
        duplicate_no=row.duplicate_no,
        duplicate_reason=row.duplicate_reason,
        academic_year_id=row.academic_year_id,
        serial=content.serial if content is not None else None,
        student_name=name,
        admission_no=adm,
        # The frozen record is kept whole; its Telugu is not shown while hidden (ADR-0036).
        content=templates.shown(content) if content is not None else None,
        requested_by=row.requested_by,
        requested_at=row.requested_at,
        decided_by=row.decided_by,
        decided_at=row.decided_at,
        decision_note=row.decision_note,
        issued_by=row.issued_by,
        issued_at=row.issued_at,
        cancelled_by=row.cancelled_by,
        cancelled_at=row.cancelled_at,
        cancel_reason=row.cancel_reason,
        document_id=row.document_id,
        pdf_status=row.pdf_status,
        version=row.version,
        draft_sha256=draft_sha256,
        draft=draft,
        paper_choice=row.template_version not in paper.OLD_VERSIONS,
        can_approve=pending and spec.requires_approval and ctx.has(APPROVE) and not mine,
        can_withdraw=pending and mine and ctx.has(ISSUE),
        can_cancel=row.status == "issued" and ctx.has(APPROVE),
        can_duplicate=row.status == "issued" and ctx.has(ISSUE),
    )


def _one(session: Session, ctx: UserContext, row: Certificate) -> CertificateOut:
    return _out(ctx, row, _names(session, [row]))


# --- verification codes (R2; ADR-0045, ADR-0047; FR-CERT-019..024) ----------------------------

_CODE_ATTEMPTS: Final = 3


def verify_base_url() -> str | None:
    """The verification host's origin (``SOS_VERIFY_BASE_URL``, D29), ``None`` while off."""
    value = get_settings().verify_base_url
    return value.rstrip("/") if value else None


def verify_url(code: str) -> str | None:
    """The link printed as a QR: ``{SOS_VERIFY_BASE_URL}/v/{code}`` (FR-CERT-020)."""
    base = verify_base_url()
    return f"{base}/v/{code}" if base else None


def _create_verification(
    session: Session,
    ctx: UserContext,
    certificate_id: uuid.UUID,
    *,
    reason: str,
    note: str | None = None,
) -> CertificateVerification:
    """A fresh code and its ``cert_verify`` public handle, in the caller's transaction
    (FR-CERT-019). The code is random (80 bits) and never derived from the certificate; the
    handle stores only its SHA-256. Neither the code nor the hash goes into audit or logs."""
    for _ in range(_CODE_ATTEMPTS):
        code = codes.new_code()
        try:
            handle = public.issue_handle(
                session,
                kind=VERIFY_KIND,
                target_type=VERIFY_TARGET,
                target_id=certificate_id,
                key=code,
                created_by=ctx.user_id,
            )
        except public.HandleKeyInUse:  # pragma: no cover - 80-bit collision
            continue
        with _db_errors():
            row = repo.insert_verification(
                session,
                id=new_id(),
                tenant_id=repo.current_tenant_id(session),
                certificate_id=certificate_id,
                code=code,
                handle_id=handle.handle_id,
                created_reason=reason,
                created_note=note,
                created_by=ctx.membership_id,
            )
        _audit(
            session,
            action="certificate.verification_added",
            resource_id=certificate_id,
            summary={"verification_id": row.id, "created_reason": reason},
        )
        return row
    raise Conflict(
        "Try again in a moment.", code="verification_code_unavailable"
    )  # pragma: no cover


def _verification_mark(session: Session, row: Certificate) -> templates.VerificationMark | None:
    """The verification block of a certificate's page: its live code, when verification is on
    (FR-CERT-020). Drafts never carry one."""
    if row.status not in ("issued", "cancelled"):
        return None
    live = repo.live_verifications(session, [row.id]).get(row.id)
    url = verify_url(live.code) if live is not None else None
    if live is None or url is None:
        return None
    host = url.split("://", 1)[1].rsplit("/v/", 1)[0]
    return templates.VerificationMark(
        code=codes.grouped(live.code),
        host=host,
        qr_svg=qr.qr_svg(url, label=f"QR code to check this certificate at {host}/v"),
    )


def _verification_out(
    ctx: UserContext, row: Certificate, rows: Sequence[CertificateVerification]
) -> VerificationOut:
    current = next((v for v in rows if v.withdrawn_at is None), rows[0] if rows else None)
    issued = row.status == "issued"
    can_approve = ctx.has(APPROVE)
    if current is None:
        return VerificationOut(
            certificate_id=row.id,
            status="none",
            code=None,
            url=None,
            created_reason=None,
            created_at=None,
            check_count=0,
            last_checked_at=None,
            withdrawn_at=None,
            withdraw_reason=None,
            version=0,
            can_add=issued and can_approve,
            can_withdraw=False,
        )
    live = current.withdrawn_at is None
    reason: Any = current.created_reason
    return VerificationOut(
        certificate_id=row.id,
        status="active" if live else "withdrawn",
        code=codes.grouped(current.code),
        url=verify_url(current.code),
        created_reason=reason,
        created_at=current.created_at,
        check_count=current.check_count,
        last_checked_at=current.last_checked_at,
        withdrawn_at=current.withdrawn_at,
        withdraw_reason=current.withdraw_reason,
        version=current.version,
        can_add=False,
        can_withdraw=live and can_approve,
    )


def _clean_verification_reason(value: str | None) -> str:
    text = nfc(value or "").strip()
    if not text:
        raise ValidationFailed([_error("reason", "missing")])
    if contains_full_aadhaar(text):
        raise ValidationFailed(
            [_error("reason", AADHAAR_CODE, "errors.aadhaar_last4_only")], detail=AADHAAR_DETAIL
        )
    if len(text) < settings().reason_min_length:
        raise ValidationFailed([_error("reason", "too_short")])
    if len(text) > settings().verification_reason_max_length:
        raise ValidationFailed([_error("reason", "too_long")])
    return text


def get_verification(
    session: Session, ctx: UserContext, certificate_id: uuid.UUID
) -> VerificationOut:
    """The certificate's verification code with its check count (US-2004 AC1; read, issue or
    approve permission; 404 outside scope). ``status`` ``none`` for certificates without one."""
    row = _load(session, ctx, certificate_id, permissions=_READERS)
    return _verification_out(ctx, row, repo.verifications_of(session, row.id))


def add_verification(
    session: Session, ctx: UserContext, certificate_id: uuid.UUID, data: VerificationReasonIn
) -> VerificationOut:
    """Add a code to a certificate issued before R2 (FR-CERT-023a; ``certificate.approve``,
    step-up, reason 10..500). The original paper cannot show it: the next duplicate carries a
    code of its own. Errors: 404; 428; 409 ``certificate_not_issued`` /
    ``verification_exists`` (it has, or had, a code). Audit
    ``certificate.verification_added``."""
    row = _load(session, ctx, certificate_id, permissions=[APPROVE], lock=True)
    _require_recent_mfa(ctx)
    reason = _clean_verification_reason(data.reason)
    if row.status != "issued" or _void(session, row):
        raise CertificateNotIssued()
    if repo.verifications_of(session, row.id, lock=True):
        raise VerificationExists()
    _create_verification(session, ctx, row.id, reason="added_later", note=reason)
    return _verification_out(ctx, row, repo.verifications_of(session, row.id))


def withdraw_verification(
    session: Session,
    ctx: UserContext,
    certificate_id: uuid.UUID,
    data: VerificationReasonIn,
    *,
    expected_version: int,
) -> VerificationOut:
    """Withdraw a certificate's live code (FR-CERT-023b, US-2004 AC2; ``certificate.approve``,
    step-up, ``If-Match`` = the verification's version, reason 10..500): its public handle is
    revoked in the same transaction, so the page answers "not found" for it from now on.
    Errors: 404; 428; 412; 409 ``verification_not_active``. Audit
    ``certificate.verification_withdrawn``."""
    row = _load(session, ctx, certificate_id, permissions=[APPROVE], lock=True)
    _require_recent_mfa(ctx)
    reason = _clean_verification_reason(data.reason)
    rows = repo.verifications_of(session, row.id, lock=True)
    live = next((v for v in rows if v.withdrawn_at is None), None)
    if live is None:
        raise VerificationNotActive()
    if live.version != expected_version:
        raise PreconditionFailed("This verification code was changed by someone else. Reload it.")
    with _db_errors():
        repo.withdraw_verification(session, live.id, by=ctx.membership_id, reason=reason)
    public.revoke(session, live.handle_id, reason="withdrawn")
    _audit(
        session,
        action="certificate.verification_withdrawn",
        resource_id=row.id,
        summary={"verification_id": live.id, "check_count": live.check_count},
    )
    log.info("certificate.verification_withdrawn", resource_type="certificate", resource_id=row.id)
    return _verification_out(ctx, row, repo.verifications_of(session, row.id))


def verify_publicly(
    tenant_id: uuid.UUID, handle_id: uuid.UUID, *, ip_hash: str
) -> PublicCertificateOut | None:
    """The public verification of one live code (FR-CERT-021, FR-CERT-024; ADR-0045 decision
    5), after the guard resolved it to (school, handle). Runs in that school's
    ``tenant_session`` and re-reads the handle, the code and the certificate under RLS: ``None``
    (the uniform 404) unless all three are live. Shows only the frozen printed content, never the
    live record; a cancelled certificate (or a copy of a cancelled original) shows no content.
    Counts the check and audits ``certificate.verified_publicly`` (certificate id, status shown,
    ``ip_hash``) in the same transaction."""
    with tenant_session(tenant_id) as session:
        handle = public.load_handle(session, handle_id, (VERIFY_KIND,))
        if handle is None or handle.target_type != VERIFY_TARGET:
            return None
        verification = repo.verification_by_handle(session, handle_id)
        if (
            verification is None
            or verification.withdrawn_at is not None
            or verification.certificate_id != handle.target_id
        ):
            return None
        row = repo.get_certificate(session, verification.certificate_id)
        content = _content_of(row) if row is not None else None
        if row is None or content is None or row.status not in ("issued", "cancelled"):
            return None
        original = (
            repo.get_certificate(session, row.original_certificate_id)
            if row.original_certificate_id is not None
            else None
        )
        cancelled_at = row.cancelled_at if row.status == "cancelled" else None
        if cancelled_at is None and original is not None and original.status == "cancelled":
            cancelled_at = original.cancelled_at
        void = row.status == "cancelled" or cancelled_at is not None
        shown = templates.shown(content)
        issued_at = row.issued_at or dt.datetime.now(dt.UTC)
        out = PublicCertificateOut(
            status="cancelled" if void else "valid",
            certificate_type=content.certificate_type,
            title_en=shown.title_en,
            school_name=shown.school_name_en,
            school_place=shown.school_place,
            serial=content.serial,
            issued_on=content.issued_on,
            duplicate=(
                PublicDuplicate(
                    copy_no=row.duplicate_no or 0,
                    original_serial=content.serial,
                    issued_on=issued_at.astimezone(IST).date(),
                )
                if row.original_certificate_id is not None
                else None
            ),
            cancelled_on=cancelled_at.astimezone(IST).date() if cancelled_at else None,
            content=None if void else shown.model_copy(update={"logo_document_id": None}),
        )
        repo.count_check(session, verification.id)
        _audit(
            session,
            action="certificate.verified_publicly",
            resource_id=row.id,
            summary={
                "status_shown": out.status,
                "duplicate_no": row.duplicate_no,
                "ip_hash": ip_hash,
            },
            system=True,
        )
    log.info(
        "certificate.verified_publicly",
        resource_type="certificate",
        resource_id=row.id,
        outcome=out.status,
    )
    return out


# --- request, issue ------------------------------------------------------------------------------


def _issue(
    session: Session,
    ctx: UserContext,
    row: Certificate,
    *,
    record: _Record | None,
    original: Certificate | None,
    note: str | None = None,
) -> Certificate:
    """Issue ``row`` in the caller's transaction (FR-CERT-003/005/006/007): serial number (or
    copy number), frozen content, register entry, TC withdrawal, audit, PDF queued."""
    cfg = settings()
    spec = cfg.spec(row.certificate_type)
    structure = record.structure if record is not None else _Structure.load(session)
    year = structure.current
    if year is None:
        raise NoCurrentYear()
    now = _now(session)
    values: dict[str, Any] = {
        "status": "issued",
        "academic_year_id": year.id,
        "template_version": cfg.template_version,
        "issued_by": ctx.membership_id,
        "issued_at": now,
        "pdf_status": "queued",
    }
    if spec.requires_approval:
        values.update(decided_by=ctx.membership_id, decided_at=now, decision_note=note)
    if original is not None:
        # A duplicate is a copy of what the original printed (FR-CERT-007).
        if original.content is None or original.content_sha256 is None:
            raise CertificateNotIssued()
        values.update(
            content=original.content,
            content_sha256=original.content_sha256,
            # The copy looks like the paper that was lost (FR-FIT-020).
            template_version=original.template_version or cfg.template_version,
            duplicate_no=repo.next_duplicate_no(session, original.id),
        )
        serial = str(original.content.get("serial", ""))
    else:
        if record is None:  # pragma: no cover - originals always carry their record
            raise RuntimeError("an original certificate needs the student record")
        number = repo.allocate_serial(session, row.certificate_type, year.id)
        serial = format_serial(cfg.serial, spec.prefix, year.label, number)
        content = _build_content(
            session,
            record,
            {str(k): str(v) for k, v in (row.inputs or {}).items()},
            serial=serial,
            year=year,
            issued_on=now.astimezone(IST).date(),
        )
        data, digest = _content_json(content)
        values.update(serial_no=number, serial=serial, content=data, content_sha256=digest)
    with _db_errors():
        issued = repo.update_certificate(session, row.id, values)
    withdrawn = 0
    if spec.ends_enrolment and original is None:
        leaving = dt.date.fromisoformat(str((row.inputs or {})["leaving_date"]))
        result = students.withdraw_for_transfer_certificate(
            session,
            row.student_id,
            left_on=leaving,
            certificate_id=row.id,
            replaces=repo.cancelled_leaving_dates(session, row.student_id, row.tc_stay),
        )
        withdrawn = len(result.enrollment_ids)
        # FO-09 (FR-CERT-032): the TC request log follows, in this transaction.
        tc_request_hooks.on_tc_issued(
            session,
            student_id=row.student_id,
            certificate_id=row.id,
            membership_id=ctx.membership_id,
            at=now,
        )
    _audit(
        session,
        action="certificate.issued",
        resource_id=issued.id,
        summary={
            "student_id": issued.student_id,
            "certificate_type": issued.certificate_type,
            "serial": serial,
            "academic_year_id": year.id,
            "duplicate_of": issued.original_certificate_id,
            "duplicate_no": issued.duplicate_no,
            "approved": spec.requires_approval,
            "requested_by": issued.requested_by,
            "enrollments_ended": withdrawn,
        },
    )
    # FR-CERT-019: every certificate and every duplicate gets its own code, in this transaction
    # (before the PDF is queued, so the PDF prints it).
    _create_verification(
        session, ctx, issued.id, reason="duplicate" if original is not None else "issued"
    )
    ops.enqueue_event(
        session, RENDER_EVENT, {"certificate_id": str(issued.id), "user_id": str(ctx.user_id)}
    )
    log.info("certificate.issued", resource_type="certificate", resource_id=issued.id)
    return issued


def transfer_stay(session: Session, student_id: uuid.UUID) -> int:
    """Which stay in the school a transfer certificate prepared now ends (FR-QA5-061): the next one
    when the pupil left with a TC and has been in a class here since; else the stay of the issued
    TC, which is then the one to open. The first TC stays issued: another school holds it."""
    issued = repo.issued_transfers(session, [student_id]).get(student_id)
    if not issued:
        return 1
    last = issued[-1]
    left = _iso_date(str((last.inputs or {}).get("leaving_date", "")))
    enrolments = students.enrolment_histories(session, [student_id]).get(student_id, [])
    back = any(
        e.status == LIVE_ENROLMENT
        # Not the class a promotion opened and the pupil never sat in (FR-YEAR-007).
        or (
            left is not None
            and e.started_on is not None
            and e.started_on > left
            and e.ended_on != e.started_on
        )
        for e in enrolments
    )
    return last.tc_stay + int(back)


def request_certificate(
    session: Session, ctx: UserContext, student_id: uuid.UUID, data: CertificateRequest
) -> CertificateOut:
    """Prepare (TC: waits for approval) or issue (other types) a certificate (US-1101,
    US-1102; permission ``certificate.issue``).

    Errors: 404 student outside scope; 422 inputs; 409 ``certificate_blocked``,
    ``transfer_certificate_exists``, ``no_current_academic_year``. Audit
    ``certificate.requested`` (+ ``certificate.issued``); notification to approvers."""
    if not _in_reach(_reach(session, ctx, [ISSUE]), student_id):
        raise NotFound("Student not found")
    record = _record(session, ctx, student_id, data.certificate_type)
    spec = record.spec
    inputs = _clean_inputs(session, record.layout.inputs, data.inputs, record)
    _refuse_blocked(record)
    with _db_errors():
        row = repo.insert_certificate(
            session,
            id=new_id(),
            tenant_id=repo.current_tenant_id(session),
            student_id=student_id,
            certificate_type=data.certificate_type,
            status="pending",
            inputs=inputs,
            format_key=record.layout.format_key,
            format_version=record.layout.format_version,
            requested_by=ctx.membership_id,
            requested_at=_now(session),
            tc_stay=transfer_stay(session, student_id) if spec.ends_enrolment else 1,
        )
    _audit(
        session,
        action="certificate.requested",
        resource_id=row.id,
        summary={
            "student_id": student_id,
            "certificate_type": data.certificate_type,
            "needs_approval": spec.requires_approval,
            "input_keys": sorted(inputs),
            "format_key": record.layout.format_key,
        },
    )
    if spec.ends_enrolment:
        # FO-09 (FR-CERT-031): the student's open TC request is now in preparation.
        tc_request_hooks.on_tc_prepared(
            session,
            student_id=student_id,
            certificate_id=row.id,
            membership_id=ctx.membership_id,
            at=row.requested_at,
        )
    if spec.requires_approval:
        _notify(
            session,
            row,
            "certificate.approval_requested",
            notifications.PermissionSelector(APPROVE),
        )
        return _one(session, ctx, row)
    return _one(session, ctx, _issue(session, ctx, row, record=record, original=None))


def request_duplicate(
    session: Session, ctx: UserContext, certificate_id: uuid.UUID, data: DuplicateRequest
) -> CertificateOut:
    """A duplicate of an issued certificate (US-1104; permission ``certificate.issue``): a copy
    of the original's printed values marked DUPLICATE, with a reason; TC duplicates wait for
    approval. Errors: 404; 409 ``certificate_not_issued`` / ``duplicate_pending``; 422 reason.
    Audit ``certificate.duplicate_requested`` (+ ``certificate.issued``)."""
    reason = _clean_reason("reason", data.reason, required=True)
    source = _load(session, ctx, certificate_id, permissions=[ISSUE])
    original_id = source.original_certificate_id or source.id
    original = repo.get_certificate(session, original_id, lock=True)
    if original is None or original.status != "issued" or source.status != "issued":
        raise CertificateNotIssued()
    spec = settings().spec(original.certificate_type)
    with _db_errors():
        row = repo.insert_certificate(
            session,
            id=new_id(),
            tenant_id=repo.current_tenant_id(session),
            student_id=original.student_id,
            certificate_type=original.certificate_type,
            status="pending",
            inputs={},
            original_certificate_id=original.id,
            duplicate_reason=reason,
            format_key=original.format_key,
            format_version=original.format_version,
            requested_by=ctx.membership_id,
            requested_at=_now(session),
        )
    _audit(
        session,
        action="certificate.duplicate_requested",
        resource_id=row.id,
        summary={
            "student_id": row.student_id,
            "certificate_type": row.certificate_type,
            "original_certificate_id": original.id,
            "needs_approval": spec.requires_approval,
        },
    )
    if spec.requires_approval:
        _notify(
            session,
            row,
            "certificate.approval_requested",
            notifications.PermissionSelector(APPROVE),
        )
        return _one(session, ctx, row)
    return _one(session, ctx, _issue(session, ctx, row, record=None, original=original))


# --- decisions -----------------------------------------------------------------------------------


def _pending(row: Certificate) -> None:
    if row.status != "pending":
        raise CertificateNotPending()


def approve(
    session: Session,
    ctx: UserContext,
    certificate_id: uuid.UUID,
    data: ApproveIn,
    *,
    expected_version: int,
) -> CertificateOut:
    """Approve and issue a certificate that needs approval (US-1102 AC2-AC3; permission
    ``certificate.approve``, MFA within 5 minutes, not the requester, ``If-Match``). Blockers
    are checked again, the requester must still be an active member, and ``data.draft_sha256``
    must match what the certificate would print now (A-11). Errors: 404; 403
    ``self_approval_forbidden``; 428; 412; 409 ``certificate_not_pending`` /
    ``certificate_blocked`` / ``change_request_pending`` / ``requester_inactive`` /
    ``certificate_draft_changed``."""
    row = _load(session, ctx, certificate_id, permissions=[APPROVE], lock=True)
    if row.requested_by == ctx.membership_id:
        raise SelfApprovalForbidden()
    _require_recent_mfa(ctx)
    _check_version(row, expected_version)
    _pending(row)
    note = _clean_reason("note", data.note, required=False)
    if not identity.is_active_member(session, row.requested_by):
        raise RequesterInactive()
    original: Certificate | None = None
    record: _Record | None = None
    if row.original_certificate_id is not None:
        original = repo.get_certificate(session, row.original_certificate_id, lock=True)
        if original is None or original.status != "issued":
            raise CertificateNotIssued()
    else:
        record = _record(session, ctx, row.student_id, row.certificate_type, _row_layout(row))
        _refuse_blocked(record)
        # The student may have left or been re-enrolled since the request: check again. The class
        # of admission typed then is not asked for any more once the record has it (FR-QA5-062).
        typed = {str(k): str(v) for k, v in (row.inputs or {}).items()}
        if not _asks_admission_class(record):
            typed.pop(ADMISSION_CLASS, None)
        _clean_inputs(session, record.layout.inputs, typed, record)
    # A-11: approve what the approver read. The fingerprint is taken from the same read of the
    # record that _issue freezes below, so a later edit cannot slip in between.
    expected = _draft_digest(session, row, record=record, original=original)
    if expected is None or not hmac.compare_digest(expected, data.draft_sha256):
        raise DraftChanged()
    issued = _issue(session, ctx, row, record=record, original=original, note=note)
    _notify(session, issued, "certificate.approved", [issued.requested_by])
    return _one(session, ctx, issued)


def reject(
    session: Session,
    ctx: UserContext,
    certificate_id: uuid.UUID,
    data: ReasonIn,
    *,
    expected_version: int,
) -> CertificateOut:
    """Reject a request with a reason the requester sees (permission ``certificate.approve``,
    step-up, not the requester, ``If-Match``). Audit ``certificate.rejected``; notification."""
    row = _load(session, ctx, certificate_id, permissions=[APPROVE], lock=True)
    if row.requested_by == ctx.membership_id:
        raise SelfApprovalForbidden()
    _require_recent_mfa(ctx)
    _check_version(row, expected_version)
    _pending(row)
    reason = _clean_reason("reason", data.reason, required=True)
    with _db_errors():
        row = repo.update_certificate(
            session,
            row.id,
            {
                "status": "rejected",
                "decided_by": ctx.membership_id,
                "decided_at": _now(session),
                "decision_note": reason,
            },
        )
    _audit(
        session,
        action="certificate.rejected",
        resource_id=row.id,
        summary={"student_id": row.student_id, "certificate_type": row.certificate_type},
    )
    tc_request_hooks.on_tc_dropped(session, certificate_id=row.id)  # FO-09 (FR-CERT-033)
    _notify(session, row, "certificate.rejected", [row.requested_by])
    log.info("certificate.rejected", resource_type="certificate", resource_id=row.id)
    return _one(session, ctx, row)


def withdraw(
    session: Session, ctx: UserContext, certificate_id: uuid.UUID, *, expected_version: int
) -> CertificateOut:
    """The requester withdraws a pending request (permission ``certificate.issue``,
    ``If-Match``). Audit ``certificate.withdrawn``."""
    row = _load(session, ctx, certificate_id, permissions=[ISSUE], lock=True)
    if row.requested_by != ctx.membership_id:
        raise NotRequester()
    _check_version(row, expected_version)
    _pending(row)
    with _db_errors():
        row = repo.update_certificate(session, row.id, {"status": "withdrawn"})
    _audit(
        session,
        action="certificate.withdrawn",
        resource_id=row.id,
        summary={"student_id": row.student_id, "certificate_type": row.certificate_type},
    )
    tc_request_hooks.on_tc_dropped(session, certificate_id=row.id)  # FO-09 (FR-CERT-033)
    return _one(session, ctx, row)


def cancel(
    session: Session,
    ctx: UserContext,
    certificate_id: uuid.UUID,
    data: ReasonIn,
    *,
    expected_version: int,
) -> CertificateOut:
    """Cancel an issued certificate (US-1105; permission ``certificate.approve``, step-up,
    ``If-Match``, reason). It keeps its number and stays in the register as cancelled; its
    document is archived; a TC does not re-enrol the student. Audit ``certificate.cancelled``."""
    row = _load(session, ctx, certificate_id, permissions=[APPROVE], lock=True)
    _require_recent_mfa(ctx)
    _check_version(row, expected_version)
    if row.status != "issued":
        raise CertificateNotIssued()
    reason = _clean_reason("reason", data.reason, required=True)
    with _db_errors():
        row = repo.update_certificate(
            session,
            row.id,
            {
                "status": "cancelled",
                "cancelled_by": ctx.membership_id,
                "cancelled_at": _now(session),
                "cancel_reason": reason,
            },
        )
    archived = (
        documents.archive_generated_document(session, row.document_id)
        if row.document_id is not None
        else False
    )
    # Its duplicates are void with it (A-07): their PDFs leave retrieval too (FR-CERT-008).
    copies_archived = 0
    if row.original_certificate_id is None:
        for document_id in repo.duplicate_document_ids(session, row.id):
            copies_archived += documents.archive_generated_document(session, document_id)
    _audit(
        session,
        action="certificate.cancelled",
        resource_id=row.id,
        summary={
            "student_id": row.student_id,
            "certificate_type": row.certificate_type,
            "serial": row.serial,
            "duplicate_no": row.duplicate_no,
            "document_archived": archived,
            "duplicate_documents_archived": copies_archived,
        },
    )
    tc_request_hooks.on_tc_dropped(session, certificate_id=row.id)  # FO-09 (FR-CERT-033)
    log.info("certificate.cancelled", resource_type="certificate", resource_id=row.id)
    return _one(session, ctx, row)


# --- reads ---------------------------------------------------------------------------------------

_READERS: Final = (READ, ISSUE, APPROVE)


def _after(cursor: str | None) -> tuple[dt.datetime, uuid.UUID] | None:
    raw = decode_cursor(cursor)
    if raw is None:
        return None
    try:
        at = dt.datetime.fromisoformat(str(raw["t"]))
        last = uuid.UUID(str(raw["i"]))
    except (KeyError, ValueError):
        raise ValidationFailed([_error("cursor", "invalid", "errors.invalid_cursor")]) from None
    if at.tzinfo is None:
        raise ValidationFailed([_error("cursor", "invalid", "errors.invalid_cursor")])
    return at, last


def list_certificates(
    session: Session,
    ctx: UserContext,
    *,
    student_id: uuid.UUID | None = None,
    certificate_type: str | None = None,
    status: str | None = None,
    academic_year_id: uuid.UUID | None = None,
    serial_no: str | None = None,
    limit: int = 50,
    cursor: str | None = None,
) -> Page[CertificateOut]:
    """Certificates of students the caller reaches, newest first (read, issue or approve).
    ``serial_no``: the serial as printed, or only its number (FR-FIT-121)."""
    reach = _reach(session, ctx, _READERS)
    rows = repo.list_certificates(
        session,
        student_ids=reach,
        student_id=student_id,
        certificate_type=certificate_type,
        status=status,
        academic_year_id=academic_year_id,
        serial_no=serial_no,
        after=_after(cursor),
        limit=limit + 1,
    )
    page, more = rows[:limit], len(rows) > limit
    names = _names(session, page)
    next_cursor = (
        encode_cursor({"t": page[-1].requested_at.isoformat(), "i": str(page[-1].id)})
        if more and page
        else None
    )
    return Page[CertificateOut](data=[_out(ctx, r, names) for r in page], next_cursor=next_cursor)


def get_certificate(
    session: Session, ctx: UserContext, certificate_id: uuid.UUID
) -> CertificateOut:
    """One certificate (read, issue or approve permission; 404 outside scope or school). A
    pending request carries ``draft_sha256``, which its approval sends back (A-11)."""
    row = _load(session, ctx, certificate_id, permissions=_READERS)
    digest, draft = _draft(session, ctx, row)
    return _out(ctx, row, _names(session, [row]), draft_sha256=digest, draft=draft)


def _reference(row: Certificate) -> str:
    digest = row.content_sha256.hex() if row.content_sha256 is not None else row.id.hex
    return digest[:10].upper()


def _duplicate_mark(row: Certificate) -> templates.DuplicateMark | None:
    if row.original_certificate_id is None:
        return None
    issued = row.issued_at or dt.datetime.now(dt.UTC)
    return templates.DuplicateMark(
        copy_no=row.duplicate_no or 0, issued_on=issued.astimezone(IST).date()
    )


def _void(session: Session, row: Certificate) -> bool:
    """Cancelled, or a duplicate whose original was cancelled (its copies are void with it;
    audit 2026-10-05 A-07)."""
    if row.status == "cancelled":
        return True
    if row.original_certificate_id is None:
        return False
    original = repo.get_certificate(session, row.original_certificate_id)
    return original is not None and original.status == "cancelled"


PRINT_OFF: Final = frozenset({"rejected", "withdrawn"})


def paper_options(
    session: Session,
    *,
    size: paper.Paper | None = None,
    letterhead: paper.Letterhead | None = None,
    office_copy: bool = False,
    photo: bool = False,
    countersign: bool = False,
) -> paper.PaperOptions:
    """The school's own paper (FR-FIT-021), with what was chosen for this one print."""
    mine = tenancy.get_tenant(session).settings.certificate_paper
    return paper.PaperOptions(
        paper=size or mine.small_paper,
        letterhead=letterhead or mine.letterhead,
        top_mm=mine.top_mm,
        bottom_mm=mine.bottom_mm,
        office_copy=office_copy,
        photo=photo,
        countersign=countersign,
    )


def _item(
    session: Session,
    row: Certificate,
    content: CertificateContent,
    mark: templates.Mark,
    logos: dict[uuid.UUID, str | None] | None = None,
) -> paper.Item:
    """One certificate as it goes on the paper. ``logos``: the images already read for this page
    (a class of certificates shares one)."""
    seen = logos if logos is not None else {}
    logo_id = content.logo_document_id
    if logo_id is not None and logo_id not in seen:
        seen[logo_id] = academics.letterhead_logo(session, logo_id)
    return paper.Item(
        content=content,
        reference=_reference(row),
        mark=mark,
        duplicate=_duplicate_mark(row),
        verification=_verification_mark(session, row),
        logo=seen.get(logo_id) if logo_id is not None else None,
    )


def _printed(
    session: Session, ctx: UserContext, row: Certificate
) -> tuple[CertificateContent, templates.Mark]:
    """What a certificate prints: frozen content once issued; a DRAFT built from the record now
    while the request waits for approval."""
    if row.status in PRINT_OFF:
        raise Conflict("This request was closed and has nothing to print.", code="not_printable")
    mark: templates.Mark = None
    if _void(session, row):
        mark = "cancelled"
    elif row.status == "pending":
        mark = "draft"
    content = _content_of(row)
    if content is None and row.original_certificate_id is not None:
        original = repo.get_certificate(session, row.original_certificate_id)
        content = _content_of(original) if original is not None else None
    if content is None:
        record = _record(session, ctx, row.student_id, row.certificate_type, _row_layout(row))
        content = _draft_content(session, ctx, row, record)
        if content is None:
            raise NoCurrentYear()
    return content, mark


def _render(
    session: Session,
    row: Certificate,
    content: CertificateContent,
    mark: templates.Mark,
    options: paper.PaperOptions,
    *,
    for_pdf: bool,
) -> str:
    """The page in the layout the certificate was issued in: a reprint of an old one looks like
    the paper already handed out (FR-FIT-020)."""
    if row.template_version in paper.OLD_VERSIONS:
        return templates.render_certificate(
            content,
            reference=_reference(row),
            mark=mark,
            duplicate=_duplicate_mark(row),
            verification=_verification_mark(session, row),
            for_pdf=for_pdf,
        )
    return paper.render([_item(session, row, content, mark)], options, for_pdf=for_pdf)


def _audit_print(session: Session, row: Certificate, options: paper.PaperOptions) -> None:
    _audit(
        session,
        action="certificate.print_viewed",
        resource_id=row.id,
        summary={
            "student_id": row.student_id,
            "status": row.status,
            "office_copy": options.office_copy,
        },
    )


def print_page(
    session: Session,
    ctx: UserContext,
    certificate_id: uuid.UUID,
    options: paper.PaperOptions | None = None,
) -> str:
    """The print view (HTML) of a certificate (FR-CERT-011, FR-FIT-021; read, issue or approve
    permission) on the chosen paper (default: the school's). Audit ``certificate.print_viewed``."""
    row = _load(session, ctx, certificate_id, permissions=_READERS)
    options = options or paper_options(session)
    content, mark = _printed(session, ctx, row)
    page = _render(session, row, content, mark, options, for_pdf=False)
    _audit_print(session, row, options)
    return page


def print_pages(
    session: Session,
    ctx: UserContext,
    certificate_ids: Sequence[uuid.UUID],
    options: paper.PaperOptions,
) -> str:
    """Several certificates on one print page, in the order given (FR-FIT-029: a class at a time;
    read, issue or approve permission). One outside the caller's reach answers 404 for all; 422
    ``too_many_rows`` above ``print_max``; 409 ``certificate_old_layout`` when one was issued in an
    earlier layout (it is printed by itself, as it was issued). Audit ``certificate.print_viewed``
    for each certificate."""
    ids = list(dict.fromkeys(certificate_ids))
    if len(ids) > settings().print_max:
        raise ValidationFailed(
            [_error("id", "too_many_rows")],
            detail=f"Print at most {settings().print_max} certificates at a time.",
        )
    found = repo.get_many(session, ids)
    reach = _reach(session, ctx, _READERS)
    rows = [found[i] for i in ids if i in found and _in_reach(reach, found[i].student_id)]
    if len(rows) != len(ids):
        raise NotFound("Certificate not found")
    if any(row.template_version in paper.OLD_VERSIONS for row in rows):
        raise OldLayout()
    logos: dict[uuid.UUID, str | None] = {}
    items = []
    for row in rows:
        content, mark = _printed(session, ctx, row)
        items.append(_item(session, row, content, mark, logos))
    page = paper.render(items, options)
    for row in rows:
        _audit_print(session, row, options)
    return page


def download_url(session: Session, ctx: UserContext, certificate_id: uuid.UUID) -> DownloadUrlOut:
    """A presigned PDF download (≤ 5 minutes, attachment) once the PDF is stored and scanned
    (FR-CERT-011; permission ``certificate.read``). 409 ``pdf_not_ready`` before; audit
    ``certificate.downloaded``. A cancelled certificate (or a duplicate of a cancelled original)
    answers 409 ``certificate_cancelled``: its stored PDF was made before the cancellation and
    carries no mark; the print view shows it marked CANCELLED (audit 2026-10-05 A-07)."""
    row = _load(session, ctx, certificate_id, permissions=[READ])
    if _void(session, row):
        raise Conflict(
            "This certificate was cancelled. Open it to print it marked CANCELLED.",
            code="certificate_cancelled",
        )
    if row.document_id is None:
        raise Conflict("The PDF is still being made. Try again in a moment.", code="pdf_not_ready")
    name = _FILENAME_RE.sub("-", f"{row.certificate_type}-{row.serial or row.id.hex[:8]}")
    if row.duplicate_no:
        name += f"-duplicate-{row.duplicate_no}"
    filename = f"{name}.pdf"
    url, expires_at = documents.generated_download_url(
        session, row.document_id, filename=filename, ttl_s=settings().download_url_ttl_s
    )
    _audit(
        session,
        action="certificate.downloaded",
        resource_id=row.id,
        summary={"student_id": row.student_id, "document_id": row.document_id},
    )
    return DownloadUrlOut(url=url, expires_at=expires_at, filename=filename)


def retry_render(session: Session, ctx: UserContext, certificate_id: uuid.UUID) -> CertificateOut:
    """Queue the PDF again after it failed (permission ``certificate.issue``). Idempotent for a
    PDF that is queued or ready. 409 ``certificate_not_issued`` for a cancelled certificate or a
    copy of one (FR-CERT-046): it is void, its print view stays marked CANCELLED."""
    row = _load(session, ctx, certificate_id, permissions=[ISSUE], lock=True)
    if row.status != "issued" or _void(session, row):
        raise CertificateNotIssued()
    if row.pdf_status == "failed":
        with _db_errors():
            row = repo.update_certificate(
                session, row.id, {"pdf_status": "queued", "pdf_error": None}
            )
        ops.enqueue_event(
            session, RENDER_EVENT, {"certificate_id": str(row.id), "user_id": str(ctx.user_id)}
        )
        _audit(
            session,
            action="certificate.render_requested",
            resource_id=row.id,
            summary={"student_id": row.student_id},
        )
    return _one(session, ctx, row)


# --- PDF (worker, queue "pdf") -------------------------------------------------------------------


def render_pdf(
    tenant_id: uuid.UUID,
    certificate_id: uuid.UUID,
    user_id: uuid.UUID,
    *,
    renderer: PdfRenderer | None = None,
) -> str:
    """Worker: print an issued certificate to PDF and store it as a document (FR-CERT-010).
    Idempotent (a stored PDF is left alone). Returns the PDF status. Errors propagate for a
    retry; after the last one the task calls :func:`mark_pdf_failed`."""
    with tenant_session(tenant_id, user_id) as session:
        row = repo.get_certificate(session, certificate_id)
        if row is None:
            return "missing"
        if row.document_id is not None or row.content is None:
            return row.pdf_status
        content = _content_of(row)
        if content is None:  # pragma: no cover - checked above
            return row.pdf_status
        # The stored file always carries the school's name, on a whole sheet.
        page = _render(
            session,
            row,
            content,
            "cancelled" if _void(session, row) else None,
            paper.PaperOptions(),
            for_pdf=True,
        )
        title = f"{content.title_en} {content.serial}"
        if row.duplicate_no:
            title += f" (duplicate {row.duplicate_no})"
        issued_on = content.issued_on
        year_id = row.academic_year_id
    pdf = (renderer or get_renderer()).render(page)
    with tenant_session(tenant_id, user_id) as session:
        row = repo.get_certificate(session, certificate_id, lock=True)
        if row is None:
            return "missing"
        if row.document_id is not None:
            return row.pdf_status
        document_id = documents.store_generated_document(
            session,
            purpose=DOCUMENT_PURPOSE,
            title=title[:200],
            content=pdf,
            created_by=user_id,
            acl_roles=settings().document_acl_roles,
            issued_on=issued_on,
            academic_year_id=year_id,
            # Bilingual while Telugu is shown, English otherwise (ADR-0036).
            language="mixed" if telugu_enabled() else "en",
        )
        with _db_errors():
            row = repo.update_certificate(
                session,
                row.id,
                {"document_id": document_id, "pdf_status": "ready", "pdf_error": None},
            )
        if _void(session, row):  # cancelled, or a copy of a cancelled original (A-07)
            documents.archive_generated_document(session, document_id)
        _audit(
            session,
            action="certificate.pdf_stored",
            resource_id=row.id,
            summary={"document_id": document_id, "size_bytes": len(pdf)},
            system=True,
        )
    log.info("certificate.pdf_stored", resource_type="certificate", resource_id=certificate_id)
    return "ready"


def mark_pdf_failed(tenant_id: uuid.UUID, certificate_id: uuid.UUID, code: str) -> None:
    """After the last retry: the certificate shows the PDF failed (retry from the screen)."""
    with tenant_session(tenant_id) as session:
        row = repo.get_certificate(session, certificate_id, lock=True)
        if row is None or row.document_id is not None:
            return
        repo.update_certificate(session, row.id, {"pdf_status": "failed", "pdf_error": code})
        _audit(
            session,
            action="certificate.pdf_failed",
            resource_id=row.id,
            summary={"error_code": code},
            system=True,
        )


# --- serial numbers (FR-FIT-028) -----------------------------------------------------------------


def serial_numbers(session: Session) -> list[SerialNumberOut]:
    """The next number of each certificate type in the current academic year (read, issue or
    approve permission). 409 ``no_current_academic_year``."""
    year = tenancy.get_current_academic_year(session)
    if year is None:
        raise NoCurrentYear()
    cfg = settings()
    last = repo.serial_counters(session, year.id)
    used = repo.types_issued_in(session, year.id)
    return [
        SerialNumberOut(
            certificate_type=key,
            next_number=last.get(key, 0) + 1,
            next_serial=format_serial(cfg.serial, spec.prefix, year.label, last.get(key, 0) + 1),
            can_set_start=key not in used,
        )
        for key, spec in cfg.types.items()
    ]


def set_serial_start(session: Session, data: SerialStartIn) -> list[SerialNumberOut]:
    """Carry on from the school's certificate book: the first number SchoolOS gives this academic
    year (``tenant.settings.manage``, step-up). Only before the first certificate of that type is
    issued in the year, and never lower than a start already set (the number may have been written
    on paper since): 409 ``serial_start_taken``; 422 ``too_small``. Audit
    ``certificate.serial_start_set``."""
    year = tenancy.get_current_academic_year(session)
    if year is None:
        raise NoCurrentYear()
    certificate_type = data.certificate_type
    # The counter row is locked first, so a certificate issued meanwhile is seen below.
    before = repo.set_serial_start(session, certificate_type, year.id, 0)
    if certificate_type in repo.types_issued_in(session, year.id):
        raise SerialStartTaken()
    if data.next_number <= before:
        raise ValidationFailed([_error("next_number", "too_small")])
    repo.set_serial_start(session, certificate_type, year.id, data.next_number - 1)
    _audit(
        session,
        action="certificate.serial_start_set",
        resource_id=year.id,
        resource_type="academic_year",
        summary={
            "certificate_type": certificate_type,
            "academic_year_id": year.id,
            "next_number": data.next_number,
        },
    )
    return serial_numbers(session)


# --- registers (FR-REG-001..004) -----------------------------------------------------------------


def _register_year(session: Session, academic_year_id: uuid.UUID | None) -> AcademicYearOut:
    if academic_year_id is not None:
        return tenancy.get_academic_year(session, academic_year_id)
    year = tenancy.get_current_academic_year(session)
    if year is None:
        raise NoCurrentYear()
    return year


def _too_many(count: int) -> None:
    if count > settings().register_max_rows:
        raise ValidationFailed(
            [_error("academic_year_id", "too_many_rows")],
            detail="This register has too many rows to print at once.",
        )


def _choice_en(key: str | None) -> str:
    if not key:
        return ""
    label = settings().choice_labels.get(key)
    return label.en if label is not None else key


def _status_text(row: Certificate, original: Certificate | None) -> str:
    parts: list[str] = []
    if row.original_certificate_id is not None:
        parts.append(f"Duplicate {row.duplicate_no}: {row.duplicate_reason or ''}".strip())
    if row.status == "cancelled":
        when = row.cancelled_at.astimezone(IST).date() if row.cancelled_at else None
        parts.append(f"CANCELLED {templates.format_date(when)}: {row.cancel_reason or ''}")
    elif original is not None and original.status == "cancelled":
        parts.append("Original cancelled")
    return " · ".join(parts) or "Issued"


def _register_types(kind: str, certificate_type: str | None) -> tuple[str, ...]:
    if kind == "transfer":
        return ("transfer",)
    others = tuple(t for t in settings().types if t != "transfer")
    if certificate_type is not None and certificate_type not in others:
        raise ValidationFailed([_error("certificate_type", "invalid_choice")])
    return (certificate_type,) if certificate_type else others


def check_register(
    session: Session,
    ctx: UserContext,
    *,
    kind: str,
    academic_year_id: uuid.UUID | None,
    certificate_type: str | None = None,
) -> None:
    """Whether a register can be printed now, without printing it (the registers screen asks
    before it links to the print view): the year (404 / 409 ``no_current_year``), the type
    (422) and the size (422 ``too_many_rows``) are checked like the view checks them; the
    caller's guard has already checked ``register.read`` and step-up. Not a view: nothing is
    rendered and nothing audited (the print view itself is audited, once)."""
    year = _register_year(session, academic_year_id)
    if kind == "admission":
        _too_many(len(_admission_students(session, ctx, year.id)[0]))
        return
    limit = settings().register_max_rows
    rows = repo.register_entries(
        session, _register_types(kind, certificate_type), year.id, limit=limit + 1
    )
    _too_many(len(rows))


def register_page(
    session: Session,
    ctx: UserContext,
    *,
    kind: str,
    academic_year_id: uuid.UUID | None,
    certificate_type: str | None = None,
    size: templates.RegisterPaper = "a4",
) -> str:
    """The TC register (``kind=transfer``, FR-REG-001) or the certificate issue register
    (``kind=certificates``, FR-REG-002) of an academic year (default: the current one), as an A4
    landscape print page (``register.read``, step-up, school-wide). Audit ``register.viewed``."""
    year = _register_year(session, academic_year_id)
    types = _register_types(kind, certificate_type)
    limit = settings().register_max_rows
    rows = repo.register_entries(session, types, year.id, limit=limit + 1)
    _too_many(len(rows))
    originals = repo.get_many(
        session, {r.original_certificate_id for r in rows if r.original_certificate_id}
    )
    people = identity.member_display_names(
        session, {m for r in rows for m in (r.issued_by, r.decided_by, r.requested_by) if m}
    )
    head = _letterhead(session)
    lines: list[list[str]] = []
    cancelled: list[bool] = []
    for row in rows:
        content = _content_of(row)
        if content is None:  # pragma: no cover - issued rows always have content
            continue
        original = (
            originals.get(row.original_certificate_id) if row.original_certificate_id else None
        )
        issued_on = row.issued_at.astimezone(IST).date() if row.issued_at else None
        serial = content.serial + (f" (D{row.duplicate_no})" if row.duplicate_no else "")
        father = next((f.value for f in content.fields if f.key == "father_name"), "") or ""
        issued_by = people.get(row.issued_by, "—") if row.issued_by else "—"
        if kind == "transfer":
            # Format TCs print these among their lines (R2), generic ones among the details.
            details = {d.key: d.value or "" for d in (*content.fields, *content.details)}
            inputs = (original.inputs if original is not None else row.inputs) or {}
            approved = people.get(row.decided_by, "—") if row.decided_by else "—"
            lines.append(
                [
                    serial,
                    templates.format_date(issued_on),
                    content.admission_no,
                    content.student_name,
                    father,
                    details.get("class_at_leaving", ""),
                    details.get("leaving_date", ""),
                    _choice_en(str(inputs.get("leaving_reason", ""))),
                    _choice_en(str(inputs.get("conduct", ""))),
                    people.get(row.requested_by, "—"),
                    approved,
                    _status_text(row, original),
                ]
            )
        else:
            details = {d.key: d.value or "" for d in content.details}
            lines.append(
                [
                    serial,
                    content.title_en,
                    templates.format_date(issued_on),
                    content.admission_no,
                    content.student_name,
                    father,
                    content.class_label_en or "",
                    details.get("purpose") or details.get("conduct") or "",
                    issued_by,
                    _status_text(row, original),
                ]
            )
        cancelled.append(row.status == "cancelled")
    if kind == "transfer":
        header = [
            ("Serial no.", "క్రమ సంఖ్య"),
            ("Date of issue", "జారీ తేదీ"),
            ("Admission no.", "ప్రవేశ సంఖ్య"),
            ("Name of the pupil", "విద్యార్థి పేరు"),
            ("Father's name", "తండ్రి పేరు"),
            ("Class at leaving", "విడిచిన తరగతి"),
            ("Date of leaving", "విడిచిన తేదీ"),
            ("Reason", "కారణం"),
            ("Conduct", "ప్రవర్తన"),
            ("Prepared by", "తయారు చేసినవారు"),
            ("Approved by", "ఆమోదించినవారు"),
            ("Remarks", "వ్యాఖ్యలు"),
        ]
        title = ("Transfer certificate register (counterfoil)", "బదిలీ ధృవీకరణ పత్రాల రిజిస్టర్")
    else:
        header = [
            ("Serial no.", "క్రమ సంఖ్య"),
            ("Certificate", "ధృవీకరణ పత్రం"),
            ("Date of issue", "జారీ తేదీ"),
            ("Admission no.", "ప్రవేశ సంఖ్య"),
            ("Name of the pupil", "విద్యార్థి పేరు"),
            ("Father's name", "తండ్రి పేరు"),
            ("Class", "తరగతి"),
            ("Purpose or conduct", "ప్రయోజనం లేదా ప్రవర్తన"),
            ("Issued by", "జారీ చేసినవారు"),
            ("Remarks", "వ్యాఖ్యలు"),
        ]
        title = ("Certificate issue register", "ధృవీకరణ పత్రాల జారీ రిజిస్టర్")
    page = templates.RegisterPage(
        title_en=title[0],
        title_te=title[1],
        school_name=head["school_name_en"],
        school_name_te=head["school_name_te"],
        academic_year_label=year.label,
        printed_at=_now(session),
        header=header,
        rows=lines,
        cancelled=cancelled,
        empty_en="No certificates were issued in this academic year.",
        empty_te="ఈ విద్యా సంవత్సరంలో ధృవీకరణ పత్రాలు జారీ కాలేదు.",
        paper=size,
    )
    _audit(
        session,
        action="register.viewed",
        resource_id=year.id,
        resource_type="academic_year",
        summary={
            "register": kind,
            "certificate_type": certificate_type,
            "academic_year_id": year.id,
            "rows": len(lines),
        },
    )
    return templates.render_register(page)


AdmissionKey = tuple[int, tuple[tuple[int, int, str], ...]]


def _admission_sort_key(value: str | None) -> AdmissionKey:
    """Admission numbers in natural order (``A/9`` before ``A/10``, ``2024/15`` before
    ``2025/3``): every run of digits compares as a number, the text between runs as text;
    an empty number sorts last."""
    text = value or ""
    parts = tuple(
        (0, int(part), "") if part.isdecimal() else (1, 0, part)
        for part in re.split(r"(\d+)", text)
        if part
    )
    return (0 if text else 1, parts)


def _admission_students(
    session: Session, ctx: UserContext, year_id: uuid.UUID
) -> tuple[list[uuid.UUID], dict[uuid.UUID, list[EnrollmentOut]]]:
    """The students with an enrolment in the year, and every student's enrolment history."""
    student_ids = students.list_students_in_scope(session, ctx)
    histories = students.enrolment_histories(session, student_ids)
    in_year = [
        sid for sid, hist in histories.items() if any(e.academic_year_id == year_id for e in hist)
    ]
    return in_year, histories


def admission_register_page(
    session: Session,
    ctx: UserContext,
    *,
    academic_year_id: uuid.UUID | None,
    size: templates.RegisterPaper = "a4",
) -> str:
    """The admission and withdrawal register (FR-REG-003) for the students with an enrolment in
    an academic year (default: the current one), in admission-number order (``register.read``,
    step-up, school-wide). Audit ``register.viewed``."""
    year = _register_year(session, academic_year_id)
    structure = _Structure.load(session)
    in_year, histories = _admission_students(session, ctx, year.id)
    _too_many(len(in_year))
    values = students.canonical_values(session, in_year, REGISTER_KEYS)
    all_tcs = repo.issued_transfers(session, in_year)
    tcs = {sid: rows[-1] for sid, rows in all_tcs.items()}
    today = _today(session)
    head = _letterhead(session)

    def value(sid: uuid.UUID, key: str) -> str:
        v = values.get(sid, {}).get(key)
        return _format_value(key, v.value if v is not None else None) or ""

    def class_of(enrolment: EnrollmentOut | None) -> str:
        if enrolment is None:
            return ""
        en, _ = structure.class_labels(enrolment.section_id)
        return f"{en} ({structure.year_label(enrolment.academic_year_id)})"

    def order(sid: uuid.UUID) -> tuple[AdmissionKey, str]:
        adm = values.get(sid, {}).get("admission_no")
        return (_admission_sort_key(adm.value if adm is not None else None), str(sid))

    ordered = sorted(in_year, key=order)
    lines: list[list[str]] = []
    for sid in ordered:
        hist = histories.get(sid, [])
        first = hist[0] if hist else None
        joined = values.get(sid, {}).get(ADMISSION_DATE_KEY)
        if _before_first_year(structure, first, _iso_date(joined.value if joined else None)):
            first = None  # left blank, to copy from the paper register (FR-LIVE-014)
        tc = tcs.get(sid)
        live = [e for e in hist if e.status == LIVE_ENROLMENT]
        ended = [
            e
            for e in students.attended_enrolments(hist, today)
            if e.status != LIVE_ENROLMENT and e.ended_on is not None
        ]
        last_left = ended[-1] if ended and (tc is not None or not live) else None
        tc_inputs = (tc.inputs or {}) if tc is not None else {}
        leaving = (
            templates.format_date(dt.date.fromisoformat(str(tc_inputs["leaving_date"])))
            if "leaving_date" in tc_inputs
            else templates.format_date(last_left.ended_on if last_left else None)
        )
        reason = _choice_en(str(tc_inputs.get("leaving_reason", ""))) if tc else ""
        if tc is not None and live and live[-1].started_on is not None:
            # A child who left with a TC and studies here again (FR-YEAR-008).
            reason = f"{reason}. Came back on {templates.format_date(live[-1].started_on)}"
        lines.append(
            [
                value(sid, "admission_no"),
                value(sid, "admission_date"),
                value(sid, "full_name"),
                value(sid, "father_name"),
                value(sid, "mother_name"),
                value(sid, "dob"),
                class_of(first),
                leaving,
                class_of(last_left) if last_left else "",
                # Two for a pupil who came back and left again (FR-QA5-061).
                ", ".join(t.serial or "" for t in all_tcs.get(sid, ())),
                reason,
            ]
        )
    page = templates.RegisterPage(
        title_en="Admission and withdrawal register",
        title_te="ప్రవేశ, నిష్క్రమణ రిజిస్టర్",
        school_name=head["school_name_en"],
        school_name_te=head["school_name_te"],
        academic_year_label=year.label,
        printed_at=_now(session),
        header=[
            ("Admission no.", "ప్రవేశ సంఖ్య"),
            ("Date of admission", "ప్రవేశ తేదీ"),
            ("Name of the pupil", "విద్యార్థి పేరు"),
            ("Father's name", "తండ్రి పేరు"),
            ("Mother's name", "తల్లి పేరు"),
            ("Date of birth", "పుట్టిన తేదీ"),
            ("Class admitted to", "ప్రవేశించిన తరగతి"),
            ("Date of leaving", "విడిచిన తేదీ"),
            ("Class at leaving", "విడిచిన తరగతి"),
            ("TC serial no.", "టీసీ క్రమ సంఖ్య"),
            ("Reason for leaving", "విడిచిపెట్టడానికి కారణం"),
        ],
        rows=lines,
        cancelled=[False] * len(lines),
        empty_en="No students were enrolled in this academic year.",
        empty_te="ఈ విద్యా సంవత్సరంలో విద్యార్థులు నమోదు కాలేదు.",
        paper=size,
    )
    _audit(
        session,
        action="register.viewed",
        resource_id=year.id,
        resource_type="academic_year",
        summary={
            "register": "admission_withdrawal",
            "academic_year_id": year.id,
            "rows": len(lines),
        },
    )
    return templates.render_register(page)


@dataclass(frozen=True, slots=True)
class IssuedTransfer:
    """An issued (not cancelled) original transfer certificate: ids, serial and date only."""

    certificate_id: uuid.UUID
    student_id: uuid.UUID
    serial: str | None
    issued_on: dt.date


def issued_transfer_certificates(
    session: Session, student_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, IssuedTransfer]:
    """System read for the UDISE+ to-do list (``app.dq``, FO-03, FR-UDI-032): the issued
    original TC of each student that has one. ``student_ids`` MUST come from the caller's own
    scoped reads; no permission is applied here."""
    rows = repo.transfer_certificates_of(session, list(student_ids))
    return {
        sid: IssuedTransfer(
            certificate_id=row.id,
            student_id=sid,
            serial=row.serial,
            issued_on=(row.issued_at or row.created_at).astimezone(IST).date(),
        )
        for sid, row in rows.items()
    }


# A graduate who already has a transfer certificate stays a leaver when a promotion is undone.
students.register_leaver_check(issued_transfer_certificates)


# --- full data export and offboarding ------------------------------------------------------------


def export_records(session: Session) -> list[RecordTable]:
    """Worker only: the certificate register and serial counters of the current school for its
    full data export (``app.admin``; the caller checked ``tenant.export_all`` and audits the
    export). Printed values are C2 only (FR-CERT-009)."""
    return repo.export_tables(session)


# Certificates and serial counters (FR-PLT-005, ADR-0029). Registered with app.tenancy at
# import; purged before students, documents and the academic structure they reference.
_PURGE = purging.PurgeTables(
    deleted=(
        "sis.tc_requests",
        "sis.certificate_verifications",
        "sis.certificates",
        "sis.certificate_counters",
    )
)


def tenant_data_counts(session: Session) -> dict[str, int]:
    """Rows of the current school in this module's tables (offboarding inventory)."""
    return _PURGE.count(session)


def purge_tenant_data(session: Session) -> dict[str, int]:
    """Delete the current school's rows of this module (offboarding only: the database allows it
    only as ``sos_purger`` for a school in ``offboarding``)."""
    return _PURGE.delete(session)


tenancy.register_data_owner(
    tenancy.TenantDataOwner(name="certificates", count=tenant_data_counts, purge=purge_tenant_data)
)


def issued_count(session: Session, start: dt.datetime, end: dt.datetime) -> int:
    """Certificates of the whole school issued in ``[start, end)`` (later cancellations
    included): a count only, for the weekly management brief (FR-BRF-005). No permission check:
    the caller (``app.brief``) checks ``brief.read``."""
    return repo.count_issued_between(session, start, end)


def waiting_for(session: Session, ctx: UserContext) -> int:
    """How many certificate requests of the school wait for ``ctx``'s decision (pending, asked
    for by someone else): a count only, for the Today card (FR-FIT-125). The caller
    (``app.brief``) checks the school-wide ``certificate.approve``."""
    return repo.count_pending_for(session, ctx.membership_id)


__all__ = [
    "APPROVE",
    "ISSUE",
    "READ",
    "REGISTER",
    "RENDER_EVENT",
    "RENDER_TASK",
    "CertificateBlocked",
    "CertificateNotIssued",
    "CertificateNotPending",
    "FormatChanged",
    "IssuedTransfer",
    "NoCurrentYear",
    "NotRequester",
    "SelfApprovalForbidden",
    "VerificationExists",
    "VerificationNotActive",
    "add_verification",
    "admission_register_page",
    "approve",
    "cancel",
    "certificate_ids_of_student",
    "check_register",
    "download_url",
    "export_records",
    "formats_catalog",
    "get_certificate",
    "get_verification",
    "issued_count",
    "issued_transfer_certificates",
    "list_certificates",
    "mark_pdf_failed",
    "paper_options",
    "preview",
    "print_page",
    "print_pages",
    "purge_tenant_data",
    "register_page",
    "reject",
    "render_pdf",
    "request_certificate",
    "request_duplicate",
    "retry_render",
    "serial_numbers",
    "set_serial_start",
    "settings",
    "subject_report",
    "tenant_data_counts",
    "transfer_stay",
    "types_catalog",
    "verify_base_url",
    "verify_publicly",
    "verify_url",
    "withdraw",
    "withdraw_verification",
]
