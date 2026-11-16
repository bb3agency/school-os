"""``fin`` tables of sibling concessions (migration 0131_sibling_concessions; FR-FEE-226..245;
docs/05 §15.1f) and the notices of new suggestions (0135_f9_followups; FR-FEE-266..275).

Describes the tables for typed queries only; DDL (RLS, CHECKs, append-only triggers, column
grants) lives in the migration. Private to ``app.fees``.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import Boolean, Integer, Text, func
from sqlalchemy import text as sql_text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.model_base import Base
from app.fees.models import MONEY, _args


class SiblingRule(Base):
    __tablename__ = "sibling_rules"
    __table_args__ = _args()

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    enabled: Mapped[bool] = mapped_column(Boolean, server_default=sql_text("false"))
    order_by: Mapped[str] = mapped_column(Text)
    head_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(PG_UUID(as_uuid=True)))
    tiers: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    cap: Mapped[Decimal | None] = mapped_column(MONEY)
    updated_by: Mapped[uuid.UUID]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, server_default=sql_text("1"))


class SiblingConcessionLink(Base):
    __tablename__ = "sibling_concession_links"
    __table_args__ = _args()

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    concession_id: Mapped[uuid.UUID]
    account_id: Mapped[uuid.UUID]
    student_id: Mapped[uuid.UUID]
    rule_id: Mapped[uuid.UUID]
    rule_version: Mapped[int] = mapped_column(Integer)
    position: Mapped[int] = mapped_column(Integer)
    family_size: Mapped[int] = mapped_column(Integer)
    order_by: Mapped[str] = mapped_column(Text)
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())


class SiblingConcessionEnd(Base):
    __tablename__ = "sibling_concession_ends"
    __table_args__ = _args()

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    link_id: Mapped[uuid.UUID]
    adjustment_id: Mapped[uuid.UUID]
    reason_code: Mapped[str] = mapped_column(Text)
    requested_by: Mapped[uuid.UUID]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())


class SiblingSuggestionNotice(Base):
    """A family told about its new suggestion under one rule version and year (append-only)."""

    __tablename__ = "sibling_suggestion_notices"
    __table_args__ = _args()

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    rule_id: Mapped[uuid.UUID]
    rule_version: Mapped[int] = mapped_column(Integer)
    academic_year_id: Mapped[uuid.UUID]
    family_key: Mapped[uuid.UUID]
    children: Mapped[int] = mapped_column(Integer)
    trigger: Mapped[str] = mapped_column(Text)
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())


SIBLING_MODELS: tuple[type[Base], ...] = (
    SiblingRule,
    SiblingConcessionLink,
    SiblingConcessionEnd,
    SiblingSuggestionNotice,
)
