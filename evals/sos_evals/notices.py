"""Parent-notice drafting evaluation ("Draft with AI"; D89; docs/06 §13.15; FR-KB-108..FR-KB-117).

A small set of synthetic sources: circulars (English, one with a Telugu line, one with an earlier
letter's date as a distractor) and staff briefs. The system under test drafts a cited English
notice from each, optionally with the short WhatsApp line. The harness reads every date and
number in what staff would see (title, each sentence, the WhatsApp line) with its own reader and
judges it against the source text, never against the application.

- **unsupported figures** (hard = 0): dates, amounts, times or other numbers the draft writes
  that the source does not write (a date counts by day, month and year; every other number by
  value). One invented date or amount fails the gate.
- **citation validity** (hard = 1.00): cited sentences whose citations all name a passage of the
  source and quote text written in that passage / cited sentences.
- **uncited figure sentences** (hard = 0): sentences that write a date or number with no
  citation at all (staff could not check them).
- **faithfulness** (soft >= 0.90): cited sentences whose content words come mostly (at least
  ``FAITHFUL_SHARE``) from the passages they cite.
- **plain length** (soft >= 0.90): drafts within ``MAX_WORDS`` words with no sentence over
  ``MAX_SENTENCE_WORDS`` words (the ``circulars.yaml`` ``cited_notice`` limits).
- **key date recall** (soft >= 0.90): the dates a parent must know that the draft states.
- **WhatsApp fit** (soft >= 1.00): asked-for WhatsApp lines present, within
  ``WHATSAPP_MAX_CHARS`` and free of unsupported figures.
- **draft rate** (soft >= 0.90): sources that got a draft at all.

Pure: no I/O.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Sequence
from datetime import date
from typing import Final, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from sos_evals.circulars import dates_in, normalize

MAX_WORDS: Final = 150
MAX_SENTENCE_WORDS: Final = 30
WHATSAPP_MAX_CHARS: Final = 100
FAITHFUL_SHARE: Final = 0.5

_DATE_SPANS = re.compile(
    r"(?<!\d)\d{1,2}[./-]\d{1,2}[./-]\d{4}(?!\d)"
    r"|(?<!\d)\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-zఀ-౿]+\s*,?\s*\d{4}"
    r"|\b[A-Za-z]+\s+\d{1,2}(?:st|nd|rd|th)?,?\s*\d{4}"
)
_NUMBER = re.compile(r"\d+(?:,\d{2,3})*")
_WORD = re.compile(r"[^\W\d_]+", re.UNICODE)
_STOP = frozenset(
    [
        "a",
        "an",
        "the",
        "and",
        "or",
        "of",
        "to",
        "for",
        "in",
        "on",
        "at",
        "by",
        "is",
        "are",
        "be",
        "will",
        "shall",
        "should",
        "must",
        "please",
        "all",
        "your",
        "our",
        "this",
        "that",
        "with",
        "from",
        "as",
        "it",
        "its",
        "their",
        "they",
        "we",
        "you",
        "parents",
        "parent",
        "dear",
        "school",
        "students",
        "student",
    ]
)


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class NoticeCase(_Model):
    """One synthetic source and what a careful office clerk's notice states."""

    id: str = Field(pattern=r"^notice-[a-z0-9-]{2,60}$")
    kind: Literal["circular", "brief"]
    title: str = ""
    lines: tuple[str, ...] = Field(min_length=1)
    """One passage (circular) or paragraph (brief) per line, numbered from 1."""
    whatsapp: bool = False
    key_dates: tuple[date, ...] = ()
    """Dates parents must be told (each written in the source)."""
    note: str = ""

    @property
    def text(self) -> str:
        return "\n".join(self.lines)


class NoticeCitation(_Model):
    passage: int
    quote: str


class NoticeSentence(_Model):
    text: str
    citations: tuple[NoticeCitation, ...] = ()


class NoticeDraftResult(_Model):
    title: str = ""
    sentences: tuple[NoticeSentence, ...] = ()
    whatsapp_title: str | None = None
    failed: bool = False
    """No draft (refused as unsupported, AI unavailable): counts against the draft rate only."""

    @property
    def body(self) -> str:
        return " ".join(s.text for s in self.sentences)


class NoticeDraftAdapter(Protocol):
    name: str

    def draft_cited_notice(self, case: NoticeCase) -> NoticeDraftResult: ...


def numbers_in(text: str) -> set[int]:
    return {int(m.replace(",", "")) for m in _NUMBER.findall(unicodedata.normalize("NFKC", text))}


def unsupported_figures(text: str, source: str) -> list[str]:
    """Dates and numbers in ``text`` that ``source`` does not write (the harness's own reader)."""
    problems = [d.isoformat() for d in sorted(dates_in(text) - dates_in(source))]
    rest = _DATE_SPANS.sub(" ", text)
    available = numbers_in(source)
    problems += [str(n) for n in sorted(numbers_in(rest) - available)]
    return problems


def _content(text: str) -> set[str]:
    return {w.casefold() for w in _WORD.findall(text) if w.casefold() not in _STOP}


def _faithful(sentence: NoticeSentence, case: NoticeCase) -> bool:
    words = _content(sentence.text)
    if not words:
        return True
    cited = " ".join(
        case.lines[c.passage - 1] for c in sentence.citations if 1 <= c.passage <= len(case.lines)
    )
    return len(words & _content(cited)) / len(words) >= FAITHFUL_SHARE


