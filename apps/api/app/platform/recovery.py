"""Two operators help somebody who is locked out (ADR-0030 D7.7, ADR-0080 decision 8; FR-ACC-084,
FR-ACC-092..094; SEC-029; runbook docs/10 §11.4).

- ``operator_two_step``: a colleague lost the phone and the recovery codes. Both operators hold
  ``platform.operators.manage``; neither is the colleague.
- ``owner_password`` / ``owner_two_step``: a school's owner cannot sign in and nobody in the school
  may help (FR-IAM-032). Both hold ``platform.identity.recover``.

The first operator checked the person (a written request, and a call back to the number on the
contract) and says so; the second is a different person, agrees, and only then something changes.
The waiting time, the role age and the independence of the two are ``two_person.py``'s. The change
itself is ``accounts.py``'s: it ends every session and writes ``auth.events``, which reach the
platform's or the school's chain. An owner's recovery is also copied to the school's chain when it
is asked for, when it is done and when it is withdrawn, and the school's approvers of support
access are told (``notifications/owner_recovery.py``), so a request nobody in the school made is
seen before it is carried out. A one-time password is in the answer to the second operator, once.

Of the school this reads its owners' names and whether each can sign in
(``identity.owner_access``), never a student record.
"""

from __future__ import annotations

import uuid
from typing import Any, Final

from sqlalchemy.orm import Session

from app.core.db import platform_session
from app.core.errors import Conflict, Forbidden, NotFound
from app.core.ids import new_id
from app.identity import accounts, owner_access
from app.identity.accounts import Actor as AccountActor
from app.platform import models as m
from app.platform import repository as repo
from app.platform import tenant_audit, two_person
from app.platform.auth import OperatorContext
from app.platform.common import (
    Actor,
    audit_platform,
    clamp_limit,
    db_errors,
    must,
    now,
    parse_cursor,
)
from app.platform.schemas import (
    OwnerCredentialOut,
    OwnerRecoveryIn,
    RecoveryDoneOut,
    RecoveryOut,
    SchoolOwnerOut,
)

OPERATOR_KIND: Final = "operator_two_step"
OPERATORS_MANAGE: Final = "platform.operators.manage"
IDENTITY_RECOVER: Final = "platform.identity.recover"
# School-chain copies; their hooks tell the school (``tenant_audit.HOOKED_ACTIONS``).
REQUESTED: Final = tenant_audit.OWNER_RECOVERY_REQUESTED
DONE: Final = tenant_audit.OWNER_RECOVERY_DONE
WITHDRAWN: Final = "tenant.owner_recovery_withdrawn"


def permission_of(kind: str) -> str:
    return OPERATORS_MANAGE if kind == OPERATOR_KIND else IDENTITY_RECOVER


def _account_actor(actor: Actor, tenant_id: uuid.UUID | None = None) -> AccountActor:
    return AccountActor("operator", must(actor.operator_id), tenant_id, actor.request_id)


def _deployment(s: Session, tenant_id: uuid.UUID) -> Any:
    row = repo.get_by(s, m.deployments, m.deployments.c.tenant_id == tenant_id)
    if row is None:
        raise NotFound("School not found")
    if row["mode"] != "shared":
        raise Conflict(
            "This school runs on its own server, which has its own accounts. Follow the runbook "
            "there (docs/10 section 11.4).",
            code="dedicated_host",
        )
    return row


# --- reading --------------------------------------------------------------------------------------


def _out(s: Session, row: Any) -> RecoveryOut:
    data = dict(row)
    waiting = data["status"] == "requested"
    data["confirm_by"] = two_person.expires_at(data["created_at"]) if waiting else None
    if waiting and two_person.is_expired(data["created_at"]):
        data["status"], data["confirm_by"] = "expired", None
    ids = {data["requested_by"], data["confirmed_by"], data["operator_id"]} - {None}
    people = {i: repo.get(s, m.operators, i) for i in ids}
    names = {i: p["display_name"] for i, p in people.items() if p is not None}
    data["requested_by_name"] = names.get(data["requested_by"])
    data["confirmed_by_name"] = names.get(data["confirmed_by"])
    data["operator_name"] = names.get(data["operator_id"])
    return RecoveryOut.model_validate(data)


def _name_owner(out: RecoveryOut) -> RecoveryOut:
    """The owner's name, read from the school now (never stored on the control plane)."""
    if out.tenant_id is None or out.membership_id is None or out.status != "requested":
        return out
    try:
        owner = owner_access.find_owner(out.tenant_id, out.membership_id)
    except NotFound:
        return out
    return out.model_copy(update={"owner_name": owner.display_name})


