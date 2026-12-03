"""Notices about changes to how someone signs in (ADR-0080 decision 8; FR-ACC-019).

A producer like ``lockouts``: registered on ``identity.ACCOUNT_HOOKS`` when
``app.notifications.service`` is imported and run in the transaction that copied the account's event
into the school's audit chain. The person always hears of a change to their password, two-step
sign-in or e-mail; when an admin gave a new password or switched off an authenticator, the school's
owners hear too. In-app, once per event; the member's name is filled in at read time only.
"""

from __future__ import annotations

import uuid
from typing import Final

from sqlalchemy.orm import Session

from app.identity import service as identity
from app.notifications import service as notifications

OWN_TEMPLATE: Final = "auth.account_changed"
OWNER_TEMPLATE: Final = "auth.member_account_reset"
# Audit action -> the code in the notice's params.
CHANGES: Final = {
    "auth.password.changed": "password",
    "auth.password.reset": "password",
    "auth.password.one_time_issued": "admin_password",
    "auth.email.confirmed": "email",  # it gets links for a new password (FR-ACC-029)
    "auth.two_step.enabled": "two_step_on",
    "auth.two_step.disabled": "two_step_off",
    "auth.two_step.reset": "admin_two_step",
    "auth.recovery_code.used": "recovery_code",
    "auth.session.reuse_detected": "session",
}
BY_ADMIN: Final = frozenset({"admin_password", "admin_two_step"})


def notify_account_changed(  # noqa: PLR0917 - the hook signature
    session: Session,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    membership_id: uuid.UUID,
    action: str,
    event_id: uuid.UUID,
) -> int:
    change = CHANGES.get(action)
    if change is None:
        return 0
    key = f"auth_event:{event_id}"
    created = notifications.notify(
        session,
        tenant_id=tenant_id,
        recipients=[membership_id],
        template_key=OWN_TEMPLATE,
        params={"change": change},
        dedupe_key=key,
    )
    if change in BY_ADMIN:
        owners = [
            m.membership_id
            for m in identity.active_members(session)
            if identity.OWNER_ROLE in m.roles and m.membership_id != membership_id
        ]
        created += notifications.notify(
            session,
            tenant_id=tenant_id,
            recipients=owners,
            template_key=OWNER_TEMPLATE,
            params={"change": change},
            resource_id=user_id,
            dedupe_key=key,
        )
    return created


if notify_account_changed not in identity.ACCOUNT_HOOKS:
    identity.ACCOUNT_HOOKS.append(notify_account_changed)


__all__ = ["CHANGES", "OWNER_TEMPLATE", "OWN_TEMPLATE", "notify_account_changed"]
