"""Offline, deterministic provider for local development and CI (``SOS_KB_PROVIDER_MODE=fake``).

Refused in staging/prod (``Settings`` guard and :func:`app.knowledge.gateway.build_gateway`).
It speaks the Messages API shape, so the gateway's redaction, parsing, metering, budgets and
breaker run exactly as in live mode, and the same inputs always give the same outputs:

- A question with tools offered (and ``tool_choice`` not ``none``): the one tool a phrase of the
  question names (``routing.single_tool_intents`` of ``models.yaml``: "how many students", "fire
  noc"), without arguments; else ``search_documents`` with the question as ``query`` when that
  tool is offered; otherwise answers "not found".
- After tool results: a grounded answer, one text block per ``search_result`` (at most three,
  in order), each citing its source with the block's full text as ``cited_text``
  (``search_result_location``, docs/06 §7, §9) and saying the sentence of it that has most of the
  question's words. A search always finds something: a passage with less than
  :data:`_ENOUGH` of the question's words is no answer (FR-QA5-082; the demo school's "bus fare"
  question). No results, or none that fits: an honest "not found" in the
  question's script (Telugu or English). With the English-first prompt (ADR-0036,
  :mod:`.fake_language`) everything it writes is English: "not found" in English, and a cited
  Telugu sentence is described in English instead of copied.
- Structured output (``output_config.format``): circular readings and parent notices from the
  deterministic rules of :mod:`.fake_circulars`, chunk contexts from :mod:`.fake_contextual`
  (title, subject line and nearest heading of the document in the system prompt), the Ask
  conversation roles (rewrite, summary, follow-ups, memory screen) from
  :mod:`.fake_conversations`; any other schema gets a minimal instance.

Token counts are estimates (4 characters per token) so metering and budgets can be exercised.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Iterator, Mapping, Sequence
from typing import Any

from app.knowledge.config.llm import load_llm_config
from app.knowledge.contextual.rules import SCHEMA_TAG as CONTEXT_SCHEMA_TAG
from app.knowledge.gateway.fake_circulars import structured_reply
from app.knowledge.gateway.fake_contextual import contextual_reply
from app.knowledge.gateway.fake_conversations import conversation_reply
from app.knowledge.gateway.fake_language import ENGLISH_STAND_IN, english_only, has_telugu
from app.knowledge.gateway.schema_check import example
from app.knowledge.gateway.transport import MessagesRequest

NOT_FOUND_EN = "I could not find this in the school records you can access."
NOT_FOUND_TE = "మీరు చూడగలిగే పాఠశాల రికార్డుల్లో ఇది కనబడలేదు."
_TELUGU = re.compile(r"[ఀ-౿]")
_MAX_CITED = 3


def _tokens(text: str) -> int:
    return max(1, math.ceil(len(text) / 4))


def _blocks(message: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    content = message.get("content")
    return [b for b in content if isinstance(b, Mapping)] if isinstance(content, list) else []


def _question(messages: Sequence[Mapping[str, Any]]) -> str:
    for message in reversed(messages):
        if message.get("role") != "user":
            continue
        texts = [b["text"] for b in _blocks(message) if b.get("type") == "text"]
        if texts:
            return str(texts[-1])
    return ""


def _search_results(messages: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    found: list[Mapping[str, Any]] = []
    for message in messages:
        for block in _blocks(message):
            if block.get("type") != "tool_result":
                continue
            content = block.get("content")
            if isinstance(content, list):
                found += [
                    r
                    for r in content
                    if isinstance(r, Mapping) and r.get("type") == "search_result"
                ]
    return found


def _system(body: Mapping[str, Any]) -> str:
    system = body.get("system")
    if isinstance(system, str):
        return system
    if isinstance(system, list):
        return "".join(str(b.get("text", "")) for b in system if isinstance(b, Mapping))
    return ""


_SENTENCE = re.compile(r"(?<=[.!?।])\s+(?=\S)|\n+")
_WORD = re.compile(r"[a-z0-9]+")
_ENOUGH = 0.6
# Words of a question that say nothing about what is asked for.
_SMALL = frozenset(
    _WORD.findall(
        "a about after all an and any are at be before by can could did do does for from had "
        "has have he her his how i in is it its me my no not of on or our please ref say says she "
        "so tell than that the their them there they this to us was we were what when where "
        "which who whom why will with would you your"
    )
)


def _is_code(word: str) -> bool:
    """A reference or code ("ref 3fa9c1", "Q-20417"): longer than a year or a class and not all
    letters. A model does not look for it in a passage, so it is no word of the question."""
    return len(word) > 4 and not word.isalpha()


def _stems(text: str) -> set[str]:
    """The words of ``text`` by their first letters, so that "exams" is in "examinations"."""
    return {w[:4] for w in _WORD.findall(text.lower()) if w not in _SMALL and not _is_code(w)}


def _asked_parts(question: str) -> list[set[str]]:
    """The words of each sentence of a question: "I prefer answers in Telugu. When does the club
    meet?" asks only the second (the first is for the memory), as a model reads it."""
    return [p for p in (_stems(s) for s in _sentences(question)) if p]


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENTENCE.split(text.strip()) if s.strip()] or [text.strip()]


