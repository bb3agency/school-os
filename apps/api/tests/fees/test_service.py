"""Fee ledger and receipts through the real services (US-2101..US-2106, US-2110; FR-FEE-*)."""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.core.db import tenant_session
from app.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from app.fees import service as fees
from app.fees.money import financial_year
from app.fees.schemas import (
    AccountSearch,
    AdjustmentCreate,
    AllocationIn,
    CancellationRequest,
    ConcessionCreate,
    ConcessionTarget,
    DecisionIn,
    FeePlanCreate,
    FeePlanPatch,
    FeeSettingsIn,
    HeadCreate,
    HeadPatch,
    InstalmentIn,
    LateFeeRule,
    ModeDetailsIn,
    PlanApplyIn,
    PlanLineIn,
    ProposeAdjustmentsIn,
    RefundCreate,
    RejectIn,
)

pytestmark = pytest.mark.db

F: Any = __import__("sys").modules["sos_test_fees_support"]
D = Decimal


def _account(school: Any, account_id: uuid.UUID, role: str = "accountant") -> Any:
    return F.call(school, role, fees.get_account, account_id)


def _line(out: Any, inst: int, head: uuid.UUID | None) -> Any:
    return next(x for x in out.lines if x.instalment_no == inst and x.head_id == head)


# --- gate (FR-FEE-001) ---------------------------------------------------------------------------


def test_FR_FEE_001_fees_off_answer_module_hidden(school: Any, admin_engine: Engine) -> None:
    F.set_setting(admin_engine, school.tenant_id, enabled=False)
    try:
        with pytest.raises(NotFound) as err:
            F.call(school, "accountant", fees.list_heads)
        assert err.value.code == "module_hidden"
    finally:
        F.set_setting(admin_engine, school.tenant_id, enabled=True)
    F.set_flag(admin_engine, school.tenant_id, enabled=False)
    try:
        with pytest.raises(NotFound):
            F.call(school, "accountant", fees.list_heads)
    finally:
        F.set_flag(admin_engine, school.tenant_id, enabled=True)
    assert F.call(school, "accountant", fees.list_heads) is not None


def test_FR_FEE_001_alongside_mode_hides_fees_until_the_owner_turns_them_on(
    school: Any, admin_engine: Engine
) -> None:
    from app.tenancy import service as tenancy

    with admin_engine.begin() as c:
        c.execute(
            text(
                "UPDATE core.tenants SET settings = jsonb_set(settings, '{operating_mode}', "
                "'\"alongside\"') WHERE id = :t"
            ),
            {"t": school.tenant_id},
        )
    try:
        with tenant_session(school.tenant_id) as s:
            assert tenancy.module_enabled(s, "fees") is True  # fees_enabled is on
            assert "fees" not in tenancy.get_tenant(s).modules_hidden
            assert "tally" in tenancy.get_tenant(s).modules_hidden
        F.set_setting(admin_engine, school.tenant_id, enabled=False)
        with tenant_session(school.tenant_id) as s:
            assert tenancy.module_enabled(s, "fees") is False
            assert "fees" in tenancy.get_tenant(s).modules_hidden
    finally:
        F.set_setting(admin_engine, school.tenant_id, enabled=True)
        with admin_engine.begin() as c:
            c.execute(
                text(
                    "UPDATE core.tenants SET settings = jsonb_set(settings, '{operating_mode}', "
                    "'\"full\"') WHERE id = :t"
                ),
                {"t": school.tenant_id},
            )


# --- heads and plans (US-2101) -------------------------------------------------------------------


def test_US_2101_AC1_heads_and_plan(school: Any) -> None:
    setup = F.ensure_setup(school)
    plan = F.call(school, "accountant", fees.get_plan, setup.plan_id)
    assert plan.status == "active"
    assert plan.annual_total == D("9000.00")
    assert [i.total for i in plan.instalments] == [D("4500.00"), D("4500.00")]
    with pytest.raises(Conflict) as err:
        F.call(
            school,
            "accountant",
            fees.create_head,
            HeadCreate(code="tui", name="Again", kind="tuition"),
        )
    assert err.value.code == "head_code_taken"


def test_FR_FEE_003_instalments_must_add_up(school: Any) -> None:
    setup = F.ensure_setup(school)
    with pytest.raises(ValidationFailed) as err:
        F.call(
            school,
            "accountant",
            fees.create_plan,
            FeePlanCreate(
                academic_year_id=school.ids["year"],
                class_id=school.ids["class_x"],
                category_code="odd_sum",
                name="Wrong",
                lines=[PlanLineIn(head_id=setup.tui, annual_amount=D("1000.00"))],
                instalments=[
                    InstalmentIn(
                        instalment_no=1,
                        label="T1",
                        due_on=setup.second_due,
                        amounts={setup.tui: D("999.99")},
                    )
                ],
            ),
        )
    assert err.value.errors[0]["code"] == "instalments_do_not_add_up"


def test_FR_FEE_003_due_dates_inside_the_year(school: Any) -> None:
    setup = F.ensure_setup(school)
    with pytest.raises(ValidationFailed) as err:
        F.call(
            school,
            "accountant",
            fees.create_plan,
            FeePlanCreate(
                academic_year_id=school.ids["year"],
                class_id=school.ids["class_x"],
                category_code="late_date",
                name="Wrong",
                lines=[PlanLineIn(head_id=setup.tui, annual_amount=D("1000.00"))],
                instalments=[
                    InstalmentIn(
                        instalment_no=1,
                        label="T1",
                        due_on=F.W.YEAR_ENDS + dt.timedelta(days=1),
                        amounts={setup.tui: D("1000.00")},
                    )
                ],
            ),
        )
    assert err.value.errors[0]["code"] == "due_outside_year"


def test_FR_FEE_004_active_plan_is_frozen_new_version_proposes_adjustments(school: Any) -> None:
    setup = F.ensure_setup(school)
    plan_id, account_id = _late_plan(school, LateFeeRule(), "versioned")
    plan = F.call(school, "accountant", fees.get_plan, plan_id)
    with pytest.raises(Conflict) as err:
        F.call(
            school,
            "accountant",
            fees.update_plan,
            plan.id,
            FeePlanPatch(name="Edited"),
            expected_version=plan.version,
        )
    assert err.value.code == "plan_in_use"
    draft = F.call(school, "accountant", fees.new_version, plan.id)
    assert draft.status == "draft"
    assert draft.previous_plan_id == plan.id
    draft = F.call(
        school,
        "accountant",
        fees.update_plan,
        draft.id,
        FeePlanPatch(
            lines=[PlanLineIn(head_id=setup.tui, annual_amount=D("1100.00"))],
            instalments=[
                InstalmentIn(
                    instalment_no=1,
                    label="Term 1",
                    due_on=setup.first_due,
                    amounts={setup.tui: D("1100.00")},
                )
            ],
        ),
        expected_version=draft.version,
    )
    active = F.call(
        school, "accountant", fees.activate_plan, draft.id, expected_version=draft.version
    )
    assert active.status == "active"
    assert F.call(school, "accountant", fees.get_plan, plan.id).status == "superseded"
    diffs = F.call(school, "accountant", fees.plan_differences, active.id)
    mine = [d for d in diffs.items if d.account_id == account_id]
    assert [(d.instalment_no, d.difference) for d in mine] == [(1, D("100.00"))]
    before = _account(school, account_id).totals.charged
    out = F.call(
        school,
        "accountant",
        fees.propose_adjustments,
        active.id,
        ProposeAdjustmentsIn(reason="Tuition increased by the management"),
    )
    assert out.proposed == 1
    again = F.call(
        school,
        "accountant",
        fees.propose_adjustments,
        active.id,
        ProposeAdjustmentsIn(reason="Tuition increased by the management"),
    )
    assert again.proposed == 0
    # Charges are never rewritten; the adjustment waits for approval.
    acc = _account(school, account_id)
    assert acc.totals.charged == before
    assert acc.plan_id == active.id
    pending = F.call(school, "accountant", fees.list_adjustments, account_id)
    assert [a.status for a in pending if a.source_plan_id == active.id] == ["pending"]


def _tuition_version(school: Any, plan_id: uuid.UUID, amount: Decimal) -> Any:
    setup = F.ensure_setup(school)
    draft = F.call(school, "accountant", fees.new_version, plan_id)
    draft = F.call(
        school,
        "accountant",
        fees.update_plan,
        draft.id,
        FeePlanPatch(
            lines=[PlanLineIn(head_id=setup.tui, annual_amount=amount)],
            instalments=[
                InstalmentIn(
                    instalment_no=1,
                    label="Term 1",
                    due_on=setup.first_due,
                    amounts={setup.tui: amount},
                )
            ],
        ),
        expected_version=draft.version,
    )
    return F.call(
        school, "accountant", fees.activate_plan, draft.id, expected_version=draft.version
    )


