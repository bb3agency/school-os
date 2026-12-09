"""Student wellbeing referral register over HTTP (ADR-0062; FR-WEL-031..FR-WEL-040). Real
database (RLS), synthetic data only."""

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
from app.wellbeing import service

pytestmark = pytest.mark.db
S = sys.modules["sos_test_compliance_support"]
X = sys.modules["sos_test_compliance_wellbeing_support"]
W = S.W
REF = X.REFERRALS
SET = X.SETTINGS


def _codes(res: Any) -> set[str]:
    return {e["code"] for e in res.json().get("errors", [])}


def _create(api: Any, who: Any, school: Any, **extra: Any) -> Any:
    body = {
        "student_id": str(school.ids["student"]),
        "service_id": str(school.ids["service"]),
        "referred_on": S.today().isoformat(),
        **extra,
    }
    return api.call(who, "POST", REF, json=body)


def _events(admin: Engine, tenant_id: uuid.UUID, action: str) -> list[str]:
    with admin.connect() as c:
        return list(
            c.execute(
                text(
                    "SELECT summary::text FROM audit.events WHERE tenant_id = :t AND action = :a "
                    "ORDER BY seq"
                ),
                {"t": tenant_id, "a": action},
            ).scalars()
        )


def test_FR_WEL_031_off_by_default_and_hidden(api: Any, school: Any) -> None:
    principal = school.people["principal"]
    settings = api.call(principal, "GET", SET)
    assert settings.status_code == 200
    assert settings.json() | {"staff": []} == settings.json() | {
        "enabled": False,
        "counsellor": None,
        "can_change": True,
        "can_use": False,
        "version": 0,
        "staff": [],
    }
    for method, path in (("GET", REF), ("GET", f"{REF}/{uuid.uuid4()}")):
        res = api.call(principal, method, path)
        assert res.status_code == 404
        assert res.json()["code"] == "module_hidden"
    assert _create(api, principal, school).status_code == 404


def test_FR_WEL_032_only_the_principal_holds_it_by_default(api: Any, school: Any) -> None:
    for role in S.ROLES:
        res = api.call(school.people[role], "GET", SET)
        assert res.status_code == (200 if role == "principal" else 403), role


def test_FR_WEL_032_principal_switches_on_with_recent_mfa(api: Any, school: Any) -> None:
    principal = school.people["principal"]
    body = {
        "enabled": True,
        "counsellor_membership_id": str(school.people["teacher"].membership_id),
    }
    old = api.call(principal, "PUT", SET, json=body, headers={"If-Match": 'W/"0"'}, auth_age_s=3600)
    assert old.status_code == 428
    res = api.call(principal, "PUT", SET, json=body, headers={"If-Match": 'W/"0"'})
    assert res.status_code == 200, res.text
    out = res.json()
    assert out["enabled"] is True
    assert out["can_use"] is True
    assert out["counsellor"]["membership_id"] == body["counsellor_membership_id"]
    assert res.headers["ETag"] == 'W/"1"'
    stale = api.call(principal, "PUT", SET, json=body, headers={"If-Match": 'W/"0"'})
    assert stale.status_code == 412
    gone = api.call(
        principal,
        "PUT",
        SET,
        json={"enabled": True, "counsellor_membership_id": str(uuid.uuid4())},
        headers={"If-Match": 'W/"1"'},
    )
    assert _codes(gone) == {"counsellor_not_active"}


def _custom_member(admin: Engine, school: Any, *, key: str) -> Any:
    """A member whose only role is a custom one with the referral and student permissions."""
    rid = uuid.uuid4()
    with admin.begin() as c:
        c.execute(
            text(
                "INSERT INTO core.roles (id, tenant_id, key, name_en, name_te) "
                "VALUES (:i, :t, :k, 'School counsellor', 'School counsellor')"
            ),
            {"i": rid, "t": school.tenant_id, "k": key},
        )
        for perm in ("wellbeing.referral.manage", "student.read_basic"):
            c.execute(
                text(
                    "INSERT INTO core.role_permissions (tenant_id, role_id, permission_key) "
                    "VALUES (:t, :r, :p)"
                ),
                {"t": school.tenant_id, "r": rid, "p": perm},
            )
    return W.add_member(admin, school.tenant_id, [key], scopes=[("school", None)])


