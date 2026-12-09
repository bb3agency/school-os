"""Certificate papers, template version ``v3`` (wave N1-2; FR-FIT-020..FR-FIT-029).

What a school office prints on and hands over, worked out from how schools really do it:

- **The paper is chosen at the printer** (:class:`PaperOptions`): plain paper with the school's
  name printed, or the school's own printed letterhead (the top is left empty, as many mm as the
  school set); a whole A4 sheet, half a sheet (two on one A4, to cut) or A5. A transfer
  certificate is always a whole A4 sheet. None of this changes what the certificate says.
- **An office copy** with a line for the person who collects the original, a box for a
  photograph and a space for an education officer's counter-signature are extra, on request.
- **One page, black and white.** No grey fills, no colour; a TC of 27 lines fits one A4. The page
  margins are inside the sheet (``@page`` margin 0), so the browser prints no address line or
  date of its own on an official paper.
- **No vendor name** on the school's paper.

Certificates issued before v3 keep their old page (:mod:`app.certificates.templates`, ``v2``):
a reprint must look like the paper already handed out. Same safety as v2: every value is escaped
and Aadhaar-masked, no scripts or links, one pinned style block; the only image is the school's
logo as a ``data:`` URI built by the service from a checked file.
"""

from __future__ import annotations

import html
import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Final, Literal

from app.certificates import templates as v2
from app.certificates.schemas import CertificateContent, ContentLine, StudyYear
from app.certificates.templates import DuplicateMark, Mark, VerificationMark, _e, _te, format_date
from app.core.languages import telugu_enabled
from app.core.pdf import NO_FOOTER_TAG, font_face_css

TEMPLATE_VERSION: Final = "v3"
# Certificates printed by app.certificates.templates (and duplicates of them).
OLD_VERSIONS: Final = frozenset({"v1", "v2"})

Paper = Literal["a4", "half", "a5"]
Letterhead = Literal["plain", "preprinted"]
# The space left for a printed letterhead, in steps (fixed classes: the page has no inline style).
SPACE_STEP_MM: Final = 5
TOP_MAX_MM: Final = 100
BOTTOM_MAX_MM: Final = 50
NOT_RECORDED: Final = "—"
STUDYING: Final = ", still studying"
# A whole sheet with more years of study than this is set closer, to stay one page.
DENSE_YEARS: Final = 4
# The height of the frame on half a sheet or A5 (mm). A certificate that needs more is printed on a
# whole sheet: cut off, it lost the principal's signature and the code to check it (FR-QA5-064).
SMALL_HEIGHT_MM: Final = 135.0


@dataclass(frozen=True, slots=True)
class PaperOptions:
    paper: Paper = "a4"
    letterhead: Letterhead = "plain"
    top_mm: int = 45
    bottom_mm: int = 10
    office_copy: bool = False
    photo: bool = False
    countersign: bool = False


@dataclass(frozen=True, slots=True)
class Item:
    """One certificate on the page(s)."""

    content: CertificateContent
    reference: str
    mark: Mark = None
    duplicate: DuplicateMark | None = None
    verification: VerificationMark | None = None
    logo: str | None = None


