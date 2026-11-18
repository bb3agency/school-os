"""Board internal-assessment pre-check and the second-exam best-of-two view (FT-10; lead
decision D89; FR-EXP-031..050).

- ``overview``: the school's board marks profiles (``marks``) and the second-exam profile, each
  with its components, subjects, the exam chosen per component this academic year, whether the
  check sheet is final (every component has an exam and every chosen exam is locked, FT-01) and
  the portal calendar windows (FO-05). Reference data and exam names only (C1).
- ``set_sources``: choose the exam that feeds each component (``exam.manage``, school-wide);
  audited ``dq.board_marks.sources_set`` in the request's transaction (ids and keys only).
- ``section_marks``: one section's candidates with each board subject x component mark and its
  state, the same lines DQ-033 checks (:func:`app.dq.marks_checks.candidate_marks`) and the
  check sheet prints. ``marks.read`` reaching the section (404 otherwise) and
  ``student.read_basic``.
- ``best_of_two``: for the students registered for the CBSE Class X second exam, the two
  results per chosen subject and which one would count (information only, rule unconfirmed).

Findings are raised by the DQ engine (``POST /dq/runs`` with the profile key; DQ-033, DQ-034):
nothing here writes a finding or changes a mark (invariant 6). Logs and audit summaries carry
ids, keys and counts only (invariant 5).
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from decimal import Decimal
from typing import Final, Literal

from sqlalchemy.orm import Session

from app.academics import service as academics
from app.audit import service as audit
from app.authz.context import UserContext
from app.authz.scope import section_visible
from app.core.errors import Forbidden, NotFound, ValidationFailed
from app.core.ids import new_id
from app.core.logging import get_context, get_logger
from app.dq import calendar_service as calendar
from app.dq import repository as repo
from app.dq.board_marks_facts import load_board_marks, uses_marks
from app.dq.board_marks_schemas import (
    AttemptMarkOut,
    BestOfTwoOut,
    BestOfTwoRowOut,
    BestOfTwoSubjectOut,
    BoardExamChoiceOut,
    BoardMarkSourceOut,
    BoardMarkSourcesIn,
    BoardMarksOverviewOut,
    BoardMarksProfileOut,
    BoardMarksSectionOut,
    BoardMarksWindowOut,
    CandidateMarksOut,
    ComponentMarkOut,
    MarksComponentOut,
    MarksSubjectOut,
    SubjectLineOut,
)
from app.dq.marks_checks import MARKS_CODE_KEYS, BoardMarksFacts, candidate_marks
from app.dq.profiles import Profile, load_profiles, profile_board
from app.students import service as students
from app.tenancy import service as tenancy
from app.tenancy.schemas import AcademicYearOut, SectionOut

log = get_logger(__name__)

MARKS_READ: Final = "marks.read"
EXAM_MANAGE: Final = "exam.manage"
SOURCES_SET_EVENT: Final = "dq.board_marks.sources_set"
FIRST_ATTEMPT: Final = "first_attempt"
SECOND_ATTEMPT: Final = "second_attempt"


def _request_id() -> str | None:
    value = get_context().get("request_id")
    return value if isinstance(value, str) else None


def _error(field: str, code: str) -> dict[str, str]:
    return {"field": field, "code": code}


# --- profiles -------------------------------------------------------------------------------------


def school_marks_profiles(session: Session, *, include_all: bool = False) -> list[Profile]:
    """Marks and second-exam profiles of the school's boards (FR-TEN-020; every board while
    the school has declared none, or with ``include_all``)."""
    boards, _ = tenancy.school_boards(session)
    return [
        p
        for p in load_profiles().values()
        if uses_marks(p) and (include_all or not boards or (profile_board(p) or "") in boards)
    ]


def marks_profile(profile_key: str) -> Profile:
    """A marks or second-exam profile by key (422 ``unknown_profile``)."""
    profile = load_profiles().get(profile_key)
    if profile is None or not uses_marks(profile):
        raise ValidationFailed([_error("profile_key", "unknown_profile")])
    return profile


def components_of(profile: Profile) -> tuple[tuple[str, str], ...]:
    """(key, English label) of the profile's components, or its attempts."""
    if profile.marks is not None:
        return tuple((c.key, c.label_en) for c in profile.marks.components)
    return tuple((a.key, a.label_en) for a in profile.attempts)


