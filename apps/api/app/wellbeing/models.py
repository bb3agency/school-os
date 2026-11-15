"""Referral register tables in schema ``sis`` (migration 0116_wellbeing; ADR-0062; docs/05
§16.11). Models describe tables for typed queries only; DDL lives in the migration."""

from __future__ import annotations

import datetime as dt
import uuid

from sqlalchemy import Boolean, Date, Integer, LargeBinary, Text, UniqueConstraint, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.model_base import Base

SCHEMA = "sis"


class ReferralSettings(Base):
    """One row per school: the switch (default off) and the designated counsellor."""

    __tablename__ = "wellbeing_referral_settings"
    __table_args__ = (UniqueConstraint("tenant_id", "id"), {"schema": SCHEMA})

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    counsellor_membership_id: Mapped[uuid.UUID | None]
    changed_by: Mapped[uuid.UUID]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))


class Referral(Base):
    """One referral of a student to a service (C3; no diagnosis, no free notes)."""

    __tablename__ = "wellbeing_referrals"
    __table_args__ = (UniqueConstraint("tenant_id", "id"), {"schema": SCHEMA})

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    student_id: Mapped[uuid.UUID]
    service_id: Mapped[uuid.UUID]
    referred_on: Mapped[dt.date] = mapped_column(Date)
    referred_by_membership_id: Mapped[uuid.UUID]
    follow_up_on: Mapped[dt.date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(Text, server_default=text("'open'"))
    note_ciphertext: Mapped[bytes | None] = mapped_column(LargeBinary)
    key_version: Mapped[int | None] = mapped_column(Integer)
    closed_on: Mapped[dt.date | None] = mapped_column(Date)
    created_by: Mapped[uuid.UUID]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))
