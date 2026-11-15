"""Deterministic offline mandate provider for local development and CI (ADR-0064; refused in
staging and production by :func:`app.fees.providers.autopay.get_mandate_provider`).

It behaves like Razorpay Recurring Payments closely enough for the service and the tests:
credentials whose secret starts with ``bad`` are refused (401); a registration is
``inv_FAKE…`` with a ``cust_FAKE…`` customer and a hosted page on ``rzp.example.test``; a test
plays the payer with :meth:`FakeAutopayState.authorize`, :meth:`~FakeAutopayState.reject`,
:meth:`~FakeAutopayState.pause`, :meth:`~FakeAutopayState.resume` and
:meth:`~FakeAutopayState.cancel_by_payer`, and the bank with
:meth:`~FakeAutopayState.execute`, which refuses to debit sooner than the RBI notice after the
debit was requested or more than the mandate's maximum (``ProviderError``) and fails the
debit of a mandate that is not confirmed.
:func:`webhook_body` builds a Razorpay-shaped webhook (``token.*``, ``payment.captured``,
``payment.failed``) from the recorded synthetic fixtures (no real payer data; the parser drops
payer fields anyway). No network.
"""

from __future__ import annotations

import copy
import datetime as dt
import itertools
import json
import threading
from dataclasses import dataclass, field, replace
from decimal import Decimal
from typing import Any, Final

from app.fees.providers.autopay import (
    Debit,
    DebitRequest,
    Mandate,
    MandateLink,
    MandateRequest,
    MandateStatus,
)
from app.fees.providers.base import Credentials, ProviderError
from app.fees.providers.fake import FIXTURES, fixture
from app.fees.providers.razorpay import to_paise

_ids = itertools.count(1)
# The provider never debits sooner than this after the request (RBI pre-debit notice).
NOTICE: Final = dt.timedelta(hours=24)
_TOKEN_STATUS: Final[dict[MandateStatus, str]] = {
    "created": "initiated",
    "active": "confirmed",
    "paused": "paused",
    "cancelled": "cancelled",
    "rejected": "rejected",
    "expired": "rejected",
}


def _letters(n: int) -> str:
    out = ""
    for _ in range(8):
        n, rest = divmod(n, 26)
        out = chr(ord("A") + rest) + out
    return out


def _next(prefix: str) -> str:
    return f"{prefix}FAKE{_letters(next(_ids))}"


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC).replace(microsecond=0)