def _style(fonts: str, leading: float, tight: float) -> str:
    tops = "".join(
        f".top-{mm} {{ padding-top: {mm}mm; }}\n" for mm in range(0, TOP_MAX_MM + 1, SPACE_STEP_MM)
    )
    bottoms = "".join(
        f".bottom-{mm} {{ padding-bottom: {mm}mm; }}\n"
        for mm in range(0, BOTTOM_MAX_MM + 1, SPACE_STEP_MM)
    )
    return f"""
@page {{ size: A4; margin: 0; }}
@page slip {{ size: A5 landscape; margin: 0; }}
* {{ box-sizing: border-box; }}
html, body {{ margin: 0; padding: 0; }}
body {{ color: #000; background: #fff; font-family: {fonts}; font-size: 10pt;
  line-height: {leading}; }}
p {{ margin: 0; }}
.sheet {{ width: 210mm; min-height: 296mm; padding: 9mm 12mm; break-after: page;
  -webkit-box-decoration-break: clone; box-decoration-break: clone; }}
.sheet:last-child {{ break-after: auto; }}
.sheet.pair {{ padding: 0; height: 296mm; }}
.half {{ height: 148mm; padding: 7mm 12mm 5mm; overflow: hidden; }}
.half + .half {{ border-top: 1px dashed #000; }}
.sheet.slip {{ page: slip; min-height: 0; height: 147.5mm; padding: 7mm 12mm 5mm;
  overflow: hidden; }}
.copy {{ position: relative; }}
.framed {{ border: 2px solid #000; padding: 5mm 6mm 4mm; }}
.watermark {{ position: absolute; top: 36%; left: 0; right: 0; text-align: center;
  transform: rotate(-24deg); font-size: 40pt; font-weight: 700; color: transparent;
  -webkit-text-stroke: 0.35mm #a8a8a8; z-index: 0; }}
.copy > header, .copy > section, .copy > footer, .copy > h1, .copy > div {{
  position: relative; z-index: 1; }}
.copy > .watermark {{ position: absolute; z-index: 0; }}
header {{ display: flex; align-items: center; justify-content: center; gap: 5mm;
  text-align: center; border-bottom: 1px solid #000; padding-bottom: 2mm; }}
header img {{ max-width: 24mm; max-height: 22mm; flex: none; }}
.school {{ font-size: 17pt; font-weight: 700; line-height: 1.25; }}
.school-te {{ font-size: 13pt; font-weight: 600; line-height: 1.8; }}
.address {{ font-size: 10pt; }}
.office {{ border: 1.5px solid #000; padding: 0.5mm 3mm; font-weight: 700; text-align: center;
  letter-spacing: 0.06em; margin-bottom: 2mm; }}
h1 {{ text-align: center; font-size: 14pt; margin: 3mm 0 1mm; letter-spacing: 0.05em;
  line-height: 1.3; text-decoration: underline; text-underline-offset: 1mm; }}
.title-te {{ display: block; font-size: 12pt; letter-spacing: 0; line-height: 1.8; }}
.meta {{ display: flex; flex-wrap: wrap; justify-content: space-between; gap: 1mm 6mm;
  margin: 2mm 0; font-size: 10.5pt; }}
.duplicate {{ border: 1.5px solid #000; padding: 1mm 3mm; margin: 1.5mm 0; font-weight: 700; }}
.statement {{ margin: 6mm 0 4mm; font-size: 13pt; line-height: 1.9; text-align: justify; }}
.half .statement, .slip .statement {{ margin: 1.5mm 0; font-size: 10.5pt; line-height: 1.5; }}
.half .school, .slip .school {{ font-size: 14pt; }}
.half header img, .slip header img {{ max-height: 15mm; }}
.half h1, .slip h1 {{ font-size: 12pt; margin: 1.5mm 0 0; }}
table {{ width: 100%; border-collapse: collapse; margin: 1.5mm 0; }}
tr {{ break-inside: avoid; }}
th, td {{ border: 1px solid #000; padding: 0.7mm 2mm; text-align: left; vertical-align: top;
  overflow-wrap: anywhere; }}
th {{ width: 47%; font-weight: 400; }}
td {{ font-weight: 600; }}
td.no {{ width: 7%; text-align: center; font-weight: 400; }}
td.blank {{ height: 7mm; }}
.tc table {{ margin: 1mm 0; }}
.tc th, .tc td {{ font-size: 9.2pt; line-height: {tight}; padding: 0.4mm 2mm; }}
.tc th {{ width: 50%; }}
.tc.framed {{ padding: 3mm 5mm 2mm; }}
.tc .received, .tc .countersign {{ margin-top: 2mm; padding: 1mm 3mm; }}
.tc td.blank {{ height: 6mm; }}
.tc h1 {{ margin: 2mm 0 0; }}
.tc .meta {{ margin: 1mm 0; }}
.tc .signatures {{ margin-top: 14mm; }}
.tc .foot {{ margin-top: 1.5mm; }}
.tc .foot svg {{ width: 18mm; height: 18mm; }}
.years th {{ width: auto; font-weight: 700; }}
.years td {{ font-size: 11pt; }}
.half .years td, .slip .years td {{ font-size: 9pt; padding: 0.2mm 2mm; }}
.dense .statement {{ margin: 3mm 0 2mm; font-size: 11pt; line-height: 1.55; }}
.dense .years th, .dense .years td {{ font-size: 9pt; padding: 0.2mm 2mm; line-height: 1.3; }}
.te {{ display: block; font-weight: 400; line-height: 1.7; }}
.photo {{ float: right; width: 35mm; height: 45mm; margin: 2mm 0 3mm 5mm; border: 1px solid #000;
  padding: 2mm; font-size: 8pt; text-align: center; line-height: 1.4; }}
.half .photo, .slip .photo {{ width: 27mm; height: 33mm; margin: 1mm 0 2mm 4mm; }}
.signatures {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 8mm;
  margin-top: 15mm; break-inside: avoid; clear: both; }}
.statement-page .signatures {{ margin-top: 28mm; }}
.dense .signatures {{ margin-top: 15mm; }}
.half .signatures, .slip .signatures {{ margin-top: 12mm; }}
.signatures div {{ flex: 1; border-top: 1px solid #000; padding-top: 1mm; text-align: center;
  font-size: 9.5pt; }}
.foot {{ display: flex; align-items: center; gap: 4mm; margin-top: 3mm; break-inside: avoid; }}
.foot svg {{ width: 21mm; height: 21mm; flex: none; }}
.half .foot svg, .slip .foot svg {{ width: 16mm; height: 16mm; }}
.foot p {{ font-size: 8.5pt; line-height: 1.5; }}
.foot .code {{ font-family: "Noto Sans Mono", "Consolas", monospace; font-size: 10.5pt;
  font-weight: 700; letter-spacing: 0.06em; }}
.received, .countersign {{ border: 1px solid #000; padding: 1.5mm 3mm; margin-top: 3mm;
  break-inside: avoid; font-size: 9.5pt; }}
.received p + p, .countersign p + p {{ margin-top: 5mm; }}
.half .received, .slip .received {{ padding: 1mm 3mm; margin-top: 2mm; }}
.half .received p + p, .slip .received p + p {{ margin-top: 3.5mm; }}
.lines {{ display: flex; gap: 4mm; }}
.lines span {{ flex: 1; border-bottom: 1px solid #000; }}
{tops}{bottoms}@media screen {{ body {{ background: #e4e4e4; }} .sheet {{ background: #fff;
  margin: 6mm auto; }} }}
"""


