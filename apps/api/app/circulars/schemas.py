"""Pydantic IO for circulars, tasks and parent notices (docs/09 Circulars, tasks, notices;
US-1601..US-1606; FR-CIR-*, FR-TASK-*, FR-NOTICE-*). Text is NFC-normalised and trimmed on input.
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field

from app.core.textnorm import nfc

ReadingStatus = Literal["not_read", "queued", "running", "ready", "needs_review"]
SuggestionStatus = Literal["suggested", "confirmed", "dismissed"]
TaskStatus = Literal["open", "in_progress", "done", "cancelled"]
# portal_calendar: made by the portal reminder job (R3-1D, FR-RDY-006; ADR-0053).
TaskSource = Literal["manual", "circular", "portal_calendar", "parent_reply"]
TaskView = Literal["mine", "all"]
DueWindow = Literal["overdue", "week", "later"]
NoticeStatus = Literal["drafting", "draft", "draft_failed", "approved", "withdrawn"]
NoticeSource = Literal["circular", "staff_text", "blank"]
RenderStatus = Literal["queued", "ready", "failed"]
NoticeFileFormat = Literal["pdf", "png"]


def _clean(value: Any) -> Any:
    return nfc(value).strip() if isinstance(value, str) else value


Text = Annotated[str, BeforeValidator(_clean)]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class _Out(BaseModel):
    model_config = ConfigDict(frozen=True)


class MemberOut(_Out):
    """A staff member next to a record: membership id and display name only."""

    membership_id: uuid.UUID
    display_name: str | None


# --- circulars (FR-CIR-*) -----------------------------------------------------------------------


class CitationOut(_Out):
    """Where a suggestion or summary comes from: a page of one circular version (docs/06 §8).
    ``quote`` is the exact sentence of the circular (for a summary: the start of the passage)."""

    source: str = Field(description="sos://doc/{document_id}/v{n}#p{page}")
    passage: int
    page: int | None
    quote: str


class SuggestionOut(_Out):
    id: uuid.UUID
    position: int
    title: str
    details: str | None
    due_on: dt.date
    citation: CitationOut
    status: SuggestionStatus
    task_id: uuid.UUID | None
    decided_at: dt.datetime | None
    version: int


class ReadingOut(_Out):
    """The AI reading of one circular version: suggestions only, until a person confirms."""

    id: uuid.UUID
    version_no: int
    status: Literal["queued", "running", "ready", "needs_review"]
    error_code: str | None = Field(
        description="Why it needs manual review: ai_disabled, ai_budget_exhausted, "
        "ai_rate_limited, ai_unavailable, ai_request_rejected, ai_invalid_output, no_text, "
        "document_gone."
    )
    issuer: str | None
    reference_no: str | None
    issued_on: dt.date | None
    subject: str | None
    summary_en: str | None
    summary_te: str | None
    summary_sources: list[CitationOut]
    suggestions: list[SuggestionOut]
    suggestions_dropped: int = Field(
        description="Suggestions the checks refused (date or quote not in the circular)."
    )
    passages_sent: int | None
    passages_total: int | None
    attempts: int
    can_retry: bool
    ai_generated: Literal[True] = True
    reviewed_at: dt.datetime | None
    reviewed_by: MemberOut | None
    completed_at: dt.datetime | None
    version: int


class CircularTaskOut(_Out):
    """Who has a circular now: its open task that is due first (FR-FIT-128)."""

    owner: MemberOut
    due_on: dt.date
    overdue: bool


class CircularOut(_Out):
    """A circular (document of type ``circular``) and where its reading stands."""

    document_id: uuid.UUID
    title: str
    issuer: str | None = Field(description="As entered by the office when uploading.")
    issued_on: dt.date | None
    current_version_no: int | None
    reading_status: ReadingStatus
    reading_error: str | None
    reviewed: bool
    open_suggestions: int
    tasks: int
    given_to: CircularTaskOut | None = Field(
        description="The open task that is due first, among the tasks you may see."
    )
    created_at: dt.datetime


class CircularDetail(CircularOut):
    sensitivity: Literal["C1", "C2", "C3"]
    whole_school: bool = Field(
        description="Everyone with document access may read it, so its title may name a task."
    )
    reading: ReadingOut | None


class ReviewIn(_In):
    """Mark the current reading reviewed (every suggestion decided, or none were right)."""


class SuggestionConfirmIn(_In):
    """Turn a suggestion into a task. An unset due date keeps the suggestion's; an unset title
    is a neutral one ("Follow up circular") and unset details stay empty: the AI summary is never
    copied into the task (audit DL-08)."""

    owner_membership_id: uuid.UUID
    title: Text | None = Field(default=None, min_length=1, max_length=200)
    details: Text | None = Field(default=None, max_length=2000)
    due_on: dt.date | None = None


class SuggestionDismissIn(_In):
    """Dismiss a suggestion (no task is created)."""


# --- tasks (FR-TASK-*) ----------------------------------------------------------------------------


class TaskOut(_Out):
    id: uuid.UUID
    title: str
    details: str | None
    owner: MemberOut
    due_on: dt.date
    status: TaskStatus
    overdue: bool
    source: TaskSource
    portal_event_key: str | None = Field(
        default=None,
        description="The portal calendar event of a portal task (source portal_calendar).",
    )
    document_id: uuid.UUID | None
    citation: CitationOut | None = Field(
        description="Where the task comes from; hidden when you cannot see that circular."
    )
    created_by: MemberOut | None
    created_at: dt.datetime
    completed_at: dt.datetime | None
    cancelled_at: dt.datetime | None
    version: int


class AskDueTask(_Out):
    """One task as the Ask tool ``list_due_tasks`` sees it (D74; docs/06 §7): title, due date,
    status and who it is assigned to; never the task's details or a circular's AI summary
    (DL-08), and no student data. Not an API response."""

    id: uuid.UUID
    title: str
    due_on: dt.date
    status: TaskStatus
    overdue: bool
    mine: bool
    """Assigned to the caller."""
    assignee_roles: tuple[str, ...]
    """Role keys of the person it is assigned to (empty when that person is no longer an active
    member); never their name."""
    source: TaskSource
    linked_circular: bool
    """The task is linked to a circular (confirmed from its reading or linked by hand)."""
    circular_title: str | None
    """The title of that circular, only when the caller may open it now."""


class AskDueTasks(_Out):
    """Open and in-progress tasks due from ``start`` to ``end`` (both inclusive, IST dates)."""

    start: dt.date
    end: dt.date
    school_wide: bool
    """Every task of the school (``task.read_all`` school-wide); otherwise the caller's own."""
    tasks: tuple[AskDueTask, ...]
    more: bool
    """More tasks are due in the range than ``limit`` allowed."""


