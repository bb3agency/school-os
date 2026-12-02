"""One lock order for everything that moves fee money (FR-FEE-010, FR-FEE-019, FR-PAY-006,
FR-FEE-282): the student account(s) in id order, then the day, then the account's payment links,
then the receipt counter and the audit chain.

Real PostgreSQL connections in threads. A payment is stopped while it waits for an account that a
counter receipt holds; closing the day must still go through at once, because a payment that
waits for an account does not hold the day yet. Before wave A2 a sponsor payment, a financing
settlement and a refund confirmed by the provider took the day first, so closing the day waited
for them, they waited for the counter, and the counter's own day lock queued behind the close:
a cycle that only PostgreSQL's deadlock check broke, after a second.
"""

from __future__ import annotations

import sys
import threading
import time
import uuid
from collections.abc import Callable
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.core.db import tenant_session
from app.fees import ledger, online, reports
from app.fees import service as fees
from app.fees.family_schemas import FamilyPaymentCreate, FamilyPaymentPart
from app.fees.financing_schemas import (
    FinancedPaymentIn,
    FinancingSettingsIn,
    ManualSettlementIn,
    PartnerIn,
)
from app.fees.providers.fake import STATE
from app.fees.schemas import (
    AllocationIn,
    CancellationRequest,
    DecisionIn,
    ModeDetailsIn,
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
D = Decimal
REASON = "Synthetic reason for the lock order"
WAIT = 20.0
Work = Callable[[Any, Any], Any]


class Job(threading.Thread):
    """One transaction on its own connection; keeps its backend pid, result and error."""

    def __init__(self, school: Any, person: str, work: Work, *, rollback: bool = False) -> None:
        super().__init__(daemon=True)
        self.school, self.person, self.work, self.undo = school, person, work, rollback
        self.pid: int | None = None
        self.out: Any = None
        self.error: BaseException | None = None

    def run(self) -> None:
        person = self.school.people[self.person]
        role = "accountant" if self.person == "accountant2" else self.person
        try:
            with tenant_session(self.school.tenant_id, person.user_id) as s:
                pid: Any = s.execute(text("SELECT pg_backend_pid()")).scalar_one()
                self.pid = int(pid)
                self.out = self.work(s, F.ctx(self.school, person, role))
                if self.undo:
                    s.rollback()
        except BaseException as exc:
            self.error = exc

    def done(self) -> Any:
        self.join(timeout=WAIT)
        assert not self.is_alive(), "the transaction hangs"
        if self.error is not None:
            raise self.error
        return self.out


def _wait_until_blocked(admin: Engine, job: Job) -> None:
    """Until PostgreSQL says ``job`` waits for another transaction's lock."""
    end = time.monotonic() + WAIT
    while time.monotonic() < end:
        assert job.is_alive(), f"finished without waiting: {job.error!r}"
        if job.pid is not None and F.scalar(
            admin, "SELECT cardinality(pg_blocking_pids(:p)) > 0", p=job.pid
        ):
            return
        time.sleep(0.02)
    raise AssertionError("never waited for a lock")


def _wait_until_someone_waits_for(admin: Engine, job: Job) -> None:
    end = time.monotonic() + WAIT
    while not F.scalar(
        admin,
        "SELECT count(*) FROM pg_stat_activity WHERE :p = ANY (pg_blocking_pids(pid))",
        p=job.pid,
    ):
        assert time.monotonic() < end, "nobody waited"
        time.sleep(0.02)


def _approved(school: Any, fn: Any, row_id: uuid.UUID, person: str = "accountant") -> Any:
    return F.call(
        school,
        "accountant",
        fn,
        row_id,
        DecisionIn(),
        expected_version=None,
        person=school.people[person],
    )


# --- the transactions that take the account and the day -------------------------------------------


def _sponsor_payment(school: Any, account: uuid.UUID) -> tuple[str, Work]:
    body = SponsorIn(name=f"Synthetic Trust {uuid.uuid4().hex[:8]}", sponsor_type="trust")
    sponsor = F.call(school, "accountant", fees.create_sponsor, body).id
    share = SponsorshipCreate(sponsor_id=sponsor, basis="percent", value=D("50"), reason=REASON)
    row = F.call(school, "office_admin", fees.request_sponsorship, account, share)
    _approved(school, fees.approve_sponsorship, row.id)
    pay = SponsorPaymentIn(
        sponsor_id=sponsor,
        amount=D("100.00"),
        mode="bank_transfer",
        mode_details=ModeDetailsIn(reference="NEFT" + uuid.uuid4().hex[:10]),
    )
    return "office_staff", lambda s, ctx: fees.record_sponsor_payment(s, ctx, pay)


def _family_payment(school: Any, account: uuid.UUID) -> tuple[str, Work]:
    with tenant_session(school.tenant_id) as s:
        kid: Any = s.execute(
            text("SELECT student_id FROM fin.student_fee_accounts WHERE id = :a"), {"a": account}
        ).scalar_one()
    sibling = F.student(school)
    guardian = F.SW.add_guardian(school, kid, full_name="Synthetica Lock Guardian")
    F.SW.add_guardian(school, sibling, guardian_id=guardian)
    pay = FamilyPaymentCreate(
        mode="cash",
        parts=[
            FamilyPaymentPart(account_id=a, amount=D("100.00"))
            for a in (account, F.account(school, sibling))
        ],
    )
    return "office_staff", lambda s, ctx: fees.issue_family_payment(s, ctx, pay)


def _settlement(school: Any, account: uuid.UUID) -> tuple[str, Work]:
    now = F.call(school, "accountant", fees.get_financing_settings)
    F.call(
        school,
        "accountant",
        fees.put_financing_settings,
        FinancingSettingsIn(enabled=True),
        expected_version=now.version if now.configured else None,
    )
    partners = F.call(school, "accountant", fees.list_financing_partners)
    partner = next((p.id for p in partners if p.partner_key == "jodo"), None)
    if partner is None:
        new = PartnerIn(partner_key="jodo", settlement_account_ref="Current account ending 0000")
        partner = F.call(school, "accountant", fees.create_financing_partner, new).id
    lines = [AllocationIn(instalment_no=2, head_id=F.ensure_setup(school).tui, amount=D("3000.00"))]
    financed = F.call(
        school,
        "office_staff",
        fees.create_financed_payment,
        account,
        FinancedPaymentIn(partner_id=partner, allocations=lines),
    )
    settled = ManualSettlementIn(
        settlement_date=F.today(),
        reference=f"LOCK{uuid.uuid4().hex[:10].upper()}",
        amount=D("3000.00"),
        deduction=D("0.00"),
    )
    return "accountant", lambda s, ctx: fees.settle_financed_payment(s, ctx, financed.id, settled)


def _cancellation(school: Any, account: uuid.UUID) -> tuple[str, Work]:
    receipt = F.issue(school, account, "100.00")
    ask = CancellationRequest(reason_code="duplicate_entry", reason=REASON)
    row = F.call(school, "office_staff", fees.request_cancellation, receipt.id, ask)
    return "accountant", lambda s, ctx: fees.approve_cancellation(
        s, ctx, row.id, DecisionIn(), expected_version=None
    )


def _refund(school: Any, account: uuid.UUID) -> tuple[str, Work]:
    receipt = F.issue(school, account, "100.00")
    ask = RefundCreate(amount=D("50.00"), mode="cash", reason=REASON)
    row = F.call(school, "accountant", fees.request_refund, receipt.id, ask)
    return "accountant2", lambda s, ctx: fees.approve_refund(
        s, ctx, row.id, DecisionIn(), expected_version=None
    )


PAYMENTS: dict[str, Callable[[Any, uuid.UUID], tuple[str, Work]]] = {
    "sponsor_payment": _sponsor_payment,
    "family_payment": _family_payment,
    "financing_settlement": _settlement,
    "cancellation": _cancellation,
    "refund": _refund,
}


def _close_day_goes_through(school: Any, admin: Engine, account: uuid.UUID, other: Job) -> None:
    """A counter receipt holds ``account``; ``other`` waits for it; the day is closed (and the
    close rolled back, so the shared school's day stays open); then all finish."""
    holds_account, go = threading.Event(), threading.Event()

    def counter(s: Any, ctx: Any) -> Any:
        ledger.load_account(s, account, lock=True)
        holds_account.set()
        assert go.wait(WAIT)
        body = ReceiptCreate(account_id=account, amount=D("10.00"), mode="cash")
        return fees.issue_receipt(s, ctx, body)

    first = Job(school, "office_staff", counter)
    closing = Job(
        school, "accountant", lambda s, ctx: reports.close_day(s, ctx, F.today()), rollback=True
    )
    first.start()
    try:
        assert holds_account.wait(WAIT)
        other.start()
        _wait_until_blocked(admin, other)
        closing.start()
        closing.join(timeout=4)
        waited = closing.is_alive()
    finally:
        go.set()
    receipt = first.done()
    other.done()
    closing.done()
    assert receipt.status == "issued"
    assert not waited, "closing the day waited for a payment that waits for an account"


@pytest.mark.parametrize("kind", list(PAYMENTS))
def test_FR_FEE_282_closing_the_day_never_waits_for_a_payment_waiting_for_an_account(
    school: Any, admin_engine: Engine, kind: str
) -> None:
    account = F.account(school)
    person, work = PAYMENTS[kind](school, account)
    _close_day_goes_through(school, admin_engine, account, Job(school, person, work))


def test_FR_FEE_282_online_refund_confirmation_takes_the_account_before_the_day(
    school: Any, api: Any, admin_engine: Engine
) -> None:
    conn = P.connect(school)
    account = F.account(school)
    payment, _ = P.pay(school, api, conn, P.link(school, account, [1]))
    receipt_id = P.scalar(
        admin_engine, "SELECT id FROM fin.receipts WHERE provider_payment_id = :p", p=payment.id
    )
    ask = RefundCreate(amount=D("50.00"), mode="original_method", reason=REASON)
    row = F.call(school, "accountant", fees.request_refund, uuid.UUID(str(receipt_id)), ask)
    _approved(school, fees.approve_refund, row.id, "accountant2")
    assert online.send_refund(school.tenant_id, row.id) == "processing"
    provider_id = P.scalar(
        admin_engine, "SELECT provider_refund_id FROM fin.refunds WHERE id = :i", i=row.id
    )
    STATE.settle_refund(provider_id)

    def confirm(s: Any, _ctx: Any) -> Any:
        return online.apply_refund(s, online._live(s), payment.id, provider_id)

    job = Job(school, "accountant", confirm)
    _close_day_goes_through(school, admin_engine, account, job)
    assert job.out == "voucher_written"


def test_FR_FEE_282_cancelling_a_payment_link_never_deadlocks_with_a_counter_receipt(
    school: Any, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The counter writes the receipt and its audit event, then closes the open links; cancelling
    a link locked the link first and wrote its audit event last: each waited for the other and
    PostgreSQL ended one of them with a deadlock error (a lost counter receipt)."""
    P.connect(school)
    account = F.account(school)
    intent = P.link(school, account, [1])
    has_link, go = threading.Event(), threading.Event()
    provider = type(online._provider())
    cancel = provider.cancel_link

    def slow_cancel(self: Any, creds: Any, link_id: str) -> Any:
        has_link.set()
        assert go.wait(WAIT)
        return cancel(self, creds, link_id)

    monkeypatch.setattr(provider, "cancel_link", slow_cancel)
    cancelling = Job(school, "office_staff", lambda s, ctx: online.cancel_intent(s, ctx, intent.id))
    body = ReceiptCreate(account_id=account, amount=D("100.00"), mode="cash")
    counter = Job(school, "office_staff", lambda s, ctx: fees.issue_receipt(s, ctx, body))
    cancelling.start()
    try:
        assert has_link.wait(WAIT)
        counter.start()
        _wait_until_blocked(admin_engine, counter)
    finally:
        go.set()
    assert cancelling.done().status == "cancelled"
    assert counter.done().status == "issued"


def test_FR_FEE_282_ending_a_sponsorship_never_deadlocks_with_its_payment(
    school: Any, admin_engine: Engine
) -> None:
    """Ending a sponsorship locks the sponsorship and then waits for the account; the sponsor's
    payment holds the account and then refers to the sponsorship (a foreign key)."""
    account = F.account(school)
    body = SponsorIn(name=f"Synthetic Trust {uuid.uuid4().hex[:8]}", sponsor_type="trust")
    sponsor = F.call(school, "accountant", fees.create_sponsor, body).id
    share = SponsorshipCreate(sponsor_id=sponsor, basis="percent", value=D("50"), reason=REASON)
    row = F.call(school, "office_admin", fees.request_sponsorship, account, share)
    _approved(school, fees.approve_sponsorship, row.id)
    pay = SponsorPaymentIn(
        sponsor_id=sponsor,
        amount=D("100.00"),
        mode="bank_transfer",
        mode_details=ModeDetailsIn(reference="NEFT" + uuid.uuid4().hex[:10]),
    )
    holds_account, go = threading.Event(), threading.Event()

    def paying(s: Any, ctx: Any) -> Any:
        ledger.load_account(s, account, lock=True)
        holds_account.set()
        assert go.wait(WAIT)
        return fees.record_sponsor_payment(s, ctx, pay)

    payment = Job(school, "office_staff", paying)
    ending = Job(
        school,
        "accountant",
        lambda s, ctx: fees.end_sponsorship(
            s, ctx, row.id, SponsorshipEndIn(reason=REASON), expected_version=None
        ),
    )
    payment.start()
    try:
        assert holds_account.wait(WAIT)
        ending.start()
        _wait_until_blocked(admin_engine, ending)
    finally:
        go.set()
    assert payment.done().amount == D("100.00")
    assert ending.done().status == "ended"


def test_FR_FEE_282_the_refund_poll_holds_one_refund_at_a_time(
    school: Any, api: Any, admin_engine: Engine
) -> None:
    """The poll wrote the first refund's voucher (number and audit chain locked) and then waited
    for the next refund's account, which a counter receipt held while it waited for the audit
    chain."""
    conn = P.connect(school)
    accounts = []
    for _ in range(2):
        account = F.account(school)
        accounts.append(account)
        payment, _remote = P.pay(school, api, conn, P.link(school, account, [1]))
        receipt_id = P.scalar(
            admin_engine, "SELECT id FROM fin.receipts WHERE provider_payment_id = :p", p=payment.id
        )
        ask = RefundCreate(amount=D("50.00"), mode="original_method", reason=REASON)
        row = F.call(school, "accountant", fees.request_refund, uuid.UUID(str(receipt_id)), ask)
        _approved(school, fees.approve_refund, row.id, "accountant2")
        assert online.send_refund(school.tenant_id, row.id) == "processing"
        STATE.settle_refund(
            P.scalar(
                admin_engine, "SELECT provider_refund_id FROM fin.refunds WHERE id=:i", i=row.id
            )
        )
    holds_account, go = threading.Event(), threading.Event()

    def counter(s: Any, ctx: Any) -> Any:
        ledger.load_account(s, accounts[1], lock=True)
        holds_account.set()
        assert go.wait(WAIT)
        body = ReceiptCreate(account_id=accounts[1], amount=D("10.00"), mode="cash")
        return fees.issue_receipt(s, ctx, body)

    first = Job(school, "office_staff", counter)
    polled: list[Any] = []

    def poll() -> None:
        try:
            polled.append(online.poll_refunds(school.tenant_id))
        except Exception as exc:
            polled.append(exc)

    polling = threading.Thread(target=poll, daemon=True)
    first.start()
    try:
        assert holds_account.wait(WAIT)
        polling.start()
        _wait_until_someone_waits_for(admin_engine, first)
    finally:
        go.set()
    assert first.done().status == "issued"
    polling.join(WAIT)
    assert polled
    assert isinstance(polled[0], int), polled[0]
    assert polled[0] >= 2


def test_FR_FEE_282_a_refund_the_provider_pays_at_once_never_holds_the_audit_chain(
    school: Any, api: Any, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sending a refund audits it; when the provider answers "processed" at once, the voucher
    needs the account, which a counter receipt may hold while it waits for the audit chain."""
    conn = P.connect(school)
    account = F.account(school)
    payment, _ = P.pay(school, api, conn, P.link(school, account, [1]))
    receipt_id = P.scalar(
        admin_engine, "SELECT id FROM fin.receipts WHERE provider_payment_id = :p", p=payment.id
    )
    ask = RefundCreate(amount=D("50.00"), mode="original_method", reason=REASON)
    row = F.call(school, "accountant", fees.request_refund, uuid.UUID(str(receipt_id)), ask)
    _approved(school, fees.approve_refund, row.id, "accountant2")
    provider = type(online._provider())
    create = provider.create_refund
    monkeypatch.setattr(
        provider,
        "create_refund",
        lambda self, *args, **kw: STATE.settle_refund(create(self, *args, **kw).id),
    )
    holds_account, go = threading.Event(), threading.Event()

    def counter(s: Any, ctx: Any) -> Any:
        ledger.load_account(s, account, lock=True)
        holds_account.set()
        assert go.wait(WAIT)
        body = ReceiptCreate(account_id=account, amount=D("10.00"), mode="cash")
        return fees.issue_receipt(s, ctx, body)

    first = Job(school, "office_staff", counter)
    sent: list[Any] = []

    def send() -> None:
        try:
            sent.append(online.send_refund(school.tenant_id, row.id))
        except Exception as exc:
            sent.append(exc)

    sending = threading.Thread(target=send, daemon=True)
    first.start()
    try:
        assert holds_account.wait(WAIT)
        sending.start()
        _wait_until_someone_waits_for(admin_engine, first)
    finally:
        go.set()
    assert first.done().status == "issued"
    sending.join(WAIT)
    assert sent == ["voucher_written"]
