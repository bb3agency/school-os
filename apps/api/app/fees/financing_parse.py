"""Parse a financing partner's settlement report (FR-FEE-167; ADR-0063). Pure: no database, no
logging.

The header row is found by the configured column headings (``financing.yaml``); each data row
gives one settlement: date, the partner's settlement reference, the student's admission number
or the partner's own id for the student, the amount paid to the school and the partner's fee or
subvention kept back. A cell with a full Aadhaar number is skipped as if it were empty and counted
(FR-DDA-565); in the reference column only a number written in groups is one, because a 12-digit
bank reference can look the same (ADR-0042 P9). A file with a formula cell is refused; a file with
unreadable rows is refused with the row numbers, so nothing is half-imported.
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Final

from app.core.redaction import contains_full_aadhaar, contains_grouped_aadhaar
from app.core.spreadsheet import Cell, display_text
from app.fees.financing_config import COLUMN_KEYS, REQUIRED_COLUMNS, SettlementFileSpec

_REF: Final = re.compile(r"^[A-Za-z0-9][A-Za-z0-9/_.-]{0,39}$")
_MONEY_NOISE: Final = re.compile(r"(?i)(?:₹|rs\.?|inr|,|\s)")
_CENT: Final = Decimal("0.01")
_MAX_AMOUNT: Final = Decimal("99999999.99")
_ADMISSION_MAX: Final = 32


@dataclass(frozen=True, slots=True)
class ParsedSettlement:
    line_no: int
    settlement_date: dt.date
    reference: str
    admission_no: str | None
    partner_student_ref: str | None
    amount: Decimal
    deduction: Decimal
    skipped_cells: int = 0


@dataclass(frozen=True, slots=True)
class Issue:
    row: int
    column: str
    code: str


class SettlementRefused(Exception):
    def __init__(self, code: str, issues: Iterable[Issue] = ()) -> None:
        super().__init__(code)
        self.code = code
        self.issues = list(issues)


def _norm(text: str) -> str:
    return " ".join(text.strip().lower().split())


def _header(cells: list[Cell], spec: SettlementFileSpec) -> dict[str, int] | None:
    names = [_norm(display_text(c.value) or "") for c in cells]
    found: dict[str, int] = {}
    for key in COLUMN_KEYS:
        for heading in spec.columns[key]:
            want = _norm(heading)
            if want in names:
                index = names.index(want)
                if index not in found.values():
                    found[key] = index
                    break
    if all(k in found for k in REQUIRED_COLUMNS):
        return found
    return None


def _date(cell: Cell, spec: SettlementFileSpec) -> dt.date | None:
    value = cell.value
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    text = (display_text(value) or "").strip()
    for fmt in spec.date_formats:
        try:
            return dt.datetime.strptime(text, fmt).date()  # noqa: DTZ007 - a calendar date
        except ValueError:
            continue
    return None


def _money(cell: Cell | None) -> Decimal | None:
    if cell is None or cell.empty:
        return Decimal("0.00")
    value = cell.value
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        text = repr(value) if isinstance(value, float) else str(value)
    else:
        text = _MONEY_NOISE.sub("", display_text(value) or "")
    try:
        amount = Decimal(text)
    except InvalidOperation:
        return None
    if not amount.is_finite() or amount != amount.quantize(_CENT, rounding=ROUND_HALF_UP):
        return None
    if abs(amount) > _MAX_AMOUNT:
        return None
    return amount.quantize(_CENT)


def _text(cell: Cell | None) -> str | None:
    if cell is None or cell.empty:
        return None
    text = (display_text(cell.value) or "").strip()
    return text or None


@dataclass(frozen=True, slots=True)
class _Window:
    earliest: dt.date
    latest: dt.date


def _cell(cells: list[Cell], columns: dict[str, int], key: str) -> Cell | None:
    index = columns.get(key)
    return cells[index] if index is not None and index < len(cells) else None


_READ_AS_TEXT: Final = ("reference", "admission_no", "partner_student_ref")


def _without_aadhaar(cells: list[Cell], columns: dict[str, int]) -> tuple[list[Cell], int]:
    """The row with the text cells that hold a full Aadhaar number emptied, and how many. Dates
    and amounts need no check: such a number is neither. No other column is read."""
    kept, skipped = list(cells), 0
    for key in _READ_AS_TEXT:
        text = _text(_cell(cells, columns, key))
        found = contains_grouped_aadhaar if key == "reference" else contains_full_aadhaar
        if text and found(text):
            kept[columns[key]] = Cell(None)
            skipped += 1
    return kept, skipped


def _when(
    row_no: int, cell: Cell | None, spec: SettlementFileSpec, window: _Window, issues: list[Issue]
) -> dt.date | None:
    day = _date(cell, spec) if cell is not None else None
    if day is None:
        issues.append(Issue(row_no, "settlement_date", "invalid_date"))
    elif not window.earliest <= day <= window.latest:
        issues.append(Issue(row_no, "settlement_date", "date_out_of_range"))
        return None
    return day


def _who(
    row_no: int, cells: list[Cell], columns: dict[str, int], issues: list[Issue]
) -> tuple[str | None, str | None]:
    admission = _text(_cell(cells, columns, "admission_no"))
    if admission is not None and len(admission) > _ADMISSION_MAX:
        issues.append(Issue(row_no, "admission_no", "too_long"))
    student_ref = _text(_cell(cells, columns, "partner_student_ref"))
    if student_ref is not None and not _REF.match(student_ref):
        issues.append(Issue(row_no, "partner_student_ref", "invalid_reference"))
    if admission is None and student_ref is None:
        issues.append(Issue(row_no, "admission_no", "no_student_reference"))
    return admission, student_ref.upper() if student_ref else None


def _row(
    row_no: int,
    cells: list[Cell],
    columns: dict[str, int],
    spec: SettlementFileSpec,
    *,
    window: _Window,
    seen: set[str],
) -> tuple[ParsedSettlement | None, list[Issue]]:
    issues: list[Issue] = []
    cells, skipped = _without_aadhaar(cells, columns)
    day = _when(row_no, _cell(cells, columns, "settlement_date"), spec, window, issues)
    reference = _text(_cell(cells, columns, "reference"))
    if reference is None or not _REF.match(reference):
        issues.append(Issue(row_no, "reference", "invalid_reference"))
        reference = None
    elif reference.upper() in seen:
        issues.append(Issue(row_no, "reference", "duplicate_reference"))
    admission, student_ref = _who(row_no, cells, columns, issues)
    amount = _money(_cell(cells, columns, "amount"))
    if amount is None or amount <= 0:
        issues.append(Issue(row_no, "amount", "invalid_amount"))
    deduction = _money(_cell(cells, columns, "deduction"))
    if deduction is None or deduction < 0:
        issues.append(Issue(row_no, "deduction", "invalid_amount"))
    if issues or day is None or reference is None or amount is None or deduction is None:
        return None, issues
    seen.add(reference.upper())
    parsed = ParsedSettlement(
        line_no=row_no,
        settlement_date=day,
        reference=reference.upper(),
        admission_no=admission,
        partner_student_ref=student_ref,
        amount=amount,
        deduction=deduction,
        skipped_cells=skipped,
    )
    return parsed, []


def parse_settlements(
    rows: Iterable[tuple[int, list[Cell]]], spec: SettlementFileSpec, *, today: dt.date
) -> list[ParsedSettlement]:
    """The settlements of the file, in row order. Raises :class:`SettlementRefused` with code
    ``formula_cell``, ``no_header``, ``no_lines``, ``too_many_lines`` or
    ``rows_unreadable`` (with the issues)."""
    columns: dict[str, int] | None = None
    out: list[ParsedSettlement] = []
    issues: list[Issue] = []
    seen: set[str] = set()
    window = _Window(
        today - dt.timedelta(days=spec.max_days_back),
        today + dt.timedelta(days=spec.max_days_ahead),
    )
    data_rows = 0
    for row_no, cells in rows:
        if any(c.formula for c in cells):
            raise SettlementRefused("formula_cell")
        if columns is None:
            if row_no > spec.header_search_rows:
                raise SettlementRefused("no_header")
            columns = _header(cells, spec)
            continue
        if all(c.empty for c in cells):
            continue
        data_rows += 1
        if data_rows > spec.max_lines:
            raise SettlementRefused("too_many_lines")
        parsed, row_issues = _row(row_no, cells, columns, spec, window=window, seen=seen)
        issues.extend(row_issues)
        if parsed is not None:
            out.append(parsed)
    if columns is None:
        raise SettlementRefused("no_header")
    if issues:
        raise SettlementRefused("rows_unreadable", issues[:50])
    if not out:
        raise SettlementRefused("no_lines")
    return out


__all__ = ["Issue", "ParsedSettlement", "SettlementRefused", "parse_settlements"]
