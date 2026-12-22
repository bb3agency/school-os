"""Sponsor and scheme payers (FM-11; US-3901..US-3906; FR-FEE-200..225; invariants 1, 2, 4, 5,
6, 7, 14).

Synthetic data only (invariant 11): made-up trusts and scholarships. A sponsorship only says who
pays a line: its approved share leaves the family's dues and becomes the sponsor's; a sponsor
payment is one gap-free receipt per student account in the sponsor's name; cancellations and
refunds use the existing maker-checker. The ledger model does not change.

Setup (tests/fees/support.py): TUI 3000 + EXM 500 per term, BUS taxable; term 1 overdue, term 2
due in 30 days.
"""

from __future__ import annotations

import csv
import io
import uuid
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Engine, Table, inspect, text

from app.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from app.fees import _common as fees_common
from app.fees import arrears, ledger, sponsor_shares
from app.fees import service as fees
from app.fees import tax_repository as trepo
from app.fees.schemas import CancellationRequest, DecisionIn, ReceiptCreate, RejectIn
from app.fees.sponsor_models import SPONSOR_MODELS
from app.fees.sponsor_schemas import (
    SponsorAllocationIn,
    SponsorIn,
    SponsorPatch,
    SponsorPaymentIn,
    SponsorshipCreate,
    SponsorshipEndIn,
)

F: Any = __import__("sys").modules["sos_test_fees_support"]
W = F.W
D = Decimal
REASON = "Synthetic trust scholarship for this student"


# --- pure: shares, percentages, caps (FR-FEE-206) -------------------------------------------------


def test_FR_FEE_206_line_shares_follow_approval_order_and_never_exceed_the_due() -> None:
    a, b = uuid.uuid4(), uuid.uuid4()
    assert sponsor_shares.split_line([(a, D("600.00")), (b, D("600.00"))], D("1000.00")) == {
        a: D("600.00"),
        b: D("400.00"),
    }
    assert sponsor_shares.split_line([(a, D("600.00"))], D("-5.00")) == {a: D("0.00")}
    assert sponsor_shares.split_line([(a, D("-1.00"))], D("100.00")) == {a: D("0.00")}


def test_FR_FEE_204_percentage_rounds_half_up_per_line_and_stays_within_room() -> None:
    k1, k2 = (1, uuid.uuid4()), (2, uuid.uuid4())
    parts = sponsor_shares.compute_targets(
        [(k1, D("1000.01"), D("1000.01")), (k2, D("333.33"), D("100.00"))],
        basis="percent",
        value=D("33.33"),
        cap=None,
    )
    # 33.33 % of 1000.01 = 333.303333 -> 333.30; of 333.33 = 111.099... -> 111.10, room 100.
    assert parts == [D("333.30"), D("100.00")]


def test_FR_FEE_204_amount_is_spread_oldest_first_and_cap_limits_the_total() -> None:
    k1, k2 = (1, uuid.uuid4()), (2, uuid.uuid4())
    lines = [(k1, D("3000.00"), D("3000.00")), (k2, D("3000.00"), D("3000.00"))]
    assert sponsor_shares.compute_targets(lines, basis="amount", value=D("4000.00"), cap=None) == [
        D("3000.00"),
        D("1000.00"),
    ]
    assert sponsor_shares.compute_targets(lines, basis="amount", value=D("99999.00"), cap=None) == [
        D("3000.00"),
        D("3000.00"),
    ]
    assert sponsor_shares.compute_targets(
        lines, basis="percent", value=D("50"), cap=D("2000.00")
    ) == [D("1500.00"), D("500.00")]


# --- database shape (invariants 1, 12) ------------------------------------------------------------


