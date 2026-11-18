"""Database access for holistic progress cards (0121_hpc_cards; ADR-0066).

Callers inside ``app.hpc`` only. Every function runs in a ``core.db.tenant_session``: RLS limits
each statement to that school and ``tenant_id`` is taken from the session's context.
"""

from __future__ import annotations

import uuid
from collections.abc import Collection, Mapping
from typing import Any

from sqlalchemy import delete, or_, select, text, update
from sqlalchemy.orm import Session

from app.core.ids import new_id
from app.core.record_tables import dump_table
from app.core.records import RecordTable
from app.hpc.models import HpcBatch, HpcCard, HpcClassFormat, HpcEntry

_FRESH = {"populate_existing": True}
_RETURNING = {"populate_existing": True, "synchronize_session": False}


def current_tenant_id(session: Session) -> uuid.UUID:
    value: object = session.execute(text("SELECT core.current_tenant()")).scalar_one()
    if value is None:
        raise RuntimeError("hpc repository used outside tenant_session")
    return uuid.UUID(str(value))


def _insert(session: Session, model: Any, values: Mapping[str, Any]) -> Any:
    row = model(tenant_id=current_tenant_id(session), id=new_id(), **values)
    session.add(row)
    session.flush()
    session.refresh(row)
    return row


# --- class formats -------------------------------------------------------------------------------


def class_formats(session: Session, academic_year_id: uuid.UUID) -> list[HpcClassFormat]:
    return list(
        session.scalars(
            select(HpcClassFormat)
            .where(HpcClassFormat.academic_year_id == academic_year_id)
            .order_by(HpcClassFormat.class_id)
        )
    )


def class_format(
    session: Session, academic_year_id: uuid.UUID, class_id: uuid.UUID, *, lock: bool = False
) -> HpcClassFormat | None:
    stmt = select(HpcClassFormat).where(
        HpcClassFormat.academic_year_id == academic_year_id, HpcClassFormat.class_id == class_id
    )
    if lock:
        stmt = stmt.with_for_update()
    return session.scalars(stmt, execution_options=_FRESH).one_or_none()


def insert_class_format(session: Session, values: Mapping[str, Any]) -> HpcClassFormat:
    row: HpcClassFormat = _insert(session, HpcClassFormat, values)
    return row


def update_class_format(
    session: Session, row_id: uuid.UUID, values: Mapping[str, Any]
) -> HpcClassFormat:
    return session.scalars(
        update(HpcClassFormat)
        .where(HpcClassFormat.id == row_id)
        .values(**values, version=HpcClassFormat.version + 1)
        .returning(HpcClassFormat),
        execution_options=_RETURNING,
    ).one()


# --- entries -------------------------------------------------------------------------------------


def entries_for(
    session: Session,
    academic_year_id: uuid.UUID,
    student_ids: Collection[uuid.UUID],
    term: str,
    *,
    part: str | None = None,
    domain_key: str | None = None,
    lock: bool = False,
) -> list[HpcEntry]:
    if not student_ids:
        return []
    stmt = select(HpcEntry).where(
        HpcEntry.academic_year_id == academic_year_id,
        HpcEntry.student_id.in_(list(student_ids)),
        HpcEntry.term == term,
    )
    if part is not None:
        stmt = stmt.where(HpcEntry.part == part)
    if domain_key is not None:
        stmt = stmt.where(HpcEntry.domain_key == domain_key)
    if lock:
        stmt = stmt.with_for_update()
    return list(session.scalars(stmt.order_by(HpcEntry.id), execution_options=_FRESH))


def insert_entry(session: Session, values: Mapping[str, Any]) -> HpcEntry:
    row: HpcEntry = _insert(session, HpcEntry, values)
    return row


def update_entry(session: Session, row_id: uuid.UUID, values: Mapping[str, Any]) -> HpcEntry:
    return session.scalars(
        update(HpcEntry)
        .where(HpcEntry.id == row_id)
        .values(**values, version=HpcEntry.version + 1)
        .returning(HpcEntry),
        execution_options=_RETURNING,
    ).one()


def delete_entry(session: Session, row_id: uuid.UUID) -> None:
    session.execute(delete(HpcEntry).where(HpcEntry.id == row_id))


def entries_of_format_exist(
    session: Session,
    academic_year_id: uuid.UUID,
    student_ids: Collection[uuid.UUID],
    format_key: str,
    section_ids: Collection[uuid.UUID] = (),
) -> bool:
    """Entries of ``format_key`` in the year keyed in one of ``section_ids`` (students who
    have left included) or for one of ``student_ids`` (FR-HPC-004)."""
    if not student_ids and not section_ids:
        return False
    found = session.scalars(
        select(HpcEntry.id)
        .where(
            HpcEntry.academic_year_id == academic_year_id,
            or_(
                HpcEntry.student_id.in_(list(student_ids)),
                HpcEntry.section_id.in_(list(section_ids)),
            ),
            HpcEntry.format_key == format_key,
        )
        .limit(1)
    ).first()
    return found is not None


