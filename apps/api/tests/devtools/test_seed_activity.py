"""``make seed-synthetic`` gives every school recent attendance, exams with marks, report cards
for a locked exam, parent-teacher meetings and TC requests, and its third school is CBSE (wave
F15, FR-SEED-024..028, FR-SEED-023; docs/12 §3). Synthetic data only (invariant 11).

Three schools are seeded with a unique code prefix (the session database is shared with other
suites) with every other extra off; then the academics and activity seeds run twice on the first
(BSEAP) and the third (CBSE) school to prove that a second run adds nothing. A fourth school
without students (``--profile none``) shows the student steps are skipped.
"""

from __future__ import annotations

import datetime as dt
import io
import uuid
from collections.abc import Iterator
from dataclasses import dataclass

import pytest
from pydantic import SecretStr
from sqlalchemy import Engine

from app.academics import report_cards
from app.academics import scheme_service as schemes
from app.academics import service as academics
from app.authz.kv import InMemoryKV, set_kv_store
from app.certificates import tc_requests
from app.core.config import Environment, KeyWrapperKind, Settings
from app.core.crypto import LocalDevKeyWrapper
from app.core.db import tenant_session
from app.devtools import academics_seeder, activity_seeder, seeder
from app.devtools import plan as synth
from app.devtools import seed_synthetic as cli
from app.disclosure import service as disclosure
from app.documents.schemas import UploadOut
from app.ptm import service as ptm
from app.students import crypto
from app.tenancy import service as tenancy

pytestmark = pytest.mark.db

SEED = 43
STUDENTS = "200"
CI_SETTINGS = Settings(
    env=Environment.CI,
    key_wrapper=KeyWrapperKind.LOCAL_DEV,
    local_dev_master_key=SecretStr("synthetic-ci-master-key-0123456789abcdef"),
)
ONLY_SCHOOLS = (
    "--no-school-records",
    "--no-operations",
    "--no-control-plane",
    "--no-admissions",
    "--no-documents",
    "--no-fees-messaging",
)


def _upload(presigned: UploadOut, data: bytes, content_type: str, filename: str) -> None:
    raise AssertionError("no documents are stored with --no-documents")


def _run(*args: str) -> None:
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        list(args),
        settings=CI_SETTINGS,
        stdout=out,
        stderr=err,
        wrapper=LocalDevKeyWrapper(CI_SETTINGS),
        owner_bootstrap=seeder.PlatformOwnerBootstrap(),
        uploader=_upload,
    )
    assert code == 0, err.getvalue()


@dataclass
class Seeded:
    plan: synth.TenantPlan
    academics: dict[str, int]
    first: dict[str, int]
    second: dict[str, int]
    counts: dict[str, int]


def _apply(school: synth.TenantPlan) -> Seeded:
    made = academics_seeder.seed_academics(school, seed=SEED)
    first = activity_seeder.seed_activity(school)
    again = {
        **academics_seeder.seed_academics(school, seed=SEED),
        **activity_seeder.seed_activity(school),
    }
    return Seeded(school, made, first, again, activity_seeder.counts(school))


@dataclass
class Schools:
    bseap: Seeded
    cbse: Seeded
    empty: Seeded


@pytest.fixture(scope="module")
def schools(admin_engine: Engine, app_engine: Engine, platform_engine: Engine) -> Iterator[Schools]:
    set_kv_store(InMemoryKV())
    crypto.set_key_wrapper(LocalDevKeyWrapper(CI_SETTINGS))
    try:
        prefix = f"v{uuid.uuid4().hex[:8]}"
        _run("--code-prefix", prefix, "--seed", str(SEED), "--tenants", "3", *ONLY_SCHOOLS,
             "--profile", "small", "--students", STUDENTS)  # fmt: skip
        plan = synth.build_plan(seed=SEED, code_prefix=prefix, tenants=3)
        bare = f"w{uuid.uuid4().hex[:8]}"
        _run("--code-prefix", bare, "--seed", str(SEED), "--tenants", "1", *ONLY_SCHOOLS)
        empty = synth.build_plan(seed=SEED, code_prefix=bare, tenants=1).tenants[0]
        yield Schools(_apply(plan.tenants[0]), _apply(plan.tenants[2]), _apply(empty))
    finally:
        set_kv_store(None)


def test_FR_SEED_023_the_third_school_is_cbse_and_the_cli_seeds_three() -> None:
    plan = synth.build_plan(tenants=3)
    assert [t.boards for t in plan.tenants] == [("BSEAP",), ("CISCE",), ("CBSE",)]
    # the first two schools of a v1 plan are unchanged
    assert [t.boards for t in synth.build_plan().tenants] == [("BSEAP",), ("CISCE",)]
    assert cli.CLI_DEFAULT_TENANTS == 3


def test_FR_SEED_023_cbse_school_has_a_disclosure_draft(schools: Schools) -> None:
    assert schools.cbse.academics["disclosure_drafts"] == 1
    assert "disclosure_drafts" not in schools.bseap.academics
    actor = seeder.actor(schools.cbse.plan, "principal")
    with tenant_session(schools.cbse.plan.tenant_id, actor.user_id) as session:
        assert disclosure.get_draft(session, actor.ctx).version == 1


