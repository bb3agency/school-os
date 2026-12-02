"""Subject catalogue, subject-teacher allocations and the free-text subject mapping (FT-02;
lead decision D88; ADR-0060; FR-MRK-026..FR-MRK-040).

**Catalogue (FR-MRK-026..029).** Per class and academic year: code, name, default maximum
marks, an optional (elective) flag and a language group. The school starts from the versioned
board defaults (``subjects.yaml``, ``verified: false``) or adds its own, within
``tenant.structure.manage``. A subject is never deleted: it is retired (hidden from new marks).
Its code and name change only while no marks point at it (409 ``subject_in_use``). Names and
codes of one class are distinct whatever their case, spaces or punctuation, so a typed or
imported subject names at most one catalogue subject.

**Allocations (FR-MRK-030..031; ADR-0060).** Teacher membership x section x subject, managed per
section with ``subject.allocate`` (principal, exam coordinator). Not a timetable. A new pair
needs an active member whose roles grant ``marks.subject.record``.

**Reach (FR-MRK-032..034; invariant 3).** :func:`marks_reach` decides how far a caller reaches a
section's marks: the whole section with ``marks.read`` / ``marks.record`` in scope (class
teacher, exam coordinator, principal: unchanged), else the allocated subjects with
``marks.subject.read`` / ``marks.subject.record``; anything else is 404 (the section is not
revealed). The subject permissions never use the membership's class/section scopes.

**Mapping (FR-MRK-036..037).** Papers typed before the catalogue keep their free text and no
catalogue link. ``exam.manage`` maps one free-text subject of a class to a catalogue subject
after a preview (papers, exams, locked exams, conflicts) and a confirmation carrying the
previewed count; never automatic, refused while a student has both papers in one exam, audited
``marks.subjects_mapped``. Marks values are untouched, also in locked exams.

Logs and audit summaries carry ids and counts only (invariant 5).
"""

from __future__ import annotations

import datetime as dt
import difflib
import uuid
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from functools import cached_property, lru_cache
from importlib import resources
from typing import Any, Final

import yaml
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.academics import repository as repo
from app.academics import scheme_service as scheme_svc
from app.academics import subject_repository as srepo
from app.academics.models import Subject
from app.academics.schemas import RecordSectionOut
from app.academics.sheets import normalise_header
from app.academics.subject_schemas import (
    AllocationOut,
    Board,
    ClassSubjectsOut,
    FreeTextSubjectOut,
    LanguageGroup,
    MyAllocationOut,
    MyAllocationsOut,
    SectionAllocationsOut,
    SectionAllocationsWrite,
    SubjectBriefOut,
    SubjectCatalogueOut,
    SubjectCreate,
    SubjectDefaultsIn,
    SubjectDefaultsOut,
    SubjectMappingConfirm,
    SubjectMappingIn,
    SubjectMappingOut,
    SubjectMappingPreviewOut,
    SubjectMappingResultOut,
    SubjectOut,
    SubjectUpdate,
    TeacherOut,
    TeachersOut,
)
from app.audit import service as audit
from app.authz.context import UserContext
from app.authz.scope import section_visible
from app.core.errors import Conflict, NotFound, PreconditionFailed, ValidationFailed
from app.core.ids import new_id
from app.core.logging import get_context, get_logger
from app.core.redaction import contains_full_aadhaar
from app.identity import service as identity
from app.tenancy import service as tenancy
from app.tenancy.schemas import ClassOut, SectionOut

log = get_logger(__name__)

SUBJECT_READ: Final = "student.read_basic"
SUBJECT_MANAGE: Final = "tenant.structure.manage"
SUBJECT_ALLOCATE: Final = "subject.allocate"
SUBJECT_MAP: Final = "exam.manage"
MARKS_SUBJECT_RECORD: Final = "marks.subject.record"
MARKS_SUBJECT_READ: Final = "marks.subject.read"

UNKNOWN_SUBJECT_CODE: Final = "unknown_subject"
NOT_ALLOCATED_CODE: Final = "subject_not_allocated"
MAX_SUBJECTS_PER_CLASS: Final = 40
MAPPING_ITEMS: Final = 500
_MAPPING_ROWS: Final = 50_000
_CLOSE_CUTOFF: Final = 0.6
_LANGUAGE_GROUPS: Final[dict[str, LanguageGroup]] = {
    "first_language": "first_language",
    "second_language": "second_language",
    "third_language": "third_language",
}
_DETAIL: Final = "Some entries cannot be saved. Fix them and try again."


