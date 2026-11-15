"""Board attendance eligibility and condonation register routes (docs/09 "Board attendance
eligibility"; FT-07; FR-ATT-036..FR-ATT-060; US-4201..US-4205).

Reads declare ``attendance_eligibility.read`` (class teachers: their sections; the service
answers 404 for any other section). The window and the register declare
``attendance_eligibility.manage`` school-wide and the principal's recommendation
``attendance_eligibility.recommend``. Writes to an existing row take ``If-Match``; recording a
request accepts ``Idempotency-Key``. The print views are self-contained A4 pages with their own
Content-Security-Policy (one hashed style block). Information only: nothing here blocks an admit
card or an exam (owner decision D16).
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import HTMLResponse

from app.academics import eligibility
from app.academics.eligibility_page import STYLE_CSP
from app.academics.eligibility_schemas import (
    CondonationIn,
    CondonationOut,
    CondonationRecommendIn,
    CondonationsOut,
    CondonationStatus,
    CondonationStatusIn,
    CondonationUpdate,
    EligibilityOverviewOut,
    EligibilitySectionOut,
    EligibilitySettingsIn,
    EligibilitySettingsOut,
)
from app.authz.context import UserContext
from app.authz.dependencies import TenantDB, require
from app.authz.http import IdempotencyDep, IfMatch, etag

router = APIRouter(prefix="/api/v1", tags=["attendance and marks"])

Reader = Annotated[UserContext, Depends(require(eligibility.READ))]
Manager = Annotated[UserContext, Depends(require(eligibility.MANAGE, scope="school"))]
Recommender = Annotated[UserContext, Depends(require(eligibility.RECOMMEND, scope="school"))]
YearQuery = Annotated[uuid.UUID | None, Query(description="Academic year; default the current one")]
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


def _etag[M: (EligibilitySettingsOut, CondonationOut)](response: Response, item: M) -> M:
    response.headers["ETag"] = etag(item.version)
    return item


# --- window and classes ---------------------------------------------------------------------------


@router.get(
    "/academic-years/{year_id}/attendance-eligibility/settings",
    response_model=EligibilitySettingsOut,
)
def eligibility_settings(
    ctx: Reader, db: TenantDB, year_id: uuid.UUID, response: Response
) -> EligibilitySettingsOut:
    """The counting window, the classes the rule is shown for and the board's rule
    (``attendance_eligibility.read``; ``verified: false``). Before the school saves its own,
    the defaults with ``version`` 0. 404 for another school's year."""
    return _etag(response, eligibility.get_settings(db, ctx, year_id))


@router.put(
    "/academic-years/{year_id}/attendance-eligibility/settings",
    response_model=EligibilitySettingsOut,
)
def save_eligibility_settings(
    *,
    ctx: Manager,
    db: TenantDB,
    year_id: uuid.UUID,
    body: EligibilitySettingsIn,
    expected: IfMatch,
    response: Response,
) -> EligibilitySettingsOut:
    """Save the window (the board's attendance cut-off) and the classes
    (``attendance_eligibility.manage``; If-Match, 0 for the first save). 412
    ``eligibility_settings_changed``; 422 ``window_outside_year``, ``window_end_before_start``,
    ``class_not_allowed``, ``board_class_required``."""
    return _etag(
        response, eligibility.set_settings(db, ctx, year_id, body, expected_version=expected)
    )


# --- the lists ------------------------------------------------------------------------------------


@router.get("/attendance-eligibility", response_model=EligibilityOverviewOut)
def eligibility_overview(
    ctx: Reader, db: TenantDB, academic_year_id: YearQuery = None
) -> EligibilityOverviewOut:
    """Counts per section (eligible, close to the line, below now, cannot reach, no days) for
    the board classes the caller reaches (``attendance_eligibility.read``). Information only.
    409 ``no_current_year``."""
    return eligibility.overview(db, ctx, academic_year_id)


@router.get("/sections/{section_id}/attendance-eligibility", response_model=EligibilitySectionOut)
def section_eligibility(
    ctx: Reader,
    db: TenantDB,
    section_id: uuid.UUID,
    below_only: Annotated[bool, Query(description="Only students below the threshold")] = False,
) -> EligibilitySectionOut:
    """Each student's attendance against the threshold: days counted, attended, %, the best %
    still possible at the cut-off, the days still needed, the status and any condonation
    request (``attendance_eligibility.read``; class teachers: their sections, 404 for
    others)."""
    return eligibility.section_eligibility(db, ctx, section_id, below_only=below_only)


