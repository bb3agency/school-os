"""The printed pages of a section's PTM pack (FR-PTM-013..FR-PTM-016). Pure: no database.

Two self-contained A4 HTML pages rendered with :class:`string.Template`: the PTM sheet (student,
guardian, slot, a signature column and an empty teacher's notes column) and the attendance
summary for the meeting's window. Every value goes through :func:`html.escape` and the Aadhaar
mask. No scripts, links, images or external fonts; English only (ADR-0036). The approved report
cards are printed by ``app.academics`` and joined after these pages.
"""

from __future__ import annotations

import datetime as dt
import html
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from string import Template
from typing import Final

from app.core.redaction import mask_aadhaar

DASH: Final = "-"

STYLE: Final = """
@page { size: A4; margin: 12mm 10mm 14mm; }
* { box-sizing: border-box; }
body { margin: 0; color: #111; background: #fff; font-family: "Noto Sans", Arial, sans-serif;
  font-size: 9.5pt; line-height: 1.45; }
main { max-width: 190mm; margin: 0 auto; }
.school { font-size: 13pt; font-weight: 700; margin: 0; }
h1 { font-size: 13pt; margin: 3mm 0 1mm; }
dl.meta { display: grid; grid-template-columns: 34mm 1fr; gap: 0.3mm 4mm; margin: 2mm 0 3mm; }
dl.meta dt { font-weight: 600; } dl.meta dd { margin: 0; }
table { width: 100%; border-collapse: collapse; margin: 1mm 0 3mm; }
thead { display: table-header-group; }
tr { page-break-inside: avoid; }
th, td { border: 1px solid #555; padding: 1.2mm 1.5mm; text-align: left; vertical-align: top;
  overflow-wrap: anywhere; }
th { background: #f1f1f1; font-weight: 600; }
td.num, th.num { text-align: right; white-space: nowrap; }
td.sign { width: 30mm; } td.notes { width: 48mm; height: 12mm; }
.note { font-size: 8.5pt; }
.signatures { display: flex; gap: 10mm; margin-top: 12mm; page-break-inside: avoid; }
.signatures div { flex: 1; border-top: 1px solid #111; padding-top: 1.5mm; font-size: 9pt; }
footer { margin-top: 4mm; font-size: 8pt; color: #444; }
@media screen { body { background: #eee; } main { background: #fff; padding: 10mm; } }
"""

_PAGE: Final = Template(
    """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow">
<title>${title}</title>
<style>${style}</style>
</head>
<body>
<main>
<p class="school">${school_name}</p>
<h1>${title}</h1>
<dl class="meta">
<dt>Class</dt><dd>${section}</dd>
<dt>Meeting</dt><dd>${meeting}</dd>
<dt>Date and time</dt><dd>${when}</dd>
${extra}
</dl>
${body}
<footer>Printed from SchoolOS on ${printed_on}.</footer>
</main>
</body>
</html>
"""
)


@dataclass(frozen=True, slots=True)
class SheetRow:
    roll_no: str | None
    student_name: str | None
    admission_no: str | None
    guardians: str
    slot: dt.time | None


@dataclass(frozen=True, slots=True)
class AttendanceRow:
    roll_no: str | None
    student_name: str | None
    working_days: int | None
    present: int
    late: int
    absent: int
    leave: int
    half_day: int = 0


@dataclass(frozen=True, slots=True)
class PackHeader:
    school_name: str
    section_label: str
    title: str
    held_on: dt.date
    starts_at: dt.time
    ends_at: dt.time
    printed_on: dt.date


def _e(value: str | None) -> str:
    return html.escape(mask_aadhaar(value or DASH), quote=True)


def _date(value: dt.date) -> str:
    return f"{value.day} {value.strftime('%B %Y')}"


def _time(value: dt.time | None) -> str:
    if value is None:
        return DASH
    hour = value.hour % 12 or 12
    return f"{hour}:{value.minute:02d} {'am' if value.hour < 12 else 'pm'}"


