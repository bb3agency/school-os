"""Student wellbeing guidelines tables in schema ``ops`` (migration 0110_wellbeing; docs/05
§16.11; FR-WEL-001..FR-WEL-030). School-level records: no student data.

Models describe tables for typed queries only; DDL (RLS, column grants, composite FKs, the
append-only trigger on confirmations) lives in the migration.
"""

from __future__ import annotations

import datetime as dt
import uuid

from sqlalchemy import Boolean, Date, Integer, Text, UniqueConstraint, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.model_base import Base

SCHEMA = "ops"


class WellbeingProfile(Base):
    """One row per school: residential, the mental health policy, the grievance contact."""

    __tablename__ = "wellbeing_profile"
    __table_args__ = (UniqueConstraint("tenant_id", "id"), {"schema": SCHEMA})

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    residential: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    policy_id: Mapped[uuid.UUID | None]
    grievance_membership_id: Mapped[uuid.UUID | None]
    updated_by: Mapped[uuid.UUID]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))


class WellbeingService(Base):
    """A counsellor, service, hospital or helpline the school refers to or displays."""

    __tablename__ = "wellbeing_services"
    __table_args__ = (UniqueConstraint("tenant_id", "id"), {"schema": SCHEMA})

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    kind: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    phone: Mapped[str | None] = mapped_column(Text)
    membership_id: Mapped[uuid.UUID | None]
    verified_on: Mapped[dt.date | None] = mapped_column(Date)
    display: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    status: Mapped[str] = mapped_column(Text, server_default=text("'active'"))
    removed_by: Mapped[uuid.UUID | None]
    removed_at: Mapped[dt.datetime | None]
    created_by: Mapped[uuid.UUID]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))


class WellbeingSession(Base):
    """A staff training session or a parent sensitisation session (counts, never names of
    parents)."""

    __tablename__ = "wellbeing_sessions"
    __table_args__ = (UniqueConstraint("tenant_id", "id"), {"schema": SCHEMA})

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    audience: Mapped[str] = mapped_column(Text)
    held_on: Mapped[dt.date] = mapped_column(Date)
    topic: Mapped[str] = mapped_column(Text)
    label: Mapped[str | None] = mapped_column(Text)
    trainer: Mapped[str] = mapped_column(Text)
    mode: Mapped[str] = mapped_column(Text, server_default=text("'in_person'"))
    parents_count: Mapped[int | None] = mapped_column(Integer)
    document_id: Mapped[uuid.UUID | None]
    status: Mapped[str] = mapped_column(Text, server_default=text("'recorded'"))
    removed_by: Mapped[uuid.UUID | None]
    removed_at: Mapped[dt.datetime | None]
    last_reminded_lead: Mapped[int | None] = mapped_column(Integer)
    last_reminded_on: Mapped[dt.date | None] = mapped_column(Date)
    recorded_by: Mapped[uuid.UUID]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))


class WellbeingSessionAttendee(Base):
    """A signed-in staff member who attended a staff session (insert-only)."""

    __tablename__ = "wellbeing_session_attendees"
    __table_args__ = (UniqueConstraint("tenant_id", "id"), {"schema": SCHEMA})

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    session_id: Mapped[uuid.UUID]
    membership_id: Mapped[uuid.UUID]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())


class WellbeingConfirmation(Base):
    """The school's dated confirmation of a duty SchoolOS cannot see (append-only)."""

    __tablename__ = "wellbeing_confirmations"
    __table_args__ = (UniqueConstraint("tenant_id", "id"), {"schema": SCHEMA})

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    duty: Mapped[str] = mapped_column(Text)
    confirmed_on: Mapped[dt.date] = mapped_column(Date)
    document_id: Mapped[uuid.UUID | None]
    note: Mapped[str | None] = mapped_column(Text)
    confirmed_by: Mapped[uuid.UUID]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