def test_FR_SEED_024_recent_attendance_and_today_left_open(schools: Schools) -> None:
    school = schools.bseap
    assert school.first["attendance_marks"] > 0
    actor = seeder.actor(school.plan, "office_admin")
    today = academics.today_ist()
    with tenant_session(school.plan.tenant_id, actor.user_id) as session:
        year = tenancy.get_current_academic_year(session)
        assert year is not None
        section_id = activity_seeder._sections(session, year.id, ("X",))[0]
        month = academics.attendance_month(session, actor.ctx, section_id, f"{today:%Y-%m}")
        assert not academics.attendance_day(session, actor.ctx, section_id, today).marked
        recent = [
            d
            for d in month.working_days
            if today - dt.timedelta(days=activity_seeder.ATTENDANCE_DAYS) <= d < today
        ]
        if recent:  # the school is in session (always, within 2026-27)
            day = academics.attendance_day(session, actor.ctx, section_id, recent[-1])
            assert day.marked
            assert set(day.counts) <= {"present", "absent", "late", "half_day", "leave"}
        old = year.starts_on
        assert not academics.attendance_day(session, actor.ctx, section_id, old).marked


def test_FR_SEED_025_two_exams_with_marks_the_second_unfinished(schools: Schools) -> None:
    school = schools.bseap
    assert school.first["exams"] == len(activity_seeder.EXAMS)
    assert school.first["marks"] > 0
    actor = seeder.actor(school.plan, "exam_coordinator")
    with tenant_session(school.plan.tenant_id, actor.user_id) as session:
        year = tenancy.get_current_academic_year(session)
        assert year is not None
        exams = {e.name: e for e in academics.list_exams(session, actor.ctx, year.id)}
        sections = activity_seeder._sections(session, year.id, activity_seeder.MARKS_CLASSES)
        unit, quarterly = (exams[s.name] for s in activity_seeder.EXAMS)
        first = academics.section_marks(session, actor.ctx, sections[0], unit.id)
        last = academics.section_marks(session, actor.ctx, sections[-1], quarterly.id)
    assert len(first.subjects) == activity_seeder.SUBJECTS_PER_CLASS
    assert last.subjects == []  # not started: the completeness page has work


def test_FR_SEED_026_report_cards_for_the_locked_exam(schools: Schools) -> None:
    for school, scheme_key in ((schools.bseap, "bseap-cce"), (schools.cbse, "cbse-secondary")):
        created = school.first
        assert created["class_schemes"] > 0
        assert created["exam_tags"] == 1
        assert created["exam_locks"] == 1
        assert created["report_card_batches"] == activity_seeder.CARD_BATCHES
        assert created["report_card_approvals"] == 1
        actor = seeder.actor(school.plan, "exam_coordinator")
        with tenant_session(school.plan.tenant_id, actor.user_id) as session:
            year = tenancy.get_current_academic_year(session)
            assert year is not None
            unit = next(
                e
                for e in academics.list_exams(session, actor.ctx, year.id)
                if e.name == activity_seeder.EXAMS[0].name
            )
            assert unit.locked
            assert unit.scheme_key == scheme_key
            used = {
                r.scheme_key for r in schemes.class_schemes(session, actor.ctx, year.id).classes
            }
            batches = report_cards.list_batches(session, actor.ctx, year.id).batches
        assert scheme_key in used
        assert sorted(b.status for b in batches) == ["approved", "pending_approval"]


def test_FR_SEED_027_two_parent_teacher_meetings_with_slots(schools: Schools) -> None:
    school = schools.bseap
    assert school.first["ptm_events"] == len(activity_seeder.MEETINGS)
    assert school.first["ptm_slots"] > 0
    actor = seeder.actor(school.plan, "office_admin")
    with tenant_session(school.plan.tenant_id, actor.user_id) as session:
        events = ptm.list_events(session, actor.ctx).items
    assert {e.title for e in events} == {m.title for m in activity_seeder.MEETINGS}
    assert all(e.held_on > academics.today_ist() for e in events)


def test_FR_SEED_028_tc_requests_in_different_states(schools: Schools) -> None:
    school = schools.bseap
    assert school.first["tc_requests"] == len(activity_seeder.TC_REQUESTS)
    actor = seeder.actor(school.plan, "office_admin")
    with tenant_session(school.plan.tenant_id, actor.user_id) as session:
        rows = tc_requests.list_requests(session, actor.ctx, limit=50).data
    assert sorted(r.status for r in rows) == ["cancelled", "in_preparation", "received", "received"]
    assert any(r.overdue for r in rows)


def test_FR_SEED_024_028_second_run_adds_nothing(schools: Schools) -> None:
    assert schools.bseap.second == {}
    assert schools.cbse.second == {}
    assert schools.empty.second == {}


def test_FR_SEED_024_028_without_students_only_the_setup(schools: Schools) -> None:
    # the calendar, the exams and the meetings (no slots): no marks, cards or TC requests
    assert schools.empty.first == {
        "calendars": 1,
        "exams": len(activity_seeder.EXAMS),
        "ptm_events": len(activity_seeder.MEETINGS),
    }


def test_FR_SEED_024_028_counts_are_counts_only(schools: Schools) -> None:
    assert schools.bseap.counts
    assert all(isinstance(v, int) and v > 0 for v in schools.bseap.counts.values())
