"""Parents in a spreadsheet: headings, numbers and the plan per row (FR-IMP-043..FR-IMP-050; D109).

Pure tests, no database. Names are invented; mobile numbers are from the unassigned-looking
99999 0xxxx range used across the suites.
"""

from __future__ import annotations

import datetime as dt
import sys
from typing import Any

import pytest

from app.core.textnorm import comparison_key
from app.imports.config import import_config
from app.imports.mapping import normalize_header, suggest
from app.imports.parents import (
    PARENT_TARGETS,
    ParentBook,
    ParentOnRecord,
    heading_target,
    parse_phone,
)
from app.imports.sheet import read_sheet
from app.imports.validation import (
    AttributeSpec,
    ExistingStudent,
    ValidationContext,
    allowed_targets,
    mapping_problems,
    validate_sheet,
)
from app.imports.values import ClassResolver

S = sys.modules["sos_test_imports_support"]
CFG = import_config()
WORDS = CFG.parents
NUMBER, OTHER = "9999901234", "9999905678"
FATHER, MOTHER = "Synthetica Ramana", "Synthetica Lakshmi"
SPECS = {
    k: AttributeSpec(k, "text", "C2", True, None, None)
    for k in ("admission_no", "full_name", "father_name", "mother_name")
}
COLUMNS = (
    "admission_no",
    "full_name",
    "father_name",
    "mother_name",
    "father_phone",
    "mother_phone",
    "guardian_name",
    "guardian_phone",
    "contact_phone",
    "primary_contact",
    "father_address",
)


def _check(
    *rows: dict[str, Any],
    book: ParentBook | None = None,
    existing: dict[str, ExistingStudent] | None = None,
    permitted: bool = True,
    source: str = "manual_entry",
    sensitive: bool = True,
    sensitive_students: frozenset[str] = frozenset(),
) -> Any:
    data = [[r.get(c) for c in COLUMNS] for r in rows]
    sheet = read_sheet(S.csv_bytes([[c.upper() for c in COLUMNS], *data]), "csv", CFG.limits)
    ctx = ValidationContext(
        source=source,
        specs=SPECS,
        classes=ClassResolver([], {}, ()),
        sections=[],
        has_current_year=True,
        allowed_sections=None,
        can_create=True,
        can_update_sensitive=sensitive,
        sensitive_students=sensitive_students,
        existing=existing or {},
        config=CFG,
        today=dt.date(2026, 12, 2),
        parents=(book or ParentBook()) if permitted else None,
    )
    return validate_sheet(sheet, {str(i): c for i, c in enumerate(COLUMNS)}, ctx)


def _row(number: str = "A1", **cells: Any) -> dict[str, Any]:
    return {"admission_no": number, "full_name": f"Synthetica {number}", **cells}


def _issues(result: Any, index: int = 0) -> tuple[list[str], list[str]]:
    row = result.rows[index]
    return (
        [f"{e['field']}:{e['code']}" for e in row.errors],
        [f"{w['field']}:{w['code']}" for w in row.warnings if w["code"] != "no_section"],
    )


def _plans(result: Any, index: int = 0) -> list[tuple[str, str, str | None, bool]]:
    return [(p.relationship, p.action, p.phone, p.primary) for p in result.rows[index].parents]


# --- headings (FR-IMP-044) ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("heading", "target"),
    [
        ("Father's Mobile No.", "father_phone"),
        ("FATHER MOBILE", "father_phone"),
        ("Father Ph", "father_phone"),
        ("F. Mobile", "father_phone"),
        ("Mob. No. (Mother)", "mother_phone"),
        ("Mother\u2019s Contact Number", "mother_phone"),
        ("Guardian Phone", "guardian_phone"),
        ("Guardian's Name", "guardian_name"),
        ("Name of the Guardian", "guardian_name"),
        ("Parent Ph", "contact_phone"),
        ("Contact No", "contact_phone"),
        ("WhatsApp No", "contact_phone"),
        ("Mobile", "contact_phone"),
        ("Father/Mother Mobile", "contact_phone"),
        ("Primary contact", "primary_contact"),
        ("Main Contact", "primary_contact"),
        ("Father Address", "father_address"),
        # Not a parent's, or the register's own columns.
        ("Emergency contact", None),
        ("Student Mobile", None),
        ("Father's Name", None),
        ("Address", None),
        ("Contact Address", None),
        ("S.No.", None),
        ("Name", None),
        ("Mother", None),
        ("M", None),
    ],
)
def test_FR_IMP_044_headings_schools_really_use(heading: str, target: str | None) -> None:
    assert heading_target(normalize_header(heading), WORDS) == target


