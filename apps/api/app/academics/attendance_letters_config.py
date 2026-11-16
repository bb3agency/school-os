"""The text of the attendance-shortage parent letters (``attendance_letters.yaml``; FT-07;
FR-ATT-062, FR-ATT-064, FR-ATT-066). Pure module: no database or web.

:func:`load_letters` reads and validates the YAML once: the three kinds with the eligibility
statuses each may go to, placeholders that exist, no threatening words (FR-ATT-066: a letter
never says "barred", "not allowed" and the like) and the delivery methods.
:func:`fill` puts the figures into a text (``string.Template``; an unknown placeholder is a load
error, never a blank on a parent's letter).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from functools import lru_cache
from importlib import resources
from string import Template
from typing import Final, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Kind = Literal["watch", "below_threshold", "final_notice"]
Delivery = Literal["handed", "posted", "whatsapp"]
KINDS: Final[tuple[Kind, ...]] = ("watch", "below_threshold", "final_notice")
DELIVERIES: Final[tuple[Delivery, ...]] = ("handed", "posted", "whatsapp")
LETTER_STATUSES: Final = frozenset({"watch", "at_risk", "short"})
PLACEHOLDERS: Final = frozenset(
    {
        "student",
        "section",
        "admission_no",
        "percent",
        "attended",
        "counted",
        "as_of",
        "window_start",
        "cutoff",
        "threshold",
        "board",
    }
)
# FR-ATT-066: words a letter to parents never uses (plain and factual, never a threat).
FORBIDDEN: Final = re.compile(
    r"\b(barred|debarred|debar|not allowed|not be allowed|detain\w*|penalt\w*|action against|"
    r"disciplinary|punish\w*|warning|warned|fail(ed|ure)? to)\b",
    re.IGNORECASE,
)


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


def _check_text(value: str) -> str:
    names = {m.group("named") or m.group("braced") for m in Template.pattern.finditer(value)}
    names.discard(None)
    unknown = sorted(n for n in names if n not in PLACEHOLDERS)
    if unknown:
        raise ValueError(f"unknown placeholders {unknown}")
    if FORBIDDEN.search(value):
        raise ValueError("letters stay plain and factual (FR-ATT-066)")
    return value


class KindText(_Model):
    label: str = Field(min_length=5, max_length=80)
    statuses: tuple[str, ...] = Field(min_length=1, max_length=3)
    before_cutoff_only: bool
    title: str = Field(min_length=5, max_length=120)
    paragraphs: tuple[str, ...] = Field(min_length=1, max_length=6)

    @field_validator("statuses")
    @classmethod
    def _statuses(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not set(value) <= LETTER_STATUSES or len(set(value)) != len(value):
            raise ValueError("statuses must be watch, at_risk or short, each once")
        return value

    @field_validator("title", "paragraphs")
    @classmethod
    def _texts(cls, value: str | tuple[str, ...]) -> str | tuple[str, ...]:
        for item in (value,) if isinstance(value, str) else value:
            if len(item) > 600:
                raise ValueError("a paragraph is at most 600 characters")
            _check_text(item)
        return value


class DeliveryText(_Model):
    key: Delivery
    label: str = Field(min_length=3, max_length=80)


class Limits(_Model):
    max_letters_per_issue: int = Field(ge=10, le=500)
    max_letters_listed: int = Field(ge=50, le=2000)
    max_batch_print: int = Field(ge=10, le=500)


class LetterTexts(_Model):
    version: int = Field(ge=1)
    text_version: int = Field(ge=1)
    kinds: dict[Kind, KindText]
    greeting: str = Field(min_length=5, max_length=80)
    invitation: str = Field(min_length=20, max_length=600)
    note: str = Field(min_length=20, max_length=600)
    closing: str = Field(min_length=3, max_length=60)
    signatures: tuple[str, ...] = Field(min_length=1, max_length=3)
    deliveries: tuple[DeliveryText, ...]
    limits: Limits

    @field_validator("greeting", "invitation", "note", "closing")
    @classmethod
    def _texts(cls, value: str) -> str:
        return _check_text(value)

    @model_validator(mode="after")
    def _complete(self) -> LetterTexts:
        if set(self.kinds) != set(KINDS):
            raise ValueError(f"kinds must be exactly {list(KINDS)}")
        if tuple(d.key for d in self.deliveries) != DELIVERIES:
            raise ValueError(f"deliveries must be exactly {list(DELIVERIES)} in this order")
        return self

    def delivery_label(self, key: str) -> str:
        return next((d.label for d in self.deliveries if d.key == key), key)


@lru_cache(maxsize=1)
def load_letters() -> LetterTexts:
    raw = yaml.safe_load(
        resources.files("app.academics").joinpath("attendance_letters.yaml").read_text("utf-8")
    )
    return LetterTexts.model_validate(raw)


def fill(text: str, values: Mapping[str, str]) -> str:
    """The text with the letter's figures (every placeholder is known: checked at load)."""
    return Template(text).substitute(values)


__all__ = [
    "DELIVERIES",
    "FORBIDDEN",
    "KINDS",
    "PLACEHOLDERS",
    "Delivery",
    "DeliveryText",
    "Kind",
    "KindText",
    "LetterTexts",
    "fill",
    "load_letters",
]
