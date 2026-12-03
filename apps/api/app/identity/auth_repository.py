"""Database access of schema ``auth`` (``auth_session()`` only; ADR-0080).

Locking: every flow that changes an account takes :func:`lock_account` first and only then reads
tickets, credentials or authenticators, so two requests about one account run one after the other.
A refresh locks its session row alone.
"""

from __future__ import annotations

import datetime as dt
import os
import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy import CursorResult, delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.ids import new_id
from app.identity.auth_keys import SALT_BYTES
from app.identity.auth_models import (
    Account,
    Authenticator,
    AuthEvent,
    AuthSession,
    Credential,
    Link,
    LinkPurpose,
    Realm,
    RecoveryCode,
    SupportSession,
    Ticket,
    TicketStep,
)
from app.identity.hashing import StoredPassword


def now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def _count(result: Any) -> int:
    assert isinstance(result, CursorResult)  # noqa: S101 - DML always gives one
    return int(result.rowcount or 0)


# --- accounts ----------------------------------------------------------------------------------


def account_by_identifier(session: Session, realm: Realm, identifier: str) -> Account | None:
    """By sign-in name, or by e-mail: a staff member's only once confirmed. One statement either
    way, so a name and an address cost the same."""
    by_email = Account.email == identifier
    if realm == "staff":
        match = or_(
            Account.sign_in_name == identifier, by_email & Account.email_confirmed_at.is_not(None)
        )
    else:
        match = by_email
    return session.scalars(select(Account).where(Account.realm == realm, match)).one_or_none()


def account_by_name(session: Session, sign_in_name: str) -> Account | None:
    return session.scalars(
        select(Account).where(Account.sign_in_name == sign_in_name)
    ).one_or_none()


def get_account(session: Session, account_id: uuid.UUID) -> Account | None:
    return session.get(Account, account_id)


