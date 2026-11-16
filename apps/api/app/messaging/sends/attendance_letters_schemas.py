"""IO models of the attendance letter WhatsApp message (FT-07; FR-ATT-071..FR-ATT-075).

Counts and reason codes only: no student or guardian names and no phone numbers in a preview or
a result. The example shows the English text with the first letter's % and date (no name).
"""

from __future__ import annotations

from pydantic import Field

from app.messaging.sends.schemas import _In, _Out


class AttendanceLetterMessagesConfirmIn(_In):
    """Confirm a preview (``Idempotency-Key``): the preview token pins who gets a message (409
    ``preview_stale`` when that changed)."""

    preview_token: str = Field(min_length=8, max_length=80)


class AttendanceLetterMessagesPreviewOut(_Out):
    preview_token: str
    letters: int = Field(description="Letters of the issue recorded as delivered by WhatsApp.")
    other_letters: int = Field(
        description="Letters of the issue handed or posted: no message goes for these."
    )
    students: int = Field(description="Different students who would get a message.")
    recipients: int = Field(description="Messages to queue (one per letter and guardian).")
    skipped_students: dict[str, int] = Field(
        description="Letters left out by reason (no_guardian)."
    )
    skipped_guardians: dict[str, int] = Field(
        description="Guardians left out by reason (no_optin, opted_out, optin_for_other_number, "
        "no_mobile_number, already_sent: this student's message for the same date was queued "
        "already)."
    )
    example_text: str | None = Field(
        description="The English message as a parent would read it, with the first letter's % "
        "and date; null when there is no letter to send."
    )
    estimated_cost_inr: str = Field(description="Rupees incl. GST, paid by the school to Meta.")
    utility_rate_inr: str
    gst_percent: str
    blocked_reason: str | None = Field(
        description="Why nothing can be sent now (messaging_not_connected, messaging_paused, "
        "template_not_approved, template_paused, messaging_currency_not_inr); null when it can."
    )


class AttendanceLetterMessagesOut(_Out):
    students: int
    recipients: int
    queued: int
    skipped_students: dict[str, int]
    skipped_guardians: dict[str, int]


__all__ = [
    "AttendanceLetterMessagesConfirmIn",
    "AttendanceLetterMessagesOut",
    "AttendanceLetterMessagesPreviewOut",
]
