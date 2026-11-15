"""A ``JOIN <code>`` with a change-of-number code (FP-06; FR-MSG-079, FR-MSG-080; ADR-0043
amendment of 2026-11-15).

Called by the inbox worker (``app.messaging.service``) for a JOIN whose code is not a join-slip
code. The code must be a live change-of-number code of a school with the switch on; then the
sender's number becomes a **pending request**: never a change of the guardian record, which
happens only when a staff member approves it (lead decision D88, PO to confirm). The number from
WhatsApp is encrypted with the school's key on the request row (C3, like the guardian's phone);
logs and audit carry ids and outcome codes only (invariant 5).

This module does not import ``app.messaging.service`` (that module imports this one).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import uuid
from dataclasses import dataclass
from typing import Final

from sqlalchemy.orm import Session

from app.audit import service as audit
from app.core.logging import get_logger
from app.messaging import repository as mrepo
from app.messaging.config import load_config
from app.messaging.contacts import repository as repo
from app.students import crypto
from app.students import service as students

TABLE: Final = "msg.contact_changes"
COLUMN: Final = "new_phone_ciphertext"

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class Proposal:
    """What became of a JOIN with a change-of-number code: the inbound outcome code, whether the
    parent gets the "request received" reply and the guardian it is for."""

    outcome: str
    reply: bool
    guardian_id: uuid.UUID


def code_hash(code: str) -> bytes:
    return hashlib.sha256(code.encode("ascii")).digest()


def enabled(session: Session) -> bool:
    row = mrepo.get_settings(session)
    return row is not None and bool(row.contact_changes_enabled)


def encrypt_phone(session: Session, change_id: uuid.UUID, mobile: str) -> bytes:
    blob, _ = crypto.encrypt_value(session, mobile, table=TABLE, column=COLUMN, row_id=change_id)
    return blob


def decrypt_phone(session: Session, change_id: uuid.UUID, blob: bytes) -> str:
    return crypto.decrypt_value(session, blob, table=TABLE, column=COLUMN, row_id=change_id)


def propose(
    session: Session, code: str | None, mobile: str, sender_index: bytes
) -> Proposal | None:
    """Turn the JOIN into a pending request, or ``None`` when ``code`` is no live
    change-of-number code (the caller answers it like any other message). Outcomes:
    ``contact_change_requested`` (reply), ``contact_change_same_number`` (the guardian already
    has this number; nothing changes, no reply), ``contact_change_limit`` (more than
    ``max_requests_per_number_per_day`` from this number; no reply)."""
    if code is None:
        return None
    row = repo.by_code_hash(session, code_hash(code))
    now = mrepo.now(session)
    if row is None or row.status != "issued" or row.expires_at <= now or not enabled(session):
        return None
    cfg = load_config().contact_changes
    if (
        repo.requests_from_number(session, sender_index, now - dt.timedelta(days=1))
        >= cfg.max_requests_per_number_per_day
    ):
        log.warning("messaging.contact_change.refused", resource_id=row.id, outcome="limit")
        return Proposal("contact_change_limit", reply=False, guardian_id=row.guardian_id)
    if row.guardian_id in students.guardian_ids_by_phone(session, mobile):
        return Proposal("contact_change_same_number", reply=False, guardian_id=row.guardian_id)
    # One open request per guardian: an older pending one is withdrawn (its number erased).
    repo.supersede_open(session, row.guardian_id, statuses=("pending",), keep=row.id)
    repo.set_values(
        session,
        row.id,
        {
            "status": "pending",
            "new_phone_ciphertext": encrypt_phone(session, row.id, mobile),
            "new_last4": mobile[-4:],
            "requested_at": now,
            "decide_by": now + dt.timedelta(days=cfg.decide_days),
        },
    )
    audit.record(
        session,
        action="messaging.contact_change.requested",
        resource_type="guardian",
        resource_id=row.guardian_id,
        summary={
            "change_id": row.id,
            "categories": sorted(row.categories),
            # Another guardian of the school already has this number (siblings' other parent).
            "number_on_record": bool(students.guardian_ids_by_phone(session, mobile)),
        },
        actor_type="system",
    )
    return Proposal("contact_change_requested", reply=True, guardian_id=row.guardian_id)


__all__ = ["Proposal", "code_hash", "decrypt_phone", "enabled", "encrypt_phone", "propose"]
