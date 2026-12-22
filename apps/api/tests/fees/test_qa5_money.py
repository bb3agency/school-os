"""Deep audit of the school's money (wave Q5-4; FR-QA5-041..046; synthetic data only)."""

from __future__ import annotations

import datetime as dt
import re
import threading
import uuid
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Engine

from app.core.db import tenant_session
from app.core.errors import Conflict, DomainError, ValidationFailed
from app.fees import parent_pages
from app.fees import service as fees
from app.fees.addons_schemas import AddonAssignIn, AddonCreate
from app.fees.bank_matching_schemas import ChequeDepositIn, ChequeReturnIn
from app.fees.family_schemas import FamilyPaymentCreate, FamilyPaymentPart
from app.fees.schemas import (
    AdjustmentCreate,
    CancellationRequest,
    ConcessionCreate,
    ConcessionTarget,
    DecisionIn,
    HeadCreate,
    ModeDetailsIn,
    RefundCreate,
)

pytestmark = pytest.mark.db

F: Any = __import__("sys").modules["sos_test_fees_support"]
W = F.W
D = Decimal
REASON = "Synthetic reason for the money audit"


def _approve(school: Any, fn: Any, row_id: uuid.UUID) -> Any:
    return F.call(school, "principal", fn, row_id, DecisionIn(), expected_version=None)


def _get(school: Any, account_id: uuid.UUID) -> Any:
    return F.call(school, "accountant", fees.get_account, account_id)


def _family(school: Any, size: int = 2) -> list[uuid.UUID]:
    """The accounts of ``size`` children of one father."""
    kids = [F.student(school) for _ in range(size)]
    guardian = F.SW.add_guardian(school, kids[0], full_name="Synthetica Cheque Father")
    for kid in kids[1:]:
        F.SW.add_guardian(school, kid, guardian_id=guardian)
    return [F.account(school, kid) for kid in kids]


def _details(day: dt.date | None = None) -> ModeDetailsIn:
    return ModeDetailsIn(
        cheque_number=f"{uuid.uuid4().int % 10**6:06d}",
        bank_name="Synthetic Bank",
        cheque_date=day or F.today(),
    )


def _pay_family(school: Any, accounts: list[uuid.UUID], **kw: Any) -> list[Any]:
    parts = [
        FamilyPaymentPart(account_id=a, amount=D("300.00") + n) for n, a in enumerate(accounts)
    ]
    body = FamilyPaymentCreate(parts=parts, **kw)
    receipts: list[Any] = F.call(school, "office_staff", fees.issue_family_payment, body).receipts
    return receipts


def _deposit(school: Any, *ids: uuid.UUID) -> Any:
    body = ChequeDepositIn(receipt_ids=list(ids), deposited_on=F.today())
    return F.call(school, "office_staff", fees.mark_cheques_deposited, body)


def test_FR_QA5_041_a_printed_line_adds_up_after_a_refund(school: Any) -> None:
    account = F.account(school)
    receipt = F.issue(school, account, "3500")
    row = F.call(
        school,
        "accountant",
        fees.request_refund,
        receipt.id,
        RefundCreate(
            amount=D("500"),
            mode="cheque",
            mode_details=ModeDetailsIn(cheque_number="004512"),
            reason=REASON,
        ),
    )
    _approve(school, fees.approve_refund, row.id)
    out = _get(school, account)
    assert sum((x.refunded for x in out.lines), D("0")) == D("500.00") == out.totals.refunded
    page = F.call(school, "accountant", fees.fee_statement_page, account)
    assert "Returned (₹)" in page
    total = re.search(r'<tr class="totals"><td colspan="3">Total</td>(.*?)</tr>', page)
    assert total is not None
    charged, conceded, paid, back, left = (
        D(x.replace(",", "")) for x in re.findall(r">([\d,.]+)<", total.group(1))
    )
    assert (paid, back, left) == (D("3500"), D("500"), out.totals.balance)
    assert charged - conceded - paid + back == left
    # Nothing returned: no column of zeros.
    other = F.call(school, "accountant", fees.fee_statement_page, F.account(school))
    assert "Returned" not in other


def test_FR_QA5_042_a_receipt_says_all_is_paid_only_when_it_is(school: Any) -> None:
    """The transport fee of the plan is taxable: invoiced in Tally and never collected here."""
    account = F.account(school)
    due = _get(school, account).totals.collectable
    receipt = F.issue(school, account, due)
    page = F.call(school, "office_staff", fees.print_page, receipt.id)
    assert "Nothing more to pay at the school office" in page
    assert "are paid" not in page

    clear = F.account(school)
    lines = [x for x in _get(school, clear).lines if not x.collectable]
    row = F.call(
        school,
        "office_admin",
        fees.request_concession,
        clear,
        ConcessionCreate(
            concession_type="other",
            basis="percent",
            value=D("100"),
            targets=[
                ConcessionTarget(instalment_no=x.instalment_no, head_id=x.head_id) for x in lines
            ],
            reason=REASON,
        ),
    )
    _approve(school, fees.approve_concession, row.id)
    receipt = F.issue(school, clear, _get(school, clear).totals.collectable)
    assert "are paid" in F.call(school, "office_staff", fees.print_page, receipt.id)


