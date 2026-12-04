"""Parent-teacher meetings, slots, attendance and the section pack (wave F7; FR-PTM-001..
FR-PTM-019, FR-PTM-027..FR-PTM-030; lead defaults, PO to confirm; invariants 1, 3, 5, 7).

Synthetic school from ``tests/insights/support.py`` (9A with a1, a2 and its class teacher
``ct``; 9C with c1 and ``ct9c``). Synthetic data only (invariant 11).
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import sys
import uuid
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.academics import service as academics
from app.core.db import tenant_session
from app.ptm import service as ptm

pytestmark = pytest.mark.db

S = sys.modules["sos_test_insights_support"]
W = S.W

EVENTS = "/api/v1/ptm-events"


def _idem() -> dict[str, str]:
    return {"Idempotency-Key": uuid.uuid4().hex}


def _today() -> dt.date:
    day: dt.date = min(academics.today_ist(), W.YEAR_ENDS - dt.timedelta(days=30))
    return day


def _body(school: Any, *, held_on: dt.date | None = None, **extra: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "title": f"Synthetic term 1 PTM {uuid.uuid4().hex[:4]}",
        "period": "T1",
        "held_on": (held_on or _today() + dt.timedelta(days=3)).isoformat(),
        "starts_at": "10:00",
        "ends_at": "10:30",
        "slot_minutes": 10,
        "section_ids": [str(school.ids["section_9a"]), str(school.ids["section_9c"])],
    }
    body.update(extra)
    return body


def _create(api: Any, school: Any, **extra: Any) -> dict[str, Any]:
    res = api.call(
        school.people["principal"], "POST", EVENTS, json=_body(school, **extra), headers=_idem()
    )
    assert res.status_code == 201, res.text
    out: dict[str, Any] = res.json()
    return out


def _section(ptm_id: str, school: Any, key: str = "section_9a", suffix: str = "") -> str:
    return f"{EVENTS}/{ptm_id}/sections/{school.ids[key]}{suffix}"


# --- pure rules -----------------------------------------------------------------------------------


def test_FR_PTM_007_slot_times_fill_the_window() -> None:
    times = ptm.slot_times(dt.time(10, 0), dt.time(10, 35), 10)
    assert times == [dt.time(10, 0), dt.time(10, 10), dt.time(10, 20)]
    assert ptm.slot_times(dt.time(10, 0), dt.time(10, 5), 10) == []


def test_FR_PTM_008_families_share_slots_when_the_class_does_not_fit() -> None:
    times = [dt.time(10, 0), dt.time(10, 10)]
    assert ptm.spread(2, times) == times
    assert ptm.spread(3, times) == [dt.time(10, 0), dt.time(10, 0), dt.time(10, 10)]
    assert ptm.spread(0, times) == []


# --- meetings -------------------------------------------------------------------------------------


def test_FR_PTM_002_plan_a_meeting_and_its_audit(
    school: Any, api: Any, admin_engine: Engine
) -> None:
    out = _create(api, school)
    assert out["status"] == "planned"
    assert out["slot_minutes"] == 10
    assert {s["section_id"] for s in out["sections"]} == {
        str(school.ids["section_9a"]),
        str(school.ids["section_9c"]),
    }
    nine_a = next(s for s in out["sections"] if s["section_id"] == str(school.ids["section_9a"]))
    assert (nine_a["students"], nine_a["slots"]) == (2, 0)
    assert (
        out["attendance_to"]
        == (dt.date.fromisoformat(out["held_on"]) - dt.timedelta(days=1)).isoformat()
    )
    events = W.audit_events(admin_engine, school.tenant_id, "ptm.event.created")
    assert events[-1]["resource_id"] == uuid.UUID(out["id"])
    assert events[-1]["summary"]["sections"] == 2


def test_FR_PTM_003_bad_windows_and_sections_are_refused(school: Any, api: Any) -> None:
    principal = school.people["principal"]
    bad = api.call(
        principal,
        "POST",
        EVENTS,
        json=_body(school, starts_at="11:00", ends_at="10:00"),
        headers=_idem(),
    )
    assert bad.status_code == 422
    assert bad.json()["errors"][0]["code"] == "invalid_window"
    short = api.call(
        principal,
        "POST",
        EVENTS,
        json=_body(school, starts_at="10:00", ends_at="10:05"),
        headers=_idem(),
    )
    assert short.json()["errors"][0]["code"] == "window_too_short"
    other = api.call(
        principal,
        "POST",
        EVENTS,
        json=_body(school, section_ids=[str(uuid.uuid4())]),
        headers=_idem(),
    )
    assert other.json()["errors"][0]["code"] == "section_not_found"


def test_FR_PTM_001_who_may_plan_and_see(
    school: Any, api: Any, world: Any, admin_engine: Engine
) -> None:
    created = _create(api, school)
    office = api.call(
        school.people["office_admin"], "POST", EVENTS, json=_body(school), headers=_idem()
    )
    assert office.status_code == 201
    teacher = api.call(school.people["ct"], "POST", EVENTS, json=_body(school), headers=_idem())
    assert teacher.status_code == 403
    # The class teacher sees the meeting with only their section.
    mine = api.call(school.people["ct"], "GET", f"{EVENTS}/{created['id']}")
    assert mine.status_code == 200
    assert [s["section_id"] for s in mine.json()["sections"]] == [str(school.ids["section_9a"])]
    # A subject teacher of class X reaches neither section: 403 (no ptm.read at all).
    assert api.call(school.people["teacher"], "GET", EVENTS).status_code == 403
    # Another school's principal: 404, like an unknown id (RLS).
    if "ptm_principal" not in world.b.people:
        world.b.people["ptm_principal"] = W.add_member(
            admin_engine, world.b.tenant_id, ["principal"]
        )
    other = api.call(world.b.people["ptm_principal"], "GET", f"{EVENTS}/{created['id']}")
    assert other.status_code == 404
    unknown = api.call(school.people["principal"], "GET", f"{EVENTS}/{uuid.uuid4()}")
    assert unknown.status_code == 404
    listed = api.call(school.people["ct9c"], "GET", EVENTS).json()["items"]
    found = next(e for e in listed if e["id"] == created["id"])
    assert [s["section_id"] for s in found["sections"]] == [str(school.ids["section_9c"])]


def test_FR_PTM_009_class_teacher_cannot_open_another_section(school: Any, api: Any) -> None:
    created = _create(api, school)
    res = api.call(school.people["ct"], "GET", _section(created["id"], school, "section_9c"))
    assert res.status_code == 404
    own = api.call(school.people["ct"], "GET", _section(created["id"], school))
    assert own.status_code == 200
    body = own.json()
    assert [s["roll_no"] for s in body["students"]] == ["1", "2"]
    assert body["students"][0]["guardians"][0]["name"] == "Synthetic Parent Lakshmi"
    assert (body["can_manage"], body["can_mark"]) == (False, True)


# --- slots ----------------------------------------------------------------------------------------


def test_FR_PTM_008_make_slots_in_roll_order(school: Any, api: Any, admin_engine: Engine) -> None:
    created = _create(api, school)
    principal = school.people["principal"]
    path = _section(created["id"], school, suffix="/slots")
    res = api.call(principal, "POST", path, json={}, headers=_idem())
    assert res.status_code == 201, res.text
    rows = res.json()["students"]
    assert [r["starts_at"] for r in rows] == ["10:00:00", "10:10:00"]
    assert res.json()["slot_times"] == ["10:00:00", "10:10:00", "10:20:00"]
    # Again: everyone keeps their slot.
    again = api.call(principal, "POST", path, json={}, headers=_idem())
    assert [r["slot_id"] for r in again.json()["students"]] == [r["slot_id"] for r in rows]
    # The class teacher may not make slots.
    assert api.call(school.people["ct"], "POST", path, json={}, headers=_idem()).status_code == 403
    events = W.audit_events(admin_engine, school.tenant_id, "ptm.slots.generated")
    assert events[-2]["summary"]["created"] == 2


def test_FR_PTM_010_move_a_family_and_stale_versions(school: Any, api: Any) -> None:
    created = _create(api, school)
    principal = school.people["principal"]
    path = _section(created["id"], school, suffix="/slots")
    rows = api.call(principal, "POST", path, json={}, headers=_idem()).json()["students"]
    a2 = rows[1]
    moved = api.call(
        principal,
        "PUT",
        path,
        json={
            "entries": [
                {
                    "student_id": a2["student_id"],
                    "starts_at": "10:20",
                    "expected_version": a2["slot_version"],
                }
            ]
        },
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["students"][1]["starts_at"] == "10:20:00"
    stale = api.call(
        principal,
        "PUT",
        path,
        json={
            "entries": [
                {
                    "student_id": a2["student_id"],
                    "starts_at": "10:00",
                    "expected_version": a2["slot_version"],
                }
            ]
        },
    )
    assert stale.status_code == 412
    outside = api.call(
        principal,
        "PUT",
        path,
        json={"entries": [{"student_id": a2["student_id"], "starts_at": "10:25"}]},
    )
    assert outside.status_code == 422
    assert outside.json()["errors"][0]["code"] == "slot_not_in_window"
    stranger = api.call(
        principal,
        "PUT",
        path,
        json={"entries": [{"student_id": str(school.ids["c1"]), "starts_at": "10:00"}]},
    )
    assert stranger.json()["errors"][0]["code"] == "not_in_section"


# --- attendance and changes -----------------------------------------------------------------------


def test_FR_PTM_011_tick_who_came_from_the_meeting_day(
    school: Any, api: Any, admin_engine: Engine
) -> None:
    ahead = _create(api, school)
    principal = school.people["principal"]
    rows = api.call(
        principal, "POST", _section(ahead["id"], school, suffix="/slots"), json={}, headers=_idem()
    ).json()["students"]
    early = api.call(
        school.people["ct"],
        "PUT",
        _section(ahead["id"], school, suffix="/attendance"),
        json={"entries": [{"student_id": rows[0]["student_id"], "attended": True}]},
    )
    assert early.status_code == 422
    assert early.json()["errors"][0]["code"] == "meeting_not_held"

    today = _create(api, school, held_on=_today())
    rows = api.call(
        principal, "POST", _section(today["id"], school, suffix="/slots"), json={}, headers=_idem()
    ).json()["students"]
    path = _section(today["id"], school, suffix="/attendance")
    res = api.call(
        school.people["ct"],
        "PUT",
        path,
        json={
            "entries": [
                {"student_id": rows[0]["student_id"], "attended": True},
                {"student_id": rows[1]["student_id"], "attended": False},
            ]
        },
    )
    assert res.status_code == 200, res.text
    assert [r["attended"] for r in res.json()["students"]] == [True, False]
    # The 9C class teacher cannot tick 9A (404, not revealed).
    other = api.call(
        school.people["ct9c"],
        "PUT",
        path,
        json={"entries": [{"student_id": rows[0]["student_id"], "attended": True}]},
    )
    assert other.status_code == 404
    summary = api.call(principal, "GET", f"{EVENTS}/{today['id']}").json()
    nine_a = next(
        s for s in summary["sections"] if s["section_id"] == str(school.ids["section_9a"])
    )
    assert (nine_a["came"], nine_a["did_not_come"], nine_a["not_marked"]) == (1, 1, 0)
    event = W.audit_events(admin_engine, school.tenant_id, "ptm.attendance.recorded")[-1]
    assert (event["summary"]["came"], event["summary"]["did_not_come"]) == (1, 1)
    assert "Synthetic" not in str(event["summary"])

    # A section with ticked attendance stays in the meeting; a new window is refused for it.
    etag = api.call(principal, "GET", f"{EVENTS}/{today['id']}").headers["ETag"]
    body = _body(school, held_on=_today(), title=today["title"])
    body["section_ids"] = [str(school.ids["section_9c"])]
    removed = api.call(
        principal, "PUT", f"{EVENTS}/{today['id']}", json=body, headers={"If-Match": etag}
    )
    assert removed.status_code == 409
    assert removed.json()["code"] == "attendance_recorded"


def test_FR_PTM_004_new_window_moves_slots_and_cancel(school: Any, api: Any) -> None:
    created = _create(api, school)
    principal = school.people["principal"]
    api.call(
        principal,
        "POST",
        _section(created["id"], school, suffix="/slots"),
        json={},
        headers=_idem(),
    )
    etag = api.call(principal, "GET", f"{EVENTS}/{created['id']}").headers["ETag"]
    body = _body(
        school,
        held_on=dt.date.fromisoformat(created["held_on"]),
        title=created["title"],
        starts_at="11:00",
        ends_at="12:00",
        slot_minutes=15,
    )
    res = api.call(
        principal, "PUT", f"{EVENTS}/{created['id']}", json=body, headers={"If-Match": etag}
    )
    assert res.status_code == 200, res.text
    rows = api.call(principal, "GET", _section(created["id"], school)).json()["students"]
    assert [r["starts_at"] for r in rows] == ["11:00:00", "11:15:00"]
    stale = api.call(
        principal, "PUT", f"{EVENTS}/{created['id']}", json=body, headers={"If-Match": etag}
    )
    assert stale.status_code == 412
    body["status"] = "cancelled"
    cancelled = api.call(
        principal,
        "PUT",
        f"{EVENTS}/{created['id']}",
        json=body,
        headers={"If-Match": res.headers["ETag"]},
    )
    assert cancelled.json()["status"] == "cancelled"
    refused = api.call(
        principal,
        "POST",
        _section(created["id"], school, suffix="/slots"),
        json={},
        headers=_idem(),
    )
    assert refused.status_code == 409
    assert refused.json()["code"] == "ptm_cancelled"


# --- the pack -------------------------------------------------------------------------------------


def test_FR_PTM_013_pack_is_queued_and_builds_the_sheet(
    school: Any, api: Any, admin_engine: Engine
) -> None:
    created = _create(api, school)
    principal = school.people["principal"]
    api.call(
        principal,
        "POST",
        _section(created["id"], school, suffix="/slots"),
        json={},
        headers=_idem(),
    )
    res = api.call(
        school.people["ct"],
        "POST",
        _section(created["id"], school, suffix="/pack"),
        json={},
        headers=_idem(),
    )
    assert res.status_code == 202, res.text
    export_id = res.json()["export_id"]
    with admin_engine.connect() as c:
        kind, count = c.execute(
            text("SELECT kind, student_count FROM ops.exports WHERE id = :i"), {"i": export_id}
        ).one()
    assert (kind, count) == ("ptm_pack", 2)
    state = api.call(school.people["ct"], "GET", f"/api/v1/ptm-pack-files/{export_id}")
    assert state.status_code == 200
    assert state.json()["status"] == "queued"
    # The 9C class teacher does not reach the 9A pack.
    assert (
        api.call(school.people["ct9c"], "GET", f"/api/v1/ptm-pack-files/{export_id}").status_code
        == 404
    )
    ctx = S.ct_ctx(school)
    with tenant_session(school.tenant_id, ctx.user_id) as db:
        doc = ptm._pack_document(
            db,
            ctx,
            {
                "ptm_id": created["id"],
                "section_id": str(school.ids["section_9a"]),
                "report_cards": True,
            },
        )
    sheet = doc.document.html
    assert "Parent-teacher meeting sheet" in sheet
    assert "Synthetic Parent Lakshmi" in sheet
    assert "10:00 am" in sheet
    assert "Report cards for Term 1: not approved yet" in sheet
    assert len(doc.parts) == 1
    assert "Attendance summary" in doc.parts[0].html
    assert doc.filename.startswith("ptm-pack-")


def test_FR_PTM_018_pack_without_report_card_read_leaves_cards_out(school: Any, api: Any) -> None:
    # Every system role with ptm.* now also holds report_card.read (office admin since D97), so
    # the "no permission" branch of FR-PTM-016 is exercised with a context that lacks it.
    created = _create(api, school)
    base = S.ctx(school, "office_admin")
    ctx = dataclasses.replace(
        base,
        permissions=base.permissions - {"report_card.read"},
        scoped_permissions=base.scoped_permissions - {"report_card.read"},
    )
    with tenant_session(school.tenant_id, ctx.user_id) as db:
        doc = ptm._pack_document(
            db,
            ctx,
            {
                "ptm_id": created["id"],
                "section_id": str(school.ids["section_9a"]),
                "report_cards": True,
            },
        )
    assert "Report cards: not included" in doc.document.html


# --- F14 (D101): requirements the suite did not name yet -----------------------------------------


class _Renderer:
    def __init__(self) -> None:
        self.pages: list[str] = []

    def render(self, html: str) -> bytes:
        import io

        import pypdfium2 as pdfium

        self.pages.append(html)
        doc = pdfium.PdfDocument.new()
        doc.new_page(595, 842)
        buffer = io.BytesIO()
        doc.save(buffer)
        doc.close()
        return buffer.getvalue()


def _pack(school: Any, ptm_id: str, ctx: Any | None = None) -> Any:
    ctx = ctx or S.ct_ctx(school)
    with tenant_session(school.tenant_id, ctx.user_id) as db:
        return ptm._pack_document(
            db,
            ctx,
            {"ptm_id": ptm_id, "section_id": str(school.ids["section_9a"]), "report_cards": False},
        )


def test_FR_PTM_006_planning_and_changing_are_audited_with_ids_and_counts(
    school: Any, api: Any, admin_engine: Engine
) -> None:
    created = _create(api, school)
    principal = school.people["principal"]
    made = W.audit_events(admin_engine, school.tenant_id, "ptm.event.created")[-1]
    assert made["resource_id"] == uuid.UUID(created["id"])
    assert created["title"] not in str(made["summary"])
    etag = api.call(principal, "GET", f"{EVENTS}/{created['id']}").headers["ETag"]
    body = _body(
        school,
        held_on=dt.date.fromisoformat(created["held_on"]),
        title="Synthetic renamed meeting",
        ends_at="11:00",
    )
    body["section_ids"] = [str(school.ids["section_9a"])]
    res = api.call(
        principal, "PUT", f"{EVENTS}/{created['id']}", json=body, headers={"If-Match": etag}
    )
    assert res.status_code == 200, res.text
    event = W.audit_events(admin_engine, school.tenant_id, "ptm.event.updated")[-1]
    assert event["resource_id"] == uuid.UUID(created["id"])
    summary = event["summary"]
    assert summary["fields"] == ["ends_at", "title"]
    assert (summary["sections_added"], summary["sections_removed"]) == (0, 1)
    assert "Synthetic renamed meeting" not in str(summary)
    assert created["title"] not in str(summary)
    # same transaction: a refused change leaves no audit row
    before = len(W.audit_events(admin_engine, school.tenant_id, "ptm.event.updated"))
    stale = api.call(
        principal, "PUT", f"{EVENTS}/{created['id']}", json=body, headers={"If-Match": etag}
    )
    assert stale.status_code == 412
    assert len(W.audit_events(admin_engine, school.tenant_id, "ptm.event.updated")) == before


def test_FR_PTM_012_each_section_shows_came_did_not_come_and_not_marked(
    school: Any, api: Any
) -> None:
    today = _create(api, school, held_on=_today())
    principal = school.people["principal"]
    rows = api.call(
        principal, "POST", _section(today["id"], school, suffix="/slots"), json={}, headers=_idem()
    ).json()["students"]
    res = api.call(
        school.people["ct"],
        "PUT",
        _section(today["id"], school, suffix="/attendance"),
        json={"entries": [{"student_id": rows[0]["student_id"], "attended": True}]},
    )
    assert res.status_code == 200, res.text

    def counts(section: dict[str, Any]) -> tuple[int, int, int, int]:
        return (section["slots"], section["came"], section["did_not_come"], section["not_marked"])

    one = api.call(principal, "GET", f"{EVENTS}/{today['id']}").json()
    by_section = {s["section_id"]: s for s in one["sections"]}
    assert counts(by_section[str(school.ids["section_9a"])]) == (2, 1, 0, 1)
    assert counts(by_section[str(school.ids["section_9c"])]) == (0, 0, 0, 0)
    listed = api.call(principal, "GET", EVENTS).json()["items"]
    found = next(e for e in listed if e["id"] == today["id"])
    nine_a = next(s for s in found["sections"] if s["section_id"] == str(school.ids["section_9a"]))
    assert counts(nine_a) == (2, 1, 0, 1)


def test_FR_PTM_014_the_sheet_lists_families_in_slot_order(school: Any, api: Any) -> None:
    created = _create(api, school)
    principal = school.people["principal"]
    path = _section(created["id"], school, suffix="/slots")
    rows = api.call(principal, "POST", path, json={}, headers=_idem()).json()["students"]
    a1, a2 = rows
    # a2 (roll 2) moves before a1 (roll 1): the sheet follows the slots, not the roll
    moved = api.call(
        principal,
        "PUT",
        path,
        json={
            "entries": [
                {"student_id": a1["student_id"], "starts_at": "10:20"},
                {"student_id": a2["student_id"], "starts_at": "10:00"},
            ]
        },
    )
    assert moved.status_code == 200, moved.text
    sheet = _pack(school, created["id"]).document.html
    assert sheet.index("Synthetic Parent Venkat") < sheet.index("Synthetic Parent Lakshmi")
    assert sheet.index("10:00 am") < sheet.index("10:20 am")
    for heading in ("Slot", "Roll no.", "Student", "Parent or guardian", "Signature"):
        assert f">{heading}</th>" in sheet
    assert "<th>Teacher&#x27;s notes</th>" in sheet or "<th>Teacher's notes</th>" in sheet
    assert sheet.count('<td class="sign"></td><td class="notes"></td>') == 2
    assert "@page { size: A4;" in sheet
    assert "<dt>In this pack</dt><dd>Attendance summary; Report cards: not included</dd>" in sheet
    assert '<div class="signatures"><div>Class teacher</div><div>Principal</div></div>' in sheet
    for row in moved.json()["students"]:
        assert row["admission_no"] in sheet
        assert f">{row['roll_no']}</td>" in sheet


def test_FR_PTM_017_pack_file_state_and_short_link(
    school: Any, api: Any, world: Any, admin_engine: Engine
) -> None:
    from app.exports import service as exports

    created = _create(api, school)
    api.call(
        school.people["principal"],
        "POST",
        _section(created["id"], school, suffix="/slots"),
        json={},
        headers=_idem(),
    )
    ct = school.people["ct"]
    res = api.call(
        ct, "POST", _section(created["id"], school, suffix="/pack"), json={}, headers=_idem()
    )
    assert res.status_code == 202, res.text
    export_id = res.json()["export_id"]
    files = f"/api/v1/ptm-pack-files/{export_id}"
    early = api.call(ct, "GET", f"{files}/download-url")
    assert early.status_code == 409
    assert early.json()["code"] == "export_not_ready"
    assert exports.run_export(school.tenant_id, uuid.UUID(export_id), renderer=_Renderer()) == (
        "ready"
    )
    assert api.call(ct, "GET", files).json()["status"] == "ready"
    # another section's class teacher and another school: 404 (not revealed)
    assert api.call(school.people["ct9c"], "GET", f"{files}/download-url").status_code == 404
    if "ptm_principal" not in world.b.people:
        world.b.people["ptm_principal"] = W.add_member(
            admin_engine, world.b.tenant_id, ["principal"]
        )
    assert api.call(world.b.people["ptm_principal"], "GET", files).status_code == 404
    link = api.call(ct, "GET", f"{files}/download-url")
    assert link.status_code == 200, link.text
    out = link.json()
    assert out["filename"].startswith("schoolos-ptm-pack-")
    assert out["content_type"] == "application/pdf"
    expires = dt.datetime.fromisoformat(out["expires_at"])
    assert expires <= dt.datetime.now(dt.UTC) + dt.timedelta(minutes=5, seconds=5)
    downloaded = W.audit_events(admin_engine, school.tenant_id, "export.downloaded")
    assert downloaded[-1]["resource_id"] == uuid.UUID(export_id)
    # an expired file answers export_expired
    with admin_engine.begin() as c:
        c.execute(
            text(
                "UPDATE ops.exports SET status = 'expired', files_deleted_at = now() WHERE id = :i"
            ),
            {"i": export_id},
        )
    gone = api.call(ct, "GET", f"{files}/download-url")
    assert gone.status_code == 409
    assert gone.json()["code"] == "export_expired"


def test_FR_PTM_015_attendance_summary_over_the_window(school: Any, api: Any) -> None:
    days = S.school_days(4, end=_today() - dt.timedelta(days=1))
    a1, a2 = school.ids["a1"], school.ids["a2"]
    S.record(
        school,
        "section_9a",
        {a1: ["present", "late", "absent", "leave"], a2: ["present"] * 4},
        days,
    )
    created = _create(
        api,
        school,
        attendance_from=days[0].isoformat(),
        attendance_to=days[-1].isoformat(),
    )
    assert (created["attendance_from"], created["attendance_to"]) == (
        days[0].isoformat(),
        days[-1].isoformat(),
    )
    # without a school calendar: the marked days only (no working days, no percentage)
    page = _pack(school, created["id"]).parts[0].html
    assert "Attendance summary" in page
    assert "until the office sets it up, only the marked days are counted" in page
    assert '<td class="num">-</td><td class="num">2</td><td class="num">1</td>' in page
    assert '<td class="num">1</td><td class="num">-</td>' in page
    assert '<td class="num">-</td><td class="num">4</td><td class="num">0</td>' in page
    # with a calendar (every day a working day): working days and the percentage
    principal = S.principal_ctx(school)
    from app.academics.schemas import CalendarPatternIn

    with tenant_session(school.tenant_id, principal.user_id) as db:
        academics.set_pattern(
            db, principal, school.ids["year"], CalendarPatternIn(weekly_off=[], saturdays_off=[])
        )
    working = (days[-1] - days[0]).days + 1
    page = _pack(school, created["id"]).parts[0].html
    a1_pct = f"{2 * 100 / working:.1f}%"  # one decimal, as the register (FR-QA5-060)
    a2_pct = f"{4 * 100 / working:.1f}%"
    assert (
        f'<td class="num">{working}</td><td class="num">2</td><td class="num">1</td>'
        f'<td class="num">1</td><td class="num">{a1_pct}</td>'
    ) in page
    assert (
        f'<td class="num">{working}</td><td class="num">4</td><td class="num">0</td>'
        f'<td class="num">0</td><td class="num">{a2_pct}</td>'
    ) in page
