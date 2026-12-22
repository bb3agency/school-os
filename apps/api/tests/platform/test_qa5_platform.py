"""SchoolOS's own side after the wave Q5 deep audit (docs/03 §3.141; FR-QA5-120..134).

Synthetic operators and schools only.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any

import pytest

from .conftest import Api, MakeOperator, Operator, provision_payload

pytestmark = pytest.mark.db


def _live_school(api: Api, owner: Operator, plan: uuid.UUID) -> str:
    res = api.call("POST", "/tenants", owner, json=provision_payload(plan, start_as="active"))
    assert res.status_code == 201, res.text
    tid = str(res.json()["tenant_id"])
    assert api.call("POST", f"/tenants/{tid}/activate", owner).status_code == 200
    return tid


def _operator_row(api: Api, owner: Operator, operator_id: uuid.UUID) -> dict[str, Any]:
    """One operator of the list, over all its pages: the tests share one database, which may hold
    more operators than one page."""
    cursor = None
    while True:
        query = "/operators?limit=200" + (f"&cursor={cursor}" if cursor else "")
        body = api.call("GET", query, owner).json()
        for row in body["data"]:
            if row["id"] == str(operator_id):
                return dict(row)
        cursor = body["next_cursor"]
        assert cursor is not None, "the operator is on no page of the list"


def test_FR_QA5_120_a_second_roles_dialog_opened_on_old_roles_cannot_undo_a_change(
    api: Api, owner: Operator, make_operator: MakeOperator
) -> None:
    """Two owners open the same colleague's roles. The first adds billing; the second, still
    looking at the old roles, saves only support. That used to remove billing without a word; it
    is now 412 and nothing changes. Without ``If-Match`` the route answers 400 like every other
    control-plane update (AA-13)."""
    colleague = make_operator("support_agent")
    second_owner = make_operator("platform_owner")
    read = _operator_row(api, owner, colleague.id)
    etag = {"If-Match": f'"{read["version"]}"'}

    first = api.call(
        "PUT",
        f"/operators/{colleague.id}/roles",
        owner,
        json={"roles": ["support_agent", "billing_admin"]},
        headers=etag,
    )
    assert first.status_code == 200, first.text
    assert first.json()["version"] == read["version"] + 1
    assert first.headers["ETag"] == f'"{read["version"] + 1}"'

    stale = api.call(
        "PUT",
        f"/operators/{colleague.id}/roles",
        second_owner,
        json={"roles": ["support_agent"]},
        headers=etag,
    )
    assert (stale.status_code, stale.json()["code"]) == (412, "precondition_failed")
    missing = api.call(
        "PUT", f"/operators/{colleague.id}/roles", second_owner, json={"roles": ["support_agent"]}
    )
    assert (missing.status_code, missing.json()["code"]) == (400, "if_match_required")
    now = _operator_row(api, owner, colleague.id)
    assert now["roles"] == ["billing_admin", "support_agent"]

    # The same roles again change nothing and keep the version.
    same = api.set_roles(owner, colleague.id, ["billing_admin", "support_agent"])
    assert (same.status_code, same.json()["version"]) == (200, now["version"])


def test_FR_QA5_121_an_approval_names_the_offboarding_request_it_approves(
    api: Api,
    owner: Operator,
    make_operator: MakeOperator,
    make_plan: Callable[..., uuid.UUID],
) -> None:
    """B opens the school with A's request on screen. A withdraws; C asks again with another
    reason. B's approval used to approve C's request, which B never read: it is now 409
    ``request_changed`` and the school stays as it was. Approving the request on screen works."""
    first, second, third = (make_operator("platform_owner") for _ in range(3))
    tid = _live_school(api, owner, make_plan())
    reason = {"reason": "School's written request"}
    asked = api.call("POST", f"/tenants/{tid}/offboarding", first, json=reason)
    assert asked.status_code == 202, asked.text
    seen = asked.json()["offboard_requested_at"]

    assert api.call("POST", f"/tenants/{tid}/offboarding:withdraw", first).status_code == 200
    again = api.call(
        "POST", f"/tenants/{tid}/offboarding", third, json={"reason": "Another reason entirely"}
    )
    assert again.status_code == 202, again.text

    stale = api.call(
        "POST", f"/tenants/{tid}/offboarding:approve", second, json={"requested_at": seen}
    )
    assert (stale.status_code, stale.json()["code"]) == (409, "request_changed")
    school = api.call("GET", f"/tenants/{tid}", owner).json()
    assert (school["tenant_status"], school["offboard_requested_by"]) == ("active", str(third.id))

    current = api.call(
        "POST",
        f"/tenants/{tid}/offboarding:approve",
        second,
        json={"requested_at": again.json()["offboard_requested_at"]},
    )
    assert current.status_code == 200, current.text
    assert current.json()["tenant_status"] == "offboarding"


def test_FR_QA5_123_a_second_confirmation_confirms_the_schools_the_operator_read(
    api: Api, make_operator: MakeOperator
) -> None:
    """A gives the first confirmation for one school; B opens the incident. C adds a second
    school (clearing A's confirmation) and confirms first. B's click used to complete the
    confirmation of two schools, one B never saw, and both would be told of a breach. With the
    version B read it is 412; read again, B confirms."""
    from .test_incidents import _open, _school

    a, b, c = (make_operator("platform_owner") for _ in range(3))
    iid = _open(api, a)["id"]
    school = {"categories": ["attendance"], "approx_people": 40}
    assert (
        api.call(
            "POST", f"/incidents/{iid}/schools", a, json={"tenant_id": str(_school())} | school
        ).status_code
        == 200
    )
    assert api.call("POST", f"/incidents/{iid}/confirm", a).status_code == 200
    seen = api.call("GET", f"/incidents/{iid}", b).json()["version"]

    added = api.call(
        "POST", f"/incidents/{iid}/schools", c, json={"tenant_id": str(_school())} | school
    )
    assert added.status_code == 200, added.text
    assert api.call("POST", f"/incidents/{iid}/confirm", c).status_code == 200

    stale = api.call("POST", f"/incidents/{iid}/confirm", b, headers={"If-Match": f'"{seen}"'})
    assert (stale.status_code, stale.json()["code"]) == (412, "precondition_failed")
    read = api.call("GET", f"/incidents/{iid}", b).json()
    assert read["confirmed_at"] is None
    done = api.call(
        "POST", f"/incidents/{iid}/confirm", b, headers={"If-Match": f'"{read["version"]}"'}
    )
    assert done.status_code == 200, done.text
    assert done.json()["confirmed_at"] is not None
