"""The fee counter as schools work it (wave N1-3; FR-FIT-040..058): card machine, receipt papers,
pay-in slips, post-dated and returned cheques, the counted drawer, due slips and the statement."""

from __future__ import annotations

import datetime as dt
import itertools
import re
import uuid
from decimal import Decimal
from types import SimpleNamespace
from typing import Any, get_args

import pytest
from sqlalchemy import Engine, text

from app.core.db import tenant_session
from app.core.errors import NotFound, ValidationFailed
from app.fees import _common as fees_common
from app.fees import papers, templates
from app.fees import service as fees
from app.fees.bank_matching_schemas import ChequeDepositIn, ChequeReturnIn
from app.fees.config import load_config
from app.fees.family_schemas import FamilyPaymentCreate, FamilyPaymentPart
from app.fees.followup_schemas import FeeFollowupIn
from app.fees.period_reports import ADJUSTMENT_LABELS
from app.fees.period_schemas import AdjustmentEntry
from app.fees.receipts import cheque_good_until
from app.fees.schemas import (
    AccountSearch,
    AdjustmentReasonOut,
    CancellationRequest,
    CashCountIn,
    DayCloseIn,
    DecisionIn,
    FeeSettingsIn,
    ModeDetailsIn,
)

F: Any = __import__("sys").modules["sos_test_fees_support"]
D = Decimal
_seq = itertools.count(1)


def _codes(err: pytest.ExceptionInfo[ValidationFailed]) -> list[tuple[str, str]]:
    return [(e["field"], e["code"]) for e in err.value.errors or []]


def _print(school: Any, receipt_id: uuid.UUID, **kw: Any) -> str:
    page: str = F.call(school, "office_staff", fees.print_page, receipt_id, **kw)
    return page


def _paper(school: Any, size: str) -> None:
    now = F.call(school, "accountant", fees.get_settings)
    F.call(
        school,
        "accountant",
        fees.put_settings,
        FeeSettingsIn(
            paper_size=size,
            gst_note=now.gst_note,
            reminder_offsets=now.reminder_offsets,
            min_reminder_amount=now.min_reminder_amount,
        ),
        expected_version=now.version or None,
    )


def _father(school: Any, student_id: uuid.UUID, name: str) -> None:
    """A father on the student's record, and a mother who is the main guardian."""
    for who, rel, primary in (("Synthetica Mother", "mother", True), (name, "father", False)):
        F.SW.add_guardian(school, student_id, full_name=who, relationship=rel, is_primary=primary)


# --- FR-FIT-040 card machine ------------------------------------------------


@pytest.mark.db
def test_FR_FIT_040_card_machine_is_a_mode_of_its_own(school: Any, admin_engine: Engine) -> None:
    account_id = F.account(school)
    got = F.issue(
        school, account_id, "700", mode="card", mode_details=ModeDetailsIn(approval_code="04a7b1")
    )
    assert got.mode == "card"
    assert got.mode_details == {"approval_code": "04A7B1"}
    page = _print(school, got.id)
    assert "Card machine" in page
    assert "04A7B1" in page
    day = F.call(school, "accountant", fees.daily_report, None)
    assert "card" in {m.mode for m in day.by_mode}
    # Never in the drawer.
    cash = sum(r.amount for r in day.receipts if r.mode == "cash")
    back = sum(x.amount for x in [*day.cancellations, *day.refunds] if x.mode == "cash")
    assert day.cash_to_hand_over == cash - back
    assert "card" in fees.TALLY_MODES


@pytest.mark.db
@pytest.mark.parametrize("typed", [None, "123", "4111111111111111", "41111111 11111111"])
def test_FR_FIT_040_a_card_number_is_never_taken(school: Any, typed: str | None) -> None:
    with pytest.raises(ValidationFailed) as err:
        F.issue(
            school,
            F.account(school),
            "10",
            mode="card",
            mode_details=ModeDetailsIn(approval_code=typed),
        )
    assert _codes(err) == [("mode_details.approval_code", "invalid_approval_code")]


# --- FR-FIT-041, FR-FIT-042 the printed receipt ------------------------------------------------


