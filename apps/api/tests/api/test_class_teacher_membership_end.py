"""A section's class teacher whose membership ended (FR-TEN-014, lead decision D96; FR-IAM-014,
SEC-015, invariants 3 and 7). Synthetic data only.

Removing a member unlinks them as class teacher of the live sections in the same transaction,
audited as a structure change; sections of an ended year keep the link as history. A suspension
keeps the link (readers skip inactive members). The link never gives section scope: a member who
used to be a section's class teacher reaches it only through their own membership scopes.
"""

from __future__ import annotations

import datetime as dt
import sys
import uuid
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.core.db import tenant_session
from app.tenancy import service as tenancy
from app.tenancy.schemas import SectionCreate, SectionUpdate

pytestmark = pytest.mark.db
W = sys.modules["sos_test_api_world"]
USERS = "/api/v1/users"


def _status(api: Any, who: Any, user_id: uuid.UUID, status: str) -> Any:
    etag = api.call(who, "GET", f"{USERS}/{user_id}").headers["ETag"]
    return api.call(
        who, "PATCH", f"{USERS}/{user_id}", json={"status": status}, headers={"If-Match": etag}
    )


def _link(school: Any, actor: Any, section_id: uuid.UUID, membership_id: uuid.UUID) -> None:
    with tenant_session(school.tenant_id, actor.user_id) as db:
        section = tenancy.get_section(db, section_id)
        tenancy.update_section(
            db,
            section_id,
            SectionUpdate(class_teacher_membership_id=membership_id),
            expected_version=section.version,
        )


def _teacher_of(admin: Engine, section_id: uuid.UUID) -> uuid.UUID | None:
    with admin.connect() as c:
        found: uuid.UUID | None = c.execute(
            text("SELECT class_teacher_membership_id FROM core.sections WHERE id = :s"),
            {"s": section_id},
        ).scalar_one()
    return found


@pytest.fixture
def school(world: Any, admin_engine: Engine) -> Any:
    """A school of its own: 9A (current year) and 9A of the ended 2025-26 year, both with the
    same class teacher, who holds the class_teacher role scoped to the current 9A."""
    s = W.School(W.provision_school())
    s.people["owner"] = W.add_member(admin_engine, s.tenant_id, ["owner"])
    W.build_structure(s, s.people["owner"])
    with tenant_session(s.tenant_id, s.people["owner"].user_id) as db:
        old = tenancy.create_section(
            db,
            SectionCreate(academic_year_id=s.ids["old_year"], class_id=s.ids["class_ix"], name="A"),
        )
    s.ids["old_9a"] = old.id
    s.people["ct"] = W.add_member(
        admin_engine,
        s.tenant_id,
        ["class_teacher"],
        scopes=[("section", s.ids["section_9a"])],
    )
    for key in ("section_9a", "old_9a"):
        _link(s, s.people["owner"], s.ids[key], s.people["ct"].membership_id)
    return s


def test_FR_TEN_014_removing_a_member_unlinks_live_sections_audited(
    school: Any, api: Any, admin_engine: Engine
) -> None:
    ct = school.people["ct"]
    assert _status(api, school.people["owner"], ct.user_id, "removed").status_code == 200
    assert _teacher_of(admin_engine, school.ids["section_9a"]) is None
    # 2025-26 has ended: who was the class teacher then stays recorded.
    assert _teacher_of(admin_engine, school.ids["old_9a"]) == ct.membership_id
    events = [
        e
        for e in W.audit_events(admin_engine, school.tenant_id, "section.class_teacher_assigned")
        if e["resource_id"] == school.ids["section_9a"]
    ]
    assert events[-1]["summary"] == {"membership_id": None, "reason": "membership_ended"}
    updated = [
        e
        for e in W.audit_events(admin_engine, school.tenant_id, "section.updated")
        if e["resource_id"] == school.ids["section_9a"]
    ]
    assert updated[-1]["summary"] == {"fields": ["class_teacher_membership_id"]}
    res = api.call(school.people["owner"], "GET", f"/api/v1/sections/{school.ids['section_9a']}")
    assert res.status_code == 200, res.text
    assert res.json()["class_teacher_membership_id"] is None


def test_FR_TEN_014_suspending_keeps_the_link(school: Any, api: Any, admin_engine: Engine) -> None:
    ct = school.people["ct"]
    assert _status(api, school.people["owner"], ct.user_id, "suspended").status_code == 200
    assert _teacher_of(admin_engine, school.ids["section_9a"]) == ct.membership_id


def test_FR_TEN_014_SEC_015_former_class_teacher_gets_no_section_reach(
    school: Any, api: Any, admin_engine: Engine
) -> None:
    """A class teacher moved to 9C (scope changed) is still linked to 9A: 404 on 9A, as for a
    random section. Once removed, they are refused everywhere."""
    ct = school.people["ct"]
    moved = W.add_member(
        admin_engine,
        school.tenant_id,
        ["class_teacher"],
        scopes=[("section", school.ids["section_9c"])],
    )
    _link(school, school.people["owner"], school.ids["section_10a"], moved.membership_id)
    for suffix in ("/attendance", "/absence-replies"):
        params = {"on_date": dt.date(2026, 7, 1).isoformat()}
        hidden = api.call(
            moved, "GET", f"/api/v1/sections/{school.ids['section_10a']}{suffix}", params=params
        )
        random = api.call(moved, "GET", f"/api/v1/sections/{uuid.uuid4()}{suffix}", params=params)
        assert hidden.status_code == random.status_code == 404, (suffix, hidden.text)
    own = api.call(moved, "GET", f"/api/v1/sections/{school.ids['section_9c']}/attendance")
    assert own.status_code == 200, own.text

    before = api.call(ct, "GET", f"/api/v1/sections/{school.ids['section_9a']}/attendance")
    assert before.status_code == 200, before.text
    assert _status(api, school.people["owner"], ct.user_id, "removed").status_code == 200
    after = api.call(ct, "GET", f"/api/v1/sections/{school.ids['section_9a']}/attendance")
    assert after.status_code in (401, 403), after.text
