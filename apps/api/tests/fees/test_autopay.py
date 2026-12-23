"""UPI Autopay end to end (ADR-0064; FR-FEE-180..199): the switches, the office's parent link,
the guardian's Autopay page and the provider's hosted page, signed mandate webhooks (every
``token.*`` event, forged signatures), debit requests for exactly what an instalment owes (never
the late fee, never before the 24-hour notice), receipts in the same gap-free series (idempotent),
failures and retries, a debit that comes in after the counter took the money, office pause /
resume / cancel, the parent's stop, a disconnected account, and what the parent's receipt page
says. Synthetic data, the fake providers, no network.
"""

from __future__ import annotations

import importlib.util
import sys
import uuid
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app.authz.kv import InMemoryKV, set_kv_store
from app.core.errors import Conflict, Forbidden, ValidationFailed
from app.fees import autopay, payments_runtime
from app.fees import service as fees
from app.fees.autopay_schemas import (
    AutopayCancelIn,
    AutopayInviteIn,
    AutopayPlanIn,
    AutopaySettingsIn,
)
from app.fees.providers.autopay_fake import STATE, webhook_body
from app.fees.providers.base import ProviderError
from app.fees.schemas import FeePlanCreate, InstalmentIn, LateFeeRule, PlanLineIn
from app.public import service as public

pytestmark = pytest.mark.db

TESTS = Path(__file__).resolve().parents[1]
F: Any = sys.modules["sos_test_fees_support"]
P: Any = sys.modules["sos_test_fees_online_support"]
W: Any = F.W
D = Decimal


def _load(name: str, path: Path) -> ModuleType:
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


_load("sos_test_public_support", TESTS / "public" / "support.py")
A = _load("sos_test_fees_autopay_support", Path(__file__).with_name("autopay_support.py"))
CURRENT = A.CURRENT


@pytest.fixture(scope="module")
def ap_school(world: Any, admin_engine: Engine) -> Any:
    return A.make_school(admin_engine)


@pytest.fixture(autouse=True)
def _public_origin() -> Iterator[None]:
    before = {
        "razorpay_manual_keys_allowed": True,
        "webhook_base_url": "https://app.example.test",
    }
    payments_runtime.patch_for_tests({**before, "public_base_url": A.PUBLIC_BASE})
    yield
    payments_runtime.patch_for_tests(before)


@pytest.fixture
def client(app_engine: Engine, platform_engine: Engine) -> Iterator[TestClient]:
    """The real app with real authentication: public routes take the BFF service token."""
    set_kv_store(InMemoryKV())
    from app.main import create_app

    with TestClient(create_app()) as c:
        yield c
    set_kv_store(None)


@pytest.fixture(scope="module")
def conn(ap_school: Any) -> Any:
    out = P.connect(ap_school)
    A.switch_on(ap_school)
    return out