def _v1() -> dict[str, Any]:
    return {
        "school": {"name": "Synthetic School", "address": "Ongole", "affiliation": ""},
        "receipt_number": "RCT/2026-27/000007",
        "financial_year": "2026-27",
        "receipt_date": "2026-07-01",
        "academic_year": "2026-27",
        "student": {"name": "Synthetica One", "admission_no": "F/1", "class_section": "IX-A"},
        "lines": [{"label": "Term 1", "head_name": "Tuition fee", "amount_text": "1,000.00"}],
        "amount": "1000.00",
        "amount_text": "1,000.00",
        "amount_in_words": "Rupees one thousand only",
        "mode": "cash",
        "mode_details": {},
        "utr": None,
        "collected_by_name": "Synthetica Clerk",
        "gst_note": "Education services: exempt from GST",
        "paper_size": "A5",
        "template_version": "v1",
    }


def test_FR_FIT_041_a_receipt_issued_before_keeps_its_look() -> None:
    """The v1 page of the same content, as it was before template v2 (its digest)."""
    import hashlib

    page = templates.render_receipt(_v1())
    assert hashlib.sha256(page.encode()).hexdigest() == V1_PAGE_SHA256
    assert "Parent" not in page
    assert "template v1" in page
    assert "FEE RECEIPT (DUPLICATE)" in templates.render_receipt(_v1(), duplicate=True)


#: Computed from the code of main before this wave (3cfa7ba6).
V1_PAGE_SHA256 = "aec03497b174ec0b8e0581a9dd11cd23f0affec53ebc3f32d74f1b11100b49ec"


@pytest.mark.parametrize(
    ("paper", "copies", "css"),
    [
        ("A5", 1, "size: A5"),
        ("A4", 1, "size: A4"),
        ("A5_2", 2, "break-before: page"),
        ("A4_2", 2, "min-height: 134mm"),
        ("ROLL80", 1, "width: 72mm"),
    ],
)
def test_FR_FIT_041_every_paper_has_its_copies(paper: str, copies: int, css: str) -> None:
    content = {**_v1(), "template_version": "v2", "paper_size": paper}
    page = templates.render_receipt(content)
    assert page.count('<section class="copy">') == copies
    assert page.count("Parent's copy".replace("'", "&#x27;")) == (copies == 2)
    assert css in page
    style = re.search(r"<style>(.*)</style>", page, re.S)
    assert style is not None
    assert templates._style_hash(style.group(1)) in templates.STYLE_CSP
    # A lost receipt: one copy, marked. The stored PDF: one copy, never a roll.
    duplicate = templates.render_receipt(content, duplicate=True)
    assert duplicate.count('<section class="copy">') == 1
    assert "DUPLICATE" in duplicate
    pdf = templates.render_receipt(content, for_pdf=True)
    assert pdf.count('<section class="copy">') == 1
    assert "72mm" not in pdf


def test_FR_FIT_050_a_monthly_payer_fits_on_a_slip() -> None:
    """Nine months behind with three fees each: the latest months, the older ones together."""
    account = SimpleNamespace(academic_year_id=uuid.UUID(int=1))
    rows = [
        SimpleNamespace(
            collectable=True,
            due=D("100"),
            due_on=dt.date(2026, month, 5),
            label=f"Month {month}",
            head_name=head,
        )
        for month in range(1, 10)
        for head in ("Tuition fee", "Bus", "Computer")
    ]
    years = SimpleNamespace(order=lambda _: 0, earlier=lambda _: False, labels={})
    dues = SimpleNamespace(account=account, lines=[(None, r) for r in rows])
    lines, amount = papers._lines([dues], years, dt.date(2026, 12, 31))  # type: ignore[arg-type, list-item]
    assert amount == D("2700")
    assert len(lines) == papers.SLIP_LINES
    assert lines[0] == ("Earlier dues", "05/01/2026", "1,500.00")
    assert lines[-1] == ("Month 9", "05/09/2026", "300.00")


@pytest.mark.db
def test_FR_FIT_041_the_school_chooses_the_paper(school: Any) -> None:
    try:
        _paper(school, "A4_2")
        got = F.issue(school, F.account(school), "10")
        assert _print(school, got.id).count('<section class="copy">') == 2
    finally:
        _paper(school, "A5")
    # Frozen: the receipt keeps the paper it was issued on.
    assert _print(school, got.id).count('<section class="copy">') == 2
    assert "DUPLICATE" in _print(school, got.id, duplicate=True)


