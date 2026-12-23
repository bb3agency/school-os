"""Fee financing partner settlements (US-2120; FR-FEE-160..179; ADR-0063; invariants 1, 2, 5, 6,
7, 14).

Synthetic data only (invariant 11): made-up partner references and settlement reports. The
partner is the merchant and lender; SchoolOS records the partner's settlement as a gap-free
receipt, the partner's fee or subvention as the school's own expense line (never a concession),
never forces a mismatch, and reverses through the cancellation maker-checker.
"""

from __future__ import annotations

import datetime as dt
import secrets
import uuid
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Engine, Table, inspect, text
from sqlalchemy.exc import DBAPIError

from app.core.errors import Conflict, NotFound, ValidationFailed
from app.core.spreadsheet import Cell
from app.fees import service as fees
from app.fees import tally_feed
from app.fees.financing_config import load_financing_config
from app.fees.financing_models import FINANCING_MODELS
from app.fees.financing_parse import SettlementRefused, parse_settlements
from app.fees.financing_schemas import (
    ClawbackIn,
    FinancedPaymentIn,
    FinancedWithdrawIn,
    FinancingSettingsIn,
    LineIgnoreIn,
    LineMatchIn,
    ManualSettlementIn,
    PartnerIn,
    PartnerPatch,
    SettlementImportIn,
)
from app.fees.schemas import AllocationIn, DecisionIn, RefundCreate

F: Any = __import__("sys").modules["sos_test_fees_support"]
U: Any = __import__("sys").modules["sos_test_fees_upi_support"]

CFG = load_financing_config()


def _ref() -> str:
    return f"STL{secrets.randbelow(10**9):09d}"


# --- configuration and the pure parse (FR-FEE-161, FR-FEE-167) ------------------------------------


def test_FR_FEE_161_catalogue_is_unverified_and_has_other() -> None:
    keys = {p.key for p in CFG.partners}
    assert {"jodo", "grayquest", "leo1", "other"} <= keys
    assert all(p.verified is False for p in CFG.partners)
    assert CFG.settlement_file.verified is False


def _rows(table: list[list[Any]]) -> list[tuple[int, list[Cell]]]:
    return [
        (i, [Cell(None if v in (None, "") else v, str(v).startswith("=")) for v in row])
        for i, row in enumerate(table, start=1)
    ]


HEADER = ["Settlement Date", "Settlement Reference", "Admission No", "Loan ID", "Net Amount", "MDR"]


def test_FR_FEE_167_report_is_parsed_with_amount_and_deduction() -> None:
    today = dt.date(2026, 11, 15)
    out = parse_settlements(
        _rows(
            [
                ["Synthetic partner settlement report"],
                HEADER,
                ["14/11/2026", "stl-001", "F/ABC123", "", "₹ 9,800.00", "200"],
                ["", "", "", "", "", ""],
                ["2026-11-13", "STL-002", "", "ln/77", "5000", ""],
            ]
        ),
        CFG.settlement_file,
        today=today,
    )
    assert [p.reference for p in out] == ["STL-001", "STL-002"]
    assert out[0].amount == Decimal("9800.00")
    assert out[0].deduction == Decimal("200.00")
    assert out[0].admission_no == "F/ABC123"
    assert out[1].partner_student_ref == "LN/77"
    assert out[1].deduction == Decimal("0.00")


def test_FR_DDA_565_an_aadhaar_cell_is_skipped_and_the_report_is_read() -> None:
    """2345 6789 0124 passes the checksum (synthetic). A 12-digit bank reference can too: it is
    no reason to skip the payment (ADR-0042 P9)."""
    today = dt.date(2026, 11, 15)
    table = [
        [*HEADER, "Parent ID"],
        ["14/11/2026", "234567890124", "F/1", "2345 6789 0124", "10", "0", "2345 6789 0124"],
        ["14/11/2026", "A2", "F/2", "", "11", "0", ""],
    ]
    out = parse_settlements(_rows(table), CFG.settlement_file, today=today)
    assert [(p.reference, p.admission_no, p.partner_student_ref) for p in out] == [
        ("234567890124", "F/1", None),
        ("A2", "F/2", None),
    ]
    assert [p.skipped_cells for p in out] == [1, 0]


