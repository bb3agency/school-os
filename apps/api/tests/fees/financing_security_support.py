"""Fee financing routes for the security suites (authorization matrix, BOLA): request builders
for school A and financing objects of school B, created through the real services (ADR-0063;
FR-FEE-160..179; synthetic data only).

Loaded by path from ``tests/security/test_authz_matrix.py`` and ``tests/security/test_bola.py``.
Fees are switched on for a school only around each call, as for the other fee routes; fee
financing (the school's own switch, default off) is switched on once per school here.
"""

from __future__ import annotations

import importlib.util
import secrets
import sys
import uuid
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from typing import Any

from sqlalchemy import Engine

from app.fees import service as fees
from app.fees.financing_schemas import (
    FinancedPaymentIn,
    FinancingSettingsIn,
    ManualSettlementIn,
    PartnerIn,
    SettlementImportIn,
)
from app.fees.schemas import AllocationIn

_HERE = Path(__file__).resolve()


def _load(name: str, path: Path) -> ModuleType:
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


F = _load("sos_test_fees_support", _HERE.with_name("support.py"))
U = _load("sos_test_fees_upi_support", _HERE.with_name("upi_support.py"))
S = _load("sos_test_fees_security_support", _HERE.with_name("security_support.py"))

Request = tuple[str, dict[str, Any] | None, dict[str, str]]
Builder = Callable[[Any, str, Engine], Request]
HEADER = ["Settlement Date", "Settlement Reference", "Admission No", "Loan ID", "Net Amount", "MDR"]
ONE = Decimal("1.00")


def _ref() -> str:
    # Never 12 digits in a row: a Verhoeff-valid run would be refused as an Aadhaar number.
    return f"MX-{secrets.token_hex(4)}-{secrets.token_hex(3)}".upper()


def switch_on(school: Any, admin: Engine) -> None:
    """Fee financing on for ``school`` (its own switch; the fee gate must be on around this)."""
    S.ensure_people(admin, school)
    current = F.call(school, "accountant", fees.get_financing_settings)
    if not current.enabled:
        F.call(
            school,
            "accountant",
            fees.put_financing_settings,
            FinancingSettingsIn(enabled=True),
            expected_version=current.version if current.configured else None,
        )


def _partner(school: Any, admin: Engine) -> uuid.UUID:
    if "financing_matrix_partner" not in school.ids:
        switch_on(school, admin)
        found = [
            p
            for p in F.call(school, "accountant", fees.list_financing_partners)
            if p.partner_key == "grayquest"
        ]
        school.ids["financing_matrix_partner"] = (
            found[0].id
            if found
            else F.call(
                school,
                "accountant",
                fees.create_financing_partner,
                PartnerIn(partner_key="grayquest", settlement_account_ref="Synthetic account"),
            ).id
        )
    value: uuid.UUID = school.ids["financing_matrix_partner"]
    return value


def _allocations(school: Any) -> list[AllocationIn]:
    return [AllocationIn(instalment_no=1, head_id=F.ensure_setup(school).tui, amount=ONE)]


def _financed(school: Any, admin: Engine) -> Any:
    """A fresh awaiting financed payment of 1.00 on a fresh account."""
    partner = _partner(school, admin)
    return F.call(
        school,
        "accountant",
        fees.create_financed_payment,
        F.account(school),
        FinancedPaymentIn(partner_id=partner, allocations=_allocations(school)),
    )


def _settled(school: Any, admin: Engine) -> Any:
    row = _financed(school, admin)
    return F.call(
        school,
        "accountant",
        fees.settle_financed_payment,
        row.id,
        ManualSettlementIn(settlement_date=F.today(), reference=_ref(), amount=ONE),
    )


def _report(rows: list[list[Any]]) -> bytes:
    data: bytes = U.csv_bytes([HEADER, *rows])
    return data


def _review_line(school: Any, admin: Engine) -> uuid.UUID:
    """A fresh settlement line waiting for review (no student with that admission number)."""
    partner = _partner(school, admin)
    doc = U.upload(admin, school, _report([[_day(), _ref(), "F/NOBODY", "", "1.00", "0"]]))
    ctx = F.ctx(school, school.people["accountant"], "accountant")
    out = fees.import_financing_settlements(
        ctx, SettlementImportIn(partner_id=partner, document_id=doc)
    )
    value: uuid.UUID = out.lines[0].id
    return value


def _day() -> str:
    value: str = F.today().strftime("%d/%m/%Y")
    return value


