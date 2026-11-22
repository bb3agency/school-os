"""The committees register over HTTP (FC-05; FR-CMT-005..FR-CMT-028; ADR-0068). Real database
(RLS), synthetic data only."""

from __future__ import annotations

import datetime as dt
import importlib.util
import sys
import uuid
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from sqlalchemy import Engine, text
from tests.text_checks import without_ids

from app.compliance import committees
from app.core.db import tenant_session
from app.core.redaction import verhoeff_check_digit
from app.students import crypto

pytestmark = pytest.mark.db
S = sys.modules["sos_test_compliance_support"]
W = S.W


def _load() -> ModuleType:
    name = "sos_test_compliance_committees_support"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(
            name, Path(__file__).with_name("committees_support.py")
        )
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


X = _load()
COMMITTEES = X.COMMITTEES


@pytest.fixture(autouse=True)
def _keyring() -> None:
    """Phones and minutes are encrypted under the school's key: point the process keyring at
    the synthetic CI wrapper that provisioned the schools."""
    crypto.set_key_wrapper(W.wrapper())


AADHAAR = "23456789012" + verhoeff_check_digit("23456789012")


def _codes(res: Any) -> set[str]:
    return {e["code"] for e in res.json().get("errors", [])}


def _create(api: Any, who: Any, **body: Any) -> dict[str, Any]:
    payload = {"term_start": (S.today() - dt.timedelta(days=60)).isoformat(), **body}
    res = api.call(who, "POST", COMMITTEES, json=payload)
    assert res.status_code == 201, res.text
    out: dict[str, Any] = res.json()
    return out


def _add(api: Any, who: Any, committee_id: str, **body: Any) -> dict[str, Any]:
    res = api.call(who, "POST", f"{COMMITTEES}/{committee_id}/members", json=body)
    assert res.status_code == 201, res.text
    out: dict[str, Any] = res.json()
    return out


def test_FR_CMT_026_read_and_manage_by_role(api: Any, school: Any) -> None:
    for role in S.ROLES:
        who = school.people[role]
        res = api.call(who, "GET", COMMITTEES)
        assert res.status_code == (200 if role in X.READERS else 403), (role, res.text)
        res = api.call(
            who,
            "POST",
            COMMITTEES,
            json={"kind": "other", "name": f"Eco club {role}", "term_start": "2026-06-01"},
        )
        assert res.status_code == (201 if role in X.MANAGERS else 403), (role, res.text)


def test_FR_CMT_026_other_school_is_404(api: Any, school: Any, admin_engine: Engine) -> None:
    other = S.make_school(admin_engine)
    cid = X.committee(admin_engine, other)
    mid = X.member(admin_engine, other, cid)
    meet = X.meeting(admin_engine, other, cid)
    owner = school.people["owner"]
    assert api.call(owner, "GET", f"{COMMITTEES}/{cid}").status_code == 404
    assert api.call(owner, "GET", f"{X.MEETINGS}/{meet}").status_code == 404
    res = api.call(
        owner, "POST", f"{X.MEMBERS}/{mid}:remove", json={}, headers={"If-Match": 'W/"1"'}
    )
    assert res.status_code == 404
    assert api.call(owner, "GET", COMMITTEES).json()["items"] == []


def test_FR_CMT_005_overview_lists_missing_kinds_by_board(api: Any, school: Any) -> None:
    out = api.call(school.people["principal"], "GET", COMMITTEES).json()
    assert out["verified"] is False
    assert "posh_internal_committee" in out["missing_kinds"]
    assert "managing_committee" not in out["missing_kinds"]  # CBSE only; this school is BSEAP
    assert out["staff"]  # a manager gets the staff picker
    kinds = {k["kind"]: k for k in out["kinds"]}
    assert kinds["posh_internal_committee"]["composition"]["asks_gender"] is True
    assert kinds["other"]["applies"] is False
    auditor = api.call(school.people["auditor_readonly"], "GET", COMMITTEES).json()
    assert auditor["staff"] == []


