"""Extraction and cleaning (docs/06 §4.2-4.3; FR-DOC-001 types, invariant 4 / PRV-013).

DOCX and plain text become pages of structural blocks; hostile files (zip bombs, XML entities,
not a zip) fail with a code; cleaning normalises text and masks Aadhaar-like numbers before
anything else sees it. Synthetic content only.
"""

from __future__ import annotations

import importlib.util
import sys
import unicodedata
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from app.core.redaction import contains_full_aadhaar
from app.knowledge.chunking import StructureChunker
from app.knowledge.domain import DocumentContext, ExtractedBlock, ExtractedPage
from app.knowledge.ingestion import clean
from app.knowledge.ingestion.clean import Redactor, clean_document, clean_text
from app.knowledge.ingestion.extract import (
    DOCX_MIME,
    TEXT_MIME,
    ExtractionFailed,
    extract_pages,
)


def _load(name: str, path: Path) -> ModuleType:
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


S = _load("sos_test_ingestion_support", Path(__file__).with_name("ingestion_support.py"))
LIMITS = S.CONFIG.extraction


def blocks(pages: list[ExtractedPage]) -> list[tuple[int, str, str, int | None]]:
    return [(pg.page_no, b.kind, b.text, b.level) for pg in pages for b in pg.blocks]


# --- DOCX -----------------------------------------------------------------------------------------


def test_FR_DOC_001_docx_structure_headings_lists_tables_and_pages() -> None:
    pages = extract_pages(S.circular_docx(), DOCX_MIME, LIMITS)
    got = blocks(pages)
    assert got[0] == (1, "heading", "Half-yearly examinations 2026", 1)  # Title style
    assert (1, "paragraph", "Sub: Conduct of half-yearly examinations", None) in got
    assert (1, "heading", "1. Timings", 1) in got  # localised style id, English name
    assert (2, "heading", "2. Seating", 2) in got  # after the explicit page break
    table = next(b for pg in pages for b in pg.blocks if b.kind == "table")
    assert table.table_header == ("Class", "Room")
    assert table.text == "6 | R1\n7 | R2"
    assert got[-1] == (2, "list_item", "విద్యార్థులు సమయానికి పాఠశాలకు రావాలి.", None)


def test_docx_outline_level_and_rendered_page_breaks_count_once() -> None:
    body = (
        '<w:p><w:pPr><w:outlineLvl w:val="2"/></w:pPr><w:r><w:t>Deep heading</w:t></w:r></w:p>'
        "<w:p><w:r><w:t>first</w:t></w:r></w:p>"
        '<w:p><w:r><w:br w:type="page"/><w:lastRenderedPageBreak/><w:t>second</w:t></w:r></w:p>'
        "<w:p><w:pPr><w:pageBreakBefore/></w:pPr><w:r><w:t>third</w:t></w:r></w:p>"
    )
    got = blocks(extract_pages(S.docx(body), DOCX_MIME, LIMITS))
    assert got == [
        (1, "heading", "Deep heading", 3),
        (1, "paragraph", "first", None),
        (2, "paragraph", "second", None),
        (3, "paragraph", "third", None),
    ]


def test_docx_skips_deleted_revisions_and_field_codes_and_reads_content_controls() -> None:
    body = (
        "<w:p><w:r><w:t>kept</w:t></w:r><w:del><w:r><w:delText>removed</w:delText></w:r></w:del>"
        '<w:r><w:instrText> HYPERLINK "x" </w:instrText></w:r>'
        "<w:r><w:tab/><w:t>text</w:t></w:r></w:p>"
        "<w:sdt><w:sdtContent><w:p><w:r><w:t>inside control</w:t></w:r></w:p>"
        "</w:sdtContent></w:sdt>"
    )
    got = blocks(extract_pages(S.docx(body), DOCX_MIME, LIMITS))
    assert [text for _, _, text, _ in got] == ["kept text", "inside control"]


