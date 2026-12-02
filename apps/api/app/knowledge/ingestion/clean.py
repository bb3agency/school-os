"""Cleaning and mandatory Aadhaar redaction (docs/06 §4.3; invariant 4, PRV-013).

Every block of raw extracted text goes through here before it is stored, indexed, logged,
chunked or embedded: Unicode NFC, control and format characters removed (ZWJ/ZWNJ kept: Telugu
needs them), words hyphenated across line breaks re-joined, whitespace collapsed (so a number
wrapped over two lines is seen as one run by the redactor), then ``core.redaction.mask_aadhaar``
(12-digit Verhoeff-valid sequences, or near an Aadhaar keyword, become ``XXXX XXXX 1234``). Table
rows keep one row per line. A number that starts in one block and ends in the next (a page break,
a paragraph per line, a table cell and the text after it) is masked too, whatever chunk each half
lands in. Blocks without a declared language get one by script.
"""

from __future__ import annotations

import re
import unicodedata
import uuid
from bisect import bisect_right
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Final

from app.core.redaction import NUMBER_RUN_CHARACTER, find_aadhaar, mask_aadhaar
from app.knowledge.chunking import TABLE_CELL_SEPARATOR, detect_language
from app.knowledge.domain import ExtractedBlock, ExtractedDocument, ExtractedPage

_KEEP_FORMAT: Final = frozenset({"‌", "‍"})  # ZWNJ, ZWJ (Indic shaping)
_HYPHENATED: Final = re.compile(r"(\w)-\n(\w)")


@dataclass(frozen=True, slots=True)
class CleanResult:
    document: ExtractedDocument
    redactions: int
    """How many Aadhaar-like numbers were masked (a count, safe to log)."""


def _strip_controls(text: str) -> str:
    out = []
    for ch in text:
        category = unicodedata.category(ch)
        if ch in "\n\t":
            out.append(ch)
        elif category == "Cc" or (category == "Cf" and ch not in _KEEP_FORMAT):
            out.append(" " if category == "Cc" else "")
        else:
            out.append(ch)
    return "".join(out)


class Redactor:
    """``mask_aadhaar`` that counts what it masked (the count, never the digits)."""

    def __init__(self) -> None:
        self.count = 0

    def __call__(self, text: str) -> str:
        masked = mask_aadhaar(text)
        if masked != text:
            self.count += max(1, len(find_aadhaar(text)))
        return masked


def _line(text: str) -> str:
    return " ".join(text.split())


def clean_text(text: str, redact: Redactor, *, keep_lines: bool = False) -> str:
    text = unicodedata.normalize("NFC", text).replace("\r\n", "\n").replace("\r", "\n")
    text = _strip_controls(text)
    if keep_lines:
        lines = (_line(line) for line in text.split("\n"))
        # Redacted as one text: a line break joins digit groups, so a number wrapped across two
        # lines of a narrow table cell is still masked (line by line, neither half is 12 digits).
        return redact("\n".join(line for line in lines if line))
    return redact(_line(_HYPHENATED.sub(r"\1\2", text)))


_JOIN_WINDOW: Final = 120
"""Characters looked at on each side of a block boundary: more than the longest way to write 12
digits in cleaned text, plus the distance to an Aadhaar keyword."""
_ENDS_IN_NUMBER: Final = re.compile(rf"\d{NUMBER_RUN_CHARACTER}*\Z")
_STARTS_WITH_NUMBER: Final = re.compile(rf"{NUMBER_RUN_CHARACTER}*\d")


def _mask_split_numbers(texts: Sequence[str], joins: Sequence[str]) -> tuple[list[str], int]:
    """``texts`` (already masked one by one) with every number that runs over the end of one
    into the next masked in both, the last four digits kept. ``joins[i]`` stands between text
    ``i`` and the next. Returns the texts and how many numbers were masked."""
    starts: list[int] = []
    parts: list[str] = []
    size = 0
    for text, join in zip(texts, joins, strict=True):
        starts.append(size)
        parts += [text, join]
        size += len(text) + len(join)
    whole = "".join(parts)
    spans: set[tuple[int, int]] = set()
    for i in range(len(texts) - 1):
        cut = starts[i + 1]
        end_of_text = cut - len(joins[i])
        low, high = max(0, cut - _JOIN_WINDOW), cut + _JOIN_WINDOW
        if not (
            _STARTS_WITH_NUMBER.match(whole[cut:high])
            and _ENDS_IN_NUMBER.search(whole[low:end_of_text])
        ):
            continue
        for match in find_aadhaar(whole[low:high]):
            if low + match.start < end_of_text and low + match.end > cut:
                spans.add((low + match.start, low + match.end))
    if not spans:
        return list(texts), 0
    out = [list(text) for text in texts]
    for start, end in spans:
        digits = [at for at in range(start, end) if whole[at].isdigit()]
        for at in digits[:-4]:
            piece = bisect_right(starts, at) - 1
            out[piece][at - starts[piece]] = "X"
    return ["".join(chars) for chars in out], len(spans)


def _mask_across_blocks(pages: Sequence[ExtractedPage]) -> tuple[list[ExtractedPage], int]:
    texts: list[str] = []
    joins: list[str] = []
    for page in pages:
        for block in page.blocks:
            if block.kind == "page_break":
                continue
            for i, cell in enumerate(block.table_header):
                texts.append(cell)
                joins.append("\n" if i == len(block.table_header) - 1 else TABLE_CELL_SEPARATOR)
            texts.append(block.text)
            joins.append("\n")
    masked, count = _mask_split_numbers(texts, joins)
    if not count:
        return list(pages), 0
    left = iter(masked)
    out: list[ExtractedPage] = []
    for page in pages:
        blocks: list[ExtractedBlock] = []
        for block in page.blocks:
            if block.kind == "page_break":
                blocks.append(block)
                continue
            header = tuple(next(left) for _ in block.table_header)
            blocks.append(replace(block, table_header=header, text=next(left)))
        out.append(replace(page, blocks=tuple(blocks)))
    return out, count


def clean_document(
    pages: Sequence[ExtractedPage],
    *,
    tenant_id: uuid.UUID,
    document_id: uuid.UUID,
    version_id: uuid.UUID,
    version_no: int,
    dominant_share: float,
) -> CleanResult:
    redact = Redactor()
    out_pages: list[ExtractedPage] = []
    for page in pages:
        blocks: list[ExtractedBlock] = []
        for block in page.blocks:
            if block.kind == "page_break":
                blocks.append(block)
                continue
            is_table = block.kind == "table"
            text = clean_text(block.text, redact, keep_lines=is_table)
            header = tuple(clean_text(c, redact) for c in block.table_header)
            if not text and not any(header):
                continue
            language = block.language or detect_language("\n".join([*header, text]), dominant_share)
            blocks.append(
                ExtractedBlock(
                    kind=block.kind,
                    text=text,
                    level=block.level,
                    language=language,
                    table_header=header,
                )
            )
        out_pages.append(
            ExtractedPage(
                page_no=page.page_no, blocks=tuple(blocks), ocr_confidence=page.ocr_confidence
            )
        )
    out_pages, split = _mask_across_blocks(out_pages)
    document = ExtractedDocument(
        tenant_id=tenant_id,
        document_id=document_id,
        version_id=version_id,
        version_no=version_no,
        pages=tuple(out_pages),
    )
    return CleanResult(document=document, redactions=redact.count + split)


__all__ = ["CleanResult", "Redactor", "clean_document", "clean_text"]
