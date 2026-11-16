"""A4 print views of the attendance-shortage parent letters (FT-07; FR-ATT-064, FR-ATT-065).
Pure: no database.

:func:`render_letters` renders one letter per page (one letter, or a section's batch with a page
break between letters): the school letterhead fields the school has filled in (name, address,
affiliation line, place; empty ones are left out), the date, the title and the text from
``attendance_letters.yaml`` with the figures, the invitation to meet the class teacher, a note
on where the figures come from and the signature lines. Every value goes through
:func:`html.escape` and the Aadhaar mask (invariant 4, defence in depth). No scripts, links,
images or external fonts; the one style block is allowed by hash (:data:`STYLE_CSP`). English
only (ADR-0036).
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
@page { size: A4; margin: 18mm 18mm 20mm; }
* { box-sizing: border-box; }
body { margin: 0; color: #111; background: #fff; font-family: "Noto Sans", Arial, sans-serif;
  font-size: 11pt; line-height: 1.55; }
article { max-width: 174mm; margin: 0 auto; page-break-after: always; break-after: page; }
article:last-of-type { page-break-after: auto; break-after: auto; }
header { text-align: center; border-bottom: 1px solid #555; padding-bottom: 2mm;
  margin-bottom: 4mm; }
.school { font-size: 15pt; font-weight: 700; margin: 0; }
.head { margin: 0; font-size: 9.5pt; color: #333; }
.dateline { display: flex; justify-content: space-between; margin: 0 0 4mm; font-size: 10pt; }
.to { margin: 0 0 3mm; }
h1 { font-size: 12.5pt; margin: 0 0 3mm; }
p { margin: 0 0 3mm; }
.figures { border-collapse: collapse; margin: 1mm 0 4mm; }
.figures th, .figures td { border: 1px solid #555; padding: 1mm 2.5mm; text-align: left; }
.figures th { background: #f1f1f1; font-weight: 600; }
.note { font-size: 9pt; color: #333; }
.signs { display: flex; gap: 12mm; margin-top: 16mm; }
.signs div { flex: 1; border-top: 1px solid #555; padding-top: 1mm; font-size: 9.5pt; }
footer { margin-top: 6mm; font-size: 8pt; color: #555; }
.none { font-style: italic; }
@media screen { body { background: #eee; } article { background: #fff; padding: 14mm;
  margin-bottom: 8mm; } }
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
${body}
</body>
</html>
"""
)


def _e(value: object) -> str:
    text = "" if value is None else str(value)
    return html.escape(mask_aadhaar(text), quote=True)


@dataclass(frozen=True, slots=True)
class Letterhead:
    name: str
    address: str
    affiliation: str
    place: str


@dataclass(frozen=True, slots=True)
class LetterPage:
    reference: str
    issued_on: str
    student: str
    section: str
    admission_no: str
    title: str
    paragraphs: Sequence[str]
    figures: Sequence[tuple[str, str]]
    invitation: str
    note: str
    greeting: str
    closing: str
    signatures: Sequence[str]
    footer: str


def _letterhead(head: Letterhead) -> str:
    lines = [f'<p class="school">{_e(head.name)}</p>']
    lines += [f'<p class="head">{_e(v)}</p>' for v in (head.address, head.affiliation) if v]
    return "<header>" + "".join(lines) + "</header>"


def _letter(head: Letterhead, page: LetterPage) -> str:
    place = f"Place: {head.place}" if head.place else ""
    figures = "".join(f"<tr><th>{_e(k)}</th><td>{_e(v)}</td></tr>" for k, v in page.figures)
    to = f"To the parent or guardian of {page.student}, Class {page.section}"
    if page.admission_no:
        to += f" (admission no. {page.admission_no})"
    return (
        "<article>"
        + _letterhead(head)
        + f'<div class="dateline"><span>Ref. {_e(page.reference)}</span>'
        f"<span>Date: {_e(page.issued_on)}</span></div>"
        + (f'<p class="head">{_e(place)}</p>' if place else "")
        + f'<p class="to">{_e(to)}</p>'
        f"<h1>{_e(page.title)}</h1>"
        f"<p>{_e(page.greeting)}</p>"
        + "".join(f"<p>{_e(p)}</p>" for p in page.paragraphs)
        + f'<table class="figures"><tbody>{figures}</tbody></table>'
        f"<p>{_e(page.invitation)}</p>"
        f'<p class="note">{_e(page.note)}</p>'
        f"<p>{_e(page.closing)}</p>"
        + '<div class="signs">'
        + "".join(f"<div>{_e(s)}</div>" for s in page.signatures)
        + "</div>"
        f"<footer>{_e(page.footer)}</footer>"
        "</article>"
    )


def render_letters(title: str, head: Letterhead, pages: Sequence[LetterPage]) -> str:
    """One A4 page per letter; an empty batch says so."""
    if pages:
        body = "\n".join(_letter(head, p) for p in pages)
    else:
        body = '<article><p class="none">No letter to print.</p></article>'
    return _DOC.substitute(title=_e(title), style=STYLE, body=body)


__all__ = ["STYLE_CSP", "LetterPage", "Letterhead", "render_letters"]