@pytest.mark.db
def test_FR_FIT_042_the_receipt_names_the_parent_and_what_is_left(school: Any) -> None:
    sid = F.student(school)
    _father(school, sid, "Synthetica Father Rao")
    account_id = F.account(school, sid)
    before = F.call(school, "office_staff", fees.get_account, account_id).totals.collectable
    got = F.issue(
        school,
        account_id,
        "2350",
        paid_by_name="Synthetica Uncle",
        note="Rest by the 15th",
    )
    assert got.parent_name == "Synthetica Father Rao"
    assert got.paid_by_name == "Synthetica Uncle"
    assert got.note == "Rest by the 15th"
    assert got.balance_after == before - D("2350")
    page = _print(school, got.id)
    for expected in (
        "Synthetica Father Rao",
        "Synthetica Uncle",
        "Rest by the 15th",
        "Left to pay",
    ):
        assert expected in page
    last = F.issue(school, account_id, got.balance_after)
    assert last.balance_after == D("0.00")
    # The plan also has a taxable transport fee, invoiced in Tally (FR-QA5-042).
    assert "Nothing more to pay at the school office" in _print(school, last.id)


@pytest.mark.db
def test_FR_FIT_042_no_aadhaar_number_on_a_receipt(school: Any) -> None:
    account_id = F.account(school)
    for field in ("note", "paid_by_name"):
        with pytest.raises(ValidationFailed) as err:
            F.issue(school, account_id, "10", **{field: "2341 2341 2346"})
        assert _codes(err) == [(field, "aadhaar_full_number_rejected")]


# --- FR-FIT-043 cash paid in at the bank ------------------------------------------------


@pytest.mark.db
def test_FR_FIT_043_pay_in_slip(school: Any) -> None:
    account_id = F.account(school)
    day = F.today() - dt.timedelta(days=2)
    got = F.issue(
        school,
        account_id,
        "500",
        mode="bank_transfer",
        mode_details=ModeDetailsIn(reference="4512", paid_in_on=day),
    )
    assert got.mode_details == {"reference": "4512", "paid_in_on": day.isoformat()}
    page = _print(school, got.id)
    assert f"Paid in at the bank on <strong>{day:%d/%m/%Y}</strong>" in page
    # A transfer still needs its whole reference; a slip is not from tomorrow.
    for details, code in (
        (ModeDetailsIn(reference="4512"), ("mode_details.reference", "invalid_reference")),
        (
            ModeDetailsIn(reference="4512", paid_in_on=F.today() + dt.timedelta(days=1)),
            ("mode_details.paid_in_on", "in_future"),
        ),
    ):
        with pytest.raises(ValidationFailed) as err:
            F.issue(school, account_id, "5", mode="bank_transfer", mode_details=details)
        assert _codes(err) == [code]


# --- FR-FIT-044, FR-FIT-045 cheques ------------------------------------------------


def _cheque(school: Any, account_id: uuid.UUID, day: dt.date, amount: str = "900") -> Any:
    return F.issue(
        school,
        account_id,
        amount,
        mode="cheque",
        mode_details=ModeDetailsIn(
            cheque_number=f"{300000 + next(_seq):06d}",
            bank_name="Synthetic Bank",
            cheque_date=day,
        ),
    )


def test_FR_FIT_044_three_months_to_the_day() -> None:
    assert cheque_good_until(dt.date(2026, 1, 15)) == dt.date(2026, 4, 15)
    assert cheque_good_until(dt.date(2026, 11, 30)) == dt.date(2027, 2, 28)


@pytest.mark.db
def test_FR_FIT_044_an_old_cheque_is_refused_and_a_later_one_waits(
    school: Any, admin_engine: Engine
) -> None:
    today = F.today()
    account_id = F.account(school)
    with pytest.raises(ValidationFailed) as err:
        _cheque(school, account_id, today - dt.timedelta(days=100))
    assert _codes(err) == [("mode_details.cheque_date", "cheque_too_old")]
    with pytest.raises(ValidationFailed) as err:
        _cheque(school, account_id, today + dt.timedelta(days=4000))
    assert _codes(err) == [("mode_details.cheque_date", "too_far_ahead")]

    later = today + dt.timedelta(days=7)
    got = _cheque(school, account_id, later)
    assert "valid once the bank has cleared the cheque" in _print(school, got.id)
    out = F.call(
        school,
        "accountant",
        fees.mark_cheques_deposited,
        ChequeDepositIn(receipt_ids=[got.id], deposited_on=today),
    )
    assert out.deposited == 0
    assert [s.code for s in out.skipped] == ["post_dated"]
    row = next(
        x for x in F.call(school, "accountant", fees.list_cheques).items if x.receipt_id == got.id
    )
    assert row.post_dated
    assert not row.deposit_overdue
    assert row.good_until == cheque_good_until(later)

    # Taken two months ago and still in the drawer: the default list never loses it.
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(
            text("UPDATE fin.receipts SET receipt_date = receipt_date - 60 WHERE id = :i"),
            {"i": got.id},
        )
    ids = {x.receipt_id for x in F.call(school, "accountant", fees.list_cheques).items}
    assert got.id in ids


