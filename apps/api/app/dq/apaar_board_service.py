"""APAAR on board forms: coverage per class and section and the "will block the form" list
(FR-APC-008..FR-APC-020; lead decision D89, PO to confirm). Routes: ``app.dq.apaar_board_api``.

- **Which classes.** A current-year section is checked when its class follows a board whose
  form asks for the APAAR ID (``config/apaar_board.yaml``, ``verified: false``): the class's
  board from the school's class map (FR-TEN-021), else the school's boards, else every board in
  the file. Classes of boards that do not ask for it are reported as "not applicable".
- **Live.** Everything is computed on each read from the current values: the APAAR ID values
  (DQ-021's sources), the consent register (``app.apaar``) and the readiness differences of the
  ``apaar`` profile (UDISE+ vs Aadhaar-as-printed, the register deciding; waived differences do
  not count). Nothing is stored and no record is changed (invariant 6).
- **Scope (SEC-015).** Students reached with both ``student.read_basic`` and
  ``dq.readiness.read``, as the readiness screens; a section outside that reach, or of another
  school, is 404.
- **Refusals stay refusals (ADR-0039, FR-APC-006).** A parent who refused or withdrew is shown
  as a refusal with the board's refusal code, never as a gap to chase.
- **No values (invariants 4, 5).** Codes, counts and attribute keys only; the APAAR ID itself is
  never returned, printed or logged here; the print is audited with ids and counts.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from sqlalchemy.orm import Session

from app.apaar import service as apaar
from app.audit import service as audit
from app.authz.context import UserContext
from app.core.errors import Conflict
from app.core.logging import get_context, get_logger
from app.dq import apaar_board as ab
from app.dq import apaar_board_page as page
from app.dq import readiness_service as readiness
from app.dq.apaar_board_schemas import (
    ApaarBoardCounts,
    ApaarBoardFormOut,
    ApaarBoardNotApplicableOut,
    ApaarBoardReasonCount,
    ApaarBoardReasonOut,
    ApaarBoardSectionOut,
    ApaarBoardSectionStudentsOut,
    ApaarBoardStudentOut,
    ApaarBoardSummaryOut,
)
from app.dq.profiles import load_engine_config
from app.dq.rules import load_rules
from app.dq.schemas import StudentRef
from app.students import service as students
from app.tenancy import service as tenancy

log = get_logger(__name__)

READ: Final = readiness.READ
APAAR_RULE: Final = "DQ-021"
_RANK: Final = {s: i for i, s in enumerate(ab.STATUSES)}


# --- classes and sections -----------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Section:
    section: Any
    class_code: str
    sort_order: int
    board: str
    rule: ab.BoardRule
    form: ab.BoardForm | None

    @property
    def required(self) -> bool:
        return self.rule.required and self.form is not None


@dataclass(frozen=True, slots=True)
class _Structure:
    sections: dict[uuid.UUID, _Section]  # current-year sections of a listed board class
    forms: list[ApaarBoardFormOut]
    not_applicable: list[ApaarBoardNotApplicableOut]

    @property
    def required(self) -> dict[uuid.UUID, _Section]:
        return {k: v for k, v in self.sections.items() if v.required}


def _structure(session: Session) -> _Structure:
    cfg = ab.load_config()
    boards, class_boards = tenancy.school_boards(session)
    declared = [b for b in boards if b in cfg.boards] or list(cfg.boards)
    years = [y for y in tenancy.list_academic_years(session) if y.is_current]
    classes = {c.id: c for c in tenancy.list_classes(session)}
    sections: dict[uuid.UUID, _Section] = {}
    if years:
        for section in tenancy.list_sections(session, academic_year_id=years[0].id):
            klass = classes.get(section.class_id)
            if klass is None:
                continue
            mapped = class_boards.get(klass.code)
            found = cfg.board_for(klass.code, [mapped] if mapped else declared)
            if found is None:
                continue
            board, rule = found
            sections[section.id] = _Section(
                section, klass.code, klass.sort_order, board, rule, rule.form_for(klass.code)
            )
    used = {s.board for s in sections.values()} | set(declared)
    forms = [
        ApaarBoardFormOut(
            board=b, code=f.key, label=f.label, classes=list(f.classes), profile=f.profile
        )
        for b, rule in cfg.boards.items()
        if b in used and rule.required
        for f in rule.forms
    ]
    not_applicable = [
        ApaarBoardNotApplicableOut(board=b, classes=list(rule.classes), note=rule.note or "")
        for b, rule in cfg.boards.items()
        if b in used and not rule.required
    ]
    return _Structure(sections, forms, not_applicable)


def _ordered(secs: Mapping[uuid.UUID, _Section]) -> list[_Section]:
    return sorted(secs.values(), key=lambda s: (s.sort_order, s.section.name, str(s.section.id)))


# --- assessment ---------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Result:
    assessment: ab.Assessment
    consent: str


def _evaluate(session: Session, ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, _Result]:
    """Classify ``ids`` (from the caller's scoped reads) in a fixed number of bulk reads."""
    if not ids:
        return {}
    cfg, ecfg = ab.load_config(), load_engine_config()
    key = ecfg.apaar_attribute
    physical = {s: ecfg.physical_key(key, s) for s in load_rules()[APAAR_RULE].sources}
    by_source = students.source_values(session, ids, set(physical.values()))
    canonical = students.canonical_values(session, ids, [key])
    consents = apaar.consent_statuses(session, ids)
    # DQ-021's duplicate rule: the same canonical ID on another current student of the school.
    # A system read compared in memory; only a yes/no reaches the answer.
    population = list(students.current_placements(session))
    everyone = students.canonical_values(session, population, [key])
    seen: Counter[str] = Counter()
    for per in everyone.values():
        held = per.get(key)
        if held is not None and held.value is not None and ab.valid_id(held.value):
            seen[held.value.strip()] += 1
    profile = readiness.readiness_profile(cfg.generation_profile)
    assessed = readiness._assess(session, profile, ids, force=True)
    out: dict[uuid.UUID, _Result] = {}
    for sid in ids:
        values = by_source.get(sid, {})
        apaar_values = {
            source: v.value
            for source, phys in physical.items()
            if (v := values.get(phys, {}).get(source)) is not None and v.value is not None
        }
        can = canonical.get(sid, {}).get(key)
        value = can.value.strip() if can is not None and can.value else None
        student = assessed.get(sid)
        items = [line.item for line in student.lines if line.counts()] if student else []
        consent = consents.get(sid, apaar.PENDING)
        inputs = ab.StudentInputs(
            consent=consent,
            apaar_values=apaar_values,
            canonical=value,
            verified=bool(can is not None and can.verified),
            duplicate=value is not None and seen.get(value, 0) > 1,
            items=items,
        )
        out[sid] = _Result(ab.assess(inputs), consent)
    return out


def _reach(
    session: Session, ctx: UserContext, secs: Mapping[uuid.UUID, _Section]
) -> dict[uuid.UUID, uuid.UUID]:
    """Student -> section, for the students of ``secs`` the caller reaches."""
    if not secs:
        return {}
    ids = readiness._in_reach(session, ctx, list(secs))
    placements = students.current_placements(session, ids)
    return {sid: placements[sid] for sid in ids if placements.get(sid) in secs}


def _counts(results: Collection[_Result]) -> ApaarBoardCounts:
    return ApaarBoardCounts(
        **ab.counts((r.assessment.status, r.assessment.has_id) for r in results)
    )


def _reason_counts(results: Collection[_Result]) -> list[ApaarBoardReasonCount]:
    tally: Counter[str] = Counter()
    for result in results:
        tally.update({line.code for line in result.assessment.reasons})
    return [ApaarBoardReasonCount(code=c, students=tally[c]) for c in ab.REASONS if tally[c]]


# --- reads --------------------------------------------------------------------------------------


def summary(session: Session, ctx: UserContext) -> ApaarBoardSummaryOut:
    """Coverage per section of the board classes in the caller's reach (FR-APC-010)."""
    cfg = ab.load_config()
    structure = _structure(session)
    secs = structure.required
    placed = _reach(session, ctx, secs)
    results = _evaluate(session, list(placed))
    by_section: dict[uuid.UUID, list[_Result]] = {}
    for sid, section_id in placed.items():
        by_section.setdefault(section_id, []).append(results[sid])
    rows = [
        ApaarBoardSectionOut(
            section_id=s.section.id,
            class_id=s.section.class_id,
            class_code=s.class_code,
            board=s.board,
            form_code=s.form.key if s.form else "",
            **_counts(by_section[s.section.id]).model_dump(),
        )
        for s in _ordered(secs)
        if s.section.id in by_section
    ]
    log.info("dq.apaar_board.summary", count=len(placed), sections=len(rows))
    return ApaarBoardSummaryOut(
        version=cfg.version,
        verified=cfg.verified,
        source=list(cfg.source),
        forms=structure.forms,
        not_applicable=structure.not_applicable,
        totals=_counts(list(results.values())),
        reasons=_reason_counts(list(results.values())),
        sections=rows,
    )


def _student_rows(
    session: Session,
    ctx: UserContext,
    ids: Sequence[uuid.UUID],
    results: Mapping[uuid.UUID, _Result],
) -> list[ApaarBoardStudentOut]:
    names = students.summaries(session, ctx, ids)
    rows: list[ApaarBoardStudentOut] = []
    for sid in ids:
        ref = names.get(sid)
        result = results[sid]
        rows.append(
            ApaarBoardStudentOut(
                student=StudentRef(
                    id=sid,
                    display_name=ref.display_name if ref else None,
                    admission_no=ref.admission_no if ref else None,
                ),
                status=result.assessment.status,
                has_apaar_id=result.assessment.has_id,
                consent=result.consent,
                reasons=[
                    ApaarBoardReasonOut(
                        code=line.code,
                        owner=line.owner,
                        actions=list(line.actions),
                        blocking=line.blocking,
                        attributes=list(line.attributes),
                        sources=list(line.sources),
                    )
                    for line in result.assessment.reasons
                ],
            )
        )
    rows.sort(key=lambda r: (_RANK[r.status], r.student.display_name or "", str(r.student.id)))
    return rows


def section_students(
    session: Session, ctx: UserContext, section_id: uuid.UUID
) -> ApaarBoardSectionStudentsOut:
    """Every student of one section with the reasons the board form would reject them
    (FR-APC-011). A section of a class whose board does not ask for APAAR answers
    ``required: false`` with the note and no students. 404 outside the caller's reach."""
    section = readiness._section(session, ctx, section_id)
    structure = _structure(session)
    found = structure.sections.get(section.id)
    classes = {c.id: c.code for c in tenancy.list_classes(session)}
    code = found.class_code if found else classes.get(section.class_id, "")
    if found is None or not found.required:
        empty = ApaarBoardCounts(**ab.counts([]))
        return ApaarBoardSectionStudentsOut(
            section_id=section.id,
            class_code=code,
            required=False,
            board=found.board if found else None,
            form_code=None,
            refusal_code=None,
            note=(found.rule.note if found else None)
            or "This class is not in a board form that asks for the APAAR ID.",
            counts=empty,
            students=[],
        )
    placed = _reach(session, ctx, {section.id: found})
    ids = list(placed)
    results = _evaluate(session, ids)
    log.info("dq.apaar_board.section", count=len(ids))
    return ApaarBoardSectionStudentsOut(
        section_id=section.id,
        class_code=code,
        required=True,
        board=found.board,
        form_code=found.form.key if found.form else None,
        refusal_code=found.rule.refusal_code,
        note=None,
        counts=_counts(list(results.values())),
        students=_student_rows(session, ctx, ids, results),
    )


# --- print --------------------------------------------------------------------------------------


def print_list(session: Session, ctx: UserContext, *, section_id: uuid.UUID | None = None) -> str:
    """The A4 list (FR-APC-015): per section the counts, then every student the form would
    reject, every student to check and every refusal, with reason, owner and next action;
    ready students are counted, not listed. Audited (``dq.apaar_board.printed``).
    409 ``nothing_to_print`` (no board class in reach) or ``too_many_students``."""
    cfg = ab.load_config()
    structure = _structure(session)
    secs = structure.required
    if section_id is not None:
        section = readiness._section(session, ctx, section_id)
        secs = {section.id: secs[section.id]} if section.id in secs else {}
    placed = _reach(session, ctx, secs)
    if not placed:
        raise Conflict(
            "No student of a class whose board form asks for the APAAR ID is in your reach.",
            code="nothing_to_print",
        )
    if len(placed) > cfg.max_print_students:
        raise Conflict(
            f"More than {cfg.max_print_students} students: print one section at a time.",
            code="too_many_students",
        )
    ids = list(placed)
    results = _evaluate(session, ids)
    rows = {r.student.id: r for r in _student_rows(session, ctx, ids, results)}
    labels = {a.key: a.label_en for a in students.attribute_catalog(session)}
    names = students.summaries(session, ctx, ids)
    sections_out: list[page.SectionBlock] = []
    listed = 0
    for s in _ordered(secs):
        mine = [sid for sid, sec in placed.items() if sec == s.section.id]
        if not mine:
            continue
        counts = _counts([results[sid] for sid in mine])
        lines: list[page.StudentLine] = []
        for row in sorted(
            (rows[sid] for sid in mine),
            key=lambda r: (_RANK[r.status], r.student.display_name or "", str(r.student.id)),
        ):
            if row.status == "ready":
                continue
            lines.append(
                page.StudentLine(
                    student=row.student.display_name or "",
                    admission_no=row.student.admission_no or "",
                    status=row.status,
                    reasons=[
                        page.ReasonText(
                            label=cfg.reasons[r.code].label,
                            fields=", ".join(labels.get(a, a) for a in r.attributes),
                            owner=cfg.owners[r.owner],
                            next=cfg.reasons[r.code].next,
                        )
                        for r in row.reasons
                    ],
                )
            )
        listed += len(lines)
        ref = names.get(mine[0])
        sections_out.append(
            page.SectionBlock(
                title=(ref.class_section if ref and ref.class_section else s.class_code),
                form=s.form.label if s.form else "",
                counts=counts.model_dump(),
                refusal_code=s.rule.refusal_code or "",
                lines=lines,
            )
        )
    tenant = tenancy.get_tenant(session)
    html = page.render(
        page.PageData(
            school_name=tenant.name,
            verified=cfg.verified,
            version=cfg.version,
            printed_at=dt.datetime.now(dt.UTC),
            sections=sections_out,
        )
    )
    request_id = get_context().get("request_id")
    audit.record(
        session,
        action="dq.apaar_board.printed",
        resource_type="section" if section_id is not None else "tenant",
        resource_id=section_id if section_id is not None else tenant.id,
        request_id=request_id if isinstance(request_id, str) else None,
        summary={
            "config_version": cfg.version,
            "sections": len(sections_out),
            "students": len(placed),
            "listed": listed,
        },
    )
    log.info("dq.apaar_board.printed", count=len(placed), listed=listed)
    return html


__all__ = ["print_list", "section_students", "summary"]
