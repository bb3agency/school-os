"""IO models of the parent-teacher meeting cancellation message (wave F9; FR-PTM-031..FR-PTM-038).

Counts and reason codes only: no student or guardian names and no phone numbers in a preview or
a result (the meeting date goes only into each parent's own message).
"""

from __future__ import annotations

import datetime as dt

from pydantic import Field

from app.messaging.sends.schemas import _In, _Out


class PtmCancellationConfirmIn(_In):
    """Confirm a preview (``Idempotency-Key``): the preview token pins who gets a message (409
    ``preview_stale`` when that changed)."""

    preview_token: str = Field(min_length=8, max_length=80)


class PtmCancellationPreviewOut(_Out):
    preview_token: str
    invited_families: int = Field(
        description="Different guardians who were sent the meeting's invitation."
    )
    recipients: int = Field(description="Messages to queue (one per guardian, never more).")
    skipped_guardians: dict[str, int] = Field(
        description="Invited guardians left out by reason (no_optin, opted_out, "
        "optin_for_other_number, no_mobile_number, left_section: the child is no longer in the "
        "meeting's sections, already_told: the cancellation was sent already)."
    )
    already_told: int = Field(description="Guardians the cancellation was queued for before.")
    estimated_cost_inr: str = Field(description="Rupees incl. GST, paid by the school to Meta.")
    utility_rate_inr: str
    gst_percent: str
    blocked_reason: str | None = Field(
        description="Why nothing can be sent now (ptm_not_cancelled, ptm_passed, "
        "messaging_not_connected, messaging_paused, template_not_approved, template_paused, "
        "messaging_currency_not_inr); null when it can."
    )
    last_queued_at: dt.datetime | None = Field(
        description="When the cancellation was last queued for this meeting, if ever."
    )


class PtmCancellationOut(_Out):
    recipients: int
    queued: int
    skipped_guardians: dict[str, int]


__all__ = ["PtmCancellationConfirmIn", "PtmCancellationOut", "PtmCancellationPreviewOut"]
