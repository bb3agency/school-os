"""Invitation accepted: the school's user admins get an in-app notice (FR-IAM-031; F13;
lead decision D99, PO to confirm).

When an invited staff member accepts (on first sign-in, ``POST /me/accept-invitations``, or
explicitly, ``POST /me/invitations/{id}/accept``), every active ``user.manage`` holder of that
school (never the person, never break-glass support) gets one in-app notice in the same
transaction as ``membership.invitation_accepted``. The notice stores the person's user id (the
link) and a role code only; the name is resolved at read time. Synthetic data only.
"""

from __future__ import annotations

import sys
import uuid
from typing import Any

import pytest
from sqlalchemy import Engine, text

pytestmark = pytest.mark.db
W = sys.modules["sos_test_api_world"]
TEMPLATE = "membership.invitation_accepted"


def _notices(admin: Engine, tenant_id: uuid.UUID, user_id: uuid.UUID) -> list[Any]:
    with admin.connect() as c:
        return list(
            c.execute(
                text(
                    "SELECT recipient_membership_id, params, resource_type, resource_id "
                    "FROM ops.notifications WHERE tenant_id = :t AND template_key = :k "
                    "AND resource_id = :u"
                ),
                {"t": tenant_id, "k": TEMPLATE, "u": user_id},
            ).all()
        )


def test_FR_IAM_031_sign_in_acceptance_notifies_the_user_admins(
    api: Any, admin_engine: Engine
) -> None:
    school = W.provision_school()
    owner = W.add_member(admin_engine, school, ["owner"])
    office = W.add_member(admin_engine, school, ["office_admin"])
    teacher = W.add_member(admin_engine, school, ["teacher"])
    invitee = W.add_member(admin_engine, school, ["class_teacher"], status="invited")

    res = api.call(invitee, "POST", "/api/v1/me/accept-invitations")
    assert res.status_code == 200, res.text

    rows = _notices(admin_engine, school, invitee.user_id)
    recipients = {r.recipient_membership_id for r in rows}
    assert {owner.membership_id, office.membership_id} <= recipients
    assert teacher.membership_id not in recipients
    assert invitee.membership_id not in recipients
    for row in rows:
        # IDs and a role code only: no name, email or phone is stored with the notice.
        assert row.params == {"role": "class_teacher"}
        assert row.resource_type == "staff_account"

    # Accepting again changes nothing and adds no notice.
    again = api.call(invitee, "POST", "/api/v1/me/accept-invitations")
    assert again.json() == {"accepted": []}
    assert len(_notices(admin_engine, school, invitee.user_id)) == len(rows)


def test_FR_IAM_031_notice_names_the_member_at_read_time(api: Any, admin_engine: Engine) -> None:
    school = W.provision_school()
    owner = W.add_member(admin_engine, school, ["owner"])
    invitee = W.add_member(
        admin_engine,
        school,
        ["teacher"],
        status="invited",
        display_name="Synthetic Accepting Teacher",
    )
    assert api.call(invitee, "POST", "/api/v1/me/accept-invitations").status_code == 200

    listed = api.call(owner, "GET", "/api/v1/notifications")
    assert listed.status_code == 200, listed.text
    mine = [n for n in listed.json()["data"] if n["template_key"] == TEMPLATE]
    assert len(mine) == 1
    notice = mine[0]
    assert "Synthetic Accepting Teacher" in notice["title"]
    assert notice["resource_type"] == "staff_account"
    assert notice["resource_id"] == str(invitee.user_id)
    assert "teacher" in notice["body"]


def test_FR_IAM_031_unknown_or_custom_roles_are_stored_as_other(
    api: Any, admin_engine: Engine
) -> None:
    school = W.provision_school()
    W.add_member(admin_engine, school, ["owner"])
    invitee = W.add_member(admin_engine, school, [], status="invited")
    assert api.call(invitee, "POST", "/api/v1/me/accept-invitations").status_code == 200
    rows = _notices(admin_engine, school, invitee.user_id)
    assert rows
    assert all(r.params == {"role": "other"} for r in rows)


def test_FR_IAM_031_explicit_acceptance_notifies_the_inviting_schools_admins(
    api: Any, admin_engine: Engine
) -> None:
    a, b = W.provision_school(), W.provision_school()
    W.add_member(admin_engine, a, ["owner"])
    person = W.add_member(admin_engine, a, ["teacher"])
    owner_b = W.add_member(admin_engine, b, ["owner"])
    res = api.call(
        owner_b,
        "POST",
        "/api/v1/users",
        json={
            "idp_subject": person.subject,
            "display_name": "Synthetic Typed Name",
            "email": "typed@example.test",
            "preferred_language": "en",
            "roles": ["teacher"],
            "scopes": [],
        },
    )
    assert res.status_code == 201, res.text
    mid = res.json()["membership_id"]
    accepted = api.call(person, "POST", f"/api/v1/me/invitations/{mid}/accept")
    assert accepted.status_code == 200, accepted.text

    rows = _notices(admin_engine, b, person.user_id)
    assert {r.recipient_membership_id for r in rows} == {owner_b.membership_id}
    # The person's own school hears nothing.
    assert _notices(admin_engine, a, person.user_id) == []


def test_FR_IAM_031_declining_sends_no_notice(api: Any, admin_engine: Engine) -> None:
    a, b = W.provision_school(), W.provision_school()
    W.add_member(admin_engine, a, ["owner"])
    person = W.add_member(admin_engine, a, ["teacher"])
    owner_b = W.add_member(admin_engine, b, ["owner"])
    res = api.call(
        owner_b,
        "POST",
        "/api/v1/users",
        json={
            "idp_subject": person.subject,
            "display_name": "Synthetic Typed Name",
            "email": "typed@example.test",
            "preferred_language": "en",
            "roles": ["teacher"],
            "scopes": [],
        },
    )
    mid = res.json()["membership_id"]
    assert api.call(person, "POST", f"/api/v1/me/invitations/{mid}/decline").status_code == 200
    assert _notices(admin_engine, b, person.user_id) == []
