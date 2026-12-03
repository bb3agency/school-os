"""Holistic progress cards for Classes I-VIII (FT-05; ADR-0066; lead decision D90;
FR-HPC-001..FR-HPC-040).

**Switch (FR-HPC-031).** The school's own setting ``hpc_enabled`` (off by default); while it is
off every operation answers 404 ``module_hidden``.

**Who (FR-HPC-033).** ``hpc.setup``: the format each class follows (principal, exam
coordinator); ``hpc.record``: key in entries (class teachers: their sections; principal and
exam coordinator school-wide); ``hpc.generate``: generate a section's batch;
``hpc.approve``: the principal; ``hpc.read``: entries, batches, print views and PDFs (class
teachers: their sections). A section, batch or card outside the caller's reach is 404.

**Formats (FR-HPC-001..FR-HPC-006).** Versioned files in ``formats/`` (``verified: false``,
structure and short labels only). A class chooses a format key and gets its highest version;
changing the key is refused while entries of the old format exist for the class (409
``hpc_entries_exist``).

**Entries (FR-HPC-007..FR-HPC-016).** One value per student, term, part, domain and item: a
level on the part's scale or a short text (Aadhaar-checked). Self, peer and parent values are
keyed in by staff from paper; nobody records which classmate gave a peer view. A save is all or
nothing; each cell may carry the version read (412 ``hpc_entries_changed``); entries are frozen
while the term's batch is approved (409 ``hpc_cards_approved``).

**Cards (FR-HPC-017..FR-HPC-030).** Generating freezes every student's card (labels, values,
attendance from the register through ``academics.service.attendance_summary``) and puts the
batch back to waiting for approval; approving queues one PDF per card on the Chromium workers
(outbox ``hpc.card.render_requested``), stored as a document (purpose ``report_card``, like
FT-04). No rank, no comparison with other children.

**Purpose limit (invariant 14; FR-HPC-035).** Nothing here feeds insights, flags, the brief,
Ask or analytics (import-linter forbids those modules from importing ``app.hpc``). Logs and
audit summaries carry ids and counts only, never values or texts.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import uuid
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from sqlalchemy.orm import Session

from app.academics import service as academics
from app.audit import service as audit
from app.authz.context import UserContext
from app.authz.scope import section_visible, visible_sections
from app.core import purge as purging
from app.core.db import tenant_session
from app.core.errors import Conflict, NotFound, PreconditionFailed, ValidationFailed
from app.core.logging import get_context, get_logger
from app.core.pdf import PdfRenderer, get_renderer
from app.core.records import RecordTable
from app.core.redaction import contains_full_aadhaar
from app.core.subjects import MAX_SECTION_ROWS, ReportSection, Subject
from app.documents import service as documents
from app.hpc import formats as fmts
from app.hpc import repository as repo
from app.hpc import templates
from app.hpc.config import load_config
from app.hpc.models import HpcBatch, HpcCard, HpcEntry
from app.hpc.schemas import (
    BatchStatus,
    CardAttendance,
    CardDomain,
    CardPart,
    CardRow,
    HpcBatchDetailOut,
    HpcBatchesOut,
    HpcBatchOut,
    HpcCardContent,
    HpcCardOut,
    HpcCellOut,
    HpcClassFormatOut,
    HpcClassFormatsOut,
    HpcClassFormatWrite,
    HpcDomainOut,
    HpcDomainProgressOut,
    HpcDownloadOut,
    HpcEntriesWrite,
    HpcEntriesWriteOut,
    HpcFormatOut,
    HpcFormatsOut,
    HpcGenerateIn,
    HpcGridOut,
    HpcGridRowOut,
    HpcItemOut,
    HpcLevelOut,
    HpcPartOut,
    HpcProgressOut,
    HpcSavedCellOut,
    HpcSectionOut,
    HpcStudentOut,
    HpcTermOut,
)
from app.ops import service as ops
from app.students import service as students
from app.tenancy import service as tenancy
from app.tenancy.schemas import AcademicYearOut, SectionOut

log = get_logger(__name__)

READ: Final = "hpc.read"
RECORD: Final = "hpc.record"
SETUP: Final = "hpc.setup"
GENERATE: Final = "hpc.generate"
APPROVE: Final = "hpc.approve"
ALL_PERMISSIONS: Final = (READ, RECORD, SETUP, GENERATE, APPROVE)
MODULE: Final = "hpc"
RENDER_TASK: Final = "hpc.render_card"
RENDER_EVENT: Final = "hpc.card.render_requested"
DOCUMENT_PURPOSE: Final = "report_card"
RECORDS_CLASS: Final = "hpc_records"
_DETAIL: Final = "Some entries cannot be saved. Fix them and try again."
_FILENAME_RE: Final = re.compile(r"[^A-Za-z0-9-]+")

ops.register_outbox_route(RENDER_EVENT, RENDER_TASK)


class ModuleHidden(NotFound):
    code = "module_hidden"

    def __init__(self) -> None:
        super().__init__("Holistic progress cards are switched off for this school.")


# --- helpers -------------------------------------------------------------------------------------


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
        summary=summary,
        actor_type="system" if system else "user",
        request_id=None if system else _request_id(),
    )


def _error(field: str, code: str) -> dict[str, str]:
    return {"field": field, "code": code, "message_key": f"errors.{code}"}


def _refuse(errors: list[dict[str, str]]) -> None:
    if errors:
        raise ValidationFailed(errors[:50], detail=_DETAIL)


def enabled(session: Session) -> bool:
    """Whether the school switched holistic progress cards on (``hpc_enabled``)."""
    return tenancy.module_enabled(session, MODULE)


def _require_enabled(session: Session) -> None:
    if not enabled(session):
        raise ModuleHidden


@dataclass(frozen=True, slots=True)
class _Sec:
    section: SectionOut
    year: AcademicYearOut
    out: HpcSectionOut
    class_label: str
    # As for report cards: whole-school callers keep the students a promotion moved on
    # (FR-YEAR-004).
    whole_school: bool = False


def _sec(session: Session, section: SectionOut, *, whole_school: bool = False) -> _Sec:
    klass = tenancy.get_class(session, section.class_id)
    year = tenancy.get_academic_year(session, section.academic_year_id)
    out = HpcSectionOut(
        id=section.id,
        class_id=section.class_id,
        academic_year_id=section.academic_year_id,
        label=f"{klass.code}-{section.name}",
    )
    return _Sec(section, year, out, f"{klass.display_en} {section.name}", whole_school)


def _section(
    session: Session, ctx: UserContext, section_id: uuid.UUID, permissions: Sequence[str]
) -> _Sec:
    """The section when one of ``permissions`` reaches it (404 otherwise, not revealed)."""
    _require_enabled(session)
    try:
        section = tenancy.get_section(session, section_id)
    except NotFound:
        raise NotFound("Section not found") from None
    if not any(section_visible(ctx, p, section) for p in permissions):
        raise NotFound("Section not found")
    whole_school = any(ctx.has_school_wide(p) for p in permissions)
    return _sec(session, section, whole_school=whole_school)


def _roll_key(roll: str | None) -> tuple[int, int, str]:
    if roll is None:
        return (2, 0, "")
    digits = roll.strip()
    return (0, int(digits), digits) if digits.isdecimal() else (1, 0, digits.casefold())


def _roster(session: Session, sec: _Sec) -> list[HpcStudentOut]:
    """Students actively enrolled in the section in its year, in roll-number order (the caller
    reached the section with an HPC permission), and for whole-school callers the ones a
    promotion moved on since."""
    enrolments = students.enrolled_in_sections(
        session,
        academic_year_id=sec.section.academic_year_id,
        section_ids=[sec.section.id],
        promoted=sec.whole_school,
    )
    return _class_list(session, {e.student_id: e.roll_no for e in enrolments})


def _with_leavers(
    session: Session, sec: _Sec, roster: list[HpcStudentOut], batch: HpcBatch
) -> list[HpcStudentOut]:
    """The class list for making the cards again, with the students who have a card of this term
    here and left the school from this section since, as for report cards (FR-YEAR-009): making
    them again for one entry took the card of every child who had left away (FR-QA5-059)."""
    listed = {s.student_id for s in roster}
    gone = [c.student_id for c in repo.cards_of(session, batch.id) if c.student_id not in listed]
    rolls: dict[uuid.UUID, str | None] = {}
    for sid, rows in students.enrolment_histories(session, gone).items():
        here = [e for e in rows if e.academic_year_id == sec.year.id]
        if here and here[-1].section_id == sec.section.id:
            rolls[sid] = here[-1].roll_no
    both = [*roster, *_class_list(session, rolls)]
    return sorted(both, key=lambda s: (_roll_key(s.roll_no), (s.full_name or "").casefold()))


def _class_list(session: Session, rolls: Mapping[uuid.UUID, str | None]) -> list[HpcStudentOut]:
    values = students.canonical_values(session, list(rolls), ["full_name", "admission_no"])
    out: list[HpcStudentOut] = []
    for sid, roll_no in rolls.items():
        vals = values.get(sid, {})
        name = vals.get("full_name")
        adm = vals.get("admission_no")
        out.append(
            HpcStudentOut(
                student_id=sid,
                full_name=name.value if name else None,
                admission_no=adm.value if adm else None,
                roll_no=roll_no,
            )
        )
    return sorted(out, key=lambda s: (_roll_key(s.roll_no), (s.full_name or "").casefold()))


def _class_format(session: Session, sec: _Sec) -> fmts.HpcFormat:
    row = repo.class_format(session, sec.year.id, sec.section.class_id)
    fmt = fmts.get(row.format_key, row.format_version) if row else None
    if fmt is None:
        raise Conflict(
            "Choose the class's progress card format first (Progress cards > Setup).",
            code="no_hpc_format",
        )
    return fmt


def _term(fmt: fmts.HpcFormat, term: str) -> None:
    if term not in {t.key for t in fmt.terms}:
        _refuse([_error("term", "unknown_term")])


# --- formats and setup (FR-HPC-001..FR-HPC-006) --------------------------------------------------


def _format_out(fmt: fmts.HpcFormat) -> HpcFormatOut:
    return HpcFormatOut(
        key=fmt.key,
        version=fmt.version,
        stage=fmt.stage,
        title=fmt.title,
        classes=list(fmt.classes),
        verified=fmt.verified,
        sources=[s.title for s in fmt.sources],
        terms=[HpcTermOut(key=t.key, name=t.name) for t in fmt.terms],
        parts=[
            HpcPartOut(
                key=p.key,
                title=p.title,
                levels=[HpcLevelOut(value=lv.value, label=lv.label) for lv in fmt.levels(p)],
                domains=[
                    HpcDomainOut(
                        key=d.key,
                        title=d.title,
                        items=[
                            HpcItemOut(
                                key=i.key, label=i.label, type=i.type, max_length=i.max_length
                            )
                            for i in d.items
                        ],
                    )
                    for d in p.domains
                ],
            )
            for p in fmt.parts
        ],
    )


def formats_catalog(session: Session) -> HpcFormatsOut:
    """Every HPC format SchoolOS ships, current version, with its structure (any HPC
    permission; FR-HPC-001)."""
    _require_enabled(session)
    return HpcFormatsOut(formats=[_format_out(f) for f in fmts.catalog()])


def class_formats(session: Session, ctx: UserContext, year_id: uuid.UUID) -> HpcClassFormatsOut:
    """The format each class follows in a year, with a suggestion by class code (any HPC
    permission; FR-HPC-003). 404 for another school's year."""
    _require_enabled(session)
    try:
        year = tenancy.get_academic_year(session, year_id)
    except NotFound:
        raise NotFound("Academic year not found") from None
    chosen = {r.class_id: r for r in repo.class_formats(session, year.id)}
    out: list[HpcClassFormatOut] = []
    for klass in tenancy.list_classes(session, include_archived=False):
        row = chosen.get(klass.id)
        out.append(
            HpcClassFormatOut(
                class_id=klass.id,
                class_code=klass.code,
                class_name=klass.display_en,
                format_key=row.format_key if row else None,
                format_version=row.format_version if row else None,
                suggested_format_key=fmts.suggested_format(klass.code),
                version=row.version if row else 0,
            )
        )
    return HpcClassFormatsOut(academic_year_id=year.id, classes=out)