# --- versioned defaults ---------------------------------------------------------------------------


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class DefaultSubject(_Model):
    code: str = Field(pattern=r"^[A-Z0-9][A-Z0-9-]{0,11}$")
    name: str = Field(min_length=1, max_length=60)
    max_marks: Decimal = Field(gt=0, le=1000)
    optional: bool = False
    language_group: LanguageGroup | None = None
    # FT-10 (FR-EXP-033): board subject codes (unverified, D3); empty for most stages.
    board_codes: tuple[str, ...] = Field(default=(), max_length=4)


class Stage(_Model):
    classes: tuple[str, ...] = Field(min_length=1)
    subjects: tuple[DefaultSubject, ...] = Field(min_length=1, max_length=MAX_SUBJECTS_PER_CLASS)


class BoardDefaults(_Model):
    stages: tuple[Stage, ...] = Field(min_length=1)


class SubjectDefaults(_Model):
    version: int = Field(ge=1)
    verified: bool
    source: str = Field(min_length=10)
    boards: dict[str, BoardDefaults]

    def for_class(self, board: str, class_code: str) -> tuple[DefaultSubject, ...]:
        defaults = self.boards.get(board)
        if defaults is None:
            return ()
        for stage in defaults.stages:
            if class_code in stage.classes:
                return stage.subjects
        return ()


@lru_cache(maxsize=1)
def load_defaults() -> SubjectDefaults:
    raw = yaml.safe_load(
        resources.files("app.academics").joinpath("subjects.yaml").read_text("utf-8")
    )
    return SubjectDefaults.model_validate(raw)


# --- matching -------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SubjectRef:
    id: uuid.UUID
    code: str
    name: str
    max_marks: Decimal
    optional: bool


@dataclass(frozen=True)
class Catalogue:
    """The active subjects of one class and year, in order, and how text maps to them."""

    subjects: tuple[SubjectRef, ...]

    @cached_property
    def _keys(self) -> dict[str, SubjectRef]:
        keys: dict[str, SubjectRef] = {}
        for s in self.subjects:
            keys.setdefault(normalise_header(s.name), s)
            keys.setdefault(normalise_header(s.code), s)
        return keys

    @cached_property
    def by_id(self) -> dict[uuid.UUID, SubjectRef]:
        return {s.id: s for s in self.subjects}

    def __bool__(self) -> bool:
        return bool(self.subjects)

    def match(self, text: str) -> SubjectRef | None:
        """The subject named by ``text`` (its name or code, any case, spaces and punctuation
        ignored), or None."""
        key = normalise_header(text)
        return self._keys.get(key) if key else None

    def closest(self, text: str) -> SubjectRef | None:
        """The catalogue subject closest to ``text`` (a hint only; never applied silently)."""
        key = normalise_header(text)
        if not key:
            return None
        found = difflib.get_close_matches(key, list(self._keys), n=1, cutoff=_CLOSE_CUTOFF)
        return self._keys[found[0]] if found else None


def _ref(row: Subject) -> SubjectRef:
    return SubjectRef(row.id, row.code, row.name, row.max_marks, row.optional)


def class_catalogue(
    session: Session, class_id: uuid.UUID, academic_year_id: uuid.UUID
) -> Catalogue:
    rows = srepo.list_subjects(session, academic_year_id, [class_id])
    return Catalogue(tuple(_ref(r) for r in rows if r.retired_at is None))


def class_catalogues(
    session: Session, class_ids: Collection[uuid.UUID], academic_year_id: uuid.UUID
) -> dict[uuid.UUID, Catalogue]:
    """:func:`class_catalogue` of several classes, in one query."""
    found: dict[uuid.UUID, list[SubjectRef]] = {c: [] for c in class_ids}
    for r in srepo.list_subjects(session, academic_year_id, list(found)):
        if r.retired_at is None:
            found[r.class_id].append(_ref(r))
    return {c: Catalogue(tuple(refs)) for c, refs in found.items()}


# --- reach (ADR-0060) ----------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class MarksReach:
    """How far the caller reaches one section's marks: every subject, or the allocated ones."""

    full: bool
    subject_ids: frozenset[uuid.UUID] = frozenset()

    def allows(self, subject_id: uuid.UUID | None) -> bool:
        return self.full or (subject_id is not None and subject_id in self.subject_ids)


