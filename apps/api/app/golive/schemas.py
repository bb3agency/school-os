"""Pydantic IO for the go-live checklist (FA-11 school side; FR-ONB-001..FR-ONB-020).

Counts only: no names, no student ids, no child-level values, no early-warning data.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

StepStatus = Literal["done", "todo", "not_applicable", "restricted"]


class GoLiveStepOut(BaseModel):
    """One step of the checklist, derived live from the school's records."""

    key: str = Field(description="Stable step code (steps.yaml), e.g. ``students``.")
    status: StepStatus = Field(
        description="``done`` / ``todo``; ``not_applicable`` when the module behind the step is "
        "switched off for the school; ``restricted`` when the reader cannot open the screen "
        "behind the step (no counts are given then)."
    )
    counts: dict[str, int] = Field(
        description="The counts behind the status (school-level numbers only; empty when "
        "``restricted`` or ``not_applicable``). Keys per step are listed in docs/09."
    )
    threshold: int | None = Field(
        description="The step's threshold from steps.yaml (e.g. the opt-in share in percent), "
        "or null when it has none."
    )
    href: str = Field(description="The web screen that fixes the step.")
    opened: bool = Field(
        default=True,
        description="False when SchoolOS has not opened the module behind the step for the "
        "school yet (fees, Ask): the step is ``not_applicable`` and only SchoolOS can change it.",
    )


class GoLiveOut(BaseModel):
    """The school's go-live checklist for this reader."""

    version: int = Field(description="Version of steps.yaml.")
    steps: list[GoLiveStepOut]
    done: int
    todo: int
    not_applicable: int
    restricted: int
    complete: bool = Field(
        description="Every step that applies is done (none to do and none restricted)."
    )
