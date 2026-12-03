"""Counter entry routes: the next admission number, the same-child and same-family check, and
several details of one child at once (FR-FIT-005..FR-FIT-008; docs/09 Students)."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Response

from app.authz.context import UserContext
from app.authz.dependencies import TenantDB, require
from app.authz.http import IdempotencyDep, IfMatch, etag
from app.students import entry
from app.students import service as students
from app.students.api import AadhaarGuard
from app.students.entry_schemas import (
    DetailsIn,
    DetailsRecorded,
    EntryCheckIn,
    EntryCheckOut,
    NextNumberOut,
)

router = APIRouter(prefix="/api/v1", tags=["students"])

Creator = Annotated[UserContext, Depends(require("student.create", scope="school"))]
Updater = Annotated[UserContext, Depends(require(students.UPDATE))]


@router.get("/students/next-admission-number", response_model=NextNumberOut)
def next_admission_number(ctx: Creator, db: TenantDB) -> NextNumberOut:
    """The next number of the admission register's latest series, to check against the paper
    register (permission ``student.create``, school-wide). Nothing is reserved: two people may be
    offered the same number, and saving it twice is refused (409 ``duplicate_admission_no``)."""
    return entry.next_admission_number(db)


@router.post("/students/entry-check", response_model=EntryCheckOut)
def check_entry(
    ctx: Updater, _aadhaar: AadhaarGuard, db: TenantDB, body: EntryCheckIn
) -> EntryCheckOut:
    """While a child or a parent is typed in: records that may be the same child (current or
    former), and families it may belong to: parents of children here with one of these mobile
    numbers, or with both parents' names the same (permission ``student.update_nonidentity``;
    only children the caller may read). Suggestions only. Read-only, not audited; no phone number
    is answered."""
    return entry.check_entry(db, ctx, body)


@router.post("/students/{student_id}/details", response_model=DetailsRecorded, status_code=201)
def record_details(
    *,
    ctx: Updater,
    _aadhaar: AadhaarGuard,
    db: TenantDB,
    student_id: uuid.UUID,
    body: DetailsIn,
    version: IfMatch,
    idem: IdempotencyDep,
) -> Response:
    """Record several details of one child together, each with its source (permission
    ``student.update_nonidentity``; ``If-Match``; accepts ``Idempotency-Key``). All or none: field
    errors are named ``values.<n>.value``. An identity field the admission register already has
    needs a correction request (403 ``identity_change_required``)."""
    return idem.run(
        db,
        body,
        lambda: entry.record_details(db, ctx, student_id, body, expected_version=version),
        headers=lambda r: {"ETag": etag(r.student_version)},
    )