def set_class_format(
    session: Session,
    ctx: UserContext,
    year_id: uuid.UUID,
    class_id: uuid.UUID,
    data: HpcClassFormatWrite,
    *,
    expected_version: int | None,
) -> HpcClassFormatOut:
    """Choose the class's format for a year (``hpc.setup``; FR-HPC-003, FR-HPC-004): its
    highest version. 422 ``unknown_format``; 409 ``hpc_entries_exist`` when entries of another
    format exist for the class; 412 when ``If-Match`` (0 before the first choice) is stale.
    Audit ``hpc.format_set``."""
    _require_enabled(session)
    try:
        year = tenancy.get_academic_year(session, year_id)
        klass = tenancy.get_class(session, class_id)
    except NotFound:
        raise NotFound("Class not found") from None
    fmt = fmts.current(data.format_key)
    if fmt is None:
        _refuse([_error("format_key", "unknown_format")])
        raise AssertionError  # unreachable: _refuse raised
    row = repo.class_format(session, year.id, klass.id, lock=True)
    if expected_version is not None and expected_version != (row.version if row else 0):
        raise PreconditionFailed("The format was changed meanwhile. Reload and try again.")
    if row is not None and row.format_key != fmt.key:
        class_sections = tenancy.list_sections(session, academic_year_id=year.id, class_id=klass.id)
        enrolled = students.enrolled_in_sections(
            session, academic_year_id=year.id, section_ids=[s.id for s in class_sections]
        )
        ids = {e.student_id for e in enrolled}
        if repo.entries_of_format_exist(
            session, year.id, ids, row.format_key, section_ids=[s.id for s in class_sections]
        ):
            raise Conflict(
                "Entries were already keyed in with the class's current format. Keep it for "
                "this year.",
                code="hpc_entries_exist",
            )
    values = {"format_key": fmt.key, "format_version": fmt.version, "updated_by": ctx.user_id}
    if row is None:
        row = repo.insert_class_format(
            session,
            {
                **values,
                "academic_year_id": year.id,
                "class_id": klass.id,
                "created_by": ctx.user_id,
            },
        )
    elif (row.format_key, row.format_version) != (fmt.key, fmt.version):
        row = repo.update_class_format(session, row.id, values)
    _audit(
        session,
        "hpc.format_set",
        "class",
        klass.id,
        {"academic_year_id": year.id, "format_key": fmt.key, "format_version": fmt.version},
    )
    return HpcClassFormatOut(
        class_id=klass.id,
        class_code=klass.code,
        class_name=klass.display_en,
        format_key=row.format_key,
        format_version=row.format_version,
        suggested_format_key=fmts.suggested_format(klass.code),
        version=row.version,
    )


