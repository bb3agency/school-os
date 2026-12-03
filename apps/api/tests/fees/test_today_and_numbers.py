"""The fee part of the Today card (FR-FIT-125) and finding a receipt by its number (FR-FIT-121).
Synthetic data only."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest

from .conftest import F

pytestmark = pytest.mark.db
TODAY = "/api/v1/brief/today"
RECEIPTS = "/api/v1/fees/receipts"


def test_FR_FIT_125_what_came_in_and_what_is_still_to_come(school: Any, api: Any) -> None:
    owner = school.people["owner"]
    before = api.call(owner, "GET", TODAY).json()["fees"]
    receipt = F.issue(school, F.account(school))
    after = api.call(owner, "GET", TODAY).json()["fees"]
    assert after["receipts"] == before["receipts"] + 1
    assert Decimal(after["net_total"]) == Decimal(before["net_total"]) + receipt.amount
    book = api.call(owner, "GET", "/api/v1/fees/reports/daily").json()
    # The card and the day book behind it say the same.
    assert after["net_total"] == book["net_total"]
    assert {m["mode"]: m["total"] for m in after["by_mode"]} == {
        m["mode"]: m["total"] for m in book["by_mode"]
    }
    assert after["day_closed"] is (book["closed"] is not None)
    assert after["open_days"] == len(book["open_days"])
    assert after["students_owing"] >= 1


def test_FR_FIT_125_fee_requests_wait_only_for_those_who_decide_them(school: Any, api: Any) -> None:
    inbox = api.call(school.people["principal"], "GET", "/api/v1/fees/approvals").json()
    mine = api.call(school.people["principal"], "GET", TODAY).json()["waiting"]
    assert mine["fee_requests"] == sum(1 for item in inbox if item["can_decide"])
    # The owner decides corrections and certificates, not fee requests.
    theirs = api.call(school.people["owner"], "GET", TODAY).json()["waiting"]
    assert theirs["fee_requests"] is None
    assert theirs["certificates"] is not None


def test_FR_FIT_121_receipt_by_its_number(school: Any, other_school: Any, api: Any) -> None:
    receipt = F.issue(school, F.account(school))
    number = receipt.receipt_number
    who = school.people["accountant"]
    for text in (number, number.lower(), number.rsplit("/", 1)[1], str(int(number[-6:]))):
        got = api.call(who, "GET", RECEIPTS, params={"number": text}).json()["data"]
        assert str(receipt.id) in {r["id"] for r in got}, text
        assert all(int(r["receipt_number"][-6:]) == int(number[-6:]) for r in got)
    assert api.call(who, "GET", RECEIPTS, params={"number": "999999"}).json()["data"] == []
    for bad in ("12 34", "' OR 1=1", "9" * 10):
        assert api.call(who, "GET", RECEIPTS, params={"number": bad}).status_code == 422
    # Another school's counter starts at 1 too: never this school's receipt.
    other = api.call(
        other_school.people["accountant"], "GET", RECEIPTS, params={"number": number}
    ).json()["data"]
    assert str(receipt.id) not in {r["id"] for r in other}
    assert (
        api.call(school.people["class_teacher"], "GET", RECEIPTS, params={"number": "1"})
    ).status_code == 403
