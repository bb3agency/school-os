"""Database access for parent-teacher meetings (0122_ptm_pack; FR-PTM-001..FR-PTM-030).

Callers inside ``app.ptm`` only. Every function runs in a ``core.db.tenant_session``: RLS limits
each statement to that school.
"""

from __future__ import annotations

import uuid
from collections.abc import Collection, Mapping
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.core.record_tables import dump_table
from app.core.records import RecordTable
from app.ptm.models import PtmEvent, PtmSection, PtmSlot

# --- events ---------------------------------------------------------------------------------------


def insert_event(session: Session, **values: Any) -> PtmEvent:
    row = PtmEvent(**values)
    session.add(row)
    session.flush()
    session.refresh(row)
    return row


def get_event(
    session: Session, ptm_id: uuid.UUID, *, lock: bool = False, share: bool = False
) -> PtmEvent | None:
    """``lock``: for a change. ``share``: the meeting (and its slots, which change only under
    ``lock``) stays as read until the transaction ends."""
    stmt = select(PtmEvent).where(PtmEvent.id == ptm_id)
    if lock or share:
        stmt = stmt.with_for_update(read=share and not lock)
    return session.scalars(stmt, execution_options={"populate_existing": True}).one_or_none()


def events_of_year(session: Session, academic_year_id: uuid.UUID, limit: int) -> list[PtmEvent]:
    stmt = (
        select(PtmEvent)
        .where(PtmEvent.academic_year_id == academic_year_id)
        .order_by(PtmEvent.held_on.desc(), PtmEvent.id.desc())
        .limit(limit)
    )
    return list(session.scalars(stmt))


def update_event(
    session: Session, ptm_id: uuid.UUID, values: Mapping[str, Any], *, expected_version: int
) -> PtmEvent | None:
    result = session.execute(
        update(PtmEvent)
        .where(PtmEvent.id == ptm_id, PtmEvent.version == expected_version)
        .values({**values, "version": PtmEvent.version + 1})
        .returning(PtmEvent.id),
        execution_options={"synchronize_session": False},
    )
    if result.scalar_one_or_none() is None:
        return None
    return get_event(session, ptm_id)


# --- sections -------------------------------------------------------------------------------------


def sections_of(
    session: Session, ptm_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, list[uuid.UUID]]:
    """Section ids per meeting, in insertion order."""
    out: dict[uuid.UUID, list[uuid.UUID]] = {p: [] for p in ptm_ids}
    if not ptm_ids:
        return out
    stmt = (
        select(PtmSection.ptm_id, PtmSection.section_id)
        .where(PtmSection.ptm_id.in_(list(ptm_ids)))
        .order_by(PtmSection.created_at, PtmSection.id)
    )
    for ptm_id, section_id in session.execute(stmt):
        out.setdefault(ptm_id, []).append(section_id)
    return out


def insert_section(session: Session, **values: Any) -> None:
    session.add(PtmSection(**values))
    session.flush()


def delete_section(session: Session, ptm_id: uuid.UUID, section_id: uuid.UUID) -> None:
    session.execute(
        delete(PtmSlot).where(PtmSlot.ptm_id == ptm_id, PtmSlot.section_id == section_id)
    )
    session.execute(
        delete(PtmSection).where(PtmSection.ptm_id == ptm_id, PtmSection.section_id == section_id)
    )


# --- slots ----------------------------------------------------------------------------------------


def slots_of(
    session: Session,
    ptm_id: uuid.UUID,
    section_id: uuid.UUID | None = None,
    *,
    lock: bool = False,
) -> list[PtmSlot]:
    stmt = select(PtmSlot).where(PtmSlot.ptm_id == ptm_id)
    if section_id is not None:
        stmt = stmt.where(PtmSlot.section_id == section_id)
    if lock:
        stmt = stmt.with_for_update()
    stmt = stmt.order_by(PtmSlot.starts_at, PtmSlot.id)
    return list(session.scalars(stmt, execution_options={"populate_existing": True}))


def insert_slot(session: Session, **values: Any) -> None:
    session.add(PtmSlot(**values))


def update_slot(session: Session, slot_id: uuid.UUID, values: Mapping[str, Any]) -> None:
    session.execute(
        update(PtmSlot)
        .where(PtmSlot.id == slot_id)
        .values({**values, "version": PtmSlot.version + 1})
        .execution_options(synchronize_session=False)
    )


def get_slot(session: Session, slot_id: uuid.UUID) -> PtmSlot | None:
    stmt = select(PtmSlot).where(PtmSlot.id == slot_id)
    return session.scalars(stmt, execution_options={"populate_existing": True}).one_or_none()


def slot_ids_of(session: Session, ptm_id: uuid.UUID) -> list[uuid.UUID]:
    return list(session.scalars(select(PtmSlot.id).where(PtmSlot.ptm_id == ptm_id)))


def delete_slots(session: Session, slot_ids: Collection[uuid.UUID]) -> None:
    if slot_ids:
        session.execute(delete(PtmSlot).where(PtmSlot.id.in_(list(slot_ids))))


def slot_counts(
    session: Session, ptm_ids: Collection[uuid.UUID]
) -> dict[tuple[uuid.UUID, uuid.UUID], tuple[int, int, int]]:
    """(slots, came, did not come) per (meeting, section)."""
    if not ptm_ids:
        return {}
    stmt = (
        select(
            PtmSlot.ptm_id,
            PtmSlot.section_id,
            func.count(),
            func.count().filter(PtmSlot.attended.is_(True)),
            func.count().filter(PtmSlot.attended.is_(False)),
        )
        .where(PtmSlot.ptm_id.in_(list(ptm_ids)))
        .group_by(PtmSlot.ptm_id, PtmSlot.section_id)
    )
    return {(p, s): (int(n), int(y), int(no)) for p, s, n, y, no in session.execute(stmt)}


def slots_of_student(session: Session, student_id: uuid.UUID) -> list[tuple[PtmSlot, PtmEvent]]:
    stmt = (
        select(PtmSlot, PtmEvent)
        .join(PtmEvent, PtmEvent.id == PtmSlot.ptm_id)
        .where(PtmSlot.student_id == student_id)
        .order_by(PtmEvent.held_on, PtmEvent.id)
    )
    return [(s, e) for s, e in session.execute(stmt)]


def export_tables(session: Session) -> list[RecordTable]:
    return [
        dump_table(session, PtmEvent.__table__, name="ptm_events"),
        dump_table(session, PtmSection.__table__, name="ptm_sections"),
        dump_table(session, PtmSlot.__table__, name="ptm_slots"),
    ]


__all__ = [
    "delete_section",
    "delete_slots",
    "events_of_year",
    "export_tables",
    "get_event",
    "get_slot",
    "insert_event",
    "insert_section",
    "insert_slot",
    "sections_of",
    "slot_counts",
    "slot_ids_of",
    "slots_of",
    "slots_of_student",
    "update_event",
    "update_slot",
]
