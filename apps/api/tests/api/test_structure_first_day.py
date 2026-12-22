"""Setting up the year in one go (wave N1; FR-FIT-109, FR-FIT-110). Synthetic data only."""

from __future__ import annotations

import sys
import uuid
from typing import Any

import pytest
from sqlalchemy import Engine, text

pytestmark = pytest.mark.db
W = sys.modules["sos_test_api_world"]


@pytest.fixture
def school(api: Any, admin_engine: Engine) -> Any:
    tid = W.provision_school()
    s = W.School(tid)
    s.people["owner"] = W.add_member(admin_engine, tid, ["owner"])
    s.people["office_admin"] = W.add_member(admin_engine, tid, ["office_admin"])
    s.people["office_staff"] = W.add_member(admin_engine, tid, ["office_staff"])
    return s


def _year(api: Any, who: Any, first: int, **extra: Any) -> str:
    res = api.call(
        who,
        "POST",
        "/api/v1/academic-years",
        json={
            "label": f"{first}-{(first + 1) % 100:02d}",
            "starts_on": f"{first}-06-12",
            "ends_on": f"{first + 1}-04-23",
            **extra,
        },
    )
    assert res.status_code == 201, res.text
    return str(res.json()["id"])


def _classes(api: Any, who: Any, **body: Any) -> list[dict[str, Any]]:
    res = api.call(who, "POST", "/api/v1/classes/defaults", json=body)
    assert res.status_code == 200, res.text
    return list(res.json()["data"])


def _several(api: Any, who: Any, **body: Any) -> Any:
    return api.call(who, "POST", "/api/v1/sections/several", json=body)


def test_FR_FIT_110_only_the_classes_the_school_has_in_its_own_words(school: Any, api: Any) -> None:
    admin = school.people["office_admin"]
    classes = _classes(api, admin, first="LKG", last="X", names="ordinal")
    assert [c["display_en"] for c in classes[:3]] == ["LKG", "UKG", "1st Class"]
    assert (classes[-1]["code"], classes[-1]["display_en"]) == ("X", "10th Class")
    # Adding the rest later leaves the school's own names as they are.
    again = _classes(api, admin, names="number")
    assert len(again) == 15
    assert {c["code"]: c["display_en"] for c in again}["X"] == "10th Class"
    for body in ({"first": "ZZ"}, {"first": "X", "last": "I"}):
        res = api.call(admin, "POST", "/api/v1/classes/defaults", json=body)
        assert res.status_code == 422, res.text


def test_FR_FIT_109_many_sections_at_once(school: Any, api: Any, admin_engine: Engine) -> None:
    admin = school.people["office_admin"]
    year = _year(api, admin, 2026, is_current=True)
    classes = _classes(api, admin, first="I", last="X")
    ids = [c["id"] for c in classes]
    res = _several(api, admin, academic_year_id=year, class_ids=ids, names=["A", "B", "Rose"])
    assert res.status_code == 201, res.text
    assert len(res.json()["created"]) == 30
    assert res.json()["existing"] == 0
    # Sent again with one more name: only what is missing is added ("rose" is there already).
    res = _several(api, admin, academic_year_id=year, class_ids=ids[:2], names=["rose", "C"])
    assert [s["name"] for s in res.json()["created"]] == ["C", "C"]
    assert res.json()["existing"] == 2
    actions = [e["action"] for e in W.audit_events(admin_engine, school.tenant_id)]
    assert actions.count("section.created") == 32


def test_FR_FIT_109_next_year_gets_this_years_sections(school: Any, api: Any) -> None:
    admin = school.people["office_admin"]
    owner = school.people["owner"]
    year = _year(api, admin, 2026, is_current=True)
    classes = _classes(api, admin, first="IX", last="X")
    res = api.call(
        admin,
        "POST",
        "/api/v1/sections",
        json={
            "academic_year_id": year,
            "class_id": classes[0]["id"],
            "name": "A",
            "class_teacher_membership_id": str(owner.membership_id),
        },
    )
    assert res.status_code == 201, res.text
    _several(api, admin, academic_year_id=year, class_ids=[classes[1]["id"]], names=["A", "B"])
    nxt = _year(api, admin, 2027)
    res = _several(api, admin, academic_year_id=nxt, copy_from_year_id=year)
    assert res.status_code == 201, res.text
    assert sorted(s["name"] for s in res.json()["created"]) == ["A", "A", "B"]
    assert {s["class_teacher_membership_id"] for s in res.json()["created"]} == {None}
    again = _several(api, admin, academic_year_id=nxt, copy_from_year_id=year)
    assert (again.json()["created"], again.json()["existing"]) == ([], 3)


