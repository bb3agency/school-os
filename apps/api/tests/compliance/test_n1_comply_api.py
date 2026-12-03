"""Papers of two buildings, yearly returns, all dates in one list, the drills register and honest
inspection packs over HTTP (wave N1; FR-FIT-100..FR-FIT-108). Synthetic data only."""

from __future__ import annotations

import datetime as dt
import sys
from typing import Any

import pytest
from sqlalchemy import Engine, text

pytestmark = pytest.mark.db
S = sys.modules["sos_test_compliance_support"]
BASE = S.BASE


def _record(api: Any, who: Any, **body: Any) -> Any:
    return api.call(who, "POST", f"{BASE}/certificates", json=body)


def _ok(res: Any, code: int = 200) -> Any:
    assert res.status_code == code, res.text
    return res.json()


def _codes(res: Any) -> set[tuple[str, str]]:
    assert res.status_code == 422, res.text
    return {(e["field"], e["code"]) for e in res.json()["errors"]}


def _register(api: Any, who: Any) -> dict[str, Any]:
    out: dict[str, Any] = _ok(api.call(who, "GET", f"{BASE}/certificates"))
    return out


def _log(api: Any, who: Any, kind: str, done_on: dt.date, **body: Any) -> Any:
    return _ok(
        api.call(
            who,
            "POST",
            f"{BASE}/checks/entries",
            json={"kind": kind, "done_on": done_on.isoformat(), **body},
        ),
        201,
    )


# --- several papers of one kind (FR-FIT-100, FR-FIT-101) ------------------------------------------


def test_FR_FIT_100_two_buildings_hold_two_fire_certificates(api: Any, school: Any) -> None:
    office = school.people["office_admin"]
    day = S.today()
    later = (day + dt.timedelta(days=900)).isoformat()
    main = _ok(_record(api, office, kind="fire_noc", covers="Main block", valid_until=later), 201)
    # A second one must say what it covers, and cannot cover the same thing.
    assert ("covers", "covers_required") in _codes(
        _record(api, office, kind="fire_noc", another=True)
    )
    assert ("covers", "covers_taken") in _codes(
        _record(api, office, kind="fire_noc", another=True, covers="main BLOCK")
    )
    lapsed = (day - dt.timedelta(days=2)).isoformat()
    new = _ok(
        _record(api, office, kind="fire_noc", another=True, covers="New block", valid_until=lapsed),
        201,
    )
    rows = [r for r in _register(api, office)["rows"] if r["kind"] == "fire_noc"]
    assert [(r["certificate"]["covers"], r["state"]) for r in rows] == [
        ("New block", "expired"),
        ("Main block", "valid"),
    ]
    # With two held, a renewal says which one; the other stays.
    assert ("renews_id", "renews_required") in _codes(
        _record(api, office, kind="fire_noc", covers="New block", valid_until=later)
    )
    assert ("renews_id", "renews_not_allowed") in _codes(
        _record(api, office, kind="fire_noc", covers="X", another=True, renews_id=new["id"])
    )
    renewed = _ok(
        _record(
            api,
            office,
            kind="fire_noc",
            covers="New block",
            valid_until=later,
            renews_id=new["id"],
        ),
        201,
    )
    detail = _ok(api.call(office, "GET", f"{BASE}/certificates/{renewed['id']}"))
    assert [h["id"] for h in detail["history"]] == [new["id"]]  # not the main block's paper
    current = {
        r["certificate"]["id"]
        for r in _register(api, office)["rows"]
        if r["certificate"] and r["kind"] == "fire_noc"
    }
    assert current == {main["id"], renewed["id"]}
    # Correcting one so that it covers what the other covers is refused.
    res = api.call(
        office,
        "PUT",
        f"{BASE}/certificates/{renewed['id']}",
        json={"covers": "Main block"},
        headers={"If-Match": f'W/"{renewed["version"]}"'},
    )
    assert ("covers", "covers_taken") in _codes(res)