def test_FR_IMP_044_suggestions_keep_the_register_names_and_add_the_numbers() -> None:
    headers = [
        "Adm No",
        "Name of the Student",
        "Father's Name",
        "Father Mobile",
        "Mother's Name",
        "Mother Mobile",
        "Contact No",
        "WhatsApp No",
    ]
    found = suggest(
        headers,
        CFG.synonyms,
        allowed_targets=allowed_targets(SPECS, "admission_register"),
        threshold=CFG.suggest_threshold,
        read_heading=lambda h: heading_target(h, WORDS),
    )
    assert [s.target for s in found] == [
        "admission_no",
        "full_name",
        "father_name",
        "father_phone",
        "mother_name",
        "mother_phone",
        "contact_phone",  # the left-most of two family numbers; the other waits for a person
        None,
    ]


def test_FR_IMP_043_only_the_schools_own_sources_add_parents() -> None:
    for source in ("admission_register", "manual_entry", "parent_form"):
        assert set(PARENT_TARGETS) <= allowed_targets(SPECS, source)
    for source in ("udise_plus", "tc_incoming", "board_registration", "birth_certificate"):
        assert not set(PARENT_TARGETS) & allowed_targets(SPECS, source)
        problems = mapping_problems({"0": "father_phone"}, 1, SPECS, source)
        assert [p["code"] for p in problems] == ["source_not_allowed"]


# --- numbers (FR-IMP-045) -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("cell", "number"),
    [
        (9999901234, NUMBER),
        (9999901234.0, NUMBER),
        ("9999901234.0", NUMBER),
        ("9.999901234E+09", NUMBER),
        ("+91 99999 01234", NUMBER),
        ("099999-01234", NUMBER),
        ("'9999901234", NUMBER),
        ("9999901234 / 9999901234", NUMBER),
        ("", None),
        ("NA", None),
        ("N.A.", None),
        ("-", None),
        (0, None),
    ],
)
def test_FR_IMP_045_numbers_are_recovered_only_when_exact(cell: Any, number: str | None) -> None:
    assert parse_phone(cell, WORDS) == (number, None)


@pytest.mark.parametrize(
    ("cell", "code"),
    [
        ("9.99E+09", "phone_rounded"),
        ("9.99990E+09", "phone_rounded"),
        (9990000000.0, "phone_rounded"),  # 9.99E+09 saved again by Excel
        ("9990000000", "phone_rounded"),
        ("9999901234 / 9999905678", "phone_several"),
        ("99999012349999905678", "phone_several"),
        ("12345", "invalid_phone"),
        ("1999901234", "invalid_phone"),
        ("ask father", "invalid_phone"),
        (99999.5, "invalid_phone"),
    ],
)
def test_FR_IMP_045_anything_else_is_a_row_error(cell: Any, code: str) -> None:
    assert parse_phone(cell, WORDS) == (None, code)


def test_FR_IMP_045_FR_DDA_562_an_aadhaar_like_number_is_skipped_and_not_kept() -> None:
    result = _check(_row(father_name=FATHER, father_phone=S.valid_aadhaar()))
    errors, warnings = _issues(result)[:2]
    assert errors == []
    assert "father_phone:aadhaar_full_number_rejected" in warnings
    assert result.rows[0].parents[0].phone is None


# --- one row (FR-IMP-043, FR-IMP-046) -------------------------------------------------------------


def test_FR_IMP_043_a_new_student_gets_both_parents_and_a_main_contact() -> None:
    result = _check(_row(father_name=FATHER, mother_name=MOTHER, mother_phone=NUMBER))
    assert _issues(result) == ([], [])
    # The main contact is the first one with a number.
    assert _plans(result) == [("father", "new", None, False), ("mother", "new", NUMBER, True)]
    # The register values are recorded exactly as before: one column feeds both.
    assert result.rows[0].values["father_name"] == FATHER
    assert (result.stats["parents_new"], result.stats["parent_numbers"]) == (2, 1)


def test_FR_IMP_043_staged_rows_never_hold_a_number_or_an_address() -> None:
    result = _check(
        _row(father_name=FATHER, father_phone=NUMBER, father_address="12 Synthetica Street")
    )
    staged = result.rows[0].parsed(SPECS)
    assert staged["parents"] == [
        {
            "relationship": "father",
            "name": FATHER,
            "has_phone": True,
            "action": "new",
            "primary": True,
        }
    ]
    assert NUMBER not in repr(staged)
    assert "Street" not in repr(staged)


