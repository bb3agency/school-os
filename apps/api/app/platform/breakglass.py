"""Break-glass requests as seen by the control plane (docs/16 §5.15, 07 §6.4; SEC-029).

M0: operators can list and record requests. Emergency access (legal obligation or active
security incident, no school approval) needs two confirmations by two DIFFERENT operators who
hold ``platform.breakglass.emergency`` (service check + DB CHECK).

M1 (US-103, FR-OPS-004): the school side (``app.breakglass``) PULLS this school's open requests
(:func:`requests_for_school`) into its own ``ops.break_glass_grants``, decides there (approval
with step-up, denial, revocation, expiry) and reports each outcome back with
:func:`record_school_outcome`, which updates the request status and writes the control-plane
audit chain. The control plane never writes tenant tables.
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any, Final
from urllib.parse import urlencode

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import platform_session
from app.core.errors import Conflict, NotFound
from app.core.ids import new_id
from app.core.logging import get_logger
from app.identity import support_access
from app.platform import models as m
from app.platform import repository as repo
from app.platform import two_person
from app.platform.common import (
    SYSTEM,
    Actor,
    audit_platform,
    clamp_limit,
    db_errors,
    now,
    parse_cursor,
)
from app.platform.schemas import BreakGlassIn, BreakGlassOut, HandoverIn, HandoverOut

log = get_logger(__name__)

# Status changes the school side may report (request status -> allowed next statuses).
_SCHOOL_TRANSITIONS: Final[dict[str, frozenset[str]]] = {
    "requested": frozenset({"active", "denied", "expired"}),
    "approved": frozenset({"active", "expired", "revoked"}),  # emergency (two operators)
    "active": frozenset({"expired", "revoked"}),
}


class SchoolBreakGlassRequest(BaseModel):
    """What the school needs to decide on a request: the request and who would get access.

    ``operator_*`` identify the requesting operator (an adult SchoolOS employee): the school
    sees who asks, and an approval gives that identity (``operator_issuer`` = the operator
    pool, ``operator_subject``; ADR-0023) a temporary membership.
    """

    model_config = ConfigDict(frozen=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    requested_by: uuid.UUID
    reason_code: str
    reason: str
    scope: dict[str, Any]
    duration_minutes: int
    emergency: bool
    status: str
    created_at: dt.datetime
    emergency_confirmed_at: dt.datetime | None
    operator_subject: str | None
    operator_issuer: str
    operator_display_name: str
    operator_email: str | None
    operator_status: str


def _school_requests(
    tenant_id: uuid.UUID, request_id: uuid.UUID | None = None
) -> list[SchoolBreakGlassRequest]:
    r, o = m.breakglass_requests, m.operators
    stmt = (
        select(
            r.c.id,
            r.c.tenant_id,
            r.c.requested_by,
            r.c.reason_code,
            r.c.reason,
            r.c.scope,
            r.c.duration_minutes,
            r.c.emergency,
            r.c.status,
            r.c.created_at,
            r.c.emergency_confirmed_at,
            o.c.idp_subject.label("operator_subject"),
            o.c.display_name.label("operator_display_name"),
            o.c.email.label("operator_email"),
            o.c.status.label("operator_status"),
        )
        .join(o, o.c.id == r.c.requested_by)
        .where(r.c.tenant_id == tenant_id)
        .order_by(r.c.created_at, r.c.id)
    )
    if request_id is not None:
        stmt = stmt.where(r.c.id == request_id)
    else:
        stmt = stmt.where(r.c.status.in_(("requested", "approved"))).limit(200)
    issuer = get_settings().operator_issuer
    with platform_session() as s:
        return [
            SchoolBreakGlassRequest.model_validate({**dict(row), "operator_issuer": issuer})
            for row in s.execute(stmt).mappings()
        ]


def requests_for_school(tenant_id: uuid.UUID) -> list[SchoolBreakGlassRequest]:
    """This school's requests awaiting it: ``requested`` (needs the school's approval) and
    ``approved`` emergency requests (two operators confirmed; the school is told)."""
    return _school_requests(tenant_id)


def request_for_school(
    tenant_id: uuid.UUID, request_id: uuid.UUID
) -> SchoolBreakGlassRequest | None:
    """One request of this school (another school's ID answers ``None``)."""
    found = _school_requests(tenant_id, request_id)
    return found[0] if found else None


def record_school_outcome(
    tenant_id: uuid.UUID, request_id: uuid.UUID, status: str, *, grant_id: uuid.UUID
) -> bool:
    """Mirror the school's decision or the grant's end onto the request (idempotent).

    Returns True when the status changed (and ``breakglass.<status>`` was written to the
    control-plane audit chain); False when it already had that status, the request is not this
    school's, or the transition is not allowed.
    """
    with platform_session() as s, db_errors():
        row = repo.get(s, m.breakglass_requests, request_id, for_update=True)
        if row is None or row["tenant_id"] != tenant_id or row["status"] == status:
            return False
        if status not in _SCHOOL_TRANSITIONS.get(row["status"], frozenset()):
            log.warning(
                "breakglass.outcome_ignored",
                resource_type="breakglass_request",
                resource_id=request_id,
                outcome=status,
            )
            return False
        repo.update_row(
            s, m.breakglass_requests, request_id, {"status": status, "updated_at": now()}
        )
        audit_platform(
            s,
            SYSTEM,
            f"breakglass.{status}",
            "breakglass_request",
            request_id,
            {"grant_id": grant_id, "status": status, "source": "school"},
            tenant_id=tenant_id,
        )
        return True


def record_session_started(
    tenant_id: uuid.UUID,
    request_id: uuid.UUID,
    *,
    grant_id: uuid.UUID,
    session_ref: str | None,
) -> bool:
    """Write ``breakglass.session_started`` to the control-plane chain (ADR-0023 §4).

    Called by the school side when the requesting operator starts a support session in the
    school app. IDs only (no token, no names). Returns False when the request is not this
    school's (nothing is written)."""
    with platform_session() as s, db_errors():
        row = repo.get(s, m.breakglass_requests, request_id)
        if row is None or row["tenant_id"] != tenant_id:
            return False
        summary: dict[str, Any] = {"grant_id": grant_id, "source": "school"}
        if session_ref:
            summary["session_ref"] = session_ref
        audit_platform(
            s,
            Actor(row["requested_by"]),
            "breakglass.session_started",
            "breakglass_request",
            request_id,
            summary,
            tenant_id=tenant_id,
        )
        return True


def hand_over(actor: Actor, request_id: uuid.UUID, data: HandoverIn, subject: str) -> HandoverOut:
    """Sign the operator's hand-over to the school's host (ADR-0080 decision 11; the route asks for
    a fresh step-up). Only the operator who asked (404 for anyone else, as for :func:`withdraw`),
    and only while the school's approval is active as far as the control plane knows (409
    ``breakglass_grant_inactive``); the host checks its own grant again. Audit
    ``breakglass.handover_issued`` with the hand-over's id."""
    with platform_session() as s, db_errors():
        row = repo.get(s, m.breakglass_requests, request_id)
        if row is None or row["requested_by"] != actor.operator_id:
            raise NotFound("Request not found")
        if row["status"] != "active":
            raise Conflict("This support access is not open.", code="breakglass_grant_inactive")
        host = _host_of(
            repo.get_by(s, m.deployments, m.deployments.c.tenant_id == row["tenant_id"])
        )
        if host is None:
            raise Conflict(
                "The address of this school's server is not recorded. Add it on the fleet page.",
                code="no_host_address",
            )
        signed = support_access.sign_assertion(
            subject=subject,
            request_id=row["id"],
            tenant_id=row["tenant_id"],
            host=host,
            challenge=data.challenge,
        )
        audit_platform(
            s,
            actor,
            "breakglass.handover_issued",
            "breakglass_request",
            request_id,
            {"handover_id": signed.assertion_id},
            tenant_id=row["tenant_id"],
        )
    return HandoverOut(
        assertion=signed.assertion,
        redeem_url=f"{host}{REDEEM_PATH}",
        expires_in_s=signed.expires_in_s,
    )


EMERGENCY_PERMISSION: Final = "platform.breakglass.emergency"


START_PATH: Final = "/bff/auth/support/start"
REDEEM_PATH: Final = "/support-sign-in"


def _host_of(deployment: Any) -> str | None:
    """Where the school runs: this deployment's own address, or its host's."""
    if deployment is None:
        return None
    if deployment["mode"] == "shared":
        return get_settings().app_origin
    return f"https://{deployment['hostname']}" if deployment["hostname"] else None


def _open_url(row: Any, host: str) -> str:
    """The school's host makes the challenge first (``support_access.py``). IDs only."""
    query = urlencode({"request": str(row["id"]), "tenant": str(row["tenant_id"])})
    return f"{host}{START_PATH}?{query}"


def _out(row: Any, host: str | None = None) -> BreakGlassOut:
    data = dict(row)
    data["open_url"] = _open_url(row, host) if host is not None else None
    waiting = data["emergency"] and data["status"] == "requested" and data["created_at"]
    data["confirm_by"] = two_person.expires_at(data["created_at"]) if waiting else None
    return BreakGlassOut.model_validate(data)


def list_requests(
    tenant_id: uuid.UUID | None = None,
    *,
    limit: int = 50,
    cursor: str | None = None,
    viewer: uuid.UUID | None = None,
) -> tuple[list[BreakGlassOut], str | None]:
    """Newest first, keyset-paged on the UUIDv7 id (audit 2026-10-06 R-14: the list stopped at
    200 rows with no cursor). ``viewer``: gets ``open_url`` on their own active requests."""
    limit = clamp_limit(limit)
    conds = [m.breakglass_requests.c.tenant_id == tenant_id] if tenant_id else []
    with platform_session() as s:
        rows = repo.list_rows(
            s, m.breakglass_requests, *conds, limit=limit, cursor=parse_cursor(cursor)
        )
        usable = [
            r for r in rows[:limit] if r["status"] == "active" and r["requested_by"] == viewer
        ]
        hosts = {
            r["id"]: _host_of(
                repo.get_by(s, m.deployments, m.deployments.c.tenant_id == r["tenant_id"])
            )
            for r in usable
        }
    items = [_out(r, hosts.get(r["id"])) for r in rows[:limit]]
    return items, (str(rows[limit - 1]["id"]) if len(rows) > limit else None)


def get_request(request_id: uuid.UUID) -> BreakGlassOut:
    with platform_session() as s:
        row = repo.get(s, m.breakglass_requests, request_id)
    if row is None:
        raise NotFound("Request not found")
    return _out(row)


def create_request(actor: Actor, data: BreakGlassIn) -> BreakGlassOut:
    with platform_session() as s, db_errors():
        if repo.get_by(s, m.deployments, m.deployments.c.tenant_id == data.tenant_id) is None:
            raise NotFound("School not found")
        row = repo.insert_row(
            s,
            m.breakglass_requests,
            {
                "id": new_id(),
                "tenant_id": data.tenant_id,
                "requested_by": actor.operator_id,
                "reason_code": data.reason_code,
                "reason": data.reason,
                "scope": {k: str(v) for k, v in data.scope.items()},
                "duration_minutes": data.duration_minutes,
                "emergency": data.emergency,
                "status": "requested",
            },
        )
        audit_platform(
            s,
            actor,
            "breakglass.requested",
            "breakglass_request",
            row["id"],
            {
                "reason_code": data.reason_code,
                "emergency": data.emergency,
                "duration_minutes": data.duration_minutes,
            },
            tenant_id=data.tenant_id,
        )
        return _out(row)


def emergency_confirm(actor: Actor, request_id: uuid.UUID) -> BreakGlassOut:
    """First call records confirmer 1; a second, different operator completes approval.

    Audit 2026-10-05 A-13, A-14: both confirmations must come within
    ``two_person_request_ttl_hours`` of the request (409 ``request_expired``); at the second,
    confirmer 1 must still be active and hold ``platform.breakglass.emergency`` (409
    ``requester_not_authorised``) and confirmer 2's role must be old enough and not granted by
    confirmer 1 (409 ``approver_not_eligible``)."""
    with platform_session() as s, db_errors():
        row = repo.get(s, m.breakglass_requests, request_id, for_update=True)
        if row is None:
            raise NotFound("Request not found")
        if not row["emergency"] or row["status"] != "requested":
            raise Conflict(
                "Only a pending emergency request can be confirmed.", code="invalid_state"
            )
        if two_person.is_expired(row["created_at"]):
            raise Conflict(
                "This request has expired. Withdraw it and make a new request if it is still "
                "needed.",
                code="request_expired",
            )
        if row["emergency_confirmed_by_1"] is None:
            values: dict[str, object] = {"emergency_confirmed_by_1": actor.operator_id}
            step = 1
        elif row["emergency_confirmed_by_1"] == actor.operator_id:
            raise Conflict(
                "A different operator must give the second confirmation.", code="same_operator"
            )
        else:
            two_person.check_second_step(
                s,
                first_operator_id=row["emergency_confirmed_by_1"],
                approver_id=actor.operator_id,
                permission=EMERGENCY_PERMISSION,
                requested_at=row["created_at"],
            )
            values = {
                "emergency_confirmed_by_2": actor.operator_id,
                "emergency_confirmed_at": now(),
                "status": "approved",
            }
            step = 2
        row = repo.update_row(s, m.breakglass_requests, request_id, values)
        audit_platform(
            s,
            actor,
            "breakglass.emergency_confirmed",
            "breakglass_request",
            request_id,
            {"confirmation": step},
            tenant_id=row["tenant_id"],
        )
        return _out(row)


def withdraw(actor: Actor, request_id: uuid.UUID) -> BreakGlassOut:
    """Withdraw a request that is still waiting (status ``requested``: the school has not
    decided, or an emergency request lacks its second confirmation). Audit 2026-10-05 A-13.
    Only the requesting operator may withdraw; 404 for anyone else.

    The request ends as ``revoked`` (the status set has no separate "withdrawn"); the school
    stops seeing it, and a school approval of it answers 409 ``request_withdrawn``. 409
    ``invalid_state`` once it was approved, denied or has ended. Audit ``breakglass.withdrawn``.
    """
    with platform_session() as s, db_errors():
        row = repo.get(s, m.breakglass_requests, request_id, for_update=True)
        # Only the operator who asked may withdraw it; anyone else gets the same 404 as for an
        # unknown id (docs/16 §5.19 gives no other role a cancel power).
        if row is None or row["requested_by"] != actor.operator_id:
            raise NotFound("Request not found")
        if row["status"] != "requested":
            raise Conflict("Only a waiting request can be withdrawn.", code="invalid_state")
        row = repo.update_row(
            s, m.breakglass_requests, request_id, {"status": "revoked", "updated_at": now()}
        )
        audit_platform(
            s,
            actor,
            "breakglass.withdrawn",
            "breakglass_request",
            request_id,
            {"emergency": bool(row["emergency"])},
            tenant_id=row["tenant_id"],
        )
        return _out(row)
