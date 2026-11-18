"""FP-09 absence alert replies, structured, no inbox, and the optional late arrival message
(FR-MSG-066..075; ADR-0043 amendment of 2026-11-15, Proposed pending privacy review; lead
decision D88). Synthetic data only: a separate synthetic school (the switches stay local to it),
guardians with synthetic 90xxxxxxxx numbers, the fake provider, Meta-shaped webhook fixtures
signed with the synthetic app secret."""

from __future__ import annotations

import json
import sys
import time
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.academics import service as academics
from app.academics.schemas import AttendanceEntryIn, AttendanceWrite
from app.core.db import tenant_session
from app.messaging import catalogue as cat
from app.messaging import runtime
from app.messaging import service as messaging
from app.messaging.config import load_config, reply_code
from app.messaging.providers.fake import STATE
from app.messaging.sends import service as sends
from app.messaging.webhook import parse_entries

pytestmark = pytest.mark.db
M = sys.modules["sos_test_messaging_support"]
S = sys.modules["sos_test_messaging_sends_support"]
W = sys.modules["sos_test_api_world"]


@pytest.fixture(scope="module")
def reply_school(world: object, admin_engine: Engine) -> Iterator[Any]:
    """A school of its own with absence replies switched on and a class teacher for 9A.

    ``make_school`` turns on the public origin for the process; it is restored afterwards so the
    modules that run later (test_api.py expects it unset) are not affected."""
    saved = runtime.current_patch()
    school = S.make_school(admin_engine)
    with admin_engine.begin() as c:
        c.execute(
            text("UPDATE core.sections SET class_teacher_membership_id = :m WHERE id = :s"),
            {"m": school.people["class_teacher"].membership_id, "s": school.ids["section_9a"]},
        )
    S.settings(school, absence_replies_enabled=True)
    try:
        yield school
    finally:
        runtime.patch_for_tests(saved)


def _absent(school: Any, student: uuid.UUID, status: str = "absent") -> None:
    with tenant_session(school.tenant_id, school.people["owner"].user_id) as db:
        academics.record_attendance(
            db,
            S.ctx(school, "office_admin"),
            school.ids["section_9a"],
            AttendanceWrite(
                entries=[AttendanceEntryIn(student_id=student, on_date=S.today(), status=status)]
            ),
        )


def _alert(
    school: Any, student: uuid.UUID, guardian: uuid.UUID, mobile: str
) -> tuple[uuid.UUID, dict[str, Any]]:
    """Queue and send today's absence alert; returns (message id, what the fake provider got)."""
    with tenant_session(school.tenant_id) as db:
        queued = messaging.queue_message(
            db,
            purpose="absence_alert",
            guardian_id=guardian,
            student_id=student,
            source_type="student",
            source_id=student,
            dedupe_key=S.today().isoformat(),
            variables={
                "school_name": "Synthetic Model School",
                "child_first_name": "Synthetica",
                "date": S.today().strftime("%d/%m/%Y"),
            },
        )
    assert queued is not None
    assert messaging.deliver(school.tenant_id, queued.message_id) == "sent"
    sent = next(s for s in reversed(STATE.sent) if s["to"] == "91" + mobile)
    return queued.message_id, sent


def _tap(waba: str, wa_id: str, payload: str, context: str | None) -> dict[str, Any]:
    message: dict[str, Any] = {
        "from": wa_id,
        "id": "wamid.IN" + M.digits(16),
        "timestamp": str(int(time.time())),
        "type": "button",
        "button": {"payload": payload, "text": "Please call me"},
    }
    if context is not None:
        message["context"] = {"from": "919000000000", "id": context}
    envelope: dict[str, Any] = M.envelope(
        waba, "messages", {"messaging_product": "whatsapp", "messages": [message]}
    )
    return envelope


def _waba(school: Any) -> str:
    account = M.live_account(school)
    assert account is not None
    waba: str = account.waba_id
    return waba


