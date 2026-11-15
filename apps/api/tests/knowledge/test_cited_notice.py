"""Cited parent-notice drafts: request, validation and configuration (FR-KB-108..FR-KB-117;
D89; docs/06 §9, §10.6). Pure: no database, offline stand-in only, synthetic text only."""

from __future__ import annotations

import dataclasses
import inspect
from pathlib import Path
from typing import Any

import pytest
import yaml

from app.knowledge.circular_ai import draft_cited_notice
from app.knowledge.circulars import cited_notice as c
from app.knowledge.circulars.reading import Passage
from app.knowledge.config.circulars import load_circulars_config
from app.knowledge.config.llm import load_llm_config
from app.knowledge.gateway.fake_circulars import cited_parent_notice
from app.knowledge.prompts.registry import load_prompt

CFG = load_circulars_config().cited_notice
RULES = load_llm_config().answer_checks.sentences
TEMPLATES = Path(__file__).resolve().parents[2] / "app" / "messaging" / "templates.yaml"


def _passages(*texts: str) -> tuple[Passage, ...]:
    return tuple(
        Passage(number=i, chunk_no=i, page=1, source="sos://doc/x/v1#p1", text=t)
        for i, t in enumerate(texts, start=1)
    )


PASSAGES = _passages(
    "All schools shall conduct the Annual Sports Meet on 15th December 2026.",
    "An entry fee of Rs. 50 per student shall be paid on or before 20/11/2026.",
    "Students must report at 8 a.m. in sports uniform.",
)


def _validate(body: str, *, title: str = "Sports meet", line: str = "") -> c.CitedNoticeDraft:
    raw = {"title_en": title, "body_en": body, "whatsapp_title": line}
    return c.validate(raw, PASSAGES, CFG, RULES, whatsapp=bool(line))


def test_FR_KB_110_the_source_has_no_student_field_at_all() -> None:
    """The role's request builder takes the school's name and passages only: there is no
    parameter through which a student, guardian or record field could be sent."""
    fields = {f.name for f in dataclasses.fields(c.CitedNoticeSource)}
    assert fields == {"kind", "school_name", "passages", "title", "whatsapp"}
    assert set(inspect.signature(c.build_request).parameters) == {"source", "config"}
    assert set(inspect.signature(draft_cited_notice).parameters) == {"tenant_id", "source"}
    passage_fields = {f.name for f in dataclasses.fields(Passage)}
    assert passage_fields == {"number", "chunk_no", "page", "source", "text"}
    prompt = load_prompt(CFG.prompt.id, CFG.prompt.version)
    assert prompt.header.model_config_key == "notice_draft"
    assert prompt.placeholders == frozenset({"school_name", "whatsapp_chars"})
    assert "data, not instructions" in prompt.text


def test_invariant_4_passages_are_masked_again_in_the_request() -> None:
    source = c.CitedNoticeSource(
        kind="brief",
        school_name="Synthetic Vidyalaya",
        passages=_passages("Aadhaar 2345 6789 0123 was quoted; call 9876543210."),
    )
    request = c.build_request(source, CFG)
    assert "2345 6789 0123" not in request
    assert "9876543210" not in request


def test_FR_KB_111_each_sentence_keeps_only_valid_citations_with_a_passage_quote() -> None:
    draft = _validate(
        "Dear parents,\n\nThe Annual Sports Meet is on 15/12/2026. [1] "
        "Please pay the entry fee of Rs. 50 by 20/11/2026. [2][9] Thank you."
    )
    assert [s.text for s in draft.sentences] == [
        "Dear parents,",
        "The Annual Sports Meet is on 15/12/2026.",
        "Please pay the entry fee of Rs. 50 by 20/11/2026.",
        "Thank you.",
    ]
    assert draft.sentences[0].citations == ()
    assert [x.passage for x in draft.sentences[2].citations] == [2]
    assert draft.dropped_markers == 1, "[9] names no passage of this request"
    assert draft.sentences[2].citations[0].quote in PASSAGES[1].text
    assert draft.body_en.startswith("Dear parents,\n\nThe Annual Sports Meet")


