"""Assessment schemes per class, exam types and the derived weighted results (FT-03; lead
decision D89; FR-MRK-041..FR-MRK-050).

**Choosing (FR-MRK-042, FR-MRK-043).** ``exam.manage`` picks a scheme per class and year from the
versioned files (``assessment_schemes``); weights may move only within each component's bounds
and must add up to 100 (no formulas). Audited ``assessment_scheme.set`` in the same transaction.

**Exams (FR-MRK-048).** An exam carries the scheme key and exam type (on create, or set later
with ``exam.manage``); its term and component come from the file. At most one exam per scheme
and exam type in a year (422 ``exam_type_taken``). Changing a locked exam's tag is refused
(409 ``exam_locked``): its results would change behind the lock.

**Results (FR-MRK-044..FR-MRK-047).** Per student, catalogue subject (FT-02 ``sis.subjects``) and
period (each term and the year), computed by the pure engine from the stored papers of the class
scheme's exams and kept in ``sis.subject_results``. :func:`recompute_students` /
:func:`recompute_class` run in the SAME transaction as every marks write, subject mapping, exam
tag and scheme change, so a stored result never trails a mark; no route writes results (never
typed). Absent papers follow the scheme (FR-MRK-005 by default: left out). Papers stored under
free text without a catalogue link are counted as ``unlinked_papers`` and left out until mapped.

Logs and audit summaries carry ids and counts only (invariant 5).
"""

from __future__ import annotations

import uuid
from collections.abc import Collection, Iterable, Mapping, Sequence
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Final

from sqlalchemy.orm import Session

from app.academics import report_card_repository as rrepo
from app.academics import subject_repository as srepo
from app.academics.assessment_schemes import (
    ANNUAL,
    Paper,
    PeriodResult,
    Scheme,
    compute,
    get_scheme,
    load_schemes,
    weight_errors,
)
from app.academics.models import ClassScheme, Exam, Subject, SubjectResult
from app.academics.report_card_schemas import (
    AssessmentComponentOut,
    AssessmentExamTypeOut,
    AssessmentSchemeOut,
    AssessmentSchemesOut,
    AssessmentTermOut,
    ClassSchemeOut,
    ClassSchemesOut,
    ClassSchemeWrite,
    ComponentScoreOut,
    ExamAssessmentIn,
    GradeBandOut,
    PeriodOut,
    ResultExamOut,
    ResultSubjectOut,
    SectionResultsOut,
    StudentResultsOut,
    SubjectResultOut,
)
from app.academics.schemas import RecordSectionOut, RosterStudentOut
from app.audit import service as audit
from app.authz.context import UserContext
from app.authz.scope import section_visible
from app.core.errors import Conflict, NotFound, PreconditionFailed, ValidationFailed
from app.core.logging import get_context, get_logger
from app.students import service as students
from app.tenancy import service as tenancy
from app.tenancy.schemas import SectionOut

log = get_logger(__name__)

SCHEME_MANAGE: Final = "exam.manage"
RESULTS_READ: Final = "marks.read"
REPORT_CARD_READ: Final = "report_card.read"
_DETAIL: Final = "Some entries cannot be saved. Fix them and try again."
_CENT: Final = Decimal("0.01")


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
) -> None:
    audit.record(
        session,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        summary=summary,
        actor_type="user",
        request_id=_request_id(),
    )


def _error(field: str, code: str) -> dict[str, str]:
    return {"field": field, "code": code, "message_key": f"errors.{code}"}


def _refuse(errors: list[dict[str, str]]) -> None:
    if errors:
        raise ValidationFailed(errors[:50], detail=_DETAIL)


def _year(session: Session, year_id: uuid.UUID) -> Any:
    try:
        return tenancy.get_academic_year(session, year_id)
    except NotFound:
        raise NotFound("Academic year not found") from None


def grade_bands(scheme: Scheme) -> list[GradeBandOut]:
    out: list[GradeBandOut] = []
    top = 100
    for band in scheme.grades:
        out.append(GradeBandOut(grade=band.grade, min=band.min, max=top, points=band.points))
        top = band.min - 1
    return out


def scheme_out(scheme: Scheme) -> AssessmentSchemeOut:
    return AssessmentSchemeOut(
        key=scheme.key,
        version=scheme.version,
        name=scheme.name,
        board=scheme.board,
        classes=list(scheme.classes),
        verified=scheme.verified,
        source=scheme.source,
        report_format=scheme.report_format,
        absent=scheme.absent,
        terms=[AssessmentTermOut(key=t.key, name=t.name) for t in scheme.terms],
        components=[
            AssessmentComponentOut(
                key=c.key,
                name=c.name,
                weight=c.weight,
                min_weight=c.min_weight,
                max_weight=c.max_weight,
                combine=c.combine,
                best=c.best,
                annual=c.annual,
            )
            for c in scheme.components
        ],
        exam_types=[
            AssessmentExamTypeOut(key=e.key, name=e.name, component=e.component, term=e.term)
            for e in scheme.exam_types
        ],
        grades=grade_bands(scheme),
    )


