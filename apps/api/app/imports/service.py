"""Imports public API: spreadsheet onboarding (US-401; FR-IMP-001..007; SEC-013, SEC-015,
SEC-017; NFR-PERF-004). Other modules call only these functions.

Flow (docs/04 §7.1)::

    POST /imports          create_import()      batch "uploaded" + job + outbox event
                                                import.parse_requested
    worker imports.parse   run_parse()          read file (never evaluating formulas), find the
                                                header, suggest a mapping (or reuse the school's
                                                template for this header layout), then validate
                                                when the admission number column is mapped
    PUT  .../mapping       set_mapping()        the office corrects the mapping ("parsed")
    POST .../validate      request_validation() worker imports.validate -> run_validate()
    POST .../commit        request_commit()     worker imports.commit -> run_commit(): the file is
                                                re-read and re-validated, then ONE transaction
                                                creates students / records values through
                                                students.service, audits, queues
                                                ``import.committed`` and notifies the importer
    POST .../revert        revert()             within 24 h, if nothing depends on the batch; a
                                                large one in worker imports.revert -> run_revert()
    beat imports.purge_raw_files                raw files deleted 90 days after commit

Data minimisation: ``sis.import_rows.parsed`` never holds C3 values (only their keys); commit
re-reads them from the SSE-KMS raw file and the student service encrypts them. A full Aadhaar
number anywhere in a row is a row error and is never stored (the error names the column only).
Workers act for the member who asked (their permissions and scope are re-resolved at job time).
"""

from __future__ import annotations

import datetime as dt
import re
import uuid
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Final
from zoneinfo import ZoneInfo

from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.audit import service as audit
from app.authz.context import UserContext
from app.authz.http import Page, decode_cursor, encode_cursor
from app.authz.resolver import build_snapshot
from app.core import holds, retention
from app.core import purge as purging
from app.core.db import tenant_session
from app.core.errors import (
    Conflict,
    DomainError,
    Forbidden,
    NotFound,
    PreconditionFailed,
    ValidationFailed,
)
from app.core.ids import new_id
from app.core.languages import telugu_text
from app.core.logging import get_context, get_logger
from app.core.records import RecordTable
from app.core.redaction import mask_aadhaar
from app.core.spreadsheet import (
    CSV_MIME,
    XLSX_MIME,
    column_letter,
    display_text,
    write_csv,
    write_xlsx,
)
from app.core.textnorm import comparison_key
from app.documents import service as documents
from app.extraction import service as extraction
from app.identity import service as identity
from app.imports import cells
from app.imports import repository as repo
from app.imports.config import import_config
from app.imports.mapping import (
    IGNORE,
    OWN_ADMISSION_NO,
    header_signature,
    mapping_from_template,
    normalize_header,
    suggest,
    template_payload,
)
from app.imports.models import ImportBatch, ImportMappingTemplate, ImportRow
from app.imports.parents import (
    ADDRESS_TARGETS,
    NAME_TARGETS,
    NOT_PERMITTED,
    PARENT_TARGETS,
    PHONE_COLUMNS,
    ParentBook,
    ParentOnRecord,
    heading_target,
    parse_phone,
)
from app.imports.presets import (
    Preset,
    load_presets,
    missing_columns,
    preset_mapping,
    template_header,
)
from app.imports.schemas import (
    ColumnOut,
    CommitIn,
    ImportCreate,
    ImportOut,
    ImportRowOut,
    ImportSheetOut,
    ImportSummary,
    Issue,
    MappingIn,
    ParentColumns,
    PresetColumnMatch,
    PresetColumnOut,
    PresetMappingOut,
    PresetOut,
    RowEditIn,
    RowMatchIn,
    RowParentOut,
    SheetCellOut,
    SheetColumnOut,
    SheetEditOut,
    SheetFormat,
    SheetReadOnly,
    SheetRowOut,
    TemplateCreate,
    TemplateOut,
)
from app.imports.sheet import (
    Cell,
    FileKind,
    Sheet,
    SheetError,
    SheetRow,
    read_sheet,
    with_edits,
)
from app.imports.subjects import subject_report
from app.imports.validation import (
    AADHAAR_CODE,
    AADHAAR_MESSAGE_KEY,
    ANCHOR_SOURCE,
    NATIONAL_ID_KEYS,
    SKIP,
    AttributeSpec,
    ExistingStudent,
    RowResult,
    SectionInfo,
    ValidationContext,
    ValidationResult,
    admission_key,
    allowed_targets,
    is_full_aadhaar,
    is_sensitive,
    issue,
    mapping_problems,
    name_key,
    validate_sheet,
)
from app.imports.values import ClassInfo, ClassResolver, cell_text
from app.notifications import service as notifications
from app.ops import service as ops
from app.students import rotation as key_rotation
from app.students import service as students
from app.students.schemas import StudentCreate, ValueIn
from app.tenancy import service as tenancy

log = get_logger(__name__)

RUN: Final = "import.run"
COMMIT: Final = "import.commit"
CREATE_STUDENT: Final = "student.create"
READ_SENSITIVE: Final = "student.read_sensitive"
UPDATE_STUDENT: Final = "student.update_nonidentity"  # adding a parent by hand needs it too

PARSE_EVENT: Final = "import.parse_requested"
VALIDATE_EVENT: Final = "import.validate_requested"
COMMIT_EVENT: Final = "import.commit_requested"
REVERT_EVENT: Final = "import.revert_requested"
COMMITTED_EVENT: Final = "import.committed"
REVERTED_EVENT: Final = "import.reverted"
PARSE_TASK: Final = "imports.parse"
VALIDATE_TASK: Final = "imports.validate"
COMMIT_TASK: Final = "imports.commit"
REVERT_TASK: Final = "imports.revert"
PURGE_TASK: Final = "imports.purge_raw_files"
ops.register_outbox_route(PARSE_EVENT, PARSE_TASK)
ops.register_outbox_route(VALIDATE_EVENT, VALIDATE_TASK)
ops.register_outbox_route(COMMIT_EVENT, COMMIT_TASK)
ops.register_outbox_route(REVERT_EVENT, REVERT_TASK)

IST: Final = ZoneInfo("Asia/Kolkata")
MIME_KINDS: Final[dict[str, FileKind]] = {
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "xlsx",
    "text/csv": "csv",
}
_BATCH_IN_KEY: Final = re.compile(r"^t/[0-9a-f-]{36}/imports/([0-9a-f-]{36})/raw\.(?:xlsx|csv)$")
EDITABLE: Final = ("parsed", "validated")


# --- plumbing -------------------------------------------------------------------------------------


@contextmanager
def _db_errors() -> Iterator[None]:
    try:
        yield
    except DBAPIError as exc:
        mapped = repo.translate_db_error(exc)
        if mapped is None:
            raise
        raise mapped from exc


def _request_id() -> str | None:
    value = get_context().get("request_id")
    return value if isinstance(value, str) else None


def _audit(
    session: Session,
    action: str,
    batch_id: uuid.UUID,
    summary: Mapping[str, Any],
    *,
    resource_type: str = "import_batch",
) -> None:
    audit.record(
        session,
        action=action,
        resource_type=resource_type,
        resource_id=batch_id,
        summary=summary,
        request_id=_request_id(),
    )


def _today() -> dt.date:
    return dt.datetime.now(IST).date()


def _uuid(value: str | None) -> uuid.UUID | None:
    return uuid.UUID(value) if value else None


def _not_found() -> NotFound:
    return NotFound("Import not found")


def _visible(
    session: Session,
    ctx: UserContext,
    batch_id: uuid.UUID,
    permission: str,
    *,
    lock: bool = False,
) -> ImportBatch:
    """The batch if the caller may reach it: school-wide holders see every batch of the school,
    scoped holders only their own (404 otherwise, never 403)."""
    batch = repo.get_batch(session, batch_id, lock=lock)
    if batch is None:
        raise _not_found()
    if not ctx.scope_for(permission).school_wide and batch.created_by != ctx.user_id:
        raise _not_found()
    return batch


def member_context(
    tenant_id: uuid.UUID, user_id: uuid.UUID, membership_id: uuid.UUID
) -> UserContext:
    """The importer's CURRENT permissions and scopes, for work done on their behalf in a
    worker (a revoked role stops a queued job). Opens its own short transaction."""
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


def _parents_state(ctx: UserContext, source: str) -> ParentColumns:
    """FR-IMP-043: adding parents from a file needs what adding one by hand needs."""
    if source not in import_config().parents.sources:
        return "not_offered"
    return "allowed" if ctx.has(UPDATE_STUDENT) else "not_permitted"


def _mappable(ctx: UserContext, specs: Mapping[str, AttributeSpec], source: str) -> set[str]:
    """The targets this importer may fill: without the permission for parents their columns are
    not imported at all."""
    targets = allowed_targets(specs, source)
    return targets if _parents_state(ctx, source) == "allowed" else targets - set(PARENT_TARGETS)


def _require_parents(ctx: UserContext, source: str, targets: Iterable[str]) -> None:
    if _parents_state(ctx, source) == "not_permitted" and set(targets) & set(PARENT_TARGETS):
        raise Forbidden(
            "You can't add parents or their numbers. Set those columns to not be imported, or "
            "ask your office admin to add this file.",
            code=NOT_PERMITTED,
        )


# --- output ---------------------------------------------------------------------------------------


def _columns_out(batch: ImportBatch) -> list[ColumnOut]:
    return [
        ColumnOut(
            index=int(c["index"]),
            header=str(c.get("header", "")),
            suggested=c.get("suggested"),
            score=int(c.get("score", 0)),
            target=batch.mapping.get(str(c["index"])),
        )
        for c in batch.columns
    ]


def _revert_stuck(batch: ImportBatch, now: dt.datetime) -> bool:
    """The worker of this undo is gone (FR-IMP-055): it may be asked for again."""
    limit = dt.timedelta(minutes=import_config().revert_stuck_minutes)
    return batch.status == "reverting" and batch.updated_at + limit < now


def _out(session: Session, ctx: UserContext, batch: ImportBatch) -> ImportOut:
    stats = {k: int(v) for k, v in (batch.stats or {}).items() if isinstance(v, int)}
    now = repo.now(session)
    return ImportOut(
        id=batch.id,
        kind=batch.kind,
        source=batch.source,
        status=batch.status,
        document_id=batch.document_id,
        file_kind=batch.file_kind,
        header_row=batch.header_row,
        columns=_columns_out(batch),
        mapping_template_id=batch.mapping_template_id,
        stats=stats,
        row_count=batch.row_count,
        error_count=batch.error_count,
        error_code=batch.error_code,
        job_id=batch.job_id,
        created_by=batch.created_by,
        created_at=batch.created_at,
        updated_at=batch.updated_at,
        committed_at=batch.committed_at,
        revert_deadline=batch.revert_deadline,
        reverted_at=batch.reverted_at,
        raw_file_deleted_at=batch.raw_file_deleted_at,
        version=batch.version,
        can_commit=batch.status == "validated" and stats.get("valid", 0) > 0,
        can_revert=(
            batch.status == "committed"
            and batch.revert_deadline is not None
            and batch.revert_deadline > now
        )
        or _revert_stuck(batch, now),
        parents=_parents_state(ctx, batch.source),
    )


def _summary(batch: ImportBatch) -> ImportSummary:
    return ImportSummary(
        id=batch.id,
        source=batch.source,
        status=batch.status,
        row_count=batch.row_count,
        error_count=batch.error_count,
        created_by=batch.created_by,
        created_at=batch.created_at,
        committed_at=batch.committed_at,
        reverted_at=batch.reverted_at,
    )


def _row_out(row: ImportRow) -> ImportRowOut:
    parsed = row.parsed or {}
    return ImportRowOut(
        row_no=row.row_no,
        status=row.status,
        action=row.action,
        student_id=row.student_id,
        admission_no=parsed.get("admission_no"),
        values=dict(parsed.get("values") or {}),
        sensitive=list(parsed.get("sensitive") or []),
        section_id=_uuid(parsed.get("section_id")),
        class_section=parsed.get("class_label"),
        roll_no=parsed.get("roll_no"),
        match_basis=parsed.get("match_basis"),
        parents=[
            RowParentOut(
                relationship=p["relationship"],
                name=p.get("name"),
                has_phone=bool(p.get("has_phone")),
                action=p["action"],
                primary=bool(p.get("primary")),
            )
            for p in parsed.get("parents") or ()
        ],
        errors=[Issue(**e) for e in row.errors],
        warnings=[Issue(**w) for w in row.warnings],
    )