def test_FR_FEE_004_YF_03_second_revision_counts_the_first_revisions_adjustment(
    school: Any,
) -> None:
    """YF-03: the differences of a new plan version are measured against what the account
    already owes for each line under the earlier versions: its charges AND the plan-change
    adjustments of an earlier version. Before, only charges counted, so a second revision
    (1000 -> 1100 -> 1300) proposed +300 on top of the approved +100 and the student owed 1400."""
    plan_id, account_id = _late_plan(school, LateFeeRule(), "revised_twice")
    v2 = _tuition_version(school, plan_id, D("1100.00"))
    F.call(
        school,
        "accountant",
        fees.propose_adjustments,
        v2.id,
        ProposeAdjustmentsIn(reason="Tuition increased by the management"),
    )
    first = next(
        a
        for a in F.call(school, "accountant", fees.list_adjustments, account_id)
        if a.source_plan_id == v2.id
    )
    F.call(
        school, "principal", fees.approve_adjustment, first.id, DecisionIn(), expected_version=None
    )
    v3 = _tuition_version(school, v2.id, D("1300.00"))
    diffs = F.call(school, "accountant", fees.plan_differences, v3.id)
    mine = [(d.instalment_no, d.difference) for d in diffs.items if d.account_id == account_id]
    assert mine == [(1, D("200.00"))]
    F.call(
        school,
        "accountant",
        fees.propose_adjustments,
        v3.id,
        ProposeAdjustmentsIn(reason="Tuition increased again by the management"),
    )
    second = next(
        a
        for a in F.call(school, "accountant", fees.list_adjustments, account_id)
        if a.source_plan_id == v3.id
    )
    F.call(
        school, "principal", fees.approve_adjustment, second.id, DecisionIn(), expected_version=None
    )
    setup = F.ensure_setup(school)
    assert _line(_account(school, account_id), 1, setup.tui).due == D("1300.00")


def test_FR_LIVE_010_a_plan_never_charges_a_student_marked_as_left(
    school: Any, admin_engine: Engine
) -> None:
    """The office marked a double entry as "Left school"; its enrolment was still running, and
    applying the plan charged the record a year's fees."""
    setup = F.ensure_setup(school)
    gone, here = F.student(school, "section_9c"), F.student(school, "section_9c")
    with admin_engine.begin() as conn:
        conn.execute(text("UPDATE sis.students SET status = 'left' WHERE id = :s"), {"s": gone})
    F.call(
        school,
        "accountant",
        fees.apply_plan,
        setup.plan_id,
        PlanApplyIn(section_ids=[school.ids["section_9c"]]),
    )
    with tenant_session(school.tenant_id) as s:
        charged = set(
            s.scalars(
                text(
                    "SELECT student_id FROM fin.student_fee_accounts WHERE student_id = ANY(:ids)"
                ),
                {"ids": [gone, here]},
            )
        )
    assert charged == {here}


def test_US_2101_AC2_AC3_apply_is_idempotent_and_skips_past_instalments(school: Any) -> None:
    setup = F.ensure_setup(school)
    sid = F.student(school, "section_9c")
    first = F.call(
        school,
        "accountant",
        fees.apply_plan,
        setup.plan_id,
        PlanApplyIn(section_ids=[school.ids["section_9c"]], dry_run=True),
    )
    assert first.dry_run
    assert first.accounts_created >= 1
    out = F.call(
        school,
        "accountant",
        fees.apply_plan,
        setup.plan_id,
        PlanApplyIn(section_ids=[school.ids["section_9c"]]),
    )
    assert out.accounts_created == first.accounts_created
    again = F.call(
        school,
        "accountant",
        fees.apply_plan,
        setup.plan_id,
        PlanApplyIn(section_ids=[school.ids["section_9c"]]),
    )
    assert again.accounts_created == 0
    assert again.charges_posted == 0
    with tenant_session(school.tenant_id) as s:
        acc_raw: object = s.execute(
            text("SELECT id FROM fin.student_fee_accounts WHERE student_id = :s"), {"s": sid}
        ).scalar_one()
    acc = uuid.UUID(str(acc_raw))
    out_acc = _account(school, acc)
    # Admitted today: only the instalment due after admission (AC3).
    assert {x.instalment_no for x in out_acc.lines} == {2}
    # Asking for past instalments adds instalment 1 once.
    F.call(
        school,
        "accountant",
        fees.apply_plan,
        setup.plan_id,
        PlanApplyIn(section_ids=[school.ids["section_9c"]], include_past_instalments=True),
    )
    assert {x.instalment_no for x in _account(school, acc).lines} == {1, 2}


# --- receipts (US-2102) ---------------------------------------------------------------------------


def test_US_2102_AC3_receipt_number_ledger_and_frozen_content(
    school: Any, admin_engine: Engine
) -> None:
    account_id = F.account(school)
    before = _account(school, account_id)
    assert before.totals.collectable == D("7000.00")  # BUS is taxable: never collected
    r = F.issue(school, account_id, "3500.00")
    assert r.receipt_number.startswith(f"RCT/{financial_year(F.today())}/")
    assert r.receipt_date == F.today()
    assert sum((x.amount for x in r.lines), D(0)) == D("3500.00")
    # Oldest due first: Term 1 tuition and exam.
    assert {(x.instalment_no, x.head_code) for x in r.lines} == {(1, "TUI"), (1, "EXM")}
    after = _account(school, account_id)
    assert after.totals.paid == D("3500.00")
    assert after.totals.balance == before.totals.balance - D("3500.00")
    sha = F.scalar(
        admin_engine, "SELECT encode(content_sha256, 'hex') FROM fin.receipts WHERE id = :i", i=r.id
    )
    content = F.scalar(admin_engine, "SELECT content FROM fin.receipts WHERE id = :i", i=r.id)
    from app.fees.receipts import content_digest

    assert content_digest(content).hex() == sha == r.content_sha256
    assert content["student"]["class_section"]
    assert content["mode"] == "cash"


def test_US_2102_AC5_no_advances(school: Any) -> None:
    account_id = F.account(school)
    with pytest.raises(Conflict) as err:
        F.issue(school, account_id, "7000.01")
    assert err.value.code == "amount_exceeds_due"


def test_FR_FEE_023_taxable_head_is_not_collectable(school: Any) -> None:
    setup = F.ensure_setup(school)
    account_id = F.account(school)
    with pytest.raises(Conflict) as err:
        F.issue(
            school,
            account_id,
            "100.00",
            allocations=[AllocationIn(instalment_no=1, head_id=setup.bus, amount=D("100.00"))],
        )
    assert err.value.code == "head_not_collectable"


def test_FR_FEE_010_given_allocation_must_add_up_and_stay_within_due(school: Any) -> None:
    setup = F.ensure_setup(school)
    account_id = F.account(school)
    with pytest.raises(ValidationFailed) as err:
        F.issue(
            school,
            account_id,
            "600.00",
            allocations=[AllocationIn(instalment_no=2, head_id=setup.exm, amount=D("500.00"))],
        )
    assert err.value.errors[0]["code"] == "allocations_do_not_add_up"
    with pytest.raises(ValidationFailed):
        F.issue(
            school,
            account_id,
            "600.00",
            allocations=[AllocationIn(instalment_no=2, head_id=setup.exm, amount=D("600.00"))],
        )
    r = F.issue(
        school,
        account_id,
        "500.00",
        allocations=[AllocationIn(instalment_no=2, head_id=setup.exm, amount=D("500.00"))],
    )
    assert [(x.instalment_no, x.head_code) for x in r.lines] == [(2, "EXM")]


def test_FR_FEE_010_modes_and_their_details(school: Any) -> None:
    account_id = F.account(school)
    cheque = F.issue(
        school,
        account_id,
        "100.00",
        mode="cheque",
        mode_details=ModeDetailsIn(
            cheque_number="123456", bank_name="Synthetic Bank", cheque_date=F.today()
        ),
    )
    assert cheque.mode_details["cheque_number"] == "123456"
    with pytest.raises(ValidationFailed):
        F.issue(
            school,
            account_id,
            "100.00",
            mode="cheque",
            mode_details=ModeDetailsIn(cheque_number="12", bank_name="B", cheque_date=F.today()),
        )
    bank = F.issue(
        school,
        account_id,
        "100.00",
        mode="bank_transfer",
        mode_details=ModeDetailsIn(reference="abcd12345678"),
    )
    assert bank.mode_details["reference"] == "ABCD12345678"
    with pytest.raises(ValidationFailed) as err:
        F.issue(school, account_id, "100.00", mode="upi_qr", utr="12345")
    assert err.value.errors[0]["code"] == "invalid_utr"


def test_US_2102_AC6_utr_on_one_issued_receipt_only(school: Any) -> None:
    account_id = F.account(school)
    utr = F.utr()
    first = F.issue(school, account_id, "100.00", mode="upi_qr", utr=utr)
    assert first.utr == utr
    with pytest.raises(Conflict) as err:
        F.issue(school, F.account(school), "100.00", mode="upi_qr", utr=utr)
    assert err.value.code == "utr_in_use"
    assert first.receipt_number in (err.value.detail or "")


def test_US_2102_AC6_full_aadhaar_in_a_typed_note_is_refused(school: Any) -> None:
    account_id = F.account(school)
    with pytest.raises(ValidationFailed) as err:
        F.issue(
            school,
            account_id,
            "100.00",
            mode="cheque",
            mode_details=ModeDetailsIn(
                cheque_number="654321", bank_name="Bank 499118665246", cheque_date=F.today()
            ),
        )
    assert err.value.errors[0]["code"] == "aadhaar_full_number_rejected"


