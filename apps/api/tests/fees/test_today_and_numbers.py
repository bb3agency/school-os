"""The fee part of the Today card (FR-FIT-125) and finding a receipt by its number (FR-FIT-121).
Synthetic data only."""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Engine
from sqlalchemy import text as sql

from app.fees import service as fees
from app.fees.schemas import CancellationRequest, DecisionIn

from .conftest import F
from .test_arrears import _student_with_arrears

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


def test_FR_DDA_113_today_says_what_its_overdue_and_modes_figures_hold(
    school: Any, api: Any, admin_engine: Engine
) -> None:
    """Home adds earlier years to "Fees overdue" (the weekly brief does not) and names the day's
    gross takings by way of paying beside a total that is net: the card gets both differences."""
    _student_with_arrears(admin_engine, school)
    receipt = F.issue(school, F.account(school))
    req = F.call(
        school,
        "accountant",
        fees.request_cancellation,
        receipt.id,
        CancellationRequest(reason_code="duplicate_entry", reason="Synthetic duplicate entry"),
    )
    F.call(
        school, "principal", fees.approve_cancellation, req.id, DecisionIn(), expected_version=None
    )
    F.issue(school, F.account(school))

    owner = school.people["owner"]
    card = api.call(owner, "GET", TODAY).json()["fees"]
    who = school.people["accountant"]
    book = api.call(who, "GET", "/api/v1/fees/reports/daily").json()
    dues = api.call(who, "GET", "/api/v1/fees/dues").json()
    assert Decimal(card["overdue"]) == Decimal(dues["total_overdue"])
    assert Decimal(card["earlier_years_overdue"]) == Decimal(dues["arrears_total"]) > 0
    taken_back = Decimal(book["cancelled_total"]) + Decimal(book["refunded_total"])
    assert Decimal(card["taken_back"]) == taken_back > 0
    assert sum(Decimal(m["total"]) for m in card["by_mode"]) - taken_back == Decimal(
        card["net_total"]
    )


def test_FR_DDA_117_home_counts_every_overdue_line_the_dues_list_counts(
    school: Any, api: Any, admin_engine: Engine
) -> None:
    """A fee lowered after it was paid can leave a family in credit overall with a line still
    overdue. The dues list counts that line; Home, the brief and Ask added up only the accounts
    whose net balance was above zero, so Home showed less than the screen it links to."""
    account = F.account(school)
    setup = F.ensure_setup(school)
    balance = F.call(school, "accountant", fees.get_account, account).totals.balance
    entry = uuid.uuid4()
    replica = sql("SET LOCAL session_replication_role = replica")
    with admin_engine.begin() as c:  # the credit a lowered plan leaves, on one line
        c.execute(replica)
        c.execute(
            sql(
                "INSERT INTO fin.ledger_entries (id, tenant_id, account_id, entry_kind, amount, "
                "instalment_no, head_id, entry_date, adjustment_id, posted_by) "
                "VALUES (:i, :t, :a, 'adjustment', :m, 1, :h, :d, :x, :b)"
            ),
            {
                "i": entry,
                "t": school.tenant_id,
                "a": account,
                "m": -(balance + Decimal("100.00")),
                "h": setup.tui,
                "d": F.today(),
                "x": uuid.uuid4(),
                "b": school.people["accountant"].membership_id,
            },
        )
    try:
        card = api.call(school.people["owner"], "GET", TODAY).json()["fees"]
        dues = api.call(school.people["accountant"], "GET", "/api/v1/fees/dues").json()
        row = next(r for r in dues["rows"] if r["account_id"] == str(account))
        assert Decimal(row["overdue"]) > 0 > Decimal(row["balance"])
        assert Decimal(card["overdue"]) == Decimal(dues["total_overdue"])
    finally:
        with admin_engine.begin() as c:
            c.execute(replica)
            c.execute(sql("DELETE FROM fin.ledger_entries WHERE id = :i"), {"i": entry})
