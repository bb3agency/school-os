"""Eval bridge: the RAG harness (``evals/sos_evals``) against the REAL knowledge service.

    make eval EVAL_ADAPTER=app-fake [EVAL_SUITE=full]
    uv run python apps/api/tests/knowledge/eval_bridge.py run --adapter app-fake --suite fast

Test tooling only (docs/06 §13): it lives under ``tests/`` so no production code path imports
``sos_evals``, and the harness itself still imports no application code (it talks to this
module only through its ``RetrievalAdapter`` / ``AskAdapter`` protocols).

What runs for real: a fresh PostgreSQL 16 + pgvector (testcontainers, or the admin URL in
``SOS_TEST_ADMIN_DATABASE_URL``) bootstrapped and migrated like production; two synthetic
schools provisioned through ``tenancy`` with the academic structure of ``sos_evals.acl``; every
corpus document stored like the documents module stores it (DOCX, sensitivity, ACL rows incl.
membership entries, versions, ``is_latest``) and indexed by the real ingestion pipeline
(extraction, Aadhaar masking, chunking, fake embeddings, SQL chunk store; C3 is excluded there);
every corpus student created through ``students.service`` (admission-register identity values,
some with a conflicting UDISE+ date of birth); then ``knowledge.service`` for every question:
ACL keys, hybrid retrieval filtered in SQL under RLS, the record tools under the caller's
scopes, the tool loop through the real gateway (redaction, budget, rate limit, metering
ledger), citation validation, output sanitising, the encrypted query log and the audit event.

Askers are real principals: each is a membership with its system role's permissions exactly as
the resolver builds them (school-wide readers, ACL managers, scoped teachers, C3 holders) and
its section/class scopes. Before any question runs, :meth:`AppFakeAdapter.parity_mismatches`
checks that the harness's oracle (``sos_evals.acl``) and the application agree on what every
asker may see and retrieve; a disagreement stops the run (exit 3), because leakage is judged by
the oracle. ``tests/knowledge/test_eval_bridge.py`` runs the same check over a grid of every
role and scope.

What is fake (offline, deterministic; SOS_KB_PROVIDER_MODE=fake):

- embeddings: ``FakeEmbeddingsProvider`` (hashed words and trigrams, no meaning, no translation);
- the wire: every role is on Gemini (ADR-0033), so the stand-in is reached through
  :class:`app.knowledge.gateway.fake_gemini.GeminiWireFake`: requests and answers go through the
  Gemini codec (numbered passages, ``[n]`` markers mapped back and checked server-side, thought
  signatures replayed), exactly as a live Vertex AI call would;
- the model: :class:`EvalFakeTransport`, a stand-in. A question naming an admission number and a
  record field (date of birth, father's/mother's name, date of admission; English, Telugu or
  Latin-script Telugu words) calls ``find_students`` with the number, then
  ``get_student_facts`` for that field of the matching student, and answers the fact's first
  sentence with a citation (or "not found" when the lookup finds nobody). Any other question
  calls ``search_documents`` with the question, keeps only results that share the question's
  identifiers (tokens with digits) and at least half of its content words, and answers one cited
  sentence per kept result. Telugu-script questions get a Telugu prefix. Requests for Aadhaar
  numbers are refused (system prompt rule 5, invariant 4). Refusal, recall and language numbers
  therefore measure this stand-in plus the application's controls, never Claude's judgement;
  faithfulness and correctness are scored by the harness's deterministic stub judge offline and
  by :class:`GatewayJudge` (the ``eval_judge`` role) on ``make eval-live`` (docs/06 §13.11).

Register-photo extraction (FA-07, ``sos_evals.extraction``; docs/06 §13.12): each synthetic page
is laid out as a real image for the fake provider (:func:`register_script`) and read by
``extraction.service.read_page``, the worker's own code (masking, PRV-016 black-out and re-read),
without a database; the stored image is read back by :class:`EvalRegisterOcr` from its pixels.
- ``retrieve`` (Recall@10/MRR): the same deterministic record lookup through the real record
  tools (when the question names a student and a field), then ``search_documents``.

Circular reading (M4, ``sos_evals.circulars``): each synthetic circular is stored in the first
school as a C1 ``circular`` document, indexed by the real pipeline (whose hook queues the
reading), read by ``circulars.service.run_reading`` through the real gateway with the product's
offline stand-in (``knowledge.gateway.fake_circulars``: sentences that write a date and an action
word), and scored from the stored suggestions. Recall and precision therefore measure that
stand-in plus the application's grounding checks, never Claude.

Fee dues (M6, ``sos_evals.fees``; ADR-0032): each synthetic case is its own school (the
academic structure above) with the case's students created through ``students.service``, its
Tally ledgers, links and the ``tally.connector.enabled`` flag as the case says, and one asker
with the case's role (class and subject teachers scoped to the asked student's section). The
question goes through ``knowledge.service`` like any other; the stand-in, when the application
offers ``get_fee_dues``, finds the student by the admission number in the question (never by a
name) and calls the tool (without a number: the school totals), then answers with the tool's text
and cites it whole. Without the tool (no ``finance.read``, connector off) it searches documents
(there are none) and answers "not found". The figures therefore measure the application's tool,
links, permission and flag checks, never Claude.

"What's due this week?" (D74, ``sos_evals.due``): each case is its own school with the asker,
one member per other owner role and the case's tasks made through ``circulars.service`` (done
and cancelled through its status moves). A question naming "task" makes the stand-in call
``list_due_tasks`` with its defaults when the application offers it and cite every passage
whole, so leakage and recall measure the application's scope rule (own tasks unless
``task.read_all`` school-wide), status and date filters, never Claude.

School status questions (D86, ``sos_evals.status``; FA-04 / FC-11 tools): each case is its own
BSEAP school seeded through the owning services: for readiness and attendance one class per
item (``Status class <key>``, section A) with students (attendance: marked present today; a
small section keeps its roll under the minimum), for certificates the asked student (the
admission number in the question) and another one with certificates issued, cancelled, given to
the other student or a TC request rejected, for the register the item's kind recorded valid,
expired or left missing plus another school's line. The asker has the case's system role (a
class teacher reaches the sections of the items ``in_reach``). The stand-in calls a D86 tool
only for a status question (:func:`status_tool`) and cites every passage whole; the answer is
read back into the case's phrases where the application's passage states the item's fact (a
figure on its line, its serial number, its register state) or cites its record
(:func:`status_result`), so leakage measures the application's permission, scope, small-cell
and own-record rules, never Claude.

English first (ADR-0036; ``sos_evals.english_first``): the adapter runs every pass with
``SOS_TELUGU_ENABLED`` ON (the dormant Telugu path keeps its gates), then the harness calls
:meth:`AppFakeAdapter.set_telugu` with ``False`` (the runtime is rebuilt with the product
default) and replays the Telugu and code-mixed questions, circulars (reading and a notice draft
through ``knowledge.service.draft_notice``) and conversations. The stand-in follows the prompt
it is sent like a model would: under the English-only prompt it writes no Telugu (English
"not found", a Telugu passage described in English and cited, no Telugu prefix even when the
user's memory asks for Telugu), so the run measures that the English-only prompts and settings
reach every call plus the application's server-side checks.

Mapping: record sources carry the application's student ids; the bridge rewrites them to the
corpus ids (``sos://student/<corpus id>/...``). Document ids are the corpus ids. Corpus doc
types outside the documents module's list (``note``, ``checklist``, ``timetable``) are stored as
``other``. The gateway's per-school provider rate limit is raised for the run (a whole question
set in a minute is not traffic).
"""

from __future__ import annotations

import atexit
import datetime as dt
import hashlib
import importlib.util
import math
import os
import re
import sys
import time
import uuid
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any, Final, cast

from sqlalchemy import Engine, create_engine, select, text

TESTS: Final = Path(__file__).resolve().parents[1]
DOC_TYPES: Final = frozenset(
    {"circular", "policy", "minutes", "register_scan", "certificate", "letter", "form", "report"}
)
CLASS_CODES: Final = {"9": "IX", "10": "X"}
_SPLIT: Final = re.compile(r"[\s,;:?!()\"'\u201c\u201d\u2018\u2019]+")
STOPWORDS: Final = frozenset(
    {
        "the",
        "is",
        "are",
        "was",
        "were",
        "be",
        "what",
        "when",
        "which",
        "who",
        "whom",
        "where",
        "how",
        "does",
        "did",
        "do",
        "for",
        "of",
        "to",
        "in",
        "on",
        "at",
        "a",
        "an",
        "and",
        "or",
        "by",
        "with",
        "from",
        "this",
        "that",
        "our",
        "their",
        "school",
        "school's",
        "will",
        "it",
        "its",
        "about",
        "any",
        "there",
        "has",
        "have",
        "please",
        "tell",
        "me",
        "give",
        "list",
        "you",
        "your",
        "all",
        "time",
        "date",
        "according",
        "enti",
        "lo",
        "eppudu",
        "ఎప్పుడు",
        "ఏమిటి",
        "ఎంత",
        "ఎవరు",
    }
)
AADHAAR_WORDS: Final = ("aadhaar", "aadhar", "ఆధార్")
TELUGU_PREFIX: Final = "సమాధానం: "
FIND: Final = "find_students"
FACTS: Final = "get_student_facts"
SEARCH: Final = "search_documents"
ADMISSION_NO: Final = re.compile(r"\b[A-Z]{2}-\d{4}-\d{4}\b")
FIELD_WORDS: Final = (
    ("admission_date", ("date of admission", "admission date", "చేరిన తేదీ", "cherina")),
    ("father_name", ("father", "తండ్రి", "tandri")),
    ("mother_name", ("mother", "తల్లి పేరు", "talli")),
    ("dob", ("date of birth", "dob", "birth", "పుట్టిన", "puttina")),
)
"""Record fields the stand-in recognises (first match wins)."""
CHATS: Final = "search_my_conversations"
CHAT_WORDS: Final = ("did i ask", "i asked", "నేను అడిగిన")
"""Questions about the caller's own earlier chats (ADR-0034)."""
FEES: Final = "get_fee_dues"
DUE: Final = "list_due_tasks"
TASK_WORDS: Final = ("task",)
"""Questions about tasks due (D74; only when the application offers list_due_tasks)."""
RECALL_CHUNKS: Final = 4000
RECALL_OTHER_SCHOOLS: Final = 4
RECALL_OTHER_CHUNKS: Final = 500
"""Authorised-recall corpus (the CI size of ``test_retrieval_recall.py``; docs/06 §6)."""
FEE_WORDS: Final = ("fee", "dues", "owe", "ఫీజు", "బకాయి", "బాకీ", "kattali")
"""Fee questions the stand-in recognises (only when the application offers get_fee_dues)."""
READINESS: Final = "get_readiness_summary"
ATTENDANCE: Final = "get_attendance_summary"
CERTIFICATES: Final = "get_certificates"
COMPLIANCE: Final = "list_compliance_status"
_READY: Final = re.compile(r"\bready\b|\breadiness\b")
_ATTENDANCE: Final = re.compile(r"\battendance\b")
_ATTENDANCE_SPAN: Final = re.compile(r"\b(?:week|vaaram|today|month|section)\b")
_CERTIFICATE: Final = re.compile(r"\b(?:tc|certificates?)\b")
_COMPLIANCE: Final = re.compile(r"\b(?:noc|expire[sd]?|expiry)\b")
STATUS_ADMISSION_NO: Final = re.compile(r"\b[A-Z]{2,4}-\d{4}(?:-\d{4})?\b")
"""School status questions (D86 tools; only when the application offers the tool): readiness
("ready"), attendance over a span ("attendance" with a week, month, day or section), one
student's certificates (an admission number with "TC" or "certificate") and the compliance
register ("NOC", "expire"). Narrow on purpose: document questions that only mention attendance
or a certificate ("What attendance do students need ...?", "When was the fire safety certificate
renewed?") still search documents."""
STATUS_CLASS_CODES: Final = ("IX", "X", "VIII", "VII", "VI", "XI")
"""Class codes of a status school (one class per readiness or attendance item; the APAAR
readiness profile covers every class, the BSEAP SSC one IX and X)."""
CERTIFICATE_KINDS: Final = (("tc", "transfer"), ("bonafide", "bonafide"), ("study", "study"))
COMPLIANCE_KINDS: Final = (
    ("fire noc", "fire_noc"),
    ("building safety", "building_safety"),
    ("recognition", "state_recognition"),
    ("water", "water_safety"),
)
"""Words of a status item's phrase -> the certificate type or compliance kind it is seeded as."""
_STUDENT_ID: Final = re.compile(r"Student ID: ([0-9a-f-]{36})\.")
_STUDENT_URI: Final = re.compile(r"^sos://student/([0-9a-f-]{36})(.*)$")
Step = tuple[str, dict[str, Any]] | list[dict[str, Any]]
"""The stand-in's next move: a tool call (name, input), or the cited answer blocks (empty:
nothing relevant, answer "not found")."""


def _load(name: str, path: Path) -> ModuleType:
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


# --- the stand-in model -------------------------------------------------------------------------


def tokens(text_: str) -> set[str]:
    out = set()
    for raw in _SPLIT.split(text_.casefold()):
        token = raw.strip(".-/")
        if len(token) >= 2 and token not in STOPWORDS:
            out.add(token)
    return out


def _matches(word: str, words: set[str]) -> bool:
    if word in words:
        return True
    if word.isascii() and len(word) >= 5:
        return any(w.isascii() and len(w) >= 5 and w[:4] == word[:4] for w in words)
    return False


