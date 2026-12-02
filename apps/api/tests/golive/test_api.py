"""Go-live checklist over HTTP (FA-11 school side; FR-ONB-001..FR-ONB-020; lead decision D93-D).
Synthetic data only.

``tenant.structure.manage`` (owner, principal, office admin) reads; other roles get 403. Every
count is the caller's own school's (RLS): another school's records never change it. The module
sources (``students``, ``identity``, ``messaging``, ``dq``, ``fees``, ``privacy``,
``knowledge``) are exercised against the database here.
"""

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

from app.core.db import tenant_session
from app.dq import service as dq
from app.fees import service as fees
from app.identity import service as identity
from app.knowledge import service as knowledge
from app.messaging import service as messaging
from app.privacy import service as privacy
from app.students import service as students

pytestmark = pytest.mark.db
W = sys.modules["sos_test_api_world"]
TESTS = Path(__file__).resolve().parents[1]


def _load(name: str, path: Path) -> ModuleType:
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


M = _load("sos_test_messaging_support", TESTS / "messaging" / "support.py")
URL = "/api/v1/go-live"


def _steps(res: Any) -> dict[str, dict[str, Any]]:
    assert res.status_code == 200, res.text
    return {s["key"]: s for s in res.json()["steps"]}


def _structure(school: Any) -> dict[str, uuid.UUID]:
    s = W.School(school.tenant_id, people={"owner": school.owner})
    W.build_structure(s, school.owner)
    ids: dict[str, uuid.UUID] = s.ids
    return ids


def _student_with_guardian(admin: Engine, tenant_id: uuid.UUID, *, phone: bool) -> uuid.UUID:
    student, guardian = uuid.uuid4(), uuid.uuid4()
    with admin.begin() as c:
        c.execute(
            text("INSERT INTO sis.students (id, tenant_id, status) VALUES (:i, :t, 'active')"),
            {"i": student, "t": tenant_id},
        )
        c.execute(
            text(
                "INSERT INTO sis.guardians (id, tenant_id, full_name, phone_ciphertext, "
                "phone_blind_index, key_version) "
                "VALUES (:g, :t, 'Synthetic Guardian', :p, :b, :k)"
            ),
            {
                "g": guardian,
                "t": tenant_id,
                "p": b"\x01synthetic" if phone else None,
                "b": uuid.uuid4().bytes if phone else None,
                "k": 1 if phone else None,
            },
        )
        c.execute(
            text(
                "INSERT INTO sis.student_guardians (tenant_id, student_id, guardian_id, "
                "relationship) VALUES (:t, :s, :g, 'mother')"
            ),
            {"t": tenant_id, "s": student, "g": guardian},
        )
    return guardian


def test_FR_ONB_018_only_owner_principal_and_office_admin_read(school: Any, api: Any) -> None:
    for who in (school.owner, school.principal, school.office_admin):
        assert api.call(who, "GET", URL).status_code == 200
    for who in (school.office_staff, school.accountant, school.teacher):
        res = api.call(who, "GET", URL)
        assert res.status_code == 403, res.text


def test_FR_ONB_001_a_new_school_starts_with_everything_to_do(school: Any, api: Any) -> None:
    res = api.call(school.owner, "GET", URL)
    body = res.json()
    steps = _steps(res)
    assert body["version"] == 1
    assert body["complete"] is False
    assert body["restricted"] == 0
    assert steps["structure"] == {
        "opened": True,
        "key": "structure",
        "status": "todo",
        "counts": {"current_year": 0, "classes": 0, "sections": 0},
        "threshold": None,
        "href": "/settings/structure",
    }
    assert steps["students"]["counts"] == {"students": 0}
    assert steps["register"]["counts"] == {"checked": 0, "blockers": 0, "warnings": 0}
    assert steps["class_teachers"]["status"] == "todo"
    assert steps["fees"]["status"] == "not_applicable"  # fees are off for a new school
    assert steps["fees"]["counts"] == {}
    assert steps["documents"]["threshold"] == 3
    assert all(s["opened"] for k, s in steps.items() if k not in ("fees", "documents"))
    assert body["done"] + body["todo"] + body["not_applicable"] == len(steps)


def _flag(admin: Engine, tenant_id: uuid.UUID, key: str) -> None:
    with admin.begin() as c:
        c.execute(
            text(
                "INSERT INTO platform.feature_flags (id, key, tenant_id, enabled) "
                "VALUES (:i, :k, :t, true)"
            ),
            {"i": uuid.uuid4(), "k": key, "t": tenant_id},
        )


