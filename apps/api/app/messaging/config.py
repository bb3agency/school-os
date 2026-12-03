"""Messaging configuration (``config.yaml`` next to this module; ADR-0043; FR-MSG-001..024).

Pure module (no database or web): loads and validates the packaged YAML once. Graph API
endpoints and version, opt-in rules, keywords, error-code classes, messaging limits, the
displayed cost estimate and retention periods live there (invariant 13).
"""

from __future__ import annotations

import datetime as dt
import unicodedata
from decimal import Decimal
from functools import lru_cache
from importlib import resources
from typing import Final, Literal, get_args

import yaml
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator, model_validator

OptinCategory = Literal["notices", "attendance", "fees"]
OPTIN_CATEGORIES: Final[tuple[OptinCategory, ...]] = get_args(OptinCategory)
Language = Literal["en", "te"]
LANGUAGES: Final[tuple[Language, ...]] = get_args(Language)
Keyword = Literal["stop", "join", "other"]
ReplyCode = Literal["on_leave", "call_me"]
REPLY_CODES: Final[tuple[ReplyCode, ...]] = get_args(ReplyCode)


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class GraphConfig(_Model):
    base_url: HttpUrl
    api_version: str = Field(pattern=r"^v[0-9]{1,3}\.[0-9]$")
    timeout_s: float = Field(gt=0, le=60)
    embedded_signup_version: str = Field(pattern=r"^v[0-9]+$")
    templates_page_size: int = Field(ge=1, le=500)

    @field_validator("base_url")
    @classmethod
    def _meta_only(cls, value: HttpUrl) -> HttpUrl:
        # The egress allowlist names graph.facebook.com only (docs/10 §11).
        if value.scheme != "https" or value.host != "graph.facebook.com":
            raise ValueError("the Graph API base URL must be https://graph.facebook.com")
        return value


class OptinConfig(_Model):
    categories: tuple[OptinCategory, ...]
    wording_version: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{2,39}$")
    join_code_length: int = Field(ge=6, le=16)
    join_code_alphabet: str = Field(min_length=20, max_length=64)
    join_code_days: int = Field(ge=1, le=90)
    max_slips_per_print: int = Field(ge=1, le=2000)
    max_decision_age_days: int = Field(ge=1, le=3650)

    @field_validator("categories")
    @classmethod
    def _all_categories(cls, value: tuple[OptinCategory, ...]) -> tuple[OptinCategory, ...]:
        if set(value) != set(OPTIN_CATEGORIES) or len(value) != len(OPTIN_CATEGORIES):
            raise ValueError("optin.categories must list notices, attendance and fees once")
        return value

    @field_validator("join_code_alphabet")
    @classmethod
    def _plain_alphabet(cls, value: str) -> str:
        if not value.isascii() or not value.isalnum() or value.upper() != value:
            raise ValueError("the join code alphabet is upper-case letters and digits")
        if len(set(value)) != len(value) or set(value) & set("0O1IL"):
            raise ValueError("the join code alphabet has no repeats and no look-alikes")
        return value


class KeywordConfig(_Model):
    stop: tuple[str, ...] = Field(min_length=1)
    join: tuple[str, ...] = Field(min_length=1)
    stop_button_payload: str = Field(pattern=r"^[A-Z_]{3,32}$")
    stop_button_labels: tuple[str, ...] = ()


