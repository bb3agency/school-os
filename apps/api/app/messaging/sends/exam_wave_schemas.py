"""IO models of the fee reminder wave before an exam (FR-FEE-152..157; lead decision D89).

Counts and reason codes only: no student or guardian names, no phone numbers, no amounts per
family in a preview (amounts go only into each parent's own message). Information only: the
message says the child will sit the exam as usual (owner decision D16).
"""

from __future__ import annotations

import datetime as dt
import uuid

from pydantic import Field

from app.fees.exam_dues_schemas import EXAM_KEY_PATTERN
from app.messaging.sends.schemas import _In, _Out


class ExamWaveIn(_In):
    """Which exam, and optionally which of its sections (none: every section of the exam's
    classes)."""

    exam: str = Field(min_length=8, max_length=73, pattern=EXAM_KEY_PATTERN)
    section_ids: list[uuid.UUID] | None = Field(default=None, min_length=1, max_length=200)


class ExamWaveConfirmIn(ExamWaveIn):
    """Confirm a preview (``Idempotency-Key``): the same choice and the preview token, which
    pins who gets a message (409 ``preview_stale`` when that changed)."""

    preview_token: str = Field(min_length=8, max_length=80)


class ExamWaveEarlierOut(_Out):
    """What earlier waves for this exam already reached (any section)."""

    families: int
    messages: int
    last_queued_at: dt.datetime | None


class ExamWavePreviewOut(_Out):
    preview_token: str
    exam_key: str
    exam_label: str
    students_with_dues: int = Field(description="Students of the choice overdue this year.")
    families_with_dues: int = Field(description="Their families (students sharing a guardian).")
    families: int = Field(description="Families that will get at least one message.")
    students: int = Field(description="Students a message will be about.")
    guardians: int = Field(description="Different guardians who will get a message.")
    recipients: int = Field(description="Messages to queue (one per student and guardian).")
    skipped_students: dict[str, int] = Field(
        description="Students with dues left out by reason (left_school, below_minimum, "
        "reminders_paused: the follow-up log paused fee reminders for the student today, "
        "family_already_reminded: a wave for this exam reached the family already, "
        "no_guardian)."
    )
    skipped_guardians: dict[str, int] = Field(
        description="Guardians left out by reason (no_optin, opted_out, optin_for_other_number, "
        "no_mobile_number)."
    )
    earlier: ExamWaveEarlierOut
    estimated_cost_inr: str = Field(description="Rupees incl. GST, paid by the school to Meta.")
    utility_rate_inr: str
    gst_percent: str
    blocked_reason: str | None = Field(
        description="Why nothing can be sent now (messaging_not_connected, messaging_paused, "
        "template_not_approved, template_paused, messaging_currency_not_inr); null when it can."
    )


class ExamWaveOut(_Out):
    families: int
    students: int
    recipients: int
    queued: int
    skipped_students: dict[str, int]
    skipped_guardians: dict[str, int]


__all__ = [
    "ExamWaveConfirmIn",
    "ExamWaveEarlierOut",
    "ExamWaveIn",
    "ExamWaveOut",
    "ExamWavePreviewOut",
]
