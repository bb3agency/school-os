"""The provider staging and production use for parent payments, :class:`RazorpayProvider`, through
the service, the webhook and the database (wave P1-1, D108; NFR-PRD-005, FR-PAY-005, FR-PAY-007,
FR-PAY-012). The other payment tests run the fake provider. Here the answers have the shapes of
Razorpay's API reference (and of the recorded fixtures in ``app/fees/providers/fixtures``): its
14-character ids, amounts in paise, empty ``notes`` lists, nulls. Synthetic values only."""

from __future__ import annotations

import datetime as dt
import json
import secrets
import string
import sys
import time
from collections.abc import Iterator
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest
from sqlalchemy import Engine

from app.core.config import Settings
from app.fees import online
from app.fees.providers import set_provider
from app.fees.providers.razorpay import RazorpayProvider

pytestmark = pytest.mark.db

F: Any = sys.modules["sos_test_fees_support"]
P: Any = sys.modules["sos_test_fees_online_support"]
W: Any = F.W


def _rzp(prefix: str) -> str:
    """``pay_29QQoUBi66xm2f``: 14 letters and digits."""
    return prefix + "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(14))


class Razorpay:
    """``api.razorpay.com`` as far as the provider calls it."""

    def __init__(self) -> None:
        self.links: dict[str, dict[str, Any]] = {}
        self.payments: dict[str, dict[str, Any]] = {}
        self.orders: dict[str, dict[str, Any]] = {}
        self.calls: list[str] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        assert str(request.url).startswith("https://api.razorpay.com/")
        assert request.headers["authorization"].startswith("Basic ")
        path = request.url.path
        self.calls.append(f"{request.method} {path}")
        if path == "/v1/payments":
            items = list(self.payments.values()) if "from" in request.url.params else []
            skip = int(request.url.params.get("skip", 0))
            body = {"entity": "collection", "count": len(items), "items": items[skip:]}
            return httpx.Response(200, json=body)
        if path == "/v1/settlements/recon/combined":
            return httpx.Response(200, json={"entity": "collection", "count": 0, "items": []})
        if path == "/v1/payment_links" and request.method == "POST":
            return httpx.Response(200, json=self._link(json.loads(request.content)))
        _, _, kind, key = path.split("/", 3)
        rows = {"payments": self.payments, "orders": self.orders, "payment_links": self.links}[kind]
        found = rows.get(key)
        if found is None:
            error = {"code": "BAD_REQUEST_ERROR", "description": "The id provided does not exist"}
            return httpx.Response(400, json={"error": error})
        return httpx.Response(200, json=found)

    def _link(self, body: dict[str, Any]) -> dict[str, Any]:
        link = {
            "accept_partial": False,
            "amount": body["amount"],
            "amount_paid": 0,
            "callback_url": body.get("callback_url", ""),
            "cancelled_at": 0,
            "created_at": int(time.time()),
            "currency": "INR",
            "customer": {},
            "description": body["description"],
            "expire_by": body["expire_by"],
            "expired_at": 0,
            "first_min_partial_amount": 0,
            "id": _rzp("plink_"),
            "notes": body["notes"],
            "notify": {"email": False, "sms": False, "whatsapp": False},
            "payments": None,
            "reference_id": body["reference_id"],
            "reminder_enable": False,
            "reminders": [],
            "short_url": f"https://rzp.io/i/{_rzp('')[:7]}",
            "status": "created",
            "updated_at": int(time.time()),
            "upi_link": False,
            "user_id": "",
        }
        self.links[link["id"]] = link
        return link

    def pay(self, link_id: str) -> dict[str, Any]:
        """The parent pays by UPI; returns the ``payment_link.paid`` event."""
        link = self.links[link_id]
        order = {
            "id": _rzp("order_"),
            "entity": "order",
            "amount": link["amount"],
            "amount_paid": link["amount"],
            "amount_due": 0,
            "currency": "INR",
            "receipt": link["reference_id"],
            "status": "paid",
            "attempts": 1,
            "notes": [],
            "created_at": int(time.time()),
        }
        payment = {
            "id": _rzp("pay_"),
            "entity": "payment",
            "amount": link["amount"],
            "currency": "INR",
            "status": "captured",
            "order_id": order["id"],
            "invoice_id": None,
            "international": False,
            "method": "upi",
            "amount_refunded": 0,
            "refund_status": None,
            "captured": True,
            "description": f"#{link_id.removeprefix('plink_')}",
            "card_id": None,
            "bank": None,
            "wallet": None,
            "vpa": "synthetic.payer@example",
            "email": "void@razorpay.com",
            "contact": "+919000000123",
            "notes": [],
            "fee": 826,
            "tax": 126,
            "error_code": None,
            "error_reason": None,
            "acquirer_data": {"rrn": "423456789012", "upi_transaction_id": "SYNTH" + "A1" * 14},
            "created_at": int(time.time()),
        }
        link.update(status="paid", amount_paid=link["amount"], order_id=order["id"])
        self.orders[str(order["id"])], self.payments[str(payment["id"])] = order, payment
        return {
            "entity": "event",
            "account_id": _rzp("acc_"),
            "event": "payment_link.paid",
            "contains": ["payment_link", "order", "payment"],
            "payload": {
                "payment_link": {"entity": link},
                "order": {"entity": order},
                "payment": {"entity": payment},
            },
            "created_at": int(time.time()),
        }


