"""A queued message is checked again at the moment it is sent (wave A2; FR-MSG-121..FR-MSG-124,
FR-PTM-032, FR-PTM-039, FR-PTM-040; lead decision D107, PO to confirm).

Between queueing and sending (quiet hours, the daily cap, a retry) the meeting may be cancelled,
the slot moved, the fee paid, the mark corrected, the child withdrawn. Such a message is not sent
and its reason is in the delivery log. Synthetic data only: the separate sending school
(``send_school``), synthetic 90xxxxxxxx numbers, the fake provider (no network).
"""

from __future__ import annotations

import contextlib
import datetime as dt
import sys
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.academics import service as academics
from app.academics.schemas import AttendanceEntryIn, AttendanceWrite
from app.core.db import tenant_session
from app.core.errors import Conflict
from app.fees import service as fees
from app.messaging import service as messaging
from app.messaging.providers.fake import STATE
from app.messaging.sends import service as sends
from app.ptm import service as ptm
from app.ptm.schemas import (
    PtmEventUpdate,
    PtmEventWrite,
    PtmSlotEntryIn,
    PtmSlotsGenerateIn,
    PtmSlotsWrite,
)
from app.students import service as students
from app.students.schemas import GuardianPatch

pytestmark = pytest.mark.db
S = sys.modules["sos_test_messaging_sends_support"]
M = sys.modules["sos_test_messaging_support"]
F = sys.modules["sos_test_fees_support"]
NIGHT = 22
NOON = 12


def _to(mobile: str) -> list[dict[str, Any]]:
    return [m for m in STATE.sent if m["to"] == "91" + mobile]


def _rows(admin: Engine, guardian: uuid.UUID, purpose: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = S.message_rows(admin, guardian_id=guardian, purpose=purpose)
    return rows


def _outcome(admin: Engine, guardian: uuid.UUID, purpose: str) -> tuple[str, str | None]:
    row = _rows(admin, guardian, purpose)[-1]
    return row["status"], row["skip_reason"]


def _idem() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid.uuid4())}


# --- parent-teacher meetings ---------------------------------------------------------------------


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


def _set_status(school: Any, ptm_id: uuid.UUID, status: str, *sections: str) -> None:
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
                section_ids=[school.ids[k] for k in sections or ("section_9a",)],
                status=status,
            ),
            expected_version=event.version,
        )


def _move(school: Any, ptm_id: uuid.UUID, student: uuid.UUID, at: dt.time) -> None:
    actor = S.ctx(school, "principal")
    with tenant_session(school.tenant_id, actor.user_id) as db:
        ptm.assign_slots(
            db,
            actor,
            ptm_id,
            school.ids["section_9a"],
            PtmSlotsWrite(entries=[PtmSlotEntryIn(student_id=student, starts_at=at)]),
        )


def _slot_time(school: Any, ptm_id: uuid.UUID, student: uuid.UUID) -> dt.time:
    actor = S.ctx(school, "principal")
    with tenant_session(school.tenant_id, actor.user_id) as db:
        section = ptm.get_section(db, actor, ptm_id, school.ids["section_9a"])
    value = next(s.starts_at for s in section.students if s.student_id == student)
    assert value is not None
    return value


def _preview(api: Any, school: Any, path: str) -> dict[str, Any]:
    res = api.call(school.people["principal"], "POST", f"{path}/preview", json={})
    assert res.status_code == 200, res.text
    body: dict[str, Any] = res.json()
    return body


def _send(api: Any, school: Any, path: str) -> dict[str, Any]:
    token = _preview(api, school, path)["preview_token"]
    res = api.call(
        school.people["principal"],
        "POST",
        path,
        json={"preview_token": token},
        headers=_idem(),
    )
    assert res.status_code == 202, res.text
    body: dict[str, Any] = res.json()
    return body


def _invites(ptm_id: uuid.UUID) -> str:
    return f"/api/v1/ptm-events/{ptm_id}/invitations"


def _cancellations(ptm_id: uuid.UUID) -> str:
    return f"/api/v1/ptm-events/{ptm_id}/cancellation-message"