@pytest.mark.parametrize(
    ("rows", "code"),
    [
        ([HEADER, ["14/11/2026", "A1", "F/1", "", "=1+1", "0"]], "formula_cell"),
        # Skipped, so nothing says whose settlement it is.
        ([HEADER, ["14/11/2026", "A1", "2345 6789 0124", "", "10", "0"]], "rows_unreadable"),
        ([["Date only"], ["14/11/2026"]], "no_header"),
        ([HEADER], "no_lines"),
        ([HEADER, ["31/02/2026", "A1", "F/1", "", "10", "0"]], "rows_unreadable"),
        ([HEADER, ["14/11/2026", "A1", "", "", "10", "0"]], "rows_unreadable"),
        ([HEADER, ["14/11/2026", "A1", "F/1", "", "-5", "0"]], "rows_unreadable"),
        (
            [
                HEADER,
                ["14/11/2026", "A1", "F/1", "", "10", "0"],
                ["14/11/2026", "a1", "F/2", "", "9", "0"],
            ],
            "rows_unreadable",
        ),
    ],
)
def test_FR_FEE_167_unreadable_reports_are_refused(rows: list[list[Any]], code: str) -> None:
    with pytest.raises(SettlementRefused) as exc:
        parse_settlements(_rows(rows), CFG.settlement_file, today=dt.date(2026, 11, 15))
    assert exc.value.code == code


# --- database shape (invariants 1, 12) ------------------------------------------------------------


@pytest.mark.db
@pytest.mark.parametrize("model", FINANCING_MODELS, ids=lambda m: m.__tablename__)
def test_FR_FEE_160_models_match_database(model: Any, admin_engine: Engine) -> None:
    table = model.__table__
    assert isinstance(table, Table)
    db_cols = {
        c["name"]: c for c in inspect(admin_engine).get_columns(table.name, schema=table.schema)
    }
    assert set(db_cols) == {c.name for c in table.columns}
    for col in table.columns:
        assert db_cols[col.name]["nullable"] == col.nullable, f"{table.name}.{col.name}"


@pytest.mark.db
def test_INV_1_financing_tables_have_forced_rls_and_narrow_grants(admin_engine: Engine) -> None:
    with admin_engine.connect() as c:
        for model in FINANCING_MODELS:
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
        for name in ("fin.financing_settlement_imports", "fin.financing_cost_entries"):
            updates: Any = c.execute(
                text("SELECT has_any_column_privilege('sos_app', :n, 'UPDATE')"), {"n": name}
            ).scalar_one()
            assert updates is False, name


# --- helpers -------------------------------------------------------------------------------------


def _switch(school: Any, *, on: bool) -> None:
    current = F.call(school, "accountant", fees.get_financing_settings)
    F.call(
        school,
        "accountant",
        fees.put_financing_settings,
        FinancingSettingsIn(enabled=on),
        expected_version=current.version if current.configured else None,
    )


def _partner(school: Any, key: str = "jodo") -> uuid.UUID:
    cache = school.ids.setdefault("financing_partners", {})
    if key not in cache:
        _switch(school, on=True)
        found = [
            p
            for p in F.call(school, "accountant", fees.list_financing_partners)
            if p.partner_key == key
        ]
        if found:
            cache[key] = found[0].id
        else:
            body = PartnerIn(
                partner_key=key,
                display_name="Synthetic Fee Finance" if key == "other" else None,
                settlement_account_ref="Current account ending 0000",
            )
            cache[key] = F.call(school, "accountant", fees.create_financing_partner, body).id
    value: uuid.UUID = cache[key]
    return value


def _first_term(school: Any) -> list[AllocationIn]:
    setup = F.ensure_setup(school)
    return [
        AllocationIn(instalment_no=1, head_id=setup.tui, amount=Decimal("3000.00")),
        AllocationIn(instalment_no=1, head_id=setup.exm, amount=Decimal("500.00")),
    ]