@dataclass
class FakeAutopayState:
    """What the fake mandate provider holds and was asked to do (tests read and set it)."""

    mandates: dict[str, Mandate] = field(default_factory=dict)
    owners: dict[str, str] = field(default_factory=dict)
    requests: dict[str, MandateRequest] = field(default_factory=dict)
    debits: dict[str, Debit] = field(default_factory=dict)
    debit_requests: dict[str, DebitRequest] = field(default_factory=dict)
    debit_owner: dict[str, str] = field(default_factory=dict)
    notified_at: dict[str, dt.datetime] = field(default_factory=dict)
    calls: list[tuple[str, str]] = field(default_factory=list)
    fail_next: dict[str, ProviderError] = field(default_factory=dict)
    lock: threading.RLock = field(default_factory=threading.RLock)

    def reset(self) -> None:
        with self.lock:
            for value in (
                self.mandates,
                self.owners,
                self.requests,
                self.debits,
                self.debit_requests,
                self.debit_owner,
                self.notified_at,
                self.fail_next,
            ):
                value.clear()
            self.calls.clear()

    # --- the payer and the bank (test helpers) ----------------------------------------------------

    def _set(self, link_id: str, status: MandateStatus, **changes: Any) -> Mandate:
        with self.lock:
            mandate = replace(self.mandates[link_id], status=status, **changes)
            self.mandates[link_id] = mandate
            return mandate

    def authorize(self, link_id: str) -> Mandate:
        """The payer approves the mandate in their UPI app: a confirmed token."""
        with self.lock:
            current = self.mandates[link_id]
            token = current.token_id or _next("token_")
            return self._set(link_id, "active", token_id=token)

    def reject(self, link_id: str) -> Mandate:
        return self._set(link_id, "rejected")

    def pause(self, link_id: str) -> Mandate:
        return self._set(link_id, "paused")

    def resume(self, link_id: str) -> Mandate:
        return self._set(link_id, "active")

    def cancel_by_payer(self, link_id: str) -> Mandate:
        return self._set(link_id, "cancelled")

    def by_reference(self, reference_id: str) -> Mandate | None:
        with self.lock:
            for link_id, req in self.requests.items():
                if req.reference_id == reference_id:
                    return self.mandates[link_id]
            return None

    def debit_for_reference(self, reference: str) -> Debit | None:
        with self.lock:
            return next((d for d in self.debits.values() if d.reference == reference), None)

    def age(self, order_id: str, hours: int = 25) -> None:
        """Pretend the debit was requested ``hours`` ago (the notice window has passed)."""
        with self.lock:
            self.notified_at[order_id] = _now() - dt.timedelta(hours=hours)

    def execute(self, order_id: str, *, success: bool = True) -> Debit:
        """The bank runs the debit: captured, or failed (also when the mandate is not active).
        Refused (``ProviderError``) sooner than the notice after the request or above the
        mandate maximum: what the real rails refuse."""
        with self.lock:
            debit = self.debits[order_id]
            req = self.debit_requests[order_id]
            mandate = next(m for m in self.mandates.values() if m.token_id == req.token_id)
            if _now() - self.notified_at[order_id] < NOTICE:
                raise ProviderError("debit_before_notice")
            if mandate.max_amount is not None and debit.amount > mandate.max_amount:
                raise ProviderError("above_mandate_maximum")
            ok = success and mandate.status == "active"
            done = replace(
                debit,
                payment_id=debit.payment_id or _next("pay_"),
                status="captured" if ok else "failed",
                at=_now(),
            )
            self.debits[order_id] = done
            return done

    def set_debit(self, order_id: str, **changes: Any) -> Debit:
        with self.lock:
            self.debits[order_id] = replace(self.debits[order_id], **changes)
            return self.debits[order_id]


STATE = FakeAutopayState()