def test_FR_PTM_039_a_waiting_invitation_to_a_cancelled_meeting_is_not_sent_nor_announced(
    send_school: Any, api: Any, admin_engine: Engine, fake_state: Any
) -> None:
    school = send_school
    _, guardian, mobile = S.opted_guardian(api, school, "notices")
    ptm_id = _meeting(school)
    _send(api, school, _invites(ptm_id))
    sends.send_due(school.tenant_id, now=S.at(NIGHT))  # quiet hours: it waits
    assert _outcome(admin_engine, guardian, "ptm_invitation") == ("queued", None)
    _set_status(school, ptm_id, "cancelled")

    # Nobody got the invitation, so nobody is told that the meeting is off (FR-PTM-032).
    preview = _preview(api, school, _cancellations(ptm_id))
    assert (preview["invited_families"], preview["recipients"]) == (0, 0)
    sends.send_due(school.tenant_id, now=S.at(NOON, days=1))
    assert _outcome(admin_engine, guardian, "ptm_invitation") == ("skipped", "ptm_cancelled")
    assert _to(mobile) == []
    assert _preview(api, school, _cancellations(ptm_id))["invited_families"] == 0


def test_FR_PTM_040_a_moved_slot_gets_only_the_new_time(
    send_school: Any, api: Any, admin_engine: Engine, fake_state: Any
) -> None:
    school = send_school
    student, guardian, mobile = S.opted_guardian(api, school, "notices")
    ptm_id = _meeting(school)
    first = _slot_time(school, ptm_id, student)
    moved = dt.time(12, 50) if first != dt.time(12, 50) else dt.time(12, 40)
    _send(api, school, _invites(ptm_id))
    _move(school, ptm_id, student, moved)
    _send(api, school, _invites(ptm_id))
    sends.send_due(school.tenant_id, now=S.at(NOON, days=1))
    rows = _rows(admin_engine, guardian, "ptm_invitation")
    assert [(r["status"], r["skip_reason"]) for r in rows] == [
        ("skipped", "ptm_slot_changed"),
        ("sent", None),
    ]
    assert [m["values"][3] for m in _to(mobile)] == [f"12:{moved.minute} pm"]

    # Back to the first time: that invitation was never sent, so the family can be invited again.
    _move(school, ptm_id, student, first)
    _send(api, school, _invites(ptm_id))
    sends.send_due(school.tenant_id, now=S.at(NOON, days=1))
    assert _outcome(admin_engine, guardian, "ptm_invitation") == ("sent", None)
    assert len(_to(mobile)) == 2
    # Once per slot time: the same time is not sent twice (FR-PTM-023).
    again = _preview(api, school, _invites(ptm_id))
    assert again["skipped_guardians"]["already_invited"] >= 1
    _send(api, school, _invites(ptm_id))
    sends.send_due(school.tenant_id, now=S.at(NOON, days=1))
    assert len(_to(mobile)) == 2


def _sections(school: Any, ptm_id: uuid.UUID, *keys: str) -> None:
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
                section_ids=[school.ids[k] for k in keys],
                status=event.status,
            ),
            expected_version=event.version,
        )


def test_FR_PTM_041_no_invitation_after_the_familys_own_slot(
    send_school: Any, api: Any, admin_engine: Engine, fake_state: Any
) -> None:
    """The meeting day itself: the window is still open, this family's time is over."""
    school = send_school
    student, guardian, mobile = S.opted_guardian(api, school, "notices")
    ptm_id = _meeting(school)
    _send(api, school, _invites(ptm_id))
    slot = _slot_time(school, ptm_id, student)
    # The sender's run in the minute the slot starts.
    sends.send_due(school.tenant_id, now=S.at(slot.hour, slot.minute, days=5))
    assert _outcome(admin_engine, guardian, "ptm_invitation") == ("skipped", "too_late")
    assert _to(mobile) == []


def test_FR_PTM_041_the_preview_leaves_out_times_that_passed(send_school: Any, api: Any) -> None:
    from app.messaging.sends import recheck, rules

    day, slot = S.today(), dt.time(10, 20)
    before = dt.datetime.combine(day, dt.time(10, 19), tzinfo=rules.IST)
    assert recheck.slot_passed(day, slot, before) is False
    assert recheck.slot_passed(day, slot, before + dt.timedelta(minutes=1)) is True
    school = send_school
    S.opted_guardian(api, school, "notices")
    ptm_id = _meeting(school)
    actor = S.ctx(school, "principal")
    with tenant_session(school.tenant_id, actor.user_id) as db:
        db.execute(  # the meeting was planned for a day that is now yesterday
            text("UPDATE sis.ptm_events SET held_on = :d WHERE id = :i"),
            {"d": day - dt.timedelta(days=1), "i": ptm_id},
        )
    preview = _preview(api, school, _invites(ptm_id))
    assert preview["recipients"] == 0
    assert preview["skipped_students"]["slot_passed"] >= 1