class TaskCreate(_In):
    title: Text = Field(min_length=1, max_length=200)
    details: Text | None = Field(default=None, max_length=2000)
    owner_membership_id: uuid.UUID
    due_on: dt.date
    document_id: uuid.UUID | None = Field(
        default=None, description="Link the task to a circular you can see (optional)."
    )


class TaskUpdate(_In):
    title: Text | None = Field(default=None, min_length=1, max_length=200)
    details: Text | None = Field(default=None, max_length=2000)
    owner_membership_id: uuid.UUID | None = None
    due_on: dt.date | None = None


class TaskStatusIn(_In):
    status: TaskStatus


class AssigneeOut(_Out):
    membership_id: uuid.UUID
    display_name: str
    roles: list[str]


# --- parent notices (FR-NOTICE-*) -----------------------------------------------------------------


class NoticeCreate(_In):
    """Start a notice: drafted by AI from a circular (``document_id``) or from your text
    (``text``), or ``blank`` to write it yourself."""

    source: NoticeSource
    document_id: uuid.UUID | None = None
    text: Text | None = Field(default=None, max_length=4000)


class NoticeUpdate(_In):
    title_en: Text | None = Field(default=None, max_length=120)
    body_en: Text | None = Field(default=None, max_length=1500)
    title_te: Text | None = Field(default=None, max_length=120)
    body_te: Text | None = Field(default=None, max_length=1500)


class NoticeApproveIn(_In):
    """Approve the notice as it is now (both languages filled, no personal numbers)."""


class NoticeWithdrawIn(_In):
    """Withdraw an approved notice (R2-3J, FR-NOTICE-009): why, for the record (10-500
    characters, no personal numbers)."""

    reason: Text = Field(min_length=10, max_length=500)


class NoticeRenderIn(_In):
    """Render the A4 PDF and the image again (files are kept for a few days only)."""