def marks_reach(
    session: Session,
    ctx: UserContext,
    section: SectionOut,
    *,
    full_permission: str,
    subject_permission: str,
) -> MarksReach:
    """Every subject when ``full_permission`` reaches the section (scope check unchanged), else
    the subjects allocated to the caller in it when they hold ``subject_permission``; 404
    otherwise (the section is not revealed). Membership scopes never widen the subject
    permission."""
    if section_visible(ctx, full_permission, section):
        return MarksReach(full=True)
    if ctx.has(subject_permission):
        ids = srepo.allocated_subject_ids(session, ctx.membership_id, section.id)
        if ids:
            return MarksReach(full=False, subject_ids=frozenset(ids))
    raise NotFound("Section not found")


# --- helpers --------------------------------------------------------------------------------------


def _request_id() -> str | None:
    value = get_context().get("request_id")
    return value if isinstance(value, str) else None


def _audit(
    session: Session,
    action: str,
    resource_type: str,
    resource_id: uuid.UUID,
    summary: Mapping[str, Any],
) -> None:
    audit.record(
        session,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        summary=summary,
        actor_type="user",
        request_id=_request_id(),
    )


def _error(field: str, code: str) -> dict[str, str]:
    return {"field": field, "code": code, "message_key": f"errors.{code}"}


def _refuse(errors: list[dict[str, str]]) -> None:
    if errors:
        raise ValidationFailed(errors[:50], detail=_DETAIL)


def _year(session: Session, year_id: uuid.UUID) -> Any:
    try:
        return tenancy.get_academic_year(session, year_id)
    except NotFound:
        raise NotFound("Academic year not found") from None


def _class_or_422(session: Session, class_id: uuid.UUID) -> ClassOut:
    try:
        return tenancy.get_class(session, class_id)
    except NotFound:
        _refuse([_error("class_id", "unknown_class")])
        raise  # pragma: no cover - _refuse raised


def _section(session: Session, section_id: uuid.UUID) -> SectionOut:
    try:
        return tenancy.get_section(session, section_id)
    except NotFound:
        raise NotFound("Section not found") from None


def section_out(session: Session, section: SectionOut) -> RecordSectionOut:
    klass = tenancy.get_class(session, section.class_id)
    return RecordSectionOut(
        id=section.id,
        class_id=section.class_id,
        academic_year_id=section.academic_year_id,
        label=f"{klass.code}-{section.name}",
    )


def _subject_out(row: Subject, in_use: Collection[uuid.UUID]) -> SubjectOut:
    group = row.language_group
    return SubjectOut(
        id=row.id,
        academic_year_id=row.academic_year_id,
        class_id=row.class_id,
        code=row.code,
        name=row.name,
        max_marks=row.max_marks,
        optional=row.optional,
        language_group=_LANGUAGE_GROUPS.get(group or ""),
        board_codes=list(row.board_codes or ()),
        position=row.position,
        source="default" if row.source == "default" else "school",
        retired=row.retired_at is not None,
        in_use=row.id in in_use,
        version=row.version,
    )


def _board_for(code: str, boards: list[str], class_boards: Mapping[str, str]) -> Board | None:
    board = class_boards.get(code)
    if board is None and len(boards) == 1:
        board = boards[0]
    return board if board in ("BSEAP", "CBSE", "CISCE") else None  # type: ignore[return-value]


def _keys_of(rows: Iterable[Subject], *, skip: uuid.UUID | None = None) -> dict[str, str]:
    """Normalised name and code of each subject -> which one it is (``name``/``code``)."""
    keys: dict[str, str] = {}
    for r in rows:
        if r.id == skip:
            continue
        keys.setdefault(normalise_header(r.code), "code")
        keys.setdefault(normalise_header(r.name), "name")
    return keys


def _board_codes_taken(
    rows: Iterable[Subject], codes: Collection[str], *, skip: uuid.UUID | None = None
) -> bool:
    """FT-10 (FR-EXP-033): does another active subject of the class already stand for one of
    ``codes``? A board code names at most one catalogue subject per class."""
    wanted = set(codes)
    return any(
        r.id != skip and r.retired_at is None and wanted & set(r.board_codes or ()) for r in rows
    )


def _check_names(
    errors: list[dict[str, str]], keys: Mapping[str, str], code: str | None, name: str | None
) -> None:
    if code is not None and normalise_header(code) in keys:
        errors.append(_error("code", "subject_code_taken"))
    if name is not None:
        if not normalise_header(name):
            errors.append(_error("name", "subject_name_invalid"))
        elif normalise_header(name) in keys:
            errors.append(_error("name", "subject_name_taken"))
        if contains_full_aadhaar(name):
            errors.append(_error("name", "aadhaar_full_number_rejected"))