def schemes_catalog() -> AssessmentSchemesOut:
    """Every scheme file (``exam.manage``, ``marks.read`` or ``report_card.read``; FR-MRK-041)."""
    return AssessmentSchemesOut(schemes=[scheme_out(s) for s in load_schemes().values()])


def weights_of(row: ClassScheme, scheme: Scheme) -> dict[str, int]:
    """The stored weights when they still fit the scheme file, else the scheme's defaults."""
    stored = {str(k): int(v) for k, v in (row.weights or {}).items()}
    return stored if not weight_errors(scheme, stored) else scheme.default_weights()


def class_scheme_of(
    session: Session, academic_year_id: uuid.UUID, class_id: uuid.UUID
) -> tuple[Scheme, dict[str, int]] | None:
    """The scheme a class follows in a year with the school's weights, or None (public to the
    module: report cards read it)."""
    row = rrepo.class_scheme(session, academic_year_id, class_id)
    if row is None:
        return None
    scheme = get_scheme(row.scheme_key)
    if scheme is None:
        return None
    return scheme, weights_of(row, scheme)


# --- class schemes (FR-MRK-042, FR-MRK-043) ------------------------------------------------------


def _suggested(class_code: str, board: str | None) -> list[str]:
    fits = [s for s in load_schemes().values() if class_code in s.classes]
    fits.sort(key=lambda s: (s.board != board, s.key))
    return [s.key for s in fits]


def _board(code: str, boards: list[str], class_boards: Mapping[str, str]) -> Any:
    board = class_boards.get(code)
    if board is None and len(boards) == 1:
        board = boards[0]
    return board if board in ("BSEAP", "CBSE", "CISCE") else None


def class_schemes(session: Session, ctx: UserContext, year_id: uuid.UUID) -> ClassSchemesOut:
    """The scheme of every class in use in a year (``exam.manage``, ``marks.read`` or
    ``report_card.read``; FR-MRK-042). 404 for another school's year."""
    year = _year(session, year_id)
    boards, class_boards = tenancy.school_boards(session)
    rows = {r.class_id: r for r in rrepo.class_schemes(session, year.id)}
    used = {s.class_id for s in tenancy.list_sections(session, academic_year_id=year.id)}
    out: list[ClassSchemeOut] = []
    for c in sorted(tenancy.list_classes(session), key=lambda c: (c.sort_order, c.code)):
        if c.id not in used and c.id not in rows:
            continue
        row = rows.get(c.id)
        scheme = get_scheme(row.scheme_key) if row else None
        board = _board(c.code, boards, class_boards)
        out.append(
            ClassSchemeOut(
                class_id=c.id,
                label=c.display_en,
                board=board,
                scheme_key=row.scheme_key if row else None,
                scheme_version=row.scheme_version if row else None,
                weights=weights_of(row, scheme) if row and scheme else {},
                suggested=_suggested(c.code, board),
                version=row.version if row else 0,
            )
        )
    return ClassSchemesOut(academic_year_id=year.id, classes=out)


