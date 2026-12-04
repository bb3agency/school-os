"""Board marks pre-check, check sheets and the CBSE Class X second exam list over HTTP (FT-10;
lead decision D89; FR-EXP-031..050; invariants 1, 3, 6, 7).

A separate synthetic school from ``tests/insights/support.py`` (class X: 10A with ``x1``; the
school declares no board, so every board's profiles apply, FR-TEN-020). The CBSE defaults give
class X its catalogue with board codes. Synthetic data only (invariant 11).
"""

from __future__ import annotations

import csv
import datetime as dt
import importlib.util
import io
import sys
import uuid
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.academics import service as academics
from app.academics import subject_catalogue as catalogue
from app.academics.subject_schemas import SubjectDefaultsIn
from app.core.db import tenant_session
from app.students import service as students

# One school's story told in order (each test goes on from the last): `make test-order` moves the
# module, not its tests.
pytestmark = [pytest.mark.db, pytest.mark.random_order(disabled=True)]


def _load(name: str, path: Path) -> ModuleType:
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


S = _load(
    "sos_test_insights_support", Path(__file__).resolve().parents[1] / "insights" / "support.py"
)
SW = sys.modules["sos_test_student_world"]
IA_X = "cbse-ia-x-2027"
SECOND = "cbse-second-exam-2027"


@pytest.fixture(autouse=True)
def installed() -> Any:
    return S.install()


def _record(school: Any, sid: uuid.UUID, key: str, value: str) -> None:
    with tenant_session(school.tenant_id, school.people["owner"].user_id) as db:
        students.record_value(db, SW.admin_ctx(school), sid, key, "manual_entry", value)


@pytest.fixture(scope="module")
def school(world: Any, admin_engine: Engine) -> Any:
    s = S.insights_school(admin_engine, S.W.FIXED_YEAR)  # the profiles are those of 2027
    principal = S.principal_ctx(s)
    with tenant_session(s.tenant_id, principal.user_id) as db:
        out = catalogue.add_defaults(
            db,
            principal,
            s.ids["year"],
            SubjectDefaultsIn(class_ids=[s.ids["class_x"]], board="CBSE"),
        )
        assert out.added == 7
    for key, value in (
        ("first_language", "184"),
        ("second_language", "085"),
        ("board_subjects", "041,086,087"),
    ):
        _record(s, s.ids["x1"], key, value)
    day = dt.date(2026, 11, 27)
    s.ids["exam_ia"] = S.exam(s, "Synthetic internal assessment", day)
    S.marks(
        s,
        "section_10a",
        s.ids["exam_ia"],
        {
            s.ids["x1"]: [
                ("ENG", 18, 20),
                ("HIN", 17, 20),
                ("MAT", 80, 100),  # out of another maximum: never rescaled
                ("SCI", None, 20),  # absent
            ]  # SST: no paper
        },
    )
    s.ids["exam_board1"] = S.exam(s, "Synthetic board exam one", day)
    s.ids["exam_board2"] = S.exam(s, "Synthetic board exam two", day)
    S.marks(s, "section_10a", s.ids["exam_board1"], {s.ids["x1"]: [("MAT", 61, 80)]})
    S.marks(s, "section_10a", s.ids["exam_board2"], {s.ids["x1"]: [("MAT", 70, 80)]})
    return s


def _events(admin: Engine, tenant_id: uuid.UUID, action: str) -> list[dict[str, Any]]:
    with admin.connect() as c:
        return [
            dict(r._mapping)
            for r in c.execute(
                text(
                    "SELECT summary FROM audit.events WHERE tenant_id = :t AND action = :a "
                    "ORDER BY seq"
                ),
                {"t": tenant_id, "a": action},
            )
        ]


def _set_ia(api: Any, school: Any) -> Any:
    return api.call(
        school.people["exam"],
        "PUT",
        f"/api/v1/board-marks/{IA_X}/sources",
        json={
            "sources": [
                {"component_key": "internal_assessment", "exam_id": str(school.ids["exam_ia"])}
            ]
        },
    )


# --- overview and set-up (FR-EXP-031, FR-EXP-039, FR-EXP-040) -------------------------------------


