"""Sharing approved report cards with parents (FR-PUB-017..FR-PUB-030; ADR-0046 amendment of
2026-11-15, lead; PO to confirm; privacy review is a release gate).

**Switch (FR-PUB-023).** ``sis.report_card_settings.parent_links_enabled``, off by default; only
``report_card.approve`` (the principal) turns it on or off. Turning it off revokes every open
report card link of the school at once (``links_off``).

**Who (FR-PUB-024).** ``report_card.share``: the principal and the office school-wide, the class
teacher in their sections (another section, batch or card is 404).

**Which cards (FR-PUB-019, FR-PUB-020).** Only a card of an approved batch, of the batch's current
generation, while the switch is on. A link is guardian-bound (ADR-0046): one guardian linked to
the card's student; it points at the card (``sis.report_cards.id``) and expires
``lifetimes_days.parent_report_card`` days after it is made. Generating the batch again (the
only way to withdraw or reissue approved cards) revokes every link of its cards in the same
transaction (``report_card_regenerated``); the page also refuses a card that is no longer
approved or current (uniform 404), so a link can never show a card that was not approved.

**What the parent sees (FR-PUB-018, FR-PUB-021).** :func:`parent_report_card` returns exactly what
is printed on the card minus the rank, the class size and the admission number; the PDF only
when the stored PDF is of this generation and prints no rank (a school that prints ranks gets
the page without the PDF).

**Audit (FR-PUB-027).** ``report_card.parent_link.issued`` (card, student and guardian ids, how it
is shared), ``report_card.parent_links_switched`` (on/off, links revoked),
``report_card.parent_downloaded`` (the PDF from a link, a system event) and, from the public
module, ``public.link.issued`` / ``.viewed`` (first view; later views are counted on the link,
never with a name, number or address) / ``.revoked``.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.academics import report_card_repository as rrepo
from app.academics.config import load_config
from app.academics.models import ReportCard, ReportCardBatch
from app.academics.report_card_schemas import ReportCardContent
from app.academics.report_card_share_schemas import (
    ParentLinkSettingsOut,
    ReportCardBatchShareOut,
    ReportCardCardShareOut,
    ReportCardGuardianOut,
    ReportCardParentLinkOut,
    ShareBlock,
)
from app.audit import service as audit
from app.authz.context import UserContext
from app.authz.scope import section_visible
from app.core.config import get_settings
from app.core.errors import Conflict, NotFound, PreconditionFailed, ValidationFailed
from app.core.logging import get_context, get_logger
from app.documents import service as documents
from app.public import service as public
from app.public.config import ParentKind
from app.public.config import rules as public_rules
from app.students import service as students
from app.tenancy import service as tenancy

log = get_logger(__name__)

SHARE: Final = "report_card.share"
APPROVE: Final = "report_card.approve"
LINK_KIND: Final[ParentKind] = "parent_report_card"
TARGET_TYPE: Final = "report_card"
IST: Final = ZoneInfo("Asia/Kolkata")

_BLOCK_TEXT: Final[dict[str, str]] = {
    "links_off": "Report card links for parents are switched off. The principal can turn them "
    "on in report card settings.",
    "not_approved": "Only approved report cards can be shared. Approve the cards first.",
}


def _request_id() -> str | None:
    value = get_context().get("request_id")
    return value if isinstance(value, str) else None


def _audit(
    session: Session,
    action: str,
    resource_type: str,
    resource_id: uuid.UUID | None,
    summary: Mapping[str, Any],
    *,
    system: bool = False,
) -> None:
    audit.record(
        session,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        summary=summary,
        actor_type="system" if system else "user",
        request_id=_request_id(),
    )


def _link_days() -> int:
    return public_rules().lifetimes_days[LINK_KIND]


class ShareBlocked(Conflict):
    """409 with the reason as its code (``links_off``, ``not_approved``)."""

    def __init__(self, reason: ShareBlock) -> None:
        super().__init__(_BLOCK_TEXT[reason])
        self.code = reason


# --- the switch ---------------------------------------------------------------------------------


def links_enabled(session: Session) -> bool:
    row = rrepo.settings(session)
    return bool(row is not None and row.parent_links_enabled)


def get_link_settings(session: Session) -> ParentLinkSettingsOut:
    """The school's switch (any report-card permission; FR-PUB-023)."""
    row = rrepo.settings(session)
    return ParentLinkSettingsOut(
        enabled=bool(row is not None and row.parent_links_enabled),
        link_days=_link_days(),
        version=row.version if row else 0,
    )