def _current_year(session: Session) -> AcademicYearOut:
    year = tenancy.get_current_academic_year(session)
    if year is None:
        raise ValidationFailed([_error("academic_year_id", "no_current_year")])
    return year


def _sources_out(
    profile: Profile,
    sources: Mapping[str, uuid.UUID],
    exams: Mapping[uuid.UUID, academics.ExamState],
) -> tuple[list[BoardMarkSourceOut], list[str], list[uuid.UUID]]:
    out: list[BoardMarkSourceOut] = []
    missing: list[str] = []
    unlocked: list[uuid.UUID] = []
    for key, _ in components_of(profile):
        exam_id = sources.get(key)
        exam = exams.get(exam_id) if exam_id is not None else None
        if exam is None:
            missing.append(key)
            continue
        out.append(
            BoardMarkSourceOut(
                component_key=key, exam_id=exam.id, exam_name=exam.name, locked=exam.locked
            )
        )
        if not exam.locked and exam.id not in unlocked:
            unlocked.append(exam.id)
    return out, missing, unlocked


def _windows(
    session: Session, year: AcademicYearOut | None
) -> dict[str, list[BoardMarksWindowOut]]:
    out: dict[str, list[BoardMarksWindowOut]] = {}
    if year is None:
        return out
    for event in calendar.events_in_force(session, [year]):
        for key in event.profile_keys:
            out.setdefault(key, []).append(
                BoardMarksWindowOut(
                    event_key=event.key,
                    label_en=event.label_en,
                    opens_on=event.window.opens_on,
                    closes_on=event.window.closes_on,
                    confirmed=event.window.confirmed,
                    verified=event.verified,
                )
            )
    return out


def _profile_out(
    session: Session,
    profile: Profile,
    sources: Mapping[str, uuid.UUID],
    exams: Mapping[uuid.UUID, academics.ExamState],
    windows: Mapping[str, list[BoardMarksWindowOut]],
) -> BoardMarksProfileOut:
    _, class_boards = tenancy.school_boards(session)
    board = profile_board(profile)
    chosen, missing, unlocked = _sources_out(profile, sources, exams)
    spec = profile.marks
    final = not missing and not unlocked if spec is not None else not unlocked and bool(chosen)
    return BoardMarksProfileOut(
        key=profile.key,
        profile_version=profile.version,
        kind="marks" if spec is not None else "second_exam",
        label_en=profile.label_en,
        board=board,
        classes=list(profile.classes),
        applies_to_classes=[c for c in profile.classes if class_boards.get(c, board) == board],
        verified=profile.verified,
        source=list(profile.source),
        subjects_from=spec.subjects_from if spec is not None else None,
        components=[
            MarksComponentOut(key=k, label_en=label) for k, label in components_of(profile)
        ],
        subjects=[
            MarksSubjectOut(code=s.code, label_en=s.label_en, components=dict(s.components))
            for s in (spec.subjects if spec is not None else ())
        ],
        sources=chosen,
        missing_components=missing,
        unlocked_exams=unlocked,
        final=final,
        windows=windows.get(profile.key, []),
    )


def _year_sources(
    session: Session, year_id: uuid.UUID, profiles: Sequence[Profile]
) -> dict[str, dict[str, uuid.UUID]]:
    out: dict[str, dict[str, uuid.UUID]] = {p.key: {} for p in profiles}
    for row in repo.board_mark_sources(session, year_id, list(out)):
        out.setdefault(row["profile_key"], {})[row["component_key"]] = row["exam_id"]
    return out