def test_FR_PTM_042_a_section_whose_families_were_invited_stays_until_they_are_told(
    send_school: Any, api: Any, admin_engine: Engine, fake_state: Any
) -> None:
    school = send_school
    sends.send_due(school.tenant_id, now=S.at(NOON, days=1))
    _, guardian, mobile = S.opted_guardian(api, school, "notices")
    ptm_id = _meeting(school)
    _sections(school, ptm_id, "section_9a", "section_9c")
    _send(api, school, _invites(ptm_id))
    # Not sent yet: the section may go, and the waiting invitation is never sent (FR-PTM-039).
    _sections(school, ptm_id, "section_9c")
    sends.send_due(school.tenant_id, now=S.at(NOON, days=1))
    assert _outcome(admin_engine, guardian, "ptm_invitation") == ("skipped", "ptm_slot_changed")

    actor = S.ctx(school, "principal")
    _sections(school, ptm_id, "section_9a", "section_9c")
    with tenant_session(school.tenant_id, actor.user_id) as db:
        ptm.generate_slots(db, actor, ptm_id, school.ids["section_9a"], PtmSlotsGenerateIn())
    _send(api, school, _invites(ptm_id))
    sends.send_due(school.tenant_id, now=S.at(NOON, days=1))
    assert _outcome(admin_engine, guardian, "ptm_invitation") == ("sent", None)
    with pytest.raises(Conflict) as refused:
        _sections(school, ptm_id, "section_9c")
    assert refused.value.code == "families_invited"
    # Cancelled and told: nobody waits for a time that is gone.
    _set_status(school, ptm_id, "cancelled", "section_9a", "section_9c")
    with pytest.raises(Conflict):
        _sections(school, ptm_id, "section_9c")
    _send(api, school, _cancellations(ptm_id))
    sends.send_due(school.tenant_id, now=S.at(NOON, days=1))
    assert len(_to(mobile)) == 2
    _sections(school, ptm_id, "section_9c")


def test_FR_MSG_125_the_log_names_the_number_the_message_went_to(
    send_school: Any, api: Any, admin_engine: Engine, fake_state: Any
) -> None:
    """The mobile changed (and the parent agreed again on it) while the message waited."""
    school = send_school
    student, guardian, mobile = S.opted_guardian(api, school, "notices")
    ptm_id = _meeting(school)
    _send(api, school, _invites(ptm_id))
    new = M.synthetic_mobile()
    while new[-4:] == mobile[-4:]:
        new = M.synthetic_mobile()
    admin = S.ctx(school, "office_admin")
    with tenant_session(school.tenant_id, admin.user_id) as db:
        version: int = db.execute(
            text("SELECT version FROM sis.guardians WHERE id = :g"), {"g": guardian}
        ).scalar_one()
        students.update_guardian(
            db, admin, student, guardian, GuardianPatch(phone=new), expected_version=version
        )
    assert M.opt_in(api, school.people["office_staff"], guardian, "notices").status_code == 201
    sends.send_due(school.tenant_id, now=S.at(NOON, days=1))
    assert (len(_to(mobile)), len(_to(new))) == (0, 1)
    row = _rows(admin_engine, guardian, "ptm_invitation")[-1]
    assert (row["status"], row["phone_last4"]) == ("sent", new[-4:])
    with tenant_session(school.tenant_id, admin.user_id) as db:
        found = students.guardian_phone_index(db, guardian)
    assert found is not None
    assert bytes(row["phone_bidx"]) == found.digest  # "numbers to check" looks at the new one