class SendingConfig(_Model):
    inr_required_from: dt.date
    daily_cap_margin_percent: int = Field(ge=0, le=90)
    pausing_quality: tuple[str, ...]
    permanent_error_codes: frozenset[int]
    transient_error_codes: frozenset[int]
    max_attempts: int = Field(ge=1, le=10)
    retry_backoff_minutes: tuple[int, ...] = Field(min_length=1, max_length=9)
    early_close: dt.time
    early_close_purposes: frozenset[str]
    max_queue_hours: int = Field(ge=1, le=240)
    batch_per_run: int = Field(ge=1, le=10_000)
    claim_seconds: int = Field(ge=30, le=3600)

    @field_validator("retry_backoff_minutes")
    @classmethod
    def _within_an_hour(cls, value: tuple[int, ...]) -> tuple[int, ...]:
        # FR-MSG-016: up to 3 attempts within 60 minutes.
        if any(v < 1 for v in value) or sum(value) > 60:
            raise ValueError("retry backoff minutes must be positive and add up to at most 60")
        return value

    def backoff(self, attempts: int) -> dt.timedelta:
        """Wait after the ``attempts``-th failed try (1-based)."""
        steps = self.retry_backoff_minutes
        return dt.timedelta(minutes=steps[min(max(attempts, 1), len(steps)) - 1])


class BroadcastConfig(_Model):
    preview_minutes: int = Field(ge=1, le=240)
    max_sections: int = Field(ge=1, le=300)
    preview_retention_hours: int = Field(ge=1, le=720)
    # R2-3J (FR-MSG-025): most fee accounts in one manual reminder from the dues list.
    max_reminder_accounts: int = Field(ge=1, le=5000)


class AutomaticConfig(_Model):
    fee_reminder_time: dt.time


class ReachConfig(_Model):
    """FP-01 (FR-MSG-039..046): opt-in coverage and the reach follow-up lists."""

    # A message sent this long ago that was neither read on WhatsApp nor opened on its parent
    # page counts as "not opened" (a follow-up list, never an automatic resend).
    not_opened_hours: int = Field(ge=1, le=240)
    # Most students listed in one follow-up list (a section or a broadcast audience).
    max_list_rows: int = Field(ge=10, le=5000)
    # FP-10 (FR-LANG-013, FR-LANG-014; lead default, PO to confirm): the per-language rows count
    # the category's messages of this many days and suppress any count below min_count.
    language_window_days: int = Field(default=90, ge=7, le=400)
    min_count: int = Field(default=5, ge=1, le=50)


RejectReason = Literal["not_the_parent", "number_not_confirmed", "duplicate", "other"]
REJECT_REASONS: Final[tuple[RejectReason, ...]] = get_args(RejectReason)


class ContactChangeConfig(_Model):
    """FP-06 (FR-MSG-076..085; lead decision D88, PO to confirm): change-of-number slips and the
    requests a ``JOIN <code>`` from the new number makes."""

    # A change-of-number code is valid this many days (shorter than a join slip's 30).
    code_days: int = Field(ge=1, le=60)
    # A request not decided this many days after the parent sent it expires.
    decide_days: int = Field(ge=1, le=90)
    # Most requests one WhatsApp number may make in 24 hours (code guessing, mistakes).
    max_requests_per_number_per_day: int = Field(ge=1, le=10)
    # Slips and requests are deleted this many days after they were printed.
    keep_days: int = Field(ge=30, le=800)
    # "Numbers to check" (FR-MSG-084): messages failed in the last ``check_window_days`` with a
    # Meta error that means the number is wrong, or the last ``check_after_failures`` finished
    # messages to the guardian's current number all failed.
    check_window_days: int = Field(ge=7, le=395)
    check_error_codes: tuple[int, ...] = Field(min_length=1, max_length=20)
    check_after_failures: int = Field(ge=2, le=10)
    max_list_rows: int = Field(ge=10, le=5000)


ClosureReason = Literal["weather", "heat", "bandh", "government_order", "local_situation", "other"]
CLOSURE_REASONS: Final[tuple[ClosureReason, ...]] = get_args(ClosureReason)


class ClosureReasonText(_Model):
    en: str = Field(min_length=3, max_length=80)
    te: str = Field(min_length=3, max_length=80)


