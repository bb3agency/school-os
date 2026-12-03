"""The Excel files school offices really keep (FR-FIT-010..014): merged headings, a heading on every
printed page, dates typed as text, "S/o" in the name, a surname column, one section a class,
"BC-B" in the category column. Pure tests, synthetic data."""

from __future__ import annotations

import dataclasses
import datetime as dt
import io
from typing import Any

import pytest
from openpyxl import Workbook

from app.imports.config import import_config
from app.imports.mapping import suggest
from app.imports.parents import heading_target
from app.imports.presets import load_presets, preset_mapping
from app.imports.sheet import Sheet, read_sheet
from app.imports.validation import (
    AttributeSpec,
    ExistingStudent,
    SectionInfo,
    ValidationContext,
    allowed_targets,
    validate_sheet,
)
from app.imports.values import ClassInfo, ClassResolver, parse_date

CFG = import_config()
TODAY = dt.date(2026, 12, 3)
COMMUNITIES = ("oc", "bc_a", "bc_b", "bc_c", "bc_d", "bc_e", "sc", "st")


def _text(key: str, *, identity: bool = False, cls: str = "C2") -> AttributeSpec:
    return AttributeSpec(key, "text", cls, identity, None, None, max_length=120)


SPECS = {
    s.key: s
    for s in (
        _text("admission_no", identity=True),
        _text("full_name", identity=True),
        _text("father_name", identity=True),
        _text("mother_name", identity=True),
        AttributeSpec("dob", "date", "C2", True, None, None),
        AttributeSpec("admission_date", "date", "C2", True, None, None),
        _text("admission_class"),
        _text("identification_mark_1"),
        _text("identification_mark_2"),
        _text("previous_school"),
        _text("previous_tc_no"),
        AttributeSpec("previous_tc_date", "date", "C2", False, None, None),
        _text("village"),
        AttributeSpec("exam_medium", "enum", "C2", False, None, ("english", "telugu")),
        AttributeSpec("category", "enum", "C3", False, None, ("general", "ews", "obc", "sc", "st")),
        AttributeSpec("community", "enum", "C3", False, None, COMMUNITIES),
        AttributeSpec("blood_group", "enum", "C3", False, None, ("ab_neg", "o_pos")),
        _text("caste", cls="C3"),
    )
}
CLASSES = [ClassInfo(c, c, f"Class {c}", "") for c in ("LKG", "UKG", "VI", "IX", "X")]
SECTIONS = [
    SectionInfo("s-ukg", "UKG", "A", "UKG-A"),
    SectionInfo("s-6", "VI", "A", "VI-A"),
    SectionInfo("s-9a", "IX", "A", "IX-A"),
    SectionInfo("s-9b", "IX", "B", "IX-B"),
]


def _ctx() -> ValidationContext:
    return ValidationContext(
        source="admission_register",
        specs=SPECS,
        classes=ClassResolver(
            CLASSES, CFG.class_aliases, CFG.class_noise_words, CFG.section_noise_words
        ),
        sections=SECTIONS,
        has_current_year=True,
        allowed_sections=None,
        can_create=True,
        existing={},
        config=CFG,
        today=TODAY,
        can_update_sensitive=True,
    )


def _xlsx(*rows: list[Any], merge: tuple[str, ...] = ()) -> Sheet:
    book = Workbook()
    page = book.active
    assert page is not None
    for row in rows:
        page.append(row)
    for area in merge:
        page.merge_cells(area)
    out = io.BytesIO()
    book.save(out)
    return read_sheet(out.getvalue(), "xlsx", CFG.limits, CFG.group_headings)


def _mapped(sheet: Sheet) -> dict[str, str]:
    """What the mapping step proposes, as the service asks for it."""
    found = suggest(
        sheet.headers,
        CFG.synonyms,
        allowed_targets=allowed_targets(SPECS, "admission_register"),
        threshold=CFG.suggest_threshold,
        exact=CFG.exact_headers,
        read_heading=lambda h: heading_target(h, CFG.parents),
    )
    return {str(s.index): s.target for s in found if s.target}