def _replies(admin: Engine, message_id: uuid.UUID) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = M.rows(
        admin, "SELECT * FROM msg.absence_replies WHERE message_id = :m", m=message_id
    )
    return rows


# --- catalogue and parsing (no database) ----------------------------------------------------------


def test_FR_MSG_066_v3_has_two_quick_replies_and_says_the_school_will_check() -> None:
    v3 = cat.template("absence_alert")
    assert v3.version == load_config().absence_replies.template_version
    assert v3.quick_replies == ("on_leave", "call_me")
    assert "the school will check" in v3.en.body
    assert "not permission for leave" in v3.en.body
    labels = v3.en.quick_reply_labels or {}
    assert labels == {"on_leave": "On leave, school knows", "call_me": "Please call me"}
    assert all(len(v) <= 25 for v in (v3.te.quick_reply_labels or {}).values())
    v2 = cat.template("absence_alert", 2)  # FR-MSG-067: still sent
    assert v2.quick_replies == ()
    assert v2.variables == v3.variables


def test_FR_MSG_068_only_the_static_payload_becomes_a_reply_and_no_text_is_kept() -> None:
    assert reply_code("SOS_REPLY_CALL_ME") == "call_me"
    assert reply_code("SOS_REPLY_ON_LEAVE") == "on_leave"
    assert reply_code("Please call me") is None
    assert reply_code(None) is None
    body = _tap("1" + M.digits(14), "919012345678", "SOS_REPLY_CALL_ME", "wamid.OUT1")
    [event] = next(iter(parse_entries(json.dumps(body).encode()).values()))
    assert event.payload == {
        "wa_id": "919012345678",
        "kind": "reply",
        "code": "call_me",
        "context": "wamid.OUT1",
    }
    typed = M.inbound(
        "1" + M.digits(14), "919012345678", text_body="SOS_REPLY_CALL_ME he has fever"
    )
    [other] = next(iter(parse_entries(json.dumps(typed).encode()).values()))
    assert other.payload["kind"] == "other"
    assert "fever" not in repr(other.payload)


# --- sending ------------------------------------------------------------------------------------


def test_FR_MSG_067_without_the_switch_absence_alerts_stay_v2(
    reply_school: Any, api: Any, fake_state: Any
) -> None:
    school = reply_school
    student, guardian, mobile = S.opted_guardian(api, school, "attendance")
    S.settings(school, absence_replies_enabled=False)
    try:
        _, sent = _alert(school, student, guardian, mobile)
    finally:
        S.settings(school, absence_replies_enabled=True)
    assert sent["name"].startswith("sos_absence_alert_v2_")
    assert sent["quick_replies"] == []
    out = api.call(school.people["principal"], "GET", "/api/v1/messaging/settings")
    assert out.status_code == 200
    assert out.json()["absence_replies_enabled"] is True
    assert out.json()["absence_replies_template_ready"] is True


def test_FR_MSG_066_with_the_switch_v3_goes_out_with_static_payloads(
    reply_school: Any, api: Any, fake_state: Any
) -> None:
    school = reply_school
    student, guardian, mobile = S.opted_guardian(api, school, "attendance")
    _, sent = _alert(school, student, guardian, mobile)
    assert sent["name"].startswith("sos_absence_alert_v3_")
    assert sent["quick_replies"] == ["SOS_REPLY_ON_LEAVE", "SOS_REPLY_CALL_ME"]


# --- inbound taps -------------------------------------------------------------------------------


