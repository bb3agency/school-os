"""Imports read from incoming transfer certificates (``tc_incoming``; FR-IMP-040, FR-IMP-041):
the certificate's admission number is the previous school's, so it never finds a student of this
school. Synthetic data only."""

from __future__ import annotations

import random
import sys
import uuid
from typing import Any

import pytest
from sqlalchemy import Engine

from app.core.db import tenant_session
from app.imports.config import import_config
from app.imports.mapping import suggest
from app.students import service as students
from app.students.schemas import ValueIn

pytestmark = pytest.mark.db
S = sys.modules["sos_test_imports_support"]
TC = "tc_incoming"
OWN = "Our admission number"
HEADER = ["Admission No", "Name of the Student", "PEN", OWN]


def _pen() -> str:
    return "3" + "".join(random.choices("0123456789", k=10))


def _child(admin: Engine, school: Any, pen: str | None = None) -> tuple[uuid.UUID, str]:
    rows, numbers = S.class_list(1, prefix="TCI")
    S.imported(admin, school, S.xlsx_bytes(rows))
    sid = S.student_by_adm(admin, school.tenant_id, numbers[0])
    assert sid is not None
    if pen is not None:
        sheet = S.xlsx_bytes([["Adm No", "PEN", "Remark"], [numbers[0], pen, "x"]])
        S.imported(admin, school, sheet, source="udise_plus")
    return sid, numbers[0]


def _values(school: Any, sid: uuid.UUID, key: str) -> dict[str, str | None]:
    with tenant_session(school.tenant_id, school.people["owner"].user_id) as s:
        found = students.source_values(s, [sid], [key]).get(sid, {}).get(key, {})
    return {source: v.value for source, v in found.items()}


def _students(admin: Engine, school: Any) -> int:
    return int(
        S.count(admin, "SELECT count(*) FROM sis.students WHERE tenant_id = :t", t=school.tenant_id)
    )


def _codes(row: dict[str, Any]) -> list[tuple[str, str]]:
    return [(e["field"], e["code"]) for e in row["errors"]]


def test_FR_IMP_040_the_previous_schools_number_never_finds_a_student_here(
    world: Any, admin_engine: Engine
) -> None:
    """The wrong-child case: this school's number of one child is, by chance, the number another
    child had at the previous school."""
    pen = _pen()
    other, clash = _child(admin_engine, world.a)
    child, own_no = _child(admin_engine, world.a, pen)
    before = _students(admin_engine, world.a)
    rows = [
        HEADER,
        [clash, "Synthetica Tc One", pen, None],  # the PEN says who it is
        [clash, "Synthetica Tc Two", None, None],  # nothing says who it is
    ]
    batch_id = S.start(admin_engine, world.a, S.xlsx_bytes(rows), source=TC)
    mapping = S.batch(admin_engine, batch_id)["mapping"]
    assert (mapping["0"], mapping["3"]) == ("admission_no", "own_admission_no")
    first, second = S.rows(admin_engine, batch_id)
    assert (first["status"], first["action"], first["student_id"]) == ("valid", "update", child)
    assert (second["status"], second["action"], second["student_id"]) == ("error", None, None)
    assert _codes(second) == [("own_admission_no", "tc_student_unknown")]
    assert S.commit(world.a, batch_id, skip_error_rows=True) == "committed"

    assert _values(world.a, child, "admission_no") == {"admission_register": own_no, TC: clash}
    assert _values(world.a, child, "full_name")[TC] == "Synthetica Tc One"
    assert _values(world.a, other, "admission_no") == {"admission_register": clash}
    assert TC not in _values(world.a, other, "full_name")
    assert _students(admin_engine, world.a) == before
    # This school's own number is untouched (BR-01).
    assert S.student_by_adm(admin_engine, world.a.tenant_id, clash) == other


def test_FR_IMP_040_this_schools_number_in_its_own_column_finds_the_student(
    world: Any, admin_engine: Engine
) -> None:
    sid, own_no = _child(admin_engine, world.a)
    rows = [
        HEADER,
        ["OLD/77", "Synthetica Tc Three", None, own_no.lower()],
        ["OLD/77", "Synthetica Tc Four", None, "NOBODY-1"],  # two schools may share a number
    ]
    before = _students(admin_engine, world.a)
    batch_id = S.start(admin_engine, world.a, S.xlsx_bytes(rows), source=TC)
    first, second = S.rows(admin_engine, batch_id)
    assert (first["status"], first["student_id"]) == ("valid", sid), first
    assert first["parsed"]["admission_no"] == own_no.lower()
    assert first["parsed"]["values"]["admission_no"] == "OLD/77"
    assert _codes(second) == [("own_admission_no", "tc_no_matching_student")]
    assert S.commit(world.a, batch_id, skip_error_rows=True) == "committed"
    assert _values(world.a, sid, "admission_no") == {"admission_register": own_no, TC: "OLD/77"}
    # The same sheet again changes nothing and adds no second record.
    again = S.start(admin_engine, world.a, S.xlsx_bytes(rows), source=TC)
    assert S.rows(admin_engine, again)[0]["student_id"] == sid
    assert S.commit(world.a, again, skip_error_rows=True) == "committed"
    assert _students(admin_engine, world.a) == before


