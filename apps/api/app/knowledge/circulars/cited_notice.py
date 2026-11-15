"""Cited parent-notice drafts: request text, schema and validation ("Draft with AI";
FR-KB-108..FR-KB-117; docs/06 §10.6; D89, lead default, PO to confirm).

The office presses "Draft with AI" in the notice editor. The model gets exactly:

- the school's name (in the system prompt);
- numbered passages of ONE source: a circular's indexed (Aadhaar-masked) passages, or a staff
  brief cut into paragraphs (refused upstream when it holds phone numbers, emails or
  Aadhaar-like numbers, FR-NOTICE-002), each passage masked again here (invariant 4);
- whether a WhatsApp line is wanted, and its length limit.

There is no parameter for a student, guardian or any record field (FR-KB-110): the builder
cannot send one.

The model writes ``body_en`` with ``[n]`` markers after each sentence. :func:`validate` applies
the Ask rules (docs/06 §9 rules 1-3, ``app.knowledge.sentences``) per sentence:

1. a marker that names no passage of this request is dropped;
2. every date the sentence writes (any format :mod:`.dates` reads) must be a date its cited
   passages write (same day and month; the year too when both write one), and every other
   number (amounts, times, classes, counts) must be written in its cited passages; else the
   sentence loses its citations;
3. a factual sentence without a valid citation is dropped; greetings and closings with no fact
   (``courtesy_phrases``) are kept uncited; a sentence in Telugu script is dropped (English
   first, ADR-0036);
4. when more than ``max_uncited_factual_fraction`` of the factual sentences were dropped, or
   none is left, the draft lost its core: :class:`DraftUnsupported` (nothing is shown).

The title and the WhatsApp line carry no markers: each must write only dates and numbers that
some passage writes, else it comes back empty for staff to write. Every value is redacted
(phones, emails, Aadhaar numbers), loses links and HTML tags, and is cut to its limit.

Pure: no database, web, network or gateway.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, Literal

from app.core.redaction import redact
from app.knowledge.circulars.dates import DateMention, find_dates
from app.knowledge.circulars.reading import Passage, PassageCitation, strip_links
from app.knowledge.config.circulars import CitedNoticeConfig
from app.knowledge.config.llm import SentenceRules
from app.knowledge.sentences import Sentence, body, is_factual, split_sentences

SCHEMA_TAG: Final = "sos:parent_notice_cited.v1"
BRIEF_SOURCE: Final = "brief"
"""``source`` of a brief paragraph (it is not a stored document: nothing to open)."""

SCHEMA: Final[dict[str, Any]] = {
    "type": "object",
    "description": SCHEMA_TAG,
    "additionalProperties": False,
    "required": ["title_en", "body_en", "whatsapp_title"],
    "properties": {
        "title_en": {"type": "string", "description": "Short English title, no markers"},
        "body_en": {
            "type": "string",
            "description": "English notice; after every sentence the [n] of its passages",
        },
        "whatsapp_title": {
            "type": "string",
            "description": "One short WhatsApp line when wanted, else empty",
        },
    },
}

_TELUGU: Final = re.compile(r"[ఀ-౿]")
_MARKER: Final = re.compile(r"\[\s*(\d{1,3}(?:\s*[,;]\s*\d{1,3})*)\s*\]")
_STRAY_MARKER: Final = re.compile(r"\[\s*\d{0,3}(?:\s*[,;]\s*\d{0,3})*\s*\]")
_LEADING_PUNCT: Final = re.compile(r"^[.,;:!?।)\]]+")
_DIGITS: Final = re.compile(r"\d+(?:,\d{2,3})*")
_ROMAN: Final = re.compile(r"\b(XII|XI|X|IX|VIII|VII|VI|V|IV|III|II|I)\b")
_ROMAN_VALUES: Final = {
    "I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6,
    "VII": 7, "VIII": 8, "IX": 9, "X": 10, "XI": 11, "XII": 12,
}  # fmt: skip
_WORD: Final = re.compile(r"[^\W_]+", re.UNICODE)
_SPACES: Final = re.compile(r"[ \t\u00a0]+")
_BLANK: Final = re.compile(r"\n{3,}")
_END_PUNCT: Final = " .,;:!?…।॥"


class DraftUnsupported(Exception):
    """The passages do not support a notice (too many sentences dropped, or none left)."""

    code = "notice_draft_unsupported"


@dataclass(frozen=True, slots=True)
class CitedNoticeSource:
    """What one draft is written from. No student field exists here (FR-KB-110)."""

    kind: Literal["circular", "brief"]
    school_name: str
    passages: tuple[Passage, ...]
    title: str = ""
    """The circular's title (shown to the model as a hint); empty for a brief."""
    whatsapp: bool = False
    """Also write the short WhatsApp line (the ``school_notice`` template's notice title)."""


