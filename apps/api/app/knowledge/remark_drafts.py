""" "Draft remarks" on the report-card remarks grid (ADR-0065; FR-RC-031..FR-RC-050; D90, lead
default, PO to confirm).

Draft-only (invariant 9): nothing is written to the remarks. The answer fills the grid as
suggestions; the class teacher accepts or edits each one and saves through the existing remarks
route (``from_draft`` records which remarks started from a draft in that save's audit event).

Three short steps, so no transaction is open while the model works (as "Draft with AI" for
notices, FR-KB-117):

1. read, in the caller's ``tenant_session``, what may be used: ``academics.service.
   remark_draft_input`` checks reach (``report_card.remark`` in scope: a class teacher, their
   sections only; 404 otherwise), the school's setting (409 ``remark_drafts_off``), locked exams
   and frozen remarks, and returns each child's minimum facts with the phrase-bank draft;
2. with the setting at ``ai`` (and ``use_ai``): the per-person AI admission as Ask (429
   ``ai_rate_limited``), then :func:`app.knowledge.remark_ai.rewrite_remarks` (the gateway applies
   the school's AI switch and monthly budget; a refusal keeps the phrase-bank drafts and is
   reported as ``fallback_reason``). Each kept rewrite gets the child's first name on the server
   and is refused when it names another child of the section, holds a full Aadhaar number or no
   longer fits the remark limit;
3. the audit event ``report_card.remarks_drafted`` on the section (counts, reason codes, prompt
   version and model; never text or names).

The drafts are not billable answers of the AI answer bundle (``kb.queries`` is untouched); each
model call is metered in ``kb.llm_calls`` (role ``remark_draft``, feature ``report_cards``) and
charged to the school's AI budget, like notice drafts (FR-KB-113).
"""

from __future__ import annotations

import uuid
from collections import Counter
from collections.abc import MutableMapping
from typing import Any, Final

from app.academics import service as academics
from app.audit import service as audit
from app.authz.context import UserContext
from app.core.db import tenant_session
from app.core.errors import Forbidden
from app.core.logging import get_context, get_logger
from app.core.redaction import contains_full_aadhaar, redact
from app.knowledge import remark_ai
from app.knowledge import service as knowledge
from app.knowledge.remark_draft_schemas import RemarkDraftOut, RemarkDraftsIn, RemarkDraftsOut
from app.knowledge.remarks import drafts as rules

log = get_logger(__name__)

REMARK: Final = "report_card.remark"
AUDIT_EVENT: Final = "report_card.remarks_drafted"


def _request_id() -> str | None:
    value = get_context().get("request_id")
    return value if isinstance(value, str) else None


def _input(student: academics.DraftStudent) -> rules.RemarkInput | None:
    facts = student.facts
    if facts is None or student.phrase_draft is None:
        return None
    grades = {s.name: s.grade for s in facts.subjects}
    named = {*facts.strengths, *facts.needs_work}
    return rules.RemarkInput(
        ref=student.ref,
        overall_band=facts.overall_band,
        overall_grade=facts.overall_grade,
        trend=facts.trend,
        attendance=student.attendance_label,
        strengths=tuple(rules.RemarkSubject(n, grades.get(n)) for n in facts.strengths),
        needs_work=tuple(rules.RemarkSubject(n, grades.get(n)) for n in facts.needs_work),
        other_subjects=tuple(
            rules.RemarkSubject(s.name, s.grade) for s in facts.subjects if s.name not in named
        ),
        base_draft=student.phrase_draft,
    )


def _final_check(
    text: str, student: academics.DraftStudent, inp: academics.RemarkDraftInput
) -> str | None:
    """Server-only checks once the name is in (FR-RC-045): another child's first name, a full
    Aadhaar number, the remark limit."""
    if rules.names_other_child(text, student.first_name, inp.roster_first_names):
        return rules.OTHER_CHILD_NAMED
    if contains_full_aadhaar(text):
        return rules.FORBIDDEN_TERM
    if len(text) > inp.max_chars:
        return rules.TOO_LONG
    return None


