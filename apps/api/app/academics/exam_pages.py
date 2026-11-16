"""A4 print views of internal exams (ADR-0074; FR-EXM-025..FR-EXM-040). Pure: no database.

- :func:`render_hall_tickets`: one page per student of a section: the school, the exam, the
  student's name, class and section, roll and admission numbers, the papers of the student's
  class (date, session, time, subject) with the room and seat of each session whose seating
  plan is locked, and signature lines. No photo (SchoolOS keeps no student photo), never an
  Aadhaar digit (invariant 4) and nothing about fees (owner decision D16: a hall ticket is never
  withheld for fees).
- :func:`render_door_lists`: one page per room of a locked seating plan: the invigilators, the
  seat map (front of the room at the top) and the list of students by seat.
- :func:`render_duty_chart`: the exam's invigilation duties, one row per session and room.

Every value goes through :func:`html.escape` and the Aadhaar mask (defence in depth). No
scripts, links, images or external fonts; the one style block is allowed by hash
(:data:`STYLE_CSP`). English only (ADR-0036).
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
section.page { page-break-after: always; break-after: page; }
section.page:last-child { page-break-after: auto; break-after: auto; }
h1 { font-size: 13pt; margin: 0 0 1mm; }
h2 { font-size: 11pt; margin: 4mm 0 1mm; page-break-after: avoid; }
.school { font-weight: 700; font-size: 12pt; margin: 0; }
.meta { margin: 0 0 2mm; color: #333; }
.ticket { border: 1.5px solid #222; padding: 5mm 6mm; }
dl.who { display: grid; grid-template-columns: 34mm 1fr; gap: 1mm 3mm; margin: 3mm 0; }
dl.who dt { font-weight: 600; }
dl.who dd { margin: 0; }
table { width: 100%; border-collapse: collapse; margin: 1mm 0 3mm; }
thead { display: table-header-group; }
tr { page-break-inside: avoid; }
th, td { border: 1px solid #555; padding: 1.2mm 1.6mm; text-align: left; vertical-align: top;
  overflow-wrap: anywhere; }
th { background: #f1f1f1; font-weight: 600; }
table.map td { text-align: center; font-size: 8pt; height: 11mm; width: auto; }
table.map td.empty { color: #888; }
table.map td.gap { border: 0; width: 2mm; padding: 0; }
.front { text-align: center; font-weight: 600; margin: 2mm 0 1mm; }
.none { font-style: italic; }
.note { margin: 3mm 0; }
.signs { display: flex; gap: 8mm; margin-top: 14mm; }
.signs div { flex: 1; border-top: 1px solid #555; padding-top: 1mm; font-size: 8.5pt; }
footer { margin-top: 5mm; font-size: 8pt; color: #444; }
@media screen { body { background: #eee; } main { background: #fff; padding: 10mm; }
  section.page { margin-bottom: 8mm; } }
"""


def _style_hash(style: str) -> str:
    digest = hashlib.sha256(style.encode("utf-8")).digest()
    return "'sha256-" + base64.b64encode(digest).decode("ascii") + "'"