@router.get(
    "/sections/{section_id}/attendance-eligibility/print",
    response_class=HTMLResponse,
    responses=_PAGE,
)
def section_eligibility_print(
    ctx: Reader,
    db: TenantDB,
    section_id: uuid.UUID,
    below_only: Annotated[bool, Query(description="Only students below the threshold")] = False,
) -> HTMLResponse:
    """The section's A4 eligibility sheet with signature lines (``attendance_eligibility.read``).
    Audited."""
    return _page(
        eligibility.sheet_page(db, ctx, section_id, below_only=below_only),
        "attendance-eligibility.html",
    )


# --- condonation register -------------------------------------------------------------------------


@router.get("/attendance-condonations", response_model=CondonationsOut)
def list_condonations(
    ctx: Reader,
    db: TenantDB,
    academic_year_id: YearQuery = None,
    status: Annotated[
        list[CondonationStatus] | None, Query(max_length=5, description="Only these statuses")
    ] = None,
) -> CondonationsOut:
    """The year's condonation requests, newest first (``attendance_eligibility.read``; class
    teachers: their sections). 409 ``no_current_year``."""
    return eligibility.list_condonations(db, ctx, academic_year_id, status)


@router.get("/attendance-condonations/print", response_class=HTMLResponse, responses=_PAGE)
def condonations_print(
    ctx: Reader, db: TenantDB, academic_year_id: YearQuery = None
) -> HTMLResponse:
    """The year's condonation register as an A4 page (``attendance_eligibility.read``).
    Audited."""
    return _page(eligibility.register_page(db, ctx, academic_year_id), "condonation-register.html")


@router.post("/attendance-condonations", response_model=CondonationOut, status_code=201)
def record_condonation(
    ctx: Manager, db: TenantDB, body: CondonationIn, idem: IdempotencyDep
) -> Response:
    """Record a condonation request as a draft (``attendance_eligibility.manage``): reason
    category, optional supporting document (an ``evidence`` upload) and note (never for a
    medical reason). 422 ``student_not_found``, ``unknown_reason``, ``note_not_allowed``,
    ``document_not_found``, ``aadhaar_full_number_rejected``; 409 ``condonation_exists``,
    ``no_current_year``. Accepts ``Idempotency-Key``."""
    return idem.run(
        db,
        body,
        lambda: eligibility.record_condonation(db, ctx, body),
        headers=lambda item: {"ETag": etag(item.version)},
    )


@router.get("/attendance-condonations/{condonation_id}", response_model=CondonationOut)
def get_condonation(
    ctx: Reader, db: TenantDB, condonation_id: uuid.UUID, response: Response
) -> CondonationOut:
    """One condonation request (``attendance_eligibility.read``)."""
    return _etag(response, eligibility.get_condonation(db, ctx, condonation_id))


@router.put("/attendance-condonations/{condonation_id}", response_model=CondonationOut)
def update_condonation(
    *,
    ctx: Manager,
    db: TenantDB,
    condonation_id: uuid.UUID,
    body: CondonationUpdate,
    expected: IfMatch,
    response: Response,
) -> CondonationOut:
    """Change a draft request (``attendance_eligibility.manage``; If-Match). 409
    ``condonation_not_draft``; 412 ``condonation_changed``; 422 as for recording."""
    return _etag(
        response,
        eligibility.update_condonation(db, ctx, condonation_id, body, expected_version=expected),
    )


@router.post(
    "/attendance-condonations/{condonation_id}/recommendation", response_model=CondonationOut
)
def recommend_condonation(
    *,
    ctx: Recommender,
    db: TenantDB,
    condonation_id: uuid.UUID,
    body: CondonationRecommendIn,
    expected: IfMatch,
    response: Response,
) -> CondonationOut:
    """The principal recommends a draft request, or not (``attendance_eligibility.recommend``;
    If-Match). 409 ``condonation_not_draft``; 412 ``condonation_changed``."""
    return _etag(
        response,
        eligibility.recommend_condonation(db, ctx, condonation_id, body, expected_version=expected),
    )


@router.post("/attendance-condonations/{condonation_id}/status", response_model=CondonationOut)
def condonation_status(
    *,
    ctx: Manager,
    db: TenantDB,
    condonation_id: uuid.UUID,
    body: CondonationStatusIn,
    expected: IfMatch,
    response: Response,
) -> CondonationOut:
    """Record that the request was sent to the board, accepted or rejected by it, or withdrawn
    (``attendance_eligibility.manage``; If-Match). SchoolOS sends nothing to the board. 409
    ``invalid_transition``, ``recommendation_missing``; 412 ``condonation_changed``; 422
    ``future_date``, ``decided_before_sent``."""
    return _etag(
        response,
        eligibility.set_condonation_status(
            db, ctx, condonation_id, body, expected_version=expected
        ),
    )