def test_FR_PTM_039_an_invitation_in_flight_while_cancelling_counts_as_sent(
    send_school: Any, api: Any, admin_engine: Engine, fake_state: Any
) -> None:
    """The sender has handed the invitation to Meta when the meeting is cancelled: the family is
    told, but only once the invitation has really gone out."""
    school = send_school
    sends.send_due(school.tenant_id, now=S.at(NOON, days=1))
    _, guardian, mobile = S.opted_guardian(api, school, "notices")
    ptm_id = _meeting(school)
    _send(api, school, _invites(ptm_id))
    invitation = _rows(admin_engine, guardian, "ptm_invitation")[0]["id"]
    now = S.at(NOON, days=1)
    with tenant_session(school.tenant_id) as db:
        started: dt.datetime = db.execute(text("SELECT now()")).scalar_one()
        claim = sends._claim(db, invitation, now, started)
    assert isinstance(claim, sends._Claim)
    _set_status(school, ptm_id, "cancelled")
    preview = _preview(api, school, _cancellations(ptm_id))
    assert preview["recipients"] >= 1
    _send(api, school, _cancellations(ptm_id))
    sends.send_due(school.tenant_id, now=now)
    assert _outcome(admin_engine, guardian, "ptm_cancelled") == ("queued", None)  # it waits
    assert messaging.deliver(school.tenant_id, invitation) == "sent"
    sends.send_due(school.tenant_id, now=now + dt.timedelta(minutes=30))
    assert _outcome(admin_engine, guardian, "ptm_cancelled") == ("sent", None)
    assert [m["name"].split("_v")[0] for m in _to(mobile)] == [
        "sos_ptm_invitation",
        "sos_ptm_cancelled",
    ]


def test_FR_PTM_039_a_cancellation_is_not_sent_when_the_meeting_is_on_again(
    send_school: Any, api: Any, admin_engine: Engine, fake_state: Any
) -> None:
    school = send_school
    _, guardian, mobile = S.opted_guardian(api, school, "notices")
    ptm_id = _meeting(school)
    _send(api, school, _invites(ptm_id))
    sends.send_due(school.tenant_id, now=S.at(NOON, days=1))
    _set_status(school, ptm_id, "cancelled")
    _send(api, school, _cancellations(ptm_id))
    _set_status(school, ptm_id, "planned")
    sends.send_due(school.tenant_id, now=S.at(NOON, days=1))
    assert _outcome(admin_engine, guardian, "ptm_cancelled") == ("skipped", "ptm_not_cancelled")
    assert len(_to(mobile)) == 1
    # Cancelled for good: the family is told now, and an invitation after that starts afresh.
    _set_status(school, ptm_id, "cancelled")
    _send(api, school, _cancellations(ptm_id))
    sends.send_due(school.tenant_id, now=S.at(NOON, days=1))
    assert _outcome(admin_engine, guardian, "ptm_cancelled") == ("sent", None)
    _set_status(school, ptm_id, "planned")
    _send(api, school, _invites(ptm_id))
    sends.send_due(school.tenant_id, now=S.at(NOON, days=1))
    assert len(_to(mobile)) == 3


# --- the family and the child --------------------------------------------------------------------


def _notice(api: Any, school: Any) -> uuid.UUID:
    notice_id: uuid.UUID = S.notice(school)
    base = f"/api/v1/notices/{notice_id}/broadcasts"
    body = {"section_ids": [str(school.ids["section_9a"])]}
    principal = school.people["principal"]
    preview = api.call(principal, "POST", f"{base}/preview", json=body)
    assert preview.status_code == 200, preview.text
    res = api.call(
        principal,
        "POST",
        base,
        json={**body, "preview_token": preview.json()["preview_token"]},
        headers=_idem(),
    )
    assert res.status_code == 202, res.text
    return notice_id


def _unlink(admin: Engine, student: uuid.UUID, guardian: uuid.UUID) -> None:
    with admin.begin() as c:
        c.execute(
            text("DELETE FROM sis.student_guardians WHERE student_id = :s AND guardian_id = :g"),
            {"s": student, "g": guardian},
        )


def _set_record(admin: Engine, student: uuid.UUID, status: str) -> None:
    with admin.begin() as c:
        c.execute(
            text("UPDATE sis.students SET status = :v WHERE id = :s"), {"s": student, "v": status}
        )


@contextlib.contextmanager
def _left(admin: Engine, student: uuid.UUID) -> Iterator[None]:
    """The child has left; put back afterwards (the school is shared with other tests)."""
    _set_record(admin, student, "left")
    try:
        yield
    finally:
        _set_record(admin, student, "active")