def _financed(
    school: Any, account_id: uuid.UUID, *, partner: str = "jodo", partner_ref: str | None = None
) -> Any:
    _switch(school, on=True)
    return F.call(
        school,
        "office_staff",
        fees.create_financed_payment,
        account_id,
        FinancedPaymentIn(
            partner_id=_partner(school, partner),
            partner_ref=partner_ref,
            allocations=_first_term(school),
        ),
    )


def _admission(admin: Engine, account_id: uuid.UUID) -> str:
    value: str = F.scalar(
        admin,
        "SELECT s.admission_no FROM fin.student_fee_accounts a JOIN sis.students s "
        "ON s.id = a.student_id WHERE a.id = :a",
        a=account_id,
    )
    return value


def _upload(school: Any, admin: Engine, partner: uuid.UUID, rows: list[list[Any]]) -> Any:
    doc = U.upload(admin, school, U.csv_bytes([HEADER, *rows]))
    ctx = F.ctx(school, school.people["accountant"], "accountant")
    return fees.import_financing_settlements(
        ctx, SettlementImportIn(partner_id=partner, document_id=doc)
    )


def _day() -> str:
    value: str = F.today().strftime("%d/%m/%Y")
    return value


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


# --- switch and partners (FR-FEE-160..162) --------------------------------------------------------


@pytest.mark.db
def test_FR_FEE_160_switch_off_refuses_new_financed_payments(school: Any) -> None:
    account = F.account(school)
    partner = _partner(school)
    _switch(school, on=False)
    try:
        with pytest.raises(NotFound) as exc:
            F.call(
                school,
                "office_staff",
                fees.create_financed_payment,
                account,
                FinancedPaymentIn(partner_id=partner, allocations=_first_term(school)),
            )
        assert exc.value.code == "financing_off"
        # Reads still work while off.
        assert F.call(school, "accountant", fees.list_account_financed_payments, account) == []
    finally:
        _switch(school, on=True)


@pytest.mark.db
def test_FR_FEE_161_partners_take_catalogue_names_and_other_needs_one(school: Any) -> None:
    _switch(school, on=True)
    jodo = _partner(school, "jodo")
    rows = {p.id: p for p in F.call(school, "accountant", fees.list_financing_partners)}
    assert rows[jodo].display_name == "Jodo"
    assert rows[jodo].verified is False
    with pytest.raises(Conflict) as exc:
        F.call(school, "accountant", fees.create_financing_partner, PartnerIn(partner_key="jodo"))
    assert exc.value.code == "partner_exists"
    with pytest.raises(ValidationFailed):
        F.call(school, "accountant", fees.create_financing_partner, PartnerIn(partner_key="other"))
    with pytest.raises(ValidationFailed):
        F.call(school, "accountant", fees.create_financing_partner, PartnerIn(partner_key="nobank"))
    with pytest.raises(ValidationFailed):
        F.call(
            school,
            "accountant",
            fees.update_financing_partner,
            jodo,
            PartnerPatch(display_name="Renamed"),
            expected_version=None,
        )
    other = _partner(school, "other")
    renamed = F.call(
        school,
        "accountant",
        fees.update_financing_partner,
        other,
        PartnerPatch(display_name="Synthetic Fee Finance Two"),
        expected_version=None,
    )
    assert renamed.display_name == "Synthetic Fee Finance Two"


@pytest.mark.db
def test_FR_FEE_162_office_staff_cannot_manage_partners(school: Any) -> None:
    from app.core.errors import Forbidden

    with pytest.raises(Forbidden):
        F.call(school, "office_staff", fees.create_financing_partner, PartnerIn(partner_key="leo1"))


# --- financed payments (FR-FEE-163..166) ----------------------------------------------------------


