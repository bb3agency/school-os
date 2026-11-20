"""Invitation accepted notices (F13; FR-IAM-031; lead decision D99, PO to confirm).

A producer like ``lockouts``: registered on ``identity.ACCEPTED_HOOKS`` when
``app.notifications.service`` is imported, and run in the transaction (and the inviting school's
context) that audited ``membership.invitation_accepted``.

Who hears: the school's user admins (active, unexpired ``user.manage`` holders, never break-glass
support members, not the person). Memberships do not record who sent an invitation, so the
admins (the inviter is normally one of them) are told rather than one person (D99). What is
stored: the person's user id (the link to their account) and one role code; the name is
resolved at read time and nothing personal is logged.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from typing import Final

from sqlalchemy.orm import Session

from app.identity import service as identity
from app.notifications import service as notifications

ACCEPTED_TEMPLATE: Final = "membership.invitation_accepted"
_USER_ADMIN_PERMISSION: Final = "user.manage"
# System role codes the notice names, most senior first (app/authz/roles.yaml); any other role
# (a school's custom role, or none) is shown as "a staff member".
ROLE_ORDER: Final = (
    "owner",
    "principal",
    "office_admin",
    "office_staff",
    "accountant",
    "exam_coordinator",
    "class_teacher",
    "teacher",
    "auditor_readonly",
)
OTHER_ROLE: Final = "other"


def display_role(roles: Iterable[str]) -> str:
    """The most senior system role code among ``roles``, else ``other``."""
    held = set(roles)
    return next((r for r in ROLE_ORDER if r in held), OTHER_ROLE)


def notify_invitation_accepted(
    session: Session,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    membership_id: uuid.UUID,
) -> int:
    """``identity.ACCEPTED_HOOKS``: one in-app notice to each of the school's user admins that
    ``user_id`` accepted the invitation (FR-IAM-031). Once per membership (dedupe key). Returns
    how many were created."""
    role = display_role(identity.get_user(session, user_id).roles)
    admins = [
        m for m in identity.active_holders(session, _USER_ADMIN_PERMISSION) if m != membership_id
    ]
    return notifications.notify(
        session,
        tenant_id=tenant_id,
        recipients=admins,
        template_key=ACCEPTED_TEMPLATE,
        params={"role": role},
        resource_id=user_id,
        dedupe_key=f"invitation_accepted:{membership_id}",
    )


if notify_invitation_accepted not in identity.ACCEPTED_HOOKS:
    identity.ACCEPTED_HOOKS.append(notify_invitation_accepted)


__all__ = ["ACCEPTED_TEMPLATE", "ROLE_ORDER", "display_role", "notify_invitation_accepted"]
