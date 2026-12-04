"""CBSE senior secondary over HTTP (wave F9; ADR-0071; FR-SNR-011..FR-SNR-035).

School A of the synthetic world declares no board, so every scheme applies (FR-TEN-020) and
its class XI (``student_world.senior_section``) is a CBSE senior secondary class. Synthetic
data only.
"""

from __future__ import annotations

import sys
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest
from sqlalchemy import Engine, text
from tests.text_checks import without_ids

pytestmark = pytest.mark.db
SW = sys.modules["sos_test_student_world"]
W = SW.W

STREAMS = "/api/v1/senior-secondary/streams"


def _grid(section_id: Any) -> str:
    return f"/api/v1/sections/{section_id}/senior-subjects"


def _stream(api: Any, world: Any, name: str, subjects: list[dict[str, Any]]) -> dict[str, Any]:
    res = api.call(
        world.person("office_admin"),
        "POST",
        STREAMS,
        json={"name": name, "template_key": "science_pcm", "subjects": subjects},
    )
    assert res.status_code == 201, res.text
    out: dict[str, Any] = res.json()
    return out


def _unique(prefix: str) -> str:
    return f"{prefix} {uuid.uuid4().hex[:6]}"


@contextmanager
def _boards(admin: Engine, tenant_id: uuid.UUID, boards: list[str]) -> Iterator[None]:
    """The school's declared boards for one block (the shared world is used by other tests)."""
    with admin.begin() as c:
        before: list[str] | None = c.execute(
            text("SELECT boards FROM core.tenants WHERE id = :t"), {"t": tenant_id}
        ).scalar_one()
        c.execute(
            text("UPDATE core.tenants SET boards = :b WHERE id = :t"), {"b": boards, "t": tenant_id}
        )
    try:
        yield
    finally:
        with admin.begin() as c:
            c.execute(
                text("UPDATE core.tenants SET boards = :b WHERE id = :t"),
                {"b": list(before or []), "t": tenant_id},
            )


def test_FR_SNR_011_catalogue_is_served_with_its_source(world: Any, api: Any) -> None:
    res = api.call(world.person("class_teacher"), "GET", "/api/v1/senior-secondary/catalogue")
    assert res.status_code == 200, res.text
    out = res.json()
    assert out["verified"] is False
    assert out["applies"] is True
    assert out["scheme_key"] == "cbse-senior-secondary"
    assert out["rules"]["min_subjects"] == 5
    assert {"english", "mathematics", "computing", "business"} <= {
        e["key"] for e in out["exclusive"]
    }
    physics = next(s for s in out["subjects"] if s["code"] == "042")
    assert (physics["group"], physics["theory"], physics["practical"]) == ("A", 70, 30)


def test_FR_SNR_012_streams_are_created_listed_and_retired(
    world: Any, api: Any, admin_engine: Engine
) -> None:
    name = _unique("Science")
    created = _stream(
        api,
        world,
        name,
        [{"code": "042", "required": True}, {"code": "043", "required": True}, {"code": "041"}],
    )
    assert created["subjects"][0] == {"code": "042", "name": "Physics", "required": True}
    assert created["version"] == 1
    # The same Idempotency-Key replays the first answer (no second stream).
    key = {"Idempotency-Key": uuid.uuid4().hex}
    first_body = {"name": _unique("Replay"), "subjects": []}
    first = api.call(world.person("office_admin"), "POST", STREAMS, json=first_body, headers=key)
    replay = api.call(world.person("office_admin"), "POST", STREAMS, json=first_body, headers=key)
    assert (first.status_code, replay.status_code) == (201, 201)
    assert first.json()["id"] == replay.json()["id"]
    assert first.headers["ETag"] == 'W/"1"'
    listed = api.call(world.person("teacher"), "GET", STREAMS)
    assert listed.status_code == 200, listed.text
    assert created["id"] in {s["id"] for s in listed.json()["streams"]}
    # The same name again is refused; an unknown code is refused before anything is written.
    again = api.call(world.person("office_admin"), "POST", STREAMS, json={"name": name})
    assert again.status_code == 409
    assert again.json()["code"] == "name_taken"
    bad = api.call(
        world.person("office_admin"),
        "POST",
        STREAMS,
        json={"name": _unique("Bad"), "subjects": [{"code": "999"}]},
    )
    assert bad.status_code == 422
    # Update with the version read; a stale version is 412.
    path = f"{STREAMS}/{created['id']}"
    body = {"name": name, "subjects": [{"code": "042", "required": True}]}
    v1 = {"If-Match": 'W/"1"'}
    upd = api.call(world.person("principal"), "PUT", path, json=body, headers=v1)
    assert upd.status_code == 200, upd.text
    assert upd.json()["version"] == 2
    assert [s["code"] for s in upd.json()["subjects"]] == ["042"]
    stale = api.call(world.person("principal"), "PUT", path, json=body, headers=v1)
    assert stale.status_code == 412
    retire = api.call(
        world.person("principal"),
        "PUT",
        path,
        json={**body, "retired": True},
        headers={"If-Match": 'W/"2"'},
    )
    assert retire.status_code == 200, retire.text
    assert retire.json()["retired"] is True
    events = W.audit_events(admin_engine, world.a.tenant_id, "student.senior_stream.updated")
    mine = [e for e in events if e["resource_id"] == uuid.UUID(created["id"])]
    assert {"subjects", "retired"} <= {c for e in mine for c in e["summary"]["changed"]}
    assert W.audit_events(admin_engine, world.a.tenant_id, "student.senior_stream.created")


