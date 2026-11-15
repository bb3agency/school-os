"""CBSE Class X second board exam list routes (FT-10; FR-EXP-041..044; docs/09 Students).

Every route declares its permission with ``require()``; the service applies the caller's
class/section scope (404 outside scope or school). The save route scans the raw body for full
Aadhaar numbers first (SEC-013), as every student write does.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends

from app.authz.context import UserContext
from app.authz.dependencies import TenantDB, require
from app.students import second_exam
from app.students import service as students
from app.students.api import AadhaarGuard
from app.students.second_exam_schemas import (
    SecondExamGridOut,
    SecondExamSaveIn,
    SecondExamSaveOut,
)

router = APIRouter(prefix="/api/v1", tags=["students"])

Reader = Annotated[UserContext, Depends(require(students.READ))]
Updater = Annotated[UserContext, Depends(require(students.UPDATE))]


@router.get("/sections/{section_id}/second-exam", response_model=SecondExamGridOut)
def section_second_exam(ctx: Reader, db: TenantDB, section_id: uuid.UUID) -> SecondExamGridOut:
    """The section's students with their CBSE Class X second-exam registration, the subjects
    they may choose and what is wrong (permission ``student.read_basic``; 404 outside scope).
    The rules are ``verified: false`` until a school confirms them."""
    return second_exam.section_grid(db, ctx, section_id)


@router.put("/sections/{section_id}/second-exam", response_model=SecondExamSaveOut)
def save_section_second_exam(
    ctx: Updater,
    _aadhaar: AadhaarGuard,
    db: TenantDB,
    section_id: uuid.UUID,
    body: SecondExamSaveIn,
) -> SecondExamSaveOut:
    """Record the registration and subjects of many students of one section (permission
    ``student.update_nonidentity`` with its scope on each student). Fields left out are not
    changed; ``registered: false`` withdraws. Codes not offered in the second exam are refused
    (422 ``not_in_scheme``); 422 ``not_for_this_class`` when the class has no second exam."""
    return second_exam.save_section(db, ctx, section_id, body)
