"""Nobody gives, takes away or unlocks beyond their own reach (FR-IAM-032, FR-IAM-033; SEC-003).

- ``POST /users/{id}/sign-in-unlock`` follows the reach rule of the other status actions.
- A role or scope is given (and taken away) only as wide as the caller holds each permission:
  custom roles reach the membership's scopes only, so a class-limited ``role.assign`` or
  ``user.manage`` never hands out school-wide access, to itself or anyone else.

Synthetic schools and people only.
"""

from __future__ import annotations

import sys
import uuid
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.authz.catalog import system_roles
from app.core import ratelimit as rl

pytestmark = pytest.mark.db
W = sys.modules["sos_test_api_world"]
USERS = "/api/v1/users"
SCHOOL = {"type": "school", "ref": None}


def _custom_role(admin: Engine, tenant: uuid.UUID, key: str, *permissions: str) -> None:
    role_id = uuid.uuid4()
    with admin.begin() as c:
        c.execute(
            text(
                "INSERT INTO core.roles (id, tenant_id, key, name_en, name_te, is_system) "
                "VALUES (:r, :t, :k, :k, :k, false)"
            ),
            {"r": role_id, "t": tenant, "k": key},
        )
        for permission in permissions:
            c.execute(
                text(
                    "INSERT INTO core.role_permissions (tenant_id, role_id, permission_key) "
                    "VALUES (:t, :r, :p)"
                ),
                {"t": tenant, "r": role_id, "p": permission},
            )


@pytest.fixture
def school(admin_engine: Engine, app_engine: Engine, platform_engine: Engine) -> Any:
    out = W.School(W.provision_school())
    out.people["owner"] = W.add_member(admin_engine, out.tenant_id, ["owner"])
    W.build_structure(out, out.people["owner"])
    head = ("role.assign", "user.manage", "student.read_basic")
    _custom_role(admin_engine, out.tenant_id, "class_head", *head)
    _custom_role(admin_engine, out.tenant_id, "class_reader", "student.read_basic")
    out.people["head"] = W.add_member(
        admin_engine, out.tenant_id, ["class_head"], scopes=[("class", out.ids["class_x"])]
    )
    return out


def _refused(res: Any, status: int = 403, code: str = "role_not_grantable") -> None:
    assert (res.status_code, res.json().get("code")) == (status, code), res.text


def _ref(kind: str, value: uuid.UUID) -> dict[str, str]:
    return {"type": kind, "ref": str(value)}


# --- FR-IAM-032: sign-in unlock ------------------------------------------------------------------


def _unlock(api: Any, who: Any, target: Any) -> Any:
    return api.call(who, "POST", f"{USERS}/{target.user_id}/sign-in-unlock")


def _unlocks(admin: Engine, tenant: uuid.UUID) -> int:
    return len(W.audit_events(admin, tenant, "auth.login.unlocked"))


def test_FR_IAM_032_office_admin_unlocks_only_within_their_reach(
    api: Any, admin_engine: Engine, school: Any
) -> None:
    tid = school.tenant_id
    admin = W.add_member(admin_engine, tid, ["office_admin"])
    for role in ("owner", "principal", "office_admin"):
        _refused(_unlock(api, admin, W.add_member(admin_engine, tid, [role])))
    assert _unlocks(admin_engine, tid) == 0
    teacher = W.add_member(admin_engine, tid, ["teacher"])
    assert _unlock(api, admin, teacher).status_code == 200
    assert _unlocks(admin_engine, tid) == 1


def test_FR_IAM_032_principal_and_owner_reach_as_for_other_status_actions(
    api: Any, admin_engine: Engine, school: Any
) -> None:
    tid, owner = school.tenant_id, school.people["owner"]
    second = W.add_member(admin_engine, tid, ["owner"])
    principal = W.add_member(admin_engine, tid, ["principal"])
    admin = W.add_member(admin_engine, tid, ["office_admin"])
    assert _unlock(api, principal, admin).status_code == 200
    _refused(_unlock(api, principal, owner))
    # Another owner is the way to unlock an owner at once.
    assert _unlock(api, second, owner).status_code == 200
    assert _unlock(api, owner, principal).status_code == 200