def test_FR_FIT_100_one_paper_is_still_renewed_without_choosing(api: Any, school: Any) -> None:
    office = school.people["office_admin"]
    first = _ok(_record(api, office, kind="building_safety"), 201)
    second = _ok(_record(api, office, kind="building_safety", covers="All blocks"), 201)
    rows = [r for r in _register(api, office)["rows"] if r["kind"] == "building_safety"]
    assert [r["certificate"]["id"] for r in rows] == [second["id"]]
    # Removing the renewal brings the first one back.
    _ok(
        api.call(
            office,
            "POST",
            f"{BASE}/certificates/{second['id']}:remove",
            headers={"If-Match": 'W/"1"'},
        )
    )
    rows = [r for r in _register(api, office)["rows"] if r["kind"] == "building_safety"]
    assert [r["certificate"]["id"] for r in rows] == [first["id"]]


def test_FR_FIT_102_papers_only_some_schools_need_are_never_missing(api: Any, school: Any) -> None:
    out = _register(api, school.people["principal"])
    missing = {r["kind"] for r in out["rows"] if r["state"] == "missing"}
    kinds = {k["kind"]: k for k in out["kinds"]}
    assert "land_papers" in missing
    for kind in ("lift_licence", "food_licence", "insurance", "labour_registrations"):
        assert kind not in missing
        assert kinds[kind]["offered"] is True
        assert kinds[kind]["only_if"]
    assert kinds["cbse_affiliation"]["offered"] is False  # AP State Board school
    _ok(_record(api, school.people["principal"], kind="lift_licence", covers="Lift 1"), 201)
    out = _register(api, school.people["principal"])
    assert "lift_licence" in {r["kind"] for r in out["rows"]}