# --- entry grid (FR-HPC-007..FR-HPC-016) ---------------------------------------------------------


def _part_domain(
    fmt: fmts.HpcFormat, part_key: str, domain_key: str
) -> tuple[fmts.Part, fmts.Domain]:
    part = fmt.part(part_key)
    if part is None:
        _refuse([_error("part", "unknown_part")])
        raise AssertionError  # unreachable
    domain = part.domain(domain_key)
    if domain is None:
        _refuse([_error("domain", "unknown_domain")])
        raise AssertionError  # unreachable
    return part, domain


def _frozen(session: Session, sec: _Sec, term: str) -> bool:
    batch = repo.batch_for(session, sec.year.id, sec.section.id, term)
    return batch is not None and batch.status == "approved"


def entries(
    session: Session,
    ctx: UserContext,
    section_id: uuid.UUID,
    term: str,
    *,
    part_key: str,
    domain_key: str,
) -> HpcGridOut:
    """One section x one part's domain for a term: students as rows, the domain's items as
    columns (``hpc.record`` or ``hpc.read`` in scope; FR-HPC-007). 409 ``no_hpc_format``; 422
    ``unknown_term``, ``unknown_part``, ``unknown_domain``."""
    sec = _section(session, ctx, section_id, (RECORD, READ))
    fmt = _class_format(session, sec)
    _term(fmt, term)
    part, domain = _part_domain(fmt, part_key, domain_key)
    roster = _roster(session, sec)
    items = {i.key for i in domain.items}
    found: dict[uuid.UUID, list[HpcCellOut]] = {}
    for e in repo.entries_for(
        session,
        sec.year.id,
        [s.student_id for s in roster],
        term,
        part=part.key,
        domain_key=domain.key,
    ):
        if e.item_key in items:
            found.setdefault(e.student_id, []).append(
                HpcCellOut(item_key=e.item_key, level=e.level, text=e.text_value, version=e.version)
            )
    return HpcGridOut(
        section=sec.out,
        term=term,
        term_name=fmt.term_name(term),
        format_key=fmt.key,
        format_version=fmt.version,
        verified=fmt.verified,
        part=part.key,
        part_title=part.title,
        domain=domain.key,
        domain_title=domain.title,
        items=[
            HpcItemOut(key=i.key, label=i.label, type=i.type, max_length=i.max_length)
            for i in domain.items
        ],
        levels=[HpcLevelOut(value=lv.value, label=lv.label) for lv in fmt.levels(part)],
        frozen=_frozen(session, sec, term),
        students=[HpcGridRowOut(student=s, cells=found.get(s.student_id, [])) for s in roster],
    )


def _check_entries(
    data: HpcEntriesWrite,
    fmt: fmts.HpcFormat,
    part: fmts.Part,
    domain: fmts.Domain,
    roster: Collection[uuid.UUID],
) -> None:
    errors: list[dict[str, str]] = []
    if len(data.entries) > load_config().max_entries_per_save:
        errors.append(_error("entries", "too_many_entries"))
    levels = {lv.value for lv in fmt.levels(part)}
    seen: set[tuple[uuid.UUID, str]] = set()
    for i, e in enumerate(data.entries):
        field = f"entries.{i}"
        key = (e.student_id, e.item_key)
        if key in seen:
            errors.append(_error(field, "duplicate_entry"))
        seen.add(key)
        if e.student_id not in roster:
            errors.append(_error(f"{field}.student_id", "not_in_section"))
        item = domain.item(e.item_key)
        if item is None:
            errors.append(_error(f"{field}.item_key", "unknown_item"))
            continue
        if item.type == "level":
            if e.text:
                errors.append(_error(f"{field}.text", "level_item"))
            if e.level is not None and e.level not in levels:
                errors.append(_error(f"{field}.level", "level_out_of_scale"))
        else:
            if e.level is not None:
                errors.append(_error(f"{field}.level", "text_item"))
            text = e.text or ""
            if item.max_length is not None and len(text) > item.max_length:
                errors.append(_error(f"{field}.text", "text_too_long"))
            if text and contains_full_aadhaar(text):
                errors.append(_error(f"{field}.text", "aadhaar_full_number_rejected"))
    _refuse(errors)


