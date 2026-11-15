"""Celery tasks for report cards (FT-04; FR-RC-018; docs/04 §6). IDs only in arguments.

- ``academics.render_report_card`` (queue ``pdf``, the workers with Chromium): prints one
  approved report card to PDF and stores it as a document (a new version after a regeneration);
  consumer of the outbox event ``academics.report_card.render_requested``. Idempotent and retried
  with backoff; after the last attempt the card shows the PDF failed (retry from the screen).

Registered in ``sos_worker.celery_app.TASK_MODULES`` and routed to ``pdf`` there.
"""

from __future__ import annotations

import uuid
from typing import Any

from celery import Task, shared_task

from app.academics import report_cards
from app.core.logging import get_logger
from app.ops.service import TenantTask

log = get_logger(__name__)

MAX_RETRIES = 3


def _uuid(value: object) -> uuid.UUID:
    return uuid.UUID(str(value))


@shared_task(
    name=report_cards.RENDER_TASK,
    base=TenantTask,
    bind=True,
    queue="pdf",
    acks_late=True,
    max_retries=MAX_RETRIES,
)
def render_report_card(
    self: Task[Any, Any], tenant_id: str, event_id: str, payload: dict[str, Any]
) -> str:
    tid = _uuid(tenant_id)
    card_id = _uuid(payload["card_id"])
    try:
        return report_cards.render_pdf(tid, card_id, _uuid(payload["user_id"]))
    except Exception as exc:  # renderer, storage or database unavailable: retry later
        if self.request.retries >= MAX_RETRIES:
            report_cards.mark_pdf_failed(tid, card_id, "render_failed")
            log.error(
                "academics.report_card_render_failed",
                resource_type="report_card",
                resource_id=card_id,
                error_type=type(exc).__name__,
            )
            raise
        raise self.retry(exc=exc, countdown=min(15 * 2**self.request.retries, 300)) from exc
