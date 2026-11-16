"""Attendance-shortage parent letter routes (docs/09 "Attendance letters"; FT-07;
FR-ATT-061..FR-ATT-080; US-4701..US-4705).

Issuing declares ``attendance_eligibility.manage`` school-wide (``Idempotency-Key``); the
register and the print views declare ``attendance_eligibility.read`` (class teachers: their
sections; the service answers 404 for any other). The register is append-only: there is no
update or delete route. The print views are self-contained A4 pages with their own
Content-Security-Policy (one hashed style block). The optional WhatsApp message is sent through
the messaging routes (``/attendance-letter-batches/{letter_batch_id}/whatsapp``).
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import HTMLResponse

from app.academics import attendance_letters as letters
from app.academics.attendance_letters_page import STYLE_CSP
from app.academics.attendance_letters_schemas import (
    AttendanceLetterBatchOut,
    AttendanceLetterOut,
    AttendanceLettersIn,
    AttendanceLettersOut,
)
from app.authz.context import UserContext
from app.authz.dependencies import TenantDB, require
from app.authz.http import IdempotencyDep

router = APIRouter(prefix="/api/v1", tags=["attendance and marks"])

Reader = Annotated[UserContext, Depends(require(letters.READ))]
Issuer = Annotated[UserContext, Depends(require(letters.MANAGE, scope="school"))]
_PAGE: dict[int | str, dict[str, Any]] = {
    200: {"content": {"text/html": {}}, "description": "A4 print page (no scripts)"}
}


def _page(body: str, filename: str) -> HTMLResponse:
    return HTMLResponse(
        body,
        headers={
            "Cache-Control": "no-store",
            "Content-Security-Policy": STYLE_CSP,
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": f'inline; filename="{filename}"',
        },
    )


@router.post(
    "/sections/{section_id}/attendance-letters",
    response_model=AttendanceLetterBatchOut,
    status_code=201,
)
def issue_attendance_letters(
    ctx: Issuer,
    db: TenantDB,
    section_id: uuid.UUID,
    body: AttendanceLettersIn,
    idem: IdempotencyDep,
) -> Response:
    """Issue a parent letter per chosen student of the section with today's figures
    (``attendance_eligibility.manage``; ``Idempotency-Key``): ``watch`` (close to the
    threshold), ``below_threshold`` or ``final_notice`` (below it, before the cut-off), and how
    the school delivers them (handed, posted, whatsapp). Nothing is sent. 404 section outside
    your reach; 422 ``eligibility_not_applied``, ``student_not_found``,
    ``letter_not_applicable``, ``after_cutoff``, ``duplicate_student``. Audited."""
    return idem.run(db, body, lambda: letters.issue_letters(db, ctx, section_id, body))


@router.get("/attendance-letters", response_model=AttendanceLettersOut)
def list_attendance_letters(  # noqa: PLR0917 - FastAPI query parameters
    ctx: Reader,
    db: TenantDB,
    academic_year_id: Annotated[
        uuid.UUID | None, Query(description="Academic year; default the current one")
    ] = None,
    section_id: Annotated[uuid.UUID | None, Query(description="Only this section")] = None,
    student_id: Annotated[uuid.UUID | None, Query(description="Only this student")] = None,
    batch_id: Annotated[
        uuid.UUID | None, Query(description="Only the letters of one issue")
    ] = None,
) -> AttendanceLettersOut:
    """The letter register, newest first: student, kind, %, days and as-of date, delivery, who
    issued it and when (``attendance_eligibility.read``; class teachers: their sections). 409
    ``no_current_year``."""
    return letters.list_letters(
        db, ctx, academic_year_id, section_id=section_id, student_id=student_id, batch_id=batch_id
    )


@router.get("/attendance-letters/{letter_id}", response_model=AttendanceLetterOut)
def get_attendance_letter(ctx: Reader, db: TenantDB, letter_id: uuid.UUID) -> AttendanceLetterOut:
    """One letter of the register (``attendance_eligibility.read``)."""
    return letters.get_letter(db, ctx, letter_id)


@router.get("/attendance-letters/{letter_id}/print", response_class=HTMLResponse, responses=_PAGE)
def print_attendance_letter(ctx: Reader, db: TenantDB, letter_id: uuid.UUID) -> HTMLResponse:
    """One letter as an A4 page with the school letterhead (``attendance_eligibility.read``).
    Audited."""
    return _page(letters.letter_page(db, ctx, letter_id), "attendance-letter.html")


@router.get(
    "/attendance-letter-batches/{letter_batch_id}/print",
    response_class=HTMLResponse,
    responses=_PAGE,
)
def print_attendance_letter_batch(
    ctx: Reader, db: TenantDB, letter_batch_id: uuid.UUID
) -> HTMLResponse:
    """Every letter of one issue (one section), one A4 page each in roll order
    (``attendance_eligibility.read``). Audited."""
    return _page(letters.batch_page(db, ctx, letter_batch_id), "attendance-letters.html")