def test_FR_FEE_024_scoped_holder_is_refused(school: Any) -> None:
    account_id = F.account(school)
    ctx = F.ctx(
        school,
        school.people["scoped_collector"],
        "office_staff",
        section_ids=frozenset({school.ids["section_9a"]}),
    )
    import dataclasses

    ctx = dataclasses.replace(
        ctx, scoped_permissions=frozenset({"fee.collect", "student.read_basic"})
    )
    with pytest.raises(Forbidden):
        F.call(school, "office_staff", fees.get_account, account_id, as_ctx=ctx)


# --- search, statement, receipts list ------------------------------------------------------------


def test_US_2102_AC1_counter_search_by_admission_number(school: Any) -> None:
    sid = F.student(school)
    account_id = F.account(school, sid)
    with tenant_session(school.tenant_id) as s:
        adm: object = s.execute(
            text("SELECT admission_no FROM sis.students WHERE id = :i"), {"i": sid}
        ).scalar_one()
    found = F.call(school, "office_staff", fees.search_accounts, AccountSearch(query=adm))
    assert [a.account_id for a in found][:1] == [account_id]


def test_FR_FEE_021_statement_has_running_balance(school: Any) -> None:
    account_id = F.account(school)
    F.issue(school, account_id, "250.00")
    st = F.call(school, "accountant", fees.statement, account_id)
    running = D(0)
    for e in st.entries:
        running += e.amount
        assert e.balance == running
    assert st.balance == _account(school, account_id).totals.balance
    assert any(e.entry_kind == "payment" and e.receipt_number for e in st.entries)


# --- cancellations (US-2105) ---------------------------------------------------------------------


def test_US_2105_cancellation_is_maker_checker_and_keeps_the_number(
    school: Any, admin_engine: Engine
) -> None:
    def week() -> tuple[int, int, D]:
        with tenant_session(school.tenant_id) as s:
            return fees.collected_between(s, F.today(), F.today())

    account_id = F.account(school)
    before = _account(school, account_id).totals.balance
    week_before = week()
    r = F.issue(school, account_id, "400.00", role="accountant")
    assert week()[:2] == (week_before[0] + 1, week_before[1])
    req = F.call(
        school,
        "accountant",
        fees.request_cancellation,
        r.id,
        CancellationRequest(reason_code="wrong_amount", reason="Typed the wrong amount"),
    )
    with pytest.raises(Forbidden) as err:
        F.call(
            school,
            "accountant",
            fees.approve_cancellation,
            req.id,
            DecisionIn(),
            expected_version=None,
        )
    assert err.value.code == "self_approval_forbidden"
    done = F.call(
        school, "principal", fees.approve_cancellation, req.id, DecisionIn(), expected_version=None
    )
    assert done.status == "approved"
    assert done.cancelled_on == F.today()
    # FR-WALK-007: the weekly brief counts the receipts its amount covers.
    assert week() == (week_before[0], week_before[1] + 1, week_before[2])
    got = F.call(school, "accountant", fees.get_receipt, r.id)
    assert got.status == "cancelled"
    assert got.receipt_number == r.receipt_number
    assert _account(school, account_id).totals.balance == before
    page = F.call(school, "accountant", fees.print_page, r.id)
    assert "CANCELLED on" in page
    with pytest.raises(Conflict):
        F.call(
            school,
            "accountant",
            fees.request_cancellation,
            r.id,
            CancellationRequest(reason_code="other", reason="Second time asking"),
        )


def test_US_2105_reject_and_withdraw(school: Any) -> None:
    account_id = F.account(school)
    r = F.issue(school, account_id, "100.00")
    req = F.call(
        school,
        "office_staff",
        fees.request_cancellation,
        r.id,
        CancellationRequest(reason_code="duplicate_entry", reason="Entered this twice"),
    )
    with pytest.raises(ValidationFailed):
        F.call(
            school,
            "accountant",
            fees.reject_cancellation,
            req.id,
            RejectIn(reason="short"),
            expected_version=None,
        )
    out = F.call(
        school,
        "accountant",
        fees.reject_cancellation,
        req.id,
        RejectIn(reason="The receipt is correct"),
        expected_version=None,
    )
    assert out.status == "rejected"
    again = F.call(
        school,
        "office_staff",
        fees.request_cancellation,
        r.id,
        CancellationRequest(reason_code="duplicate_entry", reason="Entered this twice"),
    )
    with pytest.raises(Forbidden) as err:
        F.call(school, "accountant", fees.withdraw_cancellation, again.id)
    assert err.value.code == "not_requester"
    gone = F.call(school, "office_staff", fees.withdraw_cancellation, again.id)
    assert gone.status == "withdrawn"


# --- concessions and adjustments (US-2103, US-2104) ----------------------------------------------


def test_US_2103_concession_needs_another_person(school: Any) -> None:
    setup = F.ensure_setup(school)
    account_id = F.account(school)
    req = F.call(
        school,
        "office_admin",
        fees.request_concession,
        account_id,
        ConcessionCreate(
            concession_type="sibling",
            basis="percent",
            value=D("10"),
            targets=[
                ConcessionTarget(instalment_no=1, head_id=setup.tui),
                ConcessionTarget(instalment_no=2, head_id=setup.tui),
            ],
            reason="Second child of the same family",
        ),
    )
    assert req.status == "pending"
    with pytest.raises(Forbidden):
        F.call(
            school,
            "office_admin",
            fees.approve_concession,
            req.id,
            DecisionIn(),
            expected_version=None,
        )
    before = _account(school, account_id).totals.balance
    out = F.call(
        school, "principal", fees.approve_concession, req.id, DecisionIn(), expected_version=None
    )
    assert out.status == "approved"
    acc = _account(school, account_id)
    assert acc.totals.balance == before - out.total_amount
    assert _line(acc, 1, setup.tui).concession == _line(acc, 2, setup.tui).concession > 0


def test_US_2103_AC2_self_approval_refused_for_a_holder_of_both(school: Any) -> None:
    setup = F.ensure_setup(school)
    account_id = F.account(school)
    req = F.call(
        school,
        "principal",
        fees.request_concession,
        account_id,
        ConcessionCreate(
            concession_type="merit",
            basis="amount",
            value=D("100.00"),
            targets=[ConcessionTarget(instalment_no=2, head_id=setup.exm)],
            reason="Merit scholarship for this term",
        ),
    )
    with pytest.raises(Forbidden) as err:
        F.call(
            school,
            "principal",
            fees.approve_concession,
            req.id,
            DecisionIn(),
            expected_version=None,
        )
    assert err.value.code == "self_approval_forbidden"
    out = F.call(
        school, "accountant", fees.approve_concession, req.id, DecisionIn(), expected_version=None
    )
    assert out.total_amount == D("100.00")


def test_US_2104_adjustment_and_late_fee_waiver_maker_checker(school: Any) -> None:
    setup = F.ensure_setup(school)
    account_id = F.account(school)
    adj = F.call(
        school,
        "accountant",
        fees.request_adjustment,
        account_id,
        AdjustmentCreate(
            instalment_no=1,
            head_id=setup.tui,
            amount=D("-50.00"),
            reason_code="correction",
            reason="Rounded off by the management",
        ),
    )
    with pytest.raises(Forbidden):
        F.call(
            school,
            "accountant",
            fees.approve_adjustment,
            adj.id,
            DecisionIn(),
            expected_version=None,
        )
    out = F.call(
        school,
        "accountant",
        fees.approve_adjustment,
        adj.id,
        DecisionIn(),
        expected_version=None,
        person=school.people["accountant2"],
    )
    assert out.status == "approved"
    assert _line(_account(school, account_id), 1, setup.tui).adjustment == D("-50.00")
    with pytest.raises(ValidationFailed):
        F.call(
            school,
            "accountant",
            fees.request_adjustment,
            account_id,
            AdjustmentCreate(
                instalment_no=1,
                head_id=None,
                amount=D("-10.00"),
                reason_code="late_fee_waiver",
                reason="No late fee was charged here",
            ),
        )


def test_FR_FEE_007_YF_04_manual_adjustment_stays_within_the_due_and_the_plan(
    school: Any,
) -> None:
    """YF-04 (lead decision 2026-11-09): a manual negative adjustment may not take a line below
    zero (409 ``adjustment_exceeds_due``, when asked and again when approved), and its head must
    be a head of the account's plan (422 ``invalid`` on ``head_id``). Credits after a plan lowers
    a fee go through plan-change adjustments."""
    setup = F.ensure_setup(school)
    account_id = F.account(school)
    due = _line(_account(school, account_id), 1, setup.tui).due

    def ask(amount: Decimal, head: uuid.UUID) -> Any:
        return F.call(
            school,
            "accountant",
            fees.request_adjustment,
            account_id,
            AdjustmentCreate(
                instalment_no=1,
                head_id=head,
                amount=amount,
                reason_code="correction",
                reason="Correction agreed with the management",
            ),
        )

    with pytest.raises(Conflict) as err:
        ask(-(due + D("0.01")), setup.tui)
    assert err.value.code == "adjustment_exceeds_due"
    other = F.call(
        school,
        "accountant",
        fees.create_head,
        HeadCreate(code="LIB", name="Library fee", kind="other", gst_exempt=True),
    )
    with pytest.raises(ValidationFailed) as bad:
        ask(D("100.00"), other.id)
    assert bad.value.errors[0]["field"] == "head_id"
    # Two requests that fit alone but not together: the second is refused at approval.
    first = ask(-due, setup.tui)
    second = ask(D("-1.00"), setup.tui)
    F.call(
        school,
        "accountant",
        fees.approve_adjustment,
        first.id,
        DecisionIn(),
        expected_version=None,
        person=school.people["accountant2"],
    )
    with pytest.raises(Conflict) as late:
        F.call(
            school,
            "accountant",
            fees.approve_adjustment,
            second.id,
            DecisionIn(),
            expected_version=None,
            person=school.people["accountant2"],
        )
    assert late.value.code == "adjustment_exceeds_due"
    assert _line(_account(school, account_id), 1, setup.tui).due == D("0.00")


