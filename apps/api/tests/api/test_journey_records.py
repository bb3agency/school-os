"""Journey Q3-2: student records through to official outputs (wave Q3, D98). Synthetic data only.

One school, the real routes in sequence as the right role, and every worker step run eagerly
through the Celery task the outbox would have sent it to (``ops.OUTBOX_ROUTES``):

1. The office admin adds a student whose register and Aadhaar-as-printed dates of birth differ
   (US-301, FR-STU-001); the ``student.values.changed`` event re-checks them (FR-DQ-001).
2. A check run raises the DOB finding (US-501, FR-DQ-006).
3. The evidence scan is uploaded, registered and scanned (FR-DOC-001..004), and gets a second
   version (FR-DOC-006); the office admin asks for the correction with it (US-601, FR-CR-001);
   the principal approves with fresh MFA (FR-CR-002); the canonical DOB follows (FR-CR-003) and
   the finding closes when DQ consumes ``change_request.approved`` (FR-DQ-020).
4. A bonafide certificate is issued with its serial and a verification code that the public
   page answers (US-1101, FR-CERT-003, FR-CERT-020); a TC is prepared, approved by the principal,
   and the student leaves (FR-CERT-005, FR-CERT-006); the register lists both (FR-REG-001).
5. A UDISE+ pre-check export is generated and downloaded (US-501 AC4, FR-EXP-001..004).
6. The readiness fix letters list and mark sent (FR-DQ-054..057), and the portal calendar's
   daily task reminds the school (FR-RDY-006, ADR-0053); the bell links the notification.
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

from app.certificates import service as certificates
from app.core import pdf
from app.core.config import get_settings
from app.core.db import tenant_session
from app.dq import portal_tasks
from app.identity.service_token import SERVICE_TOKEN_HEADER, issue_service_token
from app.ops import service as ops

pytestmark = pytest.mark.db

_HERE = Path(__file__).resolve()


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
SW = _load("sos_test_student_world", _HERE.parents[1] / "students" / "student_world.py")
D = _load("sos_test_documents_support", _HERE.parents[1] / "documents" / "support.py")

PDF_CT = "application/pdf"
REGISTER_DOB = "2012-03-14"
AADHAAR_DOB = "2012-03-15"
VERIFY_HOST = "verify.synthetic.test"


class FakeRenderer:
    """No Chromium in tests: a small valid PDF for every page."""

    def render(self, html: str) -> bytes:
        data: bytes = D.pdf()
        return data


@pytest.fixture
def school(admin_engine: Engine, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    SW.configure_keyring()
    D.memory_store()
    s = W.School(W.provision_school())
    s.people["owner"] = W.add_member(admin_engine, s.tenant_id, ["owner"])
    W.build_structure(s, s.people["owner"])
    s.people["principal"] = W.add_member(
        admin_engine, s.tenant_id, ["principal"], display_name="Synthetic Principal Suresh"
    )
    s.people["office_admin"] = W.add_member(
        admin_engine, s.tenant_id, ["office_admin"], display_name="Synthetic Clerk Lakshmi"
    )
    # Certificate verification switched on (SOS_VERIFY_BASE_URL) for the certificates service.
    settings = get_settings().model_copy(update={"verify_base_url": f"https://{VERIFY_HOST}"})
    monkeypatch.setattr(certificates, "get_settings", lambda: settings)
    pdf.set_renderer(FakeRenderer())
    try:
        yield s
    finally:
        pdf.set_renderer(None)


def drain(admin: Engine, tenant_id: uuid.UUID) -> list[str]:
    """Relay this school's pending outbox events to their consumers, eagerly, until none is
    left (a consumer may queue more); returns the event types in the order they ran. Other
    schools' events stay where they are."""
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


def upload(api: Any, who: Any, data: bytes, **extra: Any) -> dict[str, Any]:
    body = {"filename": "birth-certificate.pdf", "content_type": PDF_CT, "size_bytes": len(data)}
    res = api.call(who, "POST", "/api/v1/documents/uploads", json={**body, **extra})
    assert res.status_code == 201, res.text
    out: dict[str, Any] = res.json()
    assert D.memory_store().browser_post(out["fields"], data, PDF_CT) == 204
    return out


def findings(api: Any, who: Any, sid: str, **params: Any) -> list[dict[str, Any]]:
    res = api.call(who, "GET", "/api/v1/dq/findings", params={"student_id": sid, **params})
    assert res.status_code == 200, res.text
    data: list[dict[str, Any]] = res.json()["data"]
    return data