def test_FR_EXP_031_overview_lists_unverified_profiles_exams_and_windows(
    school: Any, api: Any
) -> None:
    res = api.call(school.people["exam"], "GET", "/api/v1/board-marks")
    assert res.status_code == 200, res.text
    out = res.json()
    by_key = {p["key"]: p for p in out["profiles"]}
    assert {IA_X, "cbse-ia-xii-2027", "cisce-internal-2027", SECOND} <= set(by_key)
    ia = by_key[IA_X]
    assert ia["kind"] == "marks"
    assert ia["verified"] is False
    assert ia["final"] is False
    assert set(ia["missing_components"]) == {"internal_assessment", "practical"}
    assert {w["event_key"] for w in ia["windows"]} == {"cbse_internal_marks_2027"}
    assert by_key[SECOND]["kind"] == "second_exam"
    assert {w["event_key"] for w in by_key[SECOND]["windows"]} == {"cbse_second_exam_loc_2027"}
    assert school.ids["exam_ia"] in {uuid.UUID(e["id"]) for e in out["exams"]}


def test_FR_EXP_039_choosing_exams_needs_exam_manage_and_is_audited(
    school: Any, api: Any, admin_engine: Engine
) -> None:
    denied = api.call(
        school.people["office_admin"],
        "PUT",
        f"/api/v1/board-marks/{IA_X}/sources",
        json={"sources": [{"component_key": "internal_assessment", "exam_id": None}]},
    )
    assert denied.status_code == 403
    bad = api.call(
        school.people["exam"],
        "PUT",
        f"/api/v1/board-marks/{IA_X}/sources",
        json={
            "sources": [
                {"component_key": "internal_assessment", "exam_id": str(uuid.uuid4())},
                {"component_key": "nonsense", "exam_id": None},
            ]
        },
    )
    assert bad.status_code == 422
    assert {e["code"] for e in bad.json()["errors"]} == {"unknown_exam", "unknown_component"}
    res = _set_ia(api, school)
    assert res.status_code == 200, res.text
    out = res.json()
    assert out["missing_components"] == ["practical"]
    assert [s["component_key"] for s in out["sources"]] == ["internal_assessment"]
    assert out["final"] is False
    event = _events(admin_engine, school.tenant_id, "dq.board_marks.sources_set")[-1]["summary"]
    assert event == {
        "profile_key": IA_X,
        "components": {"internal_assessment": str(school.ids["exam_ia"])},
    }


# --- section lines and findings (FR-EXP-032..035) -------------------------------------------------


def test_FR_EXP_034_section_lines_show_each_state(school: Any, api: Any) -> None:
    assert _set_ia(api, school).status_code == 200
    res = api.call(
        school.people["exam"],
        "GET",
        f"/api/v1/board-marks/{IA_X}/sections/{school.ids['section_10a']}",
    )
    assert res.status_code == 200, res.text
    (x1,) = [c for c in res.json()["candidates"] if c["student_id"] == str(school.ids["x1"])]
    states = {line["code"]: line["components"][0]["state"] for line in x1["lines"]}
    assert states == {
        "184": "ok",
        "085": "ok",
        "041": "max_differs",
        "086": "absent",
        "087": "missing",
    }
    assert x1["ready"] is False
    eng = next(line for line in x1["lines"] if line["code"] == "184")
    assert eng["components"][0]["marks"] == "18.00"
    # Class IX is not a class of the profile: nothing to list.
    wrong = api.call(
        school.people["exam"],
        "GET",
        f"/api/v1/board-marks/{IA_X}/sections/{school.ids['section_9a']}",
    )
    assert wrong.status_code == 200
    assert wrong.json()["applies"] is False
    assert wrong.json()["candidates"] == []


def test_SEC_015_section_lines_need_marks_read_in_reach(school: Any, api: Any, world: Any) -> None:
    path = f"/api/v1/board-marks/{IA_X}/sections/{school.ids['section_10a']}"
    office = api.call(school.people["office_admin"], "GET", path)
    assert office.status_code == 403  # no marks.read
    other = api.call(
        school.people["exam"],
        "GET",
        f"/api/v1/board-marks/{IA_X}/sections/{world.b.ids['section_9a']}",
    )
    assert other.status_code == 404  # another school's section


