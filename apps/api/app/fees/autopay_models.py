"""``fin`` tables of UPI Autopay (migration 0112_upi_autopay; ADR-0064; docs/05 §15.2).

Describes the tables for typed queries only; DDL (RLS, CHECKs, column grants) lives in the
migration. Private to ``app.fees``.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

from sqlalchemy import Boolean, Date, Integer, Text, func
from sqlalchemy import text as sql_text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.model_base import Base
from app.fees.models import MONEY, _args


class AutopaySettings(Base):
    __tablename__ = "autopay_settings"
    __table_args__ = _args()

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    enabled: Mapped[bool] = mapped_column(Boolean, server_default=sql_text("false"))
    updated_by: Mapped[uuid.UUID | None]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, server_default=sql_text("1"))


class AutopayPlan(Base):
    __tablename__ = "autopay_plans"
    __table_args__ = _args()

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    plan_id: Mapped[uuid.UUID]
    enabled_by: Mapped[uuid.UUID]
    enabled_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())


class AutopayMandate(Base):
    __tablename__ = "autopay_mandates"
    __table_args__ = _args()

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    account_id: Mapped[uuid.UUID]
    connection_id: Mapped[uuid.UUID]
    mandate_code: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default=sql_text("'created'"))
    max_amount: Mapped[Decimal] = mapped_column(MONEY)
    provider_link_id: Mapped[str] = mapped_column(Text)
    provider_customer_id: Mapped[str] = mapped_column(Text)
    provider_token_id: Mapped[str | None] = mapped_column(Text)
    short_url: Mapped[str] = mapped_column(Text)
    link_expires_at: Mapped[dt.datetime]
    mandate_expires_at: Mapped[dt.datetime]
    guardian_id: Mapped[uuid.UUID | None]
    public_handle_id: Mapped[uuid.UUID | None]
    created_via: Mapped[str] = mapped_column(Text, server_default=sql_text("'parent_page'"))
    activated_at: Mapped[dt.datetime | None]
    paused_at: Mapped[dt.datetime | None]
    pause_source: Mapped[str | None] = mapped_column(Text)
    paused_by: Mapped[uuid.UUID | None]
    cancelled_at: Mapped[dt.datetime | None]
    cancel_source: Mapped[str | None] = mapped_column(Text)
    cancel_reason: Mapped[str | None] = mapped_column(Text)
    cancelled_by: Mapped[uuid.UUID | None]
    failure_code: Mapped[str | None] = mapped_column(Text)
    last_checked_at: Mapped[dt.datetime | None]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, server_default=sql_text("1"))


class AutopayDebit(Base):
    __tablename__ = "autopay_debits"
    __table_args__ = _args()

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    mandate_id: Mapped[uuid.UUID]
    account_id: Mapped[uuid.UUID]
    instalment_no: Mapped[int] = mapped_column(Integer)
    due_on: Mapped[dt.date] = mapped_column(Date)
    attempt_no: Mapped[int] = mapped_column(Integer)
    amount: Mapped[Decimal] = mapped_column(MONEY)
    status: Mapped[str] = mapped_column(Text, server_default=sql_text("'notified'"))
    provider_order_id: Mapped[str] = mapped_column(Text)
    provider_payment_id: Mapped[str | None] = mapped_column(Text)
    notified_at: Mapped[dt.datetime]
    debit_after: Mapped[dt.datetime]
    outcome_at: Mapped[dt.datetime | None]
    failure_code: Mapped[str | None] = mapped_column(Text)
    receipt_id: Mapped[uuid.UUID | None]
    next_attempt_on: Mapped[dt.date | None] = mapped_column(Date)
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, server_default=sql_text("1"))


AUTOPAY_MODELS: tuple[type[Base], ...] = (
    AutopaySettings,
    AutopayPlan,
    AutopayMandate,
    AutopayDebit,
)