# --- catalogue ------------------------------------------------------------------------------------


def catalogue(
    session: Session, ctx: UserContext, year_id: uuid.UUID, class_id: uuid.UUID | None = None
) -> SubjectCatalogueOut:
    """The year's subject catalogue per class (``student.read_basic``; FR-MRK-026): every class
    in use (or the one asked for) with its subjects, retired ones included and flagged. 404 for
    another school's year."""
    year = _year(session, year_id)
    boards, class_boards = tenancy.school_boards(session)
    rows = srepo.list_subjects(session, year.id, None if class_id is None else [class_id])
    in_use = srepo.subjects_in_use(session, [r.id for r in rows])
    by_class: dict[uuid.UUID, list[Subject]] = {}
    for r in rows:
        by_class.setdefault(r.class_id, []).append(r)
    classes = [
        c
        for c in tenancy.list_classes(session)
        if (class_id is None or c.id == class_id) and (c.archived_at is None or c.id in by_class)
    ]
    return SubjectCatalogueOut(
        academic_year_id=year.id,
        defaults_verified=load_defaults().verified,
        classes=[
            ClassSubjectsOut(
                class_id=c.id,
                label=c.display_en,
                board=_board_for(c.code, boards, class_boards),
                subjects=[_subject_out(r, in_use) for r in by_class.get(c.id, [])],
            )
            for c in sorted(classes, key=lambda c: (c.sort_order, c.code))
        ],
    )


def add_subject(
    session: Session, ctx: UserContext, year_id: uuid.UUID, data: SubjectCreate
) -> SubjectOut:
    """Add a subject to a class's catalogue (``tenant.structure.manage``; FR-MRK-028). 422
    ``unknown_class``, ``subject_code_taken``, ``subject_name_taken``, ``too_many_subjects``.
    Audit ``subject.created``."""
    year = _year(session, year_id)
    _class_or_422(session, data.class_id)
    existing = srepo.list_subjects(session, year.id, [data.class_id])
    errors: list[dict[str, str]] = []
    _check_names(errors, _keys_of(existing), data.code, data.name)
    board_codes = list(dict.fromkeys(data.board_codes))
    if _board_codes_taken(existing, board_codes):
        errors.append(_error("board_codes", "board_code_taken"))
    if len(existing) >= MAX_SUBJECTS_PER_CLASS:
        errors.append(_error("class_id", "too_many_subjects"))
    _refuse(errors)
    position = data.position
    if position is None:
        position = min(999, max((r.position for r in existing), default=0) + 10)
    inserted = srepo.insert_subjects(
        session,
        [
            {
                "id": new_id(),
                "academic_year_id": year.id,
                "class_id": data.class_id,
                "code": data.code,
                "name": data.name,
                "max_marks": data.max_marks,
                "optional": data.optional,
                "language_group": data.language_group,
                "board_codes": board_codes,
                "position": position,
                "source": "school",
                "created_by": ctx.user_id,
                "updated_by": ctx.user_id,
            }
        ],
    )
    if not inserted:  # a concurrent request added the same code or name first
        _refuse([_error("code", "subject_code_taken")])
    row = inserted[0]
    _audit(
        session,
        "subject.created",
        "subject",
        row.id,
        {"academic_year_id": year.id, "class_id": row.class_id, "source": "school"},
    )
    return _subject_out(row, ())


def _setting_changes(row: Subject, data: SubjectUpdate) -> dict[str, Any]:
    """The changed columns other than code and name (any time, also while in use)."""
    changes: dict[str, Any] = {}
    if data.max_marks is not None and data.max_marks != row.max_marks:
        changes["max_marks"] = data.max_marks
    if data.optional is not None and data.optional != row.optional:
        changes["optional"] = data.optional
    if data.language_group is not None and (data.language_group or None) != row.language_group:
        changes["language_group"] = data.language_group or None
    if data.position is not None and data.position != row.position:
        changes["position"] = data.position
    if data.retired is not None and data.retired != (row.retired_at is not None):
        changes["retired_at"] = dt.datetime.now(dt.UTC) if data.retired else None
    if data.board_codes is not None:
        codes = list(dict.fromkeys(data.board_codes))
        if codes != list(row.board_codes or ()):
            changes["board_codes"] = codes
    return changes


