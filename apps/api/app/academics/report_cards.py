"""Printed term and annual report cards (FT-04; lead decision D89; FR-RC-001..FR-RC-030).

**Who (FR-RC-001).** ``report_card.remark``: the class teacher types remarks for their sections;
``report_card.generate``: the exam coordinator (and principal) generates a section's batch;
``report_card.approve``: the principal approves and releases it and sets the school's
report-card settings; ``report_card.read``: batches, print views and PDFs (class teachers: their
sections). A section outside the caller's reach is 404.

**Content (FR-RC-006..FR-RC-010).** Subjects and components from the class's scheme (FT-03), the
derived results (never typed), the grade key, attendance from the register (days present out of
the school calendar's working days, FT-06, from the year start to the last exam of the period;
the year end for the annual card), and the class teacher's typed remark (at most
``max_remark_chars``, refused when it holds a full Aadhaar number; never derived from flags or
behaviour notes: invariant 14). No rank unless the school's setting prints one.

**Batches (FR-RC-011..FR-RC-020).** Only from locked exams (FT-01): generating answers 409
``exams_not_locked`` while an exam with papers in the section for the period is unlocked, and
:func:`readiness` lists them so the screen offers "Lock". Each generation freezes every
student's card (content and its SHA-256) and puts the batch back to waiting for approval;
approving queues one PDF per card on the Chromium workers (outbox
``academics.report_card.render_requested``). The first PDF of a card is a new document
(purpose ``report_card``, C2, role ACL); a later generation, once approved, is a new version of
the same document. Remarks are frozen while the batch is approved (409 ``report_cards_approved``:
regenerate first).

**Service API (FR-RC-025).** :func:`report_card_data` builds one student's card for a period
from the current records, for later modules (AI remark drafts, PTM pack, HPC); the caller checks
reach. Logs and audit summaries carry ids and counts only (invariant 5).
"""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import json
import re
import uuid
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Final
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.academics import report_card_repository as rrepo
from app.academics import report_card_share as share
from app.academics import report_card_templates as templates
from app.academics import scheme_service as scheme_svc
from app.academics import subject_repository as srepo
from app.academics.assessment_schemes import ANNUAL, Scheme, get_scheme
from app.academics.calendar_service import attendance_summary
from app.academics.config import load_config
from app.academics.models import Exam, ReportCard, ReportCardBatch, SubjectResult
from app.academics.report_card_schemas import (
    CardAttendance,
    CardColumn,
    CardSubject,
    RemarkDrafting,
    RemarkRowOut,
    RemarksOut,
    RemarksWrite,
    RemarksWriteOut,
    ReportCardBatchDetailOut,
    ReportCardBatchesOut,
    ReportCardBatchOut,
    ReportCardContent,
    ReportCardDownloadOut,
    ReportCardOut,
    ReportCardReadinessExamOut,
    ReportCardReadinessOut,
    ReportCardSettingsIn,
    ReportCardSettingsOut,
)
from app.academics.schemas import RecordSectionOut, RosterStudentOut
from app.audit import service as audit
from app.authz.context import UserContext
from app.authz.scope import section_visible, visible_sections
from app.core.db import tenant_session
from app.core.errors import Conflict, NotFound, PreconditionFailed, ValidationFailed
from app.core.logging import get_context, get_logger
from app.core.pdf import PdfRenderer, get_renderer
from app.core.redaction import contains_full_aadhaar
from app.documents import service as documents
from app.ops import service as ops
from app.students import service as students
from app.tenancy import service as tenancy
from app.tenancy.schemas import AcademicYearOut, SectionOut

log = get_logger(__name__)

READ: Final = "report_card.read"
REMARK: Final = "report_card.remark"
GENERATE: Final = "report_card.generate"
APPROVE: Final = "report_card.approve"
RENDER_TASK: Final = "academics.render_report_card"
RENDER_EVENT: Final = "academics.report_card.render_requested"
DOCUMENT_PURPOSE: Final = "report_card"
IST: Final = ZoneInfo("Asia/Kolkata")
_DETAIL: Final = "Some entries cannot be saved. Fix them and try again."
_FILENAME_RE: Final = re.compile(r"[^A-Za-z0-9-]+")

ops.register_outbox_route(RENDER_EVENT, RENDER_TASK)


# --- helpers --------------------------------------------------------------------------------------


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
        request_id=_request_id(),
    )


def _error(field: str, code: str) -> dict[str, str]:
    return {"field": field, "code": code, "message_key": f"errors.{code}"}


def _refuse(errors: list[dict[str, str]]) -> None:
    if errors:
        raise ValidationFailed(errors[:50], detail=_DETAIL)


def _today(now: dt.datetime | None = None) -> dt.date:
    return (now or dt.datetime.now(dt.UTC)).astimezone(IST).date()


@dataclass(frozen=True, slots=True)
class _Sec:
    section: SectionOut
    year: AcademicYearOut
    out: RecordSectionOut
    class_label: str
    # The caller holds a whole-school grant: the list keeps the students a promotion moved on
    # (FR-YEAR-004); a class teacher's does not (SEC-015).
    whole_school: bool = False


