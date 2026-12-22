"""Synthetic school documents for the M2 knowledge-base corpus (docs/12 §3: "circulars in EN/TE,
minutes, fee policy"). SYNTHETIC ONLY (CLAUDE.md invariant 11).

Pure module: :func:`build_corpus` returns small Word documents (DOCX, text only, no PDF) built
with the standard library (``zipfile``; no new dependency). The student seeder stores them
through the documents service. The files are byte-for-byte deterministic (fixed ZIP timestamps),
so re-runs and duplicate detection see the same SHA-256. Content names no person: offices and
roles only; amounts and dates are invented.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import io
import zipfile
from dataclasses import dataclass
from typing import Final, Literal
from xml.sax.saxutils import escape

from app.core.languages import contains_telugu

DOCX_MIME: Final = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
_ZIP_TIME: Final = (2026, 6, 1, 0, 0, 0)

Purpose = Literal["circular", "policy", "other"]
DocType = Literal["circular", "policy", "minutes"]
Language = Literal["en", "te", "mixed"]


@dataclass(frozen=True, slots=True)
class CorpusDocument:
    key: str
    title: str
    purpose: Purpose
    doc_type: DocType
    language: Language
    issued_on: dt.date
    paragraphs: tuple[str, ...]

    @property
    def filename(self) -> str:
        return f"synthetic-{self.key}.docx"

    def docx(self) -> bytes:
        return build_docx(self.paragraphs)


_CONTENT_TYPES: Final = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" '
    'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/word/document.xml" ContentType="application/'
    'vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
    "</Types>"
)
_RELS: Final = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
    'relationships/officeDocument" Target="word/document.xml"/>'
    "</Relationships>"
)
_W: Final = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def build_docx(paragraphs: tuple[str, ...]) -> bytes:
    """A minimal valid DOCX: one run per paragraph, UTF-8 (Telugu stays Telugu)."""
    body = "".join(
        f'<w:p><w:r><w:t xml:space="preserve">{escape(p)}</w:t></w:r></w:p>' for p in paragraphs
    )
    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{_W}"><w:body>{body}</w:body></w:document>'
    )
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in (
            ("[Content_Types].xml", _CONTENT_TYPES),
            ("word/document.xml", document),
            ("_rels/.rels", _RELS),
        ):
            info = zipfile.ZipInfo(name, date_time=_ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, data.encode("utf-8"))
    return out.getvalue()


TELUGU_MONTHS: Final = {1: "జనవరి", 10: "అక్టోబర్", 12: "డిసెంబర్"}


def _en(day: dt.date) -> str:
    return f"{day.day} {day:%B %Y}"


def _te(day: dt.date) -> str:
    return f"{day.day} {TELUGU_MONTHS[day.month]} {day.year}"


def _saturday(year: int, month: int, n: int) -> dt.date:
    """The ``n``-th Saturday of a month (the 2nd is off in the demo's school calendar)."""
    first = dt.date(year, month, 1)
    return first + dt.timedelta(days=(5 - first.weekday()) % 7 + 7 * (n - 1))


def build_corpus(
    school_name: str, year: int = 2026, *, telugu: bool = True
) -> list[CorpusDocument]:
    """Eight documents per school for the academic year that starts in June ``year``: the year's
    dates, circulars (EN, TE, bilingual), SMC minutes, fee policy EN/TE. What they say agrees with
    the records the seeders make (FR-QA5-080, FR-SHW-023): the exam days of academics_seeder, the
    holidays of the demo's calendar, the Class X fees of finance_seeder.

    ``telugu=False`` (a school seeded while Telugu is hidden, ADR-0036, FR-DDA-174): six, in
    English only. The two Telugu twins of English papers are left out, and the bilingual meeting
    circular has its English half."""
    label = f"{year}-{(year + 1) % 100:02d}"
    exams_from, exams_to = dt.date(year, 12, 8), dt.date(year, 12, 18)
    off_from, off_to = dt.date(year + 1, 1, 10), dt.date(year + 1, 1, 18)
    back_on = off_to + dt.timedelta(days=1)
    scripts_on = _saturday(year + 1, 1, 1)
    ptm_on = _saturday(year, 10, 5 if _saturday(year, 10, 5).month == 10 else 4)
    documents = [
        CorpusDocument(
            key="academic-calendar",
            title=f"Academic calendar {label}",
            purpose="circular",
            doc_type="circular",
            language="en",
            issued_on=dt.date(year, 6, 1),
            paragraphs=(
                school_name,
                f"Circular No. 1/{label} (synthetic): dates of the academic year {label}.",
                f"The school year runs from {_en(dt.date(year, 6, 1))} to "
                f"{_en(dt.date(year + 1, 4, 30))}. Sundays and second Saturdays are holidays.",
                f"The half-yearly examinations begin on {_en(exams_from)}.",
                f"Dasara holidays are from {_en(dt.date(year, 10, 2))} to "
                f"{_en(dt.date(year, 10, 14))}. Sankranti holidays are from {_en(off_from)} to "
                f"{_en(off_to)}.",
                "Principal",
            ),
        ),
        CorpusDocument(
            key="circular-half-yearly-exams",
            title=f"Circular: half-yearly examinations {label}",
            purpose="circular",
            doc_type="circular",
            language="en",
            # The same first day as the exam schedule of academics_seeder (FR-QA5-080): Ask and the
            # exam screens are shown side by side.
            issued_on=dt.date(year, 11, 10),
            paragraphs=(
                school_name,
                f"Circular No. 14/{label} (synthetic)",
                "Half-yearly examinations for classes I to XII will be held from "
                f"{_en(exams_from)} to {_en(exams_to)}. Classes Nursery to UKG have "
                "activity-based assessment in the same week.",
                f"Hall tickets will be issued by the class teacher on "
                f"{_en(dt.date(year, 12, 4))}. Parents with fee dues are requested to meet the "
                "accountant.",
                "Answer scripts will be shown to parents at the parent-teacher meeting on "
                f"Saturday, {_en(scripts_on)}.",
                "Principal",
            ),
        ),
        CorpusDocument(
            key="circular-sankranti-holidays-te",
            title=f"సర్క్యులర్: సంక్రాంతి సెలవులు {year + 1}",
            purpose="circular",
            doc_type="circular",
            language="te",
            issued_on=dt.date(year, 12, 1),
            paragraphs=(
                school_name,
                f"సర్క్యులర్ సంఖ్య 31/{label} (సింథటిక్)",
                f"సంక్రాంతి సందర్భంగా పాఠశాలకు {_te(off_from)} నుండి {_te(off_to)} వరకు సెలవులు. "
                f"పాఠశాల {_te(back_on)} న తిరిగి ప్రారంభమవుతుంది.",
                "సెలవుల హోంవర్క్ తరగతి ఉపాధ్యాయులు అందజేస్తారు.",
                "ప్రధానోపాధ్యాయులు",
            ),
        ),
        CorpusDocument(
            key="circular-sankranti-holidays-en",
            title=f"Circular: Sankranti holidays {year + 1}",
            purpose="circular",
            doc_type="circular",
            language="en",
            issued_on=dt.date(year, 12, 2),
            paragraphs=(
                school_name,
                f"Circular No. 32/{label} (synthetic)",
                f"The school is closed for the Sankranti holidays from {_en(off_from)} to "
                f"{_en(off_to)}. It opens again on {_en(back_on)}.",
                "Holiday homework is given by the class teachers.",
                "Principal",
            ),
        ),
        CorpusDocument(
            key="circular-ptm-bilingual",
            title="Circular: parent-teacher meeting / తల్లిదండ్రుల సమావేశం",
            purpose="circular",
            doc_type="circular",
            language="mixed",
            issued_on=dt.date(year, 10, 20),
            paragraphs=(
                school_name,
                f"The parent-teacher meeting for all classes is on Saturday, {_en(ptm_on)}, "
                "from 9:30 am to 12:30 pm in the classrooms.",
                f"అన్ని తరగతుల తల్లిదండ్రుల-ఉపాధ్యాయుల సమావేశం {_te(ptm_on)} శనివారం ఉదయం "
                "9:30 నుండి మధ్యాహ్నం 12:30 వరకు తరగతి గదులలో జరుగుతుంది.",
                "Principal / ప్రధానోపాధ్యాయులు",
            ),
        ),
        CorpusDocument(
            key=f"minutes-smc-{year}-08",
            title=f"Minutes: School Management Committee meeting, August {year}",
            purpose="other",
            doc_type="minutes",
            language="en",
            issued_on=dt.date(year, 8, 22),
            paragraphs=(
                school_name,
                "Minutes of the School Management Committee meeting held on "
                f"{_en(dt.date(year, 8, 22))} (synthetic).",
                "Present: the chairperson, the principal, two teacher members and four parent "
                "members.",
                "1. The committee approved the purchase of 40 library books for classes VI to X.",
                "2. Drinking-water filters on the ground floor will be serviced every three "
                "months.",
                "3. The office will check student records against UDISE+ before the portal closes "
                f"on {_en(dt.date(year, 9, 30))} and report mismatches at the next meeting.",
                f"Next meeting: {_en(_saturday(year, 11, 3))}.",
            ),
        ),
        CorpusDocument(
            key=f"fee-policy-{label}-en",
            title=f"Fee policy {label}",
            purpose="policy",
            doc_type="policy",
            language="en",
            issued_on=dt.date(year, 5, 15),
            paragraphs=(
                school_name,
                f"Fee policy for the academic year {label} (synthetic figures).",
                "Fees are paid in two terms: by 15 June and by 15 January. Class X: tuition fee "
                "Rs 12,000 and exam fee Rs 1,000 for the year, so Rs 6,500 per term. Bus fees are "
                "added for the children who use the bus.",
                "No late fee is charged this year.",
                "Siblings studying in the school get a 10 per cent concession on the younger "
                "child's tuition fee, approved by the principal.",
                "A refund needs a written request and the approval of the principal.",
            ),
        ),
        CorpusDocument(
            key=f"fee-policy-{label}-te",
            title=f"ఫీజు విధానం {label}",
            purpose="policy",
            doc_type="policy",
            language="te",
            issued_on=dt.date(year, 5, 15),
            paragraphs=(
                school_name,
                f"{label} విద్యా సంవత్సరానికి ఫీజు విధానం (సింథటిక్ అంకెలు).",
                "ఫీజు రెండు విడతలుగా చెల్లించాలి: జూన్ 15, జనవరి 15 లోపు.",
                "ఈ సంవత్సరం ఆలస్య రుసుము లేదు.",
                "పాఠశాలలో చదువుతున్న తోబుట్టువులకు చిన్న పిల్లల ట్యూషన్ ఫీజులో 10 శాతం రాయితీ.",
            ),
        ),
    ]
    if telugu:
        return documents
    return [_english_half(d) for d in documents if d.language != "te"]


def _english_half(document: CorpusDocument) -> CorpusDocument:
    """A bilingual paper without its Telugu lines and halves ("Principal / ..."); an English one
    as it is."""
    if document.language != "mixed":
        return document
    halves = (p.split(" / ")[0] for p in document.paragraphs)
    return dataclasses.replace(
        document,
        title=document.title.split(" / ")[0],
        language="en",
        paragraphs=tuple(p for p in halves if not contains_telugu(p)),
    )