def update_subject(
    session: Session,
    ctx: UserContext,
    subject_id: uuid.UUID,
    data: SubjectUpdate,
    *,
    expected_version: int | None,
) -> SubjectOut:
    """Change a subject (``tenant.structure.manage``; FR-MRK-029). Its code and name change only
    while no marks point at it (409 ``subject_in_use``); ``retired`` hides it from new marks
    and allocations, existing marks stay. 412 ``subject_changed`` for a stale ``If-Match``. Audit
    ``subject.updated`` with the fields changed."""
    row = srepo.get_subject(session, subject_id, for_update=True)
    if row is None:
        raise NotFound("Subject not found")
    if expected_version is not None and expected_version != row.version:
        raise PreconditionFailed(
            "Someone else changed this subject. Reload it, then try again.", code="subject_changed"
        )
    changes: dict[str, Any] = {}
    if data.code is not None and data.code != row.code:
        changes["code"] = data.code
    if data.name is not None and data.name != row.name:
        changes["name"] = data.name
    renamed = bool(changes)
    errors: list[dict[str, str]] = []
    if renamed:
        others = srepo.list_subjects(session, row.academic_year_id, [row.class_id])
        _check_names(
            errors, _keys_of(others, skip=row.id), changes.get("code"), changes.get("name")
        )
    _refuse(errors)
    if renamed and srepo.subjects_in_use(session, [row.id]):
        raise Conflict(
            "Marks already use this subject, so its code and name cannot change. Add a new "
            "subject instead and retire this one.",
            code="subject_in_use",
        )
    changes.update(_setting_changes(row, data))
    if changes.get("board_codes") and _board_codes_taken(
        srepo.list_subjects(session, row.academic_year_id, [row.class_id]),
        changes["board_codes"],
        skip=row.id,
    ):
        _refuse([_error("board_codes", "board_code_taken")])
    if not changes:
        return _subject_out(row, srepo.subjects_in_use(session, [row.id]))
    updated = srepo.update_subject(
        session, row.id, row.version, {**changes, "updated_by": ctx.user_id}
    )
    if updated is None:  # pragma: no cover - the row is locked above
        raise PreconditionFailed("Someone else changed this subject.", code="subject_changed")
    _audit(
        session,
        "subject.updated",
        "subject",
        row.id,
        {"fields": sorted(changes), "retired": updated.retired_at is not None},
    )
    return _subject_out(updated, srepo.subjects_in_use(session, [row.id]))


def add_defaults(
    session: Session, ctx: UserContext, year_id: uuid.UUID, data: SubjectDefaultsIn
) -> SubjectDefaultsOut:
    """Add the board's default subjects to classes of the year (``tenant.structure.manage``;
    FR-MRK-027). Never overwrites: a default whose code or name the class already has is left
    out. A class's board is ``board`` when sent, else the class's board in the school settings,
    else the school's only board; classes without one are counted in ``skipped_no_board``.
    Audit ``subject.defaults_added``."""
    year = _year(session, year_id)
    defaults = load_defaults()
    boards, class_boards = tenancy.school_boards(session)
    classes = list(tenancy.list_classes(session, include_archived=False))
    if data.class_ids is not None:
        wanted = set(data.class_ids)
        known = {c.id for c in classes}
        if wanted - known:
            _refuse([_error("class_ids", "unknown_class")])
        classes = [c for c in classes if c.id in wanted]
    existing = srepo.list_subjects(session, year.id, [c.id for c in classes])
    by_class: dict[uuid.UUID, list[Subject]] = {}
    for r in existing:
        by_class.setdefault(r.class_id, []).append(r)
    rows: list[dict[str, Any]] = []
    touched: set[uuid.UUID] = set()
    skipped = 0
    for c in classes:
        board = data.board or _board_for(c.code, boards, class_boards)
        if board is None:
            skipped += 1
            continue
        have = by_class.get(c.id, [])
        keys = _keys_of(have)
        position = max((r.position for r in have), default=0)
        count = len(have)
        for d in defaults.for_class(board, c.code):
            if count >= MAX_SUBJECTS_PER_CLASS:
                break
            if normalise_header(d.code) in keys or normalise_header(d.name) in keys:
                continue
            position = min(999, position + 10)
            keys[normalise_header(d.code)] = "code"
            keys[normalise_header(d.name)] = "name"
            count += 1
            touched.add(c.id)
            rows.append(
                {
                    "id": new_id(),
                    "academic_year_id": year.id,
                    "class_id": c.id,
                    "code": d.code,
                    "name": d.name,
                    "max_marks": d.max_marks,
                    "optional": d.optional,
                    "language_group": d.language_group,
                    "board_codes": [c for c in d.board_codes if not _board_codes_taken(have, [c])],
                    "position": position,
                    "source": "default",
                    "created_by": ctx.user_id,
                    "updated_by": ctx.user_id,
                }
            )
    inserted = srepo.insert_subjects(session, rows)
    classes_added = len({r.class_id for r in inserted})
    if inserted:
        _audit(
            session,
            "subject.defaults_added",
            "academic_year",
            year.id,
            {
                "added": len(inserted),
                "classes": classes_added,
                "defaults_version": defaults.version,
            },
        )
    return SubjectDefaultsOut(
        added=len(inserted),
        classes=classes_added,
        skipped_no_board=skipped,
        verified=defaults.verified,
    )


