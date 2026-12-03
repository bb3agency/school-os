"""The WhatsApp invitation to a parent-teacher meeting (wave F7; FR-PTM-020..FR-PTM-026; lead
defaults, PO to confirm).

Synthetic data only: the separate sending school (``send_school``), guardians with synthetic
90xxxxxxxx numbers, the fake provider (no network). Other suites add students to 9A of the same
school, so the tests look at this test's own guardians.
"""

from __future__ import annotations

import datetime as dt
import sys
import uuid
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.core.db import tenant_session
from app.messaging import replies
from app.messaging.providers.fake import STATE
from app.messaging.sends import service as sends
from app.ptm import service as ptm
from app.ptm.schemas import PtmEventUpdate, PtmEventWrite, PtmSlotsGenerateIn

pytestmark = pytest.mark.db
S = sys.modules["sos_test_messaging_sends_support"]
M = sys.modules["sos_test_messaging_support"]
W = sys.modules["sos_test_api_world"]


def _idem() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid.uuid4())}


def _meeting(school: Any, *, slots: bool = True) -> uuid.UUID:
    actor = S.ctx(school, "principal")
    with tenant_session(school.tenant_id, actor.user_id) as db:
        out = ptm.create_event(
            db,
            actor,
            PtmEventWrite(
                title=f"Synthetic PTM {uuid.uuid4().hex[:4]}",
                period="T1",
                held_on=S.today() + dt.timedelta(days=5),
                starts_at=dt.time(10, 0),
                ends_at=dt.time(13, 0),
                slot_minutes=10,
                section_ids=[school.ids["section_9a"]],
            ),
        )
        if slots:
            ptm.generate_slots(db, actor, out.id, school.ids["section_9a"], PtmSlotsGenerateIn())
    return out.id


def _paths(ptm_id: uuid.UUID) -> tuple[str, str]:
    base = f"/api/v1/ptm-events/{ptm_id}/invitations"
    return f"{base}/preview", base


def test_FR_PTM_020_preview_send_and_the_message(
    send_school: Any, api: Any, admin_engine: Engine, fake_state: Any
) -> None:
    school = send_school
    sends.send_due(school.tenant_id, now=S.at(12, days=1))
    student, guardian, mobile = S.opted_guardian(api, school, "notices")
    _, fees_only, _ = S.opted_guardian(api, school, "fees")
    ptm_id = _meeting(school)
    preview_path, send_path = _paths(ptm_id)
    principal = school.people["principal"]

    res = api.call(principal, "POST", preview_path, json={})
    assert res.status_code == 200, res.text
    assert res.headers["Cache-Control"] == "no-store"
    preview = res.json()
    assert preview["blocked_reason"] is None
    assert preview["recipients"] >= 1
    assert preview["skipped_guardians"].get("no_optin", 0) >= 1  # the fees-only guardian
    assert mobile not in res.text
    assert "Synthetic Parent" not in res.text

    sent = api.call(
        principal,
        "POST",
        send_path,
        json={"preview_token": preview["preview_token"]},
        headers=_idem(),
    )
    assert sent.status_code == 202, sent.text
    assert sent.json()["queued"] == preview["recipients"]
    rows = S.message_rows(admin_engine, guardian_id=guardian, purpose="ptm_invitation")
    assert len(rows) == 1
    assert rows[0]["student_id"] == student
    assert rows[0]["source_type"] == "ptm_slot"
    assert rows[0]["dedupe_key"].startswith("ptm:")
    assert S.message_rows(admin_engine, guardian_id=fees_only, purpose="ptm_invitation") == []

    sends.send_due(school.tenant_id, now=S.at(12))
    out = [m for m in STATE.sent if m["to"] == "91" + mobile]
    assert len(out) == 1
    assert out[0]["name"].startswith("sos_ptm_invitation_v2_")
    assert out[0]["values"][1].startswith("Synthetica")  # the child's first name
    assert out[0]["values"][3].endswith(("am", "pm"))

    # Once per slot time: a second preview leaves the guardian out as already invited.
    again = api.call(principal, "POST", preview_path, json={}).json()
    assert again["skipped_guardians"].get("already_invited", 0) >= 1

    log = api.call(principal, "GET", send_path)
    assert log.status_code == 200
    assert log.json()["total"] >= 1
    assert log.json()["sections"][0]["section_id"] == str(school.ids["section_9a"])

    events = W.audit_events(admin_engine, school.tenant_id, "messaging.ptm_invitations.sent")
    assert events[-1]["resource_id"] == ptm_id
    assert events[-1]["summary"]["queued"] == preview["recipients"]
    assert mobile not in str(events[-1]["summary"])