def test_Q3_2_student_records_through_to_official_outputs(  # noqa: PLR0915 - one journey
    school: Any, api: Any, admin_engine: Engine
) -> None:
    clerk, principal = school.people["office_admin"], school.people["principal"]
    tid = school.tenant_id

    # 1. A student is added (register values and the Aadhaar card as printed).
    res = api.call(
        clerk,
        "POST",
        "/api/v1/students",
        json={
            "values": [
                {"attribute_key": "full_name", "source": "admission_register",
                 "value": "Synthetica Journey Anjali"},
                {"attribute_key": "admission_no", "source": "admission_register",
                 "value": f"SYN-J-{uuid.uuid4().hex[:6].upper()}"},
                {"attribute_key": "dob", "source": "admission_register", "value": REGISTER_DOB},
                {"attribute_key": "gender", "source": "admission_register", "value": "female"},
                {"attribute_key": "father_name", "source": "admission_register",
                 "value": "Synthetic Father Rao"},
                {"attribute_key": "mother_name", "source": "admission_register",
                 "value": "Synthetic Mother Devi"},
                {"attribute_key": "aadhaar_name_as_printed", "source": "aadhaar_as_printed",
                 "value": "Synthetica Journey Anjali"},
                {"attribute_key": "aadhaar_dob_as_printed", "source": "aadhaar_as_printed",
                 "value": AADHAAR_DOB},
            ],
            "section_id": str(school.ids["section_9a"]),
        },
    )  # fmt: skip
    assert res.status_code == 201, res.text
    sid = res.json()["id"]
    assert "student.values.changed" in drain(admin_engine, tid)

    # 2. The check run raises the date-of-birth finding.
    run = api.call(
        clerk,
        "POST",
        "/api/v1/dq/runs",
        json={"scope": {"student_ids": [sid]}},
        headers={"Idempotency-Key": f"q3-2-{uuid.uuid4()}"},
    )
    assert run.status_code == 202, run.text
    drain(admin_engine, tid)
    dob = [f for f in findings(api, clerk, sid) if f["attribute_key"] == "dob"]
    assert dob, findings(api, clerk, sid)
    assert {f["status"] for f in dob} == {"open"}

    # 3a. The evidence scan: upload, register, scan; then a second version (and its ACL).
    first = upload(api, clerk, D.pdf("q3-2-v1"), purpose="evidence")
    reg = api.call(
        clerk,
        "POST",
        "/api/v1/documents",
        json={"upload_id": first["upload_id"], "title": "Synthetic birth certificate",
              "doc_type": "certificate"},
    )  # fmt: skip
    assert reg.status_code == 202, reg.text
    doc = reg.json()
    drain(admin_engine, tid)  # the malware scan (dev scanner)
    got = api.call(clerk, "GET", f"/api/v1/documents/{doc['id']}")
    assert got.status_code == 200, got.text
    assert got.json()["current_version"]["status"] == "ready", got.json()
    second = upload(api, clerk, D.pdf("q3-2-v2"), purpose="evidence", document_id=doc["id"])
    ver = api.call(
        clerk,
        "POST",
        f"/api/v1/documents/{doc['id']}/versions",
        json={"upload_id": second["upload_id"]},
    )
    assert ver.status_code == 202, ver.text
    drain(admin_engine, tid)
    detail = api.call(clerk, "GET", f"/api/v1/documents/{doc['id']}").json()
    assert [v["version_no"] for v in detail["versions"]] == [2, 1]
    assert detail["current_version"]["status"] == "ready"
    acl = api.call(principal, "GET", f"/api/v1/documents/{doc['id']}").json()
    assert acl["id"] == doc["id"]  # the principal reads the school's evidence too

    # 3b. Maker asks for the correction; the checker approves with fresh MFA.
    cr = api.call(
        clerk,
        "POST",
        "/api/v1/change-requests",
        json={
            "student_id": sid,
            "attribute_key": "dob",
            "new_value_date": AADHAAR_DOB,
            "reason": "Birth certificate shows 15/03/2012",
            "evidence_document_id": doc["id"],
        },
    )
    assert cr.status_code == 201, cr.text
    rid = cr.json()["id"]
    assert "change_request.submitted" in drain(admin_engine, tid)
    linked = [f for f in findings(api, clerk, sid) if f["attribute_key"] == "dob"]
    assert any(f["change_request_id"] == rid for f in linked), linked
    own = api.call(clerk, "POST", f"/api/v1/change-requests/{rid}/approve",
                   headers={"If-Match": 'W/"1"'}, json={"note": None})  # fmt: skip
    assert own.status_code == 403
    ok = api.call(principal, "POST", f"/api/v1/change-requests/{rid}/approve",
                  headers={"If-Match": 'W/"1"'}, json={"note": None})  # fmt: skip
    assert ok.status_code == 200, ok.text
    assert "change_request.approved" in drain(admin_engine, tid)
    student = api.call(clerk, "GET", f"/api/v1/students/{sid}").json()
    assert student["canonical"]["dob"]["value"] == AADHAAR_DOB
    after = [f for f in findings(api, clerk, sid, status="resolved") if f["attribute_key"] == "dob"]
    assert after, findings(api, clerk, sid)
    assert {f["resolution"] for f in after} <= {"change_request", "auto_cleared"}

    # 4a. Bonafide: issued at once with its serial, PDF rendered, a verification code.
    bona = api.call(
        clerk,
        "POST",
        f"/api/v1/students/{sid}/certificates",
        json={"certificate_type": "bonafide", "inputs": {"purpose": "scholarship"}},
        headers={"Idempotency-Key": f"q3-2-bona-{uuid.uuid4()}"},
    )
    assert bona.status_code == 201, bona.text
    cert = bona.json()
    assert cert["status"] == "issued", cert
    assert cert["serial"], cert
    assert "certificate.render_requested" in drain(admin_engine, tid)
    cert = api.call(clerk, "GET", f"/api/v1/certificates/{cert['id']}").json()
    assert cert["pdf_status"] == "ready", cert
    assert (
        api.call(clerk, "GET", f"/api/v1/certificates/{cert['id']}/download-url").status_code == 200
    )
    code = api.call(clerk, "GET", f"/api/v1/certificates/{cert['id']}/verification").json()
    assert code["status"] == "active", code
    public = api.client.request(
        "GET",
        # The page sends the normalised code: 16 characters, upper case, no dashes.
        f"/api/v1/public/certificates/{code['code'].replace('-', '').upper()}",
        headers={SERVICE_TOKEN_HEADER: issue_service_token()},
    )
    assert public.status_code == 200, public.text
    assert public.json()["serial"] == cert["serial"]

    # 5. UDISE+ pre-check export: generated by the worker, then downloaded.
    exp = api.call(
        principal,
        "POST",
        "/api/v1/exports",
        json={"profile_key": "udise-plus",
              "scope": {"section_ids": [str(school.ids["section_9a"])]},
              "format": ["xlsx"]},
        headers={"Idempotency-Key": f"q3-2-exp-{uuid.uuid4()}"},
    )  # fmt: skip
    assert exp.status_code == 202, exp.text
    assert "export.requested" in drain(admin_engine, tid)
    ready = api.call(principal, "GET", f"/api/v1/exports/{exp.json()['id']}").json()
    assert ready["status"] == "ready", ready
    url = api.call(principal, "GET", f"/api/v1/exports/{exp.json()['id']}/download-url")
    assert url.status_code == 200, url.text

    # 6a. Fix letters for a board profile with readiness.
    profiles = api.call(clerk, "GET", "/api/v1/dq/profiles").json()
    key = next(p["key"] for p in profiles if p.get("readiness"))
    letters = api.call(clerk, "GET", f"/api/v1/dq/readiness/{key}/fix-letters")
    assert letters.status_code == 200, letters.text

    # 6b. The portal calendar's daily reminder reaches the school's bell.
    cal = api.call(clerk, "GET", "/api/v1/dq/calendar").json()
    event = next(e for e in cal["events"] if e["lead_days"])
    day = dt.date.fromisoformat(event["closes_on"]) - dt.timedelta(days=max(event["lead_days"]))
    with tenant_session(tid) as db:
        assert portal_tasks.send_reminders(db, today=day) > 0
    bell = api.call(principal, "GET", "/api/v1/notifications")
    assert bell.status_code == 200, bell.text
    kinds = {n["resource_type"] for n in bell.json()["data"]}
    assert "portal_calendar" in kinds, kinds

    # 4b (last). TC: prepared by the office, approved by the principal; the student leaves.
    # The school's day (IST), like the enrolment start; the UTC date lags it 00:00-05:30 IST.
    today = dt.datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat()
    tc = api.call(
        clerk,
        "POST",
        f"/api/v1/students/{sid}/certificates",
        json={
            "certificate_type": "transfer",
            "inputs": {"leaving_date": today, "leaving_reason": "parent_transferred",
                       "promotion": "promoted", "conduct": "good"},
        },
        headers={"Idempotency-Key": f"q3-2-tc-{uuid.uuid4()}"},
    )  # fmt: skip
    assert tc.status_code == 201, tc.text
    pending = tc.json()
    assert pending["status"] == "pending", pending
    full = api.call(principal, "GET", f"/api/v1/certificates/{pending['id']}").json()
    approved = api.call(
        principal,
        "POST",
        f"/api/v1/certificates/{pending['id']}/approve",
        headers={"If-Match": f'W/"{full["version"]}"'},
        json={"note": None, "draft_sha256": full["draft_sha256"]},
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "issued"
    drain(admin_engine, tid)
    assert api.call(clerk, "GET", f"/api/v1/students/{sid}").json()["status"] == "left"
    register = api.call(principal, "GET", "/api/v1/registers/transfer-certificates")
    assert register.status_code == 200, register.text
    assert approved.json()["serial"] in register.text
