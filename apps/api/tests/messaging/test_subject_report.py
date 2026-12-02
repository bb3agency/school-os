"""Data-principal access report and erasure: the WhatsApp messaging contribution (R3-1A;
FR-DPDP-009, FR-DPDP-012..014, ADR-0048 decisions 6 and 8, PRV-031, PRV-032; ADR-0043).
Synthetic school A of the shared world; guardians with synthetic mobiles (90xxxxxxxx)."""

from __future__ import annotations

import datetime as dt
import sys
import uuid
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
import yaml
from sqlalchemy import Engine

from app.core import holds
from app.core.db import tenant_session
from app.core.ids import new_id
from app.core.subjects import ErasureOutcome, ReportSection, Subject
from app.messaging import repository as repo
from app.messaging import service
from app.messaging.models import AbsenceReply
from app.students import service as students

pytestmark = pytest.mark.db
M = sys.modules["sos_test_messaging_support"]
TODAY = dt.datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat()
CHILD = "Synthetica"


def _classes() -> set[str]:
    path = Path(service.__file__).parents[1] / "privacy" / "subjects.yaml"
    raw = yaml.safe_load(path.read_text("utf-8"))
    return set(raw["contributors"]["messaging"]["classes"])


def _queue(school: Any, student: uuid.UUID, guardian: uuid.UUID) -> uuid.UUID:
    with tenant_session(school.tenant_id) as db:
        queued = service.queue_message(
            db,
            purpose="absence_alert",
            guardian_id=guardian,
            student_id=student,
            source_type="attendance_day",
            source_id=uuid.uuid4(),
            dedupe_key=TODAY,
            variables={
                "school_name": "Synthetic Model School",
                "child_first_name": CHILD,
                "date": TODAY,
            },
        )
    assert queued is not None
    return queued.message_id


def _stop_from(school: Any, guardian: uuid.UUID) -> None:
    """A synthetic inbound STOP from the guardian's number (kind and time only)."""
    with tenant_session(school.tenant_id) as db:
        phone = students.guardian_phone_index(db, guardian)
        assert phone is not None
        repo.insert_inbound(
            db,
            id=new_id(),
            phone_bidx=phone.digest,
            phone_key_version=phone.key_version,
            kind="stop",
            received_at=dt.datetime.now(dt.UTC),
        )


def _reply(school: Any, message: uuid.UUID, student: uuid.UUID, guardian: uuid.UUID) -> None:
    """FP-09: a synthetic quick reply to the absence message (a code only)."""
    now = dt.datetime.now(dt.UTC)
    with tenant_session(school.tenant_id) as db:
        db.add(
            AbsenceReply(
                id=new_id(),
                tenant_id=school.tenant_id,
                message_id=message,
                student_id=student,
                guardian_id=guardian,
                section_id=None,
                absent_on=dt.date.fromisoformat(TODAY),
                reply_code="on_leave",
                first_replied_at=now,
                replied_at=now,
            )
        )


def _seed(world: Any, api: Any) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    """A student and guardian opted in to notices and attendance, with one message each way.
    Returns (student, guardian, message)."""
    student, guardian, _ = M.guardian(world.a)
    for category in ("notices", "attendance"):
        res = M.opt_in(api, world.person("office_staff"), guardian, category)
        assert res.status_code == 201, res.text
    message = _queue(world.a, student, guardian)
    return student, guardian, message


def _report(school: Any, subject: Subject) -> list[ReportSection]:
    with tenant_session(school.tenant_id, school.people["owner"].user_id) as db:
        return service.subject_report(db, subject)


def _erase(
    school: Any, subject: Subject, keys: set[str], *, dry_run: bool, user: bool = True
) -> list[ErasureOutcome]:
    who = school.people["principal"].user_id if user else None
    with tenant_session(school.tenant_id, who) as db:
        return service.erase_for_subject(db, subject, keys, dry_run=dry_run)


def _vars_held(admin: Engine, message_id: uuid.UUID) -> bool:
    found = M.rows(
        admin,
        "SELECT vars_ciphertext IS NOT NULL AS held FROM msg.messages WHERE id = :m",
        m=message_id,
    )
    return bool(found[0]["held"])


def _current(admin: Engine, guardian: uuid.UUID) -> dict[str, str]:
    rows = M.rows(
        admin,
        "SELECT DISTINCT ON (category) category, status FROM msg.optins "
        "WHERE guardian_id = :g ORDER BY category, seq DESC",
        g=guardian,
    )
    return {r["category"]: r["status"] for r in rows}


