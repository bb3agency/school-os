"""The ``staff`` subject kind: a person in the staff register, with or without a login, gets
their own access report (wave F9; US-4504; FR-STF-041..FR-STF-046; ADR-0048, ADR-0067).
Synthetic data only."""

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
from app.core.subjects import Subject
from app.privacy import service as privacy

pytestmark = pytest.mark.db
P = sys.modules["sos_test_privacy_support"]
EX = sys.modules["sos_test_exports_objects"]
BASE = P.BASE


def _load(name: str, path: Path) -> ModuleType:
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


X = _load("sos_test_staff_support", Path(__file__).resolve().parents[1] / "staff" / "support.py")


def _staff_body(
    staff_id: uuid.UUID, verification: str = "in_person_document", **extra: Any
) -> dict[str, Any]:
    body: dict[str, Any] = P.body(verification=verification, **extra)
    body["subject"] = {"staff_member_id": str(staff_id)}
    body["requester_relationship"] = "self"
    return body


def _seat(admin: Engine, school: Any, membership_id: uuid.UUID) -> None:
    cid = uuid.uuid4()
    today = dt.datetime.now(dt.UTC).date()
    with admin.begin() as c:
        c.execute(
            text(
                "INSERT INTO ops.committees (id, tenant_id, kind, name, term_start, created_by) "
                "VALUES (:i, :t, 'other', 'Synthetic library committee', :s, :u)"
            ),
            {
                "i": cid,
                "t": school.tenant_id,
                "s": today - dt.timedelta(days=30),
                "u": school.people["owner"].user_id,
            },
        )
        c.execute(
            text(
                "INSERT INTO ops.committee_members (id, tenant_id, committee_id, category, "
                "membership_id, role, from_on, created_by) VALUES (:i, :t, :c, 'staff', :m, "
                "'member', :f, :u)"
            ),
            {
                "i": uuid.uuid4(),
                "t": school.tenant_id,
                "c": cid,
                "m": membership_id,
                "f": today - dt.timedelta(days=20),
                "u": school.people["owner"].user_id,
            },
        )


def test_FR_STF_041_a_person_without_a_login_can_be_the_subject(
    school: Any, api: Any, admin_engine: Engine
) -> None:
    staff_id = X.add_person(admin_engine, school, full_name="Synthetic Driver Suresh")
    admin = school.people["office_admin"]
    out = P.logged(api, admin, _staff_body(staff_id))
    assert out["subject_kind"] == "staff"
    assert out["staff_member_id"] == str(staff_id)
    assert out["membership_id"] is None
    assert out["subject_label"] == "Synthetic Driver Suresh"
    row = P.request_row(admin_engine, out["id"])
    assert row["staff_member_id"] == staff_id
    found = api.call(
        admin,
        "POST",
        f"{BASE}/search",
        json={"subject": {"staff_member_id": str(staff_id)}, "limit": 50},
    )
    assert found.status_code == 200, found.text
    assert [r["id"] for r in found.json()["data"]] == [out["id"]]
    assert found.json()["data"][0]["subject_kind"] == "staff"


def test_FR_STF_042_unknown_entries_and_wrong_checks_are_refused(school: Any, api: Any) -> None:
    admin = school.people["office_admin"]
    unknown = P.log(api, admin, _staff_body(uuid.uuid4()))
    assert unknown.status_code == 422, unknown.text
    assert unknown.json()["errors"][0]["field"] == "subject.staff_member_id"


def test_FR_STF_042_sign_in_and_parent_phone_checks_do_not_apply(
    school: Any, api: Any, admin_engine: Engine
) -> None:
    staff_id = X.add_person(admin_engine, school, full_name="Synthetic Cook Lakshmamma")
    admin = school.people["office_admin"]
    for method in ("staff_sign_in", "guardian_phone_on_record"):
        res = P.log(api, admin, _staff_body(staff_id, verification=method))
        assert res.status_code == 422, (method, res.text)


def test_FR_STF_043_the_access_report_shows_the_register_entry(
    school: Any, api: Any, admin_engine: Engine
) -> None:
    staff_id = X.add_person(admin_engine, school, full_name="Synthetic Ayah Ramulamma")
    X.add_verification(admin_engine, school, staff_id)
    EX.FAKE.pages.clear()
    admin = school.people["office_admin"]
    out = P.logged(api, admin, _staff_body(staff_id))
    res = api.call(admin, "POST", f"{BASE}/{out['id']}/report")
    assert res.status_code == 202, res.text
    assert P.run_report(school, res.json()["report"]["export_id"]) == "ready"
    page = EX.FAKE.pages[-1]
    assert "Synthetic Ayah Ramulamma" in page
    assert "Staff register entry" in page
    assert "Staff verifications" in page
    assert "ends in 0101" in page  # the phone's last four digits only
    assert "9000000101" not in page


def test_FR_STF_044_committee_seats_of_the_linked_login(school: Any, admin_engine: Engine) -> None:
    teacher = school.people["teacher"]
    staff_id = X.add_person(
        admin_engine,
        school,
        full_name="Synthetic Teacher Seat",
        category="teaching",
        membership_id=str(teacher.membership_id),
        phone="9000000188",
    )
    _seat(admin_engine, school, teacher.membership_id)
    with tenant_session(school.tenant_id) as db:
        blocks = privacy._report_blocks(db, Subject("staff", staff_id))
    titles = {s[0] for b in blocks for s in b.sections}
    assert "School committees" in titles
    assert "Staff register entry" in titles


def test_FR_STF_045_other_modules_report_nothing_for_a_staff_subject(
    school: Any, admin_engine: Engine
) -> None:
    """Contributors that hold nothing about a register entry return [], never other people's
    records (a ``None`` id must not match rows of other kinds)."""
    subject = Subject("staff", uuid.uuid4())
    with tenant_session(school.tenant_id) as db:
        for contributor in privacy.contributors():
            assert contributor.report(db, subject) == [], contributor.module
