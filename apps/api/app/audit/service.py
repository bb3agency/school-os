"""Public audit API (SEC-007, FR-AUD-001..003, Invariant 7).

``record`` appends one event to the current tenant's hash chain inside the caller's
transaction: the event commits with the audited change or not at all. Writes for one tenant are
serialised by ``SELECT ... FOR UPDATE`` on ``audit.chain_heads``; different tenants never block
each other.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.audit import repository
from app.audit.hashing import chain_hash, platform_event_dict, tenant_event_dict
from app.audit.schemas import (
    ZERO_HASH,
    ActorType,
    AuditEvent,
    AuditEventInput,
    JsonValue,
    PlatformActorType,
    PlatformAuditEvent,
    PlatformAuditEventInput,
    VerifyResult,
)
from app.core.ids import new_id

__all__ = [
    "PLATFORM_EVENT_HOOKS",
    "AuditContextError",
    "AuditEvent",
    "AuditEventInput",
    "PlatformAuditEvent",
    "PlatformEventHook",
    "VerifyResult",
    "deferred",
    "on_platform_event",
    "platform_event_hooks",
    "record",
    "record_many",
    "record_platform",
    "verify_chain",
    "verify_platform_chain",
]


class AuditContextError(RuntimeError):
    """``record``/``verify_chain`` was called outside a matching ``tenant_session``."""


PlatformEventHook = Callable[[Session, uuid.UUID, uuid.UUID | None, Mapping[str, Any]], None]
PLATFORM_EVENT_HOOKS: dict[str, list[PlatformEventHook]] = {}
"""Tenant-side reactions to a control-plane event copied into a school's chain (ADR-0020;
lead decision D62). ``hook(session, tenant_id, resource_id, summary)`` runs in the school's own
``tenant_session``, in the same transaction that writes the copy, exactly once per event (the
deliverer, ``platform.tenant_audit``, never writes a copy twice). Hooks register by action from
tenant-side modules (which may not import ``app.platform``); see :func:`on_platform_event`."""


def on_platform_event(action: str, hook: PlatformEventHook) -> None:
    """Register ``hook`` for the school-chain copy of platform event ``action`` (idempotent)."""
    hooks = PLATFORM_EVENT_HOOKS.setdefault(action, [])
    if hook not in hooks:
        hooks.append(hook)


def platform_event_hooks(action: str) -> tuple[PlatformEventHook, ...]:
    """The hooks registered in this process for ``action`` (empty when none)."""
    return tuple(PLATFORM_EVENT_HOOKS.get(action, ()))


# Events per statement of a bulk action (:func:`record_many`).
APPEND_BATCH = 500

# Where :func:`deferred` holds back the events of a long transaction.
_HELD = "audit_held_back"


def _held(session: Session) -> list[AuditEventInput] | None:
    """The list events wait in, or ``None`` when they are appended at once: outside
    :func:`deferred`, and inside a savepoint, whose rollback must take its events with it."""
    held: list[AuditEventInput] | None = session.info.get(_HELD)
    return None if held is None or session.in_nested_transaction() else held


@contextmanager
def deferred(session: Session) -> Iterator[None]:
    """Append the events recorded inside this block only when it ends, in their order, in the
    same transaction (FR-DDA-301).

    For a long bulk action that records one event per item (an import and its undo): the first
    event locks the school's chain until the transaction ends, so without this nobody else at the
    school could save anything audited for as long as the whole action takes. An error leaves the
    block without appending: the transaction, and what was done in it, must then roll back (the
    error must not be caught inside the same transaction and the transaction committed). Inside
    the block :func:`record` returns an event that is not in the chain yet (``seq`` 0, no
    hash)."""
    if _HELD in session.info:  # already held back by an outer block
        yield
        return
    held: list[AuditEventInput] = []
    session.info[_HELD] = held
    try:
        yield
    finally:
        session.info.pop(_HELD, None)
    record_many(session, held)


def _now() -> datetime:
    # Microsecond precision matches timestamptz, so the hashed value is exactly what is stored.
    return datetime.now(UTC)


def _not_yet_appended(
    tenant_id: uuid.UUID, actor: uuid.UUID | None, data: AuditEventInput
) -> AuditEvent:
    """What :func:`record` answers inside :func:`deferred`."""
    return AuditEvent(
        id=new_id(),
        tenant_id=tenant_id,
        seq=0,
        occurred_at=_now(),
        actor_type=data.actor_type,
        actor_id=actor,
        action=data.action,
        resource_type=data.resource_type,
        resource_id=data.resource_id,
        summary=data.summary,
        request_id=data.request_id,
        ip_hash=data.ip_hash,
        prev_hash=b"",
        hash=b"",
    )


def record(
    session: Session,
    *,
    action: str,
    resource_type: str,
    resource_id: uuid.UUID | None = None,
    summary: Mapping[str, Any],
    actor_type: ActorType = "user",
    actor_id: uuid.UUID | None = None,
    request_id: str | None = None,
    ip_hash: bytes | None = None,
) -> AuditEvent:
    """Append an audit event to the current tenant's chain, in the caller's transaction.

    Must run inside ``core.db.tenant_session`` (else ``AuditContextError``). ``summary`` holds
    IDs, field names, counts and codes only; personal keys/values, long strings and long digit
    runs are rejected with ``pydantic.ValidationError`` (a ``ValueError``) before anything is
    written. For ``actor_type="user"`` the actor defaults to the session's ``app.user_id``.
    """
    data = AuditEventInput(
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        summary=dict(summary),
        actor_type=actor_type,
        actor_id=actor_id,
        request_id=request_id,
        ip_hash=ip_hash,
    )
    tenant_id = repository.current_tenant(session)
    if tenant_id is None:
        raise AuditContextError("audit.record must run inside tenant_session (no tenant context)")
    actor = data.actor_id
    if actor is None and data.actor_type == "user":
        actor = repository.current_user_id(session)

    held = _held(session)
    if held is not None:
        held.append(data)
        return _not_yet_appended(tenant_id, actor, data)
    last_seq, prev_hash = repository.lock_head(session, tenant_id)
    row: dict[str, Any] = {
        "id": new_id(),
        "tenant_id": tenant_id,
        "seq": last_seq + 1,
        "occurred_at": _now(),
        "actor_type": data.actor_type,
        "actor_id": actor,
        "action": data.action,
        "resource_type": data.resource_type,
        "resource_id": data.resource_id,
        "summary": data.summary,
        "request_id": data.request_id,
        "ip_hash": data.ip_hash,
        "prev_hash": prev_hash,
    }
    row["hash"] = chain_hash(prev_hash, tenant_event_dict(row))
    repository.insert_event(session, row)
    repository.advance_head(session, tenant_id, row["seq"], row["hash"])
    return AuditEvent.model_validate(row)


def record_many(session: Session, items: Sequence[AuditEventInput]) -> None:
    """Append several events of one bulk action in order, as :func:`record` would one by one, with
    the context read and the chain head locked once (a spreadsheet import adds thousands of
    parents, a message to a whole school thousands of messages, each with the same events as one
    by hand; NFR-PERF-004, NFR-PERF-038). The same summary rules and the same chain: the head
    moves with every event, as the database demands (``audit.guard_event_append``), in the
    caller's transaction, ``APPEND_BATCH`` events per statement.

    Nobody else at the school can write an audit event until the caller's transaction ends, so a
    bulk action calls this last."""
    if not items:
        return
    tenant_id = repository.current_tenant(session)
    if tenant_id is None:
        raise AuditContextError("audit.record must run inside tenant_session (no tenant context)")
    held = _held(session)
    if held is not None:
        held.extend(items)
        return
    user_id = repository.current_user_id(session)
    seq, prev_hash = repository.lock_head(session, tenant_id)
    batch: list[dict[str, Any]] = []
    for data in items:
        seq += 1
        actor = data.actor_id
        if actor is None and data.actor_type == "user":
            actor = user_id
        row: dict[str, Any] = {
            "id": new_id(),
            "tenant_id": tenant_id,
            "seq": seq,
            "occurred_at": _now(),
            "actor_type": data.actor_type,
            "actor_id": actor,
            "action": data.action,
            "resource_type": data.resource_type,
            "resource_id": data.resource_id,
            "summary": data.summary,
            "request_id": data.request_id,
            "ip_hash": data.ip_hash,
            "prev_hash": prev_hash,
        }
        row["hash"] = prev_hash = chain_hash(prev_hash, tenant_event_dict(row))
        batch.append(row)
        if len(batch) == APPEND_BATCH:
            repository.append_events(session, batch)
            batch = []
    if batch:
        repository.append_events(session, batch)


def has_event(session: Session, action: str, summary: Mapping[str, Any]) -> bool:
    """Whether the current school's chain already has an ``action`` event whose summary contains
    these keys and values: the chain is append-only, so it is the record that a once-per-school
    step was done (``python -m app.release``). Must run inside ``tenant_session``."""
    tenant_id = repository.current_tenant(session)
    if tenant_id is None:
        raise AuditContextError("audit.has_event must run inside tenant_session")
    return repository.event_exists(session, tenant_id, action, summary)


def has_platform_event(session: Session, action: str, summary: Mapping[str, Any]) -> bool:
    """:func:`has_event` for the control-plane chain (``platform_session``)."""
    return repository.platform_event_exists(session, action, summary)


def record_platform(
    session: Session,
    *,
    action: str,
    resource_type: str,
    resource_id: uuid.UUID | None = None,
    summary: Mapping[str, Any],
    actor_type: PlatformActorType = "operator",
    actor_id: uuid.UUID | None = None,
    subject_tenant_id: uuid.UUID | None = None,
    request_id: str | None = None,
    ip_hash: bytes | None = None,
) -> PlatformAuditEvent:
    """Append an event to the control-plane chain (``platform_session``; one global head)."""
    data = PlatformAuditEventInput(
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        summary=dict(summary),
        actor_type=actor_type,
        actor_id=actor_id,
        subject_tenant_id=subject_tenant_id,
        request_id=request_id,
        ip_hash=ip_hash,
    )
    last_seq, prev_hash = repository.lock_platform_head(session)
    row: dict[str, Any] = {
        "id": new_id(),
        "seq": last_seq + 1,
        "occurred_at": _now(),
        "actor_type": data.actor_type,
        "actor_id": data.actor_id,
        "action": data.action,
        "resource_type": data.resource_type,
        "resource_id": data.resource_id,
        "subject_tenant_id": data.subject_tenant_id,
        "summary": data.summary,
        "request_id": data.request_id,
        "ip_hash": data.ip_hash,
        "prev_hash": prev_hash,
    }
    row["hash"] = chain_hash(prev_hash, platform_event_dict(row))
    repository.insert_platform_event(session, row)
    repository.advance_platform_head(session, row["seq"], row["hash"])
    return PlatformAuditEvent.model_validate(row)


def _check_row(
    row: Mapping[Any, Any],
    expected_seq: int,
    prev_hash: bytes,
    to_dict: Callable[[Mapping[Any, Any]], Mapping[str, JsonValue]],
) -> tuple[int, str] | None:
    """Return ``(first_bad_seq, reason)`` if ``row`` breaks the chain, else ``None``."""
    seq = int(row["seq"])
    if seq < expected_seq:
        return seq, "duplicate_seq"
    if seq > expected_seq:
        return expected_seq, "seq_gap"
    if bytes(row["prev_hash"]) != prev_hash:
        return seq, "prev_hash_mismatch"
    if chain_hash(prev_hash, to_dict(row)) != bytes(row["hash"]):
        return seq, "hash_mismatch"
    return None


def _check_head(
    head: tuple[int, bytes] | None, last_seq: int, last_hash: bytes
) -> tuple[int, str] | None:
    if head is None:
        return (last_seq, "head_missing") if last_seq else None
    head_seq, head_hash = head
    if head_seq != last_seq:
        return min(head_seq, last_seq) + 1, "head_mismatch"
    if head_seq and head_hash != last_hash:
        return last_seq, "head_mismatch"
    return None


def _walk(
    rows: Iterable[Mapping[Any, Any]],
    to_dict: Callable[[Mapping[Any, Any]], Mapping[str, JsonValue]],
    start_seq: int,
    start_prev_hash: bytes,
) -> tuple[VerifyResult | None, int, bytes]:
    """Check the rows; return ``(problem or None, last seq walked intact, its hash)``."""
    expected = start_seq
    prev = start_prev_hash
    for row in rows:
        problem = _check_row(row, expected, prev, to_dict)
        if problem is not None:
            return VerifyResult(False, expected - start_seq, *problem), expected - 1, prev
        prev = bytes(row["hash"])
        expected += 1
    return None, expected - 1, prev


def verify_live(
    rows: Iterable[Mapping[Any, Any]],
    read_head: Callable[[], tuple[int, bytes] | None],
    count_between: Callable[[int, int], int],
    to_dict: Callable[[Mapping[Any, Any]], Mapping[str, JsonValue]],
    *,
    start_seq: int = 1,
    start_prev_hash: bytes = ZERO_HASH,
) -> tuple[VerifyResult, int, bytes]:
    """Verify a chain that may grow while it is walked (YP-01; READ COMMITTED).

    The walk sees the events committed when its query started. The head is read *after* the
    walk: an event and its head move commit together, so a head beyond the last event walked is
    an append committed meanwhile, accepted when every event up to that head exists now (the
    next run checks their hashes). A head behind the walk (rolled back, or an event appended
    behind the app's back) or missing events (a deleted tail) is a break, as before. Returns
    the result and the seq and hash of the last event verified intact (the checkpoint)."""
    problem, last_seq, last_hash = _walk(rows, to_dict, start_seq, start_prev_hash)
    if problem is not None:
        return problem, last_seq, last_hash
    checked = last_seq - start_seq + 1
    head = read_head()
    if head is not None and head[0] > last_seq:
        if count_between(last_seq, head[0]) == head[0] - last_seq:
            return VerifyResult(True, checked), last_seq, last_hash
        return VerifyResult(False, checked, last_seq + 1, "head_mismatch"), last_seq, last_hash
    head_problem = _check_head(head, last_seq, last_hash)
    if head_problem is not None:
        return VerifyResult(False, checked, *head_problem), last_seq, last_hash
    return VerifyResult(True, checked), last_seq, last_hash


def verify_chain_live(session: Session, tenant_id: uuid.UUID) -> tuple[VerifyResult, int, bytes]:
    """Verify one tenant's whole chain while it may grow (:func:`verify_live`); also returns
    the last event verified. Run in ``tenant_session(tenant_id)``."""
    if repository.current_tenant(session) != tenant_id:
        raise AuditContextError("verify_chain must run inside tenant_session(tenant_id)")
    return verify_live(
        repository.iter_events(session, tenant_id),
        lambda: repository.get_head(session, tenant_id),
        lambda after, upto: repository.count_events_between(session, tenant_id, after, upto),
        tenant_event_dict,
    )


def verify_chain(session: Session, tenant_id: uuid.UUID) -> VerifyResult:
    """Verify one tenant's chain (run in ``tenant_session(tenant_id)``; SEC-007). Appends
    committed while it runs are not breaks (YP-01)."""
    return verify_chain_live(session, tenant_id)[0]


def verify_platform_chain(session: Session) -> VerifyResult:
    """Verify the control-plane chain (run in ``platform_session``; appends committed while it
    runs are not breaks, YP-01)."""
    return verify_live(
        repository.iter_platform_events(session),
        lambda: repository.get_platform_head(session),
        lambda after, upto: repository.count_platform_events_between(session, after, upto),
        platform_event_dict,
    )[0]
