"""Journey: money and parent communication, end to end over HTTP (wave Q3-4; lead decisions D98).

One synthetic school of its own (fees on, WhatsApp connected through the fake provider with every
template approved; ``tests/messaging/sends_support.make_school``). Each step calls the real
endpoints as the role that does it on screen, in the order of the journey, and the worker steps
run their task bodies here (outbox relay, receipt PDF, receipt message, the sender, the webhook
inbox):

 1. fee heads and a plan (FR-FEE-002..004), activated with ``If-Match`` and applied to 9A
 2. the student's account found at the counter (FR-FEE-009)
 3. two cash receipts (FR-FEE-010): idempotent, numbered without gaps (FR-FEE-022)
 4. the outbox relays the receipt PDF and the WhatsApp receipt (FR-MSG-015); the sender sends it
    and the delivery log shows it (FR-MSG-016)
 5. a concession, a receipt cancellation and a refund, each maker-checker (FR-FEE-007/012/013;
    the maker cannot decide)
 6. the dues list and the follow-up log: a pause leaves the account out of reminders and the
    lift brings it back (FR-FEE-250, FR-FEE-251, FR-FEE-257)
 7. a notice broadcast to opted-in parents, then STOP from the parent (FR-MSG-008, FR-MSG-010)
 8. the day close: the daily report says closed and a later receipt that day is refused
    (US-2110)

Synthetic data only (invariant 11): "Synthetica …" names, synthetic 90xxxxxxxx numbers.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import sys
import uuid
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.fees import service as fees
from app.messaging.providers.fake import STATE
from app.messaging.sends import service as sends
from app.ops import service as ops

pytestmark = pytest.mark.db

TESTS = Path(__file__).resolve().parents[1]


def _load(name: str, path: Path) -> ModuleType:
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


S = _load("sos_test_messaging_sends_support", TESTS / "messaging" / "sends_support.py")
M = sys.modules["sos_test_messaging_support"]
F = sys.modules["sos_test_fees_support"]


def _ifm(version: int) -> dict[str, str]:
    return {"If-Match": f'W/"{version}"'}


def _key() -> dict[str, str]:
    return {"Idempotency-Key": uuid.uuid4().hex}


def _relay(
    admin: Engine, tenant_id: uuid.UUID, only: frozenset[str]
) -> list[tuple[str, dict[str, Any]]]:
    """What the outbox relay hands the worker for this school's events (routed by
    ``ops.OUTBOX_ROUTES``, as ``ops.dispatch_outbox`` does), each task body run here. Other
    suites' events are not claimed: they stay for their own relays."""
    from celery import current_app

    import app.fees.tasks  # (registers the receipt PDF task)
    import app.messaging.tasks  # noqa: F401  (registers the receipt message task)

    with admin.connect() as c:
        rows = c.execute(
            text(
                "SELECT id, event_type, payload FROM ops.outbox WHERE tenant_id = :t "
                "ORDER BY created_at"
            ),
            {"t": tenant_id},
        ).all()
    relayed: list[tuple[str, dict[str, Any]]] = []
    for row in rows:
        task = ops.OUTBOX_ROUTES.get(row.event_type)
        assert task is not None, f"unrouted outbox event {row.event_type}"
        if task not in only:
            continue  # student and DQ events belong to the records journey (Q3-2)
        kwargs = {"tenant_id": str(tenant_id), "event_id": str(row.id), "payload": row.payload}
        current_app.tasks[task].apply(kwargs=kwargs, retries=0)
        relayed.append((task, kwargs))
    return relayed


@pytest.fixture(scope="module")
def school(world: Any, admin_engine: Engine) -> Iterator[Any]:
    from app.messaging import runtime

    saved = runtime.current_patch()
    yield S.make_school(admin_engine)
    # make_school turns SOS_PUBLIC_BASE_URL on for messaging; later modules expect it unset.
    runtime.patch_for_tests(saved)


