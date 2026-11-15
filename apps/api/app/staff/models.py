"""Staff register tables in schema ``ops`` (migration 0124_staff_register; ADR-0067; docs/05
§16.12). Models describe tables for typed queries only; DDL (RLS, column grants, composite FKs)
lives in the migration."""

from __future__ import annotations

import datetime as dt
import uuid

from sqlalchemy import ARRAY, Boolean, Date, Integer, LargeBinary, Text, UniqueConstraint, func
from sqlalchemy import text as sql_text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.model_base import Base

SCHEMA = "ops"


class StaffMember(Base):
    """A person who works at the school, with or without a SchoolOS login (C2; phone C3)."""

    __tablename__ = "staff_members"
    __table_args__ = (UniqueConstraint("tenant_id", "id"), {"schema": SCHEMA})

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    full_name: Mapped[str] = mapped_column(Text)
    designation: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(Text)
    appointment_type: Mapped[str | None] = mapped_column(Text)
    gender: Mapped[str | None] = mapped_column(Text)
    date_of_birth: Mapped[dt.date | None] = mapped_column(Date)
    joined_on: Mapped[dt.date | None] = mapped_column(Date)
    left_on: Mapped[dt.date | None] = mapped_column(Date)
    works_with_children: Mapped[bool] = mapped_column(Boolean, server_default=sql_text("true"))
    academic_qualification: Mapped[str | None] = mapped_column(Text)
    professional_qualification: Mapped[str | None] = mapped_column(Text)
    teaching_levels: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=sql_text("'{}'"))
    subjects: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=sql_text("'{}'"))
    phone_ciphertext: Mapped[bytes | None] = mapped_column(LargeBinary)
    phone_last4: Mapped[str | None] = mapped_column(Text)
    key_version: Mapped[int | None] = mapped_column(Integer)
    membership_id: Mapped[uuid.UUID | None]
    created_by: Mapped[uuid.UUID]
    updated_by: Mapped[uuid.UUID]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, server_default=sql_text("1"))


class StaffVerification(Base):
    """One verification of a person (C3): status and dates, never the report's content."""

    __tablename__ = "staff_verifications"
    __table_args__ = (UniqueConstraint("tenant_id", "id"), {"schema": SCHEMA})

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    staff_id: Mapped[uuid.UUID]
    kind: Mapped[str] = mapped_column(Text)
    requested_on: Mapped[dt.date | None] = mapped_column(Date)
    received_on: Mapped[dt.date | None] = mapped_column(Date)
    issuer: Mapped[str | None] = mapped_column(Text)
    result: Mapped[str] = mapped_column(Text, server_default=sql_text("'pending'"))
    valid_until: Mapped[dt.date | None] = mapped_column(Date)
    document_id: Mapped[uuid.UUID | None]
    last_reminded_lead: Mapped[int | None] = mapped_column(Integer)
    last_reminded_on: Mapped[dt.date | None] = mapped_column(Date)
    recorded_by: Mapped[uuid.UUID]
    updated_by: Mapped[uuid.UUID]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, server_default=sql_text("1"))


class StaffTraining(Base):
    """A staff training session (topic, date, provider)."""

    __tablename__ = "staff_trainings"
    __table_args__ = (UniqueConstraint("tenant_id", "id"), {"schema": SCHEMA})

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    held_on: Mapped[dt.date] = mapped_column(Date)
    topic: Mapped[str] = mapped_column(Text)
    label: Mapped[str | None] = mapped_column(Text)
    provider: Mapped[str] = mapped_column(Text)
    policy_id: Mapped[uuid.UUID | None]
    document_id: Mapped[uuid.UUID | None]
    status: Mapped[str] = mapped_column(Text, server_default=sql_text("'recorded'"))
    removed_by: Mapped[uuid.UUID | None]
    removed_at: Mapped[dt.datetime | None]
    recorded_by: Mapped[uuid.UUID]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, server_default=sql_text("1"))


class StaffTrainingAttendee(Base):
    """A register person who attended a training (one row per training and person)."""

    __tablename__ = "staff_training_attendees"
    __table_args__ = (UniqueConstraint("tenant_id", "id"), {"schema": SCHEMA})

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    training_id: Mapped[uuid.UUID]
    staff_id: Mapped[uuid.UUID]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
