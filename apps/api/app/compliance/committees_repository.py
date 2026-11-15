"""Database access for the committees register (0123_committees; FC-05; ADR-0068).

Callers inside ``app.compliance`` only. Every function runs in a ``core.db.tenant_session``:
RLS limits each statement to that school. Rows are never deleted (only the offboarding purge
removes them): committees are dissolved, members leave, meetings logged by mistake are removed.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Collection, Mapping
from typing import Any, Final

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from app.compliance.committees_models import Committee, CommitteeMeeting, CommitteeMember
from app.core.record_tables import dump_table
from app.core.records import RecordTable

ACTIVE: Final = "active"
RECORDED: Final = "recorded"


def _insert[M: (Committee, CommitteeMember, CommitteeMeeting)](session: Session, row: M) -> M:
    session.add(row)
    session.flush()
    session.refresh(row)
    return row


def _update[M: (Committee, CommitteeMember, CommitteeMeeting)](
    session: Session, model: type[M], row: M, values: Mapping[str, Any], *, expected_version: int
) -> M | None:
    result = session.execute(
        update(model)
        .where(model.id == row.id, model.version == expected_version)
        .values({**values, "version": model.version + 1})
        .returning(model.id),
        execution_options={"synchronize_session": False},
    )
    if result.scalar_one_or_none() is None:
        return None
    session.expire(row)
    return session.get(model, row.id, populate_existing=True)


# --- committees ---------------------------------------------------------------------------------


def insert_committee(session: Session, **values: Any) -> Committee:
    return _insert(session, Committee(**values))


def get_committee(
    session: Session, committee_id: uuid.UUID, *, lock: bool = False
) -> Committee | None:
    stmt = select(Committee).where(Committee.id == committee_id)
    if lock:
        stmt = stmt.with_for_update()
    return session.scalars(stmt).one_or_none()


def committees(session: Session, *, include_dissolved: bool = False) -> list[Committee]:
    stmt = select(Committee)
    if not include_dissolved:
        stmt = stmt.where(Committee.status == ACTIVE)
    stmt = stmt.order_by(Committee.status, Committee.term_start.desc(), Committee.id)
    return list(session.scalars(stmt))


def active_of_kind(session: Session, kind: str) -> Committee | None:
    stmt = select(Committee).where(Committee.kind == kind, Committee.status == ACTIVE)
    return session.scalars(stmt).first()


def update_committee(
    session: Session, row: Committee, values: Mapping[str, Any], *, expected_version: int
) -> Committee | None:
    return _update(session, Committee, row, values, expected_version=expected_version)


def active_for_reminder(session: Session) -> list[Committee]:
    """Active committees, locked (the job decides which reminder is due)."""
    stmt = (
        select(Committee)
        .where(Committee.status == ACTIVE)
        .order_by(Committee.id)
        .with_for_update(skip_locked=True)
    )
    return list(session.scalars(stmt))


def mark_reminded(session: Session, committee_id: uuid.UUID, **values: Any) -> None:
    """Bookkeeping only (``term_reminded_*`` or ``meeting_reminded_*``): no version bump."""
    session.execute(
        update(Committee).where(Committee.id == committee_id).values(**values),
        execution_options={"synchronize_session": False},
    )


# --- members ------------------------------------------------------------------------------------


def insert_member(session: Session, **values: Any) -> CommitteeMember:
    return _insert(session, CommitteeMember(**values))


def get_member(
    session: Session, member_id: uuid.UUID, *, lock: bool = False
) -> CommitteeMember | None:
    stmt = select(CommitteeMember).where(CommitteeMember.id == member_id)
    if lock:
        stmt = stmt.with_for_update()
    return session.scalars(stmt).one_or_none()


def members(
    session: Session, committee_ids: Collection[uuid.UUID], *, active_only: bool = False
) -> list[CommitteeMember]:
    if not committee_ids:
        return []
    stmt = select(CommitteeMember).where(CommitteeMember.committee_id.in_(list(committee_ids)))
    if active_only:
        stmt = stmt.where(CommitteeMember.status == ACTIVE)
    stmt = stmt.order_by(
        CommitteeMember.status,
        CommitteeMember.from_on,
        CommitteeMember.created_at,
        CommitteeMember.id,
    )
    return list(session.scalars(stmt))


def active_seat(
    session: Session, committee_id: uuid.UUID, membership_id: uuid.UUID
) -> CommitteeMember | None:
    stmt = select(CommitteeMember).where(
        CommitteeMember.committee_id == committee_id,
        CommitteeMember.membership_id == membership_id,
        CommitteeMember.status == ACTIVE,
    )
    return session.scalars(stmt).first()


def seats_of_membership(session: Session, membership_id: uuid.UUID) -> list[CommitteeMember]:
    stmt = (
        select(CommitteeMember)
        .where(CommitteeMember.membership_id == membership_id)
        .order_by(CommitteeMember.from_on, CommitteeMember.id)
    )
    return list(session.scalars(stmt))


def update_member(
    session: Session, row: CommitteeMember, values: Mapping[str, Any], *, expected_version: int
) -> CommitteeMember | None:
    return _update(session, CommitteeMember, row, values, expected_version=expected_version)


# --- meetings -----------------------------------------------------------------------------------


def insert_meeting(session: Session, **values: Any) -> CommitteeMeeting:
    return _insert(session, CommitteeMeeting(**values))


def get_meeting(
    session: Session, meeting_id: uuid.UUID, *, lock: bool = False
) -> CommitteeMeeting | None:
    stmt = select(CommitteeMeeting).where(CommitteeMeeting.id == meeting_id)
    if lock:
        stmt = stmt.with_for_update()
    return session.scalars(stmt).one_or_none()


def meetings(session: Session, committee_id: uuid.UUID) -> list[CommitteeMeeting]:
    """Recorded meetings of one committee, newest first (removed ones left out)."""
    stmt = (
        select(CommitteeMeeting)
        .where(CommitteeMeeting.committee_id == committee_id, CommitteeMeeting.status == RECORDED)
        .order_by(CommitteeMeeting.held_on.desc(), CommitteeMeeting.created_at.desc())
    )
    return list(session.scalars(stmt))


def last_meetings(
    session: Session, committee_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, dt.date]:
    """Committee id -> the date of its latest recorded meeting (committees without one left
    out)."""
    if not committee_ids:
        return {}
    stmt = (
        select(CommitteeMeeting.committee_id, func.max(CommitteeMeeting.held_on))
        .where(
            CommitteeMeeting.committee_id.in_(list(committee_ids)),
            CommitteeMeeting.status == RECORDED,
        )
        .group_by(CommitteeMeeting.committee_id)
    )
    return {cid: held for cid, held in session.execute(stmt).all()}  # noqa: C416


def update_meeting(
    session: Session, row: CommitteeMeeting, values: Mapping[str, Any], *, expected_version: int
) -> CommitteeMeeting | None:
    return _update(session, CommitteeMeeting, row, values, expected_version=expected_version)


# --- key rotation ---------------------------------------------------------------------------------


def stale_phones(session: Session, version: int, limit: int) -> list[CommitteeMember]:
    stmt = (
        select(CommitteeMember)
        .where(CommitteeMember.phone_ciphertext.is_not(None))
        .where(or_(CommitteeMember.key_version.is_(None), CommitteeMember.key_version != version))
        .order_by(CommitteeMember.id)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    return list(session.scalars(stmt))


def stale_minutes(session: Session, version: int, limit: int) -> list[CommitteeMeeting]:
    stmt = (
        select(CommitteeMeeting)
        .where(CommitteeMeeting.minutes_ciphertext.is_not(None))
        .where(or_(CommitteeMeeting.key_version.is_(None), CommitteeMeeting.key_version != version))
        .order_by(CommitteeMeeting.id)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    return list(session.scalars(stmt))


def set_phone_ciphertext(session: Session, member_id: uuid.UUID, blob: bytes, version: int) -> None:
    session.execute(
        update(CommitteeMember)
        .where(CommitteeMember.id == member_id)
        .values(phone_ciphertext=blob, key_version=version),
        execution_options={"synchronize_session": False},
    )


def set_minutes_ciphertext(
    session: Session, meeting_id: uuid.UUID, blob: bytes, version: int
) -> None:
    session.execute(
        update(CommitteeMeeting)
        .where(CommitteeMeeting.id == meeting_id)
        .values(minutes_ciphertext=blob, key_version=version),
        execution_options={"synchronize_session": False},
    )


# --- export -------------------------------------------------------------------------------------


def all_members(session: Session) -> list[CommitteeMember]:
    return list(
        session.scalars(
            select(CommitteeMember).order_by(CommitteeMember.created_at, CommitteeMember.id)
        )
    )


def all_meetings(session: Session) -> list[CommitteeMeeting]:
    return list(
        session.scalars(
            select(CommitteeMeeting).order_by(CommitteeMeeting.created_at, CommitteeMeeting.id)
        )
    )


def export_committees(session: Session) -> RecordTable:
    return dump_table(
        session, Committee.__table__, name="committees", order_by=("created_at", "id")
    )


__all__ = [
    "ACTIVE",
    "RECORDED",
    "active_for_reminder",
    "active_of_kind",
    "active_seat",
    "all_meetings",
    "all_members",
    "committees",
    "export_committees",
    "get_committee",
    "get_meeting",
    "get_member",
    "insert_committee",
    "insert_meeting",
    "insert_member",
    "last_meetings",
    "mark_reminded",
    "meetings",
    "members",
    "seats_of_membership",
    "set_minutes_ciphertext",
    "set_phone_ciphertext",
    "stale_minutes",
    "stale_phones",
    "update_committee",
    "update_meeting",
    "update_member",
]
