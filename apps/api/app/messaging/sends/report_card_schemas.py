"""IO models of "the report card is ready" WhatsApp messages (FR-PUB-024; ADR-0046 amendment of
2026-11-15, lead; PO to confirm).

Counts and reason codes only: no student or guardian names, no phone numbers, no marks.
"""

from __future__ import annotations

from pydantic import Field

from app.messaging.sends.schemas import _In, _Out


class ReportCardMessagesConfirmIn(_In):
    """Confirm a preview (``Idempotency-Key``): the preview token pins who gets a message (409
    ``preview_stale`` when that changed)."""

    preview_token: str = Field(min_length=8, max_length=80)


class ReportCardMessagesPreviewOut(_Out):
    preview_token: str
    cards: int = Field(description="Approved cards of the batch (current generation).")
    students: int = Field(description="Students a message will be about.")
    guardians: int = Field(description="Different guardians who will get a message.")
    recipients: int = Field(description="Messages to queue (one per card and guardian).")
    skipped_students: dict[str, int] = Field(
        description="Students left out by reason (no_guardian)."
    )
    skipped_guardians: dict[str, int] = Field(
        description="Guardians left out by reason (no_optin, opted_out, optin_for_other_number, "
        "no_mobile_number, already_sent: this card was already sent to them)."
    )
    estimated_cost_inr: str = Field(description="Rupees incl. GST, paid by the school to Meta.")
    utility_rate_inr: str
    gst_percent: str
    blocked_reason: str | None = Field(
        description="Why nothing can be sent now (links_off, not_approved, "
        "messaging_not_connected, messaging_paused, template_not_approved, template_paused, "
        "messaging_currency_not_inr); null when it can."
    )


class ReportCardMessagesOut(_Out):
    students: int
    recipients: int
    queued: int
    skipped_students: dict[str, int]
    skipped_guardians: dict[str, int]


__all__ = [
    "ReportCardMessagesConfirmIn",
    "ReportCardMessagesOut",
    "ReportCardMessagesPreviewOut",
]
