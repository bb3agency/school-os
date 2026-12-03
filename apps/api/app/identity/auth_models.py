"""Tables of schema ``auth`` (migration 0146_i1_auth; ADR-0080). Reached only through
``core.db.auth_session()``; private to ``app.identity`` (import-linter)."""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any, Literal

from sqlalchemy import BigInteger, Boolean, ForeignKey, Identity, Integer, LargeBinary, Text, func
from sqlalchemy import text as sql
from sqlalchemy.dialects.postgresql import CITEXT, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.model_base import Base

SCHEMA = "auth"

Realm = Literal["staff", "operator"]
TicketStep = Literal["mfa", "mfa_setup", "password_first"]
# ``email_changed`` is a notice to the old address: an e-mail in the same queue, without a link.
LinkPurpose = Literal["setup", "reset", "verify_email", "email_changed"]


def _account() -> Any:
    return ForeignKey("auth.accounts.id", ondelete="CASCADE")


class Account(Base):
    __tablename__ = "accounts"
    __table_args__ = {"schema": SCHEMA}  # noqa: RUF012

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    realm: Mapped[str] = mapped_column(Text)
    sign_in_name: Mapped[str | None] = mapped_column(Text, unique=True)
    email: Mapped[str | None] = mapped_column(CITEXT)
    email_confirmed_at: Mapped[dt.datetime | None]
    display_name: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default=sql("'active'"))
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    last_sign_in_at: Mapped[dt.datetime | None]
    consecutive_failures: Mapped[int] = mapped_column(Integer, server_default=sql("0"))

    def __repr__(self) -> str:
        return f"Account(id={self.id}, realm={self.realm})"


class Credential(Base):
    __tablename__ = "credentials"
    __table_args__ = {"schema": SCHEMA}  # noqa: RUF012

    account_id: Mapped[uuid.UUID] = mapped_column(_account(), primary_key=True)
    password_hash: Mapped[str] = mapped_column(Text)
    key_id: Mapped[str] = mapped_column(Text)
    one_time: Mapped[bool] = mapped_column(Boolean, server_default=sql("false"))
    expires_at: Mapped[dt.datetime | None]
    set_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())


class Authenticator(Base):
    __tablename__ = "authenticators"
    __table_args__ = {"schema": SCHEMA}  # noqa: RUF012

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    account_id: Mapped[uuid.UUID] = mapped_column(_account())
    status: Mapped[str] = mapped_column(Text)
    secret_ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    key_id: Mapped[str] = mapped_column(Text)
    # The ticket or session that asked for the QR code: only it may confirm the authenticator.
    setup_ref: Mapped[uuid.UUID]
    last_step: Mapped[int] = mapped_column(BigInteger, server_default=sql("0"))
    consecutive_failures: Mapped[int] = mapped_column(Integer, server_default=sql("0"))
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    confirmed_at: Mapped[dt.datetime | None]


class RecoveryCode(Base):
    __tablename__ = "recovery_codes"
    __table_args__ = {"schema": SCHEMA}  # noqa: RUF012

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    account_id: Mapped[uuid.UUID] = mapped_column(_account())
    digest: Mapped[bytes] = mapped_column(LargeBinary)
    key_id: Mapped[str] = mapped_column(Text)
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    used_at: Mapped[dt.datetime | None]


class AuthSession(Base):
    __tablename__ = "sessions"
    __table_args__ = {"schema": SCHEMA}  # noqa: RUF012

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    account_id: Mapped[uuid.UUID] = mapped_column(_account())
    salt: Mapped[bytes] = mapped_column(LargeBinary)
    generation: Mapped[int] = mapped_column(Integer, server_default=sql("1"))
    mfa: Mapped[bool] = mapped_column(Boolean)
    auth_time: Mapped[dt.datetime]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    rotated_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    expires_at: Mapped[dt.datetime]
    ended_at: Mapped[dt.datetime | None]
    end_reason: Mapped[str | None] = mapped_column(Text)


class SupportSession(Base):
    """A SchoolOS operator inside one school during break-glass (``support_access.py``). ``subject``
    is the operator's account on the control plane: no foreign key, a school's own host has no
    operator accounts."""

    __tablename__ = "support_sessions"
    __table_args__ = {"schema": SCHEMA}  # noqa: RUF012

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    # UNIQUE: an assertion works once.
    assertion_id: Mapped[uuid.UUID] = mapped_column(unique=True)
    subject: Mapped[uuid.UUID]
    request_id: Mapped[uuid.UUID]
    tenant_id: Mapped[uuid.UUID]
    salt: Mapped[bytes] = mapped_column(LargeBinary)
    generation: Mapped[int] = mapped_column(Integer, server_default=sql("1"))
    auth_time: Mapped[dt.datetime]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    rotated_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    expires_at: Mapped[dt.datetime]
    ended_at: Mapped[dt.datetime | None]
    end_reason: Mapped[str | None] = mapped_column(Text)


class Ticket(Base):
    __tablename__ = "tickets"
    __table_args__ = {"schema": SCHEMA}  # noqa: RUF012

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    account_id: Mapped[uuid.UUID] = mapped_column(_account())
    step: Mapped[str] = mapped_column(Text)
    salt: Mapped[bytes] = mapped_column(LargeBinary)
    mfa_done: Mapped[bool] = mapped_column(Boolean, server_default=sql("false"))
    failures: Mapped[int] = mapped_column(Integer, server_default=sql("0"))
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    expires_at: Mapped[dt.datetime]
    used_at: Mapped[dt.datetime | None]


class Link(Base):
    __tablename__ = "links"
    __table_args__ = {"schema": SCHEMA}  # noqa: RUF012

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    account_id: Mapped[uuid.UUID] = mapped_column(_account())
    purpose: Mapped[str] = mapped_column(Text)
    salt: Mapped[bytes] = mapped_column(LargeBinary)
    # Where it was sent; a redeemed link proves this address and no other.
    email: Mapped[str | None] = mapped_column(CITEXT)
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    expires_at: Mapped[dt.datetime]
    used_at: Mapped[dt.datetime | None]
    delivery: Mapped[str] = mapped_column(Text, server_default=sql("'none'"))
    attempts: Mapped[int] = mapped_column(Integer, server_default=sql("0"))
    next_attempt_at: Mapped[dt.datetime | None]


class AuthEvent(Base):
    __tablename__ = "events"
    __table_args__ = {"schema": SCHEMA}  # noqa: RUF012

    seq: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    id: Mapped[uuid.UUID] = mapped_column(unique=True)
    occurred_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    realm: Mapped[str] = mapped_column(Text)
    account_id: Mapped[uuid.UUID]
    action: Mapped[str] = mapped_column(Text)
    summary: Mapped[dict[str, Any]] = mapped_column(JSONB)
    actor_type: Mapped[str] = mapped_column(Text)
    actor_id: Mapped[uuid.UUID | None]
    # The school the actor acted in (an admin's reset); its chain always gets the event.
    tenant_id: Mapped[uuid.UUID | None]
    request_id: Mapped[str | None] = mapped_column(Text)
    delivered_at: Mapped[dt.datetime | None]
    attempts: Mapped[int] = mapped_column(Integer, server_default=sql("0"))
    last_error: Mapped[str | None] = mapped_column(Text)
    next_attempt_at: Mapped[dt.datetime | None]