def _template_out(t: ImportMappingTemplate) -> TemplateOut:
    return TemplateOut(
        id=t.id,
        name=t.name,
        source=t.source,
        headers=list(t.headers),
        mapping=dict(t.mapping),
        created_by=t.created_by,
        created_at=t.created_at,
        last_used_at=t.last_used_at,
        version=t.version,
    )


# --- catalog and structure ------------------------------------------------------------------------


def _specs(session: Session) -> dict[str, AttributeSpec]:
    """The student catalog's attributes with their validation rules (students.attribute_rules):
    imports check cells with the same limits and formats the student service enforces."""
    return {
        a.key: AttributeSpec(
            key=a.key,
            data_type=a.data_type,
            classification=a.classification,
            is_identity=a.is_identity,
            allowed_sources=a.allowed_sources,
            allowed_values=a.allowed_values,
            max_length=a.max_length,
            pattern=a.pattern,
            not_future=a.not_future,
            compact=a.compact,
            format_code=a.format_code,
        )
        for a in students.attribute_rules(session)
    }


@dataclass(frozen=True, slots=True)
class _Structure:
    year_id: uuid.UUID | None
    sections: list[SectionInfo]
    resolver: ClassResolver


def _structure(session: Session) -> _Structure:
    cfg = import_config()
    year = tenancy.get_current_academic_year(session)
    classes = tenancy.list_classes(session)
    codes = {c.id: c.code for c in classes}
    sections = tenancy.list_sections(session, academic_year_id=year.id) if year else []
    return _Structure(
        year_id=year.id if year else None,
        sections=[
            SectionInfo(
                id=str(s.id),
                class_id=str(s.class_id),
                name=s.name,
                label=f"{codes.get(s.class_id, '?')}-{s.name}",
            )
            for s in sections
        ],
        resolver=ClassResolver(
            [ClassInfo(str(c.id), c.code, c.display_en, c.display_te) for c in classes],
            cfg.class_aliases,
            cfg.class_noise_words,
            cfg.section_noise_words,
        ),
    )


def _sheet_admission_keys(sheet: Sheet, mapping: Mapping[str, str], source: str) -> set[str]:
    """This school's admission numbers named in the file. In a file of incoming transfer
    certificates they are in a column of their own (FR-IMP-040)."""
    other = source in import_config().other_school_number_sources
    target = OWN_ADMISSION_NO if other else "admission_no"
    index = next((int(k) for k, v in mapping.items() if v == target), None)
    if index is None:
        return set()
    keys: set[str] = set()
    for row in sheet.rows:
        text = cell_text(row.cell(index).value)
        if text:
            keys.add(admission_key(text))
    return keys


def _existing_students(
    session: Session,
    ctx: UserContext,
    wanted: set[str],
    specs: Mapping[str, AttributeSpec],
    structure: _Structure,
    *,
    source: str,
    need_sections: bool,
) -> dict[str, ExistingStudent]:
    """Students (in the importer's reach) whose admission numbers appear in the file."""
    if not wanted:
        return {}
    ids = students.list_students_in_scope(session, ctx)
    canonical = students.canonical_values(session, ids, ["admission_no"])
    matched: dict[str, uuid.UUID] = {}
    for sid, values in canonical.items():
        adm = values.get("admission_no")
        if adm is not None and adm.value and admission_key(adm.value) in wanted:
            matched[admission_key(adm.value)] = sid
    if not matched:
        return {}
    identity_keys = [k for k, s in specs.items() if s.is_identity]
    recorded = students.source_values(session, list(matched.values()), identity_keys)
    placed = {
        sid: e
        for sid, rows in (
            students.active_enrolments(session, list(matched.values())) if need_sections else {}
        ).items()
        for e in rows
        if e.academic_year_id == structure.year_id
    }
    out: dict[str, ExistingStudent] = {}
    withdrawn = students.withdrawn_register_values(
        session,
        (
            v[ANCHOR_SOURCE].value_id
            for per in recorded.values()
            for v in per.values()
            if ANCHOR_SOURCE in v and v[ANCHOR_SOURCE].verification_status == "rejected"
        ),
    )
    for key, sid in matched.items():
        anchors = {
            attr: v[ANCHOR_SOURCE].value
            for attr, v in recorded.get(sid, {}).items()
            if ANCHOR_SOURCE in v
            and v[ANCHOR_SOURCE].value is not None
            and v[ANCHOR_SOURCE].value_id not in withdrawn
        }
        same_source = recorded.get(sid, {}).get("admission_no", {}).get(source)
        out[key] = ExistingStudent(
            id=str(sid),
            section_id=str(placed[sid].section_id) if sid in placed else None,
            roll_no=placed[sid].roll_no if sid in placed else None,
            anchor_values={k: str(v) for k, v in anchors.items()},
            recorded_admission_no=same_source.value if same_source is not None else None,
        )
    return out


@dataclass(frozen=True, slots=True)
class _PenMatch:
    reachable: dict[str, ExistingStudent]
    verified_pens: frozenset[str]
    identity_index: dict[tuple[str, str, str], tuple[str, ...]]


def _pen_match(
    session: Session,
    ctx: UserContext,
    structure: _Structure,
    national_ids: Mapping[str, Mapping[str, str]],
) -> _PenMatch:
    """FO-04 (FR-UDI-011..FR-UDI-013): what a UDISE+ row without an admission number can match:
    the students in the importer's reach (``student.read_basic`` scope), the file's PEN values
    that are verified on their holder, and (name, date of birth, current class) of each
    student over every non-restricted source. Values stay in memory; never logged."""
    ids = students.list_students_in_scope(session, ctx)
    placements = students.current_placements(session, ids)
    class_of = {s.id: s.class_id for s in structure.sections}
    values = students.source_values(session, ids, ["full_name", "dob", "udise_pen"])
    file_pens = set(national_ids.get("udise_pen", {}))
    reachable: dict[str, ExistingStudent] = {}
    verified: set[str] = set()
    index: dict[tuple[str, str, str], set[str]] = {}
    for sid in ids:
        section = placements.get(sid)
        key = str(sid)
        reachable[key] = ExistingStudent(
            id=key, section_id=str(section) if section else None, anchor_values={}
        )
        per = values.get(sid, {})
        verified.update(
            v.value
            for v in per.get("udise_pen", {}).values()
            if v.verification_status == "verified" and v.value in file_pens
        )
        class_id = class_of.get(str(section)) if section else None
        if class_id is None:
            continue
        names = {name_key(v.value) for v in per.get("full_name", {}).values() if v.value}
        dobs = {v.value for v in per.get("dob", {}).values() if v.value}
        for name in names:
            for dob in dobs:
                index.setdefault((name, dob, class_id), set()).add(key)
    return _PenMatch(
        reachable=reachable,
        verified_pens=frozenset(p for p in verified if p),
        identity_index={k: tuple(sorted(v)) for k, v in index.items()},
    )


def _parent_book(
    session: Session,
    ctx: UserContext,
    batch: ImportBatch,
    sheet: Sheet,
    existing: Iterable[ExistingStudent],
) -> ParentBook | None:
    """FR-IMP-043: the parents on record the rows are compared with, all in the importer's reach;
    ``None`` when the importer cannot add parents. Numbers stay in memory; never logged."""
    if _parents_state(ctx, batch.source) != "allowed":
        return None
    targets = {v: int(k) for k, v in batch.mapping.items()}
    if not targets.keys() & {*NAME_TARGETS.values(), *PARENT_TARGETS}:
        return ParentBook()
    words = import_config().parents
    phones = {
        number
        for target in PHONE_COLUMNS
        if target in targets
        for row in sheet.rows
        if (number := parse_phone(row.cell(targets[target]).value, words)[0]) is not None
    }
    student_ids = {uuid.UUID(e.id) for e in existing}
    facts = students.parent_facts(
        session,
        ctx,
        student_ids=student_ids,
        phones=phones,
        addresses=bool(targets.keys() & set(ADDRESS_TARGETS.values())),
    )
    of_student: dict[str, list[ParentOnRecord]] = {}
    for fact in facts.of_students:
        of_student.setdefault(str(fact.student_id), []).append(
            ParentOnRecord(
                guardian_id=str(fact.guardian_id),
                relationship=fact.relationship,
                name_key=comparison_key(fact.full_name),
                phone=fact.phone,
                address=fact.address,
                is_primary=fact.is_primary,
                in_reach=fact.in_reach,
            )
        )
    by_contact: dict[tuple[str, str], list[tuple[str, frozenset[str]]]] = {}
    for contact in facts.contacts:
        by_contact.setdefault((comparison_key(contact.full_name), contact.phone), []).append(
            (str(contact.guardian_id), contact.relationships)
        )
    sections = students.parent_sections(session, ctx)
    return ParentBook(
        of_student=of_student,
        by_contact=by_contact,
        students={str(s) for s in students.students_for_parents(session, ctx, student_ids)},
        sections=None if sections is None else {str(s) for s in sections},
    )


def _row_matches(batch: ImportBatch) -> dict[int, str]:
    out: dict[int, str] = {}
    for key, value in (batch.row_matches or {}).items():
        if key.isdigit() and isinstance(value, str):
            out[int(key)] = value
    return out


def _validation_context(
    session: Session, ctx: UserContext, batch: ImportBatch, sheet: Sheet, permission: str
) -> ValidationContext:
    specs = _specs(session)
    structure = _structure(session)
    grant = ctx.scope_for(permission)
    allowed: frozenset[str] | None = None
    if not grant.school_wide:
        allowed = frozenset(
            s.id
            for s in structure.sections
            if uuid.UUID(s.id) in grant.section_ids or uuid.UUID(s.class_id) in grant.class_ids
        )
    targets = set(batch.mapping.values())
    national_ids = _national_ids(session, sheet, batch.mapping)
    wanted = _sheet_admission_keys(sheet, batch.mapping, batch.source)
    by_pen = batch.source in import_config().pen_match_sources
    # FR-IMP-040: a transfer certificate row may also find its student by PEN.
    tc_by_pen = batch.source in import_config().other_school_number_sources and bool(
        national_ids.get("udise_pen")
    )
    match = _pen_match(session, ctx, structure, national_ids) if by_pen or tc_by_pen else None
    existing = _existing_students(
        session,
        ctx,
        wanted,
        specs,
        structure,
        source=batch.source,
        need_sections=bool({"class", "section", "class_section", "roll_no"} & targets)
        or allowed is not None,
    )
    return ValidationContext(
        source=batch.source,
        specs=specs,
        classes=structure.resolver,
        sections=structure.sections,
        has_current_year=structure.year_id is not None,
        allowed_sections=allowed,
        # Creating needs ``student.create`` school-wide, as POST /students and the extraction
        # queue do: a role limited to its own classes cannot add students through a file.
        can_create=ctx.has(CREATE_STUDENT) and ctx.scope_for(CREATE_STUDENT).school_wide,
        can_update_sensitive=ctx.has_school_wide(READ_SENSITIVE),
        sensitive_students=_sensitive_students(session, ctx),
        existing=existing,
        config=import_config(),
        today=_today(),
        national_ids=national_ids,
        visible_holders=_visible_holders(session, ctx, national_ids),
        unreachable_admission_keys=frozenset(
            key
            for adm in (students.admission_numbers_outside_reach(session, ctx) if wanted else ())
            if (key := admission_key(adm)) in wanted
        ),
        digit_numbers=students.admission_digits(session) if wanted else frozenset(),
        match_by_pen=by_pen,
        reachable=match.reachable if match else {},
        verified_pens=match.verified_pens if match else frozenset(),
        identity_index=match.identity_index if match else {},
        row_matches=_row_matches(batch) if by_pen else {},
        parents=_parent_book(session, ctx, batch, sheet, existing.values()),
    )


def _sensitive_students(session: Session, ctx: UserContext) -> frozenset[str]:
    """The students whose restricted values someone who holds ``student.read_sensitive`` for
    their own classes may write (FR-IAM-038); whole-school holders need no list."""
    if not ctx.has(READ_SENSITIVE) or ctx.has_school_wide(READ_SENSITIVE):
        return frozenset()
    reached = students.list_students_in_scope(session, ctx, permissions=(READ_SENSITIVE,))
    return frozenset(str(sid) for sid in reached)


