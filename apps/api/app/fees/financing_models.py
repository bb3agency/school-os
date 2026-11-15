"""``fin`` tables of fee financing settlements (migration 0110_fee_financing; FR-FEE-160..179;
ADR-0063; docs/05 §15.1).

Describes the tables for typed queries only; DDL (RLS, CHECKs, the frozen and append-only
triggers, column grants) lives in the migration. Private to ``app.fees``.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import Boolean, Computed, Date, Integer, LargeBinary, Text, func
from sqlalchemy import text as sql_text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.model_base import Base
from app.fees.models import MONEY, _args


class FinancingSettings(Base):
    __tablename__ = "financing_settings"
    __table_args__ = _args()

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    enabled: Mapped[bool] = mapped_column(Boolean, server_default=sql_text("false"))
    updated_by: Mapped[uuid.UUID]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, server_default=sql_text("1"))


class FinancingPartner(Base):
    __tablename__ = "financing_partners"
    __table_args__ = _args()

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    partner_key: Mapped[str] = mapped_column(Text)
    display_name: Mapped[str] = mapped_column(Text)
    settlement_account_ref: Mapped[str | None] = mapped_column(Text)
    active: Mapped[bool] = mapped_column(Boolean, server_default=sql_text("true"))
    created_by: Mapped[uuid.UUID]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, server_default=sql_text("1"))


class FinancedPayment(Base):
    __tablename__ = "financed_payments"
    __table_args__ = _args()

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    account_id: Mapped[uuid.UUID]
    partner_id: Mapped[uuid.UUID]
    partner_ref: Mapped[str | None] = mapped_column(Text)
    amount: Mapped[Decimal] = mapped_column(MONEY)
    allocations: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(Text, server_default=sql_text("'awaiting'"))
    receipt_id: Mapped[uuid.UUID | None]
    requested_by: Mapped[uuid.UUID]
    requested_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    decided_by: Mapped[uuid.UUID | None]
    decided_at: Mapped[dt.datetime | None]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, server_default=sql_text("1"))


class SettlementImport(Base):
    __tablename__ = "financing_settlement_imports"
    __table_args__ = _args()

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    partner_id: Mapped[uuid.UUID]
    source: Mapped[str] = mapped_column(Text)
    file_sha256: Mapped[bytes | None] = mapped_column(LargeBinary)
    line_count: Mapped[int] = mapped_column(Integer)
    posted_count: Mapped[int] = mapped_column(Integer)
    review_count: Mapped[int] = mapped_column(Integer)
    duplicate_count: Mapped[int] = mapped_column(Integer)
    imported_by: Mapped[uuid.UUID]
    imported_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    file_deleted_at: Mapped[dt.datetime | None]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())


class SettlementLine(Base):
    __tablename__ = "financing_settlement_lines"
    __table_args__ = _args()

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    import_id: Mapped[uuid.UUID]
    partner_id: Mapped[uuid.UUID]
    line_no: Mapped[int] = mapped_column(Integer)
    settlement_date: Mapped[dt.date] = mapped_column(Date)
    reference: Mapped[str] = mapped_column(Text)
    admission_no: Mapped[str | None] = mapped_column(Text)
    partner_student_ref: Mapped[str | None] = mapped_column(Text)
    amount: Mapped[Decimal] = mapped_column(MONEY)
    deduction: Mapped[Decimal] = mapped_column(MONEY, server_default=sql_text("0"))
    gross_amount: Mapped[Decimal] = mapped_column(MONEY, Computed("amount + deduction"))
    status: Mapped[str] = mapped_column(Text)
    review_reason: Mapped[str | None] = mapped_column(Text)
    financed_payment_id: Mapped[uuid.UUID | None]
    receipt_id: Mapped[uuid.UUID | None]
    ignore_reason: Mapped[str | None] = mapped_column(Text)
    decided_by: Mapped[uuid.UUID | None]
    decided_at: Mapped[dt.datetime | None]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, server_default=sql_text("1"))


class FinancingCostEntry(Base):
    __tablename__ = "financing_cost_entries"
    __table_args__ = _args()

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    line_id: Mapped[uuid.UUID]
    receipt_id: Mapped[uuid.UUID]
    partner_id: Mapped[uuid.UUID]
    entry_kind: Mapped[str] = mapped_column(Text)
    amount: Mapped[Decimal] = mapped_column(MONEY)
    entry_date: Mapped[dt.date] = mapped_column(Date)
    cancellation_id: Mapped[uuid.UUID | None]
    posted_by: Mapped[uuid.UUID]
    posted_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())


FINANCING_MODELS: tuple[type[Base], ...] = (
    FinancingSettings,
    FinancingPartner,
    FinancedPayment,
    SettlementImport,
    SettlementLine,
    FinancingCostEntry,
)
