"""A time-bound role next to other jobs (FR-QA5-010, FR-QA5-011; docs/07 §6.2, SEC-003): it never
leaves a school without an owner, and a wrong tick can be taken back. Synthetic data only."""

from __future__ import annotations

import datetime as dt
import sys
from typing import Any

import pytest
from sqlalchemy import Engine, text

pytestmark = pytest.mark.db
W = sys.modules["sos_test_api_world"]
USERS = "/api/v1/users"


def _roles(api: Any, who: Any, member: Any, *roles: str) -> Any:
    return api.call(who, "PUT", f"{USERS}/{member.user_id}/roles", json={"roles": list(roles)})


def test_FR_QA5_010_the_last_owner_never_gets_an_end_date(api: Any, admin_engine: Engine) -> None:
    tenant_id = W.provision_school()
    owner = W.add_member(admin_engine, tenant_id, ["owner"])

    # "Auditor (read-only)" ticked next to "Owner": in 14 days the school would have no owner.
    res = _roles(api, owner, owner, "owner", "auditor_readonly")
    assert res.status_code == 409, res.text
    assert res.json()["code"] == "last_owner"
    same = api.call(owner, "GET", f"{USERS}/{owner.user_id}").json()
    assert (same["roles"], same["expires_at"]) == (["owner"], None)


def test_FR_QA5_010_an_owner_whose_access_ends_is_not_the_one_who_remains(
    api: Any, admin_engine: Engine
) -> None:
    tenant_id = W.provision_school()
    owner = W.add_member(admin_engine, tenant_id, ["owner"])
    second = W.add_member(admin_engine, tenant_id, ["owner"])
    assert _roles(api, owner, second, "owner", "auditor_readonly").status_code == 200

    # ``second`` is an owner for 14 more days: ``owner`` is the one who must stay.
    res = _roles(api, owner, owner, "principal")
    assert (res.status_code, res.json().get("code")) == (409, "last_owner")
    version = api.call(second, "GET", f"{USERS}/{owner.user_id}").json()["version"]
    res = api.call(
        second,
        "PATCH",
        f"{USERS}/{owner.user_id}",
        json={"status": "suspended"},
        headers={"If-Match": f'W/"{version}"'},
    )
    assert (res.status_code, res.json().get("code")) == (409, "last_owner")
    # The other way round nothing is in the way.
    assert _roles(api, owner, second, "principal").status_code == 200


def test_FR_QA5_011_taking_the_time_bound_role_off_again_takes_its_end_off(
    api: Any, admin_engine: Engine
) -> None:
    tenant_id = W.provision_school()
    owner = W.add_member(admin_engine, tenant_id, ["owner"])
    head = W.add_member(admin_engine, tenant_id, ["principal"])
    assert _roles(api, owner, head, "principal", "auditor_readonly").json()["expires_at"]

    undone = _roles(api, owner, head, "principal")
    assert undone.status_code == 200, undone.text
    assert undone.json()["expires_at"] is None, "the principal would be locked out in 14 days"
    events = W.audit_events(admin_engine, tenant_id, "membership.expiry_set")
    assert sorted(e["summary"]["expires_at"] is None for e in events) == [False, True]

    # Also when it was noticed only after the access had ended.
    assert _roles(api, owner, head, "principal", "auditor_readonly").status_code == 200
    with admin_engine.begin() as c:
        c.execute(
            text(
                "UPDATE core.memberships SET created_at = now() - interval '30 days', "
                "expires_at = :e WHERE id = :m"
            ),
            {"e": dt.datetime.now(dt.UTC) - dt.timedelta(hours=1), "m": head.membership_id},
        )
    assert api.call(head, "GET", "/api/v1/me").status_code == 403
    assert _roles(api, owner, head, "principal").json()["expires_at"] is None
    assert api.call(head, "GET", "/api/v1/me").status_code == 200


def test_FR_QA5_011_the_window_of_a_real_auditor_is_not_prolonged(
    api: Any, admin_engine: Engine
) -> None:
    tenant_id = W.provision_school()
    owner = W.add_member(admin_engine, tenant_id, ["owner"])
    member = W.add_member(admin_engine, tenant_id, ["teacher"])
    first = _roles(api, owner, member, "auditor_readonly").json()["expires_at"]
    both = _roles(api, owner, member, "auditor_readonly", "teacher").json()
    assert both["expires_at"] == first
