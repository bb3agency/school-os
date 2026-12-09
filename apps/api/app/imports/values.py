"""Cell value conversion for imports (FR-IMP-003). Pure.

- Text: NFC, whitespace collapsed; whole-number floats (``1001.0``) become ``1001``.
- Dates: ``DD/MM/YYYY``, ``DD-MM-YYYY``, ``DD.MM.YYYY``, ``YYYY-MM-DD``, ``14-Mar-2012``,
  ``14th March 2012``, ``March 14, 2012``, ``14032012``, date cells (also with a time of day) and
  Excel serial numbers (1900 date system). Day-first is the
  Indian convention: a value such as ``03/04/2012`` is read as 3 April and flagged
  ``ambiguous_date`` unless the same column proves the order (some first part above 12).
  A two-digit year up to this year's is this century (``14.03.12`` is 2012) and flagged
  ``short_year``, because a child at school was not born in 1912; a later one (``14.03.89``) is
  refused (FR-FIT-013; lead decision D114, PO to confirm).
- Classes: codes, Roman/Arabic numbers, words and Telugu forms (``9``, ``IX``, ``9th``,
  ``Class 9``, ``9వ తరగతి``) and combined class-section cells (``9-A``, ``IX A``, ``9A``).
"""

from __future__ import annotations

import datetime as dt
import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Final

from app.imports.sheet import CellValue

EXCEL_EPOCH: Final = dt.date(1899, 12, 30)
SERIAL_MIN: Final = 10_000  # 1927-05-18: smaller numbers are not dates of birth/admission
SERIAL_MAX: Final = 73_050  # 2099-12-31
_NUMERIC_DATE_RE: Final = re.compile(r"^(\d{1,4})[/.\-\s](\d{1,2})[/.\-\s](\d{1,4})$")
_MONTH_FIRST_RE: Final = re.compile(r"^([^\W\d_]{3,9})[\s\-/.]+(\d{1,2})[\s\-/.]+(\d{2,4})$")
_ORDINAL_RE: Final = re.compile(r"(?<=\d)\s*(?:st|nd|rd|th)\b", re.IGNORECASE)
_MIDNIGHT_RE: Final = re.compile(r"[T\s]+0?0:00(?::00(?:\.0+)?)?(?:\s*AM)?$", re.IGNORECASE)
_AROUND_SEPARATOR_RE: Final = re.compile(r"\s*([/.\-])\s*")
_RUN_TOGETHER_RE: Final = re.compile(r"^(\d{2})(\d{2})(\d{4})$")
_TEXT_MONTH_RE: Final = re.compile(r"^(\d{1,2})[\s\-/.]+([^\d\s\-/.,]+)[\s\-/.,]+(\d{2,4})$")
_WS_RE: Final = re.compile(r"\s+")
# Unicode Bidi_Control, the characters typed text may not carry either
# (``core.middleware.BIDI_CONTROLS``; this module stays pure, a test keeps the two equal): a cell
# "A-1<RLO>21" reads "A-112" in the register (FR-QA5-184).
BIDI_CONTROLS: Final = frozenset(
    "\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069"
)
_CONTROL_RE: Final = re.compile(
    "[\\x00-\\x08\\x0b\\x0c\\x0e-\\x1f\\x7f" + "".join(sorted(BIDI_CONTROLS)) + "]"
)
_MONTHS: Final = {
    name: i
    for i, names in enumerate(
        (
            ("jan", "january"),
            ("feb", "february"),
            ("mar", "march"),
            ("apr", "april"),
            ("may",),
            ("jun", "june"),
            ("jul", "july"),
            ("aug", "august"),
            ("sep", "sept", "september"),
            ("oct", "october"),
            ("nov", "november"),
            ("dec", "december"),
        ),
        start=1,
    )
    for name in names
}


def clean_text(value: str) -> str:
    return _WS_RE.sub(" ", unicodedata.normalize("NFC", value)).strip()


def has_control_chars(value: str) -> bool:
    return _CONTROL_RE.search(value) is not None


def cell_text(value: CellValue) -> str | None:  # noqa: PLR0911  - one early return per input shape keeps the table-driven rules readable
    """The cell as display text (``None`` when empty)."""
    if value is None:
        return None
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, dt.datetime):
        return value.date().isoformat() if value.time() == dt.time() else value.isoformat()
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return repr(value)
    text = clean_text(str(value))
    return text or None


# --- dates ----------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class DateResult:
    value: dt.date | None
    error: str | None = None
    ambiguous: bool = False
    short_year: bool = False  # written with two digits and read as this century
    swapped: bool = False  # Excel may have changed day and month (FR-QA5-027)


def _serial(number: float) -> dt.date | None:
    if not SERIAL_MIN <= number <= SERIAL_MAX or not float(number).is_integer():
        return None
    return EXCEL_EPOCH + dt.timedelta(days=int(number))


