"""Journey: the privacy lifecycle's last step, offboarding (wave Q4-4; lead decisions D103;
FR-PLT-005, FR-PLT-031..032, FR-DPDP-039..048; ADR-0029, ADR-0059; docs/16 §5.5).

The school side and the control plane hand over only through ``app.tenancy`` (counts) and the
school-chain audit outbox: a school provisioned through the control plane, with a row in every
tenant table, places a legal hold the school's way (the principal asks, the owner approves, each
freshly signed in). The operators' two-person offboarding request is approved and the export is
confirmed, but the deletion waits while the hold is in force (the control plane sees the count
only). The school's two holders lift the hold; the beat job purges every tenant table and the
school's files, destroys the key, the certificate of deletion is issued and the school is marked
deleted. The school's own audit chain (with the hold's events) is kept until its retention.
The control plane never reads a tenant table itself (tests/platform/test_boundaries.py).

Synthetic data only (invariant 11).
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import importlib.util
import sys
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from types import ModuleType
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import Engine, text

from app.authz.context import UserContext
from app.core.db import platform_session, tenant_session
from app.platform import offboarding
from app.platform.invoice_storage import MemoryInvoiceStore, set_invoice_store
from app.privacy import holds_service
from app.privacy.holds_schemas import HoldCreate

from .conftest import Api, Operator, provision_payload

pytestmark = pytest.mark.db

TESTS = Path(__file__).resolve().parents[1]
PDF = b"%PDF-1.7\n% synthetic certificate render\n"
RETAINED = {"audit.events", "audit.chain_heads", "audit.chain_verifications"}


def _load(name: str, path: Path) -> ModuleType:
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


PS = _load("sos_test_purge_support", TESTS / "tenancy" / "purge_support.py")
W = _load("sos_test_api_world", TESTS / "api" / "world.py")
SW = _load("sos_test_student_world", TESTS / "students" / "student_world.py")
DS = _load("sos_test_documents_support_platform", TESTS / "documents" / "support.py")


class _Renderer:
    def __init__(self) -> None:
        self.pages: list[str] = []

    def render(self, html: str) -> bytes:
        self.pages.append(html)
        return PDF


@pytest.fixture
def cert_store() -> Iterator[MemoryInvoiceStore]:
    mem = MemoryInvoiceStore()
    set_invoice_store(mem)
    yield mem
    set_invoice_store(None)


@pytest.fixture
def files() -> Iterator[Any]:
    from app.documents import storage

    mem = DS.MemoryStore()
    storage.set_object_store(mem)
    yield mem
    storage.set_object_store(None)


def _ctx(tenant_id: uuid.UUID, person: Any, role: str) -> UserContext:
    """The role's permissions with a fresh MFA sign-in (the step-up a hold needs)."""
    base: UserContext = SW.ctx_for(tenant_id, person, role)
    return dataclasses.replace(base, auth_time=dt.datetime.now(dt.UTC))


def _school_events(admin: Engine, tenant_id: uuid.UUID) -> list[str]:
    with admin.connect() as c:
        return list(
            c.execute(
                text("SELECT action FROM audit.events WHERE tenant_id = :t ORDER BY seq"),
                {"t": tenant_id},
            ).scalars()
        )


def _platform_events(tenant_id: uuid.UUID) -> list[str]:
    with platform_session() as s:
        return list(
            s.execute(
                text(
                    "SELECT action FROM platform.audit_events WHERE subject_tenant_id = :t "
                    "ORDER BY seq"
                ),
                {"t": tenant_id},
            ).scalars()
        )


