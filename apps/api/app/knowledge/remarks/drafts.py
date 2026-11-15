"""Report-card remark drafts with AI: request text, schema and validation (ADR-0065;
FR-RC-041..FR-RC-047; docs/06 §10.7).

The class teacher presses "Draft remarks". The academics module makes a phrase-bank draft for
every child from that child's own locked results and attendance (no AI). With the school's
setting at ``ai``, the model gets, per child, exactly one block:

- an opaque label (``S1``...): never a name, an id or a roll number;
- the overall band and grade, the trend against the previous term;
- the subjects that stand out (strong, needing work, the rest) with their grades;
- the attendance band label ("90% or more"), never the exact figure;
- the phrase-bank draft, with the placeholder ``[CHILD]`` for the first name.

:class:`RemarkInput` has no field for anything else (behaviour notes, flags, indicators,
wellbeing, guardians, other children, Aadhaar, caste, religion; invariant 14, FR-RC-043): the
builder cannot send one. Every value is masked again (:func:`app.core.redaction.redact`).

The model returns one rewritten remark per label. :func:`validate` keeps a remark only when
(FR-RC-045):

1. it is English (no Telugu script while English first, ADR-0036) and not empty;
2. every number it writes is written in THAT child's block (so another child's grade or a made-up
   percentage fails), and every grade it writes ("A1", "grade B") is one of that child's;
3. every subject of the class it names is one of that child's subjects;
4. it names no label of the request (``S2``) and writes none of ``forbidden_terms`` (behaviour,
   wellbeing, family, identity, risk, money: the facts hold none of these, so such words would
   be invented about a child);
5. with the name filled in it fits the school's remark limit.

A remark that fails gets the reason code; the caller then shows the phrase-bank draft instead.
Pure: no database, web, network or gateway.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from app.core.redaction import redact
from app.knowledge.circulars.cited_notice import numbers_in
from app.knowledge.config.remarks import RemarksConfig

SCHEMA_TAG: Final = "sos:report_card_remarks.v1"

SCHEMA: Final[dict[str, Any]] = {
    "type": "object",
    "description": SCHEMA_TAG,
    "additionalProperties": False,
    "required": ["remarks"],
    "properties": {
        "remarks": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["ref", "text"],
                "properties": {
                    "ref": {"type": "string", "description": "The student label, e.g. S1"},
                    "text": {
                        "type": "string",
                        "description": "The remark; [CHILD] where the first name goes",
                    },
                },
            },
        }
    },
}

NAME_ROOM: Final = 20
"""Characters a filled-in first name may take when a remark's length is checked."""

_TELUGU: Final = re.compile(r"[ఀ-౿]")
_REF: Final = re.compile(r"\bS\d{1,3}\b")
_GRADE_WORD: Final = re.compile(r"\bgrades?\s*[:\-]?\s*([A-Za-z][0-9+\-]?)(?![\w+])", re.IGNORECASE)
_PLACEHOLDER_VARIANTS: Final = re.compile(
    r"\[\s*child(?:'s)?\s*(?:name)?\s*\]|\{\s*child\s*\}|<\s*child\s*>", re.IGNORECASE
)
_SPACES: Final = re.compile(r"\s+")
_BANDS: Final = {
    "excellent": "excellent",
    "good": "good",
    "satisfactory": "satisfactory",
    "needs_support": "needs support",
}

# Reason codes (audited as counts; never with text).
EMPTY: Final = "empty"
MISSING: Final = "missing"
NOT_ENGLISH: Final = "not_english"
UNSUPPORTED_NUMBER: Final = "unsupported_number"
UNSUPPORTED_GRADE: Final = "unsupported_grade"
OTHER_SUBJECT: Final = "other_subject"
REF_IN_TEXT: Final = "ref_in_text"
FORBIDDEN_TERM: Final = "forbidden_term"
TOO_LONG: Final = "too_long"
OTHER_CHILD_NAMED: Final = "other_child_named"
"""Set by the caller, which alone knows the section's first names (never sent)."""
REASONS: Final = (
    EMPTY,
    MISSING,
    NOT_ENGLISH,
    UNSUPPORTED_NUMBER,
    UNSUPPORTED_GRADE,
    OTHER_SUBJECT,
    REF_IN_TEXT,
    FORBIDDEN_TERM,
    TOO_LONG,
    OTHER_CHILD_NAMED,
)


