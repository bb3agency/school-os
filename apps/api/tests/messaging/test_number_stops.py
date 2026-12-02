"""A STOP blocks the number it came from, whoever it belongs to (FR-MSG-010, FR-MSG-120; wave A2,
lead decision D107, PO to confirm), and the parent's STOP stays visible under a later staff
opt-out. Synthetic data only: synthetic numbers, the fake provider (no network).
"""

from __future__ import annotations

import datetime as dt
import re
import sys
import uuid
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.core.crypto import KeyServiceUnavailable
from app.core.db import tenant_session
from app.messaging import config, number_stops, service
from app.messaging import repository as repo
from app.messaging.providers.fake import STATE
from app.students import rotation

pytestmark = pytest.mark.db
W = sys.modules["sos_test_api_world"]
S = sys.modules["sos_test_messaging_sends_support"]
M = sys.modules["sos_test_messaging_support"]
D = sys.modules["sos_test_documents_support"]


def _waba(admin: Engine, school: Any) -> str:
    value: str = M.rows(
        admin,
        "SELECT waba_id FROM msg.accounts WHERE tenant_id = :t AND status <> 'disconnected'",
        t=school.tenant_id,
    )[0]["waba_id"]
    return value


def _confirmation(school: Any, mobile: str) -> tuple[str, str | None]:
    """Queue and send an admission appointment confirmation to ``mobile`` (no guardian record)."""
    with tenant_session(school.tenant_id) as db:
        queued = service.queue_message(
            db,
            purpose="admission_appointment",
            guardian_id=None,
            student_id=None,
            source_type="admission_enquiry",
            source_id=uuid.uuid4(),
            dedupe_key="appointment:20261210T1000",
            variables={
                "school_name": "Synthetic School",
                "appointment": "school visit",
                "child_first_name": "Synthetica",
                "date": "10 Dec 2026",
                "time": "10:00 AM",
            },
        )
        assert queued is not None
    status = service.deliver(school.tenant_id, queued.message_id, to=mobile)
    with tenant_session(school.tenant_id) as db:
        row = repo.get_message(db, queued.message_id)
        assert row is not None
        return status, row.skip_reason


def _states(api: Any, who: Any, guardian: uuid.UUID) -> dict[str, Any]:
    body = api.call(who, "GET", f"/api/v1/guardians/{guardian}/optins").json()
    return {c["category"]: c for c in body["categories"]}


def _signed_form(admin: Engine, api: Any, school: Any, guardian: uuid.UUID, category: str) -> Any:
    staff = school.people["office_staff"]
    doc = D.make_document(
        admin,
        school.tenant_id,
        staff.user_id,
        purpose="evidence",
        doc_type="form",
        sensitivity="C3",
    )
    return M.opt_in(
        api, staff, guardian, category, method="signed_form", evidence_document_id=str(doc)
    )


def test_FR_MSG_120_a_stop_from_an_unknown_number_blocks_it_until_it_joins_again(
    send_school: Any, api: Any, admin_engine: Engine, fake_state: Any
) -> None:
    school = send_school
    waba = _waba(admin_engine, school)
    mobile = M.synthetic_mobile()
    assert _confirmation(school, mobile) == ("sent", None)

    M.deliver_webhook(api, school, M.inbound(waba, "91" + mobile, text_body="STOP"))
    STATE.sent.clear()
    assert _confirmation(school, mobile) == ("skipped", "opted_out")
    assert STATE.sent == []
    # Another number is not affected.
    assert _confirmation(school, M.synthetic_mobile()) == ("sent", None)

    # A sentence that starts like the keyword is not a request; the word alone is.
    M.deliver_webhook(api, school, M.inbound(waba, "91" + mobile, text_body="Joining tomorrow"))
    assert _confirmation(school, mobile) == ("skipped", "opted_out")
    M.deliver_webhook(api, school, M.inbound(waba, "91" + mobile, text_body="Join"))
    assert _confirmation(school, mobile) == ("sent", None)
    # And a new STOP blocks again.
    M.deliver_webhook(api, school, M.inbound(waba, "91" + mobile, text_body="stop"))
    assert _confirmation(school, mobile) == ("skipped", "opted_out")


