"""Sponsor receipts in the Tally voucher export (wave F9; US-4503; FR-TALLY-031..035; lead
default: the sponsor is the party). Synthetic data only; each test makes its own school."""

from __future__ import annotations

import importlib.util
import sys
import uuid
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from typing import Any
from xml.dom import minidom

import pytest
from sqlalchemy import Engine

from app.fees import service as fees
from app.fees.schemas import DecisionIn
from app.fees.sponsor_schemas import SponsorIn, SponsorPaymentIn, SponsorshipCreate

from .conftest import T

pytestmark = pytest.mark.db

BASE = "/api/v1/tally/vouchers"
SPONSOR = "Synthetic Seva Trust"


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
    school = T.fresh_school(admin, flag=False)
    F.enable(admin, school.tenant_id)
    return school


def _mapping(**extra: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "party_mode": "receivable",
        "receivable_ledger": "Fee receivable",
        "mode_ledgers": {"cash": "Cash", "bank_transfer": "SBI Current A/c"},
    }
    body.update(extra)
    return body


def _period() -> dict[str, str]:
    day = F.today().isoformat()
    return {"period_from": day, "period_to": day}


def _sponsor_receipt(school: Any) -> tuple[uuid.UUID, uuid.UUID]:
    """A sponsor that pays a student's tuition: (sponsor id, receipt id)."""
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
    out = F.call(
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
    F.issue(school, account, "200.00")  # the family's own payment, same day
    F.call(school, "accountant", fees.close_day, F.today())
    return sponsor, out.receipts[0].receipt_id


def _vouchers(body: bytes) -> list[Any]:
    doc = minidom.parseString(body)  # noqa: S318 - SchoolOS's own output, parsed to assert on it
    return list(doc.getElementsByTagName("VOUCHER"))


def _party(el: Any) -> str:
    value: str = el.getElementsByTagName("PARTYLEDGERNAME")[0].firstChild.data
    return value


def _narration(el: Any) -> str:
    value: str = el.getElementsByTagName("NARRATION")[0].firstChild.data
    return value


def test_FR_TALLY_031_a_sponsor_receipt_names_the_sponsor_by_default(
    api: Any, admin_engine: Engine
) -> None:
    school = _school(admin_engine)
    accountant = school.people["accountant"]
    sponsor, _ = _sponsor_receipt(school)
    defaults = api.call(accountant, "GET", f"{BASE}/settings").json()
    assert defaults["sponsor_party"] == "sponsor"
    listed = {s["sponsor_id"]: s for s in defaults["sponsors"]}
    assert listed[str(sponsor)]["ledger"] is None
    assert listed[str(sponsor)]["default_ledger"] == SPONSOR

    assert api.call(accountant, "PUT", f"{BASE}/settings", json=_mapping()).status_code == 200
    preview = api.call(accountant, "GET", f"{BASE}/preview", params=_period()).json()
    assert preview["ready"] is True, preview
    assert preview["sponsor_vouchers"] == 1
    res = api.call(accountant, "POST", f"{BASE}/export", json=_period())
    assert res.status_code == 200, res.text
    parties = sorted(_party(v) for v in _vouchers(res.content))
    assert parties == ["Fee receivable", SPONSOR]
    sponsored = next(v for v in _vouchers(res.content) if _party(v) == SPONSOR)
    assert f"paid by {SPONSOR} for" in _narration(sponsored)


def test_FR_TALLY_032_a_mapped_ledger_and_the_family_choice(api: Any, admin_engine: Engine) -> None:
    school = _school(admin_engine)
    accountant = school.people["accountant"]
    sponsor, _ = _sponsor_receipt(school)
    mapped = _mapping(sponsor_ledgers={str(sponsor): "Seva Trust (Scholarships)"})
    saved = api.call(accountant, "PUT", f"{BASE}/settings", json=mapped)
    assert saved.status_code == 200, saved.text
    assert {s["sponsor_id"]: s["ledger"] for s in saved.json()["sponsors"]}[
        str(sponsor)
    ] == "Seva Trust (Scholarships)"
    res = api.call(accountant, "POST", f"{BASE}/export", json=_period())
    assert res.status_code == 200, res.text
    assert sorted(_party(v) for v in _vouchers(res.content)) == [
        "Fee receivable",
        "Seva Trust (Scholarships)",
    ]
    events = T.audit_actions(admin_engine, school.tenant_id, "tally.export_settings.updated")
    assert events[-1]["summary"]["sponsors_mapped"] == 1

    # ``student``: the family's party, as before wave F9 (FR-TALLY-033).
    family = _mapping(sponsor_party="student")
    assert api.call(accountant, "PUT", f"{BASE}/settings", json=family).status_code == 200
    preview = api.call(accountant, "GET", f"{BASE}/preview", params=_period()).json()
    assert preview["sponsor_vouchers"] == 0
    again = api.call(
        accountant, "POST", f"{BASE}/export", json={**_period(), "include_exported": True}
    )
    assert again.status_code == 200, again.text
    assert {_party(v) for v in _vouchers(again.content)} == {"Fee receivable"}


def test_FR_TALLY_034_unknown_sponsor_ids_are_refused(api: Any, admin_engine: Engine) -> None:
    school = _school(admin_engine)
    accountant = school.people["accountant"]
    res = api.call(
        accountant,
        "PUT",
        f"{BASE}/settings",
        json=_mapping(sponsor_ledgers={str(uuid.uuid4()): "Somebody"}),
    )
    assert res.status_code == 422
    assert res.json()["errors"][0]["code"] == "unknown_sponsor"
