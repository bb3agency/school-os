"""A school's owners, as SchoolOS may see them to help one who is locked out (ADR-0080 decision 8,
ADR-0030 D7.7; FR-ACC-092..094).

The control plane (``platform/recovery.py``, two operators) and ``recover_owner.py`` (a school's
own host) call this and nothing else of the school: the owners' names, how each signs in (yes or
no, never the address or the sign-in name) and the two resets of ``accounts.py``. It opens the
school's own ``tenant_session`` (RLS applies) and reads memberships only, never a student record.
The resets write ``auth.events``, delivered to the school's audit chain with the notices, and end
the owner's unanswered invitations to other schools, as a reset by the school does (FR-ACC-074).
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field

from app.core.db import tenant_session
from app.core.errors import NotFound
from app.identity import accounts
from app.identity import repository as repo
from app.identity import service as identity
from app.identity.accounts import Actor, OneTimePassword


@dataclass(frozen=True, slots=True)
class SchoolOwner:
    membership_id: uuid.UUID
    account_id: uuid.UUID = field(repr=False)
    display_name: str = field(repr=False)
    two_step: bool
    has_password: bool
    email_confirmed: bool
    """They can ask for a new password themselves ("Forgot your password?")."""
    works_elsewhere: bool
    """The account opens another school too: whoever is helped here gets in there (FR-ACC-028)."""
    last_sign_in_at: dt.datetime | None


def school_owners(tenant_id: uuid.UUID) -> list[SchoolOwner]:
    """The school's active owners that have an account here, by name."""
    found: list[tuple[uuid.UUID, str, uuid.UUID, bool]] = []
    with tenant_session(tenant_id) as session:
        for member in identity.active_members(session):
            if identity.OWNER_ROLE not in member.roles:
                continue
            row = repo.get_membership(session, member.membership_id)
            user = repo.get_user(session, row.user_id) if row is not None else None
            if user is None or user.idp_issuer not in (None, identity.staff_issuer()):
                continue
            account_id = accounts.subject_id(user.idp_subject)
            if account_id is not None:
                elsewhere = (repo.open_membership_count(session, user.id) or 0) > 1
                found.append((member.membership_id, member.display_name, account_id, elsewhere))
    owners = []
    for membership_id, name, account_id, elsewhere in found:
        account = accounts.get_account(account_id)
        if account is not None and account.status == "active":
            owners.append(
                SchoolOwner(
                    membership_id=membership_id,
                    account_id=account_id,
                    display_name=name,
                    two_step=account.two_step,
                    has_password=account.has_password,
                    email_confirmed=account.email_confirmed,
                    works_elsewhere=elsewhere,
                    last_sign_in_at=account.last_sign_in_at,
                )
            )
    return sorted(owners, key=lambda o: (o.display_name, o.membership_id))


def find_owner(tenant_id: uuid.UUID, membership_id: uuid.UUID) -> SchoolOwner:
    """Still an active owner of this school, or 404 ``owner_not_found``."""
    for owner in school_owners(tenant_id):
        if owner.membership_id == membership_id:
            return owner
    raise NotFound("This person is not an active owner of this school.", code="owner_not_found")


@contextmanager
def _invitations_end(tenant_id: uuid.UUID, owner: SchoolOwner) -> Iterator[None]:
    with tenant_session(tenant_id) as session:
        member = repo.get_membership(session, owner.membership_id)
        if member is None:  # pragma: no cover - the caller just found them
            raise NotFound("This person is not an active owner of this school.")
        repo.lock_person(session, member.user_id)
        with identity.invitations_elsewhere_end(session, tenant_id, member.user_id):
            yield


def give_one_time_password(
    tenant_id: uuid.UUID, owner: SchoolOwner, actor: Actor
) -> OneTimePassword:
    with _invitations_end(tenant_id, owner):
        return accounts.issue_one_time_password(owner.account_id, actor=actor)


def remove_authenticator(tenant_id: uuid.UUID, owner: SchoolOwner, actor: Actor) -> None:
    with _invitations_end(tenant_id, owner):
        accounts.reset_two_step(owner.account_id, actor=actor)


__all__ = [
    "SchoolOwner",
    "find_owner",
    "give_one_time_password",
    "remove_authenticator",
    "school_owners",
]