def lock_account(session: Session, account_id: uuid.UUID) -> Account | None:
    stmt = (
        select(Account)
        .where(Account.id == account_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return session.scalars(stmt).one_or_none()


def taken_names(session: Session, names: Sequence[str]) -> set[str]:
    stmt = select(Account.sign_in_name).where(Account.sign_in_name.in_(names))
    return {n for n in session.scalars(stmt) if n is not None}


def names_by_id(session: Session, ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, str]:
    stmt = select(Account.id, Account.sign_in_name).where(
        Account.id.in_(ids), Account.sign_in_name.is_not(None)
    )
    return {row.id: row.sign_in_name for row in session.execute(stmt)}


def others_event_since(
    session: Session,
    account_id: uuid.UUID,
    actions: Sequence[str],
    since: dt.datetime,
    school: uuid.UUID,
) -> bool:
    """Whether one of ``actions`` happened to the account after ``since``, not by the person and not
    for ``school``."""
    stmt = select(AuthEvent.seq).where(
        AuthEvent.occurred_at > since,
        AuthEvent.account_id == account_id,
        AuthEvent.action.in_(actions),
        AuthEvent.actor_type != "self",
        AuthEvent.tenant_id.is_distinct_from(school),
    )
    return session.execute(stmt.limit(1)).first() is not None


# --- credentials ---------------------------------------------------------------------------------


def get_credential(session: Session, account_id: uuid.UUID) -> Credential | None:
    stmt = (
        select(Credential)
        .where(Credential.account_id == account_id)
        .execution_options(populate_existing=True)
    )
    return session.scalars(stmt).one_or_none()


def set_credential(
    session: Session,
    account_id: uuid.UUID,
    stored: StoredPassword,
    *,
    one_time_until: dt.datetime | None = None,
) -> None:
    row = get_credential(session, account_id)
    if row is None:
        row = Credential(account_id=account_id)
        session.add(row)
    row.password_hash = stored.phc
    row.key_id = stored.key_id
    row.one_time = one_time_until is not None
    row.expires_at = one_time_until
    row.set_at = now()
    session.flush()
    session.execute(update(Account).where(Account.id == account_id).values(consecutive_failures=0))


# --- authenticators and recovery codes ------------------------------------------------------------


def authenticator(session: Session, account_id: uuid.UUID, status: str) -> Authenticator | None:
    stmt = (
        select(Authenticator)
        .where(Authenticator.account_id == account_id, Authenticator.status == status)
        .execution_options(populate_existing=True)
    )
    return session.scalars(stmt).one_or_none()


def remove_authenticators(session: Session, account_id: uuid.UUID, *statuses: str) -> int:
    stmt = delete(Authenticator).where(
        Authenticator.account_id == account_id, Authenticator.status.in_(statuses)
    )
    return _count(session.execute(stmt))


def replace_recovery_codes(
    session: Session, account_id: uuid.UUID, digests: Sequence[bytes], key_id: str
) -> None:
    session.execute(delete(RecoveryCode).where(RecoveryCode.account_id == account_id))
    session.add_all(
        RecoveryCode(id=new_id(), account_id=account_id, digest=d, key_id=key_id) for d in digests
    )
    session.flush()


def spend_recovery_code(
    session: Session, account_id: uuid.UUID, digests: Sequence[tuple[str, bytes]]
) -> bool:
    """Spend the one unused code that matches (database time: the row itself decides the race)."""
    for key_id, digest in digests:
        stmt = (
            update(RecoveryCode)
            .where(
                RecoveryCode.account_id == account_id,
                RecoveryCode.key_id == key_id,
                RecoveryCode.digest == digest,
                RecoveryCode.used_at.is_(None),
            )
            .values(used_at=func.now())
        )
        if _count(session.execute(stmt)) == 1:
            return True
    return False


def recovery_codes_left(session: Session, account_id: uuid.UUID) -> int:
    stmt = select(func.count()).where(
        RecoveryCode.account_id == account_id, RecoveryCode.used_at.is_(None)
    )
    return int(session.execute(stmt).scalar_one())


# --- sessions ------------------------------------------------------------------------------------


def add_session(
    session: Session, account_id: uuid.UUID, *, mfa: bool, hours: int, moment: dt.datetime
) -> AuthSession:
    row = AuthSession(
        id=new_id(),
        account_id=account_id,
        salt=os.urandom(SALT_BYTES),
        generation=1,
        mfa=mfa,
        auth_time=moment,
        created_at=moment,
        rotated_at=moment,
        expires_at=moment + dt.timedelta(hours=hours),
    )
    session.add(row)
    session.flush()
    return row


def lock_session(session: Session, session_id: uuid.UUID) -> AuthSession | None:
    stmt = (
        select(AuthSession)
        .where(AuthSession.id == session_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return session.scalars(stmt).one_or_none()


def open_sessions(session: Session, account_id: uuid.UUID) -> int:
    stmt = select(func.count()).where(
        AuthSession.account_id == account_id,
        AuthSession.ended_at.is_(None),
        AuthSession.expires_at > func.now(),
    )
    return int(session.execute(stmt).scalar_one())


def end_sessions(
    session: Session, account_id: uuid.UUID, reason: str, *, keep: uuid.UUID | None = None
) -> list[uuid.UUID]:
    """End the open sessions (but ``keep``) and return their ids, for ``ended_sessions.mark``."""
    stmt = update(AuthSession).where(
        AuthSession.account_id == account_id, AuthSession.ended_at.is_(None)
    )
    if keep is not None:
        stmt = stmt.where(AuthSession.id != keep)
    ended = stmt.values(ended_at=func.now(), end_reason=reason).returning(AuthSession.id)
    return list(session.scalars(ended.execution_options(synchronize_session=False)))


def oldest_open_sessions(
    session: Session, account_id: uuid.UUID, beyond: int
) -> Sequence[AuthSession]:
    """The open sessions that are too many when ``beyond`` newer ones are kept."""
    stmt = (
        select(AuthSession)
        .where(
            AuthSession.account_id == account_id,
            AuthSession.ended_at.is_(None),
            AuthSession.expires_at > func.now(),
        )
        .order_by(AuthSession.created_at.desc(), AuthSession.id.desc())
        .offset(beyond)
        .with_for_update()
    )
    return session.scalars(stmt).all()


def password_failed(session: Session, account_id: uuid.UUID) -> int:
    """One more wrong password in a row; returns how many."""
    stmt = (
        update(Account)
        .where(Account.id == account_id)
        .values(consecutive_failures=Account.consecutive_failures + 1)
        .returning(Account.consecutive_failures)
        .execution_options(synchronize_session=False)
    )
    return session.execute(stmt).scalar_one_or_none() or 0


# --- break-glass support sessions -----------------------------------------------------------------


def add_support_session(
    session: Session,
    *,
    assertion_id: uuid.UUID,
    subject: uuid.UUID,
    request_id: uuid.UUID,
    tenant_id: uuid.UUID,
    auth_time: dt.datetime,
    hours: int,
    moment: dt.datetime,
) -> SupportSession | None:
    """``None`` when the assertion was used before: of two requests at once, one gets the row."""
    stmt = (
        insert(SupportSession)
        .values(
            id=new_id(),
            assertion_id=assertion_id,
            subject=subject,
            request_id=request_id,
            tenant_id=tenant_id,
            salt=os.urandom(SALT_BYTES),
            generation=1,
            auth_time=auth_time,
            created_at=moment,
            rotated_at=moment,
            expires_at=moment + dt.timedelta(hours=hours),
        )
        .on_conflict_do_nothing(index_elements=[SupportSession.assertion_id])
        .returning(SupportSession)
    )
    return session.scalars(stmt).one_or_none()


def lock_support_session(session: Session, session_id: uuid.UUID) -> SupportSession | None:
    stmt = (
        select(SupportSession)
        .where(SupportSession.id == session_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return session.scalars(stmt).one_or_none()


def end_support_sessions(
    session: Session,
    subject: uuid.UUID,
    reason: str,
    *,
    request_id: uuid.UUID | None = None,
    keep: uuid.UUID | None = None,
) -> list[uuid.UUID]:
    stmt = update(SupportSession).where(
        SupportSession.subject == subject, SupportSession.ended_at.is_(None)
    )
    if request_id is not None:
        stmt = stmt.where(SupportSession.request_id == request_id)
    if keep is not None:
        stmt = stmt.where(SupportSession.id != keep)
    ended = stmt.values(ended_at=func.now(), end_reason=reason).returning(SupportSession.id)
    return list(session.scalars(ended.execution_options(synchronize_session=False)))


# --- tickets -------------------------------------------------------------------------------------


def add_ticket(
    session: Session, account_id: uuid.UUID, step: TicketStep, *, mfa_done: bool, minutes: int
) -> Ticket:
    moment = now()
    row = Ticket(
        id=new_id(),
        account_id=account_id,
        step=step,
        salt=os.urandom(SALT_BYTES),
        mfa_done=mfa_done,
        failures=0,
        created_at=moment,
        expires_at=moment + dt.timedelta(minutes=minutes),
    )
    session.add(row)
    session.flush()
    return row


def get_ticket(session: Session, ticket_id: uuid.UUID) -> Ticket | None:
    stmt = select(Ticket).where(Ticket.id == ticket_id).execution_options(populate_existing=True)
    return session.scalars(stmt).one_or_none()


def void_tickets(session: Session, account_id: uuid.UUID) -> None:
    stmt = (
        update(Ticket)
        .where(Ticket.account_id == account_id, Ticket.used_at.is_(None))
        .values(used_at=func.now())
    )
    session.execute(stmt.execution_options(synchronize_session=False))


# --- links ---------------------------------------------------------------------------------------


def add_link(
    session: Session,
    account_id: uuid.UUID,
    purpose: LinkPurpose,
    *,
    email: str | None,
    lifetime: dt.timedelta,
    send: bool,
) -> Link:
    """A new link; an unused one of the same purpose ends (only the newest e-mail works)."""
    void_links(session, account_id, purpose)
    moment = now()
    row = Link(
        id=new_id(),
        account_id=account_id,
        purpose=purpose,
        salt=os.urandom(SALT_BYTES),
        email=email,
        created_at=moment,
        expires_at=moment + lifetime,
        delivery="queued" if send else "none",
        attempts=0,
        next_attempt_at=moment if send else None,
    )
    session.add(row)
    session.flush()
    return row


def get_link(session: Session, link_id: uuid.UUID) -> Link | None:
    return session.scalars(
        select(Link).where(Link.id == link_id).execution_options(populate_existing=True)
    ).one_or_none()


def spend_link(session: Session, link_id: uuid.UUID) -> bool:
    """Single use: of two requests with the same link, one gets ``True``."""
    stmt = (
        update(Link)
        .where(Link.id == link_id, Link.used_at.is_(None), Link.expires_at > func.now())
        .values(used_at=func.now())
    )
    return _count(session.execute(stmt.execution_options(synchronize_session=False))) == 1


def void_links(session: Session, account_id: uuid.UUID, *purposes: LinkPurpose) -> None:
    stmt = (
        update(Link)
        .where(Link.account_id == account_id, Link.used_at.is_(None), Link.purpose.in_(purposes))
        .values(used_at=func.now())
    )
    session.execute(stmt.execution_options(synchronize_session=False))


def claim_links_to_send(session: Session, limit: int, max_attempts: int) -> list[Link]:
    """Queued e-mails whose time has come, marked ``sending`` (at most once per attempt)."""
    stmt = (
        select(Link)
        .where(
            Link.delivery == "queued",
            Link.next_attempt_at <= func.now(),
            Link.used_at.is_(None),
            Link.expires_at > func.now(),
            Link.attempts < max_attempts,
        )
        .order_by(Link.next_attempt_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    rows = list(session.scalars(stmt))
    for row in rows:
        row.delivery = "sending"
        row.attempts += 1
    session.flush()
    return rows


def set_link_delivery(
    session: Session, link_id: uuid.UUID, delivery: str, *, retry_at: dt.datetime | None = None
) -> None:
    stmt = (
        update(Link)
        .where(Link.id == link_id, Link.delivery == "sending")
        .values(delivery=delivery, next_attempt_at=retry_at)
    )
    session.execute(stmt.execution_options(synchronize_session=False))


# --- events --------------------------------------------------------------------------------------


def claim_event(session: Session, skip: Sequence[int]) -> AuthEvent | None:
    stmt = (
        select(AuthEvent)
        .where(
            AuthEvent.delivered_at.is_(None),
            or_(AuthEvent.next_attempt_at.is_(None), AuthEvent.next_attempt_at <= func.now()),
        )
        .order_by(AuthEvent.seq)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if skip:
        stmt = stmt.where(AuthEvent.seq.not_in(skip))
    return session.scalars(stmt).one_or_none()


def mark_event_delivered(session: Session, seq: int) -> None:
    stmt = update(AuthEvent).where(AuthEvent.seq == seq)
    session.execute(stmt.values(delivered_at=func.now(), last_error=None))


def mark_event_failed(
    session: Session, seq: int, *, attempts: int, code: str, retry_at: dt.datetime
) -> None:
    stmt = update(AuthEvent).where(AuthEvent.seq == seq)
    session.execute(stmt.values(attempts=attempts, last_error=code, next_attempt_at=retry_at))


# --- housekeeping ---------------------------------------------------------------------------------


def purge_expired(session: Session, *, before: dt.datetime) -> dict[str, int]:
    return {
        "tickets": _count(session.execute(delete(Ticket).where(Ticket.expires_at < before))),
        "links": _count(session.execute(delete(Link).where(Link.expires_at < before))),
        "sessions": _count(
            session.execute(delete(AuthSession).where(AuthSession.expires_at < before))
        ),
        "support_sessions": _count(
            session.execute(delete(SupportSession).where(SupportSession.expires_at < before))
        ),
    }


def purge_events(session: Session, *, before: dt.datetime) -> int:
    stmt = delete(AuthEvent).where(
        AuthEvent.delivered_at.is_not(None), AuthEvent.occurred_at < before
    )
    return _count(session.execute(stmt))