def save_entries(
    session: Session, ctx: UserContext, section_id: uuid.UUID, data: HpcEntriesWrite
) -> HpcEntriesWriteOut:
    """Save cells of one section x one domain, all or nothing (``hpc.record`` in scope;
    FR-HPC-008..FR-HPC-014). An empty cell (no level, no text) clears it. 422
    ``not_in_section``, ``unknown_item``, ``level_out_of_scale``, ``text_too_long``,
    ``aadhaar_full_number_rejected``, ``duplicate_entry``...; 412 ``hpc_entries_changed`` when an
    ``expected_version`` is stale; 409 ``hpc_cards_approved`` while the term's batch is
    approved. Audit ``hpc.entries_saved`` (counts only, never values or texts)."""
    sec = _section(session, ctx, section_id, (RECORD,))
    fmt = _class_format(session, sec)
    _term(fmt, data.term)
    part, domain = _part_domain(fmt, data.part, data.domain)
    batch = repo.batch_for(session, sec.year.id, sec.section.id, data.term, lock=True)
    if batch is not None and batch.status == "approved":
        raise Conflict(
            "These progress cards are approved. Generate them again before changing entries.",
            code="hpc_cards_approved",
        )
    roster = {s.student_id for s in _roster(session, sec)}
    _check_entries(data, fmt, part, domain, roster)
    existing: dict[tuple[uuid.UUID, str], HpcEntry] = {
        (e.student_id, e.item_key): e
        for e in repo.entries_for(
            session,
            sec.year.id,
            {e.student_id for e in data.entries},
            data.term,
            part=part.key,
            domain_key=domain.key,
            lock=True,
        )
    }
    for e in data.entries:
        if e.expected_version is None:
            continue
        row = existing.get((e.student_id, e.item_key))
        if (row.version if row else 0) != e.expected_version:
            raise PreconditionFailed(
                "Someone changed these entries meanwhile. Reload and try again.",
                code="hpc_entries_changed",
            )
    saved = removed = unchanged = 0
    cells: list[HpcSavedCellOut] = []
    for e in data.entries:
        row = existing.get((e.student_id, e.item_key))
        level = e.level
        text = (e.text or None) if level is None else None
        if level is None and text is None:
            if row is None:
                unchanged += 1
            else:
                repo.delete_entry(session, row.id)
                removed += 1
            cells.append(HpcSavedCellOut(student_id=e.student_id, item_key=e.item_key, version=0))
            continue
        if row is None:
            row = repo.insert_entry(
                session,
                {
                    "academic_year_id": sec.year.id,
                    "student_id": e.student_id,
                    "section_id": sec.section.id,
                    "term": data.term,
                    "format_key": fmt.key,
                    "format_version": fmt.version,
                    "part": part.key,
                    "domain_key": domain.key,
                    "item_key": e.item_key,
                    "level": level,
                    "text_value": text,
                    "recorded_by": ctx.user_id,
                },
            )
            saved += 1
        elif (row.level, row.text_value) == (level, text):
            unchanged += 1
        else:
            row = repo.update_entry(
                session,
                row.id,
                {
                    "level": level,
                    "text_value": text,
                    "section_id": sec.section.id,
                    "format_key": fmt.key,
                    "format_version": fmt.version,
                    "recorded_by": ctx.user_id,
                },
            )
            saved += 1
        cells.append(
            HpcSavedCellOut(student_id=e.student_id, item_key=e.item_key, version=row.version)
        )
    _audit(
        session,
        "hpc.entries_saved",
        "section",
        sec.section.id,
        {
            "term": data.term,
            "part": part.key,
            "domain": domain.key,
            "saved": saved,
            "removed": removed,
            "unchanged": unchanged,
        },
    )
    return HpcEntriesWriteOut(saved=saved, removed=removed, unchanged=unchanged, cells=cells)


def progress(
    session: Session, ctx: UserContext, section_id: uuid.UUID, term: str
) -> HpcProgressOut:
    """How much of a section's term is keyed in, per part and domain (counts only; any HPC
    permission in scope; FR-HPC-015). Without a format the list is empty."""
    sec = _section(session, ctx, section_id, (RECORD, READ, GENERATE, APPROVE))
    row = repo.class_format(session, sec.year.id, sec.section.class_id)
    fmt = fmts.get(row.format_key, row.format_version) if row else None
    roster = _roster(session, sec)
    batch = repo.batch_for(session, sec.year.id, sec.section.id, term)
    domains: list[HpcDomainProgressOut] = []
    if fmt is not None:
        _term(fmt, term)
        filled: dict[tuple[str, str], int] = {}
        for e in repo.entries_for(session, sec.year.id, [s.student_id for s in roster], term):
            filled[(e.part, e.domain_key)] = filled.get((e.part, e.domain_key), 0) + 1
        for part in fmt.parts:
            for d in part.domains:
                domains.append(
                    HpcDomainProgressOut(
                        part=part.key,
                        domain=d.key,
                        title=d.title,
                        cells=len(roster) * len(d.items),
                        filled=min(filled.get((part.key, d.key), 0), len(roster) * len(d.items)),
                    )
                )
    return HpcProgressOut(
        section=sec.out,
        term=term,
        format_key=fmt.key if fmt else None,
        students=len(roster),
        domains=domains,
        batch_id=batch.id if batch else None,
        batch_status=_status(batch) if batch else None,
    )


# --- content (FR-HPC-017..FR-HPC-020) ------------------------------------------------------------


def _letterhead(session: Session) -> dict[str, str]:
    tenant = tenancy.get_tenant(session)
    head = tenant.settings.certificate_letterhead
    return {
        "name": tenant.name,
        "address": head.address_en or "",
        "affiliation": head.affiliation or "",
    }


def _attendance(
    session: Session, ids: Sequence[uuid.UUID], year: AcademicYearOut, until: dt.date
) -> dict[uuid.UUID, CardAttendance]:
    statuses = set(load_config().attended_statuses)
    summaries = academics.attendance_summary(session, ids, year.id, until=until)
    out: dict[uuid.UUID, CardAttendance] = {}
    for sid, s in summaries.items():
        if not s.marked:
            continue  # FR-HPC-020: no marks prints "Attendance: not recorded", never "0 of N"
        out[sid] = CardAttendance(
            present=s.days_present(statuses),
            working_days=s.working_days,
            until=min(s.last_day, until),
        )
    return out