@dataclass(frozen=True, slots=True)
class RemarkSubject:
    name: str
    grade: str | None


@dataclass(frozen=True, slots=True)
class RemarkInput:
    """Everything the model may learn about one child (FR-RC-043). No other field exists."""

    ref: str
    overall_band: str
    overall_grade: str | None
    trend: str | None
    attendance: str | None
    """The attendance band label ("90% or more"); None without a school calendar."""
    strengths: tuple[RemarkSubject, ...]
    needs_work: tuple[RemarkSubject, ...]
    other_subjects: tuple[RemarkSubject, ...]
    base_draft: str
    """The phrase-bank draft with the name placeholder."""

    @property
    def subjects(self) -> tuple[RemarkSubject, ...]:
        return (*self.strengths, *self.needs_work, *self.other_subjects)

    @property
    def grades(self) -> frozenset[str]:
        found = {s.grade for s in self.subjects if s.grade}
        if self.overall_grade:
            found.add(self.overall_grade)
        return frozenset(found)


@dataclass(frozen=True, slots=True)
class Checked:
    ref: str
    text: str | None
    """The remark with the placeholder (the caller fills in the name); None when refused."""
    reason: str | None


def _one_line(text: str) -> str:
    return _SPACES.sub(" ", redact(unicodedata.normalize("NFC", text))).strip()


def _subjects(items: Sequence[RemarkSubject]) -> str:
    return "; ".join(
        f"{_one_line(s.name)} ({_one_line(s.grade)})" if s.grade else _one_line(s.name)
        for s in items
    )


def block(item: RemarkInput) -> str:
    """One child's block of the request (masked; no name, id or roll number)."""
    lines = [f"{item.ref}", f"- overall: {_BANDS.get(item.overall_band, item.overall_band)}"]
    if item.overall_grade:
        lines[-1] += f" (grade {_one_line(item.overall_grade)})"
    lines.append(f"- since last term: {item.trend or 'no earlier term'}")
    lines.append(f"- attendance: {_one_line(item.attendance) if item.attendance else 'not known'}")
    if item.strengths:
        lines.append(f"- strong subjects: {_subjects(item.strengths)}")
    if item.needs_work:
        lines.append(f"- subjects needing work: {_subjects(item.needs_work)}")
    if item.other_subjects:
        lines.append(f"- other subjects: {_subjects(item.other_subjects)}")
    lines.append(f'- phrase-bank draft: "{_one_line(item.base_draft)}"')
    return "\n".join(lines) + "\n"


def build_requests(
    items: Sequence[RemarkInput], config: RemarksConfig
) -> list[tuple[str, tuple[RemarkInput, ...]]]:
    """The user messages, at most ``students_per_call`` children and ``max_input_chars`` each,
    with the children each one carries (only these labels may come back from it)."""
    head = (
        f"Placeholder for the child's first name: {config.placeholder}\n"
        "Write one remark for each student below.\n\nStudents:\n"
    )
    out: list[tuple[str, tuple[RemarkInput, ...]]] = []
    text = head
    carried: list[RemarkInput] = []
    for item in items:
        part = block(item) + "\n"
        if carried and (
            len(carried) >= config.students_per_call
            or len(text) + len(part) > config.max_input_chars
        ):
            out.append((text, tuple(carried)))
            text = head
            carried = []
        if len(head) + len(part) > config.max_input_chars:
            continue  # cannot be sent: the phrase-bank draft stays
        text += part
        carried.append(item)
    if carried:
        out.append((text, tuple(carried)))
    return out


def _clean(value: object, config: RemarksConfig) -> str:
    if not isinstance(value, str):
        return ""
    text = _one_line(value)
    return _PLACEHOLDER_VARIANTS.sub(config.placeholder, text)


def _mentions(text: str, phrase: str) -> bool:
    pattern = r"(?<![\w])" + re.escape(phrase) + r"(?![\w])"
    return re.search(pattern, text, re.IGNORECASE) is not None


def length_with_name(text: str, config: RemarksConfig) -> int:
    return len(text) + text.count(config.placeholder) * (NAME_ROOM - len(config.placeholder))


