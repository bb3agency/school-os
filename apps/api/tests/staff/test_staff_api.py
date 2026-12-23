"""Staff register and staff safety register over HTTP (ADR-0067; FR-STF-001..FR-STF-040).
Real database (RLS), synthetic data only (invariant 11)."""

from __future__ import annotations

import datetime as dt
import sys
import uuid
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.core import holds
from app.core.db import tenant_session
from app.core.subjects import Subject
from app.staff import config as staff_config
from app.staff import service

pytestmark = pytest.mark.db
C = sys.modules["sos_test_compliance_support"]
X = sys.modules["sos_test_staff_support"]
W = C.W
BASE = X.BASE
HOLDERS = X.HOLDERS


def _codes(res: Any) -> set[str]:
    return {e["code"] for e in res.json().get("errors", [])}


def _add(api: Any, who: Any, **extra: Any) -> Any:
    return api.call(who, "POST", BASE, json=X.person_body(**extra))


def _actions(admin: Engine, tenant_id: uuid.UUID, action: str) -> list[dict[str, Any]]:
    return [e["summary"] for e in W.audit_events(admin, tenant_id, action)]


def _row(admin: Engine, staff_id: uuid.UUID) -> dict[str, Any]:
    with admin.connect() as c:
        return dict(
            c.execute(text("SELECT * FROM ops.staff_members WHERE id = :i"), {"i": staff_id})
            .one()
            ._mapping
        )


# --- switch and permissions ---------------------------------------------------------------------


def test_FR_STF_001_off_by_default_hidden_and_switched_by_the_owner(
    api: Any, admin_engine: Engine
) -> None:
    s = C.make_school(admin_engine)
    principal = s.people["principal"]
    for method, path in (("GET", BASE), ("GET", f"{BASE}/{uuid.uuid4()}"), ("GET", X.SAFETY)):
        res = api.call(principal, method, path)
        assert res.status_code == 404, (path, res.text)
        assert res.json()["code"] == "module_hidden"
    tenant = api.call(s.people["owner"], "GET", "/api/v1/tenant")
    assert "staff" in tenant.json()["modules_hidden"]
    assert tenant.json()["settings"]["staff_register_enabled"] is False
    on = api.call(
        s.people["owner"],
        "PATCH",
        "/api/v1/tenant",
        json={"staff_register_enabled": True},
        headers={"If-Match": tenant.headers["ETag"]},
    )
    assert on.status_code == 200, on.text
    assert "staff" not in on.json()["modules_hidden"]
    assert api.call(principal, "GET", BASE).status_code == 200
    changed = _actions(admin_engine, s.tenant_id, "tenant.settings_updated")
    assert any(e.get("staff_register_enabled") is True for e in changed), changed


def test_FR_STF_002_principal_and_office_admin_only(api: Any, school: Any) -> None:
    for role in C.ROLES:
        res = api.call(school.people[role], "GET", BASE)
        assert res.status_code == (200 if role in HOLDERS else 403), role
        safety = api.call(school.people[role], "GET", X.SAFETY)
        assert safety.status_code == (200 if role in HOLDERS else 403), role
    denied = _add(api, school.people["office_staff"])
    assert denied.status_code == 403


def test_FR_STF_002_other_school_ids_are_404(api: Any, school: Any, admin_engine: Engine) -> None:
    other = C.make_school(admin_engine)
    person = X.add_person(admin_engine, other)
    check = X.add_verification(admin_engine, other, person)
    training = X.add_training(admin_engine, other, [person])
    principal = school.people["principal"]
    for path in (
        f"{BASE}/{person}",
        f"{BASE}/{person}/verifications",
        f"{X.TRAININGS}/{training}",
    ):
        assert api.call(principal, "GET", path).status_code == 404, path
    res = api.call(
        principal,
        "PUT",
        f"{BASE}/verifications/{check}",
        json={"result": "pending"},
        headers={"If-Match": 'W/"1"'},
    )
    assert res.status_code == 404
    # A school-A training cannot tick school B's person.
    mine = X.add_training(admin_engine, school, [])
    res = api.call(
        principal,
        "PUT",
        f"{X.TRAININGS}/{mine}/attendance",
        json={"staff_ids": [str(person)]},
        headers={"If-Match": 'W/"1"'},
    )
    assert _codes(res) == {"staff_not_found"}


