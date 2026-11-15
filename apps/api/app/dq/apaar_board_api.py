"""APAAR on board forms routes (FR-APC-008..FR-APC-020; docs/09 Data quality).

Every route declares ``require(dq.readiness.read)``; the service limits everything to the
students the caller reaches with ``student.read_basic`` and ``dq.readiness.read`` (class
teachers: their sections). A section outside that reach, or of another school, is 404. No route
changes a record (invariant 6); the APAAR ID itself is never returned.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from fastapi.responses import HTMLResponse

from app.authz.context import UserContext
from app.authz.dependencies import TenantDB, require
from app.dq import apaar_board_service as service
from app.dq.apaar_board_page import STYLE_CSP
from app.dq.apaar_board_schemas import ApaarBoardSectionStudentsOut, ApaarBoardSummaryOut

router = APIRouter(prefix="/api/v1", tags=["data-quality"])

Reader = Annotated[UserContext, Depends(require(service.READ))]

_PAGE_HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": STYLE_CSP,
    "X-Content-Type-Options": "nosniff",
}
_PAGE_RESPONSES: dict[int | str, dict[str, Any]] = {
    200: {"content": {"text/html": {}}, "description": "Print-ready A4 list"}
}


@router.get("/dq/apaar-board", response_model=ApaarBoardSummaryOut)
def apaar_board_summary(ctx: Reader, db: TenantDB) -> ApaarBoardSummaryOut:
    """APAAR on board forms: per section of the classes whose board form asks for the APAAR ID
    (CBSE registration and LOC, Classes IX-XII; ``verified: false``), the students in your
    reach, those with a verified APAAR ID, ready, would block the form, to check and refused,
    plus students per reason; the school's other boards are listed as not applicable
    (permission ``dq.readiness.read``). Counts only."""
    return service.summary(db, ctx)


@router.get("/sections/{section_id}/apaar-board", response_model=ApaarBoardSectionStudentsOut)
def apaar_board_section(
    ctx: Reader, db: TenantDB, section_id: uuid.UUID
) -> ApaarBoardSectionStudentsOut:
    """The students of one section, worst first, each with the reasons the board form would
    reject them (no APAAR ID, consent pending, ID not 12 digits or on two records, UDISE+ and
    Aadhaar-as-printed differ), the owner and the fix flows; refusals are shown as refusals
    (permission ``dq.readiness.read``; 404 outside your reach). Never a value or an ID."""
    return service.section_students(db, ctx, section_id)


@router.get("/dq/apaar-board/print", response_class=HTMLResponse, responses=_PAGE_RESPONSES)
def apaar_board_print(
    ctx: Reader, db: TenantDB, section_id: uuid.UUID | None = None
) -> HTMLResponse:
    """The list as a print-ready A4 page, for one section or every board class in your reach:
    the counts per section and every student who is not ready with reason, owner and next action
    (permission ``dq.readiness.read``; a section outside your reach: 404). Audited
    (``dq.apaar_board.printed``). 409 ``nothing_to_print`` or ``too_many_students``."""
    page = service.print_list(db, ctx, section_id=section_id)
    return HTMLResponse(
        page,
        headers={**_PAGE_HEADERS, "Content-Disposition": 'inline; filename="apaar-board.html"'},
    )
