"""The fee reminder wave before an exam (FR-FEE-152..157; lead decision D89, PO to confirm).

Synthetic data only: the separate sending school (``send_school``), guardians with synthetic
90xxxxxxxx numbers, the fake provider (no network). Other suites add students with dues to the
same school, so the tests look at this test's own guardians and families.
"""

from __future__ import annotations

import datetime as dt
import sys
import uuid
from typing import Any

import pytest
from sqlalchemy import Engine

from app.academics import service as academics
from app.academics.schemas import ExamCreate
from app.messaging.providers.fake import STATE
from app.messaging.sends import service as sends

pytestmark = pytest.mark.db
S = sys.modules["sos_test_messaging_sends_support"]
F = sys.modules["sos_test_fees_support"]
M = sys.modules["sos_test_messaging_support"]
SW = sys.modules["sos_test_student_world"]
W = sys.modules["sos_test_api_world"]

PREVIEW = "/api/v1/fees/before-exams/reminders/preview"
SEND = "/api/v1/fees/before-exams/reminders"


def _idem() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid.uuid4())}


def _exam(school: Any) -> str:
    out = F.call(
        school,
        "principal",
        academics.create_exam,
        ExamCreate(
            name=f"Synthetic wave exam {uuid.uuid4().hex[:6]}",
            held_on=S.today() + dt.timedelta(days=20),
        ),
    )
    return f"exam:{out.id}"


def _family(api: Any, school: Any, size: int) -> tuple[list[uuid.UUID], uuid.UUID, str]:
    """``size`` students of 9A sharing one guardian opted in for fees, each with Term 1 overdue
    (3,500 collectable). Returns (students, guardian, mobile)."""
    first, guardian, mobile = S.opted_guardian(api, school, "fees")
    kids = [first]
    for _ in range(size - 1):
        kid = F.student(school)
        SW.add_guardian(school, kid, guardian_id=guardian)
        kids.append(kid)
    for kid in kids:
        F.account(school, kid)
    return kids, guardian, mobile


def test_FR_FEE_152_preview_send_and_the_message(
    send_school: Any, api: Any, admin_engine: Engine, fake_state: Any
) -> None:
    school = send_school
    S.settings(school, fee_reminders_enabled=False)  # automatic reminders off: the wave still goes
    sends.send_due(school.tenant_id, now=S.at(12, days=1))
    key = _exam(school)
    kids, guardian, mobile = _family(api, school, 2)
    principal = school.people["principal"]

    res = api.call(principal, "POST", PREVIEW, json={"exam": key})
    assert res.status_code == 200, res.text
    assert res.headers["Cache-Control"] == "no-store"
    preview = res.json()
    assert preview["exam_key"] == key
    assert preview["blocked_reason"] is None
    assert preview["recipients"] >= 2
    assert preview["families"] <= preview["families_with_dues"]
    assert preview["earlier"]["messages"] == 0
    assert "Synthetic Parent" not in res.text
    assert mobile not in res.text

    sent = api.call(
        principal,
        "POST",
        SEND,
        json={"exam": key, "preview_token": preview["preview_token"]},
        headers=_idem(),
    )
    assert sent.status_code == 202, sent.text
    assert sent.json()["queued"] == preview["recipients"]
    rows = S.message_rows(admin_engine, guardian_id=guardian, purpose="exam_fee_reminder")
    assert {r["student_id"] for r in rows} == set(kids)  # one per child (the page is per child)
    assert {r["dedupe_key"] for r in rows} == {f"be:{key}"}
    assert all(r["created_by"] == principal.user_id for r in rows)
    sends.send_due(school.tenant_id, now=S.at(12))
    out = [m for m in STATE.sent if m["to"] == "91" + mobile]
    assert len(out) == 2
    assert all(m["name"].startswith("sos_exam_fee_reminder_v1_") for m in out)
    assert {m["values"][1] for m in out} == {"3,500.00"}  # this year's overdue only
    row = S.message_rows(admin_engine, guardian_id=guardian, purpose="exam_fee_reminder")[0]
    h = S.handle(admin_engine, row["public_handle_id"])
    assert (h["kind"], h["target_type"]) == ("parent_dues", "fee_account")

    events = W.audit_events(admin_engine, school.tenant_id, "messaging.exam_fee_reminders.sent")
    assert events[-1]["summary"]["queued"] == preview["recipients"]
    assert events[-1]["summary"]["exam_kind"] == "exam"
    assert mobile not in str(events[-1]["summary"])
    S.settings(school)


