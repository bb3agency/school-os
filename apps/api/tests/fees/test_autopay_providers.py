"""UPI Autopay configuration and providers without a database (ADR-0064; FR-FEE-180..199): the
RBI limit and notice are pinned, the Razorpay mandate client calls only its pinned endpoints with
no payer detail, statuses map as Razorpay documents them, the inbox parser drops the token's VPA,
and the fake refuses what the rails refuse. No network (httpx.MockTransport)."""

from __future__ import annotations

import datetime as dt
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from pydantic import ValidationError

from app.fees.autopay_config import CONFIG_PATH, AutopayConfig, load_autopay_config
from app.fees.payments_config import load_payments_config
from app.fees.providers.autopay import DebitRequest, MandateRequest
from app.fees.providers.autopay_fake import STATE, FakeMandateProvider, webhook_body
from app.fees.providers.base import Credentials, ProviderError
from app.fees.providers.razorpay import parse_webhook
from app.fees.providers.razorpay_autopay import (
    AUTOPAY_ENDPOINTS,
    RazorpayMandateProvider,
    token_status,
)

D = Decimal
CREDS = Credentials(key_id="rzp_test_SYNTHAUTOPAY", key_secret="synthetic-secret")
NOW = dt.datetime(2026, 11, 15, 6, 0, tzinfo=dt.UTC)


def _raw() -> dict[str, Any]:
    raw: dict[str, Any] = yaml.safe_load(Path(CONFIG_PATH).read_text("utf-8"))
    return raw


# --- configuration (RBI e-mandate framework, 2026) ---------------------------------------------


def test_FR_FEE_184_limit_and_notice_are_the_rbi_ones() -> None:
    cfg = load_autopay_config()
    assert cfg.limit == D("15000.00")
    assert cfg.rbi.min_notice_hours == 24
    assert "rbi.org.in" in str(cfg.rbi.source_url)
    assert cfg.debits.notify_days_before_due * 24 >= cfg.rbi.min_notice_hours


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("rbi", "no_afa_limit"), "15000.01"),
        (("rbi", "min_notice_hours"), 23),
        (("debits", "notify_days_before_due"), 0),
        (("debits", "max_attempts"), 6),
        (("mandate", "registration_amount"), "5.00"),
        (("mandate", "customer_label"), "Parent of {name}"),
    ],
)
def test_FR_FEE_184_looser_values_are_refused(path: tuple[str, str], value: Any) -> None:
    raw = _raw()
    raw[path[0]][path[1]] = value
    with pytest.raises(ValidationError):
        AutopayConfig.model_validate(raw)


def test_FR_FEE_185_webhook_subscribes_to_token_events() -> None:
    events = load_payments_config().razorpay.webhook_events
    for event in ("token.confirmed", "token.rejected", "token.paused", "token.cancelled"):
        assert event in events


# --- the Razorpay mandate client (ADR-0064 decision 3) -----------------------------------------


def test_ADR_0064_pinned_endpoints_move_no_money_elsewhere() -> None:
    paths = " ".join(p for _, p in AUTOPAY_ENDPOINTS)
    for forbidden in ("payout", "transfer", "route", "fund_account", "refund", "virtual"):
        assert forbidden not in paths.lower(), forbidden
    # An order is created only as the vehicle of one recurring debit (FR-PAY-016 amended).
    assert [p for m, p in AUTOPAY_ENDPOINTS if m == "POST" and "orders" in p] == [r"^/v1/orders$"]


