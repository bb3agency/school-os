"""Staff register jobs (ADR-0067; FR-STF-018, FR-STF-035).

- ``staff.verification_reminders`` (beat, daily 07:20 IST): per active school with the register
  on, in-app reminders of verifications due for re-verification soon or lapsed.
- ``staff.purge_verifications`` (beat, daily 03:15 IST): per school (also while suspended or
  offboarding), delete the verification records of people who left more than
  ``verification_retention_years`` ago, unless the record class is under a legal hold.

One failing school does not stop the others. Registered in ``sos_worker.celery_app.TASK_MODULES``;
:func:`beat_schedule` is merged there.
"""

from __future__ import annotations

from typing import Any, Final

from celery import shared_task
from celery.schedules import crontab

from app.core.db import context_free_session, tenant_session
from app.core.logging import get_logger
from app.staff import service
from app.tenancy import service as tenancy

log = get_logger(__name__)

REMINDER_TASK: Final = "staff.verification_reminders"
PURGE_TASK: Final = service.PURGE_JOB
REMINDER_TENANT_STATUSES: Final = ("active",)
# Retention keeps running while a school is suspended or offboarding (docs/04 §6, docs/16 §5.5).
PURGE_TENANT_STATUSES: Final = ("active", "suspended", "offboarding")


def reminders_all() -> dict[str, int]:
    """Each school's verification reminders in its own transaction."""
    with context_free_session() as session:
        tenant_ids = tenancy.list_tenant_ids(session, REMINDER_TENANT_STATUSES)
    totals = {"tenants": len(tenant_ids), "reminded": 0, "failed": 0}
    for tenant_id in tenant_ids:
        try:
            totals["reminded"] += service.send_reminders(tenant_id)
        except Exception as exc:  # this school only; tomorrow's run retries
            totals["failed"] += 1
            log.warning(
                "staff.reminders_failed", tenant_id=tenant_id, error_code=type(exc).__name__
            )
    log.info("staff.reminders", count=totals["reminded"], failed=totals["failed"])
    return totals


def purge_all() -> dict[str, int]:
    """Each school's verification retention in its own transaction."""
    with context_free_session() as session:
        tenant_ids = tenancy.list_tenant_ids(session, PURGE_TENANT_STATUSES)
    totals = {"tenants": len(tenant_ids), "deleted": 0, "failed": 0}
    for tenant_id in tenant_ids:
        try:
            with tenant_session(tenant_id) as session:
                totals["deleted"] += service.purge_verifications(session)
        except Exception as exc:  # this school only; tomorrow's run retries
            totals["failed"] += 1
            log.warning("staff.purge_failed", tenant_id=tenant_id, error_code=type(exc).__name__)
    log.info("staff.purged", count=totals["deleted"], failed=totals["failed"])
    return totals


@shared_task(name=REMINDER_TASK, acks_late=True, ignore_result=True)
def verification_reminders() -> dict[str, int]:
    return reminders_all()


@shared_task(name=PURGE_TASK, queue="maintenance", acks_late=True, ignore_result=True)
def purge_verifications() -> dict[str, int]:
    return purge_all()


def beat_schedule() -> dict[str, dict[str, Any]]:
    """Beat entries for the staff register (both deployment modes)."""
    return {
        "staff-verification-reminders": {
            "task": REMINDER_TASK,
            "schedule": crontab(minute=50, hour=1),  # 07:20 IST
        },
        "staff-purge-verifications": {
            "task": PURGE_TASK,
            "schedule": crontab(minute=45, hour=21),  # 03:15 IST
        },
    }


__all__ = [
    "beat_schedule",
    "purge_all",
    "purge_verifications",
    "reminders_all",
    "verification_reminders",
]
