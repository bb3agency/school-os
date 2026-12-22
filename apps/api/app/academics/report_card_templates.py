"""Report-card print pages: three A4 formats, one per scheme family (FT-04; lead decision D89;
FR-RC-014..FR-RC-017; CLAUDE.md §10 "print is first-class").

Pure module: the service passes frozen :class:`~app.academics.report_card_schemas
.ReportCardContent` and gets a self-contained page back. Formats (template version ``v1``):

- ``cce`` (AP CCE): one column per exam type of the period with marks over maximum marks;
- ``board_internal`` (CBSE secondary): one column per component with its weighted score;
- ``internal_written`` (CISCE basic): internal assessment and written examination columns.

Every format prints the school letterhead (name, address, affiliation and the school's logo
when one is set), the student's class, admission and roll numbers, a subject table with the
percentage and grade, the overall result (the rank only when the school turned it on),
attendance (days present out of working days), the class teacher's remark, the grade key and
three signature lines (class teacher, principal, parent). A batch that waits for the
principal's approval prints ``DRAFT · NOT APPROVED``. Every value is escaped and passed
through the Aadhaar mask (defence in depth). No scripts or links; the only image is the logo as
a ``data:`` URI, allowed by :data:`STYLE_CSP` together with the pinned style hash.
English only (ADR-0036); line heights stay at 1.5 or more.
"""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import html
from collections.abc import Sequence
from decimal import ROUND_HALF_UP, Decimal
from typing import Final

from app.academics.report_card_schemas import ReportCardContent
from app.core.redaction import mask_aadhaar

TEMPLATE_VERSION: Final = "v1"
# A card with more subjects than this is set closer, so that it stays one page (FR-QA5-065).
MANY_SUBJECTS: Final = 8

STYLE: Final = """
@page { size: A4; margin: 12mm 12mm 14mm; }
* { box-sizing: border-box; }
html, body { margin: 0; padding: 0; }
body { color: #111; background: #fff; font-family: "Noto Sans", Arial, sans-serif;
  font-size: 10pt; line-height: 1.5; }
article { position: relative; border: 2px solid #222; padding: 6mm 7mm; min-height: 268mm;
  page-break-after: always; break-after: page; }
article:last-of-type { page-break-after: auto; break-after: auto; }
.watermark { position: absolute; top: 40%; left: 0; right: 0; text-align: center;
  transform: rotate(-24deg); font-size: 34pt; font-weight: 700; line-height: 1.6;
  color: rgba(150, 0, 0, 0.15); z-index: 0; }
header, section, footer { position: relative; z-index: 1; }
header { display: flex; align-items: center; gap: 5mm; border-bottom: 1px solid #222;
  padding-bottom: 3mm; }
header img { width: 22mm; height: 22mm; object-fit: contain; flex: none; }
header .school { flex: 1; text-align: center; }
.school h2 { font-size: 16pt; margin: 0; line-height: 1.4; }
.school p { margin: 0; font-size: 9.5pt; }
h1 { text-align: center; font-size: 13pt; margin: 3mm 0 1mm; letter-spacing: 0.04em; }
.period { text-align: center; margin: 0 0 3mm; font-size: 10.5pt; }
dl.student { display: grid; grid-template-columns: 30mm 1fr 30mm 1fr; gap: 1mm 3mm;
  margin: 0 0 3mm; }
dl.student dt { font-weight: 600; }
dl.student dd { margin: 0; overflow-wrap: anywhere; }
table { width: 100%; border-collapse: collapse; margin: 2mm 0; }
tr { page-break-inside: avoid; }
th, td { border: 1px solid #555; padding: 1.3mm 1.8mm; text-align: center;
  vertical-align: middle; line-height: 1.5; }
th { background: #f0f0f0; font-weight: 600; font-size: 9pt; }
td.subject, th.subject { text-align: left; }
tfoot td { font-weight: 700; }
.facts { display: flex; gap: 6mm; flex-wrap: wrap; margin: 2mm 0; }
.facts div { border: 1px solid #555; padding: 1.5mm 3mm; }
.remark { border: 1px solid #555; padding: 2mm 3mm; min-height: 18mm; margin: 2mm 0;
  white-space: pre-wrap; overflow-wrap: anywhere; }
.remark-label { font-weight: 600; margin: 3mm 0 0; }
.key { font-size: 8.5pt; margin: 2mm 0; }
.key span { display: inline-block; margin-right: 3mm; }
.approval { font-size: 9pt; margin: 2mm 0; }
.signatures { display: flex; justify-content: space-between; gap: 10mm; margin-top: 16mm;
  page-break-inside: avoid; }
.signatures div { flex: 1; border-top: 1px solid #111; padding-top: 1.5mm; text-align: center; }
footer { margin-top: 4mm; font-size: 8pt; color: #444; }
article.many :is(th, td) { padding: 0.5mm 1.8mm; line-height: 1.35; }
article.many .remark { min-height: 12mm; padding: 1mm 3mm; }
article.many .signatures { margin-top: 12mm; }
@media screen { body { background: #e9e9e9; } article { max-width: 190mm; margin: 6mm auto;
  background: #fff; } }
"""