def test_FR_QA5_043_the_banks_charge_is_not_called_a_late_fee(school: Any) -> None:
    account = F.account(school)
    receipt = F.issue(school, account, "900", mode="cheque", mode_details=_details())
    _deposit(school, receipt.id)
    out = F.call(
        school,
        "accountant",
        fees.mark_cheque_returned,
        receipt.id,
        ChequeReturnIn(returned_on=F.today(), reason=REASON, charge=D("295")),
    )
    _approve(school, fees.approve_cancellation, out.cancellation.id)
    _approve(school, fees.approve_adjustment, out.charge_adjustment_id)
    line = next(x for x in _get(school, account).lines if x.head_id is None)
    assert (line.head_name, line.due) == ("Cheque return charge", D("295.00"))
    with tenant_session(school.tenant_id) as s:
        page = parent_pages.dues(s, account)
    assert page is not None
    assert page.late_fee_total == D("0.00")
    assert page.total_due == _get(school, account).totals.collectable
    paid = F.issue(school, account, _get(school, account).totals.collectable)
    assert "Cheque return charge" in {x.head_name for x in paid.lines}
    assert "Late fee" not in F.call(school, "office_staff", fees.print_page, paid.id)


def test_FR_DDA_317_the_reports_do_not_call_the_banks_charge_a_late_fee(school: Any) -> None:
    account = F.account(school)
    receipt = F.issue(school, account, "900", mode="cheque", mode_details=_details())
    _deposit(school, receipt.id)
    out = F.call(
        school,
        "accountant",
        fees.mark_cheque_returned,
        receipt.id,
        ChequeReturnIn(returned_on=F.today(), reason=REASON, charge=D("295")),
    )
    _approve(school, fees.approve_cancellation, out.cancellation.id)
    _approve(school, fees.approve_adjustment, out.charge_adjustment_id)
    F.issue(school, account, _get(school, account).totals.collectable)
    today = F.today()
    day = F.call(school, "accountant", fees.daily_report, today)
    register = F.call(school, "accountant", fees.collection_register, today, today)
    for rows in (day.by_head, register.by_head):
        other = next(x for x in rows if x.head_id is None)
        # The school's other tests may have late fees of today; the charge is named either way.
        assert "heque return charge" in other.head_name
    entries = F.call(school, "accountant", fees.registers, today, today).adjustments
    mine = [x for x in entries if x.account_id == account]
    assert [x.head_name for x in mine] == ["Cheque return charge"]


def test_FR_QA5_044_one_upi_payment_is_not_recorded_twice(school: Any) -> None:
    """One UPI payment for two children is a bank transfer with the UPI reference (FR-FIT-057):
    the same reference is then refused as the UTR of another receipt."""
    utr = F.utr()
    receipts = _pay_family(
        school,
        _family(school),
        mode="bank_transfer",
        mode_details=ModeDetailsIn(reference=utr),
    )
    other = F.account(school)
    seen = F.call(school, "office_staff", fees.check_utr, utr)
    assert (seen.state, seen.receipt_number) == ("in_use", receipts[0].receipt_number)
    with pytest.raises(Conflict) as err:
        F.issue(school, other, "100", mode="upi_qr", utr=utr)
    assert err.value.code == "utr_in_use"
    # A pay-in slip's number is not a UPI reference.
    slip = F.utr()
    F.issue(
        school,
        other,
        "100",
        mode="bank_transfer",
        mode_details=ModeDetailsIn(reference=slip, paid_in_on=F.today()),
    )
    assert F.issue(school, other, "100", mode="upi_qr", utr=slip).utr == slip


def test_FR_QA5_045_an_addon_fee_can_be_written_off(school: Any) -> None:
    F.ensure_setup(school)
    head = F.call(
        school,
        "accountant",
        fees.create_head,
        HeadCreate(code="VAN5", name="Van fee", kind="transport", gst_exempt=True),
    )
    student = F.student(school)
    account = F.account(school, student)
    addon = F.call(
        school,
        "accountant",
        fees.create_addon,
        AddonCreate(
            academic_year_id=school.ids["year"],
            head_id=head.id,
            label="Synthetic van band",
            amounts={1: D("700.00")},
        ),
    )
    F.call(
        school,
        "accountant",
        fees.assign_addon,
        addon.id,
        AddonAssignIn(student_ids=[student], start_instalment=1),
    )

    def ask(amount: str, instalment_no: int = 1) -> Any:
        body = AdjustmentCreate(
            instalment_no=instalment_no,
            head_id=head.id,
            amount=D(amount),
            reason_code="write_off",
            reason=REASON,
        )
        return F.call(school, "accountant", fees.request_adjustment, account, body)

    with pytest.raises(Conflict) as err:
        ask("-700.01")
    assert err.value.code == "adjustment_exceeds_due"
    with pytest.raises(ValidationFailed):  # nothing of it on the second term
        ask("-1", instalment_no=2)
    before = _get(school, account).totals.balance
    _approve(school, fees.approve_adjustment, ask("-700").id)
    assert _get(school, account).totals.balance == before - D("700")