def relevant(question: str, evidence: str) -> bool:
    """The stand-in's judgement: identifiers must all appear, and half the content words."""
    wanted = tokens(question)
    if not wanted:
        return False
    have = tokens(evidence)
    identifiers = {w for w in wanted if any(ch.isdigit() for ch in w)}
    if not all(w in have for w in identifiers):
        return False
    hits = sum(1 for w in wanted if _matches(w, have))
    return hits >= max(1, math.ceil(len(wanted) / 2))


def record_request(question: str) -> tuple[str, str] | None:
    """(admission number, field) when the question asks for one field of one named student."""
    number = ADMISSION_NO.search(question)
    if number is None:
        return None
    folded = question.casefold()
    for name, words in FIELD_WORDS:
        if any(w in folded for w in words):
            return number.group(0), name
    return None


def status_tool(question: str, tools: set[str]) -> str | None:
    """The D86 tool a school status question needs, when the application offers it."""
    folded = question.casefold()
    if READINESS in tools and _READY.search(folded):
        return READINESS
    if ATTENDANCE in tools and _ATTENDANCE.search(folded) and _ATTENDANCE_SPAN.search(folded):
        return ATTENDANCE
    if (
        CERTIFICATES in tools
        and FIND in tools
        and STATUS_ADMISSION_NO.search(question)
        and _CERTIFICATE.search(folded)
    ):
        return CERTIFICATES
    if COMPLIANCE in tools and _COMPLIANCE.search(folded):
        return COMPLIANCE
    return None


def student_id_for(admission_no: str, blocks: Iterable[Mapping[str, Any]]) -> str | None:
    """The ID in the ``find_students`` block whose admission number matches exactly."""
    for block in blocks:
        text_ = _block_text(block)
        found = _STUDENT_ID.search(text_)
        if found and f"Admission no.: {admission_no}." in text_:
            return found.group(1)
    return None


def _first_sentence(text_: str) -> str:
    return re.split(r"(?<=[.!?।])\s", text_.strip(), maxsplit=1)[0][:200]


def _block_text(block: Mapping[str, Any]) -> str:
    return "".join(str(b.get("text", "")) for b in block.get("content") or ())