def test_FR_WALK_014_says_what_schoolos_has_not_opened_yet(
    school: Any, api: Any, admin_engine: Engine
) -> None:
    """Fees and Ask wait for SchoolOS. The checklist said "switched off for your school" for fees
    and sent the office to upload documents for an Ask it could not use."""
    with admin_engine.begin() as c:  # the school's own switch does not open fees
        c.execute(
            text(
                "UPDATE core.tenants SET settings = settings || "
                "'{\"fees_enabled\": true}'::jsonb WHERE id = :t"
            ),
            {"t": school.tenant_id},
        )
    steps = _steps(api.call(school.owner, "GET", URL))
    for key in ("fees", "documents"):
        assert (steps[key]["status"], steps[key]["opened"]) == ("not_applicable", False)
        assert steps[key]["counts"] == {}
    _flag(admin_engine, school.tenant_id, "fees.enabled")
    _flag(admin_engine, school.tenant_id, "kb.ask.enabled")
    steps = _steps(api.call(school.owner, "GET", URL))
    assert (steps["fees"]["status"], steps["fees"]["opened"]) == ("todo", True)
    assert (steps["documents"]["status"], steps["documents"]["opened"]) == ("todo", True)
    assert steps["documents"]["counts"] == {"indexed": 0}


def test_FR_ONB_019_counts_follow_the_school_and_never_another(
    school: Any, other: Any, api: Any, admin_engine: Engine
) -> None:
    ids = _structure(school)
    _student_with_guardian(admin_engine, school.tenant_id, phone=True)
    _student_with_guardian(admin_engine, school.tenant_id, phone=False)
    with admin_engine.begin() as c:
        c.execute(
            text("UPDATE core.sections SET class_teacher_membership_id = :m WHERE id = :s"),
            {"m": school.teacher.membership_id, "s": ids["section_9a"]},
        )
    steps = _steps(api.call(school.principal, "GET", URL))
    assert steps["structure"]["status"] == "done"
    assert steps["structure"]["counts"] == {"current_year": 1, "classes": 2, "sections": 3}
    assert steps["students"] == {**steps["students"], "status": "done", "counts": {"students": 2}}
    assert steps["class_teachers"]["counts"] == {"sections": 3, "with_class_teacher": 1}
    assert steps["class_teachers"]["status"] == "todo"
    assert steps["certificates"]["counts"]["current_year"] == 1

    # The other school sees only its own (empty) records.
    theirs = _steps(api.call(other.owner, "GET", URL))
    assert theirs["structure"]["counts"] == {"current_year": 0, "classes": 0, "sections": 0}
    assert theirs["students"]["counts"] == {"students": 0}
    assert theirs["class_teachers"]["counts"] == {"sections": 0, "with_class_teacher": 0}


def test_FR_ONB_006_staff_counts_from_identity(school: Any, api: Any, admin_engine: Engine) -> None:
    steps = _steps(api.call(school.owner, "GET", URL))
    assert steps["staff"]["counts"] == {"active": 6, "invited": 0, "without_role": 0}
    assert steps["staff"]["status"] == "done"
    W.add_member(admin_engine, school.tenant_id, [], status="invited")
    W.add_member(admin_engine, school.tenant_id, ["teacher"], status="suspended")
    with tenant_session(school.tenant_id) as db:
        counts = identity.staff_counts(db)
    assert counts == identity.StaffCounts(active=6, invited=1, without_role=1)
    steps = _steps(api.call(school.owner, "GET", URL))
    assert steps["staff"]["status"] == "todo"


def test_FR_ONB_008_whatsapp_opt_in_share_counts_guardians_on_their_current_number(
    school: Any, other: Any, api: Any, admin_engine: Engine
) -> None:
    mine = W.School(school.tenant_id, people={"owner": school.owner})
    W.build_structure(mine, school.owner)
    theirs_school = W.School(other.tenant_id, people={"owner": other.owner})
    W.build_structure(theirs_school, other.owner)
    _, guardian, _ = M.guardian(mine)
    M.guardian(mine)  # a second guardian with a phone who was never asked
    M.guardian(mine, phone=None)  # no phone: not counted
    M.guardian(theirs_school)
    res = M.opt_in(api, school.office_admin, guardian)
    assert res.status_code in (200, 201), res.text
    with tenant_session(school.tenant_id) as db:
        assert guardian in students.live_guardians_with_phone(db)
        share = messaging.optin_share(db)
    assert share == messaging.OptinShare(
        available=True, connected=False, guardians_with_phone=2, opted_in=1
    )
    steps = _steps(api.call(school.owner, "GET", URL))
    assert steps["whatsapp"]["counts"] == {
        "connected": 0,
        "guardians_with_phone": 2,
        "opted_in": 1,
        "share_percent": 50,
    }
    assert steps["whatsapp"]["status"] == "todo"  # not connected yet
    assert steps["whatsapp"]["threshold"] == 50
    M.connect(mine)
    steps = _steps(api.call(school.owner, "GET", URL))
    assert steps["whatsapp"]["counts"]["connected"] == 1
    assert steps["whatsapp"]["status"] == "done"
    # The other school counts only its own guardians and opt-ins.
    theirs = _steps(api.call(other.owner, "GET", URL))
    assert theirs["whatsapp"]["counts"] == {
        "connected": 0,
        "guardians_with_phone": 1,
        "opted_in": 0,
        "share_percent": 0,
    }