@pytest.mark.db
@pytest.mark.parametrize("model", SPONSOR_MODELS, ids=lambda m: m.__tablename__)
def test_FR_FEE_200_models_match_database(model: Any, admin_engine: Engine) -> None:
    table = model.__table__
    assert isinstance(table, Table)
    db_cols = {
        c["name"]: c for c in inspect(admin_engine).get_columns(table.name, schema=table.schema)
    }
    assert set(db_cols) == {c.name for c in table.columns}
    for col in table.columns:
        assert db_cols[col.name]["nullable"] == col.nullable, f"{table.name}.{col.name}"


@pytest.mark.db
def test_INV_1_sponsor_tables_have_forced_rls_and_narrow_grants(admin_engine: Engine) -> None:
    with admin_engine.connect() as c:
        for model in SPONSOR_MODELS:
            name = f"fin.{model.__tablename__}"
            forced: Any = c.execute(
                text(
                    "SELECT relrowsecurity AND relforcerowsecurity FROM pg_class k JOIN "
                    "pg_namespace n ON n.oid = k.relnamespace WHERE n.nspname = 'fin' "
                    "AND k.relname = :t"
                ),
                {"t": model.__tablename__},
            ).scalar_one()
            assert forced is True, name
            for priv, role in (("DELETE", "sos_app"), ("SELECT", "sos_platform")):
                held: Any = c.execute(
                    text("SELECT has_table_privilege(:r, :n, :p)"),
                    {"r": role, "n": name, "p": priv},
                ).scalar_one()
                assert held is False, (name, role, priv)
        for name in ("fin.sponsor_payments", "fin.sponsor_payment_receipts"):
            updates: Any = c.execute(
                text("SELECT has_any_column_privilege('sos_app', :n, 'UPDATE')"), {"n": name}
            ).scalar_one()
            assert updates is False, name


# --- helpers -------------------------------------------------------------------------------------


def _sponsor(school: Any, **extra: Any) -> uuid.UUID:
    body = SponsorIn(
        name=extra.pop("name", f"Synthetic Trust {uuid.uuid4().hex[:8]}"),
        sponsor_type=extra.pop("sponsor_type", "trust"),
        **extra,
    )
    value: uuid.UUID = F.call(school, "accountant", fees.create_sponsor, body).id
    return value


def _request(school: Any, account: uuid.UUID, sponsor: uuid.UUID, **extra: Any) -> Any:
    role = extra.pop("role", "office_admin")
    body = SponsorshipCreate(
        sponsor_id=sponsor,
        basis=extra.pop("basis", "percent"),
        value=extra.pop("value", D("100")),
        reason=extra.pop("reason", REASON),
        **extra,
    )
    return F.call(school, role, fees.request_sponsorship, account, body)


def _approve(school: Any, row_id: uuid.UUID, role: str = "accountant") -> Any:
    return F.call(
        school, role, fees.approve_sponsorship, row_id, DecisionIn(), expected_version=None
    )


def _sponsored(school: Any, account: uuid.UUID, sponsor: uuid.UUID, **extra: Any) -> Any:
    return _approve(school, _request(school, account, sponsor, **extra).id)


def _pay(school: Any, sponsor: uuid.UUID, amount: str, **extra: Any) -> Any:
    F.install()
    return F.call(
        school,
        "office_staff",
        fees.record_sponsor_payment,
        SponsorPaymentIn(
            sponsor_id=sponsor,
            amount=D(amount),
            mode=extra.pop("mode", "bank_transfer"),
            mode_details=extra.pop("mode_details", {"reference": "NEFT" + uuid.uuid4().hex[:10]}),
            **extra,
        ),
    )


def _totals(school: Any, account: uuid.UUID) -> Any:
    return F.call(school, "accountant", fees.get_account, account).totals


def _audits(admin: Engine, tenant_id: uuid.UUID, action: str) -> list[dict[str, Any]]:
    with admin.connect() as c:
        rows = c.execute(
            text(
                "SELECT summary FROM audit.events WHERE tenant_id = :t AND action = :a "
                "ORDER BY occurred_at"
            ),
            {"t": tenant_id, "a": action},
        ).all()
    return [dict(r[0]) for r in rows]