def overview(
    session: Session, ctx: UserContext, *, include_all: bool = False
) -> BoardMarksOverviewOut:
    """``GET /board-marks`` (``dq.findings.read``)."""
    profiles = school_marks_profiles(session, include_all=include_all)
    year = tenancy.get_current_academic_year(session)
    if year is None:
        windows: dict[str, list[BoardMarksWindowOut]] = {}
        return BoardMarksOverviewOut(
            academic_year_id=None,
            exams=[],
            profiles=[_profile_out(session, p, {}, {}, windows) for p in profiles],
        )
    exams = academics.list_exams(session, ctx, year.id)
    states = academics.exam_states(session, [e.id for e in exams])
    sources = _year_sources(session, year.id, profiles)
    windows = _windows(session, year)
    return BoardMarksOverviewOut(
        academic_year_id=year.id,
        exams=[
            BoardExamChoiceOut(id=e.id, name=e.name, held_on=e.held_on, locked=e.locked)
            for e in exams
        ],
        profiles=[
            _profile_out(session, p, sources.get(p.key, {}), states, windows) for p in profiles
        ],
    )


def set_sources(
    session: Session, ctx: UserContext, profile_key: str, data: BoardMarkSourcesIn
) -> BoardMarksProfileOut:
    """``PUT /board-marks/{profile_key}/sources`` (``exam.manage`` school-wide). Components not
    sent are left as they are; ``exam_id: null`` clears one. 422 ``unknown_profile``,
    ``no_current_year``, ``unknown_component``, ``unknown_exam`` (not an exam of the current
    year), ``repeated``. Audit ``dq.board_marks.sources_set``."""
    profile = marks_profile(profile_key)
    year = _current_year(session)
    known = {k for k, _ in components_of(profile)}
    errors: list[dict[str, str]] = []
    seen: set[str] = set()
    wanted = {s.exam_id for s in data.sources if s.exam_id is not None}
    states = academics.exam_states(session, wanted)
    for i, item in enumerate(data.sources):
        if item.component_key not in known:
            errors.append(_error(f"sources.{i}.component_key", "unknown_component"))
        elif item.component_key in seen:
            errors.append(_error(f"sources.{i}.component_key", "repeated"))
        seen.add(item.component_key)
        if item.exam_id is not None:
            state = states.get(item.exam_id)
            if state is None or state.academic_year_id != year.id:
                errors.append(_error(f"sources.{i}.exam_id", "unknown_exam"))
    if errors:
        raise ValidationFailed(errors)
    existing = {
        r["component_key"]: r for r in repo.lock_board_mark_sources(session, year.id, profile.key)
    }
    changed: dict[str, str | None] = {}
    for item in data.sources:
        row = existing.get(item.component_key)
        if item.exam_id is None:
            if row is not None:
                repo.delete_board_mark_source(session, row["id"])
                changed[item.component_key] = None
        elif row is None:
            repo.insert_board_mark_source(
                session,
                {
                    "id": new_id(),
                    "academic_year_id": year.id,
                    "profile_key": profile.key,
                    "component_key": item.component_key,
                    "exam_id": item.exam_id,
                    "created_by": ctx.user_id,
                    "updated_by": ctx.user_id,
                },
            )
            changed[item.component_key] = str(item.exam_id)
        elif row["exam_id"] != item.exam_id:
            repo.update_board_mark_source(session, row["id"], item.exam_id, ctx.user_id)
            changed[item.component_key] = str(item.exam_id)
    if changed:
        audit.record(
            session,
            action=SOURCES_SET_EVENT,
            resource_type="academic_year",
            resource_id=year.id,
            summary={"profile_key": profile.key, "components": changed},
            request_id=_request_id(),
        )
        log.info("dq.board_marks.sources_set", resource_type="academic_year", resource_id=year.id)
    sources = _year_sources(session, year.id, [profile])[profile.key]
    exams = academics.exam_states(session, set(sources.values()))
    return _profile_out(session, profile, sources, exams, _windows(session, year))


# --- one section ----------------------------------------------------------------------------------


def _marks_section(session: Session, ctx: UserContext, section_id: uuid.UUID) -> SectionOut:
    """A current-year section the caller reaches with ``marks.read``: 403
    ``marks_read_required`` without the permission (the check sheet route is guarded by
    ``export.board``), 404 for a section outside its reach or school."""
    if not ctx.has(MARKS_READ):
        raise Forbidden(
            "Seeing these marks needs the marks permission for the section.",
            code="marks_read_required",
        )
    try:
        section = tenancy.get_section(session, section_id)
    except NotFound:
        raise NotFound("Section not found") from None
    year = tenancy.get_current_academic_year(session)
    if year is None or section.academic_year_id != year.id:
        raise NotFound("Section not found")
    if not section_visible(ctx, MARKS_READ, section):
        raise NotFound("Section not found")
    return section


