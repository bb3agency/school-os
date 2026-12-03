"""``POST /students/search`` over HTTP: personal data in the body, never in the URL
(SEC-008, FR-STU-010, US-301, US-302; invariants 2, 3 and 5). Synthetic data only."""

from __future__ import annotations

import sys
import uuid
from typing import Any

import pytest
from sqlalchemy import Engine

pytestmark = pytest.mark.db
SW = sys.modules["sos_test_student_world"]
W = SW.W
GET = "/api/v1/students"
SEARCH = "/api/v1/students/search"


def _ids(res: Any) -> list[str]:
    assert res.status_code == 200, res.text
    return [item["id"] for item in res.json()["data"]]


def _admission_no(api: Any, who: Any, student_id: uuid.UUID) -> str:
    res = api.call(who, "GET", f"{GET}/{student_id}")
    assert res.status_code == 200, res.text
    value = res.json()["admission_no"]
    assert value
    return str(value)


def test_SEC_008_search_sends_names_in_the_body_not_the_url(
    world: Any, api: Any, shared: dict[str, Any]
) -> None:
    res = api.call(
        world.person("office_admin"), "POST", SEARCH, json={"query": "Synthetica Venkata"}
    )
    assert str(shared["s9a"]) in _ids(res)
    assert res.request.url.query == b""
    assert b"Synthetica" not in res.request.url.raw_path
    assert "Deprecation" not in res.headers


@pytest.mark.parametrize(
    "filters",
    [
        {},
        {"query": "synthetica"},
        {"query": "Synthetica Venkata"},
        {"query": "9a"},
        {"query": "synthetica ramana"},  # parent name
        {"status": "active"},
        {"section_key": "section_9a"},
        {"class_key": "class_ix"},
        {"query": "synthetica", "section_key": "section_9c"},
    ],
    ids=lambda f: ",".join(sorted(f)) or "none",
)
@pytest.mark.parametrize("role", ["owner", "class_teacher", "teacher"])
def test_FR_STU_010_post_search_matches_get(
    world: Any, api: Any, shared: dict[str, Any], filters: dict[str, Any], role: str
) -> None:
    """Same filters, same scope (SEC-015), same results as the deprecated GET."""
    params: dict[str, Any] = {k: v for k, v in filters.items() if not k.endswith("_key")}
    if "section_key" in filters:
        params["section_id"] = str(world.a.ids[filters["section_key"]])
    if "class_key" in filters:
        params["class_id"] = str(world.a.ids[filters["class_key"]])
    who = world.person(role)
    via_get = _ids(api.call(who, "GET", GET, params={**params, "limit": 200}))
    via_post = _ids(api.call(who, "POST", SEARCH, json={**params, "limit": 200}))
    assert via_post == via_get


def test_FR_STU_010_post_search_by_admission_number(world: Any, api: Any) -> None:
    number = f"SYN{uuid.uuid4().hex[:8].upper()}"
    sid = SW.create(
        world.a, name="Synthetica Admission Search", section_key="section_9c", admission_no=number
    )
    who = world.person("office_admin")
    assert _admission_no(api, who, sid) == number
    by_filter = _ids(api.call(who, "POST", SEARCH, json={"admission_no": number}))
    assert by_filter == [str(sid)]
    by_query = _ids(api.call(who, "POST", SEARCH, json={"query": number}))
    assert str(sid) in by_query
    via_get = _ids(api.call(who, "GET", GET, params={"admission_no": number}))
    assert via_get == by_filter
    # Scope still applies: the class teacher of 9A does not see a 9C student by number.
    teacher = world.person("class_teacher")
    assert _ids(api.call(teacher, "POST", SEARCH, json={"admission_no": number})) == []


def _pages(api: Any, who: Any, body: dict[str, Any], pages: int) -> tuple[list[str], str | None]:
    """Follow ``next_cursor`` one row at a time for at most ``pages`` pages."""
    seen: list[str] = []
    cursor: str | None = None
    for _ in range(pages):
        page_body = {**body, "limit": 1} | ({"cursor": cursor} if cursor else {})
        res = api.call(who, "POST", SEARCH, json=page_body)
        page = _ids(res)
        assert len(page) <= 1
        seen.extend(page)
        cursor = res.json()["next_cursor"]
        if cursor is None:
            break
    return seen, cursor


def test_FR_STU_010_post_search_cursor_pages_like_get(
    world: Any, api: Any, shared: dict[str, Any]
) -> None:
    """Cursor pages follow the ranked list.

    School A is session-wide: in a full run the other suites have added well over 60
    "Synthetica" students by the time this runs. Paging through all of them one row at a time
    took one request per student and ran into the per-person search budget (60 a minute,
    ``rate_limits.yaml``; 429), and past 200 the reference list itself was cut short; alone,
    the school held a handful and it passed. So: a fixed-size prefix of the shared list, and
    the page-to-the-end check on three students only this test can match (a unique
    admission-number prefix)."""
    who = world.person("owner")
    everything = _ids(api.call(who, "POST", SEARCH, json={"query": "synthetica", "limit": 200}))
    assert len(everything) >= 3
    take = min(len(everything), 10)
    seen, _ = _pages(api, who, {"query": "synthetica"}, take)
    assert seen == everything[:take]
    # The digit makes it an admission number to the search, whatever the random letters are.
    prefix = f"PG1{uuid.uuid4().hex[:6].upper()}"
    for n in range(3):
        SW.create(
            world.a, name="Synthetica Cursor Page", section_key="section_9c",
            admission_no=f"{prefix}{n}",
        )  # fmt: skip
    mine = _ids(api.call(who, "POST", SEARCH, json={"query": prefix, "limit": 200}))
    assert len(mine) == 3
    seen, cursor = _pages(api, who, {"query": prefix}, len(mine) + 1)
    assert (seen, cursor) == (mine, None)
    bad = api.call(who, "POST", SEARCH, json={"query": "synthetica", "cursor": "not-a-cursor"})
    assert bad.status_code == 422