def _national_ids(
    session: Session, sheet: Sheet, mapping: Mapping[str, str]
) -> dict[str, dict[str, str]]:
    """FR-IMP-010: PEN / APAAR ID values of the file already held by an active student of the
    school (attribute key -> value -> student id), read in one query per attribute through
    ``students.national_id_holders``. Values are never logged (PRV-020)."""
    out: dict[str, dict[str, str]] = {}
    for key in NATIONAL_ID_KEYS:
        index = next((int(k) for k, v in mapping.items() if v == key), None)
        if index is None:
            continue
        values = {
            re.sub(r"[ -]", "", text)
            for row in sheet.rows
            if (text := cell_text(row.cell(index).value))
        }
        holders = students.national_id_holders(session, key, values)
        out[key] = {value: str(sids[0]) for value, sids in holders.items() if sids}
    return out


def _visible_holders(
    session: Session, ctx: UserContext, national_ids: Mapping[str, Mapping[str, str]]
) -> frozenset[str]:
    """SEC-042: the holders of the file's PEN / APAAR ID values that the importer may read
    (``student.read_basic`` and its scope). A row error names only these records."""
    holders = {uuid.UUID(sid) for by_value in national_ids.values() for sid in by_value.values()}
    if not holders:
        return frozenset()
    return frozenset(str(sid) for sid in students.summaries(session, ctx, holders))


def _row_values(result: RowResult, specs: Mapping[str, AttributeSpec]) -> dict[str, Any]:
    return {
        "id": new_id(),
        "row_no": result.row_no,
        "parsed": result.parsed(specs),
        "errors": result.errors,
        "warnings": result.warnings,
        "status": result.status,
        "action": result.action,
        "student_id": _uuid(result.student_id),
        "created_student": False,
        "student_version": None,
    }


def _store_validation(
    session: Session, batch: ImportBatch, result: ValidationResult, specs: Mapping[str, Any]
) -> ImportBatch:
    tenant_id = repo.current_tenant_id(session)
    repo.replace_rows(session, tenant_id, batch.id, [_row_values(r, specs) for r in result.rows])
    updated = repo.update_batch(
        session,
        batch.id,
        status="validated",
        stats=result.stats,
        row_count=len(result.rows),
        error_count=result.error_rows,
        error_code=None,
    )
    if updated is None:  # pragma: no cover - row locked by the caller
        raise _not_found()
    return updated


# --- file -----------------------------------------------------------------------------------------


def _raw_file(session: Session, batch: ImportBatch) -> tuple[bytes, FileKind]:
    """The batch's raw file (SHA-256 checked); ``SheetError`` for any problem."""
    if batch.document_id is None:
        raise SheetError("file_missing")
    try:
        obj = documents.document_object(session, batch.document_id)
    except NotFound as exc:
        raise SheetError("file_missing") from exc
    except Conflict as exc:
        raise SheetError(exc.code) from exc
    kind = MIME_KINDS.get(obj.mime_type)
    if kind is None:
        raise SheetError("unsupported_file_type")
    try:
        data = documents.read_document_object(session, obj)
    except (Conflict, NotFound) as exc:
        raise SheetError("file_changed" if isinstance(exc, Conflict) else "file_missing") from exc
    return data, kind


def _read(data: bytes, kind: FileKind) -> Sheet:
    cfg = import_config()
    return read_sheet(data, kind, cfg.limits, cfg.group_headings)


def _load_sheet(tenant_id: uuid.UUID, user_id: uuid.UUID, batch_id: uuid.UUID) -> Sheet:
    """Read and parse the batch's raw file with its staged cell edits applied (FR-IMP-008):
    parsing, validation and commit all see the edited sheet; the file itself never changes."""
    with tenant_session(tenant_id, user_id) as s:
        batch = repo.get_batch(s, batch_id)
        if batch is None:
            raise SheetError("file_missing")
        data, kind = _raw_file(s, batch)
        edits = cells.current_values(s, batch_id)
    return with_edits(_read(data, kind), edits)


# --- create, read, mapping (API) ------------------------------------------------------------------


def _batch_id_for(session: Session, object_key: str) -> uuid.UUID:
    """Reuse the storage batch id of the upload (docs/04 §8.2 ``imports/<batch_id>/raw``) when it
    is free, so the batch and its raw file share one id."""
    match = _BATCH_IN_KEY.match(object_key)
    if match is not None:
        candidate = uuid.UUID(match.group(1))
        if not repo.batch_id_taken(session, candidate):
            return candidate
    return new_id()


def create_import(session: Session, ctx: UserContext, data: ImportCreate) -> ImportOut:
    """Start importing an uploaded, scanned ``import_file`` document (``import.run``; 202).

    The document must be visible to the caller (404 otherwise), XLSX or CSV (415) and at most
    10 MB (413, FR-IMP-001). Parsing runs in a worker. Audit: ``import.created``.

    A-15: without ``student.read_sensitive`` for the whole school the caller imports only files
    they uploaded themselves (another person's sheet, such as a class teacher's marks sheet,
    answers 404 as an invisible document would): the import's sheet view would otherwise show it
    to them.
    """
    if not documents.is_visible(session, ctx, data.document_id):
        raise NotFound("Document not found")
    if not (
        ctx.has_school_wide(READ_SENSITIVE)
        or documents.is_own_upload(session, ctx, data.document_id)
    ):
        raise NotFound("Document not found")
    try:
        obj = documents.document_object(session, data.document_id)
    except Conflict as exc:
        raise Conflict(
            "The file is still being checked for viruses. Try again in a minute.",
            code="document_not_ready",
        ) from exc
    if obj.purpose != "import_file":
        raise ValidationFailed([issue("document_id", "not_an_import_file")])
    kind = MIME_KINDS.get(obj.mime_type)
    if kind is None:
        raise documents.UnsupportedFileType("Import an XLSX or CSV file.")
    if obj.size_bytes > import_config().limits.max_file_bytes:
        raise documents.FileTooLarge("Import files can be at most 10 MB.")
    tenant_id = repo.current_tenant_id(session)
    batch_id = _batch_id_for(session, obj.object_key)
    job = ops.start_job(
        session,
        task_name=PARSE_TASK,
        idempotency_key=f"{PARSE_TASK}:{batch_id}",
        created_by=ctx.user_id,
    )
    with _db_errors():
        batch = repo.insert_batch(
            session,
            id=batch_id,
            tenant_id=tenant_id,
            kind=data.kind,
            source=data.source,
            status="uploaded",
            document_id=data.document_id,
            file_kind=kind,
            job_id=job.id,
            created_by=ctx.user_id,
        )
    _audit(
        session,
        "import.created",
        batch.id,
        {
            "document_id": data.document_id,
            "source": data.source,
            "kind": data.kind,
            "file_kind": kind,
        },
    )
    ops.enqueue_event(
        session,
        PARSE_EVENT,
        {
            "batch_id": batch.id,
            "job_id": job.id,
            "user_id": ctx.user_id,
            "membership_id": ctx.membership_id,
        },
    )
    log.info("imports.batch.created", resource_type="import_batch", resource_id=batch.id)
    return _out(session, ctx, batch)


def list_imports(
    session: Session,
    ctx: UserContext,
    *,
    limit: int,
    cursor: str | None = None,
    status: str | None = None,
) -> Page[ImportSummary]:
    """The school's imports, newest first (scoped holders: their own)."""
    before: uuid.UUID | None = None
    after = decode_cursor(cursor)
    if after is not None:
        try:
            before = uuid.UUID(str(after.get("k")))
        except ValueError as exc:
            raise ValidationFailed([issue("cursor", "invalid", "errors.invalid_cursor")]) from exc
    own = None if ctx.scope_for(RUN).school_wide else ctx.user_id
    rows = repo.list_batches(
        session, limit=limit + 1, before_id=before, created_by=own, status=status
    )
    page = rows[:limit]
    more = len(rows) > limit
    return Page[ImportSummary](
        data=[_summary(b) for b in page],
        next_cursor=encode_cursor({"k": str(page[-1].id)}) if more and page else None,
    )


def get_import(session: Session, ctx: UserContext, batch_id: uuid.UUID) -> ImportOut:
    return _out(session, ctx, _visible(session, ctx, batch_id, RUN))


def list_rows(
    session: Session,
    ctx: UserContext,
    batch_id: uuid.UUID,
    *,
    status: str | None,
    limit: int,
    cursor: str | None = None,
) -> Page[ImportRowOut]:
    """Rows of a batch in file order (``status=error`` for the rows to fix; ``warning``)."""
    batch = _visible(session, ctx, batch_id, RUN)
    after_row: int | None = None
    decoded = decode_cursor(cursor)
    if decoded is not None:
        value = decoded.get("r")
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise ValidationFailed([issue("cursor", "invalid", "errors.invalid_cursor")])
        after_row = value
    rows = repo.list_rows(
        session,
        batch.id,
        status=None if status in (None, "warning") else status,
        with_warnings=status == "warning",
        after_row_no=after_row,
        limit=limit + 1,
    )
    page = rows[:limit]
    more = len(rows) > limit
    return Page[ImportRowOut](
        data=[_row_out(r) for r in page],
        next_cursor=encode_cursor({"r": page[-1].row_no}) if more and page else None,
    )


def set_mapping(
    session: Session,
    ctx: UserContext,
    batch_id: uuid.UUID,
    data: MappingIn,
    *,
    expected_version: int,
) -> ImportOut:
    """Replace the column mapping (``If-Match``). Previous validation results are cleared; the
    batch goes back to ``parsed`` until it is validated again. Audit: ``import.mapping_changed``."""
    batch = _visible(session, ctx, batch_id, RUN, lock=True)
    if batch.version != expected_version:
        raise PreconditionFailed("The import was changed meanwhile. Reload and try again.")
    if batch.status not in EDITABLE:
        raise Conflict("This import can no longer be changed.", code="import_not_editable")
    mapping: dict[str, str] = {}
    problems: list[dict[str, str]] = []
    for i, column in enumerate(data.columns):
        if str(column.index) in mapping:
            problems.append(issue(f"columns.{i}.index", "duplicate_column"))
        if column.target != IGNORE:
            mapping[str(column.index)] = column.target
    _require_parents(ctx, batch.source, mapping.values())
    specs = _specs(session)
    problems += mapping_problems(mapping, len(batch.columns), specs, batch.source)
    if not ctx.has_school_wide(READ_SENSITIVE):
        # A restricted column may go to "ignore" or another restricted field, never to a field
        # whose checked values the caller could then read (audit 2026-10-06 R-06).
        restricted = _restricted_columns(batch, len(batch.columns), specs)
        for i, column in enumerate(data.columns):
            if (
                column.index in restricted
                and column.target != IGNORE
                and not is_sensitive(column.target, specs)
            ):
                problems.append(issue(f"columns.{i}.target", "column_restricted"))
    if problems:
        raise ValidationFailed(problems)
    repo.replace_rows(session, batch.tenant_id, batch.id, [])
    updated = repo.update_batch(
        session,
        batch.id,
        columns=_sticky_restrictions(batch, mapping, specs),
        mapping=mapping,
        mapping_template_id=None,
        status="parsed",
        error_count=0,
        row_count=0,
        stats={},
        error_code=None,
    )
    if updated is None:  # pragma: no cover - locked above
        raise _not_found()
    _audit(
        session,
        "import.mapping_changed",
        batch.id,
        {"columns": len(mapping), "targets": sorted(set(mapping.values()))},
    )
    return _out(session, ctx, updated)


def _start_job(session: Session, ctx: UserContext, task: str, batch_id: uuid.UUID) -> ops.JobRun:
    return ops.start_job(
        session,
        task_name=task,
        idempotency_key=f"{task}:{batch_id}:{new_id()}",
        created_by=ctx.user_id,
    )


def _has_match_key(source: str, mapping: Mapping[str, str]) -> bool:
    """Rows can find their students: the admission number is mapped or, for a UDISE+ list
    (FO-04, FR-UDI-011), the PEN or the student's name is. For incoming transfer certificates
    (FR-IMP-041): this school's own number or the PEN."""
    targets = set(mapping.values())
    if source in import_config().other_school_number_sources:
        return bool({OWN_ADMISSION_NO, "udise_pen"} & targets)
    if "admission_no" in targets:
        return True
    return source in import_config().pen_match_sources and bool(
        {"udise_pen", "full_name"} & targets
    )