class FakeMandateProvider:
    """``MandateProvider`` that never leaves the process."""

    name = "fake"

    def __init__(self, state: FakeAutopayState | None = None) -> None:
        self.state = state or STATE

    def _enter(self, method: str, creds: Credentials) -> None:
        with self.state.lock:
            self.state.calls.append((method, creds.fingerprint))
            failure = self.state.fail_next.pop(method, None)
        if failure is not None:
            raise failure
        secret = creds.key_secret if creds.key_secret is not None else creds.access_token
        if not secret or secret.startswith("bad"):
            raise ProviderError("auth_failed", status=401)

    def _owned(self, creds: Credentials, link_id: str) -> Mandate:
        if self.state.owners.get(link_id) != creds.fingerprint:
            raise ProviderError("not_found", status=404)
        return self.state.mandates[link_id]

    def create_mandate(self, creds: Credentials, request: MandateRequest) -> MandateLink:
        self._enter("create_mandate", creds)
        to_paise(request.max_amount)
        if request.max_amount < Decimal("1.00"):
            raise ProviderError("invalid_request", status=400)
        with self.state.lock:
            if any(r.reference_id == request.reference_id for r in self.state.requests.values()):
                raise ProviderError("invalid_request", status=400)
            link_id, customer_id = _next("inv_"), _next("cust_")
            self.state.mandates[link_id] = Mandate(
                link_id=link_id,
                customer_id=customer_id,
                token_id=None,
                status="created",
                max_amount=request.max_amount,
            )
            self.state.owners[link_id] = creds.fingerprint
            self.state.requests[link_id] = request
            return MandateLink(
                id=link_id,
                customer_id=customer_id,
                short_url=f"https://rzp.example.test/fake/autopay/{_letters(next(_ids))}",
            )

    def fetch_mandate(
        self, creds: Credentials, link_id: str, customer_id: str, token_id: str | None
    ) -> Mandate:
        self._enter("fetch_mandate", creds)
        with self.state.lock:
            mandate = self._owned(creds, link_id)
            if mandate.customer_id != customer_id:
                raise ProviderError("not_found", status=404)
            return mandate

    def cancel_mandate(
        self, creds: Credentials, link_id: str, customer_id: str, token_id: str | None
    ) -> None:
        self._enter("cancel_mandate", creds)
        with self.state.lock:
            mandate = self._owned(creds, link_id)
            if mandate.status in ("rejected", "expired"):
                return
            self.state.mandates[link_id] = replace(mandate, status="cancelled")

    def create_debit(self, creds: Credentials, request: DebitRequest) -> Debit:
        self._enter("create_debit", creds)
        to_paise(request.amount)
        with self.state.lock:
            mandate = next(
                (
                    m
                    for k, m in self.state.mandates.items()
                    if m.token_id == request.token_id
                    and m.customer_id == request.customer_id
                    and self.state.owners.get(k) == creds.fingerprint
                ),
                None,
            )
            if mandate is None:
                raise ProviderError("not_found", status=404)
            if mandate.status != "active" or (
                mandate.max_amount is not None and request.amount > mandate.max_amount
            ):
                raise ProviderError("invalid_request", status=400)
            if any(d.reference == request.reference for d in self.state.debits.values()):
                raise ProviderError("invalid_request", status=400)
            order_id = _next("order_")
            debit = Debit(
                order_id=order_id,
                reference=request.reference,
                payment_id=None,
                status="notified",
                amount=request.amount,
                currency="INR",
            )
            self.state.debits[order_id] = debit
            self.state.debit_requests[order_id] = request
            self.state.debit_owner[order_id] = creds.fingerprint
            self.state.notified_at[order_id] = _now()
            return debit

    def fetch_debit(self, creds: Credentials, order_id: str) -> Debit:
        self._enter("fetch_debit", creds)
        with self.state.lock:
            if self.state.debit_owner.get(order_id) != creds.fingerprint:
                raise ProviderError("not_found", status=404)
            return self.state.debits[order_id]


# --- recorded synthetic webhook fixtures --------------------------------------------------------

TOKEN_EVENTS: Final = ("token.confirmed", "token.rejected", "token.paused", "token.cancelled")


def webhook_body(
    event: str,
    *,
    mandate: Mandate | None = None,
    debit: Debit | None = None,
    account_id: str | None = None,
    created_at: dt.datetime | None = None,
) -> bytes:
    """A Razorpay-shaped webhook body: ``token.*`` from ``fixtures/token.<x>.json`` filled with
    the mandate, or ``payment.captured`` / ``payment.failed`` filled with the debit."""
    body = copy.deepcopy(fixture(event))
    body["event"] = event
    body["created_at"] = int((created_at or _now()).timestamp())
    if account_id is not None:
        body["account_id"] = account_id
    payload = body.setdefault("payload", {})
    if mandate is not None and "token" in payload:
        entity = payload["token"]["entity"]
        entity.update(
            {"id": mandate.token_id or "token_UNKNOWN", "customer_id": mandate.customer_id}
        )
        entity.setdefault("recurring_details", {})["status"] = _TOKEN_STATUS[mandate.status]
    if debit is not None and "payment" in payload:
        entity = payload["payment"]["entity"]
        entity.update(
            {
                "id": debit.payment_id,
                "status": "captured" if debit.status == "captured" else "failed",
                "amount": to_paise(debit.amount),
                "currency": debit.currency,
                "order_id": debit.order_id,
                "method": "upi",
                "captured": debit.status == "captured",
                "recurring": True,
            }
        )
    return json.dumps(body, separators=(",", ":")).encode()


__all__ = [
    "FIXTURES",
    "NOTICE",
    "STATE",
    "TOKEN_EVENTS",
    "FakeAutopayState",
    "FakeMandateProvider",
    "webhook_body",
]