def test_FR_SNR_015_stream_setup_needs_the_structure_permission(world: Any, api: Any) -> None:
    for role in ("office_staff", "exam_coordinator", "class_teacher"):
        res = api.call(world.person(role), "POST", STREAMS, json={"name": _unique("Commerce")})
        assert res.status_code == 403, (role, res.text)


def test_FR_SNR_016_streams_of_another_school_are_not_found(world: Any, api: Any) -> None:
    created = _stream(api, world, _unique("Humanities"), [{"code": "027"}])
    owner_b = world.b.people["owner"]
    res = api.call(
        owner_b,
        "PUT",
        f"{STREAMS}/{created['id']}",
        json={"name": "Taken over", "subjects": []},
        headers={"If-Match": 'W/"1"'},
    )
    assert res.status_code == 404, res.text
    listed = api.call(owner_b, "GET", STREAMS)
    assert created["id"] not in {s["id"] for s in listed.json()["streams"]}


def test_FR_SNR_017_state_board_schools_see_nothing_change(
    world: Any, api: Any, admin_engine: Engine
) -> None:
    school_b = world.b
    with _boards(admin_engine, school_b.tenant_id, ["BSEAP"]):
        owner = school_b.people["owner"]
        cat = api.call(owner, "GET", "/api/v1/senior-secondary/catalogue")
        assert cat.json()["applies"] is False
        assert api.call(owner, "GET", STREAMS).json()["applies"] is False
        res = api.call(owner, "POST", STREAMS, json={"name": "MPC"})
        assert res.status_code == 409
        assert res.json()["code"] == "not_cbse_senior"
    # A CBSE school (declared) sees it again.
    with _boards(admin_engine, school_b.tenant_id, ["CBSE"]):
        cat = api.call(school_b.people["owner"], "GET", "/api/v1/senior-secondary/catalogue")
        assert cat.json()["applies"] is True


