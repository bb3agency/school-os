"""Cleaning and mandatory Aadhaar redaction (docs/06 §4.3; invariant 4, PRV-013).

Every block of raw extracted text goes through here before it is stored, indexed, logged,
chunked or embedded: Unicode NFC, control and format characters removed (ZWJ/ZWNJ kept: Telugu
needs them), words hyphenated across line breaks re-joined, whitespace collapsed (so a number
wrapped over two lines is seen as one run by the redactor), then ``core.redaction.mask_aadhaar``
(12-digit Verhoeff-valid sequences, or near an Aadhaar keyword, become ``XXXX XXXX 1234``). Table
rows keep one row per line. A number that starts in one block and ends in the next (a page break,
a paragraph per line, a table cell and the text after it) is masked too, whatever chunk each half
lands in; so is one split around a repeated page header or footer, and one wrapped down one column
of a table. Blocks without a declared language get one by script.
"""

from __future__ import annotations

import re
import unicodedata
import uuid
from bisect import bisect_right
from collections import Counter
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, replace
from itertools import pairwise
from typing import Final

from app.core.redaction import (
    NUMBER_RUN_CHARACTER,
    find_aadhaar,
    mask_aadhaar,
    verhoeff_valid,
)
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


# --- numbers split around page furniture or down a table column (FR-KB-135, FR-KB-136) ----------

_EDGE_LINES: Final = 5
"""Lines at the top and bottom of a page that may be a repeated header or footer."""
_PAGE_NUMBER: Final = re.compile(
    r"(?:page|p\.?|pg\.?)?[\s\-\u2013\u2014]*\d{1,3}"
    r"(?:\s*(?:/|of)\s*\d{1,3})?[\s\-\u2013\u2014]*",
    re.IGNORECASE,
)
_WRAPPED: Final = frozenset({(4, 4, 4), (4, 8), (8, 4)})
"""How a printed number (4-4-4) breaks over lines."""
_MOST_PARTS: Final = max(len(shape) for shape in _WRAPPED)
_LAST_NUMBERS: Final = re.compile(r"(?<!\d)\d{4}(?:[\s\-]?\d{4})?\Z")
_FIRST_NUMBERS: Final = re.compile(r"\d{4}(?:[\s\-]?\d{4})?(?!\d)")

_Place = tuple[int, int, int]


def _digits(text: str) -> str:
    return "".join(ch for ch in text if ch.isdecimal())


def _is_split_number(parts: Sequence[str]) -> bool:
    """Whether ``parts`` (digits in reading order) are one Aadhaar number: 4-4-4 broken between
    groups, starting 2-9 (no Aadhaar number starts with 0 or 1), Verhoeff-valid."""
    digits = "".join(parts)
    return (
        tuple(len(p) for p in parts) in _WRAPPED
        and unicodedata.digit(digits[0]) > 1
        and verhoeff_valid(digits)
    )


@dataclass(frozen=True, slots=True)
class _Line:
    block: int
    start: int
    text: str

    @property
    def shape(self) -> str:
        """The line with its numbers left out: a header's page number and date change."""
        return re.sub(r"\d+", "#", " ".join(self.text.split())).casefold()


def _page_lines(page: ExtractedPage) -> list[_Line]:
    return [
        _Line(at, found.start(), found.group())
        for at, block in enumerate(page.blocks)
        if block.kind != "page_break"
        for found in re.finditer(r"[^\r\n]+", block.text)
        if found.group().strip()
    ]


def _repeated(pages: Sequence[Sequence[_Line]], *, top: bool) -> frozenset[str]:
    """Shapes of the lines found at this edge of more than one page. A line without letters is
    never furniture by repetition: it may be a part of the number itself."""
    seen: Counter[str] = Counter()
    for lines in pages:
        edge = lines[:_EDGE_LINES] if top else lines[-_EDGE_LINES:]
        seen.update({line.shape for line in edge})
    return frozenset(s for s, n in seen.items() if n > 1 and any(c.isalpha() for c in s))


def _past_furniture(lines: Sequence[_Line], repeated: frozenset[str]) -> Iterator[_Line]:
    """``lines`` (from the edge of the page inwards) up to the first line that is neither a
    repeated header or footer line nor a page number."""
    for line in lines[: _EDGE_LINES + 1]:
        yield line
        if line.shape not in repeated and not _PAGE_NUMBER.fullmatch(line.text.strip()):
            return


