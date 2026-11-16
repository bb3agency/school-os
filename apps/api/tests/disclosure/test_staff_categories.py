"""CBSE disclosure staff strength by category from the staff register (wave F10; US-4802;
FR-DISC-024..030; lead default: the teacher source drives it). Real database (RLS), synthetic
data only."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from sqlalchemy import Engine

pytestmark = pytest.mark.db
S = sys.modules["sos_test_disclosure_support"]
BASE = S.BASE


def _load(name: str, path: Path) -> ModuleType:
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


X = _load("sos_test_staff_support", S.TESTS / "staff" / "support.py")


def _put(api: Any, who: Any, **body: Any) -> Any:
    current = api.call(who, "GET", f"{BASE}/draft")
    assert current.status_code == 200, current.text
    return api.call(
        who,
        "PUT",
        f"{BASE}/draft",
        json={"inputs": dict(S.REQUIRED), "documents": {}, **body},
        headers={"If-Match": S.etag(current)},
    )


def _register(admin: Engine, school: Any) -> None:
    """Two teachers, an office clerk, two drivers and an ayah; one teacher has left."""
    people = [
        ("Regcat Teacher Anu", "TGT", "teaching", None),
        ("Regcat Teacher Bala", "PRT", "teaching", None),
        ("Regcat Teacher Gone", "PRT", "teaching", "2025-03-31"),
        ("Regcat Clerk Chitra", "Clerk", "non_teaching", None),
        ("Regcat Driver Dev", "Bus driver", "transport", None),
        ("Regcat Driver Esh", "Bus driver", "transport", None),
        ("Regcat Ayah Fathima", "Ayah", "support", None),
    ]
    for i, (name, designation, category, left_on) in enumerate(people):
        extra: dict[str, Any] = {"left_on": left_on} if left_on else {}
        X.add_person(
            admin,
            school,
            full_name=name,
            designation=designation,
            category=category,
            works_with_children=True,
            phone=f"90000003{i:02d}",
            **extra,
        )


def _rows(body: dict[str, Any]) -> list[list[str]]:
    table = body["from_schoolos"]["staff_by_category"]["table"]
    assert table is not None
    return [list(r) for r in table["rows"]]


def test_FR_DISC_024_memberships_keep_the_role_categories(api: Any, school: Any) -> None:
    body = api.call(school.people["owner"], "GET", f"{BASE}/draft").json()
    item = body["from_schoolos"]["staff_by_category"]
    assert item["from_staff_register"] is False
    labels = [r[0] for r in _rows(body)]
    assert labels[-1] == "Total"
    assert "Principal" in labels


def test_FR_DISC_025_the_register_fills_staff_by_category(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    _register(admin_engine, school)
    X.set_enabled(admin_engine, school.tenant_id, True)
    owner = school.people["owner"]
    saved = _put(api, owner, teacher_count_source="staff_register")
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert _rows(body) == [
        ["Teaching", "2"],
        ["Office and other non-teaching", "1"],
        ["Transport (driver, conductor, attendant)", "2"],
        ["Support (ayah, cook, security, cleaning)", "1"],
        ["Total", "6"],
    ]
    found = body["from_schoolos"]
    assert found["staff_by_category"]["from_staff_register"] is True
    assert found["teachers_total"]["from_staff_register"] is True
    assert found["teachers_total"]["value"] == "2"
    assert found["principal"]["from_staff_register"] is False
    assert "Regcat" not in saved.text  # counts only, never names

    published = S.publish(api, owner)
    assert published.status_code == 201, published.text
    events = S.W.audit_events(admin_engine, school.tenant_id, "disclosure.published")
    summary = events[-1]["summary"]
    assert summary["teacher_count_source"] == "staff_register"
    assert "staff_by_category" in summary["register_items"]
    assert "teachers_total" in summary["register_items"]
    assert "Regcat" not in str(events[-1])


def test_FR_DISC_026_a_register_switched_off_falls_back(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    _register(admin_engine, school)
    X.set_enabled(admin_engine, school.tenant_id, True)
    owner = school.people["owner"]
    assert _put(api, owner, teacher_count_source="staff_register").status_code == 200
    X.set_enabled(admin_engine, school.tenant_id, False)
    body = api.call(owner, "GET", f"{BASE}/draft").json()
    assert body["teacher_count_source_used"] == "memberships"
    item = body["from_schoolos"]["staff_by_category"]
    assert item["from_staff_register"] is False
    assert "Principal" in [r[0] for r in _rows(body)]
    published = S.publish(api, owner)
    assert published.status_code == 201, published.text
    events = S.W.audit_events(admin_engine, school.tenant_id, "disclosure.published")
    assert events[-1]["summary"]["register_items"] == []


def test_FR_DISC_027_an_empty_register_publishes_no_category_table(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    X.set_enabled(admin_engine, school.tenant_id, True)
    saved = _put(api, school.people["owner"], teacher_count_source="staff_register")
    assert saved.status_code == 200, saved.text
    item = saved.json()["from_schoolos"]["staff_by_category"]
    assert item["table"] is None
    assert item["from_staff_register"] is True


def test_FR_DISC_028_another_schools_register_is_never_counted(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    other = S.cbse_school(admin_engine)
    _register(admin_engine, other)
    X.set_enabled(admin_engine, other.tenant_id, True)
    X.set_enabled(admin_engine, school.tenant_id, True)
    saved = _put(api, school.people["owner"], teacher_count_source="staff_register")
    assert saved.status_code == 200, saved.text
    assert saved.json()["from_schoolos"]["staff_by_category"]["table"] is None
    # Only disclosure editors read the draft.
    res = api.call(school.people["office_staff"], "GET", f"{BASE}/draft")
    assert res.status_code == 403
