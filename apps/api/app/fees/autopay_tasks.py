"""Celery task for UPI Autopay (ADR-0064; FR-FEE-186..194; docs/04 §6). IDs and counts only in
arguments, results and logs.

Beat: ``fees.autopay_daily`` at 07:15 IST: for every active school with a payment connection,
:func:`app.fees.autopay.run` (registrations still open re-checked, debits that fall due
requested, overdue outcomes re-fetched, mandates of a disconnected account cancelled). Each
school runs in its own ``tenant_session``; one failing school does not stop the others. Webhook
events (mandate states, debit outcomes) are applied by the payments inbox
(``fees.process_payment_events``), not here.
"""

from __future__ import annotations

from typing import Any, Final

from celery import shared_task
from celery.schedules import crontab

from app.fees import autopay
from app.fees.tasks_online import _each_school

DAILY_TASK: Final = "fees.autopay_daily"


@shared_task(name=DAILY_TASK, queue="maintenance", acks_late=True, ignore_result=True)
def autopay_daily() -> dict[str, int]:
    return _each_school("autopay", autopay.run)


def beat_schedule() -> dict[str, dict[str, Any]]:
    """The beat runs in UTC: 01:45 UTC = 07:15 IST (after the 06:00 IST reconciliation)."""
    return {"fees-autopay-daily": {"task": DAILY_TASK, "schedule": crontab(hour=1, minute=45)}}


__all__ = ["autopay_daily", "beat_schedule"]