def _audits(admin: Engine, tenant_id: uuid.UUID, action: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = W.audit_events(admin, tenant_id, action)
    return events


# --- switches (FR-FEE-180, FR-FEE-181) ------------------------------------------------------------


def test_FR_FEE_180_switch_is_off_by_default_and_needs_a_connection(
    world: Any, admin_engine: Engine
) -> None:
    school = A.make_school(admin_engine)
    out = F.call(school, "office_staff", fees.get_autopay_settings)
    assert out.enabled is False
    assert out.version == 0
    assert out.limit == D("15000.00")
    assert out.min_notice_hours == 24
    assert [p.monthly for p in out.plans] == [True]
    assert out.plans[0].largest_instalment == D("3500.00")  # transport is invoiced in Tally
    with pytest.raises(Conflict) as exc:
        F.call(
            school,
            "accountant",
            fees.put_autopay_settings,
            AutopaySettingsIn(enabled=True),
            expected_version=None,
        )
    assert exc.value.code == "payments_not_connected"
    with pytest.raises(Forbidden):
        F.call(
            school,
            "office_staff",
            fees.put_autopay_settings,
            AutopaySettingsIn(enabled=False),
            expected_version=None,
        )
    P.connect(school)
    on = F.call(
        school,
        "accountant",
        fees.put_autopay_settings,
        AutopaySettingsIn(enabled=True),
        expected_version=None,
    )
    assert on.enabled is True
    assert on.version == 1
    assert _audits(admin_engine, school.tenant_id, "fee.autopay.settings_updated")


def test_FR_FEE_181_only_active_monthly_plans(world: Any, admin_engine: Engine) -> None:
    school = A.make_school(admin_engine)
    heads = school.ids["heads"]
    first, second = F.due_dates()
    termly = F.call(
        school,
        "accountant",
        fees.create_plan,
        FeePlanCreate(
            academic_year_id=school.ids["year"],
            class_id=school.ids["class_x"],
            name="Class X termly",
            lines=[PlanLineIn(head_id=heads["TUI"], annual_amount=D("6000.00"))],
            instalments=[
                InstalmentIn(
                    instalment_no=1, label="Term 1", due_on=first, amounts={heads["TUI"]: D("3000")}
                ),
                InstalmentIn(
                    instalment_no=2,
                    label="Term 2",
                    due_on=second,
                    amounts={heads["TUI"]: D("3000")},
                ),
            ],
            late_fee_rule=LateFeeRule(),
        ),
    )
    with pytest.raises(Conflict) as draft:
        F.call(school, "accountant", fees.set_autopay_plan, termly.id, AutopayPlanIn(enabled=True))
    assert draft.value.code == "autopay_plan_not_active"
    termly = F.call(
        school, "accountant", fees.activate_plan, termly.id, expected_version=termly.version
    )
    with pytest.raises(Conflict) as gap:
        F.call(school, "accountant", fees.set_autopay_plan, termly.id, AutopayPlanIn(enabled=True))
    assert gap.value.code == "autopay_plan_not_monthly"
    out = F.call(
        school,
        "accountant",
        fees.set_autopay_plan,
        school.ids["autopay_plan"],
        AutopayPlanIn(enabled=True),
    )
    assert out.enabled is True
    off = F.call(
        school,
        "accountant",
        fees.set_autopay_plan,
        school.ids["autopay_plan"],
        AutopayPlanIn(enabled=False),
    )
    assert off.enabled is False
    assert _audits(admin_engine, school.tenant_id, "fee.autopay.plan_disabled")


def test_FR_FEE_181_monthly_rule() -> None:
    import datetime as dt

    d = dt.date(2026, 6, 10)
    assert autopay.is_monthly([d, d + dt.timedelta(days=30), d + dt.timedelta(days=61)])
    assert not autopay.is_monthly([d])
    assert not autopay.is_monthly([d, d + dt.timedelta(days=60)])
    assert not autopay.is_monthly([d, d + dt.timedelta(days=7)])


# --- the office's link and the parent's page (FR-FEE-182..184) ------------------------------------


def test_FR_FEE_182_invite_needs_autopay_on_and_a_linked_guardian(
    ap_school: Any, conn: Any, admin_engine: Engine, client: TestClient
) -> None:
    _, account, guardian = A.account_with_guardian(ap_school)
    with pytest.raises(ValidationFailed):
        F.call(
            ap_school,
            "office_staff",
            fees.invite_autopay,
            account,
            AutopayInviteIn(guardian_id=uuid.uuid4()),
        )
    out = F.call(
        ap_school,
        "office_staff",
        fees.invite_autopay,
        account,
        AutopayInviteIn(guardian_id=guardian),
    )
    assert out.url.startswith(A.PUBLIC_BASE + "/p/")
    key = out.url.rsplit("/", 1)[1]
    events = _audits(admin_engine, ap_school.tenant_id, "fee.autopay.link_issued")
    assert events
    assert key not in str(events[-1]["summary"])
    # The link opens the Autopay page: first name, the limit and the upcoming instalments.
    page = A.public_call(client, "GET", CURRENT, key)
    assert page.status_code == 200, page.text
    body = page.json()
    assert body["kind"] == "parent_autopay"
    box = body["autopay"]
    assert box["status"] == "none"
    assert box["limit"] == "15000.00"
    assert box["notice_hours"] == 24
    assert box["can_start"] is True
    assert box["can_stop"] is False
    assert [i["amount"] for i in box["upcoming"]] == ["3500.00", "3500.00", "3500.00"]
    keys = set(body) | set(box) | {k for i in box["upcoming"] for k in i}
    assert not keys & {"guardian_id", "student_id", "account_id", "vpa", "phone", "email"}


def test_FR_FEE_183_parent_starts_on_the_hosted_page_once(
    ap_school: Any, conn: Any, admin_engine: Engine, client: TestClient, api: Any
) -> None:
    _, account, guardian = A.account_with_guardian(ap_school)
    key = A.parent_link(ap_school, account, guardian)
    first = A.start(client, key)
    assert first["redirect_url"].startswith("https://rzp.example.test/")
    assert first["reused"] is False
    again = A.start(client, key)
    assert again == {"redirect_url": first["redirect_url"], "reused": True}
    row = A.mandate_row(admin_engine, account)
    assert row["status"] == "created"
    assert row["max_amount"] == D("15000.00")
    assert row["guardian_id"] == guardian
    request = STATE.requests[row["provider_link_id"]]
    # ADR-0064 decision 4: a pseudonymous customer, nothing about the child or the guardian.
    assert request.customer_label == f"Fee account {row['mandate_code']}"
    assert "Synthetica Fee Student" not in request.description
    assert "Synthetic Autopay Parent" not in request.description
    assert request.max_amount == D("15000.00")
    assert request.registration_amount == D("0.00")
    assert _audits(admin_engine, ap_school.tenant_id, "fee.autopay.mandate_started")
    # The payer approves in the UPI app; the signed webhook makes it active (re-fetched).
    m = A.authorize(ap_school, api, conn, admin_engine, account)
    row = A.mandate_row(admin_engine, account)
    assert row["status"] == "active"
    assert row["provider_token_id"] == m.token_id
    # A second start while active is refused; the page now offers Stop only.
    res = A.public_call(client, "POST", CURRENT + "/autopay", key)
    assert res.status_code == 409
    assert res.json()["code"] == "autopay_mandate_exists"
    box = A.public_call(client, "GET", CURRENT, key).json()["autopay"]
    assert (box["status"], box["can_start"], box["can_stop"]) == ("active", False, True)


def test_FR_FEE_185_forged_token_webhooks_change_nothing(
    ap_school: Any, conn: Any, admin_engine: Engine, client: TestClient, api: Any
) -> None:
    _, account, _ = A.active_mandate(ap_school, api, conn, admin_engine, client)
    m = STATE.cancel_by_payer(A.mandate_row(admin_engine, account)["provider_link_id"])
    body = webhook_body("token.cancelled", mandate=m)
    assert P.deliver(api, conn, body, secret="not-the-school-secret").status_code == 401
    assert P.deliver(api, conn, body, sig="0" * 64).status_code == 401
    assert P.deliver(api, conn, body, sig="").status_code == 401
    P.process(ap_school)
    assert A.mandate_row(admin_engine, account)["status"] == "active"
    # The webhook's own status is never trusted: a "confirmed" body for a cancelled token.
    STATE.resume(m.link_id)
    STATE.cancel_by_payer(m.link_id)
    A.deliver_token(ap_school, api, conn, "token.confirmed", STATE.authorize(m.link_id))
    assert A.mandate_row(admin_engine, account)["status"] == "active"


def test_FR_FEE_185_rejected_and_expired_registrations(
    ap_school: Any, conn: Any, admin_engine: Engine, client: TestClient, api: Any
) -> None:
    _, account, guardian = A.account_with_guardian(ap_school)
    A.start(client, A.parent_link(ap_school, account, guardian))
    link = A.mandate_row(admin_engine, account)["provider_link_id"]
    A.deliver_token(ap_school, api, conn, "token.rejected", STATE.reject(link))
    row = A.mandate_row(admin_engine, account)
    assert (row["status"], row["failure_code"]) == ("rejected", "authorisation_rejected")
    # A registration page nobody used: expired by the daily run after its page closed.
    _, other, other_guardian = A.account_with_guardian(ap_school)
    A.start(client, A.parent_link(ap_school, other, other_guardian))
    with admin_engine.begin() as c:
        c.execute(
            text(
                "UPDATE fin.autopay_mandates SET link_expires_at = now() - interval '1 minute' "
                "WHERE account_id = :a"
            ),
            {"a": other},
        )
    A.run(ap_school)
    assert A.mandate_row(admin_engine, other)["status"] == "expired"


def test_FR_FEE_185_payer_pause_resume_and_cancel_by_webhook(
    ap_school: Any, conn: Any, admin_engine: Engine, client: TestClient, api: Any
) -> None:
    _, account, _ = A.active_mandate(ap_school, api, conn, admin_engine, client)
    link = A.mandate_row(admin_engine, account)["provider_link_id"]
    A.deliver_token(ap_school, api, conn, "token.paused", STATE.pause(link))
    row = A.mandate_row(admin_engine, account)
    assert (row["status"], row["pause_source"]) == ("paused", "payer")
    # Only the parent resumes a mandate they paused.
    with pytest.raises(Conflict) as exc:
        F.call(ap_school, "accountant", fees.resume_autopay, row["id"], expected_version=None)
    assert exc.value.code == "autopay_paused_by_payer"
    # No debit is requested while paused.
    A.run(ap_school)
    assert A.debits(admin_engine, account) == []
    A.deliver_token(ap_school, api, conn, "token.confirmed", STATE.resume(link))
    assert A.mandate_row(admin_engine, account)["status"] == "active"
    A.run(ap_school)
    assert len(A.debits(admin_engine, account)) == 1
    A.deliver_token(ap_school, api, conn, "token.cancelled", STATE.cancel_by_payer(link))
    row = A.mandate_row(admin_engine, account)
    assert (row["status"], row["cancel_source"]) == ("cancelled", "payer")
    # Cancellation stops everything: the open debit is closed.
    [debit] = A.debits(admin_engine, account)
    assert (debit["status"], debit["failure_code"]) == ("cancelled", "mandate_cancelled")
    A.run(ap_school)
    assert len(A.debits(admin_engine, account)) == 1


# --- debits and receipts (FR-FEE-186..190) --------------------------------------------------------


def _receipt_numbers(admin: Engine, tenant_id: uuid.UUID) -> list[int]:
    rows = P.rows(
        admin,
        "SELECT receipt_no FROM fin.receipts WHERE tenant_id = :t ORDER BY receipt_no",
        t=tenant_id,
    )
    return [int(r["receipt_no"]) for r in rows]


def test_FR_FEE_186_to_188_exact_amount_after_notice_then_one_gap_free_receipt(
    ap_school: Any, conn: Any, admin_engine: Engine, client: TestClient, api: Any
) -> None:
    _, account, guardian = A.active_mandate(ap_school, api, conn, admin_engine, client)
    out = A.run(ap_school)
    assert out.get("requested", 0) >= 1
    [debit] = A.debits(admin_engine, account)
    # Exactly what instalment 1 still owes on its collectable heads (transport is not).
    assert (debit["instalment_no"], debit["amount"], debit["status"]) == (
        1,
        D("3500.00"),
        "notified",
    )
    assert debit["debit_after"] - debit["notified_at"] >= __import__("datetime").timedelta(hours=24)
    assert _audits(admin_engine, ap_school.tenant_id, "fee.autopay.debit_requested")
    # Idempotent: the next run requests nothing more for instalment 1 (2 and 3 are not due yet).
    A.run(ap_school)
    assert len(A.debits(admin_engine, account)) == 1
    # The bank never debits before the payer's 24-hour notice.
    with pytest.raises(ProviderError) as early:
        STATE.execute(debit["provider_order_id"])
    assert early.value.code == "debit_before_notice"
    before = _receipt_numbers(admin_engine, ap_school.tenant_id)
    done = A.bank(ap_school, api, conn, debit["provider_order_id"])
    [debit] = A.debits(admin_engine, account)
    assert debit["status"] == "paid"
    receipt = P.rows(
        admin_engine, "SELECT * FROM fin.receipts WHERE id = :i", i=debit["receipt_id"]
    )[0]
    assert receipt["amount"] == D("3500.00")
    assert receipt["mode"] == "razorpay"
    assert receipt["provider_payment_id"] == done.payment_id
    assert receipt["mode_details"]["via"] == "upi_autopay"
    assert receipt["collected_by"] is None
    after = _receipt_numbers(admin_engine, ap_school.tenant_id)
    assert after == [*before, (max(before) if before else 0) + 1]  # same gap-free series
    # A repeated webhook (new event id) never makes a second receipt.
    P.deliver(api, conn, webhook_body("payment.captured", debit=done))
    P.process(ap_school)
    assert P.receipts_for_payment(admin_engine, ap_school.tenant_id, done.payment_id) == 1
    # The parent's receipt page says "Paid by UPI Autopay".
    owner = ap_school.people["owner"]
    from app.core.db import tenant_session

    with tenant_session(ap_school.tenant_id, owner.user_id) as db:
        issued = public.issue_parent_link(
            db,
            kind="parent_receipt",
            target_id=debit["receipt_id"],
            guardian_id=guardian,
            created_by=owner.user_id,
        )
    page = A.public_call(client, "GET", CURRENT, issued.key or "")
    assert page.status_code == 200, page.text
    assert page.json()["receipt"]["mode"] == "upi_autopay"
    # The office sees it paid; the next debit is instalment 2, planned.
    detail = F.call(
        ap_school,
        "office_staff",
        fees.get_autopay_mandate,
        A.mandate_row(admin_engine, account)["id"],
    )
    assert detail.paid_debits == 1
    assert detail.next_debit is not None
    assert (detail.next_debit.instalment_no, detail.next_debit.status) == (2, "planned")
    assert detail.debits[0].receipt_number == receipt["receipt_number"]


def test_FR_FEE_189_concessions_lower_the_debit_and_late_fees_never_join() -> None:
    import datetime as dt
    from types import SimpleNamespace

    from app.fees.ledger import Bucket, Dues
    from app.fees.schemas import DueLine

    head = uuid.uuid4()
    due_on = dt.date(2026, 12, 1)

    def line(head_id: uuid.UUID | None, due: str, *, collectable: bool = True) -> Any:
        b = Bucket(1, head_id, charged=D(due))
        o = DueLine(
            instalment_no=1,
            label="Month 1",
            due_on=due_on,
            head_id=head_id,
            head_code="TUI" if head_id else None,
            head_name="Tuition" if head_id else None,
            collectable=collectable,
            charged=D(due),
            concession=D("0"),
            late_fee=D("0") if head_id else D(due),
            adjustment=D("0"),
            paid=D("0"),
            due=D(due),
            overdue=False,
        )
        return b, o

    dues = Dues(
        account=SimpleNamespace(),  # type: ignore[arg-type]
        plan=SimpleNamespace(),  # type: ignore[arg-type]
        lines=[
            line(head, "2750.00"),
            line(uuid.uuid4(), "900.00", collectable=False),
            line(None, "50.00"),
        ],
    )
    # 3,000 less a 250 concession; taxable transport and the 50 late fee never join.
    assert autopay.debit_amount(dues, 1, D("15000.00")) == D("2750.00")
    assert autopay.debit_amount(dues, 1, D("1000.00")) == D("1000.00")  # the mandate maximum
    big = Dues(account=SimpleNamespace(), plan=SimpleNamespace(), lines=[line(head, "20000.00")])  # type: ignore[arg-type]
    assert autopay.debit_amount(big, 1, D("15000.00")) == D("15000.00")  # the RBI limit


def test_FR_FEE_190_failures_retry_then_stop(
    ap_school: Any, conn: Any, admin_engine: Engine, client: TestClient, api: Any
) -> None:
    _, account, _ = A.active_mandate(ap_school, api, conn, admin_engine, client)
    A.run(ap_school)
    for attempt in (1, 2, 3):
        rows = A.debits(admin_engine, account)
        assert [r["attempt_no"] for r in rows] == list(range(1, attempt + 1))
        A.bank(ap_school, api, conn, rows[-1]["provider_order_id"], success=False)
        last = A.debits(admin_engine, account)[-1]
        assert (last["status"], last["failure_code"]) == ("failed", "debit_failed")
        if attempt < 3:
            assert last["next_attempt_on"] is not None
            A.run(ap_school)  # the retry date is in the future: nothing yet
            assert len(A.debits(admin_engine, account)) == attempt
            A.set_retry_today(admin_engine, last["id"])
            A.run(ap_school)
        else:
            assert last["next_attempt_on"] is None  # after the last attempt the office collects
    A.run(ap_school)
    assert len(A.debits(admin_engine, account)) == 3
    assert (
        P.scalar(admin_engine, "SELECT count(*) FROM fin.receipts WHERE account_id = :a", a=account)
        == 0
    )
    detail = F.call(
        ap_school,
        "accountant",
        fees.get_autopay_mandate,
        A.mandate_row(admin_engine, account)["id"],
    )
    assert (detail.failed_debits, detail.last_failure_code) == (3, "debit_failed")
    assert _audits(admin_engine, ap_school.tenant_id, "fee.autopay.debit_failed")


def test_FR_FEE_190_paid_at_the_counter_meanwhile_is_never_receipted_twice(
    ap_school: Any, conn: Any, admin_engine: Engine, client: TestClient, api: Any
) -> None:
    _, account, _ = A.active_mandate(ap_school, api, conn, admin_engine, client)
    A.run(ap_school)
    [debit] = A.debits(admin_engine, account)
    F.issue(ap_school, account, "3500.00")  # the parent paid instalment 1 at the counter
    done = A.bank(ap_school, api, conn, debit["provider_order_id"])
    [debit] = A.debits(admin_engine, account)
    assert (debit["status"], debit["failure_code"]) == ("exception", "dues_already_paid")
    assert P.receipts_for_payment(admin_engine, ap_school.tenant_id, done.payment_id) == 0
    items = P.items(admin_engine, ap_school.tenant_id, provider_payment_id=done.payment_id)
    assert [(i["kind"], i["reason_code"]) for i in items] == [
        ("paid_not_receipted", "dues_already_paid")
    ]


# --- office actions and the parent's stop (FR-FEE-191, FR-FEE-192) --------------------------------


def test_FR_FEE_192_office_pause_resume_cancel_are_audited(
    ap_school: Any, conn: Any, admin_engine: Engine, client: TestClient, api: Any
) -> None:
    _, account, _ = A.active_mandate(ap_school, api, conn, admin_engine, client)
    row = A.mandate_row(admin_engine, account)
    with pytest.raises(Forbidden):
        F.call(ap_school, "office_staff", fees.pause_autopay, row["id"], expected_version=None)
    paused = F.call(
        ap_school, "accountant", fees.pause_autopay, row["id"], expected_version=row["version"]
    )
    assert (paused.status, paused.pause_source) == ("paused", "school")
    A.run(ap_school)
    assert A.debits(admin_engine, account) == []  # paused by the school: nothing requested
    resumed = F.call(
        ap_school, "accountant", fees.resume_autopay, row["id"], expected_version=paused.version
    )
    assert resumed.status == "active"
    cancelled = F.call(
        ap_school,
        "accountant",
        fees.cancel_autopay,
        row["id"],
        AutopayCancelIn(reason="left_school"),
        expected_version=resumed.version,
    )
    assert (cancelled.status, cancelled.cancel_source, cancelled.cancel_reason) == (
        "cancelled",
        "school",
        "left_school",
    )
    assert STATE.mandates[row["provider_link_id"]].status == "cancelled"  # at the provider too
    for action in ("mandate_paused", "mandate_resumed", "mandate_cancelled"):
        assert _audits(admin_engine, ap_school.tenant_id, f"fee.autopay.{action}"), action
    with pytest.raises(Conflict):
        F.call(
            ap_school,
            "accountant",
            fees.cancel_autopay,
            row["id"],
            AutopayCancelIn(reason="other"),
            expected_version=None,
        )
    # The list shows it with its status; filters by status and by student.
    page = F.call(ap_school, "office_staff", fees.list_autopay_mandates, status=["cancelled"])
    assert row["id"] in {m.id for m in page.items}
    assert all(m.status == "cancelled" for m in page.items)


def test_FR_FEE_191_parent_stops_from_the_page(
    ap_school: Any, conn: Any, admin_engine: Engine, client: TestClient, api: Any
) -> None:
    _, account, guardian = A.active_mandate(ap_school, api, conn, admin_engine, client)
    key = A.parent_link(ap_school, account, guardian)
    res = A.public_call(client, "POST", CURRENT + "/autopay/stop", key)
    assert res.status_code == 200, res.text
    assert res.json() == {"status": "cancelled"}
    row = A.mandate_row(admin_engine, account)
    assert (row["status"], row["cancel_source"], row["cancel_reason"]) == (
        "cancelled",
        "payer",
        "parent_request",
    )
    assert STATE.mandates[row["provider_link_id"]].status == "cancelled"
    assert A.public_call(client, "POST", CURRENT + "/autopay/stop", key).status_code == 404
    # Another guardian's link to the same account cannot see or stop it (uniform 404).
    other_guardian = F.SW.add_guardian(ap_school, F.student(ap_school), full_name="Synthetic Other")
    stranger = A.parent_link(ap_school, account, other_guardian)
    assert A.public_call(client, "GET", CURRENT, stranger).status_code == 404


def test_FR_FEE_194_a_disconnected_account_cancels_live_mandates(
    world: Any, admin_engine: Engine, client: TestClient, api: Any
) -> None:
    school = A.make_school(admin_engine)
    connection = P.connect(school)
    A.switch_on(school)
    _, account, _ = A.active_mandate(school, api, connection, admin_engine, client)
    P.disconnect_if_connected(school)
    out = A.run(school)
    assert out.get("cancelled_disconnected") == 1
    row = A.mandate_row(admin_engine, account)
    assert (row["status"], row["cancel_source"], row["cancel_reason"]) == (
        "cancelled",
        "provider",
        "payments_disconnected",
    )


def test_FR_FEE_182_switch_off_hides_the_page_and_refuses_links(
    world: Any, admin_engine: Engine, client: TestClient
) -> None:
    school = A.make_school(admin_engine)
    P.connect(school)
    _, account, guardian = A.account_with_guardian(school)
    with pytest.raises(Conflict) as exc:
        F.call(
            school,
            "office_staff",
            fees.invite_autopay,
            account,
            AutopayInviteIn(guardian_id=guardian),
        )
    assert exc.value.code == "autopay_off"
    key = A.parent_link(school, account, guardian)
    assert A.public_call(client, "GET", CURRENT, key).status_code == 404
    assert A.public_call(client, "POST", CURRENT + "/autopay", key).status_code == 404


def test_FR_FEE_195_no_payer_detail_is_stored_or_logged(
    ap_school: Any, conn: Any, admin_engine: Engine, client: TestClient, api: Any
) -> None:
    """The token fixture carries a synthetic VPA and payer name: neither reaches the inbox
    payload, a mandate column or the audit summaries."""
    _, account, _ = A.active_mandate(ap_school, api, conn, admin_engine, client)
    row = A.mandate_row(admin_engine, account)
    assert "synthetic.payer" not in str(row)
    payloads = P.rows(
        admin_engine,
        "SELECT summary FROM audit.events WHERE tenant_id = :t AND action LIKE 'fee.autopay.%'",
        t=ap_school.tenant_id,
    )
    assert payloads
    assert "synthetic.payer" not in str(payloads)
    from app.core.db import tenant_session
    from app.fees import online
    from app.students import crypto as dek

    with tenant_session(ap_school.tenant_id) as s:
        events = s.execute(
            text(
                "SELECT id, payload_ciphertext FROM fin.provider_events WHERE event_type LIKE "
                "'token.%' ORDER BY received_at DESC LIMIT 3"
            )
        ).all()
        assert events
        for event in events:
            plain = dek.decrypt_value(
                s,
                bytes(event.payload_ciphertext),
                table=online.EVENTS_TABLE,
                column="payload_ciphertext",
                row_id=event.id,
            )
            assert "synthetic.payer" not in plain
            assert "Synthetic Payer" not in plain


def test_FR_DDA_216_nothing_is_planned_for_a_child_who_left_and_debits_resume_on_return(
    ap_school: Any, conn: Any, admin_engine: Engine, client: TestClient, api: Any
) -> None:
    """A child who left with an active mandate: the bank was still asked for next month's fee."""
    from app.core.db import tenant_session
    from app.students import service as students

    sid, account, _ = A.active_mandate(ap_school, api, conn, admin_engine, client)
    ctx = F.SW.admin_ctx(ap_school)
    with tenant_session(ap_school.tenant_id, ap_school.people["owner"].user_id) as db:
        version = students.get_profile(db, ctx, sid).version
        students.update_student_status(db, ctx, sid, "left", expected_version=version)
    A.run(ap_school)
    assert A.debits(admin_engine, account) == []  # instalment 1 falls due after they left
    assert A.mandate_row(admin_engine, account)["status"] == "active"  # nothing is cancelled
    shown = F.call(ap_school, "accountant", fees.account_autopay, account)
    assert shown.mandate is not None
    assert shown.mandate.next_debit is None  # and the screen plans none
    # The child comes back: the debit is requested again as before.
    with tenant_session(ap_school.tenant_id, ap_school.people["owner"].user_id) as db:
        version = students.get_profile(db, ctx, sid).version
        students.update_student_status(db, ctx, sid, "active", expected_version=version)
    A.run(ap_school)
    assert [d["instalment_no"] for d in A.debits(admin_engine, account)] == [1]


def test_FR_DDA_216_no_debit_is_asked_for_a_child_who_has_left(
    ap_school: Any, conn: Any, admin_engine: Engine, client: TestClient, api: Any
) -> None:
    """The child got a TC; the later instalments stay on the account until the office settles
    them. The parent's bank must not be asked to pay them by itself."""
    sid, account, _ = A.active_mandate(ap_school, api, conn, admin_engine, client)
    with admin_engine.begin() as db:
        db.execute(text("UPDATE sis.students SET status = 'left' WHERE id = :s"), {"s": sid})
    A.run(ap_school)
    assert A.debits(admin_engine, account) == []


def test_FR_DDA_503_a_link_refused_for_a_child_who_left_says_so(
    world: Any, admin_engine: Engine
) -> None:
    """With Autopay on for the school and the plan, the office was told to turn it on."""
    school = A.make_school(admin_engine)
    P.connect(school)
    sid, account, guardian = A.account_with_guardian(school)
    A.switch_on(school)
    with admin_engine.begin() as db:
        db.execute(text("UPDATE sis.students SET status = 'left' WHERE id = :s"), {"s": sid})
    with pytest.raises(Conflict) as exc:
        F.call(
            school,
            "office_staff",
            fees.invite_autopay,
            account,
            AutopayInviteIn(guardian_id=guardian),
        )
    assert exc.value.code == "autopay_off"
    assert "still at the school" in str(exc.value.detail)