def test_FR_MSG_120_the_stop_holds_when_the_number_later_belongs_to_a_guardian(
    send_school: Any, api: Any, admin_engine: Engine, fake_state: Any
) -> None:
    """The family of an enquiry sent STOP; their child is admitted afterwards. An in-person note
    does not opt them in (FR-MSG-008), a signed form does."""
    school = send_school
    staff = school.people["office_staff"]
    waba = _waba(admin_engine, school)
    mobile = M.synthetic_mobile()
    M.deliver_webhook(api, school, M.inbound(waba, "91" + mobile, text_body="STOP"))
    _, guardian, _ = M.guardian(school, phone=mobile)
    state = _states(api, staff, guardian)["notices"]
    assert (state["status"], state["stopped_by_parent"]) == ("not_asked", True)

    refused = M.opt_in(api, staff, guardian, "notices")
    assert refused.status_code == 409, refused.text
    assert refused.json()["code"] == "opted_out_by_parent"

    signed = _signed_form(admin_engine, api, school, guardian, "notices")
    assert signed.status_code == 201, signed.text
    state = _states(api, staff, guardian)["notices"]
    assert (state["status"], state["stopped_by_parent"]) == ("opted_in", False)
    assert S.message_rows(admin_engine, guardian_id=guardian) == []


def test_FR_MSG_120_the_stop_is_kept_past_the_retention_of_inbound_messages(
    send_school: Any, api: Any, admin_engine: Engine, fake_state: Any
) -> None:
    school = send_school
    waba = _waba(admin_engine, school)
    stopped, rejoined, other = (M.synthetic_mobile() for _ in range(3))
    for mobile, words in (
        (stopped, ("STOP", "STOP")),
        (rejoined, ("STOP", "JOIN")),
        (other, ("Hello",)),
    ):
        for word in words:
            M.deliver_webhook(api, school, M.inbound(waba, "91" + mobile, text_body=word))
    with admin_engine.begin() as c:
        c.execute(
            text(
                "UPDATE msg.inbound_events SET received_at = received_at - interval '200 days' "
                "WHERE tenant_id = :t"
            ),
            {"t": school.tenant_id},
        )
    service.purge_expired(school.tenant_id)
    kinds = M.rows(
        admin_engine,
        "SELECT kind, count(*) AS n FROM msg.inbound_events WHERE tenant_id = :t "
        "AND received_at < now() - interval '100 days' GROUP BY kind",
        t=school.tenant_id,
    )
    assert {k["kind"] for k in kinds} == {"stop"}
    assert _confirmation(school, stopped) == ("skipped", "opted_out")
    assert _confirmation(school, rejoined) == ("sent", None)
    with tenant_session(school.tenant_id) as db:
        assert number_stops.stopped_at(db, stopped) is not None
        assert number_stops.stopped_at(db, rejoined) is None


def test_FR_MSG_010_the_parents_stop_shows_under_a_later_staff_opt_out(
    send_school: Any, api: Any, admin_engine: Engine, fake_state: Any
) -> None:
    school = send_school
    staff = school.people["office_staff"]
    waba = _waba(admin_engine, school)
    _, guardian, mobile = S.opted_guardian(api, school, "notices")
    M.deliver_webhook(api, school, M.inbound(waba, "91" + mobile, text_body="STOP"))
    staff_stop = M.opt_in(
        api, staff, guardian, "notices", status="opted_out", method="staff_recorded_stop"
    )
    assert staff_stop.status_code == 201, staff_stop.text
    state = _states(api, staff, guardian)["notices"]
    assert state["method"] == "staff_recorded_stop"
    assert state["stopped_by_parent"] is True
    with tenant_session(school.tenant_id) as db:
        page = service.parent_optin_state(db, guardian)
    assert page is not None
    assert {s.category: s.stopped_by_parent for s in page}["notices"] is True


def test_FR_MSG_120_only_a_keyword_or_a_code_asks_to_join() -> None:
    for value in ("JOIN", " join. ", "Join ABCD2345", "చేరండి"):
        assert config.asks_to_join(value), value
    for other in ("Joining tomorrow", "join ABC", "Hello", "", None):
        assert not config.asks_to_join(other), other


def test_FR_MSG_120_a_late_join_does_not_lift_a_newer_stop(
    send_school: Any, api: Any, admin_engine: Engine, fake_state: Any
) -> None:
    """Meta delivers late: a JOIN sent before the STOP does not lift it (YM-02)."""
    school = send_school
    waba = _waba(admin_engine, school)
    mobile = M.synthetic_mobile()
    M.deliver_webhook(api, school, M.inbound(waba, "91" + mobile, text_body="STOP"))
    late = M.inbound(waba, "91" + mobile, text_body="JOIN")
    message = late["entry"][0]["changes"][0]["value"]["messages"][0]
    message["timestamp"] = str(int((dt.datetime.now(dt.UTC) - dt.timedelta(hours=1)).timestamp()))
    M.deliver_webhook(api, school, late)
    assert _confirmation(school, mobile) == ("skipped", "opted_out")


def _join_code(api: Any, school: Any, student: uuid.UUID) -> str:
    slips = api.call(
        school.people["office_staff"],
        "POST",
        "/api/v1/messaging/join-slips",
        json={"student_ids": [str(student)], "categories": ["notices"]},
    )
    assert slips.status_code == 200, slips.text
    found: str = re.findall(r"JOIN ([A-Z0-9]{8})", slips.text)[0]
    return found