class ClosureConfig(_Model):
    """FP-02 (FR-MSG-047..055; ADR-0043 amendment of 2026-11-09, lead decision D85): the urgent
    closure message. It may be sent between ``window_start`` and ``window_end`` IST, also inside
    the school's quiet hours, and never outside that window."""

    window_start: dt.time
    window_end: dt.time
    # The closure may start today or within this many days, and last at most max_days days.
    max_days_ahead: int = Field(ge=0, le=30)
    max_days: int = Field(ge=1, le=31)
    # Shown on the principal's screen: closure messages sent in the last this many days.
    uses_window_days: int = Field(ge=7, le=366)
    # FP-02 follow-up (FR-MSG-060): the "school reopens" date may be at most this many days
    # after the day following the closure's last day (a closure extended by a few days).
    reopen_max_days_after: int = Field(ge=0, le=30)
    reasons: dict[ClosureReason, ClosureReasonText]

    @model_validator(mode="after")
    def _window(self) -> ClosureConfig:
        if not self.window_start < self.window_end:
            raise ValueError("closures.window_start must be before window_end (same IST day)")
        if set(self.reasons) != set(CLOSURE_REASONS):
            raise ValueError(f"closures.reasons must list {', '.join(CLOSURE_REASONS)}")
        return self


RateKey = Literal[
    "utility_out_of_window", "utility_in_window", "service_above_free_tier", "marketing"
]
RATE_KEYS: Final[tuple[RateKey, ...]] = get_args(RateKey)


class Rate(_Model):
    """One Meta rate in rupees per billable message before GST (FR-MSG-029). ``verified`` is
    false until the value is checked against Meta's INR rate card; ``used`` false for a category
    SchoolOS never sends (marketing)."""

    inr: Decimal = Field(gt=0, le=10)
    verified: bool
    used: bool = True
    effective_from: dt.date
    """The first day this rate applies (FR-MSG-087): months before it use ``earlier_rates``."""
    source: str = Field(min_length=10, max_length=400)


class EarlierRate(_Model):
    """A rate that applied before the current one (FR-MSG-087): from ``effective_from`` up to the
    next dated rate of the same key. ``inr`` may be 0 (a category Meta did not charge then)."""

    rate: RateKey
    inr: Decimal = Field(ge=0, le=10)
    effective_from: dt.date
    verified: bool
    source: str = Field(min_length=10, max_length=400)


class CostConfig(_Model):
    gst_percent: Decimal = Field(ge=0, le=50)
    rates_checked_on: dt.date
    rate_change_months: tuple[int, ...] = Field(min_length=1, max_length=12)
    service_free_per_month: int = Field(ge=0, le=1_000_000)
    in_window_purposes: frozenset[str]
    in_window_pricing_types: frozenset[str] = Field(min_length=1)
    """Meta's per-message ``pricing.type`` values that mean the message went inside an open
    customer service (or free entry point) window (FR-MSG-086)."""
    rates: dict[RateKey, Rate]
    earlier_rates: tuple[EarlierRate, ...] = ()

    @field_validator("rate_change_months")
    @classmethod
    def _months(cls, value: tuple[int, ...]) -> tuple[int, ...]:
        if any(m < 1 or m > 12 for m in value) or len(set(value)) != len(value):
            raise ValueError("rate_change_months are distinct months 1..12")
        return tuple(sorted(value))

    @field_validator("rates")
    @classmethod
    def _every_rate(cls, value: dict[RateKey, Rate]) -> dict[RateKey, Rate]:
        if set(value) != set(RATE_KEYS):
            raise ValueError(f"cost.rates must list {', '.join(RATE_KEYS)}")
        return value

    @model_validator(mode="after")
    def _dated(self) -> CostConfig:
        seen: set[tuple[str, dt.date]] = set()
        for earlier in self.earlier_rates:
            key = (earlier.rate, earlier.effective_from)
            if key in seen:
                raise ValueError(f"cost.earlier_rates repeats {earlier.rate} from {key[1]}")
            seen.add(key)
            if earlier.effective_from >= self.rates[earlier.rate].effective_from:
                raise ValueError(
                    f"cost.earlier_rates {earlier.rate} must start before the current rate"
                )
        return self

    def rate_on(self, key: RateKey, day: dt.date) -> Decimal:
        """Rupees per charged message of ``key`` before GST in force on ``day`` (FR-MSG-087):
        the dated rate with the latest ``effective_from`` on or before ``day``; a day before every
        dated rate takes the oldest one known."""
        current = self.rates[key]
        dated = sorted(
            [(r.effective_from, r.inr) for r in self.earlier_rates if r.rate == key]
            + [(current.effective_from, current.inr)]
        )
        chosen = dated[0][1]
        for start, inr in dated:
            if start <= day:
                chosen = inr
        return chosen

    @property
    def utility_rate_inr(self) -> Decimal:
        """The rate of a business-initiated utility template (broadcast and reminder previews)."""
        return self.rates["utility_out_of_window"].inr

    def next_rate_change(self, after: dt.date) -> dt.date:
        """The first day strictly after ``after`` on which Meta may change its rates (1 Jan,
        1 Apr, 1 Jul or 1 Oct with the shipped configuration)."""
        for year in (after.year, after.year + 1):
            for month in self.rate_change_months:
                day = dt.date(year, month, 1)
                if day > after:
                    return day
        raise AssertionError("unreachable: a rate-change month exists every year")

    def rates_recheck_due(self, today: dt.date) -> bool:
        """FR-MSG-031: Meta may have changed its rates since ``rates_checked_on``."""
        return today >= self.next_rate_change(self.rates_checked_on)


