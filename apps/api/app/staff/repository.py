"""Database access for the staff register (0124_staff_register; ADR-0067).

Callers inside ``app.staff`` only. Every function runs in a ``core.db.tenant_session``: RLS
limits each statement to that school. Register rows are never deleted by the app (only by the
offboarding purge); verifications are deleted by their retention job.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Collection, Mapping
from typing import Any

from sqlalchemy import Date, cast, delete, func, or_, select, text, update
from sqlalchemy.orm import Session

from app.core.ids import new_id
from app.core.record_tables import dump_table
from app.core.records import RecordTable
from app.staff.models import StaffMember, StaffTraining, StaffTrainingAttendee, StaffVerification

RECORDED = "recorded"
REMOVED = "removed"


def current_tenant_id(session: Session) -> uuid.UUID:
    value: object = session.execute(text("SELECT core.current_tenant()")).scalar_one()
    if value is None:
        raise RuntimeError("staff repository used outside tenant_session")
    return uuid.UUID(str(value))


def _insert[R: (StaffMember, StaffVerification, StaffTraining)](session: Session, row: R) -> R:
    session.add(row)
    session.flush()
    session.refresh(row)
    return row


def _update[R: (StaffMember, StaffVerification, StaffTraining)](
    session: Session, model: type[R], row: R, values: Mapping[str, Any], expected: int
) -> bool:
    result = session.execute(
        update(model)
        .where(model.id == row.id, model.version == expected)
        .values({**values, "version": model.version + 1})
        .returning(model.id),
        execution_options={"synchronize_session": False},
    )
    if result.scalar_one_or_none() is None:
        return False
    session.expire(row)
    return True


# --- members ------------------------------------------------------------------------------------


def insert_member(session: Session, **values: Any) -> StaffMember:
    return _insert(session, StaffMember(**values))


def get_member(session: Session, staff_id: uuid.UUID, *, lock: bool = False) -> StaffMember | None:
    stmt = select(StaffMember).where(StaffMember.id == staff_id)
    if lock:
        stmt = stmt.with_for_update()
    return session.scalars(stmt).one_or_none()


def members(session: Session, *, limit: int, today: dt.date) -> list[StaffMember]:
    """Working people first (no leaving date, or one after ``today``), then by name."""
    stmt = (
        select(StaffMember)
        .order_by(
            func.coalesce(StaffMember.left_on <= today, False),
            func.lower(StaffMember.full_name),
            StaffMember.id,
        )
        .limit(limit)
    )
    return list(session.scalars(stmt))


def _working_now(today: dt.date) -> Any:
    """No leaving date, or one after ``today`` (service ``_working``)."""
    return or_(StaffMember.left_on.is_(None), StaffMember.left_on > today)


def member_counts(session: Session, *, today: dt.date) -> tuple[int, int]:
    """(working, left) of the whole register, not of a listed page (FR-QA5-169)."""
    working = func.count().filter(_working_now(today))
    row = session.execute(select(func.count(), working).select_from(StaffMember)).one()
    total, now = int(row[0]), int(row[1])
    return now, total - now


def working_members(session: Session, *, today: dt.date) -> list[StaffMember]:
    """Everybody working today, by name: counts and the safety list are never cut at the
    register's list limit (FR-QA5-169)."""
    stmt = (
        select(StaffMember)
        .where(_working_now(today))
        .order_by(func.lower(StaffMember.full_name), StaffMember.id)
    )
    return list(session.scalars(stmt))


def members_by_ids(session: Session, ids: Collection[uuid.UUID]) -> dict[uuid.UUID, StaffMember]:
    if not ids:
        return {}
    rows = session.scalars(select(StaffMember).where(StaffMember.id.in_(list(ids))))
    return {r.id: r for r in rows}


def member_for_membership(session: Session, membership_id: uuid.UUID) -> StaffMember | None:
    stmt = select(StaffMember).where(StaffMember.membership_id == membership_id)
    return session.scalars(stmt).one_or_none()


def update_member(
    session: Session, row: StaffMember, values: Mapping[str, Any], *, expected_version: int
) -> StaffMember | None:
    if not _update(session, StaffMember, row, values, expected_version):
        return None
    return get_member(session, row.id)


