"""``require_any()``: a route guard satisfied by any one of several tenant permissions
(SEC-003, CLAUDE.md §6.2).

The guard passes exactly when the caller holds one of the listed permissions: no scope rule
and, unless ``step_up=True``, no step-up (a read shared by the maker and the checker, or by the
export permissions), 403 for everyone else. With ``step_up=True`` (creating a pre-check export,
ADR-0021) every listed permission must be a step-up permission and the caller also needs MFA
within 5 minutes (428), checked after the permission (403 first). Objects outside the caller's
scope or school are the service's 404, not the guard's. Break-glass sessions go through the
same read-only guard as ``require()``, recorded under the first listed permission the caller
holds. The matrix and route-enumeration tests read ``sos_permission``, ``sos_any_of`` and
``sos_step_up``.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import uuid
from collections.abc import Callable
from typing import Any

import pytest
from fastapi import Depends, FastAPI, Request
from fastapi.routing import APIRoute, iter_route_contexts
from fastapi.testclient import TestClient

from app.authz import breakglass_guard
from app.authz.catalog import CatalogError
from app.authz.context import Scopes, UserContext
from app.authz.dependencies import AnyOfRequirement, Requirement, get_user_context, require_any
from app.core.errors import install_error_handlers
from app.identity.principal import Principal, get_principal
from app.main import create_app

REQUEST = "student.identity_change.request"
APPROVE = "student.identity_change.approve"
BOARD, PORTAL, STUDENT_EXPORT = "export.board", "export.portal", "student.export"
READ_ALL, DOWNLOAD_ANY = "export.read_all", "export.download_any"


def _ctx(*permissions: str, scoped: bool = False, breakglass: bool = False) -> UserContext:
    held = frozenset({"session.authenticated", *permissions})
    return UserContext(
        user_id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
        membership_id=uuid.uuid4(),
        roles=frozenset({"platform_support" if breakglass else "teacher"}),
        permissions=held,
        scopes=Scopes(section_ids=frozenset({uuid.uuid4()})) if scoped else Scopes(school=True),
        scoped_permissions=held if scoped else frozenset(),
        mfa=True,
        auth_time=None,
        via_breakglass=breakglass,
    )


def _principal(*, mfa: bool = True, age_s: int = 0) -> Principal:
    now = dt.datetime.now(dt.UTC)
    return Principal(
        subject="synthetic-sub",
        issuer="https://idp.synthetic.test/pool",
        kind="user",
        auth_time=now - dt.timedelta(seconds=age_s),
        mfa=mfa,
        session_id=None,
        expires_at=now + dt.timedelta(minutes=5),
    )


def _client(guard: AnyOfRequirement, ctx: UserContext, principal: Principal) -> TestClient:
    app = FastAPI()
    install_error_handlers(app)
    # A default rather than a local ``Annotated`` alias: string annotations
    # (``from __future__ import annotations``) cannot see function locals.

    @app.get("/probe")
    def read(ctx: UserContext = Depends(guard)) -> dict[str, str]:  # noqa: B008
        return {"membership_id": str(ctx.membership_id)}

    @app.post("/probe")
    def write(ctx: UserContext = Depends(guard)) -> dict[str, str]:  # noqa: B008
        return {"membership_id": str(ctx.membership_id)}

    app.dependency_overrides[get_user_context] = lambda: ctx
    app.dependency_overrides[get_principal] = lambda: principal
    return TestClient(app)


@pytest.fixture
def breakglass_calls(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    """Record (method, permission) for each call of the real break-glass guard; its audit write
    goes to a stub instead of the school's chain (tests/breakglass covers the database side)."""
    calls: list[tuple[str, str]] = []
    real: Callable[[UserContext, Request, str], None] = breakglass_guard.enforce

    def spy(ctx: UserContext, request: Request, permission: str) -> None:
        calls.append((request.method, permission))
        real(ctx, request, permission)

    class _Audit:
        @staticmethod
        def record(session: Any, **kwargs: Any) -> None:
            assert kwargs["summary"]["via_breakglass"] is True

    monkeypatch.setattr(breakglass_guard, "enforce", spy)
    monkeypatch.setattr(breakglass_guard, "tenant_session", lambda *a: contextlib.nullcontext())
    monkeypatch.setattr(breakglass_guard, "audit", _Audit)
    return calls


