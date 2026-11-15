"""IO models of sharing approved report cards with parents (FR-PUB-017..FR-PUB-030; ADR-0046
amendment of 2026-11-15, lead; PO to confirm).

Counts, ids and the guardians' names and relationships for the office only: no link key is ever
returned except once, in :class:`ReportCardParentLinkOut`, to the member who asked for it.
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.academics.report_card_schemas import BatchStatus

ShareBlock = Literal["links_off", "not_approved"]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class _Out(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ParentLinkSettingsOut(_Out):
    """The school's switch for report card parent links (off by default, FR-PUB-023) and how
    long a link works."""

    enabled: bool
    link_days: int
    version: int = Field(description="Settings version for If-Match (0: never saved).")


class ParentLinkSettingsIn(_In):
    enabled: bool


class ReportCardBatchShareOut(_Out):
    """What sharing a batch with parents looks like (FR-PUB-024, FR-PUB-026): whether links can
    be made now and why not, and counts of the current cards with a live link and of those
    opened at least once. No names."""

    batch_id: uuid.UUID
    status: BatchStatus
    enabled: bool
    shareable: bool
    blocked_reason: ShareBlock | None = Field(
        description="links_off: the school's switch is off; not_approved: the batch waits for "
        "approval (or was generated again). Null when links can be made."
    )
    cards: int
    cards_with_link: int
    cards_viewed: int
    link_days: int


class ReportCardGuardianOut(_Out):
    guardian_id: uuid.UUID
    full_name: str
    relationship: str
    is_primary: bool


class ReportCardCardShareOut(_Out):
    """One card's parent link picture (FR-PUB-025): the student's guardians to make a link for
    and whether a live link exists and was opened."""

    card_id: uuid.UUID
    shareable: bool
    blocked_reason: ShareBlock | None
    guardians: list[ReportCardGuardianOut]
    has_link: bool
    viewed: bool
    link_days: int


class ReportCardParentLinkIn(_In):
    guardian_id: uuid.UUID


class ReportCardParentLinkOut(_Out):
    """The new link, shown once (copy it or print it); it works until ``expires_at``."""

    url: str
    expires_at: dt.datetime


__all__ = [
    "ParentLinkSettingsIn",
    "ParentLinkSettingsOut",
    "ReportCardBatchShareOut",
    "ReportCardCardShareOut",
    "ReportCardGuardianOut",
    "ReportCardParentLinkIn",
    "ReportCardParentLinkOut",
    "ShareBlock",
]
