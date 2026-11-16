"""Pydantic v2 IO models for sibling concessions (docs/09 "Fees"; FR-FEE-226..245; US-4301..).

The school's rule suggests a concession for the second and later child of a family (children
sharing a guardian, FM-07). A suggestion becomes an ordinary maker-checker concession request of
type ``sibling``; ending one is an ordinary ``concession_reversal`` adjustment request. Inputs
forbid unknown fields; money is exact (strings out). Ids, names and class only: never a date of
birth or an admission date in an answer (the order is shown as the child's position).
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Literal

from pydantic import Field

from app.fees.schemas import (
    AdjustmentOut,
    ConcessionBasis,
    ConcessionOut,
    Money,
    Note,
    PositiveMoney,
    _In,
    _Out,
)

SiblingOrder = Literal["date_of_birth", "admission_date"]
SiblingSuggestionStatus = Literal[
    "suggested", "requested", "approved", "nothing_to_concede", "order_unknown"
]
SiblingEndReason = Literal["no_longer_qualifies", "tier_changed"]
SiblingEndStatus = Literal["suggested", "end_requested", "nothing_to_reverse"]


# --- the rule (FR-FEE-226, FR-FEE-227) -----------------------------------------------------------


class SiblingTierIn(_In):
    """From the ``from_position``-th child on (2 = the second child): ``percent`` of each covered
    line's charge, or a fixed ``amount`` per child and year spread over the covered lines."""

    from_position: int = Field(ge=2, le=10)
    basis: ConcessionBasis
    value: PositiveMoney


class SiblingRuleIn(_In):
    """The school's sibling rule (``fee.manage``). ``enabled = false`` keeps it but stops new
    suggestions. ``cap``: at most this much per child and year from the rule."""

    enabled: bool
    order_by: SiblingOrder
    head_ids: list[uuid.UUID] = Field(min_length=1, max_length=40)
    tiers: list[SiblingTierIn] = Field(min_length=1, max_length=6)
    cap: PositiveMoney | None = None


class SiblingTierOut(_Out):
    from_position: int
    basis: ConcessionBasis
    value: Money


class SiblingRuleExample(_Out):
    """A versioned example (``siblings.yaml``), never applied by itself; ``head_ids`` are the
    school's active heads of the example's kinds."""

    key: str
    label: str
    order_by: SiblingOrder
    head_ids: list[uuid.UUID]
    tiers: list[SiblingTierOut]
    cap: Money | None


class SiblingRuleOut(_Out):
    """``configured = false``: the school has no rule (the default)."""

    configured: bool
    enabled: bool
    order_by: SiblingOrder | None
    head_ids: list[uuid.UUID]
    tiers: list[SiblingTierOut]
    cap: Money | None
    version: int | None
    updated_at: dt.datetime | None
    updated_by_name: str | None
    examples: list[SiblingRuleExample]


# --- suggestions (FR-FEE-228..234) ---------------------------------------------------------------


class SiblingTarget(_Out):
    instalment_no: int
    head_id: uuid.UUID
    amount: Money


class SiblingSuggestion(_Out):
    """One child at the second or later position of a family with a fee account in the year.
    ``status``: ``suggested`` (may be requested), ``requested`` / ``approved`` (a sibling
    concession is already pending or approved on the account, by rule or by hand),
    ``nothing_to_concede`` (the covered lines are paid, sponsored or already conceded),
    ``order_unknown`` (a child of the family has no date to order by; fix the record)."""

    student_id: uuid.UUID
    display_name: str | None
    admission_no: str | None
    class_section: str | None
    account_id: uuid.UUID
    position: int | None
    family_size: int
    status: SiblingSuggestionStatus
    basis: ConcessionBasis | None
    value: Money | None
    estimated_amount: Money
    targets: list[SiblingTarget]
    skipped_lines: int
    concession_id: uuid.UUID | None


class SiblingEndSuggestion(_Out):
    """An approved rule concession whose child no longer qualifies (a sibling left) or now falls
    into another tier. Ending is a reversal request for the instalments not yet due; nothing ends
    by itself."""

    concession_id: uuid.UUID
    student_id: uuid.UUID
    display_name: str | None
    class_section: str | None
    account_id: uuid.UUID
    position_then: int
    position_now: int | None
    family_size_now: int
    reason_code: SiblingEndReason
    approved_amount: Money
    reversible_amount: Money
    status: SiblingEndStatus


class SiblingSuggestionsOut(_Out):
    academic_year_id: uuid.UUID | None
    as_of: dt.date
    rule_enabled: bool
    rule_version: int | None
    families: int
    suggested: int
    suggestions: list[SiblingSuggestion]
    ends: list[SiblingEndSuggestion]


class SiblingRequestsIn(_In):
    """Turn suggestions into concession requests (``fee.concession.request``; one transaction).
    The server recomputes each suggestion; amounts are never taken from the client."""

    academic_year_id: uuid.UUID
    account_ids: list[uuid.UUID] = Field(min_length=1, max_length=200)
    reason: Note | None = None


class SiblingSkipped(_Out):
    id: uuid.UUID
    code: str


class SiblingRequestsOut(_Out):
    requested: list[ConcessionOut]
    skipped: list[SiblingSkipped]


class SiblingEndsIn(_In):
    """Ask to end rule concessions (``fee.manage``): one ``concession_reversal`` adjustment
    request per instalment not yet due, approved by another person."""

    academic_year_id: uuid.UUID
    concession_ids: list[uuid.UUID] = Field(min_length=1, max_length=200)
    reason: Note | None = None


class SiblingEndsOut(_Out):
    adjustments: list[AdjustmentOut]
    skipped: list[SiblingSkipped]


# --- report (FR-FEE-238..240) --------------------------------------------------------------------


class SiblingReportRow(_Out):
    """Rule concessions of one position (2 = second child; the last row is that position and
    later). ``approved_amount`` is what the approvals posted; ``reversed_amount`` what approved
    reversals added back; ``net_cost`` is the cost to the school."""

    position: int
    requests: int
    pending: int
    approved: int
    approved_amount: Money
    reversed_amount: Money
    net_cost: Money


class SiblingReportOut(_Out):
    academic_year_id: uuid.UUID | None
    academic_year_label: str | None
    rows: list[SiblingReportRow]
    total_approved: Money
    total_reversed: Money
    total_net_cost: Money
    by_hand_approved: int
    by_hand_amount: Money


__all__ = [
    "SiblingEndSuggestion",
    "SiblingEndsIn",
    "SiblingEndsOut",
    "SiblingReportOut",
    "SiblingReportRow",
    "SiblingRequestsIn",
    "SiblingRequestsOut",
    "SiblingRuleExample",
    "SiblingRuleIn",
    "SiblingRuleOut",
    "SiblingSkipped",
    "SiblingSuggestion",
    "SiblingSuggestionsOut",
    "SiblingTarget",
    "SiblingTierIn",
    "SiblingTierOut",
]
