"""Money correctness over random sequences (FR-FEE-284; ADR-0042; property-based, real services and
database, synthetic data only).

Each example builds one fee plan and one student account, then runs a random sequence of what a
school does to an account: receipts (oldest first or a chosen split), concessions, manual
adjustments, write-offs, late fees and their waivers, plan changes, refunds, cancellations,
sponsorships and their payments, payment links that the parent pays, one payment for two children
and last year's dues, card machine and pay-in slips, and cheques from the counter to the bank and
back with the bank's charge (FR-QA5-040). Every step must succeed or be refused with a known code.
An independent running total (``expected``) is kept from the answers of the calls, and after every
step every screen and tool that shows the money is compared with it and with each other: the
account, the statement, the parent page, the payment link, the reminders, the dues list, the Ask
fee tool, the DCB report, the Tally balances and cash vouchers, the receipts found by their number,
the printed statement and the due slip.

The examples are the same in every run; ``SOS_FEE_PROPERTY_EXAMPLES=200`` searches that many new
ones by hand.
"""

from __future__ import annotations

import datetime as dt
import os
import re
import sys
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import ROUND_DOWN, Decimal
from typing import Any

import pytest
from hypothesis import HealthCheck, Phase, example, given, settings
from hypothesis import strategies as st
from sqlalchemy import Engine, text

from app.core.db import tenant_session
from app.core.errors import DomainError
from app.fees import online, parent_pages, tally_feed
from app.fees import service as fees
from app.fees.bank_matching_schemas import ChequeDepositIn, ChequeReturnIn
from app.fees.family_schemas import FamilyPaymentCreate, FamilyPaymentPart
from app.fees.money import group_indian
from app.fees.providers.fake import STATE
from app.fees.schemas import (
    AdjustmentCreate,
    AllocationIn,
    CancellationRequest,
    ConcessionCreate,
    ConcessionTarget,
    DecisionIn,
    FeePlanCreate,
    FeePlanPatch,
    HeadCreate,
    InstalmentIn,
    LateFeeRule,
    ModeDetailsIn,
    PlanApplyIn,
    PlanLineIn,
    ProposeAdjustmentsIn,
    ReceiptCreate,
    RefundCreate,
)
from app.fees.sponsor_schemas import (
    SponsorIn,
    SponsorPaymentIn,
    SponsorshipCreate,
    SponsorshipEndIn,
)

pytestmark = pytest.mark.db

F: Any = sys.modules["sos_test_fees_support"]
P: Any = sys.modules["sos_test_fees_online_support"]
W = F.W
D = Decimal
ZERO = D("0.00")
PAISA = D("0.01")
REASON = "Synthetic reason for the money property test"
EXAMPLES = int(os.environ.get("SOS_FEE_PROPERTY_EXAMPLES", "0"))

# What a step may be refused with: anything else (or any other exception) fails the test.
REFUSALS = {
    "above_late_fee",
    "adjustment_exceeds_due",
    "amount_exceeds_due",
    "amount_exceeds_sponsor_due",
    "nothing_due",
    "nothing_to_concede",
    "nothing_to_sponsor",
    "receipt_has_refunds",
    "refund_exceeds_paid",
    "sponsorship_exists",
    "validation_error",
}


@dataclass
class Case:
    """One account and what the calls said happened to its money."""

    school: Any
    account: uuid.UUID
    student: uuid.UUID
    plan: uuid.UUID
    sponsor: uuid.UUID
    expected: Decimal
    cash: Decimal = ZERO  # net money taken: receipts less cancellations less refunds
    plan_lowered: bool = False
    receipts: dict[uuid.UUID, Decimal] = field(default_factory=dict)  # issued and not cancelled
    online: set[uuid.UUID] = field(default_factory=set)
    refunded: dict[uuid.UUID, Decimal] = field(default_factory=lambda: defaultdict(lambda: ZERO))
    sponsorship: uuid.UUID | None = None
    sibling: Case | None = None  # a brother or sister on the same plan
    older: Case | None = None  # the same child's account of last year, still owing

    def call(self, role: str, fn: Any, *args: Any, **kw: Any) -> Any:
        return F.call(self.school, role, fn, *args, **kw)

    def approve(self, fn: Any, row_id: uuid.UUID) -> Any:
        return self.call(
            "accountant",
            fn,
            row_id,
            DecisionIn(),
            expected_version=None,
            person=self.school.people["accountant2"],
        )

    def get(self) -> Any:
        return self.call("accountant", fees.get_account, self.account)


# --- the school -----------------------------------------------------------------------------------