def test_FR_DPDP_009_messaging_guardian_report_has_optins_messages_and_reply_kinds(
    world: Any, api: Any
) -> None:
    student, guardian, message = _seed(world, api)
    _, other_guardian, _ = _seed(world, api)
    _stop_from(world.a, guardian)
    _reply(world.a, message, student, guardian)

    sections = _report(world.a, Subject("guardian", guardian))

    # FP-06: the number change section appears only for a guardian with a slip or request;
    # the join slips section (D101) only for a guardian a join slip was printed for.
    assert {s.class_key for s in sections} == _classes() - {"contact_changes", "message_join_codes"}
    by_key = {s.class_key: s for s in sections}
    optins = by_key["message_optins"]
    assert optins.columns == ("Category", "Decision", "Decided on", "How")
    assert {(r[0], r[1], r[3]) for r in optins.rows} == {
        ("Notices", "Opted in", "In person at the school"),
        ("Attendance", "Opted in", "In person at the school"),
    }
    messages = by_key["messages"]
    assert len(messages.rows) == 1
    assert messages.rows[0][0] == "Absence alert"
    assert messages.rows[0][2] == "Queued"
    assert by_key["message_inbound"].rows == (("STOP", "1"),)
    answers = by_key["message_replies"]  # FP-09 (FR-MSG-073): the tapped answer only
    assert answers.columns == ("Absence date", "Answer", "Answered on")
    assert [r[1] for r in answers.rows] == ["On leave, the school knows (the school checks)"]
    rendered = repr(sections)
    assert CHILD not in rendered  # the variables are never shown
    assert str(other_guardian) not in rendered
    assert str(student) not in rendered


def test_FR_DPDP_009_messaging_student_report_lists_messages_about_the_student(
    world: Any, api: Any
) -> None:
    student, _, _ = _seed(world, api)
    other, _, _ = _seed(world, api)

    sections = _report(world.a, Subject("student", student))

    assert [s.class_key for s in sections] == ["messages"]
    assert len(sections[0].rows) == 1
    assert CHILD not in repr(sections)
    assert len(_report(world.a, Subject("student", other))[0].rows) == 1


def test_FR_DPDP_009_messaging_report_is_empty_for_unknown_or_members(world: Any) -> None:
    assert _report(world.a, Subject("guardian", uuid.uuid4())) == []
    assert _report(world.a, Subject("student", uuid.uuid4())) == []
    assert _report(world.a, Subject("member", world.person("principal").membership_id)) == []


def test_FR_MSG_073_absence_replies_in_the_student_report_and_erased(
    world: Any, api: Any, admin_engine: Engine
) -> None:
    student, guardian, message = _seed(world, api)
    _reply(world.a, message, student, guardian)

    sections = _report(world.a, Subject("student", student))
    assert [s.class_key for s in sections] == ["messages", "message_replies"]

    keys = {"message_replies"}
    dry = _erase(world.a, Subject("student", student), keys, dry_run=True)
    assert {o.class_key: o.count for o in dry} == {"message_replies": 1}
    done = _erase(world.a, Subject("student", student), keys, dry_run=False)
    assert {o.class_key: o.count for o in done} == {"message_replies": 1}
    left = M.rows(
        admin_engine,
        "SELECT count(*) AS n FROM msg.absence_replies WHERE message_id = :m",
        m=message,
    )
    assert left[0]["n"] == 0
    assert _vars_held(admin_engine, message)  # the message itself is another class


def test_FR_DPDP_013_messaging_dry_run_counts_and_changes_nothing(
    world: Any, api: Any, admin_engine: Engine
) -> None:
    _, guardian, message = _seed(world, api)

    out = _erase(
        world.a, Subject("guardian", guardian), {"messages", "message_optins"}, dry_run=True
    )

    assert {o.class_key: o.count for o in out} == {"message_optins": 2, "messages": 1}
    assert _vars_held(admin_engine, message)
    assert _current(admin_engine, guardian) == {"notices": "opted_in", "attendance": "opted_in"}


