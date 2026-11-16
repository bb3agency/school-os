"""CBSE senior secondary routes (wave F9; ADR-0071; FR-SNR-011..FR-SNR-035; docs/09 Students).

Every route declares its permission with ``require()``; the service applies the caller's scope
per student (404 outside it, never revealing other schools' rows). Stream setup needs
``tenant.structure.manage`` with a school-wide grant; the subject choices need
``student.update_nonidentity`` (C2, no change request).
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status

from app.authz.context import UserContext
from app.authz.dependencies import TenantDB, require
from app.authz.http import IdempotencyDep, IfMatch, etag
from app.students import senior
from app.students import service as students
from app.students.api import AadhaarGuard
from app.students.senior_schemas import (
    PrecheckOut,
    SeniorCatalogueOut,
    SeniorClass,
    SeniorGridOut,
    SeniorSaveIn,
    SeniorSaveOut,
    StreamCreateIn,
    StreamListOut,
    StreamOut,
    StreamUpdateIn,
)

router = APIRouter(prefix="/api/v1", tags=["students"])

Reader = Annotated[UserContext, Depends(require(students.READ))]
Updater = Annotated[UserContext, Depends(require(students.UPDATE))]
StreamManager = Annotated[UserContext, Depends(require(senior.STRUCTURE_MANAGE, scope="school"))]


@router.get("/senior-secondary/catalogue", response_model=SeniorCatalogueOut)
def senior_catalogue(ctx: Reader, db: TenantDB) -> SeniorCatalogueOut:
    """The CBSE Classes XI and XII scheme of studies: subjects with their codes and mark split,
    the combination rules and starter streams (``verified: false``), and whether Class XI or XII
    of this school follows CBSE (permission ``student.read_basic``)."""
    return senior.catalogue(db)


@router.get("/senior-secondary/streams", response_model=StreamListOut)
def list_senior_streams(ctx: Reader, db: TenantDB) -> StreamListOut:
    """The school's Class XI and XII streams with the subjects each offers (permission
    ``student.read_basic``)."""
    return senior.list_streams(db)


@router.post(
    "/senior-secondary/streams", response_model=StreamOut, status_code=status.HTTP_201_CREATED
)
def create_senior_stream(
    ctx: StreamManager, db: TenantDB, body: StreamCreateIn, idem: IdempotencyDep
) -> Response:
    """Add a stream (permission ``tenant.structure.manage``, school-wide; ``Idempotency-Key``).
    ``409 not_cbse_senior`` when neither Class XI nor XII follows CBSE; ``409 name_taken``;
    ``422 unknown_code`` for a code outside the CBSE list. ``ETag`` for ``If-Match``."""
    return idem.run(
        db,
        body,
        lambda: senior.create_stream(db, ctx, body),
        status_code=201,
        headers=lambda item: {"ETag": etag(item.version)},
    )


@router.put("/senior-secondary/streams/{stream_id}", response_model=StreamOut)
def update_senior_stream(
    *,
    ctx: StreamManager,
    db: TenantDB,
    stream_id: uuid.UUID,
    body: StreamUpdateIn,
    version: IfMatch,
    response: Response,
) -> StreamOut:
    """Change a stream's name, order and subjects, or retire it (permission
    ``tenant.structure.manage``, school-wide; ``If-Match`` with the version read; ``412 stale``
    otherwise)."""
    out = senior.update_stream(db, ctx, stream_id, body, expected_version=version)
    response.headers["ETag"] = etag(out.version)
    return out


@router.get("/sections/{section_id}/senior-subjects", response_model=SeniorGridOut)
def section_senior_subjects(ctx: Reader, db: TenantDB, section_id: uuid.UUID) -> SeniorGridOut:
    """The section's students with their stream, ordered subjects and what to fix before the
    CBSE registration or list of candidates (permission ``student.read_basic``; 404 outside
    scope; ``applies: false`` for a class that is not CBSE XI or XII)."""
    return senior.section_grid(db, ctx, section_id)


@router.put("/sections/{section_id}/senior-subjects", response_model=SeniorSaveOut)
def save_section_senior_subjects(
    ctx: Updater,
    _aadhaar: AadhaarGuard,
    db: TenantDB,
    section_id: uuid.UUID,
    body: SeniorSaveIn,
) -> SeniorSaveOut:
    """Record the stream and ordered subjects of many students of one section (permission
    ``student.update_nonidentity`` with its scope on each student). Fields left out are not
    changed; nothing is corrected automatically."""
    return senior.save_section(db, ctx, section_id, body)


@router.get("/senior-secondary/precheck", response_model=PrecheckOut)
def senior_precheck(
    ctx: Reader, db: TenantDB, class_code: Annotated[SeniorClass, Query()]
) -> PrecheckOut:
    """The Class XI registration or Class XII list-of-candidates subject pre-check for the
    students the caller reaches (permission ``student.read_basic``)."""
    return senior.precheck(db, ctx, class_code)