@pytest.fixture(scope="session")
def money_school(world: Any, admin_engine: Engine) -> Any:
    """Its own school: nothing else writes receipts, numbers or links here."""
    F.install()
    s = W.School(W.provision_school())
    s.people["owner"] = W.add_member(admin_engine, s.tenant_id, ["owner"])
    W.build_structure(s, s.people["owner"])
    for person, role in (
        ("principal", "principal"),
        ("office_admin", "office_admin"),
        ("office_staff", "office_staff"),
        ("accountant", "accountant"),
        ("accountant2", "accountant"),
    ):
        s.people[person] = W.add_member(admin_engine, s.tenant_id, [role])
    F.enable(admin_engine, s.tenant_id)
    for code, exempt in (("TUI", True), ("EXM", True), ("BUS", False)):
        head = HeadCreate(code=code, name=f"Fee {code}", kind="other", gst_exempt=exempt)
        s.ids[code] = F.call(s, "accountant", fees.create_head, head).id
    s.ids["money_cases"] = []
    s.ids["old_plan"] = _old_plan(s)
    P.connect(s)
    return s


OLD_DUE = W.OLD_YEAR_STARTS + dt.timedelta(days=44)
OLD_FEE = D("4800.35")


def _old_plan(s: Any) -> uuid.UUID:
    tui = s.ids["TUI"]
    plan = F.call(
        s,
        "accountant",
        fees.create_plan,
        FeePlanCreate(
            academic_year_id=s.ids["old_year"],
            class_id=s.ids["class_ix"],
            name="Synthetic plan of last year",
            lines=[PlanLineIn(head_id=tui, annual_amount=OLD_FEE)],
            instalments=[
                InstalmentIn(instalment_no=1, label="Year", due_on=OLD_DUE, amounts={tui: OLD_FEE})
            ],
            late_fee_rule=LateFeeRule(),
        ),
    )
    F.call(s, "accountant", fees.activate_plan, plan.id, expected_version=plan.version)
    return uuid.UUID(str(plan.id))


def _last_year(case: Case) -> Case:
    """Last year's account of the same child, never paid (as fees/test_arrears.py makes it)."""
    s, account = case.school, uuid.uuid4()
    values = {
        "a": account,
        "t": s.tenant_id,
        "s": case.student,
        "y": s.ids["old_year"],
        "p": s.ids["old_plan"],
        "b": s.people["accountant"].membership_id,
        "e": uuid.uuid4(),
        "m": OLD_FEE,
        "h": s.ids["TUI"],
        "d": OLD_DUE,
    }
    with F._ADMIN[0].begin() as c:
        c.execute(
            text(
                "INSERT INTO fin.student_fee_accounts "
                "(id, tenant_id, student_id, academic_year_id, plan_id, opened_by) "
                "VALUES (:a, :t, :s, :y, :p, :b)"
            ),
            values,
        )
        c.execute(
            text(
                "INSERT INTO fin.ledger_entries (id, tenant_id, account_id, entry_kind, amount, "
                "instalment_no, head_id, entry_date, posted_by) "
                "VALUES (:e, :t, :a, 'charge', :m, 1, :h, :d, :b)"
            ),
            values,
        )
    return Case(
        school=s,
        account=account,
        student=case.student,
        plan=s.ids["old_plan"],
        sponsor=case.sponsor,
        expected=OLD_FEE,
    )


def _expected_refusal(exc: DomainError, step: str) -> None:
    if exc.code not in REFUSALS:
        raise AssertionError(f"{step}: refused with {exc.code}") from exc


def _money(n: int, top: Decimal) -> Decimal:
    """A paisa amount in 0.01..``top`` from a drawn 0..10000."""
    return max((top * n / 10_000).quantize(PAISA, ROUND_DOWN), PAISA)


def _instalments(school: Any, n: int) -> tuple[list[PlanLineIn], list[InstalmentIn]]:
    """Three instalments due on the reminder offsets (7 days ago, today, in 3 days) whose
    amounts vary with ``n``; the third has no exam fee."""
    tui, exm, bus = school.ids["TUI"], school.ids["EXM"], school.ids["BUS"]
    base = D(100 + n % 4000) + D(n % 100) / 100
    amounts = [
        {tui: base, exm: D("250.50"), bus: D("90.00")},
        {tui: base + D("33.33"), exm: D("0.01"), bus: D("90.00")},
        {tui: base, exm: ZERO, bus: ZERO},
    ]
    today = F.today()
    days = [today - dt.timedelta(days=7), today, today + dt.timedelta(days=3)]
    lines = [
        PlanLineIn(head_id=h, annual_amount=sum((a[h] for a in amounts), ZERO))
        for h in (tui, exm, bus)
    ]
    return lines, [
        InstalmentIn(instalment_no=i + 1, label=f"Term {i + 1}", due_on=days[i], amounts=amounts[i])
        for i in range(3)
    ]