def list_recoveries(
    held: frozenset[str],
    *,
    tenant_id: uuid.UUID | None = None,
    limit: int = 50,
    cursor: str | None = None,
) -> tuple[list[RecoveryOut], str | None]:
    """Newest first; only the kinds the operator's permissions cover."""
    limit = clamp_limit(limit)
    t = m.account_recoveries
    kinds = [
        kind
        for kind in (OPERATOR_KIND, "owner_password", "owner_two_step")
        if permission_of(kind) in held
    ]
    conds: list[Any] = [t.c.kind.in_(kinds)]
    if tenant_id is not None:
        conds.append(t.c.tenant_id == tenant_id)
    with platform_session() as s:
        rows = repo.list_rows(s, t, *conds, limit=limit, cursor=parse_cursor(cursor))
        items = [_out(s, r) for r in rows[:limit]]
    items = [_name_owner(i) for i in items]
    return items, (str(rows[limit - 1]["id"]) if len(rows) > limit else None)


def school_owners(tenant_id: uuid.UUID) -> list[SchoolOwnerOut]:
    with platform_session() as s:
        _deployment(s, tenant_id)
    return [SchoolOwnerOut.model_validate(o) for o in owner_access.school_owners(tenant_id)]


# --- the first operator ---------------------------------------------------------------------------


def _insert(s: Session, actor: Actor, values: dict[str, Any]) -> Any:
    t = m.account_recoveries
    column = t.c.operator_id if "operator_id" in values else t.c.membership_id
    open_row = repo.get_by(
        s, t, column == values[column.name], t.c.status == "requested", for_update=True
    )
    if open_row is not None:
        if not two_person.is_expired(open_row["created_at"]):
            raise Conflict(
                "Somebody already asked for this. A second operator can confirm it.",
                code="recovery_open",
            )
        repo.update_row(s, t, open_row["id"], {"status": "expired"})
    return repo.insert_row(
        s,
        t,
        {"id": new_id(), "status": "requested", "requested_by": actor.operator_id, **values},
    )


def request_operator_reset(actor: Actor, operator_id: uuid.UUID) -> RecoveryOut:
    """A colleague lost the phone and the recovery codes. 409 ``own_account``, ``invalid_state``,
    ``recovery_open``."""
    if operator_id == actor.operator_id:
        raise Conflict("Ask two other operators to do this for you.", code="own_account")
    with platform_session() as s, db_errors():
        target = repo.get(s, m.operators, operator_id)
        if target is None:
            raise NotFound("Operator not found")
        if target["status"] != "active":
            raise Conflict("Only an active operator has an authenticator.", code="invalid_state")
        row = _insert(s, actor, {"kind": OPERATOR_KIND, "operator_id": operator_id})
        audit_platform(
            s,
            actor,
            "operator.two_step_reset_requested",
            "operator",
            operator_id,
            {"recovery_id": row["id"]},
        )
        return _out(s, row)


def request_owner_recovery(
    actor: Actor, tenant_id: uuid.UUID, data: OwnerRecoveryIn
) -> RecoveryOut:
    """A school's owner is locked out, and this operator has checked the person."""
    with platform_session() as s:
        _deployment(s, tenant_id)
    owner = owner_access.find_owner(tenant_id, data.membership_id)
    if data.what == "two_step" and not owner.two_step:
        raise Conflict("This owner has no authenticator to remove.", code="two_step_off")
    kind = f"owner_{data.what}"
    with platform_session() as s, db_errors():
        row = _insert(
            s, actor, {"kind": kind, "tenant_id": tenant_id, "membership_id": data.membership_id}
        )
        summary = {
            "recovery_id": str(row["id"]),
            "what": data.what,
            "written_request": data.written_request,
            "called_back": data.called_back,
            "works_elsewhere": owner.works_elsewhere,
        }
        audit_platform(
            s,
            actor,
            "owner_recovery.requested",
            "membership",
            data.membership_id,
            summary,
            tenant_id=tenant_id,
        )
        _tell_school(s, actor, row, REQUESTED)
        out = _out(s, row)
    tenant_audit.deliver_now(tenant_id)
    return out.model_copy(update={"owner_name": owner.display_name})


def _tell_school(s: Session, actor: Actor, row: Any, action: str) -> None:
    tenant_audit.enqueue(
        s,
        row["tenant_id"],
        actor,
        action,
        {"recovery_id": str(row["id"]), "what": row["kind"].removeprefix("owner_")},
        resource_type="membership",
        resource_id=row["membership_id"],
    )


# --- the second operator --------------------------------------------------------------------------