# --- late fees (FR-FEE-009) ----------------------------------------------------------------------


def _late_plan(
    school: Any, rule: LateFeeRule, category: str, *, applied_days_ago: int = 60
) -> tuple[uuid.UUID, uuid.UUID]:
    setup = F.ensure_setup(school)
    plan = F.call(
        school,
        "accountant",
        fees.create_plan,
        FeePlanCreate(
            academic_year_id=school.ids["year"],
            class_id=school.ids["class_x"],
            category_code=category,
            name=f"Class X {category}",
            lines=[PlanLineIn(head_id=setup.tui, annual_amount=D("1000.00"))],
            instalments=[
                InstalmentIn(
                    instalment_no=1,
                    label="Term 1",
                    due_on=setup.first_due,
                    amounts={setup.tui: D("1000.00")},
                )
            ],
            late_fee_rule=rule,
        ),
    )
    plan = F.call(school, "accountant", fees.activate_plan, plan.id, expected_version=plan.version)
    sid = F.student(school, "section_10a")
    F.call(
        school,
        "accountant",
        fees.apply_plan,
        plan.id,
        PlanApplyIn(section_ids=[school.ids["section_10a"]], include_past_instalments=True),
    )
    with tenant_session(school.tenant_id) as s:
        acc_raw: object = s.execute(
            text("SELECT id FROM fin.student_fee_accounts WHERE student_id = :s"), {"s": sid}
        ).scalar_one()
    account_id = uuid.UUID(str(acc_raw))
    if applied_days_ago:
        F.applied_earlier(account_id, days=applied_days_ago)
    return plan.id, account_id


def _late_days(school: Any, account_id: uuid.UUID) -> list[Any]:
    statement = F.call(school, "accountant", fees.statement, account_id)
    return sorted(e.late_fee_for for e in statement.entries if e.entry_kind == "late_fee")


def _post_on(school: Any, day: dt.date) -> None:
    with tenant_session(school.tenant_id) as s:
        fees.post_late_fees(s, today=day)


def test_FR_WALK_005_no_late_fee_for_days_before_the_plan_was_applied(school: Any) -> None:
    """A school that starts in the middle of the year applies its plan when instalments are past
    due. The next night the job posted the late fee of every past day (or the whole flat fee):
    days on which no family could have paid. Only the days after it was applied count."""
    today = F.today()
    _, daily = _late_plan(
        school,
        LateFeeRule(kind="per_day", amount=D("10.00"), grace_days=0, cap=D("500.00")),
        "midyear_daily",
        applied_days_ago=0,
    )
    _, flat = _late_plan(
        school,
        LateFeeRule(kind="flat_per_instalment", amount=D("100.00"), grace_days=5),
        "midyear_flat",
        applied_days_ago=0,
    )
    _post(school)
    assert _late_days(school, daily) == []
    _post_on(school, today + dt.timedelta(days=2))
    assert _late_days(school, daily) == [
        today + dt.timedelta(days=1),
        today + dt.timedelta(days=2),
    ]
    # The flat fee belongs to the day the grace ended, which was before the plan was applied.
    assert all(x.head_id is not None for x in _account(school, flat).lines)


def test_FR_WALK_005_a_flat_late_fee_counts_when_the_grace_ends_after_applying(school: Any) -> None:
    first_due = F.ensure_setup(school).first_due
    grace = (F.today() - first_due).days + 1  # the last day without a late fee is tomorrow
    _, flat = _late_plan(
        school,
        LateFeeRule(kind="flat_per_instalment", amount=D("100.00"), grace_days=grace),
        "midyear_grace",
        applied_days_ago=0,
    )
    _post_on(school, F.today() + dt.timedelta(days=1))
    assert all(x.head_id is not None for x in _account(school, flat).lines)
    _post_on(school, F.today() + dt.timedelta(days=2))
    assert _line(_account(school, flat), 1, None).late_fee == D("100.00")


def test_FR_WALK_005_a_new_version_never_charges_days_before_it_reached_the_student(
    school: Any,
) -> None:
    """The plan had no late fee; its new version has one. The days before the account moved to
    the new version stay free, although the instalment was unpaid all the time."""
    plan_id, account_id = _late_plan(school, LateFeeRule(), "rule_added")
    _post(school)
    draft = F.call(school, "accountant", fees.new_version, plan_id)
    draft = F.call(
        school,
        "accountant",
        fees.update_plan,
        draft.id,
        FeePlanPatch(
            late_fee_rule=LateFeeRule(
                kind="per_day", amount=D("10.00"), grace_days=0, cap=D("500.00")
            )
        ),
        expected_version=draft.version,
    )
    active = F.call(
        school, "accountant", fees.activate_plan, draft.id, expected_version=draft.version
    )
    F.call(
        school,
        "accountant",
        fees.propose_adjustments,
        active.id,
        ProposeAdjustmentsIn(reason="Late fee rule of the trust"),
    )
    _post(school)
    assert _late_days(school, account_id) == []
    _post_on(school, F.today() + dt.timedelta(days=1))
    assert _late_days(school, account_id) == [F.today() + dt.timedelta(days=1)]


def test_FR_WALK_005_an_increase_after_the_due_date_is_late_only_from_the_next_day(
    school: Any,
) -> None:
    from app.fees.schemas import ReceiptCreate

    _, account_id = _late_plan(
        school,
        LateFeeRule(kind="per_day", amount=D("10.00"), grace_days=0, cap=D("500.00")),
        "increase_rule",
    )
    person = school.people["office_staff"]
    with tenant_session(school.tenant_id, person.user_id) as s:
        fees.issue_receipt(
            s,
            F.ctx(school, person, "office_staff"),
            ReceiptCreate(account_id=account_id, amount=D("1000.00"), mode="cash"),
        )
    extra = F.call(
        school,
        "accountant",
        fees.request_adjustment,
        account_id,
        AdjustmentCreate(
            instalment_no=1,
            head_id=F.ensure_setup(school).tui,
            amount=D("200.00"),
            reason_code="other",
            reason="Workbook charged later",
        ),
    )
    _approve_waiver(school, extra.id)
    _post(school)
    assert _late_days(school, account_id) == []
    _post_on(school, F.today() + dt.timedelta(days=1))
    assert _late_days(school, account_id) == [F.today() + dt.timedelta(days=1)]


def _post(school: Any) -> dict[str, int]:
    with tenant_session(school.tenant_id) as s:
        result: dict[str, int] = fees.post_late_fees(s)
    return result


def test_FR_FEE_009_flat_late_fee_posted_once(school: Any) -> None:
    _, account_id = _late_plan(
        school,
        LateFeeRule(kind="flat_per_instalment", amount=D("100.00"), grace_days=5),
        "flat_rule",
    )
    _post(school)
    _post(school)
    late = _line(_account(school, account_id), 1, None)
    assert late.late_fee == D("100.00")


def test_FR_FEE_009_YF_05_late_fee_waits_for_a_payment_in_flight(school: Any) -> None:
    """YF-05: the nightly job locks each account and recomputes its dues before posting. A
    payment committing while the job runs (another session holds the account) is seen, so no
    late fee lands on an instalment that was just paid. Before, the job read the dues without a
    lock and posted the late fee anyway."""
    import threading
    import time

    from app.fees.schemas import ReceiptCreate

    _, account_id = _late_plan(
        school,
        LateFeeRule(kind="flat_per_instalment", amount=D("100.00"), grace_days=5),
        "race_rule",
    )
    F.install()
    person = school.people["office_staff"]
    done: dict[str, Any] = {}

    def job() -> None:
        done["out"] = _post(school)

    worker = threading.Thread(target=job)
    with tenant_session(school.tenant_id, person.user_id) as s:
        fees.issue_receipt(
            s,
            F.ctx(school, person, "office_staff"),
            ReceiptCreate(account_id=account_id, amount=D("1000.00"), mode="cash"),
        )
        worker.start()
        time.sleep(2)
    worker.join(timeout=60)
    assert not worker.is_alive()
    tui = F.ensure_setup(school).tui
    assert _line(_account(school, account_id), 1, tui).due == D("0.00")
    late = [x for x in _account(school, account_id).lines if x.head_id is None]
    assert late == []


def _waiver(school: Any, account_id: uuid.UUID, amount: str) -> Any:
    return F.call(
        school,
        "accountant",
        fees.request_adjustment,
        account_id,
        AdjustmentCreate(
            instalment_no=1,
            head_id=None,
            amount=D(amount),
            reason_code="late_fee_waiver",
            reason="Parent was in hospital that month",
        ),
    )