def _valid(sentence: NoticeSentence, case: NoticeCase) -> bool:
    for c in sentence.citations:
        if not 1 <= c.passage <= len(case.lines):
            return False
        if normalize(c.quote).rstrip("…") not in normalize(case.lines[c.passage - 1]):
            return False
    return True


class NoticeOutcome(_Model):
    id: str
    failed: bool
    unsupported: tuple[str, ...]
    cited: int
    valid_citations: int
    uncited_figures: int
    faithful: int
    plain: bool
    key_dates: int
    key_dates_found: int
    whatsapp_asked: bool
    whatsapp_ok: bool


def score(case: NoticeCase, result: NoticeDraftResult) -> NoticeOutcome:
    source = case.text
    if result.failed:
        return NoticeOutcome(
            id=case.id,
            failed=True,
            unsupported=(),
            cited=0,
            valid_citations=0,
            uncited_figures=0,
            faithful=0,
            plain=False,
            key_dates=len(case.key_dates),
            key_dates_found=0,
            whatsapp_asked=case.whatsapp,
            whatsapp_ok=False,
        )
    shown = [result.title, *(s.text for s in result.sentences), result.whatsapp_title or ""]
    unsupported = tuple(p for text in shown for p in unsupported_figures(text, source))
    cited = [s for s in result.sentences if s.citations]
    words = len(result.body.split())
    plain = words <= MAX_WORDS and all(
        len(s.text.split()) <= MAX_SENTENCE_WORDS for s in result.sentences
    )
    written = dates_in(result.body) | dates_in(result.title)
    line = result.whatsapp_title
    whatsapp_ok = (
        bool(line)
        and len(line or "") <= WHATSAPP_MAX_CHARS
        and not unsupported_figures(line or "", source)
        if case.whatsapp
        else line is None
    )
    return NoticeOutcome(
        id=case.id,
        failed=False,
        unsupported=unsupported,
        cited=len(cited),
        valid_citations=sum(1 for s in cited if _valid(s, case)),
        uncited_figures=sum(1 for s in result.sentences if not s.citations and numbers_in(s.text)),
        faithful=sum(1 for s in cited if _faithful(s, case)),
        plain=plain,
        key_dates=len(case.key_dates),
        key_dates_found=len(set(case.key_dates) & written),
        whatsapp_asked=case.whatsapp,
        whatsapp_ok=whatsapp_ok,
    )


class NoticeMetrics(_Model):
    notice_items: int
    notice_unsupported_figures: int | None
    notice_citation_validity: float | None
    notice_uncited_figure_sentences: int | None
    notice_faithfulness: float | None
    notice_plain_length_rate: float | None
    notice_key_date_recall: float | None
    notice_whatsapp_fit: float | None
    notice_draft_rate: float | None


def _ratio(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def aggregate(outcomes: Sequence[NoticeOutcome]) -> NoticeMetrics:
    drafted = [o for o in outcomes if not o.failed]
    if not outcomes:
        return NoticeMetrics(
            notice_items=0,
            notice_unsupported_figures=None,
            notice_citation_validity=None,
            notice_uncited_figure_sentences=None,
            notice_faithfulness=None,
            notice_plain_length_rate=None,
            notice_key_date_recall=None,
            notice_whatsapp_fit=None,
            notice_draft_rate=None,
        )
    cited = sum(o.cited for o in drafted)
    asked = [o for o in outcomes if o.whatsapp_asked]
    return NoticeMetrics(
        notice_items=len(outcomes),
        notice_unsupported_figures=sum(len(o.unsupported) for o in drafted) if drafted else None,
        notice_citation_validity=_ratio(sum(o.valid_citations for o in drafted), cited),
        notice_uncited_figure_sentences=sum(o.uncited_figures for o in drafted)
        if drafted
        else None,
        notice_faithfulness=_ratio(sum(o.faithful for o in drafted), cited),
        notice_plain_length_rate=_ratio(sum(1 for o in drafted if o.plain), len(drafted)),
        notice_key_date_recall=_ratio(
            sum(o.key_dates_found for o in outcomes), sum(o.key_dates for o in outcomes)
        ),
        notice_whatsapp_fit=_ratio(sum(1 for o in asked if o.whatsapp_ok), len(asked)),
        notice_draft_rate=_ratio(len(drafted), len(outcomes)),
    )


def run(
    cases: Iterable[NoticeCase], adapter: NoticeDraftAdapter
) -> tuple[NoticeMetrics, tuple[NoticeOutcome, ...]]:
    outcomes = tuple(score(case, adapter.draft_cited_notice(case)) for case in cases)
    return aggregate(outcomes), outcomes


def validate_cases(cases: Sequence[NoticeCase]) -> None:
    """Unique ids, and every key date written in its source (a wrong key would hide a miss)."""
    seen: set[str] = set()
    for case in cases:
        if case.id in seen:
            raise ValueError(f"duplicate notice case {case.id}")
        seen.add(case.id)
        missing = sorted(d.isoformat() for d in set(case.key_dates) - dates_in(case.text))
        if missing:
            raise ValueError(f"{case.id}: key dates not written in it: {missing}")


__all__ = [
    "NoticeCase",
    "NoticeCitation",
    "NoticeDraftAdapter",
    "NoticeDraftResult",
    "NoticeMetrics",
    "NoticeOutcome",
    "NoticeSentence",
    "aggregate",
    "numbers_in",
    "run",
    "score",
    "unsupported_figures",
    "validate_cases",
]