def test_FR_FIT_103_papers_renewed_months_early_remind_early(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    from app.compliance import service

    until = S.today() + dt.timedelta(days=213)  # 183 + 30: the first early reminder
    S.certificate(admin_engine, school, kind="tax_exemption", valid_until=until)
    S.certificate(admin_engine, school, kind="fire_noc", valid_until=until)
    rows = {r["kind"]: r for r in _register(api, school.people["owner"])["rows"]}
    assert rows["tax_exemption"]["state"] == "expiring"
    apply_by = (until - dt.timedelta(days=183)).isoformat()
    assert rows["tax_exemption"]["certificate"]["apply_by"] == apply_by
    assert rows["fire_noc"]["state"] == "valid"
    assert rows["fire_noc"]["certificate"]["apply_by"] is None
    assert service.send_reminders(school.tenant_id) == 1  # the tax registration only
    assert service.send_reminders(school.tenant_id) == 0


# --- yearly returns (FR-FIT-104) ------------------------------------------------------------------


def test_FR_FIT_104_yearly_return_has_its_date_and_shows_on_its_committee(
    api: Any, school: Any
) -> None:
    owner = school.people["owner"]
    day = S.today()

    def status() -> dict[str, Any]:
        out = _ok(api.call(owner, "GET", f"{BASE}/checks"))
        (found,) = [s for s in out["statuses"] if s["kind"] == "posh_annual_report"]
        return dict(found)

    before = status()
    assert before["state"] == "never"
    assert before["yearly_on"] == "01-31"
    next_jan = dt.date.fromisoformat(before["next_due"])
    assert (next_jan.month, next_jan.day) == (1, 31)
    assert 0 <= (next_jan - day).days <= 366
    committee = _ok(
        api.call(
            owner,
            "POST",
            f"{BASE}/committees",
            json={"kind": "posh_internal_committee", "term_start": day.isoformat()},
        ),
        201,
    )
    (ret,) = committee["returns"]
    assert (ret["kind"], ret["state"]) == ("posh_annual_report", "never")
    _log(api, owner, "posh_annual_report", day)
    assert status()["state"] == "ok"
    detail = _ok(api.call(owner, "GET", f"{BASE}/committees/{committee['id']}"))
    assert detail["returns"][0]["last_done_on"] == day.isoformat()
    due = dt.date.fromisoformat(detail["returns"][0]["next_due"])
    assert (due.month, due.day) == (1, 31)
    assert (due - day).days > 180


# --- all dates in one list (FR-FIT-105) -----------------------------------------------------------


def test_FR_FIT_105_dates_of_every_register_in_one_list(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    owner = school.people["owner"]
    day = S.today()
    S.certificate(
        admin_engine,
        school,
        kind="fire_noc",
        valid_until=day - dt.timedelta(days=1),
        owner=school.people["office_admin"].membership_id,
    )
    S.certificate(
        admin_engine, school, kind="tax_exemption", valid_until=day + dt.timedelta(days=200)
    )
    _log(api, owner, "fire_drill", day)
    committee = _ok(
        api.call(
            owner,
            "POST",
            f"{BASE}/committees",
            json={
                "kind": "school_safety_committee",
                "term_start": day.isoformat(),
                "term_end": (day + dt.timedelta(days=20)).isoformat(),
            },
        ),
        201,
    )
    out = _ok(api.call(owner, "GET", f"{BASE}/dates"))
    first = out["items"][0]
    assert (first["source"], first["state"]) == ("certificate", "overdue")
    assert first["owner_name"]
    assert [i["due_on"] for i in out["items"]] == sorted(i["due_on"] for i in out["items"])
    by_source: dict[str, list[dict[str, Any]]] = {}
    for i in out["items"]:
        by_source.setdefault(i["source"], []).append(i)
    assert len(by_source["certificate_apply"]) == 1
    assert "Fire evacuation drill" in {i["title"] for i in by_source["check"]}
    assert by_source["committee_term"][0]["record_id"] == committee["id"]
    assert by_source["committee_term"][0]["state"] == "due_soon"
    assert out["overdue"] >= 1
    assert out["certificates_missing"] > 0
    assert out["checks_never"] > 0
    page = api.call(owner, "GET", f"{BASE}/dates/print")
    assert page.status_code == 200
    assert "Overdue" in page.text
    assert "Fire evacuation drill" in page.text
    assert "<script" not in page.text.lower()
    assert "sha256-" in page.headers["content-security-policy"]


def test_FR_FIT_105_dates_by_role_and_per_permission(api: Any, school: Any) -> None:
    for role in ("owner", "principal", "office_admin", "auditor_readonly"):
        assert api.call(school.people[role], "GET", f"{BASE}/dates").status_code == 200
    for role in ("teacher", "accountant", "office_staff"):
        for path in ("dates", "dates/print", "checks/print"):
            assert api.call(school.people[role], "GET", f"{BASE}/{path}").status_code == 403


def test_FR_FIT_105_another_school_sees_only_its_own_dates(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    other = S.make_school(admin_engine)
    S.certificate(admin_engine, other, kind="fire_noc", valid_until=S.today())
    out = _ok(api.call(school.people["owner"], "GET", f"{BASE}/dates"))
    assert not [i for i in out["items"] if i["source"] == "certificate"]


# --- the drills register (FR-FIT-106) -------------------------------------------------------------


def test_FR_FIT_106_drills_register_prints_oldest_first(api: Any, school: Any) -> None:
    owner = school.people["owner"]
    day = S.today()
    _log(
        api,
        owner,
        "fire_drill",
        day,
        participants_count=412,
        duration_minutes=4,
        observations="Gate <2> was locked",
        result="action_needed",
    )
    _log(api, owner, "first_aid_check", day - dt.timedelta(days=40))
    page = api.call(owner, "GET", f"{BASE}/checks/print").text
    assert page.index("First aid kit check") < page.index("Fire evacuation drill")
    assert "412 people, 4 min" in page
    assert "Action needed" in page
    assert "Gate &lt;2&gt; was locked" in page
    period = api.call(owner, "GET", f"{BASE}/checks/print?from={day}&to={day}").text
    assert "First aid kit check" not in period
    assert "Fire evacuation drill" in period


# --- inspection packs (FR-FIT-107, FR-FIT-108) ----------------------------------------------------


def _pack(api: Any, who: Any, key: str) -> dict[str, Any]:
    out = _ok(api.call(who, "GET", f"{BASE}/inspection-readiness"))
    (found,) = [p for p in out["packs"] if p["key"] == key]
    return {i["key"]: i for i in found["items"]}


def test_FR_FIT_107_pack_reads_drills_policies_and_every_paper(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    owner = school.people["owner"]
    day = S.today()
    fire = _pack(api, owner, "fire_inspection")
    assert fire["safety_drills"]["state"] == "missing"
    assert "lift_licence" not in fire  # no lift recorded
    _log(api, owner, "fire_drill", day)
    S.certificate(admin_engine, school, kind="lift_licence")
    _ok(_record(api, owner, kind="fire_noc", covers="Main block"), 201)
    _ok(
        _record(
            api,
            owner,
            kind="fire_noc",
            another=True,
            covers="New block",
            reference_no="SYN-F-2",
            valid_until=(day - dt.timedelta(days=5)).isoformat(),
        ),
        201,
    )
    fire = _pack(api, owner, "fire_inspection")
    assert "lift_licence" in fire
    assert fire["safety_drills"]["state"] == "incomplete"  # the disaster drill is left
    assert fire["safety_drills"]["last_done_on"] == day.isoformat()
    assert fire["fire_noc"]["state"] == "expired"  # as good as the worst paper
    assert len(fire["fire_noc"]["papers"]) == 2
    made = _ok(
        api.call(owner, "POST", f"{BASE}/inspection-packs", json={"pack_key": "fire_inspection"}),
        201,
    )
    index = api.call(owner, "GET", f"{BASE}/inspection-packs/{made['id']}/index").text
    assert "Main block: no expiry; no copy on file" in index
    assert "New block: No. SYN-F-2; expired" in index
    deo = _pack(api, owner, "deo_inspection")
    assert deo["staff_list"]["state"] == "missing"  # the staff register is off
    assert deo["policies"]["state"] == "missing"
    assert deo["audited_accounts"]["state"] == "not_tracked"


def test_FR_FIT_107_packs_made_before_still_open_and_print(
    api: Any, school: Any, admin_engine: Engine
) -> None:
    """A pack made by the earlier version has items without the new fields."""
    owner = school.people["owner"]
    pid = S.pack(admin_engine, school)
    old = (
        '[{"key": "fire_noc", "label": "Fire safety certificate", "source": "certificate", '
        '"state": "ready", "fix_by": "Office admin", "note": null, "feature": null, '
        '"kind": "fire_noc", "certificate_id": null, "valid_until": "2030-01-31", '
        '"has_copy": true}, {"key": "safety_drills", "label": "Fire and evacuation drills", '
        '"source": "not_tracked", "state": "not_tracked", "fix_by": "Office admin", '
        '"feature": "FC-09"}]'
    )
    with admin_engine.begin() as c:
        c.execute(
            text("UPDATE ops.inspection_packs SET items = CAST(:i AS jsonb) WHERE id = :p"),
            {"i": old, "p": pid},
        )
    page = api.call(owner, "GET", f"{BASE}/inspection-packs/{pid}/index").text
    assert "Valid until 31 Jan 2030; copy on file" in page
    assert "Planned in SchoolOS (FC-09)" in page
    assert "Not tracked in SchoolOS" in page


def test_FR_FIT_108_committees_private_schools_do_not_need_are_not_missing(
    api: Any, school: Any
) -> None:
    owner = school.people["owner"]
    out = _ok(api.call(owner, "GET", f"{BASE}/committees"))
    assert "rte_school_management_committee" not in out["missing_kinds"]
    assert "governing_body" not in out["missing_kinds"]
    applicable = _pack(api, owner, "deo_inspection")["committees"]["applicable"]
    assert applicable == len(out["missing_kinds"])
    _ok(
        api.call(
            owner,
            "POST",
            f"{BASE}/committees",
            json={"kind": "governing_body", "term_start": S.today().isoformat()},
        ),
        201,
    )
    # Once the school has one, the pack counts it.
    assert _pack(api, owner, "deo_inspection")["committees"]["applicable"] == applicable + 1
