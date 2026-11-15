"""In-window and out-of-window messages per month and dated Meta rates (FP-11 follow-up;
FR-MSG-086..088; D88). Pure: no database."""

from __future__ import annotations

import datetime as dt
import json
from decimal import Decimal
from typing import Any

import pytest
from pydantic import ValidationError

from app.messaging.config import CostConfig, load_config
from app.messaging.spend import AUTO_REPLY, SpendRow, rate_key, summarise, window
from app.messaging.webhook import parse_entries

NOV = dt.date(2026, 11, 1)
SEP = dt.date(2026, 9, 1)


def _cost(**changes: Any) -> CostConfig:
    base = load_config().cost.model_dump()
    base.update(changes)
    return CostConfig.model_validate(base)


def _row(
    purpose: str,
    *,
    month: dt.date = NOV,
    kind: str = "template",
    category: str | None = "utility",
    billable: bool | None = True,
    count: int = 1,
    pricing_type: str | None = None,
) -> SpendRow:
    return SpendRow(month, kind, purpose, category, billable, False, count, pricing_type)


@pytest.mark.parametrize(
    ("category", "purpose", "pricing_type", "expected"),
    [
        ("utility", "school_notice", "regular", "out_of_window"),
        ("utility", "school_notice", None, "out_of_window"),
        ("utility", "school_notice", "free_customer_service", "in_window"),
        ("utility", "fee_receipt", "free_entry_point", "in_window"),
        ("utility", "optin_confirm", None, "in_window"),
        ("service", "optin_stopped", None, "in_window"),
        ("service", AUTO_REPLY, None, "in_window"),
        ("marketing", "school_notice", "regular", "out_of_window"),
    ],
)
def test_FR_MSG_086_window_per_message_from_meta_pricing_type(
    category: str, purpose: str, pricing_type: str | None, expected: str
) -> None:
    assert window(category, purpose, pricing_type, load_config().cost) == expected


def test_FR_MSG_086_a_template_meta_priced_in_window_uses_the_in_window_rate() -> None:
    cost = load_config().cost
    assert rate_key("utility", "school_notice", cost, "free_customer_service") == (
        "utility_in_window"
    )
    assert rate_key("utility", "school_notice", cost, "regular") == "utility_out_of_window"
    assert cost.in_window_pricing_types == frozenset({"free_customer_service", "free_entry_point"})


def test_FR_MSG_087_rates_are_dated_and_a_month_uses_the_rate_of_its_first_day() -> None:
    cost = load_config().cost
    # Utility in-window and service replies were free before Meta's 1 Oct 2026 change.
    assert cost.rate_on("utility_in_window", SEP) == Decimal("0")
    assert cost.rate_on("utility_in_window", dt.date(2026, 10, 1)) == (
        cost.rates["utility_in_window"].inr
    )
    assert cost.rate_on("service_above_free_tier", SEP) == Decimal("0")
    # A day before every dated rate takes the oldest one known.
    assert cost.rate_on("utility_out_of_window", dt.date(2020, 1, 1)) == (
        cost.rates["utility_out_of_window"].inr
    )
    for rate in cost.rates.values():
        assert rate.effective_from <= cost.rates_checked_on


def test_FR_MSG_087_an_earlier_rate_must_start_before_the_current_one() -> None:
    later = {
        "rate": "utility_in_window",
        "inr": "0",
        "effective_from": "2027-01-01",
        "verified": False,
        "source": "synthetic dated rate",
    }
    with pytest.raises(ValidationError, match="before the current rate"):
        _cost(earlier_rates=(later,))
    twice = {**later, "effective_from": "2025-07-01"}
    with pytest.raises(ValidationError, match="repeats"):
        _cost(earlier_rates=(twice, twice))


def test_FR_MSG_088_each_month_splits_in_window_and_out_of_window() -> None:
    rows = [
        _row("school_notice", count=10, pricing_type="regular"),
        _row("fee_receipt", count=4, pricing_type="free_customer_service"),
        _row("fee_receipt", count=2, billable=None, category=None),  # not priced yet: outside
        _row("optin_stopped", kind="text", category="service", count=3),
        _row("fee_receipt", month=SEP, count=6, pricing_type="free_customer_service"),
        _row("school_notice", month=SEP, count=5, pricing_type="regular"),
    ]
    out = summarise(
        today=dt.date(2026, 11, 20),
        months=3,
        rows=rows,
        auto_replies={},
        cfg=load_config().cost,
        auto_reply_days=90,
    )
    nov, _oct, sep = out.months
    assert (nov.in_window.sent, nov.out_of_window.sent) == (7, 12)
    assert nov.in_window.billable == 7
    assert (nov.out_of_window.billable, nov.out_of_window.pending) == (10, 2)
    receipts = {x.window: x for x in nov.lines if x.purpose == "fee_receipt"}
    assert receipts["in_window"].rate == "utility_in_window"
    assert receipts["out_of_window"].rate == "utility_out_of_window"
    halves = Decimal(nov.in_window.estimated_cost_inr) + Decimal(
        nov.out_of_window.estimated_cost_inr
    )
    assert halves == Decimal(nov.estimated_cost_inr)
    # September 2026: in-window utility was free, so only the out-of-window notices cost.
    assert sep.in_window.sent == 6
    assert sep.in_window.estimated_cost_inr == "0.00"
    assert sep.estimated_cost_inr == sep.out_of_window.estimated_cost_inr != "0.00"
    assert {r.rate for r in out.earlier_rates} == {"utility_in_window", "service_above_free_tier"}
    assert all(r.inr == "0" for r in out.earlier_rates)


def test_FR_MSG_086_the_status_webhook_keeps_meta_pricing_type() -> None:
    status = {
        "id": "wamid.SYNTH1",
        "status": "delivered",
        "timestamp": "1794000000",
        "recipient_id": "919000000000",
        "pricing": {
            "billable": True,
            "category": "utility",
            "pricing_model": "PMP",
            "type": "free_customer_service",
        },
    }
    body = {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "1",
                "changes": [
                    {
                        "field": "messages",
                        "value": {"messaging_product": "whatsapp", "statuses": [status]},
                    }
                ],
            }
        ],
    }
    (event,) = parse_entries(json.dumps(body).encode())["1"]
    assert event.payload["pricing_type"] == "free_customer_service"
    assert event.payload["pricing_category"] == "utility"
    assert "recipient_id" not in event.payload


def test_FR_MSG_088_the_window_split_carries_counts_and_rupees_only() -> None:
    out = summarise(
        today=dt.date(2026, 11, 20),
        months=1,
        rows=[_row("school_notice", count=3)],
        auto_replies={},
        cfg=load_config().cost,
        auto_reply_days=90,
    )
    month = out.model_dump(mode="json")["months"][0]
    assert set(month["in_window"]) == {"sent", "billable", "pending", "estimated_cost_inr"}
    assert set(month["out_of_window"]) == set(month["in_window"])
