"""Board marks pre-check lines (FT-10; FR-EXP-031..035; DQ-033).

Pure module (no database): given a profile's :class:`~app.dq.profiles.MarksSpec`, one
candidate's recorded board codes, the class's catalogue subjects (with their board codes), the
exam chosen per component and the candidate's stored papers, :func:`candidate_marks` returns
one line per board subject with the state of each component mark. The DQ-033 check
(:mod:`app.dq.checks`) turns the problems into findings and the check sheet
(:mod:`app.dq.board_marks`) prints the same lines, so the two never disagree.

Nothing is corrected or rescaled (invariant 6): a paper out of another maximum than the board's
is a problem (``max_differs``), never converted.
"""

from __future__ import annotations

import uuid
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Final, Literal

from app.dq.profiles import MarksSpec

CANDIDATE_CODE_KEYS: Final = ("first_language", "second_language", "third_language")
SUBJECTS_CODE_KEY: Final = "board_subjects"
MARKS_CODE_KEYS: Final = (*CANDIDATE_CODE_KEYS, SUBJECTS_CODE_KEY)

MarkState = Literal["ok", "missing", "absent", "above_max", "max_differs", "no_exam", "unmapped"]
PROBLEM_STATES: Final = frozenset(
    {"missing", "absent", "above_max", "max_differs", "no_exam", "unmapped"}
)


@dataclass(frozen=True, slots=True)
class CatalogueSubjectFact:
    """An active catalogue subject of the candidate's class."""

    id: uuid.UUID
    optional: bool
    board_codes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class MarkFact:
    """One stored paper (marks C2, in memory only)."""

    max_marks: Decimal
    marks: Decimal | None
    absent: bool


@dataclass(frozen=True, slots=True)
class BoardMarksFacts:
    """What one profile's check needs: the exam chosen per component (or attempt), the
    catalogue subjects per class code and the stored papers by (student, exam, subject)."""

    sources: Mapping[str, uuid.UUID]
    subjects: Mapping[str, tuple[CatalogueSubjectFact, ...]]
    marks: Mapping[tuple[uuid.UUID, uuid.UUID, uuid.UUID], MarkFact]

    def papers_of(self, student_id: uuid.UUID, exam_id: uuid.UUID) -> list[MarkFact]:
        return [m for (s, e, _), m in self.marks.items() if s == student_id and e == exam_id]


@dataclass(frozen=True, slots=True)
class ComponentMark:
    key: str
    max_marks: Decimal
    exam_id: uuid.UUID | None
    state: MarkState
    marks: Decimal | None = None
    paper_max: Decimal | None = None


@dataclass(frozen=True, slots=True)
class SubjectLine:
    """One board subject of a candidate: ``listed`` is false for a code the profile does not
    list (``components`` empty); ``subject_id`` the catalogue subject standing for it."""

    code: str
    label: str
    listed: bool
    subject_id: uuid.UUID | None
    components: tuple[ComponentMark, ...]


@dataclass(frozen=True, slots=True)
class CandidateMarks:
    lines: tuple[SubjectLine, ...]
    no_subjects: bool

    @property
    def ready(self) -> bool:
        return not self.no_subjects and all(
            line.listed and all(c.state == "ok" for c in line.components) for line in self.lines
        )


def split_codes(value: str | None) -> list[str]:
    if value is None:
        return []
    return [p.strip().upper() for p in value.split(",") if p.strip()]


def candidate_codes(values: Mapping[str, str | None]) -> list[str]:
    """The board codes recorded for a candidate (languages first, then subjects), unique."""
    out: list[str] = []
    for key in MARKS_CODE_KEYS:
        out.extend(split_codes(values.get(key)))
    return list(dict.fromkeys(out))


def _catalogue_for(
    subjects: Iterable[CatalogueSubjectFact], code: str
) -> CatalogueSubjectFact | None:
    return next((s for s in subjects if code in s.board_codes), None)


