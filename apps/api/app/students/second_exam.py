"""CBSE Class X second (May, optional) board exam list per section (FT-10; FR-EXP-041..044).

- ``section_grid``: the section's current-year students the caller reaches with
  ``student.read_basic`` (404 for a section outside the caller's scope or school), each with the
  registration (``second_exam_opt_in``), the subjects chosen (``second_exam_subjects``), the codes
  they may choose (offered in the second exam and recorded on the board candidates screen) and the
  issues of :func:`app.students.second_exam_rules.second_exam_issues` (the absent-limit rule needs
  the first exam's results and is raised by DQ-034 only).
- ``save_section``: records the choices through :func:`app.students.service.record_value`
  (``student.update_nonidentity`` with its scope on every student; one ``student.value.recorded``
  audit event per changed value) plus one ``student.second_exam.saved`` summary event, in the
  request's transaction. Codes not offered in the second exam are refused (422
  ``not_in_scheme``); too many subjects or a subject the student does not take stay visible as
  issues and DQ-034 findings (invariant 6: nothing is corrected automatically).

No new table: the registration is two attribute values (C2, not identity fields).
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from typing import Final

from sqlalchemy.orm import Session

from app.authz.context import UserContext
from app.core.errors import NotFound, ValidationFailed
from app.students import repository as repo
from app.students import service as svc
from app.students.board_candidate_schemas import BoardCodeOut
from app.students.board_catalogue import load_board_catalogue, normalise_codes, split_codes
from app.students.definitions import error
from app.students.second_exam_rules import (
    CHOICE_KEY,
    OPT_IN_KEY,
    SECOND_EXAM_KEYS,
    TAKEN_KEYS,
    SecondExamScheme,
    load_second_exam_rules,
    registered,
    taken_codes,
)
from app.students.second_exam_schemas import (
    SecondExamEntryIn,
    SecondExamGridOut,
    SecondExamIssueOut,
    SecondExamRowOut,
    SecondExamSaveIn,
    SecondExamSaveOut,
    SecondExamSchemeOut,
)
from app.tenancy import service as tenancy

SAVED_EVENT: Final = "student.second_exam.saved"
_KEYS: Final = (*SECOND_EXAM_KEYS, *TAKEN_KEYS)


def code_labels(scheme: SecondExamScheme) -> Mapping[str, str]:
    """English labels of board codes, from the FO-10 candidate scheme the rules name."""
    candidate = load_board_catalogue().schemes.get(scheme.candidate_scheme)
    return dict(candidate.codes) if candidate is not None else {}


def scheme_out(scheme: SecondExamScheme) -> SecondExamSchemeOut:
    labels = code_labels(scheme)
    return SecondExamSchemeOut(
        key=scheme.key,
        version=scheme.version,
        label_en=scheme.label_en,
        board=scheme.board,
        classes=list(scheme.classes),
        verified=scheme.verified,
        source=list(scheme.source),
        source_note=scheme.source_note,
        max_subjects=scheme.max_subjects,
        eligible=[BoardCodeOut(code=c, label=labels.get(c, c)) for c in scheme.eligible],
        absent_limit=scheme.absent_limit,
        best_of_two=scheme.best_of_two,
    )


def scheme_for_class(session: Session, class_code: str | None) -> SecondExamScheme | None:
    """The second-exam rules of the class's board (the class -> board map, FR-TEN-021, else the
    school's declared boards), or None."""
    if class_code is None:
        return None
    boards, class_boards = tenancy.school_boards(session)
    mapped = class_boards.get(class_code)
    wanted = {mapped} if mapped else set(boards)
    return next(
        (
            s
            for s in load_second_exam_rules().schemes.values()
            if s.applies_to(class_code) and (not wanted or s.board in wanted)
        ),
        None,
    )


def _section(
    session: Session, ctx: UserContext, section_id: uuid.UUID, permission: str
) -> tuple[svc._Structure, str | None]:
    structure = svc._structure(session)
    section = structure.sections.get(section_id)
    allowed = svc._allowed_sections(ctx, permission, structure)
    if section is None or (allowed is not None and section_id not in allowed):
        raise NotFound("Section not found")
    klass = structure.classes.get(section.class_id)
    return structure, (klass.code if klass is not None else None)


def _roll_key(roll: str | None) -> tuple[int, int, str]:
    if roll is None:
        return (1, 0, "")
    return (0, int(roll), "") if roll.isdecimal() else (0, 1 << 30, roll)


def _row_issues(
    scheme: SecondExamScheme, values: Mapping[str, str | None]
) -> list[SecondExamIssueOut]:
    return [
        SecondExamIssueOut(field=i.field, reason=i.reason, code=i.code)
        for i in scheme.issues(values)
    ]