def _approve_waiver(school: Any, row_id: uuid.UUID) -> Any:
    return F.call(
        school,
        "accountant",
        fees.approve_adjustment,
        row_id,
        DecisionIn(),
        expected_version=None,
        person=school.people["accountant2"],
    )


def test_FR_FEE_007_FR_FEE_009_waivers_never_exceed_the_late_fee(school: Any) -> None:
    _, account_id = _late_plan(
        school,
        LateFeeRule(kind="flat_per_instalment", amount=D("100.00"), grace_days=5),
        "waiver_rule",
    )
    _post(school)
    first = _waiver(school, account_id, "-60.00")
    second = _waiver(school, account_id, "-60.00")  # both fit the late fee while pending
    assert _approve_waiver(school, first.id).status == "approved"
    with pytest.raises(Conflict) as err:
        _approve_waiver(school, second.id)
    assert err.value.code == "above_late_fee"
    with pytest.raises(ValidationFailed):
        _waiver(school, account_id, "-50.00")  # only 40.00 is left to waive
    assert _approve_waiver(school, _waiver(school, account_id, "-40.00").id).status == "approved"
    late = _line(_account(school, account_id), 1, None)
    assert late.late_fee + late.adjustment == D("0.00")


def test_FR_FEE_007_YF_04_waiver_of_a_paid_late_fee_is_refused(school: Any) -> None:
    """A waiver may not take the late-fee line below zero either (YF-04): once the late fee is
    paid, the money goes back only with a refund (409 ``adjustment_exceeds_due``, when asked and
    again when approved)."""
    from app.fees.schemas import ReceiptCreate

    _, account_id = _late_plan(
        school,
        LateFeeRule(kind="flat_per_instalment", amount=D("100.00"), grace_days=5),
        "waiver_paid_rule",
    )
    _post(school)
    pending = _waiver(school, account_id, "-100.00")  # asked while the late fee is still due
    person = school.people["office_staff"]
    with tenant_session(school.tenant_id, person.user_id) as s:
        fees.issue_receipt(
            s,
            F.ctx(school, person, "office_staff"),
            ReceiptCreate(account_id=account_id, amount=D("1100.00"), mode="cash"),
        )
    assert _line(_account(school, account_id), 1, None).due == D("0.00")
    with pytest.raises(Conflict) as asked:
        _waiver(school, account_id, "-100.00")
    assert asked.value.code == "adjustment_exceeds_due"
    with pytest.raises(Conflict) as approved:
        _approve_waiver(school, pending.id)
    assert approved.value.code == "adjustment_exceeds_due"
    assert _line(_account(school, account_id), 1, None).due == D("0.00")


def test_FR_FEE_021_FR_PAY_006_parent_dues_match_what_the_link_collects(school: Any) -> None:
    """A credit on one line (a plan that lowered a fee after payment) is not netted against
    another line's due on the parent page: the page shows what the counter and the payment link
    collect (the positive dues), not a smaller figure the link would then exceed."""
    from app.fees.schemas import ReceiptCreate

    plan_id, account_id = _late_plan(
        school,
        LateFeeRule(kind="flat_per_instalment", amount=D("100.00"), grace_days=5),
        "parent_credit_rule",
    )
    _post(school)
    tui = F.ensure_setup(school).tui
    person = school.people["office_staff"]
    with tenant_session(school.tenant_id, person.user_id) as s:
        fees.issue_receipt(
            s,
            F.ctx(school, person, "office_staff"),
            ReceiptCreate(
                account_id=account_id,
                amount=D("1000.00"),
                mode="cash",
                allocations=[AllocationIn(instalment_no=1, head_id=tui, amount=D("1000.00"))],
            ),
        )
    lower = _tuition_version(school, plan_id, D("800.00"))
    F.call(
        school,
        "accountant",
        fees.propose_adjustments,
        lower.id,
        ProposeAdjustmentsIn(reason="Tuition lowered by the management"),
    )
    credit = next(
        a
        for a in F.call(school, "accountant", fees.list_adjustments, account_id)
        if a.source_plan_id == lower.id
    )
    F.call(
        school, "principal", fees.approve_adjustment, credit.id, DecisionIn(), expected_version=None
    )
    acc = _account(school, account_id)
    assert _line(acc, 1, tui).due == D("-200.00")
    assert acc.totals.collectable == D("100.00")  # the late fee
    with tenant_session(school.tenant_id) as s:
        parent = fees.parent_dues(s, account_id)
    assert parent is not None
    assert [(i.instalment_no, i.due, i.late_fee) for i in parent.instalments] == [
        (1, D("100.00"), D("100.00"))
    ]
    assert parent.total_due == acc.totals.collectable
    with tenant_session(school.tenant_id) as s:
        student = fees.dues_for_student(s, acc.student_id, academic_year_id=acc.academic_year_id)
    assert student is not None
    assert [(i.instalment_no, i.due) for i in student.instalments] == [(1, D("100.00"))]


def test_FR_FEE_008_percent_concession_above_100_is_refused(school: Any) -> None:
    setup = F.ensure_setup(school)
    with pytest.raises(ValidationFailed) as err:
        F.call(
            school,
            "office_admin",
            fees.request_concession,
            F.account(school),
            ConcessionCreate(
                concession_type="hardship",
                basis="percent",
                value=D("150"),
                targets=[ConcessionTarget(instalment_no=1, head_id=setup.tui)],
                reason="Family lost their income this year",
            ),
        )
    assert err.value.errors[0]["code"] == "above_100_percent"


def _exam_concession(school: Any, account_id: uuid.UUID, exm: uuid.UUID, value: str) -> Any:
    return F.call(
        school,
        "office_admin",
        fees.request_concession,
        account_id,
        ConcessionCreate(
            concession_type="merit",
            basis="amount",
            value=D(value),
            targets=[ConcessionTarget(instalment_no=2, head_id=exm)],
            reason="Merit scholarship for this term",
        ),
    )


def test_BL_04_FR_FEE_008_a_concession_may_not_take_a_due_below_zero(school: Any) -> None:
    """BL-04 (lead decision 2026-11-08): a concession above what is still due on a line is
    refused (422 ``concession_exceeds_due`` on ``value``), when asked and again when approved
    (a payment can land in between). Money already paid goes back only through a refund."""
    setup = F.ensure_setup(school)
    account_id = F.account(school)
    due = _line(_account(school, account_id), 2, setup.exm).due
    assert due > D("100.00")
    # Asked while the line is unpaid, then the line is paid before the approval.
    pending = _exam_concession(school, account_id, setup.exm, "100.00")
    F.issue(
        school,
        account_id,
        due,
        allocations=[AllocationIn(instalment_no=2, head_id=setup.exm, amount=due)],
    )
    with pytest.raises(ValidationFailed) as err:
        F.call(
            school,
            "principal",
            fees.approve_concession,
            pending.id,
            DecisionIn(),
            expected_version=None,
        )
    assert err.value.errors[0]["field"] == "value"
    assert err.value.errors[0]["code"] == "concession_exceeds_due"
    assert _line(_account(school, account_id), 2, setup.exm).due == D("0.00")
    # Asked on the paid line: refused at once.
    with pytest.raises(ValidationFailed) as err:
        _exam_concession(school, account_id, setup.exm, "100.00")
    assert err.value.errors[0]["code"] == "concession_exceeds_due"


def test_FR_FEE_009_per_day_late_fee_capped_never_compounding(school: Any) -> None:
    _, account_id = _late_plan(
        school,
        LateFeeRule(kind="per_day", amount=D("7.00"), grace_days=0, cap=D("50.00")),
        "day_rule",
    )
    _post(school)
    once = _line(_account(school, account_id), 1, None).late_fee
    _post(school)
    assert _line(_account(school, account_id), 1, None).late_fee == once == D("50.00")


def test_FR_FEE_283_late_fees_caught_up_are_dated_the_day_they_are_posted(
    school: Any, admin_engine: Engine
) -> None:
    """Nights that were missed are posted together, dated the run's day: a day that is closed, or
    whose fee demand is already in a Tally file, never gets a late fee afterwards. Before, the
    entries were dated the past days they are for."""
    from app.fees import tally_feed

    _, account_id = _late_plan(
        school,
        LateFeeRule(kind="per_day", amount=D("5.00"), grace_days=0, cap=D("500.00")),
        "catch_up_rule",
    )
    today = F.today()
    first = F.ensure_setup(school).first_due + dt.timedelta(days=1)
    past = (first, today - dt.timedelta(days=1))

    def demand() -> tuple[list[Any], D]:
        with tenant_session(school.tenant_id) as s:
            feed = tally_feed.tally_feed(s, *past, demand=True)
            owed = sum(tally_feed.balances_as_of(s, past[1]).values(), D("0"))
        return [(e.id, e.on, e.amount) for e in feed.demand], owed

    before = demand()
    _post(school)
    assert demand() == before
    entries = [
        e
        for e in F.call(school, "accountant", fees.statement, account_id).entries
        if e.entry_kind == "late_fee"
    ]
    assert len(entries) == (today - first).days + 1
    assert {e.entry_date for e in entries} == {today}
    assert sorted(e.late_fee_for for e in entries) == [
        first + dt.timedelta(days=n) for n in range(len(entries))
    ]

    # Today is closed before the job runs: nothing is added to it, the next run catches up.
    _, late = _late_plan(
        school,
        LateFeeRule(kind="per_day", amount=D("5.00"), grace_days=0, cap=D("500.00")),
        "closed_day_rule",
    )
    F.call(school, "accountant", fees.close_day, today)
    try:
        assert _post(school)["posted"] == 0
        with tenant_session(school.tenant_id) as s:
            fees.post_late_fees(s, today=today + dt.timedelta(days=1))
        posted = [
            e
            for e in F.call(school, "accountant", fees.statement, late).entries
            if e.entry_kind == "late_fee"
        ]
        assert {e.entry_date for e in posted} == {today + dt.timedelta(days=1)}
        assert len(posted) == len(entries) + 1
    finally:
        with admin_engine.begin() as c:
            c.execute(text("ALTER TABLE fin.day_closes DISABLE TRIGGER day_closes_append_only"))
            c.execute(
                text("DELETE FROM fin.day_closes WHERE tenant_id = :t"), {"t": school.tenant_id}
            )
            c.execute(text("ALTER TABLE fin.day_closes ENABLE TRIGGER day_closes_append_only"))


