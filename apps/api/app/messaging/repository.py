"""Database access for messaging (0057_messaging_core; docs/05 §15.3; ADR-0043).

Callers inside ``app.messaging`` only. Every function runs in a ``core.db.tenant_session``: RLS
limits each statement to that school. ``msg.optins`` is append-only for the app role (INSERT and
SELECT only); the other tables are updated only in the columns the migration grants.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Collection, Mapping, Sequence
from typing import Any, Final

from sqlalchemy import (
    ColumnElement,
    Date,
    and_,
    cast,
    delete,
    exists,
    func,
    or_,
    select,
    text,
    update,
)
from sqlalchemy.dialects.postgresql import distinct_on, insert
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, aliased

from app.core.errors import DomainError, PreconditionFailed, ValidationFailed
from app.core.record_tables import dump_table
from app.core.records import RecordTable
from app.messaging.models import (
    AbsenceReply,
    Account,
    ContactChange,
    InboundEvent,
    JoinCode,
    Message,
    MessageTemplate,
    MessagingSettings,
    Optin,
    ProviderEvent,
)


def now(session: Session) -> dt.datetime:
    value: dt.datetime = session.execute(select(func.now())).scalar_one()
    return value


def clock(session: Session) -> dt.datetime:
    """The database's time at this moment; :func:`now` is when the transaction began."""
    value: dt.datetime = session.execute(select(func.clock_timestamp())).scalar_one()
    return value


def current_tenant_id(session: Session) -> uuid.UUID:
    value: object = session.execute(text("SELECT core.current_tenant()")).scalar_one()
    if value is None:
        raise RuntimeError("messaging repository used outside tenant_session")
    return uuid.UUID(str(value))


def translate_db_error(exc: DBAPIError) -> DomainError | None:
    """Constraint names -> API errors (the service validates first; these close races)."""
    message = str(exc.orig) if exc.orig is not None else str(exc)
    if "optins_seq_key" in message:
        return PreconditionFailed(
            "Someone else recorded a decision for this guardian just now. Reload and try again."
        )
    if "optins_evidence_fk" in message:
        return ValidationFailed(
            [
                {
                    "field": "evidence_document_id",
                    "code": "not_found",
                    "message_key": "errors.not_found",
                }
            ]
        )
    if "accounts_one_live" in message:
        return PreconditionFailed("WhatsApp was connected by someone else just now. Reload.")
    return None


# --- accounts ---------------------------------------------------------------------------------


def live_account(session: Session, *, lock: bool = False) -> Account | None:
    """The school's account that is not disconnected (at most one)."""
    stmt = select(Account).where(Account.status != "disconnected")
    if lock:
        stmt = stmt.with_for_update()
    return session.scalars(stmt).first()


def get_account(session: Session, account_id: uuid.UUID, *, lock: bool = False) -> Account | None:
    stmt = select(Account).where(Account.id == account_id)
    if lock:
        stmt = stmt.with_for_update()
    return session.scalars(stmt).first()


def insert_account(session: Session, **values: Any) -> Account:
    row = Account(tenant_id=current_tenant_id(session), **values)
    session.add(row)
    session.flush()
    return row


def update_account(session: Session, account_id: uuid.UUID, values: Mapping[str, Any]) -> None:
    session.execute(
        update(Account)
        .where(Account.id == account_id)
        .values(**values, version=Account.version + 1)
        .execution_options(synchronize_session=False)
    )
    session.flush()


def set_account_secrets(
    session: Session, account_id: uuid.UUID, *, token: bytes | None, pin: bytes | None
) -> None:
    session.execute(
        update(Account)
        .where(Account.id == account_id)
        .values(token_ciphertext=token, pin_ciphertext=pin)
        .execution_options(synchronize_session=False)
    )


# --- templates --------------------------------------------------------------------------------


