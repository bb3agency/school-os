"""The WhatsApp message that a parent-teacher meeting is cancelled (wave F9; US-4502;
FR-PTM-031..FR-PTM-038; lead defaults, PO to confirm).

Synthetic data only: the separate sending school (``send_school``), guardians with synthetic
90xxxxxxxx numbers, the fake provider (no network).
"""

from __future__ import annotations

import datetime as dt
import sys
import uuid
from typing import Any

import pytest
from sqlalchemy import Engine

from app.core.db import tenant_session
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


def _meeting(school: Any) -> uuid.UUID:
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
        ptm.generate_slots(db, actor, out.id, school.ids["section_9a"], PtmSlotsGenerateIn())
    return out.id


def _invite(api: Any, school: Any, ptm_id: uuid.UUID) -> dict[str, Any]:
    base = f"/api/v1/ptm-events/{ptm_id}/invitations"
    principal = school.people["principal"]
    preview = api.call(principal, "POST", f"{base}/preview", json={}).json()
    sent = api.call(
        principal,
        "POST",
        base,
        json={"preview_token": preview["preview_token"]},
        headers=_idem(),
    )
    assert sent.status_code == 202, sent.text
    body: dict[str, Any] = sent.json()
    return body


def _deliver(school: Any) -> None:
    """The sender's run: only an invitation that went out makes a family "invited"."""
    sends.send_due(school.tenant_id, now=S.at(12, days=1))


def _cancel(school: Any, ptm_id: uuid.UUID) -> None:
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


def _paths(ptm_id: uuid.UUID) -> tuple[str, str]:
    base = f"/api/v1/ptm-events/{ptm_id}/cancellation-message"
    return f"{base}/preview", base


def test_FR_PTM_031_only_a_cancelled_meeting_is_announced(send_school: Any, api: Any) -> None:
    school = send_school
    S.opted_guardian(api, school, "notices")
    ptm_id = _meeting(school)
    _invite(api, school, ptm_id)
    preview_path, send_path = _paths(ptm_id)
    principal = school.people["principal"]
    preview = api.call(principal, "POST", preview_path)
    assert preview.status_code == 200, preview.text
    assert preview.json()["blocked_reason"] == "ptm_not_cancelled"
    refused = api.call(
        principal,
        "POST",
        send_path,
        json={"preview_token": preview.json()["preview_token"]},
        headers=_idem(),
    )
    assert refused.status_code == 409
    assert refused.json()["code"] == "ptm_not_cancelled"


def test_FR_PTM_032_invited_families_are_told_once(
    send_school: Any, api: Any, admin_engine: Engine, fake_state: Any
) -> None:
    school = send_school
    sends.send_due(school.tenant_id, now=S.at(12, days=1))
    student, guardian, mobile = S.opted_guardian(api, school, "notices")
    ptm_id = _meeting(school)
    invited = _invite(api, school, ptm_id)
    assert invited["queued"] >= 1
    _deliver(school)
    _cancel(school, ptm_id)
    preview_path, send_path = _paths(ptm_id)
    principal = school.people["principal"]

    res = api.call(principal, "POST", preview_path)
    assert res.status_code == 200, res.text
    assert res.headers["Cache-Control"] == "no-store"
    preview = res.json()
    assert preview["blocked_reason"] is None
    assert preview["invited_families"] >= 1
    assert 1 <= preview["recipients"] <= preview["invited_families"]
    assert preview["already_told"] == 0
    assert mobile not in res.text

    sent = api.call(
        principal,
        "POST",
        send_path,
        json={"preview_token": preview["preview_token"]},
        headers=_idem(),
    )
    assert sent.status_code == 202, sent.text
    assert sent.json()["queued"] == preview["recipients"]
    rows = S.message_rows(admin_engine, guardian_id=guardian, purpose="ptm_cancelled")
    assert len(rows) == 1
    assert rows[0]["student_id"] == student
    assert rows[0]["source_type"] == "ptm_event"
    assert rows[0]["source_id"] == ptm_id
    assert rows[0]["dedupe_key"] == "ptm_cancel"

    sends.send_due(school.tenant_id, now=S.at(12))
    out = [m for m in STATE.sent if m["to"] == "91" + mobile and "ptm_cancelled" in m["name"]]
    assert len(out) == 1
    assert out[0]["name"].startswith("sos_ptm_cancelled_v1_")

    # Once per family: the second preview counts them as already told, a send queues nothing.
    again = api.call(principal, "POST", preview_path).json()
    assert again["recipients"] == 0
    assert again["already_told"] >= 1
    assert again["skipped_guardians"]["already_told"] >= 1
    assert again["last_queued_at"] is not None
    second = api.call(
        principal,
        "POST",
        send_path,
        json={"preview_token": again["preview_token"]},
        headers=_idem(),
    )
    assert second.status_code == 202
    assert second.json()["queued"] == 0
    assert len(S.message_rows(admin_engine, guardian_id=guardian, purpose="ptm_cancelled")) == 1

    events = W.audit_events(admin_engine, school.tenant_id, "messaging.ptm_cancellations.sent")
    assert events[-2]["resource_id"] == ptm_id
    assert events[-2]["summary"]["queued"] == preview["recipients"]
    assert mobile not in str(events[-2]["summary"])