def _build(
    session: Session,
    sec: _Sec,
    fmt: fmts.HpcFormat,
    term: str,
    roster: Sequence[HpcStudentOut],
    *,
    until: dt.date,
    generation: int,
) -> dict[uuid.UUID, HpcCardContent]:
    ids = [s.student_id for s in roster]
    values: dict[tuple[uuid.UUID, str, str, str], HpcEntry] = {
        (e.student_id, e.part, e.domain_key, e.item_key): e
        for e in repo.entries_for(session, sec.year.id, ids, term)
    }
    attendance = _attendance(session, ids, sec.year, until)
    head = _letterhead(session)
    today = academics.today_ist()
    out: dict[uuid.UUID, HpcCardContent] = {}
    for s in roster:
        parts: list[CardPart] = []
        for part in fmt.parts:
            domains: list[CardDomain] = []
            for d in part.domains:
                rows: list[CardRow] = []
                for item in d.items:
                    e = values.get((s.student_id, part.key, d.key, item.key))
                    if item.type == "level":
                        level = e.level if e is not None else None
                        rows.append(
                            CardRow(
                                label=item.label,
                                kind="level",
                                level=level,
                                value=fmt.level_label(part, level) if level is not None else None,
                            )
                        )
                    else:
                        rows.append(
                            CardRow(
                                label=item.label,
                                kind="text",
                                value=e.text_value if e is not None else None,
                            )
                        )
                domains.append(CardDomain(title=d.title, rows=rows))
            parts.append(
                CardPart(
                    key=part.key,
                    title=part.title,
                    scale=[HpcLevelOut(value=lv.value, label=lv.label) for lv in fmt.levels(part)],
                    domains=domains,
                )
            )
        out[s.student_id] = HpcCardContent(
            school_name=head["name"],
            school_address=head["address"],
            school_affiliation=head["affiliation"],
            title="Holistic progress card",
            stage=fmt.stage,
            format_key=fmt.key,
            format_version=fmt.version,
            verified=fmt.verified,
            term=term,
            term_name=fmt.term_name(term),
            year_label=sec.year.label,
            class_label=sec.class_label,
            student_name=s.full_name or "—",
            admission_no=s.admission_no or "—",
            roll_no=s.roll_no or "—",
            attendance=attendance.get(s.student_id),
            parts=parts,
            generated_on=today,
            generation=generation,
        )
    return out


def _content_json(content: HpcCardContent) -> tuple[dict[str, Any], bytes]:
    data = content.model_dump(mode="json")
    digest = hashlib.sha256(
        json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    ).digest()
    return data, digest


# --- batches (FR-HPC-021..FR-HPC-030) ------------------------------------------------------------


def _status(batch: HpcBatch) -> BatchStatus:
    return "approved" if batch.status == "approved" else "pending_approval"


def _batch_out(session: Session, batch: HpcBatch, cards: Sequence[HpcCard]) -> HpcBatchOut:
    sec = _sec(session, tenancy.get_section(session, batch.section_id))
    fmt = fmts.get(batch.format_key, batch.format_version)
    current = [c for c in cards if c.generation == batch.generation]
    return HpcBatchOut(
        id=batch.id,
        academic_year_id=batch.academic_year_id,
        section=sec.out,
        term=batch.term,
        term_name=fmt.term_name(batch.term) if fmt else batch.term,
        format_key=batch.format_key,
        format_version=batch.format_version,
        status=_status(batch),
        generation=batch.generation,
        generated_at=batch.generated_at,
        approved_at=batch.approved_at,
        cards=len(current),
        pdfs_ready=sum(
            1 for c in current if c.pdf_status == "ready" and c.pdf_generation == c.generation
        ),
        version=batch.version,
    )


def _student_of(card: HpcCard) -> HpcStudentOut:
    content = HpcCardContent.model_validate(card.content)
    return HpcStudentOut(
        student_id=card.student_id,
        full_name=content.student_name,
        admission_no=content.admission_no,
        roll_no=None if content.roll_no == "—" else content.roll_no,
    )


def _card_out(card: HpcCard) -> HpcCardOut:
    status = card.pdf_status if card.pdf_status in ("none", "queued", "ready", "failed") else "none"
    return HpcCardOut(
        id=card.id,
        student=_student_of(card),
        generation=card.generation,
        pdf_status=status,
        pdf_generation=card.pdf_generation,
        has_pdf=card.document_id is not None,
        version=card.version,
    )


def _detail(session: Session, batch: HpcBatch) -> HpcBatchDetailOut:
    cards = repo.cards_of(session, batch.id)
    base = _batch_out(session, batch, cards)
    items = sorted(
        (_card_out(c) for c in cards if c.generation == batch.generation),
        key=lambda c: (_roll_key(c.student.roll_no), (c.student.full_name or "").casefold()),
    )
    return HpcBatchDetailOut(
        **base.model_dump(), items=items, outdated=_outdated(session, batch, cards)
    )


def _entered(content: HpcCardContent) -> list[tuple[str, str, str, str]]:
    """Every filled row of a card: what is entered for the child, not the attendance of the day."""
    return [
        (part.key, domain.title, row.label, row.value)
        for part in content.parts
        for domain in part.domains
        for row in domain.rows
        if row.value
    ]


def _outdated(session: Session, batch: HpcBatch, cards: Sequence[HpcCard]) -> bool:
    """Whether an entry changed since the cards that wait for approval were frozen (FR-QA5-059).
    The grid stays open until the approval, which freezes it: what was entered in between would
    be missing on the card for good. An approved batch cannot be older than its entries."""
    fmt = fmts.get(batch.format_key, batch.format_version)
    current = [c for c in cards if c.generation == batch.generation]
    if batch.status == "approved" or fmt is None or not current:
        return False
    sec = _sec(session, tenancy.get_section(session, batch.section_id))
    now = _build(
        session,
        sec,
        fmt,
        batch.term,
        [_student_of(c) for c in current],
        until=min(academics.today_ist(), sec.year.ends_on),
        generation=batch.generation,
    )
    return any(
        _entered(now[c.student_id]) != _entered(HpcCardContent.model_validate(c.content))
        for c in current
    )


