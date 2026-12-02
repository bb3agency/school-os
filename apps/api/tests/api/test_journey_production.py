"""Journey P1-1: the whole life of one school with production settings (wave P1; lead decision D108;
NFR-PRD-003).

Every other journey runs with local stand-ins chosen by settings (the local key wrapper, an
in-memory store, the fake mailer). That is how the KMS key name that no audit summary accepted
stayed hidden. Here the application is built from the environment of a production task and runs
its production classes; only the far end of the network is a stand-in (``tests/prod_support.py``)
and Valkey is a real one:

provision, activate, owner invitation by Amazon SES, sign-in with Cognito tokens, a class list
uploaded with a presigned POST, scanned by clamd and imported, a certificate and its PDF, a data
export and its presigned download, key rotation and re-encryption, the signed audit archive,
suspension, offboarding, deletion of every file, destruction of the keys and the certificate of
deletion.

Synthetic data only (invariant 11).
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import hashlib
import importlib.util
import io
import json
import logging
import re
import sys
import uuid
import zipfile
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app.core.config import Settings, get_settings

pytestmark = pytest.mark.db

TESTS = Path(__file__).resolve().parents[1]
PDF = b"%PDF-1.7\n% synthetic render\ntrailer << /Root 1 0 R >>\n%%EOF\n"


def _load(name: str, path: Path) -> ModuleType:
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


PS = _load("sos_test_prod_support", TESTS / "prod_support.py")
J = _load("sos_test_journey_onboarding", TESTS / "api" / "test_journey_onboarding.py")
P = J.P
IMP = J.IMP

make_operator = P.make_operator


class _Renderer:
    """Chromium's place (the worker image has it; tests/core/test_pdf.py renders for real)."""

    def render(self, html: str) -> bytes:
        assert "<html" in html.lower()
        return PDF


def _forget_settings() -> None:
    """Drop everything built from the settings of the process (clients, stores, verifiers)."""
    from app.authz import kv
    from app.core import pdf, ratelimit
    from app.documents import storage
    from app.identity import service_token, tokens
    from app.notifications import email
    from app.platform import fleet, invoice_storage
    from app.tally import agent_auth

    for cached in (
        get_settings,
        kv.get_kv_store,
        ratelimit._default_limiter,
        service_token.get_service_token_verifier,
        tokens.get_tenant_token_verifier,
        tokens.get_platform_token_verifier,
        tokens.get_support_token_verifier,
        email._ses_sender,
        fleet.get_fleet_stores,
        fleet.get_fleet_key_wrapper,
        agent_auth.get_agent_stores,
        agent_auth.get_agent_key_wrapper,
    ):
        cached.cache_clear()
    storage.set_object_store(None)
    invoice_storage.set_invoice_store(None)
    pdf.set_renderer(None)


@dataclasses.dataclass
class Production:
    api: Any
    aws: Any
    clamd: Any
    settings: Settings
    logs: pytest.LogCaptureFixture


class _Api(P.Api):  # type: ignore[name-defined, misc]
    """The console and school calls of the other journeys, with Cognito's own token claims."""

    def headers(self, op: Any, **kw: Any) -> dict[str, str]:
        from app.identity.service_token import SERVICE_TOKEN_HEADER, issue_service_token

        fresh, idem = kw.get("fresh", True), kw.get("idem")
        out = {SERVICE_TOKEN_HEADER: issue_service_token()}
        for idp, client, subject in (
            (self.platform_idp, PS.OPERATOR_CLIENT, op.subject if op is not None else None),
            (self.tenant_idp, PS.STAFF_CLIENT, kw.get("tenant_subject")),
        ):
            if subject is not None:
                claims = PS.cognito_claims(
                    idp.issuer, client, subject, auth_age=30 if fresh else 1200
                )
                token = P.jwt.encode(claims, idp.key, algorithm="RS256", headers={"kid": idp.kid})
                out["Authorization"] = f"Bearer {token}"
        if idem is not None:
            out["Idempotency-Key"] = idem
        return {**out, **(kw.get("extra") or {})}


@pytest.fixture(scope="module")
def valkey_url() -> Iterator[str]:
    from testcontainers.community.valkey import ValkeyContainer

    rl = (TESTS / "core" / "test_ratelimit.py").read_text("utf-8")
    image = re.search(r'VALKEY_IMAGE = "([^"]+)"', rl)
    assert image is not None
    with ValkeyContainer(image[1]) as container:
        yield f"redis://127.0.0.1:{container.get_exposed_port()}/0"


