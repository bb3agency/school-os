"""``fin.fee_followups``: the fee follow-up log (migration 0133_fee_followups; FM-09; ADR-0073;
FR-FEE-246..265; docs/05 §15.1g).

Describes the table for typed queries only; DDL (RLS, CHECKs, column grants) lives in the
migration. Private to ``app.fees``.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

from sqlalchemy import Boolean, Date, Integer, LargeBinary, Text, func
from sqlalchemy import text as sql_text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.model_base import Base
from app.fees.models import MONEY, _args


class FeeFollowup(Base):
    __tablename__ = "fee_followups"
    __table_args__ = _args()

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    account_id: Mapped[uuid.UUID]
    student_id: Mapped[uuid.UUID]
    entry_on: Mapped[dt.date] = mapped_column(Date)
    action: Mapped[str] = mapped_column(Text)
    outcome: Mapped[str | None] = mapped_column(Text)
    promised_by: Mapped[dt.date | None] = mapped_column(Date)
    promised_amount: Mapped[Decimal | None] = mapped_column(MONEY)
    pause_until: Mapped[dt.date | None] = mapped_column(Date)
    pause_reason: Mapped[str | None] = mapped_column(Text)
    pause_lifted: Mapped[bool] = mapped_column(Boolean, server_default=sql_text("false"))
    corrects_id: Mapped[uuid.UUID | None]
    note_ciphertext: Mapped[bytes | None] = mapped_column(LargeBinary)
    key_version: Mapped[int | None] = mapped_column(Integer)
    recorded_by: Mapped[uuid.UUID]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())


FOLLOWUP_MODELS: tuple[type[Base], ...] = (FeeFollowup,)