@pytest.mark.db
def test_FR_FIT_045_the_banks_charge_is_asked_with_the_returned_cheque(school: Any) -> None:
    account_id = F.account(school)
    got = _cheque(school, account_id, F.today())
    F.call(
        school,
        "accountant",
        fees.mark_cheques_deposited,
        ChequeDepositIn(receipt_ids=[got.id], deposited_on=F.today()),
    )
    ask = ChequeReturnIn(
        returned_on=F.today(), reason="Returned by the bank: funds insufficient", charge=D("295")
    )
    with pytest.raises(ValidationFailed) as err:
        F.call(
            school,
            "accountant",
            fees.mark_cheque_returned,
            got.id,
            ask.model_copy(update={"charge": D("5000")}),
        )
    assert _codes(err) == [("charge", "too_large")]
    out = F.call(school, "accountant", fees.mark_cheque_returned, got.id, ask)
    assert out.charge_adjustment_id is not None
    before = F.call(school, "accountant", fees.get_account, account_id)
    # Another person approves the cancellation and the charge.
    F.call(
        school,
        "principal",
        fees.approve_cancellation,
        out.cancellation.id,
        DecisionIn(),
        expected_version=None,
    )
    F.call(
        school,
        "principal",
        fees.approve_adjustment,
        out.charge_adjustment_id,
        DecisionIn(),
        expected_version=None,
    )
    after = F.call(school, "accountant", fees.get_account, account_id)
    assert after.totals.balance == before.totals.balance + D("900") + D("295")
    line = next(x for x in after.lines if x.head_id is None and x.adjustment > 0)
    assert line.due == D("295.00")
    assert line.collectable
    # It can be paid at the counter like any other line.
    paid = F.issue(school, account_id, "295", allocations=None)
    assert paid.amount == D("295.00")


# --- FR-FIT-046, FR-FIT-047 closing the day ------------------------------------------------


@pytest.mark.db
def test_FR_FIT_046_the_drawer_is_counted_by_notes(school: Any, admin_engine: Engine) -> None:
    day = F.today() - dt.timedelta(days=200 + next(_seq))
    got = F.issue(school, F.account(school), "1230")
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(
            text("UPDATE fin.receipts SET receipt_date = :d WHERE id = :i"),
            {"d": day, "i": got.id},
        )
    short = CashCountIn(notes={500: 2, 200: 1}, coins=D("20"))
    with pytest.raises(ValidationFailed) as err:
        F.call(school, "accountant", fees.close_day, day, DayCloseIn(date=day, cash_count=short))
    assert _codes(err) == [("note", "difference_needs_note")]
    with pytest.raises(ValidationFailed) as err:
        F.call(
            school,
            "accountant",
            fees.close_day,
            day,
            DayCloseIn(date=day, cash_count=CashCountIn(notes={7: 1}), note="x"),
        )
    assert _codes(err) == [("cash_count.notes", "unknown_denomination")]
    out = F.call(
        school,
        "accountant",
        fees.close_day,
        day,
        DayCloseIn(
            date=day, cash_count=short, handed_to="management", note="Ten rupees short in change"
        ),
    )
    assert out.closed.cash_counted == D("1220.00")
    assert out.closed.cash_difference == D("-10.00")
    assert out.closed.handed_to == "management"
    assert out.closed.cash_count.notes == {500: 2, 200: 1}
    page = F.call(school, "accountant", fees.daily_print, day)
    for expected in ("₹500 x 2", "Short by", "Given to the management", "Ten rupees short"):
        assert expected in page
    # A school that does not count closes the day as before.
    other = day - dt.timedelta(days=1)
    plain = F.call(school, "accountant", fees.close_day, other)
    assert plain.closed.cash_counted is None


