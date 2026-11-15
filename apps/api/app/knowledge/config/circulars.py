"""``circulars.yaml``: prompts and limits for circular reading and notice drafting (M4).

docs/06 §4.10, §10.4-10.5; FR-CIR-002, FR-CIR-003, FR-NOTICE-001..004. Invariant 13: the prompt
id/version and every limit are read from here; the model and output cap from ``models.yaml``.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Final

from pydantic import Field

from app.knowledge.config._base import CONFIG_DIR, KEY_PATTERN, ConfigModel, read_yaml

PATH: Final = CONFIG_DIR / "circulars.yaml"


class PromptRef(ConfigModel):
    id: str = Field(pattern=KEY_PATTERN)
    version: int = Field(ge=1, le=9999)


class LanguagePrompts(ConfigModel):
    """A prompt with an English-first default and the bilingual prompt kept for when Telugu is
    switched back on (ADR-0036; ``app.core.languages``). Without ``telugu_prompt`` the one
    prompt serves both."""

    prompt: PromptRef
    """In use while ``SOS_TELUGU_ENABLED`` is off (the default): English output only."""
    telugu_prompt: PromptRef | None = None
    """In use while ``SOS_TELUGU_ENABLED`` is on (dormant otherwise, kept and evaluated)."""

    def prompt_for(self, telugu: bool) -> PromptRef:
        return (self.telugu_prompt or self.prompt) if telugu else self.prompt


class ReadingConfig(LanguagePrompts):
    max_passages: int = Field(ge=1, le=200)
    max_input_chars: int = Field(ge=1000, le=100_000)
    max_deadlines: int = Field(ge=1, le=50)
    max_title_chars: int = Field(ge=20, le=500)
    max_details_chars: int = Field(ge=50, le=2000)
    max_summary_chars: int = Field(ge=100, le=2000)
    max_field_chars: int = Field(ge=20, le=500)
    max_quote_chars: int = Field(ge=20, le=2000)
    snippet_chars: int = Field(ge=40, le=1000)
    english_title_fallback: str = Field(
        default="Action needed by this date (see the quoted sentence)",
        min_length=10,
        max_length=200,
    )
    """English first (ADR-0036): shown instead of a deadline title written in Telugu script
    while Telugu is hidden (the quote still shows the circular's own words)."""


class NoticeConfig(LanguagePrompts):
    max_input_chars: int = Field(ge=1000, le=50_000)
    max_staff_text_chars: int = Field(ge=200, le=20_000)
    max_title_chars: int = Field(ge=20, le=300)
    max_body_chars: int = Field(ge=200, le=5000)


class CitedNoticeConfig(ConfigModel):
    """ "Draft with AI" in the notice editor (FR-KB-108..FR-KB-117; D89): a cited English notice
    and the optional WhatsApp line, validated sentence by sentence like Ask (docs/06 §9)."""

    prompt: PromptRef
    max_passages: int = Field(ge=1, le=200)
    max_input_chars: int = Field(ge=1000, le=50_000)
    max_brief_chars: int = Field(ge=200, le=20_000)
    max_brief_paragraphs: int = Field(ge=1, le=100)
    max_title_chars: int = Field(ge=20, le=300)
    max_body_chars: int = Field(ge=200, le=5000)
    max_body_words: int = Field(ge=30, le=1000)
    """Plain-language length the prompt asks for; sentences past it are left out."""
    max_sentence_words: int = Field(ge=8, le=80)
    """Plain-language rule for the eval (docs/06 §13.15); the prompt asks for short sentences."""
    max_quote_chars: int = Field(ge=20, le=2000)
    whatsapp_title_max_chars: int = Field(ge=20, le=120)
    """At most the ``school_notice`` template's ``notice_title`` limit (messaging/templates.yaml;
    a test pins it)."""
    courtesy_phrases: tuple[str, ...] = Field(min_length=1, max_length=30)
    """Greetings and closings with no facts ("Dear parents,", "Thank you."): kept uncited."""
    max_uncited_factual_fraction: float = Field(ge=0.0, le=1.0)
    """Above this share of dropped factual sentences the draft lost its core: refused (422
    ``notice_draft_unsupported``) instead of a draft with holes."""


class CircularsConfig(ConfigModel):
    version: int = Field(ge=1)
    reading: ReadingConfig
    notice: NoticeConfig
    cited_notice: CitedNoticeConfig


def load_circulars_config(path: Path | None = None) -> CircularsConfig:
    return _load(path or PATH)


@lru_cache(maxsize=4)
def _load(path: Path) -> CircularsConfig:
    return CircularsConfig.model_validate(read_yaml(path))


__all__ = [
    "CircularsConfig",
    "CitedNoticeConfig",
    "LanguagePrompts",
    "NoticeConfig",
    "PromptRef",
    "ReadingConfig",
    "load_circulars_config",
]
