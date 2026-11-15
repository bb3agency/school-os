"""Celery task for contact update requests (FP-06; FR-MSG-082). Ids only in arguments and logs.

Outbox consumer (``ops.TenantTask``: held while the school is suspended or offboarding, D31):
``messaging.contact_change_confirm`` sends the opt-in confirmation to the new number after the
approving transaction committed. Imported by ``app.messaging.tasks`` so the worker registers it.
"""

from __future__ import annotations

import uuid
from typing import Any

from celery import Task, shared_task

from app.messaging import service as messaging
from app.messaging.contacts import service
from app.ops.service import TenantTask


@shared_task(
    name=service.CONFIRM_TASK,
    base=TenantTask,
    bind=True,
    queue="maintenance",
    acks_late=True,
    ignore_result=True,
)
def contact_change_confirm(
    self: Task[Any, Any], tenant_id: str, event_id: str, payload: dict[str, Any]
) -> dict[str, str]:
    del self, event_id
    if not messaging.available():
        return {}
    status = service.deliver_confirmation(
        uuid.UUID(tenant_id), uuid.UUID(str(payload["message_id"]))
    )
    return {"status": status}


__all__ = ["contact_change_confirm"]
