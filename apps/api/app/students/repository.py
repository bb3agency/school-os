"""Database access for students. Only ``app.students.service`` calls this module.

Every function runs in the caller's ``tenant_session``: RLS limits each statement to the current
school. Object-level scope (class/section) is decided by the service and passed in as explicit
section-id filters, so no query here returns a student outside the filters it was given.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from sqlalchemy import (
    ColumnElement,
    Row,
    Text,
    and_,
    case,
    cast,
    delete,
    exists,
    false,
    func,
    insert,
    literal,
    or_,
    select,
    text,
    true,
    tuple_,
    update,
)
from sqlalchemy.dialects.postgresql import REGCONFIG
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, aliased

from app.core.errors import Conflict, DomainError, NotFound, ValidationFailed
from app.core.record_tables import dump_table
from app.core.records import RecordTable
from app.students.models import (
    AttributeDefinition,
    AttributeValue,
    Enrollment,
    Guardian,
    PromotionItem,
    PromotionRun,
    Student,
    StudentGuardian,
    StudentProfile,
)

_CONSTRAINT_FIELDS: dict[str, str] = {
    "enrollments_section_fk": "section_id",
    "enrollments_academic_year_fk": "section_id",
    "enrollments_roll_no_length": "roll_no",
    "enrollments_dates_ordered": "started_on",
    "student_guardians_guardian_fk": "guardian_id",
    "attribute_values_verified_fields": "status",
    "students_admission_no_length": "value",
    "guardians_full_name_length": "full_name",
}
_DUPLICATE_MESSAGES: dict[str, str] = {
    # Exact index from 0008, dropped by 0076_drop_adm_no_exact (D64); kept so a downgraded
    # database still answers the same.
    "students_adm_no": "Another student already has this admission number.",
    # Same number in any case (``adm/1`` vs ``ADM/1``; D53, 0073_admission_no_ci).
    "students_adm_no_ci": "Another student already has this admission number.",
    "one_active_enrollment": "The student is already enrolled for this academic year.",
    "student_guardians_pkey": "This guardian is already linked to the student.",
    "student_guardians_one_primary": "The student already has a primary guardian.",
    "av_current": "Someone else recorded this value at the same time. Reload and try again.",
    "promotion_runs_one_committed": (
        "This year's students were already promoted. Undo that promotion first."
    ),
}
_DUPLICATE_CODES: dict[str, str] = {
    "students_adm_no": "duplicate_admission_no",
    "students_adm_no_ci": "duplicate_admission_no",
    "promotion_runs_one_committed": "promotion_already_committed",
}


def translate_db_error(exc: DBAPIError) -> DomainError | None:
    """Map a PostgreSQL error to a domain error (never echoes values); ``None`` if unexpected."""
    orig = exc.orig
    state = getattr(orig, "sqlstate", None)
    diag = getattr(orig, "diag", None)
    constraint = getattr(diag, "constraint_name", None) or ""
    if state == "23505":
        code = _DUPLICATE_CODES.get(constraint, "duplicate")
        return Conflict(_DUPLICATE_MESSAGES.get(constraint, "This already exists."), code=code)
    if constraint == "attribute_values_immutable":
        return Conflict("Recorded values cannot be changed.", code="value_immutable")
    if state in ("23503", "23514"):
        field = _CONSTRAINT_FIELDS.get(constraint, "body")
        code = "not_found" if state == "23503" else "invalid"
        return ValidationFailed([{"field": field, "code": code, "message_key": f"errors.{code}"}])
    return None


def current_tenant_id(session: Session) -> uuid.UUID:
    value: object = session.execute(text("SELECT core.current_tenant()")).scalar_one()
    if value is None:
        raise RuntimeError("tenant context is not set; use core.db.tenant_session()")
    return uuid.UUID(str(value))


def now(session: Session) -> dt.datetime:
    """Transaction timestamp (consistent within one request)."""
    value: dt.datetime = session.execute(select(func.now())).scalar_one()
    return value


# --- definitions ---------------------------------------------------------------------------


def list_definitions(session: Session) -> list[AttributeDefinition]:
    stmt = select(AttributeDefinition).order_by(
        AttributeDefinition.sort_order, AttributeDefinition.key
    )
    return list(session.scalars(stmt))


# --- students ------------------------------------------------------------------------------


def get_student(session: Session, student_id: uuid.UUID, *, lock: bool = False) -> Student | None:
    stmt = select(Student).where(Student.id == student_id)
    if lock:
        stmt = stmt.with_for_update()
    return session.scalars(stmt, execution_options={"populate_existing": True}).one_or_none()


def insert_student(
    session: Session, *, student_id: uuid.UUID, tenant_id: uuid.UUID, status: str
) -> Student:
    return session.scalars(
        insert(Student)
        .values(id=student_id, tenant_id=tenant_id, status=status)
        .returning(Student),
        execution_options={"populate_existing": True},
    ).one()


def update_student(
    session: Session,
    student_id: uuid.UUID,
    *,
    values: dict[str, Any],
    expected_version: int | None = None,
) -> Student | None:
    """Update + bump version; ``None`` when unknown or ``expected_version`` is stale."""
    stmt = update(Student).where(Student.id == student_id)
    if expected_version is not None:
        stmt = stmt.where(Student.version == expected_version)
    return session.scalars(
        stmt.values(**values, version=Student.version + 1).returning(Student),
        execution_options={"populate_existing": True, "synchronize_session": False},
    ).one_or_none()


def students_in_sections(
    session: Session,
    student_ids: Collection[uuid.UUID],
    *,
    academic_year_id: uuid.UUID,
    section_ids: Collection[uuid.UUID],
) -> set[uuid.UUID]:
    """Which of ``student_ids`` are actively enrolled in one of ``section_ids`` that year."""
    if not student_ids or not section_ids:
        return set()
    rows = session.scalars(
        select(Enrollment.student_id).where(
            Enrollment.student_id.in_(list(student_ids)),
            Enrollment.academic_year_id == academic_year_id,
            Enrollment.status == "active",
            Enrollment.section_id.in_(list(section_ids)),
        )
    )
    return set(rows)


def student_ids_in_sections(
    session: Session, *, academic_year_id: uuid.UUID, section_ids: Collection[uuid.UUID] | None
) -> list[uuid.UUID]:
    """Students actively enrolled this year (``section_ids`` None = every section)."""
    stmt = select(Enrollment.student_id).where(
        Enrollment.academic_year_id == academic_year_id, Enrollment.status == "active"
    )
    if section_ids is not None:
        if not section_ids:
            return []
        stmt = stmt.where(Enrollment.section_id.in_(list(section_ids)))
    return list(session.scalars(stmt.order_by(Enrollment.student_id)))


def student_ids_finishing_year(
    session: Session, *, academic_year_id: uuid.UUID, section_ids: Collection[uuid.UUID] | None
) -> list[uuid.UUID]:
    """Students who end the year in these sections: enrolment ``active`` or ``completed`` (a
    promotion closed it) in that year (``section_ids`` None = every section). FT-08."""
    stmt = select(Enrollment.student_id).where(
        Enrollment.academic_year_id == academic_year_id,
        Enrollment.status.in_(("active", "completed")),
    )
    if section_ids is not None:
        if not section_ids:
            return []
        stmt = stmt.where(Enrollment.section_id.in_(list(section_ids)))
    return list(session.scalars(stmt.distinct().order_by(Enrollment.student_id)))


def class_list_enrollments(
    session: Session, *, academic_year_id: uuid.UUID, section_ids: Collection[uuid.UUID]
) -> list[Enrollment]:
    """The active enrolments of these sections in that year, and the ones a promotion closed
    (FR-YEAR-004); one per student and section, the active one first."""
    if not section_ids:
        return []
    promoted = (
        select(PromotionItem.student_id)
        .where(
            PromotionItem.tenant_id == Enrollment.tenant_id,
            PromotionItem.from_enrollment_id == Enrollment.id,
        )
        .exists()
    )
    stmt = (
        select(Enrollment)
        .where(
            Enrollment.academic_year_id == academic_year_id,
            Enrollment.section_id.in_(list(section_ids)),
            or_(Enrollment.status == "active", and_(Enrollment.status == "completed", promoted)),
        )
        .order_by(Enrollment.student_id, Enrollment.status, Enrollment.created_at.desc())
    )
    found: dict[tuple[uuid.UUID, uuid.UUID], Enrollment] = {}
    for row in session.scalars(stmt):
        found.setdefault((row.student_id, row.section_id), row)
    return list(found.values())


def all_student_ids(session: Session) -> list[uuid.UUID]:
    return list(session.scalars(select(Student.id).order_by(Student.id)))


def active_added_since(session: Session, since: dt.datetime) -> dict[uuid.UUID, dt.datetime]:
    """Active students whose record was created at or after ``since`` (id -> created_at)."""
    stmt = (
        select(Student.id, Student.created_at)
        .where(Student.status == "active", Student.created_at >= since)
        .order_by(Student.created_at, Student.id)
    )
    return {row[0]: row[1] for row in session.execute(stmt)}


def admission_numbers(session: Session) -> dict[uuid.UUID, str]:
    """Student id -> admission number (unique per school ignoring case, ``students_adm_no_ci``)."""
    stmt = select(Student.id, Student.admission_no).where(Student.admission_no.is_not(None))
    return {sid: adm for sid, adm in session.execute(stmt) if adm}


def newest_admission_number(session: Session) -> str | None:
    """The admission number of the most recently created student that has one (ADR-0061)."""
    stmt = (
        select(Student.admission_no)
        .where(Student.admission_no.is_not(None))
        .order_by(Student.created_at.desc(), Student.id.desc())
        .limit(1)
    )
    value: str | None = session.execute(stmt).scalar_one_or_none()
    return value


def active_enrollments_of(session: Session, student_ids: Collection[uuid.UUID]) -> list[Enrollment]:
    """Active enrolments of ``student_ids`` in any academic year (one query)."""
    if not student_ids:
        return []
    stmt = select(Enrollment).where(
        Enrollment.student_id.in_(list(student_ids)), Enrollment.status == "active"
    )
    return list(session.scalars(stmt.order_by(Enrollment.student_id, Enrollment.created_at)))


def ended_enrollments_in_section(
    session: Session, *, academic_year_id: uuid.UUID, section_id: uuid.UUID
) -> list[Enrollment]:
    """Enrolments of the year in the section that have ended (any reason)."""
    stmt = select(Enrollment).where(
        Enrollment.academic_year_id == academic_year_id,
        Enrollment.section_id == section_id,
        Enrollment.status != "active",
        Enrollment.ended_on.is_not(None),
    )
    return list(session.scalars(stmt.order_by(Enrollment.student_id, Enrollment.created_at)))


def active_placements(session: Session) -> list[tuple[uuid.UUID, uuid.UUID]]:
    """Distinct (academic year, section) pairs that have an active enrolment (RLS: this school)."""
    stmt = (
        select(Enrollment.academic_year_id, Enrollment.section_id)
        .where(Enrollment.status == "active")
        .distinct()
    )
    return [(row.academic_year_id, row.section_id) for row in session.execute(stmt)]


def student_ids_with_batch(session: Session, batch_id: uuid.UUID) -> list[uuid.UUID]:
    """Students with at least one value recorded by import batch ``batch_id``."""
    stmt = (
        select(AttributeValue.student_id)
        .where(AttributeValue.import_batch_id == batch_id)
        .distinct()
        .order_by(AttributeValue.student_id)
    )
    return list(session.scalars(stmt))


# --- import revert (FR-IMP-005) ---------------------------------------------------------------
# Guarded by the database (migration 0012): a student can only be deleted while the import batch
# that created it is ``reverting`` in the same transaction; values are never deleted directly
# (``sos_app`` has no DELETE on ``sis.attribute_values``) but go with their student through the
# ``ON DELETE CASCADE`` foreign key.


def student_versions(
    session: Session, student_ids: Collection[uuid.UUID], *, lock: bool = False
) -> dict[uuid.UUID, int]:
    """Versions of ``student_ids``; ``lock`` takes their rows ``FOR UPDATE`` in id order (the
    order every multi-student writer uses), as each value write locks its student first."""
    if not student_ids:
        return {}
    stmt = select(Student.id, Student.version).where(Student.id.in_(list(student_ids)))
    if lock:
        stmt = stmt.order_by(Student.id).with_for_update()
    rows = session.execute(stmt).all()
    return {r.id: int(r.version) for r in rows}


def batch_values(session: Session, batch_id: uuid.UUID) -> list[AttributeValue]:
    """Every value recorded by import batch ``batch_id`` (current or not)."""
    stmt = (
        select(AttributeValue)
        .where(AttributeValue.import_batch_id == batch_id)
        .order_by(AttributeValue.id)
    )
    return list(session.scalars(stmt, execution_options={"populate_existing": True}))


def superseded_by_any(
    session: Session, successor_ids: Collection[uuid.UUID]
) -> list[AttributeValue]:
    """Values that one of ``successor_ids`` replaced."""
    if not successor_ids:
        return []
    stmt = (
        select(AttributeValue)
        .where(AttributeValue.superseded_by.in_(list(successor_ids)))
        .order_by(AttributeValue.id)
    )
    return list(session.scalars(stmt, execution_options={"populate_existing": True}))


def reject_current_values(
    session: Session, value_ids: Collection[uuid.UUID], user_id: uuid.UUID
) -> list[AttributeValue]:
    """Mark current values ``rejected`` (kept in history, never canonical); returns them."""
    if not value_ids:
        return []
    return list(
        session.scalars(
            update(AttributeValue)
            .where(AttributeValue.id.in_(list(value_ids)), AttributeValue.superseded_by.is_(None))
            .values(verification_status="rejected", verified_by=user_id, verified_at=func.now())
            .returning(AttributeValue),
            execution_options={"populate_existing": True, "synchronize_session": False},
        )
    )


def delete_students(session: Session, student_ids: Collection[uuid.UUID]) -> int:
    """Delete students (enrolments first; values, profile and derived rows cascade). The
    database refuses unless an import batch that created them is ``reverting``."""
    if not student_ids:
        return 0
    ids = list(student_ids)
    session.execute(
        delete(Enrollment).where(Enrollment.student_id.in_(ids)),
        execution_options={"synchronize_session": False},
    )
    result = session.execute(
        delete(Student).where(Student.id.in_(ids)).returning(Student.id),
        execution_options={"synchronize_session": False},
    )
    return len(result.all())


# --- enrolments -----------------------------------------------------------------------------


def active_enrollment(
    session: Session, student_id: uuid.UUID, academic_year_id: uuid.UUID, *, lock: bool = False
) -> Enrollment | None:
    stmt = select(Enrollment).where(
        Enrollment.student_id == student_id,
        Enrollment.academic_year_id == academic_year_id,
        Enrollment.status == "active",
    )
    if lock:
        stmt = stmt.with_for_update()
    return session.scalars(stmt, execution_options={"populate_existing": True}).one_or_none()


# Last year's class typed in after this year's is older all the same (FR-QA5-038).
_LATEST: Final = (
    Enrollment.started_on.desc().nulls_last(),
    Enrollment.created_at.desc(),
    Enrollment.id.desc(),
)


def latest_active_section(session: Session, student_id: uuid.UUID) -> uuid.UUID | None:
    """Section of the active enrolment that began last (profile projection). Which class a child
    is in is read from the current year's enrolment (:func:`summary_rows`), never from here: this
    stays as it was when the school turns to the next year."""
    value: uuid.UUID | None = session.scalars(
        select(Enrollment.section_id)
        .where(Enrollment.student_id == student_id, Enrollment.status == "active")
        .order_by(*_LATEST)
        .limit(1)
    ).first()
    return value


def insert_enrollment(session: Session, **values: Any) -> Enrollment:
    return session.scalars(
        insert(Enrollment).values(**values).returning(Enrollment),
        execution_options={"populate_existing": True},
    ).one()


def end_enrollment(
    session: Session, enrollment_id: uuid.UUID, *, status: str, ended_on: dt.date
) -> Enrollment:
    return session.scalars(
        update(Enrollment)
        .where(Enrollment.id == enrollment_id)
        .values(status=status, ended_on=ended_on, version=Enrollment.version + 1)
        .returning(Enrollment),
        execution_options={"populate_existing": True, "synchronize_session": False},
    ).one()


def enrollments_of(session: Session, student_id: uuid.UUID) -> list[Enrollment]:
    """Every enrolment of one student, newest first."""
    stmt = (
        select(Enrollment)
        .where(Enrollment.student_id == student_id)
        .order_by(
            Enrollment.started_on.desc().nulls_last(),
            Enrollment.created_at.desc(),
            Enrollment.id.desc(),
        )
    )
    return list(session.scalars(stmt, execution_options={"populate_existing": True}))


def get_enrollment(
    session: Session, student_id: uuid.UUID, enrollment_id: uuid.UUID, *, lock: bool = False
) -> Enrollment | None:
    stmt = select(Enrollment).where(
        Enrollment.id == enrollment_id, Enrollment.student_id == student_id
    )
    if lock:
        stmt = stmt.with_for_update()
    return session.scalars(stmt, execution_options={"populate_existing": True}).one_or_none()


def enrollments_of_many(session: Session, student_ids: Collection[uuid.UUID]) -> list[Enrollment]:
    """Every enrolment of ``student_ids`` (any year and status), oldest first per student."""
    if not student_ids:
        return []
    stmt = (
        select(Enrollment)
        .where(Enrollment.student_id.in_(list(student_ids)))
        .order_by(
            Enrollment.student_id,
            Enrollment.started_on.asc().nulls_first(),
            Enrollment.created_at,
            Enrollment.id,
        )
    )
    return list(session.scalars(stmt))


def update_enrollment(
    session: Session, enrollment_id: uuid.UUID, *, expected_version: int, values: dict[str, Any]
) -> Enrollment | None:
    """Update + bump version; ``None`` when ``expected_version`` is stale."""
    return session.scalars(
        update(Enrollment)
        .where(Enrollment.id == enrollment_id, Enrollment.version == expected_version)
        .values(**values, version=Enrollment.version + 1)
        .returning(Enrollment),
        execution_options={"populate_existing": True, "synchronize_session": False},
    ).one_or_none()


# --- promotions (FR-TEN-011) ---------------------------------------------------------------


def year_enrollments(
    session: Session, academic_year_id: uuid.UUID, *, lock: bool = False
) -> list[tuple[Enrollment, str]]:
    """Active enrolments of one academic year with each student's record status."""
    stmt = (
        select(Enrollment, Student.status)
        .join(
            Student,
            and_(Student.tenant_id == Enrollment.tenant_id, Student.id == Enrollment.student_id),
        )
        .where(Enrollment.academic_year_id == academic_year_id, Enrollment.status == "active")
        .order_by(Enrollment.section_id, Enrollment.student_id)
    )
    if lock:
        stmt = stmt.with_for_update(of=Enrollment)
    rows = session.execute(stmt, execution_options={"populate_existing": True}).all()
    return [(e, status) for e, status in rows]