def test_FR_MSG_121_a_notice_is_not_sent_to_a_family_that_left_or_was_unlinked(
    send_school: Any, api: Any, admin_engine: Engine, fake_state: Any
) -> None:
    school = send_school
    gone, gone_guardian, gone_mobile = S.opted_guardian(api, school, "notices")
    other, unlinked, unlinked_mobile = S.opted_guardian(api, school, "notices")
    _, staying, staying_mobile = S.opted_guardian(api, school, "notices")
    _notice(api, school)
    _unlink(admin_engine, other, unlinked)
    with _left(admin_engine, gone):
        sends.send_due(school.tenant_id, now=S.at(NOON, days=1))
    assert _outcome(admin_engine, gone_guardian, "school_notice") == ("skipped", "student_left")
    assert _outcome(admin_engine, unlinked, "school_notice") == ("skipped", "guardian_unlinked")
    assert _outcome(admin_engine, staying, "school_notice") == ("sent", None)
    assert (_to(gone_mobile), _to(unlinked_mobile)) == ([], [])
    assert len(_to(staying_mobile)) == 1


def test_FR_MSG_121_a_family_with_another_child_at_the_school_still_gets_the_notice(
    send_school: Any, api: Any, admin_engine: Engine, fake_state: Any
) -> None:
    school = send_school
    first, guardian, mobile = S.opted_guardian(api, school, "notices")
    second = F.student(school)
    with admin_engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO sis.student_guardians (tenant_id, student_id, guardian_id, "
                "relationship) VALUES (:t, :s, :g, 'mother')"
            ),
            {"t": school.tenant_id, "s": second, "g": guardian},
        )
    _notice(api, school)
    about = _rows(admin_engine, guardian, "school_notice")[0]["student_id"]
    assert about in (first, second)
    with _left(admin_engine, about):
        sends.send_due(school.tenant_id, now=S.at(NOON, days=1))
    assert _outcome(admin_engine, guardian, "school_notice") == ("sent", None)
    assert len(_to(mobile)) == 1


# --- attendance ----------------------------------------------------------------------------------


def _mark(school: Any, student: uuid.UUID, status: str) -> None:
    with tenant_session(school.tenant_id, school.people["owner"].user_id) as db:
        academics.record_attendance(
            db,
            S.ctx(school, "office_admin"),
            school.ids["section_9a"],
            AttendanceWrite(
                entries=[AttendanceEntryIn(student_id=student, on_date=S.today(), status=status)]
            ),
        )


def _queue_absence(school: Any, student: uuid.UUID, guardian: uuid.UUID, purpose: str) -> None:
    with tenant_session(school.tenant_id) as db:
        queued = messaging.queue_message(
            db,
            purpose=purpose,
            guardian_id=guardian,
            student_id=student,
            source_type="student",
            source_id=student,
            dedupe_key=S.today().isoformat(),
            variables={
                "school_name": "Synthetic School",
                "child_first_name": "Synthetica",
                "date": S.today().strftime("%d/%m/%Y"),
            },
        )
        assert queued is not None


@pytest.mark.parametrize(
    "case", [("absence_alert", "absent"), ("late_arrival", "late")], ids=lambda c: c[0]
)
@pytest.mark.usefixtures("fake_state")
def test_FR_MSG_122_an_alert_about_a_corrected_mark_is_not_sent(
    send_school: Any,
    api: Any,
    admin_engine: Engine,
    case: tuple[str, str],
) -> None:
    purpose, marked = case
    school = send_school
    S.settings(school, late_alerts_enabled=True)
    student, guardian, mobile = S.opted_guardian(api, school, "attendance")
    kept, kept_guardian, kept_mobile = S.opted_guardian(api, school, "attendance")
    for sid, gid in ((student, guardian), (kept, kept_guardian)):
        _mark(school, sid, marked)
        _queue_absence(school, sid, gid, purpose)
    _mark(school, student, "present")
    sends.send_due(school.tenant_id, now=S.at(NOON))
    S.settings(school)
    assert _outcome(admin_engine, guardian, purpose) == ("skipped", "mark_changed")
    assert _outcome(admin_engine, kept_guardian, purpose) == ("sent", None)
    assert (len(_to(mobile)), len(_to(kept_mobile))) == (0, 1)