def _check(*rows: list[Any], merge: tuple[str, ...] = ()) -> list[Any]:
    sheet = _xlsx(*rows, merge=merge)
    return validate_sheet(sheet, _mapped(sheet), _ctx()).rows


def _warned(row: Any) -> set[str]:
    return {f"{w['field']}:{w['code']}" for w in row.warnings}


def test_FR_FIT_011_merged_headings_over_two_rows_are_one_heading() -> None:
    sheet = _xlsx(
        ["SYNTHETIC HIGH SCHOOL, GUNTUR"],
        ["Adm. No.", "Name of the Student", "Parents", "", "Father", "", "Date of Birth", "Class"],
        ["", "", "Father", "Mother", "Occupation", "Mobile", "", ""],
        [101, "K RAVI", "K RAO", "K SITA", "Farmer", 9876500001, "14/03/2012", "VI"],
        merge=("A1:H1", "C2:D2", "E2:F2"),
    )
    assert sheet.headers == (
        "Adm. No.",
        "Name of the Student",
        "Father",
        "Mother",
        "Father Occupation",
        "Father Mobile",
        "Date of Birth",
        "Class",
    )
    assert [r.row_no for r in sheet.rows] == [4]
    targets = set(_mapped(sheet).values())
    assert {"admission_no", "full_name", "father_name", "mother_name", "father_phone"} <= targets


def test_FR_FIT_011_a_first_child_is_never_taken_for_a_heading() -> None:
    # An empty heading over a column of remarks, and a child without a number yet.
    sheet = _xlsx(
        ["Adm No", "Name", "", "Class"],
        ["A-1", "K RAVI", "good", "VI"],
        ["", "K SITA", "new", "VI"],
    )
    assert [r.row_no for r in sheet.rows] == [2, 3]
    assert sheet.headers == ("Adm No", "Name", "", "Class")


def test_FR_FIT_011_a_heading_printed_on_every_page_is_no_child() -> None:
    head = ["Adm No", "Name", "Class"]
    rows = _check(
        head, [1, "K RAVI", "VI"], ["ADM NO.", "name", "Class"], [2, "K SITA", "VI"], head
    )
    assert [(r.row_no, r.admission_no) for r in rows] == [(2, "1"), (4, "2")]


def test_FR_FIT_010_class_admitted_is_never_todays_class() -> None:
    head = ["Adm No", "Name", "DOB", "Class Admitted", "Present Class", "Sec"]
    (row,) = _check(head, [7, "K RAVI", "14/03/2012", "UKG", "IX", "B"])
    assert (row.values["admission_class"], row.class_label) == ("UKG", "IX-B")
    (alone,) = _check(head[:4], [7, "K RAVI", "14/03/2012", "UKG"])
    assert alone.section_id is None, "nobody in Class IX is put back into UKG"
    preset = load_presets()["register-excel"]
    allowed = allowed_targets(SPECS, "admission_register")
    matched = {m.header: m.target for m in preset_mapping(head, preset, allowed)}
    assert (matched["Class Admitted"], matched["Present Class"]) == ("admission_class", "class")


def test_FR_FIT_012_the_fathers_name_is_taken_out_of_the_childs() -> None:
    head = ["Adm No", "Name of the Student", "Father Name", "DOB"]
    rows = _check(
        head,
        [1, "K. RAVI S/o K. RAO", "", "14/03/2012"],
        [2, "P SITA (D/o. P Anjaneyulu)", "", "14/03/2012"],
        [3, "M Kiran, son of M. Rao", "M RAO", "14/03/2012"],
        [4, "G Sai", "S/o G. Prasad", "14/03/2012"],
        [5, "SODHAN DOSS", "", "14/03/2012"],
        [6, "B Hari C/o Synthetic Home", "", "14/03/2012"],
    )
    assert [(r.values["full_name"], r.values.get("father_name")) for r in rows] == [
        ("K. RAVI", "K. RAO"),
        ("P SITA", "P Anjaneyulu"),
        ("M Kiran", "M RAO"),
        ("G Sai", "G. Prasad"),
        ("SODHAN DOSS", None),
        ("B Hari C/o Synthetic Home", None),
    ]
    assert ["full_name:father_in_name" in _warned(r) for r in rows] == [True] * 3 + [False] * 3