def test_FR_FEE_286_last_payment_is_the_newest_receipt_that_stands(school: Any) -> None:
    """A cancelled receipt (here: a cheque that bounced) is not a payment: the dues list, the TC
    note and the Ask tool said "last payment" on its date."""
    account_id = F.account(school)
    with tenant_session(school.tenant_id) as s:
        sid: Any = s.execute(
            text("SELECT student_id FROM fin.student_fee_accounts WHERE id = :a"), {"a": account_id}
        ).scalar_one()

    def last() -> set[Any]:
        rows = F.call(
            school, "accountant", fees.dues_list, section_id=None, class_id=None, arrears_only=False
        ).rows
        with tenant_session(school.tenant_id) as s:
            noted = fees.account_summary(s, [sid])[sid].last_payment_on
        return {
            next(r.last_payment_on for r in rows if r.account_id == account_id),
            F.call(school, "accountant", fees.ask_student_fees, sid).last_payment_on,
            noted,
        }

    assert last() == {None}
    receipt = F.issue(school, account_id, "100.00")
    assert last() == {F.today()}
    row = F.call(
        school,
        "office_staff",
        fees.request_cancellation,
        receipt.id,
        CancellationRequest(
            reason_code="cheque_dishonoured", reason="Synthetic cheque came back unpaid"
        ),
    )
    F.call(
        school, "accountant", fees.approve_cancellation, row.id, DecisionIn(), expected_version=None
    )
    assert last() == {None}


# --- refunds (US-2106) ---------------------------------------------------------------------------


def test_FR_FEE_013_YF_06_refund_mode_details_are_checked_like_the_counter(
    school: Any,
) -> None:
    """YF-06: the refund cheque number and bank reference follow the counter's patterns (422
    ``invalid_cheque_number``, ``invalid_reference``) and never carry a full Aadhaar number (422
    ``aadhaar_full_number_rejected``). Before, any text up to 40 characters was accepted and
    printed on the voucher."""
    from app.core.redaction import verhoeff_check_digit

    account_id = F.account(school)
    r = F.issue(school, account_id, "500.00")

    def ask(mode: str, details: ModeDetailsIn) -> Any:
        return F.call(
            school,
            "accountant",
            fees.request_refund,
            r.id,
            RefundCreate(
                amount=D("10.00"),
                mode=mode,
                mode_details=details,
                reason="Paid twice for the same term",
            ),
        )

    def code(mode: str, details: ModeDetailsIn) -> str:
        with pytest.raises(ValidationFailed) as err:
            ask(mode, details)
        return str(err.value.errors[0]["code"])

    assert code("cheque", ModeDetailsIn(cheque_number="12AB")) == "invalid_cheque_number"
    assert code("bank_transfer", ModeDetailsIn(reference="REF-1")) == "invalid_reference"
    aadhaar_like = "23456789012"
    aadhaar_like += verhoeff_check_digit(aadhaar_like)
    assert (
        code("bank_transfer", ModeDetailsIn(reference=aadhaar_like))
        == "aadhaar_full_number_rejected"
    )
    assert ask("cheque", ModeDetailsIn(cheque_number="004512")).status == "pending"


def test_US_2106_cash_refund_voucher_on_approval(school: Any) -> None:
    account_id = F.account(school)
    r = F.issue(school, account_id, "800.00")
    with pytest.raises(Conflict) as err:
        F.call(
            school,
            "accountant",
            fees.request_refund,
            r.id,
            RefundCreate(amount=D("800.01"), mode="cash", reason="Student left the school"),
        )
    assert err.value.code == "refund_exceeds_paid"
    req = F.call(
        school,
        "accountant",
        fees.request_refund,
        r.id,
        RefundCreate(amount=D("300.00"), mode="cash", reason="Student left the school"),
    )
    with pytest.raises(Forbidden):
        F.call(
            school, "accountant", fees.approve_refund, req.id, DecisionIn(), expected_version=None
        )
    out = F.call(
        school, "principal", fees.approve_refund, req.id, DecisionIn(), expected_version=None
    )
    assert out.status == "processed"
    assert out.voucher_number
    assert out.voucher_number.startswith(f"RFD/{financial_year(F.today())}/")
    got = F.call(school, "accountant", fees.get_receipt, r.id)
    assert got.refunded == D("300.00")
    with pytest.raises(Conflict) as err:
        F.call(
            school,
            "accountant",
            fees.request_cancellation,
            r.id,
            CancellationRequest(reason_code="other", reason="Cancel after a refund"),
        )
    assert err.value.code == "receipt_has_refunds"
    page = F.call(school, "accountant", fees.voucher_page, out.id)
    assert "REFUND VOUCHER" in page
    assert out.voucher_number in page
    assert r.receipt_number in page
    pending = F.call(
        school,
        "accountant",
        fees.request_refund,
        r.id,
        RefundCreate(amount=D("1.00"), mode="cash", reason="Second synthetic refund request"),
    )
    with pytest.raises(Conflict) as err:
        F.call(school, "accountant", fees.voucher_page, pending.id)
    assert err.value.code == "voucher_not_ready"


# --- reports, day close, dues (US-2110) ----------------------------------------------------------


def test_US_2110_daily_report_and_day_close(school: Any, admin_engine: Engine) -> None:
    account_id = F.account(school)
    r = F.issue(school, account_id, "123.00")
    report = F.call(school, "accountant", fees.daily_report, None)
    assert r.id in {x.id for x in report.receipts}
    assert report.cash_to_hand_over >= D("123.00")
    filename, csv_text = F.call(school, "accountant", fees.daily_csv, None)
    assert r.receipt_number in csv_text
    assert filename.endswith(".csv")
    # Close a day: later receipts dated that day are refused. Close today in a separate school
    # day by moving the clock is not possible here, so close and reopen is checked on today and
    # undone by the purge-free path: the test runs last-ish with its own account.
    closed = F.call(school, "accountant", fees.close_day, F.today())
    assert closed.closed is not None
    with pytest.raises(Conflict) as err:
        F.issue(school, account_id, "1.00")
    assert err.value.code == "day_closed"
    with pytest.raises(Conflict):
        F.call(school, "accountant", fees.close_day, F.today())
    # Reopen for the other tests (the day-close row is append-only for the app; removed as the
    # test superuser, never by the app).
    with admin_engine.begin() as c:
        c.execute(text("ALTER TABLE fin.day_closes DISABLE TRIGGER day_closes_append_only"))
        c.execute(text("DELETE FROM fin.day_closes WHERE tenant_id = :t"), {"t": school.tenant_id})
        c.execute(text("ALTER TABLE fin.day_closes ENABLE TRIGGER day_closes_append_only"))


def test_FR_FEE_020_dues_list_oldest_first(school: Any) -> None:
    account_id = F.account(school)
    dues = F.call(
        school, "accountant", fees.dues_list, section_id=school.ids["section_9a"], class_id=None
    )
    row = next(r for r in dues.rows if r.account_id == account_id)
    assert row.overdue > 0
    assert row.oldest_due_on is not None
    dates = [r.oldest_due_on for r in dues.rows]
    assert dates == sorted(dates)


def test_fee_settings_round_trip(school: Any) -> None:
    current = F.call(school, "accountant", fees.get_settings)
    out = F.call(
        school,
        "accountant",
        fees.put_settings,
        FeeSettingsIn(
            paper_size="A4", gst_note="Exempt", reminder_offsets=[0, -3], min_reminder_amount=D("0")
        ),
        expected_version=current.version,
    )
    assert out.paper_size == "A4"
    assert out.reminder_offsets == [-3, 0]
    F.call(
        school,
        "accountant",
        fees.put_settings,
        FeeSettingsIn(
            paper_size="A5",
            gst_note="Education services: exempt from GST",
            reminder_offsets=[-3, 0, 7],
            min_reminder_amount=D("0"),
        ),
        expected_version=out.version,
    )