@pytest.mark.parametrize(
    ("data", "code"),
    [
        (b"not a zip file", "corrupt"),
        (b"PK\x03\x04garbage", "corrupt"),
    ],
)
def test_broken_docx_fails_with_a_code(data: bytes, code: str) -> None:
    with pytest.raises(ExtractionFailed) as err:
        extract_pages(data, DOCX_MIME, LIMITS)
    assert err.value.code == code


@pytest.mark.parametrize("flags", ["encrypted", "unknown_compression"])
def test_FR_DDA_440_a_docx_whose_part_cannot_be_opened_fails_with_a_code(flags: str) -> None:
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("word/document.xml", "<x/>")
    data = bytearray(buf.getvalue())
    local, central = data.find(b"PK\x03\x04"), data.find(b"PK\x01\x02")
    if flags == "encrypted":
        data[local + 6] |= 1
        data[central + 8] |= 1
    else:
        data[local + 8] = data[central + 10] = 99
    with pytest.raises(ExtractionFailed) as err:
        extract_pages(bytes(data), DOCX_MIME, LIMITS)
    assert err.value.code == "corrupt"


def test_SEC_docx_without_document_part_is_refused() -> None:
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("word/other.xml", "<x/>")
    with pytest.raises(ExtractionFailed, match="corrupt"):
        extract_pages(buf.getvalue(), DOCX_MIME, LIMITS)


def test_SEC_xml_entities_are_refused() -> None:
    evil = (
        '<?xml version="1.0"?><!DOCTYPE d [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;">]>'
        f'<w:document xmlns:w="{S.W_NS}"><w:body><w:p><w:r><w:t>&b;</w:t></w:r></w:p></w:body>'
        "</w:document>"
    )
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("word/document.xml", evil)
    with pytest.raises(ExtractionFailed, match="corrupt"):
        extract_pages(buf.getvalue(), DOCX_MIME, LIMITS)


def test_SEC_oversized_xml_part_is_refused_before_parsing() -> None:
    limits = LIMITS.model_copy(update={"max_xml_bytes": 2048})
    data = S.docx(S.p("x" * 5000))  # compresses to a few hundred bytes
    with pytest.raises(ExtractionFailed, match="part_too_large"):
        extract_pages(data, DOCX_MIME, limits)


def test_FR_DDA_440_a_docx_nested_beyond_reading_fails_with_a_code() -> None:
    """Thousands of content controls inside each other: a code, so the version is marked as not
    readable, never an error that is retried for ever."""
    deep = 5000
    body = (
        "<w:sdt><w:sdtContent>" * deep
        + "<w:p><w:r><w:t>x</w:t></w:r></w:p>"
        + "</w:sdtContent></w:sdt>" * deep
    )
    with pytest.raises(ExtractionFailed) as failed:
        extract_pages(S.docx(body), DOCX_MIME, LIMITS)
    assert failed.value.code == "corrupt"


def test_too_much_text_is_refused() -> None:
    limits = LIMITS.model_copy(update={"max_text_chars": 1000})
    with pytest.raises(ExtractionFailed, match="text_too_large"):
        extract_pages(("word " * 400).encode(), TEXT_MIME, limits)