def students_active_in_year(
    session: Session, student_ids: Collection[uuid.UUID], academic_year_id: uuid.UUID
) -> set[uuid.UUID]:
    if not student_ids:
        return set()
    stmt = select(Enrollment.student_id).where(
        Enrollment.student_id.in_(list(student_ids)),
        Enrollment.academic_year_id == academic_year_id,
        Enrollment.status == "active",
    )
    return set(session.scalars(stmt))


def close_enrollments(
    session: Session, enrollment_ids: Collection[uuid.UUID], *, ended_on: dt.date
) -> dict[uuid.UUID, int]:
    """Mark enrolments ``completed`` on ``ended_on`` (never before their start); new versions."""
    if not enrollment_ids:
        return {}
    end = case(
        (
            and_(Enrollment.started_on.is_not(None), Enrollment.started_on > ended_on),
            Enrollment.started_on,
        ),
        else_=literal(ended_on),
    )
    rows = session.execute(
        update(Enrollment)
        .where(Enrollment.id.in_(list(enrollment_ids)), Enrollment.status == "active")
        .values(status="completed", ended_on=end, version=Enrollment.version + 1)
        .returning(Enrollment.id, Enrollment.version),
        execution_options={"synchronize_session": False},
    ).all()
    return {r.id: r.version for r in rows}


