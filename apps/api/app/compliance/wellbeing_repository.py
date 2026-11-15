"""Database access for the student wellbeing guidelines records (0116_wellbeing; FR-WEL-001..030).

Callers inside ``app.compliance`` only. Every function runs in a ``core.db.tenant_session``: RLS
limits each statement to that school. Services and sessions are never deleted (only the
offboarding purge removes rows); attendees are insert-only; confirmations append-only.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Collection, Mapping
from typing import Any, Final

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.compliance.wellbeing_models import WellbeingConfirmation as Confirmation
from app.compliance.wellbeing_models import WellbeingProfile as Profile
from app.compliance.wellbeing_models import WellbeingService as Service
from app.compliance.wellbeing_models import WellbeingSession as TrainingSession
from app.compliance.wellbeing_models import WellbeingSessionAttendee as Attendee
from app.core.record_tables import dump_table
from app.core.records import RecordTable

ACTIVE: Final = "active"
RECORDED: Final = "recorded"
LOG_LIMIT: Final = 200


def _insert[M: (Profile, Service, TrainingSession, Attendee, Confirmation)](
    session: Session, row: M
) -> M:
    session.add(row)
    session.flush()
    session.refresh(row)
    return row


def _versioned_update[M: (Profile, Service, TrainingSession)](
    session: Session, model: type[M], row_id: uuid.UUID, values: Mapping[str, Any], version: int
) -> bool:
    result = session.execute(
        update(model)
        .where(model.id == row_id, model.version == version)
        .values({**values, "version": model.version + 1})
        .returning(model.id),
        execution_options={"synchronize_session": False},
    )
    return result.scalar_one_or_none() is not None


# --- profile ------------------------------------------------------------------------------------


def get_profile(session: Session, *, lock: bool = False) -> Profile | None:
    stmt = select(Profile)
    if lock:
        stmt = stmt.with_for_update()
    return session.scalars(stmt).one_or_none()


def insert_profile(session: Session, **values: Any) -> Profile:
    return _insert(session, Profile(**values))


def update_profile(
    session: Session, row: Profile, values: Mapping[str, Any], *, expected_version: int
) -> Profile | None:
    if not _versioned_update(session, Profile, row.id, values, expected_version):
        return None
    session.expire(row)
    return get_profile(session)


# --- services -----------------------------------------------------------------------------------


def insert_service(session: Session, **values: Any) -> Service:
    return _insert(session, Service(**values))


def get_service(session: Session, service_id: uuid.UUID, *, lock: bool = False) -> Service | None:
    stmt = select(Service).where(Service.id == service_id)
    if lock:
        stmt = stmt.with_for_update()
    return session.scalars(stmt).one_or_none()


def services(session: Session, *, active_only: bool = True) -> list[Service]:
    stmt = select(Service)
    if active_only:
        stmt = stmt.where(Service.status == ACTIVE)
    return list(session.scalars(stmt.order_by(Service.kind, Service.name, Service.id)))


def services_by_id(session: Session, ids: Collection[uuid.UUID]) -> dict[uuid.UUID, Service]:
    if not ids:
        return {}
    stmt = select(Service).where(Service.id.in_(list(ids)))
    return {s.id: s for s in session.scalars(stmt)}


def update_service(
    session: Session, row: Service, values: Mapping[str, Any], *, expected_version: int
) -> Service | None:
    if not _versioned_update(session, Service, row.id, values, expected_version):
        return None
    session.expire(row)
    return get_service(session, row.id)


# --- sessions -----------------------------------------------------------------------------------


def insert_session(session: Session, **values: Any) -> TrainingSession:
    return _insert(session, TrainingSession(**values))


def get_session(
    session: Session, session_id: uuid.UUID, *, lock: bool = False
) -> TrainingSession | None:
    stmt = select(TrainingSession).where(TrainingSession.id == session_id)
    if lock:
        stmt = stmt.with_for_update()
    return session.scalars(stmt).one_or_none()


def sessions(
    session: Session, *, audience: str | None = None, limit: int = LOG_LIMIT
) -> list[TrainingSession]:
    """Recorded sessions, newest first (removed ones left out)."""
    stmt = select(TrainingSession).where(TrainingSession.status == RECORDED)
    if audience is not None:
        stmt = stmt.where(TrainingSession.audience == audience)
    stmt = stmt.order_by(
        TrainingSession.held_on.desc(), TrainingSession.created_at.desc(), TrainingSession.id
    ).limit(limit)
    return list(session.scalars(stmt))


def sessions_since(session: Session, since: dt.date) -> list[TrainingSession]:
    stmt = (
        select(TrainingSession)
        .where(TrainingSession.status == RECORDED, TrainingSession.held_on >= since)
        .order_by(TrainingSession.held_on.desc(), TrainingSession.id)
    )
    return list(session.scalars(stmt))


def latest_staff_session(session: Session, *, lock: bool = False) -> TrainingSession | None:
    stmt = (
        select(TrainingSession)
        .where(TrainingSession.status == RECORDED, TrainingSession.audience == "staff")
        .order_by(
            TrainingSession.held_on.desc(), TrainingSession.created_at.desc(), TrainingSession.id
        )
        .limit(1)
    )
    if lock:
        stmt = stmt.with_for_update(skip_locked=True)
    return session.scalars(stmt).one_or_none()


def update_session(
    session: Session, row: TrainingSession, values: Mapping[str, Any], *, expected_version: int
) -> TrainingSession | None:
    if not _versioned_update(session, TrainingSession, row.id, values, expected_version):
        return None
    session.expire(row)
    return get_session(session, row.id)


def mark_session_reminded(session: Session, session_id: uuid.UUID, lead: int, day: dt.date) -> None:
    """Bookkeeping only: the version is not bumped."""
    session.execute(
        update(TrainingSession)
        .where(TrainingSession.id == session_id)
        .values(last_reminded_lead=lead, last_reminded_on=day),
        execution_options={"synchronize_session": False},
    )


def insert_attendees(
    session: Session, tenant_id: uuid.UUID, session_id: uuid.UUID, ids: Collection[uuid.UUID]
) -> None:
    for membership_id in dict.fromkeys(ids):
        session.add(
            Attendee(
                id=uuid.uuid4(),
                tenant_id=tenant_id,
                session_id=session_id,
                membership_id=membership_id,
            )
        )
    session.flush()


def attendees_of(
    session: Session, session_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, list[uuid.UUID]]:
    out: dict[uuid.UUID, list[uuid.UUID]] = {s: [] for s in session_ids}
    if not session_ids:
        return out
    stmt = (
        select(Attendee)
        .where(Attendee.session_id.in_(list(session_ids)))
        .order_by(Attendee.created_at, Attendee.id)
    )
    for row in session.scalars(stmt):
        out.setdefault(row.session_id, []).append(row.membership_id)
    return out


def sessions_of_member(session: Session, membership_id: uuid.UUID) -> list[TrainingSession]:
    """Recorded staff sessions the member attended, oldest first (access report)."""
    stmt = (
        select(TrainingSession)
        .join(Attendee, Attendee.session_id == TrainingSession.id)
        .where(Attendee.membership_id == membership_id, TrainingSession.status == RECORDED)
        .order_by(TrainingSession.held_on, TrainingSession.id)
    )
    return list(session.scalars(stmt))


# --- confirmations ------------------------------------------------------------------------------


def insert_confirmation(session: Session, **values: Any) -> Confirmation:
    return _insert(session, Confirmation(**values))


def latest_confirmations(session: Session) -> dict[str, Confirmation]:
    """The latest confirmation of each duty."""
    stmt = select(Confirmation).order_by(
        Confirmation.duty,
        Confirmation.confirmed_on.desc(),
        Confirmation.created_at.desc(),
        Confirmation.id,
    )
    out: dict[str, Confirmation] = {}
    for row in session.scalars(stmt):
        out.setdefault(row.duty, row)
    return out


def confirmations(session: Session, *, limit: int = LOG_LIMIT) -> list[Confirmation]:
    stmt = (
        select(Confirmation)
        .order_by(Confirmation.confirmed_on.desc(), Confirmation.created_at.desc(), Confirmation.id)
        .limit(limit)
    )
    return list(session.scalars(stmt))


# --- export -------------------------------------------------------------------------------------


def export_tables(session: Session) -> list[RecordTable]:
    """The school's wellbeing records for its full data export (FR-WEL-028)."""
    return [
        dump_table(session, Profile.__table__, name="wellbeing_profile"),
        dump_table(
            session, Service.__table__, name="wellbeing_services", order_by=("created_at", "id")
        ),
        dump_table(
            session,
            TrainingSession.__table__,
            name="wellbeing_sessions",
            order_by=("created_at", "id"),
        ),
        dump_table(
            session,
            Attendee.__table__,
            name="wellbeing_session_attendees",
            order_by=("created_at", "id"),
        ),
        dump_table(
            session,
            Confirmation.__table__,
            name="wellbeing_confirmations",
            order_by=("created_at", "id"),
        ),
    ]


__all__ = [
    "ACTIVE",
    "RECORDED",
    "attendees_of",
    "confirmations",
    "export_tables",
    "get_profile",
    "get_service",
    "get_session",
    "insert_attendees",
    "insert_confirmation",
    "insert_profile",
    "insert_service",
    "insert_session",
    "latest_confirmations",
    "latest_staff_session",
    "mark_session_reminded",
    "services",
    "services_by_id",
    "sessions",
    "sessions_of_member",
    "sessions_since",
    "update_profile",
    "update_service",
    "update_session",
]
