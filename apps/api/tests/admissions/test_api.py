"""Admissions desk API (ADR-0061; FR-ENQ-001..FR-ENQ-040). Synthetic data only.

Each test gets a school of its own (``school`` fixture) with one member per system role and the
desk switched on.
"""

from __future__ import annotations

import datetime as dt
import sys
import uuid
from typing import Any

import pytest
from sqlalchemy import Engine, text

pytestmark = pytest.mark.db
S = sys.modules["sos_test_admissions_support"]

BASE = S.BASE
W = S.W
SW = S.SW
IF1 = {"If-Match": 'W/"1"'}


def _body(school: Any, **over: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "academic_year_id": str(school.ids["year"]),
        "class_id": str(school.ids["class_ix"]),
        "child_first_name": "Anvika",
        "guardian_name": "Synthetic Parent",
        "phone": S.phone_number(),
        "source": "walk_in",
    }
    body.update(over)
    return body


def _create(api: Any, school: Any, role: str = "office_staff", **over: Any) -> dict[str, Any]:
    res = api.call(school.people[role], "POST", f"{BASE}/enquiries", json=_body(school, **over))
    assert res.status_code == 201, res.text
    out: dict[str, Any] = res.json()
    return out


def _get(api: Any, school: Any, enquiry_id: str, role: str = "office_staff") -> dict[str, Any]:
    res = api.call(school.people[role], "GET", f"{BASE}/enquiries/{enquiry_id}")
    assert res.status_code == 200, res.text
    out: dict[str, Any] = res.json()
    return out


def _if(version: int) -> dict[str, str]:
    return {"If-Match": f'W/"{version}"'}


# --- switch and permissions (FR-ENQ-001, FR-ENQ-038) --------------------------------------------