def test_FR_EXP_034_run_raises_dq_033_findings_and_never_changes_marks(
    school: Any, api: Any, admin_engine: Engine
) -> None:
    assert _set_ia(api, school).status_code == 200
    run = api.call(
        school.people["exam"],
        "POST",
        "/api/v1/dq/runs",
        json={"scope": {"section_ids": [str(school.ids["section_10a"])]}, "profile_key": IA_X},
    )
    assert run.status_code in (200, 201, 202), run.text
    res = api.call(
        school.people["exam"],
        "GET",
        f"/api/v1/dq/findings?profile_key={IA_X}&rule_id=DQ-033&limit=50",
    )
    assert res.status_code == 200, res.text
    found = {
        f["attribute_key"]: f["explanation"]["code"]
        for f in res.json()["data"]
        if f["student"]["id"] == str(school.ids["x1"])
    }
    assert found == {
        "marks_041_internal_assessment": "DQ-033-MAX",
        "marks_086_internal_assessment": "DQ-033-ABSENT",
        "marks_087_internal_assessment": "DQ-033",
    }
    with admin_engine.connect() as c:
        stored = c.execute(
            text(
                "SELECT m.marks, m.max_marks FROM sis.exam_marks m "
                "JOIN sis.subjects s ON s.id = m.subject_id WHERE m.exam_id = :e AND s.code = 'MAT'"
            ),
            {"e": school.ids["exam_ia"]},
        ).one()
    assert (float(stored.marks), float(stored.max_marks)) == (80.0, 100.0)  # invariant 6


# --- check sheet (FR-EXP-038, FR-EXP-039) ---------------------------------------------------------


def _sheet(api: Any, who: Any, section_id: uuid.UUID, **kw: Any) -> Any:
    return api.call(
        who,
        "GET",
        f"/api/v1/exports/board-marks/{IA_X}/sheet?section_id={section_id}&format=csv",
        **kw,
    )


def test_FR_EXP_038_check_sheet_is_a_draft_until_the_exam_is_locked(
    school: Any, api: Any, admin_engine: Engine
) -> None:
    assert _set_ia(api, school).status_code == 200
    section = school.ids["section_10a"]
    assert _sheet(api, school.people["exam"], section, mfa=False).status_code == 428
    res = _sheet(api, school.people["exam"], section)
    assert res.status_code == 200, res.text
    assert "draft" in res.headers["content-disposition"]
    rows = list(csv.reader(io.StringIO(res.content.decode("utf-8-sig"))))
    header = rows[1]
    assert header[:4] == ["Draft", "Roll no.", "Admission no.", "Candidate's name"]
    body = [dict(zip(header, r, strict=True)) for r in rows[2:]]
    by_code = {r["Subject code"]: r for r in body}
    assert by_code["184"]["Marks"] == "18"
    assert by_code["041"]["Marks"] == ""  # not out of the board maximum: never printed
    assert by_code["041"]["Status"].startswith("Paper not out of")
    assert by_code["086"]["Status"].startswith("Marked absent")
    event = _events(admin_engine, school.tenant_id, "export.board_marks_sheet.downloaded")[-1]
    assert event["summary"]["final"] is False
    assert event["summary"]["format"] == "csv"
    assert "Synthetica" not in str(event["summary"])  # ids and counts only


def test_FR_EXP_039_sheet_is_final_once_every_chosen_exam_is_locked(school: Any, api: Any) -> None:
    exam = S.exam(school, f"Synthetic practical {uuid.uuid4().hex[:6]}", dt.date(2026, 11, 27))
    res = api.call(
        school.people["exam"],
        "PUT",
        f"/api/v1/board-marks/{IA_X}/sources",
        json={
            "sources": [
                {"component_key": "internal_assessment", "exam_id": str(school.ids["exam_ia"])},
                {"component_key": "practical", "exam_id": str(exam)},
            ]
        },
    )
    assert res.status_code == 200, res.text
    assert res.json()["missing_components"] == []
    principal = S.principal_ctx(school)
    for exam_id in (school.ids["exam_ia"], exam):
        with tenant_session(school.tenant_id, principal.user_id) as db:
            academics.lock_exam(db, principal, exam_id)
    overview = api.call(school.people["exam"], "GET", "/api/v1/board-marks").json()
    ia = next(p for p in overview["profiles"] if p["key"] == IA_X)
    assert ia["final"] is True
    sheet = _sheet(api, school.people["exam"], school.ids["section_10a"])
    assert sheet.status_code == 200
    assert "final" in sheet.headers["content-disposition"]
    rows = list(csv.reader(io.StringIO(sheet.content.decode("utf-8-sig"))))
    assert rows[1][0] == "Roll no."  # no draft column