class RetentionConfig(_Model):
    provider_events_days: int = Field(ge=1, le=365)
    inbound_events_days: int = Field(ge=1, le=365)
    messages_days: int = Field(ge=30, le=3650)
    message_vars_days: int = Field(ge=1, le=3650)
    join_codes_after_expiry_days: int = Field(ge=0, le=365)
    absence_replies_days: int = Field(ge=30, le=3650)
    purge_batch_size: int = Field(ge=1, le=100_000)


class InboxConfig(_Model):
    max_attempts: int = Field(ge=1, le=20)
    batch_size: int = Field(ge=1, le=5000)
    # Meta retries for 7 days (168 h); older events are replays (YM-03).
    max_event_age_hours: int = Field(ge=168, le=24 * 60)


class AbsenceRepliesConfig(_Model):
    """FP-09 (FR-MSG-066..075; ADR-0043 amendment of 2026-11-15): the quick replies of the
    ``absence_alert`` template version that carries them."""

    template_version: int = Field(ge=2, le=99)
    fallback_version: int = Field(ge=1, le=99)
    payload_prefix: str = Field(pattern=r"^[A-Z_]{3,20}$")
    call_me_task_due_days: int = Field(ge=0, le=7)
    reply_window_days: int = Field(ge=1, le=14)
    max_range_days: int = Field(ge=1, le=62)

    @model_validator(mode="after")
    def _versions(self) -> AbsenceRepliesConfig:
        if self.fallback_version >= self.template_version:
            raise ValueError("absence_replies.fallback_version must be below template_version")
        return self

    def payload(self, code: ReplyCode) -> str:
        """The quick-reply payload sent with the template for ``code`` (static, no ids)."""
        return self.payload_prefix + code.upper()