def _letters() -> str:
    """A category code without digits (a run of digits looks like a phone number to the audit)."""
    return "".join(chr(ord("a") + int(x, 16)) for x in uuid.uuid4().hex[:16])


def _start(school: Any, n: int, rule: LateFeeRule) -> Case:
    lines, instalments = _instalments(school, n)
    plan = F.call(
        school,
        "accountant",
        fees.create_plan,
        FeePlanCreate(
            academic_year_id=school.ids["year"],
            class_id=school.ids["class_ix"],
            category_code=_letters(),
            name="Synthetic money plan",
            lines=lines,
            instalments=instalments,
            late_fee_rule=rule,
        ),
    )
    F.call(school, "accountant", fees.activate_plan, plan.id, expected_version=plan.version)
    student, sibling = F.student(school), F.student(school)
    guardian = F.SW.add_guardian(school, student, full_name="Synthetica Money Parent")
    F.SW.add_guardian(school, sibling, guardian_id=guardian)
    F.call(
        school,
        "accountant",
        fees.apply_plan,
        plan.id,
        PlanApplyIn(section_ids=[school.ids["section_9a"]], include_past_instalments=True),
    )
    found: dict[uuid.UUID, uuid.UUID] = {}
    for child in (student, sibling):
        with tenant_session(school.tenant_id) as s:
            row: Any = s.execute(
                text("SELECT id FROM fin.student_fee_accounts WHERE student_id = :s"), {"s": child}
            ).scalar_one()
        found[child] = uuid.UUID(str(row))
        F.applied_earlier(found[child])
    sponsor = F.call(
        school,
        "accountant",
        fees.create_sponsor,
        SponsorIn(name=f"Synthetic Trust {uuid.uuid4().hex[:10]}", sponsor_type="trust"),
    ).id
    case, brother = (
        Case(
            school=school,
            account=found[child],
            student=child,
            plan=plan.id,
            sponsor=sponsor,
            expected=sum((line.annual_amount for line in lines), ZERO),
        )
        for child in (student, sibling)
    )
    case.sibling, case.older = brother, _last_year(case)
    school.ids["money_cases"] += [case, brother]
    return case


# --- steps ----------------------------------------------------------------------------------------


def _way(n: int) -> tuple[Any, ModeDetailsIn]:
    """Cash, the card machine, or cash paid in at the bank."""
    if n % 3 == 1:
        return "card", ModeDetailsIn(approval_code="SYN" + uuid.uuid4().hex[:6])
    if n % 3 == 2:
        slip = ModeDetailsIn(reference=str(1000 + n), paid_in_on=F.today() - dt.timedelta(days=1))
        return "bank_transfer", slip
    return "cash", ModeDetailsIn()


def _receipt(case: Case, n: int) -> None:
    """Up to 110 % of what the family owes now (over: refused, no advances)."""
    top = case.get().totals.collectable
    amount = _money(n, max(top * D("1.1"), D("5.00")))
    mode, details = _way(n)
    body = ReceiptCreate(account_id=case.account, amount=amount, mode=mode, mode_details=details)
    if amount > top:
        with pytest.raises(DomainError) as err:
            case.call("office_staff", fees.issue_receipt, body)
        assert err.value.code == "amount_exceeds_due"
        return
    _took(case, case.call("office_staff", fees.issue_receipt, body))


def _took(case: Case, receipt: Any) -> None:
    assert sum((x.amount for x in receipt.lines), ZERO) == receipt.amount
    case.receipts[receipt.id] = receipt.amount
    case.expected -= receipt.amount
    case.cash += receipt.amount


def _receipt_split(case: Case, n: int) -> None:
    """A chosen allocation: part of the newest lines first."""
    lines = [x for x in reversed(case.get().lines) if x.collectable and x.due > 0][: 1 + n % 3]
    if not lines:
        return
    parts = [
        AllocationIn(instalment_no=x.instalment_no, head_id=x.head_id, amount=_money(n, x.due))
        for x in lines
    ]
    body = ReceiptCreate(
        account_id=case.account,
        amount=sum((p.amount for p in parts), ZERO),
        mode="bank_transfer",
        mode_details=ModeDetailsIn(reference="SYN" + uuid.uuid4().hex[:12]),
        allocations=parts,
    )
    _took(case, case.call("office_staff", fees.issue_receipt, body))


