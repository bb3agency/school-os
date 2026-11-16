"""Policy acknowledgements and wellbeing training in a staff register subject's access report,
through the login linked to the entry (wave F10; US-4803; FR-STF-047..055; ADR-0048, ADR-0067).
Real database (RLS), synthetic data only."""

from __future__ import annotations

import importlib.util
import sys
import uuid
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from sqlalchemy import Engine

from app.compliance import service
from app.core.db import tenant_session
from app.core.subjects import Subject
from app.privacy import service as privacy
from app.staff import service as staff

pytestmark = pytest.mark.db
S = sys.modules["sos_test_compliance_support"]


def _load(name: str, path: Path) -> ModuleType:
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


HERE = Path(__file__).resolve().parent
P = _load("sos_test_compliance_safety_support", HERE / "safety_support.py")
WB = _load("sos_test_compliance_wellbeing_support", HERE / "wellbeing_support.py")
X = _load("sos_test_staff_support", HERE.parent / "staff" / "support.py")


def _acknowledged(api: Any, admin: Engine, school: Any, who: Any) -> uuid.UUID:
    doc = P.policy_document(admin, school)
    pid: uuid.UUID = P.policy(admin, school, document_id=doc)
    res = api.call(
        who,
        "POST",
        f"{P.MINE}/{pid}:acknowledge",
        json={"document_version_id": str(P.current_version(admin, doc))},
    )
    assert res.status_code in (200, 201), res.text
    return pid


def _titles(school: Any, subject: Subject) -> dict[str, Any]:
    with tenant_session(school.tenant_id) as db:
        return {s.title: s for s in service.subject_report(db, subject)}


def test_FR_STF_047_policy_acks_and_wellbeing_training_of_the_linked_login(
    school: Any, api: Any, admin_engine: Engine
) -> None:
    teacher = school.people["teacher"]
    staff_id = X.add_person(
        admin_engine,
        school,
        full_name="Synthetic Teacher Linked",
        category="teaching",
        membership_id=str(teacher.membership_id),
        phone="9000000177",
    )
    _acknowledged(api, admin_engine, school, teacher)
    WB.session(admin_engine, school, attendees=[teacher.membership_id])
    found = _titles(school, Subject("staff", staff_id))
    assert found["School policies acknowledged"].class_key == "policy_acknowledgements"
    assert found["School policies acknowledged"].rows[0][0] == "Child protection policy"
    assert found["Wellbeing training attended"].class_key == "wellbeing_training_attendance"
    # The same as the member's own report (FR-STF-049).
    member = _titles(school, Subject("member", teacher.membership_id))
    assert {k: v.rows for k, v in member.items()} == {k: v.rows for k, v in found.items()}

    # The whole access report carries them next to the register entry.
    with tenant_session(school.tenant_id) as db:
        blocks = privacy._report_blocks(db, Subject("staff", staff_id))
    titles = {s[0] for b in blocks for s in b.sections}
    assert {
        "Staff register entry",
        "School policies acknowledged",
        "Wellbeing training attended",
    } <= titles


def test_FR_STF_050_no_login_no_acknowledgements(
    school: Any, api: Any, admin_engine: Engine
) -> None:
    """A person without a login holds no acknowledgement or session of anyone else, however
    many other staff acknowledged (a ``None`` login never matches)."""
    teacher = school.people["teacher"]
    _acknowledged(api, admin_engine, school, teacher)
    WB.session(admin_engine, school, attendees=[teacher.membership_id])
    staff_id = X.add_person(admin_engine, school, full_name="Synthetic Driver Nologin")
    assert _titles(school, Subject("staff", staff_id)) == {}
    # An unknown entry and other subject kinds report nothing.
    assert _titles(school, Subject("staff", uuid.uuid4())) == {}
    assert _titles(school, Subject("student", uuid.uuid4())) == {}
    assert _titles(school, Subject("guardian", uuid.uuid4())) == {}


def test_FR_STF_051_another_login_is_never_reported(
    school: Any, api: Any, admin_engine: Engine
) -> None:
    teacher = school.people["teacher"]
    clerk = school.people["office_staff"]
    staff_id = X.add_person(
        admin_engine,
        school,
        full_name="Synthetic Clerk Linked",
        category="non_teaching",
        membership_id=str(clerk.membership_id),
        phone="9000000166",
    )
    _acknowledged(api, admin_engine, school, teacher)
    WB.session(admin_engine, school, attendees=[teacher.membership_id])
    assert _titles(school, Subject("staff", staff_id)) == {}


def test_FR_STF_052_subject_login_resolves_by_kind(school: Any, admin_engine: Engine) -> None:
    teacher = school.people["teacher"]
    staff_id = X.add_person(
        admin_engine,
        school,
        full_name="Synthetic Teacher Resolve",
        category="teaching",
        membership_id=str(teacher.membership_id),
        phone="9000000155",
    )
    loose = X.add_person(admin_engine, school, full_name="Synthetic Cook Resolve")
    with tenant_session(school.tenant_id) as db:
        assert staff.subject_login(db, Subject("staff", staff_id)) == teacher.membership_id
        assert staff.subject_login(db, Subject("staff", loose)) is None
        assert staff.subject_login(db, Subject("member", teacher.membership_id)) == (
            teacher.membership_id
        )
        assert staff.subject_login(db, Subject("student", teacher.membership_id)) is None


def test_FR_STF_053_another_schools_entry_is_not_found(
    school: Any, api: Any, admin_engine: Engine
) -> None:
    """RLS: another school's register entry (and its login's acknowledgements) is unknown here."""
    other = S.make_school(admin_engine)
    teacher = other.people["teacher"]
    staff_id = X.add_person(
        admin_engine,
        other,
        full_name="Synthetic Teacher Elsewhere",
        category="teaching",
        membership_id=str(teacher.membership_id),
        phone="9000000144",
    )
    _acknowledged(api, admin_engine, other, teacher)
    assert _titles(school, Subject("staff", staff_id)) == {}
