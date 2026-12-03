"""Pydantic IO for the committees register (docs/09 "Committees"; FC-05; FR-CMT-001..FR-CMT-030;
ADR-0068).

Inputs forbid unknown fields and trim text. Members are adults (staff picked from the school's
members, parents and external members typed: name and role, a phone only if the school wants
it). Minutes and action points are typed by staff: never a student's name.
"""

from __future__ import annotations

import datetime as dt
import unicodedata
import uuid
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from app.compliance.safety_schemas import CheckStateOut
from app.compliance.schemas import DocumentRefOut

Category = Literal["staff", "parent", "external"]
CommitteeStatus = Literal["active", "dissolved"]
MemberStatus = Literal["active", "left"]
TermStateOut = Literal["ok", "ending", "ended", "open"]
MeetingStateOut = Literal["ok", "due_soon", "overdue", "none"]
CompositionState = Literal["ok", "incomplete", "no_hints"]
Key = Annotated[str, Field(max_length=63, pattern=r"^[a-z][a-z0-9_]{1,62}$")]


def _nfc(value: str | None) -> str | None:
    if value is None:
        return None
    out = unicodedata.normalize("NFC", value).strip()
    return out or None


Name = Annotated[str | None, Field(default=None, max_length=120), AfterValidator(_nfc)]
Minutes = Annotated[str | None, Field(default=None, max_length=10000), AfterValidator(_nfc)]
Phone = Annotated[str | None, Field(default=None, max_length=20)]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


# --- inputs -------------------------------------------------------------------------------------


class CommitteeCreate(_In):
    """Set up a committee (one active committee per kind; ``other`` needs a name)."""

    kind: Key
    name: Name = Field(
        default=None, description="The committee's name (3-120); required for kind 'other'."
    )
    term_start: dt.date = Field(description="The day the committee was constituted.")
    term_end: dt.date | None = Field(
        default=None, description="The day its term ends (empty: no end date)."
    )
    list_document_id: uuid.UUID | None = Field(
        default=None,
        description="The signed list of members in Documents (e.g. for the Appendix IX SMC list).",
    )


class CommitteeUpdate(_In):
    """Change the committee's name, term or list document (the whole set; ``If-Match``)."""

    name: Name = None
    term_start: dt.date
    term_end: dt.date | None = None
    list_document_id: uuid.UUID | None = None


class CommitteeMemberCreate(_In):
    """Add a member: a staff member (``membership_id``) or a typed parent or external member
    (``name``; adults only, never a student)."""

    category: Category
    membership_id: uuid.UUID | None = Field(
        default=None, description="Staff only: an active member of the school."
    )
    name: Name = Field(default=None, description="Parents and external members only (2-120).")
    role: Key = Field(description="A role key of the catalogue (e.g. presiding_officer).")
    is_woman: bool | None = Field(
        default=None,
        description="Only on committees with a women rule (POSH, RTE SMC, child protection).",
    )
    phone: Phone = Field(
        default=None,
        description="Parents and external members only, optional: an Indian mobile number. "
        "Stored encrypted; shown only to those who manage committees; erased when they leave.",
    )
    from_on: dt.date | None = Field(
        default=None, description="The day they joined (default today)."
    )


class CommitteeMemberUpdate(_In):
    """Change a member's role, name, phone or start date (``If-Match``; a null phone clears
    it)."""

    name: Name = None
    role: Key
    is_woman: bool | None = None
    phone: Phone = None
    from_on: dt.date


class CommitteeMemberRemove(_In):
    """Record that a member left (``If-Match``)."""

    left_on: dt.date | None = Field(default=None, description="Default today.")


class CommitteeActionIn(_In):
    text: Annotated[str, Field(min_length=1, max_length=300), AfterValidator(_nfc)]
    owner_member_id: uuid.UUID | None = Field(
        default=None, description="A member of this committee who will do it."
    )
    due_on: dt.date | None = None
    done: bool = False


class CommitteeMeetingIn(_In):
    """A meeting the committee held. Never type a student's name in the minutes or action
    points; a full Aadhaar number is masked before it is stored. Confidential committees take
    the minutes only as a document."""

    held_on: dt.date = Field(description="The day it was held (not in the future).")
    attendee_ids: list[uuid.UUID] = Field(
        default_factory=list, max_length=100, description="Members of this committee who came."
    )
    minutes_text: Minutes = Field(
        default=None, description="Typed minutes (at most 10,000 characters)."
    )
    minutes_document_id: uuid.UUID | None = Field(
        default=None, description="The signed minutes in Documents (you must be able to see it)."
    )
    action_points: list[CommitteeActionIn] = Field(default_factory=list, max_length=30)


# --- outputs ------------------------------------------------------------------------------------


class CommitteeRoleOut(BaseModel):
    key: str
    label: str


class CommitteeRoleRuleOut(BaseModel):
    role: str
    role_label: str
    min: int
    max: int | None
    woman: bool
    category: Category | None


class CommitteeCompositionOut(BaseModel):
    min_members: int | None
    women_min: int | None
    women_share_min: float | None
    category_share_min: dict[str, float]
    roles: list[CommitteeRoleRuleOut]
    asks_gender: bool


class CommitteeKindOut(BaseModel):
    kind: str
    label: str
    boards: list[str]
    confidential: bool = Field(description="Minutes only as a document (no typed minutes).")
    term_months: int | None
    meetings_per_year: int | None
    composition: CommitteeCompositionOut
    note: str
    applies_note: str | None
    source: str
    verified: bool
    applies: bool = Field(description="It applies to this school's boards.")
    disclosure_items: list[str]