def test_FR_SNR_018_save_and_read_the_subject_grid(
    world: Any, api: Any, admin_engine: Engine
) -> None:
    section_id, sid = SW.senior_section(world, admin_engine)
    stream = _stream(
        api,
        world,
        _unique("Science PCM"),
        [{"code": c, "required": c in {"042", "043"}} for c in ("301", "042", "043", "041", "083")],
    )
    admin = world.person("office_admin")
    body = {
        "source": "parent_form",
        "rows": [
            {
                "student_id": str(sid),
                "stream_id": stream["id"],
                "subjects": ["301", "042", "043", "041", "083"],
                "photo_signature_ready": True,
            }
        ],
    }
    res = api.call(admin, "PUT", _grid(section_id), json=body)
    assert res.status_code == 200, res.text
    out = res.json()
    assert out["streams_recorded"] == 1
    assert out["recorded"] == 3  # subject 1, subjects 2 onwards, the photo tick
    row = next(r for r in out["grid"]["rows"] if r["student_id"] == str(sid))
    assert row["subjects"] == ["301", "042", "043", "041", "083"]
    assert row["stream_id"] == stream["id"]
    assert row["issues"] == []
    assert row["stream_issues"] == []
    assert row["ready"] is True
    assert out["grid"]["applies"] is True
    assert out["grid"]["scheme"]["entry"] == "ordered"
    # Stored as the FO-10 values, so the CBSE registration sheet and DQ-032 read the same.
    with admin_engine.connect() as c:
        stored: dict[str, str] = dict(
            c.execute(
                text(
                    "SELECT attribute_key, value_text FROM sis.attribute_values "
                    "WHERE student_id = :s AND superseded_by IS NULL "
                    "AND attribute_key IN ('first_language', 'board_subjects')"
                ),
                {"s": sid},
            ).all()
        )
    assert stored == {"first_language": "301", "board_subjects": "042,043,041,083"}
    # Sending the same again changes nothing.
    again = api.call(admin, "PUT", _grid(section_id), json=body)
    assert again.json()["recorded"] == 0
    assert again.json()["streams_recorded"] == 0
    saved = W.audit_events(admin_engine, world.a.tenant_id, "student.senior_subjects.saved")
    mine = [e for e in saved if e["resource_id"] == section_id]
    assert mine
    assert {"recorded", "unchanged", "students", "streams_recorded"} <= set(mine[-1]["summary"])
    assert "042" not in without_ids(mine[-1]["summary"])
    # The FO-10 per-student view shows the senior scheme for a Class XI student.
    one = api.call(admin, "GET", f"/api/v1/students/{sid}/board-candidate")
    assert one.json()["scheme"]["key"] == "cbse-senior-secondary"


def test_FR_QA5_037_a_stream_counts_the_students_who_are_here(
    world: Any, api: Any, admin_engine: Engine
) -> None:
    section_id, _ = SW.senior_section(world, admin_engine)
    stream = _stream(api, world, _unique("Commerce"), [])
    admin = world.person("office_admin")
    values = [
        {"attribute_key": "full_name", "source": "admission_register", "value": "Synthetica Leaver"}
    ]
    made = api.call(
        admin, "POST", "/api/v1/students", json={"values": values, "section_id": str(section_id)}
    ).json()
    body = {
        "source": "parent_form",
        "rows": [{"student_id": made["id"], "stream_id": stream["id"]}],
    }
    assert api.call(admin, "PUT", _grid(section_id), json=body).status_code == 200

    def students_in() -> int:
        found = api.call(admin, "GET", "/api/v1/senior-secondary/streams").json()["streams"]
        return int(next(s["students"] for s in found if s["id"] == stream["id"]))

    assert students_in() == 1
    now = api.call(admin, "GET", f"/api/v1/students/{made['id']}").json()["version"]
    left = api.call(
        admin,
        "PATCH",
        f"/api/v1/students/{made['id']}",
        json={"status": "left"},
        headers={"If-Match": f'W/"{now}"'},
    )
    assert left.status_code == 200, left.text
    assert students_in() == 0


