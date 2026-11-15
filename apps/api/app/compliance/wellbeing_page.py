"""Print views of the student wellbeing guidelines (FR-WEL-018..FR-WEL-020). Pure: no database.

Three self-contained A4 pages rendered with :class:`string.Template`: the checklist for
inspection, the helpline notice for notice boards and the mental health policy template. Every
value goes through :func:`html.escape` and the Aadhaar mask. No scripts, links, images or
external fonts; the checklist and the template use the inspection pack's hashed style block
(:data:`app.compliance.packs_page.STYLE_CSP`), the notice its own (:data:`NOTICE_CSP`). School-
level facts only: services' public numbers, dates, topics and head counts, never a student and
never the names of staff who attended. English only (ADR-0036).
"""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import html
from collections.abc import Sequence
from dataclasses import dataclass, field
from string import Template
from typing import Final
from zoneinfo import ZoneInfo

from app.compliance.packs_page import STYLE, STYLE_CSP
from app.compliance.safety_config import PolicyTemplate
from app.compliance.wellbeing_schemas import WellbeingOverviewOut
from app.core.redaction import mask_aadhaar

IST: Final = ZoneInfo("Asia/Kolkata")
DASH: Final = "-"

STATE_LABELS: Final = {"met": "Met", "due_soon": "Due soon", "not_met": "Not met"}

NOTICE_STYLE: Final = """
@page { size: A4; margin: 16mm 14mm; }
* { box-sizing: border-box; }
body { margin: 0; color: #111; background: #fff; font-family: "Noto Sans", Arial, sans-serif;
  font-size: 14pt; line-height: 1.45; }
main { max-width: 182mm; margin: 0 auto; }
.school { font-size: 13pt; font-weight: 700; margin: 0; }
h1 { font-size: 26pt; margin: 8mm 0 2mm; }
.lead { font-size: 15pt; margin: 0 0 6mm; }
ul { list-style: none; padding: 0; margin: 0; }
li { border: 2px solid #111; border-radius: 3mm; padding: 4mm 5mm; margin: 0 0 4mm;
  page-break-inside: avoid; }
.name { display: block; font-size: 14pt; }
.phone { display: block; font-size: 28pt; font-weight: 700; letter-spacing: 0.5pt; }
.note { font-size: 11pt; margin-top: 6mm; }
footer { margin-top: 6mm; font-size: 9pt; color: #444; }
@media screen { body { background: #eee; } main { background: #fff; padding: 10mm; } }
"""


def _style_hash(style: str) -> str:
    digest = hashlib.sha256(style.encode("utf-8")).digest()
    return "'sha256-" + base64.b64encode(digest).decode("ascii") + "'"