# --- allocations ----------------------------------------------------------------------------------


def teachers(session: Session, ctx: UserContext) -> TeachersOut:
    """Members who can be allocated a subject: active members whose roles grant
    ``marks.subject.record`` (the teacher role by default; FR-MRK-030), by name."""
    ids = identity.active_holders(session, MARKS_SUBJECT_RECORD)
    names = identity.member_display_names(session, ids)
    return TeachersOut(
        teachers=sorted(
            (TeacherOut(membership_id=m, display_name=names[m]) for m in ids if m in names),
            key=lambda t: (t.display_name.casefold(), str(t.membership_id)),
        )
    )


def section_allocations(
    session: Session, ctx: UserContext, section_id: uuid.UUID
) -> SectionAllocationsOut:
    """The section's catalogue subjects and who teaches each (``subject.allocate``;
    FR-MRK-030). 404 for another school's section."""
    section = _section(session, section_id)
    rows = srepo.list_subjects(session, section.academic_year_id, [section.class_id])
    in_use = srepo.subjects_in_use(session, [r.id for r in rows])
    allocations = srepo.section_allocations(session, section.id)
    names = identity.member_display_names(session, {a.membership_id for a in allocations})
    active = set(identity.active_holders(session, MARKS_SUBJECT_RECORD))
    return SectionAllocationsOut(
        section=section_out(session, section),
        subjects=[_subject_out(r, in_use) for r in rows],
        allocations=[
            AllocationOut(
                subject_id=a.subject_id,
                membership_id=a.membership_id,
                display_name=names.get(a.membership_id) if a.membership_id in active else None,
            )
            for a in allocations
        ],
    )


def set_section_allocations(
    session: Session, ctx: UserContext, section_id: uuid.UUID, data: SectionAllocationsWrite
) -> SectionAllocationsOut:
    """Replace the section's (subject, teacher) list, all or nothing (``subject.allocate``;
    FR-MRK-031). 422 per entry: ``unknown_subject`` (not an active subject of the section's
    class and year), ``not_a_subject_teacher`` (a new pair for someone who is not an active
    member holding ``marks.subject.record``), ``duplicate_entry``. Pairs already stored are kept
    as they are. Audit ``subject.allocations_set`` with counts."""
    section = _section(session, section_id)
    rows = srepo.list_subjects(session, section.academic_year_id, [section.class_id])
    active_subjects = {r.id for r in rows if r.retired_at is None}
    srepo.lock_section_allocations(session, section.id)
    existing = {
        (a.subject_id, a.membership_id): a for a in srepo.section_allocations(session, section.id)
    }
    holders = set(identity.active_holders(session, MARKS_SUBJECT_RECORD))
    errors: list[dict[str, str]] = []
    wanted: set[tuple[uuid.UUID, uuid.UUID]] = set()
    for i, a in enumerate(data.allocations):
        key = (a.subject_id, a.membership_id)
        if key in wanted:
            errors.append(_error(f"allocations.{i}", "duplicate_entry"))
            continue
        wanted.add(key)
        if key in existing:
            continue
        if a.subject_id not in active_subjects:
            errors.append(_error(f"allocations.{i}.subject_id", UNKNOWN_SUBJECT_CODE))
        if a.membership_id not in holders:
            errors.append(_error(f"allocations.{i}.membership_id", "not_a_subject_teacher"))
    _refuse(errors)
    removed = [a.id for k, a in existing.items() if k not in wanted]
    added = [
        {
            "id": new_id(),
            "membership_id": m,
            "section_id": section.id,
            "subject_id": s,
            "created_by": ctx.user_id,
        }
        for (s, m) in sorted(wanted - set(existing), key=lambda k: (str(k[0]), str(k[1])))
    ]
    srepo.delete_allocations(session, removed)
    srepo.insert_allocations(session, added)
    if removed or added:
        _audit(
            session,
            "subject.allocations_set",
            "section",
            section.id,
            {"added": len(added), "removed": len(removed), "total": len(wanted)},
        )
        log.info("academics.allocations_set", resource_id=section.id, count=len(wanted))
    return section_allocations(session, ctx, section.id)


