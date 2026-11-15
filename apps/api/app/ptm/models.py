"""Parent-teacher meeting tables in schema ``sis`` (migration 0119_ptm_pack; docs/05 §5.8a).
Models describe tables for typed queries only; DDL lives in the migration."""

from __future__ import annotations

import datetime as dt
import uuid

from sqlalchemy import (
    Boolean,
    Date,
    Integer,
    SmallInteger,
    Text,
    Time,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.model_base import Base

SCHEMA = "sis"


class PtmEvent(Base):
    """One parent-teacher meeting of the school (``planned`` or ``cancelled``)."""

    __tablename__ = "ptm_events"
    __table_args__ = (UniqueConstraint("tenant_id", "id"), {"schema": SCHEMA})

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    academic_year_id: Mapped[uuid.UUID]
    title: Mapped[str] = mapped_column(Text)
    period: Mapped[str] = mapped_column(Text)
    held_on: Mapped[dt.date] = mapped_column(Date)
    starts_at: Mapped[dt.time] = mapped_column(Time)
    ends_at: Mapped[dt.time] = mapped_column(Time)
    slot_minutes: Mapped[int] = mapped_column(SmallInteger)
    attendance_from: Mapped[dt.date] = mapped_column(Date)
    attendance_to: Mapped[dt.date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(Text, server_default=text("'planned'"))
    created_by: Mapped[uuid.UUID]
    updated_by: Mapped[uuid.UUID]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))


class PtmSection(Base):
    """A section invited to a meeting."""

    __tablename__ = "ptm_sections"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "ptm_id", "section_id"),
        {"schema": SCHEMA},
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    ptm_id: Mapped[uuid.UUID]
    section_id: Mapped[uuid.UUID]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())


class PtmSlot(Base):
    """One student's slot at a meeting (assigned by staff) and whether the family came."""

    __tablename__ = "ptm_slots"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "ptm_id", "student_id"),
        {"schema": SCHEMA},
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    ptm_id: Mapped[uuid.UUID]
    section_id: Mapped[uuid.UUID]
    student_id: Mapped[uuid.UUID]
    starts_at: Mapped[dt.time] = mapped_column(Time)
    assigned_by: Mapped[uuid.UUID]
    attended: Mapped[bool | None] = mapped_column(Boolean)
    attendance_by: Mapped[uuid.UUID | None]
    attendance_at: Mapped[dt.datetime | None]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))