def test_FR_MSG_068_070_call_me_is_stored_creates_one_task_and_is_thanked(
    reply_school: Any, api: Any, admin_engine: Engine, fake_state: Any
) -> None:
    school = reply_school
    student, guardian, mobile = S.opted_guardian(api, school, "attendance")
    _absent(school, student)
    message_id, sent = _alert(school, student, guardian, mobile)
    waba = _waba(school)

    M.deliver_webhook(api, school, _tap(waba, "91" + mobile, "SOS_REPLY_CALL_ME", sent["id"]))

    [reply] = _replies(admin_engine, message_id)
    assert reply["reply_code"] == "call_me"
    assert reply["student_id"] == student
    assert reply["guardian_id"] == guardian
    assert reply["section_id"] == school.ids["section_9a"]
    assert reply["absent_on"] == S.today()
    [task] = M.rows(admin_engine, "SELECT * FROM ops.tasks WHERE id = :t", t=reply["task_id"])
    assert task["source"] == "parent_reply"
    assert task["owner_membership_id"] == school.people["class_teacher"].membership_id
    assert task["created_by"] is None
    assert "Synthetica" not in task["title"]  # Ask's due tasks show titles (D74)
    thanks = [s for s in STATE.sent if s["to"] == "91" + mobile and s["kind"] == "text"]
    assert len(thanks) == 1
    assert "the school will check" in thanks[0]["body"]
    events = W.audit_events(admin_engine, school.tenant_id, "messaging.absence_reply.recorded")
    assert any(e["resource_id"] == message_id for e in events)

    # A repeat changes nothing; another code replaces it and keeps the one task.
    M.deliver_webhook(api, school, _tap(waba, "91" + mobile, "SOS_REPLY_CALL_ME", sent["id"]))
    M.deliver_webhook(api, school, _tap(waba, "91" + mobile, "SOS_REPLY_ON_LEAVE", sent["id"]))
    [again] = _replies(admin_engine, message_id)
    assert again["reply_code"] == "on_leave"
    assert again["task_id"] == reply["task_id"]
    tasks = M.rows(
        admin_engine,
        "SELECT count(*) AS n FROM ops.tasks WHERE tenant_id = :t AND source = 'parent_reply' "
        "AND details LIKE :d",
        t=school.tenant_id,
        d="Synthetica%",
    )
    assert tasks[0]["n"] >= 1

    # The class teacher sees it next to the day's absence (FR-MSG-071) and on the flag (072).
    day = api.call(
        school.people["class_teacher"],
        "GET",
        f"/api/v1/sections/{school.ids['section_9a']}/absence-replies",
        params={"on_date": S.today().isoformat()},
    )
    assert day.status_code == 200, day.text
    mine = [i for i in day.json()["items"] if i["student_id"] == str(student)]
    assert mine
    assert mine[0]["reply_code"] == "on_leave"
    span = api.call(
        school.people["class_teacher"],
        "GET",
        f"/api/v1/students/{student}/absence-replies",
        params={"date_from": S.today().isoformat(), "date_to": S.today().isoformat()},
    )
    assert span.status_code == 200, span.text
    assert [i["reply_code"] for i in span.json()["items"]] == ["on_leave"]
    # No PII in the inbound log: kinds and outcomes only.
    dump = M.rows(
        admin_engine,
        "SELECT string_agg(t::text, ' ') AS d FROM msg.inbound_events t WHERE tenant_id = :t",
        t=school.tenant_id,
    )[0]["d"]
    assert mobile not in (dump or "")


def test_FR_MSG_069_taps_from_another_number_or_with_the_switch_off_are_not_stored(
    reply_school: Any, api: Any, admin_engine: Engine, fake_state: Any
) -> None:
    school = reply_school
    student, guardian, mobile = S.opted_guardian(api, school, "attendance")
    _, _, stranger = S.opted_guardian(api, school, "attendance")
    message_id, sent = _alert(school, student, guardian, mobile)
    waba = _waba(school)

    M.deliver_webhook(api, school, _tap(waba, "91" + stranger, "SOS_REPLY_ON_LEAVE", sent["id"]))
    assert _replies(admin_engine, message_id) == []
    S.settings(school, absence_replies_enabled=False)
    try:
        M.deliver_webhook(api, school, _tap(waba, "91" + mobile, "SOS_REPLY_ON_LEAVE", sent["id"]))
    finally:
        S.settings(school, absence_replies_enabled=True)
    assert _replies(admin_engine, message_id) == []
    # Not stored: answered like any other message (the automatic reply, FR-MSG-018).
    auto = [s for s in STATE.sent if s["to"] == "91" + mobile and s["kind"] == "text"]
    assert len(auto) == 1
    assert "nobody reads replies" in auto[0]["body"]
    M.deliver_webhook(api, school, _tap(waba, "91" + mobile, "SOS_REPLY_ON_LEAVE", None))
    assert _replies(admin_engine, message_id) == []


