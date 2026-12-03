"""A4 print pages of the compliance area: the drills and checks register and the year's dates
(FR-FIT-105, FR-FIT-106). Pure: no database.

Same rules as the inspection pack index (:mod:`app.compliance.packs_page`): self-contained HTML,
every value escaped and Aadhaar-masked, no scripts, links or images, one style block allowed by
hash. The browser's print dialog is the print path (CLAUDE.md §10). English only (ADR-0036).
"""

from __future__ import annotations

import datetime as dt
import html
from collections.abc import Sequence
from dataclasses import dataclass
from string import Template
from typing import Final

from app.compliance.dates_schemas import ComplianceDateOut
from app.compliance.packs_page import STYLE, STYLE_CSP, ist
from app.compliance.safety_schemas import ComplianceCheckOut
from app.core.redaction import mask_aadhaar

DASH: Final = "-"
# The log keeps every entry; a print page holds the latest ones (a school logs some 60 a year).
ROW_LIMIT: Final = 1000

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
<div class="head">
<p class="school">${school_name}</p>
${address}
</div>
<h1>${title}</h1>
<p>${intro}</p>
${body}
<footer>Printed from SchoolOS on ${printed_at}. ${foot}</footer>
</main>
</body>
</html>
"""
)


def _e(value: str) -> str:
    return html.escape(mask_aadhaar(value), quote=True)


def _day(value: dt.date | None) -> str:
    return value.strftime("%d %b %Y") if value is not None else DASH


_SIGN: Final = '<div class="signatures"><div>Prepared by (office)</div><div>Principal</div></div>'


def _rows(rows: Sequence[Sequence[str]], *, keep: int, long: int) -> str:
    """``keep``: the column that stays on one line (a date); ``long``: the one with typed
    words."""
    classes = {keep: ' class="keep"', long: ' class="long"'}
    return "".join(
        "<tr>" + "".join(f"<td{classes.get(i, '')}>{_e(c)}</td>" for i, c in enumerate(r)) + "</tr>"
        for r in rows
    )


def _table(heads: Sequence[str], body: str) -> str:
    head = "".join(f"<th>{_e(h)}</th>" for h in heads)
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def _render(
    *,
    title: str,
    school_name: str,
    school_address: str,
    intro: str,
    body: str,
    printed_at: dt.datetime,
    foot: str,
) -> str:
    return _PAGE.substitute(
        style=STYLE,
        title=_e(title),
        school_name=_e(school_name),
        address=f"<p>{_e(school_address)}</p>" if school_address else "",
        intro=_e(intro),
        body=body,
        printed_at=_e(ist(printed_at)),
        foot=_e(foot),
    )


# --- drills and checks register (FR-FIT-106) -----------------------------------------------------


@dataclass(frozen=True, slots=True)
class RegisterData:
    school_name: str
    school_address: str
    since: dt.date | None
    until: dt.date | None
    entries: Sequence[ComplianceCheckOut]
    printed_at: dt.datetime


def _drill(entry: ComplianceCheckOut) -> str:
    parts = []
    if entry.participants_count is not None:
        parts.append(f"{entry.participants_count} people")
    if entry.duration_minutes is not None:
        parts.append(f"{entry.duration_minutes} min")
    return ", ".join(parts) or DASH


def render_register(data: RegisterData) -> str:
    """One row per logged drill, check or return, oldest first (a register is read forwards)."""
    rows = [
        (
            str(n),
            _day(e.done_on),
            e.kind_label,
            _drill(e),
            (e.led_by.display_name or DASH) if e.led_by else DASH,
            "In order" if e.result == "ok" else "Action needed",
            " ".join(p for p in (e.observations, "Report on file." if e.document else None) if p)
            or DASH,
        )
        for n, e in enumerate(data.entries, start=1)
    ]
    heads = ("S. no.", "Date", "Drill or check", "Took part, time", "Led by", "Result", "Remarks")
    if rows:
        body = _table(heads, _rows(rows, keep=1, long=6)) + _SIGN
    else:
        body = "<p>Nothing was logged in this period.</p>"
    if data.since and data.until:
        intro = f"From {_day(data.since)} to {_day(data.until)}."
    else:
        intro = "Every entry logged so far."
    return _render(
        title="Register of safety drills and checks",
        school_name=data.school_name,
        school_address=data.school_address,
        intro=intro,
        body=body,
        printed_at=data.printed_at,
        foot="Entries removed as mistakes are left out.",
    )


# --- the year's dates (FR-FIT-105) ---------------------------------------------------------------

SOURCE_LABELS: Final = {
    "certificate": "Certificate ends",
    "certificate_apply": "Apply for renewal",
    "check": "Check or return due",
    "policy": "Policy review",
    "committee_term": "Committee term ends",
    "committee_meeting": "Committee meeting due",
    "portal": "Portal window closes",
}


@dataclass(frozen=True, slots=True)
class DatesData:
    school_name: str
    school_address: str
    until: dt.date
    items: Sequence[ComplianceDateOut]
    printed_at: dt.datetime


def render_dates(data: DatesData) -> str:
    """The dates month by month with an empty Done column, for the office wall."""
    groups: list[tuple[str, list[ComplianceDateOut]]] = []
    for item in data.items:
        name = "Overdue" if item.state == "overdue" else item.due_on.strftime("%B %Y")
        if not groups or groups[-1][0] != name:
            groups.append((name, []))
        groups[-1][1].append(item)
    heads = ("Date", "What", "What happens", "Who", "Done on")
    body = "".join(
        f'<tr class="month"><th colspan="{len(heads)}">{_e(name)}</th></tr>'
        + _rows(
            [
                (
                    _day(i.due_on),
                    i.title if i.detail is None else f"{i.title}\n{i.detail}",
                    SOURCE_LABELS.get(i.source, i.source),
                    i.owner_name or "",
                    "",
                )
                for i in items
            ],
            keep=0,
            long=1,
        )
        for name, items in groups
    )
    return _render(
        title="Dates to keep",
        school_name=data.school_name,
        school_address=data.school_address,
        intro=f"What SchoolOS knows is due up to {_day(data.until)}.",
        body=_table(heads, body) if body else "<p>No dates are known yet.</p>",
        printed_at=data.printed_at,
        foot="From the dates your school recorded. A reminder, not legal advice: other duties may "
        "apply.",
    )


__all__ = [
    "ROW_LIMIT",
    "STYLE_CSP",
    "DatesData",
    "RegisterData",
    "render_dates",
    "render_register",
]