@pytest.mark.db
def test_FR_FEE_163_financed_payment_is_recorded_without_posting(
    school: Any, admin_engine: Engine
) -> None:
    account = F.account(school)
    before = F.call(school, "accountant", fees.get_account, account).totals.balance
    out = _financed(school, account, partner_ref="APP-" + _ref())
    assert out.status == "awaiting"
    assert out.amount == Decimal("3500.00")
    assert [a.head_name for a in out.allocations] == ["Tuition fee", "Exam fee"]
    after = F.call(school, "accountant", fees.get_account, account).totals.balance
    assert before == after, "nothing posts until the partner settles"
    assert _audits(admin_engine, school.tenant_id, "fee.financing.financed_recorded")


@pytest.mark.db
def test_FR_FEE_164_overlapping_or_overdue_lines_are_refused(school: Any) -> None:
    account = F.account(school)
    _financed(school, account)
    with pytest.raises(Conflict) as exc:
        _financed(school, account)
    assert exc.value.code == "already_financed"
    setup = F.ensure_setup(school)
    with pytest.raises(ValidationFailed):
        F.call(
            school,
            "office_staff",
            fees.create_financed_payment,
            account,
            FinancedPaymentIn(
                partner_id=_partner(school),
                allocations=[
                    AllocationIn(instalment_no=2, head_id=setup.tui, amount=Decimal("3000.01"))
                ],
            ),
        )
    with pytest.raises(Conflict) as exc:
        F.call(
            school,
            "office_staff",
            fees.create_financed_payment,
            account,
            FinancedPaymentIn(
                partner_id=_partner(school),
                allocations=[
                    AllocationIn(instalment_no=2, head_id=setup.bus, amount=Decimal("100.00"))
                ],
            ),
        )
    assert exc.value.code == "head_not_collectable"


@pytest.mark.db
def test_FR_FEE_165_withdrawn_financed_payment_frees_its_lines(school: Any) -> None:
    account = F.account(school)
    first = _financed(school, account)
    out = F.call(
        school,
        "office_staff",
        fees.withdraw_financed_payment,
        first.id,
        FinancedWithdrawIn(reason_code="loan_not_approved"),
    )
    assert out.status == "withdrawn"
    again = _financed(school, account)
    assert again.status == "awaiting"
    with pytest.raises(Conflict):
        F.call(
            school,
            "office_staff",
            fees.withdraw_financed_payment,
            first.id,
            FinancedWithdrawIn(reason_code="loan_not_approved"),
        )


# --- manual settlement (FR-FEE-168..170, FR-FEE-177) ----------------------------------------------


@pytest.mark.db
def test_FR_FEE_168_manual_settlement_posts_a_financing_receipt_and_cost(
    school: Any, admin_engine: Engine
) -> None:
    account = F.account(school)
    financed = _financed(school, account)
    ref = _ref()
    out = F.call(
        school,
        "accountant",
        fees.settle_financed_payment,
        financed.id,
        ManualSettlementIn(
            settlement_date=F.today(),
            reference=ref.lower(),
            amount=Decimal("3325.00"),
            deduction=Decimal("175.00"),
        ),
    )
    assert out.status == "settled"
    assert out.received == Decimal("3325.00")
    assert out.deduction == Decimal("175.00")
    receipt = F.call(school, "accountant", fees.get_receipt, out.receipt_id)
    assert receipt.mode == "financing"
    assert receipt.amount == Decimal("3500.00"), "the parent's fee is paid in full"
    with admin_engine.connect() as c:
        details: Any = c.execute(
            text("SELECT mode_details FROM fin.receipts WHERE id = :r"), {"r": out.receipt_id}
        ).scalar_one()
        assert details["method"] == "financing:jodo"
        assert details["reference"] == ref
        paid: Any = c.execute(
            text(
                "SELECT sum(amount) FROM fin.ledger_entries WHERE receipt_id = :r "
                "AND entry_kind = 'payment'"
            ),
            {"r": out.receipt_id},
        ).scalar_one()
        assert paid == Decimal("-3500.00")
        # FR-FEE-169: the subvention is an expense line, never on the student's fee ledger.
        kinds: Any = c.execute(
            text("SELECT DISTINCT entry_kind FROM fin.ledger_entries WHERE account_id = :a"),
            {"a": account},
        ).scalars()
        assert "concession" not in set(kinds)
        cost = c.execute(
            text("SELECT entry_kind, amount FROM fin.financing_cost_entries WHERE receipt_id = :r"),
            {"r": out.receipt_id},
        ).all()
        assert [(k, a) for k, a in cost] == [("subvention", Decimal("175.00"))]
    # FR-FEE-177: the parent page names the partner; no EMI schedule.
    with F.tenant_session(school.tenant_id) as s:
        parent = fees.parent_receipt(s, out.receipt_id)
    assert parent is not None
    assert parent.financing_partner == "Jodo"
    assert parent.mode == "financing"
    settled = _audits(admin_engine, school.tenant_id, "fee.financing.settled")
    assert settled
    assert "Synthetica" not in str(settled[-1])