@dataclass(frozen=True, slots=True)
class CitedSentence:
    text: str
    citations: tuple[PassageCitation, ...]
    """Empty only for a greeting or closing that states no fact."""


@dataclass(frozen=True, slots=True)
class CitedNoticeDraft:
    title_en: str
    """Empty when the model's title wrote a date or number no passage writes."""
    body_en: str
    """The kept sentences, markers removed (what fills the editor)."""
    sentences: tuple[CitedSentence, ...]
    whatsapp_title: str | None
    """None when not asked for, or when the model's line was unsupported or empty."""
    dropped_sentences: int
    """Factual sentences left out because no valid citation supported them."""
    dropped_markers: int
    """Markers that named no passage of this request, or were not supported by it."""

    @property
    def citation_count(self) -> int:
        return sum(len(s.citations) for s in self.sentences)


def brief_passages(text: str, config: CitedNoticeConfig) -> tuple[Passage, ...]:
    """A staff brief as numbered passages: one per paragraph (blank line or line break), at most
    ``max_brief_paragraphs``, cut to ``max_brief_chars`` in all."""
    tidy = _tidy(text)[: config.max_brief_chars]
    parts = [p.strip() for p in re.split(r"\n+", tidy) if p.strip()]
    return tuple(
        Passage(number=i, chunk_no=i, page=None, source=BRIEF_SOURCE, text=part)
        for i, part in enumerate(parts[: config.max_brief_paragraphs], start=1)
    )


def _tidy(text: str) -> str:
    lines = [
        _SPACES.sub(" ", line).strip() for line in unicodedata.normalize("NFC", text).split("\n")
    ]
    return _BLANK.sub("\n\n", "\n".join(lines)).strip()


def _one_line(text: str) -> str:
    return " ".join(redact(unicodedata.normalize("NFC", text)).split())


def build_request(source: CitedNoticeSource, config: CitedNoticeConfig) -> str:
    """The user message: the source kind, the circular's title, whether the WhatsApp line is
    wanted and the numbered passages (masked again; invariant 4), within ``max_input_chars``."""
    kind = (
        "a circular received by the school"
        if source.kind == "circular"
        else "a brief written by school staff"
    )
    head = f"Source: {kind}.\n"
    if source.kind == "circular":
        head += f"Title: {_one_line(source.title) or '(none)'}\n"
    head += f"WhatsApp line: {'wanted' if source.whatsapp else 'not wanted'}\n\nPassages:\n"
    budget = config.max_input_chars - len(head)
    lines: list[str] = []
    for passage in source.passages[: config.max_passages]:
        line = f"[{passage.number}] {_one_line(passage.text)}\n"
        if len(line) > budget:
            break
        budget -= len(line)
        lines.append(line)
    return head + "".join(lines)


def sent_passages(source: CitedNoticeSource, config: CitedNoticeConfig) -> tuple[Passage, ...]:
    """The passages :func:`build_request` put in the message (the only ones a marker may cite)."""
    request = build_request(source, config)
    sent = {int(m.group(1)) for m in re.finditer(r"^\[(\d+)\] ", request, re.MULTILINE)}
    return tuple(p for p in source.passages if p.number in sent)


# --- figures ---------------------------------------------------------------------------------


