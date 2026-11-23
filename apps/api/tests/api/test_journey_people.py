"""Journey Q4-3: people and compliance, end to end over HTTP (wave Q4, lead decisions D103).

One synthetic CBSE school, the real routes in sequence as the role that does each step, and every
worker step run eagerly (the outbox consumers through ``ops.OUTBOX_ROUTES``, the beat bodies of
``compliance.expiry_reminders`` and ``brief.build_weekly`` for this school only):

1. The owner switches the staff register on (FR-STF-001); the office admin adds a driver without
   a login and a teacher with one (FR-STF-004, FR-STF-005). The owner holds no ``staff.read``
   (ADR-0067 decision 6; waits on an owner decision, not changed here).
2. The office admin invites a class teacher (FR-IAM-010); she accepts (FR-IAM-013) and the
   school's user admins get the accepted notice in their bell (FR-IAM-031); she is linked in the
   register.
3. Trainings with ticks (FR-STF-020..022) and verification status (FR-STF-010..014).
4. A policy is added and staff are asked (FR-COMP-056); the invited teacher acknowledges the exact
   document version (FR-COMP-063); a paper briefing in the register counts people without a login
   (FR-STF-033); the review date comes due and the beat job reminds the managers (FR-COMP-061).
5. A committee with members, a meeting and the composition hints (FR-CMT-001..019).
6. Safety drills and periodic checks, one overdue, reminded by the same beat job (FR-COMP-046..051).
7. Compliance certificates: renewal keeps history (FR-COMP-004); reminders at 90/60/30/7/0 days
   reach the managers' bell (FR-COMP-011..013).
8. The wellbeing checklist counts the register's wellbeing training (FR-STF-032, FR-WEL-013); the
   wellbeing referral register stays off by default (FR-WEL-031).
9. The CBSE disclosure: the draft shows the expired certificate, publishing warns, the frozen
   snapshot renders through the outbox and the public page answers it (FR-COMP-020..021,
   FR-DISC-001..011, FR-DISC-020..022).
10. The go-live checklist's staff register step counts the register (FR-ONB-031).
11. The weekly brief for the owner and the principal: counts only, small cells hidden
    (FR-BRF-001..013).

Synthetic data only (invariant 11).
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import sys
import uuid
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import Engine, text

from app.brief import service as brief
from app.compliance import service as compliance
from app.compliance import tasks as compliance_tasks
from app.core import pdf
from app.core import ratelimit as rl
from app.core.db import tenant_session
from app.ops import service as ops
from app.tenancy import service as tenancy

pytestmark = pytest.mark.db

_HERE = Path(__file__).resolve()
TESTS = _HERE.parents[1]


def _load(name: str, path: Path) -> ModuleType:
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


W = _load("sos_test_api_world", _HERE.with_name("world.py"))
C = _load("sos_test_compliance_support", TESTS / "compliance" / "support.py")
SW = _load("sos_test_student_world", TESTS / "students" / "student_world.py")
D = _load("sos_test_documents_support", TESTS / "documents" / "support.py")
P = _load("sos_test_public_support", TESTS / "public" / "support.py")

IST = ZoneInfo("Asia/Kolkata")
STAFF = "/api/v1/staff-register"
COMP = "/api/v1/compliance"
DISC = "/api/v1/disclosure"
DISCLOSURE_INPUTS = {
    "affiliation_no": "1130001",
    "school_code": "45001",
    "principal_qualification": "M.Sc., B.Ed.",
    "school_email": "office@synthetic-school.example",
    "contact_phone": "040 2345 6789",
}


def today() -> dt.date:
    return dt.datetime.now(IST).date()


class FakeRenderer:
    """No Chromium in tests: a small valid PDF for every page."""

    def render(self, html: str) -> bytes:
        data: bytes = D.pdf()
        return data

    def render_png(self, html: str, *, width_px: int) -> bytes:  # pragma: no cover - unused
        raise NotImplementedError


@pytest.fixture
def school(admin_engine: Engine) -> Iterator[Any]:
    SW.configure_keyring()
    D.memory_store()
    s = C.make_school(admin_engine, boards=["CBSE"])
    pdf.set_renderer(FakeRenderer())
    try:
        yield s
    finally:
        pdf.set_renderer(None)


def drain(admin: Engine, tenant_id: uuid.UUID) -> list[str]:
    """Relay this school's pending outbox events to their consumers, eagerly, until none is left;
    other schools' events stay where they are (recipe 53bc44b0)."""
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


