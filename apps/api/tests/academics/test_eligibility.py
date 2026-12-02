"""Board attendance eligibility (CBSE 75%) and the condonation register (FT-07;
FR-ATT-036..FR-ATT-060; US-4201..US-4205; invariants 1, 3, 4, 5, 6, 7, 11, 14). Synthetic schools
from ``tests/insights/support.py``, built for this module.
"""

from __future__ import annotations

import datetime as dt
import sys
import uuid
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError, ProgrammingError

from app.academics import calendar_service, eligibility
from app.academics import service as academics
from app.academics.eligibility_config import assess, load_rules, window_for
from app.academics.eligibility_schemas import (
    CondonationIn,
    CondonationRecommendIn,
    CondonationStatusIn,
    CondonationUpdate,
    EligibilitySettingsIn,
)
from app.academics.schemas import CalendarPatternIn
from app.core.db import tenant_session
from app.core.errors import Conflict, NotFound, PreconditionFailed, ValidationFailed
from app.core.redaction import verhoeff_check_digit
from app.core.subjects import Subject
from app.dq import calendar as portal_calendar
from app.students import service as students
from app.students.schemas import EnrollmentIn

# One school's story told in order (each test goes on from the last): `make test-order` moves the
# module, not its tests.
pytestmark = [pytest.mark.db, pytest.mark.random_order(disabled=True)]

S = sys.modules["sos_test_insights_support"]
APP = Path(eligibility.__file__).resolve().parents[1]

TODAY = dt.date(2026, 11, 13)  # a Friday
WINDOW = (dt.date(2026, 11, 2), dt.date(2026, 11, 27))  # 20 working days (Mon-Fri)
COUNTED = [dt.date(2026, 11, d) for d in (2, 3, 4, 5, 6, 9, 10, 11, 12, 13)]


def _aadhaar() -> str:
    base = "23456789012"
    return base + verhoeff_check_digit(base)


# --- the rule and the computation (pure) ----------------------------------------------------------


def test_FR_ATT_036_rule_ships_unverified_with_sources_and_the_board_classes() -> None:
    rules = load_rules()
    cbse = rules.boards["CBSE"]
    assert cbse.verified is False
    assert cbse.threshold_percent == 75
    assert cbse.classes == ("X", "XII")
    assert set(cbse.optional_classes) == {"IX", "XI"}
    assert all(s.startswith("https://") for s in cbse.sources)
    assert set(rules.attended_statuses) == {"present", "late"}
    medical = rules.reason("medical")
    assert medical is not None
    assert medical.sensitive is True
    assert {r.key for r in rules.reasons} == {"medical", "sports", "other_serious"}


def test_FR_ATT_037_default_window_runs_to_1_january_inside_the_year() -> None:
    cbse = load_rules().boards["CBSE"]
    assert window_for(cbse, dt.date(2026, 6, 1), dt.date(2027, 3, 31)) == (
        dt.date(2026, 6, 1),
        dt.date(2027, 1, 1),
    )
    # A year that ends before 1 January keeps its own end.
    assert window_for(cbse, dt.date(2026, 6, 1), dt.date(2026, 12, 20)) == (
        dt.date(2026, 6, 1),
        dt.date(2026, 12, 20),
    )


@pytest.mark.parametrize(
    ("attended", "counted", "window", "status", "needed"),
    [
        (10, 10, 20, "eligible", 5),
        (8, 10, 20, "eligible", 7),  # 80%: exactly threshold + margin
        (79, 100, 100, "watch", 0),
        (75, 100, 100, "watch", 0),  # at the threshold counts as reaching it
        (7, 10, 20, "at_risk", 8),
        (2, 10, 20, "short", 13),
        (74, 100, 100, "short", 1),  # after the cut-off nothing can be recovered
        (0, 0, 20, "no_data", None),
    ],
)
def test_FR_ATT_041_status_projection_and_days_needed(
    attended: int, counted: int, window: int, status: str, needed: int | None
) -> None:
    got = assess(
        attended=attended,
        counted_days=counted,
        window_days=window,
        threshold=75,
        relaxation=25,
        margin=5,
    )
    assert got.status == status
    assert got.days_needed == needed


def test_FR_ATT_041_without_a_calendar_nothing_is_projected_and_short_is_never_given() -> None:
    got = assess(
        attended=1, counted_days=10, window_days=None, threshold=75, relaxation=25, margin=5
    )
    assert got.status == "at_risk"
    assert got.max_percent is None
    assert got.days_needed is None
    assert got.shortfall_points == 65.0