def templates_of(session: Session, account_id: uuid.UUID) -> list[MessageTemplate]:
    return list(
        session.scalars(
            select(MessageTemplate)
            .where(MessageTemplate.account_id == account_id)
            .order_by(
                MessageTemplate.template_key,
                MessageTemplate.template_version,
                MessageTemplate.language,
            )
        )
    )


def ensure_template_rows(
    session: Session, account_id: uuid.UUID, rows: Sequence[Mapping[str, Any]]
) -> None:
    """Insert the catalogue's (key, version, language) rows that are missing (``not_created``)."""
    if not rows:
        return
    tenant_id = current_tenant_id(session)
    stmt = insert(MessageTemplate).values(
        [{"tenant_id": tenant_id, "account_id": account_id, **r} for r in rows]
    )
    session.execute(stmt.on_conflict_do_nothing(constraint="templates_key"))


def update_template(session: Session, template_id: uuid.UUID, values: Mapping[str, Any]) -> None:
    session.execute(
        update(MessageTemplate)
        .where(MessageTemplate.id == template_id)
        .values(**values)
        .execution_options(synchronize_session=False)
    )


def template_for(
    session: Session, account_id: uuid.UUID, key: str, version: int, language: str
) -> MessageTemplate | None:
    return session.scalars(
        select(MessageTemplate).where(
            MessageTemplate.account_id == account_id,
            MessageTemplate.template_key == key,
            MessageTemplate.template_version == version,
            MessageTemplate.language == language,
        )
    ).first()


# --- settings ---------------------------------------------------------------------------------


def get_settings(session: Session, *, lock: bool = False) -> MessagingSettings | None:
    stmt = select(MessagingSettings)
    if lock:
        stmt = stmt.with_for_update()
    return session.scalars(stmt).first()


def insert_settings(session: Session, **values: Any) -> MessagingSettings:
    row = MessagingSettings(tenant_id=current_tenant_id(session), **values)
    session.add(row)
    session.flush()
    return row


def update_settings(
    session: Session, settings_id: uuid.UUID, values: Mapping[str, Any]
) -> MessagingSettings:
    session.execute(
        update(MessagingSettings)
        .where(MessagingSettings.id == settings_id)
        .values(**values, version=MessagingSettings.version + 1)
        .execution_options(synchronize_session=False)
    )
    session.flush()
    row = session.get(MessagingSettings, settings_id, populate_existing=True)
    if row is None:  # pragma: no cover - the row was just updated in this transaction
        raise RuntimeError("messaging settings row vanished")
    return row


# --- opt-ins ----------------------------------------------------------------------------------


def optin_history(session: Session, guardian_id: uuid.UUID) -> list[Optin]:
    """Every decision for the guardian, newest first (per category by seq)."""
    return list(
        session.scalars(
            select(Optin)
            .where(Optin.guardian_id == guardian_id)
            .order_by(Optin.recorded_at.desc(), Optin.category, Optin.seq.desc())
        )
    )


def current_optins(
    session: Session, guardian_ids: Collection[uuid.UUID]
) -> dict[tuple[uuid.UUID, str], Optin]:
    """The latest decision per (guardian, category) that has one."""
    if not guardian_ids:
        return {}
    stmt = (
        select(Optin)
        .where(Optin.guardian_id.in_(list(guardian_ids)))
        .ext(distinct_on(Optin.guardian_id, Optin.category))
        .order_by(Optin.guardian_id, Optin.category, Optin.seq.desc())
    )
    return {(r.guardian_id, r.category): r for r in session.scalars(stmt)}


def optins_of(
    session: Session, guardian_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, list[Optin]]:
    """Every decision of each guardian, newest first per category."""
    out: dict[uuid.UUID, list[Optin]] = {gid: [] for gid in guardian_ids}
    if out:
        stmt = select(Optin).where(Optin.guardian_id.in_(list(out))).order_by(Optin.seq.desc())
        for row in session.scalars(stmt):
            out[row.guardian_id].append(row)
    return out


def insert_optin(session: Session, **values: Any) -> Optin:
    row = Optin(tenant_id=current_tenant_id(session), **values)
    session.add(row)
    session.flush()
    return row


