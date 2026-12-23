"""Attendance and marks sheets (FR-ATT-004, FR-MRK-004; invariant 4; SEC-017). Pure: no database.

Synthetic registers only: admission numbers like ``SYN-001``, no names are ever returned.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import uuid
from collections.abc import Sequence
from decimal import Decimal

import pytest

from app.academics import sheets
from app.core.redaction import verhoeff_check_digit
from app.core.spreadsheet import Cell, CellValue, csv_rows

A, B, C = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
ROSTER = sheets.Roster.build([(A, "SYN-001", "1"), (B, "SYN-002", "2"), (C, "syn-003", None)])
FIRST, LAST, TODAY = dt.date(2026, 6, 1), dt.date(2027, 3, 31), dt.date(2026, 9, 29)


def _rows(*rows: Sequence[CellValue]) -> list[tuple[int, list[Cell]]]:
    out: list[tuple[int, list[Cell]]] = []
    for i, row in enumerate(rows, start=1):
        cells = [
            Cell(v, isinstance(v, str) and v.startswith("=")) if v != "" else Cell(None)
            for v in row
        ]
        out.append((i, cells))
    return out


def _attendance(*rows: Sequence[CellValue]) -> sheets.AttendanceSheet:
    return sheets.read_attendance(_rows(*rows), ROSTER, first=FIRST, last=LAST, today=TODAY)


def _aadhaar() -> str:
    base = "23456789012"
    return base + verhoeff_check_digit(base)


def test_FR_ATT_004_reads_dates_codes_and_students_by_admission_number() -> None:
    out = _attendance(
        ["Adm No", "Name", "22/09/2026", dt.date(2026, 9, 23), "2026-09-24"],
        ["SYN-001", "Synthetic One", "P", "a", "LV"],
        ["syn-002", "Synthetic Two", "A", "A", "late"],
        ["SYN-003", "", "", "P", ""],
    )
    assert out.issues == ()
    assert out.dates == (dt.date(2026, 9, 22), dt.date(2026, 9, 23), dt.date(2026, 9, 24))
    assert out.students == 3
    got = {(e.student_id, e.on_date): e.status for e in out.entries}
    assert got[(A, dt.date(2026, 9, 22))] == "present"
    assert got[(A, dt.date(2026, 9, 23))] == "absent"
    assert got[(A, dt.date(2026, 9, 24))] == "leave"
    assert got[(B, dt.date(2026, 9, 24))] == "late"
    assert (C, dt.date(2026, 9, 22)) not in got  # empty cell: not marked
    assert len(out.entries) == 7


def test_FR_ATT_004_roll_numbers_match_too_and_whole_numbers_read_as_text() -> None:
    out = _attendance(["Roll No", "01/09/2026"], [1, "P"], [2.0, "A"])
    assert out.issues == ()
    assert {e.student_id for e in out.entries} == {A, B}


def test_FR_ATT_004_every_problem_is_listed_with_row_and_column() -> None:
    out = _attendance(
        ["Admission number", "22/09/2026", "31/12/2026", "15/05/2026", "not a date"],
        ["SYN-001", "X", "P", "P", "P"],
        ["SYN-999", "P", "", "", ""],
        ["SYN-001", "P", "", "", ""],
        ["SYN-002", '=HYPERLINK("x")', "", "", ""],
    )
    codes = {(i.row, i.column, i.code) for i in out.issues}
    assert (1, 3, "future_date") in codes
    assert (1, 4, "date_out_of_range") in codes
    assert (1, 5, "bad_date") in codes
    assert (2, 2, "bad_code") in codes
    assert (3, 1, "unknown_student") in codes
    assert (4, 1, "duplicate_student") in codes
    assert (5, 2, "formula_not_allowed") in codes
    assert out.issue_count == len(out.issues)


def test_FR_ATT_096_a_roll_number_two_children_had_is_refused_not_guessed() -> None:
    """C had roll 1 until 10 September, then it was given to A; D alone had roll 7."""
    c, d = uuid.uuid4(), uuid.uuid4()
    until = {c: dt.date(2026, 9, 10), d: dt.date(2026, 9, 10)}
    left = sheets.LeftStudents(
        admission={"syn-c": c},
        roll={"1": frozenset({c}), "7": frozenset({d})},
        was_here=lambda s, day: s in until and day <= until[s],
    )
    roster = dataclasses.replace(ROSTER, left=left)

    def read(*rows: Sequence[CellValue]) -> sheets.AttendanceSheet:
        return sheets.read_attendance(_rows(*rows), roster, first=FIRST, last=LAST, today=TODAY)

    out = read(["Roll No", "09/09/2026", "15/09/2026"], ["1", "P", "P"], ["7", "A", ""])
    assert [(i.row, i.column, i.code) for i in out.issues] == [(2, 1, "roll_number_reused")]
    assert [(e.student_id, e.status) for e in out.entries] == [(d, "absent")]
    # Once the first child had left, the number means the student who has it now.
    later = read(["Roll No", "15/09/2026"], ["1", "P"])
    assert later.issues == ()
    assert [e.student_id for e in later.entries] == [A]
    # A came on 12 September: a sheet of earlier days only can mean nobody but the first child.
    earlier = sheets.read_attendance(
        _rows(["Roll No", "09/09/2026"], ["1", "P"]),
        roster,
        first=FIRST,
        last=LAST,
        today=TODAY,
        starts={A: dt.date(2026, 9, 12)},
    )
    assert earlier.issues == ()
    assert [e.student_id for e in earlier.entries] == [c]
    # The admission number always says who it is.
    by_number = read(["Adm No", "09/09/2026", "15/09/2026"], ["SYN-C", "L", ""])
    assert [(e.student_id, e.status) for e in by_number.entries] == [(c, "late")]


def test_FR_ATT_004_student_column_is_required() -> None:
    with pytest.raises(sheets.SheetRefused) as err:
        _attendance(["Name", "22/09/2026"], ["Synthetic", "P"])
    assert err.value.code == "student_column_missing"
    with pytest.raises(sheets.SheetRefused) as err:
        _attendance()
    assert err.value.code == "header_missing"


def test_FR_DDA_563_an_aadhaar_cell_is_skipped_and_the_sheet_is_read() -> None:
    """Owner decision 2026-12-23: not refused as a whole; the cell counts as empty."""
    number = _aadhaar()
    out = _attendance(
        ["Adm No", "22/09/2026", "23/09/2026"], ["SYN-001", number, "P"], ["SYN-002", "A", "P"]
    )
    assert out.issues == ()
    assert [(e.student_id, e.on_date.day, e.status) for e in out.entries] == [
        (A, 23, "present"),
        (B, 22, "absent"),
        (B, 23, "present"),
    ]
    assert [(i.row, i.column, i.code) for i in out.skipped] == [(2, 2, sheets.AADHAAR_CODE)]
    assert number not in repr(out)


@pytest.mark.parametrize("heading", ["Aadhaar No.", "Card number"])
def test_FR_DDA_563_a_column_of_aadhaar_numbers_does_not_stop_the_sheet(heading: str) -> None:
    """A problem in the preview stops saving, so the column's heading must not become one."""
    number = _aadhaar()
    out = _attendance(
        ["Adm No", heading, "22/09/2026"], ["SYN-001", number, "P"], ["SYN-002", int(number), "A"]
    )
    assert out.issues == ()
    assert out.skipped_count == 2
    assert [e.status for e in out.entries] == ["present", "absent"]
    marks = sheets.read_marks(
        _rows(
            ["Adm No", heading, "Maths"],
            ["Max marks", "", 50],
            ["SYN-001", number, 41],
            ["SYN-002", number, "AB"],
        ),
        ROSTER,
    )
    assert marks.issues == ()
    assert marks.subjects == ("Maths",)
    assert len(marks.entries) == 2
    assert number not in repr(marks) + repr(out)


