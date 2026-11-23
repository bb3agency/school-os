"""Journey: the privacy lifecycle (the DPDP pack) end to end over HTTP (wave Q4-4; lead decisions
D103; ADR-0048..0050, ADR-0059).

One synthetic school of its own (``tests/exports/objects.build_school``: one member per role).
Each step calls the real endpoints as the role that does it on screen, in the order of the
journey, and the worker steps run their task bodies here (the access-report PDF, the breach
notice pull from the control plane, the school's full data export):

 1. the DPDP readiness checklist (FR-DPDP-053..057): privacy contact, notices, marks; then the
    notice given at admission for a student added after the notice (FR-DPDP-058..060)
 2. a consent for an optional purpose with the parent check of DPDP Rule 10 (FR-DPDP-021,
    FR-DPDP-068), the checklist's consent items, then the parent's withdrawal logged as a
    request and recorded on the consent register (FR-DPDP-024)
 3. the parent's access request: logged and verified by the office, the report built by the
    worker from every contributor (holistic progress card, consents, the admission notice,
    the guardians), released by a second person with a fresh sign-in, downloaded
    (FR-DPDP-008..010, NFR-PRV-007); every module that holds a child's or a guardian's data
    appears in the report (all tenant tables populated: ``tests/tenancy/purge_support.py``)
 4. a grievance closed with a response (FR-DPDP-016); the checklist's test request is done
 5. a lawful erasure request: the plan (erasable, refused official records with reasons)
 6. a legal hold placed and approved by two holders with a fresh sign-in (a stale one is
    refused) blocks the erasure; lifted by two holders, the erasure runs (FR-DPDP-039..048)
 7. the breach register (FR-DPDP-033) and the pull of a confirmed SchoolOS incident from the
    control plane by the beat sweep (FR-DPDP-032), notifying the owner
 8. the school's full data export carries the privacy registers (FR-ADM-001, FR-ADM-003)

Offboarding (the two-person request, the purge, the keys, the certificate, the audit kept) runs
through the control plane in ``tests/platform/test_journey_privacy_offboarding.py``.

Synthetic data only (invariant 11): "Synthetica …" names.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import json
import sys
import uuid
from pathlib import Path
from types import ModuleType
from typing import Any, Final, Literal
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import Engine, text

from app.core.db import platform_session, tenant_session
from app.core.subjects import Subject
from app.privacy import config as privacy_cfg
from app.privacy import service as privacy

pytestmark = pytest.mark.db

TESTS = Path(__file__).resolve().parents[1]
IST = ZoneInfo("Asia/Kolkata")
REQ = "/api/v1/privacy/requests"
HOLDS = "/api/v1/privacy/holds"


def _load(name: str, path: Path) -> ModuleType:
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


EX = _load("sos_test_exports_objects", TESTS / "exports" / "objects.py")
P = _load("sos_test_privacy_support", TESTS / "privacy" / "support.py")
CP = _load("sos_test_consent_support", TESTS / "privacy" / "consent_support.py")
AD = _load("sos_test_admin_support", TESTS / "admin" / "support.py")
H = _load("sos_test_hpc_support", TESTS / "hpc" / "support.py")
PS = _load("sos_test_purge_support", TESTS / "tenancy" / "purge_support.py")
W = EX.W


def _today() -> dt.date:
    return dt.datetime.now(IST).date()


def _items(api: Any, who: Any) -> dict[str, dict[str, Any]]:
    res = api.call(who, "GET", "/api/v1/privacy/readiness")
    assert res.status_code == 200, res.text
    return {i["key"]: i for i in res.json()["items"]}


def _if(item: dict[str, Any]) -> dict[str, str]:
    return {"If-Match": f'W/"{item["version"]}"'}


def _events(admin: Engine, tenant_id: uuid.UUID, action: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = W.audit_events(admin, tenant_id, action)
    return out


@pytest.fixture(scope="module")
def school(world: Any, admin_engine: Engine) -> Any:
    EX.install()
    return EX.build_school(admin_engine)


@pytest.fixture(autouse=True)
def _installed() -> None:
    EX.install()
    CP.SW.configure_keyring()


def test_journey_privacy_lifecycle(  # noqa: PLR0915 - one journey, step by step
    school: Any, api: Any, admin_engine: Engine
) -> None:
    owner = school.people["owner"]
    principal = school.people["principal"]
    office = school.people["office_admin"]
    today = _today()

    # 1. The checklist starts to do; the privacy contact, the parents' notice and the marks.
    items = _items(api, principal)
    assert items["privacy_contact"]["status"] == "todo"
    assert items["notices"]["status"] == "todo"
    version = W.tenant_version(admin_engine, school.tenant_id)
    res = api.call(
        owner,
        "PATCH",
        "/api/v1/tenant",
        json={
            "privacy_contact": {
                "name": "The Principal",
                "phone": "+919000000001",
                "email": "office@synthetic.example",
            }
        },
        headers={"If-Match": f'W/"{version}"'},
    )
    assert res.status_code == 200, res.text
    templates = api.call(owner, "GET", "/api/v1/privacy/templates").json()
    for key, audience in (("notice_parents", "parents"), ("notice_staff", "staff")):
        tpl = next(t for t in templates if t["key"] == key)
        res = api.call(
            office,
            "POST",
            "/api/v1/privacy/notices",
            json={
                "template_key": key,
                "template_version": tpl["template_version"],
                "audience": audience,
                "issued_on": (today - dt.timedelta(days=3)).isoformat(),
                "channel": "paper",
            },
        )
        assert res.status_code == 201, res.text
    for item in ("dpa_signed", "dpia_done", "breach_contact", "retention_reviewed"):
        res = api.call(
            office,
            "POST",
            "/api/v1/privacy/readiness/marks",
            json={"item": item, "done_on": today.isoformat()},
        )
        assert res.status_code == 201, res.text
    items = _items(api, principal)
    for key in ("privacy_contact", "notices", "dpa_signed", "dpia_done", "breach_contact"):
        assert items[key]["status"] == "done", (key, items[key])

    # A student added after the notice needs the notice given at admission (FR-DPDP-058).
    sid = CP.student(school, name="Synthetica Lifecycle Child")
    gid = P.guardian(school, sid, name="Synthetica Lifecycle Mother")
    pending = api.call(office, "GET", "/api/v1/privacy/admission-notices/pending").json()
    assert str(sid) in [r["student_id"] for r in pending["items"]]
    res = api.call(
        office,
        "POST",
        "/api/v1/privacy/admission-notices",
        json={"student_ids": [str(sid)], "given_on": today.isoformat(), "channel": "paper"},
    )
    assert res.status_code == 201, res.text
    pending = api.call(office, "GET", "/api/v1/privacy/admission-notices/pending").json()
    assert str(sid) not in [r["student_id"] for r in pending["items"]]

    # 2. A consent for an optional purpose, with how the parent was checked (Rule 10).
    pid = CP.shared_purpose(api, school, admin_engine)
    doc = CP.signed_form(admin_engine, school, office)
    res = CP.record(api, office, sid, CP.given(pid, doc))
    assert res.status_code == 201, res.text
    items = _items(api, principal)
    assert items["consent_forms"]["status"] == "done", items["consent_forms"]
    assert items["parent_checks"]["status"] == "done", items["parent_checks"]
    view = api.call(principal, "GET", f"/api/v1/students/{sid}/consent-view").json()
    (state,) = [p for p in view["purposes"] if p["purpose_id"] == str(pid)]
    assert (state["state"], state["answer"]) == ("given", "given")

    # The parent withdraws it: logged as a request, recorded on the register by the principal.
    wd = P.logged(api, office, P.body("consent_withdrawal", student_id=sid))
    res = api.call(
        principal,
        "POST",
        f"{REQ}/{wd['id']}/consent-withdrawal",
        json={"purpose_id": str(pid), "relationship": "mother", "decided_on": today.isoformat()},
    )
    assert res.status_code == 200, res.text
    assert "consent_withdrawn" in [e["event"] for e in res.json()["events"]]
    view = api.call(principal, "GET", f"/api/v1/students/{sid}/consent-view").json()
    (state,) = [p for p in view["purposes"] if p["purpose_id"] == str(pid)]
    assert (state["state"], state["answer"]) == ("not_given", "withdrawn")
    closed = api.call(
        principal,
        "POST",
        f"{REQ}/{wd['id']}/close",
        json={"response_text": "Your consent for photos is withdrawn from today."},
    )
    assert closed.status_code == 200, closed.text

    # 3. The parent's access request. The child has a holistic progress card (HPC; no peer is
    # ever named) besides the consent register, the admission notice and the guardian.
    # The school later switches HPC off: what it holds still answers the report.
    with H.switched_on(admin_engine, school.tenant_id):
        H.set_format(school)
        H.batch(school, "section_9a", sid, approved=True)
    req = P.logged(api, office, P.body("access", student_id=sid))
    assert req["status"] == "received"
    built = api.call(office, "POST", f"{REQ}/{req['id']}/report")
    assert built.status_code == 202, built.text
    assert built.json()["status"] == "in_progress"
    export_id = built.json()["report"]["export_id"]
    pages_before = len(EX.FAKE.pages)
    assert P.run_report(school, export_id) == "ready"
    page = EX.FAKE.pages[pages_before]
    for title in (
        "Holistic progress cards",
        "Privacy notice given at admission",
        "Privacy requests and complaints",
    ):
        assert title in page, title
    assert "Synthetica Lifecycle Mother" in page  # the guardians on record
    got = api.call(office, "GET", f"{REQ}/{req['id']}").json()
    assert got["report"]["status"] == "ready"
    # The office logged it, so the office cannot release it; the principal can, freshly signed in.
    own = api.call(office, "POST", f"{REQ}/{req['id']}/report/release")
    assert own.status_code == 403, own.text
    stale = api.call(principal, "POST", f"{REQ}/{req['id']}/report/release", auth_age_s=3600)
    assert stale.status_code in (401, 428), stale.text
    released = api.call(principal, "POST", f"{REQ}/{req['id']}/report/release")
    assert released.status_code == 200, released.text
    assert released.json()["report_released_at"] is not None
    url = api.call(office, "GET", f"{REQ}/{req['id']}/report/download-url")
    assert url.status_code == 200, url.text
    actions = {e["action"] for e in W.audit_events(admin_engine, school.tenant_id)}
    assert {"privacy.report.requested", "privacy.report.released"} <= actions

    # 4. A grievance about the same child, closed only with a response.
    grievance = P.logged(api, office, P.body("grievance", student_id=sid))
    path = f"{REQ}/{grievance['id']}/close"
    assert api.call(principal, "POST", path, json={}).status_code == 422
    res = api.call(principal, "POST", path, json={"response_text": "We corrected the register."})
    assert res.status_code == 200, res.text
    assert res.json()["status"] == "closed"
    assert _items(api, principal)["test_request"]["status"] == "done"

    # 5. A lawful erasure request: the plan says what is erased and what is kept and why.
    erasure = P.logged(api, office, P.body("erasure", student_id=sid))
    plan = api.call(office, "GET", f"{REQ}/{erasure['id']}/erasure-plan")
    assert plan.status_code == 200, plan.text
    rows = {r["class_key"]: r for r in plan.json()["rows"]}
    assert rows["student_identity"]["outcome"] == "refused_official_record"
    assert rows["student_identity"]["reason"]
    assert rows["behaviour_notes"]["outcome"] == "erasable"

    # 6. A legal hold: placed by the principal, approved by the owner (fresh sign-in each).
    body = {
        "scope": "student",
        "student_id": str(sid),
        "reason_code": "police_inquiry",
        "reference": "FIR 12/2026 Synthetica station",
        "review_on": (today + dt.timedelta(days=90)).isoformat(),
    }
    stale = api.call(principal, "POST", HOLDS, json=body, auth_age_s=3600)
    assert stale.status_code == 428, stale.text
    placed = api.call(principal, "POST", HOLDS, json=body)
    assert placed.status_code == 201, placed.text
    pending_hold = placed.json()
    own = api.call(
        principal, "POST", f"{HOLDS}/{pending_hold['id']}:approve", headers=_if(pending_hold)
    )
    assert own.status_code == 403
    approved = api.call(
        owner, "POST", f"{HOLDS}/{pending_hold['id']}:approve", headers=_if(pending_hold)
    )
    assert approved.status_code == 200, approved.text
    hold = approved.json()
    assert hold["effective"] is True
    plan = api.call(office, "GET", f"{REQ}/{erasure['id']}/erasure-plan").json()
    rows = {r["class_key"]: r for r in plan["rows"]}
    assert rows["behaviour_notes"]["outcome"] == "legal_hold"
    assert "FIR" not in str(plan)
    blocked = api.call(
        principal,
        "POST",
        f"{REQ}/{erasure['id']}/erasure",
        json={"class_keys": ["behaviour_notes"]},
    )
    assert blocked.status_code == 409
    assert blocked.json()["code"] == "class_not_erasable"
    # The access report says "held" without the reason (FR-DPDP-046).
    with tenant_session(school.tenant_id) as db:
        held = [
            s
            for s in privacy.subject_report(db, Subject("student", sid))
            if s.class_key == "legal_holds"
        ]
    assert held
    assert "FIR" not in str(held)
    # Lifted by two holders: the owner asks, the principal approves.
    asked = api.call(owner, "POST", f"{HOLDS}/{hold['id']}:request-lift", headers=_if(hold))
    assert asked.status_code == 200, asked.text
    lifted = api.call(
        principal, "POST", f"{HOLDS}/{hold['id']}:approve-lift", headers=_if(asked.json())
    )
    assert lifted.status_code == 200, lifted.text
    assert lifted.json()["effective"] is False
    erased = api.call(
        principal,
        "POST",
        f"{REQ}/{erasure['id']}/erasure",
        json={"class_keys": ["behaviour_notes", "early_warning"]},
    )
    assert erased.status_code == 200, erased.text
    assert {r["class_key"] for r in erased.json()["erased"]} == {"behaviour_notes", "early_warning"}
    for action in ("privacy.hold.placed", "privacy.hold.lifted", "privacy.erasure.executed"):
        assert _events(admin_engine, school.tenant_id, action), action

    # 7. The breach register: one the school records itself, then a SchoolOS incident pulled
    # from the control plane by the beat sweep (FR-DPDP-032).
    breach = CP.create_breach(api, owner)
    put = api.call(
        owner,
        "PUT",
        f"/api/v1/privacy/breaches/{breach['id']}/affected",
        json={"student_ids": [str(sid)], "guardian_ids": [str(gid)]},
        headers={"If-Match": f'W/"{breach["version"]}"'},
    )
    assert put.status_code == 200, put.text
    incident = _confirmed_incident(school.tenant_id)
    from celery import current_app

    import app.privacy.breach_tasks  # noqa: F401  (registers the sweep)

    current_app.tasks["privacy.breach_sweep"].apply(retries=0)
    listed = api.call(owner, "GET", "/api/v1/privacy/breaches")
    assert listed.status_code == 200, listed.text
    pulled = [b for b in listed.json() if b["platform_incident_id"] == str(incident)]
    assert len(pulled) == 1, listed.json()
    assert pulled[0]["origin"] != "school"
    current_app.tasks["privacy.breach_sweep"].apply(retries=0)  # a second pull adds nothing
    again = api.call(owner, "GET", "/api/v1/privacy/breaches").json()
    assert len(again) == len(listed.json())
    with platform_session() as s:
        notified: Any = s.execute(
            text(
                "SELECT pulled_at FROM platform.incident_schools "
                "WHERE incident_id = :i AND tenant_id = :t"
            ),
            {"i": incident, "t": school.tenant_id},
        ).scalar_one()
    assert notified is not None
    with admin_engine.connect() as c:
        told: int = c.execute(
            text(
                "SELECT count(*) FROM ops.notifications WHERE tenant_id = :t "
                "AND template_key = 'privacy.breach.notice_received'"
            ),
            {"t": school.tenant_id},
        ).scalar_one()
    assert told >= 1

    # 8. The school's full data export carries the privacy registers (FR-ADM-001, FR-ADM-003).
    AD.settle(admin_engine, school)
    res = api.call(owner, "POST", "/api/v1/admin/tenant-export", json={})
    assert res.status_code == 202, res.text
    assert AD.run(school, uuid.UUID(res.json()["id"])) == "ready"
    names = set(AD.archive(school, uuid.UUID(res.json()["id"])).namelist())
    for table in ("privacy_requests", "consents", "legal_holds", "breach_records"):
        assert any(table in n for n in names), (table, sorted(names))


def _confirmed_incident(tenant_id: uuid.UUID) -> uuid.UUID:
    """A P1 incident affecting the school, confirmed by two synthetic operators (written as
    sos_platform, as the control plane writes it)."""
    ops = [uuid.uuid4(), uuid.uuid4()]
    incident = uuid.uuid4()
    with platform_session() as s:
        for oid in ops:
            s.execute(
                text(
                    "INSERT INTO platform.operators (id, idp_subject, email, display_name, status, "
                    "mfa_enrolled) VALUES (:i, :s, :e, 'Synthetic Operator', 'active', true)"
                ),
                {"i": oid, "s": f"op-{oid}", "e": f"op-{oid.hex[:10]}@example.test"},
            )
        s.execute(
            text(
                "INSERT INTO platform.incidents (id, opened_at, severity, summary, "
                "cert_in_required, lead_operator_id, created_by, confirmed_by, "
                "first_confirmed_at, second_confirmed_by, confirmed_at) VALUES (:i, "
                "now() - interval '3 hours', 'P1', 'Synthetic incident', true, :a, :a, :a, "
                "now(), :b, now())"
            ),
            {"i": incident, "a": ops[0], "b": ops[1]},
        )
        s.execute(
            text(
                "INSERT INTO platform.incident_schools (id, incident_id, tenant_id, categories, "
                "approx_people, window_from, window_to) VALUES (:i, :n, :t, "
                "ARRAY['contact'], 12, now() - interval '2 days', now())"
            ),
            {"i": uuid.uuid4(), "n": incident, "t": tenant_id},
        )
    return incident


def _repair_populated(admin: Engine, tid: uuid.UUID) -> None:
    """``populate_school`` writes placeholder bytes and JSON where the app writes ciphertext and
    a card: give the behaviour notes real ciphertext and the HPC cards real content, as the
    services write them."""
    from app.insights import crypto as insights_crypto

    with admin.connect() as c:
        notes: list[uuid.UUID] = list(
            c.execute(
                text("SELECT id FROM sis.behaviour_notes WHERE tenant_id = :t"), {"t": tid}
            ).scalars()
        )
    with tenant_session(tid) as db:
        blobs = {n: insights_crypto.encrypt_note(db, "Synthetic note", n) for n in notes}
    with admin.begin() as c:
        for note_id, (blob, version) in blobs.items():
            c.execute(
                text(
                    "UPDATE sis.behaviour_notes SET body_ciphertext = :b, key_version = :v "
                    "WHERE id = :i"
                ),
                {"b": blob, "v": version, "i": note_id},
            )
        c.execute(
            text("UPDATE sis.hpc_cards SET content = CAST(:c AS jsonb) WHERE tenant_id = :t"),
            {"c": json.dumps(H.content()), "t": tid},
        )


# Record classes the populated rows do not tie to the populated student or guardian (an import
# row of the second student, a register photo before matching, an unmatched bank line, a
# provider event, early-warning flags written with placeholder notes, no legal hold placed, an
# inbound reply from a number that is not the guardian's).
NOT_TIED: Final = frozenset(
    {
        "imports",
        "register_photos",
        "bank_statements",
        "provider_inboxes",
        "early_warning",
        "legal_holds",
        "message_inbound",
    }
)


def test_journey_privacy_access_report_covers_every_module(
    world: Any, admin_engine: Engine
) -> None:
    """Every module that holds a child's or a guardian's data answers the access report
    (FR-DPDP-008, NFR-PRV-007): a school with a row in every tenant table
    (``purge_support.populate_school``), each registered contributor asked about its student and
    its guardian. Every record class a contributor owns for that kind of subject comes back,
    from admissions, fees, attendance and marks, report cards, the HPC, PTM, join slips and
    certificates to the consents and breaches."""
    tid = W.provision_school()  # a real key, so the repairs below can encrypt
    populated = PS.populate_school(admin_engine, tid, existing=True)
    _repair_populated(admin_engine, tid)
    with admin_engine.connect() as c:
        guardian_id: uuid.UUID = c.execute(
            text("SELECT id FROM sis.guardians WHERE tenant_id = :t LIMIT 1"), {"t": tid}
        ).scalar_one()
    registry = privacy_cfg.subjects_registry().contributors
    seen: dict[str, set[str]] = {"student": set(), "guardian": set()}
    subjects: tuple[tuple[Literal["student", "guardian"], uuid.UUID], ...] = (
        ("student", populated.student_id),
        ("guardian", guardian_id),
    )
    for kind, subject_id in subjects:
        for contributor in privacy.contributors():
            with tenant_session(tid) as db:
                for section in contributor.report(db, Subject(kind, subject_id)):
                    assert section.class_key in contributor.classes, contributor.module
                    seen[kind].add(section.class_key)
    expected = {
        cls
        for entry in registry.values()
        if {"student", "guardian"} & set(entry.subjects)
        for cls in entry.classes
    }
    assert expected - seen["student"] - seen["guardian"] - NOT_TIED == set()
    # The child's own records, from the modules the earlier journeys fill (Q4-1, Q4-2).
    for key in (
        "admission_enquiries",
        "financial_records",
        "attendance_and_marks",
        "report_cards",
        "hpc_records",
        "ptm_records",
        "certificates",
        "consents",
        "breach_records",
        "privacy_admission_notices",
    ):
        assert key in seen["student"], key
    # The parent's own: guardian details, WhatsApp opt-ins and the printed join slips.
    for key in ("guardians", "message_optins", "message_join_codes"):
        assert key in seen["guardian"], key