def entries_of_student(session: Session, student_id: uuid.UUID, limit: int) -> list[HpcEntry]:
    return list(
        session.scalars(
            select(HpcEntry)
            .where(HpcEntry.student_id == student_id)
            .order_by(
                HpcEntry.academic_year_id,
                HpcEntry.term,
                HpcEntry.part,
                HpcEntry.domain_key,
                HpcEntry.item_key,
            )
            .limit(limit)
        )
    )


# --- batches and cards ---------------------------------------------------------------------------


def batch_for(
    session: Session,
    academic_year_id: uuid.UUID,
    section_id: uuid.UUID,
    term: str,
    *,
    lock: bool = False,
) -> HpcBatch | None:
    stmt = select(HpcBatch).where(
        HpcBatch.academic_year_id == academic_year_id,
        HpcBatch.section_id == section_id,
        HpcBatch.term == term,
    )
    if lock:
        stmt = stmt.with_for_update()
    return session.scalars(stmt, execution_options=_FRESH).one_or_none()


def get_batch(session: Session, batch_id: uuid.UUID, *, lock: bool = False) -> HpcBatch | None:
    stmt = select(HpcBatch).where(HpcBatch.id == batch_id)
    if lock:
        stmt = stmt.with_for_update()
    return session.scalars(stmt, execution_options=_FRESH).one_or_none()


def batches_of_year(
    session: Session, academic_year_id: uuid.UUID, section_ids: Collection[uuid.UUID]
) -> list[HpcBatch]:
    if not section_ids:
        return []
    return list(
        session.scalars(
            select(HpcBatch)
            .where(
                HpcBatch.academic_year_id == academic_year_id,
                HpcBatch.section_id.in_(list(section_ids)),
            )
            .order_by(HpcBatch.term, HpcBatch.section_id)
        )
    )


def insert_batch(session: Session, values: Mapping[str, Any]) -> HpcBatch:
    row: HpcBatch = _insert(session, HpcBatch, values)
    return row


def update_batch(session: Session, batch_id: uuid.UUID, values: Mapping[str, Any]) -> HpcBatch:
    return session.scalars(
        update(HpcBatch)
        .where(HpcBatch.id == batch_id)
        .values(**values, version=HpcBatch.version + 1)
        .returning(HpcBatch),
        execution_options=_RETURNING,
    ).one()


def cards_of(session: Session, batch_id: uuid.UUID, *, lock: bool = False) -> list[HpcCard]:
    stmt = select(HpcCard).where(HpcCard.batch_id == batch_id).order_by(HpcCard.id)
    if lock:
        stmt = stmt.with_for_update()
    return list(session.scalars(stmt, execution_options=_FRESH))


def get_card(session: Session, card_id: uuid.UUID, *, lock: bool = False) -> HpcCard | None:
    stmt = select(HpcCard).where(HpcCard.id == card_id)
    if lock:
        stmt = stmt.with_for_update()
    return session.scalars(stmt, execution_options=_FRESH).one_or_none()


def insert_card(session: Session, values: Mapping[str, Any]) -> HpcCard:
    row: HpcCard = _insert(session, HpcCard, values)
    return row


def update_card(session: Session, card_id: uuid.UUID, values: Mapping[str, Any]) -> HpcCard:
    return session.scalars(
        update(HpcCard)
        .where(HpcCard.id == card_id)
        .values(**values, version=HpcCard.version + 1)
        .returning(HpcCard),
        execution_options=_RETURNING,
    ).one()


def cards_of_student(
    session: Session, student_id: uuid.UUID, limit: int
) -> list[tuple[HpcCard, HpcBatch]]:
    rows = session.execute(
        select(HpcCard, HpcBatch)
        .join(HpcBatch, HpcBatch.id == HpcCard.batch_id)
        .where(HpcCard.student_id == student_id)
        .order_by(HpcBatch.academic_year_id, HpcBatch.term)
        .limit(limit)
    )
    return [(row[0], row[1]) for row in rows]


# --- full export ---------------------------------------------------------------------------------


def export_tables(session: Session) -> list[RecordTable]:
    return [
        dump_table(
            session,
            HpcClassFormat.__table__,
            name="hpc_class_formats",
            order_by=("academic_year_id", "class_id"),
        ),
        dump_table(
            session,
            HpcEntry.__table__,
            name="hpc_entries",
            order_by=("academic_year_id", "student_id", "term", "part", "domain_key", "item_key"),
        ),
        dump_table(
            session,
            HpcBatch.__table__,
            name="hpc_batches",
            order_by=("academic_year_id", "section_id", "term"),
        ),
        dump_table(
            session, HpcCard.__table__, name="hpc_cards", order_by=("batch_id", "student_id")
        ),
    ]