class CommitteeIssueOut(BaseModel):
    """One gap against the kind's hints. ``code``: ``too_few_members``, ``role_missing``,
    ``role_too_many``, ``role_must_be_woman``, ``role_wrong_category``, ``too_few_women``,
    ``women_share_low``, ``category_share_low``, ``gender_not_recorded``."""

    code: str
    role: str | None = None
    role_label: str | None = None
    category: str | None = None
    needed: int | None = None
    have: int | None = None


class CommitteeSummaryOut(BaseModel):
    id: uuid.UUID
    kind: str
    kind_label: str
    name: str | None
    display_name: str = Field(description="The name, or the kind's label.")
    confidential: bool
    status: CommitteeStatus
    term_start: dt.date
    term_end: dt.date | None
    term_state: TermStateOut
    active_members: int
    composition_state: CompositionState
    issues_count: int
    last_meeting_on: dt.date | None
    next_meeting_due: dt.date | None
    meeting_state: MeetingStateOut
    version: int


class CommitteeCountsOut(BaseModel):
    committees: int
    composition_incomplete: int
    meetings_due: int = Field(description="Meetings overdue or due soon.")
    terms_ending: int = Field(description="Terms ending soon or ended.")
    missing_kinds: int = Field(description="Kinds that apply to the school with no committee.")


class CommitteeStaffOut(BaseModel):
    membership_id: uuid.UUID
    display_name: str


class CommitteesOverviewOut(BaseModel):
    items: list[CommitteeSummaryOut]
    dissolved: list[CommitteeSummaryOut]
    counts: CommitteeCountsOut
    missing_kinds: list[str] = Field(
        description="Kinds that apply to the school's boards with no active committee."
    )
    kinds: list[CommitteeKindOut]
    roles: list[CommitteeRoleOut]
    staff: list[CommitteeStaffOut] = Field(
        description="Active staff to pick from (only for those who manage committees)."
    )
    term_due_soon_days: int
    meeting_due_soon_days: int
    verified: bool
    today: dt.date


class CommitteeMemberOut(BaseModel):
    id: uuid.UUID
    category: Category
    membership_id: uuid.UUID | None
    display_name: str | None = Field(description="Staff: their display name; others: as typed.")
    role: str
    role_label: str
    is_woman: bool | None
    has_phone: bool
    phone: str | None = Field(description="Only for those who manage committees.")
    from_on: dt.date
    left_on: dt.date | None
    status: MemberStatus
    staff_active: bool | None = Field(description="Staff only: still an active member.")
    version: int


class CommitteeActionOut(BaseModel):
    text: str
    owner_member_id: uuid.UUID | None
    owner_name: str | None
    due_on: dt.date | None
    done: bool


class CommitteeMeetingOut(BaseModel):
    id: uuid.UUID
    committee_id: uuid.UUID
    held_on: dt.date
    attendee_ids: list[uuid.UUID]
    attendees_count: int
    has_minutes_text: bool
    minutes_document: DocumentRefOut | None = Field(
        description="The minutes document; its title only if you can see it."
    )
    action_points: list[CommitteeActionOut]
    open_actions: int
    status: Literal["recorded", "removed"]
    recorded_by_name: str | None
    created_at: dt.datetime
    version: int


class CommitteeAttendeeOut(BaseModel):
    member_id: uuid.UUID
    display_name: str | None
    role_label: str


class CommitteeMeetingDetailOut(CommitteeMeetingOut):
    committee_name: str
    committee_kind_label: str
    confidential: bool
    minutes_text: str | None
    attendees: list[CommitteeAttendeeOut]
    members: list[CommitteeMemberOut] = Field(
        description="The committee's members (to pick attendees and action owners)."
    )
    masked: bool = Field(
        default=False,
        description="A full Aadhaar number typed in the minutes or action points was masked.",
    )


class CommitteeReturnOut(BaseModel):
    """A yearly return the committee prepares, logged under Safety checks (FR-FIT-104)."""

    kind: str = Field(description="The check kind to log when it was sent.")
    label: str
    note: str
    state: CheckStateOut
    last_done_on: dt.date | None
    next_due: dt.date | None


class CommitteeDetailOut(CommitteeSummaryOut):
    list_document: DocumentRefOut | None
    members: list[CommitteeMemberOut]
    meetings: list[CommitteeMeetingOut]
    issues: list[CommitteeIssueOut]
    kind_info: CommitteeKindOut
    suggested_term_end: dt.date | None
    returns: list[CommitteeReturnOut] = Field(default_factory=list)
    dissolved_at: dt.datetime | None
    created_at: dt.datetime


__all__ = [
    "CommitteeActionIn",
    "CommitteeActionOut",
    "CommitteeAttendeeOut",
    "CommitteeCompositionOut",
    "CommitteeCountsOut",
    "CommitteeCreate",
    "CommitteeDetailOut",
    "CommitteeIssueOut",
    "CommitteeKindOut",
    "CommitteeMeetingDetailOut",
    "CommitteeMeetingIn",
    "CommitteeMeetingOut",
    "CommitteeMemberCreate",
    "CommitteeMemberOut",
    "CommitteeMemberRemove",
    "CommitteeMemberUpdate",
    "CommitteeReturnOut",
    "CommitteeRoleOut",
    "CommitteeRoleRuleOut",
    "CommitteeStaffOut",
    "CommitteeSummaryOut",
    "CommitteeUpdate",
    "CommitteesOverviewOut",
]
