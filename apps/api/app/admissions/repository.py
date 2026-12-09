"""Database access for the admission enquiry register (ADR-0061; FR-ENQ-001..FR-ENQ-040).

Every statement runs in the caller's ``tenant_session``: RLS limits it to the current school.
Bound parameters only.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Any, Final

from sqlalchemy import ColumnElement, Integer, and_, delete, func, not_, or_, select, text, update
from sqlalchemy.orm import Session

from app.admissions.config import CLOSED
from app.admissions.models import AdmissionEnquiry as Row
from app.admissions.models import AdmissionEnquiryEvent as Event
from app.core.record_tables import dump_table
from app.core.records import RecordTable

# Timeline entries the detail view shows (newest first).
TIMELINE_LIMIT: Final = 200
# Rows the reports read at most (one school's enquiries for one or two seasons).
REPORT_LIMIT: Final = 20_000


def current_tenant_id(session: Session) -> uuid.UUID:
    value: object = session.execute(text("SELECT core.current_tenant()")).scalar_one()
    if value is None:
        raise RuntimeError("admissions repository used outside tenant_session")
    return uuid.UUID(str(value))


def now(session: Session) -> dt.datetime:
    value: dt.datetime = session.execute(select(func.now())).scalar_one()
    return value


def insert(session: Session, **values: Any) -> Row:
    row = Row(**values)
    session.add(row)
    session.flush()
    session.refresh(row)
    return row


def get(session: Session, enquiry_id: uuid.UUID, *, lock: bool = False) -> Row | None:
    stmt = select(Row).where(Row.id == enquiry_id)
    if lock:
        stmt = stmt.with_for_update()
    return session.scalars(stmt).one_or_none()


def get_many(session: Session, ids: Collection[uuid.UUID]) -> dict[uuid.UUID, Row]:
    if not ids:
        return {}
    return {r.id: r for r in session.scalars(select(Row).where(Row.id.in_(list(ids))))}


def update_row(
    session: Session, row: Row, values: Mapping[str, Any], *, expected_version: int
) -> Row | None:
    """Optimistic update: ``None`` when the row's version moved on (someone else acted)."""
    result = session.execute(
        update(Row)
        .where(Row.id == row.id, Row.version == expected_version)
        .values({**values, "version": Row.version + 1})
        .returning(Row.id),
        execution_options={"synchronize_session": False},
    )
    if result.scalar_one_or_none() is None:
        return None
    session.expire(row)
    return get(session, row.id)


def set_values(session: Session, enquiry_id: uuid.UUID, values: Mapping[str, Any]) -> None:
    """A change this module makes itself (retention clearing contact fields, key rotation):
    bumps the version so a stale edit gets 412."""
    session.execute(
        update(Row).where(Row.id == enquiry_id).values({**values, "version": Row.version + 1}),
        execution_options={"synchronize_session": False},
    )


def insert_event(session: Session, **values: Any) -> Event:
    event = Event(**values)
    session.add(event)
    session.flush()
    return event


def events_of(session: Session, enquiry_id: uuid.UUID) -> list[Event]:
    stmt = (
        select(Event)
        .where(Event.enquiry_id == enquiry_id)
        .order_by(Event.created_at.desc(), Event.id.desc())
        .limit(TIMELINE_LIMIT)
    )
    return list(session.scalars(stmt))


@dataclass(frozen=True, slots=True)
class SearchSpec:
    academic_year_id: uuid.UUID | None = None
    class_id: uuid.UUID | None = None
    stages: tuple[str, ...] = ()
    source: str | None = None
    assigned_membership_id: uuid.UUID | None = None
    unassigned: bool = False
    due_on_or_before: dt.date | None = None
    due_on: dt.date | None = None
    open_only: bool = False
    name_key: str | None = None
    phone_digests: tuple[bytes, ...] = ()