class MessagingConfig(_Model):
    version: int = Field(ge=1)
    graph: GraphConfig
    optin: OptinConfig
    keywords: KeywordConfig
    auto_reply_per_day: int = Field(ge=0, le=5)
    sending: SendingConfig
    messaging_limits: dict[str, int]
    cost: CostConfig
    retention: RetentionConfig
    inbox: InboxConfig
    broadcasts: BroadcastConfig
    automatic: AutomaticConfig
    reach: ReachConfig
    closures: ClosureConfig
    contact_changes: ContactChangeConfig
    absence_replies: AbsenceRepliesConfig

    @model_validator(mode="after")
    def _age_inside_dedupe(self) -> MessagingConfig:
        # YM-03: every signed event young enough to be stored is still in the inbox dedupe.
        if self.inbox.max_event_age_hours >= self.retention.provider_events_days * 24:
            raise ValueError("inbox.max_event_age_hours must be below provider_events_days")
        return self

    def limit_for(self, tier: str | None) -> int | None:
        """Unique users per 24 hours for a Meta messaging-limit tier (``None`` when unknown)."""
        return self.messaging_limits.get(tier) if tier else None

    def default_daily_cap(self, tier: str | None) -> int | None:
        """Owner decision D25: Meta's limit minus the configured margin (10%)."""
        limit = self.limit_for(tier)
        if limit is None:
            return None
        return max(1, limit * (100 - self.sending.daily_cap_margin_percent) // 100)


@lru_cache(maxsize=1)
def load_config() -> MessagingConfig:
    text = resources.files("app.messaging").joinpath("config.yaml").read_text("utf-8")
    return MessagingConfig.model_validate(yaml.safe_load(text))


def _fold(value: str) -> str:
    """Keyword comparison form: NFC, no spaces or punctuation, upper case (FR-MSG-010)."""
    norm = unicodedata.normalize("NFC", value)
    kept = "".join(ch for ch in norm if unicodedata.category(ch)[0] in ("L", "M", "N"))
    return kept.upper()


def classify(text: str | None, button_payload: str | None = None) -> tuple[Keyword, str | None]:
    """Classify an inbound message: ``("stop", None)``, ``("join", code)`` or
    ``("other", None)``. Case, spacing and punctuation are ignored; English and Telugu keywords
    always work (ADR-0044 decision 8). The text itself is never kept by the caller."""
    cfg = load_config().keywords
    if button_payload is not None and button_payload == cfg.stop_button_payload:
        return "stop", None
    if not text:
        return "other", None
    folded = _fold(text)
    if folded in {_fold(k) for k in cfg.stop}:
        return "stop", None
    for keyword in cfg.join:
        word = _fold(keyword)
        if folded.startswith(word):
            code = folded[len(word) :]
            alphabet = set(load_config().optin.join_code_alphabet)
            length = load_config().optin.join_code_length
            if len(code) == length and set(code) <= alphabet:
                return "join", code
            return "join", None
    return "other", None


def asks_to_join(text: str | None) -> bool:
    """Whether a typed message is a request to get messages: a join keyword alone or followed by
    a join code ("JOIN", "join abcd2345"), not a sentence that happens to start with it
    ("Joining tomorrow"). Such a message lifts the number's STOP (FR-MSG-120)."""
    keyword, code = classify(text)
    if keyword != "join":
        return False
    return code is not None or _fold(text or "") in {_fold(k) for k in load_config().keywords.join}


def reply_code(button_payload: str | None) -> ReplyCode | None:
    """The absence reply a quick-reply payload stands for (FP-09, FR-MSG-068), else ``None``.
    Only the exact payloads SchoolOS sent count: a typed text never becomes a reply."""
    if not button_payload:
        return None
    cfg = load_config().absence_replies
    return next((c for c in REPLY_CODES if cfg.payload(c) == button_payload), None)


__all__ = [
    "CLOSURE_REASONS",
    "LANGUAGES",
    "OPTIN_CATEGORIES",
    "RATE_KEYS",
    "REJECT_REASONS",
    "REPLY_CODES",
    "ClosureConfig",
    "ClosureReason",
    "ContactChangeConfig",
    "Keyword",
    "Language",
    "MessagingConfig",
    "OptinCategory",
    "Rate",
    "RateKey",
    "RejectReason",
    "ReplyCode",
    "asks_to_join",
    "classify",
    "load_config",
    "reply_code",
]
