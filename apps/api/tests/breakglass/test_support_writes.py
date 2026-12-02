"""A SchoolOS support session writes nothing, also on routes guarded only by the implicit
``session.authenticated`` (FR-IAM-034; docs/07 §6.4, SEC-021). The list of such writes is pinned:
a new one must be added here and is refused to support unless it starts the session itself."""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

import pytest
from fastapi import Request
from fastapi.routing import APIRoute, iter_route_contexts
from sqlalchemy import Engine

from app.authz.breakglass_guard import SAFE_METHODS, SUPPORT_WRITES
from app.authz.catalog import AUTHENTICATED
from app.core.errors import Forbidden
from app.identity.auth_guards import RequireOwnAccount, require_own_account
from app.identity.principal import Principal
from app.main import create_app

from .conftest import Campus, MakeOperator, W
from .test_support_signin import Support, _approved

START = ("POST", "/api/v1/breakglass/support-session")
# Guarded by require(session.authenticated): refused to support by the break-glass guard.
MEMBER_WRITES = {
    ("POST", "/api/v1/notifications/{notification_id}/read"),
    ("POST", "/api/v1/notifications/read-all"),
    ("POST", "/api/v1/compliance/my-policies/{policy_id}:acknowledge"),
}
# Guarded by require_principal() (no school resolved yet): choosing the school and the audited
# sign-in belong to the support sign-in (ADR-0023); invitations refuse support themselves.
PRINCIPAL_WRITES = {
    ("POST", "/api/v1/me/active-tenant"),
    ("POST", "/api/v1/me/login-event"),
    ("POST", "/api/v1/me/accept-invitations"),
    ("POST", "/api/v1/me/invitations/{membership_id}/accept"),
    ("POST", "/api/v1/me/invitations/{membership_id}/decline"),
}


def test_FR_IAM_034_every_session_authenticated_write_is_pinned() -> None:
    member: set[tuple[str, str]] = set()
    principal: set[tuple[str, str]] = set()
    own: set[tuple[str, str]] = set()
    for rc in iter_route_contexts(create_app().routes):
        if not isinstance(rc.original_route, APIRoute):
            continue
        for dep in rc.original_route.dependant.dependencies:
            if getattr(dep.call, "sos_permission", None) != AUTHENTICATED:
                continue
            writes = {(m, str(rc.path)) for m in (rc.methods or ()) if m not in SAFE_METHODS}
            if isinstance(dep.call, RequireOwnAccount):
                own.update(writes)
                continue
            (principal if getattr(dep.call, "sos_tenantless", False) else member).update(writes)
    assert member == MEMBER_WRITES | {START}
    assert principal == PRINCIPAL_WRITES
    assert own, "a person's own account (ADR-0080): its guard refuses support itself"
    assert {START} == SUPPORT_WRITES


def test_FR_IAM_034_a_support_session_has_no_account_of_its_own() -> None:
    now = dt.datetime.now(dt.UTC)
    support = Principal(
        subject="synthetic",
        issuer="https://idp.synthetic.test/operator-pool",
        kind="support",
        auth_time=now,
        mfa=True,
        session_id=None,
        expires_at=now + dt.timedelta(minutes=5),
    )
    with pytest.raises(Forbidden):
        require_own_account()(Request({"type": "http", "headers": []}), support)


@pytest.mark.db
def test_FR_IAM_034_support_session_is_refused_on_member_writes(
    campus: Campus, api: Any, admin_engine: Engine, make_operator: MakeOperator
) -> None:
    op, request_id, _, _ = _approved(campus, api, make_operator)
    who = Support(op.subject)
    for method, path in sorted(MEMBER_WRITES):
        some = str(uuid.uuid4())
        concrete = path.replace("{notification_id}", some).replace("{policy_id}", some)
        res = api.call(who, method, concrete, json={})
        assert (res.status_code, res.json()["code"]) == (403, "breakglass_read_only"), res.text
    refused = [
        e["summary"]["route"]
        for e in W.audit_events(admin_engine, campus.tenant_id, "breakglass.access")
        if e["summary"]["outcome"] == "refused_read_only"
    ]
    assert sorted(refused) == sorted(p for _, p in MEMBER_WRITES)
    # Reading the same pages, and starting the session, still work.
    assert api.call(who, "GET", "/api/v1/notifications").status_code == 200
    body = {"platform_request_id": str(request_id)}
    res = api.call(who, "POST", START[1], json=body)
    assert res.status_code == 200, res.text
