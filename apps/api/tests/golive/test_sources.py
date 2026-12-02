"""Go-live checklist step sources, one by one (FR-ONB-004..FR-ONB-013; no database).

Each source reads counts through the owning module's ``service.py``; here those functions are
replaced by fixed numbers so the done / to-do rule of every step is pinned on its own.
"""

from __future__ import annotations

import datetime as dt
import uuid
from types import SimpleNamespace
from typing import Any

import pytest

from app.authz.context import Scopes, UserContext
from app.certificates import service as certificates
from app.dq import service as dq
from app.fees import service as fees
from app.golive import service
from app.golive.config import StepConfig, load_config
from app.identity import service as identity
from app.knowledge import service as knowledge
from app.messaging import service as messaging
from app.privacy import service as privacy
from app.staff import service as staff
from app.staff.schemas import StaffCounts
from app.students import service as students
from app.tenancy import service as tenancy

TODAY = dt.date(2026, 11, 16)
DB: Any = object()  # sources never touch the session themselves


def _step(key: str) -> StepConfig:
    return next(s for s in load_config().steps if s.key == key)


def _year(**kw: Any) -> Any:
    return SimpleNamespace(
        id=uuid.uuid4(),
        starts_on=kw.get("starts_on", dt.date(2026, 6, 1)),
        ends_on=kw.get("ends_on", dt.date(2027, 3, 31)),
    )


def _sections(*teachers: uuid.UUID | None) -> list[Any]:
    return [SimpleNamespace(class_teacher_membership_id=t) for t in teachers]


