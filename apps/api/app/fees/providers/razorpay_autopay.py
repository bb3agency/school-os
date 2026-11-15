"""Razorpay Recurring Payments (UPI Autopay) over httpx, no SDK (ADR-0064 decisions 2-5;
FR-FEE-180..199). Live mode only (staging and production); local and CI use
:mod:`.autopay_fake`.

Calls go only to ``https://api.razorpay.com`` (``payments.yaml``) and only to the endpoints in
:data:`AUTOPAY_ENDPOINTS` (a test pins the list: registration links, the invoice behind one, the
token of the authorising payment, the token's cancellation, and per debit one order plus one
recurring payment on that order). ADR-0064 decision 3 amends FR-PAY-016 for exactly these: an
order is created only as the vehicle of one recurring debit of the school's own customer token;
there is still no payout, transfer or Route call. Path ids are shape-checked before they are put
into a URL. Same authentication as :mod:`.razorpay` (the school's key pair or OAuth token).

Sources (read 2026-11-15; see ADR-0064 "Release gates" for what still needs a test-mode check):

- UPI Recurring Payments: https://razorpay.com/docs/api/payments/recurring-payments/upi/
- Tokens (states, fetch, cancel):
  https://razorpay.com/docs/api/payments/recurring-payments/upi/tokens.md
- Webhooks (``token.confirmed``, ``token.rejected``, ``token.paused``, ``token.cancelled``,
  ``payment.captured``, ``payment.failed``):
  https://razorpay.com/docs/api/payments/recurring-payments/webhooks.md

Payer data: the registration link's ``customer`` carries only the pseudonymous label (no phone,
no email; ADR-0064 decision 4); the token's VPA and bank are never read out of a response.
Nothing here logs a key, a token, a body or a payer detail.
"""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Any, Final

import httpx

from app.core.config import Settings, get_settings
from app.fees.payments_config import load_payments_config
from app.fees.providers.autopay import (
    Debit,
    DebitRequest,
    DebitStatus,
    Mandate,
    MandateLink,
    MandateRequest,
    MandateStatus,
)
from app.fees.providers.base import Credentials, ProviderError
from app.fees.providers.razorpay import (
    _error,
    _need,
    _str,
    _ts,
    from_paise,
    to_paise,
)

_ID = r"[A-Za-z0-9]{1,30}"
AUTOPAY_ENDPOINTS: Final[tuple[tuple[str, str], ...]] = (
    # (method, path pattern). ADR-0064 decision 3: mandates and their debits on the school's own
    # account. Nothing else.
    ("POST", r"^/v1/subscription_registration/auth_links$"),
    ("GET", rf"^/v1/invoices/inv_{_ID}$"),
    ("POST", rf"^/v1/invoices/inv_{_ID}/cancel$"),
    ("GET", rf"^/v1/payments/pay_{_ID}$"),
    ("GET", rf"^/v1/customers/cust_{_ID}/tokens/token_{_ID}$"),
    ("PUT", rf"^/v1/customers/cust_{_ID}/tokens/token_{_ID}/cancel$"),
    ("POST", r"^/v1/orders$"),
    ("GET", rf"^/v1/orders/order_{_ID}/payments$"),
    ("POST", r"^/v1/payments/create/recurring$"),
)
_PATTERNS: Final = tuple((m, re.compile(p)) for m, p in AUTOPAY_ENDPOINTS)
_TOKEN_STATES: Final[dict[str, MandateStatus]] = {
    "initiated": "created",
    "confirmed": "active",
    "paused": "paused",
    "cancellation_initiated": "cancelled",
    "cancelled": "cancelled",
    "rejected": "rejected",
}


def _id(value: str | None, prefix: str) -> str:
    if not value or not re.fullmatch(rf"{prefix}{_ID}", value):
        raise ProviderError("invalid_request")
    return value


def token_status(token: dict[str, Any]) -> MandateStatus | None:
    """The mandate status a token entity says (``recurring_details.status``)."""
    details = token.get("recurring_details")
    raw = details.get("status") if isinstance(details, dict) else token.get("status")
    return _TOKEN_STATES.get(raw) if isinstance(raw, str) else None


def _payment_status(raw: str | None) -> DebitStatus:
    if raw == "captured":
        return "captured"
    if raw == "failed":
        return "failed"
    return "notified"