def beat_reminders(monkeypatch: pytest.MonkeyPatch, tenant_id: uuid.UUID) -> dict[str, int]:
    """The ``compliance.expiry_reminders`` beat body (every sender) for this school only."""
    import sos_worker.celery_app as worker

    entries = {e["task"] for e in worker.celery_app.conf.beat_schedule.values()}
    assert compliance_tasks.REMINDER_TASK in entries
    with monkeypatch.context() as m:
        m.setattr(tenancy, "list_tenant_ids", lambda _s, _st: [tenant_id])
        result = worker.celery_app.tasks[compliance_tasks.REMINDER_TASK].apply()
    assert result.successful(), result.traceback
    totals = result.result
    assert isinstance(totals, dict), totals
    return {str(k): int(v) for k, v in totals.items()}


def ok(api: Any, who: Any, method: str, path: str, status: int = 200, **kw: Any) -> Any:
    res = api.call(who, method, path, **kw)
    assert res.status_code == status, f"{method} {path}: {res.status_code} {res.text}"
    return res.json() if res.content else None


def bell(api: Any, who: Any, template: str) -> list[dict[str, Any]]:
    data = ok(api, who, "GET", "/api/v1/notifications", params={"limit": 100})["data"]
    return [n for n in data if n["template_key"] == template]