class NoticeRedraftIn(_In):
    """Ask the AI to draft a notice again after it could not (``draft_failed``)."""


class NoticeOut(_Out):
    id: uuid.UUID
    source: NoticeSource
    document_id: uuid.UUID | None
    status: NoticeStatus = Field(
        description="drafting (the AI is drafting it in the background: ask again shortly), "
        "draft, draft_failed (see draft_error: try again or write it yourself), approved or "
        "withdrawn (its parent links stopped working; R2-3J)."
    )
    ai_drafted: bool
    draft_error: str | None = Field(
        description="Why the AI did not draft it (ai_disabled, ai_budget_exhausted, "
        "ai_unavailable, no_text, source_unavailable, notice_source_personal, worker_error, "
        "...): try again or write it."
    )
    title_en: str
    body_en: str
    title_te: str
    body_te: str
    created_by: MemberOut | None
    approved_by: MemberOut | None
    approved_at: dt.datetime | None
    withdrawn_by: MemberOut | None = None
    withdrawn_at: dt.datetime | None = None
    withdraw_reason: str | None = None
    render_status: RenderStatus | None
    render_error: str | None
    files_available: bool
    created_at: dt.datetime
    updated_at: dt.datetime
    version: int


class NoticeAiDraftIn(_In):
    """ "Draft with AI" in the notice editor (FR-KB-108..FR-KB-117): from one circular you can
    see (C1 only) or from a short brief you type (no phone numbers, emails or Aadhaar-like
    numbers). ``whatsapp``: also write the short WhatsApp line. Nothing is saved: the draft
    fills the editor, and you edit, save and approve it as usual."""

    source: Literal["circular", "brief"]
    document_id: uuid.UUID | None = None
    brief: Text | None = Field(default=None, max_length=4000)
    whatsapp: bool = False


class NoticeAiCitationOut(_Out):
    """The passage a sentence came from: a page of the circular, or a paragraph of your brief
    (``source`` null). ``quote`` is the passage sentence that supports it."""

    passage: int
    source: str | None = Field(description="sos://doc/{document_id}/v{n}#p{page}; null: brief")
    page: int | None
    quote: str


class NoticeAiSentenceOut(_Out):
    text: str
    citations: list[NoticeAiCitationOut] = Field(
        description="Empty only for a greeting or closing that states no fact."
    )


class NoticeAiPassageOut(_Out):
    """One passage the AI was given (numbered as in the citations)."""

    number: int
    page: int | None
    text: str


class NoticeAiDraftOut(_Out):
    """A cited draft for the editor (not saved). Every sentence names the passages it came from;
    sentences the passages did not support were left out (``dropped_sentences``)."""

    notice_id: uuid.UUID
    source: Literal["circular", "brief"]
    document_id: uuid.UUID | None
    title_en: str = Field(description="Empty when the AI's title was not supported: write one.")
    body_en: str
    sentences: list[NoticeAiSentenceOut]
    passages: list[NoticeAiPassageOut]
    whatsapp_title: str | None = Field(
        description="The short WhatsApp line (the WhatsApp message carries the notice title); "
        "null when not asked for or not supported."
    )
    dropped_sentences: int
    model: str
    prompt: str


class NoticeDownloadOut(_Out):
    url: str
    expires_at: dt.datetime
    filename: str
    mime_type: str


__all__ = [
    "AssigneeOut",
    "CircularDetail",
    "CircularOut",
    "CitationOut",
    "DueWindow",
    "MemberOut",
    "NoticeAiCitationOut",
    "NoticeAiDraftIn",
    "NoticeAiDraftOut",
    "NoticeAiPassageOut",
    "NoticeAiSentenceOut",
    "NoticeApproveIn",
    "NoticeCreate",
    "NoticeDownloadOut",
    "NoticeFileFormat",
    "NoticeOut",
    "NoticeRedraftIn",
    "NoticeRenderIn",
    "NoticeUpdate",
    "NoticeWithdrawIn",
    "ReadingOut",
    "ReviewIn",
    "SuggestionConfirmIn",
    "SuggestionDismissIn",
    "SuggestionOut",
    "TaskCreate",
    "TaskOut",
    "TaskStatus",
    "TaskStatusIn",
    "TaskUpdate",
    "TaskView",
]