def test_FR_IMP_043_the_named_main_contact_gets_the_family_number() -> None:
    row = _row(
        father_name=FATHER, mother_name=MOTHER, contact_phone=NUMBER, primary_contact="Mother"
    )
    assert _plans(_check(row)) == [("father", "new", None, False), ("mother", "new", NUMBER, True)]
    row.pop("primary_contact")
    assert _plans(_check(row)) == [("father", "new", NUMBER, True), ("mother", "new", None, False)]
    row["father_phone"] = OTHER  # the father's own column wins
    result = _check(row)
    assert _plans(result)[0] == ("father", "new", OTHER, True)
    assert _issues(result)[1] == ["contact_phone:contact_phone_not_used"]


def test_FR_IMP_043_a_guardian_who_is_the_father_is_one_person() -> None:
    result = _check(_row(father_name=FATHER, guardian_name=FATHER.upper(), guardian_phone=NUMBER))
    assert _plans(result) == [("father", "new", NUMBER, True)]


@pytest.mark.parametrize(
    ("cells", "problem"),
    [
        ({"father_phone": NUMBER}, "father_phone:parent_name_missing"),
        ({"contact_phone": NUMBER}, "contact_phone:parent_name_missing"),
        (
            {"father_name": FATHER, "primary_contact": "Mother"},
            "primary_contact:primary_contact_missing",
        ),
        ({"father_name": FATHER, "primary_contact": "Uncle"}, "primary_contact:not_a_parent"),
    ],
)
def test_FR_IMP_046_a_number_without_a_person_is_a_row_error(
    cells: dict[str, Any], problem: str
) -> None:
    assert _issues(_check(_row(**cells)))[0] == [problem]


def test_FR_IMP_046_blank_names_and_late_parents_are_not_contacts() -> None:
    result = _check(_row(father_name="Late Synthetica Rao", mother_name="NA"))
    assert _issues(result) == ([], ["father_name:parent_late_not_added"])
    assert _plans(result) == []


# --- parents on record: never overwritten, never merged (FR-IMP-047; invariant 6) -----------------


def _record(**changes: Any) -> ParentBook:
    values: dict[str, Any] = {
        "guardian_id": "g1",
        "relationship": "father",
        "name_key": comparison_key(FATHER),
        "phone": NUMBER,
        "is_primary": True,
    }
    on_record = ParentOnRecord(**{**values, **changes})
    return ParentBook(of_student={"s1": [on_record]}, students={"s1"})


EXISTING = {"a1": ExistingStudent("s1", None, {})}


def test_FR_IMP_047_importing_the_same_sheet_again_adds_nothing() -> None:
    row = _row(father_name=FATHER.upper(), father_phone=NUMBER, primary_contact="Father")
    result = _check(row, book=_record(), existing=EXISTING)
    assert _issues(result) == ([], [])
    assert _plans(result) == [("father", "same", None, False)]


def test_FR_IMP_047_a_missing_number_is_filled_in() -> None:
    row = _row(father_name=FATHER, father_phone=NUMBER)
    result = _check(row, book=_record(phone=None), existing=EXISTING)
    assert _issues(result) == ([], [])
    plan = result.rows[0].parents[0]
    assert (plan.action, plan.guardian_id, plan.phone) == ("fill", "g1", NUMBER)


def test_FR_IMP_047_another_number_is_a_warning_and_the_recorded_one_stays() -> None:
    row = _row(father_name=FATHER, father_phone=OTHER)
    result = _check(row, book=_record(), existing=EXISTING)
    assert _issues(result) == ([], ["father_phone:parent_phone_kept"])
    assert _plans(result) == [("father", "same", None, False)]


def test_FR_IMP_047_another_name_waits_for_a_person() -> None:
    row = _row(father_name="Synthetica Somebody", father_phone=OTHER)
    result = _check(row, book=_record(), existing=EXISTING)
    assert _issues(result)[0] == ["father_name:parent_name_differs"]
    # The register name column alone never blocks the row: its value follows its own rules.
    alone = _check(_row(father_name="Synthetica Somebody"), book=_record(), existing=EXISTING)
    assert _issues(alone) == ([], ["father_name:parent_name_kept"])
    assert _plans(alone) == []


def test_FR_IMP_047_the_recorded_main_contact_stays() -> None:
    row = _row(mother_name=MOTHER, mother_phone=OTHER, primary_contact="Mother")
    result = _check(row, book=_record(), existing=EXISTING)
    assert _issues(result) == ([], ["primary_contact:primary_contact_kept"])
    assert _plans(result) == [("mother", "new", OTHER, False)]