def _concession(case: Case, n: int) -> None:
    lines = [x for x in case.get().lines if x.head_id is not None and x.charged > 0]
    chosen = [x for i, x in enumerate(lines) if (n >> i) & 1] or lines[:1]
    basis = "percent" if n % 2 else "amount"
    body = ConcessionCreate(
        concession_type="other",
        basis=basis,
        value=_money(n, D("100") if basis == "percent" else D("900")),
        targets=[
            ConcessionTarget(instalment_no=x.instalment_no, head_id=x.head_id) for x in chosen
        ],
        reason=REASON,
    )
    row = case.call("office_admin", fees.request_concession, case.account, body)
    case.expected -= case.approve(fees.approve_concession, row.id).total_amount


def _late_concession(case: Case, n: int) -> None:
    """Asked for, then the family pays, then approved: never a credit on a paid line."""
    line = next((x for x in case.get().lines if x.head_id and x.collectable and x.due > 0), None)
    if line is None:
        return
    body = ConcessionCreate(
        concession_type="other",
        basis="amount",
        value=_money(n, line.due),
        targets=[ConcessionTarget(instalment_no=line.instalment_no, head_id=line.head_id)],
        reason=REASON,
    )
    row = case.call("office_admin", fees.request_concession, case.account, body)
    _receipt(case, n)
    try:
        case.expected -= case.approve(fees.approve_concession, row.id).total_amount
    except DomainError as exc:
        _expected_refusal(exc, "late_concession")


def _adjust(case: Case, n: int, reason_code: str, amount: Decimal, line: Any) -> None:
    body = AdjustmentCreate(
        instalment_no=line.instalment_no,
        head_id=line.head_id,
        amount=amount,
        reason_code=reason_code,
        reason=REASON,
    )
    row = case.call("accountant", fees.request_adjustment, case.account, body)
    case.expected += case.approve(fees.approve_adjustment, row.id).amount


def _adjustment(case: Case, n: int) -> None:
    lines = [x for x in case.get().lines if x.head_id is not None]
    amount = _money(n, D("600")) * (1 if n % 3 == 0 else -1)
    _adjust(case, n, "other", amount, lines[n % len(lines)])


def _write_off(case: Case, n: int) -> None:
    lines = [x for x in case.get().lines if x.head_id is not None]
    line = lines[n % len(lines)]
    _adjust(case, n, "write_off", -_money(n, max(line.due, D("1.00"))), line)


def _waiver(case: Case, n: int) -> None:
    lines = [x for x in case.get().lines if x.head_id is None]
    if lines:
        line = lines[n % len(lines)]
        _adjust(case, n, "late_fee_waiver", -_money(n, line.late_fee), line)


def _late_fees(case: Case, n: int) -> None:
    """The nightly job (it posts for every account of the school; a second run adds nothing)."""
    with tenant_session(case.school.tenant_id) as s:
        before = _late_fee_sums(s)
        fees.post_late_fees(s)
        assert fees.post_late_fees(s)["posted"] == 0
        after = _late_fee_sums(s)
    for c in case.school.ids["money_cases"]:
        added = after.get(c.account, ZERO) - before.get(c.account, ZERO)
        assert added >= 0
        c.expected += added


def _late_fee_sums(session: Any) -> dict[uuid.UUID, Decimal]:
    rows: Any = session.execute(
        text(
            "SELECT account_id, sum(amount) FROM fin.ledger_entries "
            "WHERE entry_kind = 'late_fee' GROUP BY account_id"
        )
    )
    return {uuid.UUID(str(r[0])): D(r[1]) for r in rows}


def _plan_change(case: Case, n: int) -> None:
    plan = case.call("accountant", fees.new_version, case.plan)
    lines, instalments = _instalments(case.school, n)
    plan = case.call(
        "accountant",
        fees.update_plan,
        plan.id,
        FeePlanPatch(lines=lines, instalments=instalments),
        expected_version=plan.version,
    )
    case.call("accountant", fees.activate_plan, plan.id, expected_version=plan.version)
    case.plan = plan.id
    case.call("accountant", fees.propose_adjustments, plan.id, ProposeAdjustmentsIn(reason=REASON))
    for row in case.call("accountant", fees.list_adjustments, case.account):
        if row.status != "pending" or row.source_plan_id != plan.id:
            continue
        out = case.approve(fees.approve_adjustment, row.id)
        case.expected += out.amount
        case.plan_lowered = case.plan_lowered or out.amount < 0
    # What the plan charges now, whatever was charged and changed before.
    assert case.call("accountant", fees.plan_differences, plan.id).items == []


def _pick(case: Case, n: int) -> uuid.UUID | None:
    ids = list(case.receipts)
    return ids[n % len(ids)] if ids else None