def generate(
    session: Session, ctx: UserContext, section_id: uuid.UUID, data: HpcGenerateIn
) -> HpcBatchDetailOut:
    """Generate (or regenerate) a section's cards for a term (``hpc.generate``;
    FR-HPC-017..FR-HPC-021). 409 ``no_hpc_format``; 422 ``unknown_term``,
    ``too_many_students``, ``no_students``, ``attendance_until_out_of_year``. Every student's
    card is frozen from the current entries and attendance; the batch waits for the principal's
    approval (a regeneration puts an approved batch back). Audit ``hpc.generated``."""
    sec = _section(session, ctx, section_id, (GENERATE,))
    fmt = _class_format(session, sec)
    _term(fmt, data.term)
    roster = _roster(session, sec)
    batch = repo.batch_for(session, sec.year.id, sec.section.id, data.term, lock=True)
    if batch is not None:
        roster = _with_leavers(session, sec, roster, batch)
    if len(roster) > load_config().max_students_per_batch:
        _refuse([_error("section_id", "too_many_students")])
    if not roster:
        _refuse([_error("section_id", "no_students")])
    until = data.attendance_until or academics.today_ist()
    if not sec.year.starts_on <= until <= sec.year.ends_on:
        until = min(max(until, sec.year.starts_on), sec.year.ends_on)
        if data.attendance_until is not None:
            _refuse([_error("attendance_until", "attendance_until_out_of_year")])
    if batch is None:
        batch = repo.insert_batch(
            session,
            {
                "academic_year_id": sec.year.id,
                "section_id": sec.section.id,
                "term": data.term,
                "format_key": fmt.key,
                "format_version": fmt.version,
                "generated_by": ctx.user_id,
            },
        )
    else:
        batch = repo.update_batch(
            session,
            batch.id,
            {
                "format_key": fmt.key,
                "format_version": fmt.version,
                "status": "pending_approval",
                "generation": batch.generation + 1,
                "generated_by": ctx.user_id,
                "generated_at": dt.datetime.now(dt.UTC),
                "approved_by": None,
                "approved_at": None,
            },
        )
    contents = _build(
        session, sec, fmt, data.term, roster, until=until, generation=batch.generation
    )
    existing = {c.student_id: c for c in repo.cards_of(session, batch.id, lock=True)}
    for sid, content in contents.items():
        payload, digest = _content_json(content)
        values = {
            "generation": batch.generation,
            "content": payload,
            "content_sha256": digest,
            "pdf_status": "none",
            "pdf_error": None,
        }
        card = existing.get(sid)
        if card is None:
            repo.insert_card(session, {**values, "batch_id": batch.id, "student_id": sid})
        else:
            repo.update_card(session, card.id, values)
    _audit(
        session,
        "hpc.generated",
        "hpc_batch",
        batch.id,
        {
            "section_id": sec.section.id,
            "term": data.term,
            "generation": batch.generation,
            "cards": len(contents),
            "format_key": fmt.key,
            "format_version": fmt.version,
        },
    )
    log.info("hpc.cards_generated", resource_id=batch.id, count=len(contents))
    return _detail(session, batch)


def _batch(
    session: Session,
    ctx: UserContext,
    batch_id: uuid.UUID,
    permissions: Sequence[str],
    *,
    lock: bool = False,
) -> HpcBatch:
    _require_enabled(session)
    batch = repo.get_batch(session, batch_id, lock=lock)
    if batch is None:
        raise NotFound("Progress cards not found")
    try:
        section = tenancy.get_section(session, batch.section_id)
    except NotFound:
        raise NotFound("Progress cards not found") from None
    if not any(section_visible(ctx, p, section) for p in permissions):
        raise NotFound("Progress cards not found")
    return batch


def list_batches(
    session: Session, ctx: UserContext, academic_year_id: uuid.UUID | None
) -> HpcBatchesOut:
    """Batches of a year (default: the current one) in the sections the caller reaches (any
    HPC permission; FR-HPC-028)."""
    _require_enabled(session)
    year_id = academic_year_id
    if year_id is None:
        current = tenancy.get_current_academic_year(session)
        if current is None:
            return HpcBatchesOut(academic_year_id=None, batches=[])
        year_id = current.id
    sections = tenancy.list_sections(session, academic_year_id=year_id)
    reach = {s.id for p in ALL_PERMISSIONS for s in visible_sections(ctx, p, sections)}
    out = [
        _batch_out(session, b, repo.cards_of(session, b.id))
        for b in repo.batches_of_year(session, year_id, reach)
    ]
    return HpcBatchesOut(academic_year_id=year_id, batches=out)


def get_batch(session: Session, ctx: UserContext, batch_id: uuid.UUID) -> HpcBatchDetailOut:
    """One batch with its cards (``hpc.read``, ``.generate`` or ``.approve`` in scope)."""
    return _detail(session, _batch(session, ctx, batch_id, (READ, GENERATE, APPROVE)))


def approve(
    session: Session, ctx: UserContext, batch_id: uuid.UUID, *, expected_version: int | None
) -> HpcBatchDetailOut:
    """Approve and release a batch for printing (``hpc.approve``: the principal; FR-HPC-022).
    409 ``already_approved``; 409 ``hpc_cards_outdated`` when an entry changed since the cards were
    made; 412 when ``If-Match`` is stale. Queues one PDF per card and freezes the term's entries.
    Audit ``hpc.approved``."""
    batch = _batch(session, ctx, batch_id, (APPROVE,), lock=True)
    if expected_version is not None and expected_version != batch.version:
        raise PreconditionFailed("The progress cards were changed meanwhile. Reload and try again.")
    if batch.status == "approved":
        raise Conflict("These progress cards are already approved.", code="already_approved")
    if _outdated(session, batch, repo.cards_of(session, batch.id)):
        raise Conflict(
            "Something was entered after these cards were made. Make them again, then approve the "
            "new ones.",
            code="hpc_cards_outdated",
        )
    batch = repo.update_batch(
        session,
        batch.id,
        {"status": "approved", "approved_by": ctx.user_id, "approved_at": dt.datetime.now(dt.UTC)},
    )
    queued = 0
    for card in repo.cards_of(session, batch.id, lock=True):
        if card.generation != batch.generation:
            continue
        repo.update_card(session, card.id, {"pdf_status": "queued", "pdf_error": None})
        ops.enqueue_event(
            session, RENDER_EVENT, {"card_id": str(card.id), "user_id": str(ctx.user_id)}
        )
        queued += 1
    _audit(
        session,
        "hpc.approved",
        "hpc_batch",
        batch.id,
        {
            "section_id": batch.section_id,
            "term": batch.term,
            "generation": batch.generation,
            "cards": queued,
        },
    )
    return _detail(session, batch)