def test_FR_QA5_046_one_cheque_for_two_children_goes_and_comes_back_as_one(school: Any) -> None:
    accounts = _family(school)
    first, second = _pay_family(school, accounts, mode="cheque", mode_details=_details())
    number = first.mode_details["cheque_number"]

    def rows() -> dict[uuid.UUID, Any]:
        items = F.call(school, "accountant", fees.list_cheques).items
        return {x.receipt_id: x for x in items}

    assert rows()[first.id].shared_with == [second.id]
    out = _deposit(school, second.id)
    assert (out.deposited, out.skipped) == (1, [])
    assert {rows()[x.id].cheque_status for x in (first, second)} == {"deposited"}
    assert _deposit(school, first.id, second.id).already_deposited == 1

    # The bank's pay-in slip: one cheque of its whole amount.
    page = F.call(school, "office_staff", fees.cheque_deposit_slip_page, None)
    assert page.count(number) == 1
    assert "601.00" in page
    assert f"{first.receipt_number}, {second.receipt_number}" in page

    # It came back: both receipts are asked to be cancelled, the bank's charge is asked once.
    with pytest.raises(ValidationFailed) as err:
        F.call(
            school,
            "accountant",
            fees.mark_cheque_returned,
            first.id,
            ChequeReturnIn(returned_on=F.today() - dt.timedelta(days=1), reason=REASON),
        )
    assert err.value.errors is not None
    assert err.value.errors[0]["code"] == "before_receipt"
    back = F.call(
        school,
        "accountant",
        fees.mark_cheque_returned,
        first.id,
        ChequeReturnIn(returned_on=F.today(), reason=REASON, charge=D("200")),
    )
    assert [x.receipt_id for x in back.other_cancellations] == [second.id]
    before = [_get(school, a).totals.balance for a in accounts]
    for row in (back.cancellation, *back.other_cancellations):
        _approve(school, fees.approve_cancellation, row.id)
    _approve(school, fees.approve_adjustment, back.charge_adjustment_id)
    after = [_get(school, a).totals.balance for a in accounts]
    assert after == [before[0] + D("300") + D("200"), before[1] + D("301")]
    assert {rows()[x.id].cheque_status for x in (first, second)} == {"returned"}


def test_FR_QA5_046_a_cheque_is_not_returned_before_it_went_to_the_bank(
    school: Any, admin_engine: Engine
) -> None:
    receipt = F.issue(school, F.account(school), "50", mode="cheque", mode_details=_details())
    _deposit(school, receipt.id)
    with admin_engine.begin() as c:
        c.exec_driver_sql("SET LOCAL session_replication_role = replica")
        c.exec_driver_sql(
            "UPDATE fin.receipts SET receipt_date = receipt_date - 9 WHERE id = %s", (receipt.id,)
        )
    with pytest.raises(ValidationFailed) as err:
        F.call(
            school,
            "accountant",
            fees.mark_cheque_returned,
            receipt.id,
            ChequeReturnIn(returned_on=F.today() - dt.timedelta(days=3), reason=REASON),
        )
    assert err.value.errors is not None
    assert err.value.errors[0]["code"] == "before_deposit"


def test_FR_QA5_046_a_cancelled_cheque_is_not_waiting_at_the_school(school: Any) -> None:
    receipt = F.issue(school, F.account(school), "50", mode="cheque", mode_details=_details())

    def at_school() -> tuple[int, bool]:
        out = F.call(school, "accountant", fees.list_cheques, status="received")
        assert out.counts["received"] == len(out.items)
        return out.counts["received"], receipt.id in {x.receipt_id for x in out.items}

    before, there = at_school()
    assert there
    row = F.call(
        school,
        "office_staff",
        fees.request_cancellation,
        receipt.id,
        CancellationRequest(reason_code="wrong_amount", reason=REASON),
    )
    _approve(school, fees.approve_cancellation, row.id)
    assert at_school() == (before - 1, False)


def test_FR_QA5_040_two_clerks_take_the_whole_due_at_once(school: Any) -> None:
    """Two counters, one child, the same second: one receipt, and the other is told."""
    account = F.account(school)
    due = _get(school, account).totals.collectable
    start, answers = threading.Barrier(2), []

    def take(role: str) -> None:
        start.wait()
        try:
            answers.append(F.issue(school, account, due, role=role).receipt_number)
        except DomainError as exc:
            answers.append(exc.code)

    clerks = [threading.Thread(target=take, args=(r,)) for r in ("office_staff", "accountant")]
    for clerk in clerks:
        clerk.start()
    for clerk in clerks:
        clerk.join()
    assert sorted(a.startswith("RCT/") for a in answers) == [False, True]
    assert "amount_exceeds_due" in answers
    out = _get(school, account).totals
    assert (out.paid, out.collectable) == (due, D("0.00"))
