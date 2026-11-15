"""Database access for the referral register (0110_wellbeing; ADR-0062).

Callers inside ``app.wellbeing`` only. Every function runs in a ``core.db.tenant_session``: RLS
limits each statement to that school. Rows are deleted only by retention and the offboarding
purge.
"""

from __future__ import annotations

import uuid
from collections.abc import Collection, Mapping
from typing import Any

from sqlalchemy import delete, select, text, update
from sqlalchemy.orm import Session

from app.core.record_tables import dump_table
from app.core.records import RecordTable
from app.wellbeing.models import Referral, ReferralSettings


def current_tenant_id(session: Session) -> uuid.UUID:
    value: object = session.execute(text("SELECT core.current_tenant()")).scalar_one()
    if value is None:
        raise RuntimeError("wellbeing repository used outside tenant_session")
    return uuid.UUID(str(value))


# --- settings -----------------------------------------------------------------------------------


def get_settings(session: Session, *, lock: bool = False) -> ReferralSettings | None:
    stmt = select(ReferralSettings)
    if lock:
        stmt = stmt.with_for_update()
    return session.scalars(stmt).one_or_none()


def insert_settings(session: Session, **values: Any) -> ReferralSettings:
    row = ReferralSettings(**values)
    session.add(row)
    session.flush()
    session.refresh(row)
    return row


def update_settings(
    session: Session, row: ReferralSettings, values: Mapping[str, Any], *, expected_version: int
) -> ReferralSettings | None:
    result = session.execute(
        update(ReferralSettings)
        .where(ReferralSettings.id == row.id, ReferralSettings.version == expected_version)
        .values({**values, "version": ReferralSettings.version + 1})
        .returning(ReferralSettings.id),
        execution_options={"synchronize_session": False},
    )
    if result.scalar_one_or_none() is None:
        return None
    session.expire(row)
    return get_settings(session)


# --- referrals ----------------------------------------------------------------------------------


def insert_referral(session: Session, **values: Any) -> Referral:
    row = Referral(**values)
    session.add(row)
    session.flush()
    session.refresh(row)
    return row


def get_referral(
    session: Session, referral_id: uuid.UUID, *, lock: bool = False
) -> Referral | None:
    stmt = select(Referral).where(Referral.id == referral_id)
    if lock:
        stmt = stmt.with_for_update()
    return session.scalars(stmt).one_or_none()


def referrals(
    session: Session,
    *,
    open_only: bool = False,
    student_id: uuid.UUID | None = None,
    limit: int = 200,
) -> list[Referral]:
    """Newest first; ``open_only`` leaves closed ones out."""
    stmt = select(Referral)
    if open_only:
        stmt = stmt.where(Referral.status != "closed")
    if student_id is not None:
        stmt = stmt.where(Referral.student_id == student_id)
    stmt = stmt.order_by(Referral.referred_on.desc(), Referral.created_at.desc(), Referral.id)
    return list(session.scalars(stmt.limit(limit)))


def referrals_of(session: Session, student_id: uuid.UUID) -> list[Referral]:
    stmt = (
        select(Referral)
        .where(Referral.student_id == student_id)
        .order_by(Referral.referred_on, Referral.id)
    )
    return list(session.scalars(stmt))


def student_ids(session: Session) -> list[uuid.UUID]:
    """Every student who has a referral (retention)."""
    return list(session.scalars(select(Referral.student_id).distinct()))


def update_referral(
    session: Session, row: Referral, values: Mapping[str, Any], *, expected_version: int
) -> Referral | None:
    result = session.execute(
        update(Referral)
        .where(Referral.id == row.id, Referral.version == expected_version)
        .values({**values, "version": Referral.version + 1})
        .returning(Referral.id),
        execution_options={"synchronize_session": False},
    )
    if result.scalar_one_or_none() is None:
        return None
    session.expire(row)
    return get_referral(session, row.id)


def delete_for_students(session: Session, ids: Collection[uuid.UUID]) -> int:
    if not ids:
        return 0
    result = session.execute(
        delete(Referral).where(Referral.student_id.in_(list(ids))),
        execution_options={"synchronize_session": False},
    )
    return int(getattr(result, "rowcount", 0) or 0)


def stale_notes(session: Session, key_version: int, limit: int) -> list[Referral]:
    if limit <= 0:
        return []
    stmt = (
        select(Referral)
        .where(Referral.note_ciphertext.is_not(None), Referral.key_version != key_version)
        .order_by(Referral.id)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    return list(session.scalars(stmt))


def set_note_ciphertext(
    session: Session, referral_id: uuid.UUID, blob: bytes, key_version: int
) -> None:
    session.execute(
        update(Referral)
        .where(Referral.id == referral_id)
        .values(note_ciphertext=blob, key_version=key_version)
        .execution_options(synchronize_session=False)
    )


def all_referrals(session: Session) -> list[Referral]:
    return list(session.scalars(select(Referral).order_by(Referral.created_at, Referral.id)))


def export_settings(session: Session) -> RecordTable:
    return dump_table(session, ReferralSettings.__table__, name="wellbeing_referral_settings")


__all__ = [
    "all_referrals",
    "current_tenant_id",
    "delete_for_students",
    "export_settings",
    "get_referral",
    "get_settings",
    "insert_referral",
    "insert_settings",
    "referrals",
    "referrals_of",
    "set_note_ciphertext",
    "stale_notes",
    "student_ids",
    "update_referral",
    "update_settings",
]