def _split_over(
    before: Sequence[_Line],
    after: Sequence[_Line],
    headers: frozenset[str],
    footers: frozenset[str],
) -> tuple[tuple[_Line, int, int], tuple[_Line, int, int]] | None:
    """The two halves of a number split over two pages, as places in their lines."""
    for last in _past_furniture(before[::-1], footers):
        tail = _LAST_NUMBERS.search(last.text.rstrip())
        if tail is None:
            continue
        for first in _past_furniture(after, headers):
            head = _FIRST_NUMBERS.match(first.text, len(first.text) - len(first.text.lstrip()))
            if head is not None and _is_split_number((_digits(tail[0]), _digits(head[0]))):
                return (last, *tail.span()), (first, *head.span())
    return None


def _mask_around_furniture(pages: Sequence[ExtractedPage]) -> tuple[list[ExtractedPage], int]:
    """Mask a number that breaks at the end of a page and goes on under the next page's header:
    footer, page number and header stand between its halves in the extracted text."""
    lines = [_page_lines(page) for page in pages]
    headers, footers = _repeated(lines, top=True), _repeated(lines, top=False)
    out = list(pages)
    count = 0
    with_text = [i for i, page_lines in enumerate(lines) if page_lines]
    for one, two in pairwise(with_text):
        halves = _split_over(lines[one], lines[two], headers, footers)
        if halves is None:
            continue
        count += 1
        left = 8  # the last four digits stay
        for at, (line, start, end) in zip((one, two), halves, strict=True):
            blocks = list(out[at].blocks)
            chars = list(blocks[line.block].text)
            for i in range(line.start + start, line.start + end):
                if chars[i].isdecimal() and left:
                    chars[i] = "X"
                    left -= 1
            blocks[line.block] = replace(blocks[line.block], text="".join(chars))
            out[at] = replace(out[at], blocks=tuple(blocks))
    return out, count


def _wrapped_cells(rows: Sequence[Sequence[str]], top: int, column: int) -> list[_Place] | None:
    """``(row, start, end)`` of the parts of one number that starts at ``rows[top][column]``."""
    tail = _LAST_NUMBERS.search(rows[top][column].rstrip())
    if tail is None:
        return None
    places = [(top, *tail.span())]
    parts = [_digits(tail[0])]
    for row in range(top + 1, len(rows)):
        cells = rows[row]
        if column >= len(cells) or any(c.strip() for i, c in enumerate(cells) if i != column):
            break
        cell = cells[column]
        head = _FIRST_NUMBERS.match(cell, len(cell) - len(cell.lstrip()))
        if head is None:
            break
        if len(parts) == _MOST_PARTS:
            return None  # a column of numbers, read no further (one look per row, not per pair)
        places.append((row, *head.span()))
        parts.append(_digits(head[0]))
        if cell[head.end() :].strip():
            break  # text follows the number: it ends here
    # All the parts and nothing more: a longer column of numbers is not one number.
    return places if _is_split_number(parts) else None


def _mask_down_columns(block: ExtractedBlock) -> tuple[ExtractedBlock, int]:
    """Mask a number wrapped down one column: its next groups stand in the same column of the
    rows below, which are otherwise empty (how a cell that did not fit is continued). A register,
    where every row has its own name or number, is never read downwards."""
    if block.kind != "table":
        return block, 0
    rows = [list(block.table_header)] if block.table_header else []
    rows += [line.split("|") for line in block.text.split("\n")]
    count = 0
    for top in range(len(rows) - 1):
        for column in range(len(rows[top])):
            places = _wrapped_cells(rows, top, column)
            if places is None:
                continue
            count += 1
            left = 8
            for row, start, end in places:
                cell = list(rows[row][column])
                for i in range(start, end):
                    if cell[i].isdecimal() and left:
                        cell[i] = "X"
                        left -= 1
                rows[row][column] = "".join(cell)
    if not count:
        return block, 0
    header = tuple(rows.pop(0)) if block.table_header else ()
    text = "\n".join("|".join(row) for row in rows)
    return replace(block, table_header=header, text=text), count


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
    # Before the lines of a paragraph are joined: furniture and rows are found by line.
    pages, wrapped = _mask_around_furniture(pages)
    for page in pages:
        blocks: list[ExtractedBlock] = []
        for raw in page.blocks:
            if raw.kind == "page_break":
                blocks.append(raw)
                continue
            block, down = _mask_down_columns(raw)
            wrapped += down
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
    return CleanResult(document=document, redactions=redact.count + split + wrapped)


__all__ = ["CleanResult", "Redactor", "clean_document", "clean_text"]