# --- sponsors (FR-FEE-200..202) -------------------------------------------------------------------


@pytest.mark.db
def test_FR_FEE_201_sponsor_contact_is_encrypted_and_shown_to_finance_only(
    school: Any, admin_engine: Engine
) -> None:
    contact = "Synthetic Trust Office, 90000 00000"
    sid = _sponsor(school, contact=contact, pan="ABCDE1234F")
    raw = F.scalar(
        admin_engine, "SELECT contact_ciphertext FROM fin.fee_sponsors WHERE id = :i", i=sid
    )
    assert raw is not None
    assert contact.encode() not in bytes(raw)
    seen = {s.id: s for s in F.call(school, "accountant", fees.list_sponsors)}
    assert seen[sid].contact == contact
    assert seen[sid].pan == "ABCDE1234F"
    staff = {s.id: s for s in F.call(school, "office_staff", fees.list_sponsors)}
    assert staff[sid].contact is None
    assert staff[sid].has_contact is True
    events = _audits(admin_engine, school.tenant_id, "fee.sponsor.created")
    assert all("contact" not in str(e).lower() or "Synthetic" not in str(e) for e in events)


@pytest.mark.db
def test_FR_FEE_200_sponsor_names_are_unique_and_aadhaar_is_refused(school: Any) -> None:
    name = f"Synthetic CSR {uuid.uuid4().hex[:6]}"
    _sponsor(school, name=name, sponsor_type="csr")
    with pytest.raises(Conflict) as exc:
        _sponsor(school, name=name.upper())
    assert exc.value.code == "sponsor_exists"
    with pytest.raises(ValidationFailed) as bad:
        _sponsor(school, contact="Aadhaar 2345 6789 0124")
    assert bad.value.errors[0]["code"] == "aadhaar_full_number_rejected"
    with pytest.raises(Forbidden):
        F.call(
            school,
            "office_staff",
            fees.create_sponsor,
            SponsorIn(name="Synthetic Alumni Fund", sponsor_type="alumni"),
        )


@pytest.mark.db
def test_FR_FEE_202_sponsor_can_be_switched_off_and_then_takes_no_requests(school: Any) -> None:
    sid = _sponsor(school)
    out = F.call(
        school,
        "accountant",
        fees.update_sponsor,
        sid,
        SponsorPatch(active=False, contact="Synthetic desk"),
        expected_version=1,
    )
    assert out.active is False
    assert out.contact == "Synthetic desk"
    with pytest.raises(Conflict) as exc:
        _request(school, F.account(school), sid)
    assert exc.value.code == "sponsor_inactive"


# --- sponsorships: maker-checker and the family's dues (FR-FEE-203..209) -----------------------


@pytest.mark.db
def test_FR_FEE_205_pending_sponsorship_changes_nothing_and_maker_cannot_approve(
    school: Any, admin_engine: Engine
) -> None:
    account = F.account(school)
    before = _totals(school, account)
    row = _request(school, account, _sponsor(school), head_ids=[F.ensure_setup(school).tui])
    assert row.status == "pending"
    assert row.expected == D("6000.00"), "preview: 100 % of both tuition lines"
    assert _totals(school, account) == before
    with pytest.raises(Forbidden):
        _approve(school, row.id, role="office_admin")
    own = _request(school, F.account(school), _sponsor(school), role="accountant")
    with pytest.raises(Forbidden) as exc:
        _approve(school, own.id, role="accountant")
    assert exc.value.code == "self_approval_forbidden"
    inbox = F.call(school, "accountant", fees.approvals_inbox)
    mine = [i for i in inbox if i.id == row.id]
    assert mine
    assert mine[0].kind == "sponsorship"
    assert mine[0].can_decide
    rejected = F.call(
        school,
        "accountant",
        fees.reject_sponsorship,
        row.id,
        RejectIn(reason="Synthetic: the trust has not confirmed"),
        expected_version=None,
    )
    assert rejected.status == "rejected"
    assert _audits(admin_engine, school.tenant_id, "fee.sponsorship.requested")