def _class_code(session: Session, section: SectionOut) -> str | None:
    return next((c.code for c in tenancy.list_classes(session) if c.id == section.class_id), None)


def _label(session: Session, section: SectionOut, class_code: str | None) -> str:
    return f"{class_code or '?'}-{section.name}"


def _roll_key(roll: str | None) -> tuple[int, int, str]:
    if roll is None:
        return (1, 0, "")
    return (0, int(roll), "") if roll.isdecimal() else (0, 1 << 30, roll)


def _roster(
    session: Session, ctx: UserContext, section_id: uuid.UUID
) -> list[tuple[uuid.UUID, str | None, str | None, str | None]]:
    """(student id, admission no, display name, roll no) of the section, in roll order."""
    ids = students.list_students_in_scope(session, ctx, section_ids=[section_id])
    summaries = students.summaries(session, ctx, ids)
    rolls = {
        sid: next((e.roll_no for e in enrols if e.section_id == section_id), None)
        for sid, enrols in students.active_enrolments(session, ids).items()
    }
    rows = [
        (sid, s.admission_no, s.display_name, rolls.get(sid))
        for sid in ids
        if (s := summaries.get(sid)) is not None
    ]
    rows.sort(key=lambda r: (_roll_key(r[3]), r[2] or "", str(r[0])))
    return rows


def section_marks(
    session: Session, ctx: UserContext, profile_key: str, section_id: uuid.UUID
) -> BoardMarksSectionOut:
    """``GET /board-marks/{profile_key}/sections/{section_id}`` (``marks.read`` in scope).
    422 ``unknown_profile`` (also for the second-exam profile); a class outside the profile
    answers ``applies: false`` with no candidates."""
    section = _marks_section(session, ctx, section_id)  # 404 first: never reveal the section
    profile = marks_profile(profile_key)
    spec = profile.marks
    if spec is None:
        raise ValidationFailed([_error("profile_key", "unknown_profile")])
    class_code = _class_code(session, section)
    if class_code not in profile.classes:
        return BoardMarksSectionOut(
            profile_key=profile.key,
            section_id=section.id,
            class_section=_label(session, section, class_code),
            applies=False,
            final=False,
            candidates=[],
            ready_count=0,
        )
    roster = _roster(session, ctx, section_id)
    ids = [r[0] for r in roster]
    facts = load_board_marks(session, ids, [profile], academic_year_id=section.academic_year_id)
    profile_facts = facts.get(profile.key) or BoardMarksFacts({}, {}, {})
    canonical = students.canonical_values(session, ids, MARKS_CODE_KEYS)
    exams = academics.exam_states(session, set(profile_facts.sources.values()))
    _, missing, unlocked = _sources_out(profile, profile_facts.sources, exams)
    candidates: list[CandidateMarksOut] = []
    for sid, admission_no, name, roll in roster:
        per = canonical.get(sid, {})
        values = {k: (per[k].value if k in per else None) for k in MARKS_CODE_KEYS}
        result = candidate_marks(
            spec, student_id=sid, class_code=class_code, values=values, facts=profile_facts
        )
        candidates.append(
            CandidateMarksOut(
                student_id=sid,
                admission_no=admission_no,
                display_name=name,
                roll_no=roll,
                no_subjects=result.no_subjects,
                ready=result.ready,
                lines=[
                    SubjectLineOut(
                        code=line.code,
                        label=line.label,
                        listed=line.listed,
                        components=[
                            ComponentMarkOut(
                                key=c.key,
                                max_marks=c.max_marks,
                                state=c.state,
                                marks=c.marks,
                                paper_max=c.paper_max,
                            )
                            for c in line.components
                        ],
                    )
                    for line in result.lines
                ],
            )
        )
    return BoardMarksSectionOut(
        profile_key=profile.key,
        section_id=section.id,
        class_section=_label(session, section, class_code),
        applies=True,
        final=not missing and not unlocked,
        candidates=candidates,
        ready_count=sum(1 for c in candidates if c.ready),
    )


