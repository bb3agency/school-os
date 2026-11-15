"""The recurring-mandate (UPI Autopay) provider interface (ADR-0064 decisions 2-5; FR-FEE-180..199).

Like :mod:`.base`, a mandate provider talks to **one school's own** account: the school is the
merchant, the parent's bank debits the parent's account and credits the school's; SchoolOS never
receives, holds or routes money (ADR-0042 decision 2). Implementations: :mod:`.razorpay_autopay`
(Razorpay Recurring Payments over httpx, no SDK) and :mod:`.autopay_fake` (deterministic and
offline; local and CI only, refused in staging/prod).

What crosses this interface is reduced to what SchoolOS keeps: the provider's ids (registration
link, customer, token, order, payment), statuses and exact ``Decimal`` rupee amounts. The payer's
UPI ID (VPA), bank, contact and email never leave this package (ADR-0064 decision 4).

Errors are :class:`app.fees.providers.base.ProviderError` (same codes).
"""

from __future__ import annotations

import datetime as dt
import threading
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Literal, Protocol, runtime_checkable

from app.core.config import PaymentsProviderMode, Settings
from app.fees.payments_runtime import settings as payments_settings
from app.fees.providers.base import Credentials

# created: registration link made, not yet authorised; active: the payer authorised it (the
# provider's token is confirmed); paused: the payer paused it in their UPI app; cancelled: the
# payer, the school or the provider ended it; rejected: authorisation failed; expired: the
# registration page closed unused.
MandateStatus = Literal["created", "active", "paused", "cancelled", "rejected", "expired"]
# notified: requested, the payer's pre-debit notification is out, the debit is pending;
# captured: the money reached the school's account; failed: the debit did not go through.
DebitStatus = Literal["notified", "captured", "failed"]


@dataclass(frozen=True, slots=True)
class MandateRequest:
    """Everything the registration carries (ADR-0064 decision 4): no child or guardian detail;
    ``customer_label`` is a pseudonymous name (``Fee account <code>``)."""

    reference_id: str
    customer_label: str
    description: str
    max_amount: Decimal
    registration_amount: Decimal
    frequency: str
    expire_at: dt.datetime
    link_expire_by: dt.datetime
    notes: dict[str, str]


@dataclass(frozen=True, slots=True)
class MandateLink:
    """The provider's hosted registration page for one mandate."""

    id: str
    customer_id: str
    short_url: str


@dataclass(frozen=True, slots=True)
class Mandate:
    """A mandate as the provider reports it on a re-fetch (never trusted from a webhook)."""

    link_id: str
    customer_id: str
    token_id: str | None
    status: MandateStatus
    max_amount: Decimal | None


@dataclass(frozen=True, slots=True)
class DebitRequest:
    """One debit under a confirmed mandate: ``reference`` is ``ap_<debit id hex>`` (the
    provider order's ``receipt``)."""

    customer_id: str
    token_id: str
    amount: Decimal
    reference: str
    description: str
    notes: dict[str, str]


@dataclass(frozen=True, slots=True)
class Debit:
    """A debit as the provider reports it: its order, the payment (once attempted), status,
    amount and currency."""

    order_id: str
    reference: str | None
    payment_id: str | None
    status: DebitStatus
    amount: Decimal
    currency: str
    at: dt.datetime | None = field(default=None)


@runtime_checkable
class MandateProvider(Protocol):
    """Every mandate call SchoolOS makes (ADR-0064 decision 3). There is no payout, transfer,
    Route account or refund here (refunds of a debit go through the online-refund flow of
    ADR-0042, FR-PAY-011)."""

    name: str

    def create_mandate(self, creds: Credentials, request: MandateRequest) -> MandateLink: ...
    def fetch_mandate(
        self, creds: Credentials, link_id: str, customer_id: str, token_id: str | None
    ) -> Mandate: ...
    def cancel_mandate(
        self, creds: Credentials, link_id: str, customer_id: str, token_id: str | None
    ) -> None: ...
    def create_debit(self, creds: Credentials, request: DebitRequest) -> Debit: ...
    def fetch_debit(self, creds: Credentials, order_id: str) -> Debit: ...


_lock = threading.Lock()
_override: MandateProvider | None = None


def get_mandate_provider(settings: Settings | None = None) -> MandateProvider:
    """The configured mandate provider (a test override first); the fake is refused in
    staging/prod, as for payment links."""
    with _lock:
        if _override is not None:
            return _override
    s = settings or payments_settings()
    if s.effective_payments_provider_mode is PaymentsProviderMode.FAKE:
        if s.is_production_like:
            raise RuntimeError(f"the fake mandate provider is refused in {s.env}")
        from app.fees.providers.autopay_fake import FakeMandateProvider  # noqa: PLC0415

        return FakeMandateProvider()
    from app.fees.providers.razorpay_autopay import RazorpayMandateProvider  # noqa: PLC0415

    return RazorpayMandateProvider(s)


def set_mandate_provider(provider: MandateProvider | None) -> None:
    """Install (or with ``None`` remove) a mandate provider for this process (tests)."""
    global _override  # noqa: PLW0603 - process-wide test hook by design
    with _lock:
        _override = provider


__all__ = [
    "Debit",
    "DebitRequest",
    "DebitStatus",
    "Mandate",
    "MandateLink",
    "MandateProvider",
    "MandateRequest",
    "MandateStatus",
    "get_mandate_provider",
    "set_mandate_provider",
]
