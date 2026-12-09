"""Operators and platform roles (FR-PLT-028, FR-ACC-080..083; docs/16 §5.16; ADR-0080).

Rules: invite with roles (the operator's account is made here, they get a set-up link by e-mail and
become active at the first sign-in with two-step); an operator cannot change their own roles or
deactivate themselves; at least one active ``platform_owner`` must remain. A change of roles ends
the operator's sessions, and deactivating deletes the account with its password, authenticator and
sessions. All changes are audited in the platform chain.

The account lives in schema ``auth`` under another role, so it never shares a transaction with
``platform.operators``. Both are changed inside the platform transaction, the account last: when it
cannot be changed the operator row stays as it was, and when the commit fails after it was, the
person is signed out at worst and the action can be repeated.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Mapping, Sequence
from contextlib import suppress
from typing import Any, Final, Literal

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import DeploymentMode, get_settings
from app.core.db import platform_session
from app.core.errors import Conflict, NotFound, PreconditionFailed
from app.core.ids import new_id
from app.identity import accounts
from app.identity.accounts import Actor as AccountActor
from app.platform import models as m
from app.platform import repository as repo
from app.platform.common import (
    Actor,
    audit_platform,
    clamp_limit,
    db_errors,
    now,
    parse_cursor,
)
from app.platform.schemas import OperatorInvite, OperatorLinkOut, OperatorOut

OWNER: Final[Literal["platform_owner"]] = "platform_owner"


def _out(session: Session, row: Mapping[Any, Any]) -> OperatorOut:
    data = dict(row)
    data["roles"] = sorted(repo.operator_roles(session, row["id"]))
    return OperatorOut.model_validate(data)


def list_operators(
    limit: int = 50, cursor: str | None = None
) -> tuple[list[OperatorOut], str | None]:
    limit = clamp_limit(limit)
    with platform_session() as s:
        rows = repo.list_rows(s, m.operators, limit=limit, cursor=parse_cursor(cursor))
        roles = repo.roles_by_operator(s, [r["id"] for r in rows[:limit]])
        items = [
            OperatorOut.model_validate({**dict(r), "roles": roles.get(r["id"], [])})
            for r in rows[:limit]
        ]
    return items, (str(rows[limit - 1]["id"]) if len(rows) > limit else None)


def get_operator(operator_id: uuid.UUID) -> OperatorOut:
    with platform_session() as s:
        row = repo.get(s, m.operators, operator_id)
        if row is None:
            raise NotFound("Operator not found")
        return _out(s, row)


def _account_actor(actor: Actor) -> AccountActor:
    if actor.operator_id is None:
        return accounts.SYSTEM
    return AccountActor("operator", actor.operator_id, request_id=actor.request_id)


def _account_id(row: Mapping[Any, Any]) -> uuid.UUID | None:
    return accounts.subject_id(row["idp_subject"] or "")


def invite_operator(actor: Actor, data: OperatorInvite) -> OperatorOut:
    """Make the operator's account, send the set-up link and add the operator (FR-ACC-081). 409
    ``email_disabled``: without e-mail nobody can be added here."""
    if not get_settings().email_enabled:
        raise Conflict(
            "E-mail is not switched on, so the set-up link cannot be sent.", code="email_disabled"
        )
    by = _account_actor(actor)
    with accounts.new_account(
        realm="operator", display_name=data.display_name, email=data.email, actor=by
    ) as account:
        operator = add_operator(
            actor,
            subject=account.subject,
            email=data.email,
            display_name=data.display_name,
            roles=data.roles,
        )
    accounts.send_setup_link(account.id, actor=by)
    return operator


def add_operator(
    actor: Actor, *, subject: str, email: str, display_name: str, roles: Sequence[str]
) -> OperatorOut:
    """The operator row of an account that exists. Somebody who was deactivated comes back with the
    same email (FR-PYR-010): their row, and what it did before, is kept; the roles they had are
    dropped and granted anew, so the two-person waiting period (docs/16 §5.19) starts again."""
    with platform_session() as s, db_errors():
        values = {
            "idp_subject": subject,
            "email": email,
            "display_name": display_name,
            "status": "invited",
            "mfa_enrolled": False,
            "invited_by": actor.operator_id,
        }
        left = repo.get_by(
            s,
            m.operators,
            m.operators.c.email == email,
            m.operators.c.status == "deactivated",
            for_update=True,
        )
        if left is None:
            row = repo.insert_row(s, m.operators, {"id": new_id(), **values})
        else:
            repo.set_operator_roles(s, left["id"], [], actor.operator_id)
            row = repo.update_row(s, m.operators, left["id"], {**values, "deactivated_at": None})
        granted = sorted(set(roles))
        repo.set_operator_roles(s, row["id"], granted, actor.operator_id)
        summary: dict[str, Any] = {"roles": granted}
        if left is not None:
            summary["returning"] = True
        audit_platform(s, actor, "operator.invited", "operator", row["id"], summary)
        return _out(s, row)


def send_link(actor: Actor, operator_id: uuid.UUID) -> OperatorLinkOut:
    """E-mail a colleague a link to their own address (FR-ACC-083): set-up again while they are
    invited, otherwise to choose a new password. It never replaces the second step, so one operator
    may do it; a lost authenticator needs two (``recovery.py``)."""
    if operator_id == actor.operator_id:
        raise Conflict('Use "Forgot your password?" on the sign-in page.', code="own_account")
    with platform_session() as s, db_errors():
        row = repo.get(s, m.operators, operator_id, for_update=True)
        if row is None:
            raise NotFound("Operator not found")
        account_id = _account_id(row)
        if row["status"] == "deactivated" or account_id is None:
            raise Conflict("This operator has no account. Invite them again.", code="invalid_state")
        purpose: Literal["setup", "reset"] = "setup" if row["status"] == "invited" else "reset"
        audit_platform(
            s, actor, "operator.link_sent", "operator", operator_id, {"purpose": purpose}
        )
        until = accounts.send_setup_link(account_id, actor=_account_actor(actor), purpose=purpose)
    return OperatorLinkOut(purpose=purpose, expires_at=until)


def set_roles(
    actor: Actor,
    operator_id: uuid.UUID,
    roles: Sequence[str],
    *,
    expected_version: int | None = None,
) -> OperatorOut:
    """Replace the operator's roles. ``expected_version``: the operator row the person read (412
    when it changed since, e.g. another owner changed the roles first; FR-QA5-120). A change of
    roles bumps the row's version, so a second dialog opened on the old roles cannot silently
    undo it."""
    if operator_id == actor.operator_id:
        raise Conflict("You cannot change your own roles.", code="own_roles")
    wanted = sorted(set(roles))
    with platform_session() as s, db_errors():
        owners = repo.active_owner_ids(s, lock=True)
        row = repo.get(s, m.operators, operator_id, for_update=True)
        if row is None:
            raise NotFound("Operator not found")
        if expected_version is not None and row["version"] != expected_version:
            raise PreconditionFailed()
        before = sorted(repo.operator_roles(s, operator_id))
        if operator_id in owners and "platform_owner" not in wanted and len(owners) <= 1:
            raise Conflict("At least one active platform owner must remain.", code="last_owner")
        repo.set_operator_roles(s, operator_id, wanted, actor.operator_id)
        if before != wanted:
            row = repo.update_row(s, m.operators, operator_id, {"updated_at": now()})
        audit_platform(
            s,
            actor,
            "operator.roles_changed",
            "operator",
            operator_id,
            {"before": before, "after": wanted},
        )
        account_id = _account_id(row)
        if before != wanted and account_id is not None:
            # What they may do changed: they sign in again (ADR-0080; FR-ACC-082).
            with suppress(NotFound):
                accounts.end_sessions(account_id, actor=_account_actor(actor))
        return _out(s, row)


def deactivate(actor: Actor, operator_id: uuid.UUID) -> OperatorOut:
    """Deactivate an operator who leaves. Their open tickets go back to unassigned in the same
    transaction (FR-PYR-010): nobody looks at "assigned to me" of somebody who is gone."""
    if operator_id == actor.operator_id:
        raise Conflict("You cannot deactivate yourself.", code="own_account")
    with platform_session() as s, db_errors():
        owners = repo.active_owner_ids(s, lock=True)
        row = repo.get(s, m.operators, operator_id, for_update=True)
        if row is None:
            raise NotFound("Operator not found")
        if row["status"] == "deactivated":
            return _out(s, row)
        if operator_id in owners and len(owners) <= 1:
            raise Conflict("At least one active platform owner must remain.", code="last_owner")
        row = repo.update_row(
            s, m.operators, operator_id, {"status": "deactivated", "deactivated_at": now()}
        )
        t = m.support_tickets
        released = s.execute(
            update(t)
            .where(t.c.assigned_to == operator_id, t.c.status.not_in(("resolved", "closed")))
            .values(assigned_to=None, version=t.c.version + 1)
            .returning(t.c.id)
        ).all()
        audit_platform(
            s,
            actor,
            "operator.deactivated",
            "operator",
            operator_id,
            {"tickets_released": len(released)} if released else {},
        )
        account_id = _account_id(row)
        if account_id is not None:
            # Password, authenticator, recovery codes, links and every session, support included.
            accounts.delete_account(account_id, actor=_account_actor(actor))
        return _out(s, row)


def _owners_with_a_password(s: Session) -> int:
    """Platform owners, invited or active, who chose a password: they can sign in."""
    o, r = m.operators, m.operator_roles
    rows: Any = s.execute(
        select(o.c.idp_subject)
        .join(r, r.c.operator_id == o.c.id)
        .where(r.c.role_key == OWNER, o.c.status != "deactivated")
    ).scalars()
    found = (accounts.account_for_subject(subject or "") for subject in rows)
    return sum(1 for a in found if a is not None and a.status == "active" and a.has_password)


def _control_plane_only() -> None:
    if get_settings().deployment_mode is not DeploymentMode.SHARED:
        raise Conflict("A school's own server has no operators.", code="dedicated_host")


def first_owner_link(*, email: str, display_name: str) -> tuple[str, dt.datetime]:
    """``python -m app.identity.bootstrap_operator`` (FR-ACC-080): the first platform owner and one
    set-up link to open by hand, because there is nobody yet who could be asked and perhaps no
    e-mail. Run again before the link was used, it gives a new link and the old one stops working.
    Refused (409 ``owner_exists``) once a platform owner can sign in; there is no way around that.

    409 ``operator_exists``: the address belongs to an operator who is not the first owner."""
    _control_plane_only()
    data = OperatorInvite(email=email, display_name=display_name, roles=[OWNER])
    email, display_name = data.email, data.display_name
    with platform_session() as s, db_errors():
        repo.active_owner_ids(s, lock=True)
        if _owners_with_a_password(s):
            raise Conflict("A platform owner can already sign in.", code="owner_exists")
        row = repo.get_by(
            s, m.operators, m.operators.c.email == email, m.operators.c.status != "deactivated"
        )
        if row is not None:
            account_id = _account_id(row)
            if account_id is None or OWNER not in repo.operator_roles(s, row["id"]):
                raise Conflict("Another operator uses this address.", code="operator_exists")
            audit_platform(
                s, Actor(None), "operator.link_made", "operator", row["id"], {"purpose": "setup"}
            )
            return accounts.make_setup_link(account_id, actor=accounts.SYSTEM)
    with accounts.new_account(
        realm="operator", display_name=display_name, email=email, actor=accounts.SYSTEM
    ) as account:
        added = add_operator(
            Actor(None),
            subject=account.subject,
            email=email,
            display_name=display_name,
            roles=[OWNER],
        )
    with platform_session() as s:
        audit_platform(
            s, Actor(None), "operator.bootstrapped", "operator", added.id, {"roles": [OWNER]}
        )
    return accounts.make_setup_link(account.id, actor=accounts.SYSTEM)


def recover_operator(email: str) -> None:
    """``python -m app.identity.recover_operator`` (FR-ACC-085, ADR-0030 D7.7): remove the lost
    authenticator of an operator when there are no two others who could do it in the console. 409
    ``use_console`` when there are."""
    _control_plane_only()
    with platform_session() as s, db_errors():
        row = repo.get_by(
            s, m.operators, m.operators.c.email == email, m.operators.c.status == "active"
        )
        account_id = _account_id(row) if row is not None else None
        if row is None or account_id is None:
            raise NotFound("No active operator has this address.")
        others = [i for i in repo.active_owner_ids(s, lock=True) if i != row["id"]]
        if len(others) >= 2:
            raise Conflict(
                "Two other platform owners can do this in the operator console.",
                code="use_console",
            )
        audit_platform(
            s,
            Actor(None),
            "operator.two_step_reset",
            "operator",
            row["id"],
            {"by": "admin_shell", "other_owners": len(others)},
        )
        accounts.reset_two_step(account_id, actor=accounts.SYSTEM)


def bootstrap_owner(*, subject: str, email: str, display_name: str) -> uuid.UUID:
    """An active ``platform_owner`` for an account that exists (synthetic data; refused if an active
    one exists)."""
    with platform_session() as s, db_errors():
        if repo.active_owner_ids(s, lock=True):
            raise Conflict("An active platform owner already exists.", code="owner_exists")
        row = repo.insert_row(
            s,
            m.operators,
            {
                "id": new_id(),
                "idp_subject": subject,
                "email": email,
                "display_name": display_name,
                "status": "active",
                # Every operator signs in with two steps (FR-IAM-002).
                "mfa_enrolled": True,
            },
        )
        repo.set_operator_roles(s, row["id"], ["platform_owner"], None)
        audit_platform(
            s,
            Actor(None),
            "operator.bootstrapped",
            "operator",
            row["id"],
            {"roles": ["platform_owner"]},
        )
        return uuid.UUID(str(row["id"]))
