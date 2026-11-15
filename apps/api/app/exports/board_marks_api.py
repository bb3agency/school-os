"""Board marks and second exam check sheet routes (FT-10; FR-EXP-038..040, FR-EXP-047; docs/09
Exports).

Both downloads need ``export.board`` with a recent MFA sign-in (``step_up``); the service also
needs ``marks.read`` reaching the section (board marks) or ``student.read_basic`` (second exam),
404 outside it. Synchronous: one section is small. Audited like an export; nothing here changes
a record or submits anything to a board.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Query, Response

from app.authz.context import UserContext
from app.authz.dependencies import TenantDB, require
from app.exports import board_marks_sheets as sheets

router = APIRouter(prefix="/api/v1", tags=["exports"])

SheetDownloader = Annotated[
    UserContext, Depends(require(sheets.EXPORT_BOARD, scope="school", step_up=True))
]
ProfileKey = Annotated[str, Path(max_length=64, pattern=r"^[a-z0-9][a-z0-9-]{0,63}$")]
SectionQuery = Annotated[uuid.UUID, Query(description="Section of the current academic year")]
FormatQuery = Annotated[sheets.SheetFormat, Query(alias="format")]

_FILE: dict[int | str, dict[str, Any]] = {
    200: {
        "content": {
            "text/csv": {"schema": {"type": "string"}},
            sheets.XLSX_MIME: {"schema": {"type": "string", "format": "binary"}},
        },
        "description": "CSV or XLSX check sheet (DRAFT until final)",
    }
}


def _send(file: sheets.SheetFile) -> Response:
    return Response(
        content=file.content,
        media_type=file.media_type,
        headers={
            "Cache-Control": "no-store",
            "Content-Disposition": f'attachment; filename="{file.filename}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/exports/board-marks/{profile_key}/sheet", response_class=Response, responses=_FILE)
def board_marks_sheet(
    ctx: SheetDownloader,
    db: TenantDB,
    profile_key: ProfileKey,
    section_id: SectionQuery,
    fmt: FormatQuery = "xlsx",
) -> Response:
    """The board marks check sheet of one section in the portal's column order, one worksheet
    per subject (permission ``export.board`` with a recent MFA sign-in, 428
    ``step_up_required``; ``marks.read`` reaching the section, 404 otherwise). Final only when
    every component has an exam and every chosen exam is locked; else marked DRAFT. Marks out
    of range are left empty with the reason. Audited. 422 ``unknown_profile``,
    ``not_for_this_class``."""
    return _send(
        sheets.board_marks_sheet(db, ctx, profile_key=profile_key, section_id=section_id, fmt=fmt)
    )


@router.get("/exports/second-exam/{profile_key}/sheet", response_class=Response, responses=_FILE)
def second_exam_sheet(
    ctx: SheetDownloader,
    db: TenantDB,
    profile_key: ProfileKey,
    section_id: SectionQuery,
    fmt: FormatQuery = "xlsx",
) -> Response:
    """The CBSE Class X second exam list of one section: registered students and their
    subjects (permission ``export.board`` with a recent MFA sign-in; ``student.read_basic``
    reaching the section, 404 otherwise). DRAFT while a registered student has an issue.
    Audited. 422 ``unknown_profile``, ``not_for_this_class``."""
    return _send(
        sheets.second_exam_sheet(db, ctx, profile_key=profile_key, section_id=section_id, fmt=fmt)
    )
