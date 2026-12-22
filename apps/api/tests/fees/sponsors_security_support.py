"""Sponsor and scheme payer routes for the security suites (authorization matrix, BOLA): request
builders for school A and sponsor objects of school B, created through the real services (FM-11;
FR-FEE-200..225; synthetic data only).

Loaded by path from ``tests/security/test_authz_matrix.py`` and ``tests/security/test_bola.py``.
Fees are switched on for a school only around each call, as for the other fee routes.
"""

from __future__ import annotations

import importlib.util
import sys
import uuid
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from typing import Any

from sqlalchemy import Engine

from app.fees import service as fees
from app.fees.schemas import DecisionIn
from app.fees.sponsor_schemas import SponsorIn, SponsorPaymentIn, SponsorshipCreate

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
S = _load("sos_test_fees_security_support", _HERE.with_name("security_support.py"))

Request = tuple[str, dict[str, Any] | None, dict[str, str]]
Builder = Callable[[Any, str, Engine], Request]
REASON = "Synthetic matrix sponsorship reason"
REQUESTERS = ("principal", "office_admin", "accountant")


def _idem() -> dict[str, str]:
    return {"Idempotency-Key": uuid.uuid4().hex}


def _sponsor(school: Any, admin: Engine) -> uuid.UUID:
    if "sponsor_matrix_sponsor" not in school.ids:
        S.ensure_people(admin, school)
        school.ids["sponsor_matrix_sponsor"] = F.call(
            school,
            "accountant",
            fees.create_sponsor,
            SponsorIn(name=f"Synthetic Matrix Trust {uuid.uuid4().hex[:8]}", sponsor_type="trust"),
        ).id
    value: uuid.UUID = school.ids["sponsor_matrix_sponsor"]
    return value


def _pending(school: Any, admin: Engine, role: str = "office_admin") -> Any:
    """A fresh pending 10 % sponsorship of a fresh account, requested by ``role``."""
    sponsor = _sponsor(school, admin)
    return F.call(
        school,
        role,
        fees.request_sponsorship,
        F.account(school),
        SponsorshipCreate(sponsor_id=sponsor, basis="percent", value=Decimal("10"), reason=REASON),
    )


def _approved(school: Any, admin: Engine) -> Any:
    row = _pending(school, admin)
    return F.call(
        school, "accountant", fees.approve_sponsorship, row.id, DecisionIn(), expected_version=None
    )


def _shared(w: Any, admin: Engine) -> dict[str, uuid.UUID]:
    if "sponsor_matrix" not in w.a.ids:
        sponsor = _sponsor(w.a, admin)
        row = _pending(w.a, admin)
        F.call(
            w.a, "accountant", fees.approve_sponsorship, row.id, DecisionIn(), expected_version=None
        )
        F.install()
        payment = F.call(
            w.a,
            "office_staff",
            fees.record_sponsor_payment,
            SponsorPaymentIn(sponsor_id=sponsor, amount=Decimal("1.00"), mode="cash"),
        )
        w.a.ids["sponsor_matrix"] = {
            "sponsor": sponsor,
            "sponsorship": row.id,
            "account": row.account_id,
            "payment": payment.id,
        }
    value: dict[str, uuid.UUID] = w.a.ids["sponsor_matrix"]
    return value