def _facts_lines(item: RemarkInput) -> str:
    """The child's block without its label line (the label's number is not a fact)."""
    return block(item).partition("\n")[2]


def _grade_ok(text: str, item: RemarkInput, grade_labels: Iterable[str]) -> bool:
    """Every grade ``text`` writes is one of the child's: scheme grades with a digit or two
    characters anywhere ("A1", "A+"), and any letter written as "grade X"."""
    own = item.grades
    for label in grade_labels:
        distinct = any(ch.isdigit() for ch in label) or len(label) > 1
        pattern = r"(?<![\w+])" + re.escape(label) + r"(?![\w+])"
        if distinct and label not in own and re.search(pattern, text):
            return False
    folded = {g.casefold() for g in own}
    return all(m.group(1).casefold() in folded for m in _GRADE_WORD.finditer(text))


def check(
    text: str,
    item: RemarkInput,
    config: RemarksConfig,
    *,
    subject_names: Iterable[str],
    grade_labels: Iterable[str],
    max_chars: int,
) -> str | None:
    """The reason code ``text`` (already cleaned) cannot stand for ``item``, or None."""
    own_subjects = {s.name.casefold() for s in item.subjects}
    checks: tuple[tuple[str, bool], ...] = (
        (EMPTY, not text),
        (NOT_ENGLISH, bool(_TELUGU.search(text))),
        (REF_IN_TEXT, bool(_REF.search(text))),
        # Not the label's own number: only the facts lines count.
        (UNSUPPORTED_NUMBER, not numbers_in(text) <= numbers_in(_facts_lines(item))),
        (UNSUPPORTED_GRADE, not _grade_ok(text, item, grade_labels)),
        (
            OTHER_SUBJECT,
            any(n.casefold() not in own_subjects and _mentions(text, n) for n in subject_names),
        ),
        (FORBIDDEN_TERM, any(_mentions(text, t) for t in config.forbidden_terms)),
        (TOO_LONG, length_with_name(text, config) > max_chars),
    )
    return next((code for code, failed in checks if failed), None)


def validate(
    raw: Mapping[str, object],
    items: Sequence[RemarkInput],
    config: RemarksConfig,
    *,
    subject_names: Iterable[str],
    grade_labels: Iterable[str],
    max_chars: int,
) -> dict[str, Checked]:
    """One :class:`Checked` per child of ``items`` (those sent in THIS request). A label that
    is not one of them, or comes twice, is ignored (its first remark counts)."""
    by_ref = {i.ref: i for i in items}
    subjects = tuple(subject_names)
    grades = tuple(grade_labels)
    found: dict[str, str] = {}
    remarks = raw.get("remarks")
    for entry in remarks if isinstance(remarks, list) else []:
        if not isinstance(entry, Mapping):
            continue
        ref = entry.get("ref")
        if isinstance(ref, str) and ref.strip() in by_ref and ref.strip() not in found:
            found[ref.strip()] = _clean(entry.get("text"), config)
    out: dict[str, Checked] = {}
    for ref, item in by_ref.items():
        if ref not in found:
            out[ref] = Checked(ref=ref, text=None, reason=MISSING)
            continue
        text = found[ref]
        reason = check(
            text, item, config, subject_names=subjects, grade_labels=grades, max_chars=max_chars
        )
        out[ref] = Checked(ref=ref, text=None if reason else text, reason=reason)
    return out


def names_other_child(text: str, own: str, roster: Iterable[str]) -> bool:
    """Whether ``text`` (name filled in) writes another child's first name of the section."""
    mine = own.casefold()
    return any(n != mine and len(n) > 1 and _mentions(text, n) for n in roster)


__all__ = [
    "FORBIDDEN_TERM",
    "MISSING",
    "NAME_ROOM",
    "OTHER_CHILD_NAMED",
    "REASONS",
    "SCHEMA",
    "SCHEMA_TAG",
    "TOO_LONG",
    "UNSUPPORTED_GRADE",
    "UNSUPPORTED_NUMBER",
    "Checked",
    "RemarkInput",
    "RemarkSubject",
    "block",
    "build_requests",
    "check",
    "length_with_name",
    "names_other_child",
    "validate",
]
