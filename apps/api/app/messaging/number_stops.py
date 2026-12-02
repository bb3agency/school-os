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


def stopped_at(session: Session, mobile: str | None) -> dt.datetime | None:
    """When the STOP that still blocks ``mobile`` (10 digits) came in, or ``None``. The number is
    compared under every key version a STOP was stored with (SEC-012: keys rotate, the number of
    an unknown sender is not stored and cannot be indexed again)."""
    if mobile is None:
        return None
    digests: list[bytes] = []
    for version in repo.stop_key_versions(session):
        try:
            digests.append(students.phone_index(session, mobile, key_version=version).digest)
        except crypto.KeyMaterialMissing:
            log.warning("messaging.number_stop.key_missing", outcome="not_compared")
    if not digests:
        return None
    stop = repo.last_inbound_at(session, digests, kind="stop")
    if stop is None:
        return None
    # The JOIN may have been stored under a newer key version than the STOP.
    digests.append(students.phone_index(session, mobile).digest)
    joined = repo.last_inbound_at(session, digests, kind="join", outcomes=LIFTING_OUTCOMES)
    return None if joined is not None and joined > stop else stop


def guardian_stopped_at(
    session: Session, guardian_id: uuid.UUID, history: Sequence[Optin]
) -> dt.datetime | None:
    """The STOP that still blocks the guardian's current number, unless the guardian signed a form
    on or after that day (``history``: the guardian's decisions)."""
    stop = stopped_at(session, students.guardian_phone_for_sending(session, guardian_id))
    if stop is None or any(
        row.status == "opted_in"
        and row.method == "signed_form"
        and row.recorded_at > stop
        and row.decided_on >= stop.astimezone(IST).date()
        for row in history
    ):
        return None
    return stop


__all__ = ["LIFTING_OUTCOMES", "REOPENED", "guardian_stopped_at", "stopped_at"]
