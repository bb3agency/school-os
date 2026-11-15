"""What "Draft remarks" may use for a section and period (ADR-0065; FR-RC-031..FR-RC-039;
D90, lead default, PO to confirm).

:func:`remark_draft_input` is the service API the knowledge module calls (academics never
imports AI: import-linter ``insights-without-ai``). It checks the caller's reach and the
school's setting, then builds, for each child asked for, the minimum facts of
:mod:`.remark_phrases` from that child's OWN card for the period (locked exams only), the
deterministic phrase-bank draft, and the first name the server puts in afterwards. Nothing
here reads behaviour notes, insights, wellbeing, guardians, Aadhaar, caste or religion
(invariant 14): the card content holds subjects, grades and attendance, and the facts builder
takes only those.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from sqlalchemy.orm import Session

from app.academics import report_card_repository as rrepo
from app.academics import report_cards as rc
from app.academics import scheme_service as scheme_svc
from app.academics import subject_repository as srepo
from app.academics.assessment_schemes import ANNUAL, Scheme
from app.academics.config import load_config
from app.academics.remark_phrases import (
    RemarkFacts,
    facts_for,
    load_phrase_bank,
    phrase_bank_draft,
)
from app.academics.report_card_schemas import RemarkDrafting, ReportCardContent
from app.authz.context import UserContext
from app.core.errors import Conflict
from app.students import service as students

NO_RESULTS: Final = "no_results"
"""Why a child gets no draft: no overall result in the period."""


@dataclass(frozen=True, slots=True)
class DraftStudent:
    student_id: uuid.UUID
    ref: str
    """Opaque label for this request (``S1``...): what the AI sees instead of any id or name."""
    first_name: str
    """Put in by the server after drafting; empty when the name is only initials. Never sent."""
    facts: RemarkFacts | None
    phrase_draft: str | None
    """The phrase-bank remark with the name placeholder; None without results."""
    skipped: str | None
    """:data:`NO_RESULTS` when no draft can be made."""
    attendance_label: str | None = None
    """The attendance band's label ("90% or more"), never the exact figure."""


@dataclass(frozen=True, slots=True)
class RemarkDraftInput:
    section_id: uuid.UUID
    period: str
    drafting: RemarkDrafting
    max_chars: int
    students: tuple[DraftStudent, ...]
    roster_first_names: frozenset[str]
    """Every child's first name in the section (case-folded): a draft for one child must not
    name another (checked on the server, never sent)."""
    subject_names: frozenset[str]
    """The class's subjects (a draft may name only the child's own)."""
    grade_labels: frozenset[str]
    """The scheme's grades (a draft may write only the child's own)."""
    phrase_bank_version: int


def _previous(scheme: Scheme, period: str) -> str | None:
    """The term before ``period`` (none for the first term and the annual card)."""
    if period == ANNUAL:
        return None
    keys = [t.key for t in scheme.terms]
    i = keys.index(period)
    return keys[i - 1] if i > 0 else None


def _locked(session: Session, frame: rc._Frame, ids: Sequence[uuid.UUID]) -> None:
    """Drafts use locked exams only (as generating, FR-RC-011): 409 ``exams_not_locked`` while
    an exam of the period with papers here is unlocked, 409 ``no_locked_exams`` without any."""
    counts = rc._period_exam_papers(session, frame, ids)
    held = [e for e in frame.exams if counts.get(e.id, 0) > 0]
    if not held:
        raise Conflict(
            "No exam of this period has marks in this section yet.", code="no_locked_exams"
        )
    if any(e.locked_at is None for e in held):
        raise Conflict(
            "Lock every exam of this period before drafting remarks.", code="exams_not_locked"
        )


def _facts(
    ref: str, card: ReportCardContent, previous: ReportCardContent | None
) -> RemarkFacts | None:
    attendance = card.attendance
    return facts_for(
        ref,
        overall_percent=card.overall_percent,
        overall_grade=card.overall_grade,
        subjects=[(s.name, s.percent, s.grade) for s in card.subjects],
        previous_overall=previous.overall_percent if previous is not None else None,
        present=attendance.present if attendance is not None else None,
        working_days=attendance.working_days if attendance is not None else None,
    )