@pytest.mark.parametrize(
    "body",
    [
        {"limit": 0},
        {"limit": 201},
        {"query": "x" * 201},
        {"admission_no": "1" * 33},
        {"status": "expelled"},
        {"section_id": "not-a-uuid"},
        {"name": "Synthetica"},  # unknown fields are refused, not ignored
    ],
)
def test_FR_STU_010_post_search_validates_the_body(world: Any, api: Any, body: Any) -> None:
    res = api.call(world.person("office_admin"), "POST", SEARCH, json=body)
    assert res.status_code == 422, res.text


def test_SEC_003_post_search_needs_student_read_basic(
    world: Any, api: Any, admin_engine: Engine
) -> None:
    nobody = W.add_member(admin_engine, world.a.tenant_id, [])
    res = api.call(nobody, "POST", SEARCH, json={"query": "synthetica"})
    assert res.status_code == 403
    assert "Synthetica" not in res.text
    anonymous = api.client.post(SEARCH, json={"query": "synthetica"})
    assert anonymous.status_code == 401


def test_SEC_001_post_search_never_reaches_other_school(
    world: Any, api: Any, shared: dict[str, Any]
) -> None:
    owner = world.person("owner")
    for body in (
        {"query": "Synthetica Other School"},
        {"query": "synthetica guardian b"},
        {"section_id": str(world.b.ids["section_9a"])},
    ):
        got = _ids(api.call(owner, "POST", SEARCH, json={**body, "limit": 200}))
        assert str(shared["b_sb"]) not in got, body
    other_section = _ids(
        api.call(owner, "POST", SEARCH, json={"section_id": str(world.b.ids["section_9a"])})
    )
    assert other_section == []
    # A member of school A cannot switch into school B, whatever the method.
    via_get = api.call(owner, "GET", GET, tenant=world.b.tenant_id)
    via_post = api.call(owner, "POST", SEARCH, json={}, tenant=world.b.tenant_id)
    assert via_post.status_code == via_get.status_code
    assert via_post.status_code in (403, 404)
    assert "Synthetica Other School" not in via_post.text


def test_SEC_008_get_search_by_name_is_deprecated(world: Any, api: Any) -> None:
    who = world.person("office_admin")
    named = api.call(who, "GET", GET, params={"query": "synthetica"})
    assert named.status_code == 200
    assert named.headers["Deprecation"].startswith("@")
    assert "/api/v1/students/search" in named.headers["Link"]
    listing = api.call(who, "GET", GET, params={"status": "active"})
    assert listing.status_code == 200
    assert "Deprecation" not in listing.headers


@pytest.mark.parametrize("depth", [500, 100_000])
def test_NFR_SEC_009_a_deeply_nested_body_is_refused_not_a_500(
    world: Any, api: Any, depth: int
) -> None:
    """The Aadhaar scan of the student routes reads the raw body before FastAPI does."""
    res = api.call(
        world.person("owner"),
        "POST",
        SEARCH,
        content=b'{"a":' * depth + b"1" + b"}" * depth,
        headers={"Content-Type": "application/json"},
    )
    assert res.status_code in (400, 422), res.text[:300]


def test_FR_FIT_120_a_whole_mobile_number_finds_the_children(world: Any, api: Any) -> None:
    """The office types the caller's number: every child of that guardian, exact match only, for
    those who may see guardians' numbers and only in their sections."""
    phone = f"9{uuid.uuid4().int % 10**9:09d}"
    here = SW.create(world.a, name="Synthetica Phone Nine", section_key="section_9a")
    there = SW.create(world.a, name="Synthetica Phone Ten", section_key="section_10a")
    for sid in (here, there):
        SW.add_guardian(world.a, sid, full_name="Synthetic Father", phone=phone)
    admin = world.person("office_admin")
    for text in (phone, f"+91 {phone[:5]} {phone[5:]}", f"0{phone}"):
        res = api.call(admin, "POST", SEARCH, json={"query": text})
        assert set(_ids(res)) == {str(here), str(there)}, text
        assert {row["match"]["field"] for row in res.json()["data"]} == {"guardian_phone"}
        assert phone not in res.text
    # Not a part of a number, and not another number.
    assert _ids(api.call(admin, "POST", SEARCH, json={"query": phone[:9]})) == []
    # The class teacher of 9-A: their own section's child only.
    teacher = world.person("class_teacher")
    assert _ids(api.call(teacher, "POST", SEARCH, json={"query": phone})) == [str(here)]
    # Without student.read_sensitive nobody learns whose number it is.
    assert _ids(api.call(world.person("office_staff"), "POST", SEARCH, json={"query": phone})) == []
    # Another school's children are never found.
    other = api.call(world.b.people["owner"], "POST", SEARCH, json={"query": phone})
    assert _ids(other) == []