@pytest.mark.db
def test_FR_FEE_206_approved_share_leaves_family_dues_and_counter(school: Any) -> None:
    setup = F.ensure_setup(school)
    account = F.account(school)
    before = _totals(school, account)
    row = _sponsored(
        school, account, _sponsor(school), head_ids=[setup.tui], value=D("50"), cap=D("2000.00")
    )
    assert row.status == "approved"
    assert row.expected == D("2000.00")
    assert [(x.instalment_no, x.expected) for x in row.lines] == [
        (1, D("1500.00")),
        (2, D("500.00")),
    ]
    after = _totals(school, account)
    assert after.balance == before.balance, "the ledger does not change"
    assert after.sponsored == D("2000.00")
    assert after.collectable == before.collectable - D("2000.00")
    assert after.overdue == before.overdue - D("1500.00")
    lines = F.call(school, "accountant", fees.get_account, account).lines
    tui1 = next(x for x in lines if x.instalment_no == 1 and x.head_id == setup.tui)
    assert (tui1.due, tui1.sponsored) == (D("1500.00"), D("1500.00"))
    # The counter takes only the family's part.
    with pytest.raises(Conflict) as exc:
        F.issue(school, account, str(after.collectable + D("0.01")))
    assert exc.value.code == "amount_exceeds_due"
    F.issue(school, account, str(after.collectable))
    assert _totals(school, account).collectable == D("0.00")
    assert _totals(school, account).sponsored == D("2000.00")


@pytest.mark.db
def test_FR_FEE_204_one_live_sponsorship_per_sponsor_and_nothing_left_is_refused(
    school: Any,
) -> None:
    setup = F.ensure_setup(school)
    account = F.account(school)
    sid = _sponsor(school)
    _request(school, account, sid)
    with pytest.raises(Conflict) as exc:
        _request(school, account, sid)
    assert exc.value.code == "sponsorship_exists"
    other = F.account(school)
    _sponsored(school, other, _sponsor(school), head_ids=[setup.exm])
    with pytest.raises(Conflict) as none:
        _request(school, other, _sponsor(school), head_ids=[setup.exm])
    assert none.value.code == "nothing_to_sponsor"
    with pytest.raises(ValidationFailed):
        _request(school, other, sid, head_ids=[setup.bus])
    with pytest.raises(ValidationFailed):
        _request(school, other, sid, basis="percent", value=D("100.01"))


@pytest.mark.db
def test_FR_FEE_204_window_covers_only_instalments_due_inside_it(school: Any) -> None:
    setup = F.ensure_setup(school)
    account = F.account(school)
    row = _sponsored(
        school,
        account,
        _sponsor(school),
        basis="amount",
        value=D("99999.00"),
        starts_on=setup.second_due,
    )
    assert {x.instalment_no for x in row.lines} == {2}
    assert row.expected == D("3500.00")


# --- sponsor payments: gap-free receipts across students (FR-FEE-210..214) ------------------------


def _numbers(admin: Engine, receipt_ids: list[uuid.UUID]) -> list[int]:
    with admin.connect() as c:
        rows: Any = c.execute(
            text("SELECT receipt_no FROM fin.receipts WHERE id = ANY(:i) ORDER BY receipt_no"),
            {"i": receipt_ids},
        ).scalars()
        return [int(r) for r in rows]


