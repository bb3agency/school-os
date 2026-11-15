"""Student wellbeing guidelines checklist over HTTP (Sukdeb Saha v. State of AP, 2025 INSC 893;
FR-WEL-001..FR-WEL-030). Real database (RLS), synthetic data only."""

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

from app.compliance import safety_config, wellbeing
from app.compliance import wellbeing_config as cfg
from app.core.db import tenant_session
from app.core.subjects import Subject

pytestmark = pytest.mark.db
S = sys.modules["sos_test_compliance_support"]
W = S.W


def _load(name: str, file: str) -> ModuleType:
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(file))
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


X = _load("sos_test_compliance_wellbeing_support", "wellbeing_support.py")
P = _load("sos_test_compliance_safety_support", "safety_support.py")
BASE = X.BASE


def _codes(res: Any) -> set[str]:
    return {e["code"] for e in res.json().get("errors", [])}


def _duty(view: dict[str, Any], key: str) -> dict[str, Any]:
    (row,) = [d for d in view["duties"] if d["duty"] == key]
    out: dict[str, Any] = row
    return out


def _view(api: Any, school: Any) -> dict[str, Any]:
    res = api.call(school.people["office_admin"], "GET", BASE)
    assert res.status_code == 200, res.text
    out: dict[str, Any] = res.json()
    return out


def _months(day: dt.date, months: int) -> dt.date:
    return safety_config.add_months(day, months)


def test_FR_WEL_001_duties_file_is_valid_and_unverified() -> None:
    rules = cfg.rules()
    assert rules.verified is False
    assert "2025 INSC 893" in rules.source
    assert rules.student_threshold == 100
    assert rules.training.per_year == 2
    assert {h.phone for h in rules.helplines if h.verified} == {"14416", "1-800-891-4416"}
    assert all(d.guideline <= 14 for d in rules.duties.values())  # guideline 15: coaching hubs
    template = safety_config.policies().templates["mental_health"]
    assert template.verified is False
    assert template.review_months == 12
    with pytest.raises(ValueError, match="topic"):
        cfg.Duty.model_validate(
            {
                "guideline": 7,
                "label": "A duty",
                "evidence": "topic",
                "applies": "all",
                "fix_by": "Principal",
            }
        )


def test_FR_WEL_002_read_and_manage_by_role(api: Any, school: Any) -> None:
    for role in S.ROLES:
        who = school.people[role]
        res = api.call(who, "GET", BASE)
        assert res.status_code == (200 if role in S.READERS else 403), (role, res.text)
        res = api.call(
            who,
            "POST",
            f"{BASE}/services",
            json={"kind": "helpline", "name": "Tele-MANAS", "phone": "14416"},
        )
        assert res.status_code == (201 if role in S.MANAGERS else 403), (role, res.text)


def test_FR_WEL_003_fresh_school_sees_every_duty_not_met(api: Any, school: Any) -> None:
    view = _view(api, school)
    assert view["verified"] is False
    assert view["counts"]["applicable"] == 14
    assert view["counts"]["not_met"] == 14
    assert view["profile"]["version"] == 0
    assert "residential_safety" not in {d["duty"] for d in view["duties"]}
    assert {h["code"] for h in view["helplines"]} >= {"tele_manas"}
    assert view["staff"], "managers get the staff picker"
    auditor = api.call(school.people["auditor_readonly"], "GET", BASE).json()
    assert auditor["staff"] == []
    assert auditor["policies"] == []