def test_journey_privacy_offboarding_after_a_legal_hold(  # noqa: PLR0915, PLR0917 - one journey
    api: Api,
    make_operator: Callable[..., Operator],
    make_plan: Callable[..., uuid.UUID],
    admin_engine: Engine,
    files: Any,
    cert_store: MemoryInvoiceStore,
) -> None:
    SW.configure_keyring()
    first, second = make_operator("platform_owner"), make_operator("platform_owner")
    res = api.call("POST", "/tenants", first, json=provision_payload(make_plan()))
    assert res.status_code == 201, res.text
    school = uuid.UUID(res.json()["tenant_id"])
    assert api.call("POST", f"/tenants/{school}/activate", first).status_code == 200
    populated = PS.populate_school(admin_engine, school, existing=True)
    files.put(f"t/{school}/docs/{uuid.uuid4()}/v1/original.pdf", b"%PDF-synthetic", "x")

    # The school's two holders place a hold on a student (FR-DPDP-042).
    owner = W.add_member(admin_engine, school, ["owner"])
    principal = W.add_member(admin_engine, school, ["principal"])
    as_principal = _ctx(school, principal, "principal")
    as_owner = _ctx(school, owner, "owner")
    with tenant_session(school, principal.user_id) as db:
        hold = holds_service.place(
            db,
            as_principal,
            HoldCreate(
                scope="student",
                student_id=populated.student_id,
                reason_code="police_inquiry",
                reference="FIR 31/2026 Synthetica station",
                review_on=dt.datetime.now(ZoneInfo("Asia/Kolkata")).date() + dt.timedelta(days=60),
            ),
        )
    url = f"/tenants/{school}/offboarding/legal-holds"
    assert api.call("GET", url, first).json()["active"] == 0  # pending is not in force yet
    with tenant_session(school, owner.user_id) as db:
        hold = holds_service.approve(db, as_owner, hold.id, hold.version)
    assert hold.effective is True
    counted = api.call("GET", url, first).json()
    assert (counted["active"], counted["blocks_deletion"]) == (1, True)
    assert "FIR" not in repr(counted)

    # The operators' two-person request and approval; the export is confirmed.
    req = api.call(
        "POST",
        f"/tenants/{school}/offboarding",
        first,
        json={"reason": "School's written request"},
    )
    assert req.status_code == 202, req.text
    same = api.call("POST", f"/tenants/{school}/offboarding:approve", first)
    assert same.status_code in (403, 409), same.text
    ok = api.call("POST", f"/tenants/{school}/offboarding:approve", second)
    assert ok.status_code == 200, ok.text
    confirmed = api.call(
        "POST",
        f"/tenants/{school}/offboarding:confirm-export",
        second,
        json={"basis": "school_confirmed", "reference": "Letter 2026/11/20"},
    )
    assert confirmed.status_code == 200, confirmed.text

    # The deletion waits while the hold is in force (FR-PLT-032): nothing is deleted.
    assert offboarding.advance(school) == "held"
    assert PS.row_counts(admin_engine, school)["sis.students"] == 2
    assert offboarding.get_offboarding(school).last_error == "legal_hold_active"

    # The school's two holders lift it (the owner asks, the principal approves).
    with tenant_session(school, owner.user_id) as db:
        asked = holds_service.request_lift(db, as_owner, hold.id, hold.version)
    with tenant_session(school, principal.user_id) as db:
        lifted = holds_service.approve_lift(db, as_principal, hold.id, asked.version)
    assert lifted.effective is False
    assert api.call("GET", url, first).json()["active"] == 0

    # The purge of every tenant table and file, then the key destroyed.
    assert offboarding.advance(school) == "keys_destroyed"
    left = {t: n for t, n in PS.row_counts(admin_engine, school).items() if n}
    assert set(left) <= RETAINED, left
    assert files.count_prefix(f"t/{school}/") == 0

    # The certificate of deletion; the school is marked deleted.
    assert offboarding.certify_pending(renderer=_Renderer()).advanced >= 1
    detail = api.call("GET", f"/tenants/{school}", first).json()
    assert detail["tenant_status"] == "deleted"
    run = detail["offboarding"]
    assert (run["state"], run["keys_destroyed"], run["remaining"]) == ("completed", 1, {})
    assert run["certificate"] is not None
    dl = api.call("GET", f"/tenants/{school}/deletion-certificate/download-url", first)
    assert dl.status_code == 200, dl.text
    with platform_session() as s:
        content: Any = s.execute(
            text("SELECT content FROM platform.deletion_certificates WHERE tenant_id = :t"),
            {"t": school},
        ).scalar_one()
    flat = repr(content).lower()
    for personal in ("synthetic student", "fir 31", "police", "@"):
        assert personal not in flat, personal

    # The audit is kept: the control plane's chain and the school's own (with the hold).
    platform_actions = _platform_events(school)
    for action in (
        "tenant.offboard_approved",
        "tenant.export_confirmed",
        "tenant.deletion_held",
        "tenant.data_deleted",
        "tenant.keys_destroyed",
        "tenant.deletion_certified",
    ):
        assert action in platform_actions, action
    school_actions = _school_events(admin_engine, school)
    for action in ("privacy.hold.requested", "privacy.hold.placed", "privacy.hold.lifted"):
        assert action in school_actions, action
