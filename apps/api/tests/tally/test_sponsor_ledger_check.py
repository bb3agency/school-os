"""Sponsor ledgers in the ledger-vs-Tally check (wave F10; US-4801; FR-TALLY-036..045; lead
default: with ``sponsor_party`` ``sponsor`` the sponsor's receipts are compared on the sponsor's
ledger and left out of the student's side). Synthetic data only; each test makes its own school.
"""

from __future__ import annotations

import importlib.util
import sys
import uuid
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.core.db import tenant_session
from app.fees import service as fees
from app.fees.schemas import DecisionIn
from app.fees.sponsor_schemas import SponsorIn, SponsorPaymentIn, SponsorshipCreate

from .conftest import T

pytestmark = pytest.mark.db

BASE = "/api/v1/tally/vouchers"
SPONSOR = "Synthetic Seva Trust"
FAMILY = "Synthetica Sponsored 9A"


def _load(name: str, path: Path) -> ModuleType:
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


F = _load("sos_test_fees_support", Path(__file__).resolve().parents[1] / "fees" / "support.py")


def _school(admin: Engine) -> Any:
    F.install()
    school = T.fresh_school(admin, flag=True)
    F.enable(admin, school.tenant_id)
    return school


def _mapping(**extra: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "party_mode": "student",
        "receivable_ledger": "Fee receivable",
        "mode_ledgers": {"cash": "Cash", "bank_transfer": "SBI Current A/c"},
    }
    body.update(extra)
    return body


def _student_of(school: Any, account_id: uuid.UUID) -> uuid.UUID:
    with tenant_session(school.tenant_id) as s:
        value: object = s.execute(
            text("SELECT student_id FROM fin.student_fee_accounts WHERE id = :a"),
            {"a": account_id},
        ).scalar_one()
    return uuid.UUID(str(value))


def _sponsored(school: Any) -> tuple[uuid.UUID, uuid.UUID]:
    """A student charged 9000, paid 1000 by a sponsor and 200 by the family: (sponsor id,
    student id). SchoolOS says the student owes 7800."""
    setup = F.ensure_setup(school)
    sponsor = F.call(
        school,
        "accountant",
        fees.create_sponsor,
        SponsorIn(name=SPONSOR, sponsor_type="trust"),
    ).id
    account = F.account(school)
    pending = F.call(
        school,
        "office_admin",
        fees.request_sponsorship,
        account,
        SponsorshipCreate(
            sponsor_id=sponsor,
            basis="percent",
            value=Decimal("100"),
            reason="Synthetic scholarship for the tests",
            head_ids=[setup.tui],
        ),
    )
    F.call(
        school,
        "accountant",
        fees.approve_sponsorship,
        pending.id,
        DecisionIn(),
        expected_version=None,
    )
    F.install()
    F.call(
        school,
        "office_staff",
        fees.record_sponsor_payment,
        SponsorPaymentIn(
            sponsor_id=sponsor,
            amount=Decimal("1000.00"),
            mode="bank_transfer",
            mode_details={"reference": "NEFT" + uuid.uuid4().hex[:10]},
        ),
    )
    F.issue(school, account, "200.00")
    return sponsor, _student_of(school, account)


def _party(admin: Engine, school: Any, ledger: str, balance: str) -> uuid.UUID:
    party: uuid.UUID = T.seed_party(
        admin, school.tenant_id, school.people["owner"].user_id, ledger=ledger
    )
    _set_balance(admin, party, balance)
    return party


def _set_balance(admin: Engine, party_id: uuid.UUID, balance: str) -> None:
    with admin.begin() as c:
        c.execute(
            text("UPDATE ops.tally_parties SET closing_balance = :b, as_of = :d WHERE id = :p"),
            {"b": Decimal(balance), "d": F.today(), "p": party_id},
        )


def _check(api: Any, school: Any) -> dict[str, Any]:
    res = api.call(school.people["accountant"], "GET", f"{BASE}/check")
    assert res.status_code == 200, res.text
    out: dict[str, Any] = res.json()
    return out


