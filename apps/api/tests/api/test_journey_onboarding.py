"""Journey Q3-1: onboarding and go-live, end to end over HTTP (wave Q3, lead decisions D98).

One synthetic school goes from the operator's console to its first day, each step through its
real endpoint as the role that does it, with real tokens (staff and operator pools) and the
worker's consumers run eagerly where the step hands over to Celery (outbox relay, tenant-audit
delivery, email, import parse/validate/commit, document scan):

1. Operator: publish a plan, provision the school (US-1301, FR-PLT-002), activate the school
   (FR-PLT-004) and its subscription (US-1304 AC2, FR-PLT-012).
2. The owner's invitation email goes out (D62); the owner signs in and accepts (FR-IAM-013).
3. The owner sets up the year, classes and sections (US-202, FR-TEN-010..013), switches the staff
   register on (FR-STF-001) and records a teacher, invites the teacher with a section-scoped
   role (US-102, FR-IAM-010..014); the teacher accepts and is linked as class teacher.
4. The owner uploads a class list (FR-DOC-001), imports it (US-401, FR-IMP-001..005), commits,
   reverts within 24 hours and imports it again.
5. The go-live checklist counts each step live (US-4901..US-4903, FR-ONB-001..019); the import's
   notifications reach the owner's bell (FR-NOT-001).

Synthetic data only (invariant 11).
"""

from __future__ import annotations

import importlib.util
import sys
import uuid
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.core.config import EmailProviderKind, Settings

pytestmark = pytest.mark.db


def _load(name: str, path: Path) -> ModuleType:
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


TESTS = Path(__file__).resolve().parents[1]
P = _load("sos_test_journey_platform", TESTS / "platform" / "conftest.py")
IMP = _load("sos_test_imports_support", TESTS / "imports" / "support.py")
W = IMP.SW.W

# The control-plane fixtures (operator and staff IdPs, a wired app) under this module.
platform_idp = P.platform_idp
tenant_idp = P.tenant_idp
wrapper = P.wrapper
fleet_stores = P.fleet_stores
make_operator = P.make_operator
api = P.api

EMAIL_ON = Settings(
    email_provider=EmailProviderKind.FAKE,
    email_from="SchoolOS <no-reply@example.test>",
    email_app_url="https://app.example.test",
)


@pytest.fixture
def email_on(monkeypatch: pytest.MonkeyPatch) -> Any:
    from app.notifications import email, service

    monkeypatch.setattr(service, "get_settings", lambda: EMAIL_ON)
    monkeypatch.setattr(email, "get_settings", lambda: EMAIL_ON)
    fake = email.fake_sender()
    fake.clear()
    return fake


# The school this journey provisions, with the admin engine that reads its outbox. The outbox is
# shared by the whole test session: other schools' events stay where they are (the security suites
# leave more than any fixed number of relay rounds takes).
_JOURNEY: dict[uuid.UUID, Engine] = {}


def run_worker() -> list[str]:
    """What beat and the worker do between two clicks: deliver this school's queued school-chain
    events, relay its outbox and run each consumer eagerly (in the order written) until nothing is
    left; returns the tasks that ran."""
    from app.ops import service as ops
    from app.platform import tenant_audit
    from sos_worker.celery_app import celery_app

    celery_app.loader.import_default_modules()  # register every task module, as a worker does
    ran: list[str] = []
    for tenant_id, admin in _JOURNEY.items():
        for _ in range(10):
            tenant_audit.deliver_pending(tenant_id=tenant_id)
            with admin.begin() as c:
                rows = list(
                    c.execute(
                        text(
                            "UPDATE ops.outbox SET dispatched_at = now() WHERE tenant_id = :t "
                            "AND dispatched_at IS NULL "
                            "RETURNING id, event_type, payload, created_at"
                        ),
                        {"t": tenant_id},
                    ).mappings()
                )
            if not rows:
                break
            for row in sorted(rows, key=lambda r: r["created_at"]):
                name = ops.OUTBOX_ROUTES[row["event_type"]]
                kwargs = {
                    "tenant_id": str(tenant_id),
                    "event_id": str(row["id"]),
                    "payload": dict(row["payload"]),
                }
                celery_app.tasks[name].apply(kwargs=kwargs, throw=True)
                ran.append(name)
        else:
            raise AssertionError(f"the outbox kept growing: {ran}")
    return ran