def set_class_scheme(
    session: Session,
    ctx: UserContext,
    year_id: uuid.UUID,
    class_id: uuid.UUID,
    data: ClassSchemeWrite,
    *,
    expected_version: int | None,
) -> ClassSchemeOut:
    """Choose a class's scheme and weights for a year (``exam.manage``; FR-MRK-042..043).
    422 ``unknown_scheme``, ``scheme_not_for_class``, ``unknown_component``, ``weight_missing``,
    ``weight_out_of_bounds``, ``weights_not_100``; 412 when ``If-Match`` is stale (0: none yet).
    Results of the class are recomputed in this transaction. Audit ``assessment_scheme.set``."""
    year = _year(session, year_id)
    try:
        klass = tenancy.get_class(session, class_id)
    except NotFound:
        raise NotFound("Class not found") from None
    scheme = get_scheme(data.scheme_key)
    errors: list[dict[str, str]] = []
    if scheme is None:
        _refuse([_error("scheme_key", "unknown_scheme")])
        raise AssertionError  # pragma: no cover - _refuse raised
    if klass.code not in scheme.classes:
        errors.append(_error("scheme_key", "scheme_not_for_class"))
    weights = dict(data.weights) if data.weights is not None else scheme.default_weights()
    errors.extend(_error(f, c) for f, c in weight_errors(scheme, weights))
    _refuse(errors)
    row = rrepo.class_scheme(session, year.id, klass.id, lock=True)
    current = row.version if row else 0
    if expected_version is not None and expected_version != current:
        raise PreconditionFailed("The scheme was changed meanwhile. Reload and try again.")
    previous = row.scheme_key if row else None
    values = {
        "scheme_key": scheme.key,
        "scheme_version": scheme.version,
        "weights": weights,
        "updated_by": ctx.user_id,
    }
    if row is None:
        row = rrepo.insert_class_scheme(
            session,
            {
                **values,
                "academic_year_id": year.id,
                "class_id": klass.id,
                "created_by": ctx.user_id,
            },
        )
    else:
        row = rrepo.update_class_scheme(session, row.id, values)
    counts = recompute_class(session, year.id, klass.id)
    _audit(
        session,
        "assessment_scheme.set",
        "class",
        klass.id,
        {
            "academic_year_id": year.id,
            "scheme_key": scheme.key,
            "scheme_version": scheme.version,
            "previous_scheme_key": previous,
            "weights": weights,
            "results_written": counts[0],
        },
    )
    log.info("academics.scheme_set", resource_id=klass.id, count=counts[0])
    boards, class_boards = tenancy.school_boards(session)
    board = _board(klass.code, boards, class_boards)
    return ClassSchemeOut(
        class_id=klass.id,
        label=klass.display_en,
        board=board,
        scheme_key=row.scheme_key,
        scheme_version=row.scheme_version,
        weights=weights,
        suggested=_suggested(klass.code, board),
        version=row.version,
    )


# --- exam types (FR-MRK-048) ---------------------------------------------------------------------


def exam_type_errors(
    session: Session,
    academic_year_id: uuid.UUID,
    scheme_key: str | None,
    exam_type: str | None,
    *,
    exam_id: uuid.UUID | None = None,
) -> list[dict[str, str]]:
    """Problems of an exam's scheme tag (empty when fine or when both are None)."""
    if scheme_key is None and exam_type is None:
        return []
    if scheme_key is None or exam_type is None:
        return [_error("exam_type", "exam_type_incomplete")]
    scheme = get_scheme(scheme_key)
    if scheme is None:
        return [_error("scheme_key", "unknown_scheme")]
    if scheme.exam_type(exam_type) is None:
        return [_error("exam_type", "unknown_exam_type")]
    other = rrepo.exam_with_type(session, academic_year_id, scheme_key, exam_type)
    if other is not None and other.id != exam_id:
        return [_error("exam_type", "exam_type_taken")]
    return []


def exam_tag(exam: Exam) -> tuple[str | None, str | None]:
    """(term, component) of an exam from its scheme file, or (None, None)."""
    if exam.scheme_key is None or exam.exam_type is None:
        return None, None
    scheme = get_scheme(exam.scheme_key)
    found = scheme.exam_type(exam.exam_type) if scheme else None
    return (found.term, found.component) if found else (None, None)


def set_exam_assessment(
    session: Session, ctx: UserContext, exam: Exam, data: ExamAssessmentIn
) -> Exam:
    """Tag (or untag) an exam with a scheme exam type (``exam.manage``; FR-MRK-048). 409
    ``exam_locked`` for a locked exam; 422 ``unknown_scheme``, ``unknown_exam_type``,
    ``exam_type_taken``, ``exam_type_incomplete``. Results of every class following the old or
    new scheme are recomputed. Audit ``exam.assessment_set``."""
    if exam.locked_at is not None:
        raise Conflict(
            "This exam is locked, so what it counts for cannot change. Ask the principal to "
            "unlock it.",
            code="exam_locked",
        )
    _refuse(
        exam_type_errors(
            session, exam.academic_year_id, data.scheme_key, data.exam_type, exam_id=exam.id
        )
    )
    before = exam.scheme_key
    updated = rrepo.set_exam_type(session, exam.id, data.scheme_key, data.exam_type)
    recompute_schemes(session, exam.academic_year_id, {k for k in (before, data.scheme_key) if k})
    _audit(
        session,
        "exam.assessment_set",
        "exam",
        exam.id,
        {
            "academic_year_id": exam.academic_year_id,
            "scheme_key": data.scheme_key,
            "exam_type": data.exam_type,
            "previous_scheme_key": before,
        },
    )
    return updated


# --- recompute (FR-MRK-044..FR-MRK-046) ----------------------------------------------------------