@pytest.mark.db
def test_FR_FEE_170_mismatch_is_never_forced_and_reference_is_once(school: Any) -> None:
    account = F.account(school)
    financed = _financed(school, account)
    with pytest.raises(Conflict) as exc:
        F.call(
            school,
            "accountant",
            fees.settle_financed_payment,
            financed.id,
            ManualSettlementIn(
                settlement_date=F.today(), reference=_ref(), amount=Decimal("3400.00")
            ),
        )
    assert exc.value.code == "amount_differs"
    ref = _ref()
    F.call(
        school,
        "accountant",
        fees.settle_financed_payment,
        financed.id,
        ManualSettlementIn(settlement_date=F.today(), reference=ref, amount=Decimal("3500.00")),
    )
    other = _financed(school, F.account(school))
    with pytest.raises(Conflict) as exc:
        F.call(
            school,
            "accountant",
            fees.settle_financed_payment,
            other.id,
            ManualSettlementIn(settlement_date=F.today(), reference=ref, amount=Decimal("3500.00")),
        )
    assert exc.value.code == "settlement_recorded"


@pytest.mark.db
def test_FR_FEE_170_lines_paid_another_way_are_not_settled(school: Any) -> None:
    account = F.account(school)
    financed = _financed(school, account)
    F.issue(school, account, "3000.00")  # the clerk took cash for the same term meanwhile
    with pytest.raises(Conflict) as exc:
        F.call(
            school,
            "accountant",
            fees.settle_financed_payment,
            financed.id,
            ManualSettlementIn(
                settlement_date=F.today(), reference=_ref(), amount=Decimal("3500.00")
            ),
        )
    assert exc.value.code == "exceeds_due"


# --- settlement report upload and review (FR-FEE-167, FR-FEE-171) ---------------------------------


@pytest.mark.db
def test_FR_FEE_167_upload_posts_exact_matches_and_queues_the_rest(
    school: Any, admin_engine: Engine
) -> None:
    partner = _partner(school)
    by_admission = F.account(school)
    by_ref = F.account(school)
    wrong_amount = F.account(school)
    _financed(school, by_admission)
    loan = "LN-" + _ref()
    _financed(school, by_ref, partner_ref=loan)
    _financed(school, wrong_amount)
    refs = [_ref() for _ in range(4)]
    rows = [
        [_day(), refs[0], _admission(admin_engine, by_admission), "", "3400.00", "100.00"],
        [_day(), refs[1], "", loan.lower(), "3500.00", ""],
        [_day(), refs[2], _admission(admin_engine, wrong_amount), "", "3000.00", "0"],
        [_day(), refs[3], "F/NOSUCH9", "", "1000.00", "0"],
    ]
    out = _upload(school, admin_engine, partner, rows)
    assert out.settlement.line_count == 4
    assert out.settlement.posted_count == 2
    assert out.settlement.review_count == 2
    reasons = {line.reference: line.review_reason for line in out.lines}
    assert reasons[refs[2]] == "amount_differs"
    assert reasons[refs[3]] == "no_student"
    assert all(line.receipt_id for line in out.lines if line.status == "posted")
    review = F.call(school, "accountant", fees.financing_review_queue)
    queued = {line.reference: line for line in review.lines}
    assert {refs[2], refs[3]} <= set(queued)
    assert any(c.amount == Decimal("3500.00") for c in queued[refs[2]].candidates)

    # Idempotent: the same report again posts nothing new.
    receipts_before = F.scalar(
        admin_engine,
        "SELECT count(*) FROM fin.receipts WHERE tenant_id = :t AND mode = 'financing'",
        t=school.tenant_id,
    )
    again = _upload(school, admin_engine, partner, rows)
    assert again.settlement.duplicate_count == 4
    assert again.settlement.posted_count == 0
    assert again.lines == []
    assert receipts_before == F.scalar(
        admin_engine,
        "SELECT count(*) FROM fin.receipts WHERE tenant_id = :t AND mode = 'financing'",
        t=school.tenant_id,
    )
    # The file was deleted once read.
    assert _audits(admin_engine, school.tenant_id, "fee.financing.settlement_read")