def request_validation(session: Session, ctx: UserContext, batch_id: uuid.UUID) -> ImportOut:
    """Validate every row in a worker (202). Needs the admission number column mapped (for a
    UDISE+ list: the admission number, the PEN or the name)."""
    batch = _visible(session, ctx, batch_id, RUN, lock=True)
    if batch.status not in EDITABLE:
        raise Conflict("This import is not ready to be checked.", code="import_not_editable")
    if not _has_match_key(batch.source, batch.mapping):
        other = batch.source in import_config().other_school_number_sources
        code = "tc_match_not_mapped" if other else "admission_no_not_mapped"
        raise ValidationFailed([issue("columns", code)])
    job = _start_job(session, ctx, VALIDATE_TASK, batch.id)
    updated = repo.update_batch(
        session, batch.id, status="validating", job_id=job.id, error_code=None
    )
    if updated is None:  # pragma: no cover
        raise _not_found()
    ops.enqueue_event(
        session,
        VALIDATE_EVENT,
        {
            "batch_id": batch.id,
            "job_id": job.id,
            "user_id": ctx.user_id,
            "membership_id": ctx.membership_id,
        },
    )
    return _out(session, ctx, updated)


def request_commit(
    session: Session, ctx: UserContext, batch_id: uuid.UUID, data: CommitIn
) -> ImportOut:
    """Commit a validated batch in a worker (``import.commit``; 202). All-or-nothing: with
    errors the commit is refused unless ``skip_error_rows`` (FR-IMP-004)."""
    batch = _visible(session, ctx, batch_id, COMMIT, lock=True)
    if batch.status != "validated":
        raise Conflict("Check the file before adding it.", code="import_not_validated")
    valid = int((batch.stats or {}).get("valid", 0))
    if valid == 0:
        raise Conflict("No row is ready to add.", code="nothing_to_commit")
    if batch.error_count and not data.skip_error_rows:
        raise Conflict(
            "Some rows have errors. Fix them in the file, or add only the valid rows.",
            code="import_has_errors",
        )
    _require_parents(ctx, batch.source, batch.mapping.values())
    job = _start_job(session, ctx, COMMIT_TASK, batch.id)
    updated = repo.update_batch(
        session, batch.id, status="committing", job_id=job.id, error_code=None
    )
    if updated is None:  # pragma: no cover
        raise _not_found()
    _audit(
        session,
        "import.commit_requested",
        batch.id,
        {
            "valid_rows": valid,
            "error_rows": batch.error_count,
            "skip_error_rows": data.skip_error_rows,
        },
    )
    ops.enqueue_event(
        session,
        COMMIT_EVENT,
        {
            "batch_id": batch.id,
            "job_id": job.id,
            "user_id": ctx.user_id,
            "membership_id": ctx.membership_id,
            "skip_error_rows": data.skip_error_rows,
        },
    )
    return _out(session, ctx, updated)


# --- staged sheet: view, edit, download (FR-IMP-008, FR-IMP-009) ---------------------------------

NOT_READY: Final = ("uploaded", "parsing")
_EDIT_CONTROL_RE: Final = re.compile(r"[\x00-\x1f\x7f]")
_READ_ONLY_MESSAGES: Final[dict[str, str]] = {
    "committed": (
        "These rows were added to the student records, so the sheet can no longer be edited. "
        "Correct a record on the student's profile or with a change request."
    ),
    "reverted": "This import was reverted. Upload the file again to import it.",
    "in_progress": "The file is being checked or added right now. Try again in a minute.",
    "failed": "This import stopped with an error. Upload the file again.",
}


@dataclass(frozen=True, slots=True)
class SheetFile:
    """A generated download: bytes in memory, never stored."""

    filename: str
    media_type: str
    content: bytes


def _read_only_reason(batch: ImportBatch) -> SheetReadOnly | None:
    if batch.status in EDITABLE:
        return None
    if batch.status in ("committed", "reverted", "failed"):
        return batch.status  # type: ignore[return-value]  # literal members checked above
    return "in_progress"


def _staged_sheet(
    session: Session, batch: ImportBatch
) -> tuple[Sheet, dict[cells.CellKey, str | None]]:
    """The raw file with the batch's current cell edits applied, in the caller's transaction."""
    if batch.status in NOT_READY:
        raise Conflict(
            "The file is still being read. Try again in a minute.", code="import_not_ready"
        )
    try:
        data, kind = _raw_file(session, batch)
        sheet = _read(data, kind)
    except SheetError as exc:
        if exc.code == "file_missing":
            raise Conflict(
                "The uploaded file is no longer kept (it is deleted after the school's "
                "retention period, 90 days unless changed).",
                code="file_missing",
            ) from exc
        raise Conflict(
            "The uploaded file cannot be read. Upload the file again.", code=exc.code
        ) from exc
    edits = cells.current_values(session, batch.id)
    return with_edits(sheet, edits), edits


def _restricted_columns(
    batch: ImportBatch, width: int, specs: Mapping[str, AttributeSpec]
) -> set[int]:
    """Columns that fill a restricted (C3) field, or whose header was suggested for one (even
    when the office chose not to import them): never shown or edited in the sheet. Parents'
    numbers and addresses are C3 (FR-IMP-049)."""
    out: set[int] = set()
    for key, target in batch.mapping.items():
        if key.isdigit() and int(key) < width and is_sensitive(target, specs):
            out.add(int(key))
    for column in batch.columns or ():
        index, suggested = column.get("index"), column.get("suggested")
        restricted = column.get("restricted") is True or is_sensitive(suggested, specs)
        if isinstance(index, int) and 0 <= index < width and restricted:
            out.add(index)
    return out


def _sticky_restrictions(
    batch: ImportBatch, mapping: Mapping[str, str], specs: Mapping[str, AttributeSpec]
) -> list[dict[str, Any]]:
    """The batch's columns with ``restricted`` set on every column that was ever mapped to a
    restricted (C3) field, by the old or the new mapping. Unmapping such a column, or mapping it
    to a C2 field, must not show its values to someone without school-wide
    ``student.read_sensitive`` (audit 2026-10-06 R-06; a file's rows are about any class)."""
    sensitive = {
        int(k)
        for m in (batch.mapping, mapping)
        for k, target in m.items()
        if k.isdigit() and is_sensitive(target, specs)
    }
    return [
        {**c, "restricted": True} if c.get("index") in sensitive else dict(c)
        for c in batch.columns or ()
    ]


def _sheet_cell(cell: Cell, *, restricted: bool, edited: bool) -> SheetCellOut:
    if restricted:
        return SheetCellOut(value=None, edited=edited, restricted=True, formula=False)
    text = display_text(cell.value)
    return SheetCellOut(
        value=mask_aadhaar(text) if text is not None else None,
        edited=edited,
        restricted=False,
        formula=cell.formula,
    )


def _sheet_row(
    row: SheetRow,
    width: int,
    stored: ImportRow | None,
    restricted: set[int],
    edited: set[tuple[int, int]],
) -> SheetRowOut:
    return SheetRowOut(
        row_no=row.row_no,
        cells=[
            _sheet_cell(row.cell(i), restricted=i in restricted, edited=(row.row_no, i) in edited)
            for i in range(width)
        ],
        status=stored.status if stored is not None else None,
        errors=[Issue(**e) for e in stored.errors] if stored is not None else [],
        warnings=[Issue(**w) for w in stored.warnings] if stored is not None else [],
    )


def _sheet_offset(cursor: str | None) -> int:
    decoded = decode_cursor(cursor)
    if decoded is None:
        return 0
    value = decoded.get("o")
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise ValidationFailed([issue("cursor", "invalid", "errors.invalid_cursor")])
    return value


def get_sheet(
    session: Session,
    ctx: UserContext,
    batch_id: uuid.UUID,
    *,
    limit: int,
    cursor: str | None = None,
) -> ImportSheetOut:
    """A page of the staged sheet: every uploaded column (with the field it fills), the cells
    with staged edits applied, and each row's check result (``import.run``). Restricted (C3)
    columns show no values; Aadhaar-like numbers are masked (invariant 4)."""
    batch = _visible(session, ctx, batch_id, RUN)
    sheet, edits = _staged_sheet(session, batch)
    offset = _sheet_offset(cursor)
    width = len(sheet.headers)
    specs = _specs(session)
    restricted = _restricted_columns(batch, width, specs)
    reason = _read_only_reason(batch)
    page = sheet.rows[offset : offset + limit]
    stored = {r.row_no: r for r in repo.rows_by_no(session, batch.id, [r.row_no for r in page])}
    edited = set(edits)
    more = offset + limit < len(sheet.rows)
    return ImportSheetOut(
        import_id=batch.id,
        source=batch.source,
        status=batch.status,
        version=batch.version,
        editable=reason is None,
        read_only_reason=reason,
        header_row=sheet.header_row,
        total_rows=len(sheet.rows),
        offset=offset,
        edited_cells=len(edits),
        columns=[
            SheetColumnOut(
                index=i,
                letter=column_letter(i),
                header=mask_aadhaar(header)[:100],
                target=batch.mapping.get(str(i)),
                restricted=i in restricted,
                editable=reason is None and i not in restricted,
            )
            for i, header in enumerate(sheet.headers)
        ],
        data=[_sheet_row(r, width, stored.get(r.row_no), restricted, edited) for r in page],
        next_cursor=encode_cursor({"o": offset + limit}) if more else None,
    )


def _edit_problems(data: RowEditIn, width: int, restricted: set[int]) -> list[dict[str, str]]:
    """Field errors for a row edit; values are never echoed (invariant 4 and 5)."""
    limits = import_config().limits
    problems: list[dict[str, str]] = []
    seen: set[int] = set()
    for i, change in enumerate(data.cells):
        where = f"cells.{i}"
        if change.column in seen:
            problems.append(issue(f"{where}.column", "duplicate_column"))
        seen.add(change.column)
        if change.column >= width:
            problems.append(issue(f"{where}.column", "unknown_column"))
        elif change.column in restricted:
            problems.append(issue(f"{where}.column", "column_restricted"))
        value = change.value
        if value is None:
            continue
        if is_full_aadhaar(value):
            problems.append(issue(f"{where}.value", AADHAAR_CODE, AADHAAR_MESSAGE_KEY))
        elif _EDIT_CONTROL_RE.search(value):
            problems.append(issue(f"{where}.value", "control_characters"))
        elif len(value) > limits.max_cell_chars:
            problems.append(issue(f"{where}.value", "too_long"))
    return problems


def _refresh_checks(
    session: Session,
    ctx: UserContext,
    batch: ImportBatch,
    sheet: Sheet,
    specs: Mapping[str, AttributeSpec],
) -> tuple[ValidationResult, list[int]]:
    """Re-check the edited sheet with the existing validation (FR-IMP-003) and store the rows
    whose result changed; returns the result and the changed row numbers."""
    context = _validation_context(session, ctx, batch, sheet, RUN)
    result = validate_sheet(sheet, batch.mapping, context)
    stored = {r.row_no: r for r in repo.all_rows(session, batch.id)}
    if set(stored) != {r.row_no for r in result.rows}:
        rows = [_row_values(r, specs) for r in result.rows]
        repo.replace_rows(session, batch.tenant_id, batch.id, rows)
        return result, [r.row_no for r in result.rows]
    changed: list[int] = []
    for r in result.rows:
        values = _row_values(r, specs)
        old = stored[r.row_no]
        if (
            old.parsed != values["parsed"]
            or old.errors != values["errors"]
            or old.warnings != values["warnings"]
            or old.status != values["status"]
            or old.action != values["action"]
            or old.student_id != values["student_id"]
        ):
            repo.update_row(
                session,
                batch.id,
                r.row_no,
                parsed=values["parsed"],
                errors=values["errors"],
                warnings=values["warnings"],
                status=values["status"],
                action=values["action"],
                student_id=values["student_id"],
            )
            changed.append(r.row_no)
    return result, changed