@contextlib.contextmanager
def _declared_off(school: Any, day: dt.date) -> Iterator[None]:
    """The school's calendar is set up and ``day`` is declared a holiday, then removed again."""
    from app.academics.schemas import CalendarEntryIn, CalendarPatternIn

    actor = S.ctx(school, "office_admin")
    year = school.ids["year"]
    with tenant_session(school.tenant_id, actor.user_id) as db:
        current = academics.get_calendar(db, actor, year)
        if not current.set_up:
            academics.set_pattern(
                db,
                actor,
                year,
                CalendarPatternIn(weekly_off=[], saturdays_off=[]),
                expected_version=0,
            )
        entry = academics.add_entry(
            db,
            actor,
            year,
            CalendarEntryIn(kind="holiday", starts_on=day, ends_on=day, name="Synthetic bandh"),
        )
    try:
        yield
    finally:
        with tenant_session(school.tenant_id, actor.user_id) as db:
            academics.remove_entry(db, actor, year, entry.id)


@pytest.mark.parametrize(
    "case", [("absence_alert", "absent"), ("late_arrival", "late")], ids=lambda c: c[0]
)
@pytest.mark.usefixtures("fake_state")
def test_FR_QA5_090_no_alert_about_a_day_declared_a_holiday_after_marking(
    send_school: Any,
    api: Any,
    admin_engine: Engine,
    case: tuple[str, str],
) -> None:
    """Marked at nine, a bandh closes the school at ten and the day becomes a holiday: the alert
    queued before is not sent, and the day's run queues none (it used to tell the parent that the
    child was absent on a day the school was closed)."""
    purpose, marked = case
    school = send_school
    S.settings(school, late_alerts_enabled=True)
    student, guardian, mobile = S.opted_guardian(api, school, "attendance")
    _mark(school, student, marked)
    _queue_absence(school, student, guardian, purpose)
    try:
        with _declared_off(school, S.today()):
            sends.send_due(school.tenant_id, now=S.at(NOON))
            assert _outcome(admin_engine, guardian, purpose) == ("skipped", "day_off")
            with tenant_session(school.tenant_id) as db:
                listed = (
                    academics.absent_students(db, S.today())
                    if marked == "absent"
                    else academics.late_students(db, S.today())
                )
            assert student not in listed
        with tenant_session(school.tenant_id) as db:
            listed = (
                academics.absent_students(db, S.today())
                if marked == "absent"
                else academics.late_students(db, S.today())
            )
        assert student in listed  # a working day again: the mark counts as before
    finally:
        S.settings(school)
    assert len(_to(mobile)) == 0


# --- fees ----------------------------------------------------------------------------------------


def _owing(api: Any, school: Any) -> tuple[uuid.UUID, uuid.UUID, str, uuid.UUID]:
    student, guardian, mobile = S.opted_guardian(api, school, "fees")
    return student, guardian, mobile, F.account(school, student)


def _remind(api: Any, school: Any, *accounts: uuid.UUID) -> None:
    body = {"account_ids": [str(a) for a in accounts]}
    principal = school.people["principal"]
    preview = api.call(principal, "POST", "/api/v1/fees/reminders/preview", json=body).json()
    res = api.call(
        principal,
        "POST",
        "/api/v1/fees/reminders",
        json={**body, "preview_token": preview["preview_token"]},
        headers=_idem(),
    )
    assert res.status_code == 202, res.text


def test_FR_MSG_123_a_reminder_is_not_sent_after_the_fee_is_paid(
    send_school: Any, api: Any, admin_engine: Engine, fake_state: Any
) -> None:
    school = send_school
    S.settings(school)
    _, paid_guardian, paid_mobile, paid = _owing(api, school)
    _, part_guardian, part_mobile, part = _owing(api, school)
    _, owing_guardian, owing_mobile, owing = _owing(api, school)
    _remind(api, school, paid, part, owing)
    F.issue(school, paid, "3500.00")
    F.issue(school, part, "1000.00")
    sends.send_due(school.tenant_id, now=S.at(NOON, days=1))
    assert _outcome(admin_engine, paid_guardian, "fee_reminder") == ("skipped", "fee_paid")
    assert _to(paid_mobile) == []
    # A part payment: the amount still due goes out, never the old one.
    assert _outcome(admin_engine, part_guardian, "fee_reminder") == ("sent", None)
    assert [m["values"][1] for m in _to(part_mobile)] == ["2,500.00"]
    assert _outcome(admin_engine, owing_guardian, "fee_reminder") == ("sent", None)
    assert [m["values"][1] for m in _to(owing_mobile)] == ["3,500.00"]