class School:
    """Staff calls with a real staff-pool token (MFA, fresh sign-in)."""

    def __init__(self, api: Any, subject: str) -> None:
        self.api = api
        self.subject = subject

    def call(self, method: str, path: str, *, json: Any = None, **kw: Any) -> Any:
        headers = self.api.headers(None, tenant_subject=self.subject)
        if method in {"POST", "PUT", "PATCH"}:
            headers["Idempotency-Key"] = f"journey-{uuid.uuid4().hex}"
        headers.update(kw.pop("headers", {}))
        return self.api.client.request(method, path, headers=headers, json=json, **kw)

    def ok(self, method: str, path: str, *, json: Any = None, status: int = 200, **kw: Any) -> Any:
        res = self.call(method, path, json=json, **kw)
        assert res.status_code == status, f"{method} {path}: {res.status_code} {res.text}"
        return res.json() if res.content else None


def _steps(school: School) -> dict[str, dict[str, Any]]:
    out = school.ok("GET", "/api/v1/go-live")
    return {s["key"]: s for s in out["steps"]}


def _upload_class_list(school: School, data: bytes) -> str:
    """The web upload (features/imports/upload.ts): presigned POST, register, wait for the scan."""
    from app.documents import storage

    up = school.ok(
        "POST",
        "/api/v1/documents/uploads",
        status=201,
        json={
            "filename": "class-list.xlsx",
            "content_type": IMP.XLSX_MIME,
            "size_bytes": len(data),
            "purpose": "import_file",
        },
    )
    # The browser posts the file straight to storage with the presigned fields.
    storage.get_object_store().put(up["fields"]["key"], data, IMP.XLSX_MIME)
    doc = school.ok(
        "POST",
        "/api/v1/documents",
        status=202,
        json={"upload_id": up["upload_id"], "title": "Synthetic class list"},
    )
    run_worker()
    got = school.ok("GET", f"/api/v1/documents/{doc['id']}")
    assert got["current_version"]["status"] == "ready", got
    return str(doc["id"])


def _import(school: School, data: bytes) -> dict[str, Any]:
    doc = _upload_class_list(school, data)
    batch = school.ok(
        "POST",
        "/api/v1/imports",
        status=202,
        json={"document_id": doc, "source": "admission_register", "kind": "spreadsheet"},
    )
    run_worker()
    detail = school.ok("GET", f"/api/v1/imports/{batch['id']}")
    assert detail["status"] == "validated", detail
    assert detail["error_count"] == 0
    assert detail["can_commit"] is True
    school.ok("POST", f"/api/v1/imports/{batch['id']}/commit", status=202, json={})
    run_worker()
    done: dict[str, Any] = school.ok("GET", f"/api/v1/imports/{batch['id']}")
    assert done["status"] == "committed", done
    assert done["can_revert"] is True
    return done