def numbers_in(text: str, *, roman: bool = False) -> frozenset[int]:
    """Numbers written in ``text`` (Indian grouping ``1,25,000`` read as one; any digits)."""
    found: set[int] = set()
    for match in _DIGITS.finditer(unicodedata.normalize("NFKC", text)):
        try:
            found.add(int(match.group(0).replace(",", "")))
        except ValueError:
            continue
    if roman:
        found.update(_ROMAN_VALUES[m.group(1)] for m in _ROMAN.finditer(text))
    return frozenset(found)


def _without_dates(text: str, mentions: Sequence[DateMention]) -> str:
    out, pos = [], 0
    for m in mentions:
        out.append(text[pos : m.start])
        out.append(" ")
        pos = m.end
    out.append(text[pos:])
    return "".join(out)


def _same_date(claim: DateMention, written: DateMention) -> bool:
    if (claim.day, claim.month) != (written.day, written.month):
        return False
    return claim.year is None or written.year is None or claim.year == written.year


def figures_supported(text: str, sources: Sequence[str]) -> bool:
    """Every date ``text`` writes is a date one of ``sources`` writes, and every other number it
    writes is written in them (a date's day, month and year count as written numbers)."""
    claims = find_dates(text)
    written = [m for s in sources for m in find_dates(s)]
    if not all(any(_same_date(c, w) for w in written) for c in claims):
        return False
    available = frozenset().union(*(numbers_in(s, roman=True) for s in sources))
    return numbers_in(_without_dates(text, claims)) <= available


# --- validation ------------------------------------------------------------------------------


def _pieces(text: str) -> list[tuple[str, list[int]]]:
    """Text pieces, each with the marker numbers written right after it ("[2][5]" is one
    group); punctuation written after a marker belongs to the cited piece."""
    pieces: list[tuple[str, list[int]]] = []
    pos = 0
    for match in _MARKER.finditer(text):
        before = text[pos : match.start()]
        numbers = [int(n) for n in re.split(r"\s*[,;]\s*", match.group(1).strip())]
        if pieces and not before.strip() and pieces[-1][1]:
            pieces[-1][1].extend(numbers)
        else:
            pieces.append((before, numbers))
        pos = match.end()
    pieces.append((text[pos:], []))
    fixed: list[tuple[str, list[int]]] = []
    for piece, numbers in pieces:
        rest = piece
        if fixed and fixed[-1][1]:
            punct = _LEADING_PUNCT.match(piece)
            if punct:
                prev, prev_numbers = fixed[-1]
                fixed[-1] = (prev.rstrip() + punct.group(0), prev_numbers)
                rest = piece[punct.end() :]
        fixed.append((rest, numbers))
    return fixed


@dataclass(frozen=True, slots=True)
class _Claim:
    sentence: Sentence
    numbers: tuple[int, ...]
    new_paragraph: bool


def _claims(text: str, rules: SentenceRules) -> list[_Claim]:
    """Each sentence with the markers that end it: a marker cites only the sentence it ends."""
    out: list[_Claim] = []
    for piece, numbers in _pieces(text):
        found = split_sentences(piece, rules)
        for i, sentence in enumerate(found):
            gap = piece[: sentence.start] if i == 0 else piece[found[i - 1].end : sentence.start]
            out.append(
                _Claim(
                    sentence=sentence,
                    numbers=tuple(numbers) if i == len(found) - 1 else (),
                    new_paragraph="\n\n" in gap,
                )
            )
    return out


def _words(text: str) -> set[str]:
    return {w.casefold() for w in _WORD.findall(unicodedata.normalize("NFC", text))}


def _quote(claim: str, passage: str, limit: int, rules: SentenceRules) -> str:
    """The passage sentence that supports ``claim``: the first one writing all of its figures,
    else the one sharing most words with it; cut to ``limit`` characters."""
    parts = [s.text for s in split_sentences(passage, rules) if s.text.strip()] or [passage]
    figured = [p for p in parts if figures_supported(claim, [p])]
    if numbers_in(claim) and figured:
        best = figured[0]
    else:
        target = _words(claim)
        best = max(parts, key=lambda p: len(target & _words(p)))
    best = " ".join(best.split())
    return best if len(best) <= limit else best[: limit - 1].rstrip() + "…"


