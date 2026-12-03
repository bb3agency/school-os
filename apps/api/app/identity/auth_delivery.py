"""Delivery of ``auth.events`` into the audit chains (FR-ACC-017; ADR-0080 decision 12; invariant
7).

An account lives in schema ``auth`` under its own role, so its changes cannot share a transaction
with a school's audit chain. Each change writes one ``auth.events`` row in its own transaction;
:func:`deliver_pending` (Celery ``identity.deliver_auth_events``, every 15 seconds, both modes)
copies it, the way ``platform.tenant_audit`` does:

- **staff**: into the chain of every school where the person is an active member, and the school the
  actor acted in. Someone whose only school still waits for their answer: that school. Nobody's
  school: the row alone is the record.
- **operator**: into the platform chain (shared deployment; a dedicated host has no operators).

Exactly once per chain: the event's id travels in the summary (``auth_event_id``); the writer takes
an advisory lock on it and looks for a copy first, so a crash between the chain's commit and
``delivered_at`` writes nothing twice. A row that fails waits (doubling, at most an hour) and is
tried again for ever; ``security.auth.event_delivery_failed`` carries its id and a code.

In the same transaction as a school's copy run ``identity.LOCKED_HOOKS`` (a lock) and
``identity.ACCOUNT_HOOKS`` (anything else): the notices to the person and, for an admin's reset, the
owner.
"""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass
from typing import Final

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.audit import service as audit
from app.core.db import auth_session, platform_session, tenant_session
from app.core.logging import get_logger
from app.identity import auth_repository as repo
from app.identity import service as identity
from app.identity.accounts import EVENT_RESOURCE
from app.identity.auth_config import auth_config
from app.identity.auth_models import AuthEvent

log = get_logger(__name__)

EVENT_KEY: Final = "auth_event_id"
LOCKED_ACTION: Final = "auth.login.locked"
_LOCK_SQL = text("SELECT pg_catalog.pg_advisory_xact_lock(:k)")


@dataclass(frozen=True, slots=True)
class DeliveryResult:
    delivered: int = 0
    failed: int = 0


def _lock(session: Session, event_id: uuid.UUID) -> None:
    key = int.from_bytes(event_id.bytes[8:], "big", signed=True)
    session.execute(_LOCK_SQL, {"k": key})


def _to_school(event: AuthEvent, home: identity.AccountSchool) -> None:
    marker = {EVENT_KEY: str(event.id)}
    own = event.actor_type == "self"
    # The admin is a member of the school they acted in, and of no other that gets a copy.
    admin = event.actor_type == "admin" and event.tenant_id == home.tenant_id
    with tenant_session(home.tenant_id, home.user_id) as session:
        _lock(session, event.id)
        if audit.has_event(session, event.action, marker):
            return
        member = home.membership_id
        audit.record(
            session,
            action=event.action,
            resource_type="membership" if member is not None else EVENT_RESOURCE,
            resource_id=member or event.account_id,
            summary={
                **event.summary,
                **marker,
                "by": event.actor_type,
                **({"membership_id": member} if member is not None else {}),
            },
            actor_type="user" if (own and home.user_id is not None) or admin else "system",
            actor_id=home.user_id if own else event.actor_id if admin else None,
            request_id=event.request_id,
        )
        if member is None or home.user_id is None:
            return
        if event.action == LOCKED_ACTION:
            for locked in identity.LOCKED_HOOKS:
                locked(session, home.tenant_id, home.user_id, member, "password")
            return
        for hook in identity.ACCOUNT_HOOKS:
            hook(session, home.tenant_id, home.user_id, member, event.action, event.id)


def _to_platform(event: AuthEvent) -> None:
    marker = {EVENT_KEY: str(event.id)}
    with platform_session() as session:
        _lock(session, event.id)
        if audit.has_platform_event(session, event.action, marker):
            return
        operator = event.actor_type == "operator"
        audit.record_platform(
            session,
            action=event.action,
            resource_type=EVENT_RESOURCE,
            resource_id=event.account_id,
            summary={**event.summary, **marker, "by": event.actor_type},
            actor_type="operator" if operator else "system",
            actor_id=event.actor_id if operator else None,
            request_id=event.request_id,
        )


def _deliver(event: AuthEvent) -> None:
    if event.realm == "operator":
        _to_platform(event)
        return
    homes = identity.schools_of_account(str(event.account_id), acted_in=event.tenant_id)
    for home in homes:
        _to_school(event, home)


def _code(exc: Exception) -> str:
    if isinstance(exc, DBAPIError):
        return "db_error"
    if isinstance(exc, ValueError):
        return "summary_rejected"
    return "delivery_failed"


def deliver_pending(limit: int | None = None) -> DeliveryResult:
    """Deliver up to ``limit`` events, oldest first; a failing one does not hold up the others."""
    numbers = auth_config().events
    delivered = failed = 0
    skip: list[int] = []
    for _ in range(limit or numbers.delivery_batch):
        with auth_session() as session:
            event = repo.claim_event(session, skip)
            if event is None:
                break
            try:
                _deliver(event)
            except Exception as exc:  # this event only; tried again later
                attempts = event.attempts + 1
                wait = min(2 ** min(attempts, 12), numbers.retry_minutes_max * 60)
                repo.mark_event_failed(
                    session,
                    event.seq,
                    attempts=attempts,
                    code=_code(exc),
                    retry_at=repo.now() + dt.timedelta(seconds=wait),
                )
                skip.append(event.seq)
                failed += 1
                level = log.error if attempts >= numbers.stuck_after_attempts else log.warning
                level(
                    "security.auth.event_delivery_failed",
                    resource_id=event.id,
                    action=event.action,
                    error_code=_code(exc),
                    error_type=type(exc).__name__,
                    attempt=attempts,
                )
                continue
            repo.mark_event_delivered(session, event.seq)
        delivered += 1
    return DeliveryResult(delivered, failed)


def purge() -> dict[str, int]:
    """Nightly: expired tickets, links and sessions after ``purge.keep_days``; delivered events
    after ``events.retention_days``."""
    numbers = auth_config()
    moment = repo.now()
    with auth_session(statement_timeout_ms=60_000) as session:
        counts = repo.purge_expired(
            session, before=moment - dt.timedelta(days=numbers.purge.keep_days)
        )
        counts["events"] = repo.purge_events(
            session, before=moment - dt.timedelta(days=numbers.events.retention_days)
        )
    return counts


__all__ = ["EVENT_KEY", "DeliveryResult", "deliver_pending", "purge"]