def set_link_settings(
    session: Session, ctx: UserContext, *, enabled: bool, expected_version: int | None
) -> ParentLinkSettingsOut:
    """Turn report card links for parents on or off (``report_card.approve``: the principal;
    FR-PUB-023). Off revokes every open report card link of the school (``links_off``). 412
    when ``If-Match`` is stale (0: never saved). Audit ``report_card.parent_links_switched``."""
    row = rrepo.settings(session, lock=True)
    current = row.version if row else 0
    if expected_version is not None and expected_version != current:
        raise PreconditionFailed("The settings were changed meanwhile. Reload and try again.")
    was = bool(row is not None and row.parent_links_enabled)
    saved = rrepo.save_settings(
        session, row, {"parent_links_enabled": enabled, "updated_by": ctx.user_id}
    )
    revoked = 0 if enabled else public.revoke_kind(session, LINK_KIND, reason="links_off")
    if was != enabled or revoked:
        _audit(
            session,
            "report_card.parent_links_switched",
            "report_card_settings",
            saved.id,
            {"enabled": enabled, "links_revoked": revoked},
        )
    return ParentLinkSettingsOut(enabled=enabled, link_days=_link_days(), version=saved.version)


# --- reach --------------------------------------------------------------------------------------


def _batch_in_reach(
    session: Session, ctx: UserContext, batch_id: uuid.UUID, *, lock: bool = False
) -> ReportCardBatch:
    batch = rrepo.get_batch(session, batch_id, lock=lock)
    if batch is None:
        raise NotFound("Report cards not found")
    try:
        section = tenancy.get_section(session, batch.section_id)
    except NotFound:
        raise NotFound("Report cards not found") from None
    if not section_visible(ctx, SHARE, section):
        raise NotFound("Report cards not found")
    return batch


def _card_in_reach(
    session: Session, ctx: UserContext, card_id: uuid.UUID
) -> tuple[ReportCard, ReportCardBatch]:
    card = rrepo.get_card(session, card_id)
    if card is None:
        raise NotFound("Report card not found")
    batch = rrepo.get_batch(session, card.batch_id)
    if batch is None:
        raise NotFound("Report card not found")
    section = tenancy.get_section(session, batch.section_id)
    if not section_visible(ctx, SHARE, section):
        raise NotFound("Report card not found")
    return card, batch


def _block(session: Session, batch: ReportCardBatch) -> ShareBlock | None:
    if not links_enabled(session):
        return "links_off"
    if batch.status != "approved":
        return "not_approved"
    return None


def _current(cards: Sequence[ReportCard], batch: ReportCardBatch) -> list[ReportCard]:
    return [c for c in cards if c.generation == batch.generation]


def _live(card: ReportCard, batch: ReportCardBatch) -> bool:
    return batch.status == "approved" and card.generation == batch.generation


# --- the office's screens -------------------------------------------------------------------------


def batch_share(session: Session, ctx: UserContext, batch_id: uuid.UUID) -> ReportCardBatchShareOut:
    """Sharing a batch with parents (``report_card.share`` in scope; FR-PUB-024, FR-PUB-026):
    whether links can be made and counts of live links and opened cards. 404 outside reach."""
    batch = _batch_in_reach(session, ctx, batch_id)
    cards = _current(rrepo.cards_of(session, batch.id), batch)
    blocked = _block(session, batch)
    stats = public.target_link_stats(session, LINK_KIND, [c.id for c in cards])
    return ReportCardBatchShareOut(
        batch_id=batch.id,
        status="approved" if batch.status == "approved" else "pending_approval",
        enabled=links_enabled(session),
        shareable=blocked is None,
        blocked_reason=blocked,
        cards=len(cards),
        cards_with_link=stats.targets_with_link,
        cards_viewed=stats.targets_viewed,
        link_days=_link_days(),
    )


def card_share(session: Session, ctx: UserContext, card_id: uuid.UUID) -> ReportCardCardShareOut:
    """One card's guardians and link state (``report_card.share`` in scope; FR-PUB-025). 404
    outside reach. The guardians are the student's own (names and relationships for the office,
    as on the student's page)."""
    card, batch = _card_in_reach(session, ctx, card_id)
    blocked = _block(session, batch)
    if blocked is None and not _live(card, batch):
        blocked = "not_approved"
    guardians = sorted(
        students.guardians_of_students(session, [card.student_id]),
        key=lambda g: (not g.is_primary, g.full_name.casefold()),
    )
    stats = public.target_link_stats(session, LINK_KIND, [card.id])
    return ReportCardCardShareOut(
        card_id=card.id,
        shareable=blocked is None,
        blocked_reason=blocked,
        guardians=[
            ReportCardGuardianOut(
                guardian_id=g.guardian_id,
                full_name=g.full_name,
                relationship=g.relationship,
                is_primary=g.is_primary,
            )
            for g in guardians
        ],
        has_link=stats.targets_with_link > 0,
        viewed=stats.targets_viewed > 0,
        link_days=_link_days(),
    )