def test_SEC_003_require_any_carries_the_route_enumeration_contract() -> None:
    guard = require_any(BOARD, PORTAL, STUDENT_EXPORT)
    assert isinstance(guard, AnyOfRequirement)
    assert isinstance(guard, Requirement)  # the suspended-school test lists Requirement guards
    assert guard.sos_permission == BOARD
    assert guard.sos_any_of == (PORTAL, STUDENT_EXPORT)
    assert guard.sos_scope is None
    assert guard.sos_step_up is False
    assert repr(guard) == "require_any('export.board', 'export.portal', 'student.export')"


@pytest.mark.parametrize(
    "keys",
    [
        ("no.such.permission", PORTAL),
        (BOARD, "no.such.permission"),
        (BOARD, "platform.tenants.read"),
        ("platform.tenants.read", BOARD),
    ],
)
def test_SEC_003_require_any_refuses_unknown_and_platform_permissions(
    keys: tuple[str, str],
) -> None:
    with pytest.raises(CatalogError):
        require_any(*keys)


@pytest.mark.parametrize("held", [REQUEST, APPROVE])
def test_SEC_003_require_any_passes_with_each_alternative(
    held: str, breakglass_calls: list[tuple[str, str]]
) -> None:
    ctx = _ctx(held)
    with _client(require_any(REQUEST, APPROVE), ctx, _principal()) as client:
        res = client.get("/probe")
    assert res.status_code == 200, res.text
    assert res.json() == {"membership_id": str(ctx.membership_id)}
    assert breakglass_calls == [("GET", held)]


def test_SEC_003_require_any_passes_with_the_third_alternative() -> None:
    guard = require_any(BOARD, PORTAL, STUDENT_EXPORT)
    with _client(guard, _ctx(STUDENT_EXPORT), _principal()) as client:
        assert client.get("/probe").status_code == 200


@pytest.mark.parametrize(
    "held",
    [
        (),
        ("student.read_basic", "document.read"),
        (STUDENT_EXPORT,),  # listed on other guards, not on this one
    ],
)
def test_SEC_003_require_any_refuses_callers_holding_none(
    held: tuple[str, ...], breakglass_calls: list[tuple[str, str]]
) -> None:
    with _client(require_any(BOARD, PORTAL), _ctx(*held), _principal()) as client:
        for method in ("GET", "POST"):
            res = client.request(method, "/probe")
            assert res.status_code == 403, res.text
            assert res.json()["code"] == "forbidden"
    assert breakglass_calls == []  # refused before the break-glass guard


def test_SEC_003_require_any_does_not_apply_a_scope_rule() -> None:
    # Scoped ("S") holders pass the guard; the service filters objects by scope (404 outside it).
    with _client(require_any(REQUEST, APPROVE), _ctx(REQUEST, scoped=True), _principal()) as c:
        assert c.get("/probe").status_code == 200


@pytest.mark.parametrize(
    "principal",
    [_principal(age_s=3600), _principal(mfa=False)],
    ids=["stale-auth", "no-mfa"],
)
def test_SEC_005_require_any_does_not_ask_for_step_up(principal: Principal) -> None:
    with _client(require_any(REQUEST, APPROVE), _ctx(APPROVE), principal) as client:
        assert client.get("/probe").status_code == 200


def test_SEC_003_require_any_records_the_first_held_permission_for_breakglass(
    breakglass_calls: list[tuple[str, str]],
) -> None:
    ctx = _ctx(PORTAL, STUDENT_EXPORT, breakglass=True)
    guard = require_any(BOARD, PORTAL, STUDENT_EXPORT)
    with _client(guard, ctx, _principal()) as client:
        assert client.get("/probe").status_code == 200
        res = client.post("/probe")
    assert res.status_code == 403
    assert res.json()["code"] == "breakglass_read_only"
    assert breakglass_calls == [("GET", PORTAL), ("POST", PORTAL)]


def _any_of_guards() -> list[tuple[str, str, Any]]:
    out: list[tuple[str, str, Any]] = []
    for rc in iter_route_contexts(create_app().routes):
        route = rc.original_route
        if not isinstance(route, APIRoute):
            continue
        for dep in route.dependant.dependencies:
            if getattr(dep.call, "sos_any_of", None) and not str(rc.path).startswith(
                "/api/v1/platform"
            ):
                for method in sorted(rc.methods or ()):
                    out.append((method, str(rc.path), dep.call))
    return out


