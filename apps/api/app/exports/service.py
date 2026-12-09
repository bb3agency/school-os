"""Exports public API: board/portal pre-check reports and student lists (US-501 AC4, US-901;
FR-EXP-001..004; SEC-017; invariants 3, 4, 7). Other modules call only these functions.

Flow (docs/04 §6, §8.2)::

    POST /exports               request_precheck()      checks, freezes the requester's students,
    POST /exports/student-list  request_student_list()  job run + export row + audit
                                                        ``export.requested`` + outbox event
    worker exports.generate     run_export()            (queue "exports"; XLSX/CSV only) or
    worker exports.render                               (queue "pdf"; whenever a PDF is wanted):
                                                        re-resolves the requester's CURRENT
                                                        permissions and reach, re-runs the DQ
                                                        checks (pre-checks), builds the files,
                                                        stores them (private, SSE-KMS), then ONE
                                                        transaction: file rows, status ready,
                                                        job succeeded, audit ``export.completed``,
                                                        notification ``export.ready``
    GET  /exports/{id}/download-url  download_url()     presigned GET <= 5 min, audit
                                                        ``export.downloaded`` (own or not)
    beat exports.purge_expired  purge_expired()         files deleted 7 days after completion
                                                        (or the school's shorter retention
                                                        setting, FR-ADM-002)

Print jobs (R1; FR-DQ-047, FR-APC-007): ``POST /exports/readiness-slips`` and
``POST /exports/apaar-consent-forms`` freeze the students of one student or one section with
the permissions and reach of the browser print views (``dq.readiness.read``;
``apaar.consent.read`` or ``apaar.consent.record``) plus ``student.read_basic`` and step-up;
R3-1B adds ``POST /exports/consent-forms`` (FR-DPDP-023: forms for optional purposes,
``consent.read`` or ``consent.record``, built by ``app.privacy``). The worker (queue ``pdf``)
asks ``app.dq`` / ``app.apaar`` / ``app.privacy`` for the page with the requester's
current reach and prints it with :func:`app.core.pdf.render_document` (a parent-facing Telugu
page gets the bundled font, owner decision D9). Files, downloads, retention and audit are the
exports' own.

Rules:

- **Reach (SEC-015, invariant 3).** Students come only from ``students.list_students_in_scope``
  with the requester's context; findings only from ``dq.service`` with the same context.
- **Who sees whose exports (ADR-0021).** Your own exports: always (the files while you still
  hold the export's permission). Someone else's: the details with ``export.read_all``, the files
  with ``export.download_any`` (always step-up, and only with school-wide ``student.read_basic``,
  plus school-wide ``student.read_sensitive`` for exports with restricted values, so the
  permission never widens what the downloader could see). Anyone else gets 404, like other
  schools' ids; a holder of ``export.read_all`` without ``export.download_any`` gets 403
  ``not_own_export`` on the download.
- **Sensitive data (docs/07 §8, docs/08 §5).** Restricted (C3) values are masked (``••••``)
  unless explicitly included by a holder of ``student.read_sensitive``; the audit event lists
  the restricted columns included (``sensitive_columns``), never their values. The
  Aadhaar-as-printed fields are never exported; ``aadhaar_last4`` is shown only as
  ``XXXX XXXX 1234``. Findings carry the masked values the DQ engine stored.
- **Cells (SEC-017, invariant 4).** Every cell passes :func:`app.exports.tables.safe_cell`.
- **Step-up (FR-EXP-004, ADR-0021).** Every export needs MFA within 5 minutes to be requested
  (route guard, checked again here). Downloading your own student list or an export with
  restricted values needs it too, as does every download of someone else's export.
- **Audit (FR-EXP-003, invariant 7)** in the same transaction, IDs/codes/counts only; the
  export row keeps the exact student ids and the audit event binds them with a digest.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import uuid
from collections.abc import Callable, Collection, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Any, Final
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.apaar import service as apaar
from app.audit import service as audit
from app.authz.context import UserContext
from app.authz.http import Page, decode_cursor, encode_cursor
from app.authz.resolver import build_snapshot
from app.core import holds, retention
from app.core import purge as purging
from app.core.config import get_settings
from app.core.db import tenant_session
from app.core.errors import Conflict, Forbidden, NotFound, StepUpRequired, ValidationFailed
from app.core.ids import new_id
from app.core.languages import output_language, telugu_text
from app.core.logging import get_context, get_logger
from app.core.pdf import (
    PdfRenderer,
    PrintDocument,
    get_renderer,
    render_document,
    render_documents,
)
from app.core.pdf import load_config as pdf_config
from app.documents import service as documents
from app.dq import service as dq
from app.exports import repository as repo
from app.exports import scheme_packs as schemes
from app.exports.config import (
    STRUCTURE_COLUMNS,
    ExportsConfig,
    Language,
    ProfileLayout,
    load_config,
)
from app.exports.models import Export
from app.exports.pack_schemas import SchemeAttendancePdfCreate
from app.exports.report import (
    FindingLine,
    PrecheckInput,
    ReadyLine,
    build_precheck,
    render_precheck_html,
)
from app.exports.schemas import (
    ConsentFormsCreate,
    ExportDownloadOut,
    ExportFileOut,
    ExportOut,
    ExportProfileOut,
    ExportRequesterOut,
    ExportScopeIn,
    PrecheckCreate,
    PurposeConsentFormsCreate,
    ReadinessSlipsCreate,
    RequestedBy,
    StudentListCreate,
)
from app.exports.subjects import subject_report  # R3-1A contributor (FR-DPDP-008)
from app.exports.tables import (
    CSV_MIME,
    PDF_MIME,
    XLSX_MIME,
    Table,
    typed_digits12,
    write_csv,
    write_xlsx,
)
from app.identity import service as identity
from app.identity.principal import STEP_UP_MAX_AGE
from app.notifications import service as notifications
from app.ops import service as ops
from app.privacy import consents_service as consents
from app.students import service as students
from app.tenancy import service as tenancy

log = get_logger(__name__)

STUDENT_READ: Final = "student.read_basic"
SENSITIVE: Final = "student.read_sensitive"
DQ_READ: Final = "dq.findings.read"
BOARD: Final = "export.board"
PORTAL: Final = "export.portal"
STUDENT_EXPORT: Final = "student.export"
READ_ALL: Final = "export.read_all"
DOWNLOAD_ANY: Final = "export.download_any"
EXPORT_PERMISSIONS: Final = (BOARD, PORTAL, STUDENT_EXPORT)

READINESS_READ: Final = "dq.readiness.read"
CONSENT_READ: Final = "apaar.consent.read"
CONSENT_RECORD: Final = "apaar.consent.record"
SLIPS: Final = "readiness_slips"
CONSENT_FORMS: Final = "apaar_consent_forms"
# R3-1B (FR-DPDP-023): consent forms for the school's optional purposes.
PURPOSE_READ: Final = "consent.read"
PURPOSE_RECORD: Final = "consent.record"
PURPOSE_FORMS: Final = "consent_forms"
# Parent-facing forms keep the school's language (D9), whatever SOS_TELUGU_ENABLED says.
PARENT_FORM_KINDS: Final = (CONSENT_FORMS, PURPOSE_FORMS)
# FO-11 follow-up (FR-COMP-074, D88): a scheme's attendance lists of several sections in one PDF.
SCHEME_ATTENDANCE: Final = "scheme_attendance"
# Scope entries of a print job that are keys or dates, not ids: kept for the worker, not shown.
NON_ID_SCOPE_KEYS: Final = frozenset({"scheme_key", "period"})
ATTENDANCE_READ: Final = schemes.ATTENDANCE_READ
# Print jobs (R1): pages that also have a browser print view, printed to one PDF by the worker.
PRINT_KINDS: Final = (SLIPS, CONSENT_FORMS, PURPOSE_FORMS, SCHEME_ATTENDANCE)
PRINT_LAYOUT_VERSION: Final = 1

KIND_OF_LAYOUT: Final = {"board": "board_precheck", "portal": "portal_precheck"}
PERMISSION_OF_KIND: Final = {
    "board_precheck": BOARD,
    "portal_precheck": PORTAL,
    "student_list": STUDENT_EXPORT,
    SLIPS: READINESS_READ,
    CONSENT_FORMS: CONSENT_READ,
    PURPOSE_FORMS: PURPOSE_READ,
    SCHEME_ATTENDANCE: ATTENDANCE_READ,
}
# Any one of these permits the kind (the consent forms' print views take read or record).
PERMISSIONS_OF_KIND: Final[dict[str, tuple[str, ...]]] = {
    **{kind: (permission,) for kind, permission in PERMISSION_OF_KIND.items()},
    CONSENT_FORMS: (CONSENT_READ, CONSENT_RECORD),
    PURPOSE_FORMS: (PURPOSE_READ, PURPOSE_RECORD),
}
# Every permission that lets someone make, see and download their own exports.
OWN_EXPORT_PERMISSIONS: Final = (
    *EXPORT_PERMISSIONS,
    READINESS_READ,
    CONSENT_READ,
    CONSENT_RECORD,
    PURPOSE_READ,
    PURPOSE_RECORD,
    ATTENDANCE_READ,
)

# R3-1A module documents (ADR-0048): one PDF another module builds (the access report, a filled
# privacy notice). Requested, listed and downloaded only through the owning module's routes,
# which check its own permissions; never listed or downloadable under /exports.
SUBJECT_REPORT: Final = "subject_report"
PRIVACY_NOTICE: Final = "privacy_notice"
# FC-07/FO-12 follow-up (FR-COMP-071, D88): an inspection pack's parts in one PDF (compliance).
INSPECTION_PACK: Final = "inspection_pack"
# Wave F7 (FR-PTM-013): one section's parent-teacher meeting pack in one PDF (ptm).
PTM_PACK: Final = "ptm_pack"
# Wave F10 (FR-EXM-030; ADR-0074): one section's hall tickets in one PDF (academics).
HALL_TICKETS: Final = "hall_tickets"
MODULE_KINDS: Final = (SUBJECT_REPORT, PRIVACY_NOTICE, INSPECTION_PACK, PTM_PACK, HALL_TICKETS)

GENERATE_EVENT: Final = "export.requested"
RENDER_EVENT: Final = "export.render_requested"
GENERATE_TASK: Final = "exports.generate"
RENDER_TASK: Final = "exports.render"
PURGE_TASK: Final = "exports.purge_expired"
# FR-ADM-002: the school may keep export files for a shorter time than config retention_days.
RETENTION_CATEGORY: Final = "exports"
ops.register_outbox_route(GENERATE_EVENT, GENERATE_TASK)
ops.register_outbox_route(RENDER_EVENT, RENDER_TASK)

IST: Final = ZoneInfo("Asia/Kolkata")
MASK: Final = "••••"
MIME: Final = {"xlsx": XLSX_MIME, "csv": CSV_MIME, "pdf": PDF_MIME}
LIVE: Final = ("queued", "running")
FAILED_ORPHAN_AGE: Final = dt.timedelta(days=1)


# --- plumbing -------------------------------------------------------------------------------------


def _request_id() -> str | None:
    value = get_context().get("request_id")
    return value if isinstance(value, str) else None


def _audit(
    session: Session,
    action: str,
    export_id: uuid.UUID,
    summary: Mapping[str, Any],
    *,
    actor_type: str = "user",
    actor_id: uuid.UUID | None = None,
) -> None:
    audit.record(
        session,
        action=action,
        resource_type="export",
        resource_id=export_id,
        summary=summary,
        actor_type="system" if actor_type == "system" else "user",
        actor_id=actor_id,
        request_id=_request_id(),
    )


def _not_found() -> NotFound:
    return NotFound("Export not found")


def _need(ctx: UserContext, permission: str, *, code: str = "forbidden", detail: str) -> None:
    if not ctx.has(permission):
        raise Forbidden(detail, code=code)


def _require_step_up(ctx: UserContext) -> None:
    """SEC-005 / FR-EXP-004: MFA-backed sign-in within 5 minutes (428 ``step_up_required``)."""
    if not ctx.mfa or ctx.auth_time is None:
        raise StepUpRequired()
    age = dt.datetime.now(dt.UTC) - ctx.auth_time
    if age > STEP_UP_MAX_AGE or age < -dt.timedelta(seconds=30):
        raise StepUpRequired()


def _invalid(field: str, code: str, message_key: str | None = None) -> ValidationFailed:
    return ValidationFailed(
        [{"field": field, "code": code, "message_key": message_key or f"errors.exports.{code}"}]
    )


def student_ids_digest(student_ids: Collection[uuid.UUID]) -> str:
    """A fingerprint of the exact student set (sorted ids), recorded in the audit chain so the
    list kept on the export row can be checked against it (FR-EXP-003)."""
    joined = "\n".join(sorted(str(i) for i in student_ids)).encode()
    return str(uuid.UUID(bytes=hashlib.sha256(joined).digest()[:16]))


def member_context(
    tenant_id: uuid.UUID, user_id: uuid.UUID, membership_id: uuid.UUID
) -> UserContext:
    """The requester's CURRENT permissions and scopes, for work done on their behalf in a
    worker (a role removed after the request stops the export). Opens its own transaction."""
    snap = build_snapshot(identity.membership_access(tenant_id, user_id, membership_id))
    return UserContext(
        user_id=user_id,
        tenant_id=tenant_id,
        membership_id=membership_id,
        roles=snap.roles,
        permissions=snap.permissions,
        scopes=snap.scopes,
        mfa=True,
        auth_time=None,
        scoped_permissions=snap.scoped_permissions,
    )


# --- profiles -------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Profile:
    key: str
    version: int
    label_en: str
    label_te: str
    required_fields: tuple[str, ...]
    verified: bool
    layout: ProfileLayout

    @property
    def kind(self) -> str:
        return KIND_OF_LAYOUT[self.layout.kind]

    def label(self, language: Language) -> str:
        return self.label_te if language == "te" else self.label_en


def _profiles() -> dict[str, _Profile]:
    cfg = load_config()
    out: dict[str, _Profile] = {}
    for p in dq.profiles_catalog():
        layout = cfg.profiles.get(p.key)
        if layout is None:
            continue
        missing = set(p.required_fields) - set(layout.fields)
        if missing:  # configuration error, caught by tests (FR-EXP-001)
            raise RuntimeError(f"export layout {p.key} lacks required fields {sorted(missing)}")
        out[p.key] = _Profile(
            key=p.key,
            version=p.version,
            label_en=p.label_en,
            label_te=p.label_te,
            required_fields=tuple(p.required_fields),
            verified=p.verified,
            layout=layout,
        )
    return out


def _profile(profile_key: str) -> _Profile:
    profile = _profiles().get(profile_key)
    if profile is None:
        raise _invalid("profile_key", "unknown_profile", "errors.dq.unknown_profile")
    return profile


def list_profiles(
    ctx: UserContext, session: Session, *, include_all: bool = False
) -> list[ExportProfileOut]:
    """Pre-check profiles with their target field order; ``allowed`` says whether the caller
    holds the profile's permission (``export.board`` or ``export.portal``). Board profiles of
    boards the school did not declare are left out unless ``include_all`` (FR-TEN-020)."""
    shown = {p.key: p for p in dq.school_profiles(session, include_all=include_all)}
    return [
        ExportProfileOut(
            key=p.key,
            kind=p.layout.kind,
            permission=PERMISSION_OF_KIND[p.kind],
            version=p.version,
            layout_version=p.layout.layout_version,
            label_en=p.label_en,
            label_te=telugu_text(p.label_te) or "",  # empty while Telugu is hidden (ADR-0036)
            fields=list(p.layout.fields),
            required_fields=list(p.required_fields),
            allowed=ctx.has(PERMISSION_OF_KIND[p.kind]),
            board=shown[p.key].board,
            verified=shown[p.key].verified,
            source=list(shown[p.key].source),
            superseded=shown[p.key].superseded,
        )
        for p in _profiles().values()
        if p.key in shown
    ]


# --- requests -------------------------------------------------------------------------------------


def _scope_json(scope: ExportScopeIn) -> dict[str, list[str]]:
    if scope.section_ids:
        return {"section_ids": [str(s) for s in scope.section_ids]}
    if scope.class_ids:
        return {"class_ids": [str(c) for c in scope.class_ids]}
    return {}


def _check_structure(session: Session, scope: ExportScopeIn) -> None:
    """Unknown (or other schools') sections and classes are a 422, like any bad reference."""
    for i, section_id in enumerate(scope.section_ids or ()):
        try:
            tenancy.get_section(session, section_id)
        except NotFound:
            raise _invalid(f"scope.section_ids.{i}", "not_found", "errors.not_found") from None
    for i, class_id in enumerate(scope.class_ids or ()):
        try:
            tenancy.get_class(session, class_id)
        except NotFound:
            raise _invalid(f"scope.class_ids.{i}", "not_found", "errors.not_found") from None


def _students_for(
    session: Session,
    ctx: UserContext,
    scope: ExportScopeIn,
    *,
    permissions: Sequence[str] = (),
) -> list[uuid.UUID]:
    """The students of ``scope`` the caller may read (current academic year), frozen for the
    export. ``permissions``: further grants whose scope must also reach each student (findings,
    restricted values; SEC-015: one role's school-wide read must not widen another role's
    scoped grant). 422 when there are none or too many."""
    _check_structure(session, scope)
    section_ids: Sequence[uuid.UUID] | None = scope.section_ids
    if not section_ids and not scope.class_ids:
        # "Every student you can see" is the students enrolled this year, as for a chosen
        # section: never those who left, finished or belong to an earlier year (FR-QA5-210).
        year = tenancy.get_current_academic_year(session)
        section_ids = (
            [s.id for s in tenancy.list_sections(session, academic_year_id=year.id)]
            if year is not None
            else []
        )
        if not section_ids:
            raise _invalid("scope", "no_students")
    ids = students.list_students_in_scope(
        session,
        ctx,
        section_ids=section_ids,
        class_ids=scope.class_ids,
        permissions=permissions,
    )
    if not ids:
        raise _invalid("scope", "no_students")
    if len(ids) > load_config().max_students:
        raise _invalid("scope", "too_many_students")
    return sorted(set(ids))


def _create(
    session: Session,
    ctx: UserContext,
    *,
    kind: str,
    formats: Sequence[str],
    language: str,
    scope: Mapping[str, list[str]],
    student_ids: Sequence[uuid.UUID],
    layout_version: int,
    profile: _Profile | None = None,
    profile_ref: tuple[str, int] | None = None,
    columns: Sequence[str] | None = None,
    include_sensitive: bool = False,
    sensitive_columns: Sequence[str] = (),
    details: Mapping[str, Any] | None = None,
) -> ExportOut:
    export_id = new_id()
    if kind not in PARENT_FORM_KINDS:
        # ``te`` is accepted (backward compatible) but gives English while Telugu is hidden.
        # Consent forms are parent-facing: their language is the school's choice (D9).
        language = output_language(language)
    profile_key: str | None = None
    profile_version: int | None = None
    if profile is not None:
        profile_key, profile_version = profile.key, profile.version
    elif profile_ref is not None:
        profile_key, profile_version = profile_ref
    task = RENDER_TASK if "pdf" in formats else GENERATE_TASK
    job = ops.start_job(
        session, task_name=task, idempotency_key=f"{task}:{export_id}", created_by=ctx.user_id
    )
    row = repo.insert_export(
        session,
        id=export_id,
        tenant_id=ctx.tenant_id,
        kind=kind,
        profile_key=profile_key,
        profile_version=profile_version,
        layout_version=layout_version,
        formats=list(formats),
        language=language,
        scope=dict(scope),
        columns=list(columns) if columns is not None else None,
        include_sensitive=include_sensitive,
        student_ids=list(student_ids),
        student_count=len(student_ids),
        status="queued",
        job_id=job.id,
        requested_by=ctx.user_id,
        requested_by_membership=ctx.membership_id,
    )
    _audit(
        session,
        "export.requested",
        export_id,
        {
            "kind": kind,
            "profile_key": profile_key,
            "profile_version": profile_version,
            "layout_version": layout_version,
            "formats": list(formats),
            "language": language,
            "scope": dict(scope),
            "columns": list(columns) if columns is not None else None,
            "include_sensitive": include_sensitive,
            "sensitive_columns": list(sensitive_columns),
            "students": len(student_ids),
            "student_ids_digest": student_ids_digest(student_ids),
            **(details or {}),
        },
    )
    ops.enqueue_event(
        session,
        RENDER_EVENT if task == RENDER_TASK else GENERATE_EVENT,
        {
            "export_id": export_id,
            "job_id": job.id,
            "user_id": ctx.user_id,
            "membership_id": ctx.membership_id,
        },
    )
    log.info("exports.requested", resource_type="export", resource_id=export_id, action=kind)
    return _outs(session, ctx, [row])[0]


def request_precheck(session: Session, ctx: UserContext, data: PrecheckCreate) -> ExportOut:
    """``POST /exports``: a pre-check report for a DQ profile (US-501 AC4) as XLSX (summary,
    findings blockers first, "ready to enter" sheet in the profile's field order) and/or an A4
    PDF. Needs the profile's permission (``export.board`` for board profiles, ``export.portal``
    for portal profiles), ``student.read_basic``, ``dq.findings.read`` and step-up (ADR-0021);
    ``include_sensitive`` also needs ``student.read_sensitive``. Restricted (C3) fields of the
    layout stay masked unless included; the audit event ``export.requested`` lists the ones
    included (``sensitive_columns``)."""
    profile = _profile(data.profile_key)
    _need(
        ctx,
        PERMISSION_OF_KIND[profile.kind],
        detail="You cannot make exports for this board or portal.",
    )
    _need(ctx, STUDENT_READ, detail="You cannot see student records.")
    _need(ctx, DQ_READ, detail="You cannot see data-quality findings.")
    if data.include_sensitive:
        _need(
            ctx,
            SENSITIVE,
            code="sensitive_not_allowed",
            detail="Restricted details can be included only by staff allowed to see them.",
        )
    _require_step_up(ctx)
    # The export grant's own scope must reach each student too (defence in depth, SEC-015).
    kind_grant = PERMISSION_OF_KIND[profile.kind]
    reach = (kind_grant, DQ_READ, SENSITIVE) if data.include_sensitive else (kind_grant, DQ_READ)
    ids = dq.board_students(
        session, profile.key, _students_for(session, ctx, data.scope, permissions=reach)
    )
    if not ids:  # every student follows another board here (FR-TEN-021, L-10)
        raise _invalid("scope", "no_students")
    sensitive: list[str] = []
    if data.include_sensitive:
        classes = _exportable_columns(session, load_config())
        sensitive = [k for k in profile.layout.fields if classes.get(k) == "C3"]
    return _create(
        session,
        ctx,
        kind=profile.kind,
        formats=data.format,
        language=data.language,
        scope=_scope_json(data.scope),
        student_ids=ids,
        layout_version=profile.layout.layout_version,
        profile=profile,
        include_sensitive=data.include_sensitive,
        sensitive_columns=sensitive,
    )


def _exportable_columns(session: Session, cfg: ExportsConfig) -> dict[str, str]:
    """Column key -> classification (``C1`` for structure columns)."""
    out = {
        a.key: a.classification
        for a in students.attribute_catalog(session)
        if a.key not in cfg.never_exported
    }
    out.update(dict.fromkeys(cfg.student_list.structure_columns, "C1"))
    return out


def request_student_list(session: Session, ctx: UserContext, data: StudentListCreate) -> ExportOut:
    """``POST /exports/student-list``: chosen columns for the students in scope as CSV or XLSX
    (``student.export``, step-up at the route and here). Restricted (C3) columns need
    ``student.read_sensitive`` (403 ``sensitive_not_allowed``); Aadhaar-as-printed fields are
    never exportable (422 ``column_not_exportable``). Audit: ``export.requested``."""
    cfg = load_config()
    _need(ctx, STUDENT_READ, detail="You cannot see student records.")
    _require_step_up(ctx)
    allowed = _exportable_columns(session, cfg)
    errors = [
        {
            "field": f"columns.{i}",
            "code": "column_not_exportable",
            "message_key": "errors.exports.column_not_exportable",
        }
        for i, c in enumerate(data.columns)
        if c not in allowed
    ]
    if errors:
        raise ValidationFailed(errors)
    sensitive = [c for c in data.columns if allowed[c] == "C3"]
    if sensitive:
        _need(
            ctx,
            SENSITIVE,
            code="sensitive_not_allowed",
            detail="Restricted details can be exported only by staff allowed to see them.",
        )
    # student.export's own scope must reach each student too (defence in depth, SEC-015).
    reach = (STUDENT_EXPORT, SENSITIVE) if sensitive else (STUDENT_EXPORT,)
    ids = _students_for(session, ctx, data.scope, permissions=reach)
    return _create(
        session,
        ctx,
        kind="student_list",
        formats=[data.format],
        language=data.language,
        scope=_scope_json(data.scope),
        student_ids=ids,
        layout_version=cfg.student_list.layout_version,
        columns=data.columns,
        include_sensitive=bool(sensitive),
        sensitive_columns=sensitive,
    )


# --- print jobs (R1: slips and consent forms as PDF) ----------------------------------------------


def _print_scope(
    student_id: uuid.UUID | None, section_id: uuid.UUID | None
) -> dict[str, list[str]]:
    if student_id is not None:
        return {"student_ids": [str(student_id)]}
    return {"section_ids": [str(section_id)]}


def request_scheme_attendance(
    session: Session, ctx: UserContext, data: SchemeAttendancePdfCreate
) -> ExportOut:
    """``POST /exports/scheme-attendance`` (FR-COMP-074): one scheme's attendance lists of up
    to ``max_combined_parts`` sections for one period as one A4 PDF (each section on its own
    pages, as the print view prints it). ``attendance.read`` in every section's scope (404
    outside it), ``student.read_basic`` and step-up (ADR-0021). The students are frozen; the
    download checks they are still in reach. Audit ``export.requested``."""
    _need(ctx, ATTENDANCE_READ, detail="You cannot see attendance.")
    _need(ctx, STUDENT_READ, detail="You cannot see student records.")
    _require_step_up(ctx)
    sections = list(dict.fromkeys(data.section_ids))
    if len(sections) > pdf_config().max_combined_parts:
        raise _invalid("section_ids", "too_many_sections")
    ids: list[uuid.UUID] = []
    for section_id in sections:
        out = schemes.attendance_list(
            session,
            ctx,
            scheme_key=data.scheme_key,
            section_id=section_id,
            from_date=data.from_date,
            to_date=data.to_date,
        )
        ids.extend(s.student_id for s in out.students if s.student_id not in ids)
    _check_print_size(ids)
    return _create(
        session,
        ctx,
        kind=SCHEME_ATTENDANCE,
        formats=["pdf"],
        language="en",
        scope={
            "section_ids": [str(s) for s in sections],
            "scheme_key": [data.scheme_key],
            "period": [data.from_date.isoformat(), data.to_date.isoformat()],
        },
        student_ids=ids,
        layout_version=PRINT_LAYOUT_VERSION,
        details={
            "scheme_key": data.scheme_key,
            "sections": len(sections),
            "from_date": data.from_date.isoformat(),
            "to_date": data.to_date.isoformat(),
        },
    )


def _check_print_size(ids: Sequence[uuid.UUID]) -> None:
    if not ids:
        raise _invalid("scope", "no_students")
    if len(ids) > load_config().max_students:
        raise _invalid("scope", "too_many_students")


def request_readiness_slips(
    session: Session, ctx: UserContext, data: ReadinessSlipsCreate
) -> ExportOut:
    """``POST /exports/readiness-slips`` (FR-DQ-047): the parent verification slips of one
    student or one section as one A4 PDF, printed by the worker. The same permission and reach
    as the slips print view (``dq.readiness.read``, class teachers their sections; 404
    outside), plus ``student.read_basic`` and step-up like every export (ADR-0021).
    ``include_sensitive`` prints Aadhaar-as-printed values and needs ``student.read_sensitive``
    reaching every student (403 ``sensitive_not_allowed``); never an Aadhaar number. The
    students are frozen in print order. Audit ``export.requested``."""
    _need(ctx, READINESS_READ, detail="You cannot see board and portal readiness.")
    _need(ctx, STUDENT_READ, detail="You cannot see student records.")
    if data.include_sensitive:
        _need(
            ctx,
            SENSITIVE,
            code="sensitive_not_allowed",
            detail="Restricted details can be included only by staff allowed to see them.",
        )
    _require_step_up(ctx)
    version, ids = dq.readiness_slip_students(
        session,
        ctx,
        data.profile_key,
        student_id=data.student_id,
        section_id=data.section_id,
        include_ready=data.include_ready,
    )
    _check_print_size(ids)
    if data.include_sensitive:
        reach = set(students.list_students_in_scope(session, ctx, permissions=(SENSITIVE,)))
        if not set(ids) <= reach:
            raise Forbidden(
                "Some of these students' restricted details are outside what you may see.",
                code="sensitive_not_allowed",
            )
    return _create(
        session,
        ctx,
        kind=SLIPS,
        formats=["pdf"],
        language="en",
        scope=_print_scope(data.student_id, data.section_id),
        student_ids=ids,
        layout_version=PRINT_LAYOUT_VERSION,
        profile_ref=(data.profile_key, version),
        include_sensitive=data.include_sensitive,
        sensitive_columns=["aadhaar_as_printed"] if data.include_sensitive else [],
        details={"include_ready": data.include_ready},
    )


def request_consent_forms(
    session: Session, ctx: UserContext, data: ConsentFormsCreate
) -> ExportOut:
    """``POST /exports/apaar-consent-forms`` (FR-APC-007): the APAAR consent forms of one
    student or one section (optionally only one consent state) as one A4 PDF, printed by the
    worker in the school's parent-form language (or ``language``; Telugu works whatever
    ``SOS_TELUGU_ENABLED`` says, owner decision D9). The same permissions and reach as the
    print views (``apaar.consent.read`` or ``apaar.consent.record``; 404 outside; 409
    ``no_forms`` / ``too_many_forms``), plus ``student.read_basic`` and step-up (ADR-0021).
    The form never carries an Aadhaar number. Audit ``export.requested``."""
    if not (ctx.has(CONSENT_READ) or ctx.has(CONSENT_RECORD)):
        raise Forbidden("You cannot see the APAAR consent register.")
    _need(ctx, STUDENT_READ, detail="You cannot see student records.")
    _require_step_up(ctx)
    if data.student_id is not None and data.status is not None:
        raise _invalid("status", "section_only")
    language, ids = apaar.form_targets(
        session,
        ctx,
        student_id=data.student_id,
        section_id=data.section_id,
        status=data.status,
        language=data.language,
    )
    _check_print_size(ids)
    return _create(
        session,
        ctx,
        kind=CONSENT_FORMS,
        formats=["pdf"],
        language=language,
        scope=_print_scope(data.student_id, data.section_id),
        student_ids=ids,
        layout_version=PRINT_LAYOUT_VERSION,
        details={
            "status_filter": data.status,
            "form_version": apaar.settings().form_version,
        },
    )


def request_purpose_consent_forms(
    session: Session, ctx: UserContext, data: PurposeConsentFormsCreate
) -> ExportOut:
    """``POST /exports/consent-forms`` (FR-DPDP-023): the consent forms for the school's optional
    purposes of one student or one section (optionally only students with a purpose not answered
    yet) as one A4 PDF, in the school's parent language (or ``language``). The same permissions
    and reach as the print view (``consent.read`` or ``consent.record``; 404 outside; 409
    ``no_forms`` / ``too_many_forms`` / ``no_purposes``), plus ``student.read_basic`` and step-up.
    Never an Aadhaar number. Audit ``export.requested``."""
    if not (ctx.has(PURPOSE_READ) or ctx.has(PURPOSE_RECORD)):
        raise Forbidden("You cannot see the consent register.")
    _need(ctx, STUDENT_READ, detail="You cannot see student records.")
    _require_step_up(ctx)
    if data.student_id is not None and data.only_unanswered:
        raise _invalid("only_unanswered", "section_only")
    language, ids = consents.form_targets(
        session,
        ctx,
        student_id=data.student_id,
        section_id=data.section_id,
        only_unanswered=data.only_unanswered,
        language=data.language,
    )
    _check_print_size(ids)
    return _create(
        session,
        ctx,
        kind=PURPOSE_FORMS,
        formats=["pdf"],
        language=language,
        scope=_print_scope(data.student_id, data.section_id),
        student_ids=ids,
        layout_version=PRINT_LAYOUT_VERSION,
        details={
            "only_unanswered": data.only_unanswered,
            "form_layout_version": consents.settings().form_layout_version,
        },
    )


# --- reads ----------------------------------------------------------------------------------------


def _own(ctx: UserContext, row: Export) -> bool:
    return row.requested_by_membership == ctx.membership_id


def _download_problem(ctx: UserContext, row: Export) -> Forbidden | None:
    """Why the caller may not download ``row``'s files (permissions only; step-up and the
    export's state are checked by :func:`download_url`)."""
    return _own_problem(ctx, row) if _own(ctx, row) else _others_problem(ctx, row)


def _holds_kind(ctx: UserContext, kind: str) -> bool:
    return any(ctx.has(p) for p in PERMISSIONS_OF_KIND[kind])


def _own_problem(ctx: UserContext, row: Export) -> Forbidden | None:
    if not _holds_kind(ctx, row.kind):
        return Forbidden("You can no longer download this export.")
    # AA-12: the files hold student records; reading them still needs read_basic.
    if not ctx.has(STUDENT_READ):
        return Forbidden(
            "You can no longer see student records, so you cannot download this export.",
            code="student_read_required",
        )
    if row.include_sensitive and not ctx.has(SENSITIVE):
        return Forbidden(
            "You can no longer download restricted details.", code="sensitive_not_allowed"
        )
    return None


def _reach_of(row: Export) -> tuple[str, ...]:
    """The grants whose scope had to reach every frozen student when ``row`` was requested
    (besides ``student.read_basic``), as :func:`request_precheck` and
    :func:`request_student_list` check them: the kind's own grant (``export.board`` /
    ``export.portal``, ``student.export``, ``dq.readiness.read``, ``attendance.read``; SEC-015),
    ``dq.findings.read`` for pre-checks, ``student.read_sensitive`` when included. Parent forms
    are checked by :func:`_frozen_out_of_scope` itself (either consent grant)."""
    reach: list[str] = []
    if row.kind not in PARENT_FORM_KINDS and row.kind in PERMISSION_OF_KIND:
        reach.append(PERMISSION_OF_KIND[row.kind])
    if row.kind in KIND_OF_LAYOUT.values():
        reach.append(DQ_READ)
    if row.include_sensitive:
        reach.append(SENSITIVE)
    return tuple(reach)


def _frozen_out_of_scope(session: Session, ctx: UserContext, row: Export) -> Forbidden | None:
    """AA-12: the requester's student scope may have shrunk since the export was frozen.
    Every frozen student must still be within their current reach (``student.read_basic`` and
    the grants of :func:`_reach_of`), or the download is refused."""
    frozen = set(row.student_ids or ())
    if not frozen:
        return None
    reach: set[uuid.UUID] = set()
    if row.kind in PARENT_FORM_KINDS:
        # The forms' print views take either consent permission, each with its own scope.
        for permission in PERMISSIONS_OF_KIND[row.kind]:
            if ctx.has(permission):
                reach.update(
                    students.list_students_in_scope(session, ctx, permissions=(permission,))
                )
    else:
        reach.update(students.list_students_in_scope(session, ctx, permissions=_reach_of(row)))
    if frozen <= reach:
        return None
    return Forbidden(
        "Some students in this export are no longer in your classes or reach. Make a new export.",
        code="students_out_of_scope",
    )


def _others_problem(ctx: UserContext, row: Export) -> Forbidden | None:
    if not ctx.has_school_wide(DOWNLOAD_ANY):  # an export is of any class (FR-IAM-038)
        return Forbidden(
            "You can download only your own exports. Ask the person who made it, or make a "
            "new one.",
            code="not_own_export",
        )
    # ADR-0021: export.download_any never widens what the downloader could see.
    if not (ctx.has(STUDENT_READ) and ctx.scope_for(STUDENT_READ).school_wide):
        return Forbidden("Downloading other staff's exports needs access to every student.")
    if row.include_sensitive and not (ctx.has(SENSITIVE) and ctx.scope_for(SENSITIVE).school_wide):
        return Forbidden(
            "This export has restricted details you are not allowed to see.",
            code="sensitive_not_allowed",
        )
    return None


def _outs(session: Session, ctx: UserContext, rows: Sequence[Export]) -> list[ExportOut]:
    """API view of ``rows``: files (while they exist), the requester's name, and whether the
    row is the caller's own and downloadable by the caller."""
    files = repo.files_of(session, [r.id for r in rows])
    names = identity.member_display_names(session, {r.requested_by_membership for r in rows})
    return [
        ExportOut(
            id=row.id,
            kind=row.kind,
            profile_key=row.profile_key,
            profile_version=row.profile_version,
            layout_version=row.layout_version,
            formats=list(row.formats),
            language=row.language,
            scope={
                k: [uuid.UUID(str(v)) for v in vs]
                for k, vs in (row.scope or {}).items()
                if k not in NON_ID_SCOPE_KEYS
            },
            columns=list(row.columns) if row.columns is not None else None,
            include_sensitive=row.include_sensitive,
            student_count=row.student_count,
            status=row.status,
            error_code=row.error_code,
            created_at=row.created_at,
            started_at=row.started_at,
            finished_at=row.finished_at,
            expires_at=row.expires_at,
            files=[
                ExportFileOut(format=f.format, content_type=f.content_type, size_bytes=f.size_bytes)
                for f in files.get(row.id, [])
                if row.files_deleted_at is None
            ],
            requested_by=ExportRequesterOut(
                membership_id=row.requested_by_membership,
                display_name=names.get(row.requested_by_membership),
            ),
            own=_own(ctx, row),
            can_download=_download_problem(ctx, row) is None,
        )
        for row in rows
    ]


def _visible(
    session: Session, ctx: UserContext, export_id: uuid.UUID, *, others: Collection[str]
) -> Export:
    """The caller's own export, or someone else's when the caller holds one of ``others`` for
    the whole school (404 otherwise, and for other schools' or unknown ids: existence is never
    revealed).
    Module documents (access reports, notices) are reached only through their module."""
    row = repo.get_export(session, export_id)
    if row is None or row.kind in MODULE_KINDS:
        raise _not_found()
    if not (_own(ctx, row) or any(ctx.has_school_wide(p) for p in others)):
        raise _not_found()
    return row


def _after(cursor: str | None) -> tuple[dt.datetime, uuid.UUID] | None:
    value = decode_cursor(cursor)
    if value is None:
        return None
    try:
        created = dt.datetime.fromisoformat(str(value["t"]))
        last = uuid.UUID(str(value["i"]))
    except (KeyError, ValueError) as exc:
        raise _invalid("cursor", "invalid", "errors.invalid_cursor") from exc
    if created.tzinfo is None:
        raise _invalid("cursor", "invalid", "errors.invalid_cursor")
    return created, last


def list_exports(
    session: Session,
    ctx: UserContext,
    *,
    limit: int = 50,
    cursor: str | None = None,
    requested_by: RequestedBy = "me",
) -> Page[ExportOut]:
    """Exports newest first: the caller's own (``requested_by="me"``, default) or every export
    of the school (``"all"``: needs ``export.read_all``, else 403)."""
    if requested_by == "all" and not ctx.has_school_wide(READ_ALL):
        raise Forbidden("You can see only your own exports.")
    rows = repo.list_exports(
        session,
        None if requested_by == "all" else ctx.membership_id,
        after=_after(cursor),
        limit=limit + 1,
        exclude_kinds=MODULE_KINDS,
    )
    page = rows[:limit]
    next_cursor = None
    if len(rows) > limit and page:
        last = page[-1]
        next_cursor = encode_cursor({"t": last.created_at.isoformat(), "i": str(last.id)})
    return Page[ExportOut](data=_outs(session, ctx, page), next_cursor=next_cursor)


def get_export(session: Session, ctx: UserContext, export_id: uuid.UUID) -> ExportOut:
    """One export: your own, or anyone's with ``export.read_all`` (404 otherwise)."""
    return _outs(session, ctx, [_visible(session, ctx, export_id, others=(READ_ALL,))])[0]


def _needs_step_up(ctx: UserContext, row: Export) -> bool:
    return not _own(ctx, row) or row.kind == "student_list" or row.include_sensitive


def _stem(row: Export) -> str:
    if row.kind == SLIPS:
        return f"verification-slips-{row.profile_key}"
    if row.kind == CONSENT_FORMS:
        return "apaar-consent-forms"
    if row.kind == PURPOSE_FORMS:
        return "consent-forms"
    return f"precheck-{row.profile_key}" if row.profile_key else "students"


def download_url(
    session: Session, ctx: UserContext, export_id: uuid.UUID, file_format: str | None = None
) -> ExportDownloadOut:
    """A presigned GET (<= 5 minutes, attachment) for one file of a ready export.

    Your own: you must still hold the export's permission and ``student.read_basic`` (403
    ``student_read_required``), and every frozen student must still be within your reach
    (with the findings and restricted-value grants the request needed; 403
    ``students_out_of_scope``, AA-12); student lists and exports with sensitive values need
    step-up (FR-EXP-004). Someone else's (ADR-0021): needs
    ``export.download_any`` with school-wide reach, always with step-up (403 ``not_own_export``
    for holders of ``export.read_all`` only; 404 for everyone else). Audit:
    ``export.downloaded`` with ``own_export`` and the requester's membership id."""
    row = _visible(session, ctx, export_id, others=(READ_ALL, DOWNLOAD_ANY))
    problem = _download_problem(ctx, row)
    if problem is None and _own(ctx, row):
        problem = _frozen_out_of_scope(session, ctx, row)
    if problem is not None:
        raise problem
    if _needs_step_up(ctx, row):
        _require_step_up(ctx)
    if row.status == "expired" or row.files_deleted_at is not None:
        raise Conflict(
            "This export's files were deleted (exports are kept for a few days). Make a new one.",
            code="export_expired",
        )
    if row.status == "failed":
        raise Conflict("This export could not be made. Make a new one.", code="export_failed")
    if row.status != "ready":
        raise Conflict("The export is not ready yet. Try again shortly.", code="export_not_ready")
    now = repo.now(session)
    if _expired(session, row, now):
        raise Conflict(
            "This export's files were deleted (exports are kept for a few days). Make a new one.",
            code="export_expired",
        )
    files = {f.format: f for f in repo.files_of(session, [row.id]).get(row.id, [])}
    wanted = file_format or row.formats[0]
    file = files.get(wanted)
    if file is None:
        raise NotFound("This export has no file in that format")
    local = now.astimezone(IST).strftime("%Y%m%d")
    filename = f"schoolos-{_stem(row)}-{local}-{str(row.id)[:8]}.{file.format}"
    url, expires_at = documents.export_download_url(
        session,
        row.id,
        file.object_key,
        content_type=file.content_type,
        filename=filename,
        ttl_s=load_config().download_url_ttl_s,
    )
    _audit(
        session,
        "export.downloaded",
        row.id,
        {
            "kind": row.kind,
            "format": file.format,
            "file_id": file.id,
            "own_export": _own(ctx, row),
            "requested_by_membership": row.requested_by_membership,
        },
    )
    log.info(
        "exports.downloaded",
        resource_type="export",
        resource_id=row.id,
        action="own" if _own(ctx, row) else "download_any",
    )
    return ExportDownloadOut(
        url=url,
        expires_at=expires_at,
        format=file.format,
        content_type=file.content_type,
        filename=filename,
    )


# --- worker: building the files -------------------------------------------------------------------


def _worker_session(
    tenant_id: uuid.UUID, user_id: uuid.UUID | None = None
) -> AbstractContextManager[Session]:
    return tenant_session(
        tenant_id, user_id, statement_timeout_ms=get_settings().worker_statement_timeout_ms
    )


class _Stop(Exception):
    """A permanent reason to fail the export (no retry)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _snapshot_language(row: Export) -> Language:
    if row.kind in PARENT_FORM_KINDS and row.language == "te":
        return "te"
    return output_language(row.language)


@dataclass(frozen=True, slots=True)
class _Snapshot:
    id: uuid.UUID
    kind: str
    profile_key: str | None
    formats: tuple[str, ...]
    language: Language
    scope: Mapping[str, Any]
    columns: tuple[str, ...]
    include_sensitive: bool
    student_ids: tuple[uuid.UUID, ...]
    job_id: uuid.UUID | None
    requested_by: uuid.UUID
    membership_id: uuid.UUID

    @classmethod
    def of(cls, row: Export) -> _Snapshot:
        return cls(
            id=row.id,
            kind=row.kind,
            profile_key=row.profile_key,
            formats=tuple(row.formats),
            # English while Telugu is hidden, also for a Telugu export queued before (ADR-0036);
            # consent forms are parent-facing and keep the school's language (D9).
            language=_snapshot_language(row),
            scope=dict(row.scope or {}),
            columns=tuple(row.columns or ()),
            include_sensitive=row.include_sensitive,
            student_ids=tuple(row.student_ids),
            job_id=row.job_id,
            requested_by=row.requested_by,
            membership_id=row.requested_by_membership,
        )


@dataclass(frozen=True, slots=True)
class _File:
    format: str
    filename: str
    data: bytes

    @property
    def content_type(self) -> str:
        return MIME[self.format]


@dataclass(frozen=True, slots=True)
class _Built:
    files: tuple[_File, ...]
    students: int
    findings: int = 0
    blockers: int = 0
    # Module documents may be kept for less than the school's export retention (the access
    # report: 24 hours, FR-DPDP-009).
    keep: dt.timedelta | None = None


def _permission_problem(ctx: UserContext, snap: _Snapshot) -> str | None:
    needed = [STUDENT_READ]
    if snap.kind not in ("student_list", *PRINT_KINDS):
        needed.append(DQ_READ)
    if snap.include_sensitive:
        needed.append(SENSITIVE)
    allowed = _holds_kind(ctx, snap.kind) and all(ctx.has(p) for p in needed)
    return None if allowed else "permission_revoked"


@dataclass(frozen=True, slots=True)
class _Placement:
    class_section: str | None
    class_code: str | None
    section: str | None
    roll_no: str | None
    sort: tuple[str, ...]


def _placements(session: Session, ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, _Placement]:
    """Class, section and roll number in the current academic year (sort key included)."""
    year = tenancy.get_current_academic_year(session)
    if year is None:
        return {}
    sections = {s.id: s for s in tenancy.list_sections(session, academic_year_id=year.id)}
    classes = {c.id: c for c in tenancy.list_classes(session)}
    out: dict[uuid.UUID, _Placement] = {}
    for sid, enrolments in students.active_enrolments(session, ids).items():
        current = [e for e in enrolments if e.academic_year_id == year.id]
        if not current:
            continue
        e = current[0]
        section = sections.get(e.section_id)
        klass = classes.get(section.class_id) if section else None
        code = klass.code if klass else None
        name = section.name if section else None
        roll = e.roll_no or ""
        out[sid] = _Placement(
            class_section=f"{code}-{name}" if code and name else None,
            class_code=code,
            section=name,
            roll_no=e.roll_no,
            sort=(
                f"{klass.sort_order:06d}" if klass else "999999",
                name or "",
                roll.rjust(8, "0") if roll.isdigit() else roll,
            ),
        )
    return out


def _format_value(
    value: str | None,
    *,
    key: str,
    data_type: str,
    date_format: str,
    value_maps: Mapping[str, Mapping[str, str]],
    cfg: ExportsConfig,
) -> str | None:
    if value is None:
        return None
    if key == "aadhaar_last4":
        return cfg.aadhaar_last4_display.format(last4=value[-4:])
    if data_type == "digits12":
        # ADR-0037 option (a): the typed APAAR ID is written unmasked; free text never is.
        return typed_digits12(value)
    if data_type == "date":
        try:
            return dt.date.fromisoformat(value).strftime(date_format)
        except ValueError:
            return value
    mapped = value_maps.get(key, {}).get(value)
    return mapped if mapped is not None else value


def _now_ist() -> str:
    return dt.datetime.now(IST).strftime("%d/%m/%Y %H:%M")


def _scope_label(
    session: Session, scope: Mapping[str, Any], cfg: ExportsConfig, lang: Language
) -> str:
    year = tenancy.get_current_academic_year(session)
    sections = (
        {s.id: s for s in tenancy.list_sections(session, academic_year_id=year.id)} if year else {}
    )
    classes = {c.id: c for c in tenancy.list_classes(session)}
    labels: list[str] = []
    for raw in scope.get("section_ids", []):
        section = sections.get(uuid.UUID(str(raw)))
        if section is not None:
            klass = classes.get(section.class_id)
            labels.append(f"{klass.code if klass else '?'}-{section.name}")
    for raw in scope.get("class_ids", []):
        klass = classes.get(uuid.UUID(str(raw)))
        if klass is not None:
            labels.append(klass.display_te if lang == "te" else klass.display_en)
    return ", ".join(sorted(labels)) or cfg.label("scope_all", lang)


def _catalog(session: Session) -> dict[str, Any]:
    return {a.key: a for a in students.attribute_catalog(session)}


def _attr_label(catalog: Mapping[str, Any], key: str | None, lang: Language) -> str | None:
    if key is None:
        return None
    attr = catalog.get(key)
    if attr is None:
        return key
    label: str = attr.label_te if lang == "te" else attr.label_en
    return label


_STRUCTURE_LABELS: Final = {
    "class": "col_class",
    "section": "col_section",
    "roll_no": "col_roll_no",
}
# Pre-check findings the export itself adds (FR-EXP-008): no value recorded for a coded field,
# or a value the board's code map has no code for.
CODE_MISSING_RULE: Final = "EXP-001"
CODE_UNMAPPED_RULE: Final = "EXP-002"


def _structure_value(place: _Placement | None, key: str) -> str | None:
    if place is None:
        return None
    if key == "class":
        return place.class_code
    if key == "section":
        return place.section
    return place.roll_no


def _code_finding(
    cfg: ExportsConfig,
    catalog: Mapping[str, Any],
    lang: Language,
    *,
    student_id: uuid.UUID,
    key: str,
    severity: str,
    missing: bool,
    source: str | None,
    admission_no: str | None,
    student: str | None,
    class_section: str | None,
) -> FindingLine:
    """A value the board's code map cannot fill: listed, never guessed (FR-EXP-008). The value
    itself is not repeated (restricted fields are masked here as in every finding)."""
    return FindingLine(
        student_id=student_id,
        severity=severity,
        admission_no=admission_no,
        student=student,
        class_section=class_section,
        rule_id=CODE_MISSING_RULE if missing else CODE_UNMAPPED_RULE,
        field=_attr_label(catalog, key, lang),
        values="" if source is None else f"{cfg.source_label(source, lang)}: {MASK}",
        explanation=cfg.label("code_missing" if missing else "code_unmapped", lang),
        route=cfg.label("code_route", lang),
    )


def _build_precheck(
    session: Session, ctx: UserContext, snap: _Snapshot, ids: Sequence[uuid.UUID]
) -> tuple[PrecheckInput, ExportsConfig]:
    cfg = load_config()
    profile = _profile(snap.profile_key or "")
    layout = profile.layout
    lang = snap.language
    catalog = _catalog(session)
    sensitive_fields = {
        k for k in layout.fields if k in catalog and catalog[k].classification == "C3"
    }
    fields = [k for k in layout.fields if k not in cfg.never_exported]
    canon = students.canonical_values(
        session,
        ids,
        set(fields) | {"full_name", "admission_no"},
        include_sensitive=snap.include_sensitive,
    )
    places = _placements(session, ids)
    ready: list[ReadyLine] = []
    code_findings: list[FindingLine] = []
    for sid in ids:
        per = canon.get(sid, {})
        place = places.get(sid)
        name = per["full_name"].value if "full_name" in per else None
        values: list[str | None] = []
        for key in fields:
            if key in STRUCTURE_COLUMNS:
                values.append(_structure_value(place, key))
                continue
            if key in sensitive_fields and not snap.include_sensitive:
                # Masked: the clerk enters it from the record (the summary says so); the code
                # check below would hint at the hidden value, so it runs only when shown.
                values.append(MASK)
                continue
            cv = per.get(key)
            raw = cv.value if cv is not None else None
            coded = layout.coded_values.get(key)
            if coded is not None:
                # FR-EXP-008: the board's code from the explicit map, never a guess.
                code = coded.codes.get(raw) if raw is not None else None
                values.append(code)
                if code is None:
                    code_findings.append(
                        _code_finding(
                            cfg,
                            catalog,
                            lang,
                            student_id=sid,
                            key=key,
                            severity=coded.severity,
                            missing=raw is None,
                            source=cv.source if cv is not None else None,
                            admission_no=per["admission_no"].value
                            if "admission_no" in per
                            else None,
                            student=name,
                            class_section=place.class_section if place else None,
                        )
                    )
                continue
            attr = catalog.get(key)
            values.append(
                _format_value(
                    raw,
                    key=key,
                    data_type=attr.data_type if attr is not None else "text",
                    date_format=layout.date_format,
                    value_maps=layout.value_maps,
                    cfg=cfg,
                )
            )
        ready.append(
            ReadyLine(
                student_id=sid,
                class_section=place.class_section if place else None,
                sort_key=(*(place.sort if place else ("999999", "", "")), name or "", str(sid)),
                values=tuple(values),
            )
        )
    findings = []
    for f in dq.findings_for_students(
        session, ctx, ids, profile_key=profile.key, limit=cfg.max_findings
    ):
        place = places.get(f.student.id)
        findings.append(
            FindingLine(
                student_id=f.student.id,
                severity=f.severity,
                admission_no=f.student.admission_no,
                student=f.student.display_name,
                class_section=place.class_section if place else None,
                rule_id=f.rule_id,
                field=_attr_label(catalog, f.attribute_key, lang),
                values="; ".join(
                    f"{cfg.source_label(v.source, lang)}: {v.masked or MASK}" for v in f.values
                ),
                explanation=f.explanation.te if lang == "te" else f.explanation.en,
                route="; ".join(r.te if lang == "te" else r.en for r in f.routes),
            )
        )
    findings.extend(code_findings)
    data = PrecheckInput(
        language=lang,
        school=tenancy.get_tenant(session).name,
        profile_label=profile.label(lang),
        export_ref=snap.id,
        generated_at=_now_ist(),
        scope_label=_scope_label(session, snap.scope, cfg, lang),
        field_labels=tuple(
            cfg.label(_STRUCTURE_LABELS[k], lang)
            if k in STRUCTURE_COLUMNS
            else (_attr_label(catalog, k, lang) or k)
            for k in fields
        ),
        findings=tuple(findings),
        ready=tuple(ready),
        sensitive_masked=bool(sensitive_fields) and not snap.include_sensitive,
    )
    return data, cfg


def _student_list(
    session: Session, snap: _Snapshot, ids: Sequence[uuid.UUID]
) -> tuple[Table, Table, ExportsConfig]:
    cfg = load_config()
    layout = cfg.student_list
    lang = snap.language
    catalog = _catalog(session)
    attrs = [c for c in snap.columns if c in catalog and c not in cfg.never_exported]
    if any(catalog[c].classification == "C3" for c in attrs) and not snap.include_sensitive:
        raise _Stop("sensitive_not_allowed")  # the frozen request says otherwise: refuse
    canon = students.canonical_values(
        session, ids, set(attrs) | {"full_name"}, include_sensitive=snap.include_sensitive
    )
    places = _placements(session, ids)
    structure_labels = {"class": "col_class", "section": "col_section", "roll_no": "col_roll_no"}
    header = tuple(
        cfg.label(structure_labels[c], lang)
        if c in structure_labels
        else (_attr_label(catalog, c, lang) or c)
        for c in snap.columns
    )
    keyed: list[tuple[tuple[str, ...], tuple[object, ...]]] = []
    for sid in ids:
        per = canon.get(sid, {})
        place = places.get(sid)
        row: list[object] = []
        for c in snap.columns:
            if c == "class":
                row.append(place.class_code if place else None)
            elif c == "section":
                row.append(place.section if place else None)
            elif c == "roll_no":
                row.append(place.roll_no if place else None)
            else:
                cv = per.get(c)
                row.append(
                    _format_value(
                        cv.value if cv is not None else None,
                        key=c,
                        data_type=catalog[c].data_type if c in catalog else "text",
                        date_format=layout.date_format,
                        value_maps={},
                        cfg=cfg,
                    )
                )
        name = per["full_name"].value if "full_name" in per else ""
        sort = (*(place.sort if place else ("999999", "", "")), name or "", str(sid))
        keyed.append((sort, tuple(row)))
    keyed.sort(key=lambda item: item[0])
    table = Table(
        name=cfg.label("sheet_students", lang),
        header=header,
        rows=tuple(r for _, r in keyed),
    )
    summary = Table(
        name=cfg.label("sheet_summary", lang),
        header=(cfg.label("title_student_list", lang), ""),
        rows=(
            (cfg.label("school", lang), tenancy.get_tenant(session).name),
            (cfg.label("scope", lang), _scope_label(session, snap.scope, cfg, lang)),
            (cfg.label("generated_at", lang), _now_ist()),
            (cfg.label("export_ref", lang), str(snap.id)),
            (cfg.label("students", lang), len(ids)),
            ("", cfg.watermark_text()),
        ),
    )
    return table, summary, cfg


def _build(session: Session, ctx: UserContext, snap: _Snapshot) -> Callable[[PdfRenderer], _Built]:
    """Collect everything inside the transaction; return a closure that makes the files
    outside it (PDF rendering takes seconds)."""
    reach = set(students.list_students_in_scope(session, ctx))
    ids = [i for i in snap.student_ids if i in reach]
    if not ids:
        raise _Stop("no_students")
    if snap.kind in PRINT_KINDS:
        return _build_print(session, ctx, snap, ids)
    if snap.kind == "student_list":
        table, summary, cfg = _student_list(session, snap, ids)
        title = cfg.label("title_student_list", snap.language)

        def make_list(_: PdfRenderer) -> _Built:
            files = []
            for fmt in snap.formats:
                data = (
                    write_csv(table, watermark=cfg.watermark_text())
                    if fmt == "csv"
                    else write_xlsx([table, summary], watermark=cfg.watermark_text(), title=title)
                )
                files.append(_File(fmt, f"students.{fmt}", data))
            return _Built(files=tuple(files), students=len(ids))

        return make_list
    data, cfg = _build_precheck(session, ctx, snap, ids)

    def make_precheck(renderer: PdfRenderer) -> _Built:
        report = build_precheck(data, cfg)
        stem = f"precheck-{snap.profile_key}"
        files = []
        for fmt in snap.formats:
            if fmt == "pdf":
                blob = renderer.render(render_precheck_html(report, cfg))
            else:
                blob = write_xlsx(report.tables, watermark=report.watermark, title=report.title)
            files.append(_File(fmt, f"{stem}.{fmt}", blob))
        return _Built(
            files=tuple(files),
            students=report.counts.students,
            findings=len(data.findings),
            blockers=report.counts.blockers,
        )

    return make_precheck


def _build_print(
    session: Session, ctx: UserContext, snap: _Snapshot, ids: Sequence[uuid.UUID]
) -> Callable[[PdfRenderer], _Built]:
    """Slips (FR-DQ-047) or consent forms (FR-APC-007): the owning module builds the page with
    the requester's current reach (students who left it are left out); it is printed to one
    PDF outside the transaction. A Telugu parent page brings its own font (D9)."""
    if snap.kind == SCHEME_ATTENDANCE:
        return _build_scheme_attendance(session, ctx, snap, ids)
    if snap.kind == SLIPS:
        document, count = dq.readiness_slips_document(
            session, ctx, snap.profile_key or "", ids, include_sensitive=snap.include_sensitive
        )
        filename = f"verification-slips-{snap.profile_key}.pdf"
    elif snap.kind == PURPOSE_FORMS:
        document, count = consents.forms_document(session, ctx, ids, language=snap.language)
        filename = "consent-forms.pdf"
    else:
        document, count = apaar.forms_document(session, ctx, ids, language=snap.language)
        filename = "apaar-consent-forms.pdf"
    if count == 0:
        raise _Stop("no_students")

    def make_print(renderer: PdfRenderer) -> _Built:
        blob = render_document(document, renderer)
        return _Built(files=(_File("pdf", filename, blob),), students=count)

    return make_print


def _build_scheme_attendance(
    session: Session, ctx: UserContext, snap: _Snapshot, ids: Sequence[uuid.UUID]
) -> Callable[[PdfRenderer], _Built]:
    """FR-COMP-074: each section's attendance list with the requester's current reach (a
    section now outside it fails ``not_found``; students who left it are left out), printed
    separately and joined in order outside the transaction."""
    scheme_key = (snap.scope.get("scheme_key") or [""])[0]
    period = snap.scope.get("period") or []
    if len(period) != 2:
        raise _Stop("worker_error")
    first, last = dt.date.fromisoformat(period[0]), dt.date.fromisoformat(period[1])
    reach = set(ids)
    pages: list[PrintDocument] = []
    count = 0
    try:
        for section in snap.scope.get("section_ids") or []:
            out = schemes.attendance_list(
                session,
                ctx,
                scheme_key=scheme_key,
                section_id=uuid.UUID(section),
                from_date=first,
                to_date=last,
            )
            kept = out.model_copy(
                update={"students": [s for s in out.students if s.student_id in reach]}
            )
            count += len(kept.students)
            pages.append(PrintDocument(html=schemes.attendance_page(session, kept)))
    except NotFound:
        raise _Stop("not_found") from None
    if count == 0:
        raise _Stop("no_students")

    def make_print(renderer: PdfRenderer) -> _Built:
        blob = render_documents(pages, renderer)
        return _Built(
            files=(_File("pdf", f"scheme-attendance-{scheme_key}.pdf", blob),), students=count
        )

    return make_print


def _fail(tenant_id: uuid.UUID, export_id: uuid.UUID, code: str) -> bool:
    """Mark the export failed, fail its job, audit and tell the requester (once)."""
    with _worker_session(tenant_id) as session:
        row = repo.get_export(session, export_id, lock=True)
        if row is None or row.status not in LIVE:
            return False
        repo.update_export(
            session,
            export_id,
            {
                "status": "failed",
                "error_code": code,
                "finished_at": repo.now(session),
                "started_at": row.started_at or repo.now(session),
            },
        )
        if row.job_id is not None:
            ops.fail_job(session, row.job_id, code)
        _audit(
            session,
            "export.failed",
            export_id,
            {"kind": row.kind, "error_code": code},
            actor_id=row.requested_by,
        )
        # A module document (hall tickets, PTM pack, ...) is not on /exports (its detail is 404
        # there): its own screen shows the failure and offers "Make again", as for "ready"
        # (lead decision D103, PO to confirm). Only portal and generic exports notify.
        if row.kind not in MODULE_KINDS:
            notifications.notify(
                session,
                tenant_id=tenant_id,
                recipients=[row.requested_by_membership],
                template_key="export.failed",
                params={"export_id": export_id},
                resource_id=export_id,
                dedupe_key=f"export:{export_id}:failed",
            )
    log.warning("exports.failed", resource_type="export", resource_id=export_id, error_code=code)
    return True


def abandon(tenant_id: uuid.UUID, export_id: uuid.UUID, code: str = "worker_error") -> bool:
    """The worker gave up after its retries: the export shows ``failed``."""
    return _fail(tenant_id, export_id, code)


def run_export(
    tenant_id: uuid.UUID,
    export_id: uuid.UUID,
    *,
    renderer: PdfRenderer | None = None,
) -> str:
    """Worker: build and store the export's files for the member who asked (idempotent: a
    finished export is left alone). Returns the final status. Permanent problems (permission
    revoked, no students left in reach) fail the export; other errors propagate for a retry."""
    with _worker_session(tenant_id) as session:
        row = repo.get_export(session, export_id, lock=True)
        if row is None:
            return "missing"
        if row.status not in LIVE:
            return row.status
        repo.update_export(
            session,
            export_id,
            {"status": "running", "started_at": row.started_at or repo.now(session)},
        )
        snap = _Snapshot.of(row)
    ctx = member_context(tenant_id, snap.requested_by, snap.membership_id)
    if snap.kind in MODULE_KINDS:
        return _run_module_document(tenant_id, snap, ctx, renderer)
    problem = _permission_problem(ctx, snap)
    if problem is not None:
        _fail(tenant_id, export_id, problem)
        return "failed"
    try:
        if snap.kind not in ("student_list", *PRINT_KINDS):
            # US-501: the report shows the result of checking now, not of the last run.
            with _worker_session(tenant_id, snap.requested_by) as session:
                dq.run_checks(
                    session, ctx, student_ids=snap.student_ids, profile_key=snap.profile_key
                )
        with _worker_session(tenant_id, snap.requested_by) as session:
            make = _build(session, ctx, snap)
    except _Stop as stop:
        _fail(tenant_id, export_id, stop.code)
        return "failed"
    built = make(renderer or get_renderer())
    return _complete(tenant_id, snap, built)


def _complete(tenant_id: uuid.UUID, snap: _Snapshot, built: _Built) -> str:
    with _worker_session(tenant_id, snap.requested_by) as session:
        row = repo.get_export(session, snap.id, lock=True)
        if row is None or row.status not in LIVE:
            return row.status if row is not None else "missing"
        rows = []
        for f in built.files:
            key = documents.store_export_file(session, snap.id, f.filename, f.data, f.content_type)
            rows.append(
                {
                    "id": new_id(),
                    "tenant_id": tenant_id,
                    "export_id": snap.id,
                    "format": f.format,
                    "object_key": key,
                    "content_type": f.content_type,
                    "size_bytes": len(f.data),
                    "sha256": hashlib.sha256(f.data).digest(),
                }
            )
        repo.insert_files(session, rows)
        now = repo.now(session)
        keep = dt.timedelta(days=_retention_days(session))
        if built.keep is not None:
            keep = min(keep, built.keep)
        repo.update_export(
            session,
            snap.id,
            {
                "status": "ready",
                "finished_at": now,
                "expires_at": now + keep,
            },
        )
        counts = {
            "students": built.students,
            "findings": built.findings,
            "blockers": built.blockers,
        }
        if snap.job_id is not None:
            ops.finish_job(session, snap.job_id, counts)
        _audit(
            session,
            "export.completed",
            snap.id,
            {
                "kind": snap.kind,
                "profile_key": snap.profile_key,
                "formats": list(snap.formats),
                **counts,
                "files": [{"format": r["format"], "file_id": r["id"]} for r in rows],
            },
            actor_id=snap.requested_by,
        )
        if snap.kind in MODULE_KINDS:
            # The owning module's screen shows the state; /exports does not list these.
            log.info(
                "exports.completed",
                resource_type="export",
                resource_id=snap.id,
                count=built.students,
                action=snap.kind,
            )
            return "ready"
        notifications.notify(
            session,
            tenant_id=tenant_id,
            recipients=[snap.membership_id],
            template_key="export.ready",
            params={"export_id": snap.id, "students": built.students},
            resource_id=snap.id,
            dedupe_key=f"export:{snap.id}:ready",
        )
    log.info(
        "exports.completed",
        resource_type="export",
        resource_id=snap.id,
        count=built.students,
        action=snap.kind,
    )
    return "ready"


# --- module documents (R3-1A; ADR-0048) -----------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ModuleDocument:
    """What a module's builder returns: the finished, escaped page, the file name and how long
    the file may be kept (``None``: the school's export retention). ``parts``: more pages
    printed separately (their own styles) and joined after ``document`` into one PDF, at most
    ``max_combined_parts`` in all (FR-COMP-071)."""

    document: PrintDocument
    filename: str
    keep: dt.timedelta | None = None
    parts: tuple[PrintDocument, ...] = ()


class ModuleDocumentStop(_Stop):
    """A builder's permanent refusal (``code``): the document fails without a retry."""


@dataclass(frozen=True, slots=True)
class ModuleDocumentState:
    """The state of a module document for the owning module's screen (no file links)."""

    id: uuid.UUID
    kind: str
    status: str
    error_code: str | None
    created_at: dt.datetime
    finished_at: dt.datetime | None
    expires_at: dt.datetime | None
    files_deleted: bool


ModuleBuilder = Callable[[Session, UserContext, Mapping[str, Any]], ModuleDocument]


@dataclass(frozen=True, slots=True)
class _ModuleKind:
    permissions: tuple[str, ...]
    builder: ModuleBuilder


_MODULE_BUILDERS: dict[str, _ModuleKind] = {}


def register_module_document(
    kind: str, *, permissions: Sequence[str], builder: ModuleBuilder
) -> None:
    """Called once at import by the owning module (``app.privacy``): ``builder`` makes the page
    in the worker with the requester's current context; ``permissions`` (any one) must still be
    held when it runs, or the document fails ``permission_revoked``."""
    if kind not in MODULE_KINDS:
        raise ValueError(f"unknown module document kind {kind!r}")
    _MODULE_BUILDERS[kind] = _ModuleKind(tuple(permissions), builder)


def request_module_document(
    session: Session,
    ctx: UserContext,
    *,
    kind: str,
    scope: Mapping[str, Any],
    student_ids: Sequence[uuid.UUID] = (),
    details: Mapping[str, Any] | None = None,
) -> ModuleDocumentState:
    """Queue one PDF for the owning module (which has checked its own permissions, reach and
    step-up). ``scope`` is what the builder needs (ids and keys only); ``student_ids`` freezes
    the student the document is about, if any. Audit ``export.requested`` in this
    transaction."""
    if kind not in _MODULE_BUILDERS:
        raise ValueError(f"no builder registered for {kind!r}")
    export_id = new_id()
    job = ops.start_job(
        session,
        task_name=RENDER_TASK,
        idempotency_key=f"{RENDER_TASK}:{export_id}",
        created_by=ctx.user_id,
    )
    row = repo.insert_export(
        session,
        id=export_id,
        tenant_id=ctx.tenant_id,
        kind=kind,
        profile_key=None,
        profile_version=None,
        layout_version=PRINT_LAYOUT_VERSION,
        formats=["pdf"],
        language="en",
        scope=dict(scope),
        columns=None,
        include_sensitive=False,
        student_ids=list(student_ids),
        student_count=len(student_ids),
        status="queued",
        job_id=job.id,
        requested_by=ctx.user_id,
        requested_by_membership=ctx.membership_id,
    )
    _audit(
        session,
        "export.requested",
        export_id,
        {
            "kind": kind,
            "formats": ["pdf"],
            "students": len(student_ids),
            "student_ids_digest": student_ids_digest(student_ids),
            **(details or {}),
        },
    )
    ops.enqueue_event(
        session,
        RENDER_EVENT,
        {
            "export_id": export_id,
            "job_id": job.id,
            "user_id": ctx.user_id,
            "membership_id": ctx.membership_id,
        },
    )
    log.info("exports.requested", resource_type="export", resource_id=export_id, action=kind)
    return _module_state(row)


def _module_state(row: Export) -> ModuleDocumentState:
    return ModuleDocumentState(
        id=row.id,
        kind=row.kind,
        status=row.status,
        error_code=row.error_code,
        created_at=row.created_at,
        finished_at=row.finished_at,
        expires_at=row.expires_at,
        files_deleted=row.files_deleted_at is not None,
    )


def module_document_state(
    session: Session, export_id: uuid.UUID, *, kind: str
) -> ModuleDocumentState | None:
    """The state of one module document of ``kind`` (``None`` when unknown or another kind).
    The owning module has checked the caller's access to the record it belongs to."""
    row = repo.get_export(session, export_id)
    if row is None or row.kind != kind:
        return None
    return _module_state(row)


def keep_module_document(
    session: Session, export_id: uuid.UUID, *, kind: str, until: dt.datetime
) -> bool:
    """Keep the file of a ready module document until ``until`` (the owning module's own rule:
    an access report for 24 hours after its release). False when the file has expired or was
    deleted: nothing changes. The row is locked, so a purge running now cannot take the file."""
    row = repo.get_export(session, export_id, lock=True)
    if (
        row is None
        or row.kind != kind
        or row.status != "ready"
        or row.files_deleted_at is not None
        or (row.expires_at is not None and row.expires_at <= repo.now(session))
    ):
        return False
    repo.update_export(session, row.id, {"expires_at": until})
    return True


def module_document_scope(session: Session, export_id: uuid.UUID) -> Mapping[str, Any]:
    """What a module document was made from (ids and keys only; empty when unknown)."""
    row = repo.get_export(session, export_id)
    return dict(row.scope or {}) if row is not None else {}


def module_document_download_url(
    session: Session,
    export_id: uuid.UUID,
    *,
    kind: str,
    filename_stem: str,
    summary: Mapping[str, Any] | None = None,
) -> ExportDownloadOut:
    """A presigned GET (<= 5 minutes, attachment) for a ready module document. The owning
    module has checked who may download it (and step-up). Audit ``export.downloaded``."""
    row = repo.get_export(session, export_id)
    if row is None or row.kind != kind:
        raise _not_found()
    now = repo.now(session)
    if (
        row.status == "expired"
        or row.files_deleted_at is not None
        or (row.status == "ready" and row.expires_at is not None and row.expires_at <= now)
    ):
        raise Conflict("This file was deleted. Make it again.", code="export_expired")
    if row.status == "failed":
        raise Conflict("This file could not be made. Try again.", code="export_failed")
    if row.status != "ready":
        raise Conflict("The file is not ready yet. Try again shortly.", code="export_not_ready")
    files = repo.files_of(session, [row.id]).get(row.id, [])
    if not files:
        raise NotFound("This export has no file")
    file = files[0]
    local = now.astimezone(IST).strftime("%Y%m%d")
    filename = f"schoolos-{filename_stem}-{local}-{str(row.id)[:8]}.{file.format}"
    url, expires_at = documents.export_download_url(
        session,
        row.id,
        file.object_key,
        content_type=file.content_type,
        filename=filename,
        ttl_s=load_config().download_url_ttl_s,
    )
    _audit(
        session,
        "export.downloaded",
        row.id,
        {"kind": row.kind, "format": file.format, "file_id": file.id, **(summary or {})},
    )
    log.info("exports.downloaded", resource_type="export", resource_id=row.id, action=row.kind)
    return ExportDownloadOut(
        url=url,
        expires_at=expires_at,
        format=file.format,
        content_type=file.content_type,
        filename=filename,
    )


def _run_module_document(
    tenant_id: uuid.UUID,
    snap: _Snapshot,
    ctx: UserContext,
    renderer: PdfRenderer | None,
) -> str:
    entry = _MODULE_BUILDERS.get(snap.kind)
    if entry is None:
        _fail(tenant_id, snap.id, "worker_error")
        return "failed"
    if not any(ctx.has(p) for p in entry.permissions):
        _fail(tenant_id, snap.id, "permission_revoked")
        return "failed"
    try:
        with _worker_session(tenant_id, snap.requested_by) as session:
            made = entry.builder(session, ctx, snap.scope)
    except _Stop as stop:
        _fail(tenant_id, snap.id, stop.code)
        return "failed"
    except NotFound:
        _fail(tenant_id, snap.id, "not_found")
        return "failed"
    blob = render_documents((made.document, *made.parts), renderer or get_renderer())
    built = _Built(
        files=(_File("pdf", made.filename, blob),),
        students=len(snap.student_ids),
        keep=made.keep,
    )
    return _complete(tenant_id, snap, built)


# --- retention ------------------------------------------------------------------------------------


def _retention_days(session: Session) -> int:
    """How long this school keeps export files now (FR-ADM-002; bounds in
    ``app/admin/retention.yaml``, at least one day)."""
    days = retention.days(session, RETENTION_CATEGORY, default=load_config().retention_days)
    return max(days, 1)


def _expired(session: Session, row: Export, now: dt.datetime) -> bool:
    """Past the expiry set when the files were made, or past the school's current retention
    when it was shortened since (audit 2026-10-17 L-13)."""
    if row.expires_at is not None and row.expires_at <= now:
        return True
    keep = dt.timedelta(days=_retention_days(session))
    return row.finished_at is not None and row.finished_at + keep <= now


def purge_expired(tenant_id: uuid.UUID, *, now: dt.datetime | None = None) -> int:
    """Daily: delete the files of this school's exports 7 days after they were ready (and the
    leftovers of failed ones); the rows stay as the record (docs/05 §13). Audited per export
    (``export.expired``, system actor)."""
    purged = 0
    with _worker_session(tenant_id) as session:
        # Legal holds (ADR-0059): a hold on exports keeps every export file.
        if holds.check(session, job="exports.purge_expired", record_class="exports").whole_class:
            return 0
        at = now or repo.now(session)
        keep = _retention_days(session)
        for row in repo.due_for_purge(
            session,
            now=at,
            failed_before=at - FAILED_ORPHAN_AGE,
            ready_before=at - dt.timedelta(days=keep),
            own_period=(SUBJECT_REPORT,),
        ):
            deleted = documents.delete_export_files(session, row.id)
            repo.update_export(
                session,
                row.id,
                {
                    "status": "expired" if row.status == "ready" else row.status,
                    "files_deleted_at": at,
                },
            )
            _audit(
                session,
                "export.expired",
                row.id,
                {"kind": row.kind, "objects": deleted},
                actor_type="system",
            )
            purged += 1
    if purged:
        log.info("exports.purged", tenant_id=tenant_id, count=purged)
    return purged


__all__ = [
    "BOARD",
    "DOWNLOAD_ANY",
    "EXPORT_PERMISSIONS",
    "GENERATE_EVENT",
    "GENERATE_TASK",
    "MODULE_KINDS",
    "PORTAL",
    "PRIVACY_NOTICE",
    "PURGE_TASK",
    "READ_ALL",
    "RENDER_EVENT",
    "RENDER_TASK",
    "RETENTION_CATEGORY",
    "STUDENT_EXPORT",
    "SUBJECT_REPORT",
    "ModuleDocument",
    "ModuleDocumentState",
    "ModuleDocumentStop",
    "abandon",
    "download_url",
    "get_export",
    "keep_module_document",
    "list_exports",
    "list_profiles",
    "member_context",
    "module_document_download_url",
    "module_document_scope",
    "module_document_state",
    "purge_expired",
    "purge_tenant_data",
    "register_module_document",
    "request_module_document",
    "request_precheck",
    "request_student_list",
    "run_export",
    "student_ids_digest",
    "subject_report",
    "tenant_data_counts",
]


# --- offboarding purge (FR-PLT-005, ADR-0029) ------------------------------------------------
# Exports and their file records.
# Registered with app.tenancy at import; the offboarding job counts them as sos_app and deletes
# them as sos_purger (children before parents) inside the school's tenant_session.
_PURGE = purging.PurgeTables(
    deleted=("ops.exports",),
    cascaded=("ops.export_files",),
)


def tenant_data_counts(session: Session) -> dict[str, int]:
    """Rows of the current school in this module's tables (offboarding inventory)."""
    return _PURGE.count(session)


def purge_tenant_data(session: Session) -> dict[str, int]:
    """Delete the current school's rows of this module (offboarding only: the database allows it
    only as ``sos_purger`` for a school in ``offboarding``)."""
    return _PURGE.delete(session)


tenancy.register_data_owner(
    tenancy.TenantDataOwner(name="exports", count=tenant_data_counts, purge=purge_tenant_data)
)