def test_FR_FIT_109_refusals(school: Any, api: Any, admin_engine: Engine) -> None:
    admin = school.people["office_admin"]
    year = _year(api, admin, 2026)
    ids = [c["id"] for c in _classes(api, admin, first="X", last="X")]
    ok = {"academic_year_id": year, "class_ids": ids, "names": ["A"]}
    assert _several(api, school.people["office_staff"], **ok).status_code == 403
    for bad in (
        {"academic_year_id": year},
        {"academic_year_id": year, "class_ids": ids},
        {**ok, "copy_from_year_id": year},
        {**ok, "names": ["A", "a"]},
    ):
        assert _several(api, admin, **bad).status_code == 422, bad
    # Another school's year or class.
    other = W.School(W.provision_school())
    other.people["owner"] = W.add_member(admin_engine, other.tenant_id, ["owner"])
    foreign = _year(api, other.people["owner"], 2026)
    assert _several(api, admin, **{**ok, "academic_year_id": foreign}).status_code == 404
    res = _several(api, admin, academic_year_id=year, copy_from_year_id=foreign)
    assert res.status_code == 404
    archived = api.call(
        admin, "POST", f"/api/v1/academic-years/{year}/archive", headers={"If-Match": 'W/"1"'}
    )
    assert archived.status_code == 200, archived.text
    assert _several(api, admin, **ok).status_code == 409


def test_FR_DDA_138_two_sections_never_differ_only_in_capitals(school: Any, api: Any) -> None:
    """ "A" and "a" are one section to an import and to "add many sections": the single add and
    the rename refuse the second spelling too."""
    admin = school.people["office_admin"]
    year = _year(api, admin, 2026)
    class_id = _classes(api, admin, first="X", last="X")[0]["id"]

    def add(name: str) -> Any:
        body = {"academic_year_id": year, "class_id": class_id, "name": name}
        return api.call(admin, "POST", "/api/v1/sections", json=body)

    first = add("A")
    assert first.status_code == 201, first.text
    again = add("a")
    assert again.status_code == 409, again.text
    assert again.json()["code"] == "duplicate"
    other = add("B")
    assert other.status_code == 201, other.text

    def rename(section: Any, name: str) -> Any:
        return api.call(
            admin,
            "PATCH",
            f"/api/v1/sections/{section.json()['id']}",
            json={"name": name},
            headers={"If-Match": section.headers["etag"]},
        )

    taken = rename(other, "a")
    assert taken.status_code == 409, taken.text
    assert taken.json()["code"] == "duplicate"
    # Its own name in other capitals is a correction, not a second section.
    fixed = rename(first, "a")
    assert fixed.status_code == 200, fixed.text
    assert fixed.json()["name"] == "a"


def test_FR_DDA_202_last_years_two_spellings_do_not_stop_the_copy(
    school: Any, api: Any, admin_engine: Engine
) -> None:
    """A school that already has "A" and "a" (added before FR-DDA-138) copies last year's
    sections: the class gets one of the two, and every other class gets its sections."""
    admin = school.people["office_admin"]
    year = _year(api, admin, 2026, is_current=True)
    classes = _classes(api, admin, first="IX", last="X")
    _several(api, admin, academic_year_id=year, class_ids=[c["id"] for c in classes], names=["A"])
    with admin_engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO core.sections (id, tenant_id, academic_year_id, class_id, name) "
                "VALUES (:i, :t, :y, :c, 'a')"
            ),
            {"i": uuid.uuid4(), "t": school.tenant_id, "y": year, "c": classes[0]["id"]},
        )
    nxt = _year(api, admin, 2027)
    res = _several(api, admin, academic_year_id=nxt, copy_from_year_id=year)
    assert res.status_code == 201, res.text
    assert len(res.json()["created"]) == 2
    assert res.json()["existing"] == 1
