"""A section's hall tickets as one PDF on the print workers (wave F10; ADR-0074; FR-EXM-030,
FR-EXM-031).

``app.academics`` builds the page (``academics.service.hall_tickets_document``, the same page as
the HTML print view) and checks the caller's reach; this module queues it as a module document
of kind ``hall_tickets`` and serves its state and download link. Academics never imports
``app.exports`` (the knowledge layering and the platform print contracts stay intact). Hall
tickets never check fees (owner decision D16).
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from typing import Any, Final, cast

from sqlalchemy.orm import Session

from app.academics import service as academics
from app.academics.exam_schemas import HallTicketDownloadOut, HallTicketFileOut
from app.authz.context import UserContext
from app.core.errors import NotFound, ValidationFailed
from app.core.pdf import PrintDocument
from app.exports import service as exports

KIND: Final = exports.HALL_TICKETS
READ: Final = academics.EXAM_SCHEDULE_READ


def _file_out(state: exports.ModuleDocumentState) -> HallTicketFileOut:
    status = "expired" if state.files_deleted and state.status == "ready" else state.status
    return HallTicketFileOut(
        export_id=state.id,
        status=cast(Any, status),
        error_code=state.error_code,
        created_at=state.created_at,
        finished_at=state.finished_at,
        expires_at=state.expires_at,
    )


def request_pdf(
    session: Session, ctx: UserContext, exam_id: uuid.UUID, section_id: uuid.UUID
) -> HallTicketFileOut:
    """Queue the section's hall tickets as one PDF (``exam.schedule.read`` in the section's
    scope; FR-EXM-030). Errors: 404; 422 ``no_students``, ``too_many_students``. Audit
    ``export.requested`` in this transaction."""
    students = academics.hall_ticket_students(session, ctx, exam_id, section_id)
    scope = {"exam_id": str(exam_id), "section_id": str(section_id)}
    state = exports.request_module_document(
        session, ctx, kind=KIND, scope=scope, student_ids=students, details=scope
    )
    return _file_out(state)


def _file(session: Session, ctx: UserContext, export_id: uuid.UUID) -> exports.ModuleDocumentState:
    state = exports.module_document_state(session, export_id, kind=KIND)
    if state is None:
        raise NotFound("File not found")
    scope = exports.module_document_scope(session, export_id)
    try:
        academics.hall_ticket_students(
            session,
            ctx,
            uuid.UUID(str(scope.get("exam_id"))),
            uuid.UUID(str(scope.get("section_id"))),
        )
    except (ValueError, NotFound):
        raise NotFound("File not found") from None
    except ValidationFailed:
        pass  # the section emptied since: the file is still the caller's to see
    return state


def file_state(session: Session, ctx: UserContext, export_id: uuid.UUID) -> HallTicketFileOut:
    """The PDF's state (``exam.schedule.read`` for its section; FR-EXM-031)."""
    return _file_out(_file(session, ctx, export_id))


def download(session: Session, ctx: UserContext, export_id: uuid.UUID) -> HallTicketDownloadOut:
    """A link (5 minutes) to the ready PDF (FR-EXM-031). Errors: 409 ``export_not_ready``,
    ``export_failed``, ``export_expired``. Audit ``export.downloaded``."""
    _file(session, ctx, export_id)
    out = exports.module_document_download_url(
        session, export_id, kind=KIND, filename_stem="hall-tickets"
    )
    return HallTicketDownloadOut(
        url=out.url, expires_at=out.expires_at, filename=out.filename, content_type=out.content_type
    )


def _build(session: Session, ctx: UserContext, scope: Mapping[str, Any]) -> exports.ModuleDocument:
    """Worker: the section's hall tickets with the requester's current reach."""
    try:
        html, filename = academics.hall_tickets_document(
            session,
            ctx,
            uuid.UUID(str(scope.get("exam_id"))),
            uuid.UUID(str(scope.get("section_id"))),
        )
    except (ValueError, NotFound, ValidationFailed):
        raise exports.ModuleDocumentStop("not_found") from None
    return exports.ModuleDocument(document=PrintDocument(html=html), parts=(), filename=filename)


exports.register_module_document(KIND, permissions=(READ,), builder=_build)


__all__ = ["KIND", "download", "file_state", "request_pdf"]
