"""A STOP blocks the number it came from (FR-MSG-010, FR-MSG-120; D107, PO to confirm).

A STOP from a guardian's number is an opt-out decision of that guardian (``msg.optins``). This
module covers the number itself, whoever it belongs to: a family that only made an admission
enquiry, a parent whose record is made later, a number typed on another guardian. The evidence is
the inbound row (``msg.inbound_events``: blind index, kind and time; never the number or the
text). Nothing is sent to a stopped number until the person behind it opts in again:

- a ``JOIN`` from that number sent after the STOP (a join code that worked, a change-of-number
  request, or the word alone from a number without a guardian record), or
- a signed form of the guardian dated on or after the day of the STOP.

A staff tick or an in-person note is not such an act, exactly as for a known guardian (FR-MSG-008).
The newest STOP of a number is therefore kept past the inbound retention (docs/05 §13).
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Sequence
from typing import Final
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.messaging import repository as repo
from app.messaging.models import Optin
from app.students import crypto
from app.students import service as students

IST: Final = ZoneInfo("Asia/Kolkata")
REOPENED: Final = "join_reopened"
# Inbound outcomes that mean "the person behind this number asked for messages again".
LIFTING_OUTCOMES: Final = ("joined", "contact_change_requested", REOPENED)

log = get_logger(__name__)


def stopped_at(
    session: Session, mobile: str | None, *, tenant_id: uuid.UUID | None = None
) -> dt.datetime | None:
    """When the STOP that still blocks ``mobile`` (10 digits) came in, or ``None``. The number is
    compared under every key version a STOP was stored with (SEC-012: keys rotate, the number of
    an unknown sender is not stored and cannot be indexed again). ``tenant_id``: the transaction's
    tenant when the caller has it (asked for every message sent)."""
    if mobile is None:
        return None
    digests = _stop_digests(session, mobile, tenant_id)
    stop = repo.last_inbound_at(session, digests, kind="stop") if digests else None
    if stop is None:
        return None
    # The JOIN may have been stored under a newer key version than the STOP.
    digests.append(students.phone_index(session, mobile, tenant_id=tenant_id).digest)
    joined = repo.last_inbound_at(session, digests, kind="join", outcomes=LIFTING_OUTCOMES)
    return None if joined is not None and joined > stop else stop


def last_stop_at(session: Session, mobile: str) -> dt.datetime | None:
    """When the newest STOP of ``mobile`` (10 digits) was sent, lifted or not."""
    digests = _stop_digests(session, mobile)
    return repo.last_inbound_at(session, digests, kind="stop") if digests else None


def sent_time(sent_at: dt.datetime | None, now: dt.datetime) -> dt.datetime:
    """The time a STOP or a JOIN is stored with: when the person sent it, not when the worker got
    to it. Several messages are applied in one transaction, or long after they were sent, and the
    parent's latest word counts. Meta gives whole seconds: the end of that second, never later
    than ``now``."""
    if sent_at is None:
        return now
    return min(now, sent_at.replace(microsecond=999_999))


def _stop_digests(session: Session, mobile: str, tenant_id: uuid.UUID | None = None) -> list[bytes]:
    """The number's index under every key version a STOP of the school was stored with."""
    digests: list[bytes] = []
    for version in repo.stop_key_versions(session):
        try:
            index = students.phone_index(session, mobile, key_version=version, tenant_id=tenant_id)
            digests.append(index.digest)
        except crypto.KeyMaterialMissing:
            log.warning("messaging.number_stop.key_missing", outcome="not_compared")
    return digests


def _joined_with(session: Session, row: Optin, mobile: str) -> bool:
    """Whether ``row`` is the guardian's own JOIN from ``mobile``."""
    if row.method != "whatsapp_join" or row.phone_bidx is None:
        return False
    try:
        index = students.phone_index(session, mobile, key_version=row.phone_key_version)
    except crypto.KeyMaterialMissing:
        return False
    return index.digest == bytes(row.phone_bidx)


def guardian_stopped_at(
    session: Session, guardian_id: uuid.UUID, history: Sequence[Optin]
) -> dt.datetime | None:
    """The STOP that still blocks the guardian's current number, unless the guardian opted in
    after it (``history``: the guardian's decisions): a form signed on or after that day, or a
    JOIN from this number. The inbound JOIN itself is deleted after its retention, and a STOP
    stored under an older key version stays (the purge cannot match the two): the recorded opt-in
    is what lasts."""
    mobile = students.guardian_phone_for_sending(session, guardian_id)
    return mobile_stopped_at(session, mobile, history)


def mobile_stopped_at(
    session: Session,
    mobile: str | None,
    history: Sequence[Optin],
    *,
    tenant_id: uuid.UUID | None = None,
) -> dt.datetime | None:
    """:func:`guardian_stopped_at` for a caller that already read the guardian's number."""
    stop = stopped_at(session, mobile, tenant_id=tenant_id)
    if stop is None or mobile is None:
        return None
    later = [r for r in history if r.status == "opted_in" and r.recorded_at > stop]
    day = stop.astimezone(IST).date()
    if any(r.method == "signed_form" and r.decided_on >= day for r in later):
        return None
    return None if any(_joined_with(session, r, mobile) for r in later) else stop


__all__ = [
    "LIFTING_OUTCOMES",
    "REOPENED",
    "guardian_stopped_at",
    "last_stop_at",
    "mobile_stopped_at",
    "sent_time",
    "stopped_at",
]