STYLE: Final = _style(v2._FONTS, 1.35, 1.2)
STYLE_TE: Final = _style(v2._FONTS_TE, 1.7, 1.6)

# The print views served to browsers: the pinned styles of every version (a reprint of an old
# certificate, the registers) and the school's logo as a data: image.
PAGE_CSP: Final = v2.STYLE_CSP.replace(
    "style-src ", f"style-src {v2._style_hash(STYLE)} {v2._style_hash(STYLE_TE)} "
).replace("img-src 'none'", "img-src data:")
_PDF_CSP: Final = (
    "default-src 'none'; style-src 'unsafe-inline'; font-src https://assets.sos.invalid; "
    "img-src data:"
)


def style() -> str:
    return STYLE_TE if telugu_enabled() else STYLE


def space_class(prefix: str, mm: int, limit: int) -> str:
    step = max(0, min(limit, mm)) // SPACE_STEP_MM * SPACE_STEP_MM
    return f"{prefix}-{step}"


# --- words ---------------------------------------------------------------------------------------


def _value(lines: Sequence[ContentLine], key: str) -> str:
    return v2._line(lines, key)


def _parents(content: CertificateContent) -> str:
    """``son of Father and Mother``: the words follow the recorded gender; without one they say
    ``child of``. A child with one recorded parent is named with that parent only."""
    relation = _value(content.details, "relation") or "child"
    names = [
        f"<strong>{_e(name)}</strong>"
        for name in (_value(content.fields, "father_name"), _value(content.fields, "mother_name"))
        if name and name != NOT_RECORDED
    ]
    return f", {_e(relation)} of {' and '.join(names)}," if names else ""


