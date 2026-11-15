"""Database access for contact update requests (0107_contact_changes; FP-06, FR-MSG-076..085).

Callers inside ``app.messaging`` only, inside a ``core.db.tenant_session`` (RLS: one school).
``sos_app`` may update only the decision columns of ``msg.contact_changes`` and delete rows for
the retention job.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Collection, Sequence
from typing import Any

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import Session

from app.messaging.models import ContactChange, InboundEvent, Message
from app.messaging.repository import current_tenant_id

OPEN: tuple[str, ...] = ("issued", "pending")


def _header_version(value: Any) -> Any:
    # Ciphertext header: format(1) | key_version(2, big-endian) | ... (app.core.crypto).
    return func.get_byte(value, 1) * 256 + func.get_byte(value, 2)


def insert(session: Session, **values: Any) -> ContactChange:
    row = ContactChange(tenant_id=current_tenant_id(session), **values)
    session.add(row)
    session.flush()
    return row


def get(session: Session, change_id: uuid.UUID, *, lock: bool = False) -> ContactChange | None:
    stmt = select(ContactChange).where(ContactChange.id == change_id)
    if lock:
        stmt = stmt.with_for_update()
    return session.scalars(stmt, execution_options={"populate_existing": True}).one_or_none()


def by_code_hash(session: Session, code_hash: bytes) -> ContactChange | None:
    return session.scalars(
        select(ContactChange).where(ContactChange.code_hash == code_hash).with_for_update(),
        execution_options={"populate_existing": True},
    ).one_or_none()


def set_values(session: Session, change_id: uuid.UUID, values: dict[str, Any]) -> ContactChange:
    """Update the decision columns and bump ``version``."""
    row: ContactChange = session.scalars(
        update(ContactChange)
        .where(ContactChange.id == change_id)
        .values(**values, version=ContactChange.version + 1)
        .returning(ContactChange),
        execution_options={"populate_existing": True, "synchronize_session": False},
    ).one()
    return row


def supersede_open(
    session: Session, guardian_id: uuid.UUID, *, statuses: Sequence[str], keep: uuid.UUID | None
) -> int:
    """Mark the guardian's open rows in ``statuses`` (except ``keep``) ``superseded`` and erase
    any pending number."""
    stmt = (
        update(ContactChange)
        .where(ContactChange.guardian_id == guardian_id, ContactChange.status.in_(list(statuses)))
        .values(
            status="superseded",
            new_phone_ciphertext=None,
            version=ContactChange.version + 1,
        )
        .execution_options(synchronize_session=False)
    )
    if keep is not None:
        stmt = stmt.where(ContactChange.id != keep)
    return int(session.execute(stmt).rowcount or 0)  # type: ignore[attr-defined]


def listed(
    session: Session,
    *,
    statuses: Collection[str] | None,
    guardian_ids: Collection[uuid.UUID] | None,
    limit: int,
) -> list[ContactChange]:
    """Rows newest first (``statuses`` None: every status; ``guardian_ids`` None: every
    guardian)."""
    stmt = select(ContactChange)
    if statuses is not None:
        stmt = stmt.where(ContactChange.status.in_(list(statuses)))
    if guardian_ids is not None:
        stmt = stmt.where(ContactChange.guardian_id.in_(list(guardian_ids)))
    stmt = stmt.order_by(
        func.coalesce(ContactChange.requested_at, ContactChange.created_at).desc(),
        ContactChange.id.desc(),
    ).limit(limit)
    return list(session.scalars(stmt))


def open_by_guardian(
    session: Session, guardian_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, ContactChange]:
    """Each guardian's newest open (issued or pending) row."""
    if not guardian_ids:
        return {}
    out: dict[uuid.UUID, ContactChange] = {}
    for row in session.scalars(
        select(ContactChange)
        .where(ContactChange.guardian_id.in_(list(guardian_ids)), ContactChange.status.in_(OPEN))
        .order_by(ContactChange.created_at.desc())
    ):
        out.setdefault(row.guardian_id, row)
    return out