def _shared(w: Any, admin: Engine) -> dict[str, uuid.UUID]:
    if "financing_matrix" not in w.a.ids:
        switch_on(w.a, admin)
        financed = _financed(w.a, admin)
        partner = _partner(w.a, admin)
        doc = U.upload(admin, w.a, _report([[_day(), _ref(), "F/NOBODY", "", "2.00", "0"]]))
        ctx = F.ctx(w.a, w.a.people["accountant"], "accountant")
        imported = fees.import_financing_settlements(
            ctx, SettlementImportIn(partner_id=partner, document_id=doc)
        )
        w.a.ids["financing_matrix"] = {
            "account": financed.account_id,
            "financed": financed.id,
            "import": imported.settlement.id,
        }
    value: dict[str, uuid.UUID] = w.a.ids["financing_matrix"]
    return value


def _upload_request(w: Any, r: str, a: Engine) -> Request:
    """A fresh report uploaded by the caller (only one's own upload is read)."""
    partner = _partner(w.a, a)
    person = w.person(r)
    doc = F.D.make_document(
        a,
        w.a.tenant_id,
        person.user_id,
        acl=[("membership", str(person.membership_id))],
        purpose="import_file",
        doc_type="import_file",
        data=_report([[_day(), _ref(), "F/NOBODY", "", "3.00", "0"]]),
        mime_type="text/csv",
        ext="csv",
    )
    body = {"partner_id": str(partner), "document_id": str(doc)}
    return "/api/v1/fees/financing/settlements", body, {}


def matrix_specs() -> dict[tuple[str, str], Builder]:
    """One builder per fee financing route (school A). Writes get fresh objects each call."""

    def g(path: Callable[[Any, Engine], str]) -> Builder:
        return lambda w, r, a: (path(w, a), None, {})

    def settings_put(w: Any, r: str, a: Engine) -> Request:
        switch_on(w.a, a)
        version = F.call(w.a, "accountant", fees.get_financing_settings).version
        return "/api/v1/fees/financing/settings", {"enabled": True}, {"If-Match": f'W/"{version}"'}

    def partner_post(w: Any, r: str, a: Engine) -> Request:
        switch_on(w.a, a)
        body = {"partner_key": "other", "display_name": f"Synthetic Partner {uuid.uuid4().hex[:8]}"}
        return "/api/v1/fees/financing/partners", body, {}

    def partner_patch(w: Any, r: str, a: Engine) -> Request:
        return f"/api/v1/fees/financing/partners/{_partner(w.a, a)}", {"active": True}, {}

    def financed_post(w: Any, r: str, a: Engine) -> Request:
        partner = _partner(w.a, a)
        body = {
            "partner_id": str(partner),
            "allocations": [
                {"instalment_no": 1, "head_id": str(F.ensure_setup(w.a).tui), "amount": "1.00"}
            ],
        }
        return f"/api/v1/fees/accounts/{F.account(w.a)}/financed-payments", body, {}

    def withdraw(w: Any, r: str, a: Engine) -> Request:
        row = _financed(w.a, a)
        body = {"reason_code": "loan_not_approved"}
        return f"/api/v1/fees/financed-payments/{row.id}/withdraw", body, {}

    def settle(w: Any, r: str, a: Engine) -> Request:
        row = _financed(w.a, a)
        body = {"settlement_date": F.today().isoformat(), "reference": _ref(), "amount": "1.00"}
        return f"/api/v1/fees/financed-payments/{row.id}/settlement", body, {}

    def clawback(w: Any, r: str, a: Engine) -> Request:
        row = _settled(w.a, a)
        body = {"reason": "Synthetic partner clawback reason"}
        return f"/api/v1/fees/financed-payments/{row.id}/clawback", body, {}

    def match(w: Any, r: str, a: Engine) -> Request:
        line = _review_line(w.a, a)
        row = _financed(w.a, a)
        body = {"financed_payment_id": str(row.id)}
        return f"/api/v1/fees/financing/settlement-lines/{line}/match", body, {}

    def ignore(w: Any, r: str, a: Engine) -> Request:
        line = _review_line(w.a, a)
        return f"/api/v1/fees/financing/settlement-lines/{line}/ignore", {"reason": "other"}, {}

    return {
        ("GET", "/api/v1/fees/financing/settings"): g(
            lambda w, a: "/api/v1/fees/financing/settings"
        ),
        ("PUT", "/api/v1/fees/financing/settings"): settings_put,
        ("GET", "/api/v1/fees/financing/partners"): g(
            lambda w, a: "/api/v1/fees/financing/partners"
        ),
        ("POST", "/api/v1/fees/financing/partners"): partner_post,
        ("PATCH", "/api/v1/fees/financing/partners/{partner_id}"): partner_patch,
        ("GET", "/api/v1/fees/accounts/{account_id}/financed-payments"): g(
            lambda w, a: f"/api/v1/fees/accounts/{_shared(w, a)['account']}/financed-payments"
        ),
        ("POST", "/api/v1/fees/accounts/{account_id}/financed-payments"): financed_post,
        ("GET", "/api/v1/fees/financed-payments"): g(
            lambda w, a: "/api/v1/fees/financed-payments"
        ),
        ("GET", "/api/v1/fees/financed-payments/{financed_payment_id}"): g(
            lambda w, a: f"/api/v1/fees/financed-payments/{_shared(w, a)['financed']}"
        ),
        ("POST", "/api/v1/fees/financed-payments/{financed_payment_id}/withdraw"): withdraw,
        ("POST", "/api/v1/fees/financed-payments/{financed_payment_id}/settlement"): settle,
        ("POST", "/api/v1/fees/financed-payments/{financed_payment_id}/clawback"): clawback,
        ("POST", "/api/v1/fees/financing/settlements"): _upload_request,
        ("GET", "/api/v1/fees/financing/settlements"): g(
            lambda w, a: "/api/v1/fees/financing/settlements"
        ),
        ("GET", "/api/v1/fees/financing/settlements/{settlement_import_id}"): g(
            lambda w, a: f"/api/v1/fees/financing/settlements/{_shared(w, a)['import']}"
        ),
        ("GET", "/api/v1/fees/financing/review"): g(lambda w, a: "/api/v1/fees/financing/review"),
        ("POST", "/api/v1/fees/financing/settlement-lines/{settlement_line_id}/match"): match,
        ("POST", "/api/v1/fees/financing/settlement-lines/{settlement_line_id}/ignore"): ignore,
        ("GET", "/api/v1/fees/reports/financing"): g(lambda w, a: "/api/v1/fees/reports/financing"),
        ("GET", "/api/v1/fees/reports/financing.csv"): g(
            lambda w, a: "/api/v1/fees/reports/financing.csv"
        ),
    }