@pytest.mark.db
def test_FR_FEE_211_one_payment_writes_gap_free_receipts_for_several_students(
    school: Any, admin_engine: Engine
) -> None:
    setup = F.ensure_setup(school)
    sid = _sponsor(school, pan="ABCDE1234F")
    a1, a2 = F.account(school), F.account(school)
    s1 = _sponsored(school, a1, sid, head_ids=[setup.tui])
    s2 = _sponsored(school, a2, sid, head_ids=[setup.tui])
    out = _pay(
        school,
        sid,
        "4500.00",
        allocations=[
            SponsorAllocationIn(sponsorship_id=s1.id, amount=D("3000.00")),
            SponsorAllocationIn(sponsorship_id=s2.id, amount=D("1500.00")),
        ],
    )
    assert out.amount == D("4500.00")
    assert len(out.receipts) == 2
    numbers = _numbers(admin_engine, [r.receipt_id for r in out.receipts])
    assert numbers == list(range(numbers[0], numbers[0] + 2)), "consecutive: gap-free"
    receipt = F.call(school, "accountant", fees.get_receipt, out.receipts[0].receipt_id)
    assert receipt.mode == "bank_transfer"
    assert receipt.mode_details["sponsor_id"] == str(sid)
    page = F.call(school, "accountant", fees.print_page, out.receipts[0].receipt_id)
    assert "Received from" in page
    assert "ABCDE1234F" in page
    assert _totals(school, a1).sponsored == D("3000.00")
    assert _totals(school, a2).sponsored == D("4500.00")
    # Tax certificates count only what the parent paid (FR-FEE-221).
    with F.tenant_session(school.tenant_id) as s:
        found = trepo.tuition_lines(
            s, [receipt.student_id], [setup.tui], setup.first_due.replace(month=4, day=1), F.today()
        )
    assert found.get(receipt.student_id, []) == []
    events = _audits(admin_engine, school.tenant_id, "fee.sponsor.payment_recorded")
    assert any(e.get("receipts") == 2 for e in events)


@pytest.mark.db
def test_FR_FEE_212_without_allocations_oldest_lines_first_and_no_advances(school: Any) -> None:
    setup = F.ensure_setup(school)
    sid = _sponsor(school)
    account = F.account(school)
    _sponsored(school, account, sid, head_ids=[setup.exm])
    with pytest.raises(Conflict) as exc:
        _pay(school, sid, "1000.01")
    assert exc.value.code == "amount_exceeds_sponsor_due"
    out = _pay(school, sid, "600.00")
    receipt = F.call(school, "accountant", fees.get_receipt, out.receipts[0].receipt_id)
    assert [(x.instalment_no, x.amount) for x in receipt.lines] == [
        (1, D("500.00")),
        (2, D("100.00")),
    ]
    with pytest.raises(ValidationFailed) as bad:
        _pay(
            school,
            sid,
            "300.00",
            allocations=[
                SponsorAllocationIn(sponsorship_id=out.receipts[0].sponsorship_id, amount=D("1"))
            ],
        )
    assert bad.value.errors[0]["code"] == "allocations_do_not_add_up"


@pytest.mark.db
def test_FR_FEE_211_upi_payment_is_one_receipt(school: Any) -> None:
    setup = F.ensure_setup(school)
    sid = _sponsor(school)
    s1 = _sponsored(school, F.account(school), sid, head_ids=[setup.exm])
    s2 = _sponsored(school, F.account(school), sid, head_ids=[setup.exm])
    with pytest.raises(ValidationFailed) as exc:
        _pay(
            school,
            sid,
            "200.00",
            mode="upi_qr",
            mode_details={},
            utr=F.utr(),
            allocations=[
                SponsorAllocationIn(sponsorship_id=s1.id, amount=D("100.00")),
                SponsorAllocationIn(sponsorship_id=s2.id, amount=D("100.00")),
            ],
        )
    assert exc.value.errors[0]["code"] == "upi_one_receipt"