def _component_json(result: PeriodResult) -> list[dict[str, Any]]:
    return [
        {
            "key": c.key,
            "percent": None if c.percent is None else str(c.percent),
            "weight": str(c.weight),
            "papers": c.papers,
            "absent": c.absent,
        }
        for c in result.components
    ]


def recompute_students(
    session: Session,
    academic_year_id: uuid.UUID,
    class_id: uuid.UUID,
    student_ids: Collection[uuid.UUID],
) -> tuple[int, int]:
    """Recompute and store the results of these students in a class and year (system call in
    the caller's transaction). Without a scheme the class has no results (stale ones are
    removed). Returns (written, removed)."""
    if not student_ids:
        return 0, 0
    found = class_scheme_of(session, academic_year_id, class_id)
    rows: list[dict[str, Any]] = []
    if found is not None:
        scheme, weights = found
        exams = {e.id: e for e in rrepo.scheme_exams(session, academic_year_id, scheme.key)}
        subjects = srepo.list_subjects(session, academic_year_id, [class_id])
        papers: dict[tuple[uuid.UUID, uuid.UUID], list[Paper]] = {}
        for m in rrepo.papers_of(session, exams, student_ids, [s.id for s in subjects]):
            exam = exams[m.exam_id]
            if m.subject_id is None or exam.exam_type is None:
                continue
            papers.setdefault((m.student_id, m.subject_id), []).append(
                Paper(m.exam_id, exam.exam_type, exam.held_on, m.marks, m.max_marks, m.absent)
            )
        for (student_id, subject_id), mine in papers.items():
            for period in scheme.periods:
                result = compute(scheme, weights, mine, period)
                if not result.exam_ids:
                    continue
                rows.append(
                    {
                        "class_id": class_id,
                        "student_id": student_id,
                        "subject_id": subject_id,
                        "period": period,
                        "scheme_key": scheme.key,
                        "scheme_version": scheme.version,
                        "percent": result.percent,
                        "grade": result.grade,
                        "points": result.points,
                        "components": _component_json(result),
                        "exam_ids": list(result.exam_ids),
                    }
                )
    return rrepo.replace_results(session, academic_year_id, class_id, student_ids, rows)


def _class_students(
    session: Session, academic_year_id: uuid.UUID, class_id: uuid.UUID
) -> set[uuid.UUID]:
    sections = [
        s.id
        for s in tenancy.list_sections(session, academic_year_id=academic_year_id)
        if s.class_id == class_id
    ]
    ids = {
        e.student_id
        for e in students.enrolled_in_sections(
            session, academic_year_id=academic_year_id, section_ids=sections, promoted=True
        )
    }
    ids.update(rrepo.result_students(session, academic_year_id, class_id))
    return ids


def recompute_class(
    session: Session, academic_year_id: uuid.UUID, class_id: uuid.UUID
) -> tuple[int, int]:
    """Recompute a whole class (enrolled students and every student holding a result)."""
    return recompute_students(
        session, academic_year_id, class_id, _class_students(session, academic_year_id, class_id)
    )


def recompute_schemes(
    session: Session, academic_year_id: uuid.UUID, scheme_keys: Iterable[str]
) -> None:
    keys = set(scheme_keys)
    if not keys:
        return
    for row in rrepo.class_schemes(session, academic_year_id):
        if row.scheme_key in keys:
            recompute_class(session, academic_year_id, row.class_id)


def after_marks_written(
    session: Session, section: SectionOut, student_ids: Collection[uuid.UUID]
) -> None:
    """Hook of ``record_marks`` (same transaction; FR-MRK-045)."""
    recompute_students(session, section.academic_year_id, section.class_id, student_ids)


def after_subject_mapped(
    session: Session, academic_year_id: uuid.UUID, class_id: uuid.UUID
) -> None:
    """Hook of the free-text subject mapping (same transaction; FR-MRK-045)."""
    recompute_class(session, academic_year_id, class_id)


# --- reading results (FR-MRK-047) ----------------------------------------------------------------


def _dec(value: object) -> Decimal | None:
    return None if value is None else Decimal(str(value))


def components_out(row: SubjectResult) -> list[ComponentScoreOut]:
    return [
        ComponentScoreOut(
            key=str(c["key"]),
            percent=_dec(c.get("percent")),
            weight=Decimal(str(c.get("weight", "0"))),
            papers=int(c.get("papers", 0)),
            absent=int(c.get("absent", 0)),
        )
        for c in row.components
    ]