def edit_row(
    session: Session,
    ctx: UserContext,
    batch_id: uuid.UUID,
    row_no: int,
    data: RowEditIn,
    *,
    expected_version: int,
) -> SheetEditOut:
    """Change cells of one staged row before the import is added (``import.run``; ``If-Match``
    with the import's ETag; FR-IMP-008).

    Only a ``parsed`` or ``validated`` import can be edited (409 ``import_not_editable`` once
    it was added, reverted, or while a check runs): official records are never edited here
    (invariant 6). The raw file is kept as uploaded; each edit is stored encrypted with who and
    when (``sis.import_cell_edits``) and applied whenever the file is read, so the commit adds
    the edited values. A full Aadhaar number, control characters, over-long text, restricted
    (C3) or unknown columns answer 422 without storing anything. A checked import re-checks
    the edited sheet with the same rules as ``validate`` and stores the rows whose result
    changed. Audit: ``import.cell_edited`` per cell (row, column and field only, never values).
    """
    batch = _visible(session, ctx, batch_id, RUN, lock=True)
    if batch.version != expected_version:
        raise PreconditionFailed(
            "The import was changed meanwhile. Reload the sheet and try again."
        )
    reason = _read_only_reason(batch)
    if reason is not None:
        raise Conflict(_READ_ONLY_MESSAGES[reason], code="import_not_editable")
    sheet, edits = _staged_sheet(session, batch)
    width = len(sheet.headers)
    specs = _specs(session)
    restricted = _restricted_columns(batch, width, specs)
    problems = _edit_problems(data, width, restricted)
    if problems:
        raise ValidationFailed(problems)
    row = next((r for r in sheet.rows if r.row_no == row_no), None)
    if row is None:
        raise NotFound("Row not found")
    changes = {
        c.column: c.value for c in data.cells if display_text(row.cell(c.column).value) != c.value
    }
    if not changes:
        stored = repo.rows_by_no(session, batch.id, [row_no])
        return SheetEditOut(
            row=_sheet_row(row, width, stored[0] if stored else None, restricted, set(edits)),
            version=batch.version,
            status=batch.status,
            row_count=batch.row_count,
            error_count=batch.error_count,
            changed_rows=[],
        )
    new_version = batch.version + 1
    records: list[dict[str, Any]] = []
    for column, value in changes.items():
        edit_id = new_id()
        # The value before comes from the uploaded file: an Aadhaar number in it is masked
        # before the history stores it (invariant 4; the new value was refused above).
        before = display_text(row.cell(column).value)
        old = mask_aadhaar(before) if before is not None else None
        old_blob, old_key = cells.encrypt(session, old, column=cells.OLD_COLUMN, edit_id=edit_id)
        new_blob, new_key = cells.encrypt(session, value, column=cells.NEW_COLUMN, edit_id=edit_id)
        records.append(
            {
                "id": edit_id,
                "tenant_id": batch.tenant_id,
                "batch_id": batch.id,
                "batch_version": new_version,
                "row_no": row_no,
                "column_index": column,
                "old_value_ciphertext": old_blob,
                "new_value_ciphertext": new_blob,
                "key_version": new_key or old_key,
                "edited_by": ctx.user_id,
            }
        )
    repo.insert_cell_edits(session, records)
    edited_sheet = with_edits(sheet, {(row_no, c): v for c, v in changes.items()})
    changed: list[int] = []
    counts: dict[str, Any] = {}
    if batch.status == "validated":
        result, changed = _refresh_checks(session, ctx, batch, edited_sheet, specs)
        counts = {
            "stats": result.stats,
            "row_count": len(result.rows),
            "error_count": result.error_rows,
        }
    updated = repo.update_batch(session, batch.id, **counts)
    if updated is None:  # pragma: no cover - locked above
        raise _not_found()
    for record in records:
        column = int(record["column_index"])
        target = batch.mapping.get(str(column))
        _audit(
            session,
            "import.cell_edited",
            batch.id,
            {
                "edit_id": record["id"],
                "row_no": row_no,
                "column": column,
                "field": target if target is not None else f"column_{column + 1}",
                "cleared": changes[column] is None,
                "revalidated": batch.status == "validated",
            },
        )
    log.info(
        "imports.sheet.cells_edited",
        resource_type="import_batch",
        resource_id=batch.id,
        count=len(records),
    )
    edited = set(edits) | {(row_no, c) for c in changes}
    new_row = next(r for r in edited_sheet.rows if r.row_no == row_no)
    stored = repo.rows_by_no(session, batch.id, [row_no])
    return SheetEditOut(
        row=_sheet_row(new_row, width, stored[0] if stored else None, restricted, edited),
        version=updated.version,
        status=updated.status,
        row_count=updated.row_count,
        error_count=updated.error_count,
        changed_rows=[n for n in changed if n != row_no],
    )


def match_row(
    session: Session,
    ctx: UserContext,
    batch_id: uuid.UUID,
    row_no: int,
    data: RowMatchIn,
    *,
    expected_version: int,
) -> ImportRowOut:
    """FO-04 (FR-UDI-014, FR-UDI-015): a person decides a UDISE+ row the import could not match
    by PEN or by name + date of birth + class: this student (``student_id``), ``skip`` the
    row, or ``clear`` the decision (``import.run``; ``If-Match`` with the import's ETag).

    Only for an import whose source matches by PEN (409 ``import_not_matchable``), while it can
    still be edited (409 ``import_not_editable``), and only for a row that has no admission
    number (422 ``row_has_admission_no``). The student must be in the importer's reach (404
    otherwise, no existence oracle). The rows are re-checked at once; nothing is recorded on
    the student until the import is added (invariant 6), and a picked row only ever records
    ``udise_plus`` values. Audit ``import.row_matched`` (row number, decision, student id)."""
    batch = _visible(session, ctx, batch_id, RUN, lock=True)
    if batch.version != expected_version:
        raise PreconditionFailed(
            "The import was changed meanwhile. Reload the sheet and try again."
        )
    if batch.source not in import_config().pen_match_sources:
        raise Conflict(
            "Only a UDISE+ student list matches rows by PEN.", code="import_not_matchable"
        )
    reason = _read_only_reason(batch)
    if reason is not None:
        raise Conflict(_READ_ONLY_MESSAGES[reason], code="import_not_editable")
    sheet, _ = _staged_sheet(session, batch)
    row = next((r for r in sheet.rows if r.row_no == row_no), None)
    if row is None:
        raise NotFound("Row not found")
    adm_index = next((int(k) for k, v in batch.mapping.items() if v == "admission_no"), None)
    if adm_index is not None and cell_text(row.cell(adm_index).value):
        raise ValidationFailed(
            [issue("row_no", "row_has_admission_no", "errors.udise_row_has_admission_no")],
            detail="This row has an admission number: it is matched by that number.",
        )
    matches = dict(batch.row_matches or {})
    decision: str
    if data.decision == "student":
        if data.student_id is None:
            raise ValidationFailed([issue("student_id", "missing")])
        students.ensure_in_scope(session, ctx, data.student_id)
        matches[str(row_no)] = str(data.student_id)
        decision = "student"
    elif data.decision == "skip":
        matches[str(row_no)] = SKIP
        decision = "skip"
    else:
        matches.pop(str(row_no), None)
        decision = "clear"
    batch.row_matches = matches
    counts: dict[str, Any] = {}
    if batch.status == "validated":
        result, _ = _refresh_checks(session, ctx, batch, sheet, _specs(session))
        counts = {"stats": result.stats, "error_count": result.error_rows}
    updated = repo.update_batch(session, batch.id, row_matches=matches, **counts)
    if updated is None:  # pragma: no cover - row locked above
        raise _not_found()
    _audit(
        session,
        "import.row_matched",
        batch.id,
        {
            "row_no": row_no,
            "decision": decision,
            **({"student_id": str(data.student_id)} if decision == "student" else {}),
        },
    )
    log.info("imports.row_matched", import_id=str(batch.id), decision=decision)
    stored = repo.rows_by_no(session, batch.id, [row_no])
    if stored:
        return _row_out(stored[0])
    return ImportRowOut(
        row_no=row_no,
        status="valid",
        action=None,
        student_id=None,
        admission_no=None,
        values={},
        sensitive=[],
        section_id=None,
        class_section=None,
        roll_no=None,
        match_basis=None,
        errors=[],
        warnings=[],
    )


def export_sheet(
    session: Session, ctx: UserContext, batch_id: uuid.UUID, fmt: SheetFormat
) -> SheetFile:
    """The staged sheet with its edits as CSV (UTF-8 with BOM) or XLSX (FR-IMP-009;
    ``import.run`` and a recent sign-in with MFA, FR-EXP-004).

    One header row (the file's headers) and every data row in file order. Aadhaar-like numbers
    are masked, formula-like text is neutralised (SEC-017), XLSX cells are text. Restricted (C3)
    columns keep their header but are empty unless the caller may see sensitive fields of the
    whole school (``student.read_sensitive``; FR-IAM-038). Audit ``import.sheet_exported``
    (counts only) in this transaction, before the file is returned; nothing is stored.
    """
    batch = _visible(session, ctx, batch_id, RUN)
    sheet, edits = _staged_sheet(session, batch)
    width = len(sheet.headers)
    restricted = _restricted_columns(batch, width, _specs(session))
    reveal = ctx.has_school_wide(READ_SENSITIVE)
    hidden = set() if reveal else restricted
    header = list(sheet.headers)
    rows = [
        [None if i in hidden else display_text(row.cell(i).value) for i in range(width)]
        for row in sheet.rows
    ]
    stem = f"import-{str(batch.id)[:8]}-sheet"
    if fmt == "csv":
        out = SheetFile(f"{stem}.csv", CSV_MIME, write_csv(header, rows))
    else:
        out = SheetFile(
            f"{stem}.xlsx",
            XLSX_MIME,
            write_xlsx(header, rows, title="Import", watermark=import_config().sheet_watermark),
        )
    _audit(
        session,
        "import.sheet_exported",
        batch.id,
        {
            "format": fmt,
            "rows": len(rows),
            "columns": width,
            "edited_cells": len(edits),
            "restricted_columns": len(restricted),
            "restricted_included": bool(restricted) and reveal,
            "status": batch.status,
        },
    )
    log.info(
        "imports.sheet.exported",
        resource_type="import_batch",
        resource_id=batch.id,
        count=len(rows),
    )
    return out


# --- templates ------------------------------------------------------------------------------------


def list_templates(session: Session, ctx: UserContext) -> list[TemplateOut]:
    return [_template_out(t) for t in repo.list_templates(session)]


def create_template(session: Session, ctx: UserContext, data: TemplateCreate) -> TemplateOut:
    """Save an import's mapping for files with the same headers (FR-IMP-002). Audit:
    ``import.template_created``."""
    if is_full_aadhaar(data.name):
        raise ValidationFailed([issue("name", AADHAAR_CODE, "errors.aadhaar_last4_only")])
    batch = _visible(session, ctx, data.import_id, RUN)
    if not batch.columns or not batch.mapping:
        raise Conflict("This import has no column mapping yet.", code="mapping_missing")
    headers = [str(c.get("header", "")) for c in batch.columns]
    with _db_errors():
        template = repo.insert_template(
            session,
            id=new_id(),
            tenant_id=batch.tenant_id,
            name=data.name,
            source=batch.source,
            header_signature=header_signature(headers),
            headers=headers,
            mapping=template_payload(headers, batch.mapping),
            created_by=ctx.user_id,
        )
    _audit(
        session,
        "import.template_created",
        template.id,
        {"import_id": batch.id, "columns": len(template.mapping)},
        resource_type="import_template",
    )
    return _template_out(template)


# --- import template library (FR-IMP-030..033, ADR-0041) ------------------------------------------


def _preset_out(preset: Preset) -> PresetOut:
    return PresetOut(
        key=preset.key,
        version=preset.version,
        label_en=preset.label_en,
        label_te=telugu_text(preset.label_te) or "",  # empty while Telugu is hidden (ADR-0036)
        description_en=preset.description_en,
        import_source=preset.import_source,
        template=preset.template,
        verified=preset.verified,
        source=list(preset.source),
        columns=[
            PresetColumnOut(header=c.header, target=c.target, aliases=list(c.aliases), note=c.note)
            for c in preset.columns
        ],
    )


def _preset(key: str) -> Preset:
    preset = load_presets().get(key)
    if preset is None:
        raise NotFound("Template not found")
    return preset


def list_presets() -> list[PresetOut]:
    """The packaged starting files (no school data)."""
    return [_preset_out(p) for p in load_presets().values()]


def preset_template(key: str) -> SheetFile:
    """The preset's blank Excel template: its header row only, no rows (FR-IMP-030). Contains
    no school data, so it needs no step-up and writes no audit event."""
    preset = _preset(key)
    if not preset.template:
        raise NotFound("Template not found")
    content = write_xlsx(template_header(preset), [], title=preset.label_en)
    return SheetFile(f"schoolos-{preset.key}-v{preset.version}.xlsx", XLSX_MIME, content)


def preset_mapping_for(
    session: Session, ctx: UserContext, batch_id: uuid.UUID, key: str
) -> PresetMappingOut:
    """Apply a preset to an import's columns (FR-IMP-031). Read-only: the clerk reviews the
    result and saves it through :func:`set_mapping` (audited there). Targets the import's
    source may not record stay unmapped."""
    batch = _visible(session, ctx, batch_id, RUN)
    preset = _preset(key)
    headers = [str(c.get("header", "")) for c in batch.columns]
    targets = _mappable(ctx, _specs(session), batch.source)
    return PresetMappingOut(
        preset=preset.key,
        import_source=preset.import_source,
        source_matches=batch.source == preset.import_source,
        columns=[
            PresetColumnMatch(index=m.index, header=m.header, target=m.target)
            for m in preset_mapping(headers, preset, targets)
        ],
        missing=missing_columns(headers, preset),
    )