class _Recorder:
    def __init__(self, answers: dict[tuple[str, str], Any]) -> None:
        self.answers = answers
        self.calls: list[tuple[str, str, Any]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        self.calls.append((request.method, request.url.path, body))
        answer = self.answers.get((request.method, request.url.path))
        if answer is None:
            return httpx.Response(404, json={"error": {}})
        return httpx.Response(200, json=answer)


def _client(answers: dict[tuple[str, str], Any]) -> tuple[RazorpayMandateProvider, _Recorder]:
    rec = _Recorder(answers)
    return (
        RazorpayMandateProvider(client=httpx.Client(transport=httpx.MockTransport(rec))),
        rec,
    )


def _request() -> MandateRequest:
    return MandateRequest(
        reference_id="0" * 32,
        customer_label="Fee account ABCD1234",
        description="School fees autopay · Synthetic School",
        max_amount=D("15000.00"),
        registration_amount=D("0.00"),
        frequency="as_presented",
        expire_at=NOW + dt.timedelta(days=400),
        link_expire_by=NOW + dt.timedelta(days=7),
        notes={"autopay": "0" * 32},
    )


def test_ADR_0064_registration_link_carries_no_payer_detail() -> None:
    provider, rec = _client(
        {
            ("POST", "/v1/subscription_registration/auth_links"): {
                "id": "inv_SYNTH01",
                "customer_id": "cust_SYNTH01",
                "short_url": "https://rzp.io/i/synth",
            }
        }
    )
    link = provider.create_mandate(CREDS, _request())
    assert (link.id, link.customer_id) == ("inv_SYNTH01", "cust_SYNTH01")
    [(method, path, body)] = rec.calls
    assert (method, path) == ("POST", "/v1/subscription_registration/auth_links")
    assert body["customer"] == {"name": "Fee account ABCD1234"}
    assert body["subscription_registration"] == {
        "method": "upi",
        "max_amount": 1_500_000,
        "expire_at": int((NOW + dt.timedelta(days=400)).timestamp()),
        "frequency": "as_presented",
    }
    assert body["amount"] == 0
    assert (body["sms_notify"], body["email_notify"]) == (0, 0)


def test_ADR_0064_fetch_follows_invoice_payment_and_token() -> None:
    provider, _ = _client(
        {
            ("GET", "/v1/invoices/inv_SYNTH01"): {
                "id": "inv_SYNTH01",
                "customer_id": "cust_SYNTH01",
                "payment_id": "pay_SYNTH01",
                "status": "paid",
            },
            ("GET", "/v1/payments/pay_SYNTH01"): {"id": "pay_SYNTH01", "token_id": "token_SYNTH01"},
            ("GET", "/v1/customers/cust_SYNTH01/tokens/token_SYNTH01"): {
                "id": "token_SYNTH01",
                "max_amount": 1_500_000,
                "recurring_details": {"status": "confirmed"},
                "vpa": {"username": "synthetic.payer", "handle": "example"},
            },
        }
    )
    m = provider.fetch_mandate(CREDS, "inv_SYNTH01", "cust_SYNTH01", None)
    assert (m.status, m.token_id, m.max_amount) == ("active", "token_SYNTH01", D("15000.00"))
    assert "synthetic.payer" not in repr(m)


@pytest.mark.parametrize(
    ("raw", "status"),
    [
        ("initiated", "created"),
        ("confirmed", "active"),
        ("paused", "paused"),
        ("cancellation_initiated", "cancelled"),
        ("cancelled", "cancelled"),
        ("rejected", "rejected"),
        ("unknown", None),
    ],
)
def test_ADR_0064_token_states(raw: str, status: str | None) -> None:
    assert token_status({"recurring_details": {"status": raw}}) == status


def test_ADR_0064_debit_is_one_order_then_one_recurring_payment() -> None:
    provider, rec = _client(
        {
            ("POST", "/v1/orders"): {"id": "order_SYNTH01"},
            ("POST", "/v1/payments/create/recurring"): {"razorpay_payment_id": "pay_SYNTH02"},
            ("GET", "/v1/orders/order_SYNTH01/payments"): {
                "items": [
                    {"id": "pay_SYNTH02", "status": "failed", "amount": 350000, "currency": "INR"},
                    {
                        "id": "pay_SYNTH03",
                        "status": "captured",
                        "captured": True,
                        "amount": 350000,
                        "currency": "INR",
                        "created_at": 1790000000,
                    },
                ]
            },
        }
    )
    debit = provider.create_debit(
        CREDS,
        DebitRequest(
            customer_id="cust_SYNTH01",
            token_id="token_SYNTH01",
            amount=D("3500.00"),
            reference="ap_" + "0" * 32,
            description="School fees autopay · Synthetic School",
            notes={},
        ),
    )
    assert (debit.order_id, debit.payment_id, debit.status) == (
        "order_SYNTH01",
        "pay_SYNTH02",
        "notified",
    )
    order, payment = rec.calls
    assert order[2]["receipt"] == "ap_" + "0" * 32
    assert payment[2]["token"] == "token_SYNTH01"
    assert payment[2]["recurring"] == "1"
    remote = provider.fetch_debit(CREDS, "order_SYNTH01")
    assert (remote.status, remote.payment_id, remote.amount) == (
        "captured",
        "pay_SYNTH03",
        D("3500.00"),
    )


def test_ADR_0064_ids_are_shape_checked_before_any_call() -> None:
    provider, rec = _client({})
    with pytest.raises(ProviderError) as exc:
        provider.fetch_mandate(CREDS, "../../payouts", "cust_SYNTH01", None)
    assert exc.value.code == "invalid_request"
    with pytest.raises(ProviderError):
        provider.cancel_mandate(CREDS, "inv_SYNTH01", "cust_SYNTH01", "token/../x")
    assert rec.calls == []


def test_ADR_0064_unknown_token_is_not_found() -> None:
    provider, _ = _client({})
    with pytest.raises(ProviderError) as exc:
        provider.fetch_debit(CREDS, "order_SYNTH09")
    assert exc.value.code == "not_found"


# --- the inbox parser keeps no payer detail -------------------------------------------------------


def test_FR_FEE_195_parser_keeps_token_ids_and_state_only() -> None:
    STATE.reset()
    fake = FakeMandateProvider()
    link = fake.create_mandate(CREDS, _request())
    m = STATE.authorize(link.id)
    parsed = parse_webhook(json.loads(webhook_body("token.confirmed", mandate=m)))
    assert parsed["token"] == {
        "id": m.token_id,
        "customer_id": m.customer_id,
        "status": "confirmed",
    }
    text = json.dumps(parsed)
    for leaked in ("synthetic.payer", "Synthetic Payer", "vpa", "max_amount"):
        assert leaked not in text


# --- the fake refuses what the rails refuse -------------------------------------------------------


def test_ADR_0064_fake_refuses_early_or_oversized_debits() -> None:
    STATE.reset()
    fake = FakeMandateProvider()
    link = fake.create_mandate(CREDS, _request())
    with pytest.raises(ProviderError):  # not authorised yet
        fake.create_debit(
            CREDS, DebitRequest(link.customer_id, "token_X", D("10.00"), "ap_1", "x", {})
        )
    m = STATE.authorize(link.id)
    assert m.token_id is not None
    with pytest.raises(ProviderError):  # above the mandate maximum
        fake.create_debit(
            CREDS, DebitRequest(link.customer_id, m.token_id, D("15000.01"), "ap_2", "x", {})
        )
    debit = fake.create_debit(
        CREDS, DebitRequest(link.customer_id, m.token_id, D("3500.00"), "ap_3", "x", {})
    )
    with pytest.raises(ProviderError) as early:
        STATE.execute(debit.order_id)
    assert early.value.code == "debit_before_notice"
    STATE.age(debit.order_id)
    STATE.pause(link.id)
    assert STATE.execute(debit.order_id).status == "failed"  # a paused mandate is not debited
    other = Credentials(key_id="rzp_test_SYNTHOTHER", key_secret="synthetic-secret")
    with pytest.raises(ProviderError) as foreign:
        fake.fetch_debit(other, debit.order_id)
    assert foreign.value.code == "not_found"
    with pytest.raises(ProviderError) as bad:
        fake.create_mandate(Credentials(key_id="rzp_test_X", key_secret="bad-secret"), _request())
    assert bad.value.code == "auth_failed"