def _page(head: PackHeader, title: str, extra: str, body: str) -> str:
    return _PAGE.substitute(
        title=_e(title),
        style=STYLE,
        school_name=_e(head.school_name),
        section=_e(head.section_label),
        meeting=_e(head.title),
        when=_e(f"{_date(head.held_on)}, {_time(head.starts_at)} to {_time(head.ends_at)}"),
        extra=extra,
        body=body,
        printed_on=_e(_date(head.printed_on)),
    )


def sheet_page(head: PackHeader, rows: Sequence[SheetRow], contents: Sequence[str]) -> str:
    """The PTM sheet: one row per student in slot order (FR-PTM-014). ``contents``: what the
    pack holds after this page, in order (a line each)."""
    lines = "".join(
        "<tr>"
        f'<td class="num">{_e(_time(r.slot))}</td>'
        f'<td class="num">{_e(r.roll_no)}</td>'
        f'<td>{_e(r.student_name)}<br><span class="note">{_e(r.admission_no)}</span></td>'
        f"<td>{_e(r.guardians)}</td>"
        '<td class="sign"></td><td class="notes"></td>'
        "</tr>"
        for r in rows
    )
    body = (
        '<table><thead><tr><th class="num">Slot</th><th class="num">Roll no.</th>'
        "<th>Student</th><th>Parent or guardian</th><th>Signature</th>"
        "<th>Teacher's notes</th></tr></thead><tbody>"
        f"{lines}</tbody></table>"
        '<p class="note">Ask the parent or guardian to sign when they meet the class teacher. '
        "Tick who came in SchoolOS after the meeting.</p>"
        '<div class="signatures"><div>Class teacher</div><div>Principal</div></div>'
    )
    extra = (
        f"<dt>Families</dt><dd>{len(rows)}</dd>"
        f"<dt>In this pack</dt><dd>{_e('; '.join(contents) or 'This sheet')}</dd>"
    )
    return _page(head, "Parent-teacher meeting sheet", extra, body)


def _pct(row: AttendanceRow) -> str:
    if not row.working_days:
        return DASH
    # One decimal, half up, as the register and the board's list say it (FR-QA5-060).
    days = Decimal(2 * (row.present + row.late) + row.half_day) / 2
    share = (days * 100 / row.working_days).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    return f"{share}%"


def _days_present(row: AttendanceRow) -> str:
    """Present and late days with the half days as the paper register writes them (12½)."""
    days = row.present + row.late + row.half_day // 2
    if row.half_day % 2 == 0:
        return str(days)
    return f"{days}½" if days else "½"


def attendance_page(
    head: PackHeader, rows: Sequence[AttendanceRow], first: dt.date, last: dt.date
) -> str:
    """Days present (present and late) out of working days per student over the meeting's
    attendance window (FR-PTM-015); while the year has no school calendar, the marked days only
    (working days and the percentage show a dash)."""
    lines = "".join(
        "<tr>"
        f'<td class="num">{_e(r.roll_no)}</td>'
        f"<td>{_e(r.student_name)}</td>"
        f'<td class="num">{_e(str(r.working_days) if r.working_days is not None else None)}</td>'
        f'<td class="num">{_days_present(r)}</td>'
        f'<td class="num">{r.absent}</td>'
        f'<td class="num">{r.leave}</td>'
        f'<td class="num">{_e(_pct(r))}</td>'
        "</tr>"
        for r in rows
    )
    body = (
        '<table><thead><tr><th class="num">Roll no.</th><th>Student</th>'
        '<th class="num">Working days</th><th class="num">Days present</th>'
        '<th class="num">Absent</th><th class="num">Leave</th><th class="num">Present</th>'
        f"</tr></thead><tbody>{lines}</tbody></table>"
        '<p class="note">Days present count present and late days, and a half day as ½. '
        "Working days and the percentage come from this year's school calendar; until the office "
        "sets it up, only the marked days are counted and both show a dash.</p>"
    )
    extra = f"<dt>Attendance from</dt><dd>{_e(_date(first))} to {_e(_date(last))}</dd>"
    return _page(head, "Attendance summary", extra, body)


__all__ = [
    "AttendanceRow",
    "PackHeader",
    "SheetRow",
    "attendance_page",
    "sheet_page",
]
