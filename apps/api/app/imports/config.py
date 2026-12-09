"""Typed view of ``app/imports/config.yaml`` (limits, synonyms, required fields; §6.13)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import lru_cache
from importlib import resources
from typing import Any

import yaml

from app.core.languages import shown_texts


@dataclass(frozen=True, slots=True)
class Limits:
    max_file_bytes: int
    max_rows: int
    max_columns: int
    max_cell_chars: int
    header_search_rows: int
    header_min_text_cells: int
    xlsx_max_uncompressed_bytes: int
    xlsx_max_compression_ratio: int
    xlsx_max_members: int
    max_scanned_rows: int


@dataclass(frozen=True, slots=True)
class ParentWords:
    """The words parent columns and cells are read with (``parents``; app/imports/parents.py)."""

    sources: frozenset[str] = frozenset()
    who: Mapping[str, str] = field(default_factory=dict)  # word -> relationship or "parent"
    phone: frozenset[str] = frozenset()
    contact: frozenset[str] = frozenset()
    number: frozenset[str] = frozenset()
    name: frozenset[str] = frozenset()
    address: frozenset[str] = frozenset()
    main: frozenset[str] = frozenset()
    filler: frozenset[str] = frozenset()
    blank: frozenset[str] = frozenset()
    deceased: frozenset[str] = frozenset()
    relationships: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ImportConfig:
    limits: Limits
    suggest_threshold: int
    revert_window_hours: int
    revert_in_request_rows: int
    revert_stuck_minutes: int
    raw_file_retention_days: int
    creating_sources: frozenset[str]
    required_always: tuple[str, ...]
    required_create: tuple[str, ...]
    required_create_by_source: Mapping[str, tuple[str, ...]]
    text_max_length: Mapping[str, int]
    synonyms: Mapping[str, tuple[str, ...]]
    enum_synonyms: Mapping[str, Mapping[str, tuple[str, ...]]]
    class_aliases: Mapping[str, tuple[str, ...]]
    class_noise_words: tuple[str, ...]
    section_noise_words: tuple[str, ...] = ()
    blank_words: frozenset[str] = frozenset()  # FR-QA5-025
    blank_name_targets: frozenset[str] = frozenset()
    sheet_watermark_texts: Mapping[str, str] = field(default_factory=dict)
    # FO-04: sources whose rows may match by PEN or name + DOB + class (FR-UDI-011).
    pen_match_sources: frozenset[str] = frozenset()
    # FR-IMP-040: sources whose admission number is another school's (never a match key).
    other_school_number_sources: frozenset[str] = frozenset()
    exact_headers: frozenset[str] = frozenset()  # targets never suggested on a near match
    group_headings: frozenset[str] = frozenset()  # FR-FIT-011
    parents: ParentWords = field(default_factory=ParentWords)  # FR-IMP-043

    @property
    def sheet_watermark(self) -> str:
        """The download watermark in the languages shown (English only while Telugu is
        hidden, ADR-0036)."""
        return shown_texts(self.sheet_watermark_texts)

    def max_length(self, key: str) -> int:
        return int(self.text_max_length.get(key, self.text_max_length["default"]))


def _strs(values: Any) -> tuple[str, ...]:
    return tuple(str(v) for v in (values or ()))


def _parent_words(raw: Mapping[str, Any]) -> ParentWords:
    def lookup(key: str) -> dict[str, str]:
        return {w: str(r) for r, ws in (raw.get(key) or {}).items() for w in _strs(ws)}

    def words(key: str) -> frozenset[str]:
        return frozenset(_strs(raw.get(key)))

    return ParentWords(
        sources=words("sources"),
        who=lookup("who"),
        phone=words("phone"),
        contact=words("contact"),
        number=words("number"),
        name=words("name"),
        address=words("address"),
        main=words("main"),
        filler=words("filler"),
        blank=words("blank"),
        deceased=words("deceased"),
        relationships=lookup("relationships"),
    )


def parse_config(raw: Mapping[str, Any]) -> ImportConfig:
    limits = raw["limits"]
    required = raw["required"]
    return ImportConfig(
        limits=Limits(**{k: int(v) for k, v in limits.items()}),
        suggest_threshold=int(raw["mapping"]["suggest_threshold"]),
        revert_window_hours=int(raw["revert_window_hours"]),
        revert_in_request_rows=int(raw["revert_in_request_rows"]),
        revert_stuck_minutes=int(raw["revert_stuck_minutes"]),
        raw_file_retention_days=int(raw["raw_file_retention_days"]),
        creating_sources=frozenset(_strs(raw["creating_sources"])),
        required_always=_strs(required["always"]),
        required_create=_strs(required["create"]),
        required_create_by_source={
            str(k): _strs(v) for k, v in (required.get("create_by_source") or {}).items()
        },
        text_max_length={str(k): int(v) for k, v in raw["text_max_length"].items()},
        synonyms={str(k): _strs(v) for k, v in raw["synonyms"].items()},
        enum_synonyms={
            str(attr): {str(value): _strs(words) for value, words in options.items()}
            for attr, options in raw["enum_synonyms"].items()
        },
        class_aliases={str(k): _strs(v) for k, v in raw["class_aliases"].items()},
        class_noise_words=_strs(raw["class_noise_words"]),
        section_noise_words=_strs(raw.get("section_noise_words")),
        blank_words=frozenset(_strs((raw.get("blank_cells") or {}).get("words"))),
        blank_name_targets=frozenset(_strs((raw.get("blank_cells") or {}).get("name_targets"))),
        sheet_watermark_texts={
            str(k): str(v)
            for k, v in ((raw.get("sheet") or {}).get("export_watermark") or {}).items()
        },
        pen_match_sources=frozenset(_strs(raw.get("pen_match_sources"))),
        other_school_number_sources=frozenset(_strs(raw.get("other_school_number_sources"))),
        exact_headers=frozenset(_strs(raw["mapping"].get("exact_headers"))),
        group_headings=frozenset(_strs(raw["mapping"].get("group_headings"))),
        parents=_parent_words(raw.get("parents") or {}),
    )


@lru_cache(maxsize=1)
def import_config() -> ImportConfig:
    text = resources.files("app.imports").joinpath("config.yaml").read_text("utf-8")
    return parse_config(yaml.safe_load(text))