def my_allocations(session: Session, ctx: UserContext) -> MyAllocationsOut:
    """The caller's own (section, subject) pairs in the current year (``marks.subject.read``
    or ``marks.subject.record``; FR-MRK-034): what their marks screen offers."""
    year = tenancy.get_current_academic_year(session)
    if year is None:
        return MyAllocationsOut(academic_year_id=None, allocations=[])
    pairs = srepo.member_allocations(session, ctx.membership_id, year.id)
    sections: dict[uuid.UUID, RecordSectionOut] = {}
    out: list[MyAllocationOut] = []
    for section_id, subject in pairs:
        if section_id not in sections:
            section = tenancy.get_section(session, section_id)
            if section.archived_at is not None:
                continue
            sections[section_id] = section_out(session, section)
        out.append(MyAllocationOut(section=sections[section_id], subject=_subject_out(subject, ())))
    out.sort(key=lambda a: (a.section.label, a.subject.position, a.subject.code))
    return MyAllocationsOut(academic_year_id=year.id, allocations=out)


# --- free-text subject mapping --------------------------------------------------------------------


def _brief(ref: SubjectRef | Subject) -> SubjectBriefOut:
    return SubjectBriefOut(id=ref.id, code=ref.code, name=ref.name)


def mapping_candidates(session: Session, ctx: UserContext, year_id: uuid.UUID) -> SubjectMappingOut:
    """Free-text subjects of the year's marks per class with their papers and exams, and the
    closest catalogue subject as a suggestion (``exam.manage``; FR-MRK-036). Nothing changes."""
    year = _year(session, year_id)
    section_class = {
        s.id: s.class_id for s in tenancy.list_sections(session, academic_year_id=year.id)
    }
    classes = {c.id: c for c in tenancy.list_classes(session)}
    grouped: dict[tuple[uuid.UUID, str], dict[str, Any]] = {}
    for row in srepo.free_text_subjects(session, year.id, limit=_MAPPING_ROWS):
        class_id = section_class.get(row.section_id)
        if class_id is None:
            continue
        item = grouped.setdefault(
            (class_id, row.folded), {"text": row.subject_text, "papers": 0, "exams": set()}
        )
        item["papers"] += row.papers
        item["exams"].update(row.exam_ids)
        item["text"] = min(item["text"], row.subject_text)
    catalogues: dict[uuid.UUID, Catalogue] = {}
    for r in srepo.list_subjects(session, year.id, {k[0] for k in grouped}):
        if r.retired_at is None:
            catalogues.setdefault(r.class_id, Catalogue(()))
            catalogues[r.class_id] = Catalogue((*catalogues[r.class_id].subjects, _ref(r)))
    items: list[FreeTextSubjectOut] = []
    for (class_id, _folded), item in grouped.items():
        cat = catalogues.get(class_id, Catalogue(()))
        hint = cat.match(item["text"]) or cat.closest(item["text"])
        klass = classes.get(class_id)
        items.append(
            FreeTextSubjectOut(
                class_id=class_id,
                class_label=klass.display_en if klass else "",
                subject_text=item["text"],
                papers=item["papers"],
                exams=len(item["exams"]),
                suggestion=_brief(hint) if hint else None,
            )
        )
    order = {c.id: (c.sort_order, c.code) for c in classes.values()}
    items.sort(key=lambda i: (order.get(i.class_id, (0, "")), i.subject_text.casefold()))
    return SubjectMappingOut(
        academic_year_id=year.id, items=items[:MAPPING_ITEMS], truncated=len(items) > MAPPING_ITEMS
    )


@dataclass(frozen=True, slots=True)
class _Target:
    subject: Subject
    section_ids: tuple[uuid.UUID, ...]