def _their(content: CertificateContent) -> str:
    """The possessive at the start of a sentence."""
    return {"son": "His", "daughter": "Her"}.get(
        _value(content.details, "relation"), "The student's"
    )


def _birth(content: CertificateContent, possessive: str) -> str:
    dob = _value(content.fields, "dob")
    if not dob:
        return ""
    words = _value(content.details, "dob_in_words")
    in_words = f" ({_e(words)})" if words else ""
    return (
        f" {possessive} date of birth as per the admission register is "
        f"<strong>{_e(dob)}</strong>{in_words}."
    )


def statement(content: CertificateContent) -> str:
    """The certifying sentences (English) of a bonafide, study or conduct certificate."""
    possessive = _their(content)
    who = (
        f"This is to certify that <strong>{_e(content.student_name)}</strong>"
        f"{_parents(content)} admission number {_e(content.admission_no)},"
    )
    details = content.details
    period_from = _e(_value(details, "study_from"))
    until = _value(details, "study_to")
    studying = until.endswith(STUDYING)
    period_to = _e(until.removesuffix(STUDYING))
    conduct = _e(_value(details, "conduct"))
    if content.certificate_type == "bonafide":
        return (
            f"{who} is a bonafide student of this school and is studying in "
            f"<strong>{_e(content.class_label_en or '')}</strong> in the academic year "
            f"{_e(content.academic_year_label)}.{_birth(content, possessive)} "
            f"This certificate is given on request for the purpose of: "
            f"<strong>{_e(_value(details, 'purpose'))}</strong>."
        )
    if studying:
        study = (
            f"{who} has been studying in this school from <strong>{period_from}</strong> and is "
            f"now in <strong>{period_to}</strong>, as per the school records."
        )
    else:
        study = (
            f"{who} studied in this school from <strong>{period_from}</strong> to "
            f"<strong>{period_to}</strong>, as per the school records."
        )
    behaved = (
        f" {possessive} conduct and character in this period "
        f"{'have been' if studying else 'were'} <strong>{conduct}</strong>."
    )
    if content.certificate_type == "study":
        study += _birth(content, possessive)
        if conduct:
            study += behaved
        note = _value(details, "purpose_note")
        if note:
            study += f" Purpose: {_e(note)}."
        return study
    return study + behaved


# --- parts of the page ---------------------------------------------------------------------------


def _school_header(item: Item, *, office: bool) -> str:
    """The school's name, address, recognition and contact; its name alone on the office copy."""
    c = item.content
    if office:
        return f'<header><p class="school">{_e(c.school_name_en)}</p></header>'
    parts = [f'<p class="school">{_e(c.school_name_en)}</p>']
    if c.school_name_te:
        parts.append(f'<p class="school-te">{_e(c.school_name_te)}</p>')
    parts.extend(
        f'<p class="address">{_e(text)}</p>'
        for text in (
            c.school_address_en,
            c.school_address_te,
            c.school_affiliation,
            c.school_contact,
        )
        if text
    )
    image = f'<img src="{html.escape(item.logo, quote=True)}" alt="">' if item.logo else ""
    return f"<header>{image}<div>{''.join(parts)}</div></header>"


def _table(lines: Sequence[ContentLine], *, numbered: bool = True) -> str:
    rows = []
    for number, line in enumerate(lines, start=1):
        # An empty line is a cell to write in by hand, high enough for a pen.
        cell = f"<td>{_e(line.value)}</td>" if line.value else '<td class="blank"></td>'
        rows.append(
            "<tr>"
            + (f'<td class="no">{number}</td>' if numbered else "")
            + f"<th>{_e(line.label_en)}"
            + _te(f'<span class="te">{_e(line.label_te)}</span>')
            + f"</th>{cell}</tr>"
        )
    return f"<table><tbody>{''.join(rows)}</tbody></table>"