def test_FR_DDA_563_a_row_named_by_an_aadhaar_number_is_a_problem_to_fix() -> None:
    """Nobody can say whose row it is, so it is listed, never guessed or dropped unseen."""
    out = _attendance(["Adm No", "22/09/2026"], [_aadhaar(), "P"], ["SYN-002", "A"])
    assert [(i.row, i.code) for i in out.issues] == [(2, "student_missing")]
    assert [e.student_id for e in out.entries] == [B]


def test_FR_ATT_004_too_many_dates_is_refused() -> None:
    header: list[CellValue] = ["Adm No"]
    header += [(dt.date(2026, 7, 1) + dt.timedelta(days=i)).isoformat() for i in range(32)]
    with pytest.raises(sheets.SheetRefused) as err:
        _attendance(header, ["SYN-001"] + ["P"] * 32)
    assert err.value.code == "too_many_dates"


def test_FR_ATT_004_csv_through_the_shared_reader() -> None:
    data = b"Adm No,22/09/2026\nSYN-001,A\n"
    rows = list(csv_rows(data, sheets.load_config().sheets.limits))
    out = sheets.read_attendance(rows, ROSTER, first=FIRST, last=LAST, today=TODAY)
    assert [(e.student_id, e.status) for e in out.entries] == [(A, "absent")]