def _refund(case: Case, n: int) -> None:
    receipt = _pick(case, n)
    if receipt is None:
        return
    left = case.receipts[receipt] - case.refunded[receipt]
    amount = _money(n, case.receipts[receipt] * D("1.2"))
    mode = "original_method" if receipt in case.online else "cash"
    body = RefundCreate(amount=amount, mode=mode, reason=REASON)
    if amount > left:
        with pytest.raises(DomainError) as err:
            case.call("accountant", fees.request_refund, receipt, body)
        assert err.value.code == "refund_exceeds_paid"
        return
    row = case.call("accountant", fees.request_refund, receipt, body)
    out = case.approve(fees.approve_refund, row.id)
    if mode == "original_method":
        assert online.send_refund(case.school.tenant_id, row.id) == "processing"
        with tenant_session(case.school.tenant_id) as s:
            refund_id: Any = s.execute(
                text("SELECT provider_refund_id FROM fin.refunds WHERE id = :i"), {"i": row.id}
            ).scalar_one()
        STATE.settle_refund(refund_id)
        with tenant_session(case.school.tenant_id) as s:
            payment: Any = s.execute(
                text("SELECT provider_payment_id FROM fin.receipts WHERE id = :i"), {"i": receipt}
            ).scalar_one()
            conn = online._live(s)
            assert online.apply_refund(s, conn, payment, refund_id) == "voucher_written"
            assert online.apply_refund(s, conn, payment, refund_id) == "no_change"
    else:
        assert out.status == "processed"
    case.refunded[receipt] += amount
    case.expected += amount
    case.cash -= amount


def _cancel(case: Case, n: int) -> None:
    receipt = _pick(case, n)
    if receipt is None:
        return
    body = CancellationRequest(reason_code="duplicate_entry", reason=REASON)
    row = case.call("office_staff", fees.request_cancellation, receipt, body)
    case.approve(fees.approve_cancellation, row.id)
    amount = case.receipts.pop(receipt)
    assert case.refunded[receipt] == 0
    case.expected += amount
    case.cash -= amount


def _link(case: Case, n: int) -> None:
    """The office makes a link; the amount is what the parent page asks for."""
    page = _page(case)
    wanted = [i.instalment_no for k, i in enumerate(page.instalments) if (n >> k) & 1] or [1]
    asked = sum((i.due for i in page.instalments if i.instalment_no in wanted), ZERO)
    if asked < 1:
        with pytest.raises(DomainError) as err:
            P.link(case.school, case.account, wanted)
        assert err.value.code == "nothing_due"
        return
    assert P.link(case.school, case.account, wanted).amount == asked


def _open_links(case: Case) -> list[Any]:
    found = case.call("accountant", online.list_intents, case.account)
    return [x for x in found if x.status == "created"]


def _pay_link(case: Case, n: int) -> None:
    """The parent pays an open link: it must always become a receipt of exactly that amount."""
    links = _open_links(case)
    if not links:
        return
    link = links[n % len(links)]
    payment = STATE.pay(P.fake_link(link).id)
    with tenant_session(case.school.tenant_id) as s:
        conn = online._live(s)
        assert online.post_payment(s, conn, payment.id) == "receipt_issued"
        assert online.post_payment(s, conn, payment.id) == "duplicate"
        found: Any = s.execute(
            text("SELECT id FROM fin.receipts WHERE provider_payment_id = :p"), {"p": payment.id}
        ).scalar_one()
    receipt = case.call("accountant", fees.get_receipt, uuid.UUID(str(found)))
    assert receipt.amount == link.amount
    case.online.add(receipt.id)
    _took(case, receipt)


def _sponsor(case: Case, n: int) -> None:
    """A sponsorship is agreed or ended: the balance never moves, only who owes it."""
    if case.sponsorship is not None:
        end = SponsorshipEndIn(reason=REASON)
        case.call("accountant", fees.end_sponsorship, case.sponsorship, end, expected_version=None)
        case.sponsorship = None
        return
    basis = "percent" if n % 2 else "amount"
    body = SponsorshipCreate(
        sponsor_id=case.sponsor,
        basis=basis,
        value=_money(n, D("100") if basis == "percent" else D("900")),
        reason=REASON,
    )
    row = case.call("office_admin", fees.request_sponsorship, case.account, body)
    case.sponsorship = case.approve(fees.approve_sponsorship, row.id).id