def _study_years(years: Sequence[StudyYear]) -> str:
    """Class by class, as the offices that decide local-candidate status read it."""
    if not years:
        return ""
    rows = "".join(
        f'<tr><td class="no">{n}</td><td>{_e(y.academic_year_label)}</td>'
        + (f"<td>{_e(y.class_label)}</td>" if y.class_label else '<td class="blank"></td>')
        + "</tr>"
        for n, y in enumerate(years, start=1)
    )
    return (
        '<table class="years"><thead><tr><th>No.</th><th>Academic year</th>'
        f"<th>Class studied in this school</th></tr></thead><tbody>{rows}</tbody></table>"
    )


def _watermark(item: Item) -> str:
    text = ""
    if item.mark == "draft":
        text = "DRAFT · NOT VALID" + _te("<br>ముసాయిదా · చెల్లదు")
    elif item.mark == "cancelled":
        text = "CANCELLED" + _te("<br>రద్దు చేయబడింది")
    elif item.duplicate is not None:
        text = "DUPLICATE" + _te("<br>నకలు")
    return f'<div class="watermark" aria-hidden="true">{text}</div>' if text else ""


def _duplicate_note(item: Item) -> str:
    dup = item.duplicate
    if dup is None:
        return ""
    c = item.content
    return (
        f'<div class="duplicate">DUPLICATE (copy {dup.copy_no}) issued on '
        f"{_e(format_date(dup.issued_on))} in place of the original serial number "
        f"{_e(c.serial)} dated {_e(format_date(c.issued_on))}."
        + _te(
            f'<span class="te">నకలు (ప్రతి {dup.copy_no}) {_e(format_date(dup.issued_on))} న, అసలు '
            f"క్రమ సంఖ్య {_e(c.serial)} (తేదీ {_e(format_date(c.issued_on))}) స్థానంలో "
            "ఇవ్వబడింది.</span>"
        )
        + "</div>"
    )


_RECEIVED: Final = (
    '<div class="received"><p>Received the original certificate.</p>'
    '<p class="lines">Name <span></span> Relation to the pupil <span></span></p>'
    '<p class="lines">Signature <span></span> Date <span></span></p></div>'
)
_COUNTERSIGN: Final = (
    '<div class="countersign"><p>Counter-signature of the education officer (MEO / DEO), where '
    "the new school asks for it</p>"
    '<p class="lines">Signature and seal <span></span> Name and designation <span></span> '
    "Date <span></span></p></div>"
)


def _foot(item: Item, *, office: bool) -> str:
    lines = []
    mark = None if item.mark == "draft" else item.verification
    if mark is not None:
        lines.append(
            f'Verification code: <span class="code">{_e(mark.code)}</span>. '
            f"Check this certificate at {_e(mark.host)}/v"
            + _te(f" · ఈ ధృవీకరణ పత్రాన్ని {_e(mark.host)}/v లో తనిఖీ చేయండి")
        )
    reference = f"Record reference {_e(item.reference)}"
    if office:
        return f'<footer class="foot"><p>{reference}</p></footer>'
    lines.append(
        "Valid only with the principal's signature and the school seal. A correction by hand "
        f"must carry the principal's signature. {reference}"
    )
    svg = mark.qr_svg if mark is not None else ""
    return f'<footer class="foot">{svg}<p>{"<br>".join(lines)}</p></footer>'