# --- join codes -------------------------------------------------------------------------------


def insert_join_code(session: Session, **values: Any) -> JoinCode:
    row = JoinCode(tenant_id=current_tenant_id(session), **values)
    session.add(row)
    session.flush()
    return row


def join_code_by_hash(session: Session, code_hash: bytes) -> JoinCode | None:
    return session.scalars(
        select(JoinCode).where(JoinCode.code_hash == code_hash).with_for_update()
    ).first()


def mark_join_code_used(session: Session, code_id: uuid.UUID, at: dt.datetime) -> None:
    session.execute(
        update(JoinCode)
        .where(JoinCode.id == code_id, JoinCode.used_at.is_(None))
        .values(used_at=at)
        .execution_options(synchronize_session=False)
    )


def join_codes_of_guardian(session: Session, guardian_id: uuid.UUID, limit: int) -> list[JoinCode]:
    """The guardian's printed join-slip codes, newest first (access report; D101)."""
    return list(
        session.scalars(
            select(JoinCode)
            .where(JoinCode.guardian_id == guardian_id)
            .order_by(JoinCode.created_at.desc(), JoinCode.id)
            .limit(limit)
        )
    )


def count_join_codes_of_guardian(session: Session, guardian_id: uuid.UUID) -> int:
    return int(
        session.scalar(
            select(func.count()).select_from(JoinCode).where(JoinCode.guardian_id == guardian_id)
        )
        or 0
    )


def delete_join_codes_of_guardian(session: Session, guardian_id: uuid.UUID) -> int:
    """Erasure (D101): every join-slip code printed for the guardian (used or not)."""
    result = session.execute(
        delete(JoinCode)
        .where(JoinCode.guardian_id == guardian_id)
        .execution_options(synchronize_session=False)
    )
    return int(result.rowcount or 0)  # type: ignore[attr-defined]


def purge_join_codes(session: Session, before: dt.datetime, batch: int) -> int:
    ids = select(JoinCode.id).where(JoinCode.expires_at < before).limit(batch)
    result = session.execute(
        delete(JoinCode).where(JoinCode.id.in_(ids)).execution_options(synchronize_session=False)
    )
    return int(result.rowcount or 0)  # type: ignore[attr-defined]


# --- messages ---------------------------------------------------------------------------------


# Messages per INSERT of a bulk send.
INSERT_BATCH: Final = 500


def insert_messages(session: Session, rows: Sequence[Mapping[str, Any]]) -> set[uuid.UUID]:
    """Insert many messages, ``INSERT_BATCH`` per statement, and return the ids that are new: one
    whose (purpose, source, guardian, dedupe key) exists is left as it is, like
    :func:`insert_message`. Always in the order of that key, so that two bulk sends at once wait
    for each other instead of each holding what the other needs."""
    session.flush()  # what the messages are about may be new in this transaction
    tenant_id = current_tenant_id(session)
    ordered = sorted(
        rows, key=lambda r: (str(r["source_id"]), str(r["guardian_id"]), r["dedupe_key"])
    )
    stmt = (
        insert(Message.__table__)  # type: ignore[arg-type]
        .on_conflict_do_nothing(constraint="messages_once")
        .returning(Message.__table__.c.id)
    )
    new: set[uuid.UUID] = set()
    for start in range(0, len(ordered), INSERT_BATCH):
        batch = [{"tenant_id": tenant_id, **r} for r in ordered[start : start + INSERT_BATCH]]
        new.update(session.execute(stmt, batch).scalars())
    return new


def get_message(session: Session, message_id: uuid.UUID, *, lock: bool = False) -> Message | None:
    stmt = select(Message).where(Message.id == message_id)
    if lock:
        stmt = stmt.with_for_update()
    return session.scalars(stmt).first()


def message_by_provider_id(session: Session, provider_message_id: str) -> Message | None:
    return session.scalars(
        select(Message).where(Message.provider_message_id == provider_message_id).with_for_update()
    ).first()


