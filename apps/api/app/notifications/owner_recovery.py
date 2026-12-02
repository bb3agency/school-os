"""Notices when SchoolOS helps a school's owner who is locked out (FR-ACC-093; ADR-0080 decision 8).

Registered on ``audit.on_platform_event`` when ``app.notifications.service`` is imported, and run in
the transaction that copies the control plane's event into the school's chain: everybody who decides
about support access (owner, principal) hears when a first operator asked and when a second one did
it, so a request nobody in the school made is seen. In-app, once per event.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from typing import Any, Final

from sqlalchemy.orm import Session

from app.audit import service as audit
from app.notifications import service as notifications

TEMPLATE: Final = "auth.owner_recovery"
REQUESTED_EVENT: Final = "tenant.owner_recovery_requested"
DONE_EVENT: Final = "tenant.owner_recovery_done"
_APPROVERS: Final = notifications.PermissionSelector("breakglass.approve")


def _tell(session: Session, tenant_id: uuid.UUID, summary: Mapping[str, Any], stage: str) -> None:
    what = "two_step" if summary.get("what") == "two_step" else "password"
    notifications.notify(
        session,
        tenant_id=tenant_id,
        recipients=_APPROVERS,
        template_key=TEMPLATE,
        params={"stage": stage, "what": what},
        dedupe_key=f"owner_recovery:{summary.get('recovery_id')}:{stage}",
    )


def on_requested(
    session: Session,
    tenant_id: uuid.UUID,
    _resource_id: uuid.UUID | None,
    summary: Mapping[str, Any],
) -> None:
    _tell(session, tenant_id, summary, "requested")


def on_done(
    session: Session,
    tenant_id: uuid.UUID,
    _resource_id: uuid.UUID | None,
    summary: Mapping[str, Any],
) -> None:
    _tell(session, tenant_id, summary, "done")


audit.on_platform_event(REQUESTED_EVENT, on_requested)
audit.on_platform_event(DONE_EVENT, on_done)


__all__ = ["DONE_EVENT", "REQUESTED_EVENT", "TEMPLATE", "on_done", "on_requested"]
