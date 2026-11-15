"""Board marks pre-check routes (FT-10; FR-EXP-031..050; docs/09 Data quality).

Every route declares its permission. The overview is reference data and exam names (C1);
choosing the exams needs ``exam.manage`` school-wide; the section lines and the best-of-two view
show marks and need ``marks.read`` reaching the section (404 outside it). Checks run through
``POST /dq/runs`` with the profile key and findings are listed by ``GET /dq/findings``; the check
sheets are exports (``/exports/board-marks/...``). Nothing here changes a mark.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query

from app.authz.context import UserContext
from app.authz.dependencies import TenantDB, require
from app.dq import board_marks
from app.dq.board_marks_schemas import (
    BestOfTwoOut,
    BoardMarkSourcesIn,
    BoardMarksOverviewOut,
    BoardMarksProfileOut,
    BoardMarksSectionOut,
)

router = APIRouter(prefix="/api/v1", tags=["dq"])

Reader = Annotated[UserContext, Depends(require("dq.findings.read"))]
Manager = Annotated[UserContext, Depends(require(board_marks.EXAM_MANAGE, scope="school"))]
MarksReader = Annotated[UserContext, Depends(require(board_marks.MARKS_READ))]
ProfileKey = Annotated[str, Path(max_length=64, pattern=r"^[a-z0-9][a-z0-9-]{0,63}$")]


@router.get("/board-marks", response_model=BoardMarksOverviewOut)
def board_marks_overview(
    ctx: Reader,
    db: TenantDB,
    include_all: Annotated[bool, Query(description="Also other boards' profiles")] = False,
) -> BoardMarksOverviewOut:
    """The school's board marks pre-check profiles (CBSE Class X and XII, CISCE, AP SSC) and the
    CBSE Class X second-exam profile, with the exam chosen per component this academic year,
    whether the check sheet is final (every chosen exam locked) and the portal calendar windows
    (permission ``dq.findings.read``). Profiles are ``verified: false`` (D3)."""
    return board_marks.overview(db, ctx, include_all=include_all)


@router.put("/board-marks/{profile_key}/sources", response_model=BoardMarksProfileOut)
def set_board_mark_sources(
    ctx: Manager, db: TenantDB, profile_key: ProfileKey, body: BoardMarkSourcesIn
) -> BoardMarksProfileOut:
    """Choose the exam of the current academic year that feeds each component (or each
    second-exam attempt) (permission ``exam.manage``, school-wide). ``exam_id: null`` clears a
    component. 422 ``unknown_profile``, ``unknown_component``, ``unknown_exam``, ``repeated``,
    ``no_current_year``."""
    return board_marks.set_sources(db, ctx, profile_key, body)


@router.get("/board-marks/{profile_key}/sections/{section_id}", response_model=BoardMarksSectionOut)
def board_marks_section(
    ctx: MarksReader, db: TenantDB, profile_key: ProfileKey, section_id: uuid.UUID
) -> BoardMarksSectionOut:
    """One section's candidates with each board subject and component mark and its state (the
    lines DQ-033 checks and the check sheet prints) (permission ``marks.read`` reaching the
    section, 404 otherwise). 422 ``unknown_profile``, ``not_for_this_class``."""
    return board_marks.section_marks(db, ctx, profile_key, section_id)


@router.get(
    "/board-marks/{profile_key}/sections/{section_id}/best-of-two", response_model=BestOfTwoOut
)
def board_marks_best_of_two(
    ctx: MarksReader, db: TenantDB, profile_key: ProfileKey, section_id: uuid.UUID
) -> BestOfTwoOut:
    """For students registered for the CBSE Class X second exam: the two results per chosen
    subject and which would count (permission ``marks.read`` reaching the section). Information
    only: the best-of-two rule is not confirmed and nothing is stored."""
    return board_marks.best_of_two(db, ctx, section_id, profile_key)