def _conditions(spec: SearchSpec) -> list[ColumnElement[bool]]:
    out: list[ColumnElement[bool]] = []
    if spec.academic_year_id is not None:
        out.append(Row.academic_year_id == spec.academic_year_id)
    if spec.class_id is not None:
        out.append(Row.class_id == spec.class_id)
    if spec.stages:
        out.append(Row.stage.in_(spec.stages))
    if spec.source is not None:
        out.append(Row.source == spec.source)
    if spec.unassigned:
        out.append(Row.assigned_membership_id.is_(None))
    elif spec.assigned_membership_id is not None:
        out.append(Row.assigned_membership_id == spec.assigned_membership_id)
    if spec.open_only or spec.due_on is not None or spec.due_on_or_before is not None:
        out.append(Row.stage.not_in(CLOSED))
    if spec.due_on is not None:
        out.append(Row.next_follow_up_on == spec.due_on)
    if spec.due_on_or_before is not None:
        out.append(Row.next_follow_up_on <= spec.due_on_or_before)
    if spec.name_key:
        out.append(Row.child_name_key.contains(spec.name_key, autoescape=True))
    if spec.phone_digests:
        out.append(Row.phone_bidx.in_(spec.phone_digests))
    return out


def search(session: Session, spec: SearchSpec, *, offset: int, limit: int) -> list[Row]:
    """One page (``limit + 1`` rows, so the caller can tell there is more): due first (earliest
    follow-up date), then newest."""
    stmt = (
        select(Row)
        .where(*_conditions(spec))
        .order_by(
            Row.next_follow_up_on.asc().nulls_last(),
            Row.created_at.desc(),
            Row.id,
        )
        .offset(offset)
        .limit(limit + 1)
    )
    return list(session.scalars(stmt))


def count(session: Session, spec: SearchSpec) -> int:
    stmt = select(func.count()).select_from(Row).where(*_conditions(spec))
    return int(session.execute(stmt).scalar_one())


def with_phone(
    session: Session, digests: Collection[bytes], *, exclude: uuid.UUID | None = None
) -> list[Row]:
    """Enquiries whose phone has one of these blind indexes (every key version in use)."""
    if not digests:
        return []
    stmt = select(Row).where(Row.phone_bidx.in_(list(digests)))
    if exclude is not None:
        stmt = stmt.where(Row.id != exclude)
    return list(session.scalars(stmt.order_by(Row.created_at.desc(), Row.id).limit(200)))


def subject_ids(
    session: Session,
    *,
    digests: Collection[bytes] = (),
    guardian_id: uuid.UUID | None = None,
    student_id: uuid.UUID | None = None,
) -> list[uuid.UUID]:
    """Every enquiry of an access report or erasure subject, oldest first: those with one of
    the phone ``digests``, those staff linked to ``guardian_id`` (sibling suggestion confirmed)
    and the one that led to ``student_id``'s admission. Ids only and no cap, so the report counts
    and the erasure deletes all of them (FR-QA5-150)."""
    wanted: list[ColumnElement[bool]] = []
    if digests:
        wanted.append(Row.phone_bidx.in_(list(digests)))
    if guardian_id is not None:
        wanted.append(Row.sibling_guardian_id == guardian_id)
    if student_id is not None:
        wanted.append(Row.student_id == student_id)
    if not wanted:
        return []
    stmt = select(Row.id).where(or_(*wanted)).order_by(Row.created_at, Row.id)
    return list(session.scalars(stmt))


def same_class(
    session: Session,
    academic_year_id: uuid.UUID,
    class_id: uuid.UUID,
    *,
    exclude: uuid.UUID | None = None,
) -> list[Row]:
    """Enquiries for the same class and year (name similarity is decided by the caller)."""
    stmt = select(Row).where(Row.academic_year_id == academic_year_id, Row.class_id == class_id)
    if exclude is not None:
        stmt = stmt.where(Row.id != exclude)
    return list(session.scalars(stmt.order_by(Row.created_at.desc(), Row.id).limit(2000)))


def phone_key_versions(session: Session) -> set[int]:
    stmt = select(Row.key_version).where(Row.phone_bidx.is_not(None)).distinct()
    return {int(v) for v in session.scalars(stmt)}