def _card(
    session: Session,
    ctx: UserContext,
    card_id: uuid.UUID,
    permissions: Sequence[str],
    *,
    lock: bool = False,
) -> tuple[HpcCard, HpcBatch]:
    _require_enabled(session)
    card = repo.get_card(session, card_id, lock=lock)
    batch = repo.get_batch(session, card.batch_id) if card else None
    if card is None or batch is None:
        raise NotFound("Progress card not found")
    section = tenancy.get_section(session, batch.section_id)
    if not any(section_visible(ctx, p, section) for p in permissions):
        raise NotFound("Progress card not found")
    return card, batch


def retry_render(session: Session, ctx: UserContext, card_id: uuid.UUID) -> HpcCardOut:
    """Queue a card's PDF again after it failed (``hpc.generate``; FR-HPC-026). 409
    ``not_approved`` while the batch waits for approval. Idempotent for a queued or ready PDF."""
    card, batch = _card(session, ctx, card_id, (GENERATE,), lock=True)
    if batch.status != "approved" or card.generation != batch.generation:
        raise Conflict("Approve the progress cards first.", code="not_approved")
    if card.pdf_status == "failed":
        card = repo.update_card(session, card.id, {"pdf_status": "queued", "pdf_error": None})
        ops.enqueue_event(
            session, RENDER_EVENT, {"card_id": str(card.id), "user_id": str(ctx.user_id)}
        )
        _audit(session, "hpc.render_requested", "hpc_card", card.id, {"batch_id": batch.id})
    return _card_out(card)


# --- print and download (FR-HPC-024..FR-HPC-027) -------------------------------------------------


def _reference(card: HpcCard) -> str:
    return f"{card.id.hex[:8]}-g{card.generation}"


def _approved_on(batch: HpcBatch) -> dt.date | None:
    return academics.today_ist(batch.approved_at) if batch.approved_at else None


def batch_print_page(session: Session, ctx: UserContext, batch_id: uuid.UUID) -> str:
    """Every card of a batch as A4 pages (``hpc.read``, ``.generate`` or ``.approve`` in scope;
    FR-HPC-024): marked DRAFT while it waits for approval. Audit ``hpc.print_viewed``."""
    batch = _batch(session, ctx, batch_id, (READ, GENERATE, APPROVE))
    cards = [c for c in repo.cards_of(session, batch.id) if c.generation == batch.generation]
    pairs = sorted(
        ((HpcCardContent.model_validate(c.content), _reference(c)) for c in cards),
        key=lambda p: (_roll_key(None if p[0].roll_no == "—" else p[0].roll_no), p[0].student_name),
    )
    draft = batch.status != "approved"
    page = templates.render_page(
        pairs,
        title=f"Progress cards {pairs[0][0].class_label if pairs else ''}".strip(),
        draft=draft,
        approved_on=_approved_on(batch),
        date_pattern=tenancy.date_pattern(session),
    )
    _audit(
        session, "hpc.print_viewed", "hpc_batch", batch.id, {"cards": len(pairs), "draft": draft}
    )
    return page


def card_print_page(session: Session, ctx: UserContext, card_id: uuid.UUID) -> str:
    """One card as an A4 page (``hpc.read``, ``.generate`` or ``.approve`` in scope). Audit
    ``hpc.print_viewed``."""
    card, batch = _card(session, ctx, card_id, (READ, GENERATE, APPROVE))
    draft = batch.status != "approved" or card.generation != batch.generation
    content = HpcCardContent.model_validate(card.content)
    page = templates.render_page(
        [(content, _reference(card))],
        title=f"Progress card {content.class_label}",
        draft=draft,
        approved_on=_approved_on(batch),
        date_pattern=tenancy.date_pattern(session),
    )
    _audit(
        session,
        "hpc.print_viewed",
        "hpc_card",
        card.id,
        {"student_id": card.student_id, "draft": draft},
    )
    return page


def download_url(session: Session, ctx: UserContext, card_id: uuid.UUID) -> HpcDownloadOut:
    """A presigned link (at most 5 minutes) to the card's latest PDF (``hpc.read`` in scope;
    FR-HPC-027). 409 ``pdf_not_ready`` until the approved generation's PDF is stored;
    ``document_not_ready`` while it is virus-checked. Audit ``hpc.downloaded``."""
    card, batch = _card(session, ctx, card_id, (READ,))
    if (
        card.document_id is None
        or card.pdf_status != "ready"
        or card.pdf_generation != card.generation
    ):
        raise Conflict("The PDF is not ready yet. Try again in a moment.", code="pdf_not_ready")
    content = HpcCardContent.model_validate(card.content)
    stem = _FILENAME_RE.sub(
        "-", f"progress-card-{content.class_label}-{batch.term}-{content.roll_no}"
    )
    filename = f"{stem.strip('-')}.pdf"
    url, expires_at = documents.generated_download_url(
        session, card.document_id, filename=filename, ttl_s=load_config().download_url_ttl_s
    )
    _audit(
        session,
        "hpc.downloaded",
        "hpc_card",
        card.id,
        {"student_id": card.student_id, "document_id": card.document_id},
    )
    return HpcDownloadOut(url=url, expires_at=expires_at, filename=filename)


# --- PDF (worker, queue "pdf"; FR-HPC-026) -------------------------------------------------------


