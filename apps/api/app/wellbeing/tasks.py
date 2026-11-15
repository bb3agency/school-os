"""Referral register jobs (ADR-0062; FR-WEL-036).

- ``wellbeing.purge_expired`` (beat, daily 03:05 IST): per school (also while suspended or
  offboarding), delete the referrals of students who left more than a year ago, keeping those
  of students under a legal hold. One failing school does not stop the others.

Registered in ``sos_worker.celery_app.TASK_MODULES``; :func:`beat_schedule` is merged there.
"""

from __future__ import annotations

from typing import Any, Final

from celery import shared_task
from celery.schedules import crontab

from app.core.db import context_free_session, tenant_session
from app.core.logging import get_logger
from app.tenancy import service as tenancy
from app.wellbeing import service

log = get_logger(__name__)

PURGE_TASK: Final = service.PURGE_JOB
# Retention keeps running while a school is suspended or offboarding (docs/04 §6, docs/16 §5.5).
PURGE_TENANT_STATUSES: Final = ("active", "suspended", "offboarding")


def purge_all() -> dict[str, int]:
    """Each school's retention in its own transaction."""
    with context_free_session() as session:
        tenant_ids = tenancy.list_tenant_ids(session, PURGE_TENANT_STATUSES)
    totals = {"tenants": len(tenant_ids), "deleted": 0, "failed": 0}
    for tenant_id in tenant_ids:
        try:
            with tenant_session(tenant_id) as session:
                totals["deleted"] += service.purge_expired(session)
        except Exception as exc:  # this school only; tomorrow's run retries
            totals["failed"] += 1
            log.warning(
                "wellbeing.purge_failed", tenant_id=tenant_id, error_code=type(exc).__name__
            )
    log.info("wellbeing.purged", count=totals["deleted"], failed=totals["failed"])
    return totals


@shared_task(name=PURGE_TASK, queue="maintenance", acks_late=True, ignore_result=True)
def purge_expired() -> dict[str, int]:
    return purge_all()


def beat_schedule() -> dict[str, dict[str, Any]]:
    """Beat entry for the referral retention (both deployment modes)."""
    return {
        "wellbeing-purge-expired": {
            "task": PURGE_TASK,
            "schedule": crontab(minute=35, hour=21),  # 03:05 IST
        },
    }


__all__ = ["beat_schedule", "purge_all", "purge_expired"]