def test_FR_WEL_006_profile_policy_and_grievance_contact(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    office = school.people["office_admin"]
    pid = P.policy(admin_engine, school, review_due=S.today() + dt.timedelta(days=200))
    body = {
        "residential": True,
        "policy_id": str(pid),
        "grievance_membership_id": str(school.people["principal"].membership_id),
    }
    stale = api.call(office, "PUT", f"{BASE}/profile", json=body, headers={"If-Match": 'W/"3"'})
    assert stale.status_code == 412
    res = api.call(office, "PUT", f"{BASE}/profile", json=body, headers={"If-Match": 'W/"0"'})
    assert res.status_code == 200, res.text
    assert res.headers["ETag"] == 'W/"1"'
    assert res.json()["policy"]["id"] == str(pid)
    view = _view(api, school)
    assert view["counts"]["applicable"] == 16  # the two hostel duties now apply
    assert _duty(view, "mental_health_policy")["state"] == "met"
    grievance = _duty(view, "grievance")
    assert grievance["state"] == "not_met"
    assert grievance["needs_confirmation"]
    bad = api.call(
        office,
        "PUT",
        f"{BASE}/profile",
        json={**body, "policy_id": str(uuid.uuid4())},
        headers={"If-Match": 'W/"1"'},
    )
    assert bad.status_code == 422
    assert _codes(bad) == {"policy_not_found"}


def test_FR_WEL_004_policy_review_due_soon(api: Any, school: Any, admin_engine: Engine) -> None:
    pid = P.policy(admin_engine, school, review_due=S.today() + dt.timedelta(days=10))
    api.call(
        school.people["office_admin"],
        "PUT",
        f"{BASE}/profile",
        json={"residential": False, "policy_id": str(pid)},
        headers={"If-Match": 'W/"0"'},
    )
    duty = _duty(_view(api, school), "mental_health_policy")
    assert duty["state"] == "due_soon"
    assert duty["valid_until"] == (S.today() + dt.timedelta(days=10)).isoformat()


def test_FR_WEL_008_counsellor_rule_depends_on_school_size(
    api: Any, school: Any, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    X.service(admin_engine, school, kind="external_counsellor", name="Dr Synthetic Clinic")
    assert _duty(_view(api, school), "counsellor")["state"] == "met"  # fewer than 100 students
    monkeypatch.setattr("app.students.service.live_student_count", lambda _s: 150)
    assert _duty(_view(api, school), "counsellor")["state"] == "not_met"
    X.service(
        admin_engine,
        school,
        kind="in_house_counsellor",
        name="School counsellor",
        phone=None,
        membership_id=school.people["teacher"].membership_id,
    )
    duty = _duty(_view(api, school), "counsellor")
    assert duty["state"] == "met"
    assert duty["detail"].startswith("150 students; 1 in-house")


def test_FR_WEL_009_services_add_correct_remove(api: Any, school: Any) -> None:
    office = school.people["office_admin"]
    base = {"kind": "hospital", "name": "Government General Hospital"}
    assert _codes(api.call(office, "POST", f"{BASE}/services", json=base)) == {"phone_required"}
    future = (S.today() + dt.timedelta(days=1)).isoformat()
    res = api.call(
        office,
        "POST",
        f"{BASE}/services",
        json={
            **base,
            "phone": "0866 2400 000",
            "verified_on": future,
            "membership_id": str(school.people["teacher"].membership_id),
        },
    )
    assert _codes(res) == {"date_in_future", "counsellor_member_not_allowed"}
    res = api.call(
        office,
        "POST",
        f"{BASE}/services",
        json={**base, "phone": "0866 2400 000", "verified_on": S.today().isoformat()},
    )
    assert res.status_code == 201, res.text
    sid = res.json()["id"]
    assert _duty(_view(api, school), "referral_protocol")["state"] == "met"
    res = api.call(
        office,
        "PUT",
        f"{BASE}/services/{sid}",
        json={"name": "GGH Vijayawada", "phone": "0866 2400 001"},
        headers={"If-Match": 'W/"1"'},
    )
    assert res.status_code == 200
    assert res.json()["verified_on"] is None
    assert _duty(_view(api, school), "referral_protocol")["state"] == "not_met"
    res = api.call(office, "POST", f"{BASE}/services/{sid}:remove", headers={"If-Match": 'W/"2"'})
    assert res.status_code == 200
    assert res.json()["status"] == "removed"
    again = api.call(office, "POST", f"{BASE}/services/{sid}:remove", headers={"If-Match": 'W/"3"'})
    assert again.status_code == 409
    assert all(s["id"] != sid for s in _view(api, school)["services"])


def test_FR_WEL_016_helplines_need_the_notice_confirmed(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    office = school.people["office_admin"]
    X.service(admin_engine, school, kind="helpline", name="Tele-MANAS", phone="14416", display=True)
    view = _view(api, school)
    assert _duty(view, "helplines_displayed")["state"] == "not_met"
    assert next(h for h in view["helplines"] if h["code"] == "tele_manas")["added"] is True
    for duty, code in (("staff_training", "confirmation_not_needed"), ("nope", "unknown_duty")):
        res = api.call(
            office,
            "POST",
            f"{BASE}/confirmations",
            json={"duty": duty, "confirmed_on": S.today().isoformat()},
        )
        assert _codes(res) == {code}
    res = api.call(
        office,
        "POST",
        f"{BASE}/confirmations",
        json={
            "duty": "helplines_displayed",
            "confirmed_on": S.today().isoformat(),
            "note": "Notice board, staff room and website",
        },
    )
    assert res.status_code == 201, res.text
    out = res.json()
    assert out["state"] == "met"
    assert out["confirmation"]["valid_until"] == _months(S.today(), 12).isoformat()
    aadhaar = api.call(
        office,
        "POST",
        f"{BASE}/confirmations",
        json={"duty": "mentors", "confirmed_on": S.today().isoformat(), "note": "2345 6789 0124"},
    )
    assert _codes(aadhaar) == {"aadhaar_full_number_rejected"}


def test_FR_WEL_011_sessions_and_the_twice_a_year_rule(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    office = school.people["office_admin"]
    teacher = school.people["teacher"].membership_id
    staff_body = {
        "audience": "staff",
        "held_on": (S.today() - dt.timedelta(days=150)).isoformat(),
        "topic": "warning_signs",
        "trainer": "District mental health team",
        "attendee_membership_ids": [str(teacher), str(teacher)],
    }
    res = api.call(office, "POST", f"{BASE}/sessions", json=staff_body)
    assert res.status_code == 201, res.text
    assert [a["membership_id"] for a in res.json()["attendees"]] == [str(teacher)]
    duty = _duty(_view(api, school), "staff_training")
    assert duty["state"] == "not_met"
    assert duty["detail"].startswith("1 session(s)")
    res = api.call(
        office,
        "POST",
        f"{BASE}/sessions",
        json={**staff_body, "held_on": S.today().isoformat(), "topic": "inclusive_engagement"},
    )
    assert res.status_code == 201
    view = _view(api, school)
    assert _duty(view, "staff_training")["state"] == "met"
    assert _duty(view, "inclusive_training")["state"] == "met"
    assert view["training"]["next_due"] == _months(S.today(), 6).isoformat()
    bad = api.call(
        office,
        "POST",
        f"{BASE}/sessions",
        json={
            "audience": "parents",
            "held_on": (S.today() + dt.timedelta(days=1)).isoformat(),
            "topic": "other",
            "trainer": "School counsellor",
            "attendee_membership_ids": [str(teacher)],
        },
    )
    assert _codes(bad) == {"topic_label_required", "held_in_future", "attendees_not_allowed"}
    res = api.call(
        office,
        "POST",
        f"{BASE}/sessions",
        json={
            "audience": "parents",
            "held_on": S.today().isoformat(),
            "topic": "parent_sensitisation",
            "trainer": "School counsellor",
            "parents_count": 85,
            "mode": "online",
        },
    )
    assert res.status_code == 201
    assert _duty(_view(api, school), "parent_sensitisation")["state"] == "met"
    sid = res.json()["id"]
    gone = api.call(office, "POST", f"{BASE}/sessions/{sid}:remove", headers={"If-Match": 'W/"1"'})
    assert gone.status_code == 200
    assert _duty(_view(api, school), "parent_sensitisation")["state"] == "not_met"
    listed = api.call(office, "GET", f"{BASE}/sessions", params={"audience": "staff"}).json()
    assert len(listed["items"]) == 2


def test_FR_WEL_012_training_lapses_after_six_months(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    X.session(admin_engine, school, held_on=S.today() - dt.timedelta(days=300))
    X.session(admin_engine, school, held_on=S.today() - dt.timedelta(days=200))
    assert _duty(_view(api, school), "staff_training")["state"] == "not_met"


def test_FR_WEL_018_checklist_print_has_no_names(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    teacher = school.people["teacher"]
    X.session(admin_engine, school, attendees=[teacher.membership_id])
    X.service(admin_engine, school, kind="helpline", name="Tele-MANAS", phone="14416", display=True)
    res = api.call(school.people["auditor_readonly"], "GET", f"{BASE}/print")
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/html")
    assert "default-src 'none'" in res.headers["Content-Security-Policy"]
    page = res.text
    assert "Student wellbeing guidelines" in page
    assert "Tele-MANAS" in page
    assert "2025 INSC 893" in page
    assert teacher.display_name not in page
    assert "<script" not in page
    notice = api.call(school.people["office_admin"], "GET", f"{BASE}/helplines/print")
    assert notice.status_code == 200
    assert "14416" in notice.text
    assert notice.headers["Content-Security-Policy"] != res.headers["Content-Security-Policy"]
    template = api.call(school.people["office_admin"], "GET", f"{BASE}/policy-template")
    assert template.status_code == 200
    assert "Referral protocol" in template.text
    assert "Tele-MANAS 14416" in template.text


def test_FR_WEL_013_training_reminders(school: Any, admin_engine: Engine) -> None:
    sid = X.session(admin_engine, school, held_on=_months(S.today(), -6) + dt.timedelta(days=5))
    assert wellbeing.send_reminders(school.tenant_id) == 1
    assert wellbeing.send_reminders(school.tenant_id) == 0  # idempotent per lead day
    with admin_engine.connect() as c:
        lead: int = c.execute(
            text("SELECT last_reminded_lead FROM ops.wellbeing_sessions WHERE id = :i"), {"i": sid}
        ).scalar_one()
        notes: int = c.execute(
            text(
                "SELECT count(*) FROM ops.notifications WHERE tenant_id = :t "
                "AND template_key = 'compliance.wellbeing.training_due'"
            ),
            {"t": school.tenant_id},
        ).scalar_one()
    assert lead == 7
    assert notes >= 1


def test_FR_WEL_022_home_card_and_inspection_pack(api: Any, school: Any) -> None:
    summary = api.call(school.people["principal"], "GET", "/api/v1/compliance/summary").json()
    assert summary["wellbeing_open"] == 14
    packs = api.call(
        school.people["principal"], "GET", "/api/v1/compliance/inspection-readiness"
    ).json()
    items = [i for p in packs["packs"] for i in p["items"] if i["source"] == "wellbeing"]
    assert items, "the wellbeing checklist feeds the inspection packs"
    assert {i["state"] for i in items} == {"incomplete"}
    assert {(i["done"], i["applicable"]) for i in items} == {(0, 14)}


def test_FR_WEL_021_audit_has_no_names_or_numbers(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    api.call(
        school.people["office_admin"],
        "POST",
        f"{BASE}/services",
        json={"kind": "helpline", "name": "Synthetic Helpline Trust", "phone": "1800 123 4567"},
    )
    with admin_engine.connect() as c:
        rows: Any = c.execute(
            text(
                "SELECT summary::text FROM audit.events WHERE tenant_id = :t "
                "AND action = 'compliance.wellbeing.service_added'"
            ),
            {"t": school.tenant_id},
        ).scalars()
        texts = list(rows)
    assert texts
    assert all("Synthetic Helpline" not in t and "1800" not in t for t in texts)


def test_FR_WEL_029_training_in_the_members_access_report(
    school: Any, admin_engine: Engine
) -> None:
    teacher = school.people["teacher"]
    X.session(admin_engine, school, attendees=[teacher.membership_id])
    with tenant_session(school.tenant_id) as db:
        sections = wellbeing.subject_report(db, Subject(kind="member", id=teacher.membership_id))
        none = wellbeing.subject_report(db, Subject(kind="student", id=uuid.uuid4()))
    assert none == []
    (section,) = sections
    assert section.class_key == "wellbeing_training_attendance"
    assert section.rows[0][1] == "Psychological first aid"


def test_FR_WEL_027_other_school_rows_are_404(api: Any, school: Any, admin_engine: Engine) -> None:
    other = S.make_school(admin_engine)
    sid = X.service(admin_engine, other)
    office = school.people["office_admin"]
    res = api.call(
        office,
        "PUT",
        f"{BASE}/services/{sid}",
        json={"name": "Changed by A", "phone": "14416"},
        headers={"If-Match": 'W/"1"'},
    )
    assert res.status_code == 404
    assert _view(api, school)["services"] == []