def overall(scheme: Scheme, percents: Sequence[Decimal]) -> tuple[Decimal | None, str | None]:
    """Mean of the subject percentages and its grade (FR-MRK-047; lead default: unweighted)."""
    if not percents:
        return None, None
    mean = (sum(percents, Decimal(0)) / len(percents)).quantize(_CENT, rounding=ROUND_HALF_UP)
    band = scheme.grade_for(mean)
    return mean, band.grade if band else None


def period_exams(
    session: Session,
    scheme: Scheme,
    academic_year_id: uuid.UUID,
    period: str,
) -> list[Exam]:
    types = {e.key for e in scheme.types_in(period)}
    return [
        e for e in rrepo.scheme_exams(session, academic_year_id, scheme.key) if e.exam_type in types
    ]


def result_exam_out(scheme: Scheme, exam: Exam) -> ResultExamOut:
    found = scheme.exam_type(exam.exam_type or "")
    return ResultExamOut(
        exam_id=exam.id,
        name=exam.name,
        exam_type=exam.exam_type or "",
        term=found.term if found else "",
        component=found.component if found else "",
        held_on=exam.held_on,
        locked=exam.locked_at is not None,
    )


def section_results(
    session: Session,
    ctx: UserContext,
    *,
    section: SectionOut,
    section_out: RecordSectionOut,
    roster: Sequence[RosterStudentOut],
    period: str | None,
) -> SectionResultsOut:
    """The computed results of a section's roster for one period (the caller checked the reach;
    FR-MRK-047). 422 ``unknown_period`` for a period the scheme has not."""
    found = class_scheme_of(session, section.academic_year_id, section.class_id)
    if found is None:
        return SectionResultsOut(
            section=section_out,
            scheme_key=None,
            scheme_name=None,
            period=period or "T1",
            periods=[],
            subjects=[],
            exams=[],
            students=[
                StudentResultsOut(student=s, results=[], overall_percent=None, overall_grade=None)
                for s in roster
            ],
            unlinked_papers=0,
        )
    scheme, _ = found
    chosen = period or scheme.periods[0]
    if chosen not in scheme.periods:
        _refuse([_error("period", "unknown_period")])
    subjects: list[Subject] = list(
        srepo.list_subjects(session, section.academic_year_id, [section.class_id])
    )
    ids = [s.student_id for s in roster]
    rows = rrepo.results_for(session, section.academic_year_id, ids, chosen)
    by_student: dict[uuid.UUID, dict[uuid.UUID, SubjectResult]] = {}
    for r in rows:
        if r.class_id == section.class_id:
            by_student.setdefault(r.student_id, {})[r.subject_id] = r
    used = {sid for m in by_student.values() for sid in m}
    shown = [s for s in subjects if s.retired_at is None or s.id in used]
    exams = period_exams(session, scheme, section.academic_year_id, chosen)
    out_students: list[StudentResultsOut] = []
    for s in roster:
        mine = by_student.get(s.student_id, {})
        results = [
            SubjectResultOut(
                subject_id=subj.id,
                percent=_dec(row.percent),
                grade=row.grade,
                components=components_out(row),
            )
            for subj in shown
            if (row := mine.get(subj.id)) is not None
        ]
        pct, grade = overall(scheme, [p for x in results if (p := x.percent) is not None])
        out_students.append(
            StudentResultsOut(student=s, results=results, overall_percent=pct, overall_grade=grade)
        )
    return SectionResultsOut(
        section=section_out,
        scheme_key=scheme.key,
        scheme_name=scheme.name,
        period=chosen,
        periods=[PeriodOut(key=p, name=scheme.term_name(p)) for p in scheme.periods],
        subjects=[ResultSubjectOut(id=s.id, code=s.code, name=s.name) for s in shown],
        exams=[result_exam_out(scheme, e) for e in exams],
        students=out_students,
        unlinked_papers=rrepo.unlinked_papers(session, [e.id for e in exams], ids),
    )


def can_read_results(ctx: UserContext, section: SectionOut) -> bool:
    return section_visible(ctx, RESULTS_READ, section) or section_visible(
        ctx, REPORT_CARD_READ, section
    )


__all__ = [
    "ANNUAL",
    "REPORT_CARD_READ",
    "RESULTS_READ",
    "SCHEME_MANAGE",
    "after_marks_written",
    "after_subject_mapped",
    "can_read_results",
    "class_scheme_of",
    "class_schemes",
    "components_out",
    "exam_tag",
    "exam_type_errors",
    "grade_bands",
    "overall",
    "period_exams",
    "recompute_class",
    "recompute_schemes",
    "recompute_students",
    "result_exam_out",
    "scheme_out",
    "schemes_catalog",
    "section_results",
    "set_class_scheme",
    "set_exam_assessment",
]
