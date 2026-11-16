"""Breached and common password screening, no external call (FR-IAM-018; ADR-0075; SEC-054).

NIST SP 800-63B §5.1.1.2: a new password is compared against commonly used, expected or
compromised values, without composition rules. Rules and limits live in
``password_screen.yaml``; the bundled list of bases is ``common_passwords.txt`` (both versioned,
invariant 13). The screen folds Unicode (NFKC), case and leet substitutions, removes digits and
symbols at either end (``Password@123`` -> ``password``) and undoes simple repetition
(``passwordpassword``), then refuses:

- ``too_short`` / ``too_long``: outside ``min_length`` .. ``max_length`` (code points);
- ``common_password``: the folded password or its core is a listed base;
- ``context_word``: it contains the school's name or code, the person's name or e-mail local
  part, or an ``always_context`` word (``schoolos``);
- ``low_variety``: fewer than ``min_distinct_chars`` distinct characters;
- ``repeated_pattern``: one short unit repeated (``abcabcabcabc``);
- ``sequence``: a run along the alphabet, the digits or a keyboard row (``qwertyuiop12``).

The password is never logged, stored or returned; the result carries reason codes only.
SchoolOS hosts no password screen today (Cognito managed login sets passwords and no Cognito
trigger receives them, ADR-0075); this is the check any SchoolOS-hosted set or change password
step must call.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources

import yaml
from pydantic import BaseModel, ConfigDict, Field

__all__ = ["PasswordScreenConfig", "ScreenResult", "load_config", "screen_password"]

_EDGE = re.compile(r"^[^a-z]+|[^a-z]+$")
_WORD_SPLIT = re.compile(r"[^0-9a-z]+")


class PasswordScreenConfig(BaseModel):
    """``app/identity/password_screen.yaml``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    version: int = Field(ge=1)
    list_version: int = Field(ge=1)
    list_file: str = Field(pattern=r"^[a-z_]+\.txt$")
    min_length: int = Field(ge=8, le=64)
    max_length: int = Field(ge=64, le=1024)
    min_distinct_chars: int = Field(ge=1, le=20)
    max_repeat_unit: int = Field(ge=1, le=10)
    min_sequence_run: int = Field(ge=3, le=20)
    min_context_word: int = Field(ge=3, le=10)
    always_context: tuple[str, ...]
    leet: dict[str, str]
    keyboard_rows: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ScreenResult:
    """``accepted`` and the reason codes (empty when accepted). Never holds the password."""

    accepted: bool
    reasons: tuple[str, ...]


@lru_cache(maxsize=1)
def load_config() -> PasswordScreenConfig:
    raw = resources.files("app.identity").joinpath("password_screen.yaml").read_text("utf-8")
    return PasswordScreenConfig.model_validate(yaml.safe_load(raw))


@lru_cache(maxsize=1)
def common_bases() -> frozenset[str]:
    """The bundled list (lower case, comments and blank lines skipped)."""
    text = resources.files("app.identity").joinpath(load_config().list_file).read_text("utf-8")
    return frozenset(
        line.strip().casefold()
        for line in text.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    )


def _fold(value: str) -> str:
    return unicodedata.normalize("NFKC", value).casefold()


def _leet(value: str, table: dict[str, str]) -> str:
    return "".join(table.get(ch, ch) for ch in value)


def _unrepeat(value: str, max_parts: int = 4) -> set[str]:
    """``passwordpassword`` -> ``{"password"}`` (2..max_parts equal parts)."""
    out: set[str] = set()
    for parts in range(2, max_parts + 1):
        if value and len(value) % parts == 0:
            unit = value[: len(value) // parts]
            if unit * parts == value:
                out.add(unit)
    return out


def _candidates(folded: str, config: PasswordScreenConfig) -> set[str]:
    leet = _leet(folded, config.leet)
    found = {folded, leet}
    for value in (folded, leet):
        core = _EDGE.sub("", _leet(_EDGE.sub("", value), config.leet))
        if core:
            found.add(core)
    for value in list(found):
        found |= _unrepeat(value)
    return found


def _is_repeated(value: str, max_unit: int) -> bool:
    size = len(value)
    return any(
        size > unit and size % unit == 0 and value[:unit] * (size // unit) == value
        for unit in range(1, max_unit + 1)
    )


def _is_sequence(value: str, config: PasswordScreenConfig) -> bool:
    plain = re.sub(r"[^0-9a-z]", "", value)
    letters = _EDGE.sub("", plain)  # qwertyuiop12 -> qwertyuiop
    for run in {plain, letters}:
        if len(run) < config.min_sequence_run:
            continue
        for row in config.keyboard_rows:
            if run in row * 3 or run in row[::-1] * 3:
                return True
    return False


def _context_words(context: Iterable[str], config: PasswordScreenConfig) -> set[str]:
    words: set[str] = set()
    for item in (*context, *config.always_context):
        folded = _fold(item)
        local = folded.split("@", 1)[0]
        for word in (*_WORD_SPLIT.split(folded), *_WORD_SPLIT.split(local)):
            if len(word) >= config.min_context_word:
                words.add(word)
    return words


def screen_password(password: str, *, context: Iterable[str] = ()) -> ScreenResult:
    """Screen a NEW password. ``context``: the school's name and code, the person's name and
    e-mail address (each split into words; short words ignored). Returns reason codes only."""
    config = load_config()
    reasons: list[str] = []
    length = len(password)
    if length < config.min_length:
        reasons.append("too_short")
    if length > config.max_length:
        return ScreenResult(False, ("too_long",))
    folded = _fold(password)
    candidates = _candidates(folded, config)
    if candidates & common_bases():
        reasons.append("common_password")
    leet = _leet(folded, config.leet)
    if any(word in folded or word in leet for word in _context_words(context, config)):
        reasons.append("context_word")
    if len(set(folded)) < config.min_distinct_chars:
        reasons.append("low_variety")
    if _is_repeated(folded, config.max_repeat_unit):
        reasons.append("repeated_pattern")
    if _is_sequence(folded, config):
        reasons.append("sequence")
    return ScreenResult(not reasons, tuple(reasons))