CERT_READERS = ("certificate.read", ("certificate.issue", "certificate.approve"), False)
APAAR_READERS = ("apaar.consent.read", ("apaar.consent.record",), False)
# R3-1B (ADR-0049): consents for optional purposes, read and print by readers and recorders.
CONSENT_READERS = ("consent.read", ("consent.record",), False)
FEE_ALL = (
    "finance.read",
    "fee.collect",
    "fee.manage",
    "fee.concession.request",
    "fee.concession.approve",
    "fee.receipt.cancel",
    "fee.refund.request",
    "fee.refund.approve",
    "fee.report",
)
FEE_SETUP_READERS = ("finance.read", ("fee.manage",), False)
FEE_VIEWERS = ("fee.collect", ("finance.read",), False)
FEE_CANCEL_MAKERS = ("fee.collect", ("fee.manage",), False)
UPI_READERS = ("fee.collect", ("fee.manage", "finance.read", "fee.reconcile"), False)
SUBJECT_MARKS_READERS = ("marks.read", ("marks.subject.read",), False)
SUBJECT_MARKS_WRITERS = ("marks.record", ("marks.subject.record",), False)
SCHEME_READERS = (
    "exam.manage",
    ("marks.read", "report_card.read", "report_card.generate", "report_card.approve"),
    False,
)
ANY_REPORT_CARD = (
    "report_card.read",
    ("report_card.generate", "report_card.approve", "report_card.remark"),
    False,
)
REPORT_CARD_READERS = ("report_card.read", ("report_card.generate", "report_card.approve"), False)
ANY_HPC = ("hpc.read", ("hpc.record", "hpc.setup", "hpc.generate", "hpc.approve"), False)
HPC_BATCH_READERS = ("hpc.read", ("hpc.generate", "hpc.approve"), False)


AUTOPAY_READERS = ("fee.collect", ("fee.manage", "finance.read"), False)
FINANCING_READERS = ("fee.collect", ("fee.manage", "fee.reconcile", "finance.read"), False)
# FM-11 (FR-FEE-200..225): sponsor reads for the fee desk, requesters, approvers and readers.
SPONSOR_READERS = (
    "finance.read",
    ("fee.manage", "fee.collect", "fee.concession.request", "fee.concession.approve"),
    False,
)
SPONSOR_PAYMENT_READERS = ("fee.collect", ("finance.read", "fee.manage"), False)
SPONSOR_STATEMENT_READERS = ("finance.read", ("fee.manage",), False)
# FR-FEE-226..245: the sibling rule, suggestions and report.
SIBLING_RULE_READERS = (
    "fee.manage",
    ("fee.concession.request", "fee.concession.approve", "finance.read"),
    False,
)
SIBLING_SUGGESTION_READERS = (
    "fee.concession.request",
    ("fee.concession.approve", "fee.manage"),
    False,
)