def test_FR_PTM_033_stop_after_the_invitation_is_honoured(
    send_school: Any, api: Any, admin_engine: Engine, fake_state: Any
) -> None:
    school = send_school
    _, guardian, _ = S.opted_guardian(api, school, "notices")
    ptm_id = _meeting(school)
    _invite(api, school, ptm_id)
    _deliver(school)
    stop = M.opt_in(
        api,
        school.people["office_staff"],
        guardian,
        "notices",
        status="opted_out",
        method="staff_recorded_stop",
    )
    assert stop.status_code == 201, stop.text
    _cancel(school, ptm_id)
    preview_path, send_path = _paths(ptm_id)
    principal = school.people["principal"]
    preview = api.call(principal, "POST", preview_path).json()
    assert preview["skipped_guardians"].get("opted_out", 0) >= 1
    sent = api.call(
        principal,
        "POST",
        send_path,
        json={"preview_token": preview["preview_token"]},
        headers=_idem(),
    )
    assert sent.status_code == 202, sent.text
    assert S.message_rows(admin_engine, guardian_id=guardian, purpose="ptm_cancelled") == []


def test_FR_PTM_034_families_never_invited_are_not_told(
    send_school: Any, api: Any, admin_engine: Engine
) -> None:
    school = send_school
    _, guardian, _ = S.opted_guardian(api, school, "notices")
    ptm_id = _meeting(school)  # no invitation sent
    _cancel(school, ptm_id)
    preview = api.call(school.people["principal"], "POST", _paths(ptm_id)[0]).json()
    assert preview["invited_families"] == 0
    assert preview["recipients"] == 0
    assert S.message_rows(admin_engine, guardian_id=guardian, purpose="ptm_cancelled") == []


def test_FR_PTM_036_stale_preview_is_refused(send_school: Any, api: Any, fake_state: Any) -> None:
    school = send_school
    _, guardian, _ = S.opted_guardian(api, school, "notices")
    ptm_id = _meeting(school)
    _invite(api, school, ptm_id)
    _deliver(school)
    _cancel(school, ptm_id)
    preview_path, send_path = _paths(ptm_id)
    principal = school.people["principal"]
    preview = api.call(principal, "POST", preview_path).json()
    stop = M.opt_in(
        api,
        school.people["office_staff"],
        guardian,
        "notices",
        status="opted_out",
        method="staff_recorded_stop",
    )
    assert stop.status_code == 201
    stale = api.call(
        principal,
        "POST",
        send_path,
        json={"preview_token": preview["preview_token"]},
        headers=_idem(),
    )
    assert stale.status_code == 409
    assert stale.json()["code"] == "preview_stale"


def test_FR_PTM_038_who_may_send(send_school: Any, api: Any, world: Any) -> None:
    school = send_school
    ptm_id = _meeting(school)
    preview_path, _ = _paths(ptm_id)
    # The class teacher reads the meeting but does not send messages (message.send).
    assert api.call(school.people["class_teacher"], "POST", preview_path).status_code == 403
    other = api.call(world.b.people["owner"], "POST", preview_path)
    assert other.status_code in (403, 404)
    unknown = api.call(school.people["principal"], "POST", _paths(uuid.uuid4())[0])
    assert unknown.status_code == 404