@pytest.mark.db
def test_FR_FEE_213_cancelled_sponsor_receipt_puts_the_share_back_on_the_sponsor(
    school: Any,
) -> None:
    setup = F.ensure_setup(school)
    sid = _sponsor(school)
    account = F.account(school)
    _sponsored(school, account, sid, head_ids=[setup.exm])
    out = _pay(school, sid, "1000.00")
    assert _totals(school, account).sponsored == D("0.00")
    receipt_id = out.receipts[0].receipt_id
    req = F.call(
        school,
        "office_staff",
        fees.request_cancellation,
        receipt_id,
        CancellationRequest(reason_code="wrong_amount", reason="Synthetic: wrong sponsor amount"),
    )
    F.call(
        school, "accountant", fees.approve_cancellation, req.id, DecisionIn(), expected_version=None
    )
    totals = _totals(school, account)
    assert totals.sponsored == D("1000.00"), "the sponsor owes the lines again"
    family = F.call(school, "accountant", fees.get_account, account)
    exm = [x for x in family.lines if x.head_id == setup.exm]
    assert all(x.due == D("0.00") for x in exm), "never moved to the family"


@pytest.mark.db
def test_FR_FEE_208_ending_gives_what_the_sponsor_did_not_pay_back_to_the_family(
    school: Any, admin_engine: Engine
) -> None:
    setup = F.ensure_setup(school)
    sid = _sponsor(school)
    account = F.account(school)
    row = _sponsored(school, account, sid, head_ids=[setup.exm])
    _pay(school, sid, "500.00")
    before = _totals(school, account)
    ended = F.call(
        school,
        "principal",
        fees.end_sponsorship,
        row.id,
        SponsorshipEndIn(reason="Synthetic: the trust stopped its scheme"),
        expected_version=None,
    )
    assert ended.status == "ended"
    assert ended.received == D("500.00")
    assert ended.outstanding == D("0.00")
    after = _totals(school, account)
    assert after.sponsored == D("0.00")
    assert after.collectable == before.collectable + D("500.00")
    with pytest.raises(Conflict):
        F.call(
            school,
            "principal",
            fees.end_sponsorship,
            row.id,
            SponsorshipEndIn(reason="Synthetic: the trust stopped again"),
            expected_version=None,
        )
    events = _audits(admin_engine, school.tenant_id, "fee.sponsorship.ended")
    assert any(e.get("returned_to_family") == "500.00" for e in events)


# --- statement, utilisation, day report (FR-FEE-215..220) -----------------------------------------


@pytest.mark.db
def test_FR_FEE_215_statement_lists_name_and_class_only(school: Any, admin_engine: Engine) -> None:
    setup = F.ensure_setup(school)
    sid = _sponsor(school)
    account = F.account(school)
    _sponsored(school, account, sid, head_ids=[setup.tui])
    _pay(school, sid, "2000.00")
    out = F.call(school, "accountant", fees.sponsor_statement, sid)
    assert len(out.students) == 1
    row = out.students[0]
    assert row.student_name.startswith("Synthetica Fee Student")
    assert row.class_section
    assert (row.expected, row.received, row.outstanding) == (
        D("6000.00"),
        D("2000.00"),
        D("4000.00"),
    )
    assert "admission" not in str(out.model_dump()).lower()
    assert len(out.payments) == 1
    page = F.call(school, "accountant", fees.sponsor_statement_page, sid)
    assert row.student_name in page
    assert "F/" not in page
    assert _audits(admin_engine, school.tenant_id, "fee.sponsor.statement_printed")
    with pytest.raises(Forbidden):
        F.call(school, "office_staff", fees.sponsor_statement, sid)