def report_rows(session: Session, academic_year_id: uuid.UUID | None) -> list[Row]:
    stmt = select(Row)
    if academic_year_id is not None:
        stmt = stmt.where(Row.academic_year_id == academic_year_id)
    return list(session.scalars(stmt.order_by(Row.created_at, Row.id).limit(REPORT_LIMIT)))


def admitted_students(
    session: Session, academic_year_id: uuid.UUID
) -> dict[uuid.UUID, set[uuid.UUID]]:
    """class id -> students admitted through an enquiry for that class in that year."""
    stmt = select(Row.class_id, Row.student_id).where(
        Row.academic_year_id == academic_year_id, Row.student_id.is_not(None)
    )
    out: dict[uuid.UUID, set[uuid.UUID]] = {}
    for class_id, student_id in session.execute(stmt):
        if student_id is not None:
            out.setdefault(class_id, set()).add(student_id)
    return out


def due_for_reminder(session: Session, day: dt.date) -> list[Row]:
    """Open enquiries whose follow-up date is today or earlier (the job decides per row)."""
    stmt = (
        select(Row)
        .where(
            Row.stage.not_in(CLOSED),
            Row.next_follow_up_on.is_not(None),
            Row.next_follow_up_on <= day,
        )
        .order_by(Row.next_follow_up_on, Row.id)
        .with_for_update(skip_locked=True)
    )
    return list(session.scalars(stmt))


def mark_reminded(session: Session, ids: Collection[uuid.UUID], day: dt.date) -> None:
    """Bookkeeping only: the version is not bumped (no one's edit is lost)."""
    if not ids:
        return
    session.execute(
        update(Row).where(Row.id.in_(list(ids))).values(last_reminded_on=day),
        execution_options={"synchronize_session": False},
    )


def _about(student_ids: Collection[uuid.UUID]) -> ColumnElement[bool]:
    """Enquiries of the given students: the one that led to the admission and the enquiries
    marked as duplicates of it (the same child)."""
    own = select(Row.id).where(Row.student_id.in_(list(student_ids)))
    return or_(
        func.coalesce(Row.student_id.in_(list(student_ids)), False),
        func.coalesce(Row.duplicate_of.in_(own), False),
    )


def about_students(
    session: Session, ids: Collection[uuid.UUID], student_ids: Collection[uuid.UUID]
) -> set[uuid.UUID]:
    """Which of the enquiries ``ids`` are about one of ``student_ids``."""
    if not ids or not student_ids:
        return set()
    return set(session.scalars(select(Row.id).where(Row.id.in_(list(ids)), _about(student_ids))))