@pytest.mark.db
def test_FR_FIT_047_the_day_by_fee_head_agrees_with_the_day_by_mode(school: Any) -> None:
    F.issue(school, F.account(school), "3600")
    day = F.call(school, "accountant", fees.daily_report, None)
    assert sum(h.total for h in day.by_head) == day.receipts_total
    assert sum(m.total for m in day.by_mode) == day.receipts_total
    assert "Tuition fee" in {h.head_name for h in day.by_head}
    assert day.first_receipt_number == day.receipts[0].receipt_number
    assert day.last_receipt_number == day.receipts[-1].receipt_number
    page = F.call(school, "accountant", fees.daily_print, None)
    assert "By fee head" in page
    assert f"{day.first_receipt_number} to {day.last_receipt_number}" in page


# --- FR-FIT-048, FR-FIT-049 finding ------------------------------------------------


@pytest.mark.db
def test_FR_FIT_048_two_children_of_one_name_are_told_apart(school: Any) -> None:
    sid = F.student(school)
    _father(school, sid, "Synthetica Venkata Father")
    account_id = F.account(school, sid)
    number = F.call(school, "office_staff", fees.get_account, account_id).admission_no
    rows = F.call(school, "office_staff", fees.search_accounts, AccountSearch(query=number))
    mine = next(r for r in rows if r.account_id == account_id)
    assert mine.parent_name == "Synthetica Venkata Father"


@pytest.mark.db
def test_FR_FIT_049_a_receipt_is_found_by_the_number_on_the_paper(school: Any, api: Any) -> None:
    got = F.issue(school, F.account(school), "15")
    digits = str(int(got.receipt_number.rsplit("/", 1)[1]))
    who = school.people["office_staff"]
    for typed in (digits, got.receipt_number, got.receipt_number.lower()):
        res = api.call(who, "GET", "/api/v1/fees/receipts", params={"number": typed})
        assert res.status_code == 200, res.text
        assert str(got.id) in {r["id"] for r in res.json()["data"]}
    assert (
        api.call(who, "GET", "/api/v1/fees/receipts", params={"number": "a b"}).status_code == 422
    )


# --- FR-FIT-050 due slips ------------------------------------------------


@pytest.mark.db
def test_FR_FIT_050_due_slips_for_a_class(school: Any, api: Any) -> None:
    sid = F.student(school)
    _father(school, sid, "Synthetica Slip Father")
    account_id = F.account(school, sid)
    paused = F.account(school)
    F.call(
        school,
        "accountant",
        fees.record_followup,
        paused,
        FeeFollowupIn(
            action="spoke_to_guardian",
            pause_until=F.today() + dt.timedelta(days=10),
            pause_reason="hardship",
        ),
    )
    account = F.call(school, "accountant", fees.get_account, account_id)
    other = F.call(school, "accountant", fees.get_account, paused)

    def slips(**kw: Any) -> str:
        page: str = F.call(school, "accountant", fees.due_slips_page, **kw)
        return page

    page = slips(section_id=school.ids["section_9a"])
    assert account.display_name in page
    assert other.display_name not in page  # reminders paused: no slip either (FR-FEE-251)
    assert "Left out because their reminders are paused" in page
    one = slips(account_id=account_id)
    assert one.count('<section class="slip">') == 1
    assert "Synthetica Slip Father" in one
    assert "3,500.00" in one  # term 1 only: tuition and exam fee; the bus is billed in Tally
    ahead = slips(account_id=account_id, due_by=F.today() + dt.timedelta(days=60))
    assert "7,000.00" in ahead
    assert "Please pay by" in ahead
    assert "hall ticket" not in ahead.lower()
    style = re.search(r"<style>(.*)</style>", one, re.S)
    assert style is not None
    assert templates._style_hash(style.group(1)) in templates.STYLE_CSP

    with pytest.raises(ValidationFailed) as err:
        slips(account_id=account_id, class_id=school.ids["class_ix"])
    assert _codes(err) == [("class_id", "choose_one")]
    assert account.display_name in slips()  # the whole school
    # The accountant prints them; the clerk at the counter and a teacher do not.
    path = f"/api/v1/fees/dues/slips/print?account_id={account_id}"
    assert api.call(school.people["accountant"], "GET", path).status_code == 200
    for role in ("office_staff", "class_teacher"):
        assert api.call(school.people[role], "GET", path).status_code == 403


# --- FR-FIT-051 fee statement ------------------------------------------------