def matrix_specs() -> dict[tuple[str, str], Builder]:
    """One builder per sponsor route (school A). Writes get fresh objects each call."""

    def g(path: Callable[[Any, Engine], str]) -> Builder:
        return lambda w, r, a: (path(w, a), None, {})

    def sponsor_post(w: Any, r: str, a: Engine) -> Request:
        body = {"name": f"Synthetic Sponsor {uuid.uuid4().hex[:10]}", "sponsor_type": "csr"}
        return "/api/v1/fees/sponsors", body, _idem()

    def sponsor_patch(w: Any, r: str, a: Engine) -> Request:
        return f"/api/v1/fees/sponsors/{_sponsor(w.a, a)}", {"active": True}, {}

    def request_post(w: Any, r: str, a: Engine) -> Request:
        body = {
            "sponsor_id": str(_sponsor(w.a, a)),
            "basis": "percent",
            "value": "10",
            "reason": REASON,
        }
        return f"/api/v1/fees/accounts/{F.account(w.a)}/sponsorships", body, _idem()

    def decide(action: str) -> Builder:
        def build(w: Any, r: str, a: Engine) -> Request:
            row = _pending(w.a, a)
            body = {"reason": REASON} if action == "reject" else {}
            return f"/api/v1/fees/sponsorships/{row.id}/{action}", body, {}

        return build

    def withdraw(w: Any, r: str, a: Engine) -> Request:
        row = _pending(w.a, a, r if r in REQUESTERS else "office_admin")
        return f"/api/v1/fees/sponsorships/{row.id}/withdraw", None, {}

    def end(w: Any, r: str, a: Engine) -> Request:
        row = _approved(w.a, a)
        return f"/api/v1/fees/sponsorships/{row.id}/end", {"reason": REASON}, {}

    def payment_post(w: Any, r: str, a: Engine) -> Request:
        body = {"sponsor_id": str(_shared(w, a)["sponsor"]), "amount": "1.00", "mode": "cash"}
        return "/api/v1/fees/sponsor-payments", body, _idem()

    def sponsor_path(suffix: str) -> Builder:
        return g(lambda w, a: f"/api/v1/fees/sponsors/{_shared(w, a)['sponsor']}{suffix}")

    return {
        ("GET", "/api/v1/fees/sponsors"): g(lambda w, a: "/api/v1/fees/sponsors"),
        ("POST", "/api/v1/fees/sponsors"): sponsor_post,
        ("GET", "/api/v1/fees/sponsors/{sponsor_id}"): sponsor_path(""),
        ("PATCH", "/api/v1/fees/sponsors/{sponsor_id}"): sponsor_patch,
        ("GET", "/api/v1/fees/sponsors/{sponsor_id}/payments"): sponsor_path("/payments"),
        ("GET", "/api/v1/fees/sponsors/{sponsor_id}/statement"): sponsor_path("/statement"),
        ("GET", "/api/v1/fees/sponsors/{sponsor_id}/statement/print"): sponsor_path(
            "/statement/print"
        ),
        ("GET", "/api/v1/fees/sponsorships"): g(lambda w, a: "/api/v1/fees/sponsorships"),
        ("GET", "/api/v1/fees/accounts/{account_id}/sponsorships"): g(
            lambda w, a: f"/api/v1/fees/accounts/{_shared(w, a)['account']}/sponsorships"
        ),
        ("POST", "/api/v1/fees/accounts/{account_id}/sponsorships"): request_post,
        ("GET", "/api/v1/fees/sponsorships/{sponsorship_id}"): g(
            lambda w, a: f"/api/v1/fees/sponsorships/{_shared(w, a)['sponsorship']}"
        ),
        ("POST", "/api/v1/fees/sponsorships/{sponsorship_id}/approve"): decide("approve"),
        ("POST", "/api/v1/fees/sponsorships/{sponsorship_id}/reject"): decide("reject"),
        ("POST", "/api/v1/fees/sponsorships/{sponsorship_id}/withdraw"): withdraw,
        ("POST", "/api/v1/fees/sponsorships/{sponsorship_id}/end"): end,
        ("POST", "/api/v1/fees/sponsor-payments"): payment_post,
        ("GET", "/api/v1/fees/sponsor-payments/{sponsor_payment_id}"): g(
            lambda w, a: f"/api/v1/fees/sponsor-payments/{_shared(w, a)['payment']}"
        ),
        ("GET", "/api/v1/fees/reports/sponsors"): g(lambda w, a: "/api/v1/fees/reports/sponsors"),
        ("GET", "/api/v1/fees/reports/sponsors.csv"): g(
            lambda w, a: "/api/v1/fees/reports/sponsors.csv"
        ),
    }


MATRIX_CREATES = frozenset(
    {
        "/api/v1/fees/sponsors",
        "/api/v1/fees/accounts/{account_id}/sponsorships",
        "/api/v1/fees/sponsor-payments",
    }
)


# --- BOLA: sponsor objects of school B ------------------------------------------------------------

_B: dict[uuid.UUID, dict[str, uuid.UUID]] = {}


def b_objects(admin: Engine, w: Any) -> dict[str, uuid.UUID]:
    """A sponsor, an approved sponsorship and a sponsor payment in school B."""
    found = _B.get(w.b.tenant_id)
    if found is not None:
        return found
    S.ensure_people(admin, w.b)
    with F.fees_on(admin, w.b.tenant_id):
        sponsor = _sponsor(w.b, admin)
        row = _approved(w.b, admin)
        F.install()
        payment = F.call(
            w.b,
            "office_staff",
            fees.record_sponsor_payment,
            SponsorPaymentIn(sponsor_id=sponsor, amount=Decimal("1.00"), mode="cash"),
        )
    value = {"sponsor_id": sponsor, "sponsorship_id": row.id, "sponsor_payment_id": payment.id}
    _B[w.b.tenant_id] = value
    return value


BOLA_BODIES: dict[tuple[str, str], dict[str, Any] | None] = {
    ("PATCH", "/api/v1/fees/sponsors/{sponsor_id}"): {"active": True},
    ("POST", "/api/v1/fees/accounts/{account_id}/sponsorships"): {
        "sponsor_id": "01920000-0000-7000-8000-000000000001",
        "basis": "percent",
        "value": "10",
        "reason": REASON,
    },
    ("POST", "/api/v1/fees/sponsorships/{sponsorship_id}/approve"): {},
    ("POST", "/api/v1/fees/sponsorships/{sponsorship_id}/reject"): {"reason": REASON},
    ("POST", "/api/v1/fees/sponsorships/{sponsorship_id}/withdraw"): None,
    ("POST", "/api/v1/fees/sponsorships/{sponsorship_id}/end"): {"reason": REASON},
}