def test_FR_MSG_123_an_automatic_reminder_follows_its_own_instalment(
    send_school: Any, api: Any, admin_engine: Engine, fake_state: Any
) -> None:
    """Instalment 1 is paid: its reminder is dropped although instalment 2 is still to come."""
    school = send_school
    S.settings(school)
    setup = F.ensure_setup(school)
    queued = []
    for number in (1, 2):
        student, guardian, mobile, account = _owing(api, school)
        with tenant_session(school.tenant_id) as db:
            out = messaging.queue_message(
                db,
                purpose="fee_reminder",
                guardian_id=guardian,
                student_id=student,
                source_type="fee_account",
                source_id=account,
                dedupe_key=f"i{number}:o7",
                variables={
                    "school_name": "Synthetic School",
                    "amount": "3,500.00",
                    "child_first_name": "Synthetica",
                    "due_date": setup.first_due.strftime("%d/%m/%Y"),
                },
            )
            assert out is not None
        F.issue(school, account, "3500.00")  # oldest first: instalment 1
        queued.append((guardian, mobile))
    sends.send_due(school.tenant_id, now=S.at(NOON, days=1))
    assert _outcome(admin_engine, queued[0][0], "fee_reminder") == ("skipped", "fee_paid")
    assert _outcome(admin_engine, queued[1][0], "fee_reminder") == ("sent", None)


def test_FR_MSG_123_a_cancelled_receipt_is_not_sent(
    send_school: Any, api: Any, admin_engine: Engine, fake_state: Any
) -> None:
    school = send_school
    S.settings(school)
    _, guardian, mobile, account = _owing(api, school)
    receipt = F.issue(school, account, "500.00")
    # Queued but not sent yet (as after the 20:00 close for receipts).
    with tenant_session(school.tenant_id) as db:
        found = fees.receipt_for_message(db, receipt.id)
        assert found is not None
        assert sends._queue_receipt(db, found, [guardian], created_by=None) == 1
    with admin_engine.begin() as c:
        c.execute(text("ALTER TABLE fin.receipts DISABLE TRIGGER USER"))
        c.execute(
            text("UPDATE fin.receipts SET status = 'cancelled' WHERE id = :r"), {"r": receipt.id}
        )
        c.execute(text("ALTER TABLE fin.receipts ENABLE TRIGGER USER"))
    sends.send_due(school.tenant_id, now=S.at(NOON, days=1))
    assert _outcome(admin_engine, guardian, "fee_receipt") == ("skipped", "receipt_cancelled")
    assert _to(mobile) == []


def test_FR_MSG_124_an_automatic_reminder_waits_out_a_day_without_automatic_messages(
    send_school: Any, api: Any, admin_engine: Engine, fake_state: Any
) -> None:
    """US-2205 AC2: an automatic reminder left over from the day before is not sent on a marked
    day; a reminder and a notice a person sends still go out."""
    school = send_school
    tomorrow = S.today() + dt.timedelta(days=1)
    student, guardian, mobile, account = _owing(api, school)
    _, by_hand, hand_mobile, hand_account = _owing(api, school)
    _, _, notice_mobile = S.opted_guardian(api, school, "notices")
    with tenant_session(school.tenant_id) as db:
        assert messaging.queue_message(
            db,
            purpose="fee_reminder",
            guardian_id=guardian,
            student_id=student,
            source_type="fee_account",
            source_id=account,
            dedupe_key="i1:o7",
            variables={
                "school_name": "Synthetic School",
                "amount": "3,500.00",
                "child_first_name": "Synthetica",
                "due_date": "01/12/2026",
            },
        )
    _remind(api, school, hand_account)
    _notice(api, school)
    with admin_engine.begin() as c:  # in the evening, whenever this runs: never "too_late" below
        c.execute(
            text(
                "UPDATE msg.messages SET queued_at = :at WHERE tenant_id = :t AND status = 'queued'"
            ),
            {"at": S.at(20), "t": school.tenant_id},
        )
    S.settings(school, no_message_dates=[tomorrow])
    sends.send_due(school.tenant_id, now=S.at(NOON, days=1))
    assert _outcome(admin_engine, guardian, "fee_reminder") == ("queued", None)
    assert _to(mobile) == []
    assert _outcome(admin_engine, by_hand, "fee_reminder") == ("sent", None)
    assert (len(_to(hand_mobile)), len(_to(notice_mobile))) == (1, 1)
    sends.send_due(school.tenant_id, now=S.at(8, days=2))
    S.settings(school)
    assert _outcome(admin_engine, guardian, "fee_reminder") == ("sent", None)