def test_FR_IMP_047_a_number_shared_with_a_child_out_of_reach_is_not_changed() -> None:
    row = _row(father_name=FATHER, father_phone=NUMBER)
    result = _check(row, book=_record(phone=None, in_reach=False), existing=EXISTING)
    assert _issues(result)[0] == ["father_phone:parent_shared_out_of_reach"]


# --- brothers and sisters (FR-IMP-048) ------------------------------------------------------------


def test_FR_IMP_048_same_name_and_number_is_one_parent_of_two_children() -> None:
    rows = [
        _row("A1", father_name=FATHER, father_phone=NUMBER),
        _row("A2", father_name=FATHER.upper(), father_phone=f"+91 {NUMBER}"),
        _row("A3", father_name="Synthetica Cousin", father_phone=NUMBER),  # a shared phone only
        _row("A4", father_name=FATHER),  # the same name without a number
    ]
    result = _check(*rows)
    actions = [r.parents[0].action for r in result.rows]
    assert actions == ["new", "share", "new", "new"]
    keys = [r.parents[0].key for r in result.rows]
    assert keys[0] == keys[1]
    assert len(set(keys)) == 3
    assert result.stats["parents_new"] == 3
    assert result.stats["parents_shared"] == 1


def test_FR_IMP_048_a_parent_already_in_the_school_is_linked() -> None:
    contact = {(comparison_key(FATHER), NUMBER): [("g9", frozenset({"father"}))]}
    result = _check(
        _row(father_name=FATHER, father_phone=NUMBER), book=ParentBook(by_contact=contact)
    )
    plan = result.rows[0].parents[0]
    assert (plan.action, plan.guardian_id, plan.primary) == ("share", "g9", True)
    # A father is never linked as somebody's mother.
    other = _check(
        _row(mother_name=FATHER, mother_phone=NUMBER), book=ParentBook(by_contact=contact)
    )
    assert other.rows[0].parents[0].action == "new"


def test_FR_IMP_048_a_row_that_cannot_be_added_shares_nothing() -> None:
    bad = _row("A1", father_name=FATHER, father_phone=NUMBER, mother_phone="12345")
    result = _check(bad, _row("A2", father_name=FATHER, father_phone=NUMBER))
    assert result.rows[0].status == "error"
    assert result.rows[1].parents[0].action == "new"


# --- permission (FR-IMP-049) ----------------------------------------------------------------------


def test_FR_IMP_049_without_the_permission_parent_columns_are_all_or_nothing() -> None:
    names = _check(_row(father_name=FATHER), permitted=False)
    assert _issues(names) == ([], [])  # the register value as before, nobody added
    assert _plans(names) == []
    numbers = _check(_row(father_name=FATHER, father_phone=NUMBER), permitted=False)
    assert _issues(numbers)[0] == ["father_phone:parents_not_permitted"]


NOT_ALLOWED = "sensitive_update_not_permitted"


@pytest.mark.parametrize("column", ["father_phone", "father_address", "contact_phone"])
def test_FR_IMP_049_a_number_for_an_existing_student_needs_the_sensitive_right(column: str) -> None:
    """A-10 (owner decision): as for every other restricted value, the whole row waits."""
    value = "12 Synthetica Street" if column.endswith("address") else OTHER
    row = _row(father_name=FATHER, **{column: value})
    refused = _check(row, book=_record(), existing=EXISTING, sensitive=False)
    # Nothing is compared with the record, so no warning tells that another number is there.
    assert _issues(refused) == ([f"{column}:{NOT_ALLOWED}"], [])
    assert refused.rows[0].status == "error"
    assert _plans(refused) == [("father", "same", None, False)]
    scoped = _check(
        row,
        book=_record(),
        existing=EXISTING,
        sensitive=False,
        sensitive_students=frozenset({"s1"}),
    )
    assert _issues(scoped)[0] == []


def test_FR_IMP_049_names_and_new_students_do_not_need_the_sensitive_right() -> None:
    names = _check(
        _row(father_name=FATHER, mother_name=MOTHER),
        book=_record(),
        existing=EXISTING,
        sensitive=False,
    )
    assert _issues(names) == ([], [])
    assert _plans(names)[1] == ("mother", "new", None, False)
    new = _check(_row("N1", father_name=FATHER, father_phone=NUMBER), sensitive=False)
    assert _issues(new) == ([], [])
    assert _plans(new) == [("father", "new", NUMBER, True)]