def test_FR_IMP_040_a_row_that_names_two_children_or_one_child_twice_is_refused(
    world: Any, admin_engine: Engine
) -> None:
    pen = _pen()
    holder, holder_no = _child(admin_engine, world.a, pen)
    _, own_no = _child(admin_engine, world.a)
    both = S.xlsx_bytes([HEADER, ["OLD/1", "Synthetica Tc Five", pen, own_no]])
    batch_id = S.start(admin_engine, world.a, both, source=TC)
    assert _codes(S.rows(admin_engine, batch_id)[0]) == [("udise_pen", "national_id_in_use")]
    # One child by this school's number on one row and by PEN on another.
    twice = [
        HEADER,
        ["OLD/1", "Synthetica Tc Six", None, holder_no],
        ["OLD/2", "Synthetica Tc Seven", pen, None],
    ]
    batch_id = S.start(admin_engine, world.a, S.xlsx_bytes(twice), source=TC)
    stored = S.rows(admin_engine, batch_id)
    assert [r["student_id"] for r in stored] == [holder, holder]
    assert [_codes(r) for r in stored] == [[("student", "duplicate_student_in_file")]] * 2
    # One of this school's numbers on two rows.
    same = [HEADER, *(["OLD/1", "Synthetica Tc Eight", None, n] for n in (own_no, own_no.lower()))]
    batch_id = S.start(admin_engine, world.a, S.xlsx_bytes(same), source=TC)
    expected = [[("own_admission_no", "duplicate_in_file")]] * 2
    assert [_codes(r) for r in S.rows(admin_engine, batch_id)] == expected


def test_FR_IMP_040_another_schools_child_is_never_matched(
    world: Any, admin_engine: Engine
) -> None:
    pen = _pen()
    number = S.adm("TCB")
    S.SW.create(
        world.b,
        name="Synthetica Other School",
        section_key=None,
        admission_no=number,
        extra=[ValueIn(attribute_key="udise_pen", source="udise_plus", value=pen)],
    )
    rows = [
        HEADER,
        ["OLD/1", "Synthetica Ten", pen, None],
        ["OLD/2", "Synthetica Eleven", None, number],
    ]
    batch_id = S.start(admin_engine, world.a, S.xlsx_bytes(rows), source=TC)
    stored = S.rows(admin_engine, batch_id)
    assert [_codes(r) for r in stored] == [
        [("own_admission_no", "tc_student_unknown")],
        [("own_admission_no", "tc_no_matching_student")],
    ]
    assert [r["student_id"] for r in stored] == [None, None]


def test_FR_IMP_041_a_transfer_certificate_sheet_needs_a_column_that_finds_the_student(
    world: Any, api: Any, admin_engine: Engine
) -> None:
    """The previous school's number alone is not enough to check the file, and the own-number
    column exists only for transfer certificates."""
    admin = world.person("office_admin")
    sheet = S.xlsx_bytes([["Admission No", "Name", "Remark"], ["OLD/5", "Synthetica Nine", "x"]])
    batch_id = S.start(admin_engine, world.a, sheet, source=TC)
    assert S.batch(admin_engine, batch_id)["status"] == "parsed"
    refused = api.call(admin, "POST", f"/api/v1/imports/{batch_id}/validate")
    assert refused.status_code == 422, refused.text
    assert {e["code"] for e in refused.json()["errors"]} == {"tc_match_not_mapped"}

    register = S.start(admin_engine, world.a, sheet)
    got = api.call(admin, "GET", f"/api/v1/imports/{register}")
    res = api.call(
        admin,
        "PUT",
        f"/api/v1/imports/{register}/mapping",
        json={"columns": [{"index": 0, "target": "own_admission_no"}]},
        headers={"If-Match": got.headers["ETag"]},
    )
    assert res.status_code == 422, res.text
    assert {e["code"] for e in res.json()["errors"]} == {"unknown_target"}


def test_FR_IMP_041_an_old_schools_number_is_never_suggested_as_this_schools() -> None:
    """A near match is not good enough for the column that says whose record a row is."""
    cfg = import_config()
    found = suggest(
        ["Old admission no", "Admission number", "Your admission no", OWN],
        cfg.synonyms,
        allowed_targets={"admission_no", "own_admission_no"},
        threshold=cfg.suggest_threshold,
    )
    assert [s.index for s in found if s.target == "own_admission_no"] == [3]
