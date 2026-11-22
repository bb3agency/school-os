"""Holistic progress card formats (ADR-0066 decision 2; FT-05; FR-HPC-001..FR-HPC-006).

Pure module: reads and validates the versioned format files in ``formats/`` next to this module
(one YAML file per stage and version, named ``{key}.v{version}.yaml``), loaded once. A bad file
stops the API at start-up. Several versions of a format live side by side: a class chooses a key
and gets the highest version (:func:`current`); a frozen card keeps the key and version it was
generated with (:func:`get`).

Rules checked at load:

- keys are stable (``[a-z][a-z0-9_]``), unique per level (parts, domains in a part, items in a
  domain, scale values);
- every part names one of the file's scales; scales have 2..5 levels numbered 1..n;
- parts are among :data:`PART_KEYS` and ``teacher`` is present;
- text items carry ``max_length`` (at most :data:`MAX_TEXT`); level items carry none;
- no label asks for a peer's name or an identifier (:data:`_IDENTIFYING_WORDS`): the peer who
  gave a view is never recorded (ADR-0066 decision 3);
- the ``peer`` part carries level items only (F14, lead decision D101): a typed peer view could
  name the classmate who gave it, and the student's access report shows every entry;
- ``verified`` is stated (false until a person checked the official PARAKH card).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from typing import Final, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

FORMATS_DIR: Final = Path(__file__).with_name("formats")
PART_KEYS: Final = ("teacher", "self", "peer", "parent", "about_me")
MAX_TEXT: Final = 300
_FILE_NAME: Final = re.compile(r"^(?P<key>[a-z0-9][a-z0-9-]{1,63})\.v(?P<version>[1-9][0-9]{0,3})$")
_IDENTIFYING_WORDS: Final = re.compile(
    r"\b(name of|who gave|peer'?s? name|classmate'?s? name|admission no|roll no|aadhaar|phone)\b",
    re.IGNORECASE,
)

Stage = Literal["foundational", "preparatory", "middle"]
PartKey = Literal["teacher", "self", "peer", "parent", "about_me"]
ItemType = Literal["level", "text"]
KEY_PATTERN: Final = r"^[a-z][a-z0-9_]{0,39}$"


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


def _plain(label: str, where: str) -> None:
    if _IDENTIFYING_WORDS.search(label):
        raise ValueError(f"{where}: labels never ask who gave a view or for an identifier")


def _unique(keys: list[str], where: str) -> None:
    if len(set(keys)) != len(keys):
        raise ValueError(f"{where}: keys must be unique")


class Source(_Frozen):
    title: str = Field(min_length=1, max_length=300)
    url: str | None = Field(default=None, pattern=r"^https://[^\s]+$", max_length=400)


class Term(_Frozen):
    key: str = Field(pattern=r"^T[1-4]$")
    name: str = Field(min_length=1, max_length=40)


class Level(_Frozen):
    value: int = Field(ge=1, le=5)
    label: str = Field(min_length=1, max_length=40)


class Item(_Frozen):
    key: str = Field(pattern=KEY_PATTERN)
    label: str = Field(min_length=1, max_length=120)
    type: ItemType = "level"
    max_length: int | None = Field(default=None, ge=1, le=MAX_TEXT)

    @model_validator(mode="after")
    def _shape(self) -> Item:
        _plain(self.label, f"item {self.key}")
        if (self.type == "text") != (self.max_length is not None):
            raise ValueError(f"item {self.key}: text items (only) carry max_length")
        return self


class Domain(_Frozen):
    key: str = Field(pattern=KEY_PATTERN)
    title: str = Field(min_length=1, max_length=80)
    items: tuple[Item, ...] = Field(min_length=1, max_length=12)

    @model_validator(mode="after")
    def _keys(self) -> Domain:
        _plain(self.title, f"domain {self.key}")
        _unique([i.key for i in self.items], f"domain {self.key}")
        return self

    def item(self, key: str) -> Item | None:
        return next((i for i in self.items if i.key == key), None)


class Part(_Frozen):
    key: PartKey
    title: str = Field(min_length=1, max_length=80)
    scale: str = Field(pattern=KEY_PATTERN)
    domains: tuple[Domain, ...] = Field(min_length=1, max_length=16)

    @model_validator(mode="after")
    def _keys(self) -> Part:
        _plain(self.title, f"part {self.key}")
        _unique([d.key for d in self.domains], f"part {self.key}")
        if self.key == "peer" and any(i.type != "level" for d in self.domains for i in d.items):
            raise ValueError("the peer part takes levels only (a typed view could name a peer)")
        return self

    def domain(self, key: str) -> Domain | None:
        return next((d for d in self.domains if d.key == key), None)


class HpcFormat(_Frozen):
    key: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{1,63}$")
    version: int = Field(ge=1)
    stage: Stage
    title: str = Field(min_length=1, max_length=120)
    classes: tuple[str, ...] = Field(default=(), max_length=12)
    verified: bool
    sources: tuple[Source, ...] = Field(min_length=1)
    terms: tuple[Term, ...] = Field(min_length=1, max_length=4)
    scales: Mapping[str, tuple[Level, ...]]
    parts: tuple[Part, ...] = Field(min_length=1, max_length=len(PART_KEYS))

    @model_validator(mode="after")
    def _shape(self) -> HpcFormat:
        _unique([t.key for t in self.terms], "terms")
        _unique([p.key for p in self.parts], "parts")
        if "teacher" not in {p.key for p in self.parts}:
            raise ValueError("a format needs the teacher part")
        for name, levels in self.scales.items():
            if not re.fullmatch(KEY_PATTERN, name):
                raise ValueError(f"scale {name}: bad key")
            if not 2 <= len(levels) <= 5:
                raise ValueError(f"scale {name}: 2 to 5 levels")
            if [lv.value for lv in levels] != list(range(1, len(levels) + 1)):
                raise ValueError(f"scale {name}: levels are numbered 1..n in order")
        for part in self.parts:
            if part.scale not in self.scales:
                raise ValueError(f"part {part.key}: unknown scale {part.scale!r}")
        return self

    def part(self, key: str) -> Part | None:
        return next((p for p in self.parts if p.key == key), None)

    def term_name(self, key: str) -> str:
        return next((t.name for t in self.terms if t.key == key), key)

    def levels(self, part: Part) -> tuple[Level, ...]:
        return self.scales[part.scale]

    def level_label(self, part: Part, value: int) -> str:
        return next((lv.label for lv in self.levels(part) if lv.value == value), str(value))


def load_file(path: Path) -> HpcFormat:
    """One format file; its name must be ``{key}.v{version}.yaml`` for its own key and version."""
    match = _FILE_NAME.fullmatch(path.stem)
    if match is None:
        raise ValueError(f"{path.name}: format files are named <key>.v<version>.yaml")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    fmt = HpcFormat.model_validate(data)
    if (fmt.key, fmt.version) != (match["key"], int(match["version"])):
        raise ValueError(f"{path.name}: key and version must match the file name")
    return fmt


def collect(found: list[HpcFormat]) -> dict[str, dict[int, HpcFormat]]:
    """Formats by key and version; each key's versions run 1, 2, 3 ... without gaps, and one
    key keeps one stage."""
    out: dict[str, dict[int, HpcFormat]] = {}
    for fmt in found:
        if fmt.version in out.get(fmt.key, {}):
            raise ValueError(f"{fmt.key} v{fmt.version}: defined twice")
        out.setdefault(fmt.key, {})[fmt.version] = fmt
    for key, versions in out.items():
        if sorted(versions) != list(range(1, len(versions) + 1)):
            raise ValueError(f"{key}: versions must run 1..n without gaps")
        if len({f.stage for f in versions.values()}) != 1:
            raise ValueError(f"{key}: every version keeps the same stage")
    return out


@lru_cache(maxsize=1)
def all_formats() -> dict[str, dict[int, HpcFormat]]:
    return collect([load_file(p) for p in sorted(FORMATS_DIR.glob("*.yaml"))])


def current(key: str) -> HpcFormat | None:
    """The highest version of ``key`` (what a class gets when it chooses the format)."""
    versions = all_formats().get(key)
    return versions[max(versions)] if versions else None


def get(key: str, version: int) -> HpcFormat | None:
    return all_formats().get(key, {}).get(version)


def catalog() -> list[HpcFormat]:
    """The current version of every format, foundational to middle."""
    order = {"foundational": 0, "preparatory": 1, "middle": 2}
    found = [f for k in all_formats() if (f := current(k)) is not None]
    return sorted(found, key=lambda f: (order[f.stage], f.key))


def suggested_format(class_code: str) -> str | None:
    """The format whose ``classes`` list the class code (a hint for the setup screen)."""
    code = class_code.strip().upper()
    return next((f.key for f in catalog() if code in {c.upper() for c in f.classes}), None)


__all__ = [
    "MAX_TEXT",
    "PART_KEYS",
    "Domain",
    "HpcFormat",
    "Item",
    "Level",
    "Part",
    "all_formats",
    "catalog",
    "collect",
    "current",
    "get",
    "load_file",
    "suggested_format",
]
