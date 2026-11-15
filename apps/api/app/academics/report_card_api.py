"""Assessment schemes, computed results and report-card routes (docs/09 Report cards; FT-03,
FT-04; lead decision D89; FR-MRK-041..FR-MRK-060, FR-RC-001..FR-RC-030).

Every route declares its guard. Section-scoped permissions (class teachers: their sections) are
checked per section by the service, which answers 404 for any other section, batch or card. Print
views are self-contained A4 HTML pages with their own Content-Security-Policy (the BFF keeps it:
``apps/web/src/proxy.ts`` OWN_CSP_PATHS); print and PDF routes have ``render`` rate-limit budgets.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import HTMLResponse

from app.academics import report_cards, scheme_service, service
from app.academics.report_card_schemas import (
    AssessmentSchemesOut,
    ClassSchemeOut,
    ClassSchemesOut,
    ClassSchemeWrite,
    ExamAssessmentIn,
    GenerateIn,
    RemarksOut,
    RemarksWrite,
    RemarksWriteOut,
    ReportCardBatchDetailOut,
    ReportCardBatchesOut,
    ReportCardDownloadOut,
    ReportCardOut,
    ReportCardReadinessOut,
    ReportCardSettingsIn,
    ReportCardSettingsOut,
    SectionResultsOut,
)
from app.academics.report_card_templates import STYLE_CSP
from app.academics.schemas import ExamOut
from app.authz.context import UserContext
from app.authz.dependencies import TenantDB, require, require_any
from app.authz.http import IdempotencyDep, OptionalIfMatch, etag
from app.core.errors import NotFound
from app.tenancy import service as tenancy

router = APIRouter(prefix="/api/v1", tags=["report cards"])

SchemeReader = Annotated[
    UserContext,
    Depends(
        require_any(
            service.EXAM_MANAGE,
            service.MARKS_READ,
            report_cards.READ,
            report_cards.GENERATE,
            report_cards.APPROVE,
        )
    ),
]
SchemeManager = Annotated[UserContext, Depends(require(service.EXAM_MANAGE, scope="school"))]
ResultsReader = Annotated[UserContext, Depends(require_any(service.MARKS_READ, report_cards.READ))]
AnyReportCard = Annotated[
    UserContext,
    Depends(
        require_any(
            report_cards.READ, report_cards.GENERATE, report_cards.APPROVE, report_cards.REMARK
        )
    ),
]
BatchReader = Annotated[
    UserContext,
    Depends(require_any(report_cards.READ, report_cards.GENERATE, report_cards.APPROVE)),
]
RemarkReader = Annotated[UserContext, Depends(require_any(report_cards.REMARK, report_cards.READ))]
RemarkWriter = Annotated[UserContext, Depends(require(report_cards.REMARK))]
Generator = Annotated[UserContext, Depends(require(report_cards.GENERATE, scope="school"))]
Approver = Annotated[UserContext, Depends(require(report_cards.APPROVE, scope="school"))]
Downloader = Annotated[UserContext, Depends(require(report_cards.READ))]

PeriodQuery = Annotated[str, Query(pattern=r"^(T[1-4]|annual)$", description="T1..T4 or annual")]

_HTML_HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": STYLE_CSP,
    "X-Content-Type-Options": "nosniff",
}
_PAGE_RESPONSES: dict[int | str, dict[str, object]] = {
    200: {"content": {"text/html": {}}, "description": "A4 print page"}
}


def _html(page: str, filename: str) -> HTMLResponse:
    return HTMLResponse(
        page, headers={**_HTML_HEADERS, "Content-Disposition": f'inline; filename="{filename}"'}
    )


# --- schemes (FT-03) ------------------------------------------------------------------------------


@router.get("/assessment-schemes", response_model=AssessmentSchemesOut)
def assessment_schemes(ctx: SchemeReader) -> AssessmentSchemesOut:
    """Every assessment scheme SchoolOS ships (``exam.manage``, ``marks.read`` or a report-card
    permission; FR-MRK-041): terms, components with default weights and bounds, exam types,
    grade scale, ``source`` and ``verified`` (false: not checked against the board, D3)."""
    return scheme_service.schemes_catalog()


@router.get("/academic-years/{year_id}/assessment-schemes", response_model=ClassSchemesOut)
def class_assessment_schemes(
    ctx: SchemeReader, db: TenantDB, year_id: uuid.UUID
) -> ClassSchemesOut:
    """The scheme and weights each class follows in a year, with the schemes made for it
    (FR-MRK-042). 404 for another school's year."""
    return scheme_service.class_schemes(db, ctx, year_id)