@pytest.mark.parametrize(
    "mime",
    ["application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "image/png", "text/csv"],
)
def test_unsupported_types_are_refused(mime: str) -> None:
    with pytest.raises(ExtractionFailed, match="unsupported_type"):
        extract_pages(b"%PDF-1.7", mime, LIMITS)


# --- plain text -----------------------------------------------------------------------------------


def test_plain_text_paragraphs_and_form_feed_pages() -> None:
    data = "﻿First para\nwraps here.\n\n  \nSecond para\fPage two".encode()
    got = blocks(extract_pages(data, "text/plain; charset=utf-8", LIMITS))
    assert got == [
        (1, "paragraph", "First para\nwraps here.", None),
        (1, "paragraph", "Second para", None),
        (2, "paragraph", "Page two", None),
    ]


def test_plain_text_must_be_utf8() -> None:
    with pytest.raises(ExtractionFailed, match="not_utf8"):
        extract_pages(b"\xff\xfe\x00bad", TEXT_MIME, LIMITS)


# --- cleaning and redaction -----------------------------------------------------------------------


def test_cleaning_normalises_text() -> None:
    redact = Redactor()
    decomposed = unicodedata.normalize("NFD", "café")
    assert clean_text(f"{decomposed}\x07 exam-\ninations \u00ad ok\u200b", redact) == (
        "café examinations ok"
    )
    assert clean_text("శ్రీ\u200cరామ", redact) == "శ్రీ\u200cరామ"  # ZWNJ kept
    assert clean_text(" a |  b \n\n c | d ", redact, keep_lines=True) == "a | b\nc | d"


def test_PRV_013_aadhaar_is_masked_even_when_wrapped_over_lines() -> None:
    redact = Redactor()
    wrapped = f"ref {S.SYNTHETIC_AADHAAR[:4]} {S.SYNTHETIC_AADHAAR[4:8]}\n{S.SYNTHETIC_AADHAAR[8:]}"
    assert clean_text(wrapped, redact) == f"ref {S.AADHAAR_MASK}"
    assert redact.count == 1


def test_PRV_013_aadhaar_wrapped_over_table_lines_is_masked() -> None:
    """Table text keeps one row per line; a number wrapped inside a narrow cell across two
    lines must still be masked (it was redacted line by line, so neither line held 12 digits)."""
    redact = Redactor()
    wrapped = f"1 | {S.SYNTHETIC_AADHAAR[:4]} {S.SYNTHETIC_AADHAAR[4:8]}\n{S.SYNTHETIC_AADHAAR[8:]}"
    cleaned = clean_text(wrapped, redact, keep_lines=True)
    assert not contains_full_aadhaar(cleaned)
    assert S.SYNTHETIC_AADHAAR[:4] not in cleaned
    assert redact.count == 1
    assert clean_text("a | b\nc | d", Redactor(), keep_lines=True) == "a | b\nc | d"


def _clean(pages: list[ExtractedPage]) -> Any:
    return clean_document(
        pages,
        tenant_id=S.TENANT_A,
        document_id=S.TENANT_A,
        version_id=S.TENANT_A,
        version_no=1,
        dominant_share=0.8,
    )


def _paragraph(text: str) -> ExtractedBlock:
    return ExtractedBlock(kind="paragraph", text=text)


N = S.SYNTHETIC_AADHAAR
SPLIT_OVER_BLOCKS = {
    "page break": [
        ExtractedPage(1, (_paragraph(f"Number {N[:4]} {N[4:8]}"),)),
        ExtractedPage(2, (_paragraph(f"{N[8:]} as printed"),)),
    ],
    "three paragraphs": [
        ExtractedPage(1, (_paragraph(N[:4]), _paragraph(N[4:8]), _paragraph(N[8:]))),
    ],
    "inside a group": [
        ExtractedPage(1, (_paragraph(f"No {N[:6]}"),)),
        ExtractedPage(2, (_paragraph(N[6:]),)),
    ],
    "header cells": [
        ExtractedPage(
            1, (ExtractedBlock(kind="table", text="a | b | c", table_header=(N[:8], N[8:])),)
        )
    ],
    "header row to first row": [
        ExtractedPage(
            1,
            (
                ExtractedBlock(
                    kind="table", text=f"{N[8:]} | x", table_header=("No", f"{N[:4]} {N[4:8]}")
                ),
            ),
        )
    ],
    "table to paragraph": [
        ExtractedPage(
            1,
            (
                ExtractedBlock(kind="table", text=f"a | {N[:8]}", table_header=("x", "y")),
                ExtractedBlock(kind="page_break", text=""),
                _paragraph(N[8:]),
            ),
        )
    ],
}


@pytest.mark.parametrize("shape", sorted(SPLIT_OVER_BLOCKS))
def test_FR_KB_128_a_number_split_over_blocks_is_masked_in_each(shape: str) -> None:
    """A2-2: blocks were masked one by one and only text packed into the SAME chunk was checked
    again, so a number cut by a page or chunk boundary was stored in two readable halves."""
    result = _clean(SPLIT_OVER_BLOCKS[shape])
    stored = [
        part
        for page in result.document.pages
        for b in page.blocks
        for part in (*b.table_header, b.text)
    ]
    left = "".join(ch for part in stored for ch in part if ch.isdigit())
    assert left == N[8:], stored  # only the last four digits stay
    assert result.redactions == 1


def test_PRV_013_other_numbers_at_block_ends_stay() -> None:
    pages = [
        ExtractedPage(1, (_paragraph("Held on 12/08/2026"), _paragraph("2. Bring 3 pens"))),
        ExtractedPage(2, (_paragraph("Call 9876543210"), _paragraph("Room 12"))),
        ExtractedPage(3, (_paragraph("1234567890123"), _paragraph("4567"))),
    ]
    result = _clean(pages)
    assert [b.text for p in result.document.pages for b in p.blocks] == [
        b.text for p in pages for b in p.blocks
    ]
    assert result.redactions == 0


HEADER = "Sunrise High School\nCircular 14"
SPLIT_OVER_FURNITURE = {
    "header": (f"{HEADER}\nnumber {N[:4]} {N[4:8]}", f"{HEADER}\n{N[8:]} is printed"),
    "footer": (
        f"number {N[:8]}\nOffice copy\nPage 1 of 2",
        f"{N[8:]} is\nOffice copy\nPage 2 of 2",
    ),
    "both": (
        f"{HEADER}\nnumber {N[:4]}\nIssued by the office\n1",
        f"{HEADER}\n{N[4:8]}-{N[8:]} is printed\nIssued by the office\n2",
    ),
    "page number only": (f"number {N[:4]} {N[4:8]}\n- 1 -", f"{N[8:]} is printed\n- 2 -"),
}


@pytest.mark.parametrize("shape", SPLIT_OVER_FURNITURE)
def test_FR_KB_135_a_number_split_around_a_page_header_or_footer_is_masked(shape: str) -> None:
    texts = SPLIT_OVER_FURNITURE[shape]
    result = _clean([ExtractedPage(i, (_paragraph(t),)) for i, t in enumerate(texts, start=1)])
    cleaned = " ".join(b.text for p in result.document.pages for b in p.blocks)
    assert N[:4] not in cleaned
    assert N[4:8] not in cleaned
    assert N[8:] in cleaned  # the last four digits stay
    assert result.redactions == 1


def test_FR_KB_135_other_numbers_around_page_furniture_stay() -> None:
    """Marks rows, years, phone numbers and a number with words between its halves."""
    for before, after in (
        ("7 Ravi 45 67 89 34", "8 Sita 56 78 90 12"),
        ("Held in 2026", "2027 is the next year"),
        ("Call 9876543210", "4567 Main Road"),
        (f"Admission number {N[:4]} {N[4:8]}", f"Room 12\n{N[8:]}"),
        ("Reference 1234567890123", "4567"),
    ):
        texts = (f"{HEADER}\n{before}\nPage 1", f"{HEADER}\n{after}\nPage 2")
        result = _clean([ExtractedPage(i, (_paragraph(t),)) for i, t in enumerate(texts, start=1)])
        assert [b.text for p in result.document.pages for b in p.blocks] == [
            " ".join(t.split()) for t in texts
        ]
        assert result.redactions == 0


def _table(text: str, *header: str) -> ExtractedPage:
    return ExtractedPage(1, (ExtractedBlock(kind="table", text=text, table_header=header),))


DOWN_A_COLUMN = {
    "three rows": f"Ravi | {N[:4]} | VII\n | {N[4:8]} | \n | {N[8:]} | ",
    "two rows": f"Ravi | {N[:4]} {N[4:8]} | VII\n | {N[8:]} | ",
    "a label": f"Ravi | Number: {N[:4]} | VII\n | {N[4:]} as printed | ",
    "first column": f"{N[:4]} | Ravi | VII\n{N[4:8]} |  | \n{N[8:]} |  | ",
}


@pytest.mark.parametrize("shape", DOWN_A_COLUMN)
def test_FR_KB_136_a_number_wrapped_down_one_column_is_masked(shape: str) -> None:
    result = _clean([_table(DOWN_A_COLUMN[shape] + "\nSita | 12 | VIII", "Name", "No", "Class")])
    text = result.document.pages[0].blocks[0].text
    assert N[:4] not in text
    assert N[4:8] not in text
    assert N[8:] in text
    assert "Sita | 12 | VIII" in text
    assert result.redactions == 1


def test_FR_KB_136_registers_and_marks_are_never_read_down_a_column() -> None:
    """The same digits, one per student: each row has its own name, so nothing is masked; nor is
    a column of amounts longer than a number."""
    for text in (
        f"Ravi | {N[:4]} | VII\nSita | {N[4:8]} | VII\nGopi | {N[8:]} | VII",
        f"1 | {N[:4]} | 45\n2 | {N[4:8]} | 56\n3 | {N[8:]} | 67",
        f"Fees | {N[:4]} | Rs\n| {N[4:8]} |\n| {N[8:]} |\n| 4500 |",
        "Maths | 45 | 50\n| 67 |\n| 89 |",
    ):
        result = _clean([_table(text, "Name", "No", "Class")])
        assert result.document.pages[0].blocks[0].text == text
        assert result.redactions == 0


def test_FR_KB_136_a_long_column_of_numbers_is_read_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """A list of admission numbers, or a form with empty cells beside them: the work grows with the
    rows, not with their square (10,000 rows took 80 seconds)."""

    class _Counting:
        looks = 0

        def match(self, *args: Any) -> Any:
            _Counting.looks += 1
            return pattern.match(*args)

    pattern = clean._FIRST_NUMBERS
    monkeypatch.setattr(clean, "_FIRST_NUMBERS", _Counting())
    rows = 500
    text = "\n".join(f"{2000 + i} |  | " for i in range(rows))
    result = _clean([_table(text, "Number", "Signature", "Date")])
    assert result.redactions == 0
    assert _Counting.looks <= 4 * rows


def test_PRV_013_a_number_split_by_a_docx_page_break_is_never_in_two_chunks() -> None:
    """The whole path: Word's page break inside a paragraph, then a chunk boundary there."""
    filler = " ".join(["Parents should read this notice carefully."] * 90)
    body = (
        f"<w:p><w:r><w:t>{filler} number {N[:4]} {N[4:8]}</w:t></w:r>"
        f"<w:r><w:lastRenderedPageBreak/><w:t>{N[8:]} is printed. {filler}</w:t></w:r></w:p>"
    )
    result = _clean(extract_pages(S.docx(body), DOCX_MIME, LIMITS))
    chunks = StructureChunker(S.CONFIG).chunk(
        result.document, DocumentContext(doc_type="circular", title="Notice")
    )
    assert len(chunks) > 1
    assert all(N[:4] not in c.content and N[4:8] not in c.content for c in chunks)


def test_PRV_013_clean_document_masks_text_table_cells_and_headers() -> None:
    page = ExtractedPage(
        page_no=1,
        blocks=(
            ExtractedBlock(kind="paragraph", text=f"number {S.AADHAAR_SPACED}"),
            ExtractedBlock(
                kind="table",
                text=f"1 | {S.SYNTHETIC_AADHAAR}",
                table_header=(f"No {S.SYNTHETIC_AADHAAR}", "Value"),
            ),
            ExtractedBlock(kind="paragraph", text="   "),
        ),
    )
    result = clean_document(
        [page],
        tenant_id=S.TENANT_A,
        document_id=S.TENANT_A,
        version_id=S.TENANT_A,
        version_no=1,
        dominant_share=0.8,
    )
    texts = [b.text for b in result.document.pages[0].blocks] + list(
        result.document.pages[0].blocks[1].table_header
    )
    assert len(result.document.pages[0].blocks) == 2  # the empty paragraph is dropped
    assert result.redactions == 3
    assert not any(contains_full_aadhaar(t) for t in texts)
    assert all(S.AADHAAR_MASK in t for t in texts if "XXXX" in t)
    assert result.document.pages[0].blocks[0].language == "en"