def _copy(
    item: Item, options: PaperOptions, *, letterhead: bool, office: bool, small: bool = False
) -> str:
    """One certificate (or its office copy). ``letterhead``: the school's name is printed."""
    c = v2.shown(item.content)
    item = replace(item, content=c)
    transfer = c.certificate_type == "transfer"
    number = "TC no." if transfer else "Certificate no."
    meta = (
        '<div class="meta">'
        f"<span>{v2._slash(number, 'క్రమ సంఖ్య')}: <strong>{_e(c.serial or '—')}</strong></span>"
        f"<span>{v2._slash('Admission no.', 'ప్రవేశ సంఖ్య')}: "
        f"<strong>{_e(c.admission_no)}</strong></span>"
        f"<span>{v2._slash('Date of issue', 'తేదీ')}: "
        f"<strong>{_e(format_date(c.issued_on))}</strong></span></div>"
    )
    if transfer:
        body = _table([*c.fields, *c.details, *c.blanks])
    else:
        photo = (
            '<div class="photo">Photograph<br><br>Paste it here. The principal signs and seals '
            "across it.</div>"
            if options.photo and not office
            else ""
        )
        body = f'{photo}<p class="statement">{statement(c)}</p>'
        if telugu_enabled():
            body += f'<p class="statement">{v2._statement(c)[1]}</p>'
        body += _study_years(c.study_years)
        if c.blanks:
            body += _table(c.blanks, numbered=False)
    place = f"<p>{v2._slash('Place', 'స్థలం')}: {_e(c.school_place)}</p>"
    signatures = (
        '<div class="signatures">'
        + ("<div>Class teacher / prepared by" if transfer else "<div>Prepared by")
        + _te('<span class="te">తయారు చేసినవారు (కార్యాలయం)</span>')
        + "</div><div>Checked by"
        + (" (name)" if transfer else "")
        + _te('<span class="te">తనిఖీ చేసినవారు</span>')
        + "</div><div>Principal (signature and seal)"
        + _te('<span class="te">ప్రధానోపాధ్యాయుల సంతకం, ముద్ర</span>')
        + "</div></div>"
    )
    classes = ["copy"]
    if letterhead:
        classes.append("framed")
    classes.append("tc" if transfer else "statement-page")
    # Ten years of classes, a duplicate's note or a counter-signature still fit one sheet.
    if not (transfer or small) and (
        len(c.study_years) > DENSE_YEARS or item.duplicate is not None or options.countersign
    ):
        classes.append("dense")
    return (
        f'<div class="{" ".join(classes)}">{_watermark(item)}'
        + (
            '<div class="office">OFFICE COPY, kept in the school. Not for issue.</div>'
            if office
            else ""
        )
        + (_school_header(item, office=office) if letterhead else "")
        + f"<h1>{_e(c.title_en.upper())}"
        + _te(f'<span class="title-te">{_e(c.title_te)}</span>')
        + f"</h1>{meta}{_duplicate_note(item)}<section>{body}{place}</section>{signatures}"
        + (_COUNTERSIGN if options.countersign and not office else "")
        + (_RECEIVED if office else "")
        + _foot(item, office=office)
        + "</div>"
    )