def test_FR_STU_037_the_last_subject_can_be_cleared_and_chosen_again(
    world: Any, api: Any, admin_engine: Engine
) -> None:
    section_id, sid = SW.senior_section(world, admin_engine)
    admin = world.person("office_admin")

    def save(subjects: list[str], who: Any = admin) -> Any:
        rows = [{"student_id": str(sid), "subjects": subjects}]
        return api.call(who, "PUT", _grid(section_id), json={"rows": rows})

    def subjects_of(res: Any) -> list[str]:
        assert res.status_code == 200, res.text
        row = next(r for r in res.json()["grid"]["rows"] if r["student_id"] == str(sid))
        found: list[str] = row["subjects"]
        return found

    assert subjects_of(save(["301", "042"])) == ["301", "042"]
    # Down to one: subject 2 goes (it used to stay).
    assert subjects_of(save(["301"])) == ["301"]
    # A person who may not change the record may not clear it either.
    assert save([], world.person("teacher")).status_code == 403
    cleared = save([])
    assert subjects_of(cleared) == []
    assert cleared.json()["recorded"] >= 1  # one per source that held the choice
    again = save([])
    assert (again.json()["recorded"], subjects_of(again)) == (0, [])
    events = W.audit_events(admin_engine, world.a.tenant_id, "student.values.withdrawn")
    mine = [e["summary"] for e in events if str(e["resource_id"]) == str(sid)]
    assert [m["attribute_keys"] for m in mine] == [["board_subjects"], ["first_language"]]
    assert {m["reason"] for m in mine} == {"choice_cleared"}
    # History is kept, and the same subject can be chosen again.
    assert subjects_of(save(["301"])) == ["301"]
    with admin_engine.connect() as c:
        kept: int = c.execute(
            text(
                "SELECT count(*) FROM sis.attribute_values WHERE student_id = :s "
                "AND attribute_key = 'first_language'"
            ),
            {"s": sid},
        ).scalar_one()
    assert kept >= 2


def test_FR_SNR_019_wrong_combinations_are_shown_not_corrected(
    world: Any, api: Any, admin_engine: Engine
) -> None:
    section_id, _ = SW.senior_section(world, admin_engine)
    sid = SW.create(world.a, name="Synthetica Senior Partial", section_key="section_11a")
    stream = _stream(api, world, _unique("Science PCB"), [{"code": "044", "required": True}])
    body = {
        "rows": [
            {
                "student_id": str(sid),
                "stream_id": stream["id"],
                "subjects": ["301", "001", "041", "241"],
            }
        ]
    }
    res = api.call(world.person("principal"), "PUT", _grid(section_id), json=body)
    assert res.status_code == 200, res.text
    row = next(r for r in res.json()["grid"]["rows"] if r["student_id"] == str(sid))
    assert row["subjects"] == ["301", "001", "041", "241"]
    reasons = {(i["reason"], i["group"]) for i in row["issues"]}
    assert ("too_few", "electives") in reasons
    assert ("exclusive", "english") in reasons
    assert ("exclusive", "mathematics") in reasons
    assert ("photo", None) in reasons
    stream_reasons = {(i["reason"], i["code"]) for i in row["stream_issues"]}
    assert ("stream_required", "044") in stream_reasons
    assert ("not_offered", "001") in stream_reasons
    assert row["ready"] is False


def test_FR_SNR_020_save_refuses_codes_streams_and_sections_it_cannot_use(
    world: Any, api: Any, admin_engine: Engine
) -> None:
    section_id, sid = SW.senior_section(world, admin_engine)
    admin = world.person("office_admin")
    bad_code = api.call(
        admin,
        "PUT",
        _grid(section_id),
        json={"rows": [{"student_id": str(sid), "subjects": ["999"]}]},
    )
    assert bad_code.status_code == 422
    assert bad_code.json()["errors"][0]["code"] == "not_in_scheme"
    bad_stream = api.call(
        admin,
        "PUT",
        _grid(section_id),
        json={"rows": [{"student_id": str(sid), "stream_id": str(uuid.uuid4())}]},
    )
    assert bad_stream.status_code == 422
    assert bad_stream.json()["errors"][0]["code"] == "unknown_stream"
    # A class IX section is not a senior secondary class.
    ix = api.call(
        admin,
        "PUT",
        _grid(world.a.ids["section_9a"]),
        json={"rows": [{"student_id": str(sid), "subjects": ["301"]}]},
    )
    assert ix.status_code == 422
    assert ix.json()["errors"][0]["code"] == "not_for_this_class"
    read_ix = api.call(admin, "GET", _grid(world.a.ids["section_9a"]))
    assert read_ix.status_code == 200
    assert read_ix.json()["applies"] is False
    assert read_ix.json()["rows"] == []