NOTICE_CSP: Final = (
    "default-src 'none'; style-src " + _style_hash(NOTICE_STYLE) + "; img-src 'none'; "
    "font-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)

_HEAD: Final = """<!doctype html>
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
"""

_UNVERIFIED: Final = (
    '<p class="unverified">This checklist follows public summaries of the Supreme Court\'s '
    "guidelines in Sukdeb Saha v. State of Andhra Pradesh (2025 INSC 893, 25 July 2025); the "
    "wording has not been checked against the judgment. It is not legal advice.</p>"
)


def _e(value: str) -> str:
    return html.escape(mask_aadhaar(value), quote=True)


def _day(value: dt.date | None) -> str:
    return value.strftime("%d %b %Y") if value is not None else DASH


def _now() -> str:
    return dt.datetime.now(dt.UTC).astimezone(IST).strftime("%d %b %Y, %H:%M IST")


def _head(title: str, school_name: str, school_address: str, style: str) -> str:
    address = f"<p>{_e(school_address)}</p>" if school_address else ""
    return Template(_HEAD).substitute(
        title=_e(title), style=style, school_name=_e(school_name), address=address
    )


def _table(headers: Sequence[str], rows: Sequence[Sequence[str]], *, state_col: int = -1) -> str:
    if not rows:
        return '<p class="note">None recorded.</p>'
    head = "".join(f"<th>{_e(h)}</th>" for h in headers)
    body = "\n".join(
        "<tr>"
        + "".join(
            f'<td class="state">{_e(c)}</td>' if i == state_col else f"<td>{_e(c)}</td>"
            for i, c in enumerate(r)
        )
        + "</tr>"
        for r in rows
    )
    return f"<table><thead><tr>{head}</tr></thead><tbody>\n{body}\n</tbody></table>"


@dataclass(frozen=True, slots=True)
class ChecklistData:
    school_name: str
    school_address: str
    view: WellbeingOverviewOut


def checklist(data: ChecklistData) -> str:
    """The checklist for inspection (FR-WEL-018)."""
    v = data.view
    c = v.counts
    duties = [
        (
            str(d.guideline),
            d.label,
            STATE_LABELS.get(d.state, d.state),
            d.detail + (f" (until {_day(d.valid_until)})" if d.valid_until else ""),
            d.fix_by,
        )
        for d in v.duties
    ]
    services = [
        (s.kind_label, s.name, s.phone or DASH, _day(s.verified_on), "Yes" if s.display else "No")
        for s in v.services
    ]
    sessions = [
        (
            _day(s.held_on),
            "Staff" if s.audience == "staff" else "Parents",
            s.topic_label,
            s.trainer,
            str(len(s.attendees)) if s.audience == "staff" else str(s.parents_count or 0),
        )
        for s in v.sessions
        if s.status == "recorded"
    ]
    policy = (
        f"{v.profile.policy.title}; next review {_day(v.profile.policy.review_due)}"
        if v.profile.policy
        else "Not chosen"
    )
    summary = f"{c.met} met, {c.due_soon} due soon, {c.not_met} not met of {c.applicable}"
    body = (
        _head("Student wellbeing guidelines", data.school_name, data.school_address, STYLE)
        + "<h1>Student wellbeing guidelines: readiness checklist</h1>\n"
        + '<dl class="meta">'
        + f"<dt>Students</dt><dd>{_e(str(v.student_count))}</dd>"
        + f"<dt>Mental health policy</dt><dd>{_e(policy)}</dd>"
        + f"<dt>Residential</dt><dd>{'Yes' if v.profile.residential else 'No'}</dd>"
        + f"<dt>Summary</dt><dd>{_e(summary)}</dd>"
        + f"<dt>As on</dt><dd>{_e(_day(v.today))}</dd>"
        + "</dl>\n"
        + ("" if v.verified else _UNVERIFIED)
        + "<h2>Duties</h2>\n"
        + _table(
            ("Guideline", "Duty", "State", "Evidence in SchoolOS", "Fixed by"), duties, state_col=2
        )
        + "<h2>Counsellor, referral services and helplines</h2>\n"
        + _table(("Kind", "Name", "Phone", "Number checked", "On notice"), services)
        + "<h2>Training and parent sessions</h2>\n"
        + _table(("Date", "For", "Topic", "Trainer", "Attended"), sessions)
        + '<p class="note">Attendance sheets and reports are kept in Documents. Records about '
        "individual students are never printed here.</p>\n"
        + '<div class="signatures"><div>Prepared by (office)</div><div>Checked by (principal)'
        "</div></div>\n"
        + f"<footer>Printed from SchoolOS on {_e(_now())}.</footer>\n</main>\n</body>\n</html>\n"
    )
    return body


@dataclass(frozen=True, slots=True)
class HelplineData:
    school_name: str
    school_address: str
    lines: list[tuple[str, str]] = field(default_factory=list)


def helplines(data: HelplineData) -> str:
    """The helpline notice for classrooms, common areas and hostels (FR-WEL-019)."""
    items = "\n".join(
        f'<li><span class="name">{_e(name)}</span><span class="phone">{_e(phone)}</span></li>'
        for name, phone in data.lines
    )
    if not items:
        items = '<li><span class="name">No numbers chosen for the notice yet.</span></li>'
    return (
        _head("Need someone to talk to?", data.school_name, data.school_address, NOTICE_STYLE)
        + "<h1>Need someone to talk to?</h1>\n"
        + '<p class="lead">You are not alone. Talk to a teacher you trust, the school counsellor, '
        "or call one of these numbers. Calls are free and confidential.</p>\n"
        + f"<ul>\n{items}\n</ul>\n"
        + '<p class="note">In an emergency, call 112.</p>\n'
        + f"<footer>Printed from SchoolOS on {_e(_now())}.</footer>\n</main>\n</body>\n</html>\n"
    )


@dataclass(frozen=True, slots=True)
class TemplateData:
    school_name: str
    school_address: str
    template: PolicyTemplate
    services: list[tuple[str, str, str | None]] = field(default_factory=list)


def policy_template(data: TemplateData) -> str:
    """The mental health policy template (FR-WEL-005): headings, what to write, blank lines."""
    t = data.template
    sections = "\n".join(
        f'<h2>{n}. {_e(s.heading)}</h2>\n<p class="note">{_e(s.guidance)}</p>\n'
        "<table><tbody><tr><td>&nbsp;</td></tr><tr><td>&nbsp;</td></tr>"
        "<tr><td>&nbsp;</td></tr></tbody></table>"
        for n, s in enumerate(t.sections, start=1)
    )
    services = _table(("Kind", "Name", "Phone"), [(k, n, p or DASH) for k, n, p in data.services])
    unverified = (
        ""
        if t.verified
        else '<p class="unverified">A SchoolOS outline from public summaries of the guidelines it '
        f"cites ({_e(t.source)}). Adapt it to your school and have it checked; it is not legal "
        "advice.</p>"
    )
    return (
        _head(t.title, data.school_name, data.school_address, STYLE)
        + f"<h1>{_e(t.title)}</h1>\n"
        + '<dl class="meta"><dt>Adopted on</dt><dd>&nbsp;</dd><dt>Next review</dt>'
        + f"<dd>Within {_e(str(t.review_months))} months</dd><dt>Applies to</dt>"
        + "<dd>Every student and every member of staff</dd></dl>\n"
        + unverified
        + sections
        + "\n<h2>Services the school uses now (from SchoolOS)</h2>\n"
        + services
        + '\n<div class="signatures"><div>Approved by (management)</div><div>Principal</div>'
        "</div>\n"
        + "<footer>After adopting it: save it as a PDF in Documents (purpose: policy), add it to "
        "the policy library and ask staff to acknowledge it. Printed from SchoolOS on "
        + _e(_now())
        + ".</footer>\n</main>\n</body>\n</html>\n"
    )


__all__ = [
    "NOTICE_CSP",
    "STATE_LABELS",
    "STYLE_CSP",
    "ChecklistData",
    "HelplineData",
    "TemplateData",
    "checklist",
    "helplines",
    "policy_template",
]