def insert_enrollments(session: Session, rows: Sequence[dict[str, Any]]) -> dict[uuid.UUID, int]:
    """Insert many enrolments; returns ``{enrollment_id: version}``."""
    if not rows:
        return {}
    out = session.execute(
        insert(Enrollment).values(list(rows)).returning(Enrollment.id, Enrollment.version),
        execution_options={"synchronize_session": False},
    ).all()
    return {r.id: r.version for r in out}


def enrollment_states(
    session: Session, enrollment_ids: Collection[uuid.UUID], *, lock: bool = False
) -> dict[uuid.UUID, tuple[str, int]]:
    """``{enrollment_id: (status, version)}`` for the enrolments that still exist."""
    if not enrollment_ids:
        return {}
    stmt = select(Enrollment.id, Enrollment.status, Enrollment.version).where(
        Enrollment.id.in_(list(enrollment_ids))
    )
    if lock:
        stmt = stmt.with_for_update()
    return {r.id: (r.status, r.version) for r in session.execute(stmt)}


def enrollment_section_ids(
    session: Session, enrollment_ids: Collection[uuid.UUID]
) -> set[uuid.UUID]:
    """The distinct sections of these enrolments."""
    if not enrollment_ids:
        return set()
    stmt = select(Enrollment.section_id).where(Enrollment.id.in_(list(enrollment_ids))).distinct()
    return set(session.scalars(stmt))


def delete_enrollments(session: Session, enrollment_ids: Collection[uuid.UUID]) -> int:
    if not enrollment_ids:
        return 0
    result = session.execute(
        delete(Enrollment).where(Enrollment.id.in_(list(enrollment_ids))).returning(Enrollment.id),
        execution_options={"synchronize_session": False},
    )
    return len(result.all())


def reopen_enrollments(session: Session, enrollment_ids: Collection[uuid.UUID]) -> int:
    if not enrollment_ids:
        return 0
    result = session.execute(
        update(Enrollment)
        .where(Enrollment.id.in_(list(enrollment_ids)), Enrollment.status == "completed")
        .values(status="active", ended_on=None, version=Enrollment.version + 1)
        .returning(Enrollment.id),
        execution_options={"synchronize_session": False},
    )
    return len(result.all())


def student_statuses(
    session: Session, student_ids: Collection[uuid.UUID], *, lock: bool = False
) -> dict[uuid.UUID, str]:
    if not student_ids:
        return {}
    stmt = select(Student.id, Student.status).where(Student.id.in_(list(student_ids)))
    if lock:
        stmt = stmt.with_for_update()
    return {r.id: r.status for r in session.execute(stmt)}


def set_student_status(session: Session, student_ids: Collection[uuid.UUID], status: str) -> None:
    if not student_ids:
        return
    session.execute(
        update(Student)
        .where(Student.id.in_(list(student_ids)))
        .values(status=status, version=Student.version + 1),
        execution_options={"synchronize_session": False},
    )