def test_SEC_003_tenant_any_of_guards_all_use_the_shared_require_any() -> None:
    guards = _any_of_guards()
    # Print jobs (FR-DQ-047, FR-APC-007): their makers list and download their own exports.
    printers = (
        "dq.readiness.read",
        "apaar.consent.read",
        "apaar.consent.record",
        # R3-1B (FR-DPDP-023): consent forms for optional purposes.
        "consent.read",
        "consent.record",
        # FO-11 (FR-EXP-028): scheme packs are made by attendance readers.
        "attendance.read",
    )
    readers = (PORTAL, STUDENT_EXPORT, *printers, READ_ALL)
    expected = {
        ("GET", "/api/v1/change-requests"): (REQUEST, (APPROVE,), False),
        ("GET", "/api/v1/change-requests/{change_request_id}"): (REQUEST, (APPROVE,), False),
        ("GET", "/api/v1/change-requests/{change_request_id}/memo"): (REQUEST, (APPROVE,), False),
        ("GET", "/api/v1/export-profiles"): (BOARD, (PORTAL,), False),
        # ADR-0021 decision 1: creating any pre-check needs step-up.
        ("POST", "/api/v1/exports"): (BOARD, (PORTAL,), True),
        ("GET", "/api/v1/exports"): (BOARD, readers, False),
        ("GET", "/api/v1/exports/{export_id}"): (BOARD, readers, False),
        ("GET", "/api/v1/exports/{export_id}/download-url"): (
            BOARD,
            (PORTAL, STUDENT_EXPORT, *printers, DOWNLOAD_ANY),
            False,
        ),
        # Consent forms as a PDF: the print views' permissions (step-up checked in the service).
        ("POST", "/api/v1/exports/apaar-consent-forms"): APAAR_READERS,
        ("POST", "/api/v1/exports/consent-forms"): CONSENT_READERS,
        # FO-11 (FR-EXP-028): the scheme list for attendance readers and certificate issuers.
        ("GET", "/api/v1/scheme-packs"): ("attendance.read", ("certificate.issue",), False),
        # R3-1B consents (ADR-0049): a student's decisions, section counts and printed forms
        # for readers and recorders; purposes also for settings managers. Scope in the service.
        ("GET", "/api/v1/students/{student_id}/consents"): CONSENT_READERS,
        ("GET", "/api/v1/consents/summary"): CONSENT_READERS,
        ("GET", "/api/v1/consents/forms"): CONSENT_READERS,
        ("GET", "/api/v1/consent-purposes"): (
            "consent.read",
            ("consent.record", "tenant.settings.manage"),
            False,
        ),
        # Staff directory (FR-TEN-010): the service requires a school-wide grant of either.
        ("GET", "/api/v1/staff"): ("tenant.structure.manage", ("user.manage",), False),
        # Certificates (US-1101..US-1105): the reader, the maker and the checker share the
        # reads; the service applies the student scope per certificate.
        ("GET", "/api/v1/certificates/types"): CERT_READERS,
        ("GET", "/api/v1/certificates"): CERT_READERS,
        ("GET", "/api/v1/certificates/{certificate_id}"): CERT_READERS,
        ("GET", "/api/v1/certificates/{certificate_id}/print"): CERT_READERS,
        ("GET", "/api/v1/certificates/print"): CERT_READERS,
        ("GET", "/api/v1/certificates/serial-numbers"): CERT_READERS,
        # R2-1A (ADR-0045): TC formats and a certificate's verification code.
        ("GET", "/api/v1/certificates/formats"): CERT_READERS,
        ("GET", "/api/v1/certificates/{certificate_id}/verification"): CERT_READERS,
        # FO-09: the TC request log (the service applies the student scope per request).
        ("GET", "/api/v1/tc-requests"): CERT_READERS,
        ("GET", "/api/v1/tc-requests/{tc_request_id}"): CERT_READERS,
        # Task assignees (FR-TASK-002, FR-CIR-004): whoever creates tasks or confirms suggested
        # deadlines picks an owner; the service requires a school-wide grant of either.
        ("GET", "/api/v1/task-assignees"): ("task.manage", ("circular.review",), False),
        # Exams (FR-MRK-001): the current year's exam list (C1: names and dates) for whoever
        # reads or records marks, manages exams or plans their schedule; marks stay section-scoped.
        ("GET", "/api/v1/exams"): (
            "marks.read",
            (
                "marks.record",
                "exam.manage",
                "marks.subject.read",
                "marks.subject.record",
                "exam.schedule.read",  # Wave F10 (ADR-0074): the exam schedule screens
            ),
            False,
        ),
        # Ask source links (FR-KB-042): askers, or document readers for a document page (search
        # results); the service then applies the source's own permission and scope (404).
        ("GET", "/api/v1/knowledge/resolve"): ("kb.ask", ("document.read",), False),
        # Tally connector status (ADR-0032, FR-TALLY-007): finance readers, the owner (agents) and
        # the accountant (mapping) share it; money totals only for school-wide finance.read.
        ("GET", "/api/v1/tally/status"): (
            "finance.read",
            ("tally.device.manage", "tally.configure"),
            False,
        ),
        # APAAR consent (ADR-0039): readers and recorders share a student's state and the
        # printed forms; the service applies the student or section scope.
        ("GET", "/api/v1/students/{student_id}/apaar-consent"): APAAR_READERS,
        ("GET", "/api/v1/students/{student_id}/apaar-consent/form"): APAAR_READERS,
        ("GET", "/api/v1/sections/{section_id}/apaar-consent-forms"): APAAR_READERS,
        # The form language is C1: readers, recorders and settings managers see it.
        ("GET", "/api/v1/apaar/settings"): (
            "apaar.consent.read",
            ("apaar.consent.record", "tenant.settings.manage"),
            False,
        ),
        # R2-1C WhatsApp (ADR-0043): configurers and readers share the account state and the
        # settings; readers and recorders share a guardian's opt-ins (scope in the service).
        ("GET", "/api/v1/messaging/account"): ("messaging.configure", ("message.read",), False),
        # R2-3J (FR-MSG-026): the counter or a sender sends one receipt; the service requires
        # either school-wide.
        ("GET", "/api/v1/fees/receipts/{receipt_id}/whatsapp"): (
            "fee.collect",
            ("message.send",),
            False,
        ),
        ("POST", "/api/v1/fees/receipts/{receipt_id}/whatsapp"): (
            "fee.collect",
            ("message.send",),
            False,
        ),
        ("GET", "/api/v1/messaging/templates"): ("messaging.configure", ("message.read",), False),
        ("GET", "/api/v1/messaging/settings"): ("message.read", ("messaging.configure",), False),
        ("GET", "/api/v1/guardians/{guardian_id}/optins"): (
            "message.read",
            ("messaging.optin.record",),
            False,
        ),
        # R2-1B fees (ADR-0042): reads shared by collectors, readers and approvers; every fee
        # permission is school-wide, re-checked by the service (FR-FEE-024).
        ("GET", "/api/v1/fees/status"): ("finance.read", (*FEE_ALL[1:], "fee.reconcile"), False),
        # FM-02 (FR-FEE-097): the add-on lists for the in-charge, finance readers and setup.
        ("GET", "/api/v1/fees/addons"): ("fee.addon.read", ("finance.read", "fee.manage"), False),
        ("GET", "/api/v1/fees/addons/{addon_id}/students"): (
            "fee.addon.read",
            ("finance.read", "fee.manage"),
            False,
        ),
        # FM-03 (FR-TALLY-011, FR-TALLY-021): voucher settings and export history.
        ("GET", "/api/v1/tally/vouchers/settings"): ("tally.configure", ("fee.report",), False),
        ("GET", "/api/v1/tally/vouchers/exports"): ("fee.report", ("finance.read",), False),
        # FM-06 (FR-FEE-053) and FM-01 (FR-FEE-036): the counter and finance readers.
        ("GET", "/api/v1/fees/tax-certificates"): ("fee.collect", ("finance.read",), False),
        ("GET", "/api/v1/fees/tax-certificates/{tax_certificate_id}"): (
            "fee.collect",
            ("finance.read",),
            False,
        ),
        ("GET", "/api/v1/fees/tax-certificates/{tax_certificate_id}/print"): (
            "fee.collect",
            ("finance.read",),
            False,
        ),
        ("GET", "/api/v1/fees/tax-certificates/{tax_certificate_id}/download-url"): (
            "fee.collect",
            ("finance.read",),
            False,
        ),
        ("GET", "/api/v1/fees/students/{student_id}/years"): (
            "fee.collect",
            ("finance.read",),
            False,
        ),
        # FM-07 family counter and hand-over slip; FM-10 fee structure notice (D86)
        ("GET", "/api/v1/fees/students/{student_id}/family"): FEE_VIEWERS,
        ("GET", "/api/v1/fees/family-payments/slip"): FEE_VIEWERS,
        ("GET", "/api/v1/fees/family-payments/receipts"): FEE_VIEWERS,
        ("GET", "/api/v1/fees/structure-notice"): FEE_SETUP_READERS,
        ("GET", "/api/v1/fees/structure-notice/print"): FEE_SETUP_READERS,
        ("GET", "/api/v1/fees/structure-changes"): FEE_SETUP_READERS,
        # R2-2E UPI (ADR-0042 decision 9): the counter, setup, finance readers and reconcilers
        # see the UPI details and QR; the confirmed vs unconfirmed report also opens to readers.
        ("GET", "/api/v1/fees/upi-settings"): UPI_READERS,
        ("GET", "/api/v1/fees/upi-settings/qr.svg"): UPI_READERS,
        ("GET", "/api/v1/fees/reports/upi"): ("fee.reconcile", ("finance.read",), False),
        # FM-08: the counter (deposits) and reconcilers see cheque status and the deposit list.
        ("GET", "/api/v1/fees/cheques"): ("fee.collect", ("fee.reconcile",), False),
        ("GET", "/api/v1/fees/cheques/deposit-slip/print"): (
            "fee.collect",
            ("fee.reconcile",),
            False,
        ),
        ("GET", "/api/v1/fees/settings"): FEE_SETUP_READERS,
        ("GET", "/api/v1/fees/plans"): FEE_SETUP_READERS,
        ("GET", "/api/v1/fees/plans/{plan_id}"): FEE_SETUP_READERS,
        ("GET", "/api/v1/fees/plans/{plan_id}/differences"): FEE_SETUP_READERS,
        ("GET", "/api/v1/fees/heads"): ("finance.read", ("fee.collect", "fee.manage"), False),
        ("POST", "/api/v1/fees/accounts/search"): FEE_VIEWERS,
        ("GET", "/api/v1/fees/accounts/{account_id}"): FEE_VIEWERS,
        ("GET", "/api/v1/fees/accounts/{account_id}/statement"): FEE_VIEWERS,
        ("GET", "/api/v1/fees/accounts/{account_id}/statement/print"): FEE_VIEWERS,
        ("GET", "/api/v1/students/{student_id}/fee-accounts"): FEE_VIEWERS,
        ("GET", "/api/v1/fees/receipts"): FEE_VIEWERS,
        ("GET", "/api/v1/fees/receipts/{receipt_id}"): FEE_VIEWERS,
        ("GET", "/api/v1/fees/receipts/{receipt_id}/print"): FEE_VIEWERS,
        ("GET", "/api/v1/fees/receipts/{receipt_id}/download-url"): FEE_VIEWERS,
        ("GET", "/api/v1/fees/refunds/{refund_id}/print"): FEE_VIEWERS,
        ("POST", "/api/v1/fees/receipts/{receipt_id}/cancellation"): FEE_CANCEL_MAKERS,
        ("POST", "/api/v1/fees/cancellations/{cancellation_id}/withdraw"): FEE_CANCEL_MAKERS,
        ("GET", "/api/v1/fees/accounts/{account_id}/concessions"): (
            "finance.read",
            ("fee.concession.request", "fee.concession.approve"),
            False,
        ),
        ("GET", "/api/v1/fees/accounts/{account_id}/adjustments"): (
            "finance.read",
            ("fee.manage", "fee.concession.approve"),
            False,
        ),
        ("GET", "/api/v1/fees/approvals"): ("finance.read", FEE_ALL[1:-1], False),
        # R2-2D online payments (ADR-0042): the connection is read by its configurer (owner)
        # and finance readers; links by collectors and readers; online reconciliation by
        # readers and fee managers (who explain items).
        ("GET", "/api/v1/payments/connection"): ("payments.configure", ("finance.read",), False),
        ("GET", "/api/v1/fees/accounts/{account_id}/payment-intents"): FEE_VIEWERS,
        ("GET", "/api/v1/fees/payment-intents/{intent_id}"): FEE_VIEWERS,
        ("GET", "/api/v1/fees/reconciliation/online"): ("fee.reconcile", ("finance.read",), False),
        ("GET", "/api/v1/fees/reconciliation/online/summary"): (
            "fee.reconcile",
            ("finance.read",),
            False,
        ),
        # R3-1A (ADR-0048): the service checks which permission the request's kind needs
        # (decide with step-up and maker-checker for access, erasure and grievances).
        ("GET", "/api/v1/privacy/requests/{request_id}/report/download-url"): (
            "privacy.request.manage",
            ("privacy.request.decide",),
            False,
        ),
        ("POST", "/api/v1/privacy/requests/{request_id}/close"): (
            "privacy.request.manage",
            ("privacy.request.decide",),
            False,
        ),
        # FT-02 (ADR-0060): subject teachers reach marks through their allocations; the service
        # decides the reach per section (404) and subject (422).
        ("GET", "/api/v1/sections/{section_id}/exams/{exam_id}/marks"): SUBJECT_MARKS_READERS,
        ("GET", "/api/v1/sections/{section_id}/exams/{exam_id}/marks/history"): (
            SUBJECT_MARKS_READERS
        ),
        ("POST", "/api/v1/sections/{section_id}/exams/{exam_id}/marks"): SUBJECT_MARKS_WRITERS,
        ("POST", "/api/v1/sections/{section_id}/exams/{exam_id}/marks/sheet"): (
            SUBJECT_MARKS_WRITERS
        ),
        ("GET", "/api/v1/subject-allocations/mine"): (
            "marks.subject.read",
            ("marks.subject.record",),
            False,
        ),
        # FT-03 / FT-04 (D89): the scheme files and class schemes for exam managers, marks
        # readers and report-card holders; results for marks or report-card readers; report-card
        # reads for any report-card permission. The service checks the section scope (404).
        ("GET", "/api/v1/assessment-schemes"): SCHEME_READERS,
        ("GET", "/api/v1/academic-years/{year_id}/assessment-schemes"): SCHEME_READERS,
        ("GET", "/api/v1/sections/{section_id}/results"): (
            "marks.read",
            ("report_card.read",),
            False,
        ),
        ("GET", "/api/v1/report-cards/settings"): ANY_REPORT_CARD,
        # FR-PUB-023: the parent link switch is read by any report-card permission or sharers.
        ("GET", "/api/v1/report-cards/settings/parent-links"): (
            "report_card.read",
            (
                "report_card.generate",
                "report_card.approve",
                "report_card.remark",
                "report_card.share",
            ),
            False,
        ),
        ("GET", "/api/v1/report-card-batches"): ANY_REPORT_CARD,
        ("GET", "/api/v1/report-card-batches/{batch_id}"): REPORT_CARD_READERS,
        ("GET", "/api/v1/report-card-batches/{batch_id}/print"): REPORT_CARD_READERS,
        ("GET", "/api/v1/report-cards/{card_id}/print"): REPORT_CARD_READERS,
        ("GET", "/api/v1/sections/{section_id}/report-cards/readiness"): REPORT_CARD_READERS,
        ("GET", "/api/v1/sections/{section_id}/report-card-remarks"): (
            "report_card.remark",
            ("report_card.read",),
            False,
        ),
        # FR-KB-121: the AI data-handling page for askers and settings managers.
        ("GET", "/api/v1/knowledge/data-handling"): ("kb.ask", ("tenant.settings.manage",), False),
        # ADR-0064 (FR-FEE-180..199): UPI Autopay reads for the fee desk and finance readers.
        ("GET", "/api/v1/fees/autopay/settings"): AUTOPAY_READERS,
        ("GET", "/api/v1/fees/autopay/mandates"): AUTOPAY_READERS,
        ("GET", "/api/v1/fees/autopay/mandates/{mandate_id}"): AUTOPAY_READERS,
        ("GET", "/api/v1/fees/accounts/{account_id}/autopay"): AUTOPAY_READERS,
        # ADR-0063 (FR-FEE-160..179): fee financing reads, also for reconcilers.
        ("GET", "/api/v1/fees/financing/settings"): FINANCING_READERS,
        ("GET", "/api/v1/fees/financing/partners"): FINANCING_READERS,
        ("GET", "/api/v1/fees/accounts/{account_id}/financed-payments"): FINANCING_READERS,
        ("GET", "/api/v1/fees/financed-payments"): FINANCING_READERS,
        ("GET", "/api/v1/fees/financed-payments/{financed_payment_id}"): FINANCING_READERS,
        ("GET", "/api/v1/fees/reports/financing"): (
            "finance.read",
            ("fee.reconcile", "fee.manage"),
            False,
        ),
        # FM-11 (FR-FEE-200..225): sponsors, sponsorships, payments, statements and the report.
        ("GET", "/api/v1/fees/sponsors"): SPONSOR_READERS,
        ("GET", "/api/v1/fees/sponsors/{sponsor_id}"): SPONSOR_READERS,
        ("GET", "/api/v1/fees/sponsorships"): SPONSOR_READERS,
        ("GET", "/api/v1/fees/accounts/{account_id}/sponsorships"): SPONSOR_READERS,
        ("GET", "/api/v1/fees/sponsorships/{sponsorship_id}"): SPONSOR_READERS,
        ("GET", "/api/v1/fees/sponsors/{sponsor_id}/payments"): SPONSOR_PAYMENT_READERS,
        ("GET", "/api/v1/fees/sponsor-payments/{sponsor_payment_id}"): SPONSOR_PAYMENT_READERS,
        ("GET", "/api/v1/fees/sponsors/{sponsor_id}/statement"): SPONSOR_STATEMENT_READERS,
        ("GET", "/api/v1/fees/sponsors/{sponsor_id}/statement/print"): SPONSOR_STATEMENT_READERS,
        ("GET", "/api/v1/fees/reports/sponsors"): SPONSOR_STATEMENT_READERS,
        # FR-FEE-226..245: sibling rule, suggestions and the report.
        ("GET", "/api/v1/fees/sibling-rule"): SIBLING_RULE_READERS,
        ("GET", "/api/v1/fees/sibling-concessions"): SIBLING_SUGGESTION_READERS,
        ("GET", "/api/v1/fees/reports/sibling-concessions"): SPONSOR_STATEMENT_READERS,
        # ADR-0066 (D90): formats, class formats and batches for any HPC permission; entries for
        # recorders and readers; progress for any section-reaching HPC permission; batch and
        # card reads for readers, generators and approvers. The service checks the section scope.
        ("GET", "/api/v1/hpc/formats"): ANY_HPC,
        ("GET", "/api/v1/academic-years/{year_id}/hpc-formats"): ANY_HPC,
        ("GET", "/api/v1/hpc-batches"): ANY_HPC,
        ("GET", "/api/v1/sections/{section_id}/hpc/entries"): (
            "hpc.record",
            ("hpc.read",),
            False,
        ),
        ("GET", "/api/v1/sections/{section_id}/hpc/progress"): (
            "hpc.read",
            ("hpc.record", "hpc.generate", "hpc.approve"),
            False,
        ),
        ("GET", "/api/v1/hpc-batches/{hpc_batch_id}"): HPC_BATCH_READERS,
        ("GET", "/api/v1/hpc-batches/{hpc_batch_id}/print"): HPC_BATCH_READERS,
        ("GET", "/api/v1/hpc-cards/{hpc_card_id}/print"): HPC_BATCH_READERS,
    }
    assert {
        (m, p): (g.sos_permission, g.sos_any_of, g.sos_step_up) for m, p, g in guards
    } == expected
    assert all(type(g) is AnyOfRequirement for _, _, g in guards)
    assert all(g.sos_scope is None for _, _, g in guards)


