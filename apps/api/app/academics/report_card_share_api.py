"""Report card parent link routes (docs/09 Report cards; FR-PUB-017..FR-PUB-030; ADR-0046
amendment of 2026-11-15, lead; PO to confirm).

Every route declares its guard. ``report_card.share`` follows the membership's section scopes
(class teachers: their sections); the service answers 404 for any other batch or card. The
school's switch is ``report_card.approve`` (the principal). The WhatsApp send for a batch lives
with the other sends (``app.messaging.sends.api``).
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Response

from app.academics import report_card_share as share
from app.academics import report_cards
from app.academics.report_card_share_schemas import (
    ParentLinkSettingsIn,
    ParentLinkSettingsOut,
    ReportCardBatchShareOut,
    ReportCardCardShareOut,
    ReportCardParentLinkIn,
    ReportCardParentLinkOut,
)
from app.authz.context import UserContext
from app.authz.dependencies import TenantDB, require, require_any
from app.authz.http import OptionalIfMatch, etag

router = APIRouter(prefix="/api/v1", tags=["report cards"])

SettingsReader = Annotated[
    UserContext,
    Depends(
        require_any(
            report_cards.READ,
            report_cards.GENERATE,
            report_cards.APPROVE,
            report_cards.REMARK,
            share.SHARE,
        )
    ),
]
Approver = Annotated[UserContext, Depends(require(report_cards.APPROVE, scope="school"))]
Sharer = Annotated[UserContext, Depends(require(share.SHARE))]

_BLOCKED: dict[int | str, dict[str, object]] = {
    409: {"description": "links_off (the school's switch) or not_approved."}
}


@router.get("/report-cards/settings/parent-links", response_model=ParentLinkSettingsOut)
def parent_link_settings(
    ctx: SettingsReader, db: TenantDB, response: Response
) -> ParentLinkSettingsOut:
    """Whether the school shares approved report cards with parents through read-only links
    (off by default) and how many days a link works (any report-card permission; FR-PUB-023)."""
    out = share.get_link_settings(db)
    response.headers["ETag"] = etag(out.version)
    return out


@router.put("/report-cards/settings/parent-links", response_model=ParentLinkSettingsOut)
def set_parent_link_settings(
    ctx: Approver,
    db: TenantDB,
    body: ParentLinkSettingsIn,
    version: OptionalIfMatch,
    response: Response,
) -> ParentLinkSettingsOut:
    """Turn report card links for parents on or off (``report_card.approve``: the principal;
    FR-PUB-023). Off revokes every open report card link at once. 412 when ``If-Match`` is
    stale. Audited ``report_card.parent_links_switched``."""
    out = share.set_link_settings(db, ctx, enabled=body.enabled, expected_version=version)
    response.headers["ETag"] = etag(out.version)
    return out


@router.get("/report-card-batches/{batch_id}/parent-links", response_model=ReportCardBatchShareOut)
def report_card_batch_parent_links(
    ctx: Sharer, db: TenantDB, batch_id: uuid.UUID
) -> ReportCardBatchShareOut:
    """Sharing the batch with parents (``report_card.share`` in scope; FR-PUB-024, FR-PUB-026):
    whether links can be made now (``blocked_reason``), cards with a live link and cards opened
    at least once. Counts only. 404 outside the caller's sections."""
    return share.batch_share(db, ctx, batch_id)


@router.get("/report-cards/{card_id}/parent-links", response_model=ReportCardCardShareOut)
def report_card_parent_links(
    ctx: Sharer, db: TenantDB, card_id: uuid.UUID
) -> ReportCardCardShareOut:
    """The student's guardians to make a link for and whether the card has a live link that was
    opened (``report_card.share`` in scope; FR-PUB-025). 404 outside the caller's sections."""
    return share.card_share(db, ctx, card_id)


@router.post(
    "/report-cards/{card_id}/parent-links",
    response_model=ReportCardParentLinkOut,
    status_code=201,
    responses=_BLOCKED,
)
def issue_report_card_parent_link(
    ctx: Sharer, db: TenantDB, card_id: uuid.UUID, body: ReportCardParentLinkIn, response: Response
) -> ReportCardParentLinkOut:
    """A new read-only link to the approved card for one of the student's guardians, to copy or
    print (``report_card.share`` in scope; FR-PUB-025). Shown once; it works for the configured
    days unless the cards are generated again or the switch is turned off. 409 ``links_off``,
    ``not_approved``; 422 ``not_a_guardian``. Audited ``report_card.parent_link.issued``."""
    response.headers["Cache-Control"] = "no-store"
    return share.issue_card_link(db, ctx, card_id, body.guardian_id)


__all__ = ["router"]