def _style_hash(style: str) -> str:
    digest = hashlib.sha256(style.encode("utf-8")).digest()
    return "'sha256-" + base64.b64encode(digest).decode("ascii") + "'"


# Content-Security-Policy of the print view served to browsers: the pinned style block and the
# logo as a data: image, nothing else.
STYLE_CSP: Final = (
    f"default-src 'none'; style-src {_style_hash(STYLE)}; img-src data:; font-src 'none'; "
    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)
_PDF_CSP: Final = "default-src 'none'; style-src 'unsafe-inline'; img-src data:"


def _e(value: object) -> str:
    text = "" if value is None else str(value)
    return html.escape(mask_aadhaar(text), quote=True)


def format_date(value: dt.date | None, pattern: str = "%d/%m/%Y") -> str:
    """In the school\'s date format (``tenancy.date_pattern``; FR-WALK-011)."""
    return "—" if value is None else value.strftime(pattern)


def _pct(value: Decimal | None) -> str:
    if value is None:
        return "—"
    return f"{value.quantize(Decimal('0.1'), rounding=ROUND_HALF_UP)}"


def _header(content: ReportCardContent, logo: str | None) -> str:
    # The logo is a data: URI built by the service from a checked image (not passed through the
    # Aadhaar mask, which could change digits inside the base64 text).
    img = f'<img src="{html.escape(logo, quote=True)}" alt="">' if logo else ""
    lines = [f"<h2>{_e(content.school_name)}</h2>"]
    for text in (content.school_address, content.school_affiliation):
        if text:
            lines.append(f"<p>{_e(text)}</p>")
    return f'<header>{img}<div class="school">{"".join(lines)}</div></header>'


def _student(content: ReportCardContent) -> str:
    return (
        '<dl class="student">'
        f"<dt>Name</dt><dd>{_e(content.student_name)}</dd>"
        f"<dt>Class</dt><dd>{_e(content.class_label)}</dd>"
        f"<dt>Admission no.</dt><dd>{_e(content.admission_no)}</dd>"
        f"<dt>Roll no.</dt><dd>{_e(content.roll_no)}</dd>"
        "</dl>"
    )


def _table(content: ReportCardContent) -> str:
    heads = "".join(
        f"<th>{_e(c.label)}" + (f"<br>({_e(c.max)})" if c.max else "") + "</th>"
        for c in content.columns
    )
    # With a component left out the scores are out of less than 100: the total is a percentage.
    complete = all(
        cell not in ("—", "AB")
        for s in content.subjects
        if any(c != "—" for c in s.cells)  # a line with nothing in it has no total (FR-DDA-126)
        for cell in s.cells
    )
    total_label = "Total (%)" if content.template == "cce" or not complete else "Total (100)"
    rows = "".join(
        f'<tr><td class="subject">{_e(s.name)}</td>'
        + "".join(f"<td>{_e(cell)}</td>" for cell in s.cells)
        + f"<td>{_e(_pct(s.percent))}</td><td>{_e(s.grade or '—')}</td></tr>"
        for s in content.subjects
    )
    if not rows:
        span = len(content.columns) + 3
        rows = f'<tr><td colspan="{span}">No results for this period.</td></tr>'
    span = len(content.columns) + 1
    foot = (
        f'<tfoot><tr><td class="subject" colspan="{span}">Overall</td>'
        f"<td>{_e(_pct(content.overall_percent))}</td>"
        f"<td>{_e(content.overall_grade or '—')}</td></tr></tfoot>"
    )
    return (
        f'<table><thead><tr><th class="subject">Subject</th>{heads}'
        f"<th>{total_label}</th><th>Grade</th></tr></thead><tbody>{rows}</tbody>{foot}</table>"
    )