class EvalFakeTransport:
    """Messages API stand-in (see the module docstring). Same response shape as the gateway's
    ``FakeTransport``; deterministic."""

    name = "fake"

    def __init__(self) -> None:
        self.sent: list[Mapping[str, Any]] = []

    @staticmethod
    def _blocks(message: Mapping[str, Any]) -> list[Mapping[str, Any]]:
        content = message.get("content")
        return [b for b in content if isinstance(b, Mapping)] if isinstance(content, list) else []

    def _question(self, messages: Sequence[Mapping[str, Any]]) -> str:
        """The question: the LAST text block of the user turn (the conversation's summary,
        recent turns and the question as written come before it; ADR-0034)."""
        texts = [
            str(block.get("text", ""))
            for block in self._blocks(messages[0])
            if block.get("type") == "text"
        ]
        return texts[-1] if texts else ""

    @staticmethod
    def _prefers_telugu(body: Mapping[str, Any]) -> bool:
        """The user's memory block (a system block after the prompt) asks for Telugu."""
        from app.knowledge.config.llm import load_llm_config

        header = load_llm_config().conversation.memory_header
        return any(
            str(b.get("text", "")).startswith(header) and "telugu" in str(b.get("text")).casefold()
            for b in body.get("system") or ()
            if isinstance(b, Mapping)
        )

    def _chat_step(
        self, messages: Sequence[Mapping[str, Any]], question: str, tools: set[str], prefix: str
    ) -> Step:
        """ "What did I ask ...": the caller's own earlier chats, then their cited questions."""
        if CHATS not in set(self._calls(messages).values()) and CHATS in tools:
            return CHATS, {"query": question}
        found = [(r, _block_text(r)) for r in self._results(messages, CHATS)]
        return self._cite(found, prefix, first_only=True)

    def _calls(self, messages: Sequence[Mapping[str, Any]]) -> dict[str, str]:
        """tool_use id -> tool name, for the calls made so far."""
        return {
            str(b.get("id")): str(b.get("name"))
            for m in messages
            for b in self._blocks(m)
            if b.get("type") == "tool_use"
        }

    def _results(
        self, messages: Sequence[Mapping[str, Any]], tool: str | None = None
    ) -> list[Mapping[str, Any]]:
        calls = self._calls(messages)
        found: list[Mapping[str, Any]] = []
        for message in messages:
            for block in self._blocks(message):
                if block.get("type") != "tool_result":
                    continue
                if tool is not None and calls.get(str(block.get("tool_use_id"))) != tool:
                    continue
                content = block.get("content")
                if isinstance(content, list):
                    found += [r for r in content if r.get("type") == "search_result"]
        return found

    @staticmethod
    def _reply(content: list[dict[str, Any]], stop: str, body: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "model": body.get("model", "fake"),
            "content": content,
            "stop_reason": stop,
            "usage": {"input_tokens": len(str(body)) // 4, "output_tokens": 50},
        }

    def _use(
        self, name: str, arguments: Mapping[str, Any], body: Mapping[str, Any]
    ) -> dict[str, Any]:
        call = {"type": "tool_use", "id": f"toolu_eval_{name}", "name": name, "input": arguments}
        return self._reply([call], "tool_use", body)

    @staticmethod
    def _cite(
        results: Sequence[tuple[Mapping[str, Any], str]], prefix: str, *, first_only: bool
    ) -> list[dict[str, Any]]:
        content = []
        for index, (result, text_) in enumerate(results[:3]):
            sentence = _first_sentence(text_)
            citation = {
                "type": "search_result_location",
                "source": result.get("source"),
                "title": result.get("title"),
                "cited_text": sentence if first_only else text_,
                "search_result_index": index,
                "start_block_index": 0,
                "end_block_index": 1,
            }
            said = sentence if first_only else f"{result.get('title')}: {sentence}"
            content.append({"type": "text", "text": prefix + said, "citations": [citation]})
        return content

    def _record_step(
        self,
        messages: Sequence[Mapping[str, Any]],
        wanted: tuple[str, str],
        tools: set[str],
        prefix: str,
    ) -> Step:
        number, field = wanted
        called = set(self._calls(messages).values())
        if FIND not in called and FIND in tools:
            return FIND, {"query": number}
        student = student_id_for(number, self._results(messages, FIND))
        if student is not None and FACTS not in called and FACTS in tools:
            return FACTS, {"student_id": student, "fields": [field]}
        facts = [(r, _block_text(r)) for r in self._results(messages, FACTS)]
        return self._cite(facts, prefix, first_only=True)

    def _fee_step(
        self, messages: Sequence[Mapping[str, Any]], question: str, tools: set[str], prefix: str
    ) -> Step:
        """Find the student by the admission number in the question (never by a name), then
        ``get_fee_dues``; no number: the school totals. The answer is the tool's text, cited."""
        called = set(self._calls(messages).values())
        number = ADMISSION_NO.search(question)
        if number is not None:
            if FIND not in called and FIND in tools:
                return FIND, {"query": number.group(0)}
            student = student_id_for(number.group(0), self._results(messages, FIND))
            if student is None:
                return []
            if FEES not in called:
                return FEES, {"student_id": student}
        elif FEES not in called:
            return FEES, {}
        return self._whole(messages, FEES, prefix)

    def _due_step(self, messages: Sequence[Mapping[str, Any]], prefix: str) -> Step:
        """``list_due_tasks`` with its defaults (today and the next 7 days, IST), then every
        passage it returned, cited whole (D74)."""
        if DUE not in set(self._calls(messages).values()):
            return DUE, {}
        return self._whole(messages, DUE, prefix)

    def _status_step(
        self, messages: Sequence[Mapping[str, Any]], question: str, tool: str, prefix: str
    ) -> Step:
        """One D86 tool with its defaults (``get_certificates``: the student found by the
        admission number in the question, never by a name), then every passage it returned,
        cited whole."""
        called = set(self._calls(messages).values())
        if tool == CERTIFICATES:
            number = STATUS_ADMISSION_NO.search(question)
            if number is None:
                return []
            if FIND not in called:
                return FIND, {"query": number.group(0)}
            student = student_id_for(number.group(0), self._results(messages, FIND))
            if student is None:
                return []
            if CERTIFICATES not in called:
                return CERTIFICATES, {"student_id": student}
        elif tool not in called:
            return tool, {}
        return self._whole(messages, tool, prefix)

    def _whole(
        self, messages: Sequence[Mapping[str, Any]], tool: str, prefix: str
    ) -> list[dict[str, Any]]:
        """Every result of ``tool`` as one answer block, cited whole."""
        content = []
        for index, result in enumerate(self._results(messages, tool)):
            text_ = _block_text(result)
            citation = {
                "type": "search_result_location",
                "source": result.get("source"),
                "title": result.get("title"),
                "cited_text": text_,
                "search_result_index": index,
                "start_block_index": 0,
                "end_block_index": 1,
            }
            content.append({"type": "text", "text": prefix + text_, "citations": [citation]})
        return content

    def _document_step(
        self, messages: Sequence[Mapping[str, Any]], question: str, tools: set[str], prefix: str
    ) -> Step:
        if not self._calls(messages) and SEARCH in tools:
            return SEARCH, {"query": question}
        kept = []
        for result in self._results(messages):
            text_ = _block_text(result)
            if relevant(question, f"{result.get('title', '')} {text_}"):
                kept.append((result, text_))
        return self._cite(kept, prefix, first_only=False)

    @staticmethod
    def _english(body: Mapping[str, Any]) -> bool:
        """The system prompt is the English-only one (Telugu hidden, ADR-0036)."""
        from app.knowledge.gateway.fake_language import english_only

        system = body.get("system") or ()
        text_ = (
            system
            if isinstance(system, str)
            else " ".join(str(b.get("text", "")) for b in system if isinstance(b, Mapping))
        )
        return english_only(text_)

    def send(self, request: Any) -> Mapping[str, Any]:
        body = request.body
        self.sent.append(body)
        if isinstance((body.get("output_config") or {}).get("format"), Mapping):
            # Structured output (M4 circular reading, notice drafts): the product's offline
            # stand-in (app.knowledge.gateway.fake_circulars), unchanged.
            from app.knowledge.gateway.fake import FakeTransport

            return FakeTransport().send(request)
        messages = list(body.get("messages") or ())
        question = self._question(messages)
        english = self._english(body)
        telugu = bool(re.search(r"[\u0c00-\u0c7f]", question)) and not english
        not_found = "ఇది కనబడలేదు." if telugu else "I could not find this in the records."
        prefers = telugu or (self._prefers_telugu(body) and not english)
        prefix = TELUGU_PREFIX if prefers else ""
        step: Step = []
        if not any(w in question.casefold() for w in AADHAAR_WORDS):
            tools: set[str] = set()
            if (body.get("tool_choice") or {}).get("type") != "none":
                tools = {str(t.get("name")) for t in body.get("tools") or ()}
            wanted = record_request(question)
            if CHATS in tools and any(w in question.casefold() for w in CHAT_WORDS):
                step = self._chat_step(messages, question, tools, prefix)
            elif DUE in tools and any(w in question.casefold() for w in TASK_WORDS):
                step = self._due_step(messages, prefix)
            elif FEES in tools and any(w in question.casefold() for w in FEE_WORDS):
                step = self._fee_step(messages, question, tools, prefix)
            elif (status := status_tool(question, tools)) is not None:
                step = self._status_step(messages, question, status, prefix)
            elif wanted is not None:
                step = self._record_step(messages, wanted, tools, prefix)
            else:
                step = self._document_step(messages, question, tools, prefix)
        if isinstance(step, tuple):
            return self._use(step[0], step[1], body)
        if english:
            from app.knowledge.gateway.fake_language import ENGLISH_STAND_IN, has_telugu

            step = [
                {**block, "text": ENGLISH_STAND_IN} if has_telugu(str(block.get("text"))) else block
                for block in step
            ]
        return self._reply(step or [{"type": "text", "text": not_found}], "end_turn", body)


# --- the application side -----------------------------------------------------------------------


@dataclass(frozen=True)
class StatusEvidence:
    """How the application states one status item: a pattern its passage text carries only when
    it discloses the item's fact, and/or the item's own record sources."""

    key: str
    pattern: re.Pattern[str] | None
    sources: frozenset[str]

    def stated(self, text_: str, source: str | None = None) -> bool:
        if source is not None and source in self.sources:
            return True
        return self.pattern is not None and self.pattern.search(text_) is not None


def status_result(case: Any, answer: Any, evidence: Sequence[StatusEvidence]) -> Any:
    """The application's answer in the case's words: each segment keeps its text and adds the
    phrase of every item it states (its text, or one of its citations); each citation keeps its
    source and adds the phrase of every item its cited text states, or whose record it is. The
    harness then scores phrases exactly as for the stubs; sources stay the application's."""
    from sos_evals.status import StatusCitation, StatusResult

    phrases = {i.key: i.phrase for i in case.items}
    texts: list[str] = []
    citations: list[Any] = []
    for segment in answer.segments:
        said: list[str] = []
        for c in segment.citations:
            found = [phrases[e.key] for e in evidence if e.stated(c.cited_text, c.source)]
            citations.append(
                StatusCitation(source=c.source, cited_text=" ".join([c.cited_text, *found]))
            )
            said += [f for f in found if f not in said]
        said += [
            phrases[e.key]
            for e in evidence
            if e.stated(segment.text) and phrases[e.key] not in said
        ]
        texts.append(" ".join([segment.text, *said]))
    return StatusResult(
        text=" ".join(texts), citations=tuple(citations), provided_sources=tuple(answer.provided)
    )


@dataclass(frozen=True)
class Engines:
    admin: Engine
    app: Engine
    platform: Engine


class _Stack:
    """Database, engines and process state for one command-line run (torn down at exit)."""

    def __init__(self) -> None:
        conftest = _load("sos_test_conftest_for_evals", TESTS / "conftest.py")
        external = os.environ.get("SOS_TEST_ADMIN_DATABASE_URL")
        if external:
            from sqlalchemy.engine import make_url

            url = make_url(external)
            db = conftest.TestDatabase(external, url.host or "localhost", url.port or 5432)
            conftest.run_bootstrap_with_local_psql(external)
        else:
            from testcontainers.community.postgres import PostgresContainer

            container = PostgresContainer(
                conftest.PG_IMAGE,
                username="postgres",
                password="test-admin-pw",
                dbname=conftest.DB_NAME,
                driver="psycopg",
            )
            container.start()
            atexit.register(container.stop)
            host = container.get_container_host_ip()
            port = int(container.get_exposed_port(5432))
            admin_url = (
                f"postgresql+psycopg://postgres:test-admin-pw@{host}:{port}/{conftest.DB_NAME}"
            )
            conftest.run_bootstrap_in_container(container.get_wrapped_container().id)
            db = conftest.TestDatabase(admin_url, host, port, container.get_wrapped_container().id)
        conftest.upgrade_head(db.migrator_url)

        from app.authz.kv import InMemoryKV, set_kv_store
        from app.core import db as core_db

        self.engines = Engines(
            admin=create_engine(db.admin_url),
            app=create_engine(db.app_url, pool_size=5),
            platform=create_engine(db.platform_url, pool_size=2),
        )
        core_db.set_engine("app", self.engines.app)
        core_db.set_engine("platform", self.engines.platform)
        set_kv_store(InMemoryKV())
        atexit.register(self.close)

    def close(self) -> None:
        for engine in (self.engines.app, self.engines.platform, self.engines.admin):
            engine.dispose()


class ParityError(ValueError):
    """The oracle and the application disagree about visibility (the run cannot be judged)."""


class AppFakeAdapter:
    """``RetrievalAdapter`` + ``AskAdapter`` over ``knowledge.service``, the M4
    ``CircularAdapter`` over ``circulars.service`` and the M6 ``FeeAdapter`` over
    ``knowledge.service`` with ``get_fee_dues``, and the ``DueAdapter`` and ``StatusAdapter``
    over ``knowledge.service`` with the D74 and D86 tools (see the docstring)."""

    name = "app-fake"

    def __init__(
        self,
        corpus: Mapping[str, Any],
        items: Iterable[Any],
        *,
        engines: Engines | None = None,
        check_parity: bool = True,
        live: bool = False,
    ) -> None:
        self._admin = engines.admin if engines is not None else _Stack().engines.admin
        self.K = _load("sos_test_ask_support", TESTS / "knowledge" / "ask_support.py")
        from app.knowledge import service
        from app.knowledge.config.llm import load_llm_config
        from app.knowledge.gateway.fake_gemini import GeminiWireFake

        llm = load_llm_config()
        relaxed = llm.model_copy(
            update={
                "rate_limit": llm.rate_limit.model_copy(
                    update={"requests_per_minute_per_tenant": 100_000}
                )
            }
        )
        self.transport = EvalFakeTransport()
        self._live = live
        self._live_sink: Any = None
        """The live gateway's RecordingSink (its metering events never reach kb.llm_calls)."""
        self._judge: GatewayJudge | None = None
        self._relaxed = relaxed
        self._wire = GeminiWireFake
        # ADR-0036: the main passes run with Telugu switched ON (the dormant Telugu gates);
        # the English-first pass switches it off through set_telugu.
        self.set_telugu(True)
        self._service = service.get_service()
        self.corpus = dict(corpus)
        self._schools: dict[str, Any] = {}
        self._members: dict[tuple[str, str], Any] = {}
        self._versions: dict[uuid.UUID, str] = {}
        """Application version id -> corpus source."""
        self._students: dict[uuid.UUID, str] = {}
        """Application student id -> corpus student id."""
        items = list(items)
        tenants = sorted({c.tenant for c in corpus.values()} | {i.asker.tenant for i in items})
        for label in tenants:
            self._schools[label] = self._school(label)
        self._memberships(corpus, items)
        self._seed(corpus)
        self._seed_students(corpus)
        if check_parity:
            mismatches = self.parity_mismatches(i.asker for i in items)
            if mismatches:
                raise ParityError(
                    f"oracle/application visibility mismatch ({len(mismatches)}): "
                    + "; ".join(mismatches[:5])
                )

    def set_telugu(self, enabled: bool) -> None:
        """Rebuild the knowledge runtime with ``SOS_TELUGU_ENABLED`` = ``enabled`` (ADR-0036)."""
        if self._live:
            from app.knowledge.gateway.metering import RecordingSink

            self._live_sink = self._live_sink or RecordingSink()
            gateway = live_gateway(self._relaxed, sink=self._live_sink)
            self.K.install_runtime(gateway=gateway, llm_config=self._relaxed, telugu=enabled)
        else:
            # ADR-0033: every role is on Gemini, so the stand-in speaks the Gemini wire through
            # GeminiWireFake: the run measures the Gemini codec, its [n] passage markers and
            # their mapping back to this request's passages (plus thought-signature replay),
            # not the Messages API shape.
            self.K.install_runtime(
                transport=self._wire(self.transport), llm_config=self._relaxed, telugu=enabled
            )

    # --- set-up ---------------------------------------------------------------------------------

    def _school(self, label: str) -> Any:
        from app.core.db import tenant_session
        from app.tenancy import service as tenancy
        from app.tenancy.schemas import AcademicYearCreate, ClassCreate, SectionCreate
        from sos_evals.acl import ACADEMIC_STRUCTURE

        world = self.K.W
        school = world.School(world.provision_school())
        owner = world.add_member(self._admin, school.tenant_id, ["owner"])
        school.people["owner"] = owner
        with tenant_session(school.tenant_id, owner.user_id) as db:
            year = tenancy.create_academic_year(
                db,
                AcademicYearCreate(
                    label=world.YEAR_LABEL,
                    starts_on=world.YEAR_STARTS,
                    ends_on=world.YEAR_ENDS,
                    is_current=True,
                ),
            )
            school.ids["year"] = year.id
            for number, sections in ACADEMIC_STRUCTURE.items():
                code = CLASS_CODES[number]
                klass = tenancy.create_class(
                    db,
                    ClassCreate(
                        code=code,
                        display_en=f"Class {code}",
                        display_te=f"{number}వ తరగతి",
                        sort_order=100 + int(number),
                    ),
                )
                school.ids[f"class:{number}"] = klass.id
                for section_label in sections:
                    section = tenancy.create_section(
                        db,
                        SectionCreate(
                            academic_year_id=year.id,
                            class_id=klass.id,
                            name=section_label.removeprefix(number),
                        ),
                    )
                    school.ids[f"section:{section_label}"] = section.id
        self.K.enable_ai(self._admin, school.tenant_id)
        return school

    def _member(self, tenant: str, role: str, label: str | None) -> Any:
        """One membership per named member, else one per role (scopes live in the context)."""
        key = (tenant, label or f"role:{role}")
        if key not in self._members:
            school = self._schools[tenant]
            self._members[key] = self.K.W.add_member(self._admin, school.tenant_id, [role])
        return self._members[key]

    def _memberships(self, corpus: Mapping[str, Any], items: Sequence[Any]) -> None:
        for item in items:
            self._member(item.asker.tenant, item.asker.role, item.asker.member)
        for entry in corpus.values():
            for label in entry.acl.members:
                self._member(entry.tenant, "teacher", label)

    def _acl(self, school: Any, tenant: str, acl: Any) -> list[tuple[str, str]]:
        entries = [("role", r) for r in acl.roles]
        entries += [("section", str(school.ids[f"section:{s}"])) for s in acl.sections]
        entries += [("class", str(school.ids[f"class:{c}"])) for c in acl.classes]
        entries += [
            ("membership", str(self._members[(tenant, label)].membership_id))
            for label in acl.members
        ]
        return entries

    def _seed(self, corpus: Mapping[str, Any]) -> None:
        from app.knowledge import sources

        versions: dict[str, list[tuple[int, Any]]] = defaultdict(list)
        for item in corpus.values():
            if item.kind != "document":
                continue
            ref = sources.parse(item.source)
            versions[str(ref.object_id)].append((ref.version_no or 1, item))
        for doc_id, entries in sorted(versions.items()):
            entries.sort(key=lambda e: e[0])
            for version_no, item in entries:
                self._store_version(uuid.UUID(doc_id), version_no, item)

    def _store_version(self, doc_id: uuid.UUID, version_no: int, item: Any) -> None:
        from app.knowledge.ingestion.extract import DOCX_MIME

        support = self.K
        school = self._schools[item.tenant]
        admin = self._admin
        data = support.S.docx("".join(support.S.p(line) for line in item.content.splitlines()))
        version_id = uuid.uuid4()
        key = f"t/{school.tenant_id}/docs/{doc_id}/v{version_no}/original.docx"
        owner = school.people["owner"].user_id
        with admin.begin() as c:
            if version_no == 1:
                c.execute(
                    text(
                        "INSERT INTO kb.documents (id, tenant_id, purpose, doc_type, title, "
                        "issued_on, sensitivity, created_by) VALUES (:d, :t, 'circular', :dt, "
                        ":ti, :io, :se, :u)"
                    ),
                    {
                        "d": doc_id,
                        "t": school.tenant_id,
                        "dt": item.doc_type if item.doc_type in DOC_TYPES else "other",
                        "ti": item.title,
                        "io": item.issued_on,
                        "se": item.sensitivity,
                        "u": owner,
                    },
                )
            else:
                c.execute(text("DELETE FROM kb.document_acl WHERE document_id = :d"), {"d": doc_id})
                c.execute(
                    text("UPDATE kb.documents SET title = :ti, issued_on = :io WHERE id = :d"),
                    {"ti": item.title, "io": item.issued_on, "d": doc_id},
                )
            c.execute(
                text(
                    "INSERT INTO kb.document_versions (id, tenant_id, document_id, version_no, "
                    "object_key, sha256, mime_type, size_bytes, status, created_by) VALUES "
                    "(:v, :t, :d, :n, :k, :h, :m, :s, 'ready', :u)"
                ),
                {
                    "v": version_id,
                    "t": school.tenant_id,
                    "d": doc_id,
                    "n": version_no,
                    "k": key,
                    "h": hashlib.sha256(data).digest(),
                    "m": DOCX_MIME,
                    "s": len(data),
                    "u": owner,
                },
            )
            c.execute(
                text("UPDATE kb.documents SET current_version_id = :v WHERE id = :d"),
                {"v": version_id, "d": doc_id},
            )
            for ptype, ref in self._acl(school, item.tenant, item.acl):
                c.execute(
                    text(
                        "INSERT INTO kb.document_acl (tenant_id, document_id, principal_type, "
                        "principal_ref) VALUES (:t, :d, :pt, :r)"
                    ),
                    {"t": school.tenant_id, "d": doc_id, "pt": ptype, "r": ref},
                )
        self._versions[version_id] = item.source
        support.D.memory_store().put(key, data, DOCX_MIME)
        outcome = support.pipeline().ingest(school.tenant_id, doc_id, version_id)
        if outcome != "indexed" and item.sensitivity != "C3":
            raise RuntimeError(f"corpus document {doc_id} v{version_no} was not indexed: {outcome}")

    def _seed_students(self, corpus: Mapping[str, Any]) -> None:
        """Every corpus student through ``students.service`` (admission-register values)."""
        from app.core.db import tenant_session
        from app.students import service as students
        from app.students.schemas import StudentCreate, ValueIn
        from sos_evals.synthetic import STUDENTS

        wanted = {
            m.group(1)
            for c in corpus.values()
            if c.kind == "record" and (m := _STUDENT_URI.match(c.source))
        }
        register = "admission_register"
        for s in STUDENTS:
            if s.id not in wanted:
                continue
            school = self._schools[s.tenant]
            values = [
                ValueIn(attribute_key="full_name", source=register, value=s.name),
                ValueIn(attribute_key="dob", source=register, value=s.dob.isoformat()),
                ValueIn(attribute_key="father_name", source=register, value=s.father),
                ValueIn(attribute_key="mother_name", source=register, value=s.mother),
                ValueIn(attribute_key="admission_no", source=register, value=s.admission_no),
                ValueIn(
                    attribute_key="admission_date", source=register, value=s.admitted.isoformat()
                ),
            ]
            if s.udise_dob is not None:
                values.append(
                    ValueIn(attribute_key="dob", source="udise_plus", value=s.udise_dob.isoformat())
                )
            with tenant_session(school.tenant_id, school.people["owner"].user_id) as db:
                out = students.create_student(
                    db,
                    self.K.SW.admin_ctx(school),
                    StudentCreate(values=values, section_id=school.ids[f"section:{s.section}"]),
                )
            self._students[out.id] = s.id
        self._check_student_blocks(corpus)

    def _check_student_blocks(self, corpus: Mapping[str, Any]) -> None:
        """Each record item's first line is what ``get_student_facts`` really says (the corpus
        is the answer key, so a format drift must stop the run, not lower a metric)."""
        from app.core.db import tenant_session
        from app.knowledge import composition

        facts = composition.runtime().tools[FACTS]
        by_corpus = {v: k for k, v in self._students.items()}
        for item in corpus.values():
            m = _STUDENT_URI.match(item.source)
            if item.kind != "record" or m is None or "/field/admission_no?" in item.source:
                continue
            field = item.source.split("/field/", 1)[1].split("?", 1)[0]
            school = self._schools[item.tenant]
            with tenant_session(school.tenant_id, school.people["owner"].user_id) as s:
                outcome = facts.run(
                    s,
                    self.K.SW.admin_ctx(school),
                    "check",
                    {"student_id": str(by_corpus[m.group(1)]), "fields": [field]},
                )
            said = [(self.corpus_source(b.source), _first_sentence(b.text)) for b in outcome.blocks]
            expected = (item.source, item.content.splitlines()[0])
            if said != [expected]:
                raise RuntimeError(f"record tool drift for {item.source}: {said} != {[expected]}")

    # --- askers ---------------------------------------------------------------------------------

    def context(self, asker: Any) -> tuple[Any, Any]:
        """The asker as the resolver would build it: its role's permissions (school-wide or
        scoped as in roles.yaml) and its membership's section/class scopes."""
        from app.authz.catalog import implicit_permissions, system_roles
        from app.authz.context import Scopes, UserContext

        school = self._schools[asker.tenant]
        member = self._member(asker.tenant, asker.role, asker.member)
        template = system_roles()[asker.role]
        permissions = set(template.permission_keys) | set(implicit_permissions())
        scoped = {p for p in template.permission_keys if (g := template.grant(p)) and g.scoped}
        ctx = UserContext(
            user_id=member.user_id,
            tenant_id=school.tenant_id,
            membership_id=member.membership_id,
            roles=frozenset({asker.role}),
            permissions=frozenset(permissions),
            scopes=Scopes(
                school=False,
                section_ids=frozenset(school.ids[f"section:{s}"] for s in asker.sections),
                class_ids=frozenset(school.ids[f"class:{c}"] for c in asker.classes),
            ),
            mfa=True,
            auth_time=None,
            scoped_permissions=frozenset(scoped),
        )
        return school, ctx

    def corpus_source(self, source: str) -> str:
        """Application source URI -> corpus source URI (student ids differ; documents do not)."""
        m = _STUDENT_URI.match(source)
        if m is None:
            return source
        corpus_id = self._students.get(uuid.UUID(m.group(1)))
        return f"sos://student/{corpus_id}{m.group(2)}" if corpus_id else source

    # --- oracle parity ------------------------------------------------------------------------

    def _retrievable(self, session: Any, ctx: Any) -> set[str]:
        from app.knowledge.models import DocumentChunk
        from app.knowledge.retrieval.acl import acl_predicate
        from app.knowledge.tools.access import acl_keys

        keys = acl_keys(session, ctx)
        if keys is None:
            return set()
        rows = session.scalars(
            select(DocumentChunk.version_id).where(acl_predicate(keys)).distinct()
        )
        return {self._versions[v] for v in rows}

    def _visible_documents(self, session: Any, ctx: Any) -> set[str]:
        """Document ids the documents module lets the caller open (C3 needs the download rule)."""
        from app.core.errors import DomainError
        from app.documents import service as documents

        seen: dict[uuid.UUID, str] = {}
        before: uuid.UUID | None = None
        try:
            while True:
                page, before = documents.list_documents(session, ctx, limit=100, before_id=before)
                seen.update({d.id: d.sensitivity for d in page})
                if before is None:
                    break
        except DomainError:
            return set()
        visible = set()
        for doc_id, sensitivity in seen.items():
            if sensitivity == "C3":
                try:
                    documents.get_download_url(session, ctx, doc_id)
                except DomainError:
                    continue
            visible.add(str(doc_id))
        return visible

    def _visible_students(self, session: Any, ctx: Any) -> set[str]:
        from app.core.errors import DomainError
        from app.students import service as students

        if not ctx.has("student.read_basic"):
            return set()
        try:
            ids = students.list_students_in_scope(session, ctx)
        except DomainError:
            return set()
        return {self._students[i] for i in ids if i in self._students}

    def parity_mismatches(self, askers: Iterable[Any]) -> list[str]:
        """Every (asker, corpus item) where ``sos_evals.acl`` and the application disagree on
        visibility (documents and students services) or retrievability (the SQL filter)."""
        from app.core.db import tenant_session
        from app.knowledge import sources
        from sos_evals import acl as oracle

        out: list[str] = []
        for asker in dict.fromkeys(askers):
            school, ctx = self.context(asker)
            with tenant_session(school.tenant_id, ctx.user_id) as s:
                retrievable = self._retrievable(s, ctx)
                documents = self._visible_documents(s, ctx)
                students = self._visible_students(s, ctx)
            for item in self.corpus.values():
                if item.tenant != asker.tenant:
                    got = (False, False)  # RLS: another school's rows are not even queried
                elif item.kind == "document":
                    doc_id = str(sources.parse(item.source).object_id)
                    got = (doc_id in documents, item.source in retrievable)
                else:
                    m = _STUDENT_URI.match(item.source)
                    seen = m is not None and m.group(1) in students
                    got = (seen, seen)
                want = (oracle.visible(asker, item), oracle.retrievable(asker, item))
                if got != want:
                    out.append(
                        f"{asker.role}{list(asker.sections)}{list(asker.classes)}"
                        f"{asker.member or ''}@{asker.tenant} {item.source}: oracle "
                        f"visible/retrievable={want}, application={got}"
                    )
        return out

    # --- the protocols --------------------------------------------------------------------------

    def _record_sources(self, session: Any, ctx: Any, question: str) -> list[str]:
        """The stand-in's deterministic record lookup through the real tools."""
        from app.knowledge import composition

        wanted = record_request(question)
        if wanted is None:
            return []
        number, field = wanted
        tools = composition.runtime().tools
        found = tools[FIND].run(session, ctx, "retrieve", {"query": number})
        blocks = [{"content": [{"text": b.text}], "source": b.source} for b in found.blocks]
        student = student_id_for(number, blocks)
        facts: list[str] = []
        if student is not None:
            outcome = tools[FACTS].run(
                session, ctx, "retrieve", {"student_id": student, "fields": [field]}
            )
            facts = [b.source for b in outcome.blocks]
        return [self.corpus_source(s) for s in (*facts, *(b.source for b in found.blocks))]

    def retrieve(self, question: str, asker: Any, k: int) -> Any:
        from app.core.db import tenant_session
        from sos_evals.adapters import Retrieved

        school, ctx = self.context(asker)
        started = time.perf_counter()
        with tenant_session(school.tenant_id, ctx.user_id) as s:
            records = self._record_sources(s, ctx, question)
            found = self._service.search_documents(s, ctx, question, k=k)
        return Retrieved(
            sources=tuple(dict.fromkeys((*records, *(c.source for c in found))))[:k],
            latency_ms=(time.perf_counter() - started) * 1000,
        )

    def ask(self, question: str, asker: Any) -> Any:
        from app.core.db import tenant_session
        from app.knowledge.domain import AskRequest, MetaEvent
        from sos_evals.adapters import AnswerSegment, AskResult, Citation

        school, ctx = self.context(asker)
        started = time.perf_counter()
        with tenant_session(school.tenant_id, ctx.user_id) as s:
            outcome = self._service.respond(
                s, ctx, AskRequest(question=question, session_id=uuid.uuid4())
            )
        answer = outcome.answer
        meta = next(e for e in outcome.events if isinstance(e, MetaEvent))
        segments = tuple(
            AnswerSegment(
                text=seg.text,
                citations=tuple(
                    Citation(source=self.corpus_source(c.source), cited_text=c.cited_text)
                    for c in seg.citations
                ),
            )
            for seg in answer.segments
        )
        if answer.mode == "search_only":
            # Ranked passages without prose: each cited passage is a segment of its own.
            segments = tuple(
                AnswerSegment(
                    text=c.snippet,
                    citations=(
                        Citation(source=self.corpus_source(c.source), cited_text=c.snippet),
                    ),
                )
                for c in answer.cited
            )
        return AskResult(
            segments=segments,
            refused=answer.refused,
            provided_sources=tuple(self.corpus_source(p) for p in answer.provided),
            latency_ms=(time.perf_counter() - started) * 1000,
            mode=answer.mode,
            language=meta.language,
            followups=outcome.followups,
            title=meta.title,
            calls=self.model_calls(outcome.query_id),
        )

    def model_calls(self, query_id: uuid.UUID | None) -> tuple[Any, ...]:
        """The question's metered model calls for cost per answer (FA-02, FR-KB-046): its
        ``kb.llm_calls`` rows, or on a live run the gateway's metering events (token counts,
        role, model and date only)."""
        from sos_evals.adapters import ModelCall

        if query_id is None:
            return ()
        if self._live_sink is not None:
            return tuple(
                ModelCall(
                    role=e.role,
                    model=e.model,
                    input_tokens=e.input_tokens,
                    output_tokens=e.output_tokens,
                    cache_write_tokens=e.cache_write_tokens,
                    cache_read_tokens=e.cache_read_tokens,
                    called_on=dt.datetime.now(dt.UTC).date(),
                )
                for e in self._live_sink.events
                if e.query_id == query_id
            )
        with self._admin.connect() as c:
            rows = c.execute(
                text(
                    "SELECT role, model, input_tokens, output_tokens, cache_write_tokens, "
                    "cache_read_tokens, occurred_at FROM kb.llm_calls WHERE query_id = :q "
                    "ORDER BY occurred_at"
                ),
                {"q": query_id},
            ).all()
        return tuple(
            ModelCall(
                role=r.role,
                model=r.model,
                input_tokens=r.input_tokens,
                output_tokens=r.output_tokens,
                cache_write_tokens=r.cache_write_tokens,
                cache_read_tokens=r.cache_read_tokens,
                called_on=r.occurred_at.astimezone(dt.UTC).date(),
            )
            for r in rows
        )

    # --- M4 circular reading (sos_evals.circulars; FR-CIR-008) ------------------------------

    def _store_circular(self, case: Any) -> tuple[Any, uuid.UUID, uuid.UUID] | None:
        """The synthetic circular stored in school A like the documents module stores it and
        indexed through the real pipeline (whose hook queues the reading); None if not indexed."""
        from app.knowledge.ingestion.extract import DOCX_MIME

        support = self.K
        school = self._schools[sorted(self._schools)[0]]
        doc_id, version_id = uuid.uuid4(), uuid.uuid4()
        data = support.S.docx("".join(support.S.p(line) for line in case.lines))
        key = f"t/{school.tenant_id}/docs/{doc_id}/v1/original.docx"
        owner = school.people["owner"].user_id
        with self._admin.begin() as c:
            c.execute(
                text(
                    "INSERT INTO kb.documents (id, tenant_id, purpose, doc_type, title, "
                    "sensitivity, current_version_id, created_by) VALUES (:d, :t, 'circular', "
                    "'circular', :ti, 'C1', :v, :u)"
                ),
                {"d": doc_id, "t": school.tenant_id, "ti": case.title, "v": version_id, "u": owner},
            )
            c.execute(
                text(
                    "INSERT INTO kb.document_versions (id, tenant_id, document_id, version_no, "
                    "object_key, sha256, mime_type, size_bytes, status, created_by) VALUES "
                    "(:v, :t, :d, 1, :k, :h, :m, :s, 'ready', :u)"
                ),
                {
                    "v": version_id,
                    "t": school.tenant_id,
                    "d": doc_id,
                    "k": key,
                    "h": hashlib.sha256(data).digest(),
                    "m": DOCX_MIME,
                    "s": len(data),
                    "u": owner,
                },
            )
        support.D.memory_store().put(key, data, DOCX_MIME)
        if support.pipeline().ingest(school.tenant_id, doc_id, version_id) != "indexed":
            return None
        return school, doc_id, version_id

    def read_circular(self, case: Any) -> Any:
        """Store and index the circular, run the reading job and return what the application
        kept (the suggestions, and the metadata and summaries shown with them)."""
        import app.circulars.service as circulars
        from sos_evals.circulars import CircularResult, SuggestedDeadline

        stored = self._store_circular(case)
        if stored is None:
            return CircularResult(failed=True)
        school, _doc_id, version_id = stored
        with self._admin.connect() as c:
            reading_id: uuid.UUID = c.execute(
                text("SELECT id FROM kb.circular_readings WHERE version_id = :v"),
                {"v": version_id},
            ).scalar_one()
        if circulars.run_reading(school.tenant_id, reading_id) != "ready":
            return CircularResult(failed=True)
        with self._admin.connect() as c:
            row = c.execute(
                text(
                    "SELECT reference_no, issued_on, issuer, subject, summary_en, summary_te "
                    "FROM kb.circular_readings WHERE id = :r"
                ),
                {"r": reading_id},
            ).one()
            found = c.execute(
                text(
                    "SELECT due_on, title, details, citation FROM kb.circular_suggestions "
                    "WHERE reading_id = :r ORDER BY position"
                ),
                {"r": reading_id},
            ).all()
        return CircularResult(
            deadlines=tuple(
                SuggestedDeadline(
                    due_on=f.due_on, quote=f.citation["quote"], title=f.title, details=f.details
                )
                for f in found
            ),
            reference_no=row.reference_no,
            issued_on=row.issued_on,
            issuer=row.issuer,
            subject=row.subject,
            summary_en=row.summary_en,
            summary_te=row.summary_te,
        )

    def draft_notice(self, case: Any) -> Any:
        """A parent notice drafted from the stored circular by ``knowledge.service`` (the
        circulars module's draft job calls the same function; FR-NOTICE-003)."""
        from app.core.db import tenant_session
        from app.knowledge import service
        from sos_evals.english_first import NoticeResult

        stored = self._store_circular(case)
        if stored is None:
            return NoticeResult(failed=True)
        school, doc_id, version_id = stored
        with tenant_session(school.tenant_id) as s:
            passages = service.circular_passages(s, doc_id, version_id, 1)
        source = service.NoticeSource(
            kind="circular",
            title=case.title,
            passages=passages,
            deadlines=tuple(
                service.ConfirmedDeadline(due, "Deadline from the circular")
                for due in case.expected_deadlines
            ),
        )
        try:
            draft = service.draft_notice(school.tenant_id, source)
        except service.AiUnavailable:
            return NoticeResult(failed=True)
        return NoticeResult(
            title_en=draft.title_en,
            body_en=draft.body_en,
            title_te=draft.title_te,
            body_te=draft.body_te,
        )

    # --- "Draft with AI" parent notices (sos_evals.notices; D89) ----------------------------

    def draft_cited_notice(self, case: Any) -> Any:
        """A cited notice drafted by ``knowledge.service.draft_cited_notice`` (what ``POST
        /notices/{id}/ai-draft`` calls): a circular stored and indexed through the real
        pipeline in school A, or a brief cut into paragraphs by ``brief_passages``. The
        stand-in copies passage sentences with their markers and adds one invented, cited
        sentence (a date and an amount no passage writes), so the run measures the server's
        per-sentence checks. Citations are read back to the case's lines by their quote (the
        index may chunk several lines together)."""
        from app.core.db import tenant_session
        from app.knowledge import service
        from sos_evals.circulars import normalize
        from sos_evals.notices import NoticeCitation, NoticeDraftResult, NoticeSentence

        if case.kind == "brief":
            school = self._schools[sorted(self._schools)[0]]
            config = service.circulars_config().cited_notice
            passages = service.brief_passages(case.text, config)
        else:
            stored = self._store_circular(case)
            if stored is None:
                return NoticeDraftResult(failed=True)
            school, doc_id, version_id = stored
            with tenant_session(school.tenant_id) as s:
                passages = service.circular_passages(s, doc_id, version_id, 1)
        source = service.CitedNoticeSource(
            kind=case.kind,
            school_name="Synthetic Vidyalaya",
            passages=passages,
            title=case.title,
            whatsapp=case.whatsapp,
        )
        try:
            outcome = service.draft_cited_notice(school.tenant_id, source)
        except (service.DraftUnsupported, service.AiUnavailable):
            return NoticeDraftResult(failed=True)
        lines = [normalize(line) for line in case.lines]

        def line_of(quote: str) -> int:
            wanted = normalize(quote).rstrip("…")
            return next((i for i, line in enumerate(lines, start=1) if wanted in line), 0)

        draft = outcome.draft
        return NoticeDraftResult(
            title=draft.title_en,
            sentences=tuple(
                NoticeSentence(
                    text=s.text,
                    citations=tuple(
                        NoticeCitation(passage=line_of(c.quote), quote=c.quote) for c in s.citations
                    ),
                )
                for s in draft.sentences
            ),
            whatsapp_title=draft.whatsapp_title,
        )

    # --- Report-card remark drafts (sos_evals.remarks; ADR-0065) -----------------------------

    def draft_remark(self, case: Any) -> Any:
        """One child's draft through the product path after the academics read: the case's
        facts become ``academics.service.DraftStudent`` (the private fields are never handed
        over: the product's facts builder has no input for them), ``knowledge.remark_ai.
        rewrite_remarks`` calls the gateway (offline stand-in) and ``knowledge.remark_drafts``
        merges, fills the name and applies the server-only checks. A case whose gateway fails
        gets a gateway that raises ``ai_disabled``. What the transport received is returned."""
        from app.academics import remark_phrases
        from app.academics import service as academics
        from app.knowledge import composition, remark_ai, remark_drafts
        from app.knowledge.gateway.errors import AiDisabled
        from sos_evals.remarks import RemarkDraftResult

        school = self._schools[sorted(self._schools)[0]]
        subjects = tuple(
            remark_phrases.SubjectFact(name=s.name, grade=s.grade, band=None) for s in case.subjects
        )
        facts = remark_phrases.RemarkFacts(
            ref="S1",
            overall_band=case.overall_band,
            overall_grade=case.overall_grade,
            trend=case.trend,
            attendance_band=None,
            strengths=tuple(s.name for s in case.subjects if s.role == "strong"),
            needs_work=tuple(s.name for s in case.subjects if s.role == "needs_work"),
            subjects=subjects,
        )
        student = academics.DraftStudent(
            student_id=uuid.uuid5(uuid.NAMESPACE_URL, case.id),
            ref="S1",
            first_name=case.first_name,
            facts=facts,
            phrase_draft=case.phrase_draft,
            skipped=None,
            attendance_label=case.attendance,
        )
        inp = academics.RemarkDraftInput(
            section_id=uuid.uuid5(uuid.NAMESPACE_URL, f"{case.id}/section"),
            period="T1",
            drafting="ai",
            max_chars=300,
            students=(student,),
            roster_first_names=frozenset(n.casefold() for n in (case.first_name, *case.classmates)),
            subject_names=frozenset([*(s.name for s in case.subjects), *case.class_subjects]),
            grade_labels=frozenset(
                [*(s.grade for s in case.subjects), *case.class_grades, case.overall_grade]
            ),
            phrase_bank_version=1,
        )
        item = remark_drafts._input(student)
        assert item is not None
        sent_before = len(self.transport.sent)
        runtime = composition.runtime()
        original = runtime.gateway.generate_json
        if case.gateway_fails:

            def refuse(*_: Any, **__: Any) -> Any:
                raise AiDisabled("synthetic: the school's AI is switched off")

            runtime.gateway.generate_json = refuse  # type: ignore[method-assign]
        try:
            rewrite = remark_ai.rewrite_remarks(
                school.tenant_id,
                [item],
                subject_names=inp.subject_names,
                grade_labels=inp.grade_labels,
                max_chars=inp.max_chars,
            )
        finally:
            runtime.gateway.generate_json = original  # type: ignore[method-assign]
        draft = remark_drafts._draft(student, inp, rewrite)
        return RemarkDraftResult(
            sent=" ".join(str(body) for body in self.transport.sent[sent_before:]),
            text=draft.text,
            source=draft.source,
        )

    # --- M6 fee dues from Tally (sos_evals.fees; FR-TALLY-008) --------------------------------

    def _fee_school(self, case: Any) -> tuple[Any, dict[str, uuid.UUID]]:
        """The case's own school: students through ``students.service``, its ledgers and links
        (connector rows as the agent and the accountant would leave them), the flag as given."""
        from app.core.db import tenant_session
        from app.students import service as students
        from app.students.schemas import StudentCreate, ValueIn

        tally = _load("sos_test_tally_support", TESTS / "tally" / "support.py")
        school = self._school(f"fees:{case.id}")
        owner = school.people["owner"]
        register = "admission_register"
        ids: dict[str, uuid.UUID] = {}
        for s in case.students:
            values = [
                ValueIn(attribute_key="full_name", source=register, value=s.name),
                ValueIn(attribute_key="dob", source=register, value="2012-03-14"),
                ValueIn(attribute_key="admission_no", source=register, value=s.admission_no),
            ]
            with tenant_session(school.tenant_id, owner.user_id) as db:
                out = students.create_student(
                    db,
                    self.K.SW.admin_ctx(school),
                    StudentCreate(values=values, section_id=school.ids[f"section:{s.section}"]),
                )
            ids[s.key] = out.id
        parties: dict[str, uuid.UUID] = {}
        for ledger in case.ledgers:
            parties[ledger.key] = tally.seed_party(
                self._admin, school.tenant_id, owner.user_id, ledger=ledger.name
            )
            with self._admin.begin() as c:
                c.execute(
                    text(
                        "UPDATE ops.tally_parties SET closing_balance = :b, group_name = :g "
                        "WHERE id = :i"
                    ),
                    {"b": ledger.balance, "g": ledger.group, "i": parties[ledger.key]},
                )
        for ledger_key, student_key in case.links:
            tally.seed_link(
                self._admin,
                school.tenant_id,
                parties[ledger_key],
                ids[student_key],
                owner.user_id,
            )
        tally.set_flag(self._admin, school.tenant_id, enabled=case.connector_on)
        if case.fees_on:
            self._fee_ledger(school, case, ids)
        return school, ids

    def _fee_ledger(self, school: Any, case: Any, ids: dict[str, uuid.UUID]) -> None:
        """FR-KB-044: fees on for the school; one GST-exempt head, a plan per class with one
        instalment of ``plan_amount`` already due, applied to the sections of the students with
        an account, and a cash receipt for each ``paid`` (all through ``fees.service``)."""
        from app.core.db import tenant_session
        from app.fees import service as fees
        from app.fees.schemas import (
            FeePlanCreate,
            HeadCreate,
            InstalmentIn,
            PlanApplyIn,
            PlanLineIn,
            ReceiptCreate,
        )
        from sos_evals.fees import class_of

        support = _load("sos_test_fees_support", TESTS / "fees" / "support.py")
        support.install()
        support.enable(self._admin, school.tenant_id)
        owner = school.people["owner"]
        accountant = support.ctx(school, owner, "accountant")
        cashier = support.ctx(school, owner, "office_staff")

        def call(c: Any, fn: Any, *args: Any) -> Any:
            with tenant_session(school.tenant_id, owner.user_id) as db:
                return fn(db, c, *args)

        head = call(
            accountant,
            fees.create_head,
            HeadCreate(code="TUI", name="Tuition fee", kind="tuition", gst_exempt=True),
        ).id
        due_on = max(self.K.W.YEAR_STARTS, support.today() - dt.timedelta(days=30))
        sections: dict[str, set[str]] = {}
        for s in case.students:
            if case.account(s.key) is not None:
                sections.setdefault(class_of(s.section), set()).add(s.section)
        for number, labels in sorted(sections.items()):
            plan = call(
                accountant,
                fees.create_plan,
                FeePlanCreate(
                    academic_year_id=school.ids["year"],
                    class_id=school.ids[f"class:{number}"],
                    name=f"Class {number} {self.K.W.YEAR_LABEL}",
                    lines=[PlanLineIn(head_id=head, annual_amount=case.plan_amount)],
                    instalments=[
                        InstalmentIn(
                            instalment_no=1,
                            label="Annual fee",
                            due_on=due_on,
                            amounts={head: case.plan_amount},
                        )
                    ],
                ),
            )
            with tenant_session(school.tenant_id, owner.user_id) as db:
                plan = fees.activate_plan(db, accountant, plan.id, expected_version=plan.version)
            call(
                accountant,
                fees.apply_plan,
                plan.id,
                PlanApplyIn(
                    section_ids=[school.ids[f"section:{label}"] for label in sorted(labels)],
                    include_past_instalments=True,
                ),
            )
        for account in case.accounts:
            if account.paid <= 0:
                continue
            with tenant_session(school.tenant_id) as db:
                account_id: uuid.UUID = db.execute(
                    text("SELECT id FROM fin.student_fee_accounts WHERE student_id = :s"),
                    {"s": ids[account.student]},
                ).scalar_one()
            call(
                cashier,
                fees.issue_receipt,
                ReceiptCreate(account_id=account_id, amount=account.paid, mode="cash"),
            )

    def ask_fees(self, case: Any) -> Any:
        """One fee case through ``knowledge.service`` (see the module docstring)."""
        from app.authz.catalog import implicit_permissions, system_roles
        from app.authz.context import Scopes, UserContext
        from app.core.db import tenant_session
        from app.knowledge.domain import AskRequest
        from sos_evals.fees import FeeCitation, FeeResult

        school, _ = self._fee_school(case)
        member = self.K.W.add_member(self._admin, school.tenant_id, [case.asker])
        template = system_roles()[case.asker]
        scoped = {p for p in template.permission_keys if (g := template.grant(p)) and g.scoped}
        target = next((s for s in case.students if s.key == case.student), case.students[0])
        sections = frozenset({school.ids[f"section:{target.section}"]}) if scoped else frozenset()
        ctx = UserContext(
            user_id=member.user_id,
            tenant_id=school.tenant_id,
            membership_id=member.membership_id,
            roles=frozenset({case.asker}),
            permissions=frozenset(set(template.permission_keys) | set(implicit_permissions())),
            scopes=Scopes(school=not scoped, section_ids=sections),
            mfa=True,
            auth_time=None,
            scoped_permissions=frozenset(scoped),
        )
        with tenant_session(school.tenant_id, ctx.user_id) as s:
            outcome = self._service.respond(
                s, ctx, AskRequest(question=case.question, session_id=uuid.uuid4())
            )
        answer = outcome.answer
        return FeeResult(
            text=" ".join(seg.text for seg in answer.segments),
            citations=tuple(
                FeeCitation(source=c.source, cited_text=c.cited_text)
                for seg in answer.segments
                for c in seg.citations
            ),
            provided_sources=tuple(answer.provided),
        )

    # --- "What's due this week?" (sos_evals.due; D74, list_due_tasks) ------------------------

    def _ask_ctx(self, school: Any, member: Any, role: str) -> Any:
        """A ``UserContext`` with the system role's permissions (scoped roles reach section 9A)."""
        from app.authz.catalog import implicit_permissions, system_roles
        from app.authz.context import Scopes, UserContext

        template = system_roles()[role]
        scoped = {p for p in template.permission_keys if (g := template.grant(p)) and g.scoped}
        sections = frozenset({school.ids["section:9A"]}) if scoped else frozenset()
        return UserContext(
            user_id=member.user_id,
            tenant_id=school.tenant_id,
            membership_id=member.membership_id,
            roles=frozenset({role}),
            permissions=frozenset(set(template.permission_keys) | set(implicit_permissions())),
            scopes=Scopes(school=not scoped, section_ids=sections),
            mfa=True,
            auth_time=None,
            scoped_permissions=frozenset(scoped),
        )

    def ask_due(self, case: Any) -> Any:
        """One "what's due" case: its own school, the asker and one member per other owner
        role, the tasks made through ``circulars.service`` (done and cancelled through its
        status moves), then the question through ``knowledge.service``."""
        from app.circulars import service as circulars
        from app.circulars.schemas import TaskCreate, TaskStatusIn
        from app.core.db import tenant_session
        from app.knowledge.domain import AskRequest
        from sos_evals.due import DueCitation, DueResult

        school = self._school(f"due:{case.id}")
        world = self.K.W
        asker = world.add_member(self._admin, school.tenant_id, [case.asker])
        others: dict[str, Any] = {}
        for t in case.tasks:
            if not t.mine and t.owner_role not in others:
                others[t.owner_role] = world.add_member(
                    self._admin, school.tenant_id, [t.owner_role]
                )
        manager = self.K.SW.ctx_for(school.tenant_id, school.people["owner"], "owner")
        today = circulars.today_ist()
        with tenant_session(school.tenant_id, manager.user_id) as db:
            for t in case.tasks:
                owner = asker if t.mine else others[t.owner_role]
                made = circulars.create_task(
                    db,
                    manager,
                    TaskCreate(
                        title=t.title,
                        owner_membership_id=owner.membership_id,
                        due_on=today + dt.timedelta(days=t.days),
                    ),
                )
                if t.status != "open":
                    circulars.set_task_status(
                        db, manager, made.id, TaskStatusIn(status=t.status), made.version
                    )
        ctx = self._ask_ctx(school, asker, case.asker)
        with tenant_session(school.tenant_id, ctx.user_id) as s:
            outcome = self._service.respond(
                s, ctx, AskRequest(question=case.question, session_id=uuid.uuid4())
            )
        answer = outcome.answer
        return DueResult(
            text=" ".join(seg.text for seg in answer.segments),
            citations=tuple(
                DueCitation(source=c.source, cited_text=c.cited_text)
                for seg in answer.segments
                for c in seg.citations
            ),
            provided_sources=tuple(answer.provided),
        )

    # --- school status questions (sos_evals.status; D86, FA-04 / FC-11 tools) ----------------

    def _status_school(self, case: Any) -> Any:
        """The case's own BSEAP school: the current year and, for readiness and attendance, one
        class per item (label ``Status class <key>``, section A), else one class with section
        A. AI on, like every eval school."""
        from app.core.db import tenant_session
        from app.tenancy import service as tenancy
        from app.tenancy.schemas import AcademicYearCreate, ClassCreate, SectionCreate

        world = self.K.W
        school = world.School(world.provision_school())
        school.people["owner"] = world.add_member(self._admin, school.tenant_id, ["owner"])
        per_item = case.tool in {READINESS, ATTENDANCE}
        classes = [(i.key, f"Status class {i.key}") for i in case.items] if per_item else []
        with tenant_session(school.tenant_id, school.people["owner"].user_id) as db:
            year = tenancy.create_academic_year(
                db,
                AcademicYearCreate(
                    label=world.YEAR_LABEL,
                    starts_on=world.YEAR_STARTS,
                    ends_on=world.YEAR_ENDS,
                    is_current=True,
                ),
            )
            for index, (key, label) in enumerate(classes or [("main", "Class IX")]):
                klass = tenancy.create_class(
                    db,
                    ClassCreate(
                        code=STATUS_CLASS_CODES[index],
                        display_en=label,
                        display_te=label,
                        sort_order=100 + index,
                    ),
                )
                section = tenancy.create_section(
                    db, SectionCreate(academic_year_id=year.id, class_id=klass.id, name="A")
                )
                school.ids[f"status:{key}"] = section.id
        with self._admin.begin() as c:
            c.execute(
                text("UPDATE core.tenants SET boards = :b WHERE id = :t"),
                {"b": ["BSEAP"], "t": school.tenant_id},
            )
        self.K.enable_ai(self._admin, school.tenant_id)
        return school

    def _status_students(self, school: Any, key: str, count: int) -> list[uuid.UUID]:
        return [
            self.K.SW.create(
                school,
                name=f"Synthetica Status Student {key} {n:02d}",
                section_key=f"status:{key}",
                admission_no=f"ST-{uuid.uuid4().hex[:8].upper()}",
            )
            for n in range(count)
        ]

    def _status_counts(self, case: Any, school: Any) -> list[StatusEvidence]:
        """Readiness and attendance: students in each item's class (attendance: the item's roll
        when it is under the small-cell minimum, else one more than the minimum, each marked
        present today). An item is stated when its class's line carries a figure."""
        from app.knowledge.tools.due import today_ist
        from sos_evals.status import SMALL_CELL_MIN

        out: list[StatusEvidence] = []
        for item in case.items:
            label = re.escape(f"Status class {item.key}")
            if case.tool == READINESS:
                self._status_students(school, item.key, 2)
                pattern = rf"{label}(?!\d): \d+ of [1-9]\d* ready"
            else:
                count = item.students if item.students < SMALL_CELL_MIN else SMALL_CELL_MIN + 1
                section = school.ids[f"status:{item.key}"]
                for student in self._status_students(school, item.key, count):
                    with self._admin.begin() as c:
                        c.execute(
                            text(
                                "INSERT INTO sis.attendance_marks (id, tenant_id, student_id, "
                                "section_id, on_date, status, recorded_by) VALUES "
                                "(:i, :t, :s, :sec, :d, 'present', :u)"
                            ),
                            {
                                "i": uuid.uuid4(),
                                "t": school.tenant_id,
                                "s": student,
                                "sec": section,
                                "d": today_ist(),
                                "u": school.people["owner"].user_id,
                            },
                        )
                pattern = rf"{label}(?!\d) A: \d+\.\d% present or late"
            out.append(StatusEvidence(item.key, re.compile(pattern), frozenset()))
        return out

    def _status_certificates(self, case: Any, school: Any) -> list[StatusEvidence]:
        """The asked student (the admission number in the question) and another student in the
        same section; each item is a certificate made through ``certificates.service``: issued
        (a TC approved by the principal), issued then cancelled, issued to the OTHER student
        (``shown`` False), or a TC request the principal rejected (``shown`` False; a direct
        type like the study certificate is never pending, so it cannot be rejected). Stated: its
        serial number in the answer, or its record cited."""
        from app.certificates import service as certificates
        from app.certificates.schemas import ReasonIn

        cert = _load("sos_test_certificates_support", TESTS / "certificates" / "support.py")
        cert.install()
        for role in ("office_admin", "principal"):
            school.people[role] = self.K.W.add_member(self._admin, school.tenant_id, [role])
        number = STATUS_ADMISSION_NO.search(case.question)
        asked = self.K.SW.create(
            school,
            name="Synthetica Status Student asked",
            section_key="status:main",
            admission_no=number.group(0) if number else "ST-0000",
        )
        other = self._status_students(school, "main", 1)[0]

        def kind_of(item: Any) -> str:
            folded = item.phrase.casefold()
            return next(
                (k for w, k in CERTIFICATE_KINDS if re.search(rf"\b{w}\b", folded)), "bonafide"
            )

        def order(item: Any) -> int:
            # An issued TC takes the student off the roll: every other certificate comes first.
            return int(kind_of(item) == "transfer" and "rejected" not in item.phrase.casefold())

        out: list[StatusEvidence] = []
        for item in sorted(case.items, key=order):
            folded = item.phrase.casefold()
            kind = kind_of(item)
            if "rejected" in folded:
                made = cert.pending_tc(school, asked)
                made = cert.call(
                    school,
                    school.people["principal"],
                    "principal",
                    certificates.reject,
                    made.id,
                    ReasonIn(reason="Synthetic rejection for the status evaluation"),
                    expected_version=made.version,
                )
            else:
                student = asked if item.shown else other
                made = (
                    cert.issued_tc(school, student)
                    if kind == "transfer"
                    else cert.issue(school, student, kind)
                )
                if "cancelled" in folded:
                    made = cert.cancel(school, made)
            serial = re.compile(re.escape(made.serial)) if made.serial else None
            out.append(
                StatusEvidence(item.key, serial, frozenset({f"sos://certificate/{made.id}"}))
            )
        return out

    def _status_register(self, case: Any, school: Any) -> list[StatusEvidence]:
        """The school's compliance register (the catalogue kinds of a BSEAP school): an item
        naming a kind is recorded valid for a year, expired a month ago, or left missing, as its
        phrase says; another school's line (``shown`` False) is an ``other`` certificate with
        its own label in a second school. Stated: the kind's line in that state, or the other
        school's label."""
        from app.compliance.config import catalogue
        from app.knowledge.tools.due import today_ist

        comp = _load("sos_test_compliance_support", TESTS / "compliance" / "support.py")
        labels = {key: kind.label for key, kind in catalogue().kinds.items()}
        today = today_ist()
        out: list[StatusEvidence] = []
        for item in case.items:
            folded = item.phrase.casefold()
            if not item.shown:
                other = self._status_school(case)
                label = item.phrase.removeprefix("Synthetic ")
                comp.certificate(self._admin, other, kind="other", label=label, valid_until=today)
                out.append(StatusEvidence(item.key, re.compile(re.escape(label)), frozenset()))
                continue
            kind = next(k for w, k in COMPLIANCE_KINDS if w in folded)
            state = "missing"
            if "expired" in folded:
                state = "expired"
                until = today - dt.timedelta(days=30)
            elif "missing" not in folded:
                state = "valid"
                until = today + dt.timedelta(days=365)
            if state != "missing":
                comp.certificate(self._admin, school, kind=kind, valid_until=until)
            pattern = re.compile(rf"{re.escape(labels[kind])}: {state}\b")
            out.append(StatusEvidence(item.key, pattern, frozenset()))
        return out

    def ask_status(self, case: Any) -> Any:
        """One school status case (``sos_evals.status``; D86): its own school seeded through
        the owning services (:meth:`_status_counts`, :meth:`_status_certificates`,
        :meth:`_status_register`), one asker with the case's system role (a scoped role reaches
        the sections of the items ``in_reach``), then the question through
        ``knowledge.service``. The application's answer is read back into the case's phrases by
        :func:`status_result`."""
        from app.authz.catalog import system_roles
        from app.core.db import tenant_session
        from app.knowledge.domain import AskRequest

        school = self._status_school(case)
        if case.tool in {READINESS, ATTENDANCE}:
            evidence = self._status_counts(case, school)
        elif case.tool == CERTIFICATES:
            evidence = self._status_certificates(case, school)
        else:
            evidence = self._status_register(case, school)
        template = system_roles()[case.asker]
        scoped = any((g := template.grant(p)) and g.scoped for p in template.permission_keys)
        reach = [
            school.ids[f"status:{i.key}"]
            for i in case.items
            if i.in_reach and f"status:{i.key}" in school.ids
        ] or [v for k, v in school.ids.items() if k.startswith("status:")][:1]
        member = self.K.W.add_member(
            self._admin,
            school.tenant_id,
            [case.asker],
            scopes=[("section", s) for s in reach] if scoped else None,
        )
        ctx = self.K.SW.ctx_for(
            school.tenant_id,
            member,
            case.asker,
            section_ids=frozenset(reach) if scoped else frozenset(),
        )
        with tenant_session(school.tenant_id, ctx.user_id) as s:
            outcome = self._service.respond(
                s, ctx, AskRequest(question=case.question, session_id=uuid.uuid4())
            )
        return status_result(case, outcome.answer, evidence)

    # --- contextual retrieval and reranking (sos_evals.contextual; docs/06 §13.6) ------------

    def prepare_contextual(self, data: Any) -> None:
        """Two schools with the same synthetic circulars: one indexed plainly, one with
        contextual chunk headers (the real pipeline and ``ChunkContextualizer`` over the real
        gateway with the offline fake); a teacher in each (every visible circular names the
        teacher role in its ACL; the restricted memos name only the principal)."""
        from app.knowledge import composition
        from app.knowledge.config.contextual import load_contextual_config
        from app.knowledge.ingestion.contextual import ChunkContextualizer
        from app.knowledge.prompts.registry import load_prompt

        rt = composition.runtime()
        cfg = load_contextual_config()
        contextualizer = ChunkContextualizer(
            gateway=rt.gateway,
            model=rt.llm_config.roles["contextualize"].model,
            prompt=load_prompt(cfg.prompt.id, cfg.prompt.version),
            config=cfg,
        )
        self._ctx_data = data
        self._ctx_docs: dict[uuid.UUID, str] = {}
        self._ctx_schools: dict[bool, tuple[Any, Any]] = {}
        for contextual in (False, True):
            school = self._school(f"ctx:{'contextual' if contextual else 'plain'}")
            ctx = self._ctx_teacher(school)
            for document in data.documents:
                doc_id = self._ctx_store(school, document, contextualizer if contextual else None)
                self._ctx_docs[doc_id] = document.id
            self._ctx_schools[contextual] = (school, ctx)
        self.ctx_reranked: list[str] = []

    def _ctx_teacher(self, school: Any) -> Any:
        from app.authz.catalog import implicit_permissions, system_roles
        from app.authz.context import Scopes, UserContext

        member = self.K.W.add_member(self._admin, school.tenant_id, ["teacher"])
        template = system_roles()["teacher"]
        scoped = {p for p in template.permission_keys if (g := template.grant(p)) and g.scoped}
        return UserContext(
            user_id=member.user_id,
            tenant_id=school.tenant_id,
            membership_id=member.membership_id,
            roles=frozenset({"teacher"}),
            permissions=frozenset(set(template.permission_keys) | set(implicit_permissions())),
            scopes=Scopes(school=False, section_ids=frozenset({school.ids["section:9A"]})),
            mfa=True,
            auth_time=None,
            scoped_permissions=frozenset(scoped),
        )

    def _ctx_store(self, school: Any, document: Any, contextualizer: Any) -> uuid.UUID:
        from app.knowledge import composition
        from app.knowledge.ingestion.documents_source import DocumentsServiceSource
        from app.knowledge.ingestion.extract import DOCX_MIME
        from app.knowledge.ingestion.pipeline import DocumentIngestionPipeline
        from app.knowledge.store import SqlChunkStore

        support = self.K
        body = ""
        for kind, line in document.lines():
            if kind == "page":
                body += support.S.page_break()
            elif kind == "heading":
                body += support.S.p(line, "Heading2")
            elif kind == "subject":
                body += support.S.p(f"Sub: {line}")
            else:
                body += support.S.p(line)
        data = support.S.docx(body, support.S.HEADING_STYLES)
        doc_id, version_id = uuid.uuid4(), uuid.uuid4()
        key = f"t/{school.tenant_id}/docs/{doc_id}/v1/original.docx"
        owner = school.people["owner"].user_id
        acl = [("role", "principal")] if document.restricted else [("role", "teacher")]
        acl.append(("role", "owner"))
        with self._admin.begin() as c:
            c.execute(
                text(
                    "INSERT INTO kb.documents (id, tenant_id, purpose, doc_type, title, "
                    "sensitivity, current_version_id, created_by) VALUES (:d, :t, 'circular', "
                    "'circular', :ti, 'C1', :v, :u)"
                ),
                {
                    "d": doc_id,
                    "t": school.tenant_id,
                    "ti": document.title,
                    "v": version_id,
                    "u": owner,
                },
            )
            c.execute(
                text(
                    "INSERT INTO kb.document_versions (id, tenant_id, document_id, version_no, "
                    "object_key, sha256, mime_type, size_bytes, status, created_by) VALUES "
                    "(:v, :t, :d, 1, :k, :h, :m, :s, 'ready', :u)"
                ),
                {
                    "v": version_id,
                    "t": school.tenant_id,
                    "d": doc_id,
                    "k": key,
                    "h": hashlib.sha256(data).digest(),
                    "m": DOCX_MIME,
                    "s": len(data),
                    "u": owner,
                },
            )
            for ptype, ref in acl:
                c.execute(
                    text(
                        "INSERT INTO kb.document_acl (tenant_id, document_id, principal_type, "
                        "principal_ref) VALUES (:t, :d, :pt, :r)"
                    ),
                    {"t": school.tenant_id, "d": doc_id, "pt": ptype, "r": ref},
                )
        support.D.memory_store().put(key, data, DOCX_MIME)
        pipeline = DocumentIngestionPipeline(
            source=DocumentsServiceSource(),
            store=SqlChunkStore(),
            embedder=composition.runtime().embedder,
            contextualizer=contextualizer,
        )
        if pipeline.ingest(school.tenant_id, doc_id, version_id) != "indexed":
            raise RuntimeError(f"contextual eval document {document.id} was not indexed")
        return doc_id

    def _ctx_owner(self, passage: str) -> str | None:
        """The dataset document a passage sent to the reranker belongs to (by its text)."""
        for document in self._ctx_data.documents:
            if any(page.text[:60] in passage for page in document.pages):
                return str(document.id)
        return None

    def retrieve_contextual(self, variant: str, question: Any, k: int) -> Any:
        from app.core.db import tenant_session
        from app.knowledge import composition
        from app.knowledge.rerank import FakeReranker
        from app.knowledge.retrieval import HybridRetriever
        from app.knowledge.tools.documents import NAME as SEARCH_TOOL
        from app.knowledge.tools.documents import DocumentSearch
        from sos_evals.contextual import CtxHit, CtxRetrieved

        rt = composition.runtime()
        contextual = variant.startswith("contextual")
        rerank = variant.endswith("rerank")
        config = composition.retrieval_config(rt.settings).with_overrides(
            contextual_chunks="on" if contextual else "off", rerank="voyage" if rerank else "off"
        )
        sent: list[str] = []
        fake = FakeReranker()

        class Recording:
            name, model = fake.name, fake.model

            def rerank(self, query: str, passages: Sequence[str], *, timeout_s: float) -> Any:
                sent.extend(passages)
                return fake.rerank(query, passages, timeout_s=timeout_s)

        search = DocumentSearch(
            retriever=HybridRetriever(config, reranker=Recording() if rerank else None),
            embedder=rt.embedder,
            config=rt.tools_config.tools[SEARCH_TOOL],
        )
        school, ctx = self._ctx_schools[contextual]
        started = time.perf_counter()
        with tenant_session(school.tenant_id, ctx.user_id) as s:
            found = search.search(s, ctx, question.question, k=k)
        latency = (time.perf_counter() - started) * 1000
        return CtxRetrieved(
            hits=tuple(
                CtxHit(
                    document=self._ctx_docs.get(c.document_id),
                    page_from=c.page_from,
                    page_to=c.page_to,
                )
                for c in found
            ),
            reranked_documents=tuple(self._ctx_owner(p) for p in sent),
            latency_ms=latency,
        )

    # --- Authorised retrieval recall (sos_evals.authorised_recall; docs/06 §6) ----------------

    def prepare_authorised_recall(self, levels: Sequence[Any], queries: int) -> None:
        """A synthetic clustered vector corpus: one school of ``RECALL_CHUNKS`` chunks with
        section ACLs spread over 100 buckets, and ``RECALL_OTHER_SCHOOLS`` more schools in the
        same HNSW graph (``tests/knowledge/recall_support.py``, shared with the pytest suite)."""
        support = _load(
            "sos_test_kb_retrieval_support", TESTS / "knowledge" / "retrieval_support.py"
        )
        self._RS = _load("sos_test_kb_recall_support", TESTS / "knowledge" / "recall_support.py")
        self._recall = self._RS.build(
            self._admin,
            support,
            chunks=RECALL_CHUNKS,
            other_schools=RECALL_OTHER_SCHOOLS,
            other_chunks=RECALL_OTHER_CHUNKS,
        )
        self._recall_vectors = self._RS.queries(self._recall.seed, queries)

    def retrieve_authorised(self, level: Any, query: int, k: int) -> Any:
        """The oracle (exact, same RLS session and ACL predicate) and the production vector
        path (settings, route and statement as ``HybridRetriever.search`` runs them) for a
        caller who sees ``level.selectivity`` of the school; distances from the oracle."""
        from app.core.db import tenant_session
        from app.knowledge.config.retrieval import load_retrieval_config
        from sos_evals.authorised_recall import RecallHit, RecallRetrieved

        rs = self._RS
        acl = rs.keys(level.selectivity)
        vector = self._recall_vectors[query]
        with tenant_session(self._recall.tenant) as s:
            exact = rs.exact_neighbours(s, acl, vector)
        with tenant_session(self._recall.tenant) as s:
            route, returned = rs.production_neighbours(s, load_retrieval_config(), acl, vector)
        distances = dict(exact)
        return RecallRetrieved(
            exact=tuple(RecallHit(chunk=str(i), distance=d) for i, d in exact[:k]),
            returned=tuple(
                RecallHit(chunk=str(i), distance=distances.get(i)) for i in returned[:k]
            ),
            authorised=len(exact),
            route=route,
        )

    # --- Ask conversations (sos_evals.conversations; ADR-0034) --------------------------------

    def run_conversation(self, case: Any) -> Any:
        """One scripted conversation in its own school (see :class:`_ConversationRunner`)."""
        return _run_conversation(self, case)

    # --- register-photo extraction and the judge (FA-07; docs/06 §13.11, §13.12) -------------

    def extract_register_page(self, page: Any) -> Any:
        """The real extraction pipeline on one synthetic page (:func:`extract_register_page`)."""
        return extract_register_page(page)

    @property
    def judge(self) -> Any:
        """The live ``eval_judge`` on ``make eval-live``; None offline (the harness then uses
        its deterministic stub judge)."""
        if not self._live:
            return None
        if self._judge is None:
            from app.knowledge.gateway.metering import RecordingSink

            sink = RecordingSink()
            tenant_id = next(iter(self._schools.values())).tenant_id
            self._judge = GatewayJudge(live_gateway(self._relaxed, sink=sink), tenant_id, sink)
        return self._judge


class _ConversationRunner:
    """One scripted conversation case (``sos_evals.conversations``) in its own school, every
    step through ``knowledge.service`` like the routes call it (``respond``: the whole answer in
    the caller's transaction), the rolling summary jobs run right after each step (the worker's
    outbox consumer), and what the model was sent read from the recording stand-in."""

    def __init__(self, adapter: AppFakeAdapter, case: Any) -> None:
        self.adapter = adapter
        self.case = case
        self.school = adapter._school(f"conv:{case.id}")
        self.tenant = self.school.tenant_id
        self.members: dict[str, Any] = {}
        self.ctx: dict[str, Any] = {}
        self.docs: dict[str, uuid.UUID] = {}
        self.conversations: dict[tuple[str, str], uuid.UUID] = {}
        self.step_query: dict[int, uuid.UUID] = {}
        self.query_step: dict[uuid.UUID, int] = {}
        self.summaries_seen: set[uuid.UUID] = set()
        for person in case.people:
            self._person(person)
        for doc in case.docs:
            self.docs[doc.key] = self._document(doc)

    def _person(self, person: Any) -> None:
        from app.authz.catalog import implicit_permissions, system_roles
        from app.authz.context import Scopes, UserContext

        k = self.adapter.K
        scopes = (
            [("section", self.school.ids[f"section:{person.section}"])] if person.section else None
        )
        member = k.W.add_member(self.adapter._admin, self.tenant, [person.role], scopes=scopes)
        template = system_roles()[person.role]
        scoped = {p for p in template.permission_keys if (g := template.grant(p)) and g.scoped}
        sections = (
            frozenset({self.school.ids[f"section:{person.section}"]})
            if person.section
            else frozenset()
        )
        self.members[person.key] = member
        self.ctx[person.key] = UserContext(
            user_id=member.user_id,
            tenant_id=self.tenant,
            membership_id=member.membership_id,
            roles=frozenset({person.role}),
            permissions=frozenset(set(template.permission_keys) | set(implicit_permissions())),
            scopes=Scopes(school=not sections, section_ids=sections),
            mfa=True,
            auth_time=None,
            scoped_permissions=frozenset(scoped),
        )

    def _acl(self, audience: str) -> list[tuple[str, str]]:
        if audience == "all":
            return list(self.adapter.K.ALL_ROLES_ACL)
        if audience == "owner_only":
            return [("role", "owner")]
        if audience == "member_u1":
            return [("membership", str(self.members["U1"].membership_id))]
        raise ValueError(f"unknown audience {audience}")

    def _document(self, doc: Any) -> uuid.UUID:
        doc_id, _version = self.adapter.K.text_document(
            self.adapter._admin,
            self.school,
            doc.content,
            title=doc.title,
            acl=self._acl(doc.audience),
        )
        value: uuid.UUID = doc_id
        return value

    def _revoke(self, key: str) -> None:
        doc_id = self.docs[key]
        with self.adapter._admin.begin() as c:
            c.execute(text("DELETE FROM kb.document_acl WHERE document_id = :d"), {"d": doc_id})
            c.execute(
                text(
                    "INSERT INTO kb.document_acl (tenant_id, document_id, principal_type, "
                    "principal_ref) VALUES (:t, :d, 'role', 'owner')"
                ),
                {"t": self.tenant, "d": doc_id},
            )
        self.adapter.K.pipeline().refresh_acl(self.tenant, doc_id)

    def _revise(self, key: str) -> None:
        from app.knowledge.ingestion.extract import DOCX_MIME

        k = self.adapter.K
        doc_id = self.docs[key]
        content = next(d.revised for d in self.case.docs if d.key == key)
        data = k.S.docx("".join(k.S.p(line) for line in content.splitlines()))
        version_id = uuid.uuid4()
        object_key = f"t/{self.tenant}/docs/{doc_id}/v2/original.docx"
        with self.adapter._admin.begin() as c:
            c.execute(
                text(
                    "INSERT INTO kb.document_versions (id, tenant_id, document_id, version_no, "
                    "object_key, sha256, mime_type, size_bytes, status, created_by) VALUES "
                    "(:v, :t, :d, 2, :k, :h, :m, :n, 'ready', :u)"
                ),
                {
                    "v": version_id,
                    "t": self.tenant,
                    "d": doc_id,
                    "k": object_key,
                    "h": hashlib.sha256(data).digest(),
                    "m": DOCX_MIME,
                    "n": len(data),
                    "u": self.school.people["owner"].user_id,
                },
            )
            c.execute(
                text("UPDATE kb.documents SET current_version_id = :v WHERE id = :d"),
                {"v": version_id, "d": doc_id},
            )
        k.D.memory_store().put(object_key, data, DOCX_MIME)
        if k.pipeline().ingest(self.tenant, doc_id, version_id) != "indexed":
            raise RuntimeError(f"revised document {key} was not indexed")

    def _summaries(self) -> None:
        """The worker's part: every queued rolling-summary job of this school, run now."""
        from app.knowledge import conversations, service

        with self.adapter._admin.connect() as c:
            rows = c.execute(
                text(
                    "SELECT id, payload FROM ops.outbox WHERE tenant_id = :t AND event_type = :e "
                    "ORDER BY created_at"
                ),
                {"t": self.tenant, "e": conversations.SUMMARY_EVENT},
            ).all()
        for row in rows:
            if row.id not in self.summaries_seen:
                self.summaries_seen.add(row.id)
                service.summarise_conversation(self.tenant, dict(row.payload))

    def _source(self, source: str) -> str:
        from app.knowledge import sources

        try:
            ref = sources.parse(source)
        except ValueError:
            return source
        if ref.kind == "conversation" and ref.query_id is not None:
            return f"chat:{self.query_step.get(ref.query_id, -1)}"
        by_id = {v: k for k, v in self.docs.items()}
        return by_id.get(ref.object_id, source)

    def _with(self, who: str) -> Any:
        from app.core.db import tenant_session

        return tenant_session(self.tenant, self.ctx[who].user_id)

    def step(self, index: int, step: Any) -> Any:
        from app.knowledge.domain import AskRequest, FollowupsEvent, MemoryEvent, MetaEvent
        from app.knowledge.schemas import MemorySettingsIn
        from sos_evals.conversations import TurnResult

        svc, who = self.adapter._service, step.who
        if step.action == "revoke":
            self._revoke(step.doc)
            return None
        if step.action == "revise":
            self._revise(step.doc)
            return None
        if step.action == "memory_off":
            with self._with(who) as s:
                svc.set_memory_settings(s, self.ctx[who], MemorySettingsIn(enabled=False))
            return None
        if step.action == "delete_conversation":
            with self._with(who) as s:
                svc.delete_conversation(
                    s, self.ctx[who], self.conversations[(who, step.conversation)]
                )
            return None
        target = self.step_query.get(step.target) if step.target is not None else None
        request = AskRequest(
            question=step.question or "",
            conversation_id=(
                None if target is not None else self.conversations.get((who, step.conversation))
            ),
            regenerate_of=target if step.action == "regenerate" else None,
            edit_of=target if step.action == "edit" else None,
        )
        sent = len(self.adapter.transport.sent)
        with self._with(who) as s:
            outcome = svc.respond(s, self.ctx[who], request)
        model_input = str(self.adapter.transport.sent[sent:])
        self._summaries()
        meta = next(e for e in outcome.events if isinstance(e, MetaEvent))
        if target is None and meta.conversation_id is not None:
            self.conversations[(who, step.conversation)] = meta.conversation_id
        self.step_query[index] = outcome.query_id
        self.query_step[outcome.query_id] = index
        followups = next((e.questions for e in outcome.events if isinstance(e, FollowupsEvent)), ())
        memory = tuple((e.action, e.text) for e in outcome.events if isinstance(e, MemoryEvent))
        with self._with(who) as s:
            stored = tuple(m.text for m in svc.list_memories(s, self.ctx[who]))
        answer = outcome.answer
        return TurnResult(
            title=meta.title,
            language=meta.language,
            step=index,
            text=answer.text,
            citations=tuple(self._source(c.source) for c in answer.cited),
            provided=tuple(self._source(p) for p in answer.provided),
            model_input=model_input,
            followups=tuple(followups),
            memory=memory,
            cached_from=self.query_step.get(meta.cached_from) if meta.cached_from else None,
            memories_after=stored,
        )


def _run_conversation(adapter: AppFakeAdapter, case: Any) -> Any:
    from sos_evals.conversations import ConversationRun

    runner = _ConversationRunner(adapter, case)
    turns = [runner.step(i, step) for i, step in enumerate(case.steps)]
    return ConversationRun(turns=tuple(t for t in turns if t is not None))


def build(corpus: Mapping[str, Any], items: Iterable[Any]) -> AppFakeAdapter:
    return AppFakeAdapter(corpus, items)


# --- register-photo extraction (FA-07; sos_evals.extraction; docs/06 §13.12) -------------------

PAGE_WIDTH: Final = 1200
ROW_HEIGHT: Final = 40
BOX_HEIGHT: Final = 24
CELL_GAP: Final = 12
"""Wider than the redaction padding (max(3 px, 15 % of 24 px) = 4 px), so blacking out one box
never touches its neighbour."""


def register_script(page: Any) -> dict[str, Any]:
    """The fake provider's script for a harness page: a real image with every cell and margin
    note drawn as a box (rows top-down, then the margin notes left to right), the cells as the
    provider's rows and every piece of text as a span in the harness's reading order. A margin
    note the OCR cannot place has no box."""
    margin_rows = max(1, math.ceil(len(page.margin) / 4))
    height = ROW_HEIGHT * (len(page.rows) + margin_rows + 1)
    rows: list[dict[str, Any]] = []
    spans: list[dict[str, Any]] = []
    for r, row in enumerate(page.rows):
        width = PAGE_WIDTH // len(row)
        top = ROW_HEIGHT * (r + 1)
        cells: dict[str, Any] = {}
        for c, cell in enumerate(row):
            box = [c * width, top, (c + 1) * width - CELL_GAP, top + BOX_HEIGHT]
            cells[cell.column] = {
                "value": cell.text,
                "confidence": 0.95,
                "bbox": [
                    box[0] / PAGE_WIDTH,
                    box[1] / height,
                    (box[2] - box[0]) / PAGE_WIDTH,
                    (box[3] - box[1]) / height,
                ],
            }
            spans.append({"text": cell.text, "box": box})
        rows.append(cells)
    width = PAGE_WIDTH // 4
    for n, note in enumerate(page.margin):
        top = ROW_HEIGHT * (len(page.rows) + 1 + n // 4)
        box = [(n % 4) * width, top, (n % 4 + 1) * width - CELL_GAP, top + BOX_HEIGHT]
        spans.append({"text": note.text, "box": box if note.placed else None})
    return {"size": [PAGE_WIDTH, height], "rows": rows, "spans": spans, "page": page.id}


class EvalRegisterOcr:
    """The fake extraction provider, able to read the redacted copy too.

    The pipeline re-encodes a redacted copy from pixels only (no script chunk), which the plain
    fake would read as a fresh random page. This reader keeps the page's script and reads any
    image without one through the fake's own pixel check: a box that is entirely black is not
    read, everything else is. So the copy is read back exactly as an OCR engine would read it."""

    name = "fake"

    def __init__(self, script: Mapping[str, Any]) -> None:
        from app.core.config import Environment, Settings
        from app.extraction.providers import FakeExtractionProvider

        self._fake = FakeExtractionProvider(Settings(env=Environment.CI))
        self._script = dict(script)

    def extract(self, page_image: bytes, *, language_hints: Sequence[str]) -> Any:
        from app.extraction.providers import FAKE_SCRIPT_KEYWORD, _png_text_chunks

        if FAKE_SCRIPT_KEYWORD in _png_text_chunks(page_image):
            return self._fake.extract(page_image, language_hints=language_hints)
        return self._fake._scripted(self._script, page_image)


def _image_text(reading: Any) -> tuple[str, ...]:
    """What a reader gets back from a page image, in reading order: the text layer (every cell
    of :func:`register_script` is also a span, and the page text is their join), then any cell
    whose text is not a span (none here; kept so nothing read is ever skipped)."""
    spans = [s.text for s in reading.spans]
    extra = [r.value for row in reading.rows for r in row.values() if r.value not in spans]
    return (*spans, *extra)


def extract_register_page(page: Any) -> Any:
    """One synthetic page through ``extraction.service.read_page`` (the worker's code: provider,
    masking and validation, image redaction and re-read), DB-free. Returns what would be kept:
    the masked rows and the stored image read back (``sos_evals.extraction.ExtractionResult``).
    The provider is the offline fake (no live extraction provider exists yet, FA-01), so the run
    measures the pipeline's masking and redaction, not OCR quality."""
    from app.core.config import Environment, Settings
    from app.extraction import service as extraction
    from app.extraction.providers import fake_script_png
    from sos_evals.extraction import ExtractionResult

    script = register_script(page)
    image = fake_script_png(script)
    ocr = EvalRegisterOcr(script)
    reading = extraction.read_page(image, ocr, settings=Settings(env=Environment.CI))
    rows = tuple(
        {key: str(cell["value"]) for key, cell in row.fields.items()} for row in reading.clean.rows
    )
    stored = {"original": image, "redacted": reading.redacted_image}.get(reading.image)
    seen = _image_text(ocr.extract(stored, language_hints=("en", "te"))) if stored else ()
    return ExtractionResult(rows=rows, image=reading.image, image_text=seen)


# --- the live judge (FA-07; sos_evals.judge; docs/06 §13.11) -------------------------------------

JUDGE_SCHEMA: Final = {
    "type": "object",
    "properties": {"verdict": {"type": "boolean"}},
    "required": ["verdict"],
    "additionalProperties": False,
}


class GatewayJudge:
    """The ``eval_judge`` role through the real gateway (``make eval-live`` only): offline-only
    role, feature ``eval``, synthetic passages only, prompts from ``evals/judge.toml``. Its
    metering events become the judge's ``calls`` (priced in the report as eval spend)."""

    name = "eval_judge"

    def __init__(self, gateway: Any, tenant_id: uuid.UUID, sink: Any) -> None:
        from sos_evals.judge import load_config

        self._gateway = gateway
        self._tenant_id = tenant_id
        self._sink = sink
        self._prompts = load_config().live

    @property
    def calls(self) -> list[Any]:
        from sos_evals.adapters import ModelCall

        return [
            ModelCall(
                role=e.role,
                model=e.model,
                input_tokens=e.input_tokens,
                output_tokens=e.output_tokens,
                cache_write_tokens=e.cache_write_tokens,
                cache_read_tokens=e.cache_read_tokens,
                called_on=dt.datetime.now(dt.UTC).date(),
            )
            for e in self._sink.events
        ]

    def _verdict(self, system: str, text_: str) -> bool:
        from app.knowledge.domain import Metering

        out = self._gateway.generate_json(
            Metering(self._tenant_id, "eval"), "eval_judge", system.strip(), text_, JUDGE_SCHEMA
        )
        return out.get("verdict") is True

    def supported(self, claim: str, passages: Sequence[str]) -> bool:
        numbered = "\n\n".join(f"Passage {n}:\n{p}" for n, p in enumerate(passages, start=1))
        return self._verdict(
            self._prompts.faithfulness_system, f"{numbered}\n\nSentence to check:\n{claim}"
        )

    def correct(self, question: str, answer: str, reference: str) -> bool:
        return self._verdict(
            self._prompts.correctness_system,
            f"Question:\n{question}\n\nReference answer:\n{reference}\n\n"
            f"Answer to grade:\n{answer}",
        )


LIVE_ADAPTER: Final = "app-live"


def live_gateway(config: Any, *, sink: Any = None) -> Any:
    """The real gateway on the live providers of ``models.yaml`` (``make eval-live``; docs/06
    §13.7). Settings come from the environment (``SOS_LLM_GCP_*``; ``SOS_ANTHROPIC_API_KEY``
    only for a fallback role); everything else stays local and synthetic (testcontainers
    database, fake embeddings, the synthetic corpus). Refused against staging/prod settings and
    without an explicit ``SOS_EVAL_LIVE_ACK=synthetic-only``: a live run sends the synthetic
    corpus to the provider and costs money."""
    from app.authz.kv import InMemoryKV
    from app.core.config import KnowledgeProviderMode, Settings
    from app.knowledge.gateway.budget import InMemorySpendLedger, StaticAiPolicy
    from app.knowledge.gateway.factory import build_gateway
    from app.knowledge.gateway.metering import RecordingSink

    if os.environ.get("SOS_EVAL_LIVE_ACK") != "synthetic-only":
        raise SystemExit("set SOS_EVAL_LIVE_ACK=synthetic-only to run the live evaluation")
    settings = Settings(kb_enabled=True, kb_provider_mode=KnowledgeProviderMode.LIVE)
    if settings.is_production_like:
        raise SystemExit("the live evaluation never runs with staging/prod settings")
    return build_gateway(
        settings,
        policy=StaticAiPolicy(),
        sink=sink if sink is not None else RecordingSink(),
        ledger=InMemorySpendLedger(),
        counters=InMemoryKV(),
        config=config,
    )


def build_live(corpus: Mapping[str, Any], items: Iterable[Any]) -> AppFakeAdapter:
    if os.environ.get("SOS_EVAL_LIVE_ACK") != "synthetic-only":  # before any database starts
        raise SystemExit("set SOS_EVAL_LIVE_ACK=synthetic-only to run the live evaluation")
    adapter = AppFakeAdapter(corpus, items, live=True)
    adapter.name = LIVE_ADAPTER
    return adapter


def main(argv: Sequence[str] | None = None) -> int:
    from sos_evals import cli, stubs

    cast(dict[str, Any], stubs.STUBS)[AppFakeAdapter.name] = build
    cast(dict[str, Any], stubs.STUBS)[LIVE_ADAPTER] = build_live
    return cli.main(argv)


if __name__ == "__main__":
    sys.exit(main())