@pytest.mark.db
def test_FR_FEE_171_review_match_checks_amount_and_ignore_takes_a_reason(
    school: Any, admin_engine: Engine
) -> None:
    partner = _partner(school)
    account = F.account(school)
    financed = _financed(school, account)
    exact, short = _ref(), _ref()
    out = _upload(
        school,
        admin_engine,
        partner,
        [
            [_day(), exact, "F/NOSUCH8", "", "3450.00", "50.00"],
            [_day(), short, "F/NOSUCH7", "", "100.00", "0"],
        ],
    )
    lines = {line.reference: line for line in out.lines}
    with pytest.raises(Conflict) as exc:
        F.call(
            school,
            "accountant",
            fees.match_financing_line,
            lines[short].id,
            LineMatchIn(financed_payment_id=financed.id),
        )
    assert exc.value.code == "amount_differs"
    matched = F.call(
        school,
        "accountant",
        fees.match_financing_line,
        lines[exact].id,
        LineMatchIn(financed_payment_id=financed.id),
    )
    assert matched.status == "posted"
    assert matched.receipt_number
    ignored = F.call(
        school,
        "accountant",
        fees.ignore_financing_line,
        lines[short].id,
        LineIgnoreIn(reason="not_a_fee"),
    )
    assert ignored.status == "ignored"
    with pytest.raises(Conflict):
        F.call(
            school,
            "accountant",
            fees.ignore_financing_line,
            lines[short].id,
            LineIgnoreIn(reason="other"),
        )
    with admin_engine.begin() as c, pytest.raises(DBAPIError, match=r"frozen|never edited"):
        c.execute(
            text("UPDATE fin.financing_settlement_lines SET amount = 1 WHERE id = :i"),
            {"i": lines[exact].id},
        )


# --- clawback and refunds (FR-FEE-172, FR-FEE-173) ------------------------------------------------