@pytest.mark.db
def test_FR_DDA_349_statement_lists_every_payment_behind_its_received_total(
    school: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = F.ensure_setup(school)
    sid = _sponsor(school)
    _sponsored(school, F.account(school), sid, head_ids=[setup.tui])
    _pay(school, sid, "2000.00")
    _pay(school, sid, "1000.00")
    # The page limit of the on-screen lists (200 in production) is not a limit of the paper.
    real = fees_common.settings()
    short = real.model_copy(update={"limits": real.limits.model_copy(update={"list_max": 1})})
    monkeypatch.setattr(fees_common, "settings", lambda: short)
    out = F.call(school, "accountant", fees.sponsor_statement, sid)
    assert len(out.payments) == 2
    assert sum((p.amount for p in out.payments), D("0")) == out.received == D("3000.00")


@pytest.mark.db
def test_FR_FEE_216_utilisation_and_day_report_name_sponsor_receipts(school: Any) -> None:
    setup = F.ensure_setup(school)
    sid = _sponsor(school, sponsor_type="management_scholarship")
    _sponsored(school, F.account(school), sid, head_ids=[setup.exm])
    _pay(school, sid, "250.00")
    report = F.call(school, "accountant", fees.sponsor_utilisation)
    mine = next(r for r in report.rows if r.sponsor_id == sid)
    assert (mine.students, mine.expected, mine.received) == (1, D("1000.00"), D("250.00"))
    assert mine.utilisation_percent == D("25.00")
    day = F.call(school, "accountant", fees.daily_report, None)
    assert day.sponsor_total >= D("250.00")
    assert any(r.sponsor_name for r in day.receipts)


@pytest.mark.db
def test_FR_SHW_044_utilisation_downloads_as_csv_and_is_audited(
    admin_engine: Engine, school: Any
) -> None:
    setup = F.ensure_setup(school)
    name = f"=Synthetic Trust {uuid.uuid4().hex[:6]}"
    sid = _sponsor(school, name=name)
    _sponsored(school, F.account(school), sid, head_ids=[setup.exm])
    _pay(school, sid, "250.00")
    filename, body = F.call(school, "accountant", fees.sponsor_utilisation_csv)
    assert filename.startswith("fee-sponsors-")
    assert filename.endswith(".csv")
    row = next(r for r in csv.reader(io.StringIO(body)) if name in r[0])
    assert row[0] != name, "a name can never start a formula (SEC-017)"
    assert row[2:] == ["1", "1000.00", "250.00", "750.00", "25.00"]
    with admin_engine.connect() as conn:
        summary: Any = conn.execute(
            text(
                "SELECT summary FROM audit.events WHERE tenant_id = :t "
                "AND action = 'fee.report.downloaded' ORDER BY seq DESC LIMIT 1"
            ),
            {"t": school.tenant_id},
        ).scalar_one()
    assert summary["report"] == "sponsors"
    assert name not in str(summary)


@pytest.mark.db
def test_FR_FEE_219_dues_list_shows_the_sponsor_share_apart(school: Any) -> None:
    setup = F.ensure_setup(school)
    account = F.account(school)
    _sponsored(school, account, _sponsor(school), head_ids=[setup.tui])
    dues = F.call(school, "accountant", fees.dues_list, section_id=None, class_id=None)
    row = next(r for r in dues.rows if r.account_id == account)
    assert row.sponsored == D("6000.00")
    assert row.overdue == D("500.00"), "only the family's exam fee is overdue"


@pytest.mark.db
def test_FR_FEE_276_dues_list_figures_match_the_full_dues(school: Any) -> None:
    """The dues list's one-pass figures (``ledger.figures_of``, NFR-PERF-022) equal the full
    dues of every account: sponsor shares, a taxable head that is never overdue, a part payment,
    an account without entries; and the subquery form (FR-FEE-277) gives the same as the ids."""
    setup = F.ensure_setup(school)
    sponsored = F.account(school)
    _sponsored(school, sponsored, _sponsor(school), head_ids=[setup.tui])
    paid = F.account(school)
    F.issue(school, paid, "700.00")

    def check(session: Any, ctx: Any) -> None:
        years = arrears.years_in_view(session)
        assert years is not None
        accounts, selected = arrears.dues_selection(
            session, ctx, years, section_id=None, class_id=None, arrears_only=False
        )
        orm = arrears.dues_accounts(
            session, ctx, years, section_id=None, class_id=None, arrears_only=False
        )
        assert [a.id for a in accounts] == [a.id for a in orm]
        today = fees_common.today(session)
        full = ledger.dues_of(session, orm, today)
        by_ids = ledger.figures_of(session, accounts, today)
        by_query = ledger.figures_of(session, accounts, today, selected_by=selected)
        assert by_ids == by_query
        for a in orm:
            d = full[a.id]
            want = (d.balance, d.sponsored, d.overdue, d.oldest_due_on)
            got = by_ids[a.id]
            assert (got.balance, got.sponsored, got.overdue, got.oldest_due_on) == want, a.id
        assert by_ids[sponsored].sponsored == D("6000.00")
        assert by_ids[sponsored].overdue == D("500.00")
        assert by_ids[paid].balance == full[paid].balance
        # A narrower account list than the SELECT: the others are skipped, an account with no
        # entries has zero figures.
        one = ledger.figures_of(session, accounts[:1], today, selected_by=selected)
        assert list(one) == [accounts[0].id]

    F.call(school, "accountant", check)


# --- gate and other school (FR-FEE-001; invariants 1, 3) ------------------------------------------


@pytest.mark.db
def test_FR_FEE_200_other_school_sees_nothing(school: Any, other_school: Any) -> None:
    sid = _sponsor(school)
    with pytest.raises(NotFound):
        F.call(other_school, "accountant", fees.get_sponsor, sid)
    row = _request(school, F.account(school), sid)
    with pytest.raises(NotFound):
        F.call(other_school, "accountant", fees.get_sponsorship, row.id)


@pytest.mark.db
def test_FR_FEE_001_sponsor_routes_hidden_while_fees_are_off(
    school: Any, admin_engine: Engine
) -> None:
    F.enable(admin_engine, school.tenant_id, on=False)
    try:
        with pytest.raises(NotFound) as exc:
            F.call(school, "accountant", fees.list_sponsors)
        assert exc.value.code == "module_hidden"
    finally:
        F.enable(admin_engine, school.tenant_id)


@pytest.mark.db
def test_FR_FEE_214_counter_receipt_is_unaffected_without_sponsorships(school: Any) -> None:
    account = F.account(school)
    totals = _totals(school, account)
    assert totals.sponsored == D("0.00")
    out = F.call(
        school,
        "office_staff",
        fees.issue_receipt,
        ReceiptCreate(account_id=account, amount=D("100.00"), mode="cash"),
    )
    assert out.mode_details == {}


# --- over HTTP (invariant 2) ----------------------------------------------------------------------


@pytest.mark.db
def test_FR_FEE_203_routes_guard_and_maker_checker_over_http(school: Any, api: Any) -> None:
    sid = _sponsor(school)
    account = F.account(school)
    body = {"sponsor_id": str(sid), "basis": "percent", "value": "10", "reason": REASON}
    denied = api.call(
        school.people["office_staff"],
        "POST",
        f"/api/v1/fees/accounts/{account}/sponsorships",
        json=body,
        headers={"Idempotency-Key": uuid.uuid4().hex},
    )
    assert denied.status_code == 403
    made = api.call(
        school.people["office_admin"],
        "POST",
        f"/api/v1/fees/accounts/{account}/sponsorships",
        json=body,
        headers={"Idempotency-Key": uuid.uuid4().hex},
    )
    assert made.status_code == 201, made.text
    row_id = made.json()["id"]
    no_mfa = api.call(
        school.people["accountant"],
        "POST",
        f"/api/v1/fees/sponsorships/{row_id}/approve",
        json={},
        mfa=False,
    )
    assert no_mfa.status_code in (401, 428)
    ok = api.call(
        school.people["accountant"], "POST", f"/api/v1/fees/sponsorships/{row_id}/approve", json={}
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["status"] == "approved"
    stranger = api.call(
        school.people["accountant"], "GET", f"/api/v1/fees/sponsorships/{uuid.uuid4()}"
    )
    assert stranger.status_code == 404
