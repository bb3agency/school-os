"""An invitation from another school is no hold on a person, and no way in (ADR-0080 decision 8; X1
review; FR-ACC-070, FR-ACC-071, FR-ACC-074, FR-ACC-075; SEC-003).

Any school can invite anybody whose sign-in name it knows or guesses. That must not stop the
person's own school from helping them, and whoever learned a one-time password there must not end up
in the other school. Both orders of every pair (invite, accept, invite again) with a reset.
"""

from __future__ import annotations

import sys
import threading
import uuid
from collections.abc import Callable
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.core.db import tenant_session
from app.core.errors import DomainError
from app.identity import accounts, owner_access, people
from app.identity import service as identity
from app.identity.schemas import CredentialOut, PersonIn

pytestmark = pytest.mark.db
W = sys.modules["sos_test_api_world"]
A = sys.modules["sos_test_auth_support"]
P = sys.modules["sos_test_people_support"]
USERS = "/api/v1/users"
RESETS = ("password-reset", "mfa-reset")
JSON = dict[str, Any]

api = W.api
office = P.office
other = P.other
mail_on = P.mail_on


def invite(school: Any, person: JSON, status: int | None = 201, **body: Any) -> JSON:
    """Invite another school's person by their sign-in name."""
    res = school.call(
        "POST",
        USERS,
        {
            "display_name": "Synthetic Typed Here",
            "roles": ["teacher"],
            "existing_sign_in_name": person["credential"]["sign_in_name"],
            **body,
        },
    )
    assert status is None or res.status_code == status, res.text
    out: JSON = res.json()
    return out


def state(admin: Engine, school: Any, user_id: str) -> tuple[str, bool]:
    """``(status, withdrawn)`` of their membership in that school."""
    (row,) = A.rows(
        admin,
        "SELECT status, invitation_withdrawn_at IS NOT NULL AS withdrawn FROM core.memberships "
        "WHERE tenant_id = :t AND user_id = :u",
        t=school.tenant_id,
        u=user_id,
    )
    return row["status"], row["withdrawn"]


def token_after(what: str, person: JSON, answer: Any, bff: Any) -> str:
    """Sign in with what the reset left: the one-time password, or the password alone."""
    if what == "password-reset":
        return str(P.own_password(bff, answer)["tokens"]["access_token"])
    name = person["credential"]["sign_in_name"]
    return str(bff.signed_in(name, A.GOOD_PASSWORD)["access_token"])


def while_open(work: Callable[[], Any]) -> threading.Thread:
    """Start ``work`` while the caller's transaction is open: it must wait for it."""
    thread = threading.Thread(target=work)
    thread.start()
    thread.join(1.5)
    assert thread.is_alive(), "it waits for the other one"
    return thread


def reset_in(session: Any, office: Any, what: str, person: JSON) -> Any:
    ctx, user_id = P.context(office, office.clerk), uuid.UUID(person["id"])
    if what == "password-reset":
        return people.reset_password(session, ctx, user_id, "one_time_password")
    return people.reset_two_step(session, ctx, user_id)


# --- the own school helps, and the invitation ends ------------------------------------------------


@pytest.mark.parametrize("what", RESETS)
def test_FR_ACC_074_an_invitation_elsewhere_stops_no_help_and_ends_with_it(
    what: str, office: Any, other: Any, make_bff: Any, admin_engine: Engine
) -> None:
    bff = make_bff()
    person, _ = P.settled(office, bff)
    invited = invite(other, person)
    shown = office.call("GET", f"{USERS}/{person['id']}/sign-in").json()
    assert (shown["can_change"], shown["reason"]) == (True, None)
    res = P.change(office, what, person["id"])
    assert res.status_code == 200, res.text

    # Whoever holds the one-time password does not get into the other school.
    token = token_after(what, person, res.json(), make_bff())
    assert bff.call("GET", "/me/invitations", token=token).json() == {"data": []}
    late = bff.post(f"/me/invitations/{invited['membership_id']}/accept", token=token)
    assert (late.status_code, late.json()["code"]) == (404, "invitation_not_found")
    assert state(admin_engine, other, person["id"]) == ("removed", True)

    # The inviting school: audited as withdrawn in its own chain, and nothing about where or why.
    (event,) = other.events("membership.invitation_withdrawn")
    assert event["actor_id"] is None
    assert str(event["resource_id"]) == invited["membership_id"]
    assert event["summary"] == {"membership_id": invited["membership_id"]}
    row = other.call("GET", f"{USERS}/{person['id']}").json()
    assert (row["status"], row["invitation_withdrawn"]) == ("removed", True)
    assert (row["email"], row["last_login_at"], row["contact_hidden"]) == (None, None, True)
    for told in (str(dict(event)), str(row)):
        for secret in (office.code, str(office.tenant_id), str(office.clerk.user_id)):
            assert secret not in told
    assert office.events("membership.invitation_withdrawn") == []