class RazorpayMandateProvider:
    """``MandateProvider`` for Razorpay (live mode, staging and production)."""

    name = "razorpay"

    def __init__(
        self, settings: Settings | None = None, *, client: httpx.Client | None = None
    ) -> None:
        self._settings = settings or get_settings()
        cfg = load_payments_config().razorpay
        self._base = str(cfg.api_base_url).rstrip("/")
        self._client = client or httpx.Client(timeout=cfg.timeout_s, follow_redirects=False)

    def _call(
        self, method: str, path: str, *, creds: Credentials, json: Any = None
    ) -> dict[str, Any]:
        if not any(m == method and p.match(path) for m, p in _PATTERNS):
            raise ProviderError("endpoint_not_allowed")
        headers: dict[str, str] = {}
        auth: tuple[str, str] | None = None
        if creds.access_token is not None:
            headers["Authorization"] = f"Bearer {creds.access_token}"
        else:
            auth = (creds.key_id or "", creds.key_secret or "")
        try:
            response = self._client.request(
                method, f"{self._base}{path}", json=json, headers=headers, auth=auth
            )
        except httpx.HTTPError:
            raise ProviderError("unavailable", transient=True) from None
        if response.status_code >= 400:
            raise _error(response.status_code)
        if not response.content:
            return {}
        try:
            body: Any = response.json()
        except ValueError:
            raise ProviderError("bad_response") from None
        if not isinstance(body, dict):
            raise ProviderError("bad_response")
        return body

    # --- mandates --------------------------------------------------------------------------------

    def create_mandate(self, creds: Credentials, request: MandateRequest) -> MandateLink:
        body: dict[str, Any] = {
            # ADR-0064 decision 4: a pseudonymous customer, no phone or email.
            "customer": {"name": request.customer_label},
            "type": "link",
            "amount": to_paise(request.registration_amount),
            "currency": "INR",
            "description": request.description,
            "subscription_registration": {
                "method": "upi",
                "max_amount": to_paise(request.max_amount),
                "expire_at": int(request.expire_at.timestamp()),
                "frequency": request.frequency,
            },
            "receipt": request.reference_id[:40],
            "expire_by": int(request.link_expire_by.timestamp()),
            "sms_notify": 0,
            "email_notify": 0,
            "notes": dict(request.notes),
        }
        out = self._call("POST", "/v1/subscription_registration/auth_links", creds=creds, json=body)
        return MandateLink(
            id=_need(out, "id"),
            customer_id=_need(out, "customer_id"),
            short_url=_need(out, "short_url"),
        )

    def fetch_mandate(
        self, creds: Credentials, link_id: str, customer_id: str, token_id: str | None
    ) -> Mandate:
        invoice = self._call("GET", f"/v1/invoices/{_id(link_id, 'inv_')}", creds=creds)
        if _str(invoice, "customer_id") not in (None, customer_id):
            raise ProviderError("bad_response")
        token = token_id
        if token is None:
            payment_id = _str(invoice, "payment_id")
            if payment_id is not None:
                payment = self._call("GET", f"/v1/payments/{_id(payment_id, 'pay_')}", creds=creds)
                token = _str(payment, "token_id")
        if token is None:
            status: MandateStatus = (
                "expired" if _str(invoice, "status") in ("expired", "cancelled") else "created"
            )
            return Mandate(link_id, customer_id, None, status, None)
        path = f"/v1/customers/{_id(customer_id, 'cust_')}/tokens/{_id(token, 'token_')}"
        entity = self._call("GET", path, creds=creds)
        found = token_status(entity)
        if found is None:
            raise ProviderError("bad_response")
        raw_max = entity.get("max_amount")
        return Mandate(
            link_id=link_id,
            customer_id=customer_id,
            token_id=token,
            status=found,
            max_amount=from_paise(raw_max) if isinstance(raw_max, int) else None,
        )

    def cancel_mandate(
        self, creds: Credentials, link_id: str, customer_id: str, token_id: str | None
    ) -> None:
        if token_id is None:
            # Not authorised yet: close the registration page instead.
            self._call("POST", f"/v1/invoices/{_id(link_id, 'inv_')}/cancel", creds=creds)
            return
        path = f"/v1/customers/{_id(customer_id, 'cust_')}/tokens/{_id(token_id, 'token_')}/cancel"
        self._call("PUT", path, creds=creds)

    # --- debits ----------------------------------------------------------------------------------

    def create_debit(self, creds: Credentials, request: DebitRequest) -> Debit:
        amount = to_paise(request.amount)
        order = self._call(
            "POST",
            "/v1/orders",
            creds=creds,
            json={
                "amount": amount,
                "currency": "INR",
                "receipt": request.reference[:40],
                "payment_capture": True,
                "notes": dict(request.notes),
            },
        )
        order_id = _id(_str(order, "id"), "order_")
        payment = self._call(
            "POST",
            "/v1/payments/create/recurring",
            creds=creds,
            json={
                "amount": amount,
                "currency": "INR",
                "order_id": order_id,
                "customer_id": _id(request.customer_id, "cust_"),
                "token": _id(request.token_id, "token_"),
                "recurring": "1",
                "description": request.description,
                "notes": dict(request.notes),
            },
        )
        payment_id = _str(payment, "razorpay_payment_id") or _str(payment, "id")
        return Debit(
            order_id=order_id,
            reference=request.reference,
            payment_id=payment_id,
            status="notified",
            amount=request.amount,
            currency="INR",
        )

    def fetch_debit(self, creds: Credentials, order_id: str) -> Debit:
        body = self._call("GET", f"/v1/orders/{_id(order_id, 'order_')}/payments", creds=creds)
        items = body.get("items")
        rows = [x for x in items if isinstance(x, dict)] if isinstance(items, list) else []
        # The newest attempt decides (a captured one wins over earlier failures).
        rows.sort(key=lambda x: (x.get("status") == "captured", x.get("created_at") or 0))
        if not rows:
            return Debit(order_id, None, None, "notified", Decimal("0.00"), "INR")
        last = rows[-1]
        status = _payment_status(_str(last, "status"))
        if status == "captured" and last.get("captured") is not True:
            status = "notified"
        return Debit(
            order_id=order_id,
            reference=None,
            payment_id=_str(last, "id"),
            status=status,
            amount=from_paise(last.get("amount")),
            currency=_need(last, "currency"),
            at=_ts(last.get("created_at")),
        )


__all__ = ["AUTOPAY_ENDPOINTS", "RazorpayMandateProvider", "token_status"]