# --- best of two (information only) ---------------------------------------------------------------


def _attempt(
    facts: BoardMarksFacts, key: str, sid: uuid.UUID, subject_id: uuid.UUID | None
) -> AttemptMarkOut | None:
    exam_id = facts.sources.get(key)
    if exam_id is None or subject_id is None:
        return None
    paper = facts.marks.get((sid, exam_id, subject_id))
    if paper is None:
        return None
    return AttemptMarkOut(marks=paper.marks, max_marks=paper.max_marks, absent=paper.absent)


def _share(mark: AttemptMarkOut | None) -> Decimal | None:
    if mark is None or mark.absent or mark.marks is None or not mark.max_marks:
        return None
    return mark.marks / mark.max_marks


def _better(
    first: AttemptMarkOut | None, second: AttemptMarkOut | None
) -> Literal["first", "second", "same"] | None:
    a, b = _share(first), _share(second)
    if a is None and b is None:
        return None
    if b is None:
        return "first"
    if a is None:
        return "second"
    return "same" if a == b else ("first" if a > b else "second")


def best_of_two(
    session: Session, ctx: UserContext, section_id: uuid.UUID, profile_key: str
) -> BestOfTwoOut:
    """``GET /board-marks/{profile_key}/sections/{section_id}/best-of-two`` (``marks.read`` in
    scope and ``student.read_basic``): per registered student and chosen subject, the results
    of the exams chosen for the two attempts and which would count. Information only: the rule is
    not confirmed and nothing is stored. 422 ``unknown_profile``; ``applies: false`` for a class
    outside the profile."""
    section = _marks_section(session, ctx, section_id)  # 404 first: never reveal the section
    profile = marks_profile(profile_key)
    if profile.second_exam_scheme is None:
        raise ValidationFailed([_error("profile_key", "unknown_profile")])
    class_code = _class_code(session, section)
    if class_code not in profile.classes:
        return BestOfTwoOut(
            profile_key=profile.key,
            section_id=section.id,
            class_section=_label(session, section, class_code),
            applies=False,
            attempts=[],
            missing_attempts=[],
            rows=[],
        )
    grid = students.second_exam_section(session, ctx, section_id)
    labels = {c.code: c.label for c in (grid.scheme.eligible if grid.scheme else [])}
    registered = [r for r in grid.rows if r.registered]
    facts = load_board_marks(
        session,
        [r.student_id for r in registered],
        [profile],
        academic_year_id=section.academic_year_id,
    ).get(profile.key) or BoardMarksFacts({}, {}, {})
    exams = academics.exam_states(session, set(facts.sources.values()))
    chosen, missing, _ = _sources_out(profile, facts.sources, exams)
    subjects = facts.subjects.get(class_code or "", ())
    rows: list[BestOfTwoRowOut] = []
    for row in registered:
        lines: list[BestOfTwoSubjectOut] = []
        for code in row.subjects:
            subject = next((s for s in subjects if code in s.board_codes), None)
            subject_id = subject.id if subject is not None else None
            first = _attempt(facts, FIRST_ATTEMPT, row.student_id, subject_id)
            second = _attempt(facts, SECOND_ATTEMPT, row.student_id, subject_id)
            lines.append(
                BestOfTwoSubjectOut(
                    code=code,
                    label=labels.get(code, code),
                    first=first,
                    second=second,
                    better=_better(first, second),
                )
            )
        rows.append(
            BestOfTwoRowOut(
                student_id=row.student_id,
                admission_no=row.admission_no,
                display_name=row.display_name,
                roll_no=row.roll_no,
                subjects=lines,
            )
        )
    return BestOfTwoOut(
        profile_key=profile.key,
        section_id=section.id,
        class_section=grid.class_section,
        applies=True,
        attempts=chosen,
        missing_attempts=missing,
        rows=rows,
    )