def test_head_patch_needs_version(school: Any) -> None:
    setup = F.ensure_setup(school)
    heads = F.call(school, "accountant", fees.list_heads)
    tui = next(h for h in heads if h.id == setup.tui)
    out = F.call(
        school,
        "accountant",
        fees.update_head,
        tui.id,
        HeadPatch(sort_order=5),
        expected_version=tui.version,
    )
    assert out.sort_order == 5


# --- data contract for other modules -------------------------------------------------------------


def test_data_contract_account_summary_and_dues(school: Any) -> None:
    sid = F.student(school)
    F.account(school, sid)
    online = __import__("sys").modules["sos_test_fees_online_support"]
    online.disconnect_if_connected(school)
    with tenant_session(school.tenant_id) as s:
        summary = fees.account_summary(s, [sid])[sid]
        dues = fees.dues_for_student(s, sid)
        assert fees.payments_connected(s) is False
        with pytest.raises(Conflict) as err:
            fees.create_payment_intent(s, summary.account_id, [1], created_via="parent_page")
    assert err.value.code == "payments_not_connected"
    # R2-2D: once the school's Razorpay account is connected, the parent page gets a link.
    online.connect(school)
    with tenant_session(school.tenant_id) as s:
        intent_id = fees.create_payment_intent(
            s, summary.account_id, [1], created_via="parent_page"
        )
        link = fees.payment_link(s, intent_id)
    assert link is not None
    assert link.amount == D("3500.00")
    assert link.status == "created"
    assert link.short_url.startswith("https://")
    assert dues is not None
    assert dues.total_due == D("7000.00")
    assert summary.overdue == D("3500.00")


def test_FR_FEE_008_YF_02_concession_evidence_must_be_visible_to_the_requester(
    school: Any, admin_engine: Engine
) -> None:
    """YF-02 (BOLA on a body id): the evidence of a concession must be a usable document the
    requester can open. Before, any document id of the school was accepted (only the foreign
    key checked it), so a requester could attach, and learn the existence of, a document its
    ACL hides (e.g. a principal-only file)."""
    import importlib.util
    import sys
    from pathlib import Path

    from app.documents import service as documents

    name = "sos_test_documents_support"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "documents" / "support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    docs = sys.modules[name]
    setup = F.ensure_setup(school)
    account_id = F.account(school)
    hidden = docs.make_document(
        admin_engine,
        school.tenant_id,
        school.people["principal"].user_id,
        purpose="evidence",
        doc_type="certificate",
        sensitivity="C3",
        acl=[("role", "principal")],
    )
    assert not F.call(school, "accountant", lambda s, c: documents.is_visible(s, c, hidden))

    def ask(evidence: uuid.UUID) -> Any:
        return F.call(
            school,
            "accountant",
            fees.request_concession,
            account_id,
            ConcessionCreate(
                concession_type="hardship",
                basis="amount",
                value=D("100"),
                targets=[ConcessionTarget(instalment_no=1, head_id=setup.tui)],
                reason="Family hardship this term, letter attached",
                evidence_document_id=evidence,
            ),
        )

    with pytest.raises(ValidationFailed) as err:
        ask(hidden)
    assert err.value.errors[0]["field"] == "evidence_document_id"
    visible = docs.make_document(
        admin_engine,
        school.tenant_id,
        school.people["accountant"].user_id,
        purpose="evidence",
        doc_type="certificate",
        sensitivity="C3",
        acl=[("role", "accountant"), ("role", "principal")],
    )
    assert ask(visible).evidence_document_id == visible


def test_FR_DDA_115_no_money_goes_back_while_a_cancellation_is_waiting(school: Any) -> None:
    """A receipt whose cancellation is waiting (a returned cheque, a wrong entry) may show money
    the school never got. It could still be refunded: the money went out and the cancellation
    could then never be approved (409 ``receipt_has_refunds``), so the receipt stayed paid."""
    account_id = F.account(school)
    r = F.issue(school, account_id, "500.00")
    asked = F.call(
        school,
        "accountant",
        fees.request_cancellation,
        r.id,
        CancellationRequest(reason_code="wrong_student", reason="Entered for the wrong student"),
    )
    body = RefundCreate(amount=D("500.00"), mode="cash", reason="Parent asked for the money back")

    with pytest.raises(Conflict) as err:
        F.call(school, "accountant", fees.request_refund, r.id, body)
    assert err.value.code == "cancellation_pending"

    # Turned down: the receipt stands, so it can be refunded again.
    F.call(
        school,
        "principal",
        fees.reject_cancellation,
        asked.id,
        RejectIn(reason="The receipt is right"),
        expected_version=None,
    )
    assert F.call(school, "accountant", fees.request_refund, r.id, body).status == "pending"


def _with_exam_fee_added(school: Any, category: str) -> tuple[uuid.UUID, Any, Any]:
    """A Class X plan of tuition only, then a new version that adds the exam fee, proposed:
    (account, the new plan, the waiting adjustment)."""
    setup = F.ensure_setup(school)
    plan_id, account_id = _late_plan(school, LateFeeRule(), category)
    draft = F.call(school, "accountant", fees.new_version, plan_id)
    draft = F.call(
        school,
        "accountant",
        fees.update_plan,
        draft.id,
        FeePlanPatch(
            lines=[
                PlanLineIn(head_id=setup.tui, annual_amount=D("1000.00")),
                PlanLineIn(head_id=setup.exm, annual_amount=D("200.00")),
            ],
            instalments=[
                InstalmentIn(
                    instalment_no=1,
                    label="Term 1",
                    due_on=setup.first_due,
                    amounts={setup.tui: D("1000.00"), setup.exm: D("200.00")},
                )
            ],
        ),
        expected_version=draft.version,
    )
    v2 = F.call(school, "accountant", fees.activate_plan, draft.id, expected_version=draft.version)
    F.call(
        school,
        "accountant",
        fees.propose_adjustments,
        v2.id,
        ProposeAdjustmentsIn(reason="An exam fee was added to the plan"),
    )
    waiting = next(
        a
        for a in F.call(school, "accountant", fees.list_adjustments, account_id)
        if a.source_plan_id == v2.id
    )
    return account_id, v2, waiting


def _apply_again(school: Any, plan_id: uuid.UUID) -> None:
    F.call(
        school,
        "accountant",
        fees.apply_plan,
        plan_id,
        PlanApplyIn(section_ids=[school.ids["section_10a"]], include_past_instalments=True),
    )


def test_FR_DDA_213_a_fee_added_by_a_new_version_is_not_charged_again_on_reapply(
    school: Any,
) -> None:
    """A new version adds a fee head; the difference is proposed and approved; the accountant
    applies the new version again (for a child who joined since). The children who already got
    the fee as a plan-change adjustment must not be charged it a second time."""
    setup = F.ensure_setup(school)
    account_id, v2, waiting = _with_exam_fee_added(school, "head_added")
    _apply_again(school, v2.id)  # while the proposal waits
    F.call(
        school,
        "principal",
        fees.approve_adjustment,
        waiting.id,
        DecisionIn(),
        expected_version=None,
    )
    _apply_again(school, v2.id)  # and after it
    assert _line(_account(school, account_id), 1, setup.exm).due == D("200.00")
    assert _account(school, account_id).totals.balance == D("1200.00")


def test_FR_DDA_213_reapplying_does_not_post_a_refused_plan_change(school: Any) -> None:
    account_id, v2, waiting = _with_exam_fee_added(school, "head_refused")
    F.call(
        school,
        "principal",
        fees.reject_adjustment,
        waiting.id,
        RejectIn(reason="The management will not charge this family"),
        expected_version=None,
    )
    _apply_again(school, v2.id)
    assert _account(school, account_id).totals.balance == D("1000.00")


def test_FR_DDA_214_a_concession_counts_what_a_new_version_changed(school: Any) -> None:
    """The fee was raised by a new version (1000 -> 1200, approved). A full concession must
    take the whole 1200; before, it took 1000 and no second concession was possible."""
    setup = F.ensure_setup(school)
    plan_id, account_id = _late_plan(school, LateFeeRule(), "raised_then_free")
    v2 = _tuition_version(school, plan_id, D("1200.00"))
    F.call(
        school,
        "accountant",
        fees.propose_adjustments,
        v2.id,
        ProposeAdjustmentsIn(reason="Tuition increased by the management"),
    )
    raised = next(
        a
        for a in F.call(school, "accountant", fees.list_adjustments, account_id)
        if a.source_plan_id == v2.id
    )
    F.call(
        school, "principal", fees.approve_adjustment, raised.id, DecisionIn(), expected_version=None
    )
    asked = F.call(
        school,
        "accountant",
        fees.request_concession,
        account_id,
        ConcessionCreate(
            concession_type="rte",
            basis="percent",
            value=D("100"),
            targets=[ConcessionTarget(instalment_no=1, head_id=setup.tui)],
            reason=F.REASON,
        ),
    )
    done = F.call(
        school,
        "principal",
        fees.approve_concession,
        asked.id,
        DecisionIn(),
        expected_version=None,
    )
    assert done.total_amount == D("1200.00")
    assert _account(school, account_id).totals.balance == D("0.00")