def test_FR_ONB_004_structure_needs_a_current_year_classes_and_sections(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    t = tenancy
    monkeypatch.setattr(t, "get_current_academic_year", lambda s: None)
    monkeypatch.setattr(t, "list_classes", lambda s, include_archived: [1, 2])
    monkeypatch.setattr(t, "list_sections", lambda s, **kw: _sections(None))
    out = service.structure_source(DB, _step("structure"), TODAY)
    assert out.counts == {"current_year": 0, "classes": 2, "sections": 0}
    assert out.done is False
    monkeypatch.setattr(t, "get_current_academic_year", lambda s: _year())
    out = service.structure_source(DB, _step("structure"), TODAY)
    assert out.counts == {"current_year": 1, "classes": 2, "sections": 1}
    assert out.done is True
    monkeypatch.setattr(t, "list_classes", lambda s, include_archived: [])
    assert service.structure_source(DB, _step("structure"), TODAY).done is False


def test_FR_ONB_005_students_done_from_the_threshold(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(students, "live_student_count", lambda s: 0)
    out = service.students_source(DB, _step("students"), TODAY)
    assert (out.counts, out.done) == ({"students": 0}, False)
    monkeypatch.setattr(students, "live_student_count", lambda s: 1)
    assert service.students_source(DB, _step("students"), TODAY).done is True


@pytest.mark.parametrize(
    ("checked", "blockers", "warnings", "done"),
    [(False, 0, 0, False), (True, 2, 5, False), (True, 0, 7, True)],
)
def test_FR_ONB_007_register_needs_a_check_run_and_no_open_blocker(
    monkeypatch: pytest.MonkeyPatch, checked: bool, blockers: int, warnings: int, done: bool
) -> None:
    found = dq.CheckProgress(checked=checked, blockers=blockers, warnings=warnings)
    monkeypatch.setattr(dq, "check_progress", lambda s: found)
    out = service.register_source(DB, _step("register"), TODAY)
    assert out.counts == {"checked": int(checked), "blockers": blockers, "warnings": warnings}
    assert out.done is done


@pytest.mark.parametrize(
    ("active", "without_role", "done"), [(1, 0, False), (3, 1, False), (2, 0, True)]
)
def test_FR_ONB_006_staff_need_a_colleague_and_every_member_a_role(
    monkeypatch: pytest.MonkeyPatch, active: int, without_role: int, done: bool
) -> None:
    found = identity.StaffCounts(active=active, invited=4, without_role=without_role)
    monkeypatch.setattr(identity, "staff_counts", lambda s: found)
    out = service.staff_source(DB, _step("staff"), TODAY)
    assert out.counts == {"active": active, "invited": 4, "without_role": without_role}
    assert out.done is done


def test_FR_ONB_007_every_section_of_the_current_year_has_a_class_teacher(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    t = tenancy
    teacher, gone = uuid.uuid4(), uuid.uuid4()
    monkeypatch.setattr(
        identity, "active_members", lambda s: [SimpleNamespace(membership_id=teacher)]
    )
    monkeypatch.setattr(t, "get_current_academic_year", lambda s: _year())
    monkeypatch.setattr(t, "list_sections", lambda s, **kw: _sections(teacher, None))
    out = service.class_teachers_source(DB, _step("class_teachers"), TODAY)
    assert (out.counts, out.done) == ({"sections": 2, "with_class_teacher": 1}, False)
    monkeypatch.setattr(t, "list_sections", lambda s, **kw: _sections(teacher))
    assert service.class_teachers_source(DB, _step("class_teachers"), TODAY).done is True
    # Q1: a class teacher who is no longer an active member does not count.
    monkeypatch.setattr(t, "list_sections", lambda s, **kw: _sections(teacher, gone))
    out = service.class_teachers_source(DB, _step("class_teachers"), TODAY)
    assert (out.counts, out.done) == ({"sections": 2, "with_class_teacher": 1}, False)
    # No sections at all is not "every section has one".
    monkeypatch.setattr(t, "list_sections", lambda s, **kw: [])
    assert service.class_teachers_source(DB, _step("class_teachers"), TODAY).done is False


@pytest.mark.parametrize(
    "case",
    [
        (False, 10, 9, 90, False),
        (True, 10, 4, 40, False),
        (True, 10, 5, 50, True),
        (True, 0, 0, 0, False),
        (True, 3, 2, 66, True),
    ],
)
def test_FR_ONB_008_whatsapp_connected_and_the_opt_in_share(
    monkeypatch: pytest.MonkeyPatch, case: tuple[bool, int, int, int, bool]
) -> None:
    connected, phones, opted, percent, done = case
    share = messaging.OptinShare(
        available=True, connected=connected, guardians_with_phone=phones, opted_in=opted
    )
    monkeypatch.setattr(messaging, "optin_share", lambda s: share)
    out = service.whatsapp_source(DB, _step("whatsapp"), TODAY)
    assert out.counts == {
        "connected": int(connected),
        "guardians_with_phone": phones,
        "opted_in": opted,
        "share_percent": percent,
    }
    assert out.done is done


@pytest.mark.parametrize(("heads", "plans", "done"), [(0, 0, False), (3, 0, False), (3, 2, True)])
def test_FR_ONB_009_fees_need_heads_and_an_active_plan(
    monkeypatch: pytest.MonkeyPatch, heads: int, plans: int, done: bool
) -> None:
    monkeypatch.setattr(fees, "setup_counts", lambda s: (heads, plans))
    out = service.fees_source(DB, _step("fees"), TODAY)
    assert (out.counts, out.done) == ({"heads": heads, "active_plans": plans}, done)


def test_FR_ONB_010_certificates_need_the_letterhead_and_a_current_year(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    t = tenancy
    head = SimpleNamespace(address_en="1 Main Road", affiliation="", place="Guntur")
    monkeypatch.setattr(
        t, "session_settings", lambda s: SimpleNamespace(certificate_letterhead=head)
    )
    monkeypatch.setattr(t, "get_current_academic_year", lambda s: _year())
    seen: list[tuple[dt.datetime, dt.datetime]] = []

    def issued(s: Any, start: dt.datetime, end: dt.datetime) -> int:
        seen.append((start, end))
        return 4

    monkeypatch.setattr(certificates, "issued_count", issued)
    out = service.certificates_source(DB, _step("certificates"), TODAY)
    assert out.counts == {
        "letterhead_filled": 2,
        "letterhead_fields": 3,
        "current_year": 1,
        "issued_this_year": 4,
    }
    assert out.done is False
    # The year runs from its first day to today (IST), not into the future.
    assert seen[0][0].date() == dt.date(2026, 6, 1)
    assert seen[0][1].date() == TODAY + dt.timedelta(days=1)
    head = SimpleNamespace(address_en="1 Main Road", affiliation="Recognised", place="Guntur")
    monkeypatch.setattr(
        t, "session_settings", lambda s: SimpleNamespace(certificate_letterhead=head)
    )
    assert service.certificates_source(DB, _step("certificates"), TODAY).done is True
    monkeypatch.setattr(t, "get_current_academic_year", lambda s: None)
    out = service.certificates_source(DB, _step("certificates"), TODAY)
    assert (out.counts["current_year"], out.counts["issued_this_year"], out.done) == (0, 0, False)


@pytest.mark.parametrize(
    ("done", "applicable", "result"), [(0, 0, False), (3, 7, False), (7, 7, True)]
)
def test_FR_ONB_011_dpdp_readiness_all_applicable_items_done(
    monkeypatch: pytest.MonkeyPatch, done: int, applicable: int, result: bool
) -> None:
    monkeypatch.setattr(privacy, "readiness_progress", lambda s: (done, applicable))
    out = service.dpdp_source(DB, _step("dpdp"), TODAY)
    assert (out.counts, out.done) == ({"done": done, "applicable": applicable}, result)


def test_FR_ONB_012_calendar_windows_in_the_horizon_are_confirmed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[tuple[dt.date, int]] = []

    def review(s: Any, today: dt.date, horizon: int) -> dq.CalendarReview:
        asked.append((today, horizon))
        return dq.CalendarReview(upcoming=3, confirmed=2)

    monkeypatch.setattr(dq, "calendar_review", review)
    out = service.calendar_source(DB, _step("calendar"), TODAY)
    assert (out.counts, out.done) == ({"upcoming": 3, "confirmed": 2}, False)
    assert asked == [(TODAY, 60)]
    monkeypatch.setattr(
        dq, "calendar_review", lambda s, t, h: dq.CalendarReview(upcoming=0, confirmed=0)
    )
    assert service.calendar_source(DB, _step("calendar"), TODAY).done is True


@pytest.mark.parametrize(("indexed", "done"), [(0, False), (2, False), (3, True)])
def test_FR_ONB_013_documents_ask_can_search(
    monkeypatch: pytest.MonkeyPatch, indexed: int, done: bool
) -> None:
    monkeypatch.setattr(knowledge, "indexed_document_count", lambda s: indexed)
    out = service.documents_source(DB, _step("documents"), TODAY)
    assert (out.counts, out.done) == ({"indexed": indexed}, done)


def _staff_counts(working: int, teaching: int, *, enabled: bool = True) -> Any:
    return StaffCounts(
        enabled=enabled,
        working=working,
        by_category={"teaching": teaching, "transport": working - teaching} if working else {},
        teaching_by_professional_qualification={},
        teaching_by_academic_qualification={},
        working_with_children=working,
        without_clear_checks=working,
    )


@pytest.mark.parametrize(
    ("working", "teaching", "done"), [(0, 0, False), (1, 0, True), (5, 3, True)]
)
def test_FR_ONB_031_staff_register_needs_people_working_on_it(
    monkeypatch: pytest.MonkeyPatch, working: int, teaching: int, done: bool
) -> None:
    """F13 (ADR-0067): counts only, through ``staff.service.staff_counts``; the safety count
    (verification status, ``staff.safety.read``) never leaves the register."""
    found = _staff_counts(working, teaching)
    monkeypatch.setattr(staff, "staff_counts", lambda s: found)
    out = service.staff_register_source(DB, _step("staff_register"), TODAY)
    assert out.counts == {"working": working, "teaching": teaching}
    assert out.done is done


def test_FR_ONB_031_staff_register_switch_is_the_schools(monkeypatch: pytest.MonkeyPatch) -> None:
    for on in (True, False):
        monkeypatch.setattr(staff, "enabled", lambda s, on=on: on)
        assert service.switch_on(DB, _ctx(), "staff") is on


def _ctx(*permissions: str) -> UserContext:
    return UserContext(
        user_id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
        membership_id=uuid.uuid4(),
        roles=frozenset({"test"}),
        permissions=frozenset(permissions),
        scopes=Scopes(school=True),
        mfa=True,
        auth_time=None,
    )


def test_FR_ONB_002_restricted_and_not_applicable_steps_take_no_counts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    called: list[str] = []

    def source(key: str) -> service.Source:
        def take(s: Any, step: StepConfig, today: dt.date) -> service.StepCounts:
            called.append(key)
            return service.StepCounts({"n": 1}, True)

        return take

    fake = {key: source(key) for key in service.SOURCES}
    monkeypatch.setattr(service, "SOURCES", fake)
    monkeypatch.setattr(service, "switch_on", lambda s, ctx, switch: switch != "fees")
    monkeypatch.setattr(service, "opened", lambda s, ctx, switch: True)
    out = service.checklist(DB, _ctx("tenant.structure.manage", "student.read_basic"), today=TODAY)
    by_key = {s.key: s for s in out.steps}
    assert by_key["fees"].status == "not_applicable"
    assert by_key["fees"].counts == {}
    assert by_key["structure"].status == "done"
    assert by_key["students"].status == "done"
    assert by_key["register"].status == "restricted"
    assert by_key["register"].counts == {}
    assert sorted(called) == ["class_teachers", "structure", "students"]
    assert (out.done, out.todo, out.not_applicable) == (3, 0, 1)
    assert out.restricted == len(out.steps) - 4
    assert out.complete is False
    assert [s.key for s in out.steps] == [s.key for s in load_config().steps]
