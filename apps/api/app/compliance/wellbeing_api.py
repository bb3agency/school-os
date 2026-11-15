"""Student wellbeing guidelines routes (docs/09 "Student wellbeing guidelines"; FR-WEL-001..030).

Reads declare ``require(compliance.read)``, writes ``require(compliance.manage)``, school-wide.
Writes to an existing row take ``If-Match`` (the profile ``W/"0"`` before its first save);
creating one accepts ``Idempotency-Key``. Another school's row is 404 (RLS). School-level
records only: the per-student referral register is ``/api/v1/wellbeing/*`` (ADR-0062).
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any, Final, Literal

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import HTMLResponse

from app.authz.context import UserContext
from app.authz.dependencies import TenantDB, require
from app.authz.http import IdempotencyDep, IfMatch, etag
from app.compliance import wellbeing
from app.compliance.wellbeing_page import NOTICE_CSP, STYLE_CSP
from app.compliance.wellbeing_schemas import (
    ConfirmationCreate,
    DutyStatusOut,
    ProfileUpdate,
    ServiceCreate,
    ServiceUpdate,
    SessionCreate,
    WellbeingOverviewOut,
    WellbeingProfileOut,
    WellbeingServiceOut,
    WellbeingSessionOut,
    WellbeingSessionsOut,
)

router = APIRouter(prefix="/api/v1/compliance/wellbeing", tags=["compliance"])

Reader = Annotated[UserContext, Depends(require(wellbeing.READ, scope="school"))]
Manager = Annotated[UserContext, Depends(require(wellbeing.MANAGE, scope="school"))]

_HTML: Final[dict[int | str, dict[str, Any]]] = {
    200: {"content": {"text/html": {}}, "description": "Print-ready A4 page"}
}


def _html(page: str, name: str, csp: str) -> HTMLResponse:
    return HTMLResponse(
        page,
        headers={
            "Cache-Control": "no-store",
            "Content-Security-Policy": csp,
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": f'inline; filename="{name}"',
        },
    )


def _etag[M: (WellbeingServiceOut, WellbeingSessionOut, WellbeingProfileOut)](
    response: Response, item: M
) -> M:
    response.headers["ETag"] = etag(item.version)
    return item


@router.get("", response_model=WellbeingOverviewOut)
def get_wellbeing(ctx: Reader, db: TenantDB) -> WellbeingOverviewOut:
    """The "Student wellbeing guidelines" checklist: each duty of the Supreme Court's
    guidelines with its state and the evidence SchoolOS holds, the counsellor and referral
    services, the training and parent sessions and the catalogue (``verified: false``).
    Permission ``compliance.read``."""
    return wellbeing.overview(db, ctx)


@router.put("/profile", response_model=WellbeingProfileOut)
def put_profile(
    ctx: Manager, db: TenantDB, body: ProfileUpdate, version: IfMatch, response: Response
) -> WellbeingProfileOut:
    """Residential or not, the mental health policy (a policy-library entry) and the grievance
    contact (permission ``compliance.manage``; ``If-Match``, ``W/"0"`` before the first save).
    Errors: 412 stale, 422 ``policy_not_found``, ``grievance_contact_not_active``."""
    return _etag(response, wellbeing.update_profile(db, ctx, body, expected_version=version))


@router.post("/services", response_model=WellbeingServiceOut, status_code=201)
def add_service(ctx: Manager, db: TenantDB, body: ServiceCreate, idem: IdempotencyDep) -> Response:
    """Add a counsellor, service, hospital or helpline with its public number (permission
    ``compliance.manage``). Errors (422): ``counsellor_member_not_allowed``,
    ``counsellor_not_active``, ``date_in_future``, ``phone_required``,
    ``aadhaar_full_number_rejected``. Accepts ``Idempotency-Key``."""
    return idem.run(
        db,
        body,
        lambda: wellbeing.add_service(db, ctx, body),
        headers=lambda item: {"ETag": etag(item.version)},
    )


@router.put("/services/{service_id}", response_model=WellbeingServiceOut)
def put_service(
    *,
    ctx: Manager,
    db: TenantDB,
    service_id: uuid.UUID,
    body: ServiceUpdate,
    version: IfMatch,
    response: Response,
) -> WellbeingServiceOut:
    """Correct a service (permission ``compliance.manage``, ``If-Match``). Errors: 409
    ``service_removed``, 412 stale, 422 as when adding."""
    return _etag(
        response, wellbeing.update_service(db, ctx, service_id, body, expected_version=version)
    )


@router.post("/services/{service_id}:remove", response_model=WellbeingServiceOut)
def remove_service(
    ctx: Manager, db: TenantDB, service_id: uuid.UUID, version: IfMatch, response: Response
) -> WellbeingServiceOut:
    """Remove a service the school no longer uses (kept; permission ``compliance.manage``,
    ``If-Match``). Errors: 409 ``service_removed``, 412 stale."""
    return _etag(response, wellbeing.remove_service(db, ctx, service_id, expected_version=version))


@router.get("/sessions", response_model=WellbeingSessionsOut)
def list_sessions(
    ctx: Reader,
    db: TenantDB,
    audience: Annotated[Literal["staff", "parents"] | None, Query()] = None,
) -> WellbeingSessionsOut:
    """Staff training and parent sessions, newest first (at most 200). Permission
    ``compliance.read``."""
    return wellbeing.sessions(db, ctx, audience=audience)


@router.post("/sessions", response_model=WellbeingSessionOut, status_code=201)
def record_session(
    ctx: Manager, db: TenantDB, body: SessionCreate, idem: IdempotencyDep
) -> Response:
    """Log a staff training session (signed-in staff who attended) or a parent session (a head
    count; never names). Permission ``compliance.manage``. Errors (422): ``unknown_topic``,
    ``topic_label_required``, ``topic_label_not_allowed``, ``held_in_future``,
    ``attendees_not_allowed``, ``parents_count_not_allowed``, ``attendee_not_active``,
    ``document_not_found``, ``aadhaar_full_number_rejected``. Accepts ``Idempotency-Key``."""
    return idem.run(
        db,
        body,
        lambda: wellbeing.record_session(db, ctx, body),
        headers=lambda item: {"ETag": etag(item.version)},
    )


@router.post("/sessions/{session_id}:remove", response_model=WellbeingSessionOut)
def remove_session(
    ctx: Manager, db: TenantDB, session_id: uuid.UUID, version: IfMatch, response: Response
) -> WellbeingSessionOut:
    """Remove a session logged by mistake (kept; permission ``compliance.manage``,
    ``If-Match``). Errors: 409 ``session_removed``, 412 stale."""
    return _etag(response, wellbeing.remove_session(db, ctx, session_id, expected_version=version))


@router.post("/confirmations", response_model=DutyStatusOut, status_code=201)
def confirm_duty(
    ctx: Manager, db: TenantDB, body: ConfirmationCreate, idem: IdempotencyDep
) -> Response:
    """Confirm, with a date, a duty SchoolOS cannot see (helplines displayed, no segregation by
    marks, annual report sent, ...); it counts for a year. Append-only. Permission
    ``compliance.manage``. Errors (422): ``unknown_duty``, ``confirmation_not_needed``,
    ``confirmed_in_future``, ``document_not_found``, ``aadhaar_full_number_rejected``. Accepts
    ``Idempotency-Key``."""
    return idem.run(db, body, lambda: wellbeing.confirm(db, ctx, body))


@router.get("/print", response_class=HTMLResponse, responses=_HTML)
def print_checklist(ctx: Reader, db: TenantDB) -> HTMLResponse:
    """The checklist as an A4 print page for inspection: duties, states and evidence, services,
    sessions (dates, topics, head counts; no names) and sign-offs. Permission
    ``compliance.read``; audited ``compliance.wellbeing.printed``."""
    return _html(wellbeing.checklist_page(db, ctx), "wellbeing-checklist.html", STYLE_CSP)


@router.get("/helplines/print", response_class=HTMLResponse, responses=_HTML)
def print_helplines(ctx: Reader, db: TenantDB) -> HTMLResponse:
    """The helpline notice (A4) for classrooms, common areas and hostels: the numbers marked
    "on the notice". Permission ``compliance.read``."""
    return _html(wellbeing.helplines_page(db), "helpline-notice.html", NOTICE_CSP)


@router.get("/policy-template", response_class=HTMLResponse, responses=_HTML)
def print_policy_template(ctx: Reader, db: TenantDB) -> HTMLResponse:
    """The mental health policy template (A4; ``verified: false``) to adapt, sign, upload to
    Documents and add to the policy library. Permission ``compliance.read``."""
    return _html(
        wellbeing.policy_template_page(db), "mental-health-policy-template.html", STYLE_CSP
    )