@router.put(
    "/academic-years/{year_id}/classes/{class_id}/assessment-scheme", response_model=ClassSchemeOut
)
def set_class_assessment_scheme(
    *,
    ctx: SchemeManager,
    db: TenantDB,
    year_id: uuid.UUID,
    class_id: uuid.UUID,
    body: ClassSchemeWrite,
    version: OptionalIfMatch,
    response: Response,
) -> ClassSchemeOut:
    """Choose the class's scheme and weights (``exam.manage``; FR-MRK-042, FR-MRK-043): weights
    only within each component's bounds and together 100 (422 ``weight_out_of_bounds``,
    ``weights_not_100``, ``scheme_not_for_class``...). ``If-Match`` (0 before the first choice)
    is honoured when sent. The class's results are recomputed. Audited
    ``assessment_scheme.set``."""
    out = scheme_service.set_class_scheme(
        db, ctx, year_id, class_id, body, expected_version=version
    )
    response.headers["ETag"] = etag(out.version)
    return out


@router.put("/exams/{exam_id}/assessment", response_model=ExamOut)
def set_exam_assessment(
    *,
    ctx: SchemeManager,
    db: TenantDB,
    exam_id: uuid.UUID,
    body: ExamAssessmentIn,
    version: OptionalIfMatch,
    response: Response,
) -> ExamOut:
    """Set or clear what an exam counts for in a scheme (``exam.manage``; FR-MRK-048): its term
    and component come from the scheme. 409 ``exam_locked``; 422 ``unknown_exam_type``,
    ``exam_type_taken``; 412 when ``If-Match`` is stale. Results are recomputed. Audited
    ``exam.assessment_set``."""
    out = service.set_exam_assessment(db, ctx, exam_id, body, expected_version=version)
    response.headers["ETag"] = etag(out.version)
    return out


@router.get("/sections/{section_id}/results", response_model=SectionResultsOut)
def section_results(
    ctx: ResultsReader,
    db: TenantDB,
    section_id: uuid.UUID,
    period: Annotated[
        str | None, Query(pattern=r"^(T[1-4]|annual)$", description="Default: the first term")
    ] = None,
) -> SectionResultsOut:
    """The section's computed term or annual results per student and subject with the grade
    (``marks.read`` or ``report_card.read`` in scope; FR-MRK-047). Derived from the marks, never
    typed; 404 for a section outside the caller's reach."""
    try:
        section = tenancy.get_section(db, section_id)
    except NotFound:
        raise NotFound("Section not found") from None
    if not scheme_service.can_read_results(ctx, section):
        raise NotFound("Section not found")
    return service.results_of_section(db, ctx, section, period)


# --- settings (FT-04) -----------------------------------------------------------------------------


@router.get("/report-cards/settings", response_model=ReportCardSettingsOut)
def report_card_settings(
    ctx: AnyReportCard, db: TenantDB, response: Response
) -> ReportCardSettingsOut:
    """The school's report-card settings (any report-card permission; FR-RC-004)."""
    out = report_cards.get_settings(db, ctx)
    response.headers["ETag"] = etag(out.version)
    return out


@router.put("/report-cards/settings", response_model=ReportCardSettingsOut)
def set_report_card_settings(
    ctx: Approver,
    db: TenantDB,
    body: ReportCardSettingsIn,
    version: OptionalIfMatch,
    response: Response,
) -> ReportCardSettingsOut:
    """Print the section rank or not (off by default) and choose the letterhead logo
    (``report_card.approve``: the principal; FR-RC-004, FR-RC-005). 412 when ``If-Match`` is
    stale. Audited ``report_card.settings_changed``."""
    out = report_cards.set_settings(db, ctx, body, expected_version=version)
    response.headers["ETag"] = etag(out.version)
    return out


# --- remarks --------------------------------------------------------------------------------------


@router.get("/sections/{section_id}/report-card-remarks", response_model=RemarksOut)
def report_card_remarks(
    ctx: RemarkReader, db: TenantDB, section_id: uuid.UUID, period: PeriodQuery
) -> RemarksOut:
    """The class teacher's remarks for the section and period (``report_card.remark`` or
    ``report_card.read`` in scope; FR-RC-009). 409 ``no_scheme``."""
    return report_cards.remarks(db, ctx, section_id, period)


@router.put("/sections/{section_id}/report-card-remarks", response_model=RemarksWriteOut)
def save_report_card_remarks(
    ctx: RemarkWriter, db: TenantDB, section_id: uuid.UUID, body: RemarksWrite
) -> RemarksWriteOut:
    """Save remarks, all or nothing (``report_card.remark`` in scope; FR-RC-008): typed, at most
    the configured length, no full Aadhaar numbers (422 ``remark_too_long``,
    ``aadhaar_full_number_rejected``, ``not_in_section``); 412 ``remarks_changed``; 409
    ``report_cards_approved``. Audited with counts only."""
    return report_cards.save_remarks(db, ctx, section_id, body)


# --- batches --------------------------------------------------------------------------------------