def update_message(session: Session, message_id: uuid.UUID, values: Mapping[str, Any]) -> None:
    session.execute(
        update(Message)
        .where(Message.id == message_id)
        .values(**values, status_at=func.now())
        .execution_options(synchronize_session=False)
    )
    session.flush()


def set_message_phone(
    session: Session, message_id: uuid.UUID, *, digest: bytes, key_version: int, last4: str
) -> None:
    """The number a queued message is being sent to now (FR-MSG-125)."""
    session.execute(
        update(Message)
        .where(Message.id == message_id)
        .values(phone_bidx=digest, phone_key_version=key_version, phone_last4=last4)
        .execution_options(synchronize_session=False)
    )


def open_handle_ids(session: Session) -> list[uuid.UUID]:
    """Parent link handles carried by messages (revoked on disconnect)."""
    return [
        r
        for r in session.scalars(
            select(Message.public_handle_id).where(Message.public_handle_id.is_not(None))
        )
        if r is not None
    ]


def search_messages(
    session: Session,
    *,
    guardian_ids: Collection[uuid.UUID] | None,
    student_ids: Collection[uuid.UUID] | None,
    purpose: str | None,
    status: str | None,
    since: dt.datetime | None,
    until: dt.datetime | None,
    after: tuple[dt.datetime, uuid.UUID] | None,
    limit: int,
    visible_students: Collection[uuid.UUID] | None = None,
) -> list[Message]:
    """``visible_students`` (a scoped reader's students): messages about any other student are
    left out; messages about no student stay."""
    stmt = select(Message)
    if visible_students is not None:
        stmt = stmt.where(
            or_(Message.student_id.is_(None), Message.student_id.in_(list(visible_students)))
        )
    reach = []
    if guardian_ids is not None:
        reach.append(Message.guardian_id.in_(list(guardian_ids)))
    if student_ids is not None:
        reach.append(Message.student_id.in_(list(student_ids)))
    if reach:
        stmt = stmt.where(or_(*reach))
    if purpose is not None:
        stmt = stmt.where(Message.purpose == purpose)
    if status is not None:
        stmt = stmt.where(Message.status == status)
    if since is not None:
        stmt = stmt.where(Message.queued_at >= since)
    if until is not None:
        stmt = stmt.where(Message.queued_at < until)
    if after is not None:
        at, last_id = after
        stmt = stmt.where(
            or_(Message.queued_at < at, and_(Message.queued_at == at, Message.id < last_id))
        )
    stmt = stmt.order_by(Message.queued_at.desc(), Message.id.desc()).limit(limit)
    return list(session.scalars(stmt))


def erase_message_vars(session: Session, before: dt.datetime, batch: int) -> int:
    ids = (
        select(Message.id)
        .where(Message.queued_at < before, Message.vars_ciphertext.is_not(None))
        .limit(batch)
    )
    result = session.execute(
        update(Message)
        .where(Message.id.in_(ids))
        .values(vars_ciphertext=None)
        .execution_options(synchronize_session=False)
    )
    return int(result.rowcount or 0)  # type: ignore[attr-defined]


def purge_messages(session: Session, before: dt.datetime, batch: int) -> int:
    ids = select(Message.id).where(Message.queued_at < before).limit(batch)
    result = session.execute(
        delete(Message).where(Message.id.in_(ids)).execution_options(synchronize_session=False)
    )
    return int(result.rowcount or 0)  # type: ignore[attr-defined]


# --- inbound events ---------------------------------------------------------------------------


def insert_inbound(session: Session, **values: Any) -> InboundEvent:
    row = InboundEvent(tenant_id=current_tenant_id(session), **values)
    session.add(row)
    session.flush()
    return row


def replies_since(session: Session, phone_bidx: bytes, since: dt.datetime) -> int:
    value: int = session.execute(
        select(func.count())
        .select_from(InboundEvent)
        .where(
            InboundEvent.phone_bidx == phone_bidx,
            InboundEvent.replied.is_(True),
            InboundEvent.received_at >= since,
        )
    ).scalar_one()
    return value