def test_journey_money_and_parent_communication(  # noqa: PLR0915 - one journey, step by step
    school: Any, api: Any, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    STATE.sent.clear()
    # The worker renders receipt PDFs with headless Chromium; here a fake renderer (one page).
    from app.fees import receipts

    monkeypatch.setattr(receipts, "get_renderer", F.FakeRenderer)
    accountant = school.people["accountant"]
    principal = school.people["principal"]
    office = school.people["office_staff"]

    # 0. A Class IX student whose guardian opted in for fee messages and notices (US-2202).
    student, guardian, mobile = S.opted_guardian(api, school, "fees", "notices")

    # 1. Heads and a plan, activated and applied to 9A (accountant; fee.manage).
    heads = {}
    for code, name, kind in (("TUI", "Tuition fee", "tuition"), ("EXM", "Exam fee", "exam")):
        res = api.call(
            accountant,
            "POST",
            "/api/v1/fees/heads",
            json={"code": code, "name": name, "kind": kind, "gst_exempt": True},
        )
        assert res.status_code == 201, res.text
        heads[code] = res.json()["id"]
    first, second = F.due_dates()
    plan = api.call(
        accountant,
        "POST",
        "/api/v1/fees/plans",
        json={
            "academic_year_id": str(school.ids["year"]),
            "class_id": str(school.ids["class_ix"]),
            "name": "Synthetica Class IX 2026-27",
            "lines": [
                {"head_id": heads["TUI"], "annual_amount": "6000.00"},
                {"head_id": heads["EXM"], "annual_amount": "1000.00"},
            ],
            "instalments": [
                {
                    "instalment_no": 1,
                    "label": "Term 1",
                    "due_on": str(first),
                    "amounts": {heads["TUI"]: "3000.00", heads["EXM"]: "500.00"},
                },
                {
                    "instalment_no": 2,
                    "label": "Term 2",
                    "due_on": str(second),
                    "amounts": {heads["TUI"]: "3000.00", heads["EXM"]: "500.00"},
                },
            ],
        },
    )
    assert plan.status_code == 201, plan.text
    plan_id, version = plan.json()["id"], plan.json()["version"]
    active = api.call(
        accountant, "POST", f"/api/v1/fees/plans/{plan_id}/activate", headers=_ifm(version)
    )
    assert active.status_code == 200, active.text
    assert active.json()["status"] == "active"
    applied = api.call(
        accountant,
        "POST",
        f"/api/v1/fees/plans/{plan_id}/apply",
        json={"section_ids": [str(school.ids["section_9a"])], "include_past_instalments": True},
    )
    assert applied.status_code == 200, applied.text
    assert applied.json()["accounts_created"] >= 1

    # 2. The counter finds the student's account (office staff; fee.collect).
    found = api.call(
        office,
        "POST",
        "/api/v1/fees/accounts/search",
        json={"class_id": str(school.ids["class_ix"])},
    )
    assert found.status_code == 200, found.text
    account_id = next(a["account_id"] for a in found.json() if a["student_id"] == str(student))
    account = api.call(office, "GET", f"/api/v1/fees/accounts/{account_id}")
    assert account.status_code == 200, account.text
    assert Decimal(account.json()["totals"]["balance"]) == Decimal("7000.00")

    # 3. Two cash receipts: idempotent, numbered one after the other (no gaps).
    key = _key()
    body = {"account_id": account_id, "amount": "1500.00", "mode": "cash"}
    r1 = api.call(office, "POST", "/api/v1/fees/receipts", json=body, headers=key)
    assert r1.status_code == 201, r1.text
    replay = api.call(office, "POST", "/api/v1/fees/receipts", json=body, headers=key)
    assert replay.json()["receipt_number"] == r1.json()["receipt_number"]
    r2 = api.call(
        office,
        "POST",
        "/api/v1/fees/receipts",
        json={**body, "amount": "1000.00"},
        headers=_key(),
    )
    assert r2.status_code == 201, r2.text
    n1 = int(r1.json()["receipt_number"].rsplit("/", 1)[-1])
    n2 = int(r2.json()["receipt_number"].rsplit("/", 1)[-1])
    assert n2 == n1 + 1

    # 4. The worker: the outbox relays the PDF render and the WhatsApp receipt; the sender sends.
    relayed = {
        task
        for task, _ in _relay(
            admin_engine, school.tenant_id, frozenset({fees.RENDER_TASK, sends.RECEIPT_TASK})
        )
    }
    assert fees.RENDER_TASK in relayed
    assert sends.RECEIPT_TASK in relayed
    detail = api.call(office, "GET", f"/api/v1/fees/receipts/{r1.json()['id']}")
    assert detail.json()["pdf_status"] == "ready"
    sends.send_due(school.tenant_id, now=S.at(12, days=1))
    to_parent = [m for m in STATE.sent if m["to"] == "91" + mobile]
    assert {m["values"][3] for m in to_parent} >= {
        r1.json()["receipt_number"],
        r2.json()["receipt_number"],
    }
    log = api.call(office, "POST", "/api/v1/messages/search", json={"guardian_id": str(guardian)})
    assert log.status_code == 200, log.text
    purposes = {i["purpose"] for i in log.json()["items"]}
    assert "fee_receipt" in purposes

    # 5. Maker-checker: concession (office admin asks, accountant decides), cancellation and
    #    refund (accountant asks, principal decides). The maker cannot decide their own request.
    concession = api.call(
        school.people["office_admin"],
        "POST",
        f"/api/v1/fees/accounts/{account_id}/concessions",
        json={
            "concession_type": "staff_ward",
            "basis": "amount",
            "value": "500.00",
            "targets": [{"instalment_no": 2, "head_id": heads["TUI"]}],
            "reason": "Synthetic staff child concession",
        },
        headers=_key(),
    )
    assert concession.status_code == 201, concession.text
    cid = concession.json()["id"]
    inbox = api.call(accountant, "GET", "/api/v1/fees/approvals")
    assert any(i["id"] == cid and i["can_decide"] for i in inbox.json())
    ok = api.call(accountant, "POST", f"/api/v1/fees/concessions/{cid}/approve", json={})
    assert ok.status_code == 200, ok.text
    assert ok.json()["status"] == "approved"

    cancel = api.call(
        accountant,
        "POST",
        f"/api/v1/fees/receipts/{r2.json()['id']}/cancellation",
        json={"reason_code": "wrong_amount", "reason": "Synthetic wrong amount keyed"},
        headers=_key(),
    )
    assert cancel.status_code == 201, cancel.text
    own = api.call(
        accountant, "POST", f"/api/v1/fees/cancellations/{cancel.json()['id']}/approve", json={}
    )
    assert own.status_code in (403, 409), own.text
    done = api.call(
        principal, "POST", f"/api/v1/fees/cancellations/{cancel.json()['id']}/approve", json={}
    )
    assert done.status_code == 200, done.text

    refund = api.call(
        accountant,
        "POST",
        f"/api/v1/fees/receipts/{r1.json()['id']}/refunds",
        json={"amount": "200.00", "mode": "cash", "reason": "Synthetic excess collected"},
        headers=_key(),
    )
    assert refund.status_code == 201, refund.text
    paid_back = api.call(
        principal, "POST", f"/api/v1/fees/refunds/{refund.json()['id']}/approve", json={}
    )
    assert paid_back.status_code == 200, paid_back.text

    # The account reads every decision: 7000 - 500 concession - 1500 paid + 200 refunded.
    after = api.call(accountant, "GET", f"/api/v1/fees/accounts/{account_id}").json()
    assert Decimal(after["totals"]["balance"]) == Decimal("5200.00")

    # 6. The dues list and the follow-up log: a pause leaves the account out of the reminders;
    #    lifting it brings the account back (FR-FEE-250, FR-FEE-251, FR-FEE-257).
    dues = api.call(accountant, "GET", "/api/v1/fees/dues").json()
    row = next(r for r in dues["rows"] if r["account_id"] == account_id)
    assert row["paused_until"] is None
    preview_body = {"account_ids": [account_id]}
    before = api.call(principal, "POST", "/api/v1/fees/reminders/preview", json=preview_body)
    assert before.status_code == 200, before.text
    assert before.json()["recipients"] == 1
    pause = api.call(
        accountant,
        "POST",
        f"/api/v1/fees/accounts/{account_id}/followups",
        json={
            "action": "spoke_to_guardian",
            "outcome": "hardship",
            "pause_until": str(F.today() + dt.timedelta(days=7)),
            "pause_reason": "hardship",
        },
        headers=_key(),
    )
    assert pause.status_code == 201, pause.text
    row = next(
        r
        for r in api.call(accountant, "GET", "/api/v1/fees/dues").json()["rows"]
        if r["account_id"] == account_id
    )
    assert row["paused_until"] is not None
    paused = api.call(principal, "POST", "/api/v1/fees/reminders/preview", json=preview_body)
    assert paused.json()["skipped_accounts"] == {"reminders_paused": 1}
    lift = api.call(
        accountant,
        "POST",
        f"/api/v1/fees/accounts/{account_id}/followups",
        json={"action": "record_only", "lift_pause": True},
        headers=_key(),
    )
    assert lift.status_code == 201, lift.text
    state = api.call(accountant, "GET", f"/api/v1/fees/accounts/{account_id}/followups").json()
    assert state["state"]["paused"] is None
    resumed = api.call(principal, "POST", "/api/v1/fees/reminders/preview", json=preview_body)
    assert resumed.json()["recipients"] == 1
    sent = api.call(
        principal,
        "POST",
        "/api/v1/fees/reminders",
        json={**preview_body, "preview_token": resumed.json()["preview_token"]},
        headers=_key(),
    )
    assert sent.status_code == 202, sent.text

    # 7. A notice to opted-in parents, then the parent's STOP (FR-MSG-008, FR-MSG-010).
    notice_id = S.notice(school)
    section = {"section_ids": [str(school.ids["section_9a"])]}
    preview = api.call(
        school.people["office_admin"],
        "POST",
        f"/api/v1/notices/{notice_id}/broadcasts/preview",
        json=section,
    )
    assert preview.status_code == 200, preview.text
    assert preview.json()["recipients"] >= 1
    broadcast = api.call(
        school.people["office_admin"],
        "POST",
        f"/api/v1/notices/{notice_id}/broadcasts",
        json={**section, "preview_token": preview.json()["preview_token"]},
        headers=_key(),
    )
    assert broadcast.status_code == 202, broadcast.text
    sends.send_due(school.tenant_id, now=S.at(12, days=1))
    assert any(
        m["to"] == "91" + mobile and m["name"].startswith("sos_school_notice") for m in STATE.sent
    )
    _, waba = M.connect(school)
    M.deliver_webhook(api, school, M.inbound(waba, "91" + mobile, text_body="STOP"))
    optins = api.call(office, "GET", f"/api/v1/guardians/{guardian}/optins").json()
    stopped = {c["category"]: c for c in optins["categories"]}
    assert stopped["notices"]["stopped_by_parent"] is True
    again = api.call(
        school.people["office_admin"],
        "POST",
        f"/api/v1/notices/{notice_id}/broadcasts/preview",
        json={**section, "resend": True},
    )
    assert again.json()["recipients"] == preview.json()["recipients"] - 1

    # 8. The day close (accountant; fee.manage): the report says closed, and the counter cannot
    #    date anything more today (US-2110).
    closed = api.call(accountant, "POST", "/api/v1/fees/day-closes", json={"date": str(F.today())})
    assert closed.status_code == 200, closed.text
    report = api.call(accountant, "GET", "/api/v1/fees/reports/daily").json()
    assert report["closed"]["close_date"] == str(F.today())
    late = api.call(office, "POST", "/api/v1/fees/receipts", json=body, headers=_key())
    assert late.status_code == 409, late.text
    assert late.json()["code"] == "day_closed"