@pytest.fixture
def production(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    valkey_url: str,
    app_engine: Engine,
    platform_engine: Engine,
) -> Iterator[Production]:
    from app.core import pdf
    from app.identity import tokens
    from app.main import create_app
    from app.students import crypto
    from sos_worker.celery_app import celery_app

    assert celery_app.conf  # built once, before this test's environment: other tests share it
    aws, clamd = PS.FakeAws(), PS.Clamd()
    aws.install(monkeypatch)
    staff, operators = P.Idp(PS.STAFF_ISSUER, "staff-1"), P.Idp(PS.OPERATOR_ISSUER, "ops-1")

    def cognito(request: httpx.Request) -> httpx.Response:
        idp = staff if str(request.url).startswith(PS.STAFF_ISSUER + "/") else operators
        response: httpx.Response = idp.handler(request)
        return response

    monkeypatch.setattr(
        tokens, "default_http_client", lambda: httpx.Client(transport=httpx.MockTransport(cognito))
    )
    PS.set_environment(
        monkeypatch,
        PS.api_environment(
            SOS_REDIS_URL=valkey_url,
            SOS_CLAMAV_HOST="127.0.0.1",
            SOS_CLAMAV_PORT=str(clamd.port),
        ),
    )
    ring = crypto._keyring
    _forget_settings()
    crypto.set_key_wrapper(None)
    pdf.set_renderer(_Renderer())
    settings = get_settings()
    assert settings.is_production_like
    caplog.set_level(logging.INFO)
    app = create_app(settings)
    try:
        with TestClient(app) as client:
            yield Production(_Api(client, None, operators, staff), aws, clamd, settings, caplog)
    finally:
        clamd.shutdown()
        clamd.server_close()
        monkeypatch.undo()
        _forget_settings()
        crypto._keyring = ring


def _upload(prod: Production, who: Any, data: bytes, mime: str, purpose: str) -> str:
    """The browser's upload: ask for the form, post it to S3, register, wait for the scan."""
    up = who.ok(
        "POST",
        "/api/v1/documents/uploads",
        status=201,
        json={
            "filename": "upload.xlsx" if mime == IMP.XLSX_MIME else "upload.pdf",
            "content_type": mime,
            "size_bytes": len(data),
            "purpose": purpose,
        },
    )
    assert prod.aws.browser_post(up["url"], up["fields"], data) == 204
    doc = who.ok(
        "POST",
        "/api/v1/documents",
        status=202,
        json={"upload_id": up["upload_id"], "title": "Synthetic upload"},
    )
    assert "documents.scan" in J.run_worker()
    assert hashlib.sha256(data).digest() in prod.clamd.scanned
    got = who.ok("GET", f"/api/v1/documents/{doc['id']}")
    assert got["current_version"]["status"] == "ready", got
    return str(doc["id"])


def _audit_texts(admin: Engine, tenant_id: uuid.UUID) -> list[str]:
    with admin.connect() as c:
        rows: list[Any] = list(
            c.execute(
                text(
                    "SELECT summary FROM audit.events WHERE tenant_id = :t UNION ALL "
                    "SELECT summary FROM platform.audit_events WHERE subject_tenant_id = :t "
                    "UNION ALL SELECT payload FROM ops.outbox WHERE tenant_id = :t"
                ),
                {"t": tenant_id},
            ).scalars()
        )
    return [json.dumps(row) for row in rows]


