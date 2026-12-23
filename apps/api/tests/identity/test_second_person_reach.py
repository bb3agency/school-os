"""FR-DDA-413: an office admin cannot make themselves the second person of their own fee request.

An accountant approves concessions, receipt cancellations and refunds. An office admin who records
and requests them may not get hold of such an account: neither by making one up nor by giving an
existing accountant a new password or taking their phone off (FR-IAM-032, FR-IAM-033).
"""

from __future__ import annotations

import sys
from typing import Any

from sqlalchemy import Engine

W = sys.modules["sos_test_api_world"]
P = sys.modules["sos_test_people_support"]
USERS = P.USERS
api = W.api
office = P.office
change = P.change

REFUSED = (403, "role_not_grantable")


def _outcome(res: Any) -> tuple[int, str]:
    return res.status_code, str(res.json().get("code"))


def test_FR_DDA_413_an_office_admin_cannot_make_up_an_accountant(
    office: Any, admin_engine: Engine
) -> None:
    before = len(W.audit_events(admin_engine, office.tenant_id))
    for roles in (["accountant"], ["office_staff", "accountant"], ["auditor_readonly"]):
        res = office.call("POST", USERS, {"display_name": "Synthetic Second Self", "roles": roles})
        assert _outcome(res) == REFUSED, (roles, res.text)
    batch = office.call(
        "POST",
        f"{USERS}/batch",
        {"people": [{"display_name": "Synthetic Listed", "roles": ["accountant"]}]},
    )
    assert batch.json()["results"][0]["code"] == "role_not_grantable", batch.text
    assert batch.json()["results"][0]["credential"] is None
    assert len(W.audit_events(admin_engine, office.tenant_id)) == before
    listed = {r["key"]: r for r in office.call("GET", "/api/v1/roles?limit=200").json()["data"]}
    assert listed["accountant"]["grantable"] is False
    assert listed["auditor_readonly"]["grantable"] is False
    for key in ("office_staff", "exam_coordinator", "class_teacher", "teacher"):
        assert listed[key]["grantable"] is True, key


def test_FR_DDA_413_an_office_admin_cannot_take_over_an_accountants_sign_in(
    office: Any, admin_engine: Engine
) -> None:
    accountant = W.add_member(admin_engine, office.tenant_id, ["accountant"])
    W.give_sign_in(admin_engine, accountant)
    for what in ("password-reset", "mfa-reset", "sign-out"):
        res = change(office, what, accountant.user_id)
        assert _outcome(res) == REFUSED, (what, res.text)
    shown = office.call("GET", f"{USERS}/{accountant.user_id}/sign-in").json()
    assert (shown["can_change"], shown["reason"]) == (False, "role_not_grantable")
    etag = office.call("GET", f"{USERS}/{accountant.user_id}").headers["ETag"]
    moved = office.call(
        "PATCH",
        f"{USERS}/{accountant.user_id}",
        {"email": "synthetic.clerk@example.test"},
        headers={"If-Match": etag},
    )
    assert _outcome(moved) == REFUSED, moved.text


def test_FR_DDA_413_the_principal_and_the_owner_still_manage_the_accountant(
    office: Any, admin_engine: Engine
) -> None:
    principal = W.add_member(admin_engine, office.tenant_id, ["principal"])
    for n, who in enumerate((principal, office.owner)):
        added = office.add(f"Synthetic Accounts {n}", roles=["accountant"], who=who)
        res = change(office, "password-reset", added["id"], who=who)
        assert res.status_code == 200, res.text