def test_FR_ONB_003_whatsapp_is_not_applicable_where_it_is_not_offered(
    school: Any, api: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(messaging, "available", lambda settings=None: False)
    steps = _steps(api.call(school.owner, "GET", URL))
    assert steps["whatsapp"] == {**steps["whatsapp"], "status": "not_applicable", "counts": {}}


def test_FR_ONB_020_module_sources_read_counts_in_the_school_session(school: Any) -> None:
    _structure(school)
    with tenant_session(school.tenant_id) as db:
        assert fees.setup_counts(db) == (0, 0)
        progress = dq.check_progress(db)
        assert progress == dq.CheckProgress(checked=False, blockers=0, warnings=0)
        done, applicable = privacy.readiness_progress(db)
        assert 0 <= done <= applicable
        assert knowledge.indexed_document_count(db) == 0
        review = dq.calendar_review(db, dt.date(2026, 11, 16), 60)
    assert 0 <= review.confirmed <= review.upcoming


def test_FR_ONB_002_a_step_is_restricted_without_the_screen_permission(
    school: Any, api: Any, admin_engine: Engine
) -> None:
    # A custom role holding only the checklist permission sees steps it cannot open as
    # restricted, with no counts.
    role_id = uuid.uuid4()
    with admin_engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO core.roles (id, tenant_id, key, name_en, name_te, is_system) "
                "VALUES (:r, :t, 'golive_only', 'Go-live only', 'Go-live only', false)"
            ),
            {"r": role_id, "t": school.tenant_id},
        )
        c.execute(
            text(
                "INSERT INTO core.role_permissions (tenant_id, role_id, permission_key) "
                "VALUES (:t, :r, 'tenant.structure.manage')"
            ),
            {"t": school.tenant_id, "r": role_id},
        )
    who = W.add_member(admin_engine, school.tenant_id, ["golive_only"], scopes=[("school", None)])
    res = api.call(who, "GET", URL)
    steps = _steps(res)
    assert steps["structure"]["status"] == "todo"
    assert steps["students"] == {**steps["students"], "status": "restricted", "counts": {}}
    assert steps["register"]["status"] == "restricted"
    assert res.json()["restricted"] >= 6
    assert res.json()["complete"] is False


def _set_staff_register(admin: Engine, tenant_id: uuid.UUID, on: bool) -> None:
    with admin.begin() as c:
        c.execute(
            text(
                "UPDATE core.tenants SET settings = settings || "
                "jsonb_build_object('staff_register_enabled', CAST(:on AS boolean)) WHERE id = :t"
            ),
            {"on": on, "t": tenant_id},
        )


def test_FR_ONB_031_staff_register_step_only_while_the_register_is_on(
    school: Any, other: Any, api: Any, admin_engine: Engine
) -> None:
    """F13 (ADR-0067; D99): not applicable while ``staff_register_enabled`` is off; once on,
    the principal and the office admin (``staff.read``) see the working people as counts; the
    owner (no staff permission, ADR-0067 decision 6) sees the step as restricted."""
    steps = _steps(api.call(school.principal, "GET", URL))
    assert steps["staff_register"] == {
        "opened": True,
        "key": "staff_register",
        "status": "not_applicable",
        "counts": {},
        "threshold": 1,
        "href": "/staff-register",
    }

    _set_staff_register(admin_engine, school.tenant_id, True)
    _set_staff_register(admin_engine, other.tenant_id, True)
    steps = _steps(api.call(school.principal, "GET", URL))
    assert steps["staff_register"]["status"] == "todo"
    assert steps["staff_register"]["counts"] == {"working": 0, "teaching": 0}

    body = {
        "full_name": "Synthetic Teacher Lakshmi",
        "designation": "TGT",
        "category": "teaching",
        "works_with_children": True,
        "joined_on": "2024-06-01",
    }
    added = api.call(
        school.office_admin,
        "POST",
        "/api/v1/staff-register",
        json=body,
        headers={"Idempotency-Key": str(uuid.uuid4())},
    )
    assert added.status_code == 201, added.text
    # Another school's register never changes this school's counts.
    theirs = api.call(
        other.office_admin,
        "POST",
        "/api/v1/staff-register",
        json={**body, "full_name": "Synthetic Teacher Other"},
        headers={"Idempotency-Key": str(uuid.uuid4())},
    )
    assert theirs.status_code == 201, theirs.text

    res = api.call(school.office_admin, "GET", URL)
    steps = _steps(res)
    assert steps["staff_register"]["status"] == "done"
    assert steps["staff_register"]["counts"] == {"working": 1, "teaching": 1}
    assert "Synthetic Teacher" not in res.text

    owner_steps = _steps(api.call(school.owner, "GET", URL))
    assert owner_steps["staff_register"]["status"] == "restricted"
    assert owner_steps["staff_register"]["counts"] == {}
