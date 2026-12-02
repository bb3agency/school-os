"""A SchoolOS answer to a support ticket reaches the school's bell (FR-WALK-006; docs/16 §15).

The pull pattern of ``quota_sync`` (ADR-0020: the control plane never writes tenant tables):
every five minutes the school side reads, through ``app.platform.service``, the newest operator
reply of each ticket answered in the last days, and notifies in the school's own
``tenant_session`` the person who opened the ticket (while they may read it) and everyone with
``support.manage``, who may read every ticket of the school. Ids and the ticket number only: never
the subject or a message. Idempotent per recipient through the ``dedupe_key`` (the message id);
two answers within one sweep give one notice. Internal notes never notify.

Shared deployment only: tickets live in the control plane, and a dedicated school's tickets are
still e-mail and phone (docs/16 §19 Q7). Like ``quota_sync``, a sanctioned importer of the control
plane (import-linter contract ``tenant-side-without-control-plane``).
"""

from __future__ import annotations

import datetime as dt
import uuid
from itertools import groupby
from operator import attrgetter
from typing import Any, Final

from celery import shared_task

from app.core.config import DeploymentMode, Settings, get_settings
from app.core.db import context_free_session, tenant_session
from app.core.logging import get_logger
from app.identity import service as identity
from app.notifications import service as notifications
from app.platform import service as control_plane
from app.platform.service import TicketReplyNotice
from app.tenancy import service as tenancy

log = get_logger(__name__)

TEMPLATE: Final = "support.ticket_answered"
READ_OWN: Final = "support.ticket.create"
READ_ALL: Final = "support.manage"
TENANT_STATUSES: Final = ("active", "suspended")
TASK: Final = "notifications.support_reply_sweep"
SWEEP_SECONDS: Final = 300.0
# Longer than any weekend without a worker, far shorter than read notices are kept.
WINDOW: Final = dt.timedelta(days=4)
_PAGE: Final = 200


def control_plane_here(settings: Settings | None = None) -> bool:
    return (settings or get_settings()).deployment_mode is DeploymentMode.SHARED


def notify_school(tenant_id: uuid.UUID, replies: list[TicketReplyNotice]) -> int:
    """Notify this school's people of these answers; returns how many notices were created."""
    created = 0
    with tenant_session(tenant_id) as session:
        managers = notifications.holders(session, READ_ALL)
        openers = set(notifications.holders(session, READ_OWN))
        wanted = {r.opened_by_user_id for r in replies if r.opened_by_user_id is not None}
        membership: dict[uuid.UUID, uuid.UUID] = {}
        after: uuid.UUID | None = None
        while wanted - set(membership):
            users, after = identity.list_users(session, limit=_PAGE, after=after)
            membership |= {
                u.id: u.membership_id
                for u in users
                if u.id in wanted and u.membership_id in openers
            }
            if after is None:
                break
        for reply in replies:
            own = membership.get(reply.opened_by_user_id) if reply.opened_by_user_id else None
            recipients = [*managers, *([own] if own is not None else [])]
            if not recipients:
                continue
            created += notifications.notify(
                session,
                tenant_id=tenant_id,
                recipients=recipients,
                template_key=TEMPLATE,
                params={"ticket": reply.ticket_no},
                resource_id=reply.ticket_id,
                dedupe_key=f"support.reply:{reply.message_id}",
            )
    if created:
        log.info("notifications.support_reply_sent", count=created)
    return created


def sweep_all(*, at: dt.datetime | None = None) -> dict[str, int]:
    """One read of the control plane, then one transaction per school that was answered."""
    if not control_plane_here():
        return {"tenants": 0, "sent": 0, "failed": 0}
    replies = control_plane.ticket_replies_since((at or dt.datetime.now(dt.UTC)) - WINDOW)
    if not replies:
        return {"tenants": 0, "sent": 0, "failed": 0}
    with context_free_session() as session:
        here = set(tenancy.list_tenant_ids(session, TENANT_STATUSES))
    by_school = {
        tenant_id: list(items)
        for tenant_id, items in groupby(
            sorted(replies, key=attrgetter("tenant_id")), key=attrgetter("tenant_id")
        )
        if tenant_id in here
    }
    totals = {"tenants": len(by_school), "sent": 0, "failed": 0}
    for tenant_id, items in by_school.items():
        try:
            totals["sent"] += notify_school(tenant_id, items)
        except Exception as exc:  # this school only; the next sweep retries
            totals["failed"] += 1
            log.warning(
                "notifications.support_reply_sweep_failed",
                tenant_id=tenant_id,
                error_type=type(exc).__name__,
            )
    return totals


@shared_task(name=TASK, acks_late=True, ignore_result=True)
def sweep() -> dict[str, int]:
    return sweep_all()


def beat_schedule(settings: Settings | None = None) -> dict[str, dict[str, Any]]:
    """Beat entry on the shared tier only (a dedicated host has no control plane)."""
    if not control_plane_here(settings):
        return {}
    return {
        "notifications-support-reply-sweep": {
            "task": TASK,
            "schedule": SWEEP_SECONDS,
            "options": {"queue": "maintenance"},
        }
    }


__all__ = ["beat_schedule", "notify_school", "sweep", "sweep_all"]