def test_FR_TALLY_036_sponsor_ledgers_are_compared_and_students_leave_them_out(
    api: Any, admin_engine: Engine
) -> None:
    school = _school(admin_engine)
    accountant = school.people["accountant"]
    _sponsor, sid = _sponsored(school)
    family = _party(admin_engine, school, FAMILY, "8800.00")  # 9000 - the family's 200
    T.seed_link(admin_engine, school.tenant_id, family, sid, school.people["owner"].user_id)
    trust = _party(admin_engine, school, SPONSOR, "-1000.00")  # the sponsor's receipt (credit)
    assert api.call(accountant, "PUT", f"{BASE}/settings", json=_mapping()).status_code == 200

    out = _check(api, school)
    assert out["sponsor_party"] == "sponsor"
    assert out["compared"] == 2, out
    assert out["differing"] == 0, out
    assert out["sponsor_ledgers"] == 1
    assert Decimal(out["sponsor_share"]) == Decimal("1000.00")
    assert Decimal(out["tally_total"]) == Decimal("7800.00")
    assert Decimal(out["schoolos_total"]) == Decimal("7800.00")

    # FR-TALLY-038: a sponsor ledger that differs is listed as a sponsor row.
    _set_balance(admin_engine, trust, "-900.00")
    out = _check(api, school)
    (row,) = out["rows"]
    assert row["kind"] == "sponsor"
    assert row["ledger_name"] == SPONSOR
    assert row["state"] == "differs"
    assert Decimal(row["schoolos_balance"]) == Decimal("-1000.00")
    assert Decimal(row["difference"]) == Decimal("100.00")
    assert row["students"] == 1


def test_FR_TALLY_039_a_mapped_sponsor_ledger_missing_in_tally(
    api: Any, admin_engine: Engine
) -> None:
    school = _school(admin_engine)
    accountant = school.people["accountant"]
    sponsor, sid = _sponsored(school)
    family = _party(admin_engine, school, FAMILY, "8800.00")
    T.seed_link(admin_engine, school.tenant_id, family, sid, school.people["owner"].user_id)
    mapped = _mapping(sponsor_ledgers={str(sponsor): "Seva Trust (Scholarships)"})
    assert api.call(accountant, "PUT", f"{BASE}/settings", json=mapped).status_code == 200
    out = _check(api, school)
    (row,) = out["rows"]
    assert row["kind"] == "sponsor"
    assert row["ledger_name"] == "Seva Trust (Scholarships)"
    assert row["state"] == "missing_in_tally"
    assert row["tally_balance"] is None
    assert Decimal(row["difference"]) == Decimal("1000.00")


def test_FR_TALLY_040_sponsor_party_student_compares_the_family_ledger_only(
    api: Any, admin_engine: Engine
) -> None:
    school = _school(admin_engine)
    accountant = school.people["accountant"]
    _sponsor, sid = _sponsored(school)
    family = _party(admin_engine, school, FAMILY, "7800.00")  # the sponsor's receipt included
    T.seed_link(admin_engine, school.tenant_id, family, sid, school.people["owner"].user_id)
    _party(admin_engine, school, SPONSOR, "-1000.00")
    body = _mapping(sponsor_party="student")
    assert api.call(accountant, "PUT", f"{BASE}/settings", json=body).status_code == 200
    out = _check(api, school)
    assert out["sponsor_party"] == "student"
    assert out["compared"] == 1
    assert out["differing"] == 0
    assert out["sponsor_ledgers"] == 0
    assert Decimal(out["sponsor_share"]) == Decimal("0")


def test_FR_TALLY_041_receivable_mode_leaves_the_sponsor_share_out(
    api: Any, admin_engine: Engine
) -> None:
    school = _school(admin_engine)
    accountant = school.people["accountant"]
    _sponsored(school)
    _party(admin_engine, school, "Fee receivable", "8800.00")
    _party(admin_engine, school, SPONSOR, "-1000.00")
    body = _mapping(party_mode="receivable")
    assert api.call(accountant, "PUT", f"{BASE}/settings", json=body).status_code == 200
    out = _check(api, school)
    assert out["compared"] == 2, out
    assert out["differing"] == 0, out
    kinds = {r["kind"] for r in out["rows"]}
    assert kinds == set()


def test_FR_TALLY_042_authz_and_other_schools(api: Any, admin_engine: Engine) -> None:
    school = _school(admin_engine)
    _sponsored(school)
    _party(admin_engine, school, SPONSOR, "-900.00")
    # finance.read school-wide only.
    assert api.call(school.people["office_staff"], "GET", f"{BASE}/check").status_code == 403
    # Another school never sees this school's sponsors or ledgers.
    other = _school(admin_engine)
    out = _check(api, other)
    assert out["compared"] == 0
    assert out["sponsor_ledgers"] == 0
    assert SPONSOR not in str(out)
