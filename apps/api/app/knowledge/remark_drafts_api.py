""" "Draft remarks" route (ADR-0065; FR-RC-031..FR-RC-050; docs/09 Report cards).

``POST /sections/{section_id}/report-card-remarks/drafts`` (``report_card.remark`` in scope: the
class teacher of the section; 404 for any other section). No ``TenantDB``: the service opens its
own short transactions so none is open while the model works (FR-KB-117). Rate limits: the
per-person ``ai_drafts`` route budget (``app/core/rate_limits.yaml``) and, when the AI is asked,
the per-person AI admission of Ask.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Request

from app.authz.context import UserContext
from app.authz.dependencies import require
from app.knowledge import remark_drafts
from app.knowledge.remark_draft_schemas import RemarkDraftsIn, RemarkDraftsOut

router = APIRouter(prefix="/api/v1", tags=["report cards"])

RemarkWriter = Annotated[UserContext, Depends(require(remark_drafts.REMARK))]


@router.post("/sections/{section_id}/report-card-remarks/drafts", response_model=RemarkDraftsOut)
def draft_report_card_remarks(
    ctx: RemarkWriter, section_id: uuid.UUID, body: RemarkDraftsIn, request: Request
) -> RemarkDraftsOut:
    """Draft remarks for the section's children (``report_card.remark`` in scope; ADR-0065;
    FR-RC-031..FR-RC-050). Each draft is made from that child's own results of the period's
    LOCKED exams and attendance band only, from the school's phrase bank; with the school's
    setting ``ai`` (and ``use_ai``), the AI rewrites it from the same facts, never names,
    notes, flags, wellbeing or guardians, and a rewrite that writes a number, grade or subject
    that is not the child's own, or names another child, is replaced by the phrase-bank draft
    (``reason``). Nothing is saved: put a draft in the grid, check and edit it, then save the
    remarks as usual (with ``from_draft``). 409 ``remark_drafts_off``, ``no_scheme``,
    ``report_cards_approved``, ``no_locked_exams``, ``exams_not_locked``; 422
    ``not_in_section``, ``too_many_students``, ``unknown_period``; 429 ``ai_rate_limited``.
    When the school's AI is off or its budget is used up, every draft comes from the phrase
    bank (``fallback_reason``). Audited ``report_card.remarks_drafted`` (counts only)."""
    return remark_drafts.draft_section_remarks(ctx, section_id, body, scope=request.scope)


__all__ = ["router"]