def test_FR_ACC_074_the_school_can_invite_them_again(
    office: Any, other: Any, bff: Any, make_bff: Any, admin_engine: Engine
) -> None:
    person, _ = P.settled(office, bff)
    first = invite(other, person, roles=["office_staff"])
    given = P.change(office, "password-reset", person["id"]).json()
    # Not while the one-time password may be somebody else's.
    assert invite(other, person, status=409)["code"] == "sign_in_not_set_up"
    assert state(admin_engine, other, person["id"]) == ("removed", True)
    token = token_after("password-reset", person, given, make_bff())

    again = invite(other, person, display_name="Synthetic Second Try")
    assert (again["status"], again["invitation_withdrawn"]) == ("invited", False)
    assert (again["roles"], again["display_name"]) == (["teacher"], "Synthetic Second Try")
    assert again["membership_id"] == first["membership_id"]
    assert invite(other, person, status=409)["code"] == "duplicate"
    (pending,) = bff.call("GET", "/me/invitations", token=token).json()["data"]
    assert pending["roles"] == ["teacher"]
    done = bff.post(f"/me/invitations/{again['membership_id']}/accept", token=token)
    assert done.status_code == 200, done.text
    assert state(admin_engine, other, person["id"]) == ("active", False)
    # Accepted: now the account is shared, for both schools.
    for school in (office, other):
        refused = P.change(school, "password-reset", person["id"])
        assert (refused.status_code, refused.json()["code"]) == (409, "works_elsewhere")


def test_FR_ACC_074_who_declined_stays_as_they_are(
    office: Any, other: Any, bff: Any, admin_engine: Engine
) -> None:
    person, tokens = P.settled(office, bff)
    invited = invite(other, person)
    path = f"/me/invitations/{invited['membership_id']}/decline"
    assert bff.post(path, token=tokens["access_token"]).status_code == 200
    assert other.call("GET", f"{USERS}/{person['id']}").json()["invitation_withdrawn"] is False
    assert invite(other, person, status=409)["code"] == "was_removed"
    assert P.change(office, "password-reset", person["id"]).status_code == 200
    assert state(admin_engine, other, person["id"]) == ("removed", False)


def test_FR_ACC_074_an_invitation_that_waits_for_its_school_ends_too(
    office: Any, other: Any, bff: Any, admin_engine: Engine
) -> None:
    """A suspended school's invitation cannot be answered now, and could be later."""
    person, _ = P.settled(office, bff)
    invite(other, person)
    with admin_engine.begin() as c:
        c.execute(
            text("UPDATE core.tenants SET status = 'suspended' WHERE id = :t"),
            {"t": other.tenant_id},
        )
    assert P.change(office, "password-reset", person["id"]).status_code == 200
    assert state(admin_engine, other, person["id"]) == ("removed", True)


def test_FR_ACC_074_a_link_by_e_mail_ends_it_as_well(
    office: Any, other: Any, bff: Any, admin_engine: Engine, mail_on: None
) -> None:
    """The office chose the address the link goes to."""
    person = office.add(email=f"office.box.{uuid.uuid4().hex[:8]}@example.test")
    tokens = P.own_password(bff, person["credential"])["tokens"]
    bff.post("/me/accept-invitations", token=tokens["access_token"])
    invite(other, person)
    res = office.call("POST", f"{USERS}/{person['id']}/password-reset", {"delivery": "email_link"})
    assert res.status_code == 200, res.text
    assert state(admin_engine, other, person["id"]) == ("removed", True)


def test_FR_ACC_074_signing_out_or_a_refusal_leaves_the_invitation(
    office: Any, other: Any, bff: Any, admin_engine: Engine, mail_on: None
) -> None:
    person, _ = P.settled(office, bff)
    invite(other, person)
    assert P.change(office, "sign-out", person["id"]).status_code == 200
    nobody = W.add_member(admin_engine, office.tenant_id, ["office_staff"])
    assert P.change(office, "password-reset", person["id"], who=nobody).status_code == 403
    path = f"{USERS}/{person['id']}/password-reset"
    assert office.call("POST", path, {"delivery": "email_link"}).status_code == 422  # no address
    assert state(admin_engine, other, person["id"]) == ("invited", False)


