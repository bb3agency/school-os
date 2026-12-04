"""Search query parsing (FR-STU-010, US-302). Pure functions; SQL lives in the repository.

A query such as ``"venkat sai 9b"`` is split into tokens:

- section tokens: a class number with a section letter (``9b``, ``9-B``, ``10a``) or a roman
  class code with a separator (``IX-B``, ``ix/b``, ``UKG-A``), also written as two words
  (``9 b``, ``IX A``; FR-QA5-035);
- class tokens: a bare class number 1-12 (``9``). Alone in the box it may also be an admission
  number, so the student holding exactly that number comes first (FR-FIT-003);
- admission-number tokens: anything else with a digit (``2019/0457``, ``45``). It matches the start
  of the number, or one of its parts without leading zeros: ``457`` finds ``2019/0457`` and
  ``0457/2019`` (FR-FIT-003, FR-QA5-035);
- everything else is part of the name text (English or Telugu script), matched against the
  student's names, parent names and village by trigram word similarity on comparison keys
  (Telugu is transliterated with ``core.textnorm``) and on phonetic keys: the whole text on one of
  them, or each word on any of them (``sai venkateswarlu``: the child and the father; FR-FIT-004).

A bare roman numeral (``V``, ``X``) is treated as a name token: it is also a common initial.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources
from typing import Any, Final

import yaml

from app.core.textnorm import comparison_key, phonetic_key

_ROMAN: Final[tuple[str, ...]] = (
    "I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII",
)  # fmt: skip
_SECTION_DIGIT_RE: Final = re.compile(r"^(1[0-2]|[1-9])[-/.]?([A-Za-z])$")
_SECTION_CODE_RE: Final = re.compile(
    r"^(XII|XI|X|IX|VIII|VII|VI|V|IV|III|II|I|NUR|LKG|UKG)[-/.]([A-Z])$", re.IGNORECASE
)
_CLASS_DIGIT_RE: Final = re.compile(r"^(1[0-2]|[1-9])$")
# "IX A" as two words. Not V or X alone: those are initials too ("V Sai").
_TWO_WORDS_RE: Final = re.compile(
    r"(?<![^\s,;])((?:1[0-2]|[1-9])|XII|XI|IX|VIII|VII|VI|IV|III|II|UKG|LKG|NUR)\s+([A-Z])"
    r"(?![^\s,;])",
    re.IGNORECASE,
)
_ADMISSION_RE: Final = re.compile(r"^[A-Za-z0-9][A-Za-z0-9/._-]{0,31}$")
_SPLIT_RE: Final = re.compile(r"[\s,;]+")
MAX_QUERY_LENGTH: Final = 200
MAX_TOKENS: Final = 12
# Words of one query that may each match another field; more words are one piece of text.
MAX_PARTS: Final = 5


@dataclass(frozen=True, slots=True)
class SearchConfig:
    name_threshold: float
    part_threshold: float
    part_weight: float
    parent_weight: float
    admission_exact_bonus: float
    max_offset: int


@lru_cache(maxsize=1)
def search_config() -> SearchConfig:
    raw: dict[str, Any] = yaml.safe_load(
        resources.files("app.students").joinpath("search.yaml").read_text("utf-8")
    )
    return SearchConfig(
        name_threshold=float(raw["name_threshold"]),
        part_threshold=float(raw["part_threshold"]),
        part_weight=float(raw["part_weight"]),
        parent_weight=float(raw["parent_weight"]),
        admission_exact_bonus=float(raw["admission_exact_bonus"]),
        max_offset=int(raw["max_offset"]),
    )


@dataclass(frozen=True, slots=True)
class ParsedQuery:
    name_text: str
    class_codes: frozenset[str]
    sections: frozenset[tuple[str, str]]  # (class code, section name upper-cased)
    admission_terms: tuple[str, ...]
    # The whole query is one number that is also a class ("12"): the record with that number too.
    lone_number: str | None = None

    @property
    def name_key(self) -> str:
        return comparison_key(self.name_text) if self.name_text else ""

    @property
    def name_phonetic(self) -> str:
        return phonetic_key(self.name_text) if self.name_text else ""

    @property
    def name_parts(self) -> tuple[tuple[str, str], ...]:
        """(comparison key, phonetic key) of each word, when there are 2 to MAX_PARTS of them."""
        words = [w for w in self.name_text.split() if len(w.strip(".")) > 1]
        if not 2 <= len(words) <= MAX_PARTS:
            return ()
        return tuple((key, phonetic_key(w)) for w in words if (key := comparison_key(w)))

    @property
    def has_structure(self) -> bool:
        return bool(self.class_codes or self.sections)


def class_code_for_number(number: int) -> str:
    return _ROMAN[number - 1]


def parse_query(query: str) -> ParsedQuery:
    text = unicodedata.normalize("NFC", query).strip()[:MAX_QUERY_LENGTH]
    names: list[str] = []
    classes: set[str] = set()
    sections: set[tuple[str, str]] = set()
    admission: list[str] = []
    text = _TWO_WORDS_RE.sub(r"\1-\2", text)
    tokens = [t for t in _SPLIT_RE.split(text) if t][:MAX_TOKENS]
    for token in tokens:
        if m := _SECTION_DIGIT_RE.match(token):
            sections.add((class_code_for_number(int(m.group(1))), m.group(2).upper()))
        elif m := _SECTION_CODE_RE.match(token):
            sections.add((m.group(1).upper(), m.group(2).upper()))
        elif m := _CLASS_DIGIT_RE.match(token):
            classes.add(class_code_for_number(int(m.group(1))))
        elif any(ch.isdigit() for ch in token) and _ADMISSION_RE.match(token):
            admission.append(token.upper())
        else:
            names.append(token)
    return ParsedQuery(
        name_text=" ".join(names),
        class_codes=frozenset(classes),
        sections=frozenset(sections),
        admission_terms=tuple(admission),
        lone_number=tokens[0] if len(tokens) == 1 and _CLASS_DIGIT_RE.match(tokens[0]) else None,
    )


def translit_key(names: list[str | None]) -> str | None:
    """Phonetic keys of every name spelling a student is known by (search column)."""
    keys: list[str] = []
    for name in names:
        if not name:
            continue
        key = phonetic_key(name)
        if key and key not in keys:
            keys.append(key)
    return " | ".join(keys) if keys else None