# --- worker: parse and validate -------------------------------------------------------------------


def _heading_target(header: str) -> str | None:
    return heading_target(normalize_header(header), import_config().parents)


def _columns(sheet: Sheet, suggestions: Sequence[Any]) -> list[dict[str, Any]]:
    out = []
    for i, header in enumerate(sheet.headers):
        hint = suggestions[i] if i < len(suggestions) else None
        out.append(
            {
                "index": i,
                # Headers are labels, but a mis-detected header row could be data: mask Aadhaar.
                "header": mask_aadhaar(header)[:100],
                "suggested": hint.target if hint is not None else None,
                "score": hint.score if hint is not None else 0,
                # A heading for a parent's number or address hides the column in the sheet even
                # when another column fills that field or this source adds no parents.
                **({"restricted": True} if is_sensitive(_heading_target(header), {}) else {}),
            }
        )
    return out


def _fail(
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    batch_id: uuid.UUID,
    job_id: uuid.UUID | None,
    code: str,
    *,
    status: str,
) -> None:
    with tenant_session(tenant_id, user_id) as s:
        repo.update_batch(s, batch_id, status=status, error_code=code)
        if job_id is not None:
            ops.fail_job(s, job_id, code)
    log.warning(
        "imports.job.failed", resource_type="import_batch", resource_id=batch_id, error_code=code
    )


def abandon(
    tenant_id: uuid.UUID,
    batch_id: uuid.UUID,
    job_id: uuid.UUID | None,
    user_id: uuid.UUID,
    code: str,
    *,
    status: str,
) -> None:
    """Worker gave up retrying: record the reason on the batch and the job."""
    _fail(tenant_id, user_id, batch_id, job_id, code, status=status)


def _notify_validated(
    session: Session, batch: ImportBatch, membership_id: uuid.UUID, job_id: uuid.UUID | None
) -> None:
    notifications.notify(
        session,
        tenant_id=batch.tenant_id,
        recipients=[membership_id],
        template_key="import.validated",
        params={
            "import_id": str(batch.id),
            "valid_rows": int(batch.stats.get("valid", 0)),
            "error_rows": batch.error_count,
        },
        resource_id=batch.id,
        dedupe_key=f"import.validated:{batch.id}:{job_id}",
    )


def _claim(
    tenant_id: uuid.UUID, user_id: uuid.UUID, batch_id: uuid.UUID, statuses: Sequence[str], to: str
) -> bool:
    with tenant_session(tenant_id, user_id) as s:
        batch = repo.get_batch(s, batch_id, lock=True)
        if batch is None or batch.status not in statuses:
            return False
        if batch.status != to:
            repo.update_batch(s, batch_id, status=to)
        return True


def run_parse(
    tenant_id: uuid.UUID,
    batch_id: uuid.UUID,
    *,
    job_id: uuid.UUID | None,
    user_id: uuid.UUID,
    membership_id: uuid.UUID,
) -> str:
    """Worker: parse the file, suggest (or reuse) a mapping and validate when possible."""
    if not _claim(tenant_id, user_id, batch_id, ("uploaded", "parsing"), "parsing"):
        return "skipped"
    try:
        sheet = _load_sheet(tenant_id, user_id, batch_id)
    except SheetError as exc:
        _fail(tenant_id, user_id, batch_id, job_id, exc.code, status="failed")
        return "failed"
    ctx = member_context(tenant_id, user_id, membership_id)
    cfg = import_config()
    with tenant_session(tenant_id, user_id) as s:
        batch = repo.get_batch(s, batch_id, lock=True)
        if batch is None or batch.status != "parsing":
            return "skipped"
        specs = _specs(s)
        targets = allowed_targets(specs, batch.source)
        mappable = _mappable(ctx, specs, batch.source)
        template = repo.find_template(s, header_signature(sheet.headers), batch.source)
        suggestions = suggest(
            sheet.headers,
            cfg.synonyms,
            allowed_targets=targets,
            threshold=cfg.suggest_threshold,
            exact=cfg.exact_headers,
            read_heading=lambda heading: heading_target(heading, cfg.parents),
        )
        if template is not None:
            mapping = mapping_from_template(sheet.headers, template.mapping, mappable)
            repo.touch_template(s, template.id)
        else:
            mapping = {str(h.index): h.target for h in suggestions if h.target in mappable}
        batch = repo.update_batch(
            s,
            batch.id,
            status="parsed",
            header_row=sheet.header_row,
            columns=_columns(sheet, suggestions),
            mapping=mapping,
            mapping_template_id=template.id if template is not None else None,
            row_count=len(sheet.rows),
            stats={"rows": len(sheet.rows), "formula_cells": sheet.formula_cells},
            error_code=None,
        )
        assert batch is not None  # noqa: S101 - locked above
        _audit(
            s,
            "import.parsed",
            batch.id,
            {
                "rows": len(sheet.rows),
                "columns": len(sheet.headers),
                "mapped_columns": len(mapping),
                "template_id": template.id if template is not None else None,
                "formula_cells": sheet.formula_cells,
            },
        )
        validated = False
        if _has_match_key(batch.source, mapping) and ctx.has(RUN):
            result = validate_sheet(sheet, mapping, _validation_context(s, ctx, batch, sheet, RUN))
            batch = _store_validation(s, batch, result, specs)
            _notify_validated(s, batch, membership_id, job_id)
            validated = True
        if job_id is not None:
            ops.finish_job(s, job_id, {"rows": len(sheet.rows), "validated": validated})
    log.info(
        "imports.parse.done",
        resource_type="import_batch",
        resource_id=batch_id,
        count=len(sheet.rows),
    )
    return "validated" if validated else "parsed"


def run_validate(
    tenant_id: uuid.UUID,
    batch_id: uuid.UUID,
    *,
    job_id: uuid.UUID | None,
    user_id: uuid.UUID,
    membership_id: uuid.UUID,
) -> str:
    """Worker: validate every row with the current mapping (FR-IMP-003, NFR-PERF-004)."""
    with tenant_session(tenant_id, user_id) as s:
        batch = repo.get_batch(s, batch_id)
        if batch is None or batch.status != "validating":
            return "skipped"
    ctx = member_context(tenant_id, user_id, membership_id)
    if not ctx.has(RUN):
        _fail(tenant_id, user_id, batch_id, job_id, "permission_revoked", status="parsed")
        return "failed"
    try:
        sheet = _load_sheet(tenant_id, user_id, batch_id)
    except SheetError as exc:
        _fail(tenant_id, user_id, batch_id, job_id, exc.code, status="failed")
        return "failed"
    with tenant_session(tenant_id, user_id) as s:
        batch = repo.get_batch(s, batch_id, lock=True)
        if batch is None or batch.status != "validating":
            return "skipped"
        specs = _specs(s)
        result = validate_sheet(
            sheet, batch.mapping, _validation_context(s, ctx, batch, sheet, RUN)
        )
        batch = _store_validation(s, batch, result, specs)
        _audit(
            s,
            "import.validated",
            batch.id,
            {
                "rows": len(result.rows),
                "valid_rows": result.stats["valid"],
                "error_rows": result.error_rows,
            },
        )
        _notify_validated(s, batch, membership_id, job_id)
        if job_id is not None:
            ops.finish_job(s, job_id, {"rows": len(result.rows), "errors": result.error_rows})
    log.info(
        "imports.validate.done",
        resource_type="import_batch",
        resource_id=batch_id,
        count=len(result.rows),
    )
    return "validated"


# --- worker: commit -------------------------------------------------------------------------------


class _CommitAborted(Exception):
    """Commit rolled back; ``result`` (with any new row error) is stored for the office."""

    def __init__(self, code: str, result: ValidationResult) -> None:
        super().__init__(code)
        self.code = code
        self.result = result


_VALUE_FIELD = re.compile(r"^values\.(\d+)(?:\.|$)")


def _row_failure(exc: DomainError, keys: Sequence[str], key: str | None = None) -> dict[str, str]:
    """The student service's refusal as a row error naming the attribute (not the request
    field ``values.<i>.value`` of the internal call)."""
    field_name = key or "row"
    code = exc.code
    if isinstance(exc, ValidationFailed) and exc.errors:
        first = exc.errors[0]
        code = str(first.get("code", exc.code))
        raw = str(first.get("field", ""))
        match = _VALUE_FIELD.match(raw)
        if key is None and match is not None and int(match.group(1)) < len(keys):
            field_name = keys[int(match.group(1))]
        elif key is None and raw in ("section_id", "roll_no", "values"):
            field_name = raw
    return issue(field_name, code)


def _apply_row(
    session: Session, ctx: UserContext, batch: ImportBatch, row: RowResult
) -> tuple[uuid.UUID, bool, int]:
    """Write one valid row through students.service; (student id, created, student version)."""
    keys = list(row.values)
    if row.action == "create":
        try:
            created = students.create_student(
                session,
                ctx,
                StudentCreate(
                    values=[
                        ValueIn(attribute_key=k, source=batch.source, value=row.values[k])
                        for k in keys
                    ],
                    section_id=_uuid(row.section_id),
                    roll_no=row.roll_no,
                ),
                import_batch_id=batch.id,
            )
        except DomainError as exc:
            raise _RowRefused(_row_failure(exc, keys)) from exc
        return created.id, True, created.version
    student_id = uuid.UUID(str(row.student_id))
    version = 0
    for key in keys:
        try:
            recorded = students.record_value(
                session,
                ctx,
                student_id,
                key,
                batch.source,
                row.values[key],
                import_batch_id=batch.id,
            )
        except DomainError as exc:
            raise _RowRefused(_row_failure(exc, keys, key)) from exc
        version = recorded.student_version
    return student_id, False, version


@dataclass(frozen=True, slots=True)
class _AppliedParents:
    rows: dict[int, list[dict[str, Any]]]  # row number -> ``parsed.parents`` once added
    versions: Mapping[uuid.UUID, int]
    counts: dict[str, int]


def _apply_parents(
    session: Session,
    ctx: UserContext,
    rows: Sequence[RowResult],
    applied: Mapping[int, tuple[uuid.UUID, bool, int]],
) -> _AppliedParents:
    """FR-IMP-043: the parents of every added row, in one step through students.service. The row
    keeps which parent it added, linked or found (ids and flags, no names), for undoing it."""
    items: list[students.ParentItem] = []
    owners: list[tuple[int, bool]] = []
    for row in rows:
        for plan in row.parents:
            owners.append((row.row_no, plan.phone is not None))
            items.append(
                students.ParentItem(
                    student_id=applied[row.row_no][0],
                    relationship=plan.relationship,
                    action=plan.action,
                    guardian_id=_uuid(plan.guardian_id),
                    key=plan.key,
                    full_name=plan.name,
                    phone=plan.phone,
                    address=plan.address,
                    is_primary=plan.primary,
                )
            )
    if not items:
        return _AppliedParents({}, {}, {})
    added = students.add_import_parents(session, ctx, items)
    out: dict[int, list[dict[str, Any]]] = {}
    for item, (row_no, has_phone), done in zip(items, owners, added.outcomes, strict=True):
        out.setdefault(row_no, []).append(
            {
                "relationship": done.relationship,
                "has_phone": has_phone,
                "action": item.action,
                "primary": done.is_primary,
                "guardian_id": str(done.guardian_id),
                "filled": list(done.filled),
                "version": done.version,
            }
        )
    counts = {
        "parents_created": sum(1 for o in added.outcomes if o.created),
        "parents_linked": sum(1 for o in added.outcomes if o.linked and not o.created),
        "parents_completed": sum(1 for o in added.outcomes if o.filled),
    }
    return _AppliedParents(out, added.student_versions, counts)


def _parent_outcomes(rows: Iterable[ImportRow]) -> list[students.ParentOutcome]:
    """What the batch did for parents, as its rows recorded it."""
    return [
        students.ParentOutcome(
            student_id=row.student_id,
            guardian_id=uuid.UUID(p["guardian_id"]),
            relationship=p["relationship"],
            created=p["action"] == "new",
            linked=p["action"] in ("new", "share"),
            filled=tuple(p.get("filled") or ()),
            is_primary=bool(p.get("primary")),
            version=p.get("version"),
        )
        for row in rows
        if row.student_id is not None
        for p in (row.parsed or {}).get("parents") or ()
        if p.get("guardian_id")
    ]