def _courtesy(sentence: Sentence, config: CitedNoticeConfig) -> bool:
    folded = unicodedata.normalize("NFC", body(sentence)).casefold().strip(_END_PUNCT)
    return folded in config.courtesy_phrases


def _clean(value: object) -> str:
    if not isinstance(value, str):
        return ""
    return _tidy(strip_links(redact(unicodedata.normalize("NFC", value))))


def _cut(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    window = text[:limit]
    head = window.rsplit(" ", 1)[0] if " " in window else ""
    return (head.rstrip(" ,;:") or window[: limit - 1]) + "…"


def _short_line(
    value: object, sources: Sequence[str], limit: int, *, markers_ok: bool = False
) -> str:
    text = " ".join(_clean(value).split())
    if not markers_ok:
        text = " ".join(_STRAY_MARKER.sub(" ", text).split())
    if not text or _TELUGU.search(text) or not figures_supported(text, sources):
        return ""
    return _cut(text, limit)


def validate(
    raw: Mapping[str, object],
    passages: Sequence[Passage],
    config: CitedNoticeConfig,
    rules: SentenceRules,
    *,
    whatsapp: bool,
) -> CitedNoticeDraft:
    """The draft as staff see it (module docstring). ``passages``: those sent in THIS request
    (:func:`sent_passages`). Raises :class:`DraftUnsupported`."""
    by_number = {p.number: p for p in passages}
    texts = [p.text for p in passages]
    kept: list[tuple[CitedSentence, bool]] = []
    dropped = dropped_markers = factual = 0
    used_chars = used_words = 0
    for claim in _claims(_clean(raw.get("body_en")), rules):
        sentence = claim.sentence
        text = " ".join(_STRAY_MARKER.sub(" ", sentence.text).split())
        if not text:
            continue
        courtesy = _courtesy(sentence, config)
        needs_citation = is_factual(sentence, rules) and not courtesy
        cited = [by_number[n] for n in dict.fromkeys(claim.numbers) if n in by_number]
        dropped_markers += len(claim.numbers) - len(cited)
        if cited and not figures_supported(text, [p.text for p in cited]):
            dropped_markers += len(cited)
            cited = []
        if _TELUGU.search(text):
            if needs_citation:
                factual += 1
                dropped += 1
            continue
        if needs_citation:
            factual += 1
            if not cited:
                dropped += 1
                continue
        words = len(text.split())
        if used_chars + len(text) + 1 > config.max_body_chars or (
            used_words + words > config.max_body_words and kept
        ):
            break  # plain-language length: later sentences are left out
        used_chars += len(text) + 1
        used_words += words
        citations = tuple(
            PassageCitation(
                source=p.source,
                passage=p.number,
                chunk_no=p.chunk_no,
                page=p.page,
                quote=_quote(text, p.text, config.max_quote_chars, rules),
            )
            for p in cited
        )
        kept.append((CitedSentence(text=text, citations=citations), claim.new_paragraph))
    supported = sum(1 for s, _ in kept if s.citations)
    if not supported or (factual and dropped / factual > config.max_uncited_factual_fraction):
        raise DraftUnsupported()
    body_text = ""
    for shown, new_paragraph in kept:
        if body_text:
            body_text += "\n\n" if new_paragraph else " "
        body_text += shown.text
    title = _short_line(raw.get("title_en"), texts, config.max_title_chars)
    line = (
        _short_line(raw.get("whatsapp_title"), texts, config.whatsapp_title_max_chars)
        if whatsapp
        else ""
    )
    return CitedNoticeDraft(
        title_en=title,
        body_en=body_text,
        sentences=tuple(s for s, _ in kept),
        whatsapp_title=line or None,
        dropped_sentences=dropped,
        dropped_markers=dropped_markers,
    )


__all__ = [
    "BRIEF_SOURCE",
    "SCHEMA",
    "SCHEMA_TAG",
    "CitedNoticeDraft",
    "CitedNoticeSource",
    "CitedSentence",
    "DraftUnsupported",
    "brief_passages",
    "build_request",
    "figures_supported",
    "numbers_in",
    "sent_passages",
    "validate",
]