def test_FR_DPDP_013_messaging_guardian_erasure_opts_out_and_erases_variables(
    world: Any, api: Any, admin_engine: Engine
) -> None:
    _, guardian, message = _seed(world, api)
    _, other_guardian, other_message = _seed(world, api)

    out = _erase(
        world.a,
        Subject("guardian", guardian),
        {"messages", "message_optins", "message_inbound", "documents"},
        dry_run=False,
    )

    assert {o.class_key: o.count for o in out} == {"message_optins": 2, "messages": 1}
    assert not _vars_held(admin_engine, message)
    assert _current(admin_engine, guardian) == {"notices": "opted_out", "attendance": "opted_out"}
    events = M.rows(
        admin_engine,
        "SELECT summary FROM audit.events WHERE tenant_id = :t AND resource_id = :g "
        "AND action = 'messaging.optin.recorded' AND summary->>'reason' = 'privacy_request'",
        t=world.a.tenant_id,
        g=guardian,
    )
    assert {e["summary"]["method"] for e in events} == {"staff_recorded_stop"}
    assert len(events) == 2
    erased = M.rows(
        admin_engine,
        "SELECT summary FROM audit.events WHERE tenant_id = :t AND resource_id = :g "
        "AND action = 'messaging.message_vars.erased'",
        t=world.a.tenant_id,
        g=guardian,
    )
    assert [e["summary"]["messages"] for e in erased] == [1]
    # The other family is untouched.
    assert _vars_held(admin_engine, other_message)
    assert _current(admin_engine, other_guardian) == {
        "notices": "opted_in",
        "attendance": "opted_in",
    }
    # A second run has nothing left to change.
    again = _erase(
        world.a, Subject("guardian", guardian), {"messages", "message_optins"}, dry_run=True
    )
    assert {o.class_key: o.count for o in again} == {"message_optins": 0, "messages": 0}


def test_FR_DPDP_013_messaging_student_erasure_erases_only_that_students_variables(
    world: Any, api: Any, admin_engine: Engine
) -> None:
    student, guardian, message = _seed(world, api)
    _, _, other_message = _seed(world, api)

    out = _erase(
        world.a, Subject("student", student), {"messages", "message_optins"}, dry_run=False
    )

    assert [(o.class_key, o.count) for o in out] == [("messages", 1)]
    assert not _vars_held(admin_engine, message)
    assert _vars_held(admin_engine, other_message)
    assert _current(admin_engine, guardian) == {"notices": "opted_in", "attendance": "opted_in"}


def test_FR_DPDP_013_messaging_optout_without_staff_member_is_a_manual_step(
    world: Any, api: Any, admin_engine: Engine
) -> None:
    _, guardian, _ = _seed(world, api)

    out = _erase(
        world.a, Subject("guardian", guardian), {"message_optins"}, dry_run=False, user=False
    )

    assert len(out) == 1
    assert out[0].count == 0
    assert out[0].manual_steps
    assert _current(admin_engine, guardian) == {"notices": "opted_in", "attendance": "opted_in"}
    assert _erase(world.a, Subject("member", guardian), {"messages"}, dry_run=True) == []


# --- F14 (lead decision D101): join slips are about one guardian -----------------------------


def _join_code(
    school: Any, guardian: uuid.UUID, *, days: int = 30, used: bool = False
) -> uuid.UUID:
    """A printed join-slip code for the guardian (only a synthetic hash is stored)."""
    now = dt.datetime.now(dt.UTC)
    with tenant_session(school.tenant_id) as db:
        row = repo.insert_join_code(
            db,
            id=new_id(),
            code_hash=uuid.uuid4().bytes * 2,
            guardian_id=guardian,
            categories=["notices", "fees"],
            expires_at=now + dt.timedelta(days=days),
            created_by=None,
            created_at=now + dt.timedelta(days=min(days, 0) - 30),
        )
        if used:
            repo.mark_join_code_used(db, row.id, now)
        return row.id


def _codes_left(admin: Engine, guardian: uuid.UUID) -> int:
    found = M.rows(
        admin, "SELECT count(*) AS n FROM msg.join_codes WHERE guardian_id = :g", g=guardian
    )
    return int(found[0]["n"])


def test_FR_DPDP_009_join_slips_printed_for_a_guardian_are_in_their_report(world: Any) -> None:
    _, guardian, _ = M.guardian(world.a)
    _, other, _ = M.guardian(world.a)
    _join_code(world.a, guardian, used=True)
    _join_code(world.a, guardian)
    _join_code(world.a, other)

    sections = _report(world.a, Subject("guardian", guardian))

    (slips,) = [s for s in sections if s.class_key == "message_join_codes"]
    assert slips.title == "WhatsApp join slips printed for you"
    assert slips.columns == ("Printed on", "Categories", "Valid until", "Used on")
    assert len(slips.rows) == 2
    assert {r[1] for r in slips.rows} == {"Notices, Fees"}
    assert sorted(r[3] == "" for r in slips.rows) == [False, True]
    assert "message_join_codes" in _classes()
    assert str(other) not in repr(sections)
    # A staff member holds no join slips.
    member = world.person("principal").membership_id
    assert all(
        s.class_key != "message_join_codes" for s in _report(world.a, Subject("member", member))
    )