def _post(api: Any, waba: str, mobile: str, words: str, *, minutes_ago: int) -> None:
    """Meta's delivery is stored; the worker applies it later."""
    payload = M.inbound(waba, "91" + mobile, text_body=words)
    sent = dt.datetime.now(dt.UTC) - dt.timedelta(minutes=minutes_ago)
    message = payload["entry"][0]["changes"][0]["value"]["messages"][0]
    message["timestamp"] = str(int(sent.timestamp()))
    assert M.post(api.client, payload).status_code == 200


def test_FR_MSG_120_a_stop_and_a_join_applied_together_count_in_the_order_they_were_sent(
    send_school: Any, api: Any, admin_engine: Engine, fake_state: Any
) -> None:
    """The worker was away for a while (a release, a backlog), so both words of a parent are
    applied in one transaction, after both were sent. The later word wins."""
    school = send_school
    waba = _waba(admin_engine, school)
    student, guardian, mobile = S.opted_guardian(api, school, "notices")
    code = _join_code(api, school, student)
    back, gone = M.synthetic_mobile(), M.synthetic_mobile()
    _post(api, waba, mobile, "STOP", minutes_ago=10)
    _post(api, waba, back, "STOP", minutes_ago=10)
    _post(api, waba, gone, "JOIN", minutes_ago=10)
    _post(api, waba, mobile, f"JOIN {code}", minutes_ago=8)
    _post(api, waba, back, "JOIN", minutes_ago=8)
    _post(api, waba, gone, "STOP", minutes_ago=8)
    service.process_inbox(school.tenant_id)

    state = _states(api, school.people["office_staff"], guardian)["notices"]
    assert (state["status"], state["stopped_by_parent"]) == ("opted_in", False)
    assert _confirmation(school, back) == ("sent", None)
    assert _confirmation(school, gone) == ("skipped", "opted_out")


def test_FR_MSG_120_a_join_outlives_its_inbound_row_when_the_key_changed_in_between(
    send_school: Any, api: Any, admin_engine: Engine, fake_state: Any
) -> None:
    """The STOP was stored under the old key and can never be matched with the JOIN again: once
    the JOIN's row is purged, the recorded opt-in must still count."""
    school = send_school
    waba = _waba(admin_engine, school)
    student, guardian, mobile = S.opted_guardian(api, school, "notices")
    code = _join_code(api, school, student)
    M.deliver_webhook(api, school, M.inbound(waba, "91" + mobile, text_body="STOP"))
    rotation.rotate(school.tenant_id, wrapper=W.wrapper(), new_hmac_key=True)
    rotation.run_reencryption(school.tenant_id)
    M.deliver_webhook(api, school, M.inbound(waba, "91" + mobile, text_body=f"JOIN {code}"))
    staff = school.people["office_staff"]
    assert _states(api, staff, guardian)["notices"]["status"] == "opted_in"
    with admin_engine.begin() as c:
        c.execute(
            text("DELETE FROM msg.inbound_events WHERE tenant_id = :t AND kind = 'join'"),
            {"t": school.tenant_id},
        )
    state = _states(api, staff, guardian)["notices"]
    assert (state["status"], state["stopped_by_parent"]) == ("opted_in", False)
    # A STOP after it binds again.
    M.deliver_webhook(api, school, M.inbound(waba, "91" + mobile, text_body="STOP"))
    assert _states(api, staff, guardian)["notices"]["status"] == "opted_out"


def test_FR_MSG_010_a_stop_is_kept_when_the_token_cannot_be_read(
    send_school: Any,
    api: Any,
    admin_engine: Engine,
    fake_state: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """KMS does not answer while the answers are sent: the STOP counts, the answers are lost."""
    school = send_school
    waba = _waba(admin_engine, school)
    _, guardian, mobile = S.opted_guardian(api, school, "notices")
    _post(api, waba, mobile, "STOP", minutes_ago=0)
    _post(api, waba, M.synthetic_mobile(), "Hello", minutes_ago=0)

    def no_answer(*_: Any) -> str:
        raise KeyServiceUnavailable("ReadTimeoutError")

    monkeypatch.setattr(service, "_token", no_answer)
    service.process_inbox(school.tenant_id)
    state = _states(api, school.people["office_staff"], guardian)["notices"]
    assert (state["status"], state["stopped_by_parent"]) == ("opted_out", True)
    (confirmation,) = S.message_rows(admin_engine, guardian_id=guardian)
    assert (confirmation["status"], confirmation["error_code"]) == ("failed", "provider_error")