def test_FR_FIT_089_the_first_text_goes_out_until_meta_approves_the_second(
    send_school: Any, admin_engine: Engine
) -> None:
    school = send_school
    principal = school.people["principal"]

    def set_status(status: str) -> None:
        with admin_engine.begin() as c:
            c.execute(
                text(
                    "UPDATE msg.templates SET status = :s WHERE tenant_id = :t "
                    "AND template_key = 'ptm_invitation' AND template_version = 2"
                ),
                {"s": status, "t": school.tenant_id},
            )

    def version() -> int:
        with tenant_session(school.tenant_id, principal.user_id) as db:
            return replies.sending_version(db, "ptm_invitation")

    assert version() == 2
    set_status("pending")
    try:
        assert version() == 1
    finally:
        set_status("approved")


def test_FR_PTM_022_stale_preview_and_students_without_a_slot(send_school: Any, api: Any) -> None:
    school = send_school
    S.opted_guardian(api, school, "notices")
    ptm_id = _meeting(school, slots=False)
    preview_path, send_path = _paths(ptm_id)
    principal = school.people["principal"]
    preview = api.call(principal, "POST", preview_path, json={}).json()
    assert preview["recipients"] == 0
    assert preview["skipped_students"]["no_slot"] >= 1
    actor = S.ctx(school, "principal")
    with tenant_session(school.tenant_id, actor.user_id) as db:
        ptm.generate_slots(db, actor, ptm_id, school.ids["section_9a"], PtmSlotsGenerateIn())
    stale = api.call(
        principal,
        "POST",
        send_path,
        json={"preview_token": preview["preview_token"]},
        headers=_idem(),
    )
    assert stale.status_code == 409
    assert stale.json()["code"] == "preview_stale"


def test_FR_PTM_026_opted_out_and_cancelled_meetings_send_nothing(
    send_school: Any, api: Any, admin_engine: Engine
) -> None:
    school = send_school
    _, guardian, _ = S.opted_guardian(api, school, "notices")
    stop = M.opt_in(
        api,
        school.people["office_staff"],
        guardian,
        "notices",
        status="opted_out",
        method="staff_recorded_stop",
    )
    assert stop.status_code == 201, stop.text
    ptm_id = _meeting(school)
    preview_path, send_path = _paths(ptm_id)
    principal = school.people["principal"]
    preview = api.call(principal, "POST", preview_path, json={}).json()
    assert preview["skipped_guardians"].get("opted_out", 0) >= 1
    sent = api.call(
        principal,
        "POST",
        send_path,
        json={"preview_token": preview["preview_token"]},
        headers=_idem(),
    )
    assert sent.status_code == 202
    assert S.message_rows(admin_engine, guardian_id=guardian, purpose="ptm_invitation") == []

    actor = S.ctx(school, "principal")
    with tenant_session(school.tenant_id, actor.user_id) as db:
        event = ptm.get_event(db, actor, ptm_id)
        ptm.update_event(
            db,
            actor,
            ptm_id,
            PtmEventUpdate(
                title=event.title,
                period=event.period,
                held_on=event.held_on,
                starts_at=event.starts_at,
                ends_at=event.ends_at,
                slot_minutes=event.slot_minutes,
                section_ids=[school.ids["section_9a"]],
                status="cancelled",
            ),
            expected_version=event.version,
        )
    cancelled = api.call(principal, "POST", preview_path, json={}).json()
    assert cancelled["blocked_reason"] == "ptm_cancelled"
    refused = api.call(
        principal,
        "POST",
        send_path,
        json={"preview_token": cancelled["preview_token"]},
        headers=_idem(),
    )
    assert refused.status_code == 409
    assert refused.json()["code"] == "ptm_cancelled"


def test_FR_PTM_020_who_may_send(send_school: Any, api: Any, world: Any) -> None:
    school = send_school
    ptm_id = _meeting(school)
    preview_path, _ = _paths(ptm_id)
    # The class teacher reads the meeting but does not send messages (message.send).
    assert (
        api.call(school.people["class_teacher"], "POST", preview_path, json={}).status_code == 403
    )
    log = api.call(school.people["class_teacher"], "GET", _paths(ptm_id)[1])
    assert log.status_code == 200
    # Another school's office admin: 404 (RLS), like an unknown meeting.
    other = api.call(world.b.people["owner"], "GET", _paths(ptm_id)[1])
    assert other.status_code in (403, 404)
    unknown = api.call(school.people["principal"], "POST", _paths(uuid.uuid4())[0], json={})
    assert unknown.status_code == 404
