"""Committees register tables in schema ``ops`` (migration 0123_committees; docs/05 §16.13;
FC-05; ADR-0068).

Models describe tables for typed queries only; DDL (RLS, column grants, composite FKs, the one
active committee per kind index) lives in the migration.
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

from sqlalchemy import Boolean, Date, Integer, LargeBinary, Text, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.model_base import Base

SCHEMA = "ops"


class Committee(Base):
    """One statutory or board-required committee of the school."""

    __tablename__ = "committees"
    __table_args__ = (UniqueConstraint("tenant_id", "id"), {"schema": SCHEMA})

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    kind: Mapped[str] = mapped_column(Text)
    name: Mapped[str | None] = mapped_column(Text)
    term_start: Mapped[dt.date] = mapped_column(Date)
    term_end: Mapped[dt.date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(Text, server_default=text("'active'"))
    dissolved_by: Mapped[uuid.UUID | None]
    dissolved_at: Mapped[dt.datetime | None]
    list_document_id: Mapped[uuid.UUID | None]
    term_reminded_lead: Mapped[int | None] = mapped_column(Integer)
    term_reminded_on: Mapped[dt.date | None] = mapped_column(Date)
    meeting_reminded_lead: Mapped[int | None] = mapped_column(Integer)
    meeting_reminded_on: Mapped[dt.date | None] = mapped_column(Date)
    created_by: Mapped[uuid.UUID]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))


class CommitteeMember(Base):
    """A seat on a committee: a staff member, or a typed parent or external member."""

    __tablename__ = "committee_members"
    __table_args__ = (UniqueConstraint("tenant_id", "id"), {"schema": SCHEMA})

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    committee_id: Mapped[uuid.UUID]
    category: Mapped[str] = mapped_column(Text)
    membership_id: Mapped[uuid.UUID | None]
    name: Mapped[str | None] = mapped_column(Text)
    role: Mapped[str] = mapped_column(Text)
    is_woman: Mapped[bool | None] = mapped_column(Boolean)
    phone_ciphertext: Mapped[bytes | None] = mapped_column(LargeBinary)
    key_version: Mapped[int | None] = mapped_column(Integer)
    from_on: Mapped[dt.date] = mapped_column(Date)
    left_on: Mapped[dt.date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(Text, server_default=text("'active'"))
    created_by: Mapped[uuid.UUID]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))


class CommitteeMeeting(Base):
    """One meeting a committee held: date, who attended, minutes and action points."""

    __tablename__ = "committee_meetings"
    __table_args__ = (UniqueConstraint("tenant_id", "id"), {"schema": SCHEMA})

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    committee_id: Mapped[uuid.UUID]
    held_on: Mapped[dt.date] = mapped_column(Date)
    attendee_ids: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(UUID(as_uuid=True)), server_default=text("'{}'")
    )
    minutes_ciphertext: Mapped[bytes | None] = mapped_column(LargeBinary)
    key_version: Mapped[int | None] = mapped_column(Integer)
    minutes_document_id: Mapped[uuid.UUID | None]
    action_points: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb")
    )
    status: Mapped[str] = mapped_column(Text, server_default=text("'recorded'"))
    removed_by: Mapped[uuid.UUID | None]
    removed_at: Mapped[dt.datetime | None]
    recorded_by: Mapped[uuid.UUID]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))
