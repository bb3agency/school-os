"""Contact update request routes (FP-06; FR-MSG-076..085; docs/09 §4 "Messaging"; ADR-0043
amendment of 2026-11-15).

``messaging.optin.record`` prints slips and decides requests (the service applies the student
scope per guardian; approving also needs ``student.update_nonidentity``); ``message.read`` reads
the "numbers to check" list. On a dedicated host or with messaging off every route answers
``404 module_unavailable``.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import HTMLResponse

from app.authz.context import UserContext
from app.authz.dependencies import TenantDB, require
from app.authz.http import IfMatch, etag
from app.messaging.config import OptinCategory
from app.messaging.contacts import service
from app.messaging.contacts.schemas import (
    ContactChangeOut,
    ContactChangePage,
    ContactChangeRejectIn,
    ContactChangeStatus,
    NumbersToCheckOut,
)
from app.messaging.contacts.slips import STYLE_CSP

router = APIRouter(tags=["messaging"])

Recorder = Annotated[UserContext, Depends(require(service.RECORD))]
Reader = Annotated[UserContext, Depends(require(service.READ))]

_UNAVAILABLE: dict[int | str, dict[str, Any]] = {
    404: {"description": "``module_unavailable`` on a dedicated host or with messaging off."}
}


@router.get(
    "/guardians/{guardian_id}/contact-change-slip",
    response_class=HTMLResponse,
    responses={
        200: {"content": {"text/html": {}}, "description": "Print-ready A4 slip"},
        **_UNAVAILABLE,
    },
)
def contact_change_slip(
    ctx: Recorder,
    db: TenantDB,
    guardian_id: uuid.UUID,
    categories: Annotated[
        list[OptinCategory],
        Query(
            min_length=1,
            max_length=3,
            description="Categories the new number is opted into once the office approves.",
        ),
    ],
) -> HTMLResponse:
    """Print a "change of number" slip for one guardian: a new single-use code (valid 14 days)
    the parent sends as ``JOIN <code>`` from the new WhatsApp number, the last four digits of
    the number the school has now, a QR code for the school's WhatsApp number (FR-MSG-077,
    FR-MSG-078; ``messaging.optin.record``, the guardian's student in scope). The guardian's
    older unused slip stops working. Errors: 404; 409 ``contact_changes_off``,
    ``messaging_not_connected``. Audited."""
    page = service.slip(db, ctx, guardian_id, list(dict.fromkeys(categories)))
    return HTMLResponse(
        page,
        headers={
            "Cache-Control": "no-store",
            "Content-Security-Policy": STYLE_CSP,
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": 'inline; filename="whatsapp-change-of-number.html"',
        },
    )


@router.get("/messaging/contact-changes", response_model=ContactChangePage, responses=_UNAVAILABLE)
def list_contact_changes(
    ctx: Recorder,
    db: TenantDB,
    status: Annotated[
        ContactChangeStatus | Literal["all"],
        Query(description="Default ``pending``; ``all`` lists every status."),
    ] = "pending",
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> ContactChangePage:
    """Change-of-number slips and requests, newest first (FR-MSG-081; ``messaging.optin.record``;
    class teachers: guardians of their sections' students). Each item: the guardian and the
    students the reader may read, both numbers as their last four digits only, whether another
    guardian already has the new number, dates and the decision."""
    return service.list_changes(db, ctx, None if status == "all" else status, limit)


@router.post(
    "/messaging/contact-changes/{change_id}:approve",
    response_model=ContactChangeOut,
    responses=_UNAVAILABLE,
)
def approve_contact_change(
    ctx: Recorder, db: TenantDB, change_id: uuid.UUID, version: IfMatch, response: Response
) -> ContactChangeOut:
    """Approve a pending request (FR-MSG-082; ``messaging.optin.record`` and
    ``student.update_nonidentity`` for every student of the guardian; ``If-Match``). In one
    transaction: the guardian's phone becomes the new number (audited ``guardian.updated``),
    their open parent links are revoked, the slip's categories are opted in for the new number
    (``whatsapp_join``), and a confirmation is sent to it. Errors: 403
    ``guardian_update_not_allowed``, ``guardian_shared_out_of_scope``; 404; 409
    ``contact_change_not_pending``, ``contact_change_stale``; 412."""
    out = service.approve(db, ctx, change_id, expected_version=version)
    response.headers["ETag"] = etag(out.version)
    return out


@router.post(
    "/messaging/contact-changes/{change_id}:reject",
    response_model=ContactChangeOut,
    responses=_UNAVAILABLE,
)
def reject_contact_change(
    *,
    ctx: Recorder,
    db: TenantDB,
    change_id: uuid.UUID,
    body: ContactChangeRejectIn,
    version: IfMatch,
    response: Response,
) -> ContactChangeOut:
    """Reject a pending request with a reason code (FR-MSG-082; ``messaging.optin.record``;
    ``If-Match``): the guardian record is not touched and the new number is erased. Errors:
    404; 409 ``contact_change_not_pending``; 412."""
    out = service.reject(db, ctx, change_id, body, expected_version=version)
    response.headers["ETag"] = etag(out.version)
    return out


@router.get("/messaging/numbers-to-check", response_model=NumbersToCheckOut, responses=_UNAVAILABLE)
def numbers_to_check(ctx: Reader, db: TenantDB) -> NumbersToCheckOut:
    """Guardians whose current number looks wrong from the delivery log (FR-MSG-084;
    ``message.read``, class teachers: their sections): the last message failed because the
    number is not on WhatsApp, or the last three finished messages all failed. Each item: the
    guardian and students the reader may read, the number's last four digits, the reason, how
    many messages failed and when, and an open change-of-number slip or request. Not audited."""
    return service.numbers_to_check(db, ctx)


__all__ = ["router"]
