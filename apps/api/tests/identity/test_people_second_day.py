"""What happens to a person's sign-in after the first day: removed before they came, promoted while
signed in, a mistyped e-mail corrected (ADR-0080; FR-QA5-019). Real routes, synthetic data."""

from __future__ import annotations

import sys
from typing import Any

import pytest
from sqlalchemy import Engine

from app.core.db import auth_session
from app.identity import accounts
from app.identity import auth_repository as repo

pytestmark = pytest.mark.db
W = sys.modules["sos_test_api_world"]
A = sys.modules["sos_test_auth_support"]
P = sys.modules["sos_test_people_support"]
USERS = P.USERS
api = W.api
office = P.office
mail_on = P.mail_on


def _patch(office: Any, user_id: str, body: dict[str, Any]) -> None:
    version = office.call("GET", f"{USERS}/{user_id}").json()["version"]
    res = office.call("PATCH", f"{USERS}/{user_id}", body, headers={"If-Match": f'W/"{version}"'})
    assert res.status_code == 200, res.text


def test_FR_QA5_019_the_slip_of_somebody_removed_before_they_came_opens_no_school(
    office: Any, bff: Any
) -> None:
    added = office.add("Synthetic Never Came")
    _patch(office, added["id"], {"status": "removed"})
    tokens = P.own_password(bff, added["credential"])["tokens"]
    access = tokens["access_token"]
    accepted = bff.post("/me/accept-invitations", token=access)
    assert accepted.json() == {"accepted": []}
    assert bff.call("GET", "/me/schools", token=access).json()["data"] == []
    assert bff.call("GET", "/me", token=access).json()["code"] == "no_membership"


def test_FR_QA5_019_a_promotion_stops_the_open_session_until_two_step_is_on(
    office: Any, bff: Any
) -> None:
    person, tokens = P.settled(office, bff)
    assert bff.call("GET", "/me", token=tokens["access_token"]).status_code == 200
    res = office.call(
        "PUT", f"{USERS}/{person['id']}/roles", {"roles": ["office_admin"]}, who=office.owner
    )
    assert res.status_code == 200, res.text
    # The password alone opens no privileged role, also not in a session from before.
    refused = bff.call("GET", "/me", token=tokens["access_token"])
    assert (refused.status_code, refused.json()["code"]) == (403, "mfa_required")
    # And it is a way on, not a dead end: "Your account" works, and then the school opens.
    bff.enrol(tokens["access_token"])
    fresh = bff.post("/auth/refresh", {"refresh_token": tokens["refresh_token"]}).json()
    assert fresh["mfa"] is True
    assert bff.call("GET", "/me", token=fresh["access_token"]).json()["roles"] == ["office_admin"]


def test_FR_QA5_019_a_link_to_a_mistyped_address_dies_with_the_correction(
    office: Any, bff: Any, admin_engine: Engine, mail_on: None
) -> None:
    added = office.add("Synthetic Typo", email="wrong@example.test", delivery="email_link")
    account = P.account_of(admin_engine, added["id"])

    def open_links() -> list[str]:
        found = A.rows(
            admin_engine,
            "SELECT id FROM auth.links WHERE account_id = :a AND used_at IS NULL",
            a=account,
        )
        with auth_session() as session:
            links = [repo.get_link(session, row["id"]) for row in found]
            return [accounts.link_url(link).split("#token=")[1] for link in links if link]

    (wrong,) = open_links()
    _patch(office, added["id"], {"email": "right@example.test"})
    stranger = bff.post("/auth/links/redeem", {"token": wrong, "new_password": A.GOOD_PASSWORD})
    assert (stranger.status_code, stranger.json()["code"]) == (404, "link_invalid")
    # The office sends another one, which goes to the corrected address.
    again = office.call("POST", f"{USERS}/{added['id']}/password-reset", {"delivery": "email_link"})
    assert again.status_code == 200, again.text
    (right,) = open_links()
    done = bff.post("/auth/links/redeem", {"token": right, "new_password": A.GOOD_PASSWORD})
    assert done.json()["status"] == "signed_in"
    bff.signed_in("right@example.test", A.GOOD_PASSWORD)