def remark_draft_input(
    session: Session,
    ctx: UserContext,
    section_id: uuid.UUID,
    period: str,
    student_ids: Sequence[uuid.UUID] | None = None,
) -> RemarkDraftInput:
    """The draft input for a section and period (``report_card.remark`` in scope: a class
    teacher, their sections only; 404 otherwise, not revealed). 409 ``remark_drafts_off`` while
    the school's setting is off, ``no_scheme``, ``report_cards_approved`` (remarks are frozen),
    ``no_locked_exams``, ``exams_not_locked``; 422 ``unknown_period``, ``not_in_section``,
    ``too_many_students``. ``student_ids``: default every child of the section."""
    sec = rc._section(session, ctx, section_id, (rc.REMARK,))
    drafting = rc.remark_drafting(session)
    if drafting == "off":
        raise Conflict(
            "Remark drafts are off for this school. The principal can turn them on in the "
            "school settings.",
            code="remark_drafts_off",
        )
    scheme, _ = rc._scheme(session, sec)
    rc._period(scheme, period)
    batch = rrepo.batch_for(session, sec.year.id, sec.section.id, period)
    if batch is not None and batch.status == "approved":
        raise Conflict(
            "These report cards are approved. Generate them again before changing remarks.",
            code="report_cards_approved",
        )
    roster = rc._roster(session, sec.section)
    by_id = {s.student_id: s for s in roster}
    config = load_config().report_cards
    if student_ids is None:
        chosen = list(roster)
    else:
        errors = [
            rc._error(f"student_ids.{i}", "not_in_section")
            for i, sid in enumerate(student_ids)
            if sid not in by_id
        ]
        rc._refuse(errors)
        chosen = [by_id[sid] for sid in dict.fromkeys(student_ids)]
    if len(chosen) > config.max_students_per_batch:
        rc._refuse([rc._error("student_ids", "too_many_students")])
    frame = rc._frame(session, sec, period, print_rank=False, generation=1)
    _locked(session, frame, [s.student_id for s in roster])
    cards = rc._build(session, frame, chosen)
    earlier = _previous(scheme, period)
    previous: dict[uuid.UUID, ReportCardContent] = {}
    if earlier is not None:
        prev_frame = rc._frame(session, sec, earlier, print_rank=False, generation=1)
        previous = rc._build(session, prev_frame, chosen)
    bank = load_phrase_bank()
    out: list[DraftStudent] = []
    for i, s in enumerate(chosen, start=1):
        ref = f"S{i}"
        card = cards.get(s.student_id)
        facts = _facts(ref, card, previous.get(s.student_id)) if card is not None else None
        draft = (
            phrase_bank_draft(facts, f"{s.student_id}|{period}", config.max_remark_chars, bank)
            if facts is not None
            else None
        )
        out.append(
            DraftStudent(
                student_id=s.student_id,
                ref=ref,
                first_name=students.first_name_of(s.full_name),
                facts=facts,
                phrase_draft=draft,
                skipped=None if facts is not None else NO_RESULTS,
                attendance_label=(
                    getattr(bank.attendance, facts.attendance_band).label
                    if facts is not None and facts.attendance_band is not None
                    else None
                ),
            )
        )
    names = frozenset(n.casefold() for s in roster if (n := students.first_name_of(s.full_name)))
    subjects = srepo.list_subjects(session, sec.year.id, [sec.section.class_id])
    return RemarkDraftInput(
        section_id=sec.section.id,
        period=period,
        drafting=drafting,
        max_chars=config.max_remark_chars,
        students=tuple(out),
        roster_first_names=names,
        subject_names=frozenset(s.name for s in subjects),
        grade_labels=frozenset(g.grade for g in scheme_svc.grade_bands(scheme)),
        phrase_bank_version=bank.version,
    )


__all__ = ["NO_RESULTS", "DraftStudent", "RemarkDraftInput", "remark_draft_input"]
