"""The "before exams" dues routes (docs/09 "Fees"; FR-FEE-143..151; lead decision D89). The
reminder wave's routes are in ``app.messaging.sends.api`` (they send WhatsApp messages).

Read-only. Every route declares ``finance.read`` school-wide (fee permissions are never
section-scoped, FR-FEE-024); class teachers hold no fee permission. While fees are off for the
school every route answers 404 ``module_hidden``. The only query parameter is the exam key
(``exam:<uuid>`` or ``calendar:<event key>``; no personal data in URLs). Information only: dues
never block a hall ticket, an exam, a report card or a TC (D16, FR-FEE-030).
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import HTMLResponse

from app.authz.context import UserContext
from app.authz.dependencies import TenantDB, require
from app.fees import service
from app.fees.exam_dues_schemas import EXAM_KEY_PATTERN, ExamChoicesOut, ExamDuesOut
from app.fees.templates import STYLE_CSP

router = APIRouter(prefix="/api/v1", tags=["fees"])

FinanceReader = Annotated[UserContext, Depends(require(service.READ, scope="school"))]
ExamKey = Annotated[str, Query(alias="exam", min_length=8, max_length=73, pattern=EXAM_KEY_PATTERN)]
_PAGE: dict[int | str, dict[str, Any]] = {
    200: {"content": {"text/html": {}}, "description": "A4 print page (no scripts)"}
}


def _page(page: str, filename: str) -> HTMLResponse:
    return HTMLResponse(
        page,
        headers={
            "Cache-Control": "no-store",
            "Content-Security-Policy": STYLE_CSP,
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": f'inline; filename="{filename}"',
        },
    )


@router.get("/fees/before-exams/exams", response_model=ExamChoicesOut)
def fee_before_exams_choices(ctx: FinanceReader, db: TenantDB) -> ExamChoicesOut:
    """The exams a "before exams" dues picture can be made for (``finance.read``): school exams
    of the current year and the board windows and own events of its portal calendar, soonest
    first. Calendar dates nobody confirmed are expectations."""
    return service.exam_choices(db, ctx)


@router.get("/fees/before-exams", response_model=ExamDuesOut)
def fee_before_exams(
    ctx: FinanceReader, db: TenantDB, exam_key: ExamKey, response: Response
) -> ExamDuesOut:
    """Fees due before one exam per section of its classes (``finance.read``): students and
    families with an overdue amount this year by days overdue, what falls due before the exam,
    and earlier-year dues apart (never in a reminder). Information only: dues never stop a child
    from sitting the exam. 404 for an exam that is not one of the choices."""
    response.headers["Cache-Control"] = "no-store"
    return service.exam_dues_view(db, ctx, exam_key)


@router.get("/fees/before-exams/print", response_class=HTMLResponse, responses=_PAGE)
def fee_before_exams_print(ctx: FinanceReader, db: TenantDB, exam_key: ExamKey) -> HTMLResponse:
    """The accountant's A4 list of students with fees due before the exam, by class and section
    then name, with amounts (``finance.read``). Audited."""
    return _page(service.exam_dues_list_page(db, ctx, exam_key), "fees-before-exam.html")


@router.get("/fees/before-exams/summary/print", response_class=HTMLResponse, responses=_PAGE)
def fee_before_exams_summary_print(
    ctx: FinanceReader, db: TenantDB, exam_key: ExamKey
) -> HTMLResponse:
    """The principal's A4 summary: counts of students and families with fees due per section,
    no names and no amounts (``finance.read``). Audited."""
    return _page(service.exam_dues_summary_page(db, ctx, exam_key), "fees-before-exam-counts.html")
