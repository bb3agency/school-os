"""The queue of link e-mails in ``auth.links`` for the worker that sends them (ADR-0080;
``app/notifications/account_emails.py``). Values here are for one e-mail: ``repr`` shows none."""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass, field

from app.core.db import auth_session
from app.identity import accounts
from app.identity import auth_repository as repo
from app.identity.auth_config import auth_config
from app.identity.auth_models import LinkPurpose

RETRY_BASE_S = 30


@dataclass(frozen=True, slots=True)
class LinkToSend:
    id: uuid.UUID
    purpose: LinkPurpose
    to: str = field(repr=False)
    url: str = field(repr=False)
    valid_minutes: int
    attempts: int


def claim(limit: int) -> list[LinkToSend]:
    """Queued links whose time has come, now marked ``sending``."""
    with auth_session() as session:
        rows = repo.claim_links_to_send(session, limit, auth_config().links.email_attempts)
        return [
            LinkToSend(
                id=row.id,
                purpose=accounts.purpose_of(row),
                to=row.email,
                url=accounts.link_url(row),
                valid_minutes=int(
                    accounts.link_lifetime(accounts.purpose_of(row)).total_seconds() // 60
                ),
                attempts=row.attempts,
            )
            for row in rows
            if row.email is not None  # a CHECK keeps it so
        ]


def finished(link_id: uuid.UUID, *, sent: bool) -> None:
    with auth_session() as session:
        repo.set_link_delivery(session, link_id, "sent" if sent else "failed")


def try_again(link: LinkToSend) -> bool:
    """Certainly not sent: queued again after a growing wait, or given up (``False``)."""
    again = link.attempts < auth_config().links.email_attempts
    wait = dt.timedelta(seconds=RETRY_BASE_S * 2 ** (link.attempts - 1))
    with auth_session() as session:
        repo.set_link_delivery(
            session,
            link.id,
            "queued" if again else "failed",
            retry_at=repo.now() + wait if again else None,
        )
    return again


__all__ = ["LinkToSend", "claim", "finished", "try_again"]