def _sec(session: Session, section: SectionOut, *, whole_school: bool = False) -> _Sec:
    klass = tenancy.get_class(session, section.class_id)
    year = tenancy.get_academic_year(session, section.academic_year_id)
    out = RecordSectionOut(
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
    try:
        section = tenancy.get_section(session, section_id)
    except NotFound:
        raise NotFound("Section not found") from None
    if not any(section_visible(ctx, p, section) for p in permissions):
        raise NotFound("Section not found")
    return _sec(session, section, whole_school=_whole_school(ctx, permissions))


def _whole_school(ctx: UserContext, permissions: Sequence[str]) -> bool:
    return any(ctx.has_school_wide(p) for p in permissions)


def _roll_key(roll: str | None) -> tuple[int, int, str]:
    if roll is None:
        return (2, 0, "")
    digits = roll.strip()
    return (0, int(digits), digits) if digits.isdecimal() else (1, 0, digits.casefold())


def _roster(session: Session, sec: _Sec) -> list[RosterStudentOut]:
    """Students actively enrolled in the section in its year, in roll-number order (the caller
    reached the section with a report-card permission), and for whole-school callers the ones a
    promotion moved on since."""
    section = sec.section
    enrolments = students.enrolled_in_sections(
        session,
        academic_year_id=section.academic_year_id,
        section_ids=[section.id],
        promoted=sec.whole_school,
    )
    return _class_list(session, {e.student_id: e.roll_no for e in enrolments})


def _class_list(session: Session, rolls: Mapping[uuid.UUID, str | None]) -> list[RosterStudentOut]:
    values = students.canonical_values(session, list(rolls), ["full_name", "admission_no"])
    out: list[RosterStudentOut] = []
    for sid, roll_no in rolls.items():
        vals = values.get(sid, {})
        name = vals.get("full_name")
        adm = vals.get("admission_no")
        out.append(
            RosterStudentOut(
                student_id=sid,
                full_name=name.value if name else None,
                admission_no=adm.value if adm else None,
                roll_no=roll_no,
            )
        )
    return sorted(out, key=lambda s: (_roll_key(s.roll_no), (s.full_name or "").casefold()))


def _with_leavers(
    session: Session, sec: _Sec, roster: list[RosterStudentOut], period: str
) -> list[RosterStudentOut]:
    """The class list for generating again, with the students who have a card of this period here
    and left the school from this section since (FR-YEAR-009): without them one corrected mark
    took the card of every child who had left away. A student who moved to another section gets
    the card there."""
    batch = rrepo.batch_for(session, sec.year.id, sec.section.id, period)
    if batch is None:
        return roster
    listed = {s.student_id for s in roster}
    gone = [c.student_id for c in rrepo.cards_of(session, batch.id) if c.student_id not in listed]
    rolls: dict[uuid.UUID, str | None] = {}
    for sid, rows in students.enrolment_histories(session, gone).items():
        here = [e for e in rows if e.academic_year_id == sec.year.id]
        if here and here[-1].section_id == sec.section.id:
            rolls[sid] = here[-1].roll_no
    if not rolls:
        return roster
    both = [*roster, *_class_list(session, rolls)]
    return sorted(both, key=lambda s: (_roll_key(s.roll_no), (s.full_name or "").casefold()))


def _scheme(session: Session, sec: _Sec) -> tuple[Scheme, dict[str, int]]:
    found = scheme_svc.class_scheme_of(session, sec.year.id, sec.section.class_id)
    if found is None:
        raise Conflict(
            "Choose the class's assessment scheme first (Exams > Assessment schemes).",
            code="no_scheme",
        )
    return found


def _period(scheme: Scheme, period: str) -> None:
    if period not in scheme.periods:
        _refuse([_error("period", "unknown_period")])


# --- settings (FR-RC-004, FR-RC-005) -------------------------------------------------------------


def _settings_out(session: Session) -> ReportCardSettingsOut:
    row = rrepo.settings(session)
    if row is None:
        return ReportCardSettingsOut(print_rank=False, logo_document_id=None, version=0)
    return ReportCardSettingsOut(
        print_rank=row.print_rank, logo_document_id=row.logo_document_id, version=row.version
    )


def get_settings(session: Session, ctx: UserContext) -> ReportCardSettingsOut:
    """The school's report-card settings (any report-card permission; FR-RC-004)."""
    return _settings_out(session)


def _check_logo(session: Session, document_id: uuid.UUID) -> None:
    rules = load_config().report_cards
    try:
        obj = documents.document_object(session, document_id)
    except NotFound:
        _refuse([_error("logo_document_id", "logo_not_found")])
        raise  # pragma: no cover - _refuse raised
    except Conflict:
        _refuse([_error("logo_document_id", "logo_not_ready")])
        raise  # pragma: no cover - _refuse raised
    errors: list[dict[str, str]] = []
    if obj.purpose != "other" or obj.mime_type not in rules.logo_mime_types:
        errors.append(_error("logo_document_id", "logo_not_an_image"))
    if obj.size_bytes > rules.logo_max_bytes:
        errors.append(_error("logo_document_id", "logo_too_large"))
    _refuse(errors)


def set_settings(
    session: Session,
    ctx: UserContext,
    data: ReportCardSettingsIn,
    *,
    expected_version: int | None,
) -> ReportCardSettingsOut:
    """Turn the section rank on or off and choose the letterhead logo (``report_card.approve``;
    FR-RC-004, FR-RC-005). The logo is an uploaded ``other`` document, PNG or JPEG, virus-checked
    and at most ``logo_max_bytes`` (422 ``logo_not_found``, ``logo_not_ready``,
    ``logo_not_an_image``, ``logo_too_large``). 412 when ``If-Match`` is stale (0: never saved).
    Audit ``report_card.settings_changed``."""
    if data.logo_document_id is not None:
        _check_logo(session, data.logo_document_id)
    row = rrepo.settings(session, lock=True)
    current = row.version if row else 0
    if expected_version is not None and expected_version != current:
        raise PreconditionFailed("The settings were changed meanwhile. Reload and try again.")
    saved = rrepo.save_settings(
        session,
        row,
        {
            "print_rank": data.print_rank,
            "logo_document_id": data.logo_document_id,
            "updated_by": ctx.user_id,
        },
    )
    _audit(
        session,
        "report_card.settings_changed",
        "report_card_settings",
        saved.id,
        {"print_rank": data.print_rank, "logo_document_id": data.logo_document_id},
    )
    return ReportCardSettingsOut(
        print_rank=saved.print_rank, logo_document_id=saved.logo_document_id, version=saved.version
    )


def logo_document_id(session: Session) -> uuid.UUID | None:
    """The school's letterhead logo (one for every paper: report cards and certificates)."""
    row = rrepo.settings(session)
    return row.logo_document_id if row is not None else None


def _logo(session: Session) -> str | None:
    document_id = logo_document_id(session)
    return logo_image(session, document_id) if document_id is not None else None


def logo_image(session: Session, document_id: uuid.UUID) -> str | None:
    """The letterhead logo as a data: URI, or None (missing, archived or not checked)."""
    rules = load_config().report_cards
    try:
        obj = documents.document_object(session, document_id)
        if obj.mime_type not in rules.logo_mime_types or obj.size_bytes > rules.logo_max_bytes:
            return None
        data = documents.read_document_object(session, obj)
    except (NotFound, Conflict):
        return None
    return f"data:{obj.mime_type};base64,{base64.b64encode(data).decode('ascii')}"


# --- remarks (FR-RC-008..FR-RC-010) --------------------------------------------------------------


def remarks(session: Session, ctx: UserContext, section_id: uuid.UUID, period: str) -> RemarksOut:
    """The section's remarks for a period (``report_card.remark`` or ``report_card.read`` in
    scope; FR-RC-009). 409 ``no_scheme``; 422 ``unknown_period``."""
    sec = _section(session, ctx, section_id, (REMARK, READ))
    scheme, _ = _scheme(session, sec)
    _period(scheme, period)
    roster = _roster(session, sec)
    found = {
        r.student_id: r
        for r in rrepo.remarks_for(session, sec.year.id, [s.student_id for s in roster], period)
    }
    return RemarksOut(
        section=sec.out,
        period=period,
        max_chars=load_config().report_cards.max_remark_chars,
        drafting=remark_drafting(session),
        students=[
            RemarkRowOut(
                student=s,
                remark=found[s.student_id].remark if s.student_id in found else None,
                version=found[s.student_id].version if s.student_id in found else 0,
            )
            for s in roster
        ],
    )


def save_remarks(  # noqa: PLR0912 - one branch per entry outcome reads best
    session: Session, ctx: UserContext, section_id: uuid.UUID, data: RemarksWrite
) -> RemarksWriteOut:
    """Save the class teacher's remarks, all or nothing (``report_card.remark`` in scope;
    FR-RC-008). 422 ``not_in_section``, ``remark_too_long``, ``aadhaar_full_number_rejected``,
    ``duplicate_student``; 412 ``remarks_changed`` when an ``expected_version`` is stale; 409
    ``report_cards_approved`` while the section's batch for the period is approved. An empty
    remark removes it. Audit ``report_card.remarks_saved`` (counts only, never the text)."""
    sec = _section(session, ctx, section_id, (REMARK,))
    scheme, _ = _scheme(session, sec)
    _period(scheme, data.period)
    # Locked (FR-RC-053), as ``hpc.save_entries``: no approval commits between check and save.
    batch = rrepo.batch_for(session, sec.year.id, sec.section.id, data.period, lock=True)
    if batch is not None and batch.status == "approved":
        raise Conflict(
            "These report cards are approved. Generate them again before changing remarks.",
            code="report_cards_approved",
        )
    limit = load_config().report_cards.max_remark_chars
    roster = {s.student_id for s in _roster(session, sec)}
    errors: list[dict[str, str]] = []
    seen: set[uuid.UUID] = set()
    for i, e in enumerate(data.entries):
        field = f"entries.{i}"
        if e.student_id in seen:
            errors.append(_error(f"{field}.student_id", "duplicate_student"))
        seen.add(e.student_id)
        if e.student_id not in roster:
            errors.append(_error(f"{field}.student_id", "not_in_section"))
        text = e.remark or ""
        if len(text) > limit:
            errors.append(_error(f"{field}.remark", "remark_too_long"))
        if text and contains_full_aadhaar(text):
            errors.append(_error(f"{field}.remark", "aadhaar_full_number_rejected"))
    _refuse(errors)
    existing = rrepo.lock_remarks(session, sec.year.id, seen, data.period)
    for e in data.entries:
        if e.expected_version is None:
            continue
        row = existing.get(e.student_id)
        if (row.version if row else 0) != e.expected_version:
            raise PreconditionFailed(
                "Someone changed these remarks meanwhile. Reload and try again.",
                code="remarks_changed",
            )
    saved = removed = unchanged = 0
    for e in data.entries:
        row = existing.get(e.student_id)
        text = e.remark or ""
        if not text:
            if row is None:
                unchanged += 1
            else:
                rrepo.delete_remark(session, row.id)
                removed += 1
        elif row is None:
            rrepo.insert_remark(
                session,
                {
                    "academic_year_id": sec.year.id,
                    "student_id": e.student_id,
                    "section_id": sec.section.id,
                    "period": data.period,
                    "remark": text,
                    "written_by": ctx.user_id,
                },
            )
            saved += 1
        elif row.remark == text:
            unchanged += 1
        else:
            rrepo.update_remark(
                session,
                row.id,
                {"remark": text, "section_id": sec.section.id, "written_by": ctx.user_id},
            )
            saved += 1
    summary = _saved_summary(data, saved=saved, removed=removed, unchanged=unchanged)
    _audit(session, "report_card.remarks_saved", "section", sec.section.id, summary)
    return RemarksWriteOut(saved=saved, removed=removed, unchanged=unchanged)


def _saved_summary(
    data: RemarksWrite, *, saved: int, removed: int, unchanged: int
) -> dict[str, Any]:
    """The ``report_card.remarks_saved`` summary: counts, and (ADR-0065, FR-RC-040) which saved
    remarks started from a draft, by kind (student ids and counts only, never the text)."""
    summary: dict[str, Any] = {
        "period": data.period,
        "saved": saved,
        "removed": removed,
        "unchanged": unchanged,
    }
    drafted = sorted(
        (e for e in data.entries if e.from_draft is not None and e.remark),
        key=lambda e: str(e.student_id),
    )
    if drafted:
        summary["from_draft"] = {
            source: sum(1 for e in drafted if e.from_draft == source)
            for source in ("phrase_bank", "ai")
        }
        summary["drafted_student_ids"] = [str(e.student_id) for e in drafted]
    return summary


def remark_drafting(session: Session) -> RemarkDrafting:
    """The school's remark drafting setting (ADR-0065; ``off`` by default)."""
    value: RemarkDrafting = tenancy.get_tenant(session).settings.remark_drafts
    return value


# --- content (FR-RC-006..FR-RC-010, FR-RC-025) ---------------------------------------------------


def _printed(value: Decimal) -> Decimal:
    """A percentage or score as the card shows it: one decimal, half up (FR-MRK-005)."""
    return value.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


def _fmt(value: Decimal) -> str:
    text = f"{_printed(value)}"
    return text[:-2] if text.endswith(".0") else text


def _attendance_until(exams: Sequence[Exam], year: AcademicYearOut, period: str) -> dt.date:
    if period == ANNUAL or not exams:
        return year.ends_on
    return max(e.held_on for e in exams)


@dataclass(frozen=True, slots=True)
class _Frame:
    """What every card of one section and period shares."""

    sec: _Sec
    scheme: Scheme
    period: str
    exams: list[Exam]
    columns: list[CardColumn]
    letterhead: dict[str, str]
    print_rank: bool
    generation: int
    today: dt.date


def _columns(scheme: Scheme, exams: Sequence[Exam], weights: Mapping[str, int]) -> list[CardColumn]:
    if scheme.report_format == "cce":
        held = {e.exam_type for e in exams}
        return [
            CardColumn(key=t.key, label=t.key, kind="exam_type")
            for t in scheme.exam_types
            if t.key in held
        ]
    return [
        CardColumn(key=c.key, label=c.name, kind="component", max=str(weights.get(c.key, c.weight)))
        for c in scheme.components
        if weights.get(c.key, c.weight) > 0
    ]


def _letterhead(session: Session) -> dict[str, str]:
    tenant = tenancy.get_tenant(session)
    head = tenant.settings.certificate_letterhead
    return {
        "name": tenant.name,
        "address": head.address_en or "",
        "affiliation": head.affiliation or "",
        "place": head.place or "",
    }


def _frame(
    session: Session, sec: _Sec, period: str, *, print_rank: bool, generation: int
) -> _Frame:
    scheme, weights = _scheme(session, sec)
    _period(scheme, period)
    exams = scheme_svc.period_exams(session, scheme, sec.year.id, period)
    return _Frame(
        sec=sec,
        scheme=scheme,
        period=period,
        exams=exams,
        columns=_columns(scheme, exams, weights),
        letterhead=_letterhead(session),
        print_rank=print_rank,
        generation=generation,
        today=_today(),
    )


def _cells(
    frame: _Frame,
    result: SubjectResult | None,
    papers: Mapping[str, tuple[Decimal | None, Decimal, bool]],
) -> list[str]:
    cells: list[str] = []
    if frame.scheme.report_format == "cce":
        for col in frame.columns:
            paper = papers.get(col.key)
            if paper is None:
                cells.append("—")
            elif paper[2]:
                cells.append("AB")
            elif paper[0] is None:
                cells.append("—")
            else:
                cells.append(f"{_fmt(paper[0])}/{_fmt(paper[1])}")
        return cells
    comps = {c.key: c for c in (scheme_svc.components_out(result) if result else [])}
    for col in frame.columns:
        comp = comps.get(col.key)
        if comp is None or comp.papers == 0:
            cells.append("—")
        elif comp.percent is None:
            cells.append("AB" if comp.absent else "—")
        else:
            # Out of the maximum the column says, not of the weight it was stretched to because
            # another component has no marks yet ("84.7" under "(80)"; FR-QA5-057).
            cells.append(_fmt(comp.percent * Decimal(col.max or "0") / Decimal(100)))
    return cells


def _build(
    session: Session,
    frame: _Frame,
    roster: Sequence[RosterStudentOut],
) -> dict[uuid.UUID, ReportCardContent]:
    sec, scheme, period = frame.sec, frame.scheme, frame.period
    ids = [s.student_id for s in roster]
    subjects = srepo.list_subjects(session, sec.year.id, [sec.section.class_id])
    results: dict[uuid.UUID, dict[uuid.UUID, SubjectResult]] = {}
    for r in rrepo.results_for(session, sec.year.id, ids, period):
        if r.class_id == sec.section.class_id:
            results.setdefault(r.student_id, {})[r.subject_id] = r
    exam_types = {e.id: e.exam_type or "" for e in frame.exams}
    papers: dict[tuple[uuid.UUID, uuid.UUID], dict[str, tuple[Decimal | None, Decimal, bool]]] = {}
    for m in rrepo.papers_of(session, exam_types, ids, [s.id for s in subjects]):
        if m.subject_id is not None:
            papers.setdefault((m.student_id, m.subject_id), {})[exam_types[m.exam_id]] = (
                m.marks,
                m.max_marks,
                m.absent,
            )
    remarks_by = {
        r.student_id: r.remark for r in rrepo.remarks_for(session, sec.year.id, ids, period)
    }
    statuses = set(load_config().report_cards.attended_statuses)
    summaries = attendance_summary(
        session, ids, sec.year.id, until=_attendance_until(frame.exams, sec.year, period)
    )
    overall: dict[uuid.UUID, tuple[Decimal | None, str | None]] = {}
    rows: dict[uuid.UUID, list[CardSubject]] = {}
    # A subject the others sat keeps its line, empty, on the card of a child with no mark in it:
    # a mark nobody typed took the subject off the card unseen (FR-DDA-126). Not an elective.
    sat = {subject_id for mine in results.values() for subject_id in mine}
    for s in roster:
        mine = results.get(s.student_id, {})
        lines: list[CardSubject] = []
        # The language the child sits of each group (first, second, third): the class's other
        # one of that group is not theirs, marked "optional" or not (FR-DDA-241).
        sits = {x.language_group for x in subjects if x.language_group and x.id in mine}
        for subj in subjects:
            found = mine.get(subj.id)
            if found is None and (
                subj.optional or subj.id not in sat or subj.language_group in sits
            ):
                continue
            percent = None if found is None else found.percent
            lines.append(
                CardSubject(
                    code=subj.code,
                    name=subj.name,
                    cells=_cells(frame, found, papers.get((s.student_id, subj.id), {})),
                    percent=None if percent is None else Decimal(str(percent)),
                    grade=None if found is None else found.grade,
                )
            )
        rows[s.student_id] = lines
        overall[s.student_id] = scheme_svc.overall(
            scheme, [p for x in lines if (p := x.percent) is not None]
        )
    ranks = _ranks(overall) if frame.print_rank else {}
    ranked = sum(1 for v in overall.values() if v[0] is not None)
    out: dict[uuid.UUID, ReportCardContent] = {}
    for s in roster:
        summary = summaries.get(s.student_id)
        attendance = None
        # FR-LIVE-013: no line when nobody marked this child's attendance in the period. A school
        # that starts mid-year printed "0 days present" on every card of the first term.
        if summary is not None and summary.marked > 0:
            attendance = CardAttendance(
                present=summary.days_present(statuses), working_days=summary.working_days
            )
        pct, grade = overall[s.student_id]
        out[s.student_id] = ReportCardContent(
            template=scheme.report_format,
            school_name=frame.letterhead["name"],
            school_address=frame.letterhead["address"],
            school_affiliation=frame.letterhead["affiliation"],
            school_place=frame.letterhead["place"],
            title="Annual report card" if period == ANNUAL else "Progress report card",
            period=period,
            period_name=scheme.term_name(period),
            year_label=sec.year.label,
            class_label=sec.class_label,
            student_name=s.full_name or "—",
            admission_no=s.admission_no or "—",
            roll_no=s.roll_no or "—",
            scheme_key=scheme.key,
            scheme_name=scheme.name,
            scheme_version=scheme.version,
            columns=frame.columns,
            subjects=rows[s.student_id],
            overall_percent=pct,
            overall_grade=grade,
            rank=ranks.get(s.student_id),
            rank_of=ranked if s.student_id in ranks else None,
            attendance=attendance,
            remark=remarks_by.get(s.student_id),
            grades=scheme_svc.grade_bands(scheme),
            generated_on=frame.today,
            generation=frame.generation,
        )
    return out


def _ranks(overall: Mapping[uuid.UUID, tuple[Decimal | None, str | None]]) -> dict[uuid.UUID, int]:
    """Competition ranking (1, 2, 2, 4) by overall percentage as the card prints it (one
    decimal), so two cards with the same percentage never show different ranks; no rank without
    a result (FR-RC-004, FR-RC-052)."""
    scored = sorted(
        ((_printed(v[0]), k) for k, v in overall.items() if v[0] is not None), reverse=True
    )
    ranks: dict[uuid.UUID, int] = {}
    previous: Decimal | None = None
    rank = 0
    for i, (value, sid) in enumerate(scored, start=1):
        if value != previous:
            rank, previous = i, value
        ranks[sid] = rank
    return ranks


def report_card_data(
    session: Session, student_id: uuid.UUID, section_id: uuid.UUID, period: str
) -> ReportCardContent | None:
    """One student's card for a period built from the current records (FR-RC-025: the service
    API for later modules such as AI remark drafts, the PTM pack and HPC templates). System
    read: the caller MUST have checked that the person reaches the student and section. None
    when the student is not enrolled in the section or the class has no scheme. The section
    rank is left out (it needs the whole section)."""
    try:
        section = tenancy.get_section(session, section_id)
    except NotFound:
        return None
    sec = _sec(session, section, whole_school=True)
    if scheme_svc.class_scheme_of(session, sec.year.id, section.class_id) is None:
        return None
    roster = [s for s in _roster(session, sec) if s.student_id == student_id]
    if not roster:
        return None
    frame = _frame(session, sec, period, print_rank=False, generation=1)
    return _build(session, frame, roster).get(student_id)


def _content_json(content: ReportCardContent) -> tuple[dict[str, Any], bytes]:
    data = content.model_dump(mode="json")
    digest = hashlib.sha256(
        json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    ).digest()
    return data, digest


# --- batches (FR-RC-011..FR-RC-020) --------------------------------------------------------------


def _period_exam_papers(
    session: Session, frame: _Frame, student_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, int]:
    subjects = srepo.list_subjects(session, frame.sec.year.id, [frame.sec.section.class_id])
    counts: dict[uuid.UUID, int] = {}
    for m in rrepo.papers_of(
        session, [e.id for e in frame.exams], student_ids, [s.id for s in subjects]
    ):
        counts[m.exam_id] = counts.get(m.exam_id, 0) + 1
    return counts


def readiness(
    session: Session, ctx: UserContext, section_id: uuid.UUID, period: str
) -> ReportCardReadinessOut:
    """What generating a section's cards needs (``report_card.generate`` or ``.read`` in scope;
    FR-RC-011): the period's exams with papers here and whether each is locked (the "Lock"
    prompt), exam types with no exam yet, and how many remarks are written."""
    sec = _section(session, ctx, section_id, (GENERATE, READ, APPROVE))
    found = scheme_svc.class_scheme_of(session, sec.year.id, sec.section.class_id)
    roster = _roster(session, sec)
    ids = [s.student_id for s in roster]
    batch = rrepo.batch_for(session, sec.year.id, sec.section.id, period)
    if found is None:
        return ReportCardReadinessOut(
            section=sec.out,
            period=period,
            scheme_key=None,
            students=len(roster),
            remarks_written=0,
            exams=[],
            missing_exam_types=[],
            unlocked_exam_ids=[],
            ready=False,
            batch_id=batch.id if batch else None,
        )
    frame = _frame(session, sec, period, print_rank=False, generation=1)
    counts = _period_exam_papers(session, frame, ids)
    exams = [
        ReportCardReadinessExamOut(
            exam_id=e.id,
            name=e.name,
            exam_type=e.exam_type or "",
            locked=e.locked_at is not None,
            papers=counts.get(e.id, 0),
        )
        for e in frame.exams
        if counts.get(e.id, 0) > 0
    ]
    held = {e.exam_type for e in frame.exams}
    unlocked = [e.exam_id for e in exams if not e.locked]
    return ReportCardReadinessOut(
        section=sec.out,
        period=period,
        scheme_key=frame.scheme.key,
        students=len(roster),
        remarks_written=len(rrepo.remarks_for(session, sec.year.id, ids, period)),
        exams=exams,
        missing_exam_types=[t.key for t in frame.scheme.types_in(period) if t.key not in held],
        unlocked_exam_ids=unlocked,
        ready=bool(exams) and not unlocked,
        batch_id=batch.id if batch else None,
    )


def _batch_out(
    session: Session, batch: ReportCardBatch, cards: Sequence[ReportCard]
) -> ReportCardBatchOut:
    section = tenancy.get_section(session, batch.section_id)
    sec = _sec(session, section)
    scheme = get_scheme(batch.scheme_key)
    current = [c for c in cards if c.generation == batch.generation]
    return ReportCardBatchOut(
        id=batch.id,
        academic_year_id=batch.academic_year_id,
        section=sec.out,
        period=batch.period,
        period_name=scheme.term_name(batch.period) if scheme else batch.period,
        scheme_key=batch.scheme_key,
        scheme_version=batch.scheme_version,
        status="approved" if batch.status == "approved" else "pending_approval",
        generation=batch.generation,
        print_rank=batch.print_rank,
        generated_at=batch.generated_at,
        approved_at=batch.approved_at,
        cards=len(current),
        pdfs_ready=sum(
            1 for c in current if c.pdf_status == "ready" and c.pdf_generation == c.generation
        ),
        version=batch.version,
    )


def _card_out(card: ReportCard, student: RosterStudentOut) -> ReportCardOut:
    status = card.pdf_status if card.pdf_status in ("none", "queued", "ready", "failed") else "none"
    return ReportCardOut(
        id=card.id,
        student=student,
        generation=card.generation,
        pdf_status=status,
        pdf_generation=card.pdf_generation,
        has_pdf=card.document_id is not None,
        version=card.version,
    )


def _student_of(card: ReportCard) -> RosterStudentOut:
    content = ReportCardContent.model_validate(card.content)
    return RosterStudentOut(
        student_id=card.student_id,
        full_name=content.student_name,
        admission_no=content.admission_no,
        roll_no=content.roll_no,
    )


def _detail(session: Session, batch: ReportCardBatch) -> ReportCardBatchDetailOut:
    cards = rrepo.cards_of(session, batch.id)
    current = [c for c in cards if c.generation == batch.generation]
    base = _batch_out(session, batch, cards)
    items = sorted(
        (_card_out(c, _student_of(c)) for c in current),
        key=lambda c: (_roll_key(c.student.roll_no), (c.student.full_name or "").casefold()),
    )
    return ReportCardBatchDetailOut(
        **base.model_dump(), items=items, outdated=_outdated(session, batch, current)
    )


def _figures(content: ReportCardContent) -> tuple[Any, ...]:
    """What a correction changes on a card: the results and the remark, not the names or the
    attendance of the day it was made. The cells count too: two papers typed under each other's
    exam keep the average and the grade and print wrong (FR-DDA-125). An empty cell is left out:
    a column added for an exam nobody sat yet changes nothing for the child."""
    return (
        [
            (
                s.code,
                s.percent,
                s.grade,
                [(c.key, v) for c, v in zip(content.columns, s.cells, strict=False) if v != "—"],
            )
            for s in content.subjects
        ],
        content.overall_percent,
        content.overall_grade,
        content.remark,
    )


def _outdated(session: Session, batch: ReportCardBatch, cards: Sequence[ReportCard]) -> bool:
    """Whether a mark, a weight or a remark changed since the cards were frozen (FR-QA5-056). An
    exam unlocked, corrected and locked again looks like one that was never touched."""
    sec = _sec(session, tenancy.get_section(session, batch.section_id), whole_school=True)
    found = scheme_svc.class_scheme_of(session, sec.year.id, sec.section.class_id)
    if not cards or found is None or batch.period not in found[0].periods:
        return False
    frame = _frame(session, sec, batch.period, print_rank=False, generation=batch.generation)
    now = _build(session, frame, [_student_of(c) for c in cards])
    return any(
        _figures(now[c.student_id]) != _figures(ReportCardContent.model_validate(c.content))
        for c in cards
    )


def generate(
    session: Session, ctx: UserContext, section_id: uuid.UUID, period: str
) -> ReportCardBatchDetailOut:
    """Generate (or regenerate) a section's report cards for a period (``report_card.generate``;
    FR-RC-011..FR-RC-013). 409 ``no_scheme``; 409 ``exams_not_locked`` while an exam with papers
    in the section for the period is unlocked; 409 ``no_locked_exams`` when no exam has papers;
    422 ``unknown_period``, ``too_many_students``. Results are recomputed, then every student's
    card is frozen; the batch waits for the principal's approval (a regeneration puts an approved
    batch back). Audit ``report_card.generated``."""
    sec = _section(session, ctx, section_id, (GENERATE,))
    roster = _with_leavers(session, sec, _roster(session, sec), period)
    if len(roster) > load_config().report_cards.max_students_per_batch:
        _refuse([_error("section_id", "too_many_students")])
    ids = [s.student_id for s in roster]
    scheme_svc.recompute_students(session, sec.year.id, sec.section.class_id, ids)
    probe = _frame(session, sec, period, print_rank=False, generation=1)
    counts = _period_exam_papers(session, probe, ids)
    with_papers = [e for e in probe.exams if counts.get(e.id, 0) > 0]
    unlocked = [e for e in with_papers if e.locked_at is None]
    if unlocked:
        raise Conflict(
            f"{len(unlocked)} exam(s) for this period are not locked. Lock them first so the "
            "report cards cannot change behind the printout.",
            code="exams_not_locked",
        )
    if not with_papers:
        raise Conflict(
            "No exam of this period has marks in this section yet.", code="no_locked_exams"
        )
    settings = rrepo.settings(session)
    print_rank = bool(settings and settings.print_rank)
    batch = rrepo.batch_for(session, sec.year.id, sec.section.id, period, lock=True)
    if batch is None:
        batch = rrepo.insert_batch(
            session,
            {
                "academic_year_id": sec.year.id,
                "section_id": sec.section.id,
                "period": period,
                "scheme_key": probe.scheme.key,
                "scheme_version": probe.scheme.version,
                "print_rank": print_rank,
                "generated_by": ctx.user_id,
            },
        )
    else:
        # FR-PUB-020: generating again withdraws the approved cards; their parent links stop.
        share.revoke_batch_links(session, batch.id, reason="report_card_regenerated")
        batch = rrepo.update_batch(
            session,
            batch.id,
            {
                "scheme_key": probe.scheme.key,
                "scheme_version": probe.scheme.version,
                "status": "pending_approval",
                "generation": batch.generation + 1,
                "print_rank": print_rank,
                "generated_by": ctx.user_id,
                "generated_at": dt.datetime.now(dt.UTC),
                "approved_by": None,
                "approved_at": None,
            },
        )
    frame = _frame(session, sec, period, print_rank=print_rank, generation=batch.generation)
    contents = _build(session, frame, roster)
    existing = {c.student_id: c for c in rrepo.cards_of(session, batch.id, lock=True)}
    for sid, content in contents.items():
        data, digest = _content_json(content)
        values = {
            "generation": batch.generation,
            "content": data,
            "content_sha256": digest,
            "pdf_status": "none",
            "pdf_error": None,
        }
        card = existing.get(sid)
        if card is None:
            rrepo.insert_card(session, {**values, "batch_id": batch.id, "student_id": sid})
        else:
            rrepo.update_card(session, card.id, values)
    _audit(
        session,
        "report_card.generated",
        "report_card_batch",
        batch.id,
        {
            "section_id": sec.section.id,
            "period": period,
            "generation": batch.generation,
            "cards": len(contents),
            "exams": [e.id for e in with_papers],
            "print_rank": print_rank,
        },
    )
    log.info("academics.report_cards_generated", resource_id=batch.id, count=len(contents))
    return _detail(session, batch)


def _batch(
    session: Session,
    ctx: UserContext,
    batch_id: uuid.UUID,
    permissions: Sequence[str],
    *,
    lock: bool = False,
) -> ReportCardBatch:
    batch = rrepo.get_batch(session, batch_id, lock=lock)
    if batch is None:
        raise NotFound("Report cards not found")
    try:
        section = tenancy.get_section(session, batch.section_id)
    except NotFound:
        raise NotFound("Report cards not found") from None
    if not any(section_visible(ctx, p, section) for p in permissions):
        raise NotFound("Report cards not found")
    return batch


def list_batches(
    session: Session, ctx: UserContext, academic_year_id: uuid.UUID | None
) -> ReportCardBatchesOut:
    """Report-card batches of a year (default: the current one) in the sections the caller
    reaches (any report-card permission; FR-RC-020)."""
    year_id = academic_year_id
    if year_id is None:
        current = tenancy.get_current_academic_year(session)
        if current is None:
            return ReportCardBatchesOut(academic_year_id=None, batches=[])
        year_id = current.id
    sections = tenancy.list_sections(session, academic_year_id=year_id)
    reach = {
        s.id for p in (READ, GENERATE, APPROVE, REMARK) for s in visible_sections(ctx, p, sections)
    }
    out = [
        _batch_out(session, b, rrepo.cards_of(session, b.id))
        for b in rrepo.batches_of_year(session, year_id, reach)
    ]
    return ReportCardBatchesOut(academic_year_id=year_id, batches=out)


def get_batch(session: Session, ctx: UserContext, batch_id: uuid.UUID) -> ReportCardBatchDetailOut:
    """One batch with its cards (any report-card permission in scope; FR-RC-020)."""
    batch = _batch(session, ctx, batch_id, (READ, GENERATE, APPROVE))
    return _detail(session, batch)


def _still_locked(session: Session, batch: ReportCardBatch) -> None:
    section = tenancy.get_section(session, batch.section_id)
    sec = _sec(session, section)
    frame = _frame(session, sec, batch.period, print_rank=False, generation=batch.generation)
    ids = [
        c.student_id for c in rrepo.cards_of(session, batch.id) if c.generation == batch.generation
    ]
    counts = _period_exam_papers(session, frame, ids)
    if any(e.locked_at is None for e in frame.exams if counts.get(e.id, 0) > 0):
        raise Conflict(
            "An exam of this period was unlocked after the cards were generated. Lock it and "
            "generate the cards again.",
            code="exams_not_locked",
        )
    cards = [c for c in rrepo.cards_of(session, batch.id) if c.generation == batch.generation]
    if _outdated(session, batch, cards):
        raise Conflict(
            "A mark or a remark changed after these cards were made. Make them again, then "
            "approve the new ones.",
            code="report_cards_outdated",
        )


def approve(
    session: Session, ctx: UserContext, batch_id: uuid.UUID, *, expected_version: int | None
) -> ReportCardBatchDetailOut:
    """Approve and release a batch for printing (``report_card.approve``: the principal;
    FR-RC-016). 409 ``already_approved``; 409 ``exams_not_locked`` when an exam was unlocked
    since the generation; 409 ``report_cards_outdated`` when a mark or a remark changed since, also
    when the exam is locked again; 412 when ``If-Match`` is stale. Queues one PDF per card. Audit
    ``report_card.approved``."""
    batch = _batch(session, ctx, batch_id, (APPROVE,), lock=True)
    if expected_version is not None and expected_version != batch.version:
        raise PreconditionFailed("The report cards were changed meanwhile. Reload and try again.")
    if batch.status == "approved":
        raise Conflict("These report cards are already approved.", code="already_approved")
    _still_locked(session, batch)
    batch = rrepo.update_batch(
        session,
        batch.id,
        {"status": "approved", "approved_by": ctx.user_id, "approved_at": dt.datetime.now(dt.UTC)},
    )
    queued = 0
    for card in rrepo.cards_of(session, batch.id, lock=True):
        if card.generation != batch.generation:
            continue
        rrepo.update_card(session, card.id, {"pdf_status": "queued", "pdf_error": None})
        ops.enqueue_event(
            session, RENDER_EVENT, {"card_id": str(card.id), "user_id": str(ctx.user_id)}
        )
        queued += 1
    _audit(
        session,
        "report_card.approved",
        "report_card_batch",
        batch.id,
        {
            "section_id": batch.section_id,
            "period": batch.period,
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
) -> tuple[ReportCard, ReportCardBatch]:
    card = rrepo.get_card(session, card_id, lock=lock)
    if card is None:
        raise NotFound("Report card not found")
    batch = rrepo.get_batch(session, card.batch_id)
    if batch is None:
        raise NotFound("Report card not found")
    section = tenancy.get_section(session, batch.section_id)
    if not any(section_visible(ctx, p, section) for p in permissions):
        raise NotFound("Report card not found")
    return card, batch


def retry_render(session: Session, ctx: UserContext, card_id: uuid.UUID) -> ReportCardOut:
    """Queue a card's PDF again after it failed (``report_card.generate``; FR-RC-018). 409
    ``not_approved`` while the batch waits for approval. Idempotent for a queued or ready PDF."""
    card, batch = _card(session, ctx, card_id, (GENERATE,), lock=True)
    if batch.status != "approved" or card.generation != batch.generation:
        raise Conflict("Approve the report cards first.", code="not_approved")
    if card.pdf_status == "failed":
        card = rrepo.update_card(session, card.id, {"pdf_status": "queued", "pdf_error": None})
        ops.enqueue_event(
            session, RENDER_EVENT, {"card_id": str(card.id), "user_id": str(ctx.user_id)}
        )
        _audit(
            session, "report_card.render_requested", "report_card", card.id, {"batch_id": batch.id}
        )
    return _card_out(card, _student_of(card))


# --- print and download (FR-RC-014, FR-RC-021..FR-RC-023) ----------------------------------------


def _reference(card: ReportCard) -> str:
    return f"{card.id.hex[:8]}-g{card.generation}"


def _approved_on(batch: ReportCardBatch) -> dt.date | None:
    return _today(batch.approved_at) if batch.approved_at else None


def batch_print_page(session: Session, ctx: UserContext, batch_id: uuid.UUID) -> str:
    """Every card of a batch as A4 pages (any report-card permission in scope; FR-RC-014): marked
    DRAFT while it waits for approval. Audit ``report_card.print_viewed``."""
    batch = _batch(session, ctx, batch_id, (READ, GENERATE, APPROVE))
    cards = [c for c in rrepo.cards_of(session, batch.id) if c.generation == batch.generation]
    pairs = sorted(
        ((ReportCardContent.model_validate(c.content), _reference(c)) for c in cards),
        key=lambda p: (_roll_key(None if p[0].roll_no == "—" else p[0].roll_no), p[0].student_name),
    )
    draft = batch.status != "approved"
    page = templates.render_page(
        pairs,
        title=f"Report cards {pairs[0][0].class_label if pairs else ''}".strip(),
        draft=draft,
        approved_on=_approved_on(batch),
        logo=_logo(session),
        date_pattern=tenancy.date_pattern(session),
    )
    _audit(
        session,
        "report_card.print_viewed",
        "report_card_batch",
        batch.id,
        {"cards": len(pairs), "draft": draft},
    )
    return page


def approved_cards_page(
    session: Session, ctx: UserContext, section_id: uuid.UUID, period: str
) -> str | None:
    """The section's approved report cards for ``period`` as A4 pages (FR-PTM-016: the PTM
    pack), or ``None`` when the caller does not hold ``report_card.read`` for the section or no
    approved batch exists. Audit ``report_card.print_viewed`` (as the batch print view)."""
    try:
        section = tenancy.get_section(session, section_id)
    except NotFound:
        return None
    if not section_visible(ctx, READ, section):
        return None
    batch = rrepo.batch_for(session, section.academic_year_id, section.id, period)
    if batch is None or batch.status != "approved":
        return None
    return batch_print_page(session, ctx, batch.id)


def card_print_page(session: Session, ctx: UserContext, card_id: uuid.UUID) -> str:
    """One card as an A4 page (any report-card permission in scope). Audit
    ``report_card.print_viewed``."""
    card, batch = _card(session, ctx, card_id, (READ, GENERATE, APPROVE))
    draft = batch.status != "approved" or card.generation != batch.generation
    content = ReportCardContent.model_validate(card.content)
    page = templates.render_page(
        [(content, _reference(card))],
        title=f"Report card {content.class_label}",
        draft=draft,
        approved_on=_approved_on(batch),
        logo=_logo(session),
        date_pattern=tenancy.date_pattern(session),
    )
    _audit(
        session,
        "report_card.print_viewed",
        "report_card",
        card.id,
        {"student_id": card.student_id, "draft": draft},
    )
    return page


def download_url(session: Session, ctx: UserContext, card_id: uuid.UUID) -> ReportCardDownloadOut:
    """A presigned link (at most 5 minutes) to the card's latest PDF (``report_card.read`` in
    scope; FR-RC-022). 409 ``pdf_not_ready`` until the approved generation's PDF is stored;
    ``document_not_ready`` while it is virus-checked. Audit ``report_card.downloaded``."""
    card, batch = _card(session, ctx, card_id, (READ,))
    if (
        card.document_id is None
        or card.pdf_status != "ready"
        or card.pdf_generation != card.generation
    ):
        raise Conflict("The PDF is not ready yet. Try again in a moment.", code="pdf_not_ready")
    content = ReportCardContent.model_validate(card.content)
    stem = _FILENAME_RE.sub(
        "-", f"report-card-{content.class_label}-{batch.period}-{content.roll_no}"
    )
    filename = f"{stem.strip('-')}.pdf"
    url, expires_at = documents.generated_download_url(
        session,
        card.document_id,
        filename=filename,
        ttl_s=load_config().report_cards.download_url_ttl_s,
    )
    _audit(
        session,
        "report_card.downloaded",
        "report_card",
        card.id,
        {"student_id": card.student_id, "document_id": card.document_id},
    )
    return ReportCardDownloadOut(url=url, expires_at=expires_at, filename=filename)


# --- PDF (worker, queue "pdf"; FR-RC-018, FR-RC-019) ---------------------------------------------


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
        card = rrepo.get_card(session, card_id)
        batch = rrepo.get_batch(session, card.batch_id) if card else None
        if card is None or batch is None:
            return "missing"
        if batch.status != "approved" or card.generation != batch.generation:
            return "skipped"
        if card.pdf_status == "ready" and card.pdf_generation == card.generation:
            return "ready"
        generation = card.generation
        content = ReportCardContent.model_validate(card.content)
        page = templates.render_page(
            [(content, _reference(card))],
            title=f"Report card {content.class_label}",
            draft=False,
            approved_on=_approved_on(batch),
            logo=_logo(session),
            date_pattern=tenancy.date_pattern(session),
            for_pdf=True,
        )
        title = (
            f"Report card {content.period_name} {content.year_label} {content.class_label} "
            f"roll {content.roll_no}"
        )
        year_id = batch.academic_year_id
    pdf = (renderer or get_renderer()).render(page)
    with tenant_session(tenant_id, user_id) as session:
        card = rrepo.get_card(session, card_id, lock=True)
        batch = rrepo.get_batch(session, card.batch_id) if card else None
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
                acl_roles=load_config().report_cards.document_acl_roles,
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
        rrepo.update_card(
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
            "report_card.pdf_stored",
            "report_card",
            card.id,
            {"document_id": document_id, "version_no": version_no, "size_bytes": len(pdf)},
            system=True,
        )
    log.info("academics.report_card_pdf_stored", resource_type="report_card", resource_id=card_id)
    return "ready"


def mark_pdf_failed(tenant_id: uuid.UUID, card_id: uuid.UUID, code: str) -> None:
    """After the last retry: the card shows the PDF failed (retry from the screen)."""
    with tenant_session(tenant_id) as session:
        card = rrepo.get_card(session, card_id, lock=True)
        if card is None or card.pdf_status != "queued":
            return
        rrepo.update_card(session, card.id, {"pdf_status": "failed", "pdf_error": code[:64]})
        _audit(
            session,
            "report_card.pdf_failed",
            "report_card",
            card.id,
            {"error_code": code},
            system=True,
        )


__all__ = [
    "APPROVE",
    "GENERATE",
    "READ",
    "REMARK",
    "RENDER_EVENT",
    "RENDER_TASK",
    "approve",
    "batch_print_page",
    "card_print_page",
    "download_url",
    "generate",
    "get_batch",
    "get_settings",
    "list_batches",
    "mark_pdf_failed",
    "readiness",
    "remarks",
    "render_pdf",
    "report_card_data",
    "retry_render",
    "save_remarks",
    "set_settings",
]