def test_FR_DDA_214_a_fee_added_by_a_new_version_can_be_conceded(school: Any) -> None:
    setup = F.ensure_setup(school)
    account_id, _, waiting = _with_exam_fee_added(school, "added_then_free")
    F.call(
        school,
        "principal",
        fees.approve_adjustment,
        waiting.id,
        DecisionIn(),
        expected_version=None,
    )
    asked = F.call(
        school,
        "accountant",
        fees.request_concession,
        account_id,
        ConcessionCreate(
            concession_type="rte",
            basis="percent",
            value=D("100"),
            targets=[ConcessionTarget(instalment_no=1, head_id=setup.exm)],
            reason=F.REASON,
        ),
    )
    done = F.call(
        school,
        "principal",
        fees.approve_concession,
        asked.id,
        DecisionIn(),
        expected_version=None,
    )
    assert done.total_amount == D("200.00")
    assert _line(_account(school, account_id), 1, setup.exm).due == D("0.00")


def test_FR_DDA_215_lowering_a_fee_never_gives_back_what_was_conceded(school: Any) -> None:
    """A child whose whole tuition is conceded owes nothing. When the fee is then lowered, the
    difference must not turn into a credit of money nobody paid."""
    setup = F.ensure_setup(school)
    plan_id, account_id = _late_plan(school, LateFeeRule(), "free_then_lowered")
    asked = F.call(
        school,
        "accountant",
        fees.request_concession,
        account_id,
        ConcessionCreate(
            concession_type="rte",
            basis="percent",
            value=D("75"),
            targets=[ConcessionTarget(instalment_no=1, head_id=setup.tui)],
            reason=F.REASON,
        ),
    )
    F.call(
        school,
        "principal",
        fees.approve_concession,
        asked.id,
        DecisionIn(),
        expected_version=None,
    )
    v2 = _tuition_version(school, plan_id, D("200.00"))
    diffs = F.call(school, "accountant", fees.plan_differences, v2.id)
    mine = [d.difference for d in diffs.items if d.account_id == account_id]
    assert mine == [D("-250.00")]  # what was still asked for, not the whole 800 reduction
    F.call(
        school,
        "accountant",
        fees.propose_adjustments,
        v2.id,
        ProposeAdjustmentsIn(reason="Tuition lowered by the management"),
    )
    lowered = next(
        a
        for a in F.call(school, "accountant", fees.list_adjustments, account_id)
        if a.source_plan_id == v2.id
    )
    F.call(
        school,
        "principal",
        fees.approve_adjustment,
        lowered.id,
        DecisionIn(),
        expected_version=None,
    )
    assert _account(school, account_id).totals.balance == D("0.00")
    again = F.call(school, "accountant", fees.plan_differences, v2.id)
    assert [d for d in again.items if d.account_id == account_id] == []


def _two_terms(school: Any, plan_id: uuid.UUID, first: Decimal, second: Decimal) -> Any:
    """A new version that splits the tuition over two terms, active."""
    setup = F.ensure_setup(school)
    draft = F.call(school, "accountant", fees.new_version, plan_id)
    draft = F.call(
        school,
        "accountant",
        fees.update_plan,
        draft.id,
        FeePlanPatch(
            lines=[PlanLineIn(head_id=setup.tui, annual_amount=first + second)],
            instalments=[
                InstalmentIn(
                    instalment_no=no,
                    label=f"Term {no}",
                    due_on=due,
                    amounts={setup.tui: amount},
                )
                for no, due, amount in ((1, setup.first_due, first), (2, setup.second_due, second))
            ],
        ),
        expected_version=draft.version,
    )
    return F.call(
        school, "accountant", fees.activate_plan, draft.id, expected_version=draft.version
    )


def test_FR_DDA_218_a_term_added_by_a_new_version_is_offered_as_an_adjustment(
    school: Any,
) -> None:
    """1,000 in one term becomes 500 + 600. Only the reduction of term 1 was proposed, so the
    children already on the plan were asked for 500 in all."""
    plan_id, account_id = _late_plan(school, LateFeeRule(), "split_into_terms")
    v2 = _two_terms(school, plan_id, D("500.00"), D("600.00"))
    diffs = F.call(school, "accountant", fees.plan_differences, v2.id)
    mine = [(d.instalment_no, d.difference) for d in diffs.items if d.account_id == account_id]
    assert mine == [(1, D("-500.00")), (2, D("600.00"))]
    F.call(
        school,
        "accountant",
        fees.propose_adjustments,
        v2.id,
        ProposeAdjustmentsIn(reason="The year is now collected in two terms"),
    )
    for waiting in F.call(school, "accountant", fees.list_adjustments, account_id):
        F.call(
            school,
            "principal",
            fees.approve_adjustment,
            waiting.id,
            DecisionIn(),
            expected_version=None,
        )
    _apply_again(school, v2.id)
    assert _account(school, account_id).totals.balance == D("1100.00")


def test_FR_DDA_219_no_increase_is_proposed_for_a_child_who_has_left(
    school: Any, admin_engine: Engine
) -> None:
    plan_id, account_id = _late_plan(school, LateFeeRule(), "raised_after_leaving")
    sid = _account(school, account_id).student_id
    with admin_engine.begin() as conn:
        conn.execute(text("UPDATE sis.students SET status = 'left' WHERE id = :s"), {"s": sid})
    v2 = _tuition_version(school, plan_id, D("1300.00"))
    diffs = F.call(school, "accountant", fees.plan_differences, v2.id)
    assert [d for d in diffs.items if d.account_id == account_id] == []
    v3 = _tuition_version(school, v2.id, D("700.00"))  # a lower fee still reaches the account
    diffs = F.call(school, "accountant", fees.plan_differences, v3.id)
    mine = [d.difference for d in diffs.items if d.account_id == account_id]
    assert mine == [D("-300.00")]


@pytest.mark.parametrize(
    ("first", "second", "expected"),
    [
        # Only re-arranged: the child owed 1,000 and still does.
        (D("500.00"), D("500.00"), [(1, D("-500.00")), (2, D("500.00"))]),
        # A dearer year: still 1,000, never the raise.
        (D("500.00"), D("600.00"), [(1, D("-500.00")), (2, D("500.00"))]),
        # A cheaper year: the reduction reaches the child.
        (D("500.00"), D("400.00"), [(1, D("-500.00")), (2, D("400.00"))]),
    ],
)
def test_FR_DDA_501_FR_DDA_219_a_rearranged_fee_does_not_write_off_what_a_departed_child_owes(
    school: Any,
    admin_engine: Engine,
    first: D,
    second: D,
    expected: list[tuple[int, D]],
) -> None:
    """The reduction of term 1 reached a child who had left, the matching new term did not, so
    approving the proposals wrote off half of the arrears."""
    plan_id, account_id = _late_plan(school, LateFeeRule(), f"left_split_{int(second)}")
    sid = _account(school, account_id).student_id
    with admin_engine.begin() as conn:
        conn.execute(text("UPDATE sis.students SET status = 'left' WHERE id = :s"), {"s": sid})
    v2 = _two_terms(school, plan_id, first, second)
    diffs = F.call(school, "accountant", fees.plan_differences, v2.id)
    mine = [(d.instalment_no, d.difference) for d in diffs.items if d.account_id == account_id]
    assert mine == expected


def test_FR_DDA_502_a_concession_given_meanwhile_is_not_given_back_by_the_plan_change(
    school: Any,
) -> None:
    """1,000 is lowered to 700 and proposed; before anyone decides, the whole 1,000 is conceded.
    Approving the -300 then left an account that never paid anything 300 in credit."""
    plan_id, account_id = _late_plan(school, LateFeeRule(), "conceded_meanwhile")
    v2 = _tuition_version(school, plan_id, D("700.00"))
    F.call(
        school,
        "accountant",
        fees.propose_adjustments,
        v2.id,
        ProposeAdjustmentsIn(reason="The tuition was lowered"),
    )
    asked = F.call(
        school,
        "accountant",
        fees.request_concession,
        account_id,
        ConcessionCreate(
            concession_type="merit",
            reason="Full merit concession",
            basis="percent",
            value=D("100"),
            targets=[ConcessionTarget(instalment_no=1, head_id=F.ensure_setup(school).tui)],
        ),
    )
    F.call(
        school,
        "principal",
        fees.approve_concession,
        asked.id,
        DecisionIn(),
        expected_version=None,
    )
    (waiting,) = F.call(school, "accountant", fees.list_adjustments, account_id)
    with pytest.raises(Conflict) as refused:
        F.call(
            school,
            "principal",
            fees.approve_adjustment,
            waiting.id,
            DecisionIn(),
            expected_version=None,
        )
    assert refused.value.code == "adjustment_already_conceded"
    assert _account(school, account_id).totals.balance == D("0.00")


def test_FR_DDA_218_a_later_version_still_changes_what_came_in_as_an_adjustment(
    school: Any,
) -> None:
    """A fee added by one version (as an adjustment) and removed by the next is taken off."""
    setup = F.ensure_setup(school)
    account_id, v2, waiting = _with_exam_fee_added(school, "added_then_removed")
    F.call(
        school,
        "principal",
        fees.approve_adjustment,
        waiting.id,
        DecisionIn(),
        expected_version=None,
    )
    v3 = _tuition_version(school, v2.id, D("1000.00"))
    diffs = F.call(school, "accountant", fees.plan_differences, v3.id)
    mine = [(d.head_id, d.difference) for d in diffs.items if d.account_id == account_id]
    assert mine == [(setup.exm, D("-200.00"))]
