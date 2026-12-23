"""GET /me names the permissions held only for some classes, so the screens offer only those
classes (FR-DDA-366; FR-IAM-040)."""

from __future__ import annotations

import sys
from typing import Any

import pytest
from sqlalchemy import Engine

pytestmark = pytest.mark.db
W = sys.modules["sos_test_api_world"]


def test_FR_DDA_366_me_names_the_permissions_held_only_for_some_classes(
    world: Any, api: Any, admin_engine: Engine
) -> None:
    s = W.School(W.provision_school())
    s.people["owner"] = W.add_member(admin_engine, s.tenant_id, ["owner"])
    W.build_structure(s, s.people["owner"])
    section = s.ids["section_9a"]
    both = W.add_member(
        admin_engine,
        s.tenant_id,
        ["exam_coordinator", "class_teacher"],
        scopes=[("section", section)],
    )
    me = api.call(both, "GET", "/api/v1/me").json()
    # Attendance comes from the class teacher role alone; the student list from both.
    assert "attendance.read" in me["scoped_permissions"]
    assert "student.read_basic" not in me["scoped_permissions"]
    assert set(me["scoped_permissions"]) < set(me["permissions"])
    # What /me says is what the API does: the other section's attendance is not theirs.
    other = next(v for k, v in s.ids.items() if k.startswith("section_") and v != section)
    assert api.call(both, "GET", f"/api/v1/sections/{other}/attendance").status_code == 404
    assert api.call(both, "GET", f"/api/v1/sections/{section}/attendance").status_code == 200

    owner = api.call(s.people["owner"], "GET", "/api/v1/me").json()
    assert owner["scoped_permissions"] == []