def test_NFR_PRD_003_one_school_lives_its_whole_life_on_production_settings(  # noqa: PLR0915
    production: Production, make_operator: Any, admin_engine: Engine
) -> None:
    prod, api, aws = production, production.api, production.aws
    first, second = make_operator("platform_owner"), make_operator("platform_owner")

    # 1. Provision: the first keys are wrapped by KMS and their creation is audited.
    plan = api.call("POST", "/plans", first, json=P.plan_payload())
    assert plan.status_code == 201, plan.text
    assert api.call("POST", f"/plans/{plan.json()['id']}/publish", first).status_code == 200
    body = P.provision_payload(uuid.UUID(plan.json()["id"]))
    subject = str(uuid.uuid4())  # a Cognito ``sub``
    body["owner"].update(
        idp_subject=subject, language="en", email=f"owner.{uuid.uuid4().hex[:8]}@example.test"
    )
    res = api.call("POST", "/tenants", first, json=body)
    assert res.status_code == 201, res.text
    tid = uuid.UUID(res.json()["tenant_id"])
    J._JOURNEY.clear()
    J._JOURNEY[tid] = admin_engine
    assert aws.calls.count("kms.Encrypt") == 2
    with admin_engine.connect() as c:
        key = c.execute(
            text("SELECT * FROM core.tenant_keys WHERE tenant_id = :t"), {"t": tid}
        ).one()
    assert key.kms_key_arn == PS.DATA_KEY_ARN
    assert api.call("POST", f"/tenants/{tid}/activate", first).status_code == 200

    # 2. The owner's invitation goes out through SES; the owner signs in with a Cognito token.
    assert "notifications.send_email" in J.run_worker()
    (mail,) = aws.emails
    assert mail["Destination"] == {"ToAddresses": [body["owner"]["email"]]}
    assert mail["ConfigurationSetName"] == "sos-prod-email"
    assert PS.APP_ORIGIN in mail["Content"]["Simple"]["Body"]["Text"]["Data"]
    owner = J.School(api, subject)
    assert owner.ok("POST", "/api/v1/me/accept-invitations")["accepted"] == [str(tid)]
    clerk_subject = str(uuid.uuid4())
    owner.ok(
        "POST",
        "/api/v1/users",
        status=201,
        json={
            "idp_subject": clerk_subject,
            "display_name": "Synthetica Office Admin",
            "email": f"office.{uuid.uuid4().hex[:8]}@example.test",
            "roles": ["office_admin"],
        },
    )
    J.run_worker()
    assert len(aws.emails) == 2
    office = J.School(api, clerk_subject)
    office.ok("POST", "/api/v1/me/accept-invitations")

    # 3. A class list: presigned POST to S3, scan by clamd, import (field encryption with KMS keys).
    today = dt.datetime.now(dt.UTC).date()
    start = today.year if today.month >= 6 else today.year - 1
    year = office.ok(
        "POST",
        "/api/v1/academic-years",
        status=201,
        json={
            "label": f"{start}-{str(start + 1)[2:]}",
            "starts_on": f"{start}-06-01",
            "ends_on": f"{start + 1}-04-30",
            "is_current": True,
        },
    )
    nine = office.ok(
        "POST",
        "/api/v1/classes",
        status=201,
        json={"code": "IX", "display_en": "Class IX", "sort_order": 9},
    )
    office.ok(
        "POST",
        "/api/v1/sections",
        status=201,
        json={"academic_year_id": year["id"], "class_id": nine["id"], "name": "A"},
    )
    rows, numbers = IMP.class_list(2)
    sheet = IMP.xlsx_bytes(rows)
    doc = _upload(prod, office, sheet, IMP.XLSX_MIME, "import_file")
    batch = office.ok(
        "POST",
        "/api/v1/imports",
        status=202,
        json={"document_id": doc, "source": "admission_register", "kind": "spreadsheet"},
    )
    J.run_worker()
    office.ok("POST", f"/api/v1/imports/{batch['id']}/commit", status=202, json={})
    J.run_worker()
    assert office.ok("GET", f"/api/v1/imports/{batch['id']}")["status"] == "committed"
    student = IMP.student_by_adm(admin_engine, tid, numbers[0])
    assert student is not None
    guardians = f"/api/v1/students/{student}/guardians"
    phone = "9000000123"
    person = {"relationship": "father", "full_name": "Synthetica Father", "phone": phone}
    office.ok("POST", guardians, status=201, json=person)
    J.run_worker()

    # 4. Any file again: its download is a presigned GET on the origin the web app allows.
    page = IMP.D.pdf()
    paper = _upload(prod, office, page, "application/pdf", "circular")
    link = office.ok("GET", f"/api/v1/documents/{paper}/download-url")
    data, headers = aws.browser_get(link["url"])
    assert data == page
    assert headers["Content-Disposition"].startswith("attachment")
    assert (headers["Content-Type"], headers["Cache-Control"]) == (
        "application/pdf",
        "private, no-store",
    )

    # 5. A certificate: issued, its PDF job queued, rendered, stored and downloaded.
    cert = office.ok(
        "POST",
        f"/api/v1/students/{student}/certificates",
        status=201,
        json={"certificate_type": "bonafide", "inputs": {"purpose": "scholarship"}},
    )
    assert "certificates.render" in J.run_worker()
    cert = office.ok("GET", f"/api/v1/certificates/{cert['id']}")
    assert cert["pdf_status"] == "ready", cert
    link = office.ok("GET", f"/api/v1/certificates/{cert['id']}/download-url")
    assert aws.browser_get(link["url"])[0] == PDF

    # 6. The school's full export: streamed to S3 as a multipart upload, tagged for deletion.
    export = owner.ok(
        "POST", "/api/v1/admin/tenant-export", status=202, json={"include_sensitive": False}
    )
    assert "admin.tenant_export" in J.run_worker()
    export = owner.ok("GET", f"/api/v1/admin/tenant-export/{export['id']}")
    assert export["status"] == "ready", export
    (zip_key,) = aws.keys(prefix=f"t/{tid}/tenant-export/")
    assert aws.current(PS.FILES_BUCKET, zip_key).tags == {"sos-lifecycle": "tenant-export-2d"}
    link = owner.ok("GET", f"/api/v1/admin/tenant-export/{export['id']}/download-url")
    archive = zipfile.ZipFile(io.BytesIO(aws.browser_get(link["url"])[0]))
    assert archive.testzip() is None

    # 7. Rotate the key and re-encrypt: the runbook's command, as an operator runs it.
    from app.core.db import tenant_session
    from app.students import rotation
    from app.tenancy import rotate_keys

    assert rotate_keys.main(["--tenant", str(tid), "--apply"]) == rotate_keys.EXIT_OK
    J.run_worker()
    with admin_engine.connect() as c:
        versions: Any = c.execute(
            text("SELECT key_version FROM core.tenant_keys WHERE tenant_id = :t ORDER BY 1"),
            {"t": tid},
        ).scalars()
        assert list(versions) == [1, 2]
    with tenant_session(tid) as db:
        assert set(rotation.census(db)) == {2}  # every stored value is under the new key
    assert len(office.ok("GET", guardians)) == 2  # the father in the file and the one added by hand

    # 8. The audit archive: Object Lock, signed by the asymmetric KMS key, checked against it.
    from app.audit import archive as audit_archive
    from app.audit import tasks as audit_tasks
    from app.audit.verify_all import verify_all

    signer = audit_tasks.build_signer(prod.settings)
    s3 = audit_tasks.build_s3_client(prod.settings)
    written = audit_archive.export_day(
        tid,
        dt.datetime.now(dt.UTC).date(),
        s3=s3,
        signer=signer,
        bucket=prod.settings.s3_bucket_audit,
        object_lock_retention_days=prod.settings.audit_archive_retention_days,
    )
    assert written.status == "written"
    stored = aws.current(PS.AUDIT_BUCKET, written.key)
    assert stored.headers["x-amz-object-lock-mode"] == "COMPLIANCE"
    check = audit_archive.ArchiveCheck(s3=s3, bucket=PS.AUDIT_BUCKET, signer=signer)
    assert verify_all([tid], archive=check)[tid].ok

    # 9. Suspended: staff are refused. Reactivated, then offboarded by two operators.
    suspended = api.call(
        "POST", f"/tenants/{tid}/suspend", first, json={"reason": "Invoices unpaid"}
    )
    assert suspended.status_code == 200, suspended.text
    assert office.call("GET", "/api/v1/students").status_code in (403, 503)
    again = api.call("POST", f"/tenants/{tid}/reactivate", first, json={"reason": "Invoices paid"})
    assert again.status_code == 200, again.text
    reason = {"reason": "School's written request"}
    assert api.call("POST", f"/tenants/{tid}/offboarding", first, json=reason).status_code == 202
    ok = api.call("POST", f"/tenants/{tid}/offboarding:approve", second)
    assert ok.status_code == 200, ok.text
    confirmed = api.call(
        "POST",
        f"/tenants/{tid}/offboarding:confirm-export",
        second,
        json={"basis": "school_confirmed", "reference": "Letter 2026/11/20"},
    )
    assert confirmed.status_code == 200, confirmed.text

    # 10. Every file is discarded, the keys are destroyed, the deletion is certified.
    from app.platform import offboarding

    files = [k for k in aws.buckets[PS.FILES_BUCKET] if k.startswith(f"t/{tid}/")]
    assert files
    assert offboarding.advance(tid) == "keys_destroyed"
    assert aws.keys(prefix=f"t/{tid}/") == []
    for name in files:
        for version in aws.buckets[PS.FILES_BUCKET][name]:
            assert version.data is None or version.tags["sos-lifecycle"] == "discarded", name
    with admin_engine.connect() as c:
        keys_left: int = c.execute(
            text("SELECT count(*) FROM core.tenant_keys WHERE tenant_id = :t"), {"t": tid}
        ).scalar_one()
    assert keys_left == 0
    assert offboarding.certify_pending(renderer=_Renderer()).advanced >= 1
    detail = api.call("GET", f"/tenants/{tid}", first).json()
    assert detail["tenant_status"] == "deleted"
    link = api.call("GET", f"/tenants/{tid}/deletion-certificate/download-url", first).json()
    assert aws.browser_get(link["url"])[0] == PDF

    # Nowhere did a name of the infrastructure or a person get into an audit event, an outbox
    # payload or a log line.
    texts = _audit_texts(admin_engine, tid)
    assert any("kms:ap-south-1:key/" in t for t in texts)
    logged = "\n".join(r.getMessage() for r in prod.logs.records)
    for secret in (
        PS.ACCOUNT,
        body["owner"]["email"],
        phone,
        "X-Amz-Signature",
        "synthetic-secret-access-key",
    ):
        assert not any(secret in t for t in texts), secret
        assert secret not in logged, secret