def _target(session: Session, year_id: uuid.UUID, data: SubjectMappingIn) -> _Target:
    year = _year(session, year_id)
    _class_or_422(session, data.class_id)
    subject = srepo.get_subject(session, data.subject_id)
    if subject is None or subject.academic_year_id != year.id or subject.class_id != data.class_id:
        _refuse([_error("subject_id", UNKNOWN_SUBJECT_CODE)])
        raise AssertionError  # pragma: no cover - _refuse raised
    sections = tenancy.list_sections(session, academic_year_id=year.id, class_id=data.class_id)
    return _Target(subject=subject, section_ids=tuple(s.id for s in sections))


def _counts(
    session: Session, year_id: uuid.UUID, data: SubjectMappingIn, t: _Target
) -> srepo.MappingCounts:
    return srepo.mapping_counts(
        session,
        year_id,
        t.section_ids,
        subject_text=data.subject_text,
        subject_id=t.subject.id,
        subject_name=t.subject.name,
    )


def preview_mapping(
    session: Session, ctx: UserContext, year_id: uuid.UUID, data: SubjectMappingIn
) -> SubjectMappingPreviewOut:
    """What mapping a free-text subject of a class to a catalogue subject would change
    (``exam.manage``; FR-MRK-036): papers, exams, locked exams and conflicts. Stores nothing.
    422 ``unknown_class``, ``unknown_subject``."""
    t = _target(session, year_id, data)
    counts = _counts(session, year_id, data, t)
    return SubjectMappingPreviewOut(
        subject=_brief(t.subject),
        papers=counts.papers,
        exams=counts.exams,
        locked_exams=counts.locked_exams,
        conflicts=counts.conflicts,
    )


def apply_mapping(
    session: Session, ctx: UserContext, year_id: uuid.UUID, data: SubjectMappingConfirm
) -> SubjectMappingResultOut:
    """Link the free-text papers to the catalogue subject and rename them to its name
    (``exam.manage``; FR-MRK-037), marks values untouched (also in locked exams: no value
    changes). 409 ``nothing_to_map``, ``mapping_conflict`` (a student has both papers in one
    exam: correct those first); 412 ``mapping_changed`` when the papers differ from the
    previewed ``expected_papers``. Serialised with marks writes per exam. Audit
    ``marks.subjects_mapped`` with counts."""
    t = _target(session, year_id, data)
    counts = _counts(session, year_id, data, t)
    for exam_id in counts.exam_ids:
        repo.lock_exam_marks(session, exam_id)
    counts = _counts(session, year_id, data, t)
    if counts.papers == 0:
        raise Conflict("There are no papers with this subject to map.", code="nothing_to_map")
    if counts.papers != data.expected_papers:
        raise PreconditionFailed(
            "The papers changed since the preview. Preview again, then confirm.",
            code="mapping_changed",
        )
    if counts.conflicts:
        raise Conflict(
            f"{counts.conflicts} paper(s) cannot be mapped: the student already has a paper of "
            "this subject in the same exam. Correct those marks first.",
            code="mapping_conflict",
        )
    mapped = srepo.apply_mapping(
        session,
        year_id,
        t.section_ids,
        subject_text=data.subject_text,
        subject_id=t.subject.id,
        subject_name=t.subject.name,
    )
    _audit(
        session,
        "marks.subjects_mapped",
        "subject",
        t.subject.id,
        {
            "academic_year_id": year_id,
            "class_id": t.subject.class_id,
            "papers": mapped,
            "exams": counts.exams,
            "locked_exams": counts.locked_exams,
        },
    )
    # FT-03 (FR-MRK-045): the mapped papers now count in the class's results.
    scheme_svc.after_subject_mapped(session, year_id, t.subject.class_id)
    log.info("academics.subjects_mapped", resource_id=t.subject.id, count=mapped)
    return SubjectMappingResultOut(mapped=mapped, exams=counts.exams)


__all__ = [
    "MARKS_SUBJECT_READ",
    "MARKS_SUBJECT_RECORD",
    "NOT_ALLOCATED_CODE",
    "SUBJECT_ALLOCATE",
    "SUBJECT_MANAGE",
    "SUBJECT_MAP",
    "SUBJECT_READ",
    "UNKNOWN_SUBJECT_CODE",
    "Catalogue",
    "MarksReach",
    "SubjectRef",
    "add_defaults",
    "add_subject",
    "apply_mapping",
    "catalogue",
    "class_catalogue",
    "load_defaults",
    "mapping_candidates",
    "marks_reach",
    "my_allocations",
    "preview_mapping",
    "section_allocations",
    "section_out",
    "set_section_allocations",
    "teachers",
    "update_subject",
]
