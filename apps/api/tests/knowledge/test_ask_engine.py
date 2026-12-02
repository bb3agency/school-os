"""The answer loop and its server-side checks, with a scripted model (docs/06 §5, §9, §15).

No database and no provider: a scripted :class:`LlmGateway` plays the model, fake tools return
fixed ``search_result`` blocks. Covers FR-KB-005 (citations validated: unknown source, text not
in the block, dropped), FR-KB-007 / invariant 8 ("not found in school records" when nothing
valid supports the answer), §9 rule 3 (too many uncited facts -> search-only), §9 rule 5 and
SEC-019 (no external links or HTML in the answer), FR-KB-011 (budget exhausted -> search-only
with the reason), SEC-020 (tools offered only with their permission, at most 3 rounds, the
12k-token context budget) and invariant 9 (a failing tool is reported, nothing else happens).

English first (ADR-0036): Telugu-output tests build the engine with the Telugu switch ON
explicitly (``telugu=True``) and keep their assertions; the ``english_first`` tests pin the
default (switch off).
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, cast

import pytest

from app.authz.context import Scopes, UserContext
from app.core.redaction import verhoeff_check_digit
from app.knowledge.answer import (
    AnswerEngine,
    answer_language,
    detect_language,
    normalise,
    sanitise,
)
from app.knowledge.config.llm import load_llm_config
from app.knowledge.domain import (
    AnswerSegment,
    Citation,
    ConversationItem,
    Metering,
    ModelRole,
    ModelTurn,
    RankedChunk,
    SearchResultBlock,
    ToolCall,
    ToolOutcome,
    ToolResultsMessage,
    ToolSpec,
    Usage,
    UserMessage,
)
from app.knowledge.gateway.citations import Passage, segments_from_markers
from app.knowledge.gateway.errors import BudgetExhausted, GatewayMisuse
from app.knowledge.gateway.fake_language import ENGLISH_ONLY
from app.knowledge.prompts.registry import load_prompt
from app.knowledge.tools.documents import DocumentSearch
from app.knowledge.tools.registry import OfferedTool

DOC = uuid.UUID("0190f000-0000-7000-8000-0000000000d1")
SOURCE = f"sos://doc/{DOC}/v2#p1"
OTHER = f"sos://doc/{uuid.UUID(int=7)}/v1#p1"
TEXT = "Quarterly examinations begin on 22/09/2026 at 09:30. Students carry hall tickets."
CONFIG = load_llm_config()
PROMPT = load_prompt("answer_system", 1)


def ctx(*permissions: str) -> UserContext:
    return UserContext(
        user_id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
        membership_id=uuid.uuid4(),
        roles=frozenset({"office_staff"}),
        permissions=frozenset(permissions),
        scopes=Scopes(school=True),
        mfa=True,
        auth_time=None,
    )


READER = ctx("kb.ask", "document.read", "student.read_basic")


def turn(
    *segments: AnswerSegment, calls: Sequence[ToolCall] = (), model: str = "claude-sonnet-5"
) -> ModelTurn:
    return ModelTurn(
        model=model,
        stop_reason="tool_use" if calls else "end_turn",
        segments=tuple(segments),
        tool_calls=tuple(calls),
        usage=Usage(100, 20),
    )


def search_call(n: int = 1) -> ToolCall:
    return ToolCall(call_id=f"toolu_{n:02d}", name="search_documents", arguments={"query": "x"})


@dataclass
class ScriptedGateway:
    """Plays the model: returns the scripted turns in order (or raises)."""

    turns: list[ModelTurn | Exception]
    seen_tools: list[list[str]] = field(default_factory=list)
    conversations: list[list[ConversationItem]] = field(default_factory=list)
    systems: list[str] = field(default_factory=list)

    def run_turn(
        self,
        metering: Metering,
        role: ModelRole,
        system: str,
        conversation: Sequence[ConversationItem],
        tools: Sequence[ToolSpec],
    ) -> ModelTurn:
        assert role == "answer"
        assert metering.feature == "ask"
        assert metering.query_id is not None
        self.seen_tools.append([t.name for t in tools])
        self.conversations.append(list(conversation))
        self.systems.append(system)
        nxt = self.turns.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return nxt

    def generate_json(self, *args: Any, **kwargs: Any) -> Mapping[str, object]:
        raise AssertionError("not used by the ask loop")


@dataclass
class FakeTool:
    name: str
    permission: str
    blocks: tuple[SearchResultBlock, ...] = ()
    error: Exception | None = None
    runs: int = 0

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=self.name,
            description="synthetic tool for tests",
            input_schema={"type": "object"},
            permission=self.permission,
        )

    def allowed(self, c: UserContext) -> bool:
        return c.has(self.permission)

    def run(
        self, session: Any, c: UserContext, call_id: str, arguments: Mapping[str, object]
    ) -> ToolOutcome:
        self.runs += 1
        if self.error is not None:
            raise self.error
        return ToolOutcome(call_id=call_id, blocks=self.blocks)


@dataclass
class FakeSearch:
    chunks: list[RankedChunk] = field(default_factory=list)

    def search(self, session: Any, c: UserContext, query: str, **kwargs: Any) -> list[RankedChunk]:
        return list(self.chunks)


def chunk(source: str = SOURCE, content: str = TEXT) -> RankedChunk:
    return RankedChunk(
        chunk_id=uuid.uuid4(),
        document_id=DOC,
        version_id=uuid.uuid4(),
        version_no=2,
        page_from=1,
        page_to=1,
        doc_type="circular",
        title="Quarterly examination timetable (revised)",
        issued_on=None,
        content=content,
        score=0.5,
        source=source,
    )


def engine(
    gateway: ScriptedGateway,
    tools: Sequence[FakeTool] = (),
    search: FakeSearch | None = None,
    *,
    telugu: bool = False,
    prompt: Any = PROMPT,
) -> AnswerEngine:
    """The engine; ``telugu``: SOS_TELUGU_ENABLED (ADR-0036), with its prompt when on."""
    return AnswerEngine(
        gateway=gateway,
        tools={t.name: cast(OfferedTool, t) for t in tools},
        search=cast(DocumentSearch, search or FakeSearch()),
        config=CONFIG,
        prompt=prompt,
        telugu=telugu,
    )


def search_tool(*blocks: SearchResultBlock) -> FakeTool:
    return FakeTool(
        "search_documents",
        "document.read",
        blocks or (SearchResultBlock(SOURCE, "Circular · Timetable (p.1)", TEXT),),
    )


def run(
    eng: AnswerEngine, question: str = "When do quarterly exams begin?", c: UserContext = READER
) -> Any:
    return eng.run(cast(Any, object()), c, question, query_id=uuid.uuid4(), school_name="Synthetic")


def cited(text: str, source: str = SOURCE, cited_text: str = TEXT) -> AnswerSegment:
    return AnswerSegment(text, (Citation(source, cited_text),))


def test_FR_KB_005_valid_citation_is_kept_and_numbered() -> None:
    gw = ScriptedGateway([turn(calls=[search_call()]), turn(cited("Exams begin on 22/09/2026."))])
    answer = run(engine(gw, [search_tool()]))
    assert answer.status == "answered"
    assert answer.mode == "full"
    assert answer.route == "documents"
    assert answer.segments[0].text.endswith("[1]")
    assert [(c.index, c.source) for c in answer.cited] == [(1, SOURCE)]
    assert answer.provided == (SOURCE,)
    assert answer.model_ids == ("claude-sonnet-5",)
    assert (answer.input_tokens, answer.output_tokens) == (200, 40)


def test_FR_KB_005_citation_to_a_source_not_given_is_dropped_and_answer_is_not_found() -> None:
    gw = ScriptedGateway(
        [turn(calls=[search_call()]), turn(cited("Exams begin on 22/09/2026.", source=OTHER))]
    )
    answer = run(engine(gw, [search_tool()]))
    assert answer.status == "not_found"
    assert answer.refused
    assert answer.cited == ()
    assert answer.citations_dropped == 1
    assert answer.text == CONFIG.answer_checks.not_found.en


def test_FR_KB_005_cited_text_must_be_in_the_block() -> None:
    fabricated = "Quarterly examinations begin on 01/01/2027"
    gw = ScriptedGateway(
        [turn(calls=[search_call()]), turn(cited("Exams begin 01/01/2027.", cited_text=fabricated))]
    )
    answer = run(engine(gw, [search_tool()]))
    assert answer.status == "not_found"
    assert answer.citations_dropped == 1


def test_FR_KB_005_cited_text_matches_after_whitespace_normalisation() -> None:
    spaced = "Quarterly   examinations\nbegin on 22/09/2026"
    gw = ScriptedGateway(
        [turn(calls=[search_call()]), turn(cited("Exams begin on 22/09/2026.", cited_text=spaced))]
    )
    assert run(engine(gw, [search_tool()])).status == "answered"


def test_FR_KB_007_no_tool_results_answers_not_found_in_the_question_language() -> None:
    gw = ScriptedGateway([turn(AnswerSegment("ఈత కొలను 2026లో తెరుస్తారు."))])
    answer = run(engine(gw, [search_tool()], telugu=True), question="పాఠశాల ఈత కొలను ఎప్పుడు తెరుస్తారు?")
    assert answer.status == "not_found"
    assert answer.language == "te"
    assert answer.text == CONFIG.answer_checks.not_found.te


def test_FR_KB_006_code_mixed_telugu_question_gets_the_telugu_not_found() -> None:
    gw = ScriptedGateway([turn(AnswerSegment("Nothing."))])
    answer = run(engine(gw, [search_tool()], telugu=True), question="9B ఫీల్డ్ ట్రిప్ ఎప్పుడు?")
    assert answer.language == "mixed"
    assert answer.text == CONFIG.answer_checks.not_found.te


def test_docs_06_s9_rule3_mostly_uncited_facts_fall_back_to_search_only() -> None:
    gw = ScriptedGateway(
        [
            turn(calls=[search_call()]),
            turn(
                cited("Exams begin on 22/09/2026."),
                AnswerSegment("Fees are due on 05/10/2026."),
                AnswerSegment("Results come on 30/10/2026."),
            ),
        ]
    )
    answer = run(engine(gw, [search_tool()]))
    assert answer.status == "search_only"
    assert answer.mode == "search_only"
    assert answer.segments == ()
    assert [c.source for c in answer.cited] == [SOURCE]
    assert answer.uncited_factual == 2


def test_SEC_019_external_links_and_html_are_removed_from_the_answer() -> None:
    gw = ScriptedGateway(
        [
            turn(calls=[search_call()]),
            turn(
                cited(
                    "Exams begin on 22/09/2026. <script>x()</script> See [here](https://evil.example)"
                    " or www.evil.example and [the circular](sos://doc/x)."
                )
            ),
        ]
    )
    text = run(engine(gw, [search_tool()])).text
    assert "http" not in text
    assert "www." not in text
    assert "<script>" not in text
    assert "(sos://doc/x)" in text


def test_invariant_4_aadhaar_in_model_output_is_masked() -> None:
    body = "73920184556"
    number = body + verhoeff_check_digit(body)  # synthetic, Verhoeff-valid
    spaced = f"{number[:4]} {number[4:8]} {number[8:]}"
    out = sanitise(f"Number {spaced} is on file.")
    assert number not in out.replace(" ", "")
    assert number[-4:] in out


def test_FR_KB_011_budget_exhausted_answers_search_only_with_the_reason() -> None:
    gw = ScriptedGateway([BudgetExhausted("used up")])
    answer = run(engine(gw, [search_tool()], FakeSearch([chunk()])))
    assert answer.status == "search_only"
    assert answer.mode == "search_only"
    assert answer.error_code == "ai_budget_exhausted"
    assert answer.message_key == "kb.errors.budget"
    assert [c.source for c in answer.cited] == [SOURCE]
    assert answer.segments == ()


def test_gateway_misuse_is_a_bug_not_a_fallback() -> None:
    gw = ScriptedGateway([GatewayMisuse("programming error")])
    with pytest.raises(GatewayMisuse):
        run(engine(gw, [search_tool()]))


def test_SEC_020_tools_are_offered_only_with_their_permission() -> None:
    records = FakeTool("find_students", "student.read_basic")
    docs = search_tool()
    gw = ScriptedGateway([turn(AnswerSegment("Nothing."))])
    run(engine(gw, [records, docs]), c=ctx("kb.ask", "document.read"))
    assert gw.seen_tools == [["search_documents"]]


def test_SEC_020_at_most_three_tool_rounds() -> None:
    gw = ScriptedGateway([turn(calls=[search_call(i)]) for i in range(1, 5)])
    tool = search_tool()
    answer = run(engine(gw, [tool]))
    assert tool.runs == CONFIG.limits.max_tool_rounds + 1
    assert gw.turns == []
    assert answer.status == "not_found"


def test_SEC_020_tool_results_are_trimmed_to_the_context_budget() -> None:
    limits = CONFIG.limits
    budget = limits.tool_result_context_tokens * limits.chars_per_token_estimate
    big = "word " * (budget // 10)
    blocks = tuple(
        SearchResultBlock(f"sos://doc/{uuid.UUID(int=i)}/v1#p1", "T", big) for i in range(1, 5)
    )
    gw = ScriptedGateway([turn(calls=[search_call()]), turn(AnswerSegment("Nothing."))])
    run(engine(gw, [search_tool(*blocks)]))
    sent = [i for i in gw.conversations[-1] if isinstance(i, ToolResultsMessage)]
    total = sum(len(b.title) + len(b.text) for m in sent for o in m.outcomes for b in o.blocks)
    assert 0 < total <= budget


def test_docs_06_s15_a_failing_tool_is_reported_to_the_model() -> None:
    broken = FakeTool("search_documents", "document.read", error=ConnectionError("down"))
    gw = ScriptedGateway([turn(calls=[search_call()]), turn(AnswerSegment("Could not search."))])
    answer = run(engine(gw, [broken]))
    results = [i for i in gw.conversations[-1] if isinstance(i, ToolResultsMessage)]
    assert results[0].outcomes[0].is_error
    assert answer.tools[0].error
    assert answer.status == "not_found"


def test_invariant_9_unknown_tool_call_runs_nothing() -> None:
    call = ToolCall(call_id="toolu_01", name="find_students", arguments={"query": "x"})
    records = FakeTool("find_students", "student.read_basic")
    gw = ScriptedGateway([turn(calls=[call]), turn(AnswerSegment("Nothing."))])
    run(engine(gw, [records]), c=ctx("kb.ask"))
    assert records.runs == 0


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("When is sports day?", "en"),
        ("తాగునీటి ట్యాంకుల శుభ్రత ఎప్పుడు?", "te"),
        ("DEO circular లో exam timings ఏమిటి?", "mixed"),
    ],
)
def test_FR_KB_006_language_by_script(text: str, expected: str) -> None:
    assert detect_language(text) == expected


def test_normalise_is_nfc_casefold_and_collapses_whitespace() -> None:
    assert normalise("  A\n\tB  ") == "a b"


# --- English first (ADR-0036): SOS_TELUGU_ENABLED off, the default ------------------------------

TELUGU_QUESTIONS = ("పాఠశాల ఈత కొలను ఎప్పుడు తెరుస్తారు?", "9B ఫీల్డ్ ట్రిప్ ఎప్పుడు?")


def _has_telugu(text: str) -> bool:
    return any("\u0c00" <= ch <= "\u0c7f" for ch in text)


@pytest.mark.parametrize("question", TELUGU_QUESTIONS, ids=["te", "mixed"])
def test_english_first_telugu_question_gets_the_english_not_found(question: str) -> None:
    gw = ScriptedGateway([turn(AnswerSegment("Nothing."))])
    answer = run(engine(gw, [search_tool()]), question=question)
    assert answer.status == "not_found"
    assert answer.language == "en"
    assert answer.text == CONFIG.answer_checks.not_found.en


@pytest.mark.parametrize("question", TELUGU_QUESTIONS, ids=["te", "mixed"])
def test_english_first_telugu_question_is_accepted_searched_and_answered_in_english(
    question: str,
) -> None:
    gw = ScriptedGateway([turn(calls=[search_call()]), turn(cited("Exams begin on 22/09/2026."))])
    english_prompt = load_prompt("answer_system", 3)
    answer = run(engine(gw, [search_tool()], prompt=english_prompt), question=question)
    assert answer.status == "answered"
    assert answer.language == "en"
    assert not _has_telugu(answer.text)
    # The question went to the model as written, with the English-only rule and header flag.
    first = gw.conversations[0][0]
    assert isinstance(first, UserMessage)
    assert first.text == question
    assert first.english is True
    assert ENGLISH_ONLY in gw.systems[0]


def test_english_first_a_telugu_answer_is_never_shown() -> None:
    """A model that ignores the English rule: its Telugu prose is replaced by the search-only
    view of the cited passages (the school's own text)."""
    telugu_prose = cited("పరీక్షలు 22/09/2026న ప్రారంభమవుతాయి.")
    gw = ScriptedGateway([turn(calls=[search_call()]), turn(telugu_prose)])
    answer = run(engine(gw, [search_tool()]), question=TELUGU_QUESTIONS[0])
    assert answer.status == "search_only"
    assert answer.language == "en"
    assert answer.segments == ()
    assert [c.source for c in answer.cited] == [SOURCE]
    # With the switch on the same answer is kept (FR-KB-006).
    gw_on = ScriptedGateway([turn(calls=[search_call()]), turn(telugu_prose)])
    on = run(engine(gw_on, [search_tool()], telugu=True), question=TELUGU_QUESTIONS[0])
    assert on.status == "answered"
    assert on.language == "te"


def test_english_first_composition_picks_the_english_prompt() -> None:
    from app.knowledge import composition

    assert composition.answer_prompt(False) == composition.ENGLISH_ANSWER_PROMPT
    assert composition.answer_prompt(True) == composition.ANSWER_PROMPT
    assert ENGLISH_ONLY in load_prompt(*composition.ENGLISH_ANSWER_PROMPT).text
    assert ENGLISH_ONLY not in load_prompt(*composition.ANSWER_PROMPT).text


# --- per-sentence citations (docs/06 §9 rule 3 as built; FR-KB-005, FR-KB-007, invariant 8) ---


def answered(*segments: AnswerSegment, telugu: bool = False, tool: FakeTool | None = None) -> Any:
    gw = ScriptedGateway([turn(calls=[search_call()]), turn(*segments)])
    return run(engine(gw, [tool or search_tool()], telugu=telugu))


def test_FR_KB_005_an_uncited_factual_sentence_is_dropped_and_the_rest_is_kept() -> None:
    answer = answered(
        cited("Exams begin on 22/09/2026."),
        cited(" They start at 09:30."),
        cited(" Students carry hall tickets."),
        AnswerSegment(" Results come on 30/10/2026."),
    )
    assert answer.status == "answered"
    assert "30/10/2026" not in answer.text
    assert answer.text == (
        "Exams begin on 22/09/2026. [1] They start at 09:30. [1] Students carry hall tickets. [1]"
    )
    assert answer.uncited_factual == 1
    assert answer.sentences_dropped == 1


@pytest.mark.parametrize(
    "claim",
    [
        " The office can tell you more about it.",  # a claim without digits
        " Fees are not due during the exams.",  # negation is a claim too
        " Yes.",
    ],
)
def test_FR_KB_007_an_uncited_claim_without_figures_is_dropped(claim: str) -> None:
    answer = answered(cited("Exams begin on 22/09/2026."), AnswerSegment(claim))
    assert answer.status == "answered"
    assert answer.text == "Exams begin on 22/09/2026. [1]"
    assert answer.sentences_dropped == 1


def test_non_factual_sentences_need_no_citation() -> None:
    answer = answered(
        AnswerSegment("Here is what the timetable says:"),
        cited(" Exams begin on 22/09/2026."),
        AnswerSegment(" I could not find the results date in the school records."),
    )
    assert answer.status == "answered"
    assert answer.text == (
        "Here is what the timetable says: Exams begin on 22/09/2026. [1] "
        "I could not find the results date in the school records."
    )
    assert answer.sentences_dropped == 0
    assert answer.uncited_factual == 0


def test_FR_KB_005_a_native_citation_supports_every_sentence_of_its_block() -> None:
    answer = answered(cited("Exams begin on 22/09/2026. Students carry hall tickets."))
    assert answer.text == "Exams begin on 22/09/2026. Students carry hall tickets. [1]"


def test_FR_KB_005_an_uncited_sentence_in_the_middle_is_cut_cleanly() -> None:
    answer = answered(
        cited("Exams begin on 22/09/2026."),
        AnswerSegment(" Results come on 30/10/2026. The office is open."),
        cited(" They start at 09:30."),
        cited(" Students carry hall tickets."),
        cited(" Hall tickets are checked at 09:30."),
    )
    assert answer.status == "answered"
    assert answer.text == (
        "Exams begin on 22/09/2026. [1] They start at 09:30. [1] "
        "Students carry hall tickets. [1] Hall tickets are checked at 09:30. [1]"
    )
    assert answer.sentences_dropped == 2
    assert all(s.text.strip() for s in answer.segments)


def test_docs_06_s9_rule3_the_answer_losing_its_core_falls_back_to_search_only() -> None:
    answer = answered(
        cited("Exams begin on 22/09/2026."),
        cited(" They start at 09:30."),
        AnswerSegment(" Results come on 30/10/2026."),  # 1 of 3 figures uncited: > 0.30
    )
    assert answer.status == "search_only"
    assert answer.segments == ()
    assert [c.source for c in answer.cited] == [SOURCE]
    assert answer.uncited_factual == 1


def test_FR_KB_005_multiple_markers_on_one_sentence() -> None:
    second = SearchResultBlock(OTHER, "Circular · Hall tickets (p.1)", "Carry hall tickets daily.")
    tool = search_tool(SearchResultBlock(SOURCE, "Circular · Timetable (p.1)", TEXT), second)
    both = AnswerSegment(
        "Exams begin on 22/09/2026 and hall tickets are needed.",
        (Citation(SOURCE, TEXT), Citation(OTHER, "Carry hall tickets daily.")),
    )
    answer = answered(both, tool=tool)
    assert answer.text == "Exams begin on 22/09/2026 and hall tickets are needed. [1][2]"
    assert [c.source for c in answer.cited] == [SOURCE, OTHER]


def test_FR_KB_005_an_uncited_list_item_is_removed_with_its_line() -> None:
    answer = answered(
        AnswerSegment("Key dates:"),
        cited("\n- Exams begin on 22/09/2026."),
        AnswerSegment("\n- Results come on 30/10/2026."),
        cited("\n- Papers start at 09:30."),
        cited("\n- Hall tickets are needed from 22/09/2026."),
    )
    assert answer.status == "answered"
    assert "Results" not in answer.text
    assert [s.text.strip() for s in answer.segments] == [
        "Key dates:",
        "- Exams begin on 22/09/2026. [1]",
        "- Papers start at 09:30. [1]",
        "- Hall tickets are needed from 22/09/2026. [1]",
    ]


def test_FR_KB_005_an_uncited_table_row_is_removed_and_the_header_kept() -> None:
    answer = answered(
        AnswerSegment("| Event | Date |\n|---|---|\n"),
        cited("| Exams | 22/09/2026 |"),
        AnswerSegment("\n| Results | 30/10/2026 |"),
        cited("\n| First paper | 09:30 |"),
        cited("\n| Hall tickets | 22/09/2026 |"),
    )
    assert answer.status == "answered"
    assert "Results" not in answer.text
    assert answer.segments[0].text.strip() == "| Event | Date |\n|---|---|"
    assert answer.sentences_dropped == 1


def test_FR_KB_006_telugu_sentences_are_checked_the_same_way() -> None:
    answer = answered(
        cited("పరీక్షలు 22/09/2026న ప్రారంభమవుతాయి."),
        cited(" మొదటి పేపర్ 09:30కి."),
        cited(" హాల్ టికెట్లు తీసుకురండి."),
        AnswerSegment(" ఫలితాలు 30/10/2026న వస్తాయి."),
        telugu=True,
    )
    assert answer.status == "answered"
    assert "30/10/2026" not in answer.text
    assert answer.sentences_dropped == 1


def test_english_first_answer_language() -> None:
    assert answer_language("te", telugu=False) == "en"
    assert answer_language("mixed", telugu=False) == "en"
    assert answer_language("en", telugu=False) == "en"
    assert answer_language("te", telugu=True) == "te"
    assert answer_language("mixed", telugu=True) == "mixed"


def test_FR_LANG_016_telugu_answers_stay_off_and_fp10_changes_no_ai_behaviour(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AI answers stay English by default (``SOS_TELUGU_ENABLED`` off until the live Telugu eval
    gates pass); the FP-10 review records of parent texts never decide the answer language."""
    from app.core import telugu_review
    from app.core.config import Environment, Settings
    from app.knowledge.composition import build_runtime

    settings = Settings(env=Environment.CI)
    assert settings.telugu_enabled is False
    for unreviewed in ([], ["messaging.template.school_notice"]):
        monkeypatch.setattr(telugu_review, "unreviewed_keys", lambda keys=None, u=unreviewed: u)
        runtime = build_runtime(settings)
        assert runtime.telugu is False
        assert answer_language("te", telugu=runtime.telugu) == "en"
        on = build_runtime(Settings(env=Environment.CI, telugu_enabled=True))
        assert on.telugu is True  # only the switch decides, not the parent-text reviews


FEE_SOURCE = f"sos://doc/{uuid.UUID(int=9)}/v1#p1"
FEE_TEXT = "Tuition fee for Class IX is ₹10,000 per term. Pay at the office."
FEE_CITED = "Tuition fee for Class IX is ₹10,000 per term."


def fee_tool() -> FakeTool:
    return search_tool(SearchResultBlock(FEE_SOURCE, "Circular · Fees 2026-27 (p.1)", FEE_TEXT))


def test_FR_KB_005_W3_08_a_native_citation_must_carry_the_statements_numbers() -> None:
    """Audit 2026-10-04 W3-08: on the native-citation path (Anthropic fallback) a statement
    whose figure is not in the cited passage loses its citation, as on the Gemini marker path
    (``require_numbers_in_passage``): a real sentence saying ₹10,000 does not support ₹12,000."""
    wrong = AnswerSegment(
        "The tuition fee is ₹12,000 per term.", (Citation(FEE_SOURCE, FEE_CITED),)
    )
    answer = answered(wrong, tool=fee_tool())
    assert answer.status == "not_found"
    assert "12,000" not in answer.text
    assert answer.citations_dropped == 1


def test_FR_KB_005_W3_08_native_numbers_may_come_from_the_title_and_roman_class() -> None:
    right = AnswerSegment(
        "- The Class 9 tuition fee for 2026-27 is ₹10,000 per term.",
        (Citation(FEE_SOURCE, FEE_CITED),),
    )
    answer = answered(right, tool=fee_tool())
    assert answer.status == "answered"
    assert answer.citations_dropped == 0
    assert "₹10,000" in answer.text


def test_FR_KB_005_W3_08_each_sentence_of_a_native_segment_is_checked() -> None:
    mixed = AnswerSegment(
        "The tuition fee is ₹10,000 per term. A late fee of ₹500 applies.",
        (Citation(FEE_SOURCE, FEE_CITED),),
    )
    answer = answered(mixed, tool=fee_tool())
    assert answer.status == "not_found"
    assert answer.citations_dropped == 1


def _marked(text: str, *blocks: SearchResultBlock) -> Any:
    """The whole marker path (Gemini): passages numbered, markers read, then the engine."""
    passages = [Passage(n, b) for n, b in enumerate(blocks, start=1)]
    marked = segments_from_markers(
        text, passages, require_numbers=True, sentences=CONFIG.answer_checks.sentences
    )
    gw = ScriptedGateway([turn(calls=[search_call()]), turn(*marked.segments)])
    return run(engine(gw, [search_tool(*blocks)]))


def test_FR_KB_130_a_statement_may_rest_on_two_passages_of_one_page() -> None:
    """A2-2: a page can be several passages (and a student field several recorded values) with
    ONE source. A statement citing two of them kept only the first citation, so its other
    numbers looked unsupported and a correct answer became "not found"."""
    answer = _marked(
        "Exams begin on 22/09/2026 and end on 30/09/2026 [1][2].",
        SearchResultBlock(SOURCE, "Timetable (p.1)", "Exams begin on 22/09/2026."),
        SearchResultBlock(SOURCE, "Timetable (p.1)", "The last exam is on 30/09/2026."),
    )
    assert answer.status == "answered", answer.text
    assert answer.text.endswith("[1]")
    assert [(c.index, c.source) for c in answer.cited] == [(1, SOURCE)]


def test_FR_KB_130_a_source_chip_shows_the_title_of_the_passage_it_quotes() -> None:
    answer = _marked(
        "It was 12/08/2010 [2].",
        SearchResultBlock(SOURCE, "Date of birth (recorded 01/07/2026)", "It is 21/08/2010."),
        SearchResultBlock(SOURCE, "Date of birth (recorded 03/04/2025)", "It is 12/08/2010."),
    )
    assert [(c.title, c.snippet) for c in answer.cited] == [
        ("Date of birth (recorded 03/04/2025)", "It is 12/08/2010.")
    ]