# Content-Security-Policy of the print views: nothing but the one hashed style block.
STYLE_CSP: Final = (
    "default-src 'none'; style-src " + _style_hash(STYLE) + "; img-src 'none'; "
    "font-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)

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


def _row(values: Sequence[object], tag: str = "td") -> str:
    return "<tr>" + "".join(f"<{tag}>{_e(v)}</{tag}>" for v in values) + "</tr>"


def _table(head: Sequence[str], rows: Sequence[Sequence[object]]) -> str:
    body = "\n".join(_row(r) for r in rows)
    return f"<table><thead>{_row(head, 'th')}</thead><tbody>{body}</tbody></table>"


# --- hall tickets ---------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class TicketPaper:
    date: str
    session: str
    time: str
    subject: str
    room: str
    seat: str


@dataclass(frozen=True, slots=True)
class HallTicket:
    student_name: str
    class_section: str
    roll_no: str
    admission_no: str
    papers: Sequence[TicketPaper]


@dataclass(frozen=True, slots=True)
class HallTicketsData:
    school_name: str
    exam_name: str
    section_label: str
    note: str
    tickets: Sequence[HallTicket]
    printed_on: str


_TICKET_HEAD: Final = ("Date", "Session", "Time", "Subject", "Room", "Seat")


def _ticket(data: HallTicketsData, t: HallTicket) -> str:
    papers = (
        _table(
            _TICKET_HEAD,
            [(p.date, p.session, p.time, p.subject, p.room, p.seat) for p in t.papers],
        )
        if t.papers
        else '<p class="none">No paper of this exam is scheduled for the class yet.</p>'
    )
    return (
        '<section class="page"><div class="ticket">'
        f'<p class="school">{_e(data.school_name)}</p>'
        f"<h1>Hall ticket: {_e(data.exam_name)}</h1>"
        '<dl class="who">'
        f"<dt>Student</dt><dd>{_e(t.student_name)}</dd>"
        f"<dt>Class and section</dt><dd>{_e(t.class_section)}</dd>"
        f"<dt>Roll number</dt><dd>{_e(t.roll_no)}</dd>"
        f"<dt>Admission number</dt><dd>{_e(t.admission_no)}</dd>"
        "</dl>"
        "<h2>Papers</h2>" + papers + f'<p class="note">{_e(data.note)}</p>'
        '<div class="signs"><div>Student</div><div>Class teacher</div><div>Principal</div></div>'
        "</div>"
        f"<footer>Printed {_e(data.printed_on)} from SchoolOS. A room and seat show "
        "“to be announced” until the session's seating plan is final.</footer>"
        "</section>"
    )


def render_hall_tickets(data: HallTicketsData) -> str:
    title = f"Hall tickets {data.exam_name} {data.section_label}"
    if data.tickets:
        body = "\n".join(_ticket(data, t) for t in data.tickets)
    else:
        body = (
            f'<p class="school">{_e(data.school_name)}</p>'
            f"<h1>Hall tickets: {_e(data.exam_name)}, {_e(data.section_label)}</h1>"
            '<p class="none">No student is enrolled in this section.</p>'
        )
    return _DOC.substitute(title=_e(title), style=STYLE, body=body)


# --- door lists -----------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class DoorSeat:
    bench_row: int
    bench_column: int
    bench_seat: int
    label: str
    student_name: str
    class_section: str
    roll_no: str


@dataclass(frozen=True, slots=True)
class DoorRoom:
    name: str
    bench_rows: int
    bench_columns: int
    seats_per_bench: int
    invigilators: Sequence[str]
    seats: Sequence[DoorSeat]


@dataclass(frozen=True, slots=True)
class DoorListsData:
    school_name: str
    exam_name: str
    session_label: str
    papers: Sequence[str]
    rooms: Sequence[DoorRoom]
    printed_on: str


def _seat_map(room: DoorRoom) -> str:
    at = {(s.bench_row, s.bench_column, s.bench_seat): s for s in room.seats}
    rows: list[str] = []
    for r in range(1, room.bench_rows + 1):
        cells: list[str] = []
        for c in range(1, room.bench_columns + 1):
            if c > 1:
                cells.append('<td class="gap"></td>')
            for k in range(1, room.seats_per_bench + 1):
                s = at.get((r, c, k))
                if s is None:
                    cells.append('<td class="empty">-</td>')
                else:
                    cells.append(f"<td>{_e(s.class_section)}<br>{_e(s.roll_no)}</td>")
        rows.append("<tr>" + "".join(cells) + "</tr>")
    return (
        '<p class="front">Front of the room (board)</p>'
        '<table class="map"><tbody>' + "\n".join(rows) + "</tbody></table>"
    )


def _door(data: DoorListsData, room: DoorRoom) -> str:
    people = ", ".join(room.invigilators) if room.invigilators else "Not assigned yet"
    listing = (
        _table(
            ("Seat", "Student", "Class and section", "Roll"),
            [(s.label, s.student_name, s.class_section, s.roll_no) for s in room.seats],
        )
        if room.seats
        else '<p class="none">No student sits in this room in this session.</p>'
    )
    return (
        '<section class="page">'
        f'<p class="school">{_e(data.school_name)}</p>'
        f"<h1>{_e(room.name)}: {_e(data.exam_name)}</h1>"
        f'<p class="meta">{_e(data.session_label)}. Papers: {_e("; ".join(data.papers) or "-")}. '
        f"{len(room.seats)} students.</p>"
        f'<p class="meta">Invigilators: {_e(people)}</p>'
        + _seat_map(room)
        + "<h2>Students by seat</h2>"
        + listing
        + '<div class="signs"><div>Invigilator</div><div>Exam coordinator</div></div>'
        f"<footer>Printed {_e(data.printed_on)} from SchoolOS. Seats read row (from the "
        "front), bench (from the left) and seat on the bench (A, B, C).</footer>"
        "</section>"
    )


def render_door_lists(data: DoorListsData) -> str:
    title = f"Door lists {data.exam_name} {data.session_label}"
    body = "\n".join(_door(data, r) for r in data.rooms)
    return _DOC.substitute(title=_e(title), style=STYLE, body=body)


# --- duty chart -----------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class DutyRow:
    session_label: str
    room: str
    students: str
    invigilators: str
    status: str


@dataclass(frozen=True, slots=True)
class DutyChartData:
    school_name: str
    exam_name: str
    rows: Sequence[DutyRow]
    printed_on: str


def render_duty_chart(data: DutyChartData) -> str:
    title = f"Invigilation duty chart {data.exam_name}"
    table = (
        _table(
            ("Session", "Room", "Students", "Invigilators", "Plan"),
            [(r.session_label, r.room, r.students, r.invigilators, r.status) for r in data.rows],
        )
        if data.rows
        else '<p class="none">No seating plan is made for this exam yet.</p>'
    )
    body = (
        '<section class="page">'
        f'<p class="school">{_e(data.school_name)}</p>'
        f"<h1>Invigilation duty chart: {_e(data.exam_name)}</h1>"
        + table
        + '<div class="signs"><div>Exam coordinator</div><div>Principal</div></div>'
        f"<footer>Printed {_e(data.printed_on)} from SchoolOS.</footer>"
        "</section>"
    )
    return _DOC.substitute(title=_e(title), style=STYLE, body=body)


__all__ = [
    "STYLE_CSP",
    "DoorListsData",
    "DoorRoom",
    "DoorSeat",
    "DutyChartData",
    "DutyRow",
    "HallTicket",
    "HallTicketsData",
    "TicketPaper",
    "render_door_lists",
    "render_duty_chart",
    "render_hall_tickets",
]