def _fits(parts: Sequence[set[str]], passage: str) -> bool:
    """Only the English words count: a Telugu passage fits a question asked in Telugu (``parts``
    is then empty), never one asked in English. One sentence of the question is enough."""
    found = _stems(passage)
    return not parts or any(len(p & found) >= math.ceil(len(p) * _ENOUGH) for p in parts)


def _best_sentence(asked: set[str], text: str) -> str:
    """The first of the sentences with most of the question's words (the first one of all for a
    question without any, such as one in Telugu). A question in the passage (a verified answer
    repeats its own) says nothing."""
    said = [s for s in _sentences(text) if not s.endswith("?")] or _sentences(text)
    return max(said, key=lambda s: len(asked & _stems(s)))[:300]


def _tool_call(question: str, tools: set[Any]) -> tuple[str, dict[str, Any]] | None:
    """The tool a model would call first, and its arguments."""
    words = " ".join(question.lower().replace("\u2019", "'").split())
    for name, phrases in load_llm_config().routing.single_tool_intents.items():
        if name in tools and any(phrase in words for phrase in phrases):
            by_class = name == "count_students" and "class" in words
            return name, {"group_by": "class"} if by_class else {}
    return ("search_documents", {"query": question}) if "search_documents" in tools else None


def _last_tool(messages: Sequence[Mapping[str, Any]]) -> str:
    names = [b.get("name") for m in messages for b in _blocks(m) if b.get("type") == "tool_use"]
    return str(names[-1]) if names else ""


class FakeTransport:
    """Deterministic Messages API stand-in. ``record=True`` keeps every request body sent."""

    name = "fake"

    def __init__(self, *, record: bool = False) -> None:
        self._record = record
        self.sent: list[Mapping[str, Any]] = []

    def send(self, request: MessagesRequest) -> Mapping[str, Any]:
        body = request.body
        if self._record:
            self.sent.append(body)
        messages: list[Mapping[str, Any]] = list(body.get("messages") or ())
        output_format = (body.get("output_config") or {}).get("format")
        if isinstance(output_format, Mapping):
            schema = output_format["schema"]
            request_text = _question(messages)
            reply: dict[str, Any] | None
            if schema.get("description") == CONTEXT_SCHEMA_TAG:
                reply = contextual_reply(_system(body), request_text)
            else:
                reply = structured_reply(schema, request_text)
            if reply is None:
                reply = conversation_reply(schema, request_text, _system(body))
            value = reply if reply is not None else example(schema)
            text = json.dumps(value, ensure_ascii=False)
            content: list[dict[str, Any]] = [{"type": "text", "text": text}]
            stop = "end_turn"
        else:
            content, stop = self._turn(body, messages)
        out_text = json.dumps(content, ensure_ascii=False)
        return {
            "id": "msg_fake",
            "type": "message",
            "role": "assistant",
            "model": body.get("model", "fake"),
            "content": content,
            "stop_reason": stop,
            "usage": {
                "input_tokens": _tokens(json.dumps(body, ensure_ascii=False, default=str)),
                "output_tokens": _tokens(out_text),
            },
        }

    def stream(self, request: MessagesRequest) -> Iterator[Mapping[str, Any]]:
        """The same response as :meth:`send`, as Messages API stream events: text in pieces
        of at most :data:`STREAM_WORDS` words, citations after their text, tool input as
        JSON in two pieces. Deterministic: the same request always streams the same events."""
        return _stream_events(self.send(request))

    def _turn(
        self, body: Mapping[str, Any], messages: Sequence[Mapping[str, Any]]
    ) -> tuple[list[dict[str, Any]], str]:
        question = _question(messages)
        results = _search_results(messages)
        answered_tools = any(b.get("type") == "tool_result" for m in messages for b in _blocks(m))
        tools = {t.get("name") for t in body.get("tools") or () if isinstance(t, Mapping)}
        forbidden = (body.get("tool_choice") or {}).get("type") == "none"
        wanted = None if answered_tools or forbidden else _tool_call(question, tools)
        if wanted:
            rounds = sum(1 for m in messages if m.get("role") == "assistant")
            call = {
                "type": "tool_use",
                "id": f"toolu_fake_{rounds + 1:02d}",
                "name": wanted[0],
                "input": wanted[1],
            }
            return [call], "tool_use"
        english = english_only(_system(body))
        parts = [] if has_telugu(question) else _asked_parts(question)
        asked: set[str] = set().union(*parts)
        searched = _last_tool(messages) in ("", "search_documents")
        content: list[dict[str, Any]] = []
        texts = [
            "".join(
                str(b.get("text", "")) for b in r.get("content") or () if isinstance(b, Mapping)
            )
            for r in results
        ]
        order = list(range(len(results)))
        if not searched:
            # A records tool returns every row (the whole compliance register): the rows that
            # name what was asked come first, and only they when there are any ("fire NOC").
            hits = [len(asked & _stems(f"{results[i].get('title')} {texts[i]}")) for i in order]
            order = [i for i in order if hits[i] == max(hits)] if max(hits, default=0) else order
        for index in order:
            result, text = results[index], texts[index]
            if len(content) == _MAX_CITED:
                break
            if searched and not _fits(parts, f"{result.get('title')} {text}"):
                continue
            citation = {
                "type": "search_result_location",
                "source": result.get("source"),
                "title": result.get("title"),
                "cited_text": text,
                "search_result_index": index,
                "start_block_index": 0,
                "end_block_index": 1,
            }
            said = f"{result.get('title')}: {_best_sentence(asked, text)}"
            content.append(
                {
                    "type": "text",
                    "text": ENGLISH_STAND_IN if english and has_telugu(said) else said,
                    "citations": [citation],
                }
            )
        if not content:
            telugu = _TELUGU.search(question) and not english
            text = NOT_FOUND_TE if telugu else NOT_FOUND_EN
            return [{"type": "text", "text": text}], "end_turn"
        return content, "end_turn"