def test_FR_DPDP_013_erasure_deletes_the_guardians_join_slips_only(
    world: Any, admin_engine: Engine
) -> None:
    _, guardian, _ = M.guardian(world.a)
    _, other, _ = M.guardian(world.a)
    _join_code(world.a, guardian)
    _join_code(world.a, guardian, used=True)
    _join_code(world.a, other)
    keys = {"message_join_codes"}

    dry = _erase(world.a, Subject("guardian", guardian), keys, dry_run=True)
    assert {o.class_key: o.count for o in dry} == {"message_join_codes": 2}
    assert _codes_left(admin_engine, guardian) == 2

    done = _erase(world.a, Subject("guardian", guardian), keys, dry_run=False)
    assert {o.class_key: o.count for o in done} == {"message_join_codes": 2}
    assert _codes_left(admin_engine, guardian) == 0
    assert _codes_left(admin_engine, other) == 1
    erased = M.rows(
        admin_engine,
        "SELECT summary FROM audit.events WHERE tenant_id = :t AND resource_id = :g "
        "AND action = 'messaging.join_codes.erased'",
        t=world.a.tenant_id,
        g=guardian,
    )
    assert [e["summary"]["codes"] for e in erased] == [2]
    assert _erase(world.a, Subject("student", guardian), keys, dry_run=True) == []


def test_FR_DPDP_043_messaging_purge_keeps_held_join_slips_and_contact_changes(
    world: Any, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A legal hold on the record class keeps expired join slips and old change-of-number slips
    (ADR-0059); without a hold the daily purge deletes them."""
    from app.core import holds as core_holds

    _, guardian, _ = M.guardian(world.a)
    _join_code(world.a, guardian, days=-60)  # expired 60 days ago: past the 30 days kept
    asked: list[tuple[str, str]] = []
    real = core_holds.check

    def held(session: Any, *, job: str, record_class: str) -> core_holds.HoldScope:
        asked.append((job, record_class))
        if record_class in ("message_join_codes", "contact_changes"):
            return core_holds.HoldScope(whole_class=True)
        return real(session, job=job, record_class=record_class)

    monkeypatch.setattr(core_holds, "check", held)
    out = service.purge_expired(world.a.tenant_id)
    assert out.get("join_codes", 0) == 0
    assert _codes_left(admin_engine, guardian) == 1
    assert ("messaging.purge_expired.join_codes", "message_join_codes") in asked
    assert ("messaging.purge_expired.contact_changes", "contact_changes") in asked

    monkeypatch.setattr(core_holds, "check", lambda _s, **_kw: core_holds.HoldScope())
    service.purge_expired(world.a.tenant_id)
    assert _codes_left(admin_engine, guardian) == 0


def test_FR_DPDP_081_a_guardians_erasure_keeps_messages_about_a_held_child(
    world: Any, api: Any, admin_engine: Engine
) -> None:
    """A hold on one child keeps that child's message variables and absence answers when the
    guardian's own data is erased; the rows about the other child go (ADR-0059, D107)."""
    held, guardian, about_held = _seed(world, api)
    free, _, _ = M.guardian(world.a)
    about_free = _queue(world.a, free, guardian)
    _reply(world.a, about_held, held, guardian)
    _reply(world.a, about_free, free, guardian)
    subject = Subject("guardian", guardian)
    keys = {"messages", "message_replies"}
    expected = {"messages": (1, 1), "message_replies": (1, 1)}
    before = holds.provider()
    scope = holds.HoldScope(student_ids=frozenset({held}))
    holds.register_provider(lambda _session, _class: scope)
    try:
        dry = _erase(world.a, subject, keys, dry_run=True)
        done = _erase(world.a, subject, keys, dry_run=False)
    finally:
        holds.unregister_provider()
        if before is not None:
            holds.register_provider(before)
    assert {o.class_key: (o.count, o.held) for o in dry} == expected
    assert {o.class_key: (o.count, o.held) for o in done} == expected
    assert _vars_held(admin_engine, about_held)
    assert not _vars_held(admin_engine, about_free)
    left = M.rows(
        admin_engine,
        "SELECT student_id FROM msg.absence_replies WHERE guardian_id = :g",
        g=guardian,
    )
    assert [r["student_id"] for r in left] == [held]