# --- the register -------------------------------------------------------------------------------


def test_FR_STF_004_add_a_person_without_a_login_phone_encrypted(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    clerk = school.people["office_admin"]
    res = _add(api, clerk)
    assert res.status_code == 201, res.text
    out = res.json()
    assert out["phone_last4"] == "0101"
    assert out["phone"] is None
    assert out["login"] is None
    assert out["working"] is True
    assert out["udise_missing"] == []  # not teaching staff
    row = _row(admin_engine, uuid.UUID(out["id"]))
    assert b"9000000101" not in bytes(row["phone_ciphertext"])
    assert row["key_version"] is not None
    added = _actions(admin_engine, school.tenant_id, "staff.member.added")
    assert added[-1]["category"] == "transport"
    assert "9000000101" not in str(added)
    assert "Ramesh" not in str(added)
    # The full phone only on one person's page for staff.manage, audited.
    detail = api.call(clerk, "GET", f"{BASE}/{out['id']}")
    assert detail.json()["phone"] == "9000000101"
    assert detail.headers["ETag"] == 'W/"1"'
    assert _actions(admin_engine, school.tenant_id, "staff.contact_viewed")
    listed = api.call(clerk, "GET", BASE).json()
    assert [i["phone"] for i in listed["items"]] == [None]
    assert listed["counts"]["without_login"] == 1


def test_FR_STF_005_correct_keeps_or_removes_the_phone_and_marks_leaving(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    clerk = school.people["office_admin"]
    staff_id = _add(api, clerk).json()["id"]
    body = X.person_body(designation="Senior bus driver")
    body.pop("phone")
    kept = api.call(clerk, "PUT", f"{BASE}/{staff_id}", json=body, headers={"If-Match": 'W/"1"'})
    assert kept.status_code == 200, kept.text
    assert kept.json()["phone_last4"] == "0101"
    stale = api.call(clerk, "PUT", f"{BASE}/{staff_id}", json=body, headers={"If-Match": 'W/"1"'})
    assert stale.status_code == 412
    gone = api.call(
        clerk,
        "PUT",
        f"{BASE}/{staff_id}",
        json={**body, "phone": None, "left_on": "2026-10-31"},
        headers={"If-Match": 'W/"2"'},
    )
    assert gone.status_code == 200, gone.text
    assert gone.json()["phone_last4"] is None
    assert gone.json()["working"] is False
    fields = _actions(admin_engine, school.tenant_id, "staff.member.updated")
    assert fields[0]["fields"] == ["designation"]
    assert set(fields[1]["fields"]) == {"left_on", "phone"}
    assert _actions(admin_engine, school.tenant_id, "staff.member.left")


def test_FR_STF_007_validation(api: Any, school: Any) -> None:
    clerk = school.people["office_admin"]
    assert _codes(_add(api, clerk, phone="12345")) == {"invalid_phone"}
    assert _codes(_add(api, clerk, left_on="2020-01-01")) == {"left_before_joining"}
    assert _codes(_add(api, clerk, date_of_birth="2024-01-01")) == {"date_of_birth_out_of_range"}
    assert _codes(_add(api, clerk, academic_qualification="wizard")) == {"unknown_code"}
    assert _codes(_add(api, clerk, teaching_levels=["kindergarten"])) == {"unknown_code"}
    assert _codes(_add(api, clerk, full_name="Synthetic 2345 6789 0124")) <= {
        "aadhaar_full_number_rejected"
    }
    assert _add(api, clerk, salary=1000).status_code == 422  # unknown fields refused
    assert _codes(_add(api, clerk, membership_id=str(uuid.uuid4()))) == {"login_not_active"}


def test_FR_STF_008_link_a_login_once(api: Any, school: Any) -> None:
    clerk = school.people["office_admin"]
    teacher = school.people["teacher"]
    choices = api.call(clerk, "GET", BASE).json()["logins"]
    assert str(teacher.membership_id) in {c["membership_id"] for c in choices}
    first = _add(
        api,
        clerk,
        full_name="Synthetic Teacher Anitha",
        designation="TGT Science",
        category="teaching",
        membership_id=str(teacher.membership_id),
    )
    assert first.status_code == 201, first.text
    assert first.json()["login"]["membership_id"] == str(teacher.membership_id)
    assert "gender" in first.json()["udise_missing"]
    again = _add(api, clerk, membership_id=str(teacher.membership_id))
    assert _codes(again) == {"login_already_linked"}
    after = api.call(clerk, "GET", BASE).json()
    assert str(teacher.membership_id) not in {c["membership_id"] for c in after["logins"]}
    assert after["counts"]["udise_incomplete"] == 1


def test_FR_STF_010_udise_ready_teacher(api: Any, school: Any) -> None:
    res = _add(
        api,
        school.people["principal"],
        full_name="Synthetic Teacher Kavya",
        designation="PGT Mathematics",
        category="teaching",
        appointment_type="regular",
        gender="female",
        date_of_birth="1990-04-02",
        academic_qualification="post_graduate",
        professional_qualification="b_ed",
        teaching_levels=["secondary", "higher_secondary"],
        subjects=["Mathematics", "Mathematics"],
    )
    assert res.status_code == 201, res.text
    assert res.json()["udise_missing"] == []
    assert res.json()["subjects"] == ["Mathematics"]


# --- verifications ------------------------------------------------------------------------------


def test_FR_STF_013_record_a_clear_police_verification_with_the_default_period(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    clerk = school.people["office_admin"]
    staff_id = _add(api, clerk).json()["id"]
    path = f"{BASE}/{staff_id}/verifications"
    res = api.call(
        clerk,
        "POST",
        path,
        json={
            "kind": "police",
            "requested_on": "2026-01-05",
            "received_on": "2026-02-01",
            "issuer": "Synthetic Town police station",
            "result": "clear",
        },
    )
    assert res.status_code == 201, res.text
    out = res.json()
    assert out["valid_until"] == "2029-02-01"  # 36 months (config.yaml)
    assert out["state"] == "clear"
    recorded = _actions(admin_engine, school.tenant_id, "staff.verification.recorded")
    assert recorded[-1]["result"] == "clear"
    assert "police station" not in str(recorded)
    listed = api.call(clerk, "GET", path).json()
    assert [i["kind"] for i in listed["items"]] == ["police"]
    assert _actions(admin_engine, school.tenant_id, "staff.safety.viewed")
    # The register shows the worst required check: psychometric is still missing.
    register = api.call(clerk, "GET", BASE).json()
    assert register["items"][0]["safety"] == {"state": "missing", "next_due": "2029-02-01"}


def test_FR_STF_014_verification_errors_and_result_later(api: Any, school: Any) -> None:
    clerk = school.people["office_admin"]
    staff_id = _add(api, clerk).json()["id"]
    path = f"{BASE}/{staff_id}/verifications"
    future = (service.today_ist() + dt.timedelta(days=3)).isoformat()
    assert _codes(api.call(clerk, "POST", path, json={"kind": "police", "result": "clear"})) == {
        "received_on_required"
    }
    assert _codes(
        api.call(clerk, "POST", path, json={"kind": "police", "requested_on": future})
    ) == {"date_in_future"}
    assert _codes(
        api.call(
            clerk,
            "POST",
            path,
            json={
                "kind": "police",
                "requested_on": "2026-03-01",
                "received_on": "2026-02-01",
                "result": "clear",
            },
        )
    ) == {"received_before_requested"}
    assert _codes(
        api.call(clerk, "POST", path, json={"kind": "police", "document_id": str(uuid.uuid4())})
    ) == {"document_not_found"}
    pending = api.call(
        clerk, "POST", path, json={"kind": "psychometric", "requested_on": "2026-03-01"}
    )
    assert pending.status_code == 201
    assert pending.json()["state"] == "pending"
    vid = pending.json()["id"]
    done = api.call(
        clerk,
        "PUT",
        f"{BASE}/verifications/{vid}",
        json={"requested_on": "2026-03-01", "received_on": "2026-03-20", "result": "adverse"},
        headers={"If-Match": 'W/"1"'},
    )
    assert done.status_code == 200, done.text
    assert done.json()["state"] == "adverse"
    assert done.json()["valid_until"] is None


def test_FR_STF_017_overview_counts_people_working_with_children_without_checks(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    clerk = school.people["office_admin"]
    driver = uuid.UUID(_add(api, clerk).json()["id"])
    _add(
        api,
        clerk,
        full_name="Synthetic Cook Lakshmi",
        designation="Cook",
        category="support",
        works_with_children=False,
        phone=None,
    )
    for kind in ("police", "psychometric"):
        X.add_verification(admin_engine, school, driver, kind=kind)
    res = api.call(school.people["principal"], "GET", X.SAFETY)
    assert res.status_code == 200, res.text
    out = res.json()
    assert out["counts"]["working_with_children"] == 1
    assert out["counts"]["without_clear_checks"] == 0
    assert [i["state"] for i in out["items"]] == ["missing", "clear"]
    X.add_verification(admin_engine, school, driver, kind="police", result="adverse")
    out = api.call(school.people["principal"], "GET", X.SAFETY).json()
    assert out["counts"]["without_clear_checks"] == 1
    assert out["counts"]["adverse"] == 1


# --- trainings ----------------------------------------------------------------------------------


def test_FR_STF_022_training_with_attendance_ticks(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    clerk = school.people["office_admin"]
    a = _add(api, clerk).json()["id"]
    b = _add(api, clerk, full_name="Synthetic Ayah Sita", designation="Ayah", phone=None).json()[
        "id"
    ]
    body = {
        "held_on": service.today_ist().isoformat(),
        "topic": "pocso_awareness",
        "provider": "Synthetic District Child Protection Unit",
        "staff_ids": [a],
    }
    res = api.call(clerk, "POST", X.TRAININGS, json=body)
    assert res.status_code == 201, res.text
    tid = res.json()["id"]
    assert res.json()["attendees"] == 1
    ticked = api.call(
        clerk,
        "PUT",
        f"{X.TRAININGS}/{tid}/attendance",
        json={"staff_ids": [a, b]},
        headers={"If-Match": 'W/"1"'},
    )
    assert ticked.status_code == 200, ticked.text
    assert {p["id"] for p in ticked.json()["attendee_list"]} == {a, b}
    assert ticked.headers["ETag"] == 'W/"2"'
    removed = api.call(clerk, "POST", f"{X.TRAININGS}/{tid}/remove", headers={"If-Match": 'W/"2"'})
    assert removed.status_code == 200
    assert removed.json()["status"] == "removed"
    again = api.call(
        clerk,
        "PUT",
        f"{X.TRAININGS}/{tid}/attendance",
        json={"staff_ids": [a]},
        headers={"If-Match": 'W/"3"'},
    )
    assert again.status_code == 409
    assert again.json()["code"] == "training_removed"
    assert _actions(admin_engine, school.tenant_id, "staff.training.attendance_set")[0] == {
        "added": 1,
        "removed": 0,
        "attendees": 2,
    }


def test_FR_STF_022_training_errors(api: Any, school: Any) -> None:
    clerk = school.people["office_admin"]
    base = {
        "held_on": service.today_ist().isoformat(),
        "provider": "Synthetic trainer",
        "staff_ids": [],
    }
    assert _codes(api.call(clerk, "POST", X.TRAININGS, json={**base, "topic": "yoga"})) == {
        "unknown_topic"
    }
    assert _codes(api.call(clerk, "POST", X.TRAININGS, json={**base, "topic": "other"})) == {
        "topic_label_required"
    }
    assert _codes(
        api.call(clerk, "POST", X.TRAININGS, json={**base, "topic": "policy_briefing"})
    ) == {"policy_required"}
    assert _codes(
        api.call(
            clerk,
            "POST",
            X.TRAININGS,
            json={**base, "topic": "policy_briefing", "policy_id": str(uuid.uuid4())},
        )
    ) == {"policy_not_found"}
    assert _codes(
        api.call(
            clerk,
            "POST",
            X.TRAININGS,
            json={**base, "topic": "first_aid", "staff_ids": [str(uuid.uuid4())]},
        )
    ) == {"staff_not_found"}
    future = (service.today_ist() + dt.timedelta(days=1)).isoformat()
    assert _codes(
        api.call(clerk, "POST", X.TRAININGS, json={**base, "topic": "first_aid", "held_on": future})
    ) == {"held_in_future"}


def _policy(admin: Engine, school: Any) -> uuid.UUID:
    policy_id = uuid.uuid4()
    with admin.begin() as c:
        c.execute(
            text(
                "INSERT INTO ops.compliance_policies (id, tenant_id, title, ack_roles, review_due, "
                "created_by) VALUES (:i, :t, 'Synthetic child protection policy', "
                "ARRAY['teacher'], current_date + 300, :u)"
            ),
            {"i": policy_id, "t": school.tenant_id, "u": school.people["owner"].user_id},
        )
    return policy_id


def test_FR_STF_033_policy_briefing_counts_people_without_a_login(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    clerk = school.people["office_admin"]
    driver = _add(api, clerk).json()["id"]
    policy_id = _policy(admin_engine, school)
    res = api.call(
        clerk,
        "POST",
        X.TRAININGS,
        json={
            "held_on": service.today_ist().isoformat(),
            "topic": "policy_briefing",
            "policy_id": str(policy_id),
            "provider": "Synthetic principal",
            "staff_ids": [driver],
        },
    )
    assert res.status_code == 201, res.text
    library = api.call(clerk, "GET", "/api/v1/compliance/policies").json()
    (item,) = [p for p in library["items"] if p["id"] == str(policy_id)]
    assert item["briefed_offline"] == 1
    X.set_enabled(admin_engine, school.tenant_id, False)
    library = api.call(clerk, "GET", "/api/v1/compliance/policies").json()
    (item,) = [p for p in library["items"] if p["id"] == str(policy_id)]
    assert item["briefed_offline"] == 0


def test_FR_STF_032_wellbeing_trainings_count_for_the_guidelines(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    clerk = school.people["office_admin"]
    driver = uuid.UUID(_add(api, clerk).json()["id"])
    before = api.call(clerk, "GET", "/api/v1/compliance/wellbeing").json()["training"]
    assert before["sessions_last_year"] == 0
    X.add_training(admin_engine, school, [driver], topic="psychological_first_aid")
    X.add_training(admin_engine, school, [driver], topic="fire_safety")
    after = api.call(clerk, "GET", "/api/v1/compliance/wellbeing").json()["training"]
    assert after["sessions_last_year"] == 1
    assert after["last_held_on"] is not None
    X.set_enabled(admin_engine, school.tenant_id, False)
    off = api.call(clerk, "GET", "/api/v1/compliance/wellbeing").json()["training"]
    assert off["sessions_last_year"] == 0


# --- providers, jobs, access report, export -----------------------------------------------------


def test_FR_STF_031_counts_only(api: Any, school: Any, admin_engine: Engine) -> None:
    X.add_person(
        admin_engine,
        school,
        full_name="Synthetic Teacher Ravi",
        designation="TGT English",
        category="teaching",
        professional_qualification="b_ed",
    )
    X.add_person(admin_engine, school)
    with tenant_session(school.tenant_id) as db:
        counts = service.staff_counts(db)
    assert counts.enabled is True
    assert counts.working == 2
    assert counts.by_category == {"teaching": 1, "transport": 1}
    assert counts.teaching_by_professional_qualification == {"b_ed": 1}
    assert counts.without_clear_checks == 2
    assert "Ravi" not in counts.model_dump_json()
    X.set_enabled(admin_engine, school.tenant_id, False)
    with tenant_session(school.tenant_id) as db:
        assert service.staff_counts(db).enabled is False


def test_FR_STF_018_reminders_once_per_lead_day(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    person = X.add_person(admin_engine, school)
    today = service.today_ist()
    X.add_verification(
        admin_engine,
        school,
        person,
        valid_until=(today + dt.timedelta(days=5)).isoformat(),
    )
    assert service.send_reminders(school.tenant_id, day=today) == 1
    assert service.send_reminders(school.tenant_id, day=today) == 0
    with admin_engine.connect() as c:
        n: int = c.execute(
            text(
                "SELECT count(*) FROM ops.notifications WHERE tenant_id = :t "
                "AND template_key = 'staff.verification_due'"
            ),
            {"t": school.tenant_id},
        ).scalar_one()
    assert n == len(HOLDERS)
    X.set_enabled(admin_engine, school.tenant_id, False)
    assert service.send_reminders(school.tenant_id, day=today + dt.timedelta(days=10)) == 0


def test_FR_DDA_167_FR_STF_018_asking_for_a_renewal_does_not_silence_the_lapse(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    """The office asks the police for a new certificate. Until it comes, the old one still
    counts while it is valid, and its lapse is still reminded."""
    person = X.add_person(admin_engine, school)
    today = service.today_ist()
    for kind in cfg_required():
        X.add_verification(
            admin_engine,
            school,
            person,
            kind=kind,
            received_on=(today - dt.timedelta(days=700)).isoformat(),
            requested_on=None,
            valid_until=(today + dt.timedelta(days=60)).isoformat(),
        )
    X.add_verification(
        admin_engine,
        school,
        person,
        kind="police",
        result="pending",
        requested_on=today.isoformat(),
        received_on=None,
        valid_until=None,
    )
    res = api.call(school.people["principal"], "GET", "/api/v1/staff-register/safety")
    assert res.status_code == 200, res.text
    row = next(i for i in res.json()["items"] if i["staff"]["id"] == str(person))
    assert row["state"] == "clear"
    assert res.json()["counts"]["without_clear_checks"] == 0

    lapsed_on = today + dt.timedelta(days=61)
    assert service.send_reminders(school.tenant_id, day=lapsed_on) == len(cfg_required())


def test_FR_DDA_253_the_persons_page_agrees_with_the_register_while_a_renewal_is_asked_for(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    """The register said "due soon" and the person's own page said "clear"."""
    person = X.add_person(admin_engine, school)
    today = service.today_ist()
    old = X.add_verification(
        admin_engine,
        school,
        person,
        kind="police",
        received_on=(today - dt.timedelta(days=700)).isoformat(),
        requested_on=None,
        valid_until=(today + dt.timedelta(days=20)).isoformat(),
    )
    X.add_verification(
        admin_engine,
        school,
        person,
        kind="police",
        result="pending",
        requested_on=today.isoformat(),
        received_on=None,
        valid_until=None,
    )
    res = api.call(
        school.people["principal"], "GET", f"/api/v1/staff-register/{person}/verifications"
    )
    assert res.status_code == 200, res.text
    states = {i["result"]: i["state"] for i in res.json()["items"]}
    assert states == {"clear": "due_soon", "pending": "pending"}, old


def test_FR_DDA_541_FR_DDA_167_asking_for_a_new_check_does_not_hide_an_adverse_result(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    """A police check came back adverse and the office asks for another one. Until that result
    arrives, the adverse one is still what was last found."""
    person = X.add_person(admin_engine, school)
    today = service.today_ist()
    X.add_verification(
        admin_engine,
        school,
        person,
        kind="police",
        result="adverse",
        requested_on=None,
        received_on=(today - dt.timedelta(days=5)).isoformat(),
    )
    X.add_verification(
        admin_engine,
        school,
        person,
        kind="police",
        result="pending",
        requested_on=today.isoformat(),
        received_on=None,
        valid_until=None,
    )
    res = api.call(school.people["principal"], "GET", "/api/v1/staff-register/safety")
    assert res.status_code == 200, res.text
    row = next(i for i in res.json()["items"] if i["staff"]["id"] == str(person))
    assert row["state"] == "adverse"
    assert next(c["state"] for c in row["checks"] if c["kind"] == "police") == "adverse"


def cfg_required() -> list[str]:
    return list(staff_config.rules().required_kinds())


def test_FR_STF_035_verifications_of_leavers_are_purged_after_three_years(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    old = X.add_person(admin_engine, school, joined_on="2015-06-01", left_on="2021-03-31")
    recent = X.add_person(admin_engine, school, joined_on="2015-06-01", left_on="2025-03-31")
    for person in (old, recent):
        X.add_verification(
            admin_engine, school, person, requested_on=None, received_on="2016-01-01"
        )
    with tenant_session(school.tenant_id) as db:
        assert service.purge_verifications(db, today=dt.date(2026, 11, 15)) == 1
    assert ("staff.purge_verifications", "staff_safety_records") in holds.asked()
    with admin_engine.connect() as c:
        left: list[uuid.UUID] = list(
            c.execute(
                text("SELECT staff_id FROM ops.staff_verifications WHERE tenant_id = :t"),
                {"t": school.tenant_id},
            ).scalars()
        )
    assert set(left) == {recent}
    assert _actions(admin_engine, school.tenant_id, "staff.retention_purged")


def test_FR_STF_036_member_access_report(api: Any, school: Any, admin_engine: Engine) -> None:
    teacher = school.people["teacher"]
    person = X.add_person(
        admin_engine,
        school,
        full_name="Synthetic Teacher Hema",
        category="teaching",
        designation="PRT",
        membership_id=str(teacher.membership_id),
    )
    X.add_verification(admin_engine, school, person)
    X.add_training(admin_engine, school, [person])
    with tenant_session(school.tenant_id) as db:
        sections = service.subject_report(db, Subject(kind="member", id=teacher.membership_id))
        none = service.subject_report(db, Subject(kind="student", id=uuid.uuid4()))
    assert none == []
    assert [s.class_key for s in sections] == [
        "staff_register",
        "staff_safety_records",
        "staff_training_attendance",
    ]
    assert ("Phone", "ends in 0101") in sections[0].rows
    assert "9000000101" not in str(sections)


def test_FR_STF_037_full_export_masks_the_phone(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    X.add_person(admin_engine, school)
    with tenant_session(school.tenant_id) as db:
        masked = service.export_records(db, include_sensitive=False)
        clear = service.export_records(db, include_sensitive=True)
    names = [t.name for t in masked]
    assert names == [
        "staff_members",
        "staff_verifications",
        "staff_trainings",
        "staff_training_attendees",
    ]
    col = masked[0].columns.index("phone")
    assert masked[0].rows[0][col] == "••••"
    assert clear[0].rows[0][col] == "9000000101"
    assert "phone_ciphertext" not in masked[0].columns


def test_FR_STF_003_person_serving_notice_is_listed_with_the_working(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    """Q1: a leaving date still ahead means the person works today (``_working``), so the
    register lists them among the working, by name, not after the leavers."""
    today = service.today_ist()
    left = X.add_person(
        admin_engine,
        school,
        full_name="Synthetic Aaron Left",
        phone=None,
        joined_on="2015-06-01",
        left_on="2025-03-31",
    )
    notice = X.add_person(
        admin_engine,
        school,
        full_name="Synthetic Mary Notice",
        phone=None,
        left_on=(today + dt.timedelta(days=30)).isoformat(),
    )
    working = X.add_person(admin_engine, school, full_name="Synthetic Zara Working", phone=None)
    res = api.call(school.people["principal"], "GET", BASE)
    assert res.status_code == 200, res.text
    order = [uuid.UUID(i["id"]) for i in res.json()["items"]]
    assert order.index(notice) < order.index(working) < order.index(left), order


def test_FR_QA5_169_counts_are_true_and_a_cut_list_says_so(
    api: Any, school: Any, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """More people than the register lists: the counts still count everybody, the answer says
    how many there are, and the counts for the disclosure and the safety list are not cut."""
    for n in range(2):
        X.add_person(admin_engine, school, full_name=f"Synthetic Working {n}", phone=None)
        X.add_person(
            admin_engine,
            school,
            full_name=f"Synthetic Left {n}",
            phone=None,
            joined_on="2015-06-01",
            left_on="2025-03-31",
        )
    real = staff_config.rules()
    monkeypatch.setattr(staff_config, "rules", lambda: real.model_copy(update={"list_limit": 1}))
    res = api.call(school.people["principal"], "GET", BASE)
    assert res.status_code == 200, res.text
    body = res.json()
    assert len(body["items"]) == 1
    assert body["total"] == 4
    assert (body["counts"]["working"], body["counts"]["left"]) == (2, 2)
    with tenant_session(school.tenant_id) as db:
        assert service.staff_counts(db).working == 2
    safety = api.call(school.people["principal"], "GET", f"{BASE}/safety")
    assert safety.status_code == 200, safety.text
    assert len(safety.json()["items"]) == 2


def test_FR_STF_005_a_leaving_date_keeps_the_login(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    # Owner decision 2026-11-18 (D97): the register's leaving date never ends the login;
    # access ends only through PATCH /users/{id} (FR-TEN-014).
    clerk = school.people["office_admin"]
    member = W.add_member(admin_engine, school.tenant_id, ["teacher"])
    added = _add(
        api,
        clerk,
        full_name="Synthetic Teacher Leaving",
        designation="TGT Maths",
        category="teaching",
        membership_id=str(member.membership_id),
    )
    assert added.status_code == 201, added.text
    body = X.person_body(
        full_name="Synthetic Teacher Leaving", designation="TGT Maths", category="teaching"
    )
    body.pop("phone")
    left = api.call(
        clerk,
        "PUT",
        f"{BASE}/{added.json()['id']}",
        json={**body, "membership_id": str(member.membership_id), "left_on": "2026-10-31"},
        headers={"If-Match": 'W/"1"'},
    )
    assert left.status_code == 200, left.text
    assert left.json()["working"] is False
    with admin_engine.connect() as conn:
        status: str = conn.execute(
            text("SELECT status FROM core.memberships WHERE id = :m"),
            {"m": member.membership_id},
        ).scalar_one()
    assert status == "active"
    assert api.call(member, "GET", "/api/v1/me").status_code == 200


def test_FR_STF_017_an_undated_old_request_does_not_hide_a_newer_result(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    """The newest check is ordered by received, else requested, else recorded date: a pending
    request entered without dates long ago is older than a result received since (A1-10)."""
    clerk = school.people["office_admin"]
    driver = uuid.UUID(_add(api, clerk).json()["id"])
    old = X.add_verification(
        admin_engine,
        school,
        driver,
        requested_on=None,
        received_on=None,
        issuer=None,
        result="pending",
    )
    with admin_engine.begin() as conn:
        conn.execute(
            text("UPDATE ops.staff_verifications SET created_at = :t WHERE id = :i"),
            {"t": dt.datetime(2025, 12, 1, tzinfo=dt.UTC), "i": old},
        )
    for kind in ("police", "psychometric"):
        X.add_verification(admin_engine, school, driver, kind=kind)
    out = api.call(school.people["principal"], "GET", X.SAFETY).json()
    assert out["counts"]["without_clear_checks"] == 0, out
    assert [i["state"] for i in out["items"]] == ["clear"]