def _draft(
    student: academics.DraftStudent,
    inp: academics.RemarkDraftInput,
    rewrite: remark_ai.RemarkRewrite | None,
) -> RemarkDraftOut:
    """The suggestion for one child: the AI's rewrite when it passed every check, else the
    phrase-bank draft with the reason the rewrite was not used."""
    if student.phrase_draft is None:
        return RemarkDraftOut(
            student_id=student.student_id, text=None, source=None, reason=student.skipped
        )
    phrase = redact(academics.fill_remark_name(student.phrase_draft, student.first_name))
    if rewrite is None:
        return RemarkDraftOut(student_id=student.student_id, text=phrase, source="phrase_bank")
    checked = rewrite.checked.get(student.ref)
    if checked is None:
        reason: str | None = rewrite.error_code or rules.MISSING
    elif checked.text is None:
        reason = checked.reason
    else:
        filled = academics.fill_remark_name(checked.text, student.first_name)
        reason = _final_check(filled, student, inp)
        if reason is None:
            return RemarkDraftOut(student_id=student.student_id, text=filled, source="ai")
    return RemarkDraftOut(
        student_id=student.student_id, text=phrase, source="phrase_bank", reason=reason
    )


def draft_section_remarks(
    ctx: UserContext,
    section_id: uuid.UUID,
    data: RemarkDraftsIn,
    *,
    scope: MutableMapping[str, Any] | None = None,
) -> RemarkDraftsOut:
    """Draft remarks for a section and period (module docstring). Raises 404 outside the
    caller's reach, 409 ``remark_drafts_off`` / ``no_scheme`` / ``report_cards_approved`` /
    ``no_locked_exams`` / ``exams_not_locked``, 422 ``not_in_section`` / ``too_many_students``
    / ``unknown_period``, 429 ``ai_rate_limited``."""
    if not ctx.has(REMARK):
        raise Forbidden()
    with tenant_session(ctx.tenant_id, ctx.user_id) as session:
        inp = academics.remark_draft_input(session, ctx, section_id, data.period, data.student_ids)
    items = [i for s in inp.students if (i := _input(s)) is not None]
    want_ai = inp.drafting == "ai" and data.use_ai and bool(items)
    rewrite: remark_ai.RemarkRewrite | None = None
    if want_ai:
        knowledge.admit_ai_request(ctx, scope=scope)
        rewrite = remark_ai.rewrite_remarks(
            ctx.tenant_id,
            items,
            subject_names=inp.subject_names,
            grade_labels=inp.grade_labels,
            max_chars=inp.max_chars,
        )
    drafts = [_draft(student, inp, rewrite) for student in inp.students]
    reasons = Counter(d.reason for d in drafts if d.reason is not None and d.text is not None)
    ai_count = sum(1 for d in drafts if d.source == "ai")
    fallback = rewrite.error_code if rewrite is not None else None
    if inp.drafting == "ai" and not data.use_ai:
        fallback = "ai_not_requested"
    summary: dict[str, Any] = {
        "period": data.period,
        "students": len(inp.students),
        "drafted": sum(1 for d in drafts if d.text is not None),
        "skipped": sum(1 for d in drafts if d.text is None),
        "ai": ai_count,
        "phrase_bank": sum(1 for d in drafts if d.source == "phrase_bank"),
        "drafting": inp.drafting,
        "phrase_bank_version": inp.phrase_bank_version,
    }
    if rewrite is not None:
        summary |= {
            "refused": dict(sorted(reasons.items())),
            "calls": rewrite.calls,
            "prompt_version": rewrite.prompt,
            "model": rewrite.model,
        }
    if fallback is not None:
        summary["fallback_reason"] = fallback
    with tenant_session(ctx.tenant_id, ctx.user_id) as session:
        audit.record(
            session,
            action=AUDIT_EVENT,
            resource_type="section",
            resource_id=inp.section_id,
            summary=summary,
            request_id=_request_id(),
        )
    log.info(
        "report_card.remarks_drafted",
        tenant_id=ctx.tenant_id,
        count=summary["drafted"],
        outcome="ai" if ai_count else "phrase_bank",
    )
    drafting = "ai" if inp.drafting == "ai" else "phrase_bank"
    return RemarkDraftsOut(
        section_id=inp.section_id,
        period=data.period,
        drafting=drafting,
        ai_used=ai_count > 0,
        fallback_reason=fallback,
        drafts=drafts,
        phrase_bank_version=inp.phrase_bank_version,
        prompt=rewrite.prompt if rewrite is not None and ai_count else None,
        model=rewrite.model if rewrite is not None and ai_count else None,
    )


__all__ = ["AUDIT_EVENT", "draft_section_remarks"]
