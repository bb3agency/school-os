"""IO models of the parent-teacher meeting invitation (wave F7; FR-PTM-020..FR-PTM-026).

Counts and reason codes only: no student or guardian names and no phone numbers in a preview or
the delivery log (the slot time goes only into each parent's own message).
"""

from __future__ import annotations

import datetime as dt
import uuid

from pydantic import Field

from app.messaging.sends.schemas import _In, _Out


class PtmInviteIn(_In):
    """Which sections of the meeting (none: every section of it you reach)."""

    section_ids: list[uuid.UUID] | None = Field(default=None, min_length=1, max_length=60)


class PtmInviteConfirmIn(PtmInviteIn):
    """Confirm a preview (``Idempotency-Key``): the same choice and the preview token, which
    pins who gets a message (409 ``preview_stale`` when that changed)."""

    preview_token: str = Field(min_length=8, max_length=80)


class PtmInvitePreviewOut(_Out):
    preview_token: str
    students: int = Field(description="Students with a slot a message will be about.")
    guardians: int = Field(description="Different guardians who will get a message.")
    recipients: int = Field(description="Messages to queue (one per student and guardian).")
    skipped_students: dict[str, int] = Field(
        description="Students left out by reason (no_slot: give them a slot first, "
        "left_section, no_guardian)."
    )
    skipped_guardians: dict[str, int] = Field(
        description="Guardians left out by reason (no_optin, opted_out, optin_for_other_number, "
        "no_mobile_number, already_invited: this slot time was sent already)."
    )
    estimated_cost_inr: str = Field(description="Rupees incl. GST, paid by the school to Meta.")
    utility_rate_inr: str
    gst_percent: str
    blocked_reason: str | None = Field(
        description="Why nothing can be sent now (ptm_cancelled, ptm_passed, "
        "messaging_not_connected, messaging_paused, template_not_approved, template_paused, "
        "messaging_currency_not_inr); null when it can."
    )


class PtmInviteOut(_Out):
    students: int
    recipients: int
    queued: int
    skipped_students: dict[str, int]
    skipped_guardians: dict[str, int]


class PtmInviteSectionLogOut(_Out):
    section_id: uuid.UUID
    statuses: dict[str, int] = Field(
        description="Invitations per status (queued, sent, delivered, read, failed, skipped)."
    )


class PtmInviteLogOut(_Out):
    """The delivery log of the meeting's invitations (counts only)."""

    total: int
    statuses: dict[str, int]
    sections: list[PtmInviteSectionLogOut]
    last_queued_at: dt.datetime | None


__all__ = [
    "PtmInviteConfirmIn",
    "PtmInviteIn",
    "PtmInviteLogOut",
    "PtmInviteOut",
    "PtmInvitePreviewOut",
    "PtmInviteSectionLogOut",
]