def bump_student_versions(session: Session, student_ids: Collection[uuid.UUID]) -> None:
    """New ETag for students whose enrolments changed (the student view shows the enrolment)."""
    if not student_ids:
        return
    session.execute(
        update(Student)
        .where(Student.id.in_(list(student_ids)))
        .values(version=Student.version + 1),
        execution_options={"synchronize_session": False},
    )


def refresh_placements(session: Session, student_ids: Collection[uuid.UUID]) -> None:
    """Set the profile's current section (latest active enrolment) and status for many
    students in one statement (same rule as :func:`latest_active_section`)."""
    if not student_ids:
        return
    latest = (
        select(Enrollment.section_id)
        .where(
            Enrollment.tenant_id == StudentProfile.tenant_id,
            Enrollment.student_id == StudentProfile.student_id,
            Enrollment.status == "active",
        )
        .order_by(*_LATEST)
        .limit(1)
        .scalar_subquery()
    )
    session.execute(
        update(StudentProfile)
        .where(
            StudentProfile.student_id.in_(list(student_ids)),
            Student.tenant_id == StudentProfile.tenant_id,
            Student.id == StudentProfile.student_id,
        )
        .values(current_section_id=latest, status=Student.status, updated_at=func.now()),
        execution_options={"synchronize_session": False},
    )


def committed_promotion(
    session: Session, from_academic_year_id: uuid.UUID, *, lock: bool = False
) -> PromotionRun | None:
    stmt = select(PromotionRun).where(
        PromotionRun.from_academic_year_id == from_academic_year_id,
        PromotionRun.status == "committed",
    )
    if lock:
        stmt = stmt.with_for_update()
    return session.scalars(stmt, execution_options={"populate_existing": True}).one_or_none()


def promotions_from(session: Session, from_academic_year_id: uuid.UUID) -> list[PromotionRun]:
    stmt = (
        select(PromotionRun)
        .where(PromotionRun.from_academic_year_id == from_academic_year_id)
        .order_by(PromotionRun.committed_at.desc(), PromotionRun.id.desc())
    )
    return list(session.scalars(stmt, execution_options={"populate_existing": True}))


def promotions_into(session: Session, to_academic_year_id: uuid.UUID) -> list[PromotionRun]:
    """Committed (not undone) promotions into ``to_academic_year_id``, newest first."""
    stmt = (
        select(PromotionRun)
        .where(
            PromotionRun.to_academic_year_id == to_academic_year_id,
            PromotionRun.undone_at.is_(None),
        )
        .order_by(PromotionRun.committed_at.desc(), PromotionRun.id.desc())
    )
    return list(session.scalars(stmt))


def last_changed_on(
    session: Session, student_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, dt.datetime]:
    """Student id -> when the record row last changed (``updated_at``)."""
    if not student_ids:
        return {}
    stmt = select(Student.id, Student.updated_at).where(Student.id.in_(list(student_ids)))
    return {row[0]: row[1] for row in session.execute(stmt)}


def insert_promotion(
    session: Session, run: dict[str, Any], items: Sequence[dict[str, Any]]
) -> PromotionRun:
    row = session.scalars(
        insert(PromotionRun).values(**run).returning(PromotionRun),
        execution_options={"populate_existing": True},
    ).one()
    if items:
        session.execute(insert(PromotionItem).values(list(items)))
    return row


def promotion_items(session: Session, run_id: uuid.UUID) -> list[PromotionItem]:
    stmt = select(PromotionItem).where(PromotionItem.run_id == run_id)
    return list(session.scalars(stmt.order_by(PromotionItem.student_id)))


def mark_promotion_undone(
    session: Session, run_id: uuid.UUID, *, undone_by: uuid.UUID | None
) -> PromotionRun:
    return session.scalars(
        update(PromotionRun)
        .where(PromotionRun.id == run_id)
        .values(
            status="undone",
            undone_by=undone_by,
            undone_at=func.now(),
            version=PromotionRun.version + 1,
        )
        .returning(PromotionRun),
        execution_options={"populate_existing": True, "synchronize_session": False},
    ).one()


# --- attribute values ----------------------------------------------------------------------


def current_values(
    session: Session,
    student_ids: Collection[uuid.UUID],
    attribute_keys: Collection[str] | None = None,
) -> list[AttributeValue]:
    if not student_ids:
        return []
    stmt = select(AttributeValue).where(
        AttributeValue.student_id.in_(list(student_ids)), AttributeValue.superseded_by.is_(None)
    )
    if attribute_keys is not None:
        stmt = stmt.where(AttributeValue.attribute_key.in_(list(attribute_keys)))
    return list(session.scalars(stmt.order_by(AttributeValue.recorded_at, AttributeValue.id)))


def current_value(
    session: Session, student_id: uuid.UUID, attribute_key: str, source: str
) -> AttributeValue | None:
    return session.scalars(
        select(AttributeValue).where(
            AttributeValue.student_id == student_id,
            AttributeValue.attribute_key == attribute_key,
            AttributeValue.source == source,
            AttributeValue.superseded_by.is_(None),
        ),
        execution_options={"populate_existing": True},
    ).one_or_none()


LIVE_STATUSES: tuple[str, ...] = ("active", "provisional")


def live_count(session: Session) -> int:
    """How many of the school's students are active or provisional (a count only)."""
    stmt = select(func.count()).select_from(Student).where(Student.status.in_(LIVE_STATUSES))
    return int(session.scalar(stmt) or 0)


def live_guardian_ids_with_phone(session: Session) -> list[uuid.UUID]:
    """Guardians with a mobile number linked to a live student of the school (ids only)."""
    stmt = (
        select(StudentGuardian.guardian_id)
        .join(
            Student,
            and_(
                Student.tenant_id == StudentGuardian.tenant_id,
                Student.id == StudentGuardian.student_id,
            ),
        )
        .join(
            Guardian,
            and_(
                Guardian.tenant_id == StudentGuardian.tenant_id,
                Guardian.id == StudentGuardian.guardian_id,
            ),
        )
        .where(Student.status.in_(LIVE_STATUSES), Guardian.phone_ciphertext.is_not(None))
        .distinct()
        .order_by(StudentGuardian.guardian_id)
    )
    return list(session.scalars(stmt))


def lock_national_id(session: Session, attribute_key: str, value: str) -> None:
    """Transaction-level advisory lock on (school, attribute, value), so two writes of the same
    PEN or APAAR ID run one after the other and the second sees the first (FR-STU-018)."""
    session.execute(
        text(
            "SELECT pg_advisory_xact_lock(hashtextextended("
            "'sis.national_id:' || core.current_tenant()::text || ':' || :k || ':' || :v, 0))"
        ),
        {"k": attribute_key, "v": value},
    )


def national_id_holders(
    session: Session, attribute_key: str, values: Collection[str], *, live_only: bool = True
) -> list[tuple[str, uuid.UUID]]:
    """``(value, student_id)`` for every current, not rejected value of ``attribute_key`` among
    ``values`` held by an active or provisional student (FR-STU-018: PEN and APAAR ID are unique
    among the school's live records), or by any student when not ``live_only``. Exact match on
    ``value_text`` (C2 typed values)."""
    if not values:
        return []
    statuses = LIVE_STATUSES if live_only else ("active", "provisional", "left", "graduated")
    rows = session.execute(
        select(AttributeValue.value_text, AttributeValue.student_id)
        .join(
            Student,
            and_(
                Student.tenant_id == AttributeValue.tenant_id,
                Student.id == AttributeValue.student_id,
            ),
        )
        .where(
            AttributeValue.attribute_key == attribute_key,
            AttributeValue.superseded_by.is_(None),
            AttributeValue.verification_status != "rejected",
            AttributeValue.value_text.in_(sorted(set(values))),
            Student.status.in_(statuses),
        )
        .distinct()
        .order_by(AttributeValue.value_text, AttributeValue.student_id)
    )
    return [(str(v), sid) for v, sid in rows]