def test_SEC_015_sheet_needs_export_board_and_marks_reach(
    school: Any, api: Any, world: Any
) -> None:
    teacher = _sheet(api, school.people["teacher"], school.ids["section_10a"])
    assert teacher.status_code == 403
    other = _sheet(api, school.people["exam"], world.b.ids["section_9a"])
    assert other.status_code == 404


# --- second exam (FR-EXP-041..047) ----------------------------------------------------------------


def _second_path(section_id: uuid.UUID) -> str:
    return f"/api/v1/sections/{section_id}/second-exam"


def test_FR_EXP_042_register_students_with_subjects(school: Any, api: Any) -> None:
    path = _second_path(school.ids["section_10a"])
    office = school.people["office_admin"]
    bad = api.call(
        office,
        "PUT",
        path,
        json={
            "rows": [{"student_id": str(school.ids["x1"]), "registered": True, "subjects": ["402"]}]
        },
    )
    assert bad.status_code == 422
    assert bad.json()["errors"][0]["code"] == "not_in_scheme"
    res = api.call(
        office,
        "PUT",
        path,
        json={
            "source": "parent_form",
            "rows": [
                {
                    "student_id": str(school.ids["x1"]),
                    "registered": True,
                    "subjects": ["041", "086"],
                }
            ],
        },
    )
    assert res.status_code == 200, res.text
    grid = res.json()["grid"]
    (row,) = [r for r in grid["rows"] if r["student_id"] == str(school.ids["x1"])]
    assert row["registered"] is True
    assert row["subjects"] == ["041", "086"]
    assert row["offered"] == ["184", "085", "041", "086", "087"]
    assert row["ready"] is True
    assert grid["scheme"]["verified"] is False
    # Not for class IX.
    ix = api.call(
        office,
        "PUT",
        _second_path(school.ids["section_9a"]),
        json={"rows": [{"student_id": str(school.ids["a1"]), "registered": True}]},
    )
    assert ix.status_code == 422
    # The exam coordinator reads the list but does not record choices.
    assert api.call(school.people["exam"], "GET", path).status_code == 200
    assert (
        api.call(
            school.people["exam"],
            "PUT",
            path,
            json={"rows": [{"student_id": str(school.ids["x1"])}]},
        ).status_code
        == 403
    )


def test_FR_STU_037_the_last_second_exam_subject_can_be_cleared(school: Any, api: Any) -> None:
    """Whatever source holds the choice (a parent's form and the office), nothing is left."""
    path = _second_path(school.ids["section_10a"])
    office = school.people["office_admin"]
    x1 = str(school.ids["x1"])

    def save(source: str, subjects: list[str]) -> dict[str, Any]:
        body = {
            "source": source,
            "rows": [{"student_id": x1, "registered": True, "subjects": subjects}],
        }
        res = api.call(office, "PUT", path, json=body)
        assert res.status_code == 200, res.text
        row: dict[str, Any] = next(r for r in res.json()["grid"]["rows"] if r["student_id"] == x1)
        return row

    save("parent_form", ["041", "086"])
    assert save("manual_entry", ["041"])["subjects"] == ["041"]
    row = save("manual_entry", [])
    assert row["subjects"] == []
    # What depends on the choice: still registered, so the list says the subjects are missing.
    assert [i["reason"] for i in row["issues"]] == ["missing"]
    assert row["ready"] is False
    sheet = api.call(
        school.people["exam"],
        "GET",
        f"/api/v1/exports/second-exam/{SECOND}/sheet"
        f"?section_id={school.ids['section_10a']}&format=csv",
    )
    assert sheet.status_code == 200, sheet.text
    assert "041" not in sheet.text
    assert save("manual_entry", ["041"])["subjects"] == ["041"]


def test_FR_QA5_055_a_parent_who_withdraws_is_no_longer_registered(school: Any, api: Any) -> None:
    """Typed by staff first, taken back on the parent's form later: the child stayed on the list
    of the second exam, with its fee."""
    path = _second_path(school.ids["section_10a"])
    office = school.people["office_admin"]
    x1 = str(school.ids["x1"])

    def save(source: str, registered: bool, subjects: list[str]) -> dict[str, Any]:
        entry = {"student_id": x1, "registered": registered, "subjects": subjects}
        res = api.call(office, "PUT", path, json={"source": source, "rows": [entry]})
        assert res.status_code == 200, res.text
        row: dict[str, Any] = next(r for r in res.json()["grid"]["rows"] if r["student_id"] == x1)
        return row

    save("manual_entry", True, ["041"])
    assert save("parent_form", True, ["086"])["subjects"] == ["086"]
    assert save("parent_form", False, ["086"])["registered"] is False
    assert save("manual_entry", True, ["041"])["registered"] is True


