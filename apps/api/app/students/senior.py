"""CBSE senior secondary (Classes XI and XII): streams, per-student subject choices and the XI
registration / XII list-of-candidates pre-check sheets (wave F9; ADR-0071;
FR-SNR-011..FR-SNR-035).

- **Streams** (``sis.senior_streams``, ``sis.senior_stream_subjects``) are the school's own
  (CBSE has none): a name and the CBSE codes the stream offers, some taken by every student of
  the stream. Written with ``tenant.structure.manage`` (school scope), read with
  ``student.read_basic``; ``409 not_cbse_senior`` when neither Class XI nor XII of the school
  follows CBSE (nothing changes for state-board schools).
- **Subject choices** are the FO-10 attribute values: subject 1 is ``first_language`` and
  subjects 2 onwards ``board_subjects`` in order (the first five are the main subjects, CBSE
  explanation ii), recorded through :func:`app.students.board_candidate.record_planned` with
  ``student.update_nonidentity`` and its scope (C2, not identity fields: no change request).
  The student's stream is ``sis.senior_student_streams``.
- **Issues**: the board rules are :func:`app.students.board_catalogue.candidate_issues` for
  the scheme ``cbse-senior-secondary`` (the same rules DQ-032 raises as findings for the CBSE
  registration and LOC profiles); the school's stream rules come from
  :func:`app.students.senior_catalogue.stream_issues` and are never findings. Nothing is
  corrected automatically (invariant 6).

Audit (same transaction): ``student.senior_stream.created`` / ``.updated`` and one
``student.senior_subjects.saved`` per save (counts and ids only, never a value), besides the
``student.value.recorded`` events of each value.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Mapping, Sequence
from typing import Final

from sqlalchemy.orm import Session

from app.authz.context import UserContext
from app.core.errors import Conflict, NotFound, PreconditionFailed, ValidationFailed
from app.core.records import RecordTable
from app.students import repository as repo
from app.students import senior_repository as srepo
from app.students import service as svc
from app.students.board_candidate import (
    _roll_key,
    _section,
    entry_values,
    issues_for,
    record_planned,
    scheme_out,
    schemes_for_class,
)
from app.students.board_candidate_schemas import BoardCandidateEntryIn
from app.students.board_catalogue import (
    MEDIUM_KEY,
    PHOTO_KEY,
    PHOTO_READY,
    BoardScheme,
    load_board_catalogue,
)
from app.students.definitions import error
from app.students.models import SeniorStream, SeniorStreamSubject
from app.students.senior_catalogue import (
    FIRST_KEY,
    REST_KEY,
    SCHEME_KEY,
    SENIOR_CLASSES,
    SeniorCatalogue,
    load_senior_catalogue,
    ordered_codes,
    stored_values,
    stream_issues,
)
from app.students.senior_schemas import (
    PrecheckOut,
    PrecheckRowOut,
    PrecheckSubjectOut,
    SeniorCatalogueOut,
    SeniorClass,
    SeniorExclusiveOut,
    SeniorGridOut,
    SeniorGroupOut,
    SeniorRowOut,
    SeniorRulesOut,
    SeniorSaveIn,
    SeniorSaveOut,
    SeniorSubjectOut,
    SeniorTemplateOut,
    StreamCreateIn,
    StreamIssueOut,
    StreamListOut,
    StreamOut,
    StreamSubjectIn,
    StreamSubjectOut,
    StreamUpdateIn,
)

STRUCTURE_MANAGE: Final = "tenant.structure.manage"
STREAM_CREATED: Final = "student.senior_stream.created"
STREAM_UPDATED: Final = "student.senior_stream.updated"
SUBJECTS_SAVED: Final = "student.senior_subjects.saved"
KEYS: Final = (MEDIUM_KEY, FIRST_KEY, REST_KEY, PHOTO_KEY)


# --- applicability ------------------------------------------------------------------------------


def _senior_scheme(session: Session, class_code: str | None) -> BoardScheme | None:
    """The ordered (senior secondary) scheme the class follows, or None (not CBSE XI/XII)."""
    if class_code not in SENIOR_CLASSES:
        return None
    schemes = schemes_for_class(session, class_code, entry="ordered")
    return schemes[0] if schemes else None


def applies(session: Session) -> bool:
    """True when Class XI or XII of the school follows CBSE (the class -> board map, else the
    declared boards; every scheme when the school declared none, FR-TEN-020/021)."""
    return any(_senior_scheme(session, c) is not None for c in SENIOR_CLASSES)


def _require_applies(session: Session) -> None:
    if not applies(session):
        raise Conflict("Class XI and XII of this school do not follow CBSE", code="not_cbse_senior")


# --- catalogue ----------------------------------------------------------------------------------


def catalogue(session: Session) -> SeniorCatalogueOut:
    """``GET /senior-secondary/catalogue`` (reference data plus whether it applies)."""
    cat = load_senior_catalogue()
    scheme = load_board_catalogue().schemes[SCHEME_KEY]
    return SeniorCatalogueOut(
        version=cat.version,
        verified=cat.verified,
        read_on=cat.read_on,
        source=list(cat.source),
        source_note=cat.source_note,
        applies=applies(session),
        scheme_key=scheme.key,
        precheck_profiles=dict(cat.precheck_profiles),
        medium=list(cat.medium),
        rules=SeniorRulesOut(
            min_subjects=cat.rules.min_subjects,
            max_subjects=cat.rules.max_subjects,
            max_subjects_to_confirm=cat.rules.max_subjects_to_confirm,
            subject_one=list(cat.rules.subject_one),
            main_subjects=cat.rules.main_subjects,
            same_subjects_in_xii=cat.rules.same_subjects_in_xii,
        ),
        groups=[SeniorGroupOut(key=g.key, label_en=g.label_en) for g in cat.groups],
        subjects=[
            SeniorSubjectOut(
                code=s.code,
                name=s.name,
                group=g.key,
                theory=s.theory,
                practical=s.practical,
                ia=s.ia,
            )
            for g in cat.groups
            for s in g.subjects
        ],
        exclusive=[
            SeniorExclusiveOut(
                key=e.key,
                label_en=e.label_en,
                codes=list(e.codes),
                source=e.source,
                to_confirm=e.to_confirm,
            )
            for e in cat.exclusive
        ],
        internal_areas=list(cat.internal_areas),
        templates=[
            SeniorTemplateOut(
                key=t.key, name=t.name, required=list(t.required), choices=list(t.choices)
            )
            for t in cat.templates
        ],
    )


# --- streams ------------------------------------------------------------------------------------


def _stream_out(
    stream: SeniorStream,
    subjects: Sequence[SeniorStreamSubject],
    cat: SeniorCatalogue,
    counts: Mapping[uuid.UUID, int],
) -> StreamOut:
    names = cat.subjects
    return StreamOut(
        id=stream.id,
        name=stream.name,
        template_key=stream.template_key,
        sort_order=stream.sort_order,
        retired=stream.retired_at is not None,
        subjects=[
            StreamSubjectOut(
                code=s.code,
                name=names[s.code].name if s.code in names else s.code,
                required=s.required,
            )
            for s in subjects
        ],
        students=counts.get(stream.id, 0),
        version=stream.version,
    )


def _streams_out(session: Session, *, include_retired: bool = True) -> list[StreamOut]:
    rows = srepo.streams(session, include_retired=include_retired)
    subjects = srepo.stream_subjects(session, [r.id for r in rows])
    counts = srepo.stream_counts(session)
    cat = load_senior_catalogue()
    return [_stream_out(r, subjects.get(r.id, []), cat, counts) for r in rows]


def list_streams(session: Session) -> StreamListOut:
    """``GET /senior-secondary/streams`` (``student.read_basic``)."""
    return StreamListOut(applies=applies(session), streams=_streams_out(session))


def _checked_subjects(subjects: Sequence[StreamSubjectIn]) -> list[tuple[str, bool]]:
    known = load_senior_catalogue().subjects
    errors: list[dict[str, str]] = []
    seen: set[str] = set()
    out: list[tuple[str, bool]] = []
    for index, item in enumerate(subjects):
        if item.code not in known:
            errors.append(error(f"subjects.{index}.code", "unknown_code"))
        elif item.code in seen:
            errors.append(error(f"subjects.{index}.code", "repeated"))
        seen.add(item.code)
        out.append((item.code, item.required))
    if errors:
        raise ValidationFailed(errors)
    return out


def _name(session: Session, raw: str, *, other_than: uuid.UUID | None = None) -> str:
    name = " ".join(raw.split())
    if len(name) < 2:
        raise ValidationFailed([error("name", "too_short")])
    if srepo.name_taken(session, name, other_than=other_than):
        raise Conflict("A stream with this name exists", code="name_taken")
    return name


def _one_stream(session: Session, stream_id: uuid.UUID) -> StreamOut:
    return next(s for s in _streams_out(session) if s.id == stream_id)


def create_stream(session: Session, ctx: UserContext, data: StreamCreateIn) -> StreamOut:
    """``POST /senior-secondary/streams`` (``tenant.structure.manage``, school scope)."""
    _require_applies(session)
    templates = {t.key for t in load_senior_catalogue().templates}
    if data.template_key is not None and data.template_key not in templates:
        raise ValidationFailed([error("template_key", "unknown_template")])
    subjects = _checked_subjects(data.subjects)
    name = _name(session, data.name)
    row = srepo.insert_stream(
        session,
        tenant_id=ctx.tenant_id,
        name=name,
        template_key=data.template_key,
        sort_order=data.sort_order,
        actor=ctx.user_id,
    )
    srepo.replace_subjects(session, tenant_id=ctx.tenant_id, stream_id=row.id, subjects=subjects)
    svc._audit(
        session,
        action=STREAM_CREATED,
        resource_type="senior_stream",
        resource_id=row.id,
        summary={
            "template_key": data.template_key,
            "subjects": len(subjects),
            "required": sum(1 for _, r in subjects if r),
        },
    )
    return _one_stream(session, row.id)


def update_stream(
    session: Session,
    ctx: UserContext,
    stream_id: uuid.UUID,
    data: StreamUpdateIn,
    *,
    expected_version: int,
) -> StreamOut:
    """``PUT /senior-secondary/streams/{id}`` (``tenant.structure.manage``, school scope): the
    name, order and subject list as sent, or retired (students keep their stream; a retired
    stream is not offered for new choices). ``412 stale`` on another version."""
    _require_applies(session)
    row = srepo.stream(session, stream_id)
    if row is None:
        raise NotFound("Stream not found")
    if row.version != expected_version:
        raise PreconditionFailed("The stream was changed by someone else", code="stale")
    subjects = _checked_subjects(data.subjects)
    retiring = data.retired and row.retired_at is None
    reviving = not data.retired and row.retired_at is not None
    name = _name(session, data.name, other_than=row.id) if not data.retired else data.name.strip()
    before = [(s.code, s.required) for s in srepo.stream_subjects(session, [row.id])[row.id]]
    changed: list[str] = []
    if name != row.name:
        row.name = name
        changed.append("name")
    if data.sort_order != row.sort_order:
        row.sort_order = data.sort_order
        changed.append("sort_order")
    if subjects != before:
        srepo.replace_subjects(
            session, tenant_id=ctx.tenant_id, stream_id=row.id, subjects=subjects
        )
        changed.append("subjects")
    if retiring:
        row.retired_at = dt.datetime.now(dt.UTC)
        row.retired_by = ctx.user_id
        changed.append("retired")
    elif reviving:
        row.retired_at = None
        row.retired_by = None
        changed.append("revived")
    if changed:
        row.updated_by = ctx.user_id
        row.version += 1
        session.flush()
        svc._audit(
            session,
            action=STREAM_UPDATED,
            resource_type="senior_stream",
            resource_id=row.id,
            summary={"changed": changed, "subjects": len(subjects), "version": row.version},
        )
    return _one_stream(session, row.id)


# --- subject choice grid ------------------------------------------------------------------------


def _offered(stream: StreamOut | None) -> dict[str, bool] | None:
    if stream is None:
        return None
    return {s.code: s.required for s in stream.subjects}


def _stream_issue_out(
    offered: Mapping[str, bool] | None, codes: Sequence[str]
) -> list[StreamIssueOut]:
    return [StreamIssueOut(reason=i.reason, code=i.code) for i in stream_issues(offered, codes)]


def _grid(
    session: Session,
    ctx: UserContext,
    section_id: uuid.UUID,
    *,
    structure: svc._Structure,
    class_code: str | None,
) -> SeniorGridOut:
    scheme = _senior_scheme(session, class_code)
    streams = _streams_out(session)
    by_id = {s.id: s for s in streams}
    rows: list[SeniorRowOut] = []
    if scheme is not None:
        ids = svc.list_students_in_scope(session, ctx, section_ids=[section_id])
        people = svc.summaries(session, ctx, ids)
        canonical = svc.canonical_values(session, ids, KEYS)
        chosen = srepo.student_streams(session, ids)
        rolls = {
            sid: next((e.roll_no for e in enrols if e.section_id == section_id), None)
            for sid, enrols in svc.active_enrolments(session, ids).items()
        }
        for sid in ids:
            person = people.get(sid)
            if person is None or person.status not in repo.LIVE_STATUSES:
                continue
            values = {k: v.value for k, v in canonical.get(sid, {}).items()}
            codes = ordered_codes(values)
            link = chosen.get(sid)
            stream = by_id.get(link.stream_id) if link is not None else None
            issues = issues_for(scheme, values)
            extra = _stream_issue_out(_offered(stream), codes)
            rows.append(
                SeniorRowOut(
                    student_id=sid,
                    admission_no=person.admission_no,
                    display_name=person.display_name,
                    roll_no=rolls.get(sid),
                    stream_id=stream.id if stream is not None else None,
                    subjects=codes,
                    exam_medium=values.get(MEDIUM_KEY),
                    photo_signature_ready=(values.get(PHOTO_KEY) or "").lower() == PHOTO_READY,
                    issues=issues,
                    stream_issues=extra,
                    ready=not issues and not extra,
                )
            )
    rows.sort(key=lambda r: (_roll_key(r.roll_no), r.display_name or "", str(r.student_id)))
    return SeniorGridOut(
        section_id=section_id,
        class_section=structure.label(section_id),
        class_code=class_code,
        applies=scheme is not None,
        scheme=scheme_out(scheme) if scheme is not None else None,
        streams=[s for s in streams if not s.retired],
        rows=rows,
        ready_count=sum(1 for r in rows if r.ready),
    )


def section_grid(session: Session, ctx: UserContext, section_id: uuid.UUID) -> SeniorGridOut:
    """``GET /sections/{id}/senior-subjects`` (``student.read_basic``; 404 outside scope).
    ``applies`` is false (no rows) for a section whose class is not a CBSE Class XI or XII."""
    structure, class_code = _section(session, ctx, section_id, svc.READ)
    return _grid(session, ctx, section_id, structure=structure, class_code=class_code)


def save_section(
    session: Session, ctx: UserContext, section_id: uuid.UUID, data: SeniorSaveIn
) -> SeniorSaveOut:
    """``PUT /sections/{id}/senior-subjects`` (``student.update_nonidentity`` with its scope on
    every student). Refused before anything is written: a section that is not CBSE XI/XII
    (``422 not_for_this_class``), a student outside the section or listed twice
    (``not_in_section``), a code outside the CBSE list (``not_in_scheme``), a stream that is not
    an active stream of the school (``unknown_stream``)."""
    structure, class_code = _section(session, ctx, section_id, svc.UPDATE)
    scheme = _senior_scheme(session, class_code)
    if scheme is None:
        raise ValidationFailed([error("section_id", "not_for_this_class")])
    active = {s.id for s in srepo.streams(session, include_retired=False)}
    in_section = set(svc.list_students_in_scope(session, ctx, section_ids=[section_id]))
    seen: set[uuid.UUID] = set()
    planned: list[tuple[uuid.UUID, list[tuple[str, str]]]] = []
    stream_plan: list[tuple[uuid.UUID, uuid.UUID]] = []
    errors: list[dict[str, str]] = []
    for index, entry in enumerate(data.rows):
        if entry.student_id not in in_section or entry.student_id in seen:
            errors.append(error(f"rows.{index}.student_id", "not_in_section"))
            continue
        seen.add(entry.student_id)
        if entry.stream_id is not None:
            if entry.stream_id not in active:
                errors.append(error(f"rows.{index}.stream_id", "unknown_stream"))
            else:
                stream_plan.append((entry.student_id, entry.stream_id))
        stored = stored_values(entry.subjects or [])
        rest = stored.get(REST_KEY)
        first = stored.get(FIRST_KEY)
        candidate = BoardCandidateEntryIn(
            student_id=entry.student_id,
            exam_medium=entry.exam_medium,
            first_language=first if isinstance(first, str) else None,
            board_subjects=rest if isinstance(rest, list) else None,
            photo_signature_ready=entry.photo_signature_ready,
        )
        try:
            values = entry_values(scheme, candidate, index)
        except ValidationFailed as exc:
            errors.extend(
                {
                    **e,
                    "field": e["field"]
                    .replace(f".{FIRST_KEY}", ".subjects")
                    .replace(f".{REST_KEY}", ".subjects"),
                }
                for e in exc.errors
            )
            continue
        planned.append((entry.student_id, values))
    if errors:
        raise ValidationFailed(errors)
    recorded, unchanged = record_planned(session, ctx, planned, data.source)
    for entry in data.rows:
        if entry.subjects is None:
            continue
        stored = stored_values(entry.subjects)
        emptied = [k for k in (FIRST_KEY, REST_KEY) if k not in stored]
        if emptied:
            recorded += svc.withdraw_values(session, ctx, entry.student_id, emptied)
    current = srepo.student_streams(session, [sid for sid, _ in stream_plan])
    streams_recorded = sum(
        1
        for student_id, stream_id in stream_plan
        if srepo.set_student_stream(
            session,
            tenant_id=ctx.tenant_id,
            student_id=student_id,
            stream_id=stream_id,
            actor=ctx.user_id,
            current=current.get(student_id),
        )
    )
    svc._audit(
        session,
        action=SUBJECTS_SAVED,
        resource_type="section",
        resource_id=section_id,
        summary={
            "scheme": scheme.key,
            "scheme_version": scheme.version,
            "source": data.source,
            "students": len(seen),
            "recorded": recorded,
            "unchanged": unchanged,
            "streams_recorded": streams_recorded,
        },
    )
    grid = _grid(session, ctx, section_id, structure=structure, class_code=class_code)
    return SeniorSaveOut(
        recorded=recorded, unchanged=unchanged, streams_recorded=streams_recorded, grid=grid
    )


# --- pre-check sheets ---------------------------------------------------------------------------


def precheck(session: Session, ctx: UserContext, class_code: SeniorClass) -> PrecheckOut:
    """``GET /senior-secondary/precheck?class_code=XI|XII`` (``student.read_basic`` with its
    scope): every current student of the class the caller reaches, with the ordered subjects
    (main or additional, the CBSE mark split), the board issues and the stream issues."""
    cat = load_senior_catalogue()
    scheme = _senior_scheme(session, class_code)
    board = load_board_catalogue().schemes[SCHEME_KEY]
    rows: list[PrecheckRowOut] = []
    if scheme is not None:
        structure = svc._structure(session)
        class_ids = [c.id for c in structure.classes.values() if c.code == class_code]
        ids = svc.list_students_in_scope(session, ctx, class_ids=class_ids) if class_ids else []
        people = svc.summaries(session, ctx, ids)
        canonical = svc.canonical_values(session, ids, KEYS)
        chosen = srepo.student_streams(session, ids)
        by_id = {s.id: s for s in _streams_out(session)}
        names = cat.subjects
        for sid in ids:
            person = people.get(sid)
            if person is None or person.status not in repo.LIVE_STATUSES:
                continue
            values = {k: v.value for k, v in canonical.get(sid, {}).items()}
            codes = ordered_codes(values)
            link = chosen.get(sid)
            stream = by_id.get(link.stream_id) if link is not None else None
            issues = issues_for(scheme, values)
            extra = _stream_issue_out(_offered(stream), codes)
            subjects = []
            for position, code in enumerate(codes, start=1):
                known = names.get(code)
                subjects.append(
                    PrecheckSubjectOut(
                        position=position,
                        code=code,
                        name=known.name if known else None,
                        main=position <= cat.rules.main_subjects,
                        theory=known.theory if known else None,
                        practical=known.practical if known else None,
                        ia=known.ia if known else None,
                    )
                )
            rows.append(
                PrecheckRowOut(
                    student_id=sid,
                    admission_no=person.admission_no,
                    display_name=person.display_name,
                    class_section=person.class_section,
                    stream=stream.name if stream is not None else None,
                    subjects=subjects,
                    issues=issues,
                    stream_issues=extra,
                    ready=not issues and not extra,
                )
            )
    rows.sort(key=lambda r: (r.class_section or "", r.display_name or "", str(r.student_id)))
    return PrecheckOut(
        class_code=class_code,
        profile_key=cat.precheck_profiles[class_code],
        scheme_key=board.key,
        scheme_version=board.version,
        verified=board.verified,
        applies=scheme is not None,
        rows=rows,
        ready_count=sum(1 for r in rows if r.ready),
        no_stream_count=sum(
            1 for r in rows if any(i.reason == "no_stream" for i in r.stream_issues)
        ),
    )


# --- export (FR-ADM-001) ------------------------------------------------------------------------


def export_tables(session: Session) -> list[RecordTable]:
    """The streams, their subjects and the students' streams for the school's full export."""
    return srepo.export_tables(session)


def stream_names_of(session: Session, student_id: uuid.UUID) -> str | None:
    """The student's stream name (subject access report, ADR-0048), or None."""
    link = srepo.student_streams(session, [student_id]).get(student_id)
    if link is None:
        return None
    row = srepo.stream(session, link.stream_id)
    return row.name if row is not None else None
