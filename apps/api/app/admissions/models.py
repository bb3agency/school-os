"""Admission enquiry tables in schema ``sis`` (migration 0117_admissions_enquiries; docs/05
§16.11; ADR-0061).

Models describe tables for typed queries only; DDL (RLS, column grants, composite FKs, CHECKs)
lives in the migration.
"""

from __future__ import annotations

import datetime as dt
import uuid

from sqlalchemy import Boolean, Date, Integer, LargeBinary, Text, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.core.model_base import Base

SCHEMA = "sis"


class AdmissionEnquiry(Base):
    """One enquiry for a seat for one child (prospective family; C2, contact fields C3)."""

    __tablename__ = "admission_enquiries"
    __table_args__ = (UniqueConstraint("tenant_id", "id"), {"schema": SCHEMA})

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    academic_year_id: Mapped[uuid.UUID]
    class_id: Mapped[uuid.UUID]
    child_first_name: Mapped[str] = mapped_column(Text)
    child_name_key: Mapped[str] = mapped_column(Text)
    guardian_name_ciphertext: Mapped[bytes | None] = mapped_column(LargeBinary)
    phone_ciphertext: Mapped[bytes | None] = mapped_column(LargeBinary)
    phone_bidx: Mapped[bytes | None] = mapped_column(LargeBinary)
    phone_last4: Mapped[str | None] = mapped_column(Text)
    key_version: Mapped[int] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(Text)
    stage: Mapped[str] = mapped_column(Text, server_default=text("'new'"))
    lost_reason: Mapped[str | None] = mapped_column(Text)
    assigned_membership_id: Mapped[uuid.UUID | None]
    next_follow_up_on: Mapped[dt.date | None] = mapped_column(Date)
    last_reminded_on: Mapped[dt.date | None] = mapped_column(Date)
    appointment_at: Mapped[dt.datetime | None]
    appointment_kind: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)
    whatsapp_agreed: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    whatsapp_agreed_at: Mapped[dt.datetime | None]
    whatsapp_agreed_by: Mapped[uuid.UUID | None]
    sibling_guardian_id: Mapped[uuid.UUID | None]
    duplicate_of: Mapped[uuid.UUID | None]
    student_id: Mapped[uuid.UUID | None]
    fee_receipt_id: Mapped[uuid.UUID | None]
    admitted_at: Mapped[dt.datetime | None]
    contact_cleared_at: Mapped[dt.datetime | None]
    closed_at: Mapped[dt.datetime | None]
    season_closes_on: Mapped[dt.date] = mapped_column(Date)
    created_by: Mapped[uuid.UUID]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))


class AdmissionEnquiryEvent(Base):
    """One entry of an enquiry's timeline (append-only)."""

    __tablename__ = "admission_enquiry_events"
    __table_args__ = (UniqueConstraint("tenant_id", "id"), {"schema": SCHEMA})

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    enquiry_id: Mapped[uuid.UUID]
    kind: Mapped[str] = mapped_column(Text)
    from_stage: Mapped[str | None] = mapped_column(Text)
    to_stage: Mapped[str | None] = mapped_column(Text)
    call_outcome: Mapped[str | None] = mapped_column(Text)
    note: Mapped[str | None] = mapped_column(Text)
    appointment_at: Mapped[dt.datetime | None]
    fields: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=text("'{}'"))
    message_id: Mapped[uuid.UUID | None]
    actor_user_id: Mapped[uuid.UUID | None]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