def test_FR_FEE_154_one_wave_per_exam_per_family(
    send_school: Any, api: Any, admin_engine: Engine
) -> None:
    school = send_school
    key = _exam(school)
    kids, guardian, _ = _family(api, school, 1)
    principal = school.people["principal"]
    first = api.call(principal, "POST", PREVIEW, json={"exam": key}).json()
    body = {"exam": key, "preview_token": first["preview_token"]}
    headers = _idem()
    sent = api.call(principal, "POST", SEND, json=body, headers=headers)
    assert sent.status_code == 202, sent.text
    # The same request again (same Idempotency-Key) answers the first result, nothing new.
    again = api.call(principal, "POST", SEND, json=body, headers=headers)
    assert again.status_code == 202
    assert again.json() == sent.json()
    assert len(S.message_rows(admin_engine, guardian_id=guardian, purpose="exam_fee_reminder")) == 1

    # A sibling with dues joins the family after the wave: the family is not reminded again.
    sibling = F.student(school)
    SW.add_guardian(school, sibling, guardian_id=guardian)
    F.account(school, sibling)
    later = api.call(principal, "POST", PREVIEW, json={"exam": key}).json()
    assert later["skipped_students"].get("family_already_reminded", 0) >= 2
    assert later["earlier"]["families"] >= 1
    assert later["earlier"]["last_queued_at"] is not None
    assert later["recipients"] == 0  # everyone with dues was reached by the first wave
    # Another exam is another wave.
    other = api.call(principal, "POST", PREVIEW, json={"exam": _exam(school)}).json()
    assert other["skipped_students"].get("family_already_reminded", 0) == 0
    assert other["recipients"] >= 2
    del kids


def test_FR_FEE_155_stale_preview_and_who_may_send(
    send_school: Any, api: Any, admin_engine: Engine
) -> None:
    school = send_school
    key = _exam(school)
    _family(api, school, 1)
    principal = school.people["principal"]
    preview = api.call(principal, "POST", PREVIEW, json={"exam": key}).json()
    _family(api, school, 1)  # who gets one changed after the preview
    stale = api.call(
        principal,
        "POST",
        SEND,
        json={"exam": key, "preview_token": preview["preview_token"]},
        headers=_idem(),
    )
    assert stale.status_code == 409
    assert stale.json()["code"] == "preview_stale"
    # message.send without finance.read; finance.read without message.send; a class teacher.
    for role in ("office_admin", "accountant", "class_teacher"):
        res = api.call(school.people[role], "POST", PREVIEW, json={"exam": key})
        assert res.status_code == 403, role
    unknown = api.call(principal, "POST", PREVIEW, json={"exam": f"exam:{uuid.uuid4()}"})
    assert unknown.status_code == 404
    wrong = api.call(
        principal,
        "POST",
        PREVIEW,
        json={"exam": key, "section_ids": [str(uuid.uuid4())]},
    )
    assert wrong.status_code == 422


def test_FR_FEE_152_left_students_and_section_choice(
    send_school: Any, api: Any, admin_engine: Engine
) -> None:
    school = send_school
    key = _exam(school)
    kids, _, _ = _family(api, school, 1)
    principal = school.people["principal"]
    only_10a = api.call(
        principal,
        "POST",
        PREVIEW,
        json={"exam": key, "section_ids": [str(school.ids["section_10a"])]},
    ).json()
    assert only_10a["students_with_dues"] == 0  # 9A's students are not in 10A
    before = api.call(principal, "POST", PREVIEW, json={"exam": key}).json()
    with admin_engine.begin() as c:
        c.exec_driver_sql("UPDATE sis.students SET status = 'left' WHERE id = %s", (kids[0],))
    after = api.call(principal, "POST", PREVIEW, json={"exam": key}).json()
    left = after["skipped_students"].get("left_school", 0)
    assert left - before["skipped_students"].get("left_school", 0) == 1
    assert after["recipients"] == before["recipients"] - 1