def _facts(content: ReportCardContent) -> str:
    parts: list[str] = []
    if content.attendance is not None:
        worked = content.attendance.working_days
        days = (
            f"{content.attendance.present} of {worked} working days"
            if worked is not None
            else f"{content.attendance.present} days present (working days not set)"
        )
        parts.append(f"<div><strong>Attendance:</strong> {_e(days)}</div>")
    if content.rank is not None and content.rank_of is not None:
        parts.append(
            f"<div><strong>Rank in section:</strong> {content.rank} of {content.rank_of}</div>"
        )
    return f'<div class="facts">{"".join(parts)}</div>' if parts else ""


def _key(content: ReportCardContent) -> str:
    bands = "".join(f"<span>{_e(g.grade)}: {g.min}-{g.max}</span>" for g in content.grades)
    return f'<p class="key"><strong>Grades (per cent):</strong> {bands}</p>'


def render_card(
    content: ReportCardContent,
    *,
    draft: bool,
    approved_on: dt.date | None,
    reference: str,
    logo: str | None = None,
    date_pattern: str = "%d/%m/%Y",
) -> str:
    """One card as an ``<article>`` (A4 page)."""
    watermark = (
        '<div class="watermark" aria-hidden="true">DRAFT · NOT APPROVED</div>' if draft else ""
    )
    approval = (
        '<p class="approval">Approved by the principal on '
        f"{_e(format_date(approved_on, date_pattern))}.</p>"
        if approved_on is not None and not draft
        else ""
    )
    remark = content.remark or ""
    many = ' class="many"' if len(content.subjects) > MANY_SUBJECTS else ""
    return (
        f"<article{many}>{watermark}{_header(content, logo)}"
        f"<h1>{_e(content.title.upper())}</h1>"
        f'<p class="period">{_e(content.period_name)} · Academic year {_e(content.year_label)}</p>'
        f"<section>{_student(content)}{_table(content)}{_facts(content)}"
        f'<p class="remark-label">Class teacher\'s remark</p>'
        f'<div class="remark">{_e(remark)}</div>{_key(content)}{approval}</section>'
        '<div class="signatures"><div>Class teacher</div><div>Principal</div>'
        "<div>Parent or guardian</div></div>"
        f"<footer>Generated from the school's records by SchoolOS on "
        f"{_e(format_date(content.generated_on, date_pattern))} · {_e(content.scheme_name)} · "
        f"reference {_e(reference)} · template {TEMPLATE_VERSION}</footer></article>"
    )


def render_page(
    cards: Sequence[tuple[ReportCardContent, str]],
    *,
    title: str,
    draft: bool,
    approved_on: dt.date | None,
    logo: str | None = None,
    for_pdf: bool = False,
    date_pattern: str = "%d/%m/%Y",
) -> str:
    """A print page of one or more cards (``(content, reference)`` pairs), one A4 page each."""
    csp = f'<meta http-equiv="Content-Security-Policy" content="{_PDF_CSP}">' if for_pdf else ""
    body = "".join(
        render_card(
            c,
            draft=draft,
            approved_on=approved_on,
            reference=ref,
            logo=logo,
            date_pattern=date_pattern,
        )
        for c, ref in cards
    )
    if not body:
        body = "<article><p>There are no report cards in this batch.</p></article>"
    return (
        "<!doctype html>"
        '<html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta name="robots" content="noindex, nofollow">'
        f"{csp}<title>{_e(title)}</title><style>{STYLE}</style></head><body>{body}</body></html>"
    )


__all__ = ["STYLE_CSP", "TEMPLATE_VERSION", "format_date", "render_card", "render_page"]