# --- marks ----------------------------------------------------------------------------------------


def _marks(*rows: Sequence[CellValue]) -> sheets.MarksSheet:
    return sheets.read_marks(_rows(*rows), ROSTER)


def test_FR_MRK_004_reads_subjects_max_marks_and_absent() -> None:
    out = _marks(
        ["Adm No", "Name", "Telugu", "English", "Maths"],
        ["Max marks", "", 100, 100, "50"],
        ["SYN-001", "Synthetic One", 35, "AB", 49.5],
        ["SYN-002", "Synthetic Two", "", 72, 0],
    )
    assert out.issues == ()
    assert out.subjects == ("Telugu", "English", "Maths")
    got = {(e.student_id, e.subject): e for e in out.entries}
    assert got[(A, "Telugu")].marks == Decimal("35.00")
    assert got[(A, "English")].absent is True
    assert got[(A, "English")].marks is None
    assert got[(A, "Maths")].max_marks == Decimal("50.00")
    assert got[(A, "Maths")].marks == Decimal("49.50")
    assert (B, "Telugu") not in got
    assert got[(B, "Maths")].marks == Decimal("0.00")


def test_FR_MRK_004_problems_are_listed() -> None:
    out = _marks(
        ["Adm No", "Telugu", "Maths", "Maths"],
        ["Max marks", 100, 0, 50],
        ["SYN-001", 101, 10, "ten"],
    )
    codes = {(i.row, i.column, i.code) for i in out.issues}
    assert (1, 4, "duplicate_subject") in codes
    assert (2, 3, "bad_max_marks") in codes
    assert (3, 2, "marks_over_max") in codes


def test_FR_MRK_004_the_max_marks_row_is_required() -> None:
    with pytest.raises(sheets.SheetRefused) as err:
        _marks(["Adm No", "Telugu"], ["SYN-001", 30])
    assert err.value.code == "max_row_missing"


def test_FR_MRK_004_bad_marks_text() -> None:
    out = _marks(["Roll no", "Science"], ["Max", 40], [1, "forty"])
    assert [(i.row, i.column, i.code) for i in out.issues] == [(3, 2, "bad_marks")]


