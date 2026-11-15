"""Bodies of "Draft remarks" (ADR-0065; FR-RC-031..FR-RC-050; docs/09 Report cards).

A draft is a suggestion only (invariant 9): nothing is saved. The teacher accepts or edits it in
the remarks grid and saves through ``PUT /sections/{section_id}/report-card-remarks`` with
``from_draft`` on that entry.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

Period = Annotated[str, Field(pattern=r"^(T[1-4]|annual)$", examples=["T1", "annual"])]
DraftSource = Literal["phrase_bank", "ai"]


class RemarkDraftsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    period: Period
    student_ids: list[uuid.UUID] | None = Field(
        default=None,
        min_length=1,
        max_length=200,
        description="The children to draft for (default: every child of the section).",
    )
    use_ai: bool = Field(
        default=True,
        description="With the school's setting at ``ai``: let the AI rewrite each phrase-bank "
        "draft. ``false`` (or the setting ``phrase_bank``) drafts from the phrase bank only.",
    )


class RemarkDraftOut(BaseModel):
    student_id: uuid.UUID
    text: str | None = Field(description="The suggested remark; null when none can be made.")
    source: DraftSource | None = Field(
        description="``ai``: the AI's rewrite passed every check; ``phrase_bank``: the phrase-bank "
        "draft (also when the AI's was not used)."
    )
    reason: str | None = Field(
        default=None,
        description="Why there is no draft (``no_results``) or why the AI's rewrite was not used "
        "(``unsupported_number``, ``other_subject``, ``forbidden_term``, ``other_child_named``, "
        "``too_long``, ``missing``, ``ai_disabled``, ``ai_budget_exhausted``...).",
    )


class RemarkDraftsOut(BaseModel):
    section_id: uuid.UUID
    period: str
    drafting: Literal["phrase_bank", "ai"]
    ai_used: bool = Field(description="At least one draft is the AI's rewrite.")
    fallback_reason: str | None = Field(
        default=None,
        description="Why the AI was not asked or stopped (gateway code such as ``ai_disabled``, "
        "``ai_budget_exhausted``, ``ai_unavailable``): every draft is from the phrase bank.",
    )
    drafts: list[RemarkDraftOut]
    phrase_bank_version: int
    prompt: str | None = Field(
        default=None, description="``<id>.v<version>`` when the AI was used."
    )
    model: str | None = None


__all__ = ["RemarkDraftOut", "RemarkDraftsIn", "RemarkDraftsOut"]