def test_FR_EXP_047_second_exam_sheet_and_best_of_two(school: Any, api: Any) -> None:
    api.call(
        school.people["office_admin"],
        "PUT",
        _second_path(school.ids["section_10a"]),
        json={
            "rows": [{"student_id": str(school.ids["x1"]), "registered": True, "subjects": ["041"]}]
        },
    )
    sheet = api.call(
        school.people["exam"],
        "GET",
        f"/api/v1/exports/second-exam/{SECOND}/sheet?section_id={school.ids['section_10a']}&format=csv",
    )
    assert sheet.status_code == 200, sheet.text
    rows = list(csv.reader(io.StringIO(sheet.content.decode("utf-8-sig"))))
    assert rows[1] == [
        "Roll no.",
        "Admission no.",
        "Candidate's name",
        "Class and section",
        "Subject codes",
        "Subjects",
    ]
    assert rows[2][1] == "SYN-X1"
    assert rows[2][4] == "041"
    res = api.call(
        school.people["exam"],
        "PUT",
        f"/api/v1/board-marks/{SECOND}/sources",
        json={
            "sources": [
                {"component_key": "first_attempt", "exam_id": str(school.ids["exam_board1"])},
                {"component_key": "second_attempt", "exam_id": str(school.ids["exam_board2"])},
            ]
        },
    )
    assert res.status_code == 200, res.text
    best = api.call(
        school.people["exam"],
        "GET",
        f"/api/v1/board-marks/{SECOND}/sections/{school.ids['section_10a']}/best-of-two",
    )
    assert best.status_code == 200, best.text
    out = best.json()
    assert out["rule_confirmed"] is False
    (row,) = out["rows"]
    (maths,) = row["subjects"]
    assert maths["code"] == "041"
    assert maths["better"] == "second"
    office = api.call(
        school.people["office_admin"],
        "GET",
        f"/api/v1/board-marks/{SECOND}/sections/{school.ids['section_10a']}/best-of-two",
    )
    assert office.status_code == 403  # no marks.read


def test_FR_EXP_043_second_exam_run_raises_dq_034(school: Any, api: Any) -> None:
    api.call(
        school.people["office_admin"],
        "PUT",
        _second_path(school.ids["section_10a"]),
        json={
            "rows": [
                {
                    "student_id": str(school.ids["x1"]),
                    "registered": True,
                    "subjects": ["184", "041", "086", "087"],
                }
            ]
        },
    )
    run = api.call(
        school.people["exam"],
        "POST",
        "/api/v1/dq/runs",
        json={"scope": {"section_ids": [str(school.ids["section_10a"])]}, "profile_key": SECOND},
    )
    assert run.status_code in (200, 201, 202), run.text
    res = api.call(
        school.people["exam"],
        "GET",
        f"/api/v1/dq/findings?profile_key={SECOND}&rule_id=DQ-034&limit=50",
    )
    codes = [
        f["explanation"]["code"]
        for f in res.json()["data"]
        if f["student"]["id"] == str(school.ids["x1"])
    ]
    assert codes == ["DQ-034-MANY"]


# --- catalogue board codes (FR-EXP-033) -----------------------------------------------------------


def test_FR_EXP_033_catalogue_subjects_carry_unique_board_codes(school: Any, api: Any) -> None:
    res = api.call(
        school.people["principal"],
        "GET",
        f"/api/v1/academic-years/{school.ids['year']}/subjects?class_id={school.ids['class_x']}",
    )
    assert res.status_code == 200, res.text
    subjects = {s["code"]: s for s in res.json()["classes"][0]["subjects"]}
    assert subjects["MAT"]["board_codes"] == ["041", "241"]
    assert subjects["HIN"]["board_codes"] == ["002", "085"]
    taken = api.call(
        school.people["principal"],
        "PATCH",
        f"/api/v1/subjects/{subjects['SCI']['id']}",
        json={"board_codes": ["041"]},
    )
    assert taken.status_code == 422
    assert taken.json()["errors"][0]["code"] == "board_code_taken"
    changed = api.call(
        school.people["principal"],
        "PATCH",
        f"/api/v1/subjects/{subjects['IT']['id']}",
        json={"board_codes": ["402", "417"]},
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["board_codes"] == ["402", "417"]