def test_FR_IAM_032_nobody_unlocks_themselves_or_a_removed_member(
    api: Any, admin_engine: Engine, school: Any
) -> None:
    tid, owner = school.tenant_id, school.people["owner"]
    _refused(_unlock(api, owner, owner), 409, "own_account")
    removed = W.add_member(admin_engine, tid, ["teacher"], status="removed")
    _refused(_unlock(api, owner, removed), 409, "invalid_state")
    assert _unlocks(admin_engine, tid) == 0


def test_FR_IAM_032_an_open_invitation_shows_nothing_of_another_schools_member(
    api: Any, admin_engine: Engine, school: Any
) -> None:
    """DL-09: ``was_locked`` would tell the inviting school about the person's sign-ins."""
    tid, owner = school.tenant_id, school.people["owner"]
    elsewhere = W.add_member(admin_engine, W.provision_school(), ["principal"])
    with admin_engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO core.memberships (id, tenant_id, user_id, status) "
                "VALUES (gen_random_uuid(), :t, :u, 'invited')"
            ),
            {"t": tid, "u": elsewhere.user_id},
        )
    _refused(_unlock(api, owner, elsewhere), 409, "invitation_needs_consent")
    # A new account this school invited is unlocked as before.
    new = W.add_member(admin_engine, tid, ["teacher"], status="invited")
    assert _unlock(api, owner, new).status_code == 200


def test_FR_IAM_032_a_lockout_always_ends_by_itself() -> None:
    """The only owner of a school can always sign in again without anybody's help: the longest
    wait is 30 minutes (FR-IAM-015)."""
    failures = rl.load_config().auth_failures
    assert 0 < failures.subject.max_delay_s <= 1800
    assert 0 < failures.subject_ip.max_delay_s <= 1800


# --- FR-IAM-033: no wider than you hold it -------------------------------------------------------


def test_FR_IAM_033_class_limited_assigner_cannot_widen_their_own_or_others_scopes(
    api: Any, admin_engine: Engine, school: Any
) -> None:
    head, ids = school.people["head"], school.ids
    reader = W.add_member(admin_engine, school.tenant_id, ["class_reader"])
    for target in (head, reader):
        url = f"{USERS}/{target.user_id}/scopes"
        for wider in (SCHOOL, _ref("class", ids["class_ix"]), _ref("section", ids["section_9a"])):
            body = {"scopes": [_ref("class", ids["class_x"]), wider]}
            _refused(api.call(head, "PUT", url, json=body))
    # Their own class and its sections are theirs to give, and to take back.
    url = f"{USERS}/{reader.user_id}/scopes"
    for scopes in ([_ref("class", ids["class_x"])], [_ref("section", ids["section_10a"])], []):
        res = api.call(head, "PUT", url, json={"scopes": scopes})
        assert res.status_code == 200, res.text


def test_FR_IAM_033_class_limited_assigner_cannot_take_wider_access_away(
    api: Any, admin_engine: Engine, school: Any
) -> None:
    head = school.people["head"]
    reader = W.add_member(
        admin_engine, school.tenant_id, ["class_reader"], scopes=[("school", None)]
    )
    url = f"{USERS}/{reader.user_id}"
    _refused(api.call(head, "PUT", f"{url}/scopes", json={"scopes": []}))
    _refused(api.call(head, "PUT", f"{url}/roles", json={"roles": ["class_head"]}))


def test_FR_IAM_033_class_limited_assigner_cannot_give_roles_beyond_their_class(
    api: Any, admin_engine: Engine, school: Any
) -> None:
    head, ids, tid = school.people["head"], school.ids, school.tenant_id
    both = {"roles": ["teacher", "class_reader"]}
    # A member who already reaches another class or the school would get the permission there.
    for scopes in ([("school", None)], [("class", ids["class_ix"])]):
        wide = W.add_member(admin_engine, tid, ["teacher"], scopes=scopes)
        _refused(api.call(head, "PUT", f"{USERS}/{wide.user_id}/roles", json=both))
    narrow = W.add_member(admin_engine, tid, ["teacher"], scopes=[("section", ids["section_10a"])])
    res = api.call(head, "PUT", f"{USERS}/{narrow.user_id}/roles", json=both)
    assert res.status_code == 200, res.text