def _date_text(value: str) -> str:
    """The date as a person would copy it: without the quote that kept it as text, the time of day
    Excel added, "th" and spaces around the strokes."""
    text = clean_text(value).strip("'\u2019` ").rstrip(". ")
    text = _MIDNIGHT_RE.sub("", text).replace(",", " ").replace("\\", "/")
    text = _AROUND_SEPARATOR_RE.sub(r"\1", _ORDINAL_RE.sub("", text))
    return _RUN_TOGETHER_RE.sub(r"\1/\2/\3", _WS_RE.sub(" ", text).strip())


def _full_year(text: str, today: dt.date | None) -> int | None:
    """``None`` when the century would be a guess."""
    if len(text) == 4:
        return int(text)
    if len(text) != 2 or today is None or int(text) > today.year % 100:
        return None
    return today.year - today.year % 100 + int(text)


def _named_month(text: str) -> tuple[str, int, str] | None:
    """(day, month number, year) of ``14 March 2012`` or ``March 14 2012``."""
    match = _TEXT_MONTH_RE.match(text)
    if match is not None:
        day, month, year = match.groups()
    else:
        match = _MONTH_FIRST_RE.match(text)
        if match is None:
            return None
        month, day, year = match.groups()
    number = _MONTHS.get(month.casefold().rstrip("."))
    return (day, number, year) if number is not None else None


def swapped_by_excel(values: Iterable[CellValue]) -> bool:
    """A column where Excel may have changed the day and the month of its real date cells
    (FR-QA5-027). Excel set to the American order turns a typed 03/04/2012 into 4 March and leaves
    14/03/2012 as text: then the column has day-first text with days above 12, and no real date
    with a day above 12."""
    text_day_first = False
    cells = 0
    for value in values:
        if isinstance(value, dt.date):
            if value.day > 12:
                return False
            cells += 1
        else:
            parts = numeric_parts(value)
            text_day_first = text_day_first or (parts is not None and parts[0] > 12 >= parts[1])
    return text_day_first and cells > 0


def numeric_parts(value: CellValue) -> tuple[int, int] | None:
    """(first, second) of a numeric ``a/b/yyyy`` text date, for column-level order evidence."""
    if not isinstance(value, str):
        return None
    match = _NUMERIC_DATE_RE.match(_date_text(value))
    if match is None or len(match.group(1)) == 4:
        return None
    return int(match.group(1)), int(match.group(2))


def day_first_proven(values: Iterable[CellValue]) -> bool:
    """True when some value in the column can only be day-first (first part above 12)."""
    for value in values:
        parts = numeric_parts(value)
        if parts is not None and parts[0] > 12 >= parts[1]:
            return True
    return False


def _safe_date(year: int, month: int, day: int) -> dt.date | None:
    try:
        return dt.date(year, month, day)
    except ValueError:
        return None


def parse_date(  # noqa: PLR0911, PLR0912  - one early return per input shape keeps the table-driven rules readable
    value: CellValue,
    *,
    day_first_proven: bool = False,
    today: dt.date | None = None,
    maybe_swapped: bool = False,
) -> DateResult:
    """``today`` settles the century of a two-digit year; without it such a year is refused.
    ``maybe_swapped`` (:func:`swapped_by_excel`): a real date cell of this column is kept as it is
    and flagged for the person who checks."""
    if value is None:
        return DateResult(None, "missing")
    if isinstance(value, dt.date):  # a datetime too
        found = value.date() if isinstance(value, dt.datetime) else value
        return DateResult(found, swapped=maybe_swapped and found.day != found.month)
    if isinstance(value, bool):
        return DateResult(None, "invalid_date")
    if isinstance(value, int | float):
        serial = _serial(float(value))
        if serial is not None:
            return DateResult(serial)
        value = str(int(value)) if float(value).is_integer() else ""
    text = _date_text(str(value))
    if text.isdecimal() and len(text) == 5:  # isdigit() also passes superscripts
        serial = _serial(float(text))
        return DateResult(serial) if serial else DateResult(None, "invalid_date")
    match = _NUMERIC_DATE_RE.match(text)
    if match is not None:
        a, b, c = match.groups()
        if len(a) == 4:  # YYYY-MM-DD
            parsed = _safe_date(int(a), int(b), int(c))
            return DateResult(parsed) if parsed else DateResult(None, "invalid_date")
        year = _full_year(c, today)
        if year is None:
            return DateResult(None, "year_needs_four_digits")
        day, month = int(a), int(b)
        parsed = _safe_date(year, month, day)
        if parsed is None:
            return DateResult(None, "invalid_date")
        ambiguous = day != month and day <= 12 and month <= 12 and not day_first_proven
        return DateResult(parsed, ambiguous=ambiguous, short_year=len(c) == 2)
    named = _named_month(text)
    if named is None:
        return DateResult(None, "invalid_date")
    day_s, month, year_s = named
    year = _full_year(year_s, today)
    if year is None:
        return DateResult(None, "year_needs_four_digits")
    parsed = _safe_date(year, month, int(day_s))
    if parsed is None:
        return DateResult(None, "invalid_date")
    return DateResult(parsed, short_year=len(year_s) == 2)