@pytest.fixture
def school(world: Any, admin_engine: Engine) -> Any:
    """Its own school: the shared one has links of other tests (of the fake provider), which are
    cancelled and reconciled here as soon as it is connected to this provider."""
    F.install()
    s = W.School(W.provision_school())
    s.people["owner"] = W.add_member(admin_engine, s.tenant_id, ["owner"])
    W.build_structure(s, s.people["owner"])
    for role in ("principal", "office_admin", "office_staff", "accountant"):
        s.people[role] = W.add_member(admin_engine, s.tenant_id, [role])
    F.enable(admin_engine, s.tenant_id)
    return s


@pytest.fixture
def razorpay() -> Iterator[Razorpay]:
    fake = Razorpay()
    client = httpx.Client(transport=httpx.MockTransport(fake.handle))
    set_provider(RazorpayProvider(Settings(), client=client))
    try:
        yield fake
    finally:
        set_provider(None)


def test_NFR_PRD_005_a_link_is_paid_receipted_and_reconciled_with_razorpays_own_shapes(
    school: Any, api: Any, admin_engine: Engine, razorpay: Razorpay
) -> None:
    conn = P.connect(school)
    try:
        assert razorpay.calls == ["GET /v1/payments"]  # the keys were checked with a read
        intent = P.link(school, F.account(school), [1])
        (link,) = razorpay.links.values()
        assert link["amount"] == int(intent.amount * 100)
        assert intent.short_url == link["short_url"]

        event = razorpay.pay(link["id"])
        res = P.deliver(api, conn, json.dumps(event).encode(), event=_rzp(""))
        assert res.status_code == 200, res.text
        P.process(school)
        payment_id = event["payload"]["payment"]["entity"]["id"]
        row = P.rows(
            admin_engine,
            "SELECT r.amount, r.mode, i.status, p.method FROM fin.receipts r "
            "JOIN fin.payment_intents i ON i.id = r.payment_intent_id "
            "JOIN fin.provider_payments p ON p.receipt_id = r.id WHERE r.provider_payment_id = :p",
            p=payment_id,
        )
        assert [dict(r) for r in row] == [
            {
                "amount": intent.amount,
                "mode": "razorpay",
                "status": "paid",
                "method": "upi",
            }
        ]
        # The daily comparison sees the same payment and finds nothing to explain.
        counts = online.reconcile(
            school.tenant_id, dt.datetime.now(ZoneInfo("Asia/Kolkata")).date()
        )
        assert counts["payments"] == 1, counts
        assert not {"failed", "skipped", "already_done", "exceptions"} & set(counts), counts
    finally:
        P.disconnect_if_connected(school)