def test_FR_ACC_074_an_owner_helped_by_schoolos_too(
    office: Any, other: Any, make_bff: Any, admin_engine: Engine
) -> None:
    """``owner_access``: two operators, or the admin shell of a school's own server."""
    owner = A.person()
    _, membership_id = A.link_member(admin_engine, owner, office.tenant_id, "owner")
    person = {"credential": {"sign_in_name": owner.sign_in_name}}
    invited = invite(other, person)
    (found,) = [
        o for o in owner_access.school_owners(office.tenant_id) if o.membership_id == membership_id
    ]
    assert found.works_elsewhere is False, "an invitation opens nothing"
    by = accounts.Actor("system", tenant_id=office.tenant_id)
    owner_access.give_one_time_password(office.tenant_id, found, by)
    assert state(admin_engine, other, invited["id"]) == ("removed", True)
    assert len(other.events("membership.invitation_withdrawn")) == 1


# --- at the same moment ---------------------------------------------------------------------------


@pytest.mark.parametrize("what", RESETS)
def test_FR_ACC_071_a_reset_that_comes_second_ends_the_invitation(
    what: str, office: Any, other: Any, bff: Any, admin_engine: Engine
) -> None:
    person, _ = P.settled(office, bff)
    name = person["credential"]["sign_in_name"]
    body = PersonIn(display_name="Racing", roles=["teacher"], existing_sign_in_name=name)
    later: JSON = {}
    with tenant_session(other.tenant_id, other.clerk.user_id) as session:
        people.create_person(session, P.context(other, other.clerk), body)
        thread = while_open(
            lambda: later.update(res=P.change(office, what, person["id"])),
        )
    thread.join(20)
    assert later["res"].status_code == 200, later["res"].text
    assert state(admin_engine, other, person["id"]) == ("removed", True)


def test_FR_ACC_071_a_reset_waits_for_an_answer_and_then_changes_nothing(
    office: Any, other: Any, bff: Any, make_bff: Any, admin_engine: Engine
) -> None:
    person, _ = P.settled(office, bff)
    invited = invite(other, person)
    later: JSON = {}
    with admin_engine.begin() as c:
        c.execute(
            text("SELECT * FROM core.respond_to_invitation(:s, :i, :m, true)"),
            {
                "s": str(P.account_of(admin_engine, person["id"])),
                "i": identity.staff_issuer(),
                "m": invited["membership_id"],
            },
        )
        thread = while_open(
            lambda: later.update(res=P.change(office, "password-reset", person["id"]))
        )
    thread.join(20)
    assert (later["res"].status_code, later["res"].json()["code"]) == (409, "works_elsewhere")
    assert state(admin_engine, other, person["id"]) == ("active", False)
    name = person["credential"]["sign_in_name"]
    assert make_bff().signed_in(name, A.GOOD_PASSWORD), "their own password still works"


@pytest.mark.parametrize("what", RESETS)
def test_FR_ACC_071_an_answer_waits_for_the_reset_and_finds_nothing(
    what: str, office: Any, other: Any, bff: Any, admin_engine: Engine
) -> None:
    person, _ = P.settled(office, bff)
    invited = invite(other, person)
    later: JSON = {}

    def accept() -> None:
        try:
            later["res"] = identity.respond_to_invitation(
                str(P.account_of(admin_engine, person["id"])),
                issuer=identity.staff_issuer(),
                membership_id=uuid.UUID(invited["membership_id"]),
                accept=True,
            )
        except DomainError as refused:
            later["res"] = refused.code

    with tenant_session(office.tenant_id, office.clerk.user_id) as session:
        reset_in(session, office, what, person)
        thread = while_open(accept)
    thread.join(20)
    assert later["res"] == "invitation_not_found"
    assert state(admin_engine, other, person["id"]) == ("removed", True)


def test_FR_ACC_071_an_invitation_sent_again_waits_for_the_reset(
    office: Any, other: Any, bff: Any, admin_engine: Engine
) -> None:
    """Inviting again changes a row that is there already, so the person's own row does not hold it
    back as it does a first invitation."""
    person, _ = P.settled(office, bff)
    invite(other, person)
    assert P.change(office, "mfa-reset", person["id"]).status_code == 200
    later: JSON = {}
    with tenant_session(office.tenant_id, office.clerk.user_id) as session:
        reset_in(session, office, "password-reset", person)
        thread = while_open(lambda: later.update(res=invite(other, person, status=None)))
    thread.join(20)
    assert later["res"]["code"] == "sign_in_not_set_up"
    assert state(admin_engine, other, person["id"]) == ("removed", True)