@router.get("/sections/{section_id}/report-cards/readiness", response_model=ReportCardReadinessOut)
def report_card_readiness(
    ctx: BatchReader, db: TenantDB, section_id: uuid.UUID, period: PeriodQuery
) -> ReportCardReadinessOut:
    """What generating the section's cards needs: the period's exams with papers here and
    whether each is locked, missing exam types and remarks written (FR-RC-011)."""
    return report_cards.readiness(db, ctx, section_id, period)


@router.post("/sections/{section_id}/report-cards", response_model=ReportCardBatchDetailOut)
def generate_report_cards(
    ctx: Generator, db: TenantDB, section_id: uuid.UUID, body: GenerateIn, idem: IdempotencyDep
) -> Response:
    """Generate (or regenerate) the section's cards for a period from LOCKED exams only
    (``report_card.generate``; FR-RC-011..FR-RC-013): 409 ``exams_not_locked``,
    ``no_locked_exams``, ``no_scheme``. Each card is frozen; the batch waits for the principal.
    Accepts ``Idempotency-Key``. Audited ``report_card.generated``."""
    return idem.run(
        db,
        body,
        lambda: report_cards.generate(db, ctx, section_id, body.period),
        status_code=200,
        headers=lambda out: {"ETag": etag(out.version)},
    )


@router.get("/report-card-batches", response_model=ReportCardBatchesOut)
def report_card_batches(
    ctx: AnyReportCard,
    db: TenantDB,
    academic_year_id: Annotated[
        uuid.UUID | None, Query(description="Default: the current academic year")
    ] = None,
) -> ReportCardBatchesOut:
    """Report-card batches in the sections the caller reaches (FR-RC-020)."""
    return report_cards.list_batches(db, ctx, academic_year_id)


@router.get("/report-card-batches/{batch_id}", response_model=ReportCardBatchDetailOut)
def report_card_batch(
    ctx: BatchReader, db: TenantDB, batch_id: uuid.UUID, response: Response
) -> ReportCardBatchDetailOut:
    """One batch with each card's PDF status (FR-RC-020). 404 outside the caller's reach."""
    out = report_cards.get_batch(db, ctx, batch_id)
    response.headers["ETag"] = etag(out.version)
    return out


@router.post("/report-card-batches/{batch_id}/approve", response_model=ReportCardBatchDetailOut)
def approve_report_cards(
    ctx: Approver, db: TenantDB, batch_id: uuid.UUID, version: OptionalIfMatch, response: Response
) -> ReportCardBatchDetailOut:
    """Approve and release the batch (``report_card.approve``: the principal; FR-RC-016): one
    PDF per card is made and kept as a document (a new version after a regeneration). 409
    ``already_approved``, ``exams_not_locked``; 412 when ``If-Match`` is stale. Audited."""
    out = report_cards.approve(db, ctx, batch_id, expected_version=version)
    response.headers["ETag"] = etag(out.version)
    return out


@router.get(
    "/report-card-batches/{batch_id}/print", response_class=HTMLResponse, responses=_PAGE_RESPONSES
)
def print_report_card_batch(ctx: BatchReader, db: TenantDB, batch_id: uuid.UUID) -> HTMLResponse:
    """Every card of the batch as A4 pages, marked DRAFT until approved (FR-RC-014). Audited."""
    page = report_cards.batch_print_page(db, ctx, batch_id)
    return _html(page, f"report-cards-{str(batch_id)[:8]}.html")


@router.get("/report-cards/{card_id}/print", response_class=HTMLResponse, responses=_PAGE_RESPONSES)
def print_report_card(ctx: BatchReader, db: TenantDB, card_id: uuid.UUID) -> HTMLResponse:
    """One card as an A4 page (FR-RC-014). Audited."""
    page = report_cards.card_print_page(db, ctx, card_id)
    return _html(page, f"report-card-{str(card_id)[:8]}.html")


@router.get("/report-cards/{card_id}/download-url", response_model=ReportCardDownloadOut)
def report_card_download_url(
    ctx: Downloader, db: TenantDB, card_id: uuid.UUID
) -> ReportCardDownloadOut:
    """A link to the card's PDF, valid for at most 5 minutes (``report_card.read`` in scope;
    FR-RC-022). 409 ``pdf_not_ready`` / ``document_not_ready``. Audited."""
    return report_cards.download_url(db, ctx, card_id)


@router.post("/report-cards/{card_id}/render", response_model=ReportCardOut)
def retry_report_card_pdf(ctx: Generator, db: TenantDB, card_id: uuid.UUID) -> ReportCardOut:
    """Make the card's PDF again after it failed (``report_card.generate``; FR-RC-018). 409
    ``not_approved``."""
    return report_cards.retry_render(db, ctx, card_id)


__all__ = ["router"]
