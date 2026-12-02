"""Journey Q4-1: admissions to leaving (wave Q4, D103). Synthetic data only (invariant 11).

One school of its own (fees on, WhatsApp connected through the fake provider with every template
approved, the admissions desk on, CBSE), the real routes in sequence as the role that does each
step on screen, and every worker step run here: the outbox consumers (``ops.OUTBOX_ROUTES``), the
WhatsApp sender, the webhook inbox and the daily beat jobs. Nothing is sent for real.

1. An enquiry is recorded with a follow-up and moves through its stages; the duplicate and the
   sibling checks list look-alikes, one is closed as a duplicate (FR-ENQ-002..017); the daily
   follow-up reminder reaches the assignee's bell (FR-ENQ-018, FR-ENQ-019); the WhatsApp
   appointment confirmation is queued and delivered by its outbox consumer (FR-ENQ-020..022).
2. The enquiry is admitted with the admission fee: the student (students.service), the guardian,
   the receipt (fees.service) and its PDF, and the student's Fees tab (FR-ENQ-024..030).
3. The class teacher marks daily attendance for the section the child was placed in; a retry of
   the offline draft with the same key saves nothing again (FR-ATT-001, FR-ATT-027).
4. Board eligibility at 75 % shows the child short and the shortage letter is issued and sent by
   WhatsApp to the opted-in guardian (FR-ATT-036..080, FR-ATT-071..075).
5. The WhatsApp join slip: the guardian replies JOIN <code> from the number on record and the
   opt-ins are recorded with a confirmation (FR-MSG-008, FR-MSG-009).
6. A TC request logged 9 days ago is overdue; the daily count reaches the principal and the
   office (FR-CERT-026..045).
7. The TC: prepared by the office, approved by the principal, PDF and verification code; the
   request follows it to ready, then handed over (FR-CERT-005, FR-CERT-031..034).
8. The enrolment ends and the student leaves: off the register, the eligibility list and the
   join slips (FR-CERT-005, US-1102 AC3).
9. The fees "left with dues" view lists the child with the balance (FR-FEE-030).
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import re
import sys
import uuid
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import Engine, text

from app.admissions import service as admissions
from app.certificates import service as certificates
from app.certificates import tc_overdue
from app.core import pdf
from app.core.config import get_settings
from app.identity.service_token import SERVICE_TOKEN_HEADER, issue_service_token
from app.messaging.providers.fake import STATE
from app.messaging.sends import service as sends
from app.ops import service as ops

pytestmark = pytest.mark.db

TESTS = Path(__file__).resolve().parents[1]
IST = ZoneInfo("Asia/Kolkata")
VERIFY_HOST = "verify.synthetic.test"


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
SW = sys.modules["sos_test_student_world"]
W = SW.W
A = _load("sos_test_admissions_support", TESTS / "admissions" / "support.py")
D = _load("sos_test_documents_support", TESTS / "documents" / "support.py")


class FakeRenderer:
    """No Chromium in tests: a small valid PDF for every page."""

    def render(self, html: str) -> bytes:
        data: bytes = D.pdf()
        return data


def _ifm(version: int | str) -> dict[str, str]:
    return {"If-Match": f'W/"{version}"'}


def _key() -> dict[str, str]:
    return {"Idempotency-Key": uuid.uuid4().hex}


def _today() -> dt.date:
    return dt.datetime.now(IST).date()


def _weekdays_before(day: dt.date, n: int) -> list[dt.date]:
    out: list[dt.date] = []
    d = day
    while len(out) < n:
        d -= dt.timedelta(days=1)
        if d.weekday() < 5:
            out.append(d)
    return sorted(out)


@pytest.fixture
def school(admin_engine: Engine, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    with S.public_origin():
        s = S._make_school(admin_engine)
        A.set_enabled(admin_engine, s.tenant_id, True)
        with admin_engine.begin() as c:
            c.execute(
                text("UPDATE core.tenants SET boards = :b WHERE id = :t"),
                {"b": ["CBSE"], "t": s.tenant_id},
            )
        s.setup = F.ensure_setup(s)
        settings = get_settings().model_copy(update={"verify_base_url": f"https://{VERIFY_HOST}"})
        monkeypatch.setattr(certificates, "get_settings", lambda: settings)
        pdf.set_renderer(FakeRenderer())
        STATE.sent.clear()
        try:
            yield s
        finally:
            pdf.set_renderer(None)
            STATE.sent.clear()


def drain(admin: Engine, tenant_id: uuid.UUID) -> list[str]:
    """Relay this school's pending outbox events to their consumers, eagerly, until none is
    left; returns the event types in the order they ran. Other schools' events stay."""
    import sos_worker.celery_app as worker

    worker.celery_app.loader.import_default_modules()
    ran: list[str] = []
    for _ in range(10):
        with admin.begin() as c:
            rows = list(
                c.execute(
                    text(
                        "UPDATE ops.outbox SET dispatched_at = now() WHERE id IN ("
                        "SELECT id FROM ops.outbox WHERE tenant_id = :t AND dispatched_at IS NULL "
                        "ORDER BY created_at) RETURNING id, event_type, payload, created_at"
                    ),
                    {"t": tenant_id},
                ).mappings()
            )
        if not rows:
            return ran
        for row in sorted(rows, key=lambda r: r["created_at"]):
            task = ops.OUTBOX_ROUTES.get(row["event_type"])
            assert task is not None, f"no consumer for {row['event_type']}"
            result = worker.celery_app.tasks[task].apply(
                kwargs={
                    "tenant_id": str(tenant_id),
                    "event_id": str(row["id"]),
                    "payload": dict(row["payload"]),
                }
            )
            assert result.successful(), (row["event_type"], result.traceback)
            ran.append(row["event_type"])
    raise AssertionError(f"the outbox kept growing: {ran}")