def get_value(session: Session, value_id: uuid.UUID) -> AttributeValue | None:
    return session.scalars(
        select(AttributeValue).where(AttributeValue.id == value_id),
        execution_options={"populate_existing": True},
    ).one_or_none()


def get_values(session: Session, value_ids: Iterable[uuid.UUID]) -> list[AttributeValue]:
    ids = list(value_ids)
    if not ids:
        return []
    return list(
        session.scalars(
            select(AttributeValue).where(AttributeValue.id.in_(ids)),
            execution_options={"populate_existing": True},
        )
    )


def values_ever(
    session: Session, student_ids: Collection[uuid.UUID], attribute_keys: Collection[str]
) -> list[AttributeValue]:
    """Every value, superseded ones included, of these students for these attributes."""
    if not student_ids or not attribute_keys:
        return []
    stmt = select(AttributeValue).where(
        AttributeValue.student_id.in_(list(student_ids)),
        AttributeValue.attribute_key.in_(list(attribute_keys)),
    )
    return list(session.scalars(stmt, execution_options={"populate_existing": True}))


def value_history(
    session: Session, student_id: uuid.UUID, attribute_key: str | None
) -> list[AttributeValue]:
    stmt = select(AttributeValue).where(AttributeValue.student_id == student_id)
    if attribute_key is not None:
        stmt = stmt.where(AttributeValue.attribute_key == attribute_key)
    stmt = stmt.order_by(
        AttributeValue.attribute_key, AttributeValue.recorded_at.desc(), AttributeValue.id.desc()
    )
    return list(session.scalars(stmt))


def insert_value(session: Session, **values: Any) -> AttributeValue:
    return session.scalars(
        insert(AttributeValue).values(**values).returning(AttributeValue),
        execution_options={"populate_existing": True},
    ).one()


def mark_superseded(session: Session, value_id: uuid.UUID, successor_id: uuid.UUID) -> None:
    session.execute(
        update(AttributeValue)
        .where(AttributeValue.id == value_id, AttributeValue.superseded_by.is_(None))
        .values(superseded_by=successor_id),
        execution_options={"synchronize_session": False},
    )


def set_verification(
    session: Session,
    value_id: uuid.UUID,
    *,
    status: str,
    by: uuid.UUID | None,
    at: dt.datetime | None,
) -> AttributeValue:
    return session.scalars(
        update(AttributeValue)
        .where(AttributeValue.id == value_id)
        .values(verification_status=status, verified_by=by, verified_at=at)
        .returning(AttributeValue),
        execution_options={"populate_existing": True, "synchronize_session": False},
    ).one()


# --- profile projection ----------------------------------------------------------------------


def upsert_profile(session: Session, *, search_doc: str, **values: Any) -> None:
    tsv = func.to_tsvector(literal("simple", type_=REGCONFIG), cast(search_doc, Text))
    row = {**values, "search_tsv": tsv}
    stmt = pg_insert(StudentProfile).values(**row)
    update_cols: dict[str, Any] = {
        k: stmt.excluded[k] for k in row if k not in ("tenant_id", "student_id")
    }
    update_cols["updated_at"] = func.now()
    session.execute(
        stmt.on_conflict_do_update(index_elements=["tenant_id", "student_id"], set_=update_cols),
        execution_options={"synchronize_session": False},
    )


def get_profile(session: Session, student_id: uuid.UUID) -> StudentProfile | None:
    return session.scalars(
        select(StudentProfile).where(StudentProfile.student_id == student_id),
        execution_options={"populate_existing": True},
    ).one_or_none()


def summary_rows(
    session: Session, student_ids: Collection[uuid.UUID], year_id: uuid.UUID | None = None
) -> list[Row[Any]]:
    """Id, admission number, status, display name and the section in the academic year ``year_id``
    of ``student_ids`` (the C2 list projection; one query; at most one active enrolment a year,
    ``one_active_enrollment``). The caller has already limited the ids to its scope."""
    if not student_ids:
        return []
    stmt = (
        select(
            Student.id,
            Student.admission_no,
            Student.status,
            StudentProfile.full_name,
            Enrollment.section_id,
        )
        .outerjoin(
            StudentProfile,
            and_(
                StudentProfile.tenant_id == Student.tenant_id,
                StudentProfile.student_id == Student.id,
            ),
        )
        .outerjoin(
            Enrollment,
            and_(
                Enrollment.tenant_id == Student.tenant_id,
                Enrollment.student_id == Student.id,
                Enrollment.status == "active",
                Enrollment.academic_year_id == year_id if year_id is not None else false(),
            ),
        )
        .where(Student.id.in_(list(student_ids)))
        .order_by(Student.id)
    )
    return list(session.execute(stmt))


# --- search ----------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SearchSpec:
    academic_year_id: uuid.UUID | None
    allowed_sections: frozenset[uuid.UUID] | None  # None = whole school
    # Reach through ANOTHER year (owner decision 2026-10-09): when searching a non-current year,
    # a scoped caller reaches only students with an active enrolment in one of these sections
    # of ``reach_year_id`` (the current year); ``allowed_sections`` is then None.
    reach_year_id: uuid.UUID | None
    reach_sections: frozenset[uuid.UUID] | None
    section_filter: frozenset[uuid.UUID] | None  # None = no section filter
    status: str | None
    admission_no: str | None
    name_key: str
    name_phonetic: str
    admission_terms: tuple[str, ...]
    threshold: float
    parent_weight: float
    admission_bonus: float
    offset: int
    limit: int
    # FR-STU-016 / FR-STU-019: exact match on typed attributes (``apaar_id``, ``udise_pen``):
    # ``(attribute_key, value)`` pairs, each a current, not rejected value of the student.
    exact_values: tuple[tuple[str, str], ...] = ()
    # FR-FIT-003: sections named in the typed text ("9b", "12"), or the record holding exactly
    # ``lone_number``. ``section_filter`` is what was chosen in the lists and always applies.
    typed_sections: frozenset[uuid.UUID] | None = None
    lone_number: str | None = None
    # FR-FIT-004: (comparison key, phonetic key) of each word, each of which may match any field.
    name_parts: tuple[tuple[str, str], ...] = ()
    part_threshold: float = 1.0
    part_weight: float = 0.0
    # FR-FIT-120: only the children of these guardians (found by the whole phone number), and
    # only in these sections of the current year (None = the whole school).
    guardian_ids: tuple[uuid.UUID, ...] | None = None
    guardian_sections: frozenset[uuid.UUID] | None = None
    # FR-QA5-039: the year shown is not the current one, so the classes finished in it count.
    finished: bool = False


def _shown_enrolment(spec: SearchSpec) -> Any:
    """The enrolment a row shows: the active one of the year, or in another than the current year
    the one it ended with (a promotion closes them all)."""
    stmt = select(Enrollment).where(
        Enrollment.tenant_id == Student.tenant_id,
        Enrollment.student_id == Student.id,
        Enrollment.academic_year_id == spec.academic_year_id,
        Enrollment.status.in_(("active", "completed")),
    )
    stmt = stmt.order_by(Enrollment.status, *_LATEST).limit(1).correlate(Student)
    return aliased(Enrollment, stmt.lateral("shown"))


def _has_number(column: Any, digits: str) -> ColumnElement[bool]:
    """One of the digit groups of an admission number is ``digits``, whatever zeros stand before
    it: what a clerk calls "number 457" of ``2019/0457`` and of ``0457/2019`` (FR-QA5-035)."""
    return column.op("~")(literal(f"(^|[^0-9])0*{digits}([^0-9]|$)"))  # type: ignore[no-any-return]


