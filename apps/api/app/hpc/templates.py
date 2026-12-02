"""Holistic progress card print pages (FT-05; ADR-0066; FR-HPC-024..FR-HPC-027; CLAUDE.md §10
"print is first-class").

Pure module: the service passes frozen :class:`~app.hpc.schemas.HpcCardContent` and gets a
self-contained A4 page back (template version ``v1``). Every card prints the school letterhead,
the student's class, admission and roll numbers, attendance (days present out of working days,
up to the stated date), one block per part (teacher's assessment per domain, self-assessment,
peer assessment, parent's feedback, all about me) with the descriptor key of its scale, and three
signature lines (class teacher, principal, parent). No rank, no comparison with other children.
A format that is not yet checked against the official PARAKH card prints that notice. A batch
that waits for the principal's approval prints ``DRAFT · NOT APPROVED``. Every value is escaped
and passed through the Aadhaar mask (defence in depth). No scripts, links or images: the page is
allowed only its pinned style by :data:`STYLE_CSP`. English only (ADR-0036); line heights at
1.5 or more.
"""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import html
from collections.abc import Sequence
from typing import Final

from app.core.redaction import mask_aadhaar
from app.hpc.schemas import CardPart, HpcCardContent

TEMPLATE_VERSION: Final = "v1"

STYLE: Final = """
@page { size: A4; margin: 12mm 12mm 14mm; }
* { box-sizing: border-box; }
html, body { margin: 0; padding: 0; }
body { color: #111; background: #fff; font-family: "Noto Sans", Arial, sans-serif;
  font-size: 9.5pt; line-height: 1.5; }
article { position: relative; border: 2px solid #222; padding: 6mm 7mm;
  page-break-after: always; break-after: page; }
article:last-of-type { page-break-after: auto; break-after: auto; }
.watermark { position: absolute; top: 30%; left: 0; right: 0; text-align: center;
  transform: rotate(-24deg); font-size: 34pt; font-weight: 700; line-height: 1.6;
  color: rgba(150, 0, 0, 0.15); z-index: 0; }
header, section, footer { position: relative; z-index: 1; }
header { border-bottom: 1px solid #222; padding-bottom: 3mm; text-align: center; }
header h2 { font-size: 15pt; margin: 0; line-height: 1.4; }
header p { margin: 0; font-size: 9pt; }
h1 { text-align: center; font-size: 12.5pt; margin: 3mm 0 1mm; letter-spacing: 0.03em; }
.period { text-align: center; margin: 0 0 2mm; }
.unverified { border: 1px dashed #555; padding: 1mm 2mm; font-size: 8.5pt; margin: 0 0 2mm; }
dl.student { display: grid; grid-template-columns: 30mm 1fr 30mm 1fr; gap: 1mm 3mm;
  margin: 0 0 2mm; }
dl.student dt { font-weight: 600; }
dl.student dd { margin: 0; overflow-wrap: anywhere; }
h3 { font-size: 10.5pt; margin: 3mm 0 1mm; line-height: 1.5; page-break-after: avoid; }
.scale { font-size: 8.5pt; margin: 0 0 1mm; }
.scale span { display: inline-block; margin-right: 3mm; }
table { width: 100%; border-collapse: collapse; margin: 1mm 0 2mm; }
tr { page-break-inside: avoid; }
th, td { border: 1px solid #555; padding: 1.1mm 1.8mm; text-align: left; vertical-align: top;
  line-height: 1.5; }
th { background: #f0f0f0; font-weight: 600; font-size: 9pt; }
td.value { width: 38%; overflow-wrap: anywhere; white-space: pre-wrap; }
.facts { border: 1px solid #555; padding: 1.5mm 3mm; display: inline-block; margin: 1mm 0; }
.approval { font-size: 9pt; margin: 2mm 0; }
.signatures { display: flex; justify-content: space-between; gap: 10mm; margin-top: 14mm;
  page-break-inside: avoid; }
.signatures div { flex: 1; border-top: 1px solid #111; padding-top: 1.5mm; text-align: center; }
footer { margin-top: 4mm; font-size: 8pt; color: #444; }
@media screen { body { background: #e9e9e9; } article { max-width: 190mm; margin: 6mm auto;
  background: #fff; } }
"""


def _style_hash(style: str) -> str:
    digest = hashlib.sha256(style.encode("utf-8")).digest()
    return "'sha256-" + base64.b64encode(digest).decode("ascii") + "'"


# Content-Security-Policy of the print view served to browsers: the pinned style block only.
STYLE_CSP: Final = (
    f"default-src 'none'; style-src {_style_hash(STYLE)}; img-src 'none'; font-src 'none'; "
    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)
_PDF_CSP: Final = "default-src 'none'; style-src 'unsafe-inline'"
UNVERIFIED_NOTE: Final = (
    "Format not yet checked against the official PARAKH card. SchoolOS prepared it from its own "
    "reading; the school's own records are the source."
)


