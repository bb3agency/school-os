"""Join slips for chosen students of a section (US-2202 AC2; FR-MSG-111; F13; lead decision
D99, PO to confirm).

The join slip screen prints for a whole section or for students picked from it. The print link
stays a GET through the BFF (ids only in the URL, the API's own CSP): ``student_ids`` narrows
the section's slips to the chosen students. Every chosen student must be a student of that
section within the caller's reach (``messaging.optin.record``, scope); anything else is 404,
like a section out of reach. ``POST /messaging/join-slips`` takes the same pair. Synthetic data
only.
"""

from __future__ import annotations

import sys
import uuid
from typing import Any

import pytest
from sqlalchemy import Engine

M = sys.modules["sos_test_messaging_support"]
W = sys.modules["sos_test_api_world"]
MARKER = '<section class="slip"'

pytestmark = pytest.mark.db


def _get(api: Any, who: Any, section: uuid.UUID, students: list[uuid.UUID]) -> Any:
    return api.call(
        who,
        "GET",
        f"/api/v1/sections/{section}/join-slips",
        params={"categories": ["notices"], "student_ids": [str(s) for s in students]},
    )


def test_FR_MSG_111_slips_only_for_the_chosen_students_of_the_section(
    world: Any, send_school: Any, api: Any, admin_engine: Engine
) -> None:
    school = send_school
    nine_a = school.ids["section_9a"]
    first, _, first_mobile = M.guardian(school)
    second, _, _ = M.guardian(school)
    M.guardian(school)  # a third student of 9A who is not chosen
    office = school.people["office_staff"]

    one = _get(api, office, nine_a, [first])
    assert one.status_code == 200, one.text
    assert one.text.count(MARKER) == 1
    assert first_mobile is not None
    assert first_mobile not in one.text

    two = _get(api, office, nine_a, [first, second, first])  # repeats count once
    assert two.status_code == 200, two.text
    assert two.text.count(MARKER) == 2

    whole = api.call(
        office, "GET", f"/api/v1/sections/{nine_a}/join-slips", params={"categories": ["notices"]}
    )
    assert whole.status_code == 200, whole.text
    assert whole.text.count(MARKER) > 2

    events = W.audit_events(admin_engine, school.tenant_id, "messaging.join_slips.printed")
    assert any(e["summary"].get("count") == 2 for e in events)


def test_FR_MSG_111_a_student_outside_the_section_or_reach_is_not_found(
    world: Any, send_school: Any, api: Any
) -> None:
    school = send_school
    nine_a, nine_c = school.ids["section_9a"], school.ids["section_9c"]
    mine, _, _ = M.guardian(school)
    theirs, _, _ = M.guardian(school, section_key="section_9c")
    office = school.people["office_staff"]

    # A student of another section, even with one of this section: 404 (never a partial page).
    assert _get(api, office, nine_a, [theirs]).status_code == 404
    assert _get(api, office, nine_a, [mine, theirs]).status_code == 404
    assert _get(api, office, nine_a, [uuid.uuid4()]).status_code == 404

    # The class teacher of 9A prints for their own students only.
    teacher_9a = school.people["class_teacher"]
    assert _get(api, teacher_9a, nine_a, [mine]).status_code == 200
    assert _get(api, teacher_9a, nine_c, [theirs]).status_code == 404
    # No messaging.optin.record: 403; another school's member: the section does not exist.
    assert _get(api, school.people["teacher"], nine_a, [mine]).status_code == 403
    assert _get(api, world.person("office_admin"), nine_a, [mine]).status_code == 404


def test_FR_MSG_111_at_most_one_hundred_students_in_the_link(
    world: Any, send_school: Any, api: Any
) -> None:
    school = send_school
    many = [uuid.uuid4() for _ in range(101)]
    res = _get(api, school.people["office_staff"], school.ids["section_9a"], many)
    assert res.status_code == 422, res.text


def test_FR_MSG_111_post_takes_a_section_and_its_chosen_students(
    world: Any, send_school: Any, api: Any
) -> None:
    school = send_school
    nine_a = school.ids["section_9a"]
    first, _, _ = M.guardian(school)
    theirs, _, _ = M.guardian(school, section_key="section_9c")
    office = school.people["office_staff"]
    ok = api.call(
        office,
        "POST",
        "/api/v1/messaging/join-slips",
        json={"section_id": str(nine_a), "student_ids": [str(first)], "categories": ["notices"]},
    )
    assert ok.status_code == 200, ok.text
    assert ok.text.count(MARKER) == 1
    outside = api.call(
        office,
        "POST",
        "/api/v1/messaging/join-slips",
        json={"section_id": str(nine_a), "student_ids": [str(theirs)], "categories": ["notices"]},
    )
    assert outside.status_code == 404, outside.text