def test_FR_FIT_012_a_surname_column_goes_before_the_name() -> None:
    head = ["Adm No", "Surname", "Name", "DOB"]
    rows = _check(
        head,
        [1, "KOMMINENI", "VENKATA SAI", "14/03/2012"],
        [2, "K", "K. Ravi", "14/03/2012"],
        [3, "Duvvuri", "Ramana Duvvuri", "14/03/2012"],
        [4, "-", "Lakshmi", "14/03/2012"],
    )
    assert [r.values["full_name"] for r in rows] == [
        "KOMMINENI VENKATA SAI",
        "K. Ravi",
        "Ramana Duvvuri",
        "Lakshmi",
    ]


@pytest.mark.parametrize(
    ("typed", "read", "short"),
    [
        ("14.03.12", dt.date(2012, 3, 14), True),
        ("14-Mar-12", dt.date(2012, 3, 14), True),
        ("14th March 2012", dt.date(2012, 3, 14), False),
        ("14 th Mar. 2012", dt.date(2012, 3, 14), False),
        ("March 14, 2012", dt.date(2012, 3, 14), False),
        ("14-03-2012 00:00:00", dt.date(2012, 3, 14), False),
        ("2012-03-14T00:00:00", dt.date(2012, 3, 14), False),
        ("'14/03/2012", dt.date(2012, 3, 14), False),
        ("14 / 03 / 2012.", dt.date(2012, 3, 14), False),
        ("14\\03\\2012", dt.date(2012, 3, 14), False),
        ("14032012", dt.date(2012, 3, 14), False),
        (14032012, dt.date(2012, 3, 14), False),
    ],
)
def test_FR_FIT_013_dates_as_an_office_types_them(typed: Any, read: dt.date, short: bool) -> None:
    result = parse_date(typed, today=TODAY)
    assert (result.value, result.error, result.short_year) == (read, None, short)


@pytest.mark.parametrize(
    ("typed", "code"),
    [
        ("14.03.89", "year_needs_four_digits"),
        ("31/02/2012", "invalid_date"),
        ("99999999", "invalid_date"),
        ("2012", "invalid_date"),
        ("Fourteenth March", "invalid_date"),
        ("14/03/12 10:30", "invalid_date"),
    ],
)
def test_FR_FIT_013_what_is_no_date_stays_an_error(typed: str, code: str) -> None:
    assert parse_date(typed, today=TODAY).error == code


def test_FR_FIT_013_a_short_year_is_shown_to_the_person_checking() -> None:
    (row,) = _check(["Adm No", "Name", "DOB"], [1, "K RAVI", "14.03.12"])
    assert row.values["dob"] == "2012-03-14"
    assert "dob:short_year" in _warned(row)


def test_FR_FIT_014_a_class_with_one_section_needs_no_section_column() -> None:
    head = ["Adm No", "Name", "DOB", "Class"]
    rows = _check(
        head,
        [1, "K RAVI", "14/03/2012", "6th"],
        [2, "K SITA", "14/03/2012", "IX"],
        [3, "K HARI", "14/03/2022", "PP-2"],
    )
    assert [r.class_label for r in rows] == ["VI-A", None, "UKG-A"]
    assert [e["code"] for e in rows[1].errors] == ["missing"], "IX has A and B: which one?"


def test_FR_FIT_002_community_is_read_beside_the_category_udise_asks_for() -> None:
    head = ["Adm No", "Name", "DOB", "Category", "Blood Group"]
    rows = _check(
        head,
        [1, "K RAVI", "14/03/2012", "BC-B", "AB -ve"],
        [2, "K SITA", "14/03/2012", "General", "O+"],
        [3, "K HARI", "14/03/2012", "SC", ""],
    )
    assert [(r.values["category"], r.values.get("community")) for r in rows] == [
        ("obc", "bc_b"),
        ("general", None),
        ("sc", "sc"),
    ]
    assert [r.values.get("blood_group") for r in rows] == ["ab_neg", "o_pos", None]
    assert "community" in rows[0].parsed(SPECS)["sensitive"], "never in a staged row"