# --- reads: scope ---------------------------------------------------------------------------------


def test_FR_MSG_071_072_reads_need_attendance_read_in_scope(
    reply_school: Any, world: Any, api: Any
) -> None:
    school = reply_school
    student, _, _ = S.opted_guardian(api, school, "attendance")
    today = S.today().isoformat()
    other_school = api.call(
        world.person("class_teacher"),
        "GET",
        f"/api/v1/students/{student}/absence-replies",
        params={"date_from": today, "date_to": today},
    )
    assert other_school.status_code == 404
    out_of_scope = api.call(
        school.people["class_teacher"],
        "GET",
        f"/api/v1/sections/{school.ids['section_9c']}/absence-replies",
        params={"on_date": today},
    )
    assert out_of_scope.status_code == 404
    too_long = api.call(
        school.people["principal"],
        "GET",
        f"/api/v1/students/{student}/absence-replies",
        params={"date_from": "2026-01-01", "date_to": today},
    )
    assert too_long.status_code == 422
    assert too_long.json()["errors"][0]["code"] == "range_too_long"


# --- late arrival (FR-MSG-074) -------------------------------------------------------------------


def test_FR_MSG_074_late_arrival_message_only_with_its_own_switch(
    reply_school: Any, api: Any, admin_engine: Engine, fake_state: Any
) -> None:
    school = reply_school
    student, guardian, _ = S.opted_guardian(api, school, "attendance")
    _absent(school, student, status="late")
    assert sends.run_late_alerts(school.tenant_id, S.at(11, 30)) == {"ran": 0}  # off by default
    S.settings(school, late_alerts_enabled=True)
    try:
        assert sends.run_late_alerts(school.tenant_id, S.at(10, 30)) == {"ran": 0}  # not yet
        out = sends.run_late_alerts(school.tenant_id, S.at(11, 30))
    finally:
        S.settings(school, late_alerts_enabled=False)
    assert out["ran"] == 1
    rows = S.message_rows(admin_engine, guardian_id=guardian, purpose="late_arrival")
    assert len(rows) == 1
    assert rows[0]["dedupe_key"] == S.today().isoformat()
    assert S.message_rows(admin_engine, guardian_id=guardian, purpose="absence_alert") == []


def test_FR_TEN_014_FR_MSG_070_no_call_task_for_a_class_teacher_who_left(
    reply_school: Any, api: Any, admin_engine: Engine, fake_state: Any
) -> None:
    """Q1-6 (D96): the section still names a class teacher whose membership ended; the reply is
    kept, but no task is given to the person who left (as for a section without one)."""
    school = reply_school
    teacher = school.people["class_teacher"].membership_id
    student, guardian, mobile = S.opted_guardian(api, school, "attendance")
    _absent(school, student)
    message_id, sent = _alert(school, student, guardian, mobile)
    with admin_engine.begin() as c:
        c.execute(
            text("UPDATE core.memberships SET status = 'suspended' WHERE id = :m"), {"m": teacher}
        )
    try:
        M.deliver_webhook(
            api, school, _tap(_waba(school), "91" + mobile, "SOS_REPLY_CALL_ME", sent["id"])
        )
    finally:
        with admin_engine.begin() as c:
            c.execute(
                text("UPDATE core.memberships SET status = 'active' WHERE id = :m"), {"m": teacher}
            )
    [reply] = _replies(admin_engine, message_id)
    assert reply["reply_code"] == "call_me"
    assert reply["task_id"] is None
