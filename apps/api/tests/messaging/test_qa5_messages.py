"""What is said to parents, checked end to end in the deep audit of wave Q5 (FR-QA5-090..104;
lead decision D115). Synthetic data only: the separate sending school (``send_school``),
synthetic 90xxxxxxxx numbers, the fake provider (no network)."""

from __future__ import annotations

import datetime as dt
import sys
import uuid
from typing import Any

import pytest
from sqlalchemy import Engine

from app.messaging.providers.fake import STATE
from app.messaging.sends import service as sends

pytestmark = pytest.mark.db
S = sys.modules["sos_test_messaging_sends_support"]
M = sys.modules["sos_test_messaging_support"]
NOON = 12


def _idem() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid.uuid4())}


def _two_on_one_number(api: Any, school: Any) -> tuple[uuid.UUID, uuid.UUID, str]:
    """Two families of 9A whose parents gave one mobile number (two guardian records), both
    opted in for notices."""
    _, first, mobile = S.opted_guardian(api, school, "notices")
    _, second, same = M.guardian(school, phone=mobile)
    assert same == mobile
    res = M.opt_in(api, school.people["office_staff"], second, "notices")
    assert res.status_code == 201, res.text
    return first, second, mobile


@pytest.mark.usefixtures("fake_state")
def test_FR_QA5_091_one_notice_and_one_closure_per_mobile_number(
    send_school: Any, api: Any, admin_engine: Engine
) -> None:
    """The same notice reached one phone twice and the school paid Meta twice."""
    school = send_school
    first, second, mobile = _two_on_one_number(api, school)
    principal = school.people["principal"]
    notice_id = S.notice(school)
    base = f"/api/v1/notices/{notice_id}/broadcasts"
    body = {"section_ids": [str(school.ids["section_9a"])]}
    preview = api.call(principal, "POST", f"{base}/preview", json=body)
    assert preview.status_code == 200, preview.text
    assert preview.json()["skipped"].get("same_number", 0) >= 1
    res = api.call(
        principal,
        "POST",
        base,
        json={**body, "preview_token": preview.json()["preview_token"]},
        headers=_idem(),
    )
    assert res.status_code == 202, res.text
    rows = [
        r
        for g in (first, second)
        for r in S.message_rows(admin_engine, guardian_id=g, purpose="school_notice")
    ]
    assert len(rows) == 1
    sends.send_due(school.tenant_id, now=S.at(NOON, days=1))
    assert len([m for m in STATE.sent if m["to"] == "91" + mobile]) == 1

    # Previewed again for the same section: the number already has it, nobody is new.
    again = api.call(principal, "POST", f"{base}/preview", json=body).json()
    assert again["skipped"].get("same_number") == 1
    assert again["already_sent"] >= 1
    assert again["recipients"] == 0

    # The closure message (whole school) counts the number once too; nothing is sent here.
    closure = api.call(
        principal,
        "POST",
        "/api/v1/messaging/closures/preview",
        json={
            "whole_school": True,
            "closed_from": (S.today() + dt.timedelta(days=1)).isoformat(),
            "reason": "weather",
        },
    )
    assert closure.status_code == 200, closure.text
    assert closure.json()["skipped"].get("same_number", 0) >= 1