def test_FR_ATT_042_beyond_relaxation_flags_what_the_board_is_reported_not_to_condone() -> None:
    got = assess(attended=0, counted_days=15, window_days=20, threshold=75, relaxation=25, margin=5)
    assert got.status == "short"
    assert got.max_percent == 25.0
    assert got.beyond_relaxation is True


def test_FR_ATT_056_portal_calendar_reminds_before_the_shortage_deadline() -> None:
    event = portal_calendar.load_calendar().by_key()["cbse_attendance_shortage_2027"]
    assert event.portal == "cbse"
    assert event.boards == ("CBSE",)
    assert event.classes == ("X", "XII")
    assert event.verified is False
    assert event.closes_on == dt.date(2027, 1, 7)
    assert event.closes_approximate is True
    assert 7 in event.lead_days


def test_FR_ATT_057_information_only_no_other_module_reads_eligibility() -> None:
    """Invariant 14 and owner decision D16: nothing outside the academics module (and the app
    wiring) reads the eligibility service or its tables, so no admit card, exam, certificate or
    early-warning score can depend on it."""
    offenders = []
    for path in APP.rglob("*.py"):
        rel = path.relative_to(APP).as_posix()
        if rel.startswith("academics/") or rel == "main.py":
            continue
        source = path.read_text("utf-8")
        if rel == "documents/repository.py":
            # The one allowed mention: the DPDP student-document link catalog (FR-DPDP-009) names
            # the condonation evidence link so a subject report and erasure find the document. It
            # joins links only and never reads eligibility.
            source = source.replace(
                '("sis.attendance_condonations", "document_id", "student_id"),', "", 1
            )
            # ... and who made such a link (LINK_AUTHORS of the same catalog, FR-IAM-038).
            source = source.replace(
                '"sis.attendance_condonations": ("created_by", "updated_by"),', "", 1
            )
        if (
            "academics.eligibility" in source
            or "attendance_condonations" in source
            or "attendance_eligibility_settings" in source
        ):
            offenders.append(rel)
    assert offenders == []


# --- the schools ----------------------------------------------------------------------------------


def _boards(admin: Engine, tenant_id: uuid.UUID, boards: list[str]) -> None:
    with admin.begin() as c:
        c.execute(
            text("UPDATE core.tenants SET boards = :b WHERE id = :t"), {"b": boards, "t": tenant_id}
        )


def _student(school: Any, key: str, section_key: str, roll: str) -> uuid.UUID:
    sid: uuid.UUID = S.SW.create(
        school, name=f"Synthetica {key.upper()} Rao", section_key=None, admission_no=f"SYN-{key}"
    )
    with tenant_session(school.tenant_id, school.people["owner"].user_id) as db:
        students.enrol(
            db,
            S.SW.admin_ctx(school),
            sid,
            EnrollmentIn(section_id=school.ids[section_key], roll_no=roll),
        )
    school.ids[key] = sid
    return sid


def _record(school: Any, rows: dict[str, list[str]]) -> None:
    S.record(school, "section_10a", {school.ids[k]: v for k, v in rows.items()}, COUNTED)