def _sponsor_pays(case: Case, n: int) -> None:
    owed = case.get().totals.sponsored
    if case.sponsorship is None:
        return
    amount = _money(n, max(owed * D("1.1"), D("5.00")))
    body = SponsorPaymentIn(
        sponsor_id=case.sponsor,
        amount=amount,
        mode="bank_transfer",
        mode_details=ModeDetailsIn(reference="SYN" + uuid.uuid4().hex[:12]),
    )
    if amount > owed:
        with pytest.raises(DomainError) as err:
            case.call("office_staff", fees.record_sponsor_payment, body)
        assert err.value.code == "amount_exceeds_sponsor_due"
        return
    out = case.call("office_staff", fees.record_sponsor_payment, body)
    for x in out.receipts:
        _took(case, case.call("accountant", fees.get_receipt, x.receipt_id))


def _family(case: Case, n: int) -> None:
    """One payment for the child, its brother or sister and last year's dues: a receipt each."""
    assert case.sibling is not None
    assert case.older is not None
    owing = [(x, x.get().totals.collectable) for x in (case, case.sibling, case.older)]
    chosen = [(x, _money(n, due)) for x, due in owing if due > 0]
    if len(chosen) < 2:
        return
    mode, details = _way(n)
    if n % 4 == 0:
        mode, details = "cheque", _cheque_details(F.today())
    body = FamilyPaymentCreate(
        mode=mode,
        mode_details=details,
        parts=[FamilyPaymentPart(account_id=x.account, amount=a) for x, a in chosen],
    )
    out = case.call("office_staff", fees.issue_family_payment, body)
    assert out.amount == sum((a for _, a in chosen), ZERO)
    for (x, _), receipt in zip(chosen, out.receipts, strict=True):
        assert receipt.account_id == x.account
        _took(x, receipt)


def _cheque_details(day: dt.date) -> ModeDetailsIn:
    return ModeDetailsIn(
        cheque_number=f"{uuid.uuid4().int % 10**6:06d}",
        bank_name="Synthetic Bank",
        cheque_date=day,
    )


def _cheque(case: Case, n: int) -> None:
    """A cheque, sometimes dated ahead: it waits, is taken to the bank, and sometimes comes back
    with the bank's charge."""
    due = case.get().totals.collectable
    if due <= 0:
        return
    today = F.today()
    ahead = n % 3 == 0
    body = ReceiptCreate(
        account_id=case.account,
        amount=_money(n, due),
        mode="cheque",
        mode_details=_cheque_details(today + dt.timedelta(days=20 if ahead else 0)),
    )
    receipt = case.call("office_staff", fees.issue_receipt, body)
    _took(case, receipt)
    out = case.call(
        "office_staff",
        fees.mark_cheques_deposited,
        ChequeDepositIn(receipt_ids=[receipt.id], deposited_on=today),
    )
    assert (out.deposited, [x.code for x in out.skipped]) == (
        (0, ["post_dated"]) if ahead else (1, [])
    )
    if ahead or n % 2:
        return
    charge = _money(n, D("295"))
    asked = case.call(
        "accountant",
        fees.mark_cheque_returned,
        receipt.id,
        ChequeReturnIn(returned_on=today, reason=REASON, charge=charge),
    )
    case.approve(fees.approve_cancellation, asked.cancellation.id)
    case.expected += case.receipts.pop(receipt.id)
    case.cash -= receipt.amount
    case.expected += case.approve(fees.approve_adjustment, asked.charge_adjustment_id).amount


STEPS = {
    "receipt": _receipt,
    "receipt_split": _receipt_split,
    "concession": _concession,
    "late_concession": _late_concession,
    "adjustment": _adjustment,
    "write_off": _write_off,
    "waiver": _waiver,
    "late_fees": _late_fees,
    "plan_change": _plan_change,
    "refund": _refund,
    "cancel": _cancel,
    "family": _family,
    "cheque": _cheque,
    "link": _link,
    "pay_link": _pay_link,
    "sponsor": _sponsor,
    "sponsor_pays": _sponsor_pays,
}


# --- what must hold after every step --------------------------------------------------------------


def _page(case: Case) -> Any:
    with tenant_session(case.school.tenant_id) as s:
        return parent_pages.dues(s, case.account)