def test_FR_MRK_004_enormous_numbers_are_problems_not_errors() -> None:
    # Decimal.quantize raises InvalidOperation beyond 28 digits: a cell must be listed as a
    # problem, never fail the whole preview (500).
    out = _marks(
        ["Adm No", "Telugu", "Maths"],
        ["Max marks", "1e30", 100],
        ["SYN-001", 30, "1e40"],
        ["SYN-002", 30, 1e300],
    )
    codes = {(i.row, i.column, i.code) for i in out.issues}
    assert (2, 2, "bad_max_marks") in codes
    assert (3, 3, "bad_marks") in codes
    assert (4, 3, "bad_marks") in codes
    assert [(e.student_id, e.subject) for e in out.entries] == []


def test_normalised_headers_ignore_case_spaces_and_punctuation() -> None:
    assert sheets.normalise_header(" Adm. No ") == sheets.normalise_header("admno")
    assert sheets.normalise_header("ప్రవేశ సంఖ్య") == sheets.normalise_header("ప్రవేశసంఖ్య")
    assert sheets.normalise_key(" syn-001 ") == sheets.normalise_key("SYN-001")


def test_FR_ATT_013_a_date_before_an_explicit_start_is_a_row_issue() -> None:
    out = sheets.read_attendance(
        _rows(
            ["Adm No", "22/09/2026", "23/09/2026"],
            ["SYN-001", "P", "P"],
            ["SYN-002", "A", "A"],
        ),
        ROSTER,
        first=FIRST,
        last=LAST,
        today=TODAY,
        starts={A: dt.date(2026, 9, 23)},
    )
    assert [(i.row, i.column, i.code) for i in out.issues] == [(2, 2, "before_enrolment")]
    got = {(e.student_id, e.on_date) for e in out.entries}
    assert got == {
        (A, dt.date(2026, 9, 23)),
        (B, dt.date(2026, 9, 22)),
        (B, dt.date(2026, 9, 23)),
    }


# Two children of one section may carry one roll number (nothing forbids it): a typing slip, or a
# new child given a number that is in use.
TWINS = sheets.Roster.build([(A, "SYN-001", "7"), (B, "SYN-002", "7"), (C, "SYN-003", "8")])


def test_FR_DDA_337_a_roll_number_two_children_share_is_refused_in_an_attendance_sheet() -> None:
    out = sheets.read_attendance(
        _rows(["Roll No", "22/09/2026"], ["7", "A"], ["8", "P"]),
        TWINS,
        first=FIRST,
        last=LAST,
        today=TODAY,
    )
    assert [(i.row, i.column, i.code) for i in out.issues] == [(2, 1, "roll_number_shared")]
    assert [(e.student_id, e.status) for e in out.entries] == [(C, "present")]
    # The admission number still says who it is.
    by_number = sheets.read_attendance(
        _rows(["Adm No", "22/09/2026"], ["SYN-001", "A"], ["SYN-002", "P"]),
        TWINS,
        first=FIRST,
        last=LAST,
        today=TODAY,
    )
    assert by_number.issues == ()
    assert [(e.student_id, e.status) for e in by_number.entries] == [(A, "absent"), (B, "present")]


def test_FR_DDA_337_a_roll_number_two_children_share_is_refused_in_a_marks_sheet() -> None:
    out = sheets.read_marks(
        _rows(["Roll No", "Maths"], ["Max marks", 100], ["7", 72], ["8", 90]), TWINS
    )
    assert [(i.row, i.column, i.code) for i in out.issues] == [(3, 1, "roll_number_shared")]
    assert [(e.student_id, e.marks) for e in out.entries] == [(C, Decimal("90.00"))]


def test_FR_DDA_337_a_shared_number_given_after_the_sheets_days_means_the_one_who_was_there() -> (
    None
):
    """B joined on 25 September with A's number: a sheet of earlier days can only mean A."""
    out = sheets.read_attendance(
        _rows(["Roll No", "22/09/2026"], ["7", "A"]),
        TWINS,
        first=FIRST,
        last=LAST,
        today=TODAY,
        starts={B: dt.date(2026, 9, 25)},
    )
    assert out.issues == ()
    assert [(e.student_id, e.status) for e in out.entries] == [(A, "absent")]