def _e(value: object) -> str:
    text = "" if value is None else str(value)
    return html.escape(mask_aadhaar(text), quote=True)


def format_date(value: dt.date | None, pattern: str = "%d/%m/%Y") -> str:
    """In the school\'s date format (``tenancy.date_pattern``; FR-WALK-011)."""
    return "—" if value is None else value.strftime(pattern)


def _header(content: HpcCardContent) -> str:
    lines = [f"<h2>{_e(content.school_name)}</h2>"]
    for text in (content.school_address, content.school_affiliation):
        if text:
            lines.append(f"<p>{_e(text)}</p>")
    return f"<header>{''.join(lines)}</header>"


def _student(content: HpcCardContent) -> str:
    return (
        '<dl class="student">'
        f"<dt>Name</dt><dd>{_e(content.student_name)}</dd>"
        f"<dt>Class</dt><dd>{_e(content.class_label)}</dd>"
        f"<dt>Admission no.</dt><dd>{_e(content.admission_no)}</dd>"
        f"<dt>Roll no.</dt><dd>{_e(content.roll_no)}</dd>"
        "</dl>"
    )


def _attendance(content: HpcCardContent, date_pattern: str) -> str:
    a = content.attendance
    if a is None:
        return '<p class="facts">Attendance: not recorded</p>'
    days = (
        f"{a.present} days present"
        if a.working_days is None
        else f"{a.present} of {a.working_days} working days"
    )
    return f'<p class="facts">Attendance up to {_e(format_date(a.until, date_pattern))}: {days}</p>'


def _part(part: CardPart) -> str:
    scale = "".join(f"<span>{lv.value} = {_e(lv.label)}</span>" for lv in part.scale)
    has_levels = any(r.kind == "level" for d in part.domains for r in d.rows)
    blocks: list[str] = []
    for domain in part.domains:
        rows = "".join(
            f'<tr><td>{_e(r.label)}</td><td class="value">{_e(r.value or "—")}</td></tr>'
            for r in domain.rows
        )
        blocks.append(
            f'<table><thead><tr><th scope="col">{_e(domain.title)}</th>'
            f'<th scope="col">Observed</th></tr></thead><tbody>{rows}</tbody></table>'
        )
    key = f'<p class="scale">{scale}</p>' if has_levels else ""
    return f"<h3>{_e(part.title)}</h3>{key}{''.join(blocks)}"


def render_card(
    content: HpcCardContent,
    *,
    draft: bool,
    approved_on: dt.date | None,
    reference: str,
    date_pattern: str = "%d/%m/%Y",
) -> str:
    """One card as an ``<article>`` (one or more A4 pages)."""
    watermark = (
        '<div class="watermark" aria-hidden="true">DRAFT · NOT APPROVED</div>' if draft else ""
    )
    approval = (
        '<p class="approval">Approved by the principal on '
        f"{_e(format_date(approved_on, date_pattern))}.</p>"
        if approved_on is not None and not draft
        else ""
    )
    attendance = _attendance(content, date_pattern)
    unverified = "" if content.verified else f'<p class="unverified">{_e(UNVERIFIED_NOTE)}</p>'
    parts = "".join(_part(p) for p in content.parts)
    return (
        f"<article>{watermark}{_header(content)}"
        f"<h1>{_e(content.title.upper())}</h1>"
        f'<p class="period">{_e(content.term_name)} · Academic year {_e(content.year_label)}</p>'
        f"<section>{unverified}{_student(content)}{attendance}{parts}{approval}"
        "</section>"
        '<div class="signatures"><div>Class teacher</div><div>Principal</div>'
        "<div>Parent or guardian</div></div>"
        f"<footer>Generated from the school's records by SchoolOS on "
        f"{_e(format_date(content.generated_on, date_pattern))} · {_e(content.format_key)} "
        f"v{content.format_version} · reference {_e(reference)} · template {TEMPLATE_VERSION}"
        "</footer></article>"
    )


def render_page(
    cards: Sequence[tuple[HpcCardContent, str]],
    *,
    title: str,
    draft: bool,
    approved_on: dt.date | None,
    for_pdf: bool = False,
    date_pattern: str = "%d/%m/%Y",
) -> str:
    """A print page of one or more cards (``(content, reference)`` pairs)."""
    csp = f'<meta http-equiv="Content-Security-Policy" content="{_PDF_CSP}">' if for_pdf else ""
    body = "".join(
        render_card(
            c, draft=draft, approved_on=approved_on, reference=ref, date_pattern=date_pattern
        )
        for c, ref in cards
    )
    if not body:
        body = "<article><p>There are no progress cards in this batch.</p></article>"
    return (
        "<!doctype html>"
        '<html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta name="robots" content="noindex, nofollow">'
        f"{csp}<title>{_e(title)}</title><style>{STYLE}</style></head><body>{body}</body></html>"
    )


__all__ = [
    "STYLE_CSP",
    "TEMPLATE_VERSION",
    "UNVERIFIED_NOTE",
    "format_date",
    "render_card",
    "render_page",
]