@pytest.fixture(autouse=True)
def _today(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(eligibility, "today_ist", lambda: TODAY)


@pytest.fixture(scope="module")
def cbse(world: Any, admin_engine: Engine) -> Any:
    """A CBSE school with a calendar (Saturday and Sunday off), a window of 2..27 November and
    four Class X students with 10, 7, 2 and 0 attended days of the 10 counted."""
    s = S.insights_school(admin_engine, S.W.FIXED_YEAR)
    _boards(admin_engine, s.tenant_id, ["CBSE"])
    principal = S.principal_ctx(s)
    with tenant_session(s.tenant_id, principal.user_id) as db:
        calendar_service.set_pattern(
            db, principal, s.ids["year"], CalendarPatternIn(weekly_off=[5, 6], saturdays_off=[])
        )
        eligibility.set_settings(
            db,
            principal,
            s.ids["year"],
            EligibilitySettingsIn(starts_on=WINDOW[0], ends_on=WINDOW[1], class_codes=["X", "XII"]),
            expected_version=0,
        )
    for key, roll in (("x2", "2"), ("x3", "3"), ("x4", "4")):
        _student(s, key, "section_10a", roll)
    _record(
        s,
        {
            "x1": ["present"] * 8 + ["late"] * 2,
            "x2": ["present"] * 7 + ["absent"] * 3,
            "x3": ["present", "present"] + ["absent"] * 6 + ["leave"] * 2,
            "x4": ["absent"] * 10,
        },
    )
    return s


@pytest.fixture(scope="module")
def plain(world: Any, admin_engine: Engine) -> Any:
    """A CBSE school without a calendar (the register's marked days are counted)."""
    s = S.insights_school(admin_engine, S.W.FIXED_YEAR)
    _boards(admin_engine, s.tenant_id, ["CBSE"])
    S.record(
        s, "section_10a", {s.ids["x1"]: ["present", "absent", "absent", "absent"]}, COUNTED[:4]
    )
    return s


def _section(school: Any, *, who: Any | None = None, below_only: bool = False) -> Any:
    actor = who or S.principal_ctx(school)
    with tenant_session(school.tenant_id, actor.user_id) as db:
        return eligibility.section_eligibility(
            db, actor, school.ids["section_10a"], below_only=below_only
        )


def _events(admin: Engine, tenant_id: uuid.UUID, action: str) -> list[dict[str, Any]]:
    with admin.connect() as c:
        return [
            dict(r._mapping)
            for r in c.execute(
                text(
                    "SELECT resource_id, summary FROM audit.events "
                    "WHERE tenant_id = :t AND action = :a ORDER BY seq"
                ),
                {"t": tenant_id, "a": action},
            )
        ]


# --- settings (FR-ATT-037, FR-ATT-038) ------------------------------------------------------------


def test_FR_ATT_037_settings_default_before_the_first_save(plain: Any) -> None:
    actor = S.principal_ctx(plain)
    with tenant_session(plain.tenant_id, actor.user_id) as db:
        got = eligibility.get_settings(db, actor, plain.ids["year"])
    assert got.set_up is False
    assert got.version == 0
    assert (got.starts_on, got.ends_on) == (dt.date(2026, 6, 1), dt.date(2027, 1, 1))
    assert got.class_codes == ["X", "XII"]
    assert got.calendar_set_up is False
    assert got.rule.verified is False
    assert {r.code for r in got.reasons if r.sensitive} == {"medical"}


def test_FR_ATT_038_settings_refusals_and_stale_version(cbse: Any) -> None:
    actor = S.principal_ctx(cbse)

    def save(data: EligibilitySettingsIn, version: int) -> Any:
        with tenant_session(cbse.tenant_id, actor.user_id) as db:
            return eligibility.set_settings(
                db, actor, cbse.ids["year"], data, expected_version=version
            )

    with pytest.raises(ValidationFailed) as bad:
        save(
            EligibilitySettingsIn(
                starts_on=WINDOW[0], ends_on=WINDOW[1], class_codes=["VIII", "X", "XII"]
            ),
            1,
        )
    assert {e["code"] for e in bad.value.errors} == {"class_not_allowed"}
    with pytest.raises(ValidationFailed) as missing:
        save(EligibilitySettingsIn(starts_on=WINDOW[0], ends_on=WINDOW[1], class_codes=["IX"]), 1)
    assert {e["code"] for e in missing.value.errors} == {"board_class_required"}
    with pytest.raises(ValidationFailed) as outside:
        save(
            EligibilitySettingsIn(
                starts_on=dt.date(2026, 5, 1), ends_on=dt.date(2026, 4, 1), class_codes=["X", "XII"]
            ),
            1,
        )
    assert {e["code"] for e in outside.value.errors} == {
        "window_outside_year",
        "window_end_before_start",
    }
    with pytest.raises(PreconditionFailed):
        save(
            EligibilitySettingsIn(starts_on=WINDOW[0], ends_on=WINDOW[1], class_codes=["X", "XII"]),
            0,
        )


def test_FR_ATT_038_saving_is_audited(cbse: Any, admin_engine: Engine) -> None:
    event = _events(admin_engine, cbse.tenant_id, "attendance_eligibility.settings_saved")[-1]
    assert event["resource_id"] == cbse.ids["year"]
    assert event["summary"]["class_codes"] == ["X", "XII"]
    assert event["summary"]["ends_on"] == "2026-11-27"


# --- the lists (FR-ATT-039..FR-ATT-042) -----------------------------------------------------------


def test_FR_ATT_040_section_figures_from_the_calendar(cbse: Any) -> None:
    got = _section(cbse)
    assert got.applies is True
    assert got.calendar_set_up is True
    assert got.counted_to == TODAY
    rows = {r.student.student_id: r for r in got.students}
    x1, x2, x3, x4 = (rows[cbse.ids[k]] for k in ("x1", "x2", "x3", "x4"))
    assert (x1.counted_days, x1.attended, x1.percent, x1.status) == (10, 10, 100.0, "eligible")
    assert (x2.attended, x2.window_days, x2.remaining_days) == (7, 20, 10)
    assert (x2.status, x2.days_needed, x2.max_percent) == ("at_risk", 8, 85.0)
    assert x3.attended == 2  # leave is not attended
    assert (x3.status, x3.max_percent, x3.beyond_relaxation) == ("short", 60.0, False)
    assert (x4.status, x4.max_percent, x4.beyond_relaxation) == ("short", 50.0, False)
    assert got.counts.students == 4
    assert (got.counts.eligible, got.counts.at_risk, got.counts.short) == (1, 1, 2)
    assert got.information_only is True


def test_FR_ATT_042_below_threshold_list(cbse: Any) -> None:
    got = _section(cbse, below_only=True)
    assert {r.student.student_id for r in got.students} == {
        cbse.ids["x2"],
        cbse.ids["x3"],
        cbse.ids["x4"],
    }
    assert got.counts.students == 4  # the counts still cover the whole section


def test_FR_ATT_040_without_a_calendar_marked_days_count_and_nothing_is_projected(
    plain: Any,
) -> None:
    got = _section(plain)
    assert got.calendar_set_up is False
    row = next(r for r in got.students if r.student.student_id == plain.ids["x1"])
    assert (row.counted_days, row.attended, row.percent) == (4, 1, 25.0)
    assert row.window_days is None
    assert row.max_percent is None
    assert row.status == "at_risk"


def test_FR_ATT_039_overview_counts_the_board_classes_only(cbse: Any) -> None:
    actor = S.ctx(cbse, "exam_coordinator", cbse.people["exam"])
    with tenant_session(cbse.tenant_id, actor.user_id) as db:
        got = eligibility.overview(db, actor)
    assert got.applies is True
    assert [s.class_code for s in got.sections] == ["X"]  # IX is not a board class here
    assert got.totals.students == 4
    assert got.totals.short == 2


def test_FR_ATT_039_a_school_without_a_cbse_class_sees_nothing_applied(
    admin_engine: Engine,
) -> None:
    s = S.insights_school(admin_engine, S.W.FIXED_YEAR)  # no board declared
    actor = S.principal_ctx(s)
    with tenant_session(s.tenant_id, actor.user_id) as db:
        got = eligibility.overview(db, actor)
        section = eligibility.section_eligibility(db, actor, s.ids["section_10a"])
    assert got.applies is False
    assert got.sections == []
    assert section.applies is False
    assert section.students == []


def test_FR_ATT_039_optional_classes_follow_the_same_rule(admin_engine: Engine) -> None:
    s = S.insights_school(admin_engine, S.W.FIXED_YEAR)
    _boards(admin_engine, s.tenant_id, ["CBSE"])
    actor = S.principal_ctx(s)
    with tenant_session(s.tenant_id, actor.user_id) as db:
        eligibility.set_settings(
            db,
            actor,
            s.ids["year"],
            EligibilitySettingsIn(
                starts_on=WINDOW[0], ends_on=WINDOW[1], class_codes=["IX", "X", "XII"]
            ),
            expected_version=0,
        )
        got = eligibility.overview(db, actor)
    assert {s.class_code for s in got.sections} == {"IX", "X"}


def test_SEC_015_class_teacher_sees_only_their_section(cbse: Any) -> None:
    ct = S.ct_ctx(cbse)  # class teacher of 9A
    with tenant_session(cbse.tenant_id, ct.user_id) as db:
        with pytest.raises(NotFound):
            eligibility.section_eligibility(db, ct, cbse.ids["section_10a"])
        assert eligibility.overview(db, ct).sections == []
        assert eligibility.list_condonations(db, ct).items == []


def test_SEC_015_other_school_section_is_404(cbse: Any, world: Any) -> None:
    actor = S.principal_ctx(cbse)
    with tenant_session(cbse.tenant_id, actor.user_id) as db, pytest.raises(NotFound):
        eligibility.section_eligibility(db, actor, world.b.ids["section_10a"])


def test_FR_ATT_043_sheet_is_printable_escaped_and_audited(cbse: Any, admin_engine: Engine) -> None:
    actor = S.principal_ctx(cbse)
    with tenant_session(cbse.tenant_id, actor.user_id) as db:
        page = eligibility.sheet_page(db, actor, cbse.ids["section_10a"], below_only=True)
    assert page.startswith("<!doctype html>")
    assert "Synthetica X2 Rao" in page
    assert "Synthetica X1 Kumar" not in page  # eligible: not on the below-threshold sheet
    assert "Information only" in page
    assert "Unverified" in page
    assert "<script" not in page
    event = _events(admin_engine, cbse.tenant_id, "attendance_eligibility.sheet_printed")[-1]
    assert event["resource_id"] == cbse.ids["section_10a"]
    assert event["summary"] == {"below_only": True, "students": 3}


# --- the condonation register (FR-ATT-045..FR-ATT-055) --------------------------------------------


def _manager(school: Any) -> Any:
    return S.ctx(school, "exam_coordinator", school.people["exam"])


def _record_request(school: Any, data: CondonationIn) -> Any:
    actor = _manager(school)
    with tenant_session(school.tenant_id, actor.user_id) as db:
        return eligibility.record_condonation(db, actor, data)


def _evidence(admin: Engine, school: Any) -> uuid.UUID:
    doc: uuid.UUID = S.D.make_document(
        admin,
        school.tenant_id,
        school.people["exam"].user_id,
        acl=[("role", "principal"), ("role", "exam_coordinator")],
        sensitivity="C3",
        purpose="evidence",
        doc_type="evidence",
    )
    return doc


def test_FR_ATT_046_medical_reason_keeps_no_typed_note(cbse: Any) -> None:
    with pytest.raises(ValidationFailed) as bad:
        _record_request(
            cbse,
            CondonationIn(student_id=cbse.ids["x3"], reason="medical", note="Synthetic diagnosis"),
        )
    assert {e["code"] for e in bad.value.errors} == {"note_not_allowed"}


def test_FR_ATT_046_refusals(cbse: Any) -> None:
    cases = [
        (CondonationIn(student_id=cbse.ids["a1"], reason="sports"), "student_not_found"),
        (CondonationIn(student_id=cbse.ids["x2"], reason="travel"), "unknown_reason"),
        (
            CondonationIn(student_id=cbse.ids["x2"], reason="sports", note=f"ID {_aadhaar()}"),
            "aadhaar_full_number_rejected",
        ),
        (
            CondonationIn(student_id=cbse.ids["x2"], reason="sports", document_id=uuid.uuid4()),
            "document_not_found",
        ),
    ]
    for data, code in cases:
        with pytest.raises(ValidationFailed) as bad:
            _record_request(cbse, data)
        assert code in {e["code"] for e in bad.value.errors}, code


def test_FR_ATT_045_to_051_request_lifecycle(cbse: Any, admin_engine: Engine) -> None:
    doc = _evidence(admin_engine, cbse)
    made = _record_request(
        cbse, CondonationIn(student_id=cbse.ids["x3"], reason="medical", document_id=doc)
    )
    assert made.status == "draft"
    assert made.sensitive is True
    assert made.note is None
    assert made.document is not None
    assert made.document.id == doc
    assert (made.percent_shown, made.attended_shown, made.counted_shown) == (20.0, 2, 10)
    assert made.section.label == "X-A"

    with pytest.raises(Conflict) as twice:
        _record_request(cbse, CondonationIn(student_id=cbse.ids["x3"], reason="sports"))
    assert twice.value.code == "condonation_exists"

    manager, principal = _manager(cbse), S.principal_ctx(cbse)
    with tenant_session(cbse.tenant_id, manager.user_id) as db:
        with pytest.raises(Conflict) as early:
            eligibility.set_condonation_status(
                db, manager, made.id, CondonationStatusIn(status="sent"), expected_version=1
            )
        assert early.value.code == "recommendation_missing"
        with pytest.raises(PreconditionFailed):
            eligibility.update_condonation(
                db,
                manager,
                made.id,
                CondonationUpdate(reason="medical", document_id=doc, days_requested=12),
                expected_version=9,
            )
        updated = eligibility.update_condonation(
            db,
            manager,
            made.id,
            CondonationUpdate(reason="medical", document_id=doc, days_requested=12),
            expected_version=1,
        )
    assert (updated.days_requested, updated.version) == (12, 2)
    with tenant_session(cbse.tenant_id, principal.user_id) as db:
        recommended = eligibility.recommend_condonation(
            db,
            principal,
            made.id,
            CondonationRecommendIn(recommendation="recommended"),
            expected_version=2,
        )
    assert recommended.recommendation == "recommended"
    assert recommended.recommended_by_name == "Synthetic Principal Suresh"
    sent_on = dt.date(2026, 11, 10)
    with tenant_session(cbse.tenant_id, manager.user_id) as db:
        sent = eligibility.set_condonation_status(
            db,
            manager,
            made.id,
            CondonationStatusIn(status="sent", on=sent_on, board_reference="RO/SYN/1"),
            expected_version=3,
        )
        assert (sent.status, sent.sent_on, sent.board_reference) == ("sent", sent_on, "RO/SYN/1")
        with pytest.raises(Conflict):
            eligibility.update_condonation(
                db, manager, made.id, CondonationUpdate(reason="sports"), expected_version=4
            )
        with pytest.raises(ValidationFailed) as before:
            eligibility.set_condonation_status(
                db,
                manager,
                made.id,
                CondonationStatusIn(status="accepted", on=dt.date(2026, 11, 9)),
                expected_version=4,
            )
        assert {e["code"] for e in before.value.errors} == {"decided_before_sent"}
        with pytest.raises(ValidationFailed) as future:
            eligibility.set_condonation_status(
                db,
                manager,
                made.id,
                CondonationStatusIn(status="accepted", on=TODAY + dt.timedelta(days=1)),
                expected_version=4,
            )
        assert {e["code"] for e in future.value.errors} == {"future_date"}
        accepted = eligibility.set_condonation_status(
            db, manager, made.id, CondonationStatusIn(status="accepted"), expected_version=4
        )
        assert (accepted.status, accepted.decided_on) == ("accepted", TODAY)
        with pytest.raises(Conflict) as again:
            eligibility.set_condonation_status(
                db, manager, made.id, CondonationStatusIn(status="sent"), expected_version=5
            )
        assert again.value.code == "invalid_transition"

    # The section list shows the request; the audit never names the sensitive category.
    row = next(r for r in _section(cbse).students if r.student.student_id == cbse.ids["x3"])
    assert row.condonation is not None
    assert row.condonation.status == "accepted"
    for action in (
        "attendance_condonation.recorded",
        "attendance_condonation.updated",
        "attendance_condonation.recommended",
        "attendance_condonation.status_changed",
    ):
        events = [
            e for e in _events(admin_engine, cbse.tenant_id, action) if e["resource_id"] == made.id
        ]
        assert events, action
        assert all("reason" not in e["summary"] for e in events), action


def test_FR_ATT_050_withdrawn_request_frees_the_student_for_a_new_one(cbse: Any) -> None:
    first = _record_request(
        cbse, CondonationIn(student_id=cbse.ids["x4"], reason="sports", note="Synthetic meet")
    )
    manager = _manager(cbse)
    with tenant_session(cbse.tenant_id, manager.user_id) as db:
        gone = eligibility.set_condonation_status(
            db, manager, first.id, CondonationStatusIn(status="withdrawn"), expected_version=1
        )
    assert gone.status == "withdrawn"
    second = _record_request(cbse, CondonationIn(student_id=cbse.ids["x4"], reason="other_serious"))
    assert second.status == "draft"
    with tenant_session(cbse.tenant_id, manager.user_id) as db:
        listed = eligibility.list_condonations(db, manager, statuses=["withdrawn"])
    assert [c.id for c in listed.items] == [first.id]
    assert listed.items[0].note == "Synthetic meet"


def test_FR_ATT_055_register_print_is_audited(cbse: Any, admin_engine: Engine) -> None:
    actor = S.principal_ctx(cbse)
    with tenant_session(cbse.tenant_id, actor.user_id) as db:
        page = eligibility.register_page(db, actor)
    assert "condonation register" in page
    assert "Medical (illness, hospitalisation)" in page
    assert "<script" not in page
    event = _events(admin_engine, cbse.tenant_id, "attendance_condonation.register_printed")[-1]
    assert event["resource_id"] == cbse.ids["year"]


def test_FR_ATT_046_database_refuses_a_note_on_a_medical_request(
    cbse: Any, admin_engine: Engine
) -> None:
    with admin_engine.begin() as c, pytest.raises(DBAPIError, match="attendance_condonations_note"):
        c.execute(
            text(
                "INSERT INTO sis.attendance_condonations (id, tenant_id, academic_year_id, "
                "student_id, section_id, board, reason, note, rule_version, created_by, "
                "updated_by) VALUES (:i, :t, :y, :s, :sec, 'CBSE', 'medical', 'x', 1, :u, :u)"
            ),
            {
                "i": uuid.uuid4(),
                "t": cbse.tenant_id,
                "y": cbse.ids["year"],
                "s": cbse.ids["x1"],
                "sec": cbse.ids["section_10a"],
                "u": cbse.people["exam"].user_id,
            },
        )


def test_FR_ATT_053_the_app_cannot_delete_a_request(cbse: Any) -> None:
    actor = S.principal_ctx(cbse)
    with (
        tenant_session(cbse.tenant_id, actor.user_id) as db,
        pytest.raises(ProgrammingError, match="permission denied"),
    ):
        db.execute(text("DELETE FROM sis.attendance_condonations"))


def test_FR_ATT_058_access_report_lists_condonation_requests(cbse: Any) -> None:
    with tenant_session(cbse.tenant_id, cbse.people["owner"].user_id) as db:
        sections = academics.subject_report(db, Subject("student", cbse.ids["x3"]))
    found = next(s for s in sections if s.title == "Attendance condonation requests")
    assert found.class_key == "attendance_and_marks"
    assert found.rows[0][1] == "Medical (illness, hospitalisation)"


def test_FR_ATT_059_logs_carry_no_names_or_notes(
    cbse: Any, capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    capsys.readouterr()
    secret = "Synthetic Logcheck Note"
    _record_request(cbse, CondonationIn(student_id=cbse.ids["x2"], reason="sports", note=secret))
    _section(cbse)
    captured = capsys.readouterr()
    logs = captured.out + captured.err + caplog.text
    assert secret not in logs
    assert "Synthetica X2 Rao" not in logs


# --- routes (FR-ATT-060; SEC-003) -----------------------------------------------------------------


def test_FR_ATT_060_routes_guard_and_print_csp(cbse: Any, api: Any) -> None:
    section = cbse.ids["section_10a"]
    printed = api.call(
        cbse.people["principal"],
        "GET",
        f"/api/v1/sections/{section}/attendance-eligibility/print",
    )
    assert printed.status_code == 200
    assert printed.headers["content-type"].startswith("text/html")
    assert "style-src 'sha256-" in printed.headers["content-security-policy"]
    assert printed.headers["cache-control"] == "no-store"
    teacher = api.call(
        cbse.people["ct"], "GET", f"/api/v1/sections/{section}/attendance-eligibility"
    )
    assert teacher.status_code == 404
    own = api.call(
        cbse.people["ct"],
        "GET",
        f"/api/v1/sections/{cbse.ids['section_9a']}/attendance-eligibility",
    )
    assert own.status_code == 200
    assert own.json()["applies"] is False
    listed = api.call(cbse.people["exam"], "GET", "/api/v1/attendance-condonations")
    assert listed.status_code == 200
    item = listed.json()["items"][0]
    refused = api.call(
        cbse.people["exam"],
        "POST",
        f"/api/v1/attendance-condonations/{item['id']}/recommendation",
        json={"recommendation": "recommended"},
        headers={"If-Match": f'W/"{item["version"]}"'},
    )
    assert refused.status_code == 403
    settings = api.call(
        cbse.people["principal"],
        "GET",
        f"/api/v1/academic-years/{cbse.ids['year']}/attendance-eligibility/settings",
    )
    assert settings.status_code == 200
    assert settings.headers["etag"] == 'W/"1"'


def test_FR_ATT_041_percentages_round_half_up() -> None:
    """Q1: 61 of 80 days is 76.25 %, shown 76.3 (half up, as FR-MRK-005), not 76.2."""
    a = assess(
        attended=61, counted_days=80, window_days=None, threshold=75, relaxation=25, margin=5
    )
    assert a.percent == 76.3
    b = assess(attended=61, counted_days=80, window_days=160, threshold=75, relaxation=25, margin=5)
    assert b.percent == 76.3
    assert b.max_percent == 88.1  # 141 of 160 = 88.125