def test_FR_ACC_071_a_reset_waits_for_an_invitation_sent_again(
    office: Any, other: Any, bff: Any, admin_engine: Engine
) -> None:
    person, _ = P.settled(office, bff)
    invite(other, person)
    assert P.change(office, "mfa-reset", person["id"]).status_code == 200
    name = person["credential"]["sign_in_name"]
    body = PersonIn(display_name="Racing", roles=["teacher"], existing_sign_in_name=name)
    later: JSON = {}
    with tenant_session(other.tenant_id, other.clerk.user_id) as session:
        people.create_person(session, P.context(other, other.clerk), body)
        thread = while_open(
            lambda: later.update(res=P.change(office, "password-reset", person["id"]))
        )
    thread.join(20)
    assert later["res"].status_code == 200, later["res"].text
    assert state(admin_engine, other, person["id"]) == ("removed", True)


# --- when half of a reset is lost -----------------------------------------------------------------


@pytest.mark.parametrize("what", RESETS)
def test_FR_ACC_075_an_invitation_older_than_a_reset_opens_nothing(
    what: str, office: Any, other: Any, make_bff: Any, admin_engine: Engine
) -> None:
    """The account lives under another database role and commits first. When the school's own
    transaction is lost after that, the one-time password is out and the invitation still open: the
    answer looks at the account's own events."""
    bff = make_bff()
    person, _ = P.settled(office, bff)
    invited = invite(other, person)

    def half_a_reset() -> Any:
        with tenant_session(office.tenant_id, office.clerk.user_id) as session:
            issued.append(reset_in(session, office, what, person))
            raise RuntimeError("the connection was lost")

    issued: list[Any] = []
    with pytest.raises(RuntimeError, match="lost"):
        half_a_reset()
    assert state(admin_engine, other, person["id"]) == ("invited", False)
    (given,) = issued
    answer = given.model_dump() if isinstance(given, CredentialOut) else None
    token = token_after(what, person, answer, make_bff())
    late = bff.post(f"/me/invitations/{invited['membership_id']}/accept", token=token)
    assert (late.status_code, late.json()["code"]) == (404, "invitation_not_found")
    assert state(admin_engine, other, person["id"]) == ("removed", True)
    assert len(other.events("membership.invitation_withdrawn")) == 1
    assert other.events("membership.invitation_accepted") == []
    # A new invitation is a new start.
    again = invite(other, person)
    ok = bff.post(f"/me/invitations/{again['membership_id']}/accept", token=token)
    assert ok.status_code == 200, ok.text


# --- a new school's owner who already had a sign-in -----------------------------------------------


def test_FR_ACC_074_an_operator_can_open_the_first_owners_invitation_again(
    office: Any, bff: Any, make_bff: Any, admin_engine: Engine
) -> None:
    """Nobody in the new school could invite them again: the operator's "send again" does."""
    person, _ = P.settled(office, bff)
    school = W.provision_school()
    other = P.Office.__new__(P.Office)
    other.api, other.admin, other.tenant_id = office.api, admin_engine, school
    account = P.account_of(admin_engine, person["id"])
    other.join(account, role="owner", status="invited")
    given = P.change(office, "password-reset", person["id"])
    assert given.status_code == 200, given.text
    assert state(admin_engine, other, person["id"]) == ("removed", True)

    def send_again() -> None:
        with tenant_session(school) as session:
            people.reopen_owner_invitation(session)

    send_again()  # the one-time password may still be somebody else's
    assert state(admin_engine, other, person["id"]) == ("removed", True)
    token_after("password-reset", person, given.json(), make_bff())
    send_again()
    assert state(admin_engine, other, person["id"]) == ("invited", False)
    (event,) = other.events("membership.status_changed")
    assert (event["summary"]["from"], event["summary"]["to"]) == ("removed", "invited")
    # Not once the school has somebody: they invite people themselves.
    assert P.change(office, "mfa-reset", person["id"]).status_code == 200
    W.add_member(admin_engine, school, ["owner"])
    send_again()
    assert state(admin_engine, other, person["id"]) == ("removed", True)
