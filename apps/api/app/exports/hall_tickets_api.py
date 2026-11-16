"""Hall-ticket PDF routes (docs/09 "Exam schedule and seating"; ADR-0074; FR-EXM-030,
FR-EXM-031).

Each declares ``exam.schedule.read``; the academics service checks the section per object
(class teachers: their sections; 404 outside them). Queuing accepts ``Idempotency-Key``. Hall
tickets never check fees (owner decision D16).
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Response

from app.academics.exam_schemas import HallTicketDownloadOut, HallTicketFileOut
from app.authz.context import UserContext
from app.authz.dependencies import TenantDB, require
from app.authz.http import IdempotencyDep
from app.exports import hall_tickets as service

router = APIRouter(prefix="/api/v1", tags=["exam schedule and seating"])

Reader = Annotated[UserContext, Depends(require(service.READ))]


@router.post(
    "/exams/{exam_id}/sections/{section_id}/hall-tickets/pdf",
    response_model=HallTicketFileOut,
    status_code=202,
)
def request_hall_tickets_pdf(
    ctx: Reader, db: TenantDB, exam_id: uuid.UUID, section_id: uuid.UUID, idem: IdempotencyDep
) -> Response:
    """Make the section's hall tickets as one PDF on the print workers (``exam.schedule.read``
    in the section's scope; ``Idempotency-Key``). Errors: 422 ``no_students``,
    ``too_many_students``. Audited ``export.requested``."""
    return idem.run(
        db, None, lambda: service.request_pdf(db, ctx, exam_id, section_id), status_code=202
    )


@router.get("/hall-ticket-files/{export_id}", response_model=HallTicketFileOut)
def hall_tickets_file(ctx: Reader, db: TenantDB, export_id: uuid.UUID) -> HallTicketFileOut:
    """The hall-ticket PDF's state (``exam.schedule.read`` for its section)."""
    return service.file_state(db, ctx, export_id)


@router.get("/hall-ticket-files/{export_id}/download-url", response_model=HallTicketDownloadOut)
def hall_tickets_download(
    ctx: Reader, db: TenantDB, export_id: uuid.UUID, response: Response
) -> HallTicketDownloadOut:
    """A link (5 minutes) to the ready PDF (``exam.schedule.read`` for its section). Errors:
    409 ``export_not_ready``, ``export_failed``, ``export_expired``. Audited."""
    response.headers["Cache-Control"] = "no-store"
    return service.download(db, ctx, export_id)