def _admission_match(spec: SearchSpec) -> tuple[ColumnElement[bool], ColumnElement[Any]]:
    """Condition and score of typed admission numbers: the exact number first, then one of its
    parts, then numbers that start with it."""
    adm = func.upper(func.coalesce(Student.admission_no, ""))
    exact = or_(*[adm == t for t in spec.admission_terms])
    tails = [t.lstrip("0") for t in spec.admission_terms if t.isdecimal() and t.strip("0")]
    tail = or_(false(), *[_has_number(adm, t) for t in tails])
    starts = or_(*[func.starts_with(adm, t) for t in spec.admission_terms])
    score = case((exact, spec.admission_bonus), (tail, 0.75 * spec.admission_bonus), else_=0.5)
    return or_(exact, tail, starts), score


def _ws(query: str, column: Any) -> ColumnElement[float]:
    return func.word_similarity(literal(query), func.coalesce(column, ""))


def _likeness(spec: SearchSpec, p: Any) -> Any:
    """One row a student with how alike the typed words are to each name (``LATERAL``). ``OFFSET 0``
    keeps the planner from writing every ``word_similarity`` again into the condition, the score,
    the order and the matched field: that is most of what a search costs (FR-STU-011)."""
    others = func.concat_ws(
        " ", p.full_name_norm, p.father_name_norm, p.mother_name_norm, p.village_norm
    )
    columns = [
        func.greatest(
            _ws(spec.name_key, p.full_name_norm), _ws(spec.name_phonetic, p.full_name_translit)
        ).label("name"),
        _ws(spec.name_key, p.father_name_norm).label("father"),
        _ws(spec.name_key, p.mother_name_norm).label("mother"),
        _ws(spec.name_key, p.village_norm).label("village"),
        # FR-FIT-004: each typed word on any of them.
        *[
            func.greatest(_ws(key, others), _ws(phonetic, p.full_name_translit)).label(f"word_{i}")
            for i, (key, phonetic) in enumerate(spec.name_parts)
        ],
    ]
    return select(*columns).correlate(p).offset(0).lateral("alike")


def _name_match(
    spec: SearchSpec, alike: Any
) -> tuple[ColumnElement[bool], ColumnElement[Any], ColumnElement[Any]]:
    """Condition, score and matched field of typed words: the whole text on the student's name, a
    parent's name or the village, or every word on one of them."""
    a, t = alike.c, spec.threshold
    ways = [a.name >= t, a.father >= t, a.mother >= t, a.village >= t]
    scores = [
        a.name,
        spec.parent_weight * a.father,
        spec.parent_weight * a.mother,
        spec.parent_weight * a.village,
    ]
    words = [a[f"word_{i}"] for i in range(len(spec.name_parts))]
    if words:
        every_word = and_(*[w >= spec.part_threshold for w in words])
        total: ColumnElement[Any] = words[0]
        for word in words[1:]:
            total = total + word
        ways.append(every_word)
        scores.append(case((every_word, spec.part_weight * total / len(words)), else_=0.0))
    match_field = case(
        (a.name >= t, "full_name"),
        (a.father >= t, "father_name"),
        (a.mother >= t, "mother_name"),
        (a.village >= t, "village"),
        else_="full_name",
    )
    return or_(*ways), func.greatest(*scores), match_field


def _family_conditions(spec: SearchSpec, enrollment: Any) -> list[ColumnElement[bool]]:
    """FR-FIT-120: only the children of the guardians found by the typed phone number."""
    if spec.guardian_ids is None:
        return []
    out: list[ColumnElement[bool]] = [
        exists().where(
            StudentGuardian.tenant_id == Student.tenant_id,
            StudentGuardian.student_id == Student.id,
            StudentGuardian.guardian_id.in_(list(spec.guardian_ids)),
        )
    ]
    if spec.guardian_sections is not None:
        out.append(enrollment.section_id.in_(list(spec.guardian_sections)))
    return out


def search(session: Session, spec: SearchSpec) -> list[Row[Any]]:
    """Ranked, scoped student search (FR-STU-010/011). Returns ``limit + 1`` rows at most."""
    p = StudentProfile
    e = _shown_enrolment(spec) if spec.finished else aliased(Enrollment)
    in_year: ColumnElement[bool] = and_(
        e.tenant_id == Student.tenant_id,
        e.student_id == Student.id,
        e.status == "active",
        e.academic_year_id == spec.academic_year_id
        if spec.academic_year_id is not None
        else false(),
    )
    conditions: list[ColumnElement[bool]] = []
    score: ColumnElement[Any] = literal(0.0)
    match_field: ColumnElement[Any] = literal(None)
    alike: Any = None
    if spec.allowed_sections is not None:
        conditions.append(e.section_id.in_(list(spec.allowed_sections)))
    if spec.reach_sections is not None:
        now = aliased(Enrollment)
        conditions.append(
            exists().where(
                now.tenant_id == Student.tenant_id,
                now.student_id == Student.id,
                now.status == "active",
                now.academic_year_id == spec.reach_year_id,
                now.section_id.in_(list(spec.reach_sections)),
            )
        )
    if spec.section_filter is not None:
        conditions.append(e.section_id.in_(list(spec.section_filter)))
    if spec.status is not None:
        conditions.append(Student.status == spec.status)
    if spec.admission_no is not None:
        conditions.append(func.upper(Student.admission_no) == spec.admission_no.upper())
    conditions += _family_conditions(spec, e)
    for exact_key, exact_value in spec.exact_values:
        v = aliased(AttributeValue)
        conditions.append(
            exists().where(
                v.tenant_id == Student.tenant_id,
                v.student_id == Student.id,
                v.attribute_key == exact_key,
                v.superseded_by.is_(None),
                v.verification_status != "rejected",
                v.value_text == exact_value,
            )
        )
    if spec.typed_sections is not None:
        in_sections = e.section_id.in_(list(spec.typed_sections))
        if spec.lone_number is None:
            conditions.append(in_sections)
        else:
            holds = func.upper(func.coalesce(Student.admission_no, "")) == spec.lone_number
            conditions.append(or_(in_sections, holds))
            score = score + case((holds, spec.admission_bonus), else_=0.0)
            match_field = case((holds, "admission_no"), else_=literal(None))
    if spec.admission_terms:
        matches, rank = _admission_match(spec)
        conditions.append(matches)
        score = score + rank
        match_field = literal("admission_no")
    if spec.name_key:
        alike = _likeness(spec, p)
        matches, rank, match_field = _name_match(spec, alike)
        conditions.append(matches)
        score = score + rank
    ranked = bool(spec.name_key or spec.admission_terms or spec.lone_number)
    order = (
        [score.desc(), p.full_name_norm.asc().nulls_last(), Student.id]
        if ranked
        else [p.full_name_norm.asc().nulls_last(), Student.id]
    )
    stmt = (
        select(
            Student.id,
            Student.admission_no,
            Student.status,
            p.full_name,
            e.section_id,
            e.roll_no,
            score.label("score"),
            match_field.label("match_field"),
        )
        .select_from(Student)
        .join(p, and_(p.tenant_id == Student.tenant_id, p.student_id == Student.id))
        .outerjoin(e, true() if spec.finished else in_year)
        .where(and_(true(), *conditions))
        .order_by(*order)
        .offset(spec.offset)
        .limit(spec.limit + 1)
    )
    if alike is not None:
        stmt = stmt.join(alike, true())
    return list(session.execute(stmt).all())


def look_alike_students(
    session: Session,
    *,
    name_key: str,
    name_phonetic: str,
    dob: dt.date | None,
    father_key: str | None,
    threshold: float,
    limit: int,
) -> Sequence[Row[uuid.UUID, dt.date | None]]:
    """Records of the school with a like name AND the same date of birth or the same father's name
    (FR-FIT-006), likest first. The whole names are compared, both ways of spelling them."""
    p = StudentProfile
    alike = func.greatest(
        func.similarity(literal(name_key), func.coalesce(p.full_name_norm, "")),
        func.similarity(literal(name_phonetic), func.coalesce(p.full_name_translit, "")),
    )
    also = [p.dob == dob] if dob is not None else []
    if father_key:
        also.append(p.father_name_norm == father_key)
    stmt = (
        select(p.student_id, p.dob)
        .where(or_(false(), *also), alike >= threshold)
        .order_by(alike.desc(), p.student_id)
        .limit(limit)
    )
    return session.execute(stmt).all()


