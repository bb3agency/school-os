"""The seeded school shows no Telugu while Telugu is hidden (FR-DDA-174; ADR-0036).

The demo school is what a school is shown: its Documents screen and the source chips of "Ask the
school" listed circulars and a fee policy with Telugu titles. Synthetic data only."""

from __future__ import annotations

from typing import Any, cast

import pytest

from app.core.config import get_settings
from app.core.languages import contains_telugu
from app.devtools import student_seeder
from app.devtools.corpus import CorpusDocument, build_corpus
from app.devtools.plan import build_plan


def _text(document: CorpusDocument) -> str:
    return "\n".join((document.title, *document.paragraphs))


def _seeded_titles(monkeypatch: pytest.MonkeyPatch, *, telugu: bool) -> list[str]:
    monkeypatch.setenv("SOS_TELUGU_ENABLED", "true" if telugu else "false")
    get_settings.cache_clear()
    try:
        plan = build_plan().tenants[0]
        return [u.title for u in student_seeder._uploads(plan, cast(Any, None), [])]
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


def test_FR_DDA_174_no_telugu_document_is_seeded_while_telugu_is_hidden(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    titles = _seeded_titles(monkeypatch, telugu=False)
    assert [t for t in titles if contains_telugu(t)] == []
    # The meeting circular stays, in English: its date is one Ask is asked about.
    assert "Circular: parent-teacher meeting" in titles


def test_FR_DDA_174_the_english_documents_hold_no_telugu_text() -> None:
    documents = build_corpus("Synthetic School", telugu=False)
    assert [d.key for d in documents if contains_telugu(_text(d))] == []
    assert {d.language for d in documents} == {"en"}
    # Only the two Telugu twins of English papers are left out.
    assert len(documents) == len(build_corpus("Synthetic School")) - 2


def test_FR_DDA_174_the_telugu_documents_return_with_the_switch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    titles = _seeded_titles(monkeypatch, telugu=True)
    assert any(contains_telugu(t) for t in titles)
