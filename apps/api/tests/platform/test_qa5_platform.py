"""SchoolOS's own side after the wave Q5 deep audit (docs/03 §3.141; FR-QA5-120..134).

Synthetic operators and schools only.
"""

from __future__ import annotations

import pytest

from .conftest import Api, MakeOperator, Operator

pytestmark = pytest.mark.db


def test_FR_QA5_120_a_second_roles_dialog_opened_on_old_roles_cannot_undo_a_change(
    api: Api, owner: Operator, make_operator: MakeOperator
) -> None:
    """Two owners open the same colleague's roles. The first adds billing; the second, still
    looking at the old roles, saves only support. That used to remove billing without a word; it
    is now 412 and nothing changes. Without ``If-Match`` the route answers 400 like every other
    control-plane update (AA-13)."""
    colleague = make_operator("support_agent")
    second_owner = make_operator("platform_owner")
    listed = api.call("GET", "/operators?limit=200", owner).json()["data"]
    read = next(o for o in listed if o["id"] == str(colleague.id))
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
    listed = api.call("GET", "/operators?limit=200", owner).json()["data"]
    now = next(o for o in listed if o["id"] == str(colleague.id))
    assert now["roles"] == ["billing_admin", "support_agent"]

    # The same roles again change nothing and keep the version.
    same = api.set_roles(owner, colleague.id, ["billing_admin", "support_agent"])
    assert (same.status_code, same.json()["version"]) == (200, now["version"])