def test_FR_IAM_033_a_scoped_permission_never_becomes_a_school_wide_one(
    api: Any, admin_engine: Engine, school: Any
) -> None:
    """The custom role holds every permission of ``teacher``, but only for class X, while the
    system role grants ``task.read`` and ``support.ticket.create`` school-wide."""
    tid = school.tenant_id
    keys = system_roles()["teacher"].permission_keys
    _custom_role(admin_engine, tid, "teacher_lead", "role.assign", "user.manage", *keys)
    lead = W.add_member(
        admin_engine, tid, ["teacher_lead"], scopes=[("class", school.ids["class_x"])]
    )
    target = W.add_member(admin_engine, tid, ["class_reader"])
    url = f"{USERS}/{target.user_id}/roles"
    _refused(api.call(lead, "PUT", url, json={"roles": ["class_reader", "teacher"]}))
    roles = api.call(lead, "GET", "/api/v1/roles", params={"limit": 200}).json()["data"]
    assert {r["key"] for r in roles if r["grantable"]} == {
        "class_head",
        "class_reader",
        "teacher_lead",
    }
    # The same role held school-wide gives it.
    wide = W.add_member(admin_engine, tid, ["teacher_lead"], scopes=[("school", None)])
    res = api.call(wide, "PUT", url, json={"roles": ["class_reader", "teacher"]})
    assert res.status_code == 200, res.text


def _invite(api: Any, who: Any, role: str, *scopes: dict[str, Any]) -> Any:
    body = {
        "idp_subject": f"sub-{uuid.uuid4().hex}",
        "display_name": "Synthetic Invitee",
        "roles": [role],
        "scopes": list(scopes),
    }
    return api.call(who, "POST", USERS, json=body)


def test_FR_IAM_033_class_limited_manager_invites_only_into_their_class(
    api: Any, admin_engine: Engine, school: Any
) -> None:
    head, ids, tid = school.people["head"], school.ids, school.tenant_id
    _custom_role(admin_engine, tid, "inviter", "user.manage")
    inviter = W.add_member(admin_engine, tid, ["inviter"], scopes=[("class", ids["class_x"])])
    # School-wide system roles, however unprivileged, are beyond a class-limited user.manage.
    for who in (head, inviter):
        for role in ("office_staff", "accountant", "teacher"):
            _refused(_invite(api, who, role, _ref("class", ids["class_x"])))
    for wider in (SCHOOL, _ref("class", ids["class_ix"]), _ref("section", ids["section_9a"])):
        _refused(_invite(api, head, "class_reader", wider))
    res = _invite(api, head, "class_reader", _ref("section", ids["section_10a"]))
    assert res.status_code == 201, res.text


def test_FR_IAM_033_class_limited_manager_suspends_only_within_their_class(
    api: Any, admin_engine: Engine, school: Any
) -> None:
    head, ids, tid = school.people["head"], school.ids, school.tenant_id

    def suspend(target: Any) -> Any:
        url = f"{USERS}/{target.user_id}"
        etag = api.call(head, "GET", url).headers["ETag"]
        body = {"status": "suspended"}
        return api.call(head, "PATCH", url, json=body, headers={"If-Match": etag})

    beyond: list[tuple[list[str], list[tuple[str, uuid.UUID | None]]]] = [
        (["accountant"], []),
        (["class_reader"], [("class", ids["class_ix"])]),
        (["class_reader"], [("school", None)]),
    ]
    for roles, scopes in beyond:
        member = W.add_member(admin_engine, tid, roles, scopes=scopes)
        _refused(suspend(member))
        _refused(_unlock(api, head, member))
    mine = W.add_member(admin_engine, tid, ["class_reader"], scopes=[("class", ids["class_x"])])
    assert suspend(mine).status_code == 200


def test_FR_IAM_033_school_scope_invite_needs_the_permissions_school_wide(
    api: Any, admin_engine: Engine, school: Any
) -> None:
    """A-19 let any ``role.assign`` holder invite a class teacher for the whole school."""
    tid = school.tenant_id
    _custom_role(admin_engine, tid, "hr", "role.assign", "user.manage")
    hr = W.add_member(admin_engine, tid, ["hr"], scopes=[("school", None)])
    _refused(_invite(api, hr, "class_teacher", SCHOOL))
    assert _invite(api, hr, "class_teacher").status_code == 201
    principal = W.add_member(admin_engine, tid, ["principal"])
    assert _invite(api, principal, "class_teacher", SCHOOL).status_code == 201