def stop_key_versions(session: Session) -> list[int]:
    """Key versions the school's inbound STOPs can be indexed under: every version it ever had.
    Not read from the STOPs: this is asked for each message, and they are a few rows among all
    the inbound messages (NFR-PERF-036)."""
    stmt = text(
        "SELECT key_version FROM core.tenant_keys WHERE tenant_id = core.current_tenant() "
        "ORDER BY key_version"
    )
    return list(session.scalars(stmt))


def last_inbound_at(
    session: Session,
    digests: Collection[bytes],
    *,
    kind: str,
    outcomes: Collection[str] | None = None,
) -> dt.datetime | None:
    """When the newest inbound message of ``kind`` (with one of ``outcomes``) came from a number
    (its blind index under one or more key versions)."""
    stmt = select(func.max(InboundEvent.received_at)).where(
        InboundEvent.phone_bidx.in_(list(digests)), InboundEvent.kind == kind
    )
    if outcomes is not None:
        stmt = stmt.where(InboundEvent.outcome.in_(list(outcomes)))
    value: dt.datetime | None = session.execute(stmt).scalar_one()
    return value


def mark_inbound(session: Session, event_id: uuid.UUID, *, replied: bool, outcome: str) -> None:
    session.execute(
        update(InboundEvent)
        .where(InboundEvent.id == event_id)
        .values(replied=replied, outcome=outcome)
        .execution_options(synchronize_session=False)
    )


def purge_inbound(
    session: Session, before: dt.datetime, batch: int, *, lifting_outcomes: Collection[str]
) -> int:
    """Delete inbound rows older than ``before``, oldest first. The STOP that still blocks its
    number is kept (FR-MSG-120): a STOP goes only once the same number sent a newer STOP or asked
    to join again."""
    later = aliased(InboundEvent)
    newer = exists().where(
        later.tenant_id == InboundEvent.tenant_id,
        later.phone_bidx == InboundEvent.phone_bidx,
        later.received_at > InboundEvent.received_at,
        or_(
            later.kind == "stop",
            and_(later.kind == "join", later.outcome.in_(list(lifting_outcomes))),
        ),
    )
    ids = (
        select(InboundEvent.id)
        .where(InboundEvent.received_at < before, or_(InboundEvent.kind != "stop", newer))
        .order_by(InboundEvent.received_at, InboundEvent.id)
        .limit(batch)
    )
    result = session.execute(
        delete(InboundEvent)
        .where(InboundEvent.id.in_(ids))
        .execution_options(synchronize_session=False)
    )
    return int(result.rowcount or 0)  # type: ignore[attr-defined]


# --- provider events (webhook inbox) ----------------------------------------------------------


def insert_provider_event(session: Session, **values: Any) -> uuid.UUID | None:
    """Store one event; ``None`` when its key was stored before (Meta retries for days)."""
    tenant_id = current_tenant_id(session)
    stmt = (
        insert(ProviderEvent)
        .values(tenant_id=tenant_id, **values)
        .on_conflict_do_nothing(constraint="provider_events_key")
        .returning(ProviderEvent.id)
    )
    value: uuid.UUID | None = session.execute(stmt).scalar_one_or_none()
    return value


def set_event_payload(session: Session, event_id: uuid.UUID, payload: bytes) -> None:
    session.execute(
        update(ProviderEvent)
        .where(ProviderEvent.id == event_id)
        .values(payload_ciphertext=payload)
        .execution_options(synchronize_session=False)
    )


