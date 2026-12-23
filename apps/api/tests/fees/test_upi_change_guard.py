"""Changing where QR fee payments go (FR-FEE-015; FR-DDA-551..553; SEC-005): the same people as
before (``fee.manage``), but a change of the UPI ID or the payee name needs a fresh two-step
confirmation, the audit event tells a change from a change back without storing the UPI ID, and
the owner and the principal are told in the app. Synthetic data only."""

from __future__ import annotations

import secrets
from typing import Any

import pytest
from sqlalchemy import Engine, text

pytestmark = pytest.mark.db

F: Any = __import__("sys").modules["sos_test_fees_support"]
W = F.W

PATH = "/api/v1/fees/upi-settings"
NOTICE = "fee.upi_details_changed"
ACTION = "fee.upi.settings_updated"


def _put(
    api: Any,
    person: Any,
    vpa: str,
    *,
    payee: str = "Synthetic Public School",
    days: int = 7,
    **kw: Any,
) -> Any:
    got = api.call(person, "GET", PATH)
    headers = {"If-Match": got.headers["ETag"]} if got.json()["version"] else {}
    body = {"payee_name": payee, "vpa": vpa, "confirm_within_days": days}
    return api.call(person, "PUT", PATH, json=body, headers=headers, **kw)


def _vpa() -> str:
    """A UPI ID that looks like a phone number, the personal case."""
    return f"9{secrets.randbelow(10**9):09d}@ybl"


def _notified(admin: Engine, school: Any) -> list[str]:
    with admin.connect() as c:
        return [
            str(member)
            for (member,) in c.execute(
                text(
                    "SELECT recipient_membership_id FROM ops.notifications "
                    "WHERE tenant_id = :t AND template_key = :k"
                ),
                {"t": school.tenant_id, "k": NOTICE},
            )
        ]


def test_FR_DDA_551_a_new_upi_id_or_payee_name_needs_a_fresh_two_step_confirmation(
    school: Any, api: Any
) -> None:
    accountant = school.people["accountant"]
    first = _vpa()
    assert _put(api, accountant, first).status_code == 200

    for res in (
        _put(api, accountant, _vpa(), auth_age_s=301),
        _put(api, accountant, first, payee="Somebody Else", auth_age_s=301),
        _put(api, accountant, _vpa(), mfa=False),
    ):
        assert res.status_code == 428, res.text
        assert res.json()["code"] == "step_up_required"
    assert api.call(accountant, "GET", PATH).json()["vpa"] == first

    # The number of days to wait for the bank moves no money: no new confirmation.
    days_only = _put(api, accountant, first, days=9, auth_age_s=301)
    assert days_only.status_code == 200, days_only.text
    confirmed = _put(api, accountant, _vpa())
    assert confirmed.status_code == 200, confirmed.text
    # Who may do it is unchanged (FR-FEE-015): others are refused, not asked to confirm.
    assert _put(api, school.people["office_staff"], _vpa()).status_code == 403


def test_FR_DDA_552_the_audit_tells_a_change_from_a_change_back(
    school: Any, api: Any, admin_engine: Engine
) -> None:
    accountant = school.people["accountant"]
    own, other = _vpa(), _vpa()
    for vpa in (own, other, own.upper().replace("@YBL", "@ybl")):
        assert _put(api, accountant, vpa).status_code == 200
    events = W.audit_events(admin_engine, school.tenant_id, ACTION)[-3:]
    first, changed, back = (e["summary"] for e in events)
    assert changed["previous_upi_ref"] == first["upi_ref"]
    assert changed["upi_ref"] != first["upi_ref"]
    assert back["previous_upi_ref"] == changed["upi_ref"]
    assert back["upi_ref"] == first["upi_ref"]
    for vpa in (own, other):
        assert vpa.split("@")[0] not in str([e["summary"] for e in events])


def test_FR_DDA_553_the_owner_and_principal_are_told_of_a_new_upi_id(
    school: Any, api: Any, admin_engine: Engine
) -> None:
    accountant = school.people["accountant"]
    vpa = _vpa()
    assert _put(api, accountant, vpa).status_code == 200
    before = len(_notified(admin_engine, school))

    assert _put(api, accountant, vpa, days=11).status_code == 200
    assert len(_notified(admin_engine, school)) == before

    assert _put(api, accountant, _vpa()).status_code == 200
    told = _notified(admin_engine, school)[before:]
    assert sorted(told) == sorted(
        str(school.people[r].membership_id) for r in ("owner", "principal")
    )
    mine = api.call(school.people["principal"], "GET", "/api/v1/notifications").json()["data"]
    notice = next(n for n in mine if n["template_key"] == NOTICE)
    assert notice["resource_type"] == "upi_settings"
    assert "UPI" in notice["title"]
    assert vpa.split("@")[0] not in str(notice)


def test_FR_DDA_554_the_answer_to_a_change_shows_what_was_saved(school: Any, api: Any) -> None:
    """The settings were read before they were written in the same transaction, so the answer and
    its ETag came from the row as it was before."""
    accountant = school.people["accountant"]
    assert _put(api, accountant, _vpa()).status_code == 200
    version = api.call(accountant, "GET", PATH).json()["version"]
    new = _vpa()
    res = _put(api, accountant, new, payee="Synthetic New Payee")
    assert res.status_code == 200, res.text
    body = res.json()
    assert (body["vpa"], body["payee_name"]) == (new, "Synthetic New Payee")
    assert body["version"] == version + 1
    assert res.headers["ETag"] == api.call(accountant, "GET", PATH).headers["ETag"]
