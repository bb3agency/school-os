"""Celery tasks of accounts and sign-in (ADR-0080), both deployment modes. Counts only.

- ``identity.deliver_auth_events`` (every 15 s): ``auth.events`` into the audit chains;
- ``identity.purge_auth`` (nightly): expired tickets, links and sessions, old delivered events.

The e-mails with set-up, reset and confirmation links are sent by
``notifications.send_account_emails`` (``app/notifications/account_emails.py``).
"""

from __future__ import annotations

from typing import Any

from celery import shared_task
from celery.schedules import crontab

from app.core.logging import get_logger
from app.identity import auth_delivery

log = get_logger(__name__)


@shared_task(name="identity.deliver_auth_events", acks_late=True, ignore_result=True)
def deliver_auth_events() -> dict[str, int]:
    result = auth_delivery.deliver_pending()
    if result.delivered or result.failed:
        log.info("identity.auth_events.delivered", count=result.delivered, failed=result.failed)
    return {"delivered": result.delivered, "failed": result.failed}


@shared_task(name="identity.purge_auth", acks_late=True, ignore_result=True)
def purge_auth() -> dict[str, int]:
    counts = auth_delivery.purge()
    log.info("identity.auth.purged", count=sum(counts.values()))
    return counts


def beat_schedule() -> dict[str, dict[str, Any]]:
    return {
        "identity-deliver-auth-events": {
            "task": "identity.deliver_auth_events",
            "schedule": 15.0,
        },
        "identity-purge-auth": {
            "task": "identity.purge_auth",
            "schedule": crontab(minute=40, hour=21),  # 03:10 IST
        },
    }
