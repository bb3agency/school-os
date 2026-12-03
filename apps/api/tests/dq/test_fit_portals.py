"""Wave N1, the weeks before the portals close (docs/03 §3.129, FR-FIT-063..FR-FIT-072).

Findings worked through quickly, the class teacher's list, what a parent takes to the Aadhaar
centre, and the 2026-27 configuration. Synthetic data only.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import importlib.util
import itertools
import sys
import uuid
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.core.errors import NotFound
from app.core.redaction import verhoeff_check_digit
from app.dq import calendar, checks, class_list_page, engine
from app.dq import readiness as rd
from app.dq import service as dq
from app.dq.fix_letters import load_fix_letter_config
from app.dq.matching import has_title
from app.dq.profiles import load_profiles
from app.dq.schemas import BulkWaiveIn, FindingItemIn, WaiveIn

pytestmark = pytest.mark.db
DS = sys.modules["sos_test_dq_support"]
BASE = "/api/v1/dq/findings"
SSC = "/api/v1/dq/readiness/bseap-ssc-2027"


@pytest.fixture(autouse=True)
def _keys(keyring: None) -> None:
    return None


def _no_surname(school: Any, section_key: str = "section_9a") -> uuid.UUID:
    """A student whose Aadhaar leaves out the surname, checked: one DQ-001 finding (PARTIAL)."""
    name = DS.unique_name("Pothula Sai")
    given = name.split(maxsplit=1)[1]
    sid: uuid.UUID = DS.student(
        school, name=name, section_key=section_key, extra=DS.aadhaar(name=given)
    )
    DS.run(school, sid)
    return sid


def _item(row: dict[str, Any], version: int | None = None) -> dict[str, Any]:
    return {"id": str(row["id"]), "version": version or row["version"]}


# --- FR-FIT-063: an update never brings accepted problems back -----------------------------------


def test_FR_FIT_063_a_waiver_holds_when_only_the_words_for_it_change(
    world: Any, admin_engine: Engine
) -> None:
    sid = _no_surname(world.a)
    row = DS.one(admin_engine, sid, "DQ-001")
    assert (row["match_class"], row["severity"]) == ("PARTIAL", "medium")
    DS.call(world.a, dq.waive_finding, row["id"], WaiveIn(reason="Same child"))
    # As an older SchoolOS stored it: "the names are different", a blocker.
    with admin_engine.begin() as c:
        c.execute(
            text(
                "UPDATE sis.dq_findings SET match_class = 'DIFFERENT', severity = 'blocker', "
                "conflict_hash = repeat('0', 64) WHERE id = :i"
            ),
            {"i": row["id"]},
        )
    DS.run(world.a, sid)
    after = DS.one(admin_engine, sid, "DQ-001")
    assert (after["status"], after["match_class"]) == ("waived", "PARTIAL")
    assert after["waived_reason"] == "Same child"


def test_FR_FIT_063_a_new_value_or_a_more_serious_problem_is_a_new_conflict() -> None:
    def cols(severity: str, *ids: str) -> dict[str, Any]:
        return {
            "severity": severity,
            "conflict_hash": uuid.uuid4().hex,
            "details": {"values": [{"value_id": i} for i in ids]},
        }

    stored: Any = cols("medium", "a", "b")
    assert engine.waiver_covers(stored, cols("medium", "b", "a"))
    assert engine.waiver_covers(stored, cols("low", "a", "b"))
    assert not engine.waiver_covers(stored, cols("high", "a", "b"))
    assert not engine.waiver_covers(stored, cols("medium", "a", "c"))
    assert not engine.waiver_covers(cols("medium"), cols("medium"))  # type: ignore[arg-type]


# --- FR-FIT-064: the list as a clerk works through it --------------------------------------------


def test_FR_FIT_064_one_kind_of_name_difference_one_student_at_a_time(world: Any, api: Any) -> None:
    who = world.person("exam_coordinator")
    first, second = _no_surname(world.a), DS.conflict_student(world.a)
    DS.run(world.a, second)
    section = str(world.a.ids["section_9a"])

    def listed(**params: Any) -> list[dict[str, Any]]:
        res = api.call(who, "GET", BASE, params={"section_id": section, "limit": 100, **params})
        assert res.status_code == 200, res.text
        items: list[dict[str, Any]] = res.json()["data"]
        return items

    partial = listed(match_class="PARTIAL")
    assert str(first) in {i["student"]["id"] for i in partial}
    assert {i["match_class"] for i in partial} == {"PARTIAL"}
    assert "leaves out part of the name" in partial[0]["match_explanation"]["en"]
    assert all(i["student"]["class_section"] == "IX-A" for i in partial)

    ordered = [i["student"]["id"] for i in listed(order="student")]
    changes = sum(a != b for a, b in itertools.pairwise(ordered))
    assert changes == len(set(ordered)) - 1  # every child's problems stand together
    assert api.call(who, "GET", BASE, params={"match_class": "EXACT"}).status_code == 422
    assert api.call(who, "GET", BASE, params={"order": "name"}).status_code == 422


# --- FR-FIT-065: many at once --------------------------------------------------------------------


def test_FR_FIT_065_accept_several_with_one_reason(
    world: Any, api: Any, admin_engine: Engine
) -> None:
    office = world.person("office_admin")
    rows = [DS.one(admin_engine, _no_surname(world.a), "DQ-001") for _ in range(3)]
    body: dict[str, Any] = {
        "items": [_item(r) for r in rows],
        "reason": "Same child: no surname on Aadhaar",
    }
    # One of them was changed by someone else meanwhile: skipped, the others are done.
    body["items"][2]["version"] += 5
    stale = api.call(office, "POST", f"{BASE}/waive", json=body, auth_age_s=301)
    assert (stale.status_code, stale.json()["code"]) == (428, "step_up_required")
    staff = api.call(world.person("office_staff"), "POST", f"{BASE}/waive", json=body)
    assert staff.status_code == 403
    done = api.call(office, "POST", f"{BASE}/waive", json=body)
    assert (done.status_code, done.json()) == (200, {"done": 2, "skipped": 1})
    after = [DS.one_by_id(admin_engine, r["id"]) for r in rows]
    assert [r["status"] for r in after] == ["waived", "waived", "open"]
    with admin_engine.connect() as c:
        audits = c.execute(
            text(
                "SELECT resource_id, summary FROM audit.events "
                "WHERE action = 'dq.finding.waived' AND resource_id = ANY(:ids)"
            ),
            {"ids": [str(r["id"]) for r in rows]},
        ).all()
    assert len(audits) == 2  # one entry per finding, not one per press
    assert all("reason" not in a.summary for a in audits)


def test_FR_FIT_065_resolve_several_with_one_note(
    world: Any, api: Any, admin_engine: Engine
) -> None:
    ids = [DS.high_finding(world.a) for _ in range(2)]
    items = [_item(DS.one_by_id(admin_engine, i)) for i in ids]
    body = {"items": items, "note": "Checked the admission register"}
    who = world.person("office_staff")
    assert (
        api.call(world.person("class_teacher"), "POST", f"{BASE}/resolve", json=body).status_code
        == 403
    )
    done = api.call(who, "POST", f"{BASE}/resolve", json=body)
    assert (done.status_code, done.json()) == (200, {"done": 2, "skipped": 0})
    again = api.call(who, "POST", f"{BASE}/resolve", json=body)
    assert again.json() == {"done": 0, "skipped": 2}


def test_FR_FIT_065_blockers_other_schools_and_other_classes_change_nothing(
    world: Any, api: Any, admin_engine: Engine
) -> None:
    office = world.person("office_admin")
    mine = DS.one(admin_engine, _no_surname(world.a), "DQ-001")

    def refused(other: uuid.UUID, status: int) -> None:
        row = DS.one_by_id(admin_engine, other)
        body = {"items": [_item(mine), _item(row)], "reason": "Same child"}
        res = api.call(office, "POST", f"{BASE}/waive", json=body)
        assert res.status_code == status, res.text
        assert DS.one_by_id(admin_engine, mine["id"])["status"] == "open"

    refused(DS.blocker_finding(world.a), 422)
    foreign = _no_surname(world.b)
    refused(DS.one(admin_engine, foreign, "DQ-001")["id"], 404)
    unknown = api.call(
        office,
        "POST",
        f"{BASE}/waive",
        json={"items": [{"id": str(uuid.uuid4()), "version": 1}], "reason": "Same child"},
    )
    assert unknown.status_code == 404

    digits = "45678901234"
    for reason in ("  ", digits + verhoeff_check_digit(digits)):
        res = api.call(
            office, "POST", f"{BASE}/waive", json={"items": [_item(mine)], "reason": reason}
        )
        assert res.status_code == 422
    twice = {"items": [_item(mine), _item(mine)], "reason": "Same child"}
    assert api.call(office, "POST", f"{BASE}/waive", json=twice).status_code == 422


def test_FR_FIT_065_scoped_roles_decide_only_their_own_classes(
    world: Any, admin_engine: Engine
) -> None:
    outside = DS.one(admin_engine, _no_surname(world.a, "section_9c"), "DQ-001")
    base = DS.ctx(world.a, "class_teacher")
    custom = dataclasses.replace(
        base,
        permissions=base.permissions | {dq.WAIVE},
        scoped_permissions=base.scoped_permissions | {dq.WAIVE},
    )
    data = BulkWaiveIn(
        items=[FindingItemIn(id=outside["id"], version=outside["version"])], reason="Not mine"
    )
    with pytest.raises(NotFound):
        DS.call(world.a, dq.waive_findings, data, as_ctx=custom)


# --- FR-FIT-067: what to take to the Aadhaar centre ----------------------------------------------


def test_FR_FIT_067_each_difference_names_its_papers() -> None:
    letter = load_fix_letter_config().letters.parent_aadhaar
    assert "birth certificate" in letter.take_for("dob", ("day_month_swapped",))
    assert "school certificate is not enough" in letter.take_for("dob", ("year",))
    assert letter.take["dob"].verified  # the one rule read in UIDAI's own paper
    assert not any(v.verified for k, v in letter.take.items() if k != "dob")
    small = letter.take_for("full_name", ("word_missing",))
    assert "small correction" in small
    assert letter.take_for("full_name", ("initials",)) == small
    assert "without papers" in letter.take_for("full_name", ("case", "punctuation"))
    assert "Gazette" in letter.take_for("full_name", ("different",))
    assert not any("certificate from the school" in step for step in letter.steps)


# --- FR-FIT-068, FR-FIT-069: the class teacher's list; no Aadhaar copy yet -----------------------


def test_FR_FIT_068_the_class_teachers_list(world: Any, api: Any, admin_engine: Engine) -> None:
    section = str(world.a.ids["section_9a"])
    waiting = DS.student(world.a, name=DS.unique_name("Illa Hema"))  # no Aadhaar copy
    name = DS.unique_name("Karri Sri")
    short = DS.student(
        world.a,
        name=name,
        extra=DS.aadhaar(name=name.split(maxsplit=1)[1], dob="2012-03-14", gender="male"),
    )
    teacher = world.person("class_teacher")
    page = api.call(teacher, "GET", f"{SSC}/class-list", params={"section_id": section})
    assert page.status_code == 200, page.text
    assert page.headers["content-type"].startswith("text/html")
    assert page.headers["cache-control"] == "no-store"
    assert "style-src 'sha256-" in page.headers["content-security-policy"]
    assert "IX-A" in page.text
    assert "<td>Copy of Aadhaar</td>" in page.text
    assert "<td>Corrected Aadhaar: full name</td>" in page.text
    assert name in page.text  # the school's own name for the child
    assert ">14/03/2012<" not in page.text  # no date of birth, no value of Aadhaar
    other = api.call(
        teacher,
        "GET",
        f"{SSC}/class-list",
        params={"section_id": str(world.a.ids["section_9c"])},
    )
    foreign = api.call(
        world.person("office_admin"),
        "GET",
        f"{SSC}/class-list",
        params={"section_id": str(world.b.ids["section_9a"])},
    )
    assert (other.status_code, foreign.status_code) == (404, 404)
    with admin_engine.connect() as c:
        summary: dict[str, Any] = c.execute(
            text(
                "SELECT summary FROM audit.events WHERE resource_id = :s "
                "AND action = 'dq.readiness.class_list_printed' ORDER BY occurred_at DESC LIMIT 1"
            ),
            {"s": section},
        ).scalar_one()
    assert summary["students"] >= 2
    assert name not in str(summary)
    assert short != waiting


def test_FR_FIT_068_roll_numbers_as_a_class_reads_them() -> None:
    assert sorted(["10", "2", "", "A", "1"], key=class_list_page.roll_key) == [
        "1",
        "2",
        "10",
        "A",
        "",
    ]
    data = class_list_page.ListData(
        school_name="<b>School</b>",
        title="List",
        profile="AP SSC",
        class_section="X-A",
        intro="",
        legend=("Copy",),
        nothing="Nothing to bring",
        office="",
        rows=[],
        printed_at=dt.datetime(2026, 12, 3, tzinfo=dt.UTC),
    )
    html = class_list_page.render(data)
    assert "Nothing to bring" in html
    assert "<b>School" not in html


def test_FR_FIT_069_a_missing_aadhaar_copy_waits_for_the_parent(world: Any, api: Any) -> None:
    sid = DS.student(world.a)
    who = world.person("exam_coordinator")
    listed = api.call(
        who, "GET", f"{SSC}/students", params={"section_id": str(world.a.ids["section_9a"])}
    )
    row = next(r for r in listed.json() if r["student"]["id"] == str(sid))
    assert "parent_aadhaar" in row["owners"]
    assert row["status"] != "blocked"
    cfg = rd.load_readiness_config()
    item = rd.Item(
        attribute="full_name",
        reason="missing",
        owner="parent_aadhaar",
        sources=("aadhaar_as_printed",),
        source="aadhaar_as_printed",
    )
    assert rd.item_routes(item, cfg) == ("ROUTE-AADHAAR-COPY",)


# --- FR-FIT-070: the 2026-27 windows, as announced -----------------------------------------------


@pytest.mark.parametrize(
    ("key", "opens", "closes"),
    [
        ("udise_plus_2026_freeze", "2026-07-15", "2026-09-30"),
        ("cbse_loc_2027", "2026-09-24", "2026-10-21"),
        ("cisce_registration_2027", "2026-08-05", "2026-10-31"),
        ("bseap_ssc_2027_exam_fee", "2026-11-11", "2026-11-25"),
        ("bseap_ssc_2027_exam_fee_late", "2026-11-26", "2026-12-15"),
        ("cbse_internal_marks_2027", "2027-01-01", "2027-02-13"),
    ],
)
def test_FR_FIT_070_announced_dates_stay_unverified(key: str, opens: str, closes: str) -> None:
    events = {e.key: e for e in calendar.load_calendar().events if e.year == "2026-27"}
    event = events[key]
    assert (event.opens_on.isoformat(), event.closes_on.isoformat()) == (opens, closes)
    assert not event.verified  # news reports, not the official paper (D3)


# --- FR-FIT-071: titles in a name ----------------------------------------------------------------


def test_FR_FIT_071_a_title_in_a_name_is_a_format_problem() -> None:
    nf = load_profiles()["cbse-loc-2027"].name_format
    assert nf is not None
    for name in ("SMT. PENTAKOTA APPALAMMA", "KODURI RAMANA (LATE)", "MR. B RAMBABU"):
        assert "title" in checks.format_issues(name, nf)
    for name in ("MS DHONI", "PENTAKOTA APPALAMMA", "SRI LAKSHMI P", "K. V. RAMANA"):
        assert checks.format_issues(name, nf) == []
        assert not has_title(name)
    cisce = load_profiles()["cisce-registration-2027"].name_format
    assert cisce is not None
    assert checks.format_issues("SMT. PENTAKOTA APPALAMMA", cisce) == []


# --- migration -----------------------------------------------------------------------------------


def test_FR_FIT_060_going_back_keeps_the_findings(world: Any, admin_engine: Engine) -> None:
    """0153: the database takes PARTIAL; the downgrade maps it to DIFFERENT, which the old code
    knows (the whole round trip: tests/migrations)."""
    sid = _no_surname(world.a)
    before = DS.one(admin_engine, sid, "DQ-001")
    path = Path(__file__).resolve().parents[2] / "migrations" / "versions" / "0153_n1_portals.py"
    spec = importlib.util.spec_from_file_location("sos_0153", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with admin_engine.connect() as c:
        transaction = c.begin()
        c.execute(text(module.UNFORCE))
        c.execute(text(module.MAP_BACK))
        c.execute(text(module.REFORCE))
        row = c.execute(
            text("SELECT match_class, details, version FROM sis.dq_findings WHERE id = :i"),
            {"i": before["id"]},
        ).one()
        assert row.match_class == "DIFFERENT"
        assert row.details["match"]["explanation_code"] == "NM-DIFFERENT"
        assert row.version == before["version"] + 1
        transaction.rollback()
