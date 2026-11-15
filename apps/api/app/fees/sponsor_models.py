"""``fin`` tables of sponsor and scheme payers (migration 0123_fee_sponsors; FM-11;
FR-FEE-200..225; docs/05 §15.1e).

Describes the tables for typed queries only; DDL (RLS, CHECKs, the frozen and append-only
triggers, column grants) lives in the migration. Private to ``app.fees``.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import Boolean, Date, Integer, LargeBinary, Text, func
from sqlalchemy import text as sql_text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.model_base import Base
from app.fees.models import MONEY, _args


class Sponsor(Base):
    __tablename__ = "fee_sponsors"
    __table_args__ = _args()

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    name: Mapped[str] = mapped_column(Text)
    sponsor_type: Mapped[str] = mapped_column(Text)
    contact_ciphertext: Mapped[bytes | None] = mapped_column(LargeBinary)
    key_version: Mapped[int | None] = mapped_column(Integer)
    pan: Mapped[str | None] = mapped_column(Text)
    gstin: Mapped[str | None] = mapped_column(Text)
    active: Mapped[bool] = mapped_column(Boolean, server_default=sql_text("true"))
    created_by: Mapped[uuid.UUID]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, server_default=sql_text("1"))


class Sponsorship(Base):
    __tablename__ = "fee_sponsorships"
    __table_args__ = _args()

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    sponsor_id: Mapped[uuid.UUID]
    account_id: Mapped[uuid.UUID]
    head_ids: Mapped[list[uuid.UUID] | None] = mapped_column(ARRAY(PG_UUID(as_uuid=True)))
    starts_on: Mapped[dt.date | None] = mapped_column(Date)
    ends_on: Mapped[dt.date | None] = mapped_column(Date)
    basis: Mapped[str] = mapped_column(Text)
    value: Mapped[Decimal] = mapped_column(MONEY)
    cap: Mapped[Decimal | None] = mapped_column(MONEY)
    reason: Mapped[str] = mapped_column(Text)
    evidence_document_id: Mapped[uuid.UUID | None]
    status: Mapped[str] = mapped_column(Text, server_default=sql_text("'pending'"))
    targets: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    total_amount: Mapped[Decimal | None] = mapped_column(MONEY)
    requested_by: Mapped[uuid.UUID]
    requested_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    decided_by: Mapped[uuid.UUID | None]
    decided_at: Mapped[dt.datetime | None]
    decision_note: Mapped[str | None] = mapped_column(Text)
    ended_by: Mapped[uuid.UUID | None]
    ended_at: Mapped[dt.datetime | None]
    end_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, server_default=sql_text("1"))


class SponsorPayment(Base):
    __tablename__ = "sponsor_payments"
    __table_args__ = _args()

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    sponsor_id: Mapped[uuid.UUID]
    payment_date: Mapped[dt.date] = mapped_column(Date)
    amount: Mapped[Decimal] = mapped_column(MONEY)
    mode: Mapped[str] = mapped_column(Text)
    mode_details: Mapped[dict[str, Any]] = mapped_column(JSONB)
    receipt_count: Mapped[int] = mapped_column(Integer)
    recorded_by: Mapped[uuid.UUID]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())


class SponsorPaymentReceipt(Base):
    __tablename__ = "sponsor_payment_receipts"
    __table_args__ = _args()

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    payment_id: Mapped[uuid.UUID]
    sponsorship_id: Mapped[uuid.UUID]
    receipt_id: Mapped[uuid.UUID]
    amount: Mapped[Decimal] = mapped_column(MONEY)
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())


SPONSOR_MODELS: tuple[type[Base], ...] = (
    Sponsor,
    Sponsorship,
    SponsorPayment,
    SponsorPaymentReceipt,
)
