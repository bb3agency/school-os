"""A4 print views of board attendance eligibility (FT-07; FR-ATT-043, FR-ATT-055). Pure: no
database.

- :func:`render_sheet`: one section's eligibility sheet (every student, or only those below the
  threshold): days counted, attended, %, the best % still possible at the cut-off, the days
  still needed, the status and any condonation request, with signature lines.
- :func:`render_register`: the condonation request register of a year (reason category, the
  principal's recommendation, status and dates; never a note of a medical request, which cannot
  exist).

Both say on the page that the list is information only (owner decision D16) and that the board
rule and dates are unverified (D3). Every value goes through :func:`html.escape` and the Aadhaar
mask (invariant 4, defence in depth). No scripts, links, images or external fonts; the one style
block is allowed by hash (:data:`STYLE_CSP`). English only (ADR-0036).
"""

from __future__ import annotations

import base64
import hashlib
import html
from collections.abc import Sequence
from dataclasses import dataclass
from string import Template
from typing import Final

from app.core.redaction import mask_aadhaar

STYLE: Final = """
@page { size: A4; margin: 12mm 12mm 14mm; }
* { box-sizing: border-box; }
body { margin: 0; color: #111; background: #fff; font-family: "Noto Sans", Arial, sans-serif;
  font-size: 9.5pt; line-height: 1.45; }
main { max-width: 186mm; margin: 0 auto; }
h1 { font-size: 13pt; margin: 0 0 1mm; }
h2 { font-size: 11pt; margin: 5mm 0 1mm; page-break-after: avoid; }
.school { font-weight: 700; margin: 0; }
.meta { margin: 0 0 2mm; color: #333; }
.unverified { border: 1px dashed #555; padding: 1.5mm 3mm; margin: 2mm 0; font-size: 8.5pt; }
.info { font-weight: 700; margin: 2mm 0; }
table { width: 100%; border-collapse: collapse; margin: 1mm 0 3mm; }
thead { display: table-header-group; }
tr { page-break-inside: avoid; }
th, td { border: 1px solid #555; padding: 1.2mm 1.6mm; text-align: left; vertical-align: top;
  overflow-wrap: anywhere; }
th { background: #f1f1f1; font-weight: 600; }
td.num, th.num { text-align: right; white-space: nowrap; }
.status { font-weight: 700; white-space: nowrap; }
.none { font-style: italic; }
.signs { display: flex; gap: 8mm; margin-top: 12mm; }
.signs div { flex: 1; border-top: 1px solid #555; padding-top: 1mm; font-size: 8.5pt; }
footer { margin-top: 5mm; font-size: 8pt; color: #444; }
@media screen { body { background: #eee; } main { background: #fff; padding: 10mm; } }
"""


def _style_hash(style: str) -> str:
    digest = hashlib.sha256(style.encode("utf-8")).digest()
    return "'sha256-" + base64.b64encode(digest).decode("ascii") + "'"