def test_FR_FIT_010_the_usual_register_headings_are_all_recognised() -> None:
    expected = {
        "Adm. No.": "admission_no",
        "Surname": "surname",
        "Name of the Pupil": "full_name",
        "D.O.A": "admission_date",
        "Class to which admitted": "admission_class",
        "Moles": "identification_mark_1",
        "School last attended": "previous_school",
        "T.C. No": "previous_tc_no",
        "Date of T.C.": "previous_tc_date",
        "Native Place": "village",
        "Medium of Instruction": "exam_medium",
        "Community": "community",
    }
    sheet = _xlsx(list(expected), ["1", *["x"] * 11])
    found = _mapped(sheet)
    assert {sheet.headers[int(i)]: t for i, t in found.items()} == expected


# --- wave Q5: what an audit of ugly files found --------------------------------------------------

REGISTER = ["Adm No", "Name of the Student", "Father Name", "DOB"]


def _failed(row: Any) -> set[str]:
    return {f"{e['field']}:{e['code']}" for e in row.errors}


def test_FR_QA5_025_a_dash_or_na_is_never_recorded_as_a_value() -> None:
    head = [*REGISTER, "Mother Name", "TC No", "TC Date", "Category", "Roll No"]
    rows = _check(
        head,
        ["0457", "K. Ravi", "-", "14/03/2012", "NA", "N.A.", "-", "--", "—"],
        ["0458", "Nil", "Nil Kumar", "15/03/2012", "nil", "12", "23/04/2026", "BC-B", "7"],
        ["-", "K. Sai", "K. Rao", "16/03/2012", None, None, None, None, None],
        ["0459", "-", "K. Rao", "-", None, None, None, None, None],
    )
    assert rows[0].values == {"admission_no": "0457", "full_name": "K. Ravi", "dob": "2012-03-14"}
    assert (rows[0].errors, rows[0].roll_no) == ([], None)
    # A child may be called Nil, and a word is only nothing when it is the whole cell.
    assert (rows[1].values["full_name"], rows[1].values["father_name"]) == ("Nil", "Nil Kumar")
    assert "mother_name" not in rows[1].values
    assert rows[1].values["previous_tc_date"] == "2026-04-23"
    assert _failed(rows[2]) == {"admission_no:missing"}
    assert _failed(rows[3]) == {"full_name:missing", "dob:missing"}


@pytest.mark.parametrize(
    ("klass", "section", "label"),
    [
        ("IX-A", None, "IX-A"),
        ("9 (B)", None, "IX-B"),
        ("9th A", None, "IX-A"),
        ("IXth", "B", "IX-B"),
        ("IX Sec A", None, "IX-A"),
        ("9-B", "B", "IX-B"),
        ("VI A", None, "VI-A"),
        ("IX", "Sec A", "IX-A"),
        ("IX", "'B'", "IX-B"),
        ("IX", "b section", "IX-B"),
        ("VI", "-", "VI-A"),
        (9.0, "A", "IX-A"),
    ],
)
def test_FR_QA5_026_class_and_section_as_offices_write_them(
    klass: Any, section: str | None, label: str
) -> None:
    (row,) = _check(
        [*REGISTER, "Class", "Section"], ["1", "Sai", "Rao", "14/03/2012", klass, section]
    )
    assert (row.class_label, row.errors) == (label, [])


def test_FR_QA5_026_what_is_not_certain_is_still_an_error() -> None:
    def problem(klass: str, section: str | None, heading: str = "Class") -> set[str]:
        (row,) = _check(
            [*REGISTER, heading, "Section"], ["1", "Sai", "Rao", "14/03/2012", klass, section]
        )
        return _failed(row)

    assert problem("IX", None) == {"section:missing"}
    assert problem("9-A", "B") == {"class:class_not_found"}  # the two cells disagree
    assert problem("VII", None) == {"class:class_not_found"}  # no Class VI section I
    assert problem("IX", "C") == {"section:section_not_found"}
    (row,) = _check([*REGISTER, "Class & Section"], ["1", "Sai", "Rao", "14/03/2012", "UKG"])
    assert (row.class_label, row.errors) == ("UKG-A", [])


