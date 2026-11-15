"""CBSE disclosure teacher counts from the staff register (wave F9; US-4501; FR-DISC-020..023;
lead default: memberships). Real database (RLS), synthetic data only."""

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


def _teaching(admin: Engine, school: Any, n: int) -> None:
    for i in range(n):
        X.add_person(
            admin,
            school,
            full_name=f"Synthetic Teacher {i}",
            designation="TGT",
            category="teaching",
            works_with_children=True,
            phone=f"90000002{i:02d}",
        )


def test_FR_DISC_020_memberships_stay_the_default(api: Any, school: Any) -> None:
    body = api.call(school.people["owner"], "GET", f"{BASE}/draft").json()
    assert body["teacher_count_source"] == "memberships"
    assert body["teacher_count_source_used"] == "memberships"
    assert body["staff_register_on"] is False
    assert body["from_schoolos"]["teachers_total"]["value"] == "2"
    saved = _put(api, school.people["owner"])
    assert saved.status_code == 200, saved.text
    assert saved.json()["teacher_count_source"] == "memberships"


def test_FR_DISC_021_the_register_needs_to_be_on(api: Any, school: Any) -> None:
    res = _put(api, school.people["owner"], teacher_count_source="staff_register")
    assert res.status_code == 422, res.text
    assert res.json()["errors"][0]["code"] == "staff_register_off"


def test_FR_DISC_022_counts_come_from_the_register_when_chosen(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    _teaching(admin_engine, school, 3)
    X.add_person(admin_engine, school)  # a driver: not a teacher
    X.set_enabled(admin_engine, school.tenant_id, True)
    owner = school.people["owner"]
    saved = _put(api, owner, teacher_count_source="staff_register")
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body["teacher_count_source"] == "staff_register"
    assert body["teacher_count_source_used"] == "staff_register"
    assert body["staff_register_on"] is True
    assert body["from_schoolos"]["teachers_total"]["value"] == "3"
    assert "Synthetic Teacher" not in saved.text  # counts only
    events = S.W.audit_events(admin_engine, school.tenant_id, "disclosure.draft_saved")
    assert events[-1]["summary"]["teacher_count_source"] == "staff_register"
    # A save without the field keeps the choice.
    again = _put(api, owner)
    assert again.json()["teacher_count_source"] == "staff_register"
    published = S.publish(api, owner)
    assert published.status_code == 201, published.text
    events = S.W.audit_events(admin_engine, school.tenant_id, "disclosure.published")
    assert events[-1]["summary"]["teacher_count_source"] == "staff_register"


def test_FR_DISC_023_a_register_switched_off_falls_back_to_memberships(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    _teaching(admin_engine, school, 4)
    X.set_enabled(admin_engine, school.tenant_id, True)
    owner = school.people["owner"]
    assert _put(api, owner, teacher_count_source="staff_register").status_code == 200
    X.set_enabled(admin_engine, school.tenant_id, False)
    body = api.call(owner, "GET", f"{BASE}/draft").json()
    assert body["teacher_count_source"] == "staff_register"
    assert body["teacher_count_source_used"] == "memberships"
    assert body["from_schoolos"]["teachers_total"]["value"] == "2"