def link_url(key: str) -> str:
    """The parent link: ``{SOS_PUBLIC_BASE_URL}/p/{key}`` (a path while the base is not set)."""
    base = (get_settings().public_base_url or "").rstrip("/")
    return f"{base}/p/{key}"


def issue_card_link(
    session: Session, ctx: UserContext, card_id: uuid.UUID, guardian_id: uuid.UUID
) -> ReportCardParentLinkOut:
    """A new parent link to one approved card for one of the student's guardians, to copy or
    print (``report_card.share`` in scope; FR-PUB-025). 404 outside reach; 409 ``links_off``,
    ``not_approved``; 422 ``guardian_id`` (``not_a_guardian``). The key is shown once. Audit
    ``report_card.parent_link.issued`` (and ``public.link.issued``)."""
    card, batch = _card_in_reach(session, ctx, card_id)
    blocked = _block(session, batch)
    if blocked is None and not _live(card, batch):
        blocked = "not_approved"
    if blocked is not None:
        raise ShareBlocked(blocked)
    if guardian_id not in {
        g.guardian_id for g in students.guardians_of_students(session, [card.student_id])
    }:
        raise ValidationFailed(
            [{"field": "guardian_id", "code": "not_a_guardian", "message_key": "errors.invalid"}]
        )
    issued = public.issue_parent_link(
        session,
        kind=LINK_KIND,
        target_id=card.id,
        guardian_id=guardian_id,
        created_by=ctx.user_id,
    )
    assert issued.key is not None  # noqa: S101 - a parent kind has a generated key
    assert issued.expires_at is not None  # noqa: S101 - and always expires
    _audit(
        session,
        "report_card.parent_link.issued",
        "report_card",
        card.id,
        {
            "student_id": card.student_id,
            "guardian_id": guardian_id,
            "handle_id": issued.handle_id,
            "channel": "copy",
        },
    )
    return ReportCardParentLinkOut(url=link_url(issued.key), expires_at=issued.expires_at)


def revoke_batch_links(session: Session, batch_id: uuid.UUID, *, reason: str) -> int:
    """Revoke every open parent link of the batch's cards (FR-PUB-020: the batch was generated
    again, so the approved cards are withdrawn until the next approval). Returns how many."""
    revoked = 0
    for card in rrepo.cards_of(session, batch_id):
        revoked += public.revoke_for_target(
            session, TARGET_TYPE, card.id, reason=reason, kinds=(LINK_KIND,), by_user=False
        )
    return revoked


# --- for messaging (the WhatsApp send; FR-PUB-024) ----------------------------------------------


@dataclass(frozen=True, slots=True)
class ShareAudience:
    """The current cards of a batch the caller reaches, for the WhatsApp send."""

    batch_id: uuid.UUID
    section_id: uuid.UUID
    generation: int
    period_name: str
    blocked_reason: ShareBlock | None
    cards: tuple[tuple[uuid.UUID, uuid.UUID], ...]  # (card_id, student_id)


def share_audience(session: Session, ctx: UserContext, batch_id: uuid.UUID) -> ShareAudience:
    """The batch's current cards (``report_card.share`` in scope; 404 otherwise) and why they
    cannot be shared now, if so."""
    batch = _batch_in_reach(session, ctx, batch_id)
    cards = _current(rrepo.cards_of(session, batch.id), batch)
    period_name = batch.period
    if cards:
        period_name = ReportCardContent.model_validate(cards[0].content).period_name
    return ShareAudience(
        batch_id=batch.id,
        section_id=batch.section_id,
        generation=batch.generation,
        period_name=period_name,
        blocked_reason=_block(session, batch),
        cards=tuple(sorted((c.id, c.student_id) for c in cards)),
    )


def card_shareable(session: Session, card_id: uuid.UUID, generation: int | None = None) -> bool:
    """System read for the sender: the card is approved and current (of ``generation`` when
    given) and the school's switch is on."""
    card = rrepo.get_card(session, card_id)
    batch = rrepo.get_batch(session, card.batch_id) if card else None
    if card is None or batch is None or not _live(card, batch):
        return False
    if generation is not None and card.generation != generation:
        return False
    return links_enabled(session)