def test_FR_ENQ_001_desk_is_hidden_while_the_school_switch_is_off(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    S.set_enabled(admin_engine, school.tenant_id, False)
    res = api.call(school.people["principal"], "GET", f"{BASE}/overview")
    assert res.status_code == 404
    assert res.json()["code"] == "module_hidden"
    res = api.call(school.people["principal"], "GET", "/api/v1/tenant")
    assert "admissions" in res.json()["modules_hidden"]
    S.set_enabled(admin_engine, school.tenant_id, True)
    assert api.call(school.people["principal"], "GET", f"{BASE}/overview").status_code == 200
    res = api.call(school.people["principal"], "GET", "/api/v1/tenant")
    assert "admissions" not in res.json()["modules_hidden"]


def test_FR_ENQ_038_roles_allowed_and_refused(api: Any, school: Any) -> None:
    for role in ("teacher", "accountant", "class_teacher", "auditor_readonly", "owner"):
        res = api.call(school.people[role], "POST", f"{BASE}/enquiries/search", json={})
        assert res.status_code == 403, role
    for role in sorted(S.READERS):
        res = api.call(school.people[role], "POST", f"{BASE}/enquiries/search", json={})
        assert res.status_code == 200, role
    assert api.call(school.people["owner"], "GET", f"{BASE}/reports").status_code == 200
    assert api.call(school.people["office_staff"], "GET", f"{BASE}/reports").status_code == 403
    created = _create(api, school)
    res = api.call(
        school.people["office_staff"],
        "GET",
        f"{BASE}/enquiries/{created['id']}/admit-preview",
    )
    assert res.status_code == 403


def test_SEC_001_another_schools_enquiry_is_404(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    other = S.make_school(admin_engine)
    eid = S.enquiry(other, first_name="Other", phone=None)
    res = api.call(school.people["principal"], "GET", f"{BASE}/enquiries/{eid}")
    assert res.status_code == 404
    found = api.call(school.people["principal"], "POST", f"{BASE}/enquiries/search", json={})
    assert str(eid) not in {e["id"] for e in found.json()["data"]}


# --- recording (FR-ENQ-002..FR-ENQ-005) ----------------------------------------------------------


def test_FR_ENQ_002_create_encrypts_contact_and_audits_no_personal_data(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    phone = S.phone_number()
    out = _create(api, school, phone=phone, notes="Wants the bus route", source="referral_parent")
    assert out["guardian_name"] == "Synthetic Parent"
    assert out["phone"] == phone
    assert out["phone_last4"] == phone[-4:]
    assert out["stage"] == "new"
    assert out["timeline"][0]["kind"] == "created"
    stored = S.row(admin_engine, uuid.UUID(out["id"]))
    assert phone.encode() not in bytes(stored["phone_ciphertext"])
    assert b"Synthetic Parent" not in bytes(stored["guardian_name_ciphertext"])
    assert stored["phone_bidx"] is not None
    assert stored["season_closes_on"] == W.YEAR_STARTS + dt.timedelta(days=90)
    events = W.audit_events(admin_engine, school.tenant_id, "admissions.enquiry.created")
    assert len(events) == 1
    flat = str(events[0]["summary"])
    assert phone not in flat
    assert "Synthetic" not in flat
    assert "Anvika" not in flat


def test_FR_ENQ_003_texts_and_phone_are_checked(api: Any, school: Any) -> None:
    who = school.people["office_staff"]
    res = api.call(
        who, "POST", f"{BASE}/enquiries", json=_body(school, notes="Aadhaar 2345 6789 0124")
    )
    assert res.status_code == 422
    codes = {(e["field"], e["code"]) for e in res.json()["errors"]}
    assert ("notes", "aadhaar_full_number_rejected") in codes
    res = api.call(who, "POST", f"{BASE}/enquiries", json=_body(school, phone="12345"))
    assert res.status_code == 422
    res = api.call(
        who, "POST", f"{BASE}/enquiries", json=_body(school, phone=None, whatsapp_agreed=True)
    )
    assert res.status_code == 422
    assert res.json()["errors"][0]["code"] == "whatsapp_needs_phone"
    res = api.call(
        who,
        "POST",
        f"{BASE}/enquiries",
        json=_body(school, assigned_membership_id=str(school.people["teacher"].membership_id)),
    )
    assert res.status_code == 422
    assert res.json()["errors"][0]["code"] == "not_assignable"
    res = api.call(who, "POST", f"{BASE}/enquiries", json={**_body(school), "extra": 1})
    assert res.status_code == 422


def test_FR_ENQ_004_edit_needs_if_match_and_records_changed_fields(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    out = _create(api, school, whatsapp_agreed=True)
    who = school.people["office_staff"]
    new_phone = S.phone_number()
    body = _body(
        school,
        phone=new_phone,
        child_first_name="Anvika",
        next_follow_up_on="2026-12-01",
        assigned_membership_id=str(school.people["office_admin"].membership_id),
        whatsapp_agreed=True,
    )
    path = f"{BASE}/enquiries/{out['id']}"
    assert api.call(who, "PUT", path, json=body, headers=_if(9)).status_code == 412
    res = api.call(who, "PUT", path, json=body, headers=_if(out["version"]))
    assert res.status_code == 200, res.text
    edited = res.json()
    assert edited["phone"] == new_phone
    assert edited["assigned"]["membership_id"] == str(school.people["office_admin"].membership_id)
    assert edited["whatsapp_agreed"] is True
    updated = next(e for e in edited["timeline"] if e["kind"] == "updated")
    assert {"phone", "next_follow_up_on", "assigned_membership_id", "whatsapp_agreed"} <= set(
        updated["fields"]
    )
    flat = str(W.audit_events(admin_engine, school.tenant_id, "admissions.enquiry.updated"))
    assert new_phone not in flat


def test_FR_UX_ERR_008_an_enquiry_keeps_a_person_who_left_until_another_is_chosen(
    api: Any, admin_engine: Engine
) -> None:
    """The edit form sends the stored person back; that was refused once they had left."""
    school = S.make_school(admin_engine)
    S.set_enabled(admin_engine, school.tenant_id, True)
    gone = school.people["office_admin"].membership_id
    out = _create(api, school, assigned_membership_id=str(gone))
    with admin_engine.begin() as conn:
        conn.execute(
            text("UPDATE core.memberships SET status = 'suspended' WHERE id = :m"), {"m": gone}
        )
    who = school.people["office_staff"]
    path = f"{BASE}/enquiries/{out['id']}"
    body = _body(school, phone=out["phone"], assigned_membership_id=str(gone), notes="Called")
    res = api.call(who, "PUT", path, json=body, headers=_if(out["version"]))
    assert res.status_code == 200, res.text
    assert res.json()["assigned"]["membership_id"] == str(gone)
    # Nobody else is given to someone who left.
    other = _create(api, school)
    res = api.call(
        who, "PUT", f"{BASE}/enquiries/{other['id']}", json=body, headers=_if(other["version"])
    )
    assert res.status_code == 422
    assert res.json()["errors"][0]["code"] == "not_assignable"


# --- duplicates and siblings (FR-ENQ-012..FR-ENQ-015) -------------------------------------------


def test_FR_ENQ_012_look_alikes_are_shown_never_merged(api: Any, school: Any) -> None:
    phone = S.phone_number()
    first = _create(api, school, phone=phone, child_first_name="Lakshmi")
    second = _create(api, school, phone=phone, child_first_name="Laxmi")
    assert {d["id"] for d in second["duplicates"]} == {first["id"]}
    assert second["duplicates"][0]["reason"] == "phone_and_name"
    by_name = _create(api, school, phone=S.phone_number(), child_first_name="Lakshmi")
    reasons = {d["id"]: d["reason"] for d in by_name["duplicates"]}
    assert reasons[first["id"]] == "name"
    other_class = _create(
        api,
        school,
        phone=S.phone_number(),
        child_first_name="Lakshmi",
        class_id=str(school.ids["class_x"]),
    )
    assert other_class["duplicates"] == []
    res = api.call(
        school.people["office_staff"],
        "POST",
        f"{BASE}/enquiries/duplicates/search",
        json={
            "academic_year_id": str(school.ids["year"]),
            "class_id": str(school.ids["class_ix"]),
            "phone": phone,
        },
    )
    assert res.status_code == 200
    assert {first["id"], second["id"]} <= {d["id"] for d in res.json()["duplicates"]}
    # Marking one a duplicate closes it and leaves the other untouched.
    who = school.people["office_staff"]
    res = api.call(
        who,
        "POST",
        f"{BASE}/enquiries/{second['id']}:mark-duplicate",
        json={"duplicate_of": first["id"]},
        headers=_if(second["version"]),
    )
    assert res.status_code == 200, res.text
    assert res.json()["stage"] == "closed_lost"
    assert res.json()["lost_reason"] == "duplicate"
    assert res.json()["duplicate_of"] == first["id"]
    assert _get(api, school, first["id"])["stage"] == "new"


def test_FR_ENQ_015_a_current_parents_phone_suggests_a_sibling(api: Any, school: Any) -> None:
    phone = S.phone_number()
    student = SW.create(school, name="Synthetica Elder Sibling", section_key="section_9a")
    guardian = SW.add_guardian(school, student, full_name="Synthetic Father", phone=phone)
    out = _create(api, school, phone=phone, child_first_name="Younger")
    assert [s["guardian_id"] for s in out["siblings"]] == [str(guardian)]
    assert out["siblings"][0]["children"][0]["student_id"] == str(student)
    # Staff confirm the link; a teacher-scoped or unknown guardian is refused.
    body = _body(school, phone=phone, child_first_name="Younger", sibling_guardian_id=str(guardian))
    res = api.call(
        school.people["office_staff"],
        "PUT",
        f"{BASE}/enquiries/{out['id']}",
        json=body,
        headers=_if(out["version"]),
    )
    assert res.status_code == 200, res.text
    assert res.json()["sibling_guardian_id"] == str(guardian)
    res = api.call(
        school.people["office_staff"],
        "POST",
        f"{BASE}/enquiries",
        json=_body(school, sibling_guardian_id=str(uuid.uuid4())),
    )
    assert res.status_code == 422


# --- pipeline, calls, search (FR-ENQ-006..FR-ENQ-011, FR-ENQ-016, FR-ENQ-017) --------------------


def test_FR_ENQ_006_stage_rules(api: Any, school: Any, admin_engine: Engine) -> None:
    out = _create(api, school)
    who = school.people["office_staff"]
    path = f"{BASE}/enquiries/{out['id']}:stage"
    res = api.call(who, "POST", path, json={"stage": "visit_scheduled"}, headers=_if(1))
    assert res.status_code == 422
    assert res.json()["errors"][0]["code"] == "appointment_required"
    res = api.call(who, "POST", path, json={"stage": "closed_lost"}, headers=_if(1))
    assert res.json()["errors"][0]["code"] == "lost_reason_required"
    res = api.call(
        who, "POST", path, json={"stage": "contacted", "lost_reason": "fees"}, headers=_if(1)
    )
    assert res.json()["errors"][0]["code"] == "lost_reason_not_allowed"
    res = api.call(who, "POST", path, json={"stage": "admitted"}, headers=_if(1))
    assert res.status_code == 422  # admitted only through :admit
    at = (dt.datetime.now(dt.UTC) + dt.timedelta(days=2)).replace(microsecond=0).isoformat()
    res = api.call(
        who,
        "POST",
        path,
        json={"stage": "visit_scheduled", "appointment_at": at, "next_follow_up_on": "2026-12-01"},
        headers=_if(1),
    )
    assert res.status_code == 200, res.text
    moved = res.json()
    assert moved["appointment_kind"] == "visit"
    assert moved["next_follow_up_on"] == "2026-12-01"
    assert api.call(who, "POST", path, json={"stage": "visited"}, headers=_if(1)).status_code == 412
    res = api.call(
        who,
        "POST",
        path,
        json={"stage": "closed_lost", "lost_reason": "chose_other_school", "note": "Nearer school"},
        headers=_if(moved["version"]),
    )
    assert res.status_code == 200
    closed = res.json()
    assert closed["next_follow_up_on"] is None
    assert closed["appointment_at"] is None
    change = closed["timeline"][0]
    assert (change["from_stage"], change["to_stage"], change["note"]) == (
        "visit_scheduled",
        "closed_lost",
        "Nearer school",
    )
    assert S.row(admin_engine, uuid.UUID(out["id"]))["closed_at"] is not None
    # Reopened: back to an open stage.
    res = api.call(who, "POST", path, json={"stage": "contacted"}, headers=_if(closed["version"]))
    assert res.status_code == 200
    assert res.json()["lost_reason"] is None


def test_FR_ENQ_017_a_reached_family_moves_a_new_enquiry_to_contacted(
    api: Any, school: Any
) -> None:
    out = _create(api, school)
    who = school.people["office_staff"]
    res = api.call(
        who,
        "POST",
        f"{BASE}/enquiries/{out['id']}:log-call",
        json={"outcome": "reached", "note": "Visit on Saturday", "next_follow_up_on": "2026-11-21"},
        headers=_if(1),
    )
    assert res.status_code == 200, res.text
    called = res.json()
    assert called["stage"] == "contacted"
    kinds = [e["kind"] for e in called["timeline"]]
    assert kinds[:2] == ["stage_changed", "call_logged"]
    assert called["timeline"][1]["call_outcome"] == "reached"
    assert called["timeline"][1]["actor_name"] is not None


def test_FR_ENQ_011_search_filters(api: Any, school: Any, admin_engine: Engine) -> None:
    who = school.people["office_staff"]
    phone = S.phone_number()
    mine = _create(
        api,
        school,
        child_first_name="Bhavana",
        phone=phone,
        assigned_membership_id=str(school.people["office_staff"].membership_id),
        source="social_media",
    )
    other = _create(api, school, child_first_name="Charan")
    with admin_engine.begin() as c:
        c.execute(
            text(
                "UPDATE sis.admission_enquiries SET next_follow_up_on = "
                "(now() AT TIME ZONE 'Asia/Kolkata')::date WHERE id = :i"
            ),
            {"i": mine["id"]},
        )
        c.execute(
            text(
                "UPDATE sis.admission_enquiries SET next_follow_up_on = "
                "(now() AT TIME ZONE 'Asia/Kolkata')::date - 3 WHERE id = :i"
            ),
            {"i": other["id"]},
        )

    def ids(body: dict[str, Any]) -> list[str]:
        res = api.call(who, "POST", f"{BASE}/enquiries/search", json=body)
        assert res.status_code == 200, res.text
        return [e["id"] for e in res.json()["data"]]

    assert ids({"due": "today"}) == [mine["id"]]
    assert ids({"due": "overdue"}) == [other["id"]]
    assert ids({"due": "due"}) == [other["id"], mine["id"]]
    assert ids({"mine": True}) == [mine["id"]]
    assert ids({"source": "social_media"}) == [mine["id"]]
    assert ids({"query": "bhav"}) == [mine["id"]]
    assert ids({"phone": phone}) == [mine["id"]]
    assert ids({"stages": ["closed_lost"]}) == []
    page = api.call(who, "POST", f"{BASE}/enquiries/search", json={"limit": 1}).json()
    assert page["total"] == 2
    assert page["next_cursor"] == "1"
    states = {
        e["id"]: e["follow_up_state"]
        for e in api.call(who, "POST", f"{BASE}/enquiries/search", json={}).json()["data"]
    }
    assert states == {mine["id"]: "due_today", other["id"]: "overdue"}
    res = api.call(who, "POST", f"{BASE}/enquiries/search", json={"limit": 201})
    assert res.status_code == 422


# --- overview and seats (FR-ENQ-031) ------------------------------------------------------------


def test_FR_ENQ_031_seats_remaining_per_class(api: Any, school: Any, admin_engine: Engine) -> None:
    S.set_seats(admin_engine, school.tenant_id, {"IX": 40})
    SW.create(school, name="Synthetica Placed One", section_key="section_9a")
    SW.create(school, name="Synthetica Placed Two", section_key="section_9c")
    _create(api, school)
    res = api.call(school.people["office_staff"], "GET", f"{BASE}/overview")
    assert res.status_code == 200, res.text
    data = res.json()
    ix = next(c for c in data["classes"] if c["class_id"] == str(school.ids["class_ix"]))
    assert (ix["seats"], ix["placed"], ix["admitted"], ix["remaining"]) == (40, 2, 0, 38)
    assert ix["open_enquiries"] == 1
    x = next(c for c in data["classes"] if c["class_id"] == str(school.ids["class_x"]))
    assert x["seats"] is None
    assert x["remaining"] is None
    assert data["stage_counts"]["new"] == 1
    assert {m["membership_id"] for m in data["staff"]} >= {
        str(school.people["office_staff"].membership_id)
    }


# --- admit (FR-ENQ-024..FR-ENQ-030) -------------------------------------------------------------


def test_FR_ENQ_024_admit_creates_the_student_and_guardian(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    SW.create(
        school, name="Synthetica Earlier", section_key="section_9a", admission_no="ADM/2026/0041"
    )
    phone = S.phone_number()
    out = _create(
        api, school, phone=phone, child_first_name="Divya", guardian_name="Synthetic Mother"
    )
    who = school.people["office_admin"]
    preview = api.call(who, "GET", f"{BASE}/enquiries/{out['id']}/admit-preview").json()
    assert preview["proposed_admission_no"] == "ADM/2026/0042"
    assert {s["id"] for s in preview["sections"]} == {
        str(school.ids["section_9a"]),
        str(school.ids["section_9c"]),
    }
    body = {
        "full_name": "Divya Synthetica",
        "date_of_birth": "2012-05-01",
        "gender": "female",
        "admission_no": preview["proposed_admission_no"],
        "admission_date": S.ADMITTED.isoformat(),
        "section_id": str(school.ids["section_9a"]),
        "relationship": "mother",
    }
    path = f"{BASE}/enquiries/{out['id']}:admit"
    res = api.call(
        who, "POST", path, json={**body, "section_id": str(school.ids["section_10a"])}, headers=IF1
    )
    assert res.status_code == 422
    assert res.json()["errors"][0]["code"] == "not_for_this_class"
    res = api.call(who, "POST", path, json=body, headers=IF1)
    assert res.status_code == 201, res.text
    admitted = res.json()
    student = api.call(
        school.people["principal"], "GET", f"/api/v1/students/{admitted['student_id']}"
    )
    assert student.status_code == 200
    assert student.json()["canonical"]["full_name"]["value"] == "Divya Synthetica"
    assert student.json()["admission_no"] == "ADM/2026/0042"
    guardians = api.call(
        school.people["principal"], "GET", f"/api/v1/students/{admitted['student_id']}/guardians"
    ).json()
    assert [(g["full_name"], g["relationship"], g["has_phone"]) for g in guardians] == [
        ("Synthetic Mother", "mother", True)
    ]
    detail = _get(api, school, out["id"])
    assert detail["stage"] == "admitted"
    assert detail["student_id"] == admitted["student_id"]
    assert detail["timeline"][0]["kind"] == "admitted"
    with admin_engine.connect() as c:
        source: str = c.execute(
            text(
                "SELECT source FROM sis.attribute_values WHERE student_id = :s "
                "AND attribute_key = 'admission_no'"
            ),
            {"s": admitted["student_id"]},
        ).scalar_one()
    assert source == "admission_register"
    # Admitted once: a second admit and any edit are refused.
    res = api.call(who, "POST", path, json=body, headers=_if(admitted["version"]))
    assert res.status_code == 409
    assert res.json()["code"] == "enquiry_admitted"
    # The number is taken: the next proposal moves on; a duplicate number is refused.
    other = _create(api, school)
    again = api.call(who, "GET", f"{BASE}/enquiries/{other['id']}/admit-preview").json()
    assert again["proposed_admission_no"] == "ADM/2026/0043"
    res = api.call(
        who,
        "POST",
        f"{BASE}/enquiries/{other['id']}:admit",
        json={**body, "admission_no": "adm/2026/0042"},
        headers=IF1,
    )
    assert res.status_code in (409, 422), res.text
    assert S.row(admin_engine, uuid.UUID(other["id"]))["stage"] == "new"
    seats = api.call(who, "GET", f"{BASE}/overview").json()
    ix = next(c for c in seats["classes"] if c["class_id"] == str(school.ids["class_ix"]))
    assert ix["placed"] == 2
    assert ix["admitted"] == 0


def test_FR_ENQ_041_admit_with_parents_names_unblocks_the_tc(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    out = _create(api, school, child_first_name="Navya", guardian_name="Synthetic Mother Latha")
    who = school.people["office_admin"]
    path = f"{BASE}/enquiries/{out['id']}:admit"
    body = {
        "full_name": "Navya Synthetica",
        "date_of_birth": "2012-03-04",
        "gender": "female",
        "admission_no": f"P/{uuid.uuid4().hex[:6]}",
        "admission_date": S.ADMITTED.isoformat(),
        "section_id": str(school.ids["section_9a"]),
        "relationship": "mother",
        "father_name": "Synthetic Father Ravi",
        "mother_name": "Synthetic Mother Latha",
        "guardian_name": "Synthetic Uncle Mohan",
    }
    # A 12-digit Aadhaar-like number in a name is refused (invariant 4).
    bad = api.call(
        who, "POST", path, json={**body, "father_name": "Ravi 2345 6789 0124"}, headers=IF1
    )
    assert bad.status_code == 422, bad.text
    res = api.call(who, "POST", path, json=body, headers=IF1)
    assert res.status_code == 201, res.text
    sid = res.json()["student_id"]
    reader = school.people["principal"]
    guardians = api.call(reader, "GET", f"/api/v1/students/{sid}/guardians").json()
    # The enquiry's guardian stays primary (she is the mother); father and uncle are added.
    assert sorted((g["full_name"], g["relationship"], g["is_primary"]) for g in guardians) == [
        ("Synthetic Father Ravi", "father", False),
        ("Synthetic Mother Latha", "mother", True),
        ("Synthetic Uncle Mohan", "guardian", False),
    ]
    with admin_engine.connect() as c:
        sources: dict[str, str] = dict(
            c.execute(
                text(
                    "SELECT attribute_key, source FROM sis.attribute_values WHERE student_id = :s "
                    "AND attribute_key IN ('father_name', 'mother_name')"
                ),
                {"s": sid},
            ).all()
        )
    assert sources == {"father_name": "admission_register", "mother_name": "admission_register"}
    # FR-FIT-001: the class of the seat is the register's "class in which admitted".
    joined = api.call(reader, "GET", f"/api/v1/students/{sid}").json()["canonical"]
    assert joined["admission_class"]["value"] == "IX"
    pv = api.call(
        who,
        "GET",
        f"/api/v1/students/{sid}/certificates/preview",
        params={"certificate_type": "transfer"},
    )
    assert pv.status_code == 200, pv.text
    assert "father_name" not in [b["attribute_key"] for b in pv.json()["blockers"]]


def test_FR_ENQ_026_admit_links_the_confirmed_siblings_guardian(api: Any, school: Any) -> None:
    phone = S.phone_number()
    elder = SW.create(school, name="Synthetica Elder", section_key="section_9a")
    guardian = SW.add_guardian(school, elder, full_name="Synthetic Father", phone=phone)
    out = _create(api, school, phone=phone, sibling_guardian_id=str(guardian))
    who = school.people["principal"]
    preview = api.call(who, "GET", f"{BASE}/enquiries/{out['id']}/admit-preview").json()
    assert preview["sibling"]["guardian_id"] == str(guardian)
    res = api.call(
        who,
        "POST",
        f"{BASE}/enquiries/{out['id']}:admit",
        json={
            "full_name": "Synthetica Younger",
            "admission_no": f"S/{uuid.uuid4().hex[:6]}",
            "admission_date": S.ADMITTED.isoformat(),
            "relationship": "father",
            "link_sibling_guardian": True,
        },
        headers=IF1,
    )
    assert res.status_code == 201, res.text
    assert res.json()["guardian_id"] == str(guardian)


def _admit(api: Any, school: Any, enquiry_id: str, **over: Any) -> dict[str, Any]:
    """Admit with invented register values; returns the new student's guardians by name."""
    body = {
        "full_name": "Synthetica Admitted",
        "admission_no": f"G/{uuid.uuid4().hex[:6]}",
        "admission_date": S.ADMITTED.isoformat(),
        **over,
    }
    who = school.people["principal"]
    res = api.call(who, "POST", f"{BASE}/enquiries/{enquiry_id}:admit", json=body, headers=IF1)
    assert res.status_code == 201, res.text
    sid = res.json()["student_id"]
    return {
        "guardians": sorted(
            (g["full_name"], g["relationship"])
            for g in api.call(who, "GET", f"/api/v1/students/{sid}/guardians").json()
        ),
        "guardian_id": res.json()["guardian_id"],
    }


def test_FR_ENQ_044_a_linked_siblings_guardian_is_not_added_again_under_the_mothers_name(
    api: Any, school: Any
) -> None:
    """The sibling's guardian was linked as "father" (the form's default) while the form also
    named her as the mother: the same person was added twice."""
    phone = S.phone_number()
    elder = SW.create(school, name="Synthetica Older", section_key="section_9a")
    guardian = SW.add_guardian(school, elder, full_name="Synthetic Parent Sunita", phone=phone)
    out = _create(api, school, phone=phone, sibling_guardian_id=str(guardian))
    got = _admit(
        api,
        school,
        out["id"],
        relationship="father",
        link_sibling_guardian=True,
        mother_name="synthetic  parent SUNITA",
        guardian_name="Synthetic Uncle Mohan",
    )
    assert got["guardian_id"] == str(guardian)
    assert got["guardians"] == [
        ("Synthetic Parent Sunita", "father"),
        ("Synthetic Uncle Mohan", "guardian"),
    ]


def test_FR_ENQ_044_one_name_is_one_guardian_but_father_and_mother_are_two_people(
    api: Any, school: Any
) -> None:
    # The enquiry's guardian is the father, named again on the form as "other guardian".
    out = _create(api, school, guardian_name="Synthetic Parent Kiran")
    got = _admit(
        api,
        school,
        out["id"],
        relationship="father",
        mother_name="Synthetic Parent Kiran",
        guardian_name="Synthetic Parent Kiran",
    )
    # A father and a mother who share a name are two people (nobody is merged, invariant 6);
    # the "other guardian" with that name is one of them.
    assert got["guardians"] == [
        ("Synthetic Parent Kiran", "father"),
        ("Synthetic Parent Kiran", "mother"),
    ]


def test_FR_ENQ_024_admitting_needs_student_create_for_the_whole_school(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    """A custom role limited to one class could create students through the admissions desk,
    although POST /students refuses it."""
    role_id, key = uuid.uuid4(), f"desk_{uuid.uuid4().hex[:6]}"
    with admin_engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO core.roles (id, tenant_id, key, name_en, name_te) "
                "VALUES (:r, :t, :k, 'Synthetic class desk', 'x')"
            ),
            {"r": role_id, "t": school.tenant_id, "k": key},
        )
        for perm in (
            "admissions.read",
            "admissions.admit",
            "student.create",
            "student.update_nonidentity",
            "student.read_basic",
        ):
            c.execute(
                text(
                    "INSERT INTO core.role_permissions (tenant_id, role_id, permission_key) "
                    "VALUES (:t, :r, :p)"
                ),
                {"t": school.tenant_id, "r": role_id, "p": perm},
            )
    clerk = S.W.add_member(
        admin_engine, school.tenant_id, [key], scopes=[("section", school.ids["section_9a"])]
    )
    from app.admissions import service
    from app.admissions.schemas import AdmitIn
    from app.core.db import tenant_session
    from app.core.errors import Forbidden
    from app.imports.service import member_context

    out = _create(api, school)
    ctx = member_context(school.tenant_id, clerk.user_id, clerk.membership_id)
    data = AdmitIn(
        full_name="Synthetica Scoped",
        admission_no=f"C/{uuid.uuid4().hex[:6]}",
        admission_date=S.ADMITTED,
        section_id=school.ids["section_9a"],
    )
    with (
        tenant_session(school.tenant_id, clerk.user_id) as db,
        pytest.raises(Forbidden) as err,
    ):
        service.admit(db, ctx, uuid.UUID(out["id"]), data, expected_version=1)
    assert err.value.code == "student_create_required"
    assert S.row(admin_engine, uuid.UUID(out["id"]))["stage"] == "new"


def test_FR_ENQ_029_admit_takes_the_admission_fee_when_fees_are_on(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    fees_support = S.fees_support()
    fees_support.enable(admin_engine, school.tenant_id)
    setup = fees_support.ensure_setup(school)
    out = _create(api, school)
    who = school.people["principal"]
    preview = api.call(who, "GET", f"{BASE}/enquiries/{out['id']}/admit-preview").json()
    assert preview["fees_on"] is True
    assert preview["can_collect_fee"] is True
    assert [p["id"] for p in preview["plans"]] == [str(setup.plan_id)]
    body = {
        "full_name": "Synthetica Fee Child",
        "admission_no": f"FEE/{uuid.uuid4().hex[:6]}",
        "admission_date": S.ADMITTED.isoformat(),
        "fee": {"plan_id": str(setup.plan_id), "amount": "1000.00", "mode": "cash"},
    }
    path = f"{BASE}/enquiries/{out['id']}:admit"
    res = api.call(who, "POST", path, json=body, headers=IF1)
    assert res.status_code == 422
    assert res.json()["errors"][0]["code"] == "section_required"
    res = api.call(
        who, "POST", path, json={**body, "section_id": str(school.ids["section_9a"])}, headers=IF1
    )
    assert res.status_code == 201, res.text
    admitted = res.json()
    assert admitted["receipt_number"]
    assert admitted["receipt_amount"] == "1000.00"
    assert S.row(admin_engine, uuid.UUID(out["id"]))["fee_receipt_id"] == uuid.UUID(
        admitted["receipt_id"]
    )
    # Journey (wave Q3, academics): the enquiry, the receipt and the student's fee accounts lead
    # from one to the next, the way the admit result and the receipt page link them on screen.
    detail = _get(api, school, out["id"], role="principal")
    assert detail["fee_receipt_id"] == admitted["receipt_id"]
    receipt = api.call(who, "GET", f"/api/v1/fees/receipts/{admitted['receipt_id']}")
    assert receipt.status_code == 200, receipt.text
    assert receipt.json()["student_id"] == admitted["student_id"]
    accounts = api.call(who, "GET", f"/api/v1/students/{admitted['student_id']}/fee-accounts")
    assert accounts.status_code == 200, accounts.text
    assert [a["account_id"] for a in accounts.json()] == [receipt.json()["account_id"]]
    # Fees off: the fee part is refused before anything is created.
    fees_support.enable(admin_engine, school.tenant_id, on=False)
    other = _create(api, school)
    res = api.call(
        who,
        "POST",
        f"{BASE}/enquiries/{other['id']}:admit",
        json={**body, "admission_no": f"FEE/{uuid.uuid4().hex[:6]}"},
        headers=IF1,
    )
    assert res.status_code == 422
    assert res.json()["errors"][0]["code"] == "fees_off"


# --- WhatsApp confirmation (FR-ENQ-020..FR-ENQ-023) ---------------------------------------------


def test_FR_ENQ_020_confirmation_only_with_agreement_and_appointment(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    who = school.people["office_staff"]
    plain = _create(api, school)
    res = api.call(who, "POST", f"{BASE}/enquiries/{plain['id']}:send-confirmation", headers=IF1)
    assert res.status_code == 409
    assert res.json()["code"] == "whatsapp_not_agreed"
    agreed = _create(api, school, whatsapp_agreed=True)
    assert agreed["can_send_confirmation"] is False
    res = api.call(who, "POST", f"{BASE}/enquiries/{agreed['id']}:send-confirmation", headers=IF1)
    assert res.json()["code"] == "no_appointment"
    at = (dt.datetime.now(dt.UTC) + dt.timedelta(days=3)).replace(microsecond=0).isoformat()
    moved = api.call(
        who,
        "POST",
        f"{BASE}/enquiries/{agreed['id']}:stage",
        json={"stage": "interaction_scheduled", "appointment_at": at},
        headers=IF1,
    ).json()
    res = api.call(
        who,
        "POST",
        f"{BASE}/enquiries/{agreed['id']}:send-confirmation",
        headers=_if(moved["version"]),
    )
    assert res.status_code == 409
    assert res.json()["code"] == "messaging_not_connected"
    stored = S.row(admin_engine, uuid.UUID(agreed["id"]))
    assert stored["whatsapp_agreed_by"] == school.people["office_staff"].user_id


def test_FR_ENQ_021_confirmation_is_sent_to_the_agreed_number(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    from app.admissions import service
    from app.messaging.providers.fake import STATE

    messaging_support = S.messaging_support()
    messaging_support.connect(school)
    STATE.sent.clear()
    phone = S.phone_number()
    who = school.people["office_staff"]
    out = _create(api, school, whatsapp_agreed=True, phone=phone, child_first_name="Esha")
    at = (dt.datetime.now(dt.UTC) + dt.timedelta(days=3)).replace(microsecond=0).isoformat()
    moved = api.call(
        who,
        "POST",
        f"{BASE}/enquiries/{out['id']}:stage",
        json={"stage": "visit_scheduled", "appointment_at": at},
        headers=IF1,
    ).json()
    assert moved["can_send_confirmation"] is True
    res = api.call(
        who,
        "POST",
        f"{BASE}/enquiries/{out['id']}:send-confirmation",
        headers=_if(moved["version"]),
    )
    assert res.status_code == 200, res.text
    queued = res.json()
    event = queued["timeline"][0]
    assert event["kind"] == "message_queued"
    assert event["message_status"] == "queued"
    again = api.call(
        who,
        "POST",
        f"{BASE}/enquiries/{out['id']}:send-confirmation",
        headers=_if(queued["version"]),
    )
    assert again.json()["code"] == "confirmation_already_sent"
    with admin_engine.connect() as c:
        message = c.execute(
            text(
                "SELECT id, purpose, guardian_id, status FROM msg.messages "
                "WHERE source_id = :s AND purpose = 'admission_appointment'"
            ),
            {"s": out["id"]},
        ).one()
    assert message.guardian_id is None
    status = service.deliver_confirmation(school.tenant_id, uuid.UUID(out["id"]), message.id)
    assert status == "sent"
    sent = [m for m in STATE.sent if m.get("to", "").endswith(phone)]
    assert len(sent) == 1
    assert _get(api, school, out["id"])["timeline"][0]["message_status"] == "sent"


def _queued_visit(api: Any, school: Any, admin: Engine, days: int = 3) -> tuple[Any, Any, str]:
    """An enquiry whose visit confirmation is queued: (enquiry, message id, appointment)."""
    S.messaging_support().connect(school)
    who = school.people["office_staff"]
    out = _create(api, school, whatsapp_agreed=True, child_first_name="Esha")
    at = (dt.datetime.now(dt.UTC) + dt.timedelta(days=days)).replace(microsecond=0).isoformat()
    moved = _stage(api, school, out["id"], out["version"], "visit_scheduled", at=at)
    return _send(api, who, moved), _last_message(admin, out["id"]), at


def _stage(
    api: Any, school: Any, enquiry_id: str, version: int, stage: str, *, at: str | None = None
) -> dict[str, Any]:
    body: dict[str, Any] = {"stage": stage}
    if at is not None:
        body["appointment_at"] = at
    if stage == "closed_lost":
        body["lost_reason"] = "fees"
    res = api.call(
        school.people["office_staff"],
        "POST",
        f"{BASE}/enquiries/{enquiry_id}:stage",
        json=body,
        headers=_if(version),
    )
    assert res.status_code == 200, res.text
    out: dict[str, Any] = res.json()
    return out


def _send(api: Any, who: Any, enquiry: dict[str, Any]) -> dict[str, Any]:
    res = api.call(
        who,
        "POST",
        f"{BASE}/enquiries/{enquiry['id']}:send-confirmation",
        headers=_if(enquiry["version"]),
    )
    assert res.status_code == 200, res.text
    out: dict[str, Any] = res.json()
    return out


def _last_message(admin: Engine, enquiry_id: str) -> Any:
    with admin.connect() as c:
        return c.execute(
            text(
                "SELECT id, status, skip_reason FROM msg.messages WHERE source_id = :s "
                "AND purpose = 'admission_appointment' ORDER BY created_at DESC LIMIT 1"
            ),
            {"s": enquiry_id},
        ).one()


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ("closed", "enquiry_closed"),
        ("moved", "appointment_changed"),
        ("interaction", "appointment_changed"),
        ("cancelled", "appointment_changed"),
        ("past", "too_late"),
    ],
)
def test_FR_ENQ_045_a_confirmation_that_became_wrong_is_not_sent(
    api: Any, school: Any, admin_engine: Engine, change: str, reason: str
) -> None:
    from app.admissions import service
    from app.messaging.providers.fake import STATE

    queued, message, at = _queued_visit(api, school, admin_engine)
    STATE.sent.clear()
    eid, version = queued["id"], queued["version"]
    if change == "closed":
        _stage(api, school, eid, version, "closed_lost")
    elif change == "moved":
        later = (dt.datetime.fromisoformat(at) + dt.timedelta(days=1)).isoformat()
        _stage(api, school, eid, version, "visit_scheduled", at=later)
    elif change == "interaction":  # same time, but the message says "school visit"
        _stage(api, school, eid, version, "interaction_scheduled", at=at)
    elif change == "cancelled":
        _stage(api, school, eid, version, "contacted")
    else:
        with admin_engine.begin() as c:
            for table, where in (
                ("sis.admission_enquiries", "id"),
                ("sis.admission_enquiry_events", "enquiry_id"),
            ):
                c.execute(text(f"ALTER TABLE {table} DISABLE TRIGGER USER"))
                c.execute(
                    text(
                        f"UPDATE {table} SET appointment_at = appointment_at - interval '4 days' "
                        f"WHERE {where} = :i AND appointment_at IS NOT NULL"
                    ),
                    {"i": eid},
                )
                c.execute(text(f"ALTER TABLE {table} ENABLE TRIGGER USER"))
    status = service.deliver_confirmation(school.tenant_id, uuid.UUID(eid), message.id)
    assert status == "skipped"
    after = _last_message(admin_engine, eid)
    assert (after.id, after.status, after.skip_reason) == (message.id, "skipped", reason)
    assert STATE.sent == []


def test_FR_ENQ_045_the_time_can_be_confirmed_again_after_a_message_that_was_not_sent(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    """Moved away and back: the first message was never sent, so it is not "already sent"."""
    from app.admissions import service

    queued, message, at = _queued_visit(api, school, admin_engine)
    moved = _stage(api, school, queued["id"], queued["version"], "contacted")
    service.deliver_confirmation(school.tenant_id, uuid.UUID(queued["id"]), message.id)
    back = _stage(api, school, queued["id"], moved["version"], "visit_scheduled", at=at)
    _send(api, school.people["office_staff"], back)
    second = _last_message(admin_engine, queued["id"])
    assert second.id != message.id
    status = service.deliver_confirmation(school.tenant_id, uuid.UUID(queued["id"]), second.id)
    assert status == "sent"


# --- reports (FR-ENQ-032..FR-ENQ-035) -----------------------------------------------------------


def test_FR_ENQ_032_reports_count_by_source_stage_class_and_week(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    a = _create(api, school, source="walk_in", child_first_name="Farah")
    _create(api, school, source="walk_in", child_first_name="Gita")
    _create(api, school, source="social_media", child_first_name="Hema")
    with admin_engine.begin() as c:
        c.execute(
            text(
                "UPDATE sis.admission_enquiries SET next_follow_up_on = "
                "(now() AT TIME ZONE 'Asia/Kolkata')::date - 2 WHERE id = :i"
            ),
            {"i": a["id"]},
        )
    res = api.call(school.people["owner"], "GET", f"{BASE}/reports")
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["total"] == 3
    walk = next(r for r in data["by_source"] if r["source"] == "walk_in")
    assert (walk["enquiries"], walk["admitted"], walk["conversion_percent"]) == (2, 0, 0.0)
    assert (
        next(r for r in data["by_source"] if r["source"] == "phone")["conversion_percent"] is None
    )
    assert {s["key"]: s["count"] for s in data["by_stage"]}["new"] == 3
    assert data["by_class"][0]["enquiries"] == 3
    assert sum(w["enquiries"] for w in data["by_week"]) == 3
    assert data["overdue"] == 1
    # The owner sees counts only; the principal also the names.
    assert data["names_shown"] is False
    assert data["overdue_list"] == []
    names = api.call(school.people["principal"], "GET", f"{BASE}/reports").json()
    assert [r["child_first_name"] for r in names["overdue_list"]] == ["Farah"]


def test_FR_DDA_162_follow_ups_due_are_counted_for_every_year_sought(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    """The counts of the desk open "Follow-ups due", which lists every year's enquiries: in the
    admission season most of them are for next year, not for the year that is running."""
    who = school.people["office_staff"]
    next_year = uuid.uuid4()
    with admin_engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO core.academic_years (id, tenant_id, label, starts_on, ends_on) "
                "SELECT :i, tenant_id, 'Next year', ends_on + 1, ends_on + 365 "
                "FROM core.academic_years WHERE id = :y"
            ),
            {"i": next_year, "y": school.ids["year"]},
        )
    today_one = _create(api, school, child_first_name="Qamar", academic_year_id=str(next_year))
    late_one = _create(api, school, child_first_name="Rekha", academic_year_id=str(next_year))
    with admin_engine.begin() as c:
        c.execute(
            text(
                "UPDATE sis.admission_enquiries SET next_follow_up_on = "
                "(now() AT TIME ZONE 'Asia/Kolkata')::date - :n WHERE id = :i"
            ),
            [{"n": 0, "i": today_one["id"]}, {"n": 2, "i": late_one["id"]}],
        )
    data = api.call(who, "GET", f"{BASE}/overview").json()
    listed = api.call(who, "POST", f"{BASE}/enquiries/search", json={"due": "due"}).json()
    assert listed["total"] == 2
    assert (data["due_today"], data["overdue"]) == (1, 1)


def test_FR_DDA_163_the_desk_opens_on_the_year_whose_admissions_are_running(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    """In April the running year is ending and families ask about next year: a new enquiry, the
    board and the seats start there, not at a year whose season has closed (ADR-0061)."""
    who = school.people["office_staff"]
    next_year = uuid.uuid4()
    with admin_engine.begin() as c:
        c.execute(
            text(
                "UPDATE core.academic_years SET starts_on = current_date - 300, "
                "ends_on = current_date + 30 WHERE id = :y"
            ),
            {"y": school.ids["year"]},
        )
    before = api.call(who, "GET", f"{BASE}/overview").json()
    assert before["academic_year_id"] == str(school.ids["year"])  # no later year yet
    with admin_engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO core.academic_years (id, tenant_id, label, starts_on, ends_on) "
                "SELECT :i, tenant_id, 'Next year', ends_on + 30, ends_on + 365 "
                "FROM core.academic_years WHERE id = :y"
            ),
            {"i": next_year, "y": school.ids["year"]},
        )
    data = api.call(who, "GET", f"{BASE}/overview").json()
    assert data["academic_year_id"] == str(next_year)
    with admin_engine.begin() as c:  # early in the running year, admissions are still for it
        c.execute(
            text(
                "UPDATE core.academic_years SET starts_on = current_date - 30 WHERE id = :y"
            ),
            {"y": school.ids["year"]},
        )
    data = api.call(who, "GET", f"{BASE}/overview").json()
    assert data["academic_year_id"] == str(school.ids["year"])


# --- reminders and retention (FR-ENQ-018, FR-ENQ-036, FR-ENQ-037) -------------------------------


def test_FR_ENQ_018_follow_up_reminders_once_a_day_without_names(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    from app.admissions import service

    staff = school.people["office_staff"]
    mine = _create(
        api, school, assigned_membership_id=str(staff.membership_id), child_first_name="Isha"
    )
    team = _create(api, school, child_first_name="Jaya")
    with admin_engine.begin() as c:
        c.execute(
            text(
                "UPDATE sis.admission_enquiries SET next_follow_up_on = "
                "(now() AT TIME ZONE 'Asia/Kolkata')::date WHERE id IN (:a, :b)"
            ),
            {"a": mine["id"], "b": team["id"]},
        )
    assert service.send_reminders(school.tenant_id) == 2
    assert service.send_reminders(school.tenant_id) == 0
    with admin_engine.connect() as c:
        rows = c.execute(
            text(
                "SELECT recipient_membership_id, params FROM ops.notifications "
                "WHERE tenant_id = :t AND template_key = 'admissions.follow_up.due'"
            ),
            {"t": school.tenant_id},
        ).all()
    recipients = {r.recipient_membership_id for r in rows}
    assert staff.membership_id in recipients
    assert school.people["principal"].membership_id in recipients  # the unassigned one
    assert all("Isha" not in str(r.params) and "Jaya" not in str(r.params) for r in rows)


def test_FR_DDA_161_follow_up_reminder_counts_every_follow_up_the_person_has_due(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    """The notice opens "Follow-ups due", so it must count what that list holds, also the ones
    reminded yesterday that are not due a reminder of their own today."""
    from app.admissions import service

    staff = school.people["office_staff"]
    ids = [
        _create(
            api, school, assigned_membership_id=str(staff.membership_id), child_first_name=name
        )["id"]
        for name in ("Nila", "Omar", "Priya")
    ]
    with admin_engine.begin() as c:
        # Two have been waiting since yesterday (reminded then); one falls due today.
        c.execute(
            text(
                "UPDATE sis.admission_enquiries SET "
                "next_follow_up_on = (now() AT TIME ZONE 'Asia/Kolkata')::date - 1, "
                "last_reminded_on = (now() AT TIME ZONE 'Asia/Kolkata')::date - 1 "
                "WHERE id IN (:a, :b)"
            ),
            {"a": ids[0], "b": ids[1]},
        )
        c.execute(
            text(
                "UPDATE sis.admission_enquiries SET next_follow_up_on = "
                "(now() AT TIME ZONE 'Asia/Kolkata')::date WHERE id = :c"
            ),
            {"c": ids[2]},
        )
    assert service.send_reminders(school.tenant_id) == 1
    with admin_engine.connect() as c:
        params = c.execute(
            text(
                "SELECT params FROM ops.notifications WHERE tenant_id = :t "
                "AND template_key = 'admissions.follow_up.due' AND recipient_membership_id = :m"
            ),
            {"t": school.tenant_id, "m": staff.membership_id},
        ).scalar_one()
    assert params == {"count": 3, "overdue": 2}


def test_FR_ENQ_036_retention_deletes_old_unadmitted_and_clears_admitted_contact(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    from app.admissions import service

    old = _create(api, school, child_first_name="Kavya")
    kept = _create(api, school, child_first_name="Latha")
    admitted = _create(api, school, child_first_name="Mala")
    res = api.call(
        school.people["principal"],
        "POST",
        f"{BASE}/enquiries/{admitted['id']}:admit",
        json={
            "full_name": "Mala Synthetica",
            "admission_no": f"R/{uuid.uuid4().hex[:6]}",
            "admission_date": S.ADMITTED.isoformat(),
        },
        headers=IF1,
    )
    assert res.status_code == 201, res.text
    with admin_engine.begin() as c:
        c.execute(
            text(
                "UPDATE sis.admission_enquiries SET season_closes_on = current_date - 400 "
                "WHERE id IN (:a, :b)"
            ),
            {"a": old["id"], "b": admitted["id"]},
        )
    totals = service.purge_closed(school.tenant_id)
    assert totals == {"deleted": 1, "cleared": 1}
    with admin_engine.connect() as c:
        left = {
            str(r.id): r
            for r in c.execute(
                text("SELECT * FROM sis.admission_enquiries WHERE tenant_id = :t"),
                {"t": school.tenant_id},
            )
        }
    assert old["id"] not in left
    assert kept["id"] in left
    cleared = left[admitted["id"]]
    assert cleared.guardian_name_ciphertext is None
    assert cleared.phone_bidx is None
    assert cleared.contact_cleared_at is not None
    assert str(cleared.student_id) == res.json()["student_id"]
    detail = _get(api, school, admitted["id"])
    assert detail["contact_cleared"] is True
    assert detail["guardian_name"] is None


def test_FR_ENQ_036_retention_runs_for_a_suspended_school_reminders_do_not(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Retention is a duty while a school is suspended or offboarding (docs/04 §6); the
    follow-up reminders are for active schools only (A1-10)."""
    from app.admissions import service, tasks
    from app.core.db import platform_session
    from app.tenancy import service as tenancy

    tid = W.provision_school()
    with platform_session() as pdb:
        tenancy.suspend_tenant(pdb, tid)
    purged: list[uuid.UUID] = []
    reminded: list[uuid.UUID] = []
    monkeypatch.setattr(service, "purge_closed", purged.append)
    monkeypatch.setattr(service, "send_reminders", reminded.append)
    tasks.purge_closed()
    tasks.follow_up_reminders()
    assert tid in purged
    assert tid not in reminded
