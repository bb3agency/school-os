"""Fee reminder sends skip accounts whose reminders the follow-up log paused (FM-09; ADR-0073;
FR-FEE-251, FR-FEE-252, FR-FEE-253).

Bulk dues reminders and payment links, the automatic reminders and the fee wave before an exam
leave a paused account (or student) out and count it as ``reminders_paused``. Synthetic data
only: the separate sending school (``send_school``), guardians with synthetic 90xxxxxxxx
numbers, the fake provider (no network).
"""

from __future__ import annotations

import datetime as dt
import sys
import uuid
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Engine

from app.academics import service as academics
from app.academics.schemas import ExamCreate
from app.core.db import tenant_session
from app.fees import service as fees
from app.fees.followup_schemas import FeeFollowupIn
from app.fees.schemas import FeeSettingsIn
from app.messaging.sends import service as sends

pytestmark = pytest.mark.db
S = sys.modules["sos_test_messaging_sends_support"]
F = sys.modules["sos_test_fees_support"]
W = sys.modules["sos_test_api_world"]

PREVIEW = "/api/v1/fees/reminders/preview"
WAVE_PREVIEW = "/api/v1/fees/before-exams/reminders/preview"


def _pause(school: Any, account: uuid.UUID, days: int = 5) -> None:
    F.call(
        school,
        "accountant",
        fees.record_followup,
        account,
        FeeFollowupIn(
            action="spoke_to_guardian",
            outcome="hardship",
            pause_until=S.today() + dt.timedelta(days=days),
            pause_reason="hardship",
        ),
    )


def _lift(school: Any, account: uuid.UUID) -> None:
    F.call(
        school,
        "accountant",
        fees.record_followup,
        account,
        FeeFollowupIn(action="record_only", lift_pause=True),
    )


def test_FR_FEE_251_bulk_reminders_skip_a_paused_account_and_count_it(
    send_school: Any, api: Any
) -> None:
    school = send_school
    S.settings(school)
    student, _, _ = S.opted_guardian(api, school, "fees")
    account = F.account(school, student)
    principal = school.people["principal"]
    body = {"account_ids": [str(account)]}
    before = api.call(principal, "POST", PREVIEW, json=body).json()
    assert before["recipients"] == 1
    _pause(school, account)
    paused = api.call(principal, "POST", PREVIEW, json=body)
    assert paused.status_code == 200, paused.text
    out = paused.json()
    assert out["skipped_accounts"] == {"reminders_paused": 1}
    assert out["recipients"] == 0
    assert out["preview_token"] != before["preview_token"]
    link = api.call(principal, "POST", PREVIEW, json={**body, "kind": "payment_link"}).json()
    assert link["skipped_accounts"] == {"reminders_paused": 1}
    _lift(school, account)
    again = api.call(principal, "POST", PREVIEW, json=body).json()
    assert again["skipped_accounts"] == {}
    assert again["recipients"] == 1


def test_FR_FEE_251_automatic_reminders_skip_paused_accounts(
    send_school: Any, api: Any, admin_engine: Engine
) -> None:
    school = send_school
    S.settings(school)
    paused_student, paused_guardian, _ = S.opted_guardian(api, school, "fees")
    paused_account = F.account(school, paused_student)
    other_student, other_guardian, _ = S.opted_guardian(api, school, "fees")
    F.account(school, other_student)
    _pause(school, paused_account, days=10)
    setup = F.ensure_setup(school)
    days = 4  # a day of its own: other suites run today's automatic reminders
    day = S.today() + dt.timedelta(days=days)
    offset = (day - setup.first_due).days
    with tenant_session(school.tenant_id, school.people["accountant"].user_id) as db:
        c = S.ctx(school, "accountant")
        current = fees.get_settings(db, c)
        fees.put_settings(
            db,
            c,
            FeeSettingsIn(
                paper_size=current.paper_size,
                gst_note=current.gst_note,
                reminder_offsets=[offset],
                min_reminder_amount=Decimal("1.00"),
            ),
            expected_version=current.version,
        )
    out = sends.run_fee_reminders(school.tenant_id, S.at(10, 5, days=days))
    if out["ran"] == 0:  # pragma: no cover - another run took this day already
        pytest.skip("the automatic reminders already ran on this day")
    assert out["skipped_paused"] >= 1
    assert not S.message_rows(admin_engine, guardian_id=paused_guardian, purpose="fee_reminder")
    assert S.message_rows(admin_engine, guardian_id=other_guardian, purpose="fee_reminder")
    runs = W.audit_events(admin_engine, school.tenant_id, "messaging.run.completed")
    assert any(
        e["summary"].get("job") == "fee_reminders"
        and e["summary"].get("skipped", {}).get("reminders_paused", 0) >= 1
        for e in runs
    )


def test_FR_FEE_252_the_wave_before_an_exam_skips_a_paused_student(
    send_school: Any, api: Any
) -> None:
    school = send_school
    S.settings(school)
    exam = F.call(
        school,
        "principal",
        academics.create_exam,
        ExamCreate(
            name=f"Synthetic paused wave {uuid.uuid4().hex[:6]}",
            held_on=S.today() + dt.timedelta(days=20),
        ),
    )
    key = f"exam:{exam.id}"
    principal = school.people["principal"]
    before = api.call(principal, "POST", WAVE_PREVIEW, json={"exam": key}).json()
    student, _, _ = S.opted_guardian(api, school, "fees")
    account = F.account(school, student)
    _pause(school, account)
    res = api.call(principal, "POST", WAVE_PREVIEW, json={"exam": key})
    assert res.status_code == 200, res.text
    after = res.json()
    assert after["skipped_students"].get("reminders_paused", 0) == (
        before["skipped_students"].get("reminders_paused", 0) + 1
    )
    _lift(school, account)


def test_FR_FEE_251_a_reminder_queued_before_a_pause_is_not_sent(
    send_school: Any, api: Any, admin_engine: Engine
) -> None:
    """Q1: the pause counts on the send day. A reminder queued (cap, quiet hours) before the
    office records a pause is skipped as ``reminders_paused`` when the sender reaches it."""
    school = send_school
    S.settings(school)
    sends.send_due(school.tenant_id, now=S.at(12, days=1))
    student, guardian, _ = S.opted_guardian(api, school, "fees")
    account = F.account(school, student)
    principal = school.people["principal"]
    body = {"account_ids": [str(account)]}
    preview = api.call(principal, "POST", PREVIEW, json=body).json()
    assert preview["recipients"] == 1
    sent = api.call(
        principal,
        "POST",
        "/api/v1/fees/reminders",
        json={**body, "preview_token": preview["preview_token"]},
        headers={"Idempotency-Key": str(uuid.uuid4())},
    )
    assert sent.status_code == 202, sent.text
    assert sent.json()["queued"] == 1
    _pause(school, account)
    sends.send_due(school.tenant_id, now=S.at(12))
    rows = S.message_rows(admin_engine, guardian_id=guardian, purpose="fee_reminder")
    assert [(r["status"], r["skip_reason"]) for r in rows] == [("skipped", "reminders_paused")]