def expired_unadmitted(
    session: Session, before: dt.date, limit: int, *, keep_students: Collection[uuid.UUID] = ()
) -> list[uuid.UUID]:
    """Enquiries without an admission whose season closed before ``before``, except those about
    ``keep_students`` (left out here, so they never fill a batch)."""
    stmt = (
        select(Row.id)
        .where(Row.season_closes_on < before, Row.student_id.is_(None))
        .where(*([not_(_about(keep_students))] if keep_students else []))
        .order_by(Row.season_closes_on, Row.id)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    return list(session.scalars(stmt))


def expired_admitted_contacts(
    session: Session, before: dt.date, limit: int, *, keep_students: Collection[uuid.UUID] = ()
) -> list[uuid.UUID]:
    """Admitted enquiries whose season closed before ``before`` and still hold contact fields,
    except those of ``keep_students``."""
    stmt = (
        select(Row.id)
        .where(
            Row.season_closes_on < before,
            Row.student_id.is_not(None),
            Row.contact_cleared_at.is_(None),
            Row.student_id.not_in(list(keep_students)),
        )
        .order_by(Row.season_closes_on, Row.id)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    return list(session.scalars(stmt))


def clear_contact(session: Session, ids: Collection[uuid.UUID], at: dt.datetime) -> int:
    """Drop the contact fields of admitted enquiries (the student's record holds them now)."""
    if not ids:
        return 0
    result = session.execute(
        update(Row)
        .where(Row.id.in_(list(ids)))
        .values(
            guardian_name_ciphertext=None,
            phone_ciphertext=None,
            phone_bidx=None,
            phone_last4=None,
            notes=None,
            whatsapp_agreed=False,
            whatsapp_agreed_at=None,
            whatsapp_agreed_by=None,
            appointment_at=None,
            appointment_kind=None,
            contact_cleared_at=at,
            version=Row.version + 1,
        ),
        execution_options={"synchronize_session": False},
    )
    session.execute(
        update(Event).where(Event.enquiry_id.in_(list(ids))).values(note=None),
        execution_options={"synchronize_session": False},
    )
    return int(result.rowcount or 0)  # type: ignore[attr-defined]


def delete_enquiries(session: Session, ids: Collection[uuid.UUID]) -> int:
    """Delete enquiries (their timeline follows by ON DELETE CASCADE)."""
    if not ids:
        return 0
    wanted = list(ids)
    session.execute(
        update(Row)
        .where(Row.duplicate_of.in_(wanted))
        .values(duplicate_of=None, version=Row.version + 1),
        execution_options={"synchronize_session": False},
    )
    session.execute(delete(Event).where(Event.enquiry_id.in_(wanted)))
    result = session.execute(delete(Row).where(Row.id.in_(wanted)))
    return int(result.rowcount or 0)  # type: ignore[attr-defined]


def event_counts(session: Session, ids: Collection[uuid.UUID]) -> dict[uuid.UUID, int]:
    """Timeline entries per enquiry (counted in SQL, every entry)."""
    if not ids:
        return {}
    stmt = (
        select(Event.enquiry_id, func.count())
        .where(Event.enquiry_id.in_(list(ids)))
        .group_by(Event.enquiry_id)
    )
    return {enquiry_id: int(n) for enquiry_id, n in session.execute(stmt)}


def stale_ciphertexts(session: Session, version: int, limit: int) -> list[Row]:
    """Rows whose contact ciphertexts (or phone index) are under another key version."""
    if limit <= 0:
        return []
    stmt = (
        select(Row)
        .where(
            Row.key_version != version,
            or_(Row.guardian_name_ciphertext.is_not(None), Row.phone_ciphertext.is_not(None)),
        )
        .order_by(Row.id)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    return list(session.scalars(stmt))


def key_census(session: Session) -> dict[int, int]:
    """``{key_version: rows}`` of rows still holding contact ciphertext."""
    stmt = (
        select(Row.key_version.cast(Integer), func.count())
        .where(or_(Row.guardian_name_ciphertext.is_not(None), Row.phone_ciphertext.is_not(None)))
        .group_by(Row.key_version)
    )
    return {int(v): int(n) for v, n in session.execute(stmt)}


def export_tables(session: Session) -> tuple[list[Row], RecordTable]:
    """Every enquiry (the caller decrypts and masks the contact fields) and the timeline."""
    rows = list(session.scalars(select(Row).order_by(Row.created_at, Row.id)))
    events = dump_table(
        session,
        Event.__table__,
        name="admission_enquiry_events",
        order_by=("created_at", "id"),
    )
    return rows, events


def open_for_member(session: Session, membership_id: uuid.UUID) -> int:
    stmt = (
        select(func.count())
        .select_from(Row)
        .where(and_(Row.assigned_membership_id == membership_id, Row.stage.not_in(CLOSED)))
    )
    return int(session.execute(stmt).scalar_one())


__all__ = [
    "SearchSpec",
    "about_students",
    "admitted_students",
    "clear_contact",
    "count",
    "current_tenant_id",
    "delete_enquiries",
    "due_for_reminder",
    "event_counts",
    "events_of",
    "expired_admitted_contacts",
    "expired_unadmitted",
    "export_tables",
    "get",
    "get_many",
    "insert",
    "insert_event",
    "key_census",
    "mark_reminded",
    "now",
    "open_for_member",
    "phone_key_versions",
    "report_rows",
    "same_class",
    "search",
    "set_values",
    "stale_ciphertexts",
    "subject_ids",
    "update_row",
    "with_phone",
]