def _refuse_if_parents_found_later(
    session: Session, batch: ImportBatch, outcomes: Sequence[students.ParentOutcome]
) -> None:
    """FR-IMP-051: a later import that still stands found a parent (or a link) this batch added
    and shows it as already there; undoing this one would take it away from under that one."""
    people = {o.guardian_id for o in outcomes if o.created or o.filled}
    links = {(o.student_id, o.guardian_id) for o in outcomes if o.linked}
    for row in repo.later_rows_naming_guardians(session, batch, people | {g for _, g in links}):
        for p in (row.parsed or {}).get("parents") or ():
            guardian_id = _uuid(p.get("guardian_id"))
            if guardian_id in people or (row.student_id, guardian_id) in links:
                raise Conflict(
                    "A later import uses the parents this one added, so this one cannot be "
                    "reverted. Revert the later import first, or correct the records instead.",
                    code="import_has_dependents",
                )


class _RowRefused(Exception):
    def __init__(self, error: dict[str, str]) -> None:
        super().__init__(error["code"])
        self.error = error


def _commit(
    session: Session,
    ctx: UserContext,
    batch: ImportBatch,
    sheet: Sheet,
    *,
    membership_id: uuid.UUID,
    job_id: uuid.UUID | None,
    skip_error_rows: bool,
) -> dict[str, int]:
    cfg = import_config()
    specs = _specs(session)
    result = validate_sheet(
        sheet, batch.mapping, _validation_context(session, ctx, batch, sheet, COMMIT)
    )
    valid_rows = [r for r in result.rows if r.status == "valid"]
    if not valid_rows:
        raise _CommitAborted("nothing_to_commit", result)
    if result.error_rows and not skip_error_rows:
        raise _CommitAborted("revalidation_errors", result)
    applied: dict[int, tuple[uuid.UUID, bool, int]] = {}
    for row in valid_rows:
        try:
            applied[row.row_no] = _apply_row(session, ctx, batch, row)
        except _RowRefused as exc:
            row.errors.append(exc.error)
            row.status = "error"
            raise _CommitAborted("commit_row_failed", result) from exc
    try:
        parents = _apply_parents(session, ctx, valid_rows, applied)
    except DomainError as exc:  # somebody changed a parent since the rows were checked
        raise _CommitAborted("revalidation_errors", result) from exc
    rows: list[dict[str, Any]] = []
    for r in result.rows:
        values = _row_values(r, specs)
        if r.row_no in applied:
            student_id, created, version = applied[r.row_no]
            if r.row_no in parents.rows:
                values["parsed"]["parents"] = parents.rows[r.row_no]
                version = parents.versions.get(student_id, version)
            values.update(
                status="committed",
                student_id=student_id,
                created_student=created,
                student_version=version,
            )
        else:
            values["status"] = "skipped"
        rows.append(values)
    repo.replace_rows(session, batch.tenant_id, batch.id, rows)
    created_count = sum(1 for _, c, _ in applied.values() if c)
    student_ids = {sid for sid, _, _ in applied.values()}
    stats = {
        **result.stats,
        "committed": len(applied),
        "skipped": len(result.rows) - len(applied),
        "created": created_count,
        "updated": len(applied) - created_count,
    }
    now = repo.now(session)
    updated = repo.update_batch(
        session,
        batch.id,
        status="committed",
        stats=stats,
        row_count=len(result.rows),
        error_count=result.error_rows,
        error_code=None,
        committed_at=now,
        committed_by=ctx.user_id,
        revert_deadline=now + dt.timedelta(hours=cfg.revert_window_hours),
    )
    assert updated is not None  # noqa: S101 - locked by the caller
    _audit(
        session,
        "import.committed",
        batch.id,
        {
            "source": batch.source,
            "rows": len(applied),
            "students_created": created_count,
            "students_updated": len(applied) - created_count,
            "rows_skipped": len(result.rows) - len(applied),
            **parents.counts,
        },
    )
    ops.enqueue_event(
        session, COMMITTED_EVENT, {"batch_id": batch.id, "student_ids_count": len(student_ids)}
    )
    notifications.notify(
        session,
        tenant_id=batch.tenant_id,
        recipients=[membership_id],
        template_key="import.committed",
        params={"import_id": str(batch.id), "rows": len(applied)},
        resource_id=batch.id,
        dedupe_key=f"import.committed:{batch.id}",
    )
    if job_id is not None:
        ops.finish_job(session, job_id, {"rows": len(applied), "created": created_count})
    return stats


def _store_aborted(
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    batch_id: uuid.UUID,
    job_id: uuid.UUID | None,
    aborted: _CommitAborted,
) -> None:
    with tenant_session(tenant_id, user_id) as s:
        batch = repo.get_batch(s, batch_id, lock=True)
        if batch is None or batch.status != "committing":
            return
        for row in aborted.result.rows:
            row.status = "error" if row.errors else "valid"
        stats = dict(aborted.result.stats)
        stats["valid"] = sum(1 for r in aborted.result.rows if r.status == "valid")
        stats["errors"] = sum(1 for r in aborted.result.rows if r.status == "error")
        fixed = ValidationResult(aborted.result.rows, stats)
        batch = _store_validation(s, batch, fixed, _specs(s))
        repo.update_batch(s, batch.id, error_code=aborted.code)
        if job_id is not None:
            ops.fail_job(s, job_id, aborted.code)
    log.warning(
        "imports.commit.aborted",
        resource_type="import_batch",
        resource_id=batch_id,
        error_code=aborted.code,
    )


def run_commit(  # noqa: PLR0911 - one outcome code per exit path
    tenant_id: uuid.UUID,
    batch_id: uuid.UUID,
    *,
    job_id: uuid.UUID | None,
    user_id: uuid.UUID,
    membership_id: uuid.UUID,
    skip_error_rows: bool = False,
) -> str:
    """Worker: re-read, re-validate and commit the batch in ONE transaction (FR-IMP-004).

    Any failure rolls everything back; the batch returns to ``validated`` with the reason
    (``error_code``) and, when a row was refused, that row's error.
    """
    with tenant_session(tenant_id, user_id) as s:
        batch = repo.get_batch(s, batch_id)
        if batch is None or batch.status != "committing":
            return "skipped"
    ctx = member_context(tenant_id, user_id, membership_id)
    if not ctx.has(COMMIT):
        _fail(tenant_id, user_id, batch_id, job_id, "permission_revoked", status="validated")
        return "failed"
    try:
        sheet = _load_sheet(tenant_id, user_id, batch_id)
        with tenant_session(tenant_id, user_id) as s:
            batch = repo.get_batch(s, batch_id, lock=True)
            if batch is None or batch.status != "committing":
                return "skipped"
            # FR-DDA-301: one audit event per student, appended at the end, so the rest of
            # the school can save while thousands of rows are added.
            with audit.deferred(s):
                stats = _commit(
                    s,
                    ctx,
                    batch,
                    sheet,
                    membership_id=membership_id,
                    job_id=job_id,
                    skip_error_rows=skip_error_rows,
                )
    except SheetError as exc:
        _fail(tenant_id, user_id, batch_id, job_id, exc.code, status="validated")
        return "failed"
    except _CommitAborted as aborted:
        _store_aborted(tenant_id, user_id, batch_id, job_id, aborted)
        return "aborted"
    except Exception as exc:
        log.error(
            "imports.commit.failed",
            resource_type="import_batch",
            resource_id=batch_id,
            error_type=type(exc).__name__,
        )
        _fail(tenant_id, user_id, batch_id, job_id, "commit_failed", status="validated")
        return "failed"
    log.info(
        "imports.commit.done",
        resource_type="import_batch",
        resource_id=batch_id,
        count=stats["committed"],
    )
    return "committed"


# --- revert ---------------------------------------------------------------------------------------


def _notify_reverted(session: Session, ctx: UserContext, batch: ImportBatch, rows: int) -> None:
    """Tell the person who uploaded the file that someone else undid it (FR-NOT-001). No
    notice when they reverted it themselves, or when they are no longer an active member."""
    if batch.created_by == ctx.user_id:
        return
    try:
        importer = identity.get_user(session, batch.created_by)
    except NotFound:
        return
    if importer.status != "active":
        return
    notifications.notify(
        session,
        tenant_id=batch.tenant_id,
        recipients=[importer.membership_id],
        template_key="import.reverted",
        params={"import_id": str(batch.id), "rows": rows},
        resource_id=batch.id,
        dedupe_key=f"import.reverted:{batch.id}",
    )


def _refuse_if_confirmed_later(session: Session, batch: ImportBatch) -> None:
    """YS-02: a later live import from the same source that names a field this batch recorded
    for the same student found the value already there (identical: ``record_value`` kept it) and
    shows it as added. Withdrawing it would undo that import too: 409 ``import_has_dependents``
    until the later import is reverted. A different later value would have superseded the
    batch's value, which :func:`students.plan_import_revert` already refuses.

    The same for a register photo row confirmed since (A2-3): an identity value the register
    already held is kept and the row points at it (FR-IMP-023), so withdrawing it would take
    the value away from a page a person checked."""
    current = students.import_batch_current_values(session, batch.id)
    if not current:
        return
    if extraction.confirmed_rows_use(session, {sid for sid, _ in current}, current.values()):
        raise Conflict(
            "A register photo checked since uses values of this import, so it cannot be "
            "reverted. Correct the records instead.",
            code="import_has_dependents",
        )
    for row in repo.later_live_rows(session, batch, {sid for sid, _ in current}):
        parsed = row.parsed or {}
        values = parsed.get("values") or {}
        keys = {k for k, v in values.items() if v not in (None, "")}
        keys |= set(parsed.get("sensitive") or [])
        if any((row.student_id, key) in current for key in keys):
            raise Conflict(
                "A later import added the same values, so this one cannot be reverted. "
                "Revert the later import first, or correct the records instead.",
                code="import_has_dependents",
            )


@dataclass(frozen=True, slots=True)
class _RevertPlan:
    rows: int
    created: Mapping[uuid.UUID, int | None]
    records: students.ImportRevertPlan
    parents: students.ParentsRevertPlan
    has_parents: bool


def _plan_revert(session: Session, batch: ImportBatch) -> _RevertPlan:
    """Every check an undo can make before it changes anything; the refusals (409) of
    :func:`revert`. Locks the students and parents for the transaction."""
    rows = repo.committed_rows(session, batch.id)
    created = {r.student_id: r.student_version for r in rows if r.created_student and r.student_id}
    plan = students.plan_import_revert(session, batch.id, created)
    _refuse_if_confirmed_later(session, batch)
    outcomes = _parent_outcomes(rows)
    _refuse_if_parents_found_later(session, batch, outcomes)
    return _RevertPlan(
        rows=len(rows),
        created=created,
        records=plan,
        parents=students.plan_parents_revert(session, outcomes),
        has_parents=bool(outcomes),
    )


def revert(session: Session, ctx: UserContext, batch_id: uuid.UUID) -> ImportOut:
    """Undo a committed batch within 24 hours (``import.commit``; FR-IMP-005, FR-IMP-055).

    Checked at once, whatever the size (:func:`_plan_revert`). At most
    ``revert_in_request_rows`` rows are then undone in this transaction and the batch comes back
    ``reverted``; a larger one comes back ``reverting`` and a worker does it
    (:func:`run_revert`), with the same checks again. Asking again while it runs changes nothing;
    once it has been running longer than any worker may, it is queued again.

    The student records are the students module's: :func:`students.plan_import_revert` refuses
    (409 ``import_has_dependents``) when anything was recorded on top of the batch (a student it
    created was changed since, one of its values was superseded, a value it replaced is a
    verified or register identity value) and when a later live import from the same source or
    a confirmed register photo row uses one of its values (YS-02, A2-3). A replaced value that
    cannot come back answers 409 ``import_restore_*`` with the reason, and nothing is undone.
    Parents the batch added, linked or completed are taken back first (FR-IMP-051): 409
    ``import_parents_in_use`` when one was changed or anything names it since.
    :func:`students.revert_import` then, in this
    transaction, withdraws its values, restores the values they replaced, refreshes the
    profiles and removes the students it created (other records pointing at them, such as
    change requests, refuse the revert). Data-quality findings about removed students are
    derived data and go with them (``ON DELETE CASCADE``). Audit: ``import.reverted`` (the
    student events are the students module's); outbox ``import.reverted``.
    """
    batch = _visible(session, ctx, batch_id, COMMIT, lock=True)
    now = repo.now(session)
    if batch.status == "reverting":
        # Asked for within the 24 hours already: a lost answer, a second click, or a lost worker.
        return (
            _queue_revert(session, ctx, batch)
            if _revert_stuck(batch, now)
            else _out(session, ctx, batch)
        )
    if batch.status != "committed":
        raise Conflict("Only an added import can be reverted.", code="import_not_committed")
    if batch.revert_deadline is None or batch.revert_deadline <= now:
        raise Conflict("Imports can be reverted only within 24 hours.", code="revert_window_closed")
    plan = _plan_revert(session, batch)
    if plan.rows > import_config().revert_in_request_rows:
        return _queue_revert(session, ctx, batch)
    return _out(session, ctx, _revert(session, ctx, batch, plan))