@pytest.mark.db
def test_FR_FEE_172_clawback_goes_through_the_cancellation_maker_checker(
    school: Any, admin_engine: Engine
) -> None:
    account = F.account(school)
    financed = _financed(school, account)
    settled = F.call(
        school,
        "accountant",
        fees.settle_financed_payment,
        financed.id,
        ManualSettlementIn(
            settlement_date=F.today(),
            reference=_ref(),
            amount=Decimal("3300.00"),
            deduction=Decimal("200.00"),
        ),
    )
    # FR-FEE-173: never refunded to the parent.
    with pytest.raises(Conflict) as exc:
        F.call(
            school,
            "accountant",
            fees.request_refund,
            settled.receipt_id,
            RefundCreate(amount=Decimal("100.00"), mode="cash", reason="Synthetic refund reason"),
        )
    assert exc.value.code == "refund_through_partner"
    request = F.call(
        school,
        "accountant",
        fees.clawback_financed_payment,
        financed.id,
        ClawbackIn(reason="Partner reversed the synthetic settlement"),
    )
    assert request.reason_code == "financing_clawback"
    assert request.status == "pending"
    still = F.call(school, "accountant", fees.get_financed_payment, financed.id)
    assert still.status == "settled", "nothing changes until another person approves"
    F.call(
        school,
        "accountant",
        fees.approve_cancellation,
        request.id,
        DecisionIn(),
        expected_version=None,
        person=school.people["accountant2"],
    )
    after = F.call(school, "accountant", fees.get_financed_payment, financed.id)
    assert after.status == "clawed_back"
    with admin_engine.connect() as c:
        cost = c.execute(
            text(
                "SELECT entry_kind, amount FROM fin.financing_cost_entries WHERE receipt_id = :r "
                "ORDER BY posted_at"
            ),
            {"r": settled.receipt_id},
        ).all()
        assert [(k, a) for k, a in cost] == [
            ("subvention", Decimal("200.00")),
            ("subvention_reversal", Decimal("-200.00")),
        ]
        reversed_: Any = c.execute(
            text(
                "SELECT sum(amount) FROM fin.ledger_entries WHERE receipt_id = :r "
                "AND entry_kind = 'payment_reversal'"
            ),
            {"r": settled.receipt_id},
        ).scalar_one()
        assert reversed_ == Decimal("3500.00")


@pytest.mark.db
def test_FR_FEE_172_clawback_reason_only_for_financing_receipts(school: Any) -> None:
    from app.fees.schemas import CancellationRequest

    receipt = F.issue(school, F.account(school), "10.00")
    with pytest.raises(Conflict) as exc:
        F.call(
            school,
            "accountant",
            fees.request_cancellation,
            receipt.id,
            CancellationRequest(reason_code="financing_clawback", reason="Synthetic reason here"),
        )
    assert exc.value.code == "not_a_financing_receipt"


# --- report and Tally (FR-FEE-174..176, FR-FEE-178) -----------------------------------------------


@pytest.mark.db
def test_FR_FEE_174_report_totals_financed_cost_and_unmatched(school: Any) -> None:
    before = F.call(school, "accountant", fees.financing_report, date_from=None, date_to=None)
    financed = _financed(school, F.account(school))
    F.call(
        school,
        "accountant",
        fees.settle_financed_payment,
        financed.id,
        ManualSettlementIn(
            settlement_date=F.today(),
            reference=_ref(),
            amount=Decimal("3400.00"),
            deduction=Decimal("100.00"),
        ),
    )
    after = F.call(school, "accountant", fees.financing_report, date_from=None, date_to=None)
    assert len(after.months) == 12
    assert after.financed - before.financed == Decimal("3500.00")
    assert after.received - before.received == Decimal("3400.00")
    assert after.subvention - before.subvention == Decimal("100.00")
    month = f"{F.today():%Y-%m}"
    assert any(m.month == month and m.settled_count >= 1 for m in after.months)
    name, csv_text = F.call(
        school, "accountant", fees.financing_report_csv, date_from=None, date_to=None
    )
    assert name.startswith("fee-financing-")
    assert "financing_cost" in csv_text
    with pytest.raises(ValidationFailed):
        F.call(
            school,
            "accountant",
            fees.financing_report,
            date_from=dt.date(2020, 1, 1),
            date_to=F.today(),
        )


@pytest.mark.db
def test_FR_FEE_178_tally_feed_carries_the_financing_cost(school: Any) -> None:
    financed = _financed(school, F.account(school))
    settled = F.call(
        school,
        "accountant",
        fees.settle_financed_payment,
        financed.id,
        ManualSettlementIn(
            settlement_date=F.today(),
            reference=_ref(),
            amount=Decimal("3380.00"),
            deduction=Decimal("120.00"),
        ),
    )
    with F.tenant_session(school.tenant_id) as s:
        feed = tally_feed.tally_feed(s, F.today(), F.today(), demand=False)
    mine = [v for v in feed.cash if v.id == settled.receipt_id]
    assert len(mine) == 1
    assert mine[0].mode == "financing"
    assert mine[0].amount == Decimal("3500.00")
    assert mine[0].deduction == Decimal("120.00")