def _check(case: Case) -> None:
    school = case.school
    out = case.get()
    t = out.totals
    family = [x for x in out.lines if x.collectable and x.due > 0]
    per: dict[int, Decimal] = defaultdict(lambda: ZERO)
    for x in family:
        per[x.instalment_no] += x.due

    # The ledger is charges minus credits, on the account, the statement and each line.
    assert t.balance == case.expected
    assert t.balance == (
        t.charged - t.concessions + t.late_fees + t.adjustments - t.paid + t.refunded
    )
    assert t.paid - t.refunded == case.cash >= 0
    statement = case.call("accountant", fees.statement, case.account)
    assert statement.balance == t.balance == sum((e.amount for e in statement.entries), ZERO)
    assert sum((x.due + x.sponsored for x in out.lines), ZERO) == t.balance
    if not case.plan_lowered:
        assert all(x.due >= 0 and x.sponsored >= 0 for x in out.lines), "a credit on a line"

    # The parent page, the fee reminders and the Ask tool ask for what the counter collects.
    page = _page(case)
    assert {i.instalment_no: i.due for i in page.instalments} == dict(per)
    assert page.total_due == t.collectable == sum(per.values(), ZERO)
    assert page.sponsored_total == t.sponsored
    with tenant_session(school.tenant_id) as s:
        mine = fees.dues_for_student(s, case.student)
        summary = fees.account_summary(s, [case.student])[case.student]
        reminders = [d for d in fees.reminder_dues(s, F.today()) if d.account_id == case.account]
        tally = tally_feed.balances_as_of(s, F.today(), [case.student])
    assert mine is not None
    assert {i.instalment_no: i.due for i in mine.instalments} == dict(per)
    assert {d.instalment_no: d.amount for d in reminders} == dict(per)
    assert tally == {case.student: t.balance + (case.older.expected if case.older else ZERO)}
    asked = case.call("accountant", fees.ask_student_fees, case.student)
    assert sorted(i.due for i in asked.instalments) == sorted(per.values())
    assert (asked.balance, asked.overdue) == (t.balance, t.overdue)
    assert (summary.balance, summary.overdue) == (t.balance, t.overdue)
    assert asked.last_payment_on == (F.today() if case.receipts else None)

    # The dues list and the reminders chosen on it.
    rows = case.call("accountant", fees.dues_list, section_id=None, class_id=None).rows
    row = next((r for r in rows if r.account_id == case.account), None)
    assert (row.overdue if row else ZERO) == t.overdue
    if row is not None:
        assert (row.balance, row.sponsored) == (t.balance, t.sponsored)
    chosen = case.call(
        "accountant",
        fees.reminder_accounts,
        account_ids=[case.account],
        section_id=None,
        class_id=None,
    )
    assert sum((a.overdue for a in chosen), ZERO) == t.overdue

    # Paying an open link is always possible: it never asks for more than is due on it.
    for link in _open_links(case):
        assert link.amount <= sum((per[n] for n in link.instalments), ZERO), "a stale link"

    # Nobody gets back more than they paid.
    for receipt_id, taken in case.receipts.items():
        shown = case.call("accountant", fees.get_receipt, receipt_id)
        assert (shown.status, shown.amount) == ("issued", taken)
        assert shown.refunded == case.refunded[receipt_id] <= taken


def _cells(page: str) -> list[list[str]]:
    """The table rows of a printed page as text."""
    rows = re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S)
    return [
        [re.sub(r"<[^>]+>", "", x) for x in re.findall(r"<td[^>]*>(.*?)</td>", r, re.S)]
        for r in rows
    ]


def _rupees(value: str) -> Decimal:
    return D(value.replace(",", ""))


def _receipts_found(case: Case, **kw: Any) -> list[Any]:
    filters: dict[str, Any] = {
        "receipt_date": None,
        "mode": None,
        "collected_by": None,
        "status": None,
        "account_id": None,
        "limit": 200,
        "cursor": None,
        **kw,
    }
    rows: list[Any] = case.call("accountant", fees.list_receipts, **filters).data
    return rows


def _check_papers(case: Case) -> None:
    """The receipts list, the printed statement and the due slip say what the screen says."""
    out = case.get()
    found = _receipts_found(case, account_id=case.account, status="issued")
    assert {r.id: (r.amount, r.refunded) for r in found} == {
        i: (a, case.refunded[i]) for i, a in case.receipts.items()
    }
    for r in found[:1]:
        for number in (r.receipt_number, r.receipt_number.rsplit("/", 1)[1]):
            assert [x.id for x in _receipts_found(case, number=number)] == [r.id]

    rows = _cells(case.call("accountant", fees.fee_statement_page, case.account))
    lines = [r for r in rows if len(r) >= 7]
    assert len(lines) == len(out.lines)
    for row, line in zip(lines, out.lines, strict=True):
        charged, conceded, paid, *back, left = (_rupees(x) for x in row[3:])
        assert left == line.due + line.sponsored
        assert charged - conceded - paid + sum(back, ZERO) == left, "a printed line adds up"
    total = next(r for r in rows if r and r[0] == "Total")
    charged, conceded, paid, *back, left = (_rupees(x) for x in total[1:])
    assert left == out.totals.balance
    assert charged - conceded - paid + sum(back, ZERO) == left

    assert case.older is not None
    old = case.older.get().totals
    assert old.balance == old.collectable == case.older.expected
    years = case.call("accountant", fees.student_years, case.student, split_amount=None)
    assert years.total_collectable == old.collectable + out.totals.collectable
    assert years.earlier_years_due == old.collectable
    asked = case.call("accountant", fees.ask_student_fees, case.student)
    assert asked.earlier_years_due == old.collectable
    until = F.today()
    now = sum((x.due for x in out.lines if x.collectable and x.due > 0 and x.due_on <= until), ZERO)
    slip = _cells(case.call("accountant", fees.due_slips_page, account_id=case.account))
    if now + old.collectable == 0:
        assert slip == []
    else:
        assert slip[-1] == ["Total to pay (₹)", group_indian(now + old.collectable)]
        assert sum((_rupees(r[2]) for r in slip[:-1]), ZERO) == now + old.collectable