# Content-Security-Policy of the print views: nothing but the one hashed style block.
STYLE_CSP: Final = (
    "default-src 'none'; style-src " + _style_hash(STYLE) + "; img-src 'none'; "
    "font-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)

INFO_LINE: Final = (
    "Information only. This list never stops a student from getting an admit card or sitting "
    "an exam; the school and the board decide."
)
STATUS_TEXT: Final = {
    "eligible": "At or above",
    "watch": "Close to the line",
    "at_risk": "Below now (can still reach)",
    "short": "Cannot reach by the cut-off",
    "no_data": "No days counted",
}
CONDONATION_TEXT: Final = {
    "draft": "Being prepared",
    "sent": "Sent to the board",
    "accepted": "Accepted by the board",
    "rejected": "Rejected by the board",
    "withdrawn": "Withdrawn",
}
RECOMMENDATION_TEXT: Final = {
    "recommended": "Recommended",
    "not_recommended": "Not recommended",
}

_DOC: Final = Template(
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
${body}
</main>
</body>
</html>
"""
)


def _e(value: object) -> str:
    text = "" if value is None else str(value)
    return html.escape(mask_aadhaar(text), quote=True)


def _cells(values: Sequence[str], numeric: frozenset[int], tag: str = "td") -> str:
    return "".join(
        f'<{tag} class="num">{_e(v)}</{tag}>' if i in numeric else f"<{tag}>{_e(v)}</{tag}>"
        for i, v in enumerate(values)
    )


def _unverified(note: str) -> str:
    return f'<p class="unverified">{_e(note)}</p>'


@dataclass(frozen=True, slots=True)
class SheetRow:
    roll: str
    student: str
    admission_no: str
    counted: str
    attended: str
    percent: str
    best: str
    needed: str
    status: str
    condonation: str


@dataclass(frozen=True, slots=True)
class SheetData:
    school_name: str
    board_label: str
    section_label: str
    threshold: int
    window: str
    counted_to: str
    below_only: bool
    calendar_set_up: bool
    unverified_note: str
    rows: Sequence[SheetRow]
    printed_on: str
    rule_version: int


_SHEET_HEAD: Final = (
    "#",
    "Roll",
    "Student",
    "Adm. no.",
    "Days counted",
    "Attended",
    "%",
    "Best at cut-off",
    "Days needed",
    "Status",
    "Condonation",
)
_SHEET_NUMERIC: Final = frozenset({0, 4, 5, 6, 7, 8})


def render_sheet(data: SheetData) -> str:
    title = f"Attendance eligibility {data.section_label}"
    head = _cells(_SHEET_HEAD, _SHEET_NUMERIC, "th")
    if data.rows:
        body_rows = "\n".join(
            "<tr>"
            + _cells(
                (
                    str(i),
                    r.roll,
                    r.student,
                    r.admission_no,
                    r.counted,
                    r.attended,
                    r.percent,
                    r.best,
                    r.needed,
                    STATUS_TEXT.get(r.status, r.status),
                    r.condonation,
                ),
                _SHEET_NUMERIC,
            )
            + "</tr>"
            for i, r in enumerate(data.rows, start=1)
        )
        table = f"<table><thead><tr>{head}</tr></thead><tbody>{body_rows}</tbody></table>"
    else:
        table = (
            '<p class="none">No student of this section is below the threshold.</p>'
            if data.below_only
            else '<p class="none">No student is enrolled in this section.</p>'
        )
    scope = "Students below the threshold" if data.below_only else "Every student"
    calendar = (
        ""
        if data.calendar_set_up
        else "<p>No school calendar is set up for this year: days counted are the days the "
        "register was marked, and the best % at the cut-off cannot be worked out.</p>"
    )
    body = (
        f'<p class="school">{_e(data.school_name)}</p>'
        f"<h1>{_e(data.board_label)} attendance eligibility, {_e(data.section_label)}</h1>"
        f'<p class="meta">{_e(scope)}. Threshold {data.threshold}%. Counting window '
        f"{_e(data.window)}; counted to {_e(data.counted_to)}.</p>"
        f'<p class="info">{_e(INFO_LINE)}</p>'
        + _unverified(data.unverified_note)
        + calendar
        + table
        + '<div class="signs"><div>Class teacher</div><div>Exam coordinator</div>'
        "<div>Principal</div></div>"
        f"<footer>Printed {_e(data.printed_on)} from SchoolOS (rule version "
        f"{data.rule_version}). Present and late count as attended, "
        "a half day as half.</footer>"
    )
    return _DOC.substitute(title=_e(title), style=STYLE, body=body)


@dataclass(frozen=True, slots=True)
class RegisterRow:
    student: str
    admission_no: str
    section: str
    reason: str
    percent: str
    days_requested: str
    document: str
    recommendation: str
    status: str
    sent_on: str
    decided_on: str
    reference: str


@dataclass(frozen=True, slots=True)
class RegisterData:
    school_name: str
    board_label: str
    year_label: str
    unverified_note: str
    rows: Sequence[RegisterRow]
    truncated: bool
    printed_on: str


_REGISTER_HEAD: Final = (
    "#",
    "Student",
    "Adm. no.",
    "Section",
    "Reason",
    "% when recorded",
    "Days asked",
    "Document",
    "Principal",
    "Status",
    "Sent",
    "Decided",
    "Board ref.",
)
_REGISTER_NUMERIC: Final = frozenset({0, 5, 6})


def render_register(data: RegisterData) -> str:
    title = f"Condonation register {data.year_label}"
    head = _cells(_REGISTER_HEAD, _REGISTER_NUMERIC, "th")
    if data.rows:
        rows = "\n".join(
            "<tr>"
            + _cells(
                (
                    str(i),
                    r.student,
                    r.admission_no,
                    r.section,
                    r.reason,
                    r.percent,
                    r.days_requested,
                    r.document,
                    r.recommendation,
                    r.status,
                    r.sent_on,
                    r.decided_on,
                    r.reference,
                ),
                _REGISTER_NUMERIC,
            )
            + "</tr>"
            for i, r in enumerate(data.rows, start=1)
        )
        table = f"<table><thead><tr>{head}</tr></thead><tbody>{rows}</tbody></table>"
    else:
        table = '<p class="none">No condonation request is recorded for this year.</p>'
    more = (
        "<p>The register is cut short here; the screen lists the rest.</p>"
        if data.truncated
        else ""
    )
    body = (
        f'<p class="school">{_e(data.school_name)}</p>'
        f"<h1>{_e(data.board_label)} attendance condonation register, {_e(data.year_label)}</h1>"
        f'<p class="info">{_e(INFO_LINE)}</p>'
        + _unverified(data.unverified_note)
        + table
        + more
        + '<div class="signs"><div>Exam coordinator</div><div>Principal</div></div>'
        f"<footer>Printed {_e(data.printed_on)} from SchoolOS. Statuses are as recorded by the "
        "school's staff; supporting documents are kept with the school's records.</footer>"
    )
    return _DOC.substitute(title=_e(title), style=STYLE, body=body)


__all__ = [
    "CONDONATION_TEXT",
    "INFO_LINE",
    "RECOMMENDATION_TEXT",
    "STATUS_TEXT",
    "STYLE_CSP",
    "RegisterData",
    "RegisterRow",
    "SheetData",
    "SheetRow",
    "render_register",
    "render_sheet",
]