def render_pdf(  # noqa: PLR0911 - each early return is one idempotency case
    tenant_id: uuid.UUID,
    card_id: uuid.UUID,
    user_id: uuid.UUID,
    *,
    renderer: PdfRenderer | None = None,
) -> str:
    """Worker: print an approved card to PDF and store it: a new document the first time, a new
    version of the same document after a regeneration. Idempotent (a stored PDF of this
    generation is left alone; a card regenerated meanwhile is skipped). Errors propagate for a
    retry; after the last one the task calls :func:`mark_pdf_failed`."""
    with tenant_session(tenant_id, user_id) as session:
        card = repo.get_card(session, card_id)
        batch = repo.get_batch(session, card.batch_id) if card else None
        if card is None or batch is None:
            return "missing"
        if batch.status != "approved" or card.generation != batch.generation:
            return "skipped"
        if card.pdf_status == "ready" and card.pdf_generation == card.generation:
            return "ready"
        generation = card.generation
        content = HpcCardContent.model_validate(card.content)
        page = templates.render_page(
            [(content, _reference(card))],
            title=f"Progress card {content.class_label}",
            draft=False,
            approved_on=_approved_on(batch),
            date_pattern=tenancy.date_pattern(session),
            for_pdf=True,
        )
        title = (
            f"Progress card {content.term_name} {content.year_label} {content.class_label} "
            f"roll {content.roll_no}"
        )
        year_id = batch.academic_year_id
    pdf = (renderer or get_renderer()).render(page)
    with tenant_session(tenant_id, user_id) as session:
        card = repo.get_card(session, card_id, lock=True)
        batch = repo.get_batch(session, card.batch_id) if card else None
        if card is None or batch is None:
            return "missing"
        if card.generation != generation or batch.status != "approved":
            return "skipped"
        if card.pdf_status == "ready" and card.pdf_generation == generation:
            return "ready"
        if card.document_id is None:
            document_id = documents.store_generated_document(
                session,
                purpose=DOCUMENT_PURPOSE,
                title=title[:200],
                content=pdf,
                created_by=user_id,
                acl_roles=load_config().document_acl_roles,
                issued_on=_approved_on(batch),
                academic_year_id=year_id,
                language="en",
            )
            version_no = 1
        else:
            document_id = card.document_id
            version_no = documents.add_generated_version(
                session, document_id, content=pdf, created_by=user_id
            )
        repo.update_card(
            session,
            card.id,
            {
                "document_id": document_id,
                "pdf_generation": generation,
                "pdf_status": "ready",
                "pdf_error": None,
            },
        )
        _audit(
            session,
            "hpc.pdf_stored",
            "hpc_card",
            card.id,
            {"document_id": document_id, "version_no": version_no, "size_bytes": len(pdf)},
            system=True,
        )
    log.info("hpc.card_pdf_stored", resource_type="hpc_card", resource_id=card_id)
    return "ready"


def mark_pdf_failed(tenant_id: uuid.UUID, card_id: uuid.UUID, code: str) -> None:
    """After the last retry: the card shows the PDF failed (retry from the screen)."""
    with tenant_session(tenant_id) as session:
        card = repo.get_card(session, card_id, lock=True)
        if card is None or card.pdf_status != "queued":
            return
        repo.update_card(session, card.id, {"pdf_status": "failed", "pdf_error": code[:64]})
        _audit(session, "hpc.pdf_failed", "hpc_card", card.id, {"error_code": code}, system=True)


# --- data-principal report (FR-HPC-036; ADR-0048) -------------------------------------------------


def subject_report(session: Session, subject: Subject) -> list[ReportSection]:
    """A student's own HPC entries (term, part, domain, item, value) and cards (term, status,
    generated on); [] for other kinds. Never who keyed a value in, and no peer is named (none is
    stored)."""
    if subject.kind != "student":
        return []
    entries_ = repo.entries_of_student(session, subject.id, MAX_SECTION_ROWS + 1)
    cards = repo.cards_of_student(session, subject.id, MAX_SECTION_ROWS + 1)
    if not entries_ and not cards:
        return []
    years: dict[uuid.UUID, str] = {}

    def year(year_id: uuid.UUID) -> str:
        if year_id not in years:
            try:
                years[year_id] = tenancy.get_academic_year(session, year_id).label
            except NotFound:
                years[year_id] = "-"
        return years[year_id]

    def label(e: HpcEntry) -> tuple[str, str, str]:
        fmt = fmts.get(e.format_key, e.format_version)
        part = fmt.part(e.part) if fmt else None
        domain = part.domain(e.domain_key) if part else None
        item = domain.item(e.item_key) if domain else None
        value = e.text_value or "-"
        if e.level is not None:
            value = fmt.level_label(part, e.level) if fmt and part else str(e.level)
        return (
            part.title if part else e.part,
            f"{domain.title if domain else e.domain_key}: {item.label if item else e.item_key}",
            value,
        )

    out: list[ReportSection] = []
    if entries_:
        shown = entries_[:MAX_SECTION_ROWS]
        out.append(
            ReportSection(
                class_key=RECORDS_CLASS,
                title="Holistic progress card entries",
                columns=("Academic year", "Term", "Part", "Item", "Value"),
                rows=tuple((year(e.academic_year_id), e.term, *label(e)) for e in shown),
                note=(
                    f"Showing the first {MAX_SECTION_ROWS} entries."
                    if len(entries_) > MAX_SECTION_ROWS
                    else None
                ),
            )
        )
    if cards:
        out.append(
            ReportSection(
                class_key=RECORDS_CLASS,
                title="Holistic progress cards",
                columns=("Academic year", "Term", "Status", "Generated on"),
                rows=tuple(
                    (
                        year(b.academic_year_id),
                        b.term,
                        "Approved" if b.status == "approved" else "Waiting for approval",
                        str(HpcCardContent.model_validate(c.content).generated_on),
                    )
                    for c, b in cards[:MAX_SECTION_ROWS]
                ),
            )
        )
    return out


# --- full export and offboarding -----------------------------------------------------------------


def export_records(session: Session) -> list[RecordTable]:
    """Worker only: the school's HPC formats, entries, batches and cards for its full data export
    (``app.admin``; the caller checked ``tenant.export_all`` and audits the export)."""
    return repo.export_tables(session)


_PURGE = purging.PurgeTables(
    deleted=(
        # Cards reference batches, documents and students; entries reference students and
        # sections; all go before the tables they point at.
        "sis.hpc_cards",
        "sis.hpc_batches",
        "sis.hpc_entries",
        "sis.hpc_class_formats",
    ),
)


def tenant_data_counts(session: Session) -> dict[str, int]:
    """Rows of the current school in this module's tables (offboarding inventory)."""
    return _PURGE.count(session)


def purge_tenant_data(session: Session) -> dict[str, int]:
    """Delete the current school's rows of this module (offboarding only; ADR-0029)."""
    return _PURGE.delete(session)


tenancy.register_data_owner(
    tenancy.TenantDataOwner(name=MODULE, count=tenant_data_counts, purge=purge_tenant_data)
)


__all__ = [
    "ALL_PERMISSIONS",
    "APPROVE",
    "GENERATE",
    "READ",
    "RECORD",
    "RENDER_EVENT",
    "RENDER_TASK",
    "SETUP",
    "ModuleHidden",
    "approve",
    "batch_print_page",
    "card_print_page",
    "class_formats",
    "download_url",
    "enabled",
    "entries",
    "export_records",
    "formats_catalog",
    "generate",
    "get_batch",
    "list_batches",
    "mark_pdf_failed",
    "progress",
    "purge_tenant_data",
    "render_pdf",
    "retry_render",
    "save_entries",
    "set_class_format",
    "subject_report",
    "tenant_data_counts",
]