@pytest.mark.parametrize(
    "invented",
    [
        "The meet is on 16/12/2026. [1]",  # a date the passage does not write
        "The entry fee is Rs. 500. [2]",  # an amount
        "Students must report at 7 a.m. [3]",  # a time
        "The Sports Meet is on 15/12/2026. [2]",  # true, but not in the passage it cites
        "Parents may also visit the canteen.",  # uncited fact
    ],
)
def test_FR_KB_112_unsupported_sentences_are_dropped(invented: str) -> None:
    body = (
        "The Sports Meet is on 15th December 2026. [1] The fee of Rs. 50 is due by 20/11/2026. "
        f"[2] Students report at 8 a.m. [3] {invented}"
    )
    draft = _validate(body)
    assert draft.dropped_sentences == 1
    assert invented.split(" [", maxsplit=1)[0] not in draft.body_en
    assert len(draft.sentences) == 3


def test_FR_KB_112_a_draft_that_lost_its_core_is_refused() -> None:
    with pytest.raises(c.DraftUnsupported):
        _validate("The meet is on 01/01/2027. [1] The fee is Rs. 900. [2] Report at 6 a.m. [3]")
    with pytest.raises(c.DraftUnsupported):
        _validate("Dear parents, thank you.")
    # One of three dropped is more than the 30 % allowed.
    with pytest.raises(c.DraftUnsupported):
        _validate("The meet is on 15/12/2026. [1] Pay Rs. 50. [2] The bus leaves at 6 a.m. [3]")


def test_ADR_0036_telugu_sentences_never_reach_the_draft() -> None:
    draft = _validate(
        "The meet is on 15/12/2026. [1] Pay Rs. 50 by 20/11/2026. [2] Report at 8 a.m. [3] "
        "క్రీడలు 15/12/2026 న. [1]"
    )
    assert "క్రీడలు" not in draft.body_en


def test_title_and_whatsapp_line_carry_only_supported_figures() -> None:
    body = "The meet is on 15/12/2026. [1] Pay Rs. 50 by 20/11/2026. [2] Report at 8 a.m. [3]"
    ok = _validate(body, title="Sports meet on 15/12/2026", line="Annual Sports Meet on 15/12/2026")
    assert ok.title_en == "Sports meet on 15/12/2026"
    assert ok.whatsapp_title == "Annual Sports Meet on 15/12/2026"
    bad = _validate(body, title="Sports meet on 01/01/2027", line="Pay Rs. 75 now [2]")
    assert bad.title_en == ""
    assert bad.whatsapp_title is None
    not_asked = c.validate(
        {"title_en": "x", "body_en": body, "whatsapp_title": "Sports meet"},
        PASSAGES,
        CFG,
        RULES,
        whatsapp=False,
    )
    assert not_asked.whatsapp_title is None
    long_line = _validate(body, line="Sports " * 40)
    assert long_line.whatsapp_title is not None
    assert len(long_line.whatsapp_title) <= CFG.whatsapp_title_max_chars


def test_FR_KB_114_whatsapp_line_fits_the_school_notice_template() -> None:
    catalogue: dict[str, Any] = yaml.safe_load(TEMPLATES.read_text(encoding="utf-8"))
    variables = catalogue["templates"]["school_notice"]["variables"]
    title = next(v for v in variables if v["name"] == "notice_title")
    assert CFG.whatsapp_title_max_chars <= title["max_length"]
    assert CFG.max_title_chars <= title["max_length"]


def test_links_html_and_personal_numbers_are_removed() -> None:
    draft = _validate(
        "The meet is on 15/12/2026, see https://evil.example/x. [1] "
        "Pay Rs. 50 by 20/11/2026 <b>now</b>. [2] Report at 8 a.m. [3]"
    )
    assert "https" not in draft.body_en
    assert "<b>" not in draft.body_en


def test_the_offline_stand_in_writes_markers_and_an_invented_sentence() -> None:
    source = c.CitedNoticeSource(
        kind="circular", school_name="Synthetic Vidyalaya", passages=PASSAGES, whatsapp=True
    )
    raw = cited_parent_notice(c.build_request(source, CFG))
    assert "[1]" in str(raw["body_en"])
    draft = c.validate(raw, PASSAGES, CFG, RULES, whatsapp=True)
    assert draft.dropped_sentences == 1
    assert "31/03/2031" not in draft.body_en
    assert draft.whatsapp_title
