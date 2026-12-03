"""The class teacher's list of one section as an A4 page (FR-FIT-068). Pure: no database.

Which children must bring which paper for a board or portal, in roll number order, with a box to
tick. The words come from ``config/readiness.yaml`` (``class_list``); no value of any record is on
it (a name on Aadhaar, a date of birth), so it can lie on the teacher's table. Every value goes
through :func:`html.escape` and the Aadhaar mask. No scripts, links or external fonts; the one
style block is allowed by hash, like the fix letters.
"""

from __future__ import annotations

import datetime as dt
import html
import re
from collections.abc import Sequence
from dataclasses import dataclass
from string import Template
from typing import Final

from app.core.redaction import mask_aadhaar
from app.dq.fix_letter_page import _style_hash
from app.dq.udise_letter import ist

STYLE: Final = """
@page { size: A4; margin: 12mm 12mm 14mm; }
* { box-sizing: border-box; }
body { margin: 0; color: #111; background: #fff; font-family: "Noto Sans", Arial, sans-serif;
  font-size: 10pt; line-height: 1.4; }
main { max-width: 186mm; margin: 0 auto; }
.school { font-size: 12pt; font-weight: 700; margin: 0; }
h1 { font-size: 12.5pt; margin: 1mm 0; }
p { margin: 1.5mm 0; }
table { width: 100%; border-collapse: collapse; margin: 2mm 0; }
thead { display: table-header-group; }
tr { page-break-inside: avoid; }
th, td { border: 1px solid #555; padding: 1.3mm 1.8mm; text-align: left; vertical-align: top;
  overflow-wrap: anywhere; }
th { background: #f1f1f1; font-weight: 600; }
.legend { margin: 1mm 0 2mm 4mm; padding: 0; font-size: 9pt; }
.roll { width: 13mm; } .adm { width: 24mm; } .name { width: 48mm; } .tick { width: 15mm; }
.box { display: block; width: 5mm; height: 5mm; border: 1.2px solid #111; margin: 0 auto; }
.signatures { display: flex; gap: 10mm; margin-top: 12mm; page-break-inside: avoid; }
.signatures div { flex: 1; border-top: 1px solid #111; padding-top: 1.5mm; font-size: 9pt; }
footer { margin-top: 4mm; font-size: 8pt; color: #444; }
@media screen { body { background: #eee; } main { background: #fff; padding: 8mm; } }
"""

STYLE_CSP: Final = (
    "default-src 'none'; style-src " + _style_hash(STYLE) + "; img-src 'none'; "
    "font-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)


@dataclass(frozen=True, slots=True)
class ListRow:
    roll_no: str
    admission_no: str
    name: str
    asks: Sequence[str]


@dataclass(frozen=True, slots=True)
class ListData:
    school_name: str
    title: str
    profile: str
    class_section: str
    intro: str
    legend: Sequence[str]
    nothing: str
    office: str
    rows: Sequence[ListRow]
    printed_at: dt.datetime


def roll_key(roll_no: str) -> tuple[int, int, str]:
    """Roll numbers as a class reads them: 2 before 10, no roll number last."""
    digits = re.search(r"\d+", roll_no)
    if not roll_no:
        return (2, 0, "")
    return (0, int(digits.group()), roll_no) if digits else (1, 0, roll_no)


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
<p class="school">${school}</p>
<h1>${title}: ${class_section}</h1>
<p><strong>${profile}</strong> · ${count}</p>
<p>${intro}</p>
${legend}
${table}
${office}
<div class="signatures"><div>Class teacher</div><div>Returned to the office on</div></div>
<footer>Printed from SchoolOS on ${printed_at}.</footer>
</main>
</body>
</html>
"""
)
_HEAD: Final = (
    '<table><thead><tr><th class="roll">Roll no.</th><th class="adm">Adm. no.</th>'
    '<th class="name">Student</th><th>To bring or to do</th><th class="tick">Done</th>'
    "</tr></thead><tbody>"
)


def _e(value: str) -> str:
    return html.escape(mask_aadhaar(value), quote=True)


def render(data: ListData) -> str:
    """The list as one HTML document; long sections run over several sheets."""
    rows = "\n".join(
        f"<tr><td>{_e(row.roll_no)}</td><td>{_e(row.admission_no)}</td><td>{_e(row.name)}</td>"
        f'<td>{"<br>".join(_e(a) for a in row.asks)}</td><td><span class="box"></span></td></tr>'
        for row in data.rows
    )
    count = len(data.rows)
    return _PAGE.substitute(
        style=STYLE,
        school=_e(data.school_name),
        title=_e(data.title),
        class_section=_e(data.class_section),
        profile=_e(data.profile),
        count=f"{count} {'student' if count == 1 else 'students'}",
        intro=_e(data.intro),
        legend='<ul class="legend">' + "".join(f"<li>{_e(x)}</li>" for x in data.legend) + "</ul>"
        if data.rows
        else "",
        table=f"{_HEAD}\n{rows}\n</tbody></table>" if rows else f"<p>{_e(data.nothing)}</p>",
        office=f"<p>{_e(data.office)}</p>" if data.office else "",
        printed_at=_e(ist(data.printed_at)),
    )


__all__ = ["STYLE_CSP", "ListData", "ListRow", "render", "roll_key"]