# --- enums ----------------------------------------------------------------------------------------


_ENUM_PUNCT_RE: Final = re.compile(r"[\s.,:;()\[\]'\"`\u2018\u2019/_\-\u2010-\u2015]+")


def _enum_key(text: str) -> str:
    """The choice without its punctuation: "B.C.-B", "BC(B)" and "BC - B" are one. Not where a sign
    is the whole difference ("A+", "A-", "A -ve")."""
    folded = clean_text(text).casefold()
    if "+" in folded or re.search(r"[-\u2010-\u2015]\s*(?:ve)?$", folded):
        return folded
    return _ENUM_PUNCT_RE.sub("", folded)


def enum_lookup(
    allowed: Sequence[str], synonyms: Mapping[str, Sequence[str]] | None
) -> dict[str, str]:
    """Cell text -> allowed enum value; read it with :func:`enum_value`."""
    words = [(v, v) for v in allowed]
    words += [(w, v) for v, ws in (synonyms or {}).items() if v in allowed for w in ws]
    out: dict[str, str] = {}
    for word, value in words:
        out.setdefault(clean_text(word).casefold(), value)
    for word, value in words:
        out.setdefault(_enum_key(word), value)
    return out


def enum_value(lookup: Mapping[str, str], text: str) -> str | None:
    return lookup.get(clean_text(text).casefold()) or lookup.get(_enum_key(text))


# --- classes and sections -------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ClassInfo:
    id: str
    code: str
    display_en: str
    display_te: str


_CLASS_ORDINAL_RE: Final = re.compile(r"\b([ivx]+|\d{1,2})\s*(?:st|nd|rd|th)\b")


def _token(text: str) -> str:
    """Punctuation, brackets and quotes are no part of a class ("L.K.G.", "9 'A'", "X (EM)"), nor
    is the ending of "IXth"."""
    token = re.sub(r"[.\-_/:()\[\]'\"\u2018\u2019]+", " ", clean_text(text).casefold())
    return " ".join(_CLASS_ORDINAL_RE.sub(r"\1 ", token).split())


class ClassResolver:
    """Resolve class cells to a class id, and class-section cells to (class id, section name)."""

    def __init__(
        self,
        classes: Sequence[ClassInfo],
        aliases: Mapping[str, Sequence[str]],
        noise_words: Sequence[str],
        section_noise_words: Sequence[str] = (),
    ) -> None:
        self._noise = {_token(w) for w in noise_words}
        self._section_noise = {_token(w) for w in section_noise_words}
        self._lookup: dict[str, str] = {}
        for klass in classes:
            keys = {klass.code, klass.display_en, klass.display_te}
            keys.update(aliases.get(klass.code.upper(), ()))
            for key in keys:
                token = self._strip_noise(_token(key))
                if token:
                    self._lookup.setdefault(token, klass.id)
                    self._lookup.setdefault(token.replace(" ", ""), klass.id)

    def _strip_noise(self, token: str) -> str:
        words = [w for w in token.split() if w not in self._noise]
        return " ".join(words)

    def resolve_class(self, text: str) -> str | None:
        token = self._strip_noise(_token(text))
        if not token:
            return None
        return self._lookup.get(token) or self._lookup.get(token.replace(" ", ""))

    def section_name(self, text: str) -> str:
        """``Sec A``, ``A Section`` and ``'A'`` are section ``a``; "" when nothing is written."""
        words = _token(text).split()
        return " ".join(w for w in words if w not in self._section_noise) or " ".join(words)

    def resolve_class_section(self, text: str) -> tuple[str, str] | None:
        """``9-A`` / ``IX A`` / ``9A`` / ``Class 9 - A`` / ``IX Sec A`` -> (class id, section)."""
        words = self._strip_noise(_token(text)).split()
        token = " ".join(w for w in words if w not in self._section_noise)
        if not token:
            return None
        parts = token.split()
        if len(parts) >= 2:
            klass = self.resolve_class(" ".join(parts[:-1]))
            if klass is not None:
                return klass, parts[-1].upper()
        compact = token.replace(" ", "")
        # Longest class prefix first ("12a" -> XII + A, not I + "2A").
        for cut in range(len(compact) - 1, 0, -1):
            klass = self._lookup.get(compact[:cut])
            if klass is not None:
                return klass, compact[cut:].upper()
        return None


__all__ = [
    "ClassInfo",
    "ClassResolver",
    "DateResult",
    "cell_text",
    "clean_text",
    "day_first_proven",
    "enum_lookup",
    "enum_value",
    "has_control_chars",
    "numeric_parts",
    "parse_date",
    "swapped_by_excel",
]