def _queue_revert(session: Session, ctx: UserContext, batch: ImportBatch) -> ImportOut:
    job = _start_job(session, ctx, REVERT_TASK, batch.id)
    updated = repo.update_batch(
        session, batch.id, status="reverting", job_id=job.id, error_code=None
    )
    if updated is None:  # pragma: no cover - locked by the caller
        raise _not_found()
    _audit(session, "import.revert_requested", batch.id, {"rows": batch.row_count})
    ops.enqueue_event(
        session,
        REVERT_EVENT,
        {
            "batch_id": batch.id,
            "job_id": job.id,
            "user_id": ctx.user_id,
            "membership_id": ctx.membership_id,
        },
    )
    return _out(session, ctx, updated)


def _revert(
    session: Session, ctx: UserContext, batch: ImportBatch, plan: _RevertPlan
) -> ImportBatch:
    """Undo what :func:`_plan_revert` checked, in the caller's transaction."""
    with _db_errors():
        if batch.status != "reverting":
            repo.update_batch(session, batch.id, status="reverting")
        parents_removed = students.revert_import_parents(
            session, batch.id, plan.parents, removed_students=plan.created
        )
        result = students.revert_import(session, ctx, plan.records)
    repo.mark_rows_reverted(session, batch.id)
    updated = repo.update_batch(
        session,
        batch.id,
        status="reverted",
        reverted_at=repo.now(session),
        reverted_by=ctx.user_id,
        error_code=None,
    )
    assert updated is not None  # noqa: S101 - locked above
    _audit(
        session,
        "import.reverted",
        batch.id,
        {
            "students_removed": result.students_removed,
            "values_withdrawn": result.values_withdrawn,
            "values_restored": result.values_restored,
            **({"parents_removed": parents_removed} if plan.has_parents else {}),
        },
    )
    ops.enqueue_event(session, REVERTED_EVENT, {"batch_id": batch.id})
    _notify_reverted(session, ctx, batch, plan.rows)
    log.info(
        "imports.reverted",
        resource_type="import_batch",
        resource_id=batch.id,
        count=result.students_removed,
    )
    return updated


def _notify_undo(
    session: Session,
    batch: ImportBatch,
    membership_id: uuid.UUID,
    job_id: uuid.UUID | None,
    *,
    rows: int | None,
) -> None:
    """Tell the person who asked how a background undo ended (``rows`` None: refused)."""
    if rows is None:
        notifications.notify(
            session,
            tenant_id=batch.tenant_id,
            recipients=[membership_id],
            template_key="import.undo_refused",
            params={"import_id": str(batch.id)},
            resource_id=batch.id,
            dedupe_key=f"import.undo:{batch.id}:{job_id}",
        )
        return
    notifications.notify(
        session,
        tenant_id=batch.tenant_id,
        recipients=[membership_id],
        template_key="import.undo_finished",
        params={"import_id": str(batch.id), "rows": rows},
        resource_id=batch.id,
        dedupe_key=f"import.undo:{batch.id}:{job_id}",
    )


def _revert_refused(
    tenant_id: uuid.UUID,
    batch_id: uuid.UUID,
    code: str,
    *,
    job_id: uuid.UUID | None,
    user_id: uuid.UUID,
    membership_id: uuid.UUID,
) -> str:
    """Nothing was undone: the batch is added as before and shows why. Only while this undo still
    waits for an answer, never over a run that finished meanwhile."""
    with tenant_session(tenant_id, user_id) as s:
        batch = repo.get_batch(s, batch_id, lock=True)
        if batch is None or batch.status != "reverting":
            return "skipped"
        repo.update_batch(s, batch_id, status="committed", error_code=code)
        if job_id is not None:
            ops.fail_job(s, job_id, code)
        _notify_undo(s, batch, membership_id, job_id, rows=None)
    log.warning(
        "imports.revert.refused",
        resource_type="import_batch",
        resource_id=batch_id,
        error_code=code,
    )
    return "refused"


def run_revert(
    tenant_id: uuid.UUID,
    batch_id: uuid.UUID,
    *,
    job_id: uuid.UUID | None,
    user_id: uuid.UUID,
    membership_id: uuid.UUID,
) -> str:
    """Worker: undo a large batch in ONE transaction (FR-IMP-055), for the member who asked, with
    their permissions now. Everything is checked again: records may have changed since the
    request. A refusal or a failure rolls everything back and the batch is ``committed`` again
    with the reason (``error_code``). Safe to run twice: the batch's status decides."""

    def refuse(code: str) -> str:
        return _revert_refused(
            tenant_id, batch_id, code, job_id=job_id, user_id=user_id, membership_id=membership_id
        )

    ctx = member_context(tenant_id, user_id, membership_id)
    if not ctx.has(COMMIT):
        return refuse("permission_revoked")
    try:
        with tenant_session(tenant_id, user_id) as s:
            batch = repo.get_batch(s, batch_id, lock=True)
            if batch is None or batch.status != "reverting":
                return "skipped"
            _visible(s, ctx, batch_id, COMMIT)
            plan = _plan_revert(s, batch)
            with audit.deferred(s):  # FR-DDA-301, as in run_commit
                _revert(s, ctx, batch, plan)
                _notify_undo(s, batch, membership_id, job_id, rows=plan.rows)
                if job_id is not None:
                    ops.finish_job(s, job_id, {"rows": plan.rows})
    except NotFound:
        return refuse("permission_revoked")
    except DomainError as exc:
        return refuse(exc.code)
    except Exception as exc:
        log.error(
            "imports.revert.failed",
            resource_type="import_batch",
            resource_id=batch_id,
            error_type=type(exc).__name__,
        )
        return refuse("revert_failed")
    return "reverted"


# --- retention (FR-IMP-007) -----------------------------------------------------------------------


RAW_FILE_RETENTION_CATEGORY: Final = "import_raw_files"


def raw_file_retention_days(session: Session) -> int:
    """How long this school keeps raw import files after commit: its retention setting
    (FR-ADM-002, ``/admin/retention``) or the default (docs/05 §13: 90 days)."""
    return retention.days(
        session, RAW_FILE_RETENTION_CATEGORY, default=import_config().raw_file_retention_days
    )


def _retention_guard(session: Session, document_id: uuid.UUID) -> str | None:
    """documents.DELETE_GUARDS: keep an import's raw file while a job uses it, and for the
    retention period after commit (docs/05 §13: 90 days unless the school set a shorter one)."""
    batches = repo.batches_for_document(session, document_id)
    if not batches:
        return None
    now = repo.now(session)
    keep = dt.timedelta(days=raw_file_retention_days(session))
    for batch in batches:
        if batch.status in repo.LIVE_STATUSES:
            return "import_in_progress"
        if (
            batch.status == "committed"
            and batch.committed_at is not None
            and (batch.committed_at + keep > now)
        ):
            return "import_file_retained"
    return None


if _retention_guard not in documents.DELETE_GUARDS:
    documents.DELETE_GUARDS.append(_retention_guard)

# DEK rotation re-encrypts the staged cell edits too (SEC-012; docs/05 §9).
key_rotation.register_reencryptor("import_cell_edits", cells.reencrypt_batch)


def purge_raw_files(tenant_id: uuid.UUID, *, now: dt.datetime | None = None) -> int:
    """Delete raw import files kept past the school's retention period (daily job, FR-IMP-007;
    the period is the school's setting, FR-ADM-002, else 90 days); the parsed rows stay.
    Returns the number of documents deleted."""
    moment = now or dt.datetime.now(dt.UTC)
    deleted = 0
    with tenant_session(tenant_id) as s:
        # Legal holds (ADR-0059): a hold on imports keeps every raw file.
        if holds.check(s, job="imports.purge_raw_files", record_class="imports").whole_class:
            return 0
        cutoff = moment - dt.timedelta(days=raw_file_retention_days(s))
        due = repo.batches_due_for_file_deletion(s, cutoff)
        by_document: dict[uuid.UUID, list[ImportBatch]] = {}
        for batch in due:
            if batch.document_id is not None:
                by_document.setdefault(batch.document_id, []).append(batch)
        for document_id, batches in by_document.items():
            try:
                with s.begin_nested():  # a refused delete must not abort the other documents
                    deleted_now = documents.delete_for_retention(
                        s, document_id, reason="import_raw_file"
                    )
            except Conflict:
                continue  # kept by another batch, or still evidence for a record
            if not deleted_now:
                continue  # already gone
            repo.mark_raw_file_deleted(s, [b.id for b in batches], moment)
            for batch in batches:
                # Staged edits hold values from the file (and the values before them): they go
                # with it; who edited which cell, and when, stays (FR-IMP-007, FR-IMP-008).
                erased = repo.erase_cell_edit_values(s, [batch.id])
                audit.record(
                    s,
                    action="import.raw_file_deleted",
                    resource_type="import_batch",
                    resource_id=batch.id,
                    summary={
                        "document_id": document_id,
                        "reason": "retention",
                        **({"cell_edits_erased": erased} if erased else {}),
                    },
                    actor_type="system",
                )
            deleted += 1
    if deleted:
        log.info("imports.raw_files.purged", tenant_id=tenant_id, count=deleted)
    return deleted


def export_records(session: Session) -> list[RecordTable]:
    """Worker only: the school's import batches (status, counts, column mapping, who and when)
    and mapping templates for its full data export (``app.admin``; the caller checked
    ``tenant.export_all`` and audits the export). Parsed rows and staged cell edits are not
    exported: the values an import recorded are in the student values."""
    return repo.export_record_tables(session)


__all__ = [
    "COMMIT",
    "COMMITTED_EVENT",
    "COMMIT_TASK",
    "PARSE_TASK",
    "PURGE_TASK",
    "RAW_FILE_RETENTION_CATEGORY",
    "REVERTED_EVENT",
    "REVERT_TASK",
    "RUN",
    "VALIDATE_TASK",
    "SheetFile",
    "abandon",
    "create_import",
    "create_template",
    "edit_row",
    "export_records",
    "export_sheet",
    "get_import",
    "get_sheet",
    "list_imports",
    "list_rows",
    "list_templates",
    "member_context",
    "purge_raw_files",
    "purge_tenant_data",
    "raw_file_retention_days",
    "request_commit",
    "request_validation",
    "revert",
    "run_commit",
    "run_parse",
    "run_revert",
    "run_validate",
    "set_mapping",
    "subject_report",
    "tenant_data_counts",
]


# --- offboarding purge (FR-PLT-005, ADR-0029) ------------------------------------------------
# Import batches with their rows and staged cell edits, mapping templates.
# Registered with app.tenancy at import; the offboarding job counts them as sos_app and deletes
# them as sos_purger (children before parents) inside the school's tenant_session.
_PURGE = purging.PurgeTables(
    deleted=("sis.import_batches", "sis.import_mapping_templates"),
    cascaded=("sis.import_rows", "sis.import_cell_edits"),
)


def tenant_data_counts(session: Session) -> dict[str, int]:
    """Rows of the current school in this module's tables (offboarding inventory)."""
    return _PURGE.count(session)


def purge_tenant_data(session: Session) -> dict[str, int]:
    """Delete the current school's rows of this module (offboarding only: the database allows it
    only as ``sos_purger`` for a school in ``offboarding``)."""
    return _PURGE.delete(session)


tenancy.register_data_owner(
    tenancy.TenantDataOwner(name="imports", count=tenant_data_counts, purge=purge_tenant_data)
)


def _was_reverted(session: Session, batch_id: uuid.UUID) -> bool:
    batch = repo.get_batch(session, batch_id)
    return batch is not None and batch.status == "reverted"


# A value withdrawn by a revert cannot be marked checked again (students.verify_value).
students.register_reverted_batch_check(_was_reverted)
