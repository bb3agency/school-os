"""Holistic progress card tables in schema ``sis`` (migration 0121_hpc_cards; docs/05 §5.8;
ADR-0066).

Models describe tables for typed queries only; DDL (RLS, column grants, composite FKs, CHECKs)
lives in the migration.
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

from sqlalchemy import Integer, LargeBinary, SmallInteger, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.model_base import Base

SCHEMA = "sis"


class HpcClassFormat(Base):
    """The HPC format a class follows in one academic year (no personal data)."""

    __tablename__ = "hpc_class_formats"
    __table_args__ = {"schema": SCHEMA}  # noqa: RUF012

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    academic_year_id: Mapped[uuid.UUID]
    class_id: Mapped[uuid.UUID]
    format_key: Mapped[str] = mapped_column(Text)
    format_version: Mapped[int] = mapped_column(Integer)
    created_by: Mapped[uuid.UUID]
    updated_by: Mapped[uuid.UUID]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))
    updated_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))


class HpcEntry(Base):
    """One keyed-in value of a student's card for a term (C2): a level or a short text."""

    __tablename__ = "hpc_entries"
    __table_args__ = {"schema": SCHEMA}  # noqa: RUF012

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    academic_year_id: Mapped[uuid.UUID]
    student_id: Mapped[uuid.UUID]
    section_id: Mapped[uuid.UUID]
    term: Mapped[str] = mapped_column(Text)
    format_key: Mapped[str] = mapped_column(Text)
    format_version: Mapped[int] = mapped_column(Integer)
    part: Mapped[str] = mapped_column(Text)
    domain_key: Mapped[str] = mapped_column(Text)
    item_key: Mapped[str] = mapped_column(Text)
    level: Mapped[int | None] = mapped_column(SmallInteger)
    text_value: Mapped[str | None] = mapped_column(Text)
    recorded_by: Mapped[uuid.UUID]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))
    updated_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))


class HpcBatch(Base):
    """One section's cards for one term (FR-HPC-021)."""

    __tablename__ = "hpc_batches"
    __table_args__ = {"schema": SCHEMA}  # noqa: RUF012

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    academic_year_id: Mapped[uuid.UUID]
    section_id: Mapped[uuid.UUID]
    term: Mapped[str] = mapped_column(Text)
    format_key: Mapped[str] = mapped_column(Text)
    format_version: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(Text, server_default=text("'pending_approval'"))
    generation: Mapped[int] = mapped_column(Integer, server_default=text("1"))
    generated_by: Mapped[uuid.UUID]
    generated_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))
    approved_by: Mapped[uuid.UUID | None]
    approved_at: Mapped[dt.datetime | None]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))
    updated_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))


class HpcCard(Base):
    """One student's frozen card in a batch (FR-HPC-022)."""

    __tablename__ = "hpc_cards"
    __table_args__ = {"schema": SCHEMA}  # noqa: RUF012

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    batch_id: Mapped[uuid.UUID]
    student_id: Mapped[uuid.UUID]
    generation: Mapped[int] = mapped_column(Integer)
    content: Mapped[dict[str, Any]] = mapped_column(JSONB)
    content_sha256: Mapped[bytes] = mapped_column(LargeBinary)
    document_id: Mapped[uuid.UUID | None]
    pdf_generation: Mapped[int | None] = mapped_column(Integer)
    pdf_status: Mapped[str] = mapped_column(Text, server_default=text("'none'"))
    pdf_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))
    updated_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))


__all__ = ["HpcBatch", "HpcCard", "HpcClassFormat", "HpcEntry"]