@pytest.mark.db
def test_FR_FIT_051_fee_statement_agrees_with_the_account(
    school: Any, other_school: Any, api: Any
) -> None:
    account_id = F.account(school)
    receipt = F.issue(school, account_id, "1250")
    path = f"/api/v1/fees/accounts/{account_id}/statement/print"
    res = api.call(school.people["office_staff"], "GET", path)
    assert res.status_code == 200, res.text
    assert res.headers["content-security-policy"].startswith("default-src 'none'")
    account = F.call(school, "accountant", fees.get_account, account_id)
    assert receipt.receipt_number in res.text
    assert "1,250.00" in res.text
    assert templates.__dict__["_e"](f"{account.totals.balance:,.2f}") in res.text
    assert api.call(school.people["class_teacher"], "GET", path).status_code == 403
    assert api.call(other_school.people["owner"], "GET", path).status_code == 404


# --- FR-FIT-052 wrong mode ------------------------------------------------


@pytest.mark.db
def test_FR_FIT_052_entered_as_cash_paid_by_upi(school: Any) -> None:
    got = F.issue(school, F.account(school), "40")
    out = F.call(
        school,
        "accountant",
        fees.request_cancellation,
        got.id,
        CancellationRequest(reason_code="wrong_mode", reason="Typed as cash, paid by UPI"),
    )
    assert out.reason_code == "wrong_mode"


# --- FR-FIT-057 one print for a family ------------------------------------------------


@pytest.mark.db
def test_FR_FIT_057_a_familys_receipts_print_together(school: Any) -> None:
    first, second = F.student(school), F.student(school)
    guardian = F.SW.add_guardian(school, first, full_name="Synthetica Shared Guardian")
    F.SW.add_guardian(school, second, guardian_id=guardian)
    parts = [
        FamilyPaymentPart(account_id=F.account(school, s), amount=D("100")) for s in (first, second)
    ]
    paid = F.call(
        school,
        "office_staff",
        fees.issue_family_payment,
        FamilyPaymentCreate(
            mode="card", mode_details=ModeDetailsIn(approval_code="778812"), parts=parts
        ),
    )
    page = F.call(school, "office_staff", fees.family_receipts, [r.id for r in paid.receipts])
    assert page.count('<section class="copy">') == 2
    for r in paid.receipts:
        assert r.receipt_number in page
    with pytest.raises(NotFound):
        F.call(school, "office_staff", fees.family_receipts, [uuid.uuid4()])


# --- FR-FIT-058 the migration ------------------------------------------------


@pytest.mark.db
def test_FR_FIT_058_the_database_keeps_the_new_rules(school: Any, admin_engine: Engine) -> None:
    def check(name: str) -> str:
        return str(
            F.scalar(
                admin_engine,
                "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = :n",
                n=name,
            )
        )

    assert "card" in check("receipts_mode_check")
    assert "approval_code" in check("receipts_card_details")
    assert "cheque_return_charge" in check("adjustments_waiver_shape")
    for size in ("A5", "A4", "A5_2", "A4_2", "ROLL80"):
        assert size in check("fee_settings_paper_size_check")
    with tenant_session(school.tenant_id) as s:
        assert s.execute(text("SELECT count(*) FROM fin.receipts")).scalar_one() > 0


def test_FR_FIT_058_config_is_checked() -> None:
    cfg = load_config()
    assert cfg.receipt.template_version == "v2"
    assert re.match(cfg.modes.card_approval_pattern, "4" * 13) is None


def test_FR_FIT_045_every_reason_has_its_name_in_the_registers() -> None:
    """An approved adjustment of any reason is in the registers and the year-end pack; a student
    taken off an add-on made both answer 500 before."""
    assert set(ADJUSTMENT_LABELS) == set(get_args(AdjustmentReasonOut))
    kept: object = AdjustmentEntry.model_fields["reason_code"].annotation
    assert kept == AdjustmentReasonOut


@pytest.mark.db
def test_FR_DDA_352_counter_search_says_when_more_match_than_it_shows(
    school: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    F.account(school)
    F.account(school)
    real = fees_common.settings()
    one = real.model_copy(update={"limits": real.limits.model_copy(update={"counter_matches": 1})})
    name = AccountSearch(query="Synthetica Fee Student")
    everything = F.call(school, "office_staff", fees.search_accounts, name)
    assert len(everything) >= 2
    if len(everything) < real.limits.counter_matches:
        assert not any(row.more_matches for row in everything)
    monkeypatch.setattr(fees_common, "settings", lambda: one)
    cut = F.call(school, "office_staff", fees.search_accounts, name)
    assert [row.more_matches for row in cut] == [True]