def test_FR_ONB_001_onboarding_journey_from_provisioning_to_go_live(  # noqa: PLR0915 - one journey
    api: Any,
    make_operator: Callable[..., Any],
    admin_engine: Engine,
    email_on: Any,
) -> None:
    IMP.D.memory_store()
    IMP.SW.configure_keyring()
    engineer = make_operator("platform_engineer")
    billing = make_operator("billing_admin")

    # 1. The operator publishes a plan, provisions the school and activates it.
    plan = api.call("POST", "/plans", billing, json=P.plan_payload())
    assert plan.status_code == 201, plan.text
    published = api.call("POST", f"/plans/{plan.json()['id']}/publish", billing)
    assert published.status_code == 200, published.text
    body = P.provision_payload(uuid.UUID(plan.json()["id"]))
    body["owner"]["language"] = "en"
    body["owner"]["delivery"] = "one_time_password"
    body["owner"]["email"] = f"owner.{uuid.uuid4().hex[:10]}@school.example.test"
    res = api.call("POST", "/tenants", engineer, json=body)
    assert res.status_code == 201, res.text
    tid = res.json()["tenant_id"]
    _JOURNEY.clear()
    _JOURNEY[uuid.UUID(str(tid))] = admin_engine
    assert res.json()["owner_invite"] == "created"
    # FR-ACC-072: the operator gets the owner's sign-in name and one-time password, once.
    given = res.json()["owner_credential"]
    assert given["sign_in_name"].endswith(f".{body['code']}")
    assert given["one_time_password"]
    owner_subject = W.owner_subject(admin_engine, tid)
    activated = api.call("POST", f"/tenants/{tid}/activate", engineer)
    assert activated.status_code == 200, activated.text
    assert activated.json()["tenant_status"] == "active"
    sub = activated.json()["subscription"]
    assert sub["status"] == "trial"
    live = api.call("POST", f"/subscriptions/{sub['id']}/activate", billing)
    assert live.status_code == 200, live.text
    assert live.json()["status"] == "active"

    # 2. The owner's invitation email goes out; the owner signs in and accepts.
    run_worker()
    assert [m.template_key for m in email_on.sent] == ["invitation.staff"], email_on.sent
    owner = School(api, owner_subject)
    assert owner.call("GET", "/api/v1/me").status_code == 403  # not accepted yet
    accepted = owner.ok("POST", "/api/v1/me/accept-invitations")
    assert accepted["accepted"] == [tid]
    me = owner.ok("GET", "/api/v1/me")
    assert "tenant.structure.manage" in me["permissions"]
    billing_page = owner.ok("GET", "/api/v1/tenant/billing")
    assert billing_page["status"] == "active"
    first = _steps(owner)
    assert first["structure"]["status"] == "todo"
    assert first["students"]["status"] == "todo"
    assert first["staff"]["counts"] == {"active": 1, "invited": 0, "without_role": 0}

    # The owner invites the office admin who sets the school up (the owner holds no staff
    # register permission, FR-STF-002) and switches the staff register on (FR-STF-001).
    added = owner.ok(
        "POST",
        "/api/v1/users",
        status=201,
        json={
            "display_name": "Synthetica Office Admin",
            "email": f"office.{uuid.uuid4().hex[:10]}@school.example.test",
            "roles": ["office_admin"],
        },
    )
    tenant = owner.call("GET", "/api/v1/tenant")
    owner.ok(
        "PATCH",
        "/api/v1/tenant",
        json={"staff_register_enabled": True},
        headers={"If-Match": tenant.headers["ETag"]},
    )
    run_worker()
    office = School(api, W.subject_of(admin_engine, added["id"]))
    assert office.ok("POST", "/api/v1/me/accept-invitations")["accepted"] == [tid]

    # 3. Academic year, classes, sections (the office admin from here on).
    start, end = IMP.SW.W.YEAR_STARTS, IMP.SW.W.YEAR_ENDS
    label = IMP.SW.W.year_label(start)
    year = office.ok(
        "POST",
        "/api/v1/academic-years",
        status=201,
        json={
            "label": label,
            "starts_on": start.isoformat(),
            "ends_on": end.isoformat(),
            "is_current": True,
        },
    )
    nine = office.ok(
        "POST",
        "/api/v1/classes",
        status=201,
        json={"code": "IX", "display_en": "Class IX", "sort_order": 9},
    )
    section = office.ok(
        "POST",
        "/api/v1/sections",
        status=201,
        json={"academic_year_id": year["id"], "class_id": nine["id"], "name": "A"},
    )
    steps = _steps(office)
    assert steps["structure"]["status"] == "done", steps["structure"]
    assert steps["class_teachers"]["status"] == "todo"

    # The teacher is invited with a section-scoped role, accepts and is put in the register.
    invited = office.ok(
        "POST",
        "/api/v1/users",
        status=201,
        json={
            "display_name": "Synthetica Class Teacher",
            "email": f"teacher.{uuid.uuid4().hex[:10]}@school.example.test",
            "roles": ["class_teacher"],
            "scopes": [{"type": "section", "ref": section["id"]}],
        },
    )
    run_worker()
    assert [m.template_key for m in email_on.sent][-1] == "invitation.staff"
    assert _steps(office)["staff"]["counts"] == {"active": 2, "invited": 1, "without_role": 0}
    teacher = School(api, W.subject_of(admin_engine, invited["id"]))
    assert teacher.ok("POST", "/api/v1/me/accept-invitations")["accepted"] == [tid]
    membership = invited["membership_id"]
    office.ok(
        "POST",
        "/api/v1/staff-register",
        status=201,
        json={
            "full_name": "Synthetica Class Teacher",
            "designation": "TGT Mathematics",
            "category": "teaching",
            "membership_id": membership,
        },
    )
    register = office.ok("GET", "/api/v1/staff-register")
    assert any((m["login"] or {}).get("membership_id") == membership for m in register["items"]), (
        register
    )
    sec = office.call("GET", f"/api/v1/sections/{section['id']}")
    office.ok(
        "PATCH",
        f"/api/v1/sections/{section['id']}",
        json={"class_teacher_membership_id": membership},
        headers={"If-Match": sec.headers["ETag"]},
    )
    steps = _steps(office)
    assert steps["staff"]["status"] == "done", steps["staff"]
    assert steps["class_teachers"]["status"] == "done", steps["class_teachers"]

    # 4. Import the class list, revert it within 24 hours, import it again.
    rows, numbers = IMP.class_list(3)
    data = IMP.xlsx_bytes(rows)
    batch = _import(office, data)
    assert batch["stats"]["created"] == 3
    assert _steps(office)["students"]["counts"] == {"students": 3}
    reverted = office.ok("POST", f"/api/v1/imports/{batch['id']}/revert")
    assert reverted["status"] == "reverted"
    assert _steps(office)["students"]["status"] == "todo"
    again = _import(office, data)
    assert again["stats"]["created"] == 3
    with admin_engine.connect() as c:
        live_students: int = c.execute(
            text(
                "SELECT count(*) FROM sis.students WHERE tenant_id = :t "
                "AND admission_no = ANY(:n) AND status IN ('active', 'provisional')"
            ),
            {"t": tid, "n": numbers},
        ).scalar_one()
    assert live_students == 3

    # 5. The checklist and the bell.
    final = _steps(office)
    assert final["structure"]["status"] == "done"
    assert final["students"]["status"] == "done"
    assert final["staff"]["status"] == "done"
    assert final["class_teachers"]["status"] == "done"
    # FR-ONB-031 (F13): the register is on and holds the class teacher (counts only).
    assert final["staff_register"]["status"] == "done", final["staff_register"]
    assert final["staff_register"]["counts"] == {"working": 1, "teaching": 1}
    bell = office.ok("GET", "/api/v1/notifications")
    kinds = [n["template_key"] for n in bell["data"]]
    assert kinds.count("import.committed") == 2, kinds
    assert kinds.count("import.validated") == 2, kinds
    # FR-NOT-001: no "reverted" notice to the person who reverted their own import.
    assert "import.reverted" not in kinds, kinds
    # FR-IAM-031 (F13): the office admin (user.manage) heard that the teacher accepted.
    assert kinds.count("membership.invitation_accepted") == 1, kinds
    assert office.ok("GET", "/api/v1/notifications/unread-count")["count"] == 5
    # The teacher sees only their own bell, not the office admin's import notices.
    assert teacher.ok("GET", "/api/v1/notifications")["data"] == []