def test_Q4_3_people_and_compliance_journey(  # noqa: PLR0915 - one journey
    school: Any, api: Any, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    tid = school.tenant_id
    owner, principal = school.people["owner"], school.people["principal"]
    office, teacher = school.people["office_admin"], school.people["teacher"]

    # 1. The staff register is off by default; the owner switches it on.
    hidden = api.call(principal, "GET", STAFF)
    assert hidden.status_code == 404
    assert hidden.json()["code"] == "module_hidden"
    tenant = api.call(owner, "GET", "/api/v1/tenant")
    assert "staff" in tenant.json()["modules_hidden"]
    on = api.call(
        owner,
        "PATCH",
        "/api/v1/tenant",
        json={"staff_register_enabled": True},
        headers={"If-Match": tenant.headers["ETag"]},
    )
    assert on.status_code == 200, on.text
    assert "staff" not in on.json()["modules_hidden"]
    # The owner holds no staff.read (ADR-0067 decision 6; owner decision pending, listed).
    assert api.call(owner, "GET", STAFF).status_code == 403
    driver = ok(
        api,
        office,
        "POST",
        STAFF,
        201,
        json={
            "full_name": "Synthetic Driver Ramesh",
            "designation": "Bus driver",
            "category": "transport",
            "works_with_children": True,
            "joined_on": "2024-06-01",
            "phone": "9000000101",
        },
    )
    assert driver["login"] is None
    linked = ok(
        api,
        office,
        "POST",
        STAFF,
        201,
        json={
            "full_name": "Synthetic Teacher Kavya",
            "designation": "TGT Science",
            "category": "teaching",
            "joined_on": "2023-06-01",
            "membership_id": str(teacher.membership_id),
        },
    )
    assert linked["login"]["membership_id"] == str(teacher.membership_id)

    # 2. A class teacher is invited, accepts, and the user admins hear about it.
    subject = f"sub-{uuid.uuid4().hex}"
    invited = ok(
        api,
        office,
        "POST",
        "/api/v1/users",
        201,
        json={
            "idp_subject": subject,
            "display_name": "Synthetic Class Teacher Meena",
            "email": f"meena-{uuid.uuid4().hex[:6]}@example.test",
            "preferred_language": "en",
            "roles": ["class_teacher"],
            "scopes": [{"type": "section", "ref": str(school.ids["section_9a"])}],
        },
    )
    meena = W.Person(
        "class_teacher",
        uuid.UUID(invited["id"]),
        uuid.UUID(invited["membership_id"]),
        subject,
        "Synthetic Class Teacher Meena",
    )
    assert ok(api, meena, "POST", "/api/v1/me/accept-invitations")["accepted"] == [str(tid)]
    for admin in (owner, office, principal):
        notices = bell(api, admin, "membership.invitation_accepted")
        assert [n["resource_id"] for n in notices] == [str(meena.user_id)], admin.role
        assert "Synthetic Class Teacher Meena" in notices[0]["title"]
    assert bell(api, teacher, "membership.invitation_accepted") == []
    meena_row = ok(
        api,
        office,
        "POST",
        STAFF,
        201,
        json={
            "full_name": "Synthetic Class Teacher Meena",
            "designation": "PRT",
            "category": "teaching",
            "membership_id": str(meena.membership_id),
        },
    )
    assert meena_row["login"]["membership_id"] == str(meena.membership_id)
    register = ok(api, principal, "GET", STAFF)
    assert {i["id"] for i in register["items"]} == {driver["id"], linked["id"], meena_row["id"]}

    # 3. Trainings with ticks, and the verification status.
    held = today() - dt.timedelta(days=3)
    training = ok(
        api,
        office,
        "POST",
        f"{STAFF}/trainings",
        201,
        json={
            "held_on": held.isoformat(),
            "topic": "psychological_first_aid",
            "provider": "Synthetic District Child Protection Unit",
            "staff_ids": [driver["id"]],
        },
    )
    ticked = ok(
        api,
        office,
        "PUT",
        f"{STAFF}/trainings/{training['id']}/attendance",
        json={"staff_ids": [driver["id"], linked["id"]]},
        headers={"If-Match": 'W/"1"'},
    )
    assert {p["id"] for p in ticked["attendee_list"]} == {driver["id"], linked["id"]}
    check = ok(
        api,
        office,
        "POST",
        f"{STAFF}/{driver['id']}/verifications",
        201,
        json={
            "kind": "police",
            "requested_on": (today() - dt.timedelta(days=60)).isoformat(),
            "received_on": (today() - dt.timedelta(days=30)).isoformat(),
            "issuer": "Synthetic Town police station",
            "result": "clear",
        },
    )
    assert check["state"] == "clear"
    safety = ok(api, principal, "GET", f"{STAFF}/safety")
    assert safety["counts"], safety

    # 4. A policy, the exact-version acknowledgement, a paper briefing, the review reminder.
    doc = C.document(admin_engine, school, purpose="policy")
    policy = ok(
        api,
        office,
        "POST",
        f"{COMP}/policies",
        201,
        json={
            "title": "Child protection policy",
            "document_id": str(doc),
            "ack_roles": ["class_teacher"],
        },
    )
    asked = bell(api, meena, "compliance.policy.acknowledge")
    assert [n["resource_id"] for n in asked] == [policy["id"]]
    mine = ok(api, meena, "GET", f"{COMP}/my-policies")
    assert mine["pending"] == 1
    file = ok(api, meena, "GET", f"{COMP}/my-policies/{policy['id']}/file")
    version = file["document_version_id"]
    assert version == policy["current_version_id"]
    acked = ok(
        api,
        meena,
        "POST",
        f"{COMP}/my-policies/{policy['id']}:acknowledge",
        json={"document_version_id": version},
    )
    assert acked["needs_ack"] is False
    ok(
        api,
        office,
        "POST",
        f"{STAFF}/trainings",
        201,
        json={
            "held_on": today().isoformat(),
            "topic": "policy_briefing",
            "policy_id": policy["id"],
            "provider": "Synthetic Principal",
            "staff_ids": [driver["id"]],
        },
    )
    detail = ok(api, office, "GET", f"{COMP}/policies/{policy['id']}")
    assert detail["acknowledged"] == 1
    assert detail["briefed_offline"] == 1
    due_body = {
        "title": "Child protection policy",
        "document_id": str(doc),
        "ack_roles": ["class_teacher"],
        "review_due": (today() + dt.timedelta(days=7)).isoformat(),
    }
    updated = ok(
        api,
        office,
        "PUT",
        f"{COMP}/policies/{policy['id']}",
        json=due_body,
        headers={"If-Match": f'W/"{detail["version"]}"'},
    )
    assert updated["review_state"] == "due_soon"

    # 5. A committee: members, a meeting and the composition hints.
    committee = ok(
        api,
        office,
        "POST",
        f"{COMP}/committees",
        201,
        json={"kind": "school_safety_committee", "term_start": "2026-06-01"},
    )
    assert committee["composition_state"] == "incomplete"
    assert {i["code"] for i in committee["issues"]} >= {"too_few_members", "role_missing"}
    members = f"{COMP}/committees/{committee['id']}/members"
    for body in (
        {"category": "staff", "membership_id": str(principal.membership_id), "role": "chairperson"},
        {"category": "parent", "name": "Synthetic Parent Suresh", "role": "parent_member"},
    ):
        partial = ok(api, office, "POST", members, 201, json=body)
    assert partial["active_members"] == 2
    assert {i["code"] for i in partial["issues"]} == {"too_few_members"}
    with_parent = ok(
        api,
        office,
        "POST",
        members,
        201,
        json={"category": "staff", "membership_id": str(teacher.membership_id), "role": "member"},
    )
    assert with_parent["composition_state"] == "ok", with_parent["issues"]
    listed = ok(api, owner, "GET", f"{COMP}/committees")
    assert listed["counts"]["composition_incomplete"] == 0
    meeting = ok(
        api,
        office,
        "POST",
        f"{COMP}/committees/{committee['id']}/meetings",
        201,
        json={
            "held_on": (today() - dt.timedelta(days=2)).isoformat(),
            "attendee_ids": [m["id"] for m in with_parent["members"]],
            "minutes_text": "Reviewed the fire exits.",
        },
    )
    after = ok(api, owner, "GET", f"{COMP}/committees/{committee['id']}")
    assert after["last_meeting_on"] == meeting["held_on"]

    # 6. Safety drills and periodic checks, one overdue.
    ok(
        api,
        office,
        "POST",
        f"{COMP}/checks/entries",
        201,
        json={
            "kind": "fire_drill",
            "done_on": (today() - dt.timedelta(days=10)).isoformat(),
            "participants_count": 412,
            "duration_minutes": 6,
            "result": "ok",
        },
    )
    ok(
        api,
        office,
        "POST",
        f"{COMP}/checks/entries",
        201,
        json={"kind": "disaster_drill", "done_on": (today() - dt.timedelta(days=400)).isoformat(),
              "participants_count": 400, "duration_minutes": 9},
    )  # fmt: skip
    checks = ok(api, owner, "GET", f"{COMP}/checks")
    states = {s["kind"]: s["state"] for s in checks["statuses"]}
    assert states["fire_drill"] == "ok"
    assert states["disaster_drill"] == "overdue"

    # 7. Certificates: record, renew with history, reminders on the lead days.
    first = ok(
        api,
        office,
        "POST",
        f"{COMP}/certificates",
        201,
        json={
            "kind": "fire_noc",
            "valid_from": (today() - dt.timedelta(days=1000)).isoformat(),
            "valid_until": (today() + dt.timedelta(days=20)).isoformat(),
        },
    )
    renewed = ok(
        api,
        office,
        "POST",
        f"{COMP}/certificates",
        201,
        json={"kind": "fire_noc", "valid_until": (today() + dt.timedelta(days=90)).isoformat()},
    )
    history = ok(api, owner, "GET", f"{COMP}/certificates/{renewed['id']}")
    assert [h["id"] for h in history["history"]] == [first["id"]]
    # An expired building safety certificate (warned on the disclosure in step 9).
    building_doc = C.document(admin_engine, school)
    ok(
        api,
        office,
        "POST",
        f"{COMP}/certificates",
        201,
        json={
            "kind": "building_safety",
            "valid_until": (today() - dt.timedelta(days=3)).isoformat(),
            "document_id": str(building_doc),
        },
    )
    totals = beat_reminders(monkeypatch, tid)
    assert totals.get("failed", 0) == 0, totals
    expiring = bell(api, principal, "compliance.certificate.expiring")
    by_resource = {n["resource_id"] for n in expiring}
    assert renewed["id"] in by_resource  # the 90-day notice
    review = bell(api, office, "compliance.policy.review_due")
    assert [n["resource_id"] for n in review] == [policy["id"]]
    assert bell(api, office, "compliance.check.due"), "the overdue disaster drill is reminded"
    # The later lead days, as the daily job would see them (60, 30, 7 and 0 days left).
    for days_left in (60, 30, 7, 0):
        day = today() + dt.timedelta(days=90 - days_left)
        assert compliance.send_reminders(tid, day=day) >= 1, days_left
    with admin_engine.connect() as c:
        lead: int | None = c.execute(
            text("SELECT last_reminded_lead FROM ops.compliance_certificates WHERE id = :i"),
            {"i": renewed["id"]},
        ).scalar_one()
    assert lead == 0
    expiring = bell(api, principal, "compliance.certificate.expiring")
    days = sorted(
        (n["params"]["days"] for n in expiring if n["resource_id"] == renewed["id"]), reverse=True
    )
    assert days == [90, 60, 30, 7, 0], days

    # 8. The wellbeing checklist counts the register's wellbeing training; referrals stay off.
    wellbeing = ok(api, principal, "GET", f"{COMP}/wellbeing")
    assert wellbeing["training"]["last_held_on"] == held.isoformat()
    settings = ok(api, principal, "GET", "/api/v1/wellbeing/referral-settings")
    assert settings["enabled"] is False
    referrals = api.call(principal, "GET", "/api/v1/wellbeing/referrals")
    assert referrals.status_code == 404
    assert referrals.json()["code"] == "module_hidden"

    # 9. The CBSE disclosure: draft, the expired-certificate warning, publish, the public page.
    draft = api.call(owner, "GET", f"{DISC}/draft")
    assert draft.status_code == 200, draft.text
    body = draft.json()
    assert body["staff_register_on"] is True
    (building,) = body["certificates"]["building_safety"]
    assert building["state"] == "expired"
    saved = api.call(
        owner,
        "PUT",
        f"{DISC}/draft",
        json={
            "inputs": DISCLOSURE_INPUTS,
            "documents": {"building_safety": [str(building_doc)]},
            "teacher_count_source": "staff_register",
        },
        headers={"If-Match": draft.headers["ETag"]},
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["teacher_count_source_used"] == "staff_register"
    assert saved.json()["from_schoolos"]["teachers_total"]["value"] == "2"
    published = ok(
        api, owner, "POST", f"{DISC}/publish", 201, json={"confirm_no_student_data": True}
    )
    events = W.audit_events(admin_engine, tid, "disclosure.published")
    assert events[-1]["summary"]["expired_certificates"] == ["building_safety"]
    assert "disclosure.render_requested" in drain(admin_engine, tid)
    snapshot = ok(api, owner, "GET", f"{DISC}/snapshots/{published['id']}")
    assert (snapshot["pdf_status"], snapshot["html_status"]) == ("ready", "ready"), snapshot
    url = ok(api, owner, "GET", f"{DISC}/link")["url"]
    key = str(url).rsplit("/", 1)[1]
    rl.get_rate_limiter().store.reset()  # type: ignore[attr-defined]
    public = P.public_call(api.client, "GET", f"/api/v1/public/disclosure/{key}")
    assert public.status_code == 200, public.text

    # 10. The go-live checklist's staff register step.
    steps = {s["key"]: s for s in ok(api, principal, "GET", "/api/v1/go-live")["steps"]}
    assert steps["staff_register"]["status"] == "done"
    assert steps["staff_register"]["counts"] == {"working": 3, "teaching": 2}
    owner_steps = {s["key"]: s for s in ok(api, owner, "GET", "/api/v1/go-live")["steps"]}
    assert owner_steps["staff_register"]["status"] == "restricted"  # no staff.read (listed)

    # 11. The weekly brief: counts only, small cells hidden.
    for i in range(2):
        SW.create(school, name=f"Synthetic Brief Pupil {i}", section_key="section_9a")
    live = ok(api, owner, "GET", "/api/v1/brief/weekly")
    assert live["stored"] is False
    assert live["readiness"], live
    for line in live["readiness"]:
        assert line["students"] is None  # 2 students: fewer than small_cell_min
    with tenant_session(tid) as db:
        assert brief.build_week(db, today=today()) == 2  # owner and principal
    for reader in (owner, principal):
        notices = bell(api, reader, brief.TEMPLATE)
        assert len(notices) == 1, reader.role
        stored = ok(api, reader, "GET", "/api/v1/brief/weekly")
        assert stored["stored"] is True
        assert "Synthetic" not in str(stored)  # counts only, never a name
    assert api.call(office, "GET", "/api/v1/brief/weekly").status_code == 403