def test_FR_SNR_023_grid_permissions_and_scope(world: Any, api: Any, admin_engine: Engine) -> None:
    section_id, sid = SW.senior_section(world, admin_engine)
    body = {"rows": [{"student_id": str(sid), "subjects": ["301"]}]}
    # Teachers read; they cannot record (403 from the route guard).
    for role in ("exam_coordinator", "teacher", "accountant"):
        res = api.call(world.person(role), "PUT", _grid(section_id), json=body)
        assert res.status_code == 403, (role, res.text)
    assert api.call(world.person("exam_coordinator"), "GET", _grid(section_id)).status_code == 200
    # The class teacher of 9A does not reach 11A (404, not 403).
    assert api.call(world.person("class_teacher"), "GET", _grid(section_id)).status_code == 404
    # Another school's owner gets 404 for school A's section.
    owner_b = world.b.people["owner"]
    assert api.call(owner_b, "GET", _grid(section_id)).status_code == 404
    other = api.call(world.b.people["owner"], "GET", _grid(world.b.ids["section_9a"]))
    assert other.status_code == 200
    assert other.json()["applies"] is False


def test_FR_SNR_031_precheck_sheets_for_xi_and_xii(
    world: Any, api: Any, admin_engine: Engine
) -> None:
    section_id, sid = SW.senior_section(world, admin_engine)
    stream = _stream(api, world, _unique("Commerce"), [])
    api.call(
        world.person("office_admin"),
        "PUT",
        _grid(section_id),
        json={
            "rows": [
                {
                    "student_id": str(sid),
                    "stream_id": stream["id"],
                    "subjects": ["301", "055", "054", "030", "041", "065"],
                    "photo_signature_ready": True,
                }
            ]
        },
    )
    res = api.call(
        world.person("exam_coordinator"), "GET", "/api/v1/senior-secondary/precheck?class_code=XI"
    )
    assert res.status_code == 200, res.text
    out = res.json()
    assert out["profile_key"] == "cbse-registration-2027"
    assert out["verified"] is False
    row = next(r for r in out["rows"] if r["student_id"] == str(sid))
    assert [s["main"] for s in row["subjects"]] == [True] * 5 + [False]
    accountancy = row["subjects"][1]
    assert (accountancy["code"], accountancy["theory"], accountancy["practical"]) == ("055", 80, 20)
    assert row["ready"] is True
    xii = api.call(
        world.person("principal"), "GET", "/api/v1/senior-secondary/precheck?class_code=XII"
    )
    assert xii.status_code == 200
    assert xii.json()["profile_key"] == "cbse-loc-2027"
    assert xii.json()["rows"] == []  # school A has no Class XII
    bad = api.call(
        world.person("principal"), "GET", "/api/v1/senior-secondary/precheck?class_code=X"
    )
    assert bad.status_code == 422
    # The class teacher (9A) reaches no Class XI student.
    ct = api.call(
        world.person("class_teacher"), "GET", "/api/v1/senior-secondary/precheck?class_code=XI"
    )
    assert ct.json()["rows"] == []


def test_FR_SNR_021_dq032_raises_xi_findings_for_the_registration_profile(
    world: Any, api: Any, admin_engine: Engine
) -> None:
    section_id, _ = SW.senior_section(world, admin_engine)
    sid = SW.create(world.a, name="Synthetica Senior Finding", section_key="section_11a")
    api.call(
        world.person("office_admin"),
        "PUT",
        _grid(section_id),
        json={"rows": [{"student_id": str(sid), "subjects": ["301", "041", "241"]}]},
    )
    who = world.person("exam_coordinator")
    body = {"scope": {"student_ids": [str(sid)]}, "profile_key": "cbse-registration-2027"}
    key = {"Idempotency-Key": f"dq-{uuid.uuid4()}"}
    run = api.call(who, "POST", "/api/v1/dq/runs", json=body, headers=key)
    assert run.status_code == 202, run.text
    listed = api.call(
        who,
        "GET",
        "/api/v1/dq/findings",
        params={"student_id": str(sid), "profile_key": "cbse-registration-2027"},
    )
    assert listed.status_code == 200, listed.text
    mine = [i for i in listed.json()["data"] if i["rule_id"] == "DQ-032"]
    texts = " ".join(i["explanation"]["en"] for i in mine)
    # One finding per field: board_subjects explains the first reason (too few subjects).
    assert "fewer subjects than the board needs" in texts, texts
    assert "photograph and signature" in texts