def bell(api: Any, who: Any) -> list[dict[str, Any]]:
    res = api.call(who, "GET", "/api/v1/notifications")
    assert res.status_code == 200, res.text
    data: list[dict[str, Any]] = res.json()["data"]
    return data


def roster(api: Any, who: Any, section_id: uuid.UUID, day: dt.date) -> set[str]:
    res = api.call(
        who, "GET", f"/api/v1/sections/{section_id}/attendance", params={"date": day.isoformat()}
    )
    assert res.status_code == 200, res.text
    return {s["student"]["student_id"] for s in res.json()["students"]}


def test_Q4_1_admissions_to_leaving(school: Any, api: Any, admin_engine: Engine) -> None:
    with S.public_origin():
        _journey(school, api, admin_engine)


def _journey(school: Any, api: Any, admin_engine: Engine) -> None:  # noqa: PLR0915
    tid = school.tenant_id
    staff, clerk = school.people["office_staff"], school.people["office_admin"]
    principal, teacher = school.people["principal"], school.people["class_teacher"]
    accountant = school.people["accountant"]
    section = school.ids["section_9a"]
    today = _today()
    base = "/api/v1/admissions"

    # 1a. The enquiry, assigned to the office staff with a follow-up today.
    phone = A.phone_number()
    res = api.call(
        staff,
        "POST",
        f"{base}/enquiries",
        json={
            "academic_year_id": str(school.ids["year"]),
            "class_id": str(school.ids["class_ix"]),
            "child_first_name": "Ishani",
            "guardian_name": "Synthetic Mother Kavya",
            "phone": phone,
            "source": "walk_in",
            "whatsapp_agreed": True,
            "assigned_membership_id": str(staff.membership_id),
            "next_follow_up_on": today.isoformat(),
        },
        headers=_key(),
    )
    assert res.status_code == 201, res.text
    enquiry = res.json()
    eid = enquiry["id"]
    assert enquiry["stage"] == "new"
    assert enquiry["follow_up_state"] == "due_today"

    # 1b. Duplicate check: the same number again is listed; staff close it as a duplicate.
    check = api.call(
        staff,
        "POST",
        f"{base}/enquiries/duplicates/search",
        json={
            "academic_year_id": str(school.ids["year"]),
            "class_id": str(school.ids["class_ix"]),
            "phone": phone,
        },
    )
    assert check.status_code == 200, check.text
    assert [d["id"] for d in check.json()["duplicates"]] == [eid]
    twin = api.call(
        staff,
        "POST",
        f"{base}/enquiries",
        json={
            "academic_year_id": str(school.ids["year"]),
            "class_id": str(school.ids["class_ix"]),
            "child_first_name": "Ishani",
            "guardian_name": "Synthetic Father Kiran",
            "phone": phone,
            "source": "phone",
        },
        headers=_key(),
    ).json()
    assert {d["id"] for d in twin["duplicates"]} == {eid}
    closed = api.call(
        staff,
        "POST",
        f"{base}/enquiries/{twin['id']}:mark-duplicate",
        json={"duplicate_of": eid},
        headers=_ifm(twin["version"]),
    )
    assert closed.status_code == 200, closed.text
    assert (closed.json()["stage"], closed.json()["lost_reason"]) == ("closed_lost", "duplicate")

    # 1c. Sibling check: a number that belongs to a current guardian suggests the sibling link.
    sibling_phone = A.phone_number()
    elder = SW.create(school, name="Synthetica Elder Sibling", section_key="section_10a")
    elder_guardian = SW.add_guardian(
        school, elder, full_name="Synthetic Parent Ramesh", phone=sibling_phone
    )
    sib = api.call(
        staff,
        "POST",
        f"{base}/enquiries/duplicates/search",
        json={
            "academic_year_id": str(school.ids["year"]),
            "class_id": str(school.ids["class_ix"]),
            "phone": sibling_phone,
        },
    ).json()
    assert [s["guardian_id"] for s in sib["siblings"]] == [str(elder_guardian)]

    # 1d. The daily follow-up reminder reaches the assignee's bell, linked to the desk.
    assert admissions.send_reminders(tid) >= 1
    due = [n for n in bell(api, staff) if n["template_key"] == "admissions.follow_up.due"]
    assert due, bell(api, staff)
    assert due[0]["resource_type"] == "admissions_desk"

    # 1e. A call is logged; the visit is booked and the WhatsApp confirmation goes out.
    called = api.call(
        staff,
        "POST",
        f"{base}/enquiries/{eid}:log-call",
        json={
            "outcome": "reached",
            "next_follow_up_on": (today + dt.timedelta(days=2)).isoformat(),
        },
        headers=_ifm(enquiry["version"]),
    )
    assert called.status_code == 200, called.text
    at = (dt.datetime.now(dt.UTC) + dt.timedelta(days=2)).replace(microsecond=0).isoformat()
    moved = api.call(
        staff,
        "POST",
        f"{base}/enquiries/{eid}:stage",
        json={"stage": "visit_scheduled", "appointment_at": at},
        headers=_ifm(called.json()["version"]),
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["can_send_confirmation"] is True
    sent = api.call(
        staff,
        "POST",
        f"{base}/enquiries/{eid}:send-confirmation",
        headers=_ifm(moved.json()["version"]),
    )
    assert sent.status_code == 200, sent.text
    assert "admissions.confirmation" in drain(admin_engine, tid)
    detail = api.call(staff, "GET", f"{base}/enquiries/{eid}").json()
    assert detail["timeline"][0]["message_status"] == "sent", detail["timeline"][0]
    assert any(m["to"].endswith(phone) for m in STATE.sent)
    version = detail["version"]
    for stage in ("visited", "application", "offered"):
        step = api.call(
            staff, "POST", f"{base}/enquiries/{eid}:stage", json={"stage": stage},
            headers=_ifm(version),
        )  # fmt: skip
        assert step.status_code == 200, (stage, step.text)
        version = step.json()["version"]

    # 2. Admitted with the admission fee: student, guardian, receipt, the Fees tab.
    preview = api.call(clerk, "GET", f"{base}/enquiries/{eid}/admit-preview")
    assert preview.status_code == 200, preview.text
    assert preview.json()["can_collect_fee"] is True
    admitted_on = today - dt.timedelta(days=21)
    res = api.call(
        clerk,
        "POST",
        f"{base}/enquiries/{eid}:admit",
        json={
            "full_name": "Synthetica Ishani Rao",
            "date_of_birth": "2012-07-09",
            "gender": "female",
            "admission_no": preview.json()["proposed_admission_no"] or f"Q4/{uuid.uuid4().hex[:6]}",
            "admission_date": admitted_on.isoformat(),
            "section_id": str(section),
            "roll_no": "41",
            "relationship": "mother",
            "fee": {"plan_id": str(school.setup.plan_id), "amount": "1000.00", "mode": "cash"},
        },
        headers={**_ifm(version), **_key()},
    )
    assert res.status_code == 201, res.text
    admitted = res.json()
    sid, gid = admitted["student_id"], admitted["guardian_id"]
    assert admitted["receipt_number"]
    ran = drain(admin_engine, tid)
    assert "student.values.changed" in ran, ran
    receipt = api.call(clerk, "GET", f"/api/v1/fees/receipts/{admitted['receipt_id']}")
    assert receipt.status_code == 200, receipt.text
    assert receipt.json()["student_id"] == sid
    accounts = api.call(clerk, "GET", f"/api/v1/students/{sid}/fee-accounts")
    assert accounts.status_code == 200, accounts.text
    assert [a["account_id"] for a in accounts.json()] == [receipt.json()["account_id"]]
    overview = api.call(staff, "GET", f"{base}/overview").json()
    ix = next(c for c in overview["classes"] if c["class_id"] == str(school.ids["class_ix"]))
    assert ix["placed"] >= 1
    assert overview["stage_counts"].get("admitted") == 1
    enrolments = api.call(clerk, "GET", f"/api/v1/students/{sid}/enrollments").json()
    assert [(e["section_id"], e["status"]) for e in enrolments] == [(str(section), "active")]

    # 3. Daily attendance by the class teacher; the offline draft's retry saves nothing again.
    days = _weekdays_before(today, 4)
    assert sid in roster(api, teacher, section, days[0])
    body = {
        "entries": [
            {"student_id": sid, "on_date": d.isoformat(), "status": s}
            for d, s in zip(days, ("present", "absent", "absent", "absent"), strict=True)
        ]
    }
    draft_key = {"Idempotency-Key": f"draft-{uuid.uuid4().hex}"}
    saved = api.call(teacher, "POST", f"/api/v1/sections/{section}/attendance", json=body,
                     headers=draft_key)  # fmt: skip
    assert saved.status_code == 200, saved.text
    retry = api.call(teacher, "POST", f"/api/v1/sections/{section}/attendance", json=body,
                     headers=draft_key)  # fmt: skip
    assert retry.status_code == 200, retry.text
    assert retry.headers.get("Idempotent-Replayed") == "true"
    drain(admin_engine, tid)

    # 4a. Board eligibility at 75 %: the window and Class IX, then the child is below it.
    year = school.ids["year"]
    put = api.call(
        principal,
        "PUT",
        f"/api/v1/academic-years/{year}/attendance-eligibility/settings",
        json={
            "starts_on": W.YEAR_STARTS.isoformat(),
            "ends_on": min(today + dt.timedelta(days=40), W.YEAR_ENDS).isoformat(),
            "class_codes": ["X", "XII", "IX"],
        },
        headers=_ifm(0),
    )
    assert put.status_code == 200, put.text
    elig = api.call(teacher, "GET", f"/api/v1/sections/{section}/attendance-eligibility")
    assert elig.status_code == 200, elig.text
    mine = next(s for s in elig.json()["students"] if s["student"]["student_id"] == sid)
    assert (mine["attended"], mine["counted_days"], mine["percent"]) == (1, 4, 25.0)
    assert mine["status"] in ("at_risk", "short"), mine

    # 5. The join slip (before the letter's WhatsApp message): JOIN from the guardian's number.
    slips = api.call(
        clerk,
        "POST",
        "/api/v1/messaging/join-slips",
        json={"student_ids": [sid], "categories": ["attendance", "notices"]},
    )
    assert slips.status_code == 200, slips.text
    assert phone not in slips.text
    code = re.findall(r"JOIN ([A-Z0-9]{8})", slips.text)[0]
    waba = M.live_account(school).waba_id
    M.deliver_webhook(api, school, M.inbound(waba, "91" + phone, text_body=f"JOIN {code}"))
    drain(admin_engine, tid)
    optins = api.call(clerk, "GET", f"/api/v1/guardians/{gid}/optins")
    assert optins.status_code == 200, optins.text
    state = {c["category"]: c["status"] for c in optins.json()["categories"]}
    assert state.get("attendance") == "opted_in", optins.json()
    assert state.get("notices") == "opted_in", optins.json()

    # 4b. The shortage letter, delivered by WhatsApp to the opted-in guardian.
    issued = api.call(
        principal,
        "POST",
        f"/api/v1/sections/{section}/attendance-letters",
        json={"student_ids": [sid], "kind": "below_threshold", "delivery": "whatsapp"},
        headers=_key(),
    )
    assert issued.status_code == 201, issued.text
    batch = issued.json()["batch_id"]
    pre = api.call(principal, "POST", f"/api/v1/attendance-letter-batches/{batch}/whatsapp/preview")
    assert pre.status_code == 200, pre.text
    assert pre.json()["recipients"] == 1, pre.json()
    queued = api.call(
        principal,
        "POST",
        f"/api/v1/attendance-letter-batches/{batch}/whatsapp",
        json={"preview_token": pre.json()["preview_token"]},
        headers=_key(),
    )
    assert queued.status_code == 202, queued.text
    sends.send_due(tid, now=S.at(12, days=1))
    letters = [
        m for m in STATE.sent if m["to"] == "91" + phone and "attendance_letter" in m["name"]
    ]
    assert len(letters) == 1, STATE.sent
    register = api.call(principal, "GET", "/api/v1/attendance-letters", params={"student_id": sid})
    assert register.status_code == 200, register.text
    assert [i["batch_id"] for i in register.json()["items"]] == [batch]

    # 6. A TC request logged 9 days ago is overdue; the daily count reaches principal and office.
    tc_req = api.call(
        clerk,
        "POST",
        "/api/v1/tc-requests",
        json={
            "student_id": sid,
            "received_on": (today - dt.timedelta(days=9)).isoformat(),
            "channel": "paper",
            "leaving_date": today.isoformat(),
            "leaving_reason": "parent_transferred",
        },
        headers=_key(),
    )
    assert tc_req.status_code == 201, tc_req.text
    rid = tc_req.json()["id"]
    listed = api.call(principal, "GET", "/api/v1/tc-requests").json()
    assert listed["overdue_count"] == 1
    assert next(r for r in listed["data"] if r["id"] == rid)["overdue"] is True
    assert tc_overdue.send_reminders(tid, day=today) >= 2
    for who in (principal, clerk):
        overdue = [n for n in bell(api, who) if n["template_key"] == "tc_request.overdue"]
        assert overdue, bell(api, who)
        assert overdue[0]["params"]["count"] == 1
        # It opens Certificates > TC requests (the web's list link for this type).
        assert overdue[0]["resource_type"] == "tc_request_list"

    # 7. The TC: prepared by the office (the request follows), approved by the principal.
    # The admit form takes only the register's core values (FR-ENQ-024); the preview says the
    # father's name is still empty and the office types it (and the mother's) from the register.
    pv = api.call(
        clerk,
        "GET",
        f"/api/v1/students/{sid}/certificates/preview",
        params={"certificate_type": "transfer"},
    )
    assert [b["attribute_key"] for b in pv.json()["blockers"]] == ["father_name"]
    for key, value in (
        ("father_name", "Synthetic Father Rao"),
        ("mother_name", "Synthetic Mother Kavya"),
    ):
        typed = api.call(
            clerk,
            "POST",
            f"/api/v1/students/{sid}/values",
            json={"attribute_key": key, "source": "admission_register", "value": value},
            headers=_key(),
        )
        assert typed.status_code == 201, typed.text
    pv = api.call(
        clerk,
        "GET",
        f"/api/v1/students/{sid}/certificates/preview",
        params={"certificate_type": "transfer"},
    )
    assert pv.json()["blockers"] == [], pv.json()["blockers"]
    tc = api.call(
        clerk,
        "POST",
        f"/api/v1/students/{sid}/certificates",
        json={
            "certificate_type": "transfer",
            "inputs": {"leaving_date": today.isoformat(), "leaving_reason": "parent_transferred",
                       "promotion": "promoted", "conduct": "good"},
        },
        headers=_key(),
    )  # fmt: skip
    assert tc.status_code == 201, tc.text
    pending = tc.json()
    assert pending["status"] == "pending"
    assert api.call(clerk, "GET", f"/api/v1/tc-requests/{rid}").json()["status"] == "in_preparation"
    full = api.call(principal, "GET", f"/api/v1/certificates/{pending['id']}").json()
    approved = api.call(
        principal,
        "POST",
        f"/api/v1/certificates/{pending['id']}/approve",
        headers=_ifm(full["version"]),
        json={"note": None, "draft_sha256": full["draft_sha256"]},
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "issued"
    assert "certificate.render_requested" in drain(admin_engine, tid)
    cert = api.call(clerk, "GET", f"/api/v1/certificates/{pending['id']}").json()
    assert cert["pdf_status"] == "ready", cert
    code_out = api.call(clerk, "GET", f"/api/v1/certificates/{pending['id']}/verification").json()
    assert code_out["status"] == "active", code_out
    public = api.client.request(
        "GET",
        f"/api/v1/public/certificates/{code_out['code'].replace('-', '').upper()}",
        headers={SERVICE_TOKEN_HEADER: issue_service_token()},
    )
    assert public.status_code == 200, public.text
    assert public.json()["serial"] == approved.json()["serial"]
    ready = api.call(clerk, "GET", f"/api/v1/tc-requests/{rid}")
    assert ready.json()["status"] == "ready", ready.json()
    handed = api.call(
        clerk,
        "POST",
        f"/api/v1/tc-requests/{rid}/status",
        json={"status": "issued"},
        headers=_ifm(ready.json()["version"]),
    )
    assert handed.status_code == 200, handed.text
    assert handed.json()["status"] == "issued"
    # Nothing is overdue any more: tomorrow's run tells nobody.
    assert api.call(principal, "GET", "/api/v1/tc-requests").json()["overdue_count"] == 0
    assert tc_overdue.send_reminders(tid, day=today + dt.timedelta(days=1)) == 0

    # 8. The enrolment ended and the student left: off the register, eligibility and slips.
    assert api.call(clerk, "GET", f"/api/v1/students/{sid}").json()["status"] == "left"
    ended = api.call(clerk, "GET", f"/api/v1/students/{sid}/enrollments").json()
    assert [(e["status"], e["ended_on"]) for e in ended] == [("transferred", today.isoformat())]
    assert sid not in roster(api, teacher, section, today)
    # FR-ATT-089 (D107): a past day can still be corrected by the class teacher.
    register = f"/api/v1/sections/{section}/attendance"
    past = api.call(teacher, "GET", register, params={"date": days[1].isoformat()}).json()
    mine = next(s for s in past["students"] if s["student"]["student_id"] == sid)
    assert (mine["status"], mine["left_on"]) == ("absent", today.isoformat())
    entry = {
        "student_id": sid,
        "on_date": days[1].isoformat(),
        "status": "leave",
        "expected_version": mine["version"],
    }
    fixed = api.call(teacher, "POST", register, json={"entries": [entry]})
    assert fixed.status_code == 200, fixed.text
    assert fixed.json()["written"] == 1
    drain(admin_engine, tid)
    after = api.call(teacher, "GET", f"/api/v1/sections/{section}/attendance-eligibility").json()
    assert sid not in {s["student"]["student_id"] for s in after["students"]}
    gone = api.call(
        clerk,
        "POST",
        "/api/v1/messaging/join-slips",
        json={"section_id": str(section), "categories": ["notices"]},
    )
    assert gone.status_code in (200, 409), gone.text
    assert "Synthetica Ishani Rao" not in gone.text

    # 9. Fees: "left with dues" lists the child with the balance still owed.
    lwd = api.call(accountant, "GET", "/api/v1/fees/reports/left-with-dues")
    assert lwd.status_code == 200, lwd.text
    row = next((r for r in lwd.json()["rows"] if r["student_id"] == sid), None)
    assert row is not None, lwd.json()
    assert row["status"] == "left"
    assert Decimal(row["balance"]) > 0