# --- the parent page (public module; FR-PUB-018, FR-PUB-021) ------------------------------------


@dataclass(frozen=True, slots=True)
class ParentReportCard:
    card_id: uuid.UUID
    student_id: uuid.UUID
    page: dict[str, Any]


def _pdf_ready(card: ReportCard, content: ReportCardContent) -> bool:
    return (
        card.document_id is not None
        and card.pdf_status == "ready"
        and card.pdf_generation == card.generation
        and content.rank is None
    )


def _approved_on(batch: ReportCardBatch) -> dt.date | None:
    return batch.approved_at.astimezone(IST).date() if batch.approved_at else None


def _live_card(
    session: Session, card_id: uuid.UUID
) -> tuple[ReportCard, ReportCardBatch, ReportCardContent] | None:
    card = rrepo.get_card(session, card_id)
    batch = rrepo.get_batch(session, card.batch_id) if card else None
    if card is None or batch is None or not _live(card, batch) or not links_enabled(session):
        return None
    return card, batch, ReportCardContent.model_validate(card.content)


def parent_report_card(session: Session, card_id: uuid.UUID) -> ParentReportCard | None:
    """System read for the parent page: the card while it can be shown (approved, current, the
    switch on), as printed minus the rank, the class size and the admission number. The caller
    (``app.public.pages``) checks the link's guardian against ``student_id``."""
    found = _live_card(session, card_id)
    if found is None:
        return None
    card, batch, content = found
    page: dict[str, Any] = {
        "title": content.title,
        "period_name": content.period_name,
        "year_label": content.year_label,
        "class_label": content.class_label,
        "student_name": content.student_name,
        "roll_no": content.roll_no,
        "columns": [{"key": c.key, "label": c.label, "max": c.max} for c in content.columns],
        "subjects": [
            {"name": s.name, "cells": list(s.cells), "percent": s.percent, "grade": s.grade}
            for s in content.subjects
        ],
        "overall_percent": content.overall_percent,
        "overall_grade": content.overall_grade,
        "attendance": (
            {
                "present": content.attendance.present,
                "working_days": content.attendance.working_days,
            }
            if content.attendance
            else None
        ),
        "remark": content.remark,
        "grades": [{"grade": g.grade, "min": g.min, "max": g.max} for g in content.grades],
        "approved_on": _approved_on(batch),
        "has_pdf": _pdf_ready(card, content),
    }
    return ParentReportCard(card_id=card.id, student_id=card.student_id, page=page)


def parent_report_card_pdf(session: Session, card_id: uuid.UUID) -> tuple[str, dt.datetime] | None:
    """The card's stored PDF for the parent page (presigned, at most 5 minutes), or ``None``
    while it cannot be opened (not ready, being checked, prints a rank, no longer shareable).
    Audit ``report_card.parent_downloaded`` (a system event, ids only)."""
    found = _live_card(session, card_id)
    if found is None:
        return None
    card, batch, content = found
    if not _pdf_ready(card, content) or card.document_id is None:
        return None
    filename = f"report-card-{batch.period}-{card.id.hex[:8]}.pdf"
    try:
        url, expires_at = documents.generated_download_url(
            session,
            card.document_id,
            filename=filename,
            ttl_s=load_config().report_cards.download_url_ttl_s,
        )
    except (Conflict, NotFound):
        return None
    _audit(
        session,
        "report_card.parent_downloaded",
        "report_card",
        card.id,
        {"document_id": card.document_id, "via": "parent_link"},
        system=True,
    )
    return url, expires_at


def report_card_ids_of_student(session: Session, student_id: uuid.UUID) -> list[uuid.UUID]:
    """System read for the DPDP access report (FR-PUB-029): ids of the student's cards."""
    return [c.id for c in rrepo.cards_of_student(session, student_id)]


__all__ = [
    "APPROVE",
    "LINK_KIND",
    "SHARE",
    "TARGET_TYPE",
    "ParentReportCard",
    "ShareAudience",
    "ShareBlocked",
    "batch_share",
    "card_share",
    "card_shareable",
    "get_link_settings",
    "issue_card_link",
    "link_url",
    "links_enabled",
    "parent_report_card",
    "parent_report_card_pdf",
    "report_card_ids_of_student",
    "revoke_batch_links",
    "set_link_settings",
    "share_audience",
]