def _grid(
    session: Session,
    ctx: UserContext,
    section_id: uuid.UUID,
    *,
    structure: svc._Structure,
    class_code: str | None,
) -> SecondExamGridOut:
    scheme = scheme_for_class(session, class_code)
    ids = svc.list_students_in_scope(session, ctx, section_ids=[section_id])
    summaries = svc.summaries(session, ctx, ids)
    canonical = svc.canonical_values(session, ids, _KEYS)
    rolls = {
        sid: next((e.roll_no for e in enrols if e.section_id == section_id), None)
        for sid, enrols in svc.active_enrolments(session, ids).items()
    }
    rows: list[SecondExamRowOut] = []
    for sid in ids:
        summary = summaries.get(sid)
        if summary is None or summary.status not in repo.LIVE_STATUSES:
            continue
        per = canonical.get(sid, {})
        values = {k: (per[k].value if k in per else None) for k in _KEYS}
        answer = values.get(OPT_IN_KEY)
        issues = _row_issues(scheme, values) if scheme is not None else []
        taken = taken_codes(values)
        rows.append(
            SecondExamRowOut(
                student_id=sid,
                admission_no=summary.admission_no,
                display_name=summary.display_name,
                roll_no=rolls.get(sid),
                registered=None if answer is None or not answer.strip() else registered(values),
                subjects=list(dict.fromkeys(split_codes(values.get(CHOICE_KEY)))),
                offered=[c for c in scheme.eligible if c in taken] if scheme is not None else [],
                issues=issues,
                ready=scheme is not None and registered(values) and not issues,
            )
        )
    rows.sort(key=lambda r: (_roll_key(r.roll_no), r.display_name or "", str(r.student_id)))
    return SecondExamGridOut(
        section_id=section_id,
        class_section=structure.label(section_id),
        class_code=class_code,
        scheme=scheme_out(scheme) if scheme is not None else None,
        rows=rows,
        registered_count=sum(1 for r in rows if r.registered),
        ready_count=sum(1 for r in rows if r.ready),
    )


def section_grid(session: Session, ctx: UserContext, section_id: uuid.UUID) -> SecondExamGridOut:
    """``GET /sections/{id}/second-exam`` (``student.read_basic``)."""
    structure, class_code = _section(session, ctx, section_id, svc.READ)
    return _grid(session, ctx, section_id, structure=structure, class_code=class_code)


def _entry_values(
    scheme: SecondExamScheme, entry: SecondExamEntryIn, index: int
) -> list[tuple[str, str]]:
    errors: list[dict[str, str]] = []
    out: list[tuple[str, str]] = []
    if entry.registered is not None:
        out.append((OPT_IN_KEY, "yes" if entry.registered else "no"))
    if entry.subjects:
        stored = normalise_codes(entry.subjects)
        if not stored or any(c not in scheme.eligible for c in stored.split(",")):
            errors.append(error(f"rows.{index}.subjects", "not_in_scheme"))
        out.append((CHOICE_KEY, stored))
    if errors:
        raise ValidationFailed(errors)
    return out


def save_section(
    session: Session, ctx: UserContext, section_id: uuid.UUID, data: SecondExamSaveIn
) -> SecondExamSaveOut:
    """``PUT /sections/{id}/second-exam`` (``student.update_nonidentity``). 422
    ``not_for_this_class`` when a row records a value for a class without a second exam,
    ``not_in_section``, ``not_in_scheme``."""
    structure, class_code = _section(session, ctx, section_id, svc.UPDATE)
    scheme = scheme_for_class(session, class_code)
    if scheme is None and any(
        r.registered is not None or r.subjects is not None for r in data.rows
    ):
        raise ValidationFailed([error("section_id", "not_for_this_class")])
    in_section = set(svc.list_students_in_scope(session, ctx, section_ids=[section_id]))
    seen: set[uuid.UUID] = set()
    planned: list[tuple[uuid.UUID, list[tuple[str, str]]]] = []
    errors: list[dict[str, str]] = []
    for index, entry in enumerate(data.rows):
        if entry.student_id not in in_section or entry.student_id in seen:
            errors.append(error(f"rows.{index}.student_id", "not_in_section"))
            continue
        seen.add(entry.student_id)
        if scheme is None:
            continue  # nothing to record (checked above)
        try:
            planned.append((entry.student_id, _entry_values(scheme, entry, index)))
        except ValidationFailed as exc:
            errors.extend(exc.errors)
    if errors:
        raise ValidationFailed(errors)
    recorded = unchanged = 0
    for student_id, values in planned:
        for key, value in values:
            before = repo.current_value(session, student_id, key, data.source)
            out = svc.record_value(
                session, ctx, student_id, key, data.source, value, permission=svc.UPDATE
            )
            # An older answer from a stronger source would hide this one (FR-QA5-055).
            svc.withdraw_values(session, ctx, student_id, [key], hiding=data.source)
            if before is not None and out.id == before.id:
                unchanged += 1
            else:
                recorded += 1
    for entry in data.rows if scheme is not None else ():
        if entry.subjects == []:  # the last subject was taken back (FR-STU-037)
            recorded += svc.withdraw_values(session, ctx, entry.student_id, [CHOICE_KEY])
    svc._audit(
        session,
        action=SAVED_EVENT,
        resource_type="section",
        resource_id=section_id,
        summary={
            "scheme": scheme.key if scheme is not None else None,
            "scheme_version": scheme.version if scheme is not None else None,
            "source": data.source,
            "students": len(planned),
            "recorded": recorded,
            "unchanged": unchanged,
        },
    )
    grid = _grid(session, ctx, section_id, structure=structure, class_code=class_code)
    return SecondExamSaveOut(recorded=recorded, unchanged=unchanged, grid=grid)