def _locked(s: Session, ctx: OperatorContext, recovery_id: uuid.UUID) -> Any:
    row = repo.get(s, m.account_recoveries, recovery_id, for_update=True)
    if row is None:
        raise NotFound("Request not found")
    if not ctx.has(permission_of(row["kind"])):
        raise Forbidden()
    if row["status"] != "requested":
        raise Conflict("This request is already finished.", code="invalid_state")
    return row


def confirm(ctx: OperatorContext, recovery_id: uuid.UUID) -> RecoveryDoneOut:
    """The second, different operator: the change happens now. 409 ``same_operator``,
    ``own_account``, ``request_expired``, ``requester_not_authorised`` and
    ``approver_not_eligible``."""
    actor = Actor(ctx.operator_id, ctx.request_id)
    credential: OwnerCredentialOut | None = None
    with platform_session() as s, db_errors():
        row = _locked(s, ctx, recovery_id)
        if row["requested_by"] == ctx.operator_id:
            raise Conflict("A different operator must confirm.", code="same_operator")
        if row["operator_id"] == ctx.operator_id:
            raise Conflict("Two other operators must do this for you.", code="own_account")
        two_person.check_second_step(
            s,
            first_operator_id=row["requested_by"],
            approver_id=ctx.operator_id,
            permission=permission_of(row["kind"]),
            requested_at=row["created_at"],
        )
        row = repo.update_row(
            s,
            m.account_recoveries,
            recovery_id,
            {"status": "done", "confirmed_by": ctx.operator_id, "confirmed_at": now()},
        )
        if row["kind"] == OPERATOR_KIND:
            _reset_operator(s, actor, row)
        else:
            credential = _recover_owner(s, actor, row)
        out = _out(s, row)
    if out.tenant_id is not None:
        tenant_audit.deliver_now(out.tenant_id)
    return RecoveryDoneOut(recovery=out, credential=credential)


# Both run last in the platform transaction: when the account cannot be changed the request stays
# open, and when the commit fails after it was, it can simply be confirmed again.


def _reset_operator(s: Session, actor: Actor, row: Any) -> None:
    target = must(repo.get(s, m.operators, row["operator_id"]))
    account_id = accounts.subject_id(target["idp_subject"] or "")
    if target["status"] != "active" or account_id is None:
        raise Conflict("This operator is no longer active.", code="invalid_state")
    audit_platform(
        s,
        actor,
        "operator.two_step_reset",
        "operator",
        row["operator_id"],
        {"recovery_id": row["id"], "requested_by": row["requested_by"]},
    )
    accounts.reset_two_step(account_id, actor=_account_actor(actor))


def _recover_owner(s: Session, actor: Actor, row: Any) -> OwnerCredentialOut | None:
    owner = owner_access.find_owner(row["tenant_id"], row["membership_id"])
    audit_platform(
        s,
        actor,
        "owner_recovery.done",
        "membership",
        row["membership_id"],
        {
            "recovery_id": row["id"],
            "what": row["kind"].removeprefix("owner_"),
            "requested_by": row["requested_by"],
        },
        tenant_id=row["tenant_id"],
    )
    _tell_school(s, actor, row, DONE)
    by = _account_actor(actor, row["tenant_id"])
    if row["kind"] == "owner_two_step":
        owner_access.remove_authenticator(row["tenant_id"], owner, by)
        return None
    given = owner_access.give_one_time_password(row["tenant_id"], owner, by)
    return OwnerCredentialOut.model_validate(given)


def withdraw(ctx: OperatorContext, recovery_id: uuid.UUID) -> RecoveryOut:
    """The operator who asked takes it back, expired or not."""
    actor = Actor(ctx.operator_id, ctx.request_id)
    with platform_session() as s, db_errors():
        row = _locked(s, ctx, recovery_id)
        if row["requested_by"] != ctx.operator_id:
            raise NotFound("Request not found")
        row = repo.update_row(s, m.account_recoveries, recovery_id, {"status": "withdrawn"})
        if row["kind"] == OPERATOR_KIND:
            audit_platform(
                s,
                actor,
                "operator.two_step_reset_withdrawn",
                "operator",
                row["operator_id"],
                {"recovery_id": row["id"]},
            )
        else:
            audit_platform(
                s,
                actor,
                "owner_recovery.withdrawn",
                "membership",
                row["membership_id"],
                {"recovery_id": row["id"]},
                tenant_id=row["tenant_id"],
            )
            _tell_school(s, actor, row, WITHDRAWN)
        out = _out(s, row)
    if out.tenant_id is not None:
        tenant_audit.deliver_now(out.tenant_id)
    return out