def _has_paper(
    facts: BoardMarksFacts,
    student_id: uuid.UUID,
    subject_id: uuid.UUID,
    exams: Collection[uuid.UUID],
) -> bool:
    return any((student_id, e, subject_id) in facts.marks for e in exams)


def _component(  # noqa: PLR0911 - one return per mark state
    facts: BoardMarksFacts,
    student_id: uuid.UUID,
    subject: CatalogueSubjectFact | None,
    key: str,
    maximum: Decimal,
) -> ComponentMark:
    exam_id = facts.sources.get(key)
    if exam_id is None:
        return ComponentMark(key, maximum, None, "no_exam")
    if subject is None:
        return ComponentMark(key, maximum, exam_id, "unmapped")
    paper = facts.marks.get((student_id, exam_id, subject.id))
    if paper is None:
        return ComponentMark(key, maximum, exam_id, "missing")
    if paper.absent:
        return ComponentMark(key, maximum, exam_id, "absent", paper_max=paper.max_marks)
    if paper.marks is None:
        return ComponentMark(key, maximum, exam_id, "missing", paper_max=paper.max_marks)
    if paper.max_marks != maximum:
        return ComponentMark(key, maximum, exam_id, "max_differs", paper.marks, paper.max_marks)
    if paper.marks < 0 or paper.marks > maximum:
        return ComponentMark(key, maximum, exam_id, "above_max", paper.marks, paper.max_marks)
    return ComponentMark(key, maximum, exam_id, "ok", paper.marks, paper.max_marks)


def candidate_marks(
    spec: MarksSpec,
    *,
    student_id: uuid.UUID,
    class_code: str | None,
    values: Mapping[str, str | None],
    facts: BoardMarksFacts,
) -> CandidateMarks:
    """Every board subject of one candidate with the state of each component mark.

    ``candidate`` profiles take the recorded codes (FO-10); ``catalogue`` profiles take the
    class's catalogue subjects carrying a listed code, an elective one only when the candidate
    has a paper for it in one of the chosen exams (electives are not recorded per student)."""
    subjects = facts.subjects.get(class_code or "", ())
    picked: list[tuple[str, CatalogueSubjectFact | None]] = []
    # ADR-0071 (FR-SNR-036): ``candidate_or_catalogue`` takes the recorded codes when the
    # candidate has any (CBSE Class XII subject choices), else the catalogue as before.
    recorded = candidate_codes(values)
    by_candidate = spec.subjects_from == "candidate" or (
        spec.subjects_from == "candidate_or_catalogue" and bool(recorded)
    )
    if by_candidate:
        codes = recorded
        if not codes:
            return CandidateMarks(lines=(), no_subjects=True)
        picked = [(code, _catalogue_for(subjects, code)) for code in codes]
    else:
        exams = set(facts.sources.values())
        for row in subjects:
            code = next((c for c in row.board_codes if spec.subject(c) is not None), None)
            if code is None:
                continue
            if row.optional and not _has_paper(facts, student_id, row.id, exams):
                continue
            picked.append((code, row))
    lines: list[SubjectLine] = []
    for code, subject in picked:
        listed = spec.subject(code)
        if listed is None:
            if spec.unlisted == "finding":
                lines.append(SubjectLine(code, code, False, None, ()))
            continue
        components = tuple(
            _component(facts, student_id, subject, c.key, listed.components[c.key])
            for c in spec.components
            if c.key in listed.components
        )
        if not components:
            continue
        lines.append(
            SubjectLine(code, listed.label_en, True, subject.id if subject else None, components)
        )
    return CandidateMarks(lines=tuple(lines), no_subjects=False)


def mark_text(value: Decimal | None) -> str:
    """A mark as printed: no trailing zeros (``18``, ``17.5``)."""
    if value is None:
        return ""
    text = format(value.normalize(), "f")
    return text