def students_with_parents(session: Session, father_key: str, mother_key: str) -> list[uuid.UUID]:
    """Live students whose father's and mother's names are both the same (FR-FIT-007)."""
    p = StudentProfile
    return list(
        session.scalars(
            select(p.student_id)
            .where(
                p.father_name_norm == father_key,
                p.mother_name_norm == mother_key,
                p.status.in_(LIVE_STATUSES),
            )
            .order_by(p.student_id)
            .limit(20)
        )
    )


# --- guardians -------------------------------------------------------------------------------


def insert_guardian(session: Session, **values: Any) -> Guardian:
    return session.scalars(
        insert(Guardian).values(**values).returning(Guardian),
        execution_options={"populate_existing": True},
    ).one()


def get_guardian(session: Session, guardian_id: uuid.UUID) -> Guardian | None:
    return session.scalars(
        select(Guardian).where(Guardian.id == guardian_id),
        execution_options={"populate_existing": True},
    ).one_or_none()


def guardians_by_ids(session: Session, guardian_ids: Collection[uuid.UUID]) -> list[Guardian]:
    """As :func:`get_guardian` for many, in one query."""
    if not guardian_ids:
        return []
    stmt = select(Guardian).where(Guardian.id.in_(list(guardian_ids)))
    return list(session.scalars(stmt, execution_options={"populate_existing": True}))


def update_guardian(
    session: Session, guardian_id: uuid.UUID, *, expected_version: int, values: dict[str, Any]
) -> Guardian | None:
    return session.scalars(
        update(Guardian)
        .where(Guardian.id == guardian_id, Guardian.version == expected_version)
        .values(**values, version=Guardian.version + 1)
        .returning(Guardian),
        execution_options={"populate_existing": True, "synchronize_session": False},
    ).one_or_none()


def link_guardian(session: Session, **values: Any) -> None:
    session.execute(insert(StudentGuardian).values(**values))


def get_link(
    session: Session, student_id: uuid.UUID, guardian_id: uuid.UUID
) -> StudentGuardian | None:
    return session.scalars(
        select(StudentGuardian).where(
            StudentGuardian.student_id == student_id, StudentGuardian.guardian_id == guardian_id
        ),
        execution_options={"populate_existing": True},
    ).one_or_none()


def update_link(
    session: Session, student_id: uuid.UUID, guardian_id: uuid.UUID, values: dict[str, Any]
) -> None:
    session.execute(
        update(StudentGuardian)
        .where(StudentGuardian.student_id == student_id, StudentGuardian.guardian_id == guardian_id)
        .values(**values),
        execution_options={"synchronize_session": False},
    )


def clear_primary(session: Session, student_id: uuid.UUID) -> None:
    session.execute(
        update(StudentGuardian)
        .where(StudentGuardian.student_id == student_id, StudentGuardian.is_primary)
        .values(is_primary=False),
        execution_options={"synchronize_session": False},
    )


def guardians_of(session: Session, student_id: uuid.UUID) -> list[tuple[Guardian, StudentGuardian]]:
    rows = session.execute(
        select(Guardian, StudentGuardian)
        .join(
            StudentGuardian,
            and_(
                StudentGuardian.tenant_id == Guardian.tenant_id,
                StudentGuardian.guardian_id == Guardian.id,
            ),
        )
        .where(StudentGuardian.student_id == student_id)
        .order_by(StudentGuardian.is_primary.desc(), StudentGuardian.created_at, Guardian.id)
    ).all()
    return [(g, link) for g, link in rows]


def unlink_guardian(session: Session, student_id: uuid.UUID, guardian_id: uuid.UUID) -> bool:
    result = session.execute(
        delete(StudentGuardian)
        .where(StudentGuardian.student_id == student_id, StudentGuardian.guardian_id == guardian_id)
        .returning(StudentGuardian.guardian_id),
        execution_options={"synchronize_session": False},
    )
    return result.first() is not None


def delete_guardian(session: Session, guardian_id: uuid.UUID) -> bool:
    """Delete a guardian no student is linked to any more (its C3 phone/address go with it)."""
    result = session.execute(
        delete(Guardian).where(Guardian.id == guardian_id).returning(Guardian.id),
        execution_options={"synchronize_session": False},
    )
    return result.first() is not None


def guardian_student_ids(session: Session, guardian_id: uuid.UUID) -> list[uuid.UUID]:
    return list(
        session.scalars(
            select(StudentGuardian.student_id).where(StudentGuardian.guardian_id == guardian_id)
        )
    )


def live_guardian_links(session: Session) -> list[tuple[uuid.UUID, uuid.UUID]]:
    """(guardian id, student id) of every guardian link of a live (active or provisional)
    student of the school (one query; ids only)."""
    rows = session.execute(
        select(StudentGuardian.guardian_id, StudentGuardian.student_id)
        .join(
            Student,
            and_(
                Student.tenant_id == StudentGuardian.tenant_id,
                Student.id == StudentGuardian.student_id,
            ),
        )
        .where(Student.status.in_(LIVE_STATUSES))
        .order_by(StudentGuardian.guardian_id, StudentGuardian.student_id)
    ).all()
    return [(g, sid) for g, sid in rows]


# --- R2-1C messaging lookups (ADR-0043; FR-MSG-019) -------------------------------------------


def guardian_phone_key_versions(session: Session) -> list[int]:
    """Key versions under which guardian phone blind indexes are currently stored."""
    return [
        int(v)
        for v in session.scalars(
            select(Guardian.key_version)
            .where(Guardian.phone_blind_index.is_not(None), Guardian.key_version.is_not(None))
            .distinct()
        )
        if v is not None
    ]


def guardian_ids_by_phone_index(session: Session, digests: Mapping[int, bytes]) -> list[uuid.UUID]:
    """Guardians whose phone blind index equals the digest computed under their key version."""
    if not digests:
        return []
    clauses = [
        and_(Guardian.key_version == version, Guardian.phone_blind_index == digest)
        for version, digest in digests.items()
    ]
    return list(session.scalars(select(Guardian.id).where(or_(*clauses)).order_by(Guardian.id)))


def guardian_links_of(
    session: Session, student_ids: Collection[uuid.UUID]
) -> list[tuple[Guardian, StudentGuardian]]:
    if not student_ids:
        return []
    rows = session.execute(
        select(Guardian, StudentGuardian)
        .join(
            StudentGuardian,
            and_(
                StudentGuardian.tenant_id == Guardian.tenant_id,
                StudentGuardian.guardian_id == Guardian.id,
            ),
        )
        .where(StudentGuardian.student_id.in_(list(student_ids)))
        .order_by(StudentGuardian.student_id, StudentGuardian.is_primary.desc(), Guardian.id)
    ).all()
    return [(g, link) for g, link in rows]


# --- parents added by a spreadsheet import (FR-IMP-043) ----------------------------------------


def insert_guardians(session: Session, rows: Sequence[Mapping[str, Any]]) -> None:
    """Many guardians at once; every row has the same keys."""
    if rows:
        session.execute(insert(Guardian), [dict(r) for r in rows])


def link_guardians(session: Session, rows: Sequence[Mapping[str, Any]]) -> None:
    if rows:
        session.execute(insert(StudentGuardian), [dict(r) for r in rows])


def guardians_by_id(
    session: Session, guardian_ids: Collection[uuid.UUID], *, lock: bool = False
) -> dict[uuid.UUID, Guardian]:
    if not guardian_ids:
        return {}
    stmt = select(Guardian).where(Guardian.id.in_(list(guardian_ids))).order_by(Guardian.id)
    rows = session.scalars(
        stmt.with_for_update() if lock else stmt, execution_options={"populate_existing": True}
    )
    return {g.id: g for g in rows}