def test_FR_CMT_007_set_up_posh_and_check_composition(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    office = school.people["office_admin"]
    c = _create(api, office, kind="posh_internal_committee")
    assert c["composition_state"] == "incomplete"
    assert c["suggested_term_end"] is not None
    assert c["confidential"] is True
    cid = c["id"]
    _add(
        api,
        office,
        cid,
        category="staff",
        membership_id=str(school.people["principal"].membership_id),
        role="presiding_officer",
        is_woman=True,
    )
    _add(
        api,
        office,
        cid,
        category="staff",
        membership_id=str(school.people["teacher"].membership_id),
        role="employee_member",
        is_woman=False,
    )
    detail = _add(
        api,
        office,
        cid,
        category="staff",
        membership_id=str(school.people["class_teacher"].membership_id),
        role="employee_member",
        is_woman=True,
    )
    codes = {i["code"] for i in detail["issues"]}
    assert "role_missing" in codes  # no external member yet
    assert detail["composition_state"] == "incomplete"
    detail = _add(
        api,
        office,
        cid,
        category="external",
        name="Asha Rao (Mahila Seva NGO)",
        role="external_member",
        is_woman=True,
        phone="+91 98480 22334",
    )
    assert detail["issues"] == []
    assert detail["composition_state"] == "ok"
    ext = next(m for m in detail["members"] if m["category"] == "external")
    assert ext["phone"] == "+91 98480 22334"
    assert ext["has_phone"] is True
    staff = next(m for m in detail["members"] if m["role"] == "presiding_officer")
    assert staff["display_name"]
    # Readers see names and roles, never the phone.
    seen = api.call(school.people["auditor_readonly"], "GET", f"{COMMITTEES}/{cid}").json()
    ext_seen = next(m for m in seen["members"] if m["category"] == "external")
    assert ext_seen["phone"] is None
    assert ext_seen["has_phone"] is True
    # The phone is stored encrypted, and audit carries no name or phone.
    stored = X.row(admin_engine, "committee_members", uuid.UUID(ext["id"]))
    assert b"98480" not in bytes(stored["phone_ciphertext"])
    events = W.audit_events(admin_engine, school.tenant_id, "compliance.committee_member.added")
    assert len(events) == 4
    assert "Asha" not in str(events)
    assert "98480" not in without_ids(events)
    # One active committee per kind.
    res = api.call(
        office,
        "POST",
        COMMITTEES,
        json={"kind": "posh_internal_committee", "term_start": "2026-06-01"},
    )
    assert res.status_code == 409
    assert res.json()["code"] == "committee_exists"


def test_FR_CMT_010_refused_member_inputs(api: Any, school: Any) -> None:
    office = school.people["office_admin"]
    cid = _create(api, office, kind="parent_teacher_association")["id"]
    url = f"{COMMITTEES}/{cid}/members"
    res = api.call(office, "POST", url, json={"category": "staff", "role": "member"})
    assert "membership_required" in _codes(res)
    res = api.call(
        office,
        "POST",
        url,
        json={
            "category": "staff",
            "membership_id": str(school.people["teacher"].membership_id),
            "name": "Typed",
            "role": "treasurer",
            "phone": "9848022334",
            "is_woman": True,
        },
    )
    assert {
        "name_not_for_staff",
        "phone_not_for_staff",
        "unknown_committee_role",
        "gender_not_asked",
    } <= _codes(res)
    res = api.call(
        office,
        "POST",
        url,
        json={"category": "parent", "role": "parent_member", "phone": "12345"},
    )
    assert {"member_name_required", "invalid_phone"} <= _codes(res)
    res = api.call(
        office, "POST", url, json={"category": "parent", "role": "member", "name": AADHAAR}
    )
    assert "aadhaar_full_number_rejected" in _codes(res)
    body = {
        "category": "staff",
        "membership_id": str(school.people["teacher"].membership_id),
        "role": "teacher_member",
    }
    assert api.call(office, "POST", url, json=body).status_code == 201
    res = api.call(office, "POST", url, json=body)
    assert res.status_code == 409
    assert res.json()["code"] == "already_on_committee"


def test_FR_CMT_014_member_leaves_and_phone_is_erased(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    office = school.people["office_admin"]
    cid = _create(api, office, kind="parent_teacher_association")["id"]
    detail = _add(
        api,
        office,
        cid,
        category="parent",
        name="K. Ramesh",
        role="parent_member",
        phone="9848022334",
    )
    (m,) = detail["members"]
    res = api.call(
        office,
        "PUT",
        f"{X.MEMBERS}/{m['id']}",
        json={
            "name": "K. Ramesh Babu",
            "role": "chairperson",
            "from_on": m["from_on"],
            "phone": "9848022334",
        },
        headers={"If-Match": f'W/"{m["version"]}"'},
    )
    assert res.status_code == 200, res.text
    (m,) = res.json()["members"]
    assert m["display_name"] == "K. Ramesh Babu"
    assert m["role"] == "chairperson"
    stale = api.call(
        office, "POST", f"{X.MEMBERS}/{m['id']}:remove", json={}, headers={"If-Match": 'W/"1"'}
    )
    assert stale.status_code == 412
    res = api.call(
        office,
        "POST",
        f"{X.MEMBERS}/{m['id']}:remove",
        json={},
        headers={"If-Match": f'W/"{m["version"]}"'},
    )
    assert res.status_code == 200, res.text
    (m,) = res.json()["members"]
    assert m["status"] == "left"
    assert m["has_phone"] is False
    assert res.json()["active_members"] == 0
    stored = X.row(admin_engine, "committee_members", uuid.UUID(m["id"]))
    assert stored["phone_ciphertext"] is None
    assert stored["name"] == "K. Ramesh Babu"  # kept as the school's record


def test_FR_CMT_019_meeting_with_minutes_masks_aadhaar(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    office = school.people["office_admin"]
    cid = _create(api, office, kind="school_safety_committee")["id"]
    detail = _add(api, office, cid, category="parent", name="P. Suresh", role="parent_member")
    member_id = detail["members"][0]["id"]
    held = S.today() - dt.timedelta(days=2)
    res = api.call(
        office,
        "POST",
        f"{COMMITTEES}/{cid}/meetings",
        json={
            "held_on": held.isoformat(),
            "attendee_ids": [member_id],
            "minutes_text": f"Reviewed the fire exits. Reference {AADHAAR} typed by mistake.",
            "action_points": [
                {"text": "Fix the railing on the second floor", "owner_member_id": member_id}
            ],
        },
    )
    assert res.status_code == 201, res.text
    meeting = res.json()
    assert meeting["masked"] is True
    assert AADHAAR not in meeting["minutes_text"]
    assert "fire exits" in meeting["minutes_text"]
    assert meeting["attendees"][0]["display_name"] == "P. Suresh"
    assert meeting["action_points"][0]["owner_name"] == "P. Suresh"
    stored = X.row(admin_engine, "committee_meetings", uuid.UUID(meeting["id"]))
    assert b"fire exits" not in bytes(stored["minutes_ciphertext"])
    events = W.audit_events(admin_engine, school.tenant_id, "compliance.committee_meeting.recorded")
    assert "fire exits" not in str(events)
    assert "railing" not in str(events)
    after = api.call(school.people["auditor_readonly"], "GET", f"{COMMITTEES}/{cid}").json()
    assert after["last_meeting_on"] == held.isoformat()
    assert after["meetings"][0]["open_actions"] == 1
    # Tick the action done.
    body = {
        "held_on": held.isoformat(),
        "attendee_ids": [member_id],
        "minutes_text": meeting["minutes_text"],
        "action_points": [
            {
                "text": "Fix the railing on the second floor",
                "owner_member_id": member_id,
                "done": True,
            }
        ],
    }
    res = api.call(
        office,
        "PUT",
        f"{X.MEETINGS}/{meeting['id']}",
        json=body,
        headers={"If-Match": 'W/"1"'},
    )
    assert res.status_code == 200, res.text
    assert res.json()["open_actions"] == 0
    assert res.headers["ETag"] == 'W/"2"'


def test_FR_CMT_020_confidential_committee_takes_minutes_as_a_document_only(
    api: Any, school: Any
) -> None:
    office = school.people["office_admin"]
    cid = _create(api, office, kind="posh_internal_committee")["id"]
    res = api.call(
        office,
        "POST",
        f"{COMMITTEES}/{cid}/meetings",
        json={
            "held_on": S.today().isoformat(),
            "minutes_text": "A complaint was heard.",
            "action_points": [{"text": "Write to the parties"}],
        },
    )
    assert {"minutes_text_confidential", "action_points_confidential"} <= _codes(res)
    res = api.call(
        office,
        "POST",
        f"{COMMITTEES}/{cid}/meetings",
        json={
            "held_on": (S.today() + dt.timedelta(days=1)).isoformat(),
            "attendee_ids": [str(uuid.uuid4())],
        },
    )
    assert {"held_in_future", "attendee_not_member"} <= _codes(res)
    res = api.call(
        office, "POST", f"{COMMITTEES}/{cid}/meetings", json={"held_on": S.today().isoformat()}
    )
    assert res.status_code == 201, res.text
    assert res.json()["minutes_text"] is None


def test_FR_CMT_009_dissolve_keeps_the_record_read_only(api: Any, school: Any) -> None:
    office = school.people["office_admin"]
    c = _create(api, office, kind="parent_teacher_association")
    detail = _add(
        api,
        office,
        c["id"],
        category="parent",
        name="M. Rani",
        role="parent_member",
        phone="9848022334",
    )
    res = api.call(
        office,
        "POST",
        f"{COMMITTEES}/{c['id']}:dissolve",
        headers={"If-Match": f'W/"{detail["version"]}"'},
    )
    assert res.status_code == 200, res.text
    out = res.json()
    assert out["status"] == "dissolved"
    assert all(m["status"] == "left" and not m["has_phone"] for m in out["members"])
    res = api.call(
        office,
        "POST",
        f"{COMMITTEES}/{c['id']}/meetings",
        json={"held_on": S.today().isoformat()},
    )
    assert res.status_code == 409
    listing = api.call(office, "GET", COMMITTEES).json()
    assert [d["id"] for d in listing["dissolved"]] == [c["id"]]
    # A new PTA can be set up now.
    _create(api, office, kind="parent_teacher_association")


def test_FR_CMT_018_reminders_for_term_and_meeting(school: Any, admin_engine: Engine) -> None:
    cid = X.committee(
        admin_engine,
        school,
        kind="parent_teacher_association",
        name=None,
        term_start=S.today() - dt.timedelta(days=200),
        term_end=S.today() + dt.timedelta(days=5),
    )
    # Term ends in 5 days (lead day 7) and no meeting since the term start (overdue).
    assert committees.send_reminders(school.tenant_id) == 2
    with admin_engine.connect() as c:
        rows = c.execute(
            text(
                "SELECT template_key, recipient_membership_id, params FROM ops.notifications "
                "WHERE tenant_id = :t AND resource_id = :r"
            ),
            {"t": school.tenant_id, "r": cid},
        ).all()
    keys = {r.template_key for r in rows}
    assert keys == {"compliance.committee.term_due", "compliance.committee.meeting_due"}
    recipients = {r.recipient_membership_id for r in rows}
    assert school.people["principal"].membership_id in recipients
    assert school.people["teacher"].membership_id not in recipients
    meeting = next(r for r in rows if r.template_key.endswith("meeting_due"))
    assert meeting.params["state"] == "overdue"
    assert meeting.params["committee"] == "Parent Teacher Association (PTA)"
    assert committees.send_reminders(school.tenant_id) == 0
    # A meeting today restarts the meeting reminders: nothing due for three months.
    X.meeting(admin_engine, school, cid, held_on=S.today())
    with admin_engine.begin() as c:
        c.execute(
            text(
                "UPDATE ops.committees SET meeting_reminded_lead = NULL, "
                "meeting_reminded_on = NULL WHERE id = :i"
            ),
            {"i": cid},
        )
    assert committees.send_reminders(school.tenant_id) == 0


def test_FR_CMT_027_export_masks_phone_and_minutes(api: Any, school: Any) -> None:
    office = school.people["office_admin"]
    cid = _create(api, office, kind="parent_teacher_association")["id"]
    _add(
        api,
        office,
        cid,
        category="parent",
        name="V. Kumar",
        role="parent_member",
        phone="9848022334",
    )
    res = api.call(
        office,
        "POST",
        f"{COMMITTEES}/{cid}/meetings",
        json={"held_on": S.today().isoformat(), "minutes_text": "Annual day planning."},
    )
    assert res.status_code == 201
    with tenant_session(school.tenant_id) as db:
        masked = {t.name: t for t in committees.export_records(db, include_sensitive=False)}
        clear = {t.name: t for t in committees.export_records(db, include_sensitive=True)}
    assert "9848022334" not in str(masked["committee_members"].rows)
    assert "Annual day" not in str(masked["committee_meetings"].rows)
    assert "9848022334" in str(clear["committee_members"].rows)
    assert "Annual day" in str(clear["committee_meetings"].rows)
    assert cid in str(masked["committees"].rows)


def test_FR_CMT_028_staff_member_sees_their_seats(api: Any, school: Any) -> None:
    from app.core.subjects import Subject

    office = school.people["office_admin"]
    cid = _create(api, office, kind="school_safety_committee")["id"]
    _add(
        api,
        office,
        cid,
        category="staff",
        membership_id=str(school.people["teacher"].membership_id),
        role="member",
    )
    with tenant_session(school.tenant_id) as db:
        (section,) = committees.subject_report(
            db, Subject(kind="member", id=school.people["teacher"].membership_id)
        )
    assert section.class_key == "committee_members"
    assert section.rows[0][0] == "School Safety Committee"


def test_FR_CMT_024_disclosure_and_pack_readiness(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    S.set_boards(admin_engine, school.tenant_id, ["CBSE"])
    office = school.people["office_admin"]
    doc = S.document(admin_engine, school)
    c = _create(api, office, kind="managing_committee", list_document_id=str(doc))
    with tenant_session(school.tenant_id) as db:
        found = committees.disclosure_committees(db)
        ready = committees.readiness(db)
    (smc,) = found["smc_list"]
    assert str(smc.committee_id) == c["id"]
    assert smc.document_id == doc
    assert smc.composition_ok is False  # no members yet
    assert ready.ready == 0
    assert ready.applicable >= 7