def _check_school(school: Any) -> None:
    """Reports over every account of the school, and gap-free numbers."""
    cases: list[Case] = school.ids["money_cases"]
    balance = sum((c.expected for c in cases), ZERO)
    this_year = sum((c.cash for c in cases), ZERO)
    cash = this_year + sum((c.older.cash for c in cases if c.older), ZERO)
    report = F.call(school, "accountant", fees.dcb, None).totals
    assert report.balance == balance
    assert report.collected - report.refunded == this_year
    today = F.today()
    with tenant_session(school.tenant_id) as s:
        feed = fees.tally_feed_for(s, today, today, demand=False)
    assert sum((v.amount if v.kind == "receipt" else -v.amount for v in feed.cash), ZERO) == cash
    assert F.call(school, "accountant", fees.daily_report, today).net_total == cash
    register = F.call(school, "accountant", fees.collection_register, today, today)
    assert register.net_total == cash
    for totals in (register.by_head, register.by_mode, register.by_day):
        assert sum((x.net for x in totals), ZERO) == cash
    with tenant_session(school.tenant_id) as s:
        for sql in (
            "SELECT array_agg(receipt_no ORDER BY receipt_no) FROM fin.receipts",
            "SELECT array_agg(voucher_no ORDER BY voucher_no) FROM fin.refunds "
            "WHERE voucher_no IS NOT NULL",
        ):
            numbers: Any = s.execute(text(sql)).scalar_one() or []
            assert numbers == list(range(1, len(numbers) + 1)), "a gap in the series"


# --- the property ---------------------------------------------------------------------------------

RULES = [
    LateFeeRule(),
    LateFeeRule(kind="flat_per_instalment", amount=D("50.00"), grace_days=2),
    LateFeeRule(kind="per_day", amount=D("7.25"), grace_days=1, cap=D("30.00")),
]
steps = st.lists(
    st.tuples(st.sampled_from(sorted(STEPS)), st.integers(0, 10_000)), min_size=4, max_size=14
)


@settings(
    max_examples=EXAMPLES or 6,
    deadline=None,
    derandomize=EXAMPLES == 0,
    database=None,
    phases=(Phase.explicit, Phase.generate),  # no shrinking: an example costs a second
    report_multiple_bugs=False,
    suppress_health_check=list(HealthCheck),
)
@given(plan=st.integers(0, 10_000), rule=st.integers(0, 2), sequence=steps)
@example(
    plan=1234,
    rule=2,
    sequence=[
        ("late_fees", 0),
        ("link", 7),
        ("concession", 5001),
        ("pay_link", 0),
        ("plan_change", 10),
        ("refund", 4000),
        ("waiver", 5000),
        ("cancel", 0),
        ("sponsor", 5001),
        ("sponsor_pays", 4000),
        ("link", 1),
        ("sponsor", 0),
    ],
)
@example(
    plan=77,
    rule=1,
    sequence=[
        ("late_fees", 0),
        ("family", 4000),
        ("cheque", 3000),
        ("cheque", 5000),
        ("waiver", 9000),
        ("cheque", 4001),
        ("concession", 5000),
        ("family", 9001),
        ("refund", 2000),
        ("late_fees", 0),
        ("receipt", 5001),
    ],
)
def test_FR_FEE_284_every_view_of_an_accounts_money_agrees_after_any_sequence(
    money_school: Any, plan: int, rule: int, sequence: list[tuple[str, int]]
) -> None:
    case = _start(money_school, plan, RULES[rule])
    _check(case)
    for name, n in sequence:
        try:
            STEPS[name](case, n)
        except DomainError as exc:
            _expected_refusal(exc, name)
        _check(case)
        _check_papers(case)
    assert case.sibling is not None
    _check(case.sibling)
    _check_school(money_school)