def pending_events(session: Session, limit: int) -> list[ProviderEvent]:
    """Events waiting to be applied, oldest first, locked (``SKIP LOCKED``: two workers never
    apply the same event)."""
    return list(
        session.scalars(
            select(ProviderEvent)
            .where(ProviderEvent.status == "received")
            .order_by(ProviderEvent.event_at.asc().nulls_first(), ProviderEvent.received_at)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
    )


AWAITING_SEND: Final = "awaiting_send"


def awaiting_status_events(session: Session, provider_message_id: str) -> list[ProviderEvent]:
    """Delivery statuses for Meta message ``provider_message_id`` that arrived before its send
    was recorded (D56): set aside as ``ignored`` with ``error_code = 'awaiting_send'``, or
    still ``received``. Oldest first, locked and waiting for an inbox run that holds one, so
    a status the inbox is setting aside right now is seen once it commits."""
    return list(
        session.scalars(
            select(ProviderEvent)
            .where(
                ProviderEvent.event_type == "message_status",
                ProviderEvent.event_key.startswith(
                    f"status:{provider_message_id}:", autoescape=True
                ),
                or_(
                    ProviderEvent.status == "received",
                    and_(
                        ProviderEvent.status == "ignored",
                        ProviderEvent.error_code == AWAITING_SEND,
                    ),
                ),
            )
            .order_by(ProviderEvent.event_at.asc().nulls_first(), ProviderEvent.received_at)
            .with_for_update()
        )
    )


def finish_event(
    session: Session,
    event_id: uuid.UUID,
    *,
    status: str,
    attempts: int,
    error_code: str | None,
) -> None:
    values: dict[str, Any] = {"status": status, "attempts": attempts, "error_code": error_code}
    values["processed_at"] = None if status == "received" else func.now()
    session.execute(
        update(ProviderEvent)
        .where(ProviderEvent.id == event_id)
        .values(**values)
        .execution_options(synchronize_session=False)
    )


def purge_provider_events(session: Session, before: dt.datetime, batch: int) -> int:
    ids = (
        select(ProviderEvent.id)
        .where(ProviderEvent.processed_at.is_not(None), ProviderEvent.processed_at < before)
        .limit(batch)
    )
    result = session.execute(
        delete(ProviderEvent)
        .where(ProviderEvent.id.in_(ids))
        .execution_options(synchronize_session=False)
    )
    return int(result.rowcount or 0)  # type: ignore[attr-defined]


# --- DEK rotation (SEC-012) ----------------------------------------------------------------


def _header_version(value: Any) -> Any:
    # Ciphertext header: format(1) | key_version(2, big-endian) | ... (app.core.crypto).
    return func.get_byte(value, 1) * 256 + func.get_byte(value, 2)


def stale_message_vars(session: Session, version: int, limit: int) -> list[Message]:
    return list(
        session.scalars(
            select(Message)
            .where(
                Message.vars_ciphertext.is_not(None),
                _header_version(Message.vars_ciphertext) != version,
            )
            .order_by(Message.id)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
    )


def stale_event_payloads(session: Session, version: int, limit: int) -> list[ProviderEvent]:
    return list(
        session.scalars(
            select(ProviderEvent)
            .where(
                ProviderEvent.payload_ciphertext.is_not(None),
                _header_version(ProviderEvent.payload_ciphertext) != version,
            )
            .order_by(ProviderEvent.id)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
    )


def stale_optin_indexes(session: Session, version: int, limit: int) -> list[Optin]:
    return list(
        session.scalars(
            select(Optin)
            .where(Optin.phone_bidx.is_not(None), Optin.phone_key_version != version)
            .order_by(Optin.id)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
    )


def set_message_vars(session: Session, message_id: uuid.UUID, blob: bytes) -> None:
    session.execute(
        update(Message)
        .where(Message.id == message_id)
        .values(vars_ciphertext=blob)
        .execution_options(synchronize_session=False)
    )


def set_optin_index(session: Session, optin_id: uuid.UUID, digest: bytes, version: int) -> None:
    session.execute(
        update(Optin)
        .where(Optin.id == optin_id)
        .values(phone_bidx=digest, phone_key_version=version)
        .execution_options(synchronize_session=False)
    )


# --- data-principal requests (FR-DPDP-009, FR-DPDP-013) -------------------------------------


def current_user_id(session: Session) -> uuid.UUID | None:
    """The signed-in user of the session's transaction (``None`` for system work)."""
    value: object = session.execute(text("SELECT core.current_user_id()")).scalar_one()
    return None if value is None else uuid.UUID(str(value))


def _about(guardian_id: uuid.UUID | None, student_id: uuid.UUID | None) -> Any:
    if (guardian_id is None) == (student_id is None):
        raise ValueError("name exactly one of guardian_id and student_id")
    if guardian_id is not None:
        return Message.guardian_id == guardian_id
    return Message.student_id == student_id


def messages_about(
    session: Session,
    *,
    guardian_id: uuid.UUID | None = None,
    student_id: uuid.UUID | None = None,
    limit: int,
) -> tuple[list[Message], int]:
    """At most ``limit`` messages to a guardian (or about a student), newest first, and the
    full count."""
    where = _about(guardian_id, student_id)
    total = int(session.scalar(select(func.count()).select_from(Message).where(where)) or 0)
    if total == 0:
        return [], 0
    rows = session.scalars(
        select(Message)
        .where(where)
        .order_by(Message.queued_at.desc(), Message.id.desc())
        .limit(limit)
    )
    return list(rows), total


def _not_about(student_ids: Collection[uuid.UUID]) -> ColumnElement[bool]:
    return or_(Message.student_id.is_(None), Message.student_id.not_in(list(student_ids)))


def count_vars_about(
    session: Session,
    *,
    guardian_id: uuid.UUID | None = None,
    student_id: uuid.UUID | None = None,
    keep_students: Collection[uuid.UUID] = (),
) -> int:
    """Messages to a guardian (or about a student) that still hold encrypted variables, without
    those about ``keep_students``."""
    value = session.scalar(
        select(func.count())
        .select_from(Message)
        .where(
            _about(guardian_id, student_id),
            Message.vars_ciphertext.is_not(None),
            _not_about(keep_students),
        )
    )
    return int(value or 0)


def erase_vars_about(
    session: Session,
    *,
    guardian_id: uuid.UUID | None = None,
    student_id: uuid.UUID | None = None,
    keep_students: Collection[uuid.UUID] = (),
) -> int:
    """Erase the encrypted variables of the messages to a guardian (or about a student), like
    the 180-day retention job does, keeping those about ``keep_students``. Returns how many rows
    changed."""
    result = session.execute(
        update(Message)
        .where(
            _about(guardian_id, student_id),
            Message.vars_ciphertext.is_not(None),
            _not_about(keep_students),
        )
        .values(vars_ciphertext=None)
        .execution_options(synchronize_session=False)
    )
    return int(result.rowcount or 0)  # type: ignore[attr-defined]


def inbound_kind_counts(session: Session, phone_bidx: bytes) -> dict[str, int]:
    """How many inbound messages of each kind came from one number (blind index)."""
    rows = session.execute(
        select(InboundEvent.kind, func.count().label("n"))
        .where(InboundEvent.phone_bidx == phone_bidx)
        .group_by(InboundEvent.kind)
        .order_by(InboundEvent.kind)
    )
    return {r.kind: int(r.n) for r in rows}


# --- spend (FR-MSG-032) -------------------------------------------------------------------------


def _ist_month(column: Any) -> Any:
    return cast(func.date_trunc("month", func.timezone("Asia/Kolkata", column)), Date)


def spend_groups(session: Session, since: dt.datetime) -> list[Any]:
    """Messages handed to Meta since ``since``, counted by IST month, kind, purpose, Meta's
    pricing category and type, billable flag and whether they failed (counts only, FR-MSG-032,
    FR-MSG-086)."""
    month = _ist_month(Message.sent_at).label("month")
    failed = (Message.status == "failed").label("failed")
    stmt = (
        select(
            month,
            Message.kind,
            Message.purpose,
            Message.pricing_category,
            Message.pricing_type,
            Message.billable,
            failed,
            func.count().label("n"),
        )
        .where(Message.sent_at.is_not(None), Message.sent_at >= since)
        .group_by(month, Message.kind, Message.purpose, Message.pricing_category)
        .group_by(Message.pricing_type, Message.billable, failed)
    )
    return list(session.execute(stmt))


def auto_replies_by_month(session: Session, since: dt.datetime) -> dict[dt.date, int]:
    """Automatic replies sent since ``since`` per IST month (FR-MSG-018: kind and time only)."""
    month = _ist_month(InboundEvent.received_at).label("month")
    rows = session.execute(
        select(month, func.count().label("n"))
        .where(
            InboundEvent.replied.is_(True),
            InboundEvent.outcome == "auto_reply",
            InboundEvent.received_at >= since,
        )
        .group_by(month)
    )
    return {r.month: int(r.n) for r in rows}


# --- full data export (FR-ADM-001) ------------------------------------------------------------


def export_tables(session: Session) -> list[RecordTable]:
    """The school's messaging records without secrets, hashes, blind indexes or payloads."""
    return [
        dump_table(
            session,
            Account.__table__,
            name="messaging_accounts",
            exclude=("token_ciphertext", "pin_ciphertext", "waba_handle_id"),
        ),
        dump_table(session, MessageTemplate.__table__, name="messaging_templates"),
        dump_table(session, MessagingSettings.__table__, name="messaging_settings"),
        dump_table(
            session,
            Optin.__table__,
            name="messaging_optins",
            exclude=("phone_bidx", "phone_key_version"),
            order_by=("guardian_id", "category", "seq"),
        ),
        dump_table(
            session,
            Message.__table__,
            name="messaging_messages",
            exclude=("phone_bidx", "phone_key_version", "vars_ciphertext", "public_handle_id"),
        ),
        # FP-09 (FR-MSG-073): parents' quick replies to absence messages (codes only).
        dump_table(
            session,
            AbsenceReply.__table__,
            name="messaging_absence_replies",
            order_by=("absent_on", "id"),
        ),
        # Wave T2 (D102; docs/08 §29): join slips and change-of-number slips are about one
        # guardian. Never the code's hash, and no part of a phone number (index, last four
        # digits or the pending new number).
        dump_table(
            session,
            JoinCode.__table__,
            name="messaging_join_codes",
            exclude=("code_hash",),
            order_by=("created_at", "id"),
        ),
        dump_table(
            session,
            ContactChange.__table__,
            name="messaging_contact_changes",
            exclude=(
                "code_hash",
                "old_phone_bidx",
                "old_phone_key_version",
                "old_last4",
                "new_phone_ciphertext",
                "new_last4",
            ),
            order_by=("created_at", "id"),
        ),
    ]


__all__ = [
    "auto_replies_by_month",
    "count_join_codes_of_guardian",
    "count_vars_about",
    "current_optins",
    "current_tenant_id",
    "current_user_id",
    "delete_join_codes_of_guardian",
    "ensure_template_rows",
    "erase_message_vars",
    "erase_vars_about",
    "export_tables",
    "finish_event",
    "get_account",
    "get_message",
    "get_settings",
    "inbound_kind_counts",
    "insert_account",
    "insert_inbound",
    "insert_join_code",
    "insert_messages",
    "insert_optin",
    "insert_provider_event",
    "insert_settings",
    "join_code_by_hash",
    "join_codes_of_guardian",
    "live_account",
    "mark_inbound",
    "mark_join_code_used",
    "message_by_provider_id",
    "messages_about",
    "now",
    "open_handle_ids",
    "optin_history",
    "pending_events",
    "purge_inbound",
    "purge_join_codes",
    "purge_messages",
    "purge_provider_events",
    "replies_since",
    "search_messages",
    "set_account_secrets",
    "set_event_payload",
    "spend_groups",
    "template_for",
    "templates_of",
    "translate_db_error",
    "update_account",
    "update_message",
    "update_settings",
    "update_template",
]