def requests_from_number(session: Session, phone_bidx: bytes, since: dt.datetime) -> int:
    """Contact change requests a number made since ``since`` (inbound outcomes)."""
    return int(
        session.execute(
            select(func.count()).where(
                InboundEvent.phone_bidx == phone_bidx,
                InboundEvent.received_at >= since,
                InboundEvent.outcome.in_(["contact_change_requested", "contact_change_limit"]),
            )
        ).scalar_one()
    )


def expire_due(session: Session, now: dt.datetime) -> int:
    """Open rows past their date become ``expired`` (the pending number erased)."""
    result = session.execute(
        update(ContactChange)
        .where(
            or_(
                (ContactChange.status == "issued") & (ContactChange.expires_at <= now),
                (ContactChange.status == "pending") & (ContactChange.decide_by <= now),
            )
        )
        .values(status="expired", new_phone_ciphertext=None, version=ContactChange.version + 1)
        .execution_options(synchronize_session=False)
    )
    return int(result.rowcount or 0)  # type: ignore[attr-defined]


def purge_before(session: Session, before: dt.datetime, batch: int) -> int:
    ids = (
        select(ContactChange.id)
        .where(ContactChange.created_at < before, ContactChange.status.not_in(OPEN))
        .limit(batch)
    )
    result = session.execute(
        delete(ContactChange)
        .where(ContactChange.id.in_(ids))
        .execution_options(synchronize_session=False)
    )
    return int(result.rowcount or 0)  # type: ignore[attr-defined]


def stale_ciphertexts(session: Session, version: int, limit: int) -> list[ContactChange]:
    """Pending numbers under another key version (DEK rotation, SEC-012)."""
    return list(
        session.scalars(
            select(ContactChange)
            .where(
                ContactChange.new_phone_ciphertext.is_not(None),
                _header_version(ContactChange.new_phone_ciphertext) != version,
            )
            .order_by(ContactChange.id)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
    )


def of_guardian(session: Session, guardian_id: uuid.UUID) -> list[ContactChange]:
    """The guardian's rows, newest first (subject access report)."""
    return list(
        session.scalars(
            select(ContactChange)
            .where(ContactChange.guardian_id == guardian_id)
            .order_by(ContactChange.created_at.desc())
        )
    )


def erase_pending_of(session: Session, guardian_id: uuid.UUID) -> int:
    """Withdraw the guardian's open rows (erasure request): ``superseded``, number erased."""
    return supersede_open(session, guardian_id, statuses=OPEN, keep=None)


# --- numbers to check (FR-MSG-084) ------------------------------------------------------------


def failed_guardians(session: Session, since: dt.datetime) -> list[uuid.UUID]:
    """Guardians with at least one failed message queued since ``since``."""
    return list(
        session.scalars(
            select(Message.guardian_id)
            .where(
                Message.status == "failed",
                Message.queued_at >= since,
                Message.guardian_id.is_not(None),
            )
            .distinct()
        )
    )


def finished_messages(
    session: Session, guardian_ids: Collection[uuid.UUID], since: dt.datetime
) -> list[Message]:
    """Finished messages (sent, delivered, read, failed) of the guardians since ``since``,
    newest first per guardian."""
    if not guardian_ids:
        return []
    return list(
        session.scalars(
            select(Message)
            .where(
                Message.guardian_id.in_(list(guardian_ids)),
                Message.queued_at >= since,
                Message.status.in_(["sent", "delivered", "read", "failed"]),
            )
            .order_by(Message.guardian_id, Message.queued_at.desc(), Message.id.desc())
        )
    )


__all__ = [
    "OPEN",
    "by_code_hash",
    "erase_pending_of",
    "expire_due",
    "failed_guardians",
    "finished_messages",
    "get",
    "insert",
    "listed",
    "of_guardian",
    "open_by_guardian",
    "purge_before",
    "requests_from_number",
    "set_values",
    "stale_ciphertexts",
    "supersede_open",
]