def _lines_of(text: str, per_line: int) -> int:
    """How many printed lines ``text`` takes, never too few (words wrap before the edge)."""
    return -(-len(text) // per_line) if text else 0


def small_height(item: Item, options: PaperOptions, *, office: bool) -> float:
    """How high (mm) the certificate, or its office copy, is at the size of the small papers, on
    the safe side. The page has no script that could measure it, so it is worked out from the
    length of the texts; the widths and heights are those of the style above, checked against the
    browser by ``tests/certificates/test_pdf.py``."""
    c = v2.shown(item.content)
    logo = item.logo is not None and not office
    total = 10.0  # the frame and its padding
    total += 6.3 * _lines_of(c.school_name_en, 44 if logo else 52)
    if not office:
        wide = 78 if logo else 90
        address = (c.school_address_en, c.school_affiliation, c.school_contact)
        total += 4.8 * sum(_lines_of(text, wide) for text in address)
        if logo:
            total = max(total, 25.0)
    total += 2.5 + (9.5 if office else 0)
    total += 7.2 + 4.2 + 5.2 * (2 if len(c.serial) + len(c.admission_no) > 24 else 1)
    if item.duplicate is not None:
        total += 14.0
    sentence = html.unescape(re.sub(r"<[^>]+>", "", statement(c)))
    photo = options.photo and not office
    text_mm = 3.0 + 5.6 * _lines_of(sentence + " " * (95 if photo else 0), 84)
    total += max(text_mm, 37.0) if photo else text_mm
    if c.study_years:
        total += 9.5 + 5.1 * len(c.study_years)
    for line in c.blanks:
        total += 1.5 + 4.8 * _lines_of(line.value, 46) if line.value else 7.5
    if c.blanks:
        total += 3.0
    total += 4.8 + 17.8  # the place and the signatures
    if options.countersign and not office:
        total += 21.0
    if office:
        total += 25.5 + 7.6
    else:
        code = item.verification is not None and item.mark != "draft"
        total += 20.0 if code else 12.0
    return total * (2 if telugu_enabled() else 1)


def _fits_small(item: Item, options: PaperOptions, *, office: bool) -> bool:
    return small_height(item, options, office=False) <= SMALL_HEIGHT_MM and (
        not office or small_height(item, options, office=True) <= SMALL_HEIGHT_MM
    )


def _whole_sheet(item: Item, options: PaperOptions, *, office: bool) -> str:
    preprinted = options.letterhead == "preprinted"
    classes = ["sheet"]
    if preprinted:
        classes.append(space_class("top", options.top_mm, TOP_MAX_MM))
        classes.append(space_class("bottom", options.bottom_mm, BOTTOM_MAX_MM))
    body = _copy(item, options, letterhead=not preprinted, office=office)
    return f'<div class="{" ".join(classes)}">{body}</div>'


def _sheets(items: Sequence[Item], options: PaperOptions) -> list[str]:
    """The sheets in print order. Small papers are for the short certificates only; they always
    print the school's name (a printed letterhead is a whole sheet). One that would not fit is a
    whole sheet, with its office copy only when that was asked for."""
    out: list[str] = []
    waiting: list[str] = []  # halves not yet on a sheet

    def flush(fill: bool = False) -> None:
        while len(waiting) >= 2 or (fill and waiting):
            pair = [waiting.pop(0) for _ in range(min(2, len(waiting)))]
            halves = "".join(f'<div class="half">{p}</div>' for p in pair)
            out.append(f'<div class="sheet pair">{halves}</div>')

    for item in items:
        # One certificate on half a sheet: the other half is the office copy, so nothing is cut
        # off and thrown away.
        spare = options.paper == "half" and len(items) == 1
        both = options.office_copy or (spare and _fits_small(item, options, office=True))
        if (
            options.paper == "a4"
            or item.content.certificate_type == "transfer"
            or not _fits_small(item, options, office=both)
        ):
            flush(fill=True)
            out.append(_whole_sheet(item, options, office=False))
            if options.office_copy:
                out.append(_whole_sheet(item, options, office=True))
            continue
        copies = [_copy(item, options, letterhead=True, office=False, small=True)]
        if both:
            copies.append(_copy(item, options, letterhead=True, office=True, small=True))
        if options.paper == "a5":
            out.extend(f'<div class="sheet slip">{c}</div>' for c in copies)
        else:
            waiting.extend(copies)
            flush()
    flush(fill=True)
    return out


def render(items: Sequence[Item], options: PaperOptions, *, for_pdf: bool = False) -> str:
    """The print page: one certificate, or many one after the other (a class)."""
    first = items[0].content if items else None
    title = (
        "Certificates"
        if first is None or len(items) > 1
        else f"{_e(first.title_en)} {_e(first.serial)}"
    )
    css = (font_face_css() if for_pdf else "") + style()
    csp = f'<meta http-equiv="Content-Security-Policy" content="{_PDF_CSP}">' if for_pdf else ""
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=820">'
        '<meta name="robots" content="noindex, nofollow">'
        f"{NO_FOOTER_TAG}{csp}<title>{title}</title><style>{css}</style></head><body><main>"
        f"{''.join(_sheets(items, options))}</main></body></html>"
    )


__all__ = [
    "BOTTOM_MAX_MM",
    "OLD_VERSIONS",
    "PAGE_CSP",
    "SMALL_HEIGHT_MM",
    "SPACE_STEP_MM",
    "STYLE",
    "STYLE_TE",
    "TEMPLATE_VERSION",
    "TOP_MAX_MM",
    "Item",
    "Letterhead",
    "Paper",
    "PaperOptions",
    "render",
    "small_height",
    "statement",
]