def test_FR_WEL_033_only_the_designated_counsellor_besides_the_principal(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    counsellor = _custom_member(admin_engine, school, key="school_counsellor")
    other = _custom_member(admin_engine, school, key="second_counsellor")
    X.switch_on(admin_engine, school, counsellor=counsellor.membership_id)
    assert api.call(counsellor, "GET", REF).status_code == 200
    res = api.call(other, "GET", REF)
    assert res.status_code == 403
    assert res.json()["code"] == "not_designated_counsellor"
    created = _create(api, counsellor, school)
    assert created.status_code == 201, created.text
    assert created.json()["referred_by"]["membership_id"] == str(counsellor.membership_id)
    change = api.call(
        counsellor, "PUT", SET, json={"enabled": False}, headers={"If-Match": 'W/"1"'}
    )
    assert change.status_code == 403
    assert change.json()["code"] == "principal_only"


def test_FR_WEL_039_record_follow_up_and_close(api: Any, school: Any, admin_engine: Engine) -> None:
    X.switch_on(admin_engine, school)
    principal = school.people["principal"]
    future = (S.today() + dt.timedelta(days=1)).isoformat()
    bad = _create(
        api,
        principal,
        school,
        service_id=str(uuid.uuid4()),
        referred_on=future,
        follow_up_on=S.today().isoformat(),
        note="Card 2345 6789 0124",
    )
    assert _codes(bad) == {
        "service_not_found",
        "referred_in_future",
        "follow_up_before_referral",
        "aadhaar_full_number_rejected",
    }
    too_long = _create(api, principal, school, note="x" * 201)
    assert too_long.status_code == 422
    res = _create(
        api, principal, school, follow_up_on=S.today().isoformat(), note="Parents informed"
    )
    assert res.status_code == 201, res.text
    out = res.json()
    assert out["status"] == "open"
    assert out["follow_up_due"] is True
    assert out["student"]["display_name"] == "Synthetica Referral Kumar"
    assert out["service"]["kind"] == "mental_health_service"
    rid = out["id"]
    with admin_engine.connect() as c:
        blob: bytes | None = c.execute(
            text("SELECT note_ciphertext FROM sis.wellbeing_referrals WHERE id = :i"), {"i": rid}
        ).scalar_one()
    assert blob is not None
    assert b"Parents informed" not in bytes(blob)
    listed = api.call(principal, "GET", REF).json()
    assert [i["id"] for i in listed["items"]] == [rid]
    assert listed["counts"] == {"open": 1, "followed_up": 0, "follow_up_due": 1}
    assert listed["retention_days_after_leaving"] == 365
    upd = {"service_id": str(school.ids["service"]), "status": "followed_up", "note": "Seen once"}
    res = api.call(principal, "PUT", f"{REF}/{rid}", json=upd, headers={"If-Match": 'W/"1"'})
    assert res.status_code == 200
    assert res.json()["note"] == "Seen once"
    res = api.call(
        principal,
        "PUT",
        f"{REF}/{rid}",
        json={**upd, "status": "closed"},
        headers={"If-Match": 'W/"2"'},
    )
    assert res.status_code == 200
    assert res.json()["closed_on"] == S.today().isoformat()
    again = api.call(principal, "PUT", f"{REF}/{rid}", json=upd, headers={"If-Match": 'W/"3"'})
    assert again.status_code == 409
    assert again.json()["code"] == "referral_closed"
    assert api.call(principal, "GET", REF, params={"open_only": True}).json()["items"] == []


def test_FR_WEL_034_every_view_is_audited_without_the_note(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    X.switch_on(admin_engine, school)
    principal = school.people["principal"]
    rid = _create(api, principal, school, note="Private synthetic note").json()["id"]
    api.call(principal, "GET", REF)
    api.call(principal, "GET", f"{REF}/{rid}")
    viewed = _events(admin_engine, school.tenant_id, "wellbeing.referral.viewed")
    assert len(viewed) == 2
    assert all(str(school.ids["student"]) in v for v in viewed)
    every = _events(admin_engine, school.tenant_id, "wellbeing.referral.created") + viewed
    assert all("Private synthetic note" not in v for v in every)


def test_FR_WEL_038_other_school_and_out_of_reach_are_404(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    other = S.make_school(admin_engine)
    X.switch_on(admin_engine, other)
    X.switch_on(admin_engine, school)
    o_student = X.SW.create(other, name="Synthetica Other Pupil", section_key="section_9a")
    rid = X.referral(admin_engine, other, o_student, X.service(admin_engine, other))
    principal = school.people["principal"]
    assert api.call(principal, "GET", f"{REF}/{rid}").status_code == 404
    res = _create(api, principal, school, student_id=str(o_student))
    assert res.status_code == 404
    other_service = X.service(admin_engine, other)
    res = _create(api, principal, school, service_id=str(other_service))
    assert _codes(res) == {"service_not_found"}


def test_FR_WEL_036_retention_after_leaving_respects_holds(
    school: Any, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    sid = school.ids["student"]
    X.referral(admin_engine, school, sid, school.ids["service"])
    with admin_engine.begin() as c:
        c.execute(text("UPDATE sis.students SET status = 'left' WHERE id = :s"), {"s": sid})
        c.execute(
            text(
                "UPDATE sis.enrollments SET started_on = current_date - 800, "
                "ended_on = current_date - 400 WHERE student_id = :s"
            ),
            {"s": sid},
        )
    with tenant_session(school.tenant_id) as db:
        assert service.purge_expired(db, today=S.today() - dt.timedelta(days=100)) == 0
    asked: list[tuple[str, str]] = []

    def held(_s: Any, *, job: str, record_class: str) -> holds.HoldScope:
        asked.append((job, record_class))
        return holds.HoldScope(student_ids=frozenset({sid}))

    with monkeypatch.context() as m:
        m.setattr("app.core.holds.check", held)
        with tenant_session(school.tenant_id) as db:
            assert service.purge_expired(db) == 0  # a held student keeps the referral
    assert asked == [("wellbeing.purge_expired", "wellbeing_referrals")]
    with tenant_session(school.tenant_id) as db:
        assert service.purge_expired(db) == 1
    with admin_engine.connect() as c:
        left: int = c.execute(
            text("SELECT count(*) FROM sis.wellbeing_referrals WHERE tenant_id = :t"),
            {"t": school.tenant_id},
        ).scalar_one()
    assert left == 0
    assert _events(admin_engine, school.tenant_id, "wellbeing.retention_purged")


def test_FR_WEL_037_access_report_and_full_export(school: Any, admin_engine: Engine) -> None:
    X.switch_on(admin_engine, school)
    sid = school.ids["student"]
    X.referral(admin_engine, school, sid, school.ids["service"], status="closed")
    with tenant_session(school.tenant_id) as db:
        (section,) = service.subject_report(db, Subject(kind="student", id=sid))
        masked = service.export_records(db, include_sensitive=False)
        assert service.subject_report(db, Subject(kind="member", id=uuid.uuid4())) == []
    assert section.class_key == "wellbeing_referrals"
    assert section.rows[0][1] == "Mental health service or clinic"
    assert "District mental health programme" not in str(section.rows)
    names = [t.name for t in masked]
    assert names == ["wellbeing_referral_settings", "wellbeing_referrals"]
    assert "note_ciphertext" not in masked[1].columns
    assert masked[1].notes == ("c3_masked",)


def test_FR_QA5_108_the_audit_log_never_names_the_referred_student(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    """Q5-8: the owner, the office admin and a visiting auditor read the audit log (audit.read)
    but are not on the register's list: the viewer and its CSV say that a referral was made and
    viewed, never which student or which service (the stored chain keeps the ids)."""
    principal = school.people["principal"]
    X.switch_on(admin_engine, school)
    created = _create(api, principal, school)
    assert created.status_code == 201, created.text
    assert api.call(principal, "GET", REF).status_code == 200
    student = str(school.ids["student"])
    service_id = str(school.ids["service"])
    assert student in _events(admin_engine, school.tenant_id, "wellbeing.referral.created")[0]
    for role in ("owner", "office_admin", "auditor_readonly", "principal"):
        who = school.people[role]
        for action in ("wellbeing.referral.created", "wellbeing.referral.viewed"):
            res = api.call(who, "GET", "/api/v1/audit/events", params={"action": action})
            assert res.status_code == 200, res.text
            assert res.json()["data"], (role, action)
            assert student not in res.text, (role, action)
            assert service_id not in res.text, (role, action)
        viewed = api.call(
            who, "GET", "/api/v1/audit/events", params={"action": "wellbeing.referral.viewed"}
        ).json()["data"][0]["summary"]
        assert viewed["students"] == 1
        assert viewed["view"] == "list"
        if role == "auditor_readonly":
            continue  # no MFA sign-in, so no CSV (SEC-005)
        csv_res = api.call(
            who, "GET", "/api/v1/audit/export", params={"resource_type": "wellbeing_referral"}
        )
        assert csv_res.status_code == 200, csv_res.text
        assert "wellbeing.referral.created" in csv_res.text
        assert student not in csv_res.text, role
        assert service_id not in csv_res.text, role
