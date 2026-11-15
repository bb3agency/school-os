"""A4 print view of the APAAR "will block the form" list (FR-APC-015). Pure: no database.

One block per section: the counts (students, with a verified APAAR ID, ready, would block, to
check, refused), then one row per student who is not ready with each reason, its fields (labels,
never values), the owner and the next action. Refusals are printed as refusals with the board's
refusal code, never as a gap to chase (ADR-0039). No APAAR ID and no Aadhaar number is ever
printed; every value still goes through :func:`html.escape` and the Aadhaar mask (invariant 4,
defence in depth). No scripts, links, images or external fonts; the one style block is allowed
by hash (:data:`STYLE_CSP`). The browser's print dialog is the print path (CLAUDE.md §10).
English only (ADR-0036).
"""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import html
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from string import Template
from typing import Final

from app.core.redaction import mask_aadhaar
from app.dq.udise_letter import ist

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
.counts { margin: 0 0 2mm; }
table { width: 100%; border-collapse: collapse; margin: 1mm 0 3mm; }
thead { display: table-header-group; }
tr { page-break-inside: avoid; }
th, td { border: 1px solid #555; padding: 1.2mm 1.6mm; text-align: left; vertical-align: top;
  overflow-wrap: anywhere; }
th { background: #f1f1f1; font-weight: 600; }
ul.reasons { margin: 0; padding-left: 4mm; }
ul.reasons li { margin: 0 0 1mm; }
.status { font-weight: 700; white-space: nowrap; }
.small { font-size: 8.5pt; color: #333; }
.none { font-style: italic; }
footer { margin-top: 5mm; font-size: 8pt; color: #444; }
@media screen { body { background: #eee; } main { background: #fff; padding: 10mm; } }
"""


def _style_hash(style: str) -> str:
    digest = hashlib.sha256(style.encode("utf-8")).digest()
    return "'sha256-" + base64.b64encode(digest).decode("ascii") + "'"


# Content-Security-Policy of the print view: nothing but the one hashed style block.
STYLE_CSP: Final = (
    "default-src 'none'; style-src " + _style_hash(STYLE) + "; img-src 'none'; "
    "font-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)

STATUS_TEXT: Final = {
    "blocked": "Would block the form",
    "check": "Check first",
    "refused": "Refused (recorded)",
    "ready": "Ready",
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


@dataclass(frozen=True, slots=True)
class ReasonText:
    label: str
    fields: str
    owner: str
    next: str


@dataclass(frozen=True, slots=True)
class StudentLine:
    student: str
    admission_no: str
    status: str
    reasons: Sequence[ReasonText]


@dataclass(frozen=True, slots=True)
class SectionBlock:
    title: str
    form: str
    counts: Mapping[str, int]
    refusal_code: str
    lines: Sequence[StudentLine]


@dataclass(frozen=True, slots=True)
class PageData:
    school_name: str
    verified: bool
    version: int
    printed_at: dt.datetime
    sections: Sequence[SectionBlock]


def _e(value: str) -> str:
    return html.escape(mask_aadhaar(value), quote=True)


def _reason(r: ReasonText) -> str:
    fields = f" ({_e(r.fields)})" if r.fields else ""
    return (
        f"<li><strong>{_e(r.label)}</strong>{fields}<br>"
        f'<span class="small">Next: {_e(r.next)} Who: {_e(r.owner)}.</span></li>'
    )


def _section(block: SectionBlock) -> str:
    c = block.counts
    counts = (
        f'<p class="counts">Students: {c.get("students", 0)} · with a verified APAAR ID: '
        f"{c.get('with_apaar_id', 0)} · ready: {c.get('ready', 0)} · would block: "
        f"{c.get('blocked', 0)} · check first: {c.get('check', 0)} · refused: "
        f"{c.get('refused', 0)}</p>"
    )
    if not block.lines:
        rows = '<p class="none">Every student of this section is ready for the form.</p>'
    else:
        body = "\n".join(
            "<tr>"
            f"<td>{i}</td>"
            f'<td>{_e(line.student)}<br><span class="small">{_e(line.admission_no)}</span></td>'
            f'<td class="status">{_e(STATUS_TEXT.get(line.status, line.status))}</td>'
            f'<td><ul class="reasons">{"".join(_reason(r) for r in line.reasons)}</ul></td>'
            "<td></td>"
            "</tr>"
            for i, line in enumerate(block.lines, start=1)
        )
        rows = (
            "<table><thead><tr><th>#</th><th>Student</th><th>Status</th>"
            "<th>Reason, next action and who</th><th>Done (date)</th></tr></thead>"
            f"<tbody>{body}</tbody></table>"
        )
    refusal = (
        f'<p class="small">Refusals: use the board code {_e(block.refusal_code)} as the board '
        "allows. A refusal is the parent's lawful choice; do not ask again.</p>"
        if block.refusal_code
        else ""
    )
    return f"<section><h2>{_e(block.title)}: {_e(block.form)}</h2>{counts}{rows}{refusal}</section>"


def render(data: PageData) -> str:
    unverified = (
        ""
        if data.verified
        else '<p class="unverified">Which boards and classes ask for the APAAR ID follows public '
        "reports; it is not yet confirmed against the board's circular.</p>"
    )
    head = (
        f'<p class="school">{_e(data.school_name)}</p>'
        "<h1>APAAR ID on board forms: students who would block the form</h1>"
        f'<p class="meta">Printed {_e(ist(data.printed_at))} · list version {data.version}</p>'
        f"{unverified}"
    )
    body = head + "\n".join(_section(s) for s in data.sections)
    body += (
        "<footer>From the school's own records in SchoolOS. No APAAR ID or Aadhaar number is "
        "printed. Nothing here changes a record; each fix goes through its own step.</footer>"
    )
    return _DOC.substitute(title="APAAR on board forms", style=STYLE, body=body)


__all__ = [
    "STYLE_CSP",
    "PageData",
    "ReasonText",
    "SectionBlock",
    "StudentLine",
    "render",
]
