"""Sign-in lockout notices (F12; FR-IAM-026..029; lead decision D95).

A producer like ``quota_sync``: registered on ``identity.LOCKED_HOOKS`` when
``app.notifications.service`` is imported, and run in the transaction that audited
``auth.login.locked`` (refused sign-ins, ADR-0075; wrong passwords and codes, ADR-0080).
"""

from __future__ import annotations

import uuid
from typing import Final

from sqlalchemy.orm import Session

from app.identity import service as identity
from app.notifications import service as notifications

LOCKED_TEMPLATE: Final = "auth.sign_in_locked"
MEMBER_LOCKED_TEMPLATE: Final = "auth.member_sign_in_locked"
_USER_ADMIN_PERMISSION: Final = "user.manage"


def notify_sign_in_locked(
    session: Session,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    membership_id: uuid.UUID,
    source: str,
) -> int:
    """``identity.LOCKED_HOOKS``: one in-app notice to the person and one to each of the
    school's user admins (active ``user.manage`` holders, never break-glass members, not the
    person), the member named by display name at read time only. One per person per lockout
    window (``identity.lockout_notice_key``; D95). No e-mail. Returns how many were created."""
    key = identity.lockout_notice_key(user_id)
    created = notifications.notify(
        session,
        tenant_id=tenant_id,
        recipients=[membership_id],
        template_key=LOCKED_TEMPLATE,
        params={"source": source},
        dedupe_key=key,
    )
    admins = [
        m for m in identity.active_holders(session, _USER_ADMIN_PERMISSION) if m != membership_id
    ]
    created += notifications.notify(
        session,
        tenant_id=tenant_id,
        recipients=admins,
        template_key=MEMBER_LOCKED_TEMPLATE,
        params={"source": source},
        resource_id=user_id,
        dedupe_key=key,
    )
    return created


if notify_sign_in_locked not in identity.LOCKED_HOOKS:
    identity.LOCKED_HOOKS.append(notify_sign_in_locked)


__all__ = ["LOCKED_TEMPLATE", "MEMBER_LOCKED_TEMPLATE", "notify_sign_in_locked"]