# --- step_up=True (ADR-0021, SEC-005) ------------------------------------------------------------


def test_SEC_005_require_any_step_up_carries_the_flag() -> None:
    guard = require_any(BOARD, PORTAL, step_up=True)
    assert guard.sos_step_up is True
    assert (guard.sos_permission, guard.sos_any_of) == (BOARD, (PORTAL,))
    assert repr(guard) == "require_any('export.board', 'export.portal', step_up=True)"


@pytest.mark.parametrize(
    "keys",
    [
        (BOARD, READ_ALL),  # export.read_all is not a step-up permission
        (READ_ALL, BOARD),
        (REQUEST, APPROVE),
    ],
)
def test_SEC_005_require_any_step_up_only_with_step_up_permissions(
    keys: tuple[str, str],
) -> None:
    with pytest.raises(CatalogError):
        require_any(*keys, step_up=True)


@pytest.mark.parametrize("held", [BOARD, PORTAL])
def test_SEC_005_require_any_step_up_passes_with_recent_mfa(held: str) -> None:
    with _client(require_any(BOARD, PORTAL, step_up=True), _ctx(held), _principal()) as client:
        assert client.post("/probe").status_code == 200


@pytest.mark.parametrize(
    "principal",
    [_principal(age_s=301), _principal(mfa=False)],
    ids=["stale-auth", "no-mfa"],
)
@pytest.mark.parametrize("held", [BOARD, PORTAL])
def test_SEC_005_require_any_step_up_refuses_stale_or_non_mfa_sign_in(
    held: str, principal: Principal
) -> None:
    with _client(require_any(BOARD, PORTAL, step_up=True), _ctx(held), principal) as client:
        for method in ("GET", "POST"):
            res = client.request(method, "/probe")
            assert res.status_code == 428, res.text
            assert res.json()["code"] == "step_up_required"


def test_SEC_005_require_any_step_up_checks_permission_first() -> None:
    # 403 before 428: a caller without the permission never learns step-up would help.
    guard = require_any(BOARD, PORTAL, step_up=True)
    with _client(guard, _ctx(STUDENT_EXPORT), _principal(age_s=3600)) as client:
        res = client.post("/probe")
    assert res.status_code == 403
    assert res.json()["code"] == "forbidden"
