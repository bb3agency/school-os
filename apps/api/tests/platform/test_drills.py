"""Incident drills, the CERT-In point of contact and restore drills (wave F11-E; FR-PLT-090..105;
docs/10 §9.2; docs/runbooks/drills.md; lead decisions D94).

A drill incident runs the real timeline (two operators, CERT-In clock, close gate) on a pinned
clock, records each step's time and ends with a report against ``drills.yaml``; it never reaches
a school (``notices_for_school``, ``mark_notice_pulled`` and the school-side ``breach_sync``) and
never pages the on-call. Synthetic data only.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from app.core.crypto import LocalDevKeyWrapper
from app.core.db import platform_session
from app.platform import drills, incident_alerts, incidents, two_person
from app.privacy import breach_sync
from app.students import crypto

from .conftest import Api, MakeOperator, Operator, letters
from .test_incident_drill import _shared_school

pytestmark = pytest.mark.db

H = dt.timedelta(hours=1)
M = dt.timedelta(minutes=1)
SUMMARY = "Drill: contact records of one school readable through a wrong link for an hour"


@dataclass
class Clock:
    at: dt.datetime

    def set(self, at: dt.datetime) -> dt.datetime:
        assert at >= self.at
        self.at = at
        return at


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    t0 = (dt.datetime.now(dt.UTC) - dt.timedelta(days=7)).replace(second=0, microsecond=0)
    c = Clock(t0)
    monkeypatch.setattr(incidents, "now", lambda: c.at)
    monkeypatch.setattr(two_person, "now", lambda: c.at)
    monkeypatch.setattr(drills, "now", lambda: c.at)
    return c


def _dedicated_school() -> uuid.UUID:
    tenant_id = uuid.uuid4()
    with platform_session() as s:
        s.execute(
            text(
                "INSERT INTO platform.deployments (id, tenant_id, tenant_code, school_name, mode, "
                "tenant_status, status, heartbeat_key_id, heartbeat_key_ciphertext) VALUES "
                "(:i, :t, :c, 'Synthetic Drill School', 'dedicated', 'active', 'healthy', "
                "'hb-1', :kc)"
            ),
            {"i": uuid.uuid4(), "t": tenant_id, "c": f"t-{letters(12)}", "kc": b"\x01" * 16},
        )
    return tenant_id


def _open(api: Api, op: Operator, opened_at: dt.datetime, *, drill: bool = True) -> str:
    res = api.call(
        "POST",
        "/incidents",
        op,
        json={
            "opened_at": opened_at.isoformat(),
            "severity": "P1",
            "summary": SUMMARY,
            "cert_in_required": True,
            "is_drill": drill,
        },
    )
    assert res.status_code == 201, res.text
    assert res.json()["is_drill"] is drill
    iid: str = res.json()["id"]
    return iid


def _patch(api: Api, op: Operator, iid: str, body: dict[str, Any]) -> Any:
    return api.call(
        "PATCH", f"/incidents/{iid}", op, json=body, headers=api.if_match(f"/incidents/{iid}", op)
    )


def _confirm_school(
    api: Api, first: Operator, second: Operator, iid: str, tenant_id: uuid.UUID
) -> None:
    body = {"tenant_id": str(tenant_id), "categories": ["contact"], "approx_people": 30}
    assert api.call("POST", f"/incidents/{iid}/schools", first, json=body).status_code == 200
    assert api.call("POST", f"/incidents/{iid}/confirm", first).status_code == 200
    assert api.call("POST", f"/incidents/{iid}/confirm", second).status_code == 200


def _events(resource_id: str) -> list[dict[str, Any]]:
    with platform_session() as s:
        return [
            dict(r._mapping)
            for r in s.execute(
                text(
                    "SELECT action, summary FROM platform.audit_events WHERE resource_id = :r "
                    "ORDER BY seq"
                ),
                {"r": resource_id},
            )
        ]


def _end_contact(op: Operator) -> None:
    with platform_session() as s:
        s.execute(
            text(
                "UPDATE platform.cert_in_contacts SET ended_at = now(), ended_by = :o "
                "WHERE ended_at IS NULL"
            ),
            {"o": op.id},
        )


def _designate(api: Api, op: Operator, name: str = "Synthetic Lead", role: str = "CISO") -> Any:
    """With ``If-Match`` of the state just read, as the drills screen sends it (FR-QA5-167)."""
    return api.call(
        "PUT",
        "/settings/cert-in-contact",
        op,
        json={"name": name, "role_title": role},
        headers=api.if_match("/settings/cert-in-contact", op),
    )


# --- a drill never reaches a school -----------------------------------------------------------


def test_FR_PLT_091_breach_sync_skips_drills_and_stores_only_the_real_notice(  # noqa: PLR0917 - fixtures
    api: Api,
    make_operator: MakeOperator,
    owner: Operator,
    make_plan: Callable[..., uuid.UUID],
    admin_engine: Engine,
    wrapper: LocalDevKeyWrapper,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(crypto, "_keyring", crypto.TenantKeyring(wrapper))
    lead, second = make_operator("platform_owner"), make_operator("platform_engineer")
    school, _subject = _shared_school(api, owner, make_plan(), admin_engine)
    t0 = (dt.datetime.now(dt.UTC) - 30 * M).replace(microsecond=0)
    drill_id = _open(api, lead, t0)
    _confirm_school(api, lead, second, drill_id, school)

    # The drill is confirmed by two operators, exactly like a real incident, yet invisible.
    assert all(str(n.incident_id) != drill_id for n in incidents.notices_for_school(school))
    assert incidents.mark_notice_pulled(school, uuid.UUID(drill_id)) is False
    assert breach_sync.sync_school(school) == 0
    with admin_engine.connect() as c:
        stored: int = c.execute(
            text("SELECT count(*) FROM ops.breach_records WHERE tenant_id = :t"), {"t": school}
        ).scalar_one()
    assert stored == 0

    # A real incident for the same school still arrives; the drill stays out.
    real_id = _open(api, lead, t0, drill=False)
    _confirm_school(api, lead, second, real_id, school)
    assert breach_sync.sync_school(school) == 1
    with admin_engine.connect() as c:
        ids: set[str] = set(
            c.execute(
                text(
                    "SELECT platform_incident_id::text FROM ops.breach_records WHERE tenant_id = :t"
                ),
                {"t": school},
            ).scalars()
        )
    assert ids == {real_id}
    detail = api.call("GET", f"/incidents/{drill_id}", lead).json()
    assert detail["schools"][0]["pulled_at"] is None
    assert detail["schools"][0]["school_notified_at"] is None


def test_FR_PLT_092_drills_never_page_the_on_call(api: Api, make_operator: MakeOperator) -> None:
    lead = make_operator("platform_owner")
    opened = (dt.datetime.now(dt.UTC) - 7 * H).replace(microsecond=0)
    drill_id = _open(api, lead, opened)  # CERT-In overdue by an hour
    real_id = _open(api, lead, opened, drill=False)
    clocks = {str(c.incident_id) for c in incident_alerts.open_clocks()}
    assert real_id in clocks
    assert drill_id not in clocks
    incident_alerts.check_clocks()
    assert not [e for e in _events(drill_id) if e["action"] == "incident.clock_alert"]
    assert [e for e in _events(real_id) if e["action"] == "incident.clock_alert"]


def test_FR_PLT_090_drill_flag_is_set_at_open_and_frozen(
    api: Api, make_operator: MakeOperator
) -> None:
    lead = make_operator("platform_owner")
    iid = _open(api, lead, dt.datetime.now(dt.UTC) - H)
    res = _patch(api, lead, iid, {"is_drill": False})
    assert res.status_code == 422
    with pytest.raises(DBAPIError), platform_session() as s:
        s.execute(text("UPDATE platform.incidents SET is_drill = false WHERE id = :i"), {"i": iid})
    opened = [e for e in _events(iid) if e["action"] == "incident.opened"]
    assert opened[0]["summary"]["is_drill"] is True


# --- the drill timeline and report ------------------------------------------------------------


def test_FR_PLT_093_096_drill_runs_the_timeline_and_reports_against_targets(  # noqa: PLR0915
    api: Api, make_operator: MakeOperator, clock: Clock
) -> None:
    lead, second = make_operator("platform_owner"), make_operator("platform_engineer")
    school = _dedicated_school()
    t0 = clock.at
    clock.set(t0 + 10 * M)
    iid = _open(api, lead, t0)
    assert _designate(api, lead).status_code == 200

    def step(at: dt.timedelta, code: str) -> Any:
        clock.set(t0 + at)
        return api.call(
            "POST",
            f"/incidents/{iid}/drill-steps",
            lead,
            json={"step": code, "at": (t0 + at).isoformat()},
        )

    assert step(20 * M, "poc_contacted").status_code == 200
    clock.set(t0 + 30 * M)
    body = {"tenant_id": str(school), "categories": ["contact"], "approx_people": 30}
    assert api.call("POST", f"/incidents/{iid}/schools", lead, json=body).status_code == 200
    clock.set(t0 + 40 * M)
    assert api.call("POST", f"/incidents/{iid}/confirm", lead).status_code == 200
    assert step(45 * M, "cert_in_decision").status_code == 200
    clock.set(t0 + 50 * M)
    assert api.call("POST", f"/incidents/{iid}/confirm", second).status_code == 200
    clock.set(t0 + 90 * M)
    assert _patch(api, lead, iid, {"status": "contained"}).status_code == 200

    # The same close gate as a real incident: CERT-In and the school are still owed.
    clock.set(t0 + 2 * H)
    refused = _patch(api, lead, iid, {"status": "closed"})
    assert refused.status_code == 409
    assert refused.json()["code"] == "incident_cert_in_unreported"

    clock.set(t0 + 5 * H + 10 * M)
    reported = _patch(api, lead, iid, {"cert_in_reported_at": (t0 + 5 * H).isoformat()})
    assert reported.status_code == 200
    clock.set(t0 + 6 * H)
    told = _patch(api, lead, iid, {"notified_tenant_ids": [str(school)]})
    assert told.status_code == 200
    clock.set(t0 + 8 * H)
    assert _patch(api, lead, iid, {"status": "resolved"}).status_code == 200
    clock.set(t0 + 9 * H)
    assert _patch(api, lead, iid, {"status": "closed"}).status_code == 200
    # A postmortem comes after the close: a hand step is still accepted on a closed drill.
    assert step(30 * H, "postmortem_done").status_code == 200

    report = api.call("GET", f"/incidents/{iid}/drill-report", second)
    assert report.status_code == 200, report.text
    r = report.json()
    assert dt.datetime.fromisoformat(r["cert_in_due_at"]) == t0 + 6 * H
    steps = {s["step"]: s for s in r["steps"]}
    assert set(steps) == {
        "record_opened",
        "poc_contacted",
        "school_listed",
        "first_confirmation",
        "cert_in_decision",
        "confirmed",
        "contained",
        "cert_in_reported",
        "schools_notified",
        "resolved",
        "closed",
        "postmortem_done",
    }
    assert steps["record_opened"]["minutes_from_t0"] == 10
    assert steps["record_opened"]["source"] == "auto"
    assert steps["poc_contacted"]["source"] == "operator"
    assert steps["cert_in_reported"]["minutes_from_t0"] == 300  # the recorded report time
    assert r["steps"][0]["step"] == "record_opened"  # ordered by time
    targets = {x["step"]: x for x in r["targets"]}
    assert set(targets) == set(drills.incident_targets())
    assert targets["cert_in_reported"] == {
        "step": "cert_in_reported",
        "from_clock": "t0",
        "target_minutes": 360,
        "due_at": targets["cert_in_reported"]["due_at"],
        "achieved_minutes": 300.0,
        "met": True,
    }
    assert targets["schools_notified"]["from_clock"] == "confirmed"
    assert targets["schools_notified"]["achieved_minutes"] == 310.0  # C = T0 + 50 min
    assert targets["confirmed"]["achieved_minutes"] == 50.0
    assert r["targets_met"] == r["targets_total"] == len(drills.incident_targets())
    assert r["cert_in_contact_designated"] is True
    assert r["passed"] is True

    recorded = [e for e in _events(iid) if e["action"] == "incident.drill_step_recorded"]
    assert [e["summary"]["step"] for e in recorded] == [
        "poc_contacted",
        "cert_in_decision",
        "postmortem_done",
    ]

    # Without a designated CERT-In point of contact the drill does not pass.
    _end_contact(lead)
    assert api.call("GET", f"/incidents/{iid}/drill-report", lead).json()["passed"] is False


def test_FR_PLT_096_a_late_cert_in_report_misses_its_target(
    api: Api, make_operator: MakeOperator, clock: Clock
) -> None:
    lead = make_operator("platform_owner")
    t0 = clock.at
    iid = _open(api, lead, t0)
    clock.set(t0 + 7 * H)
    assert _patch(api, lead, iid, {"cert_in_reported_at": (t0 + 7 * H).isoformat()}).is_success
    targets = {
        x["step"]: x
        for x in api.call("GET", f"/incidents/{iid}/drill-report", lead).json()["targets"]
    }
    assert targets["cert_in_reported"]["achieved_minutes"] == 420.0
    assert targets["cert_in_reported"]["met"] is False
    assert targets["confirmed"]["met"] is None  # never reached
    assert targets["schools_notified"]["due_at"] is None  # its clock (C) never started


def test_FR_PLT_095_manual_steps_are_checked(
    api: Api, make_operator: MakeOperator, clock: Clock
) -> None:
    lead = make_operator("platform_owner")
    t0 = clock.at
    iid = _open(api, lead, t0)
    real = _open(api, lead, t0, drill=False)
    path = f"/incidents/{iid}/drill-steps"

    def post(body: dict[str, Any], incident: str = iid, op: Operator = lead) -> Any:
        return api.call("POST", f"/incidents/{incident}/drill-steps", op, json=body)

    at = (t0 + 5 * M).isoformat()
    clock.set(t0 + 10 * M)
    unknown = post({"step": "made_up_step", "at": at})
    assert unknown.status_code == 422
    auto = post({"step": "confirmed", "at": at})  # an auto step cannot be typed in
    assert auto.status_code == 422
    early = post({"step": "poc_contacted", "at": (t0 - M).isoformat()})
    assert early.status_code == 422
    future = post({"step": "poc_contacted", "at": (t0 + 2 * H).isoformat()})
    assert future.status_code == 422
    assert post({"step": "poc_contacted", "at": at}).status_code == 200
    again = post({"step": "poc_contacted", "at": at})
    assert again.status_code == 409
    assert again.json()["code"] == "drill_step_recorded"
    not_drill = post({"step": "poc_contacted", "at": at}, real)
    assert not_drill.status_code == 409
    assert not_drill.json()["code"] == "not_a_drill"
    assert api.call("GET", f"/incidents/{real}/drill-report", lead).status_code == 409
    missing = api.call("GET", f"/incidents/{uuid.uuid4()}/drill-report", lead)
    assert missing.status_code == 404
    assert api.call("POST", path, make_operator("support_agent"), json={}).status_code == 403
    viewer = make_operator("platform_viewer")
    assert api.call("GET", f"/incidents/{iid}/drill-report", viewer).status_code == 200
    stale = api.call("POST", path, lead, json={"step": "evidence_preserved", "at": at}, fresh=False)
    assert stale.status_code == 428


# --- CERT-In point of contact -----------------------------------------------------------------


def test_FR_PLT_097_098_cert_in_contact_is_name_and_role_only_owner_designated(
    api: Api, make_operator: MakeOperator
) -> None:
    owner_op, engineer = make_operator("platform_owner"), make_operator("platform_engineer")
    viewer, billing = make_operator("platform_viewer"), make_operator("billing_admin")
    _end_contact(owner_op)
    assert api.call("GET", "/settings/cert-in-contact", viewer).json()["current"] is None

    for name, role in (("Lead 9876543210", "CISO"), ("lead@example.test", "CISO"), ("Ok", "R2")):
        assert _designate(api, owner_op, name, role).status_code == 422, (name, role)
    assert _designate(api, engineer).status_code == 403
    assert _designate(api, owner_op, "Synthetic  Lead").status_code == 200
    assert api.call("GET", "/settings/cert-in-contact", billing).status_code == 403
    got = api.call("GET", "/settings/cert-in-contact", viewer).json()["current"]
    assert got["name"] == "Synthetic Lead"  # whitespace normalised
    assert got["role_title"] == "CISO"
    first_id = got["id"]

    # The same designation again changes nothing; a new one ends the previous one.
    assert _designate(api, owner_op).json()["current"]["id"] == first_id
    replaced = _designate(api, owner_op, "Synthetic Deputy", "Security engineer").json()
    assert replaced["current"]["id"] != first_id
    with platform_session() as s:
        current: int = s.execute(
            text("SELECT count(*) FROM platform.cert_in_contacts WHERE ended_at IS NULL")
        ).scalar_one()
        ended_by: uuid.UUID = s.execute(
            text("SELECT ended_by FROM platform.cert_in_contacts WHERE id = :i"), {"i": first_id}
        ).scalar_one()
    assert current == 1
    assert ended_by == owner_op.id
    events = _events(replaced["current"]["id"])
    assert [e["action"] for e in events] == ["incident.cert_in_contact_designated"]
    assert events[0]["summary"] == {"replaced": True}
    assert "Synthetic" not in str(_events(first_id))
    stale = api.call(
        "PUT",
        "/settings/cert-in-contact",
        owner_op,
        json={"name": "Synthetic Lead", "role_title": "CISO"},
        fresh=False,
    )
    assert stale.status_code == 428


def test_FR_QA5_167_cert_in_contact_designation_carries_if_match(
    api: Api, make_operator: MakeOperator
) -> None:
    """Two owners with the dialog open: the second, read before the first saved, gets 412."""
    owner_op, other = make_operator("platform_owner"), make_operator("platform_owner")
    _end_contact(owner_op)
    path = "/settings/cert-in-contact"
    read = api.call("GET", path, owner_op)
    version = read.json()["version"]
    assert read.headers["ETag"] == f'"{version}"'
    body = {"name": "Synthetic Lead", "role_title": "CISO"}
    missing = api.call("PUT", path, owner_op, json=body)
    assert missing.status_code == 400
    assert missing.json()["code"] == "if_match_required"
    first = api.call("PUT", path, other, json=body, headers={"If-Match": f'"{version}"'})
    assert first.status_code == 200, first.text
    assert first.json()["version"] == version + 1
    assert first.headers["ETag"] == f'"{version + 1}"'
    late = {"name": "Synthetic Deputy", "role_title": "Security engineer"}
    stale = api.call("PUT", path, owner_op, json=late, headers={"If-Match": f'"{version}"'})
    assert stale.status_code == 412
    assert api.call("GET", path, owner_op).json()["current"]["name"] == "Synthetic Lead"


def test_FR_PLT_097_db_refuses_numbers_in_the_contact(make_operator: MakeOperator) -> None:
    op = make_operator("platform_owner")
    with pytest.raises(DBAPIError), platform_session() as s:
        s.execute(
            text(
                "INSERT INTO platform.cert_in_contacts (id, name, role_title, designated_by, "
                "designated_at) VALUES (:i, 'Call 98765', 'CISO', :o, now())"
            ),
            {"i": uuid.uuid4(), "o": op.id},
        )


# --- restore drills ---------------------------------------------------------------------------


def _restore_body(**overrides: Any) -> dict[str, Any]:
    start = (dt.datetime.now(dt.UTC) - 5 * H).replace(microsecond=0)
    body: dict[str, Any] = {
        "environment": "dedicated",
        "host_label": "ded-synthetic-01",
        "backup_point_at": (start - 10 * M).isoformat(),
        "failure_at": (start - 5 * M).isoformat(),
        "restore_started_at": start.isoformat(),
        "restore_finished_at": (start + 3 * H).isoformat(),
        "checks": dict.fromkeys(drills.restore_checks(), "pass") | {"app_health": "skipped"},
        "result": "passed",
    }
    return body | overrides


def test_FR_PLT_100_102_restore_drill_computes_rpo_and_rto_against_targets(
    api: Api, make_operator: MakeOperator
) -> None:
    engineer = make_operator("platform_engineer")
    res = api.call("POST", "/restore-drills", engineer, json=_restore_body())
    assert res.status_code == 201, res.text
    out = res.json()
    assert out["rpo_minutes"] == 5.0
    assert out["rto_minutes"] == 185.0
    assert (out["rpo_target_minutes"], out["rto_target_minutes"]) == (15, 480)
    assert out["rpo_met"] is True
    assert out["rto_met"] is True
    assert res.headers["Location"] == f"/api/v1/platform/restore-drills/{out['id']}"

    slow = _restore_body(environment="staging", host_label=None, failure_at=None)
    slow["backup_point_at"] = (
        dt.datetime.fromisoformat(slow["restore_started_at"]) - H
    ).isoformat()
    got = api.call("POST", "/restore-drills", engineer, json=slow).json()
    assert got["failure_at"] == got["restore_started_at"]  # defaults to the restore start
    assert (got["rpo_target_minutes"], got["rto_target_minutes"]) == (15, 240)
    assert got["rpo_minutes"] == 60.0
    assert got["rpo_met"] is False
    assert got["rto_met"] is True

    events = _events(out["id"])
    assert [e["action"] for e in events] == ["restore_drill.recorded"]
    assert events[0]["summary"]["rto_minutes"] == 185.0
    assert "ded-synthetic" not in str(events[0]["summary"])

    viewer = make_operator("platform_viewer")
    listed = api.call("GET", "/restore-drills", viewer)
    assert listed.status_code == 200
    assert out["id"] in {d["id"] for d in listed.json()["data"]}
    assert api.call("GET", f"/restore-drills/{out['id']}", viewer).json() == out
    assert api.call("GET", f"/restore-drills/{uuid.uuid4()}", viewer).status_code == 404


@pytest.mark.parametrize(
    "overrides",
    [
        {"host_label": None},  # dedicated needs a label
        {"host_label": "Not A Label"},
        {"checks": {"row_counts": "pass"}},  # every check of the checklist
        {"checks": dict.fromkeys(drills.restore_checks(), "pass") | {"extra": "pass"}},
        {"checks": dict.fromkeys(drills.restore_checks(), "pass") | {"row_counts": "fail"}},
        {"restore_finished_at": "2020-01-01T00:00:00+00:00"},  # before the start
        {"environment": "prod"},
        {"note": "free text"},
    ],
)
def test_FR_PLT_101_restore_drill_input_rules(
    api: Api, make_operator: MakeOperator, overrides: dict[str, Any]
) -> None:
    res = api.call(
        "POST", "/restore-drills", make_operator("platform_owner"), json=_restore_body(**overrides)
    )
    assert res.status_code == 422, res.text


def test_FR_PLT_101_a_failed_check_is_recorded_as_a_failed_drill(
    api: Api, make_operator: MakeOperator
) -> None:
    checks = dict.fromkeys(drills.restore_checks(), "pass") | {"audit_chains": "fail"}
    res = api.call(
        "POST",
        "/restore-drills",
        make_operator("platform_owner"),
        json=_restore_body(checks=checks, result="failed"),
    )
    assert res.status_code == 201
    assert _events(res.json()["id"])[0]["summary"]["checks_failed"] == ["audit_chains"]


def test_FR_PLT_105_restore_drill_permissions_and_step_up(
    api: Api, make_operator: MakeOperator
) -> None:
    for role in ("support_agent", "billing_admin", "platform_viewer"):
        res = api.call("POST", "/restore-drills", make_operator(role), json=_restore_body())
        assert res.status_code == 403, role
    for role in ("support_agent", "billing_admin"):
        assert api.call("GET", "/restore-drills", make_operator(role)).status_code == 403
    stale = api.call(
        "POST",
        "/restore-drills",
        make_operator("platform_engineer"),
        json=_restore_body(),
        fresh=False,
    )
    assert stale.status_code == 428
    no_key = api.call(
        "POST",
        "/restore-drills",
        make_operator("platform_engineer"),
        json=_restore_body(),
        idem=None,
    )
    assert no_key.status_code == 400


def test_FR_PLT_103_restore_drills_are_append_only(make_operator: MakeOperator) -> None:
    with pytest.raises(DBAPIError), platform_session() as s:
        s.execute(text("UPDATE platform.restore_drills SET result = 'passed'"))
    with pytest.raises(DBAPIError), platform_session() as s:
        s.execute(text("DELETE FROM platform.restore_drills"))