def stale_phones(session: Session, key_version: int, limit: int) -> list[StaffMember]:
    if limit <= 0:
        return []
    stmt = (
        select(StaffMember)
        .where(StaffMember.phone_ciphertext.is_not(None), StaffMember.key_version != key_version)
        .order_by(StaffMember.id)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    return list(session.scalars(stmt))


def set_phone_ciphertext(
    session: Session, staff_id: uuid.UUID, blob: bytes, key_version: int
) -> None:
    session.execute(
        update(StaffMember)
        .where(StaffMember.id == staff_id)
        .values(phone_ciphertext=blob, key_version=key_version)
        .execution_options(synchronize_session=False)
    )


# --- verifications ------------------------------------------------------------------------------


def insert_verification(session: Session, **values: Any) -> StaffVerification:
    return _insert(session, StaffVerification(**values))


def get_verification(
    session: Session, verification_id: uuid.UUID, *, lock: bool = False
) -> StaffVerification | None:
    stmt = select(StaffVerification).where(StaffVerification.id == verification_id)
    if lock:
        stmt = stmt.with_for_update()
    return session.scalars(stmt).one_or_none()


def verifications(
    session: Session, staff_ids: Collection[uuid.UUID] | None = None
) -> list[StaffVerification]:
    """Newest first (received, else requested, else recorded)."""
    stmt = select(StaffVerification)
    if staff_ids is not None:
        if not staff_ids:
            return []
        stmt = stmt.where(StaffVerification.staff_id.in_(list(staff_ids)))
    # Recorded = the IST date it was entered; without it an undated row sorted first (NULLs
    # come first in a descending order) and hid every newer result (A1-10).
    recorded = cast(func.timezone("Asia/Kolkata", StaffVerification.created_at), Date)
    stmt = stmt.order_by(
        func.coalesce(
            StaffVerification.received_on, StaffVerification.requested_on, recorded
        ).desc(),
        StaffVerification.created_at.desc(),
        StaffVerification.id,
    )
    return list(session.scalars(stmt))


def update_verification(
    session: Session,
    row: StaffVerification,
    values: Mapping[str, Any],
    *,
    expected_version: int,
) -> StaffVerification | None:
    if not _update(session, StaffVerification, row, values, expected_version):
        return None
    return get_verification(session, row.id)


def dated_verifications(session: Session, *, lock: bool = False) -> list[StaffVerification]:
    """Verifications with a re-verification date (reminders)."""
    stmt = select(StaffVerification).where(StaffVerification.valid_until.is_not(None))
    stmt = stmt.order_by(StaffVerification.valid_until, StaffVerification.id)
    if lock:
        stmt = stmt.with_for_update(skip_locked=True)
    return list(session.scalars(stmt))


def mark_reminded(session: Session, verification_id: uuid.UUID, lead: int, on: dt.date) -> None:
    session.execute(
        update(StaffVerification)
        .where(StaffVerification.id == verification_id)
        .values(last_reminded_lead=lead, last_reminded_on=on)
        .execution_options(synchronize_session=False)
    )


def left_before(session: Session, day: dt.date) -> list[uuid.UUID]:
    """People who left before ``day`` and still have verification records."""
    stmt = (
        select(StaffMember.id)
        .where(StaffMember.left_on.is_not(None), StaffMember.left_on < day)
        .where(
            select(StaffVerification.id)
            .where(StaffVerification.staff_id == StaffMember.id)
            .exists()
        )
    )
    return list(session.scalars(stmt))


def delete_verifications_of(session: Session, staff_ids: Collection[uuid.UUID]) -> int:
    if not staff_ids:
        return 0
    result = session.execute(
        delete(StaffVerification).where(StaffVerification.staff_id.in_(list(staff_ids))),
        execution_options={"synchronize_session": False},
    )
    return int(getattr(result, "rowcount", 0) or 0)


# --- trainings ----------------------------------------------------------------------------------


def insert_training(session: Session, **values: Any) -> StaffTraining:
    return _insert(session, StaffTraining(**values))


def get_training(
    session: Session, training_id: uuid.UUID, *, lock: bool = False
) -> StaffTraining | None:
    stmt = select(StaffTraining).where(StaffTraining.id == training_id)
    if lock:
        stmt = stmt.with_for_update()
    return session.scalars(stmt).one_or_none()


def trainings(
    session: Session, *, since: dt.date | None = None, recorded_only: bool = False, limit: int
) -> list[StaffTraining]:
    stmt = select(StaffTraining)
    if recorded_only:
        stmt = stmt.where(StaffTraining.status == RECORDED)
    if since is not None:
        stmt = stmt.where(StaffTraining.held_on >= since)
    stmt = stmt.order_by(StaffTraining.held_on.desc(), StaffTraining.created_at.desc())
    return list(session.scalars(stmt.limit(limit)))


def update_training(
    session: Session, row: StaffTraining, values: Mapping[str, Any], *, expected_version: int
) -> StaffTraining | None:
    if not _update(session, StaffTraining, row, values, expected_version):
        return None
    return get_training(session, row.id)


def touch_training(session: Session, row: StaffTraining, *, expected_version: int) -> bool:
    return _update(session, StaffTraining, row, {}, expected_version)


def attendees(
    session: Session, training_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, list[uuid.UUID]]:
    if not training_ids:
        return {}
    rows = session.execute(
        select(StaffTrainingAttendee.training_id, StaffTrainingAttendee.staff_id)
        .where(StaffTrainingAttendee.training_id.in_(list(training_ids)))
        .order_by(StaffTrainingAttendee.created_at, StaffTrainingAttendee.id)
    )
    out: dict[uuid.UUID, list[uuid.UUID]] = {t: [] for t in training_ids}
    for training_id, staff_id in rows:
        out[training_id].append(staff_id)
    return out


def set_attendees(
    session: Session,
    tenant_id: uuid.UUID,
    training_id: uuid.UUID,
    staff_ids: Collection[uuid.UUID],
) -> tuple[int, int]:
    """Replace the attendance of one training; returns ``(added, removed)``."""
    current = set(attendees(session, [training_id]).get(training_id, []))
    wanted = set(staff_ids)
    gone = current - wanted
    if gone:
        session.execute(
            delete(StaffTrainingAttendee).where(
                StaffTrainingAttendee.training_id == training_id,
                StaffTrainingAttendee.staff_id.in_(list(gone)),
            ),
            execution_options={"synchronize_session": False},
        )
    new = [s for s in staff_ids if s in wanted - current]
    for staff_id in dict.fromkeys(new):
        session.add(
            StaffTrainingAttendee(
                id=new_id(), tenant_id=tenant_id, training_id=training_id, staff_id=staff_id
            )
        )
    session.flush()
    return len(set(new)), len(gone)


def trainings_of(session: Session, staff_id: uuid.UUID) -> list[StaffTraining]:
    stmt = (
        select(StaffTraining)
        .join(StaffTrainingAttendee, StaffTrainingAttendee.training_id == StaffTraining.id)
        .where(StaffTrainingAttendee.staff_id == staff_id, StaffTraining.status == RECORDED)
        .order_by(StaffTraining.held_on, StaffTraining.id)
    )
    return list(session.scalars(stmt))


def briefed_without_login(session: Session, policy_id: uuid.UUID, since: dt.date) -> int:
    """Distinct register people without a login who attended a recorded briefing on the policy
    held on or after ``since`` and still work at the school."""
    stmt = (
        select(func.count(func.distinct(StaffTrainingAttendee.staff_id)))
        .join(StaffTraining, StaffTraining.id == StaffTrainingAttendee.training_id)
        .join(StaffMember, StaffMember.id == StaffTrainingAttendee.staff_id)
        .where(
            StaffTraining.policy_id == policy_id,
            StaffTraining.status == RECORDED,
            StaffTraining.held_on >= since,
            StaffMember.membership_id.is_(None),
            StaffMember.left_on.is_(None),
        )
    )
    return int(session.scalar(stmt) or 0)


# --- export -------------------------------------------------------------------------------------


def export_tables(session: Session) -> list[RecordTable]:
    """Trainings and attendance as stored (no personal data beyond register ids)."""
    return [
        dump_table(session, StaffTraining.__table__, name="staff_trainings"),
        dump_table(session, StaffTrainingAttendee.__table__, name="staff_training_attendees"),
    ]


def all_members(session: Session) -> list[StaffMember]:
    return list(session.scalars(select(StaffMember).order_by(StaffMember.created_at)))


__all__ = [
    "RECORDED",
    "REMOVED",
    "all_members",
    "attendees",
    "briefed_without_login",
    "current_tenant_id",
    "dated_verifications",
    "delete_verifications_of",
    "export_tables",
    "get_member",
    "get_training",
    "get_verification",
    "insert_member",
    "insert_training",
    "insert_verification",
    "left_before",
    "mark_reminded",
    "member_for_membership",
    "members",
    "members_by_ids",
    "set_attendees",
    "set_phone_ciphertext",
    "stale_phones",
    "touch_training",
    "trainings",
    "trainings_of",
    "update_member",
    "update_training",
    "update_verification",
]