MATRIX_CREATES = frozenset(
    {
        "/api/v1/fees/financing/partners",
        "/api/v1/fees/accounts/{account_id}/financed-payments",
        "/api/v1/fees/financed-payments/{financed_payment_id}/settlement",
        "/api/v1/fees/financed-payments/{financed_payment_id}/clawback",
        "/api/v1/fees/financing/settlements",
    }
)


# --- BOLA: financing objects of school B ------------------------------------------------------------

_B: dict[uuid.UUID, dict[str, uuid.UUID]] = {}


def b_objects(admin: Engine, w: Any) -> dict[str, uuid.UUID]:
    """A partner, a financed payment, a settlement upload and one of its lines in school B;
    fee financing is also switched on in school A so the routes reach their lookups."""
    found = _B.get(w.b.tenant_id)
    if found is not None:
        return found
    S.ensure_people(admin, w.a)
    S.ensure_people(admin, w.b)
    with F.fees_on(admin, w.a.tenant_id):
        switch_on(w.a, admin)
    with F.fees_on(admin, w.b.tenant_id):
        financed = _financed(w.b, admin)
        line = _review_line(w.b, admin)
        with F.tenant_session(w.b.tenant_id) as s:
            from sqlalchemy import text

            import_id = s.execute(
                text("SELECT import_id FROM fin.financing_settlement_lines WHERE id = :i"),
                {"i": line},
            ).scalar_one()
    value = {
        "partner_id": _partner(w.b, admin),
        "financed_payment_id": financed.id,
        "settlement_import_id": uuid.UUID(str(import_id)),
        "settlement_line_id": line,
    }
    _B[w.b.tenant_id] = value
    return value


BOLA_BODIES: dict[tuple[str, str], dict[str, Any] | None] = {
    ("PATCH", "/api/v1/fees/financing/partners/{partner_id}"): {"active": True},
    ("POST", "/api/v1/fees/accounts/{account_id}/financed-payments"): {
        "partner_id": "01920000-0000-7000-8000-000000000001",
        "allocations": [{"instalment_no": 1, "head_id": None, "amount": "1.00"}],
    },
    ("POST", "/api/v1/fees/financed-payments/{financed_payment_id}/withdraw"): {
        "reason_code": "loan_not_approved"
    },
    ("POST", "/api/v1/fees/financed-payments/{financed_payment_id}/settlement"): {
        "settlement_date": "2026-11-01",
        "reference": "BOLA0001",
        "amount": "1.00",
    },
    ("POST", "/api/v1/fees/financed-payments/{financed_payment_id}/clawback"): {
        "reason": "Synthetic partner clawback reason"
    },
    ("POST", "/api/v1/fees/financing/settlement-lines/{settlement_line_id}/match"): {
        "financed_payment_id": "01920000-0000-7000-8000-000000000001"
    },
    ("POST", "/api/v1/fees/financing/settlement-lines/{settlement_line_id}/ignore"): {
        "reason": "other"
    },
}