def guardian_links(session: Session, guardian_ids: Collection[uuid.UUID]) -> list[StudentGuardian]:
    """Every link of the guardians, to any student (the caller checks reach)."""
    if not guardian_ids:
        return []
    return list(
        session.scalars(
            select(StudentGuardian)
            .where(StudentGuardian.guardian_id.in_(list(guardian_ids)))
            .order_by(StudentGuardian.guardian_id, StudentGuardian.student_id),
            execution_options={"populate_existing": True},
        )
    )


def guardians_with_phone_index(
    session: Session, key_version: int, digests: Collection[bytes]
) -> list[Guardian]:
    """Guardians whose number is one of ``digests`` under ``key_version``."""
    if not digests:
        return []
    return list(
        session.scalars(
            select(Guardian)
            .where(
                Guardian.key_version == key_version, Guardian.phone_blind_index.in_(list(digests))
            )
            .order_by(Guardian.created_at, Guardian.id)
        )
    )


def live_students_among(session: Session, student_ids: Collection[uuid.UUID]) -> set[uuid.UUID]:
    if not student_ids:
        return set()
    stmt = select(Student.id).where(
        Student.id.in_(list(student_ids)), Student.status.in_(LIVE_STATUSES)
    )
    return set(session.scalars(stmt))


def bump_students(session: Session, student_ids: Collection[uuid.UUID]) -> dict[uuid.UUID, int]:
    """New version (ETag) of each student whose parents changed."""
    if not student_ids:
        return {}
    rows = session.execute(
        update(Student)
        .where(Student.id.in_(list(student_ids)))
        .values(version=Student.version + 1)
        .returning(Student.id, Student.version),
        execution_options={"synchronize_session": False},
    ).all()
    return {r.id: int(r.version) for r in rows}


def unlink_guardians(session: Session, links: Collection[tuple[uuid.UUID, uuid.UUID]]) -> int:
    """Remove (student, guardian) links."""
    if not links:
        return 0
    result = session.execute(
        delete(StudentGuardian)
        .where(tuple_(StudentGuardian.student_id, StudentGuardian.guardian_id).in_(list(links)))
        .returning(StudentGuardian.guardian_id),
        execution_options={"synchronize_session": False},
    )
    return len(result.all())


def delete_guardians(session: Session, guardian_ids: Collection[uuid.UUID]) -> int:
    if not guardian_ids:
        return 0
    result = session.execute(
        delete(Guardian).where(Guardian.id.in_(list(guardian_ids))).returning(Guardian.id),
        execution_options={"synchronize_session": False},
    )
    return len(result.all())


# Every foreign key to a guardian except the student link: what would lose its parent when an
# import is undone (an opt-in, a message, a join slip, a consent, a privacy request ...). Read
# from the catalog, so a table added later is covered by itself; names come quoted from Postgres.
_GUARDIAN_REFERENCES = text(
    """
    SELECT n.nspname AS schema_name,
           format('%I.%I', n.nspname, c.relname) AS table_name,
           format('%I', a.attname) AS guardian_column,
           EXISTS (SELECT 1 FROM pg_catalog.pg_attribute s
                   WHERE s.attrelid = c.oid AND s.attname = 'student_id' AND NOT s.attisdropped)
             AS has_student
    FROM pg_catalog.pg_constraint k
    JOIN pg_catalog.pg_class c ON c.oid = k.conrelid
    JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
    JOIN pg_catalog.pg_attribute a ON a.attrelid = c.oid AND a.attnum = ANY (k.conkey)
    WHERE k.contype = 'f' AND k.conparentid = 0
      AND k.confrelid = 'sis.guardians'::regclass
      AND k.conrelid <> 'sis.student_guardians'::regclass
      AND a.attname <> 'tenant_id'
    ORDER BY 2, 3
    """
)


@dataclass(frozen=True, slots=True)
class GuardianReference:
    """A record that names a guardian (ids only)."""

    schema: str
    table: str
    guardian_id: uuid.UUID
    student_id: uuid.UUID | None


def guardian_references(
    session: Session, guardian_ids: Collection[uuid.UUID]
) -> list[GuardianReference]:
    """Records of any kind that name one of the guardians (this school's, by RLS)."""
    if not guardian_ids:
        return []
    out: list[GuardianReference] = []
    for ref in session.execute(_GUARDIAN_REFERENCES).all():
        student = "student_id" if ref.has_student else "NULL::uuid"
        stmt = (
            f"SELECT DISTINCT {ref.guardian_column} AS guardian_id, {student} AS student_id "  # noqa: S608 - names quoted by the catalog query, ids bound
            f"FROM {ref.table_name} WHERE {ref.guardian_column} = ANY (:ids)"
        )
        out.extend(
            GuardianReference(ref.schema_name, ref.table_name, r.guardian_id, r.student_id)
            # nosemgrep: sos-sql-text-string-building -- names quoted by the catalog query above
            for r in session.execute(text(stmt), {"ids": list(guardian_ids)})
        )
    return out


def ensure_found[T](value: T | None, what: str) -> T:
    if value is None:
        raise NotFound(f"{what} not found")
    return value


def unique_ids(ids: Sequence[uuid.UUID]) -> list[uuid.UUID]:
    return list(dict.fromkeys(ids))


# --- full data export (FR-ADM-001) ------------------------------------------------------------


def export_plain_tables(session: Session) -> list[RecordTable]:
    """The school's student tables that hold no ciphertext, every row (RLS: this school)."""
    return [
        dump_table(session, Student.__table__, name="students", order_by=("created_at", "id")),
        dump_table(
            session,
            Enrollment.__table__,
            name="enrollments",
            order_by=("student_id", "created_at", "id"),
        ),
        dump_table(
            session,
            StudentGuardian.__table__,
            name="student_guardians",
            order_by=("student_id", "guardian_id"),
        ),
        dump_table(
            session,
            PromotionRun.__table__,
            name="promotion_runs",
            order_by=("committed_at", "id"),
        ),
        dump_table(
            session,
            PromotionItem.__table__,
            name="promotion_items",
            order_by=("run_id", "student_id"),
        ),
    ]


def all_values(session: Session) -> list[AttributeValue]:
    """Every recorded value of every student (history included), in a stable order."""
    stmt = select(AttributeValue).order_by(
        AttributeValue.student_id,
        AttributeValue.attribute_key,
        AttributeValue.source,
        AttributeValue.recorded_at,
        AttributeValue.id,
    )
    return list(session.scalars(stmt))


def all_guardians(session: Session) -> list[Guardian]:
    return list(session.scalars(select(Guardian).order_by(Guardian.created_at, Guardian.id)))


# --- data principal access report (R3-1A; FR-DPDP-009) ----------------------------------------


def values_of_student(session: Session, student_id: uuid.UUID) -> list[AttributeValue]:
    """Every recorded value of one student (history included), newest first."""
    stmt = (
        select(AttributeValue)
        .where(AttributeValue.student_id == student_id)
        .order_by(AttributeValue.recorded_at.desc(), AttributeValue.id.desc())
    )
    return list(session.scalars(stmt))


def children_of_guardian(
    session: Session, guardian_id: uuid.UUID
) -> list[tuple[StudentGuardian, str | None]]:
    """The guardian's links with each linked student's admission number only, newest first."""
    rows = session.execute(
        select(StudentGuardian, Student.admission_no)
        .join(
            Student,
            and_(
                Student.tenant_id == StudentGuardian.tenant_id,
                Student.id == StudentGuardian.student_id,
            ),
        )
        .where(StudentGuardian.guardian_id == guardian_id)
        .order_by(StudentGuardian.created_at.desc(), StudentGuardian.student_id)
    ).all()
    return [(link, admission_no) for link, admission_no in rows]
