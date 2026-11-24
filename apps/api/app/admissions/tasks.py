"""Admissions desk jobs (ADR-0061; FR-ENQ-018, FR-ENQ-022, FR-ENQ-036). IDs and counts only.

- ``admissions.follow_up_reminders`` (beat, daily 08:00 IST): per active school with the desk
  switched on, one in-app reminder per member with follow-ups due (counts, never names).
- ``admissions.purge_closed`` (beat, daily 02:50 IST): retention (enquiries not admitted are
  deleted 12 months after their season closes; admitted ones lose their contact fields), after
  the legal hold check.
- ``admissions.send_confirmation`` (outbox consumer of ``admissions.confirmation``): sends one
  queued WhatsApp appointment confirmation to the enquiry's number.

One failing school does not stop the others. Register this module in
``sos_worker.celery_app.TASK_MODULES`` and merge :func:`beat_schedule`.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any, Final

from celery import Task, shared_task
from celery.schedules import crontab

from app.admissions import service
from app.core.logging import get_logger
from app.ops.service import TenantTask

log = get_logger(__name__)
REMINDER_TASK: Final = "admissions.follow_up_reminders"
PURGE_TASK: Final = service.PURGE_JOB
# Transient provider errors leave the message queued: try again a few times.
# Retention keeps running while a school is suspended or offboarding (docs/04 §6, docs/16
# §5.5), as in the other modules' purges; reminders are for active schools only (A1-10).
PURGE_TENANT_STATUSES: Final = ("active", "suspended", "offboarding")
RETRY_COUNTDOWN_S: Final = 120
MAX_RETRIES: Final = 4


def _each_school(
    action: str, run: Callable[[uuid.UUID], Any], statuses: tuple[str, ...] = ("active",)
) -> dict[str, int]:
    totals = {"schools": 0, "failed": 0}
    for tenant_id in service.school_ids(statuses):
        try:
            run(tenant_id)
            totals["schools"] += 1
        except Exception as exc:  # this school only; tomorrow's run retries
            totals["failed"] += 1
            log.warning(
                "admissions.school_task_failed",
                tenant_id=tenant_id,
                action=action,
                error_code=type(exc).__name__,
            )
    return totals


@shared_task(name=REMINDER_TASK, acks_late=True, ignore_result=True)
def follow_up_reminders() -> dict[str, int]:
    return _each_school(REMINDER_TASK, service.send_reminders)


@shared_task(name=PURGE_TASK, acks_late=True, ignore_result=True)
def purge_closed() -> dict[str, int]:
    return _each_school(PURGE_TASK, service.purge_closed, PURGE_TENANT_STATUSES)


@shared_task(
    name=service.CONFIRM_TASK,
    base=TenantTask,
    bind=True,
    queue="maintenance",
    acks_late=True,
    ignore_result=True,
    max_retries=MAX_RETRIES,
)
def send_confirmation(
    self: Task[Any, Any], tenant_id: str, event_id: str, payload: dict[str, Any]
) -> str:
    del event_id
    status = service.deliver_confirmation(
        uuid.UUID(tenant_id),
        uuid.UUID(str(payload["enquiry_id"])),
        uuid.UUID(str(payload["message_id"])),
    )
    if status == "queued" and self.request.retries < MAX_RETRIES:
        raise self.retry(countdown=RETRY_COUNTDOWN_S)
    return status


def beat_schedule() -> dict[str, dict[str, Any]]:
    """Beat entries for the admissions desk (both deployment modes)."""
    return {
        "admissions-follow-up-reminders": {
            "task": REMINDER_TASK,
            "schedule": crontab(minute=30, hour=2),  # 08:00 IST
        },
        "admissions-purge-closed": {
            "task": PURGE_TASK,
            "schedule": crontab(minute=20, hour=21),  # 02:50 IST
        },
    }