def test_FR_QA5_026_categories_with_any_punctuation() -> None:
    written = ["BC(B)", "B.C.-B", "BC \N{EN DASH} B", "b.c b", "BC:B", "SC.", "S.T"]
    rows = _check(
        [*REGISTER, "Category"],
        *[[str(i), "Sai", "Rao", "14/03/2012", c] for i, c in enumerate(written)],
    )
    assert [r.values.get("community") for r in rows] == ["bc_b"] * 5 + ["sc", "st"]
    assert [r.values.get("category") for r in rows] == ["obc"] * 5 + ["sc", "st"]
    blood = _check(
        [*REGISTER, "Blood Group"],
        *[
            [str(i), "Sai", "Rao", "14/03/2012", b]
            for i, b in enumerate(["O +ve", "AB-", "AB", "AB +"])
        ],
    )
    # A group without its sign is a question, never one of the two.
    assert [r.values.get("blood_group") for r in blood[:3]] == ["o_pos", "ab_neg", None]
    assert _failed(blood[2]) == {"blood_group:not_allowed"}


def test_FR_QA5_027_dates_excel_may_have_turned_round_are_shown_to_the_person() -> None:
    """Excel set to the American order reads a typed 03/04/2012 as 4 March and leaves 14/03/2012
    as text. The wrong birthday went into the register without a word."""
    rows = _check(
        REGISTER,
        ["1", "Sai", "Rao", "14/03/2012"],
        ["2", "Ravi", "Rao", dt.date(2012, 3, 4)],
        ["3", "Teja", "Rao", dt.date(2012, 5, 5)],  # the same either way
    )
    asked = ["dob:date_maybe_swapped" in _warned(r) for r in rows]
    assert asked == [False, True, False]
    assert rows[1].values["dob"] == "2012-03-04"  # shown, never changed by itself
    # A real date with a day above 12 proves that Excel read this school's order.
    fine = _check(
        REGISTER,
        ["1", "Sai", "Rao", "14/03/2012"],
        ["2", "Ravi", "Rao", dt.date(2012, 3, 4)],
        ["3", "Teja", "Rao", dt.date(2012, 3, 24)],
    )
    assert not any("dob:date_maybe_swapped" in _warned(r) for r in fine)


def test_FR_QA5_028_the_line_over_the_table_is_no_heading() -> None:
    sheet = _xlsx(
        ["SYNTHETIC VIDYA NILAYAM, GUNTUR"],
        ["Class: IX", "Section: A", "Year: 2026-27", "Strength", 42],
        REGISTER,
        ["1", "Sai", "Rao", "14/03/2012"],
    )
    assert (sheet.header_row, sheet.headers, len(sheet.rows)) == (3, tuple(REGISTER), 1)


def test_FR_QA5_029_a_number_without_its_zeros_is_no_new_child() -> None:
    sheet = _xlsx(REGISTER, [457, "Sai", "Rao", "14/03/2012"], [458, "Ravi", "Rao", "15/03/2012"])
    ctx = dataclasses.replace(_ctx(), digit_numbers=frozenset({"457"}))
    rows = validate_sheet(sheet, _mapped(sheet), ctx).rows
    assert _failed(rows[0]) == {"admission_no:admission_no_zeros"}
    assert (rows[1].action, rows[1].errors) == ("create", [])


def test_FR_QA5_030_an_import_says_when_it_moves_nobody() -> None:
    sheet = _xlsx(
        [*REGISTER, "Class", "Section", "Roll No"],
        ["1", "Sai", "Rao", "14/03/2012", "IX", "B", 4],
        ["2", "Ravi", "Rao", "15/03/2012", "IX", "A", 4],
        ["3", "Teja", "Rao", "16/03/2012", "IX", "A", 5],
    )
    known = {
        str(i): ExistingStudent(id=f"s{i}", section_id="s-9a", anchor_values={}, roll_no="5")
        for i in (1, 2, 3)
    }
    rows = validate_sheet(sheet, _mapped(sheet), dataclasses.replace(_ctx(), existing=known)).rows
    assert [_warned(r) for r in rows] == [
        {"section:enrolment_unchanged"},
        {"roll_no:roll_no_unchanged"},
        set(),
    ]