STREAM_WORDS = 3
_PIECE = re.compile(r"(?:\S+\s*){1,3}|\s+")


def text_pieces(text: str) -> list[str]:
    """``text`` cut after every :data:`STREAM_WORDS` words (whitespace kept, nothing lost)."""
    return _PIECE.findall(text) or ([text] if text else [])


def _stream_events(response: Mapping[str, Any]) -> Iterator[dict[str, Any]]:
    usage = response.get("usage") or {}
    yield {
        "type": "message_start",
        "message": {
            "id": response.get("id"),
            "type": "message",
            "role": "assistant",
            "model": response.get("model"),
            "content": [],
            "stop_reason": None,
            "usage": {"input_tokens": usage.get("input_tokens", 0), "output_tokens": 1},
        },
    }
    for index, block in enumerate(response.get("content") or ()):
        if block.get("type") == "text":
            yield {
                "type": "content_block_start",
                "index": index,
                "content_block": {"type": "text", "text": ""},
            }
            for piece in text_pieces(str(block.get("text", ""))):
                yield {
                    "type": "content_block_delta",
                    "index": index,
                    "delta": {"type": "text_delta", "text": piece},
                }
            for citation in block.get("citations") or ():
                yield {
                    "type": "content_block_delta",
                    "index": index,
                    "delta": {"type": "citations_delta", "citation": citation},
                }
        else:
            start = {k: v for k, v in block.items() if k != "input"}
            yield {
                "type": "content_block_start",
                "index": index,
                "content_block": {**start, "input": {}},
            }
            raw = json.dumps(block.get("input") or {}, ensure_ascii=False)
            for piece in (raw[: len(raw) // 2], raw[len(raw) // 2 :]):
                yield {
                    "type": "content_block_delta",
                    "index": index,
                    "delta": {"type": "input_json_delta", "partial_json": piece},
                }
        yield {"type": "content_block_stop", "index": index}
    yield {
        "type": "message_delta",
        "delta": {"stop_reason": response.get("stop_reason")},
        "usage": {"output_tokens": usage.get("output_tokens", 0)},
    }
    yield {"type": "message_stop"}


__all__ = ["NOT_FOUND_EN", "NOT_FOUND_TE", "STREAM_WORDS", "FakeTransport", "text_pieces"]
