"""``make seed-demo`` and ``make demo-reset`` against a real database (FA-12; FR-DEMO-004..012).
Synthetic data only (invariant 11): no phone numbers, nothing sent anywhere.

One module-scoped run seeds generation N of the demo school twice (idempotency), then resets it:
generation N is purged through the offboarding purge and generation N + 1 is seeded. The session
database is shared, so the test reads the generation from the summary instead of assuming 1.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import io
import json
import sys
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from pydantic import SecretStr
from sqlalchemy import Engine, text

from app.authz.kv import InMemoryKV, set_kv_store
from app.core.config import Environment, KeyWrapperKind, Settings
from app.core.crypto import LocalDevKeyWrapper
from app.devtools import academics_seeder, demo, demo_modules, demo_story, seeder
from app.devtools import seed_demo as cli
from app.documents import storage
from app.documents.schemas import UploadOut
from app.students import crypto

# Three demo runs with a year of attendance (FR-DEMO-022) outlast the 300 s default.
pytestmark = [pytest.mark.db, pytest.mark.timeout(1500)]

STUDENTS = 300
IST = ZoneInfo("Asia/Kolkata")
TODAY = dt.datetime.now(IST).date()
# The school year of the run (FR-SHW-020), so that these tests also pass with the clock moved.
YEAR = demo.school_year(TODAY)
STARTS_ON = dt.date(YEAR, 6, 1)
LAST_YEAR = demo.year_label(YEAR - 1)
EXAM_DAYS = [STARTS_ON + dt.timedelta(days=e.days_after_year_start) for e in demo.EXAMS]
HELD = [day < TODAY for day in EXAM_DAYS]
CI_SETTINGS = Settings(
    env=Environment.CI,
    key_wrapper=KeyWrapperKind.LOCAL_DEV,
    local_dev_master_key=SecretStr("synthetic-ci-master-key-0123456789abcdef"),
)
# What the scenario must leave in one demo school (at least).
EXPECTED_MIN = {
    "fin.fee_addons": 3,
    "fin.fee_addon_assignments": 10,
    "ops.compliance_certificates": 4,
    "sis.school_calendars": 1,
    "sis.calendar_entries": 4,
    "sis.dq_findings": 1,
    "sis.dq_followups": 1,
    "ops.disclosure_drafts": 1,
    "ops.weekly_briefs": 1,
    "fin.receipts": 4,
    "sis.exams": 2,
    "sis.exam_marks": 100,
    "sis.insight_flags": 1,
    "sis.tc_requests": 4,
    # Wave F14 (FR-DEMO-021..032): the newer modules.
    "sis.admission_enquiries": 5,
    "ops.staff_members": 5,
    "ops.staff_trainings": 1,
    "ops.committees": 2,
    "ops.committee_meetings": 1,
    "sis.hpc_batches": 1,
    "sis.attendance_marks": 1000,
    "sis.subjects": 10,
    "sis.report_card_batches": 2,
    "sis.report_card_remarks": 1,
    "sis.attendance_letters": 1,
    "sis.ptm_events": 1,
    "sis.ptm_slots": 1,
    "ops.compliance_checks": 4,
    "sis.exam_rooms": 3,
    "sis.seating_plans": 1,
    "fin.fee_sponsors": 1,
    "fin.fee_sponsorships": 1,
    "fin.sibling_rules": 1,
    "fin.fee_followups": 3,
    # Wave V1 (FR-SHW-021..028).
    "ops.tasks": 4,
    "sis.change_requests": 2,
    "sis.subject_allocations": 1,
}
EXAM_TABLES = {"sis.exam_marks", "sis.report_card_batches", "sis.report_card_remarks"}


@dataclass
class Seeded:
    first: dict[str, Any]
    second: dict[str, Any]
    reset: dict[str, Any]
    printed: str

    @property
    def tenant_id(self) -> uuid.UUID:
        return uuid.UUID(self.first["tenants"][0]["tenant_id"])

    @property
    def live_tenant_id(self) -> uuid.UUID:
        return uuid.UUID(self.reset["tenants"][0]["tenant_id"])


def _documents_support() -> ModuleType:
    name = "sos_test_documents_support_demo"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "documents" / "support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def _upload(presigned: UploadOut, data: bytes, content_type: str, filename: str) -> None:
    status = storage.get_object_store().browser_post(  # type: ignore[attr-defined]
        presigned.fields, data, content_type
    )
    assert status == 204, filename


def _run(argv: list[str]) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        argv,
        settings=CI_SETTINGS,
        stdout=out,
        stderr=err,
        wrapper=LocalDevKeyWrapper(CI_SETTINGS),
        owner_bootstrap=seeder.PlatformOwnerBootstrap(),
        uploader=_upload,
    )
    return code, out.getvalue(), err.getvalue()


@pytest.fixture(scope="module")
def seeded(
    admin_engine: Engine,
    app_engine: Engine,
    platform_engine: Engine,
    tmp_path_factory: pytest.TempPathFactory,
) -> Iterator[Seeded]:
    set_kv_store(InMemoryKV())
    crypto.set_key_wrapper(LocalDevKeyWrapper(CI_SETTINGS))
    storage.set_object_store(_documents_support().MemoryStore())
    argv = ["--students", str(STUDENTS), "--no-documents"]
    argv += ["--out-dir", str(tmp_path_factory.mktemp("demo"))]
    try:
        code, out, err = _run(argv)
        assert code == 0, err
        code2, out2, err2 = _run(argv)
        assert code2 == 0, err2
        # The last run has the documents: corrections need evidence (FR-SHW-027).
        code3, out3, err3 = _run([a for a in [*argv, "--reset"] if a != "--no-documents"])
        assert code3 == 0, err3
        yield Seeded(json.loads(out), json.loads(out2), json.loads(out3), out + out2 + out3)
    finally:
        storage.set_object_store(None)
        set_kv_store(None)


def _row_expected(table: str) -> bool:
    """June and July have no marks, cards or remarks yet (FR-SHW-020)."""
    return HELD[0] or table not in EXAM_TABLES


def _counts(admin: Engine, tenant_id: uuid.UUID) -> dict[str, int]:
    with admin.connect() as c:
        return {
            table: int(
                c.execute(
                    text(f"SELECT count(*) FROM {table} WHERE tenant_id = :t"), {"t": tenant_id}
                ).scalar_one()
            )
            for table in EXPECTED_MIN
        }


def test_FR_DEMO_005_seeds_the_demo_school(seeded: Seeded, admin_engine: Engine) -> None:
    school = seeded.first["tenants"][0]
    generation = seeded.first["generation"]
    assert school["code"] == demo.code_for(generation)
    with admin_engine.connect() as c:
        name: str = c.execute(
            text("SELECT name FROM core.tenants WHERE id = :t"), {"t": seeded.live_tenant_id}
        ).scalar_one()
    assert name == demo.DEMO_SCHOOL_NAME
    assert school["counts"]["students"] == STUDENTS


def test_FR_DEMO_006_to_012_every_feature_has_rows(seeded: Seeded, admin_engine: Engine) -> None:
    counts = _counts(admin_engine, seeded.live_tenant_id)
    assert all(counts[t] >= n for t, n in EXPECTED_MIN.items() if _row_expected(t)), counts
    created = seeded.first["tenants"][0]["created"]
    assert created["compliance_certificates"] == len(demo.CERTIFICATES)
    assert created["calendar_entries"] == len(demo.calendar_entries(YEAR))
    assert created["disclosure_drafts"] == 1
    assert created["weekly_briefs"] == 1
    assert created["dq_runs"] == 1


def test_FR_DEMO_006_earlier_year_dues(seeded: Seeded, admin_engine: Engine) -> None:
    with admin_engine.connect() as c:
        rows = c.execute(
            text(
                "SELECT a.status, count(*) FROM fin.student_fee_accounts AS a "
                "JOIN core.academic_years AS y ON y.tenant_id = a.tenant_id "
                "AND y.id = a.academic_year_id "
                "WHERE a.tenant_id = :t AND y.label = :y GROUP BY 1"
            ),
            {"t": seeded.live_tenant_id, "y": LAST_YEAR},
        ).all()
        closed: int = c.execute(
            text(
                "SELECT count(*) FROM sis.enrollments AS e "
                "JOIN core.academic_years AS y ON y.tenant_id = e.tenant_id "
                "AND y.id = e.academic_year_id "
                "WHERE e.tenant_id = :t AND y.label = :y AND e.status = 'completed' "
                "AND e.ended_on = :d"
            ),
            {"t": seeded.live_tenant_id, "y": LAST_YEAR, "d": demo.arrears_ended_on(YEAR)},
        ).scalar_one()
    by_status: dict[str, int] = {str(r[0]): int(r[1]) for r in rows}
    assert by_status.get("open", 0) == 6, by_status
    # Last year's placements are closed, so the demo plants no "enrolled twice" finding.
    assert closed == 6


def test_FR_DEMO_009_certificate_states(seeded: Seeded, admin_engine: Engine) -> None:
    with admin_engine.connect() as c:
        rows = c.execute(
            text(
                "SELECT kind, valid_until IS NULL AS no_expiry, valid_until < current_date AS gone "
                "FROM ops.compliance_certificates WHERE tenant_id = :t AND status = 'current'"
            ),
            {"t": seeded.live_tenant_id},
        ).all()
    kinds = {r.kind: (r.no_expiry, r.gone) for r in rows}
    assert kinds["water_safety"] == (False, True)
    assert kinds["fire_noc"] == (False, False)
    assert kinds["trust_registration"][0] is True


def test_FR_DEMO_016_017_exams_marks_and_flags(seeded: Seeded, admin_engine: Engine) -> None:
    created = seeded.first["tenants"][0]["created"]
    # The two demo exams plus the T1 seeder's half-yearly exam with its schedule (FR-DEMO-029).
    assert created["exams"] == len(demo.EXAMS) + 1
    if not HELD[0]:
        assert "marks" not in created  # June and July: no exam has been held (FR-SHW-020)
        return
    assert created["marks"] > 0
    assert created["insight_flags"] > 0
    with admin_engine.connect() as c:
        per_exam = {
            str(r.name): (int(r.sections), int(r.subjects))
            for r in c.execute(
                text(
                    "SELECT e.name, count(DISTINCT m.section_id) AS sections, "
                    "count(DISTINCT m.subject) AS subjects FROM sis.exams AS e "
                    "JOIN sis.exam_marks AS m ON m.tenant_id = e.tenant_id AND m.exam_id = e.id "
                    "WHERE e.tenant_id = :t GROUP BY e.name"
                ),
                {"t": seeded.live_tenant_id},
            )
        }
        rules = {
            str(r[0])
            for r in c.execute(
                text("SELECT DISTINCT rule FROM sis.insight_flags WHERE tenant_id = :t"),
                {"t": seeded.live_tenant_id},
            )
        }
    first = per_exam[demo.EXAMS[0].name]
    # VI-VIII papers are renamed to the catalogue's subjects (FR-DEMO-023), so more names.
    assert first[1] >= len(demo.MARKS_SUBJECTS)
    # FT-14: the latest exam with marks is unfinished (sections not started), and only that one.
    if demo.half_yearly_marked(STARTS_ON, TODAY):
        assert per_exam[demo.EXAMS[1].name][0] == first[0]
        assert per_exam[academics_seeder.EXAM_NAME][0] < first[0]  # FR-SHW-024
    elif HELD[1]:
        assert per_exam[demo.EXAMS[1].name][0] < first[0]
    assert rules & {"course_low", "course_decline"}


def test_FR_DEMO_018_019_tc_requests_and_one_family(seeded: Seeded, admin_engine: Engine) -> None:
    created = seeded.first["tenants"][0]["created"]
    assert created["tc_requests"] == len(demo.TC_REQUESTS)
    assert created["sibling_links"] == 1
    with admin_engine.connect() as c:
        statuses = sorted(
            str(r[0])
            for r in c.execute(
                text("SELECT status FROM sis.tc_requests WHERE tenant_id = :t"),
                {"t": seeded.live_tenant_id},
            )
        )
        shared: int = c.execute(
            text(
                "SELECT count(*) FROM (SELECT guardian_id FROM sis.student_guardians "
                "WHERE tenant_id = :t GROUP BY guardian_id HAVING count(*) >= 2) AS g"
            ),
            {"t": seeded.live_tenant_id},
        ).scalar_one()
    assert statuses == ["in_preparation", "received", "received", "received"]
    assert shared >= 1


def _rows(admin: Engine, sql: str, tenant_id: uuid.UUID) -> list[Any]:
    with admin.connect() as c:
        return list(c.execute(text(sql), {"t": tenant_id}))


def test_FR_DEMO_021_reuses_the_t1_seeders(seeded: Seeded, admin_engine: Engine) -> None:
    created = seeded.first["tenants"][0]["created"]
    assert created["hpc_batches"] == 1
    # The T1 compliance certificates are skipped: the demo's own DEMO/ ones are kept.
    refs = _rows(
        admin_engine,
        "SELECT reference_no FROM ops.compliance_certificates WHERE tenant_id = :t",
        seeded.live_tenant_id,
    )
    assert refs
    assert all(str(r[0]).startswith("DEMO/") for r in refs)
    stages = {
        str(r[0])
        for r in _rows(
            admin_engine,
            "SELECT stage FROM sis.admission_enquiries WHERE tenant_id = :t",
            seeded.live_tenant_id,
        )
    }
    assert len(stages) >= 4, stages


def test_FR_DEMO_021_switches_stay_off(seeded: Seeded, admin_engine: Engine) -> None:
    referrals = _rows(
        admin_engine,
        "SELECT count(*) FROM sis.wellbeing_referral_settings WHERE tenant_id = :t AND enabled",
        seeded.live_tenant_id,
    )
    assert referrals[0][0] == 0
    phones = _rows(
        admin_engine,
        "SELECT count(*) FROM sis.admission_enquiries WHERE tenant_id = :t "
        "AND phone_ciphertext IS NOT NULL",
        seeded.live_tenant_id,
    )
    assert phones[0][0] == 0
    drafts = _rows(
        admin_engine,
        "SELECT settings->>'remark_drafts' FROM core.tenants WHERE id = :t",
        seeded.live_tenant_id,
    )
    assert drafts[0][0] != "ai"  # never AI in the demo (FR-DEMO-024)


def test_FR_DEMO_044_ask_is_on_for_the_demo_school(seeded: Seeded, admin_engine: Engine) -> None:
    """Ask's per-school switches: the setting and the platform flag override, set once through
    the services (audited on the platform chain with the seed's source), never again on a
    re-run. ``SOS_KB_ENABLED`` stays a process setting (scripts/dev.py)."""
    assert seeded.first["tenants"][0]["created"]["ask_flags"] == 1
    assert "ask_flags" not in seeded.second["tenants"][0]["created"]
    assert seeded.reset["tenants"][0]["created"]["ask_flags"] == 1
    setting = _rows(
        admin_engine,
        "SELECT coalesce(settings->>'ai_features_enabled', 'true') FROM core.tenants WHERE id = :t",
        seeded.live_tenant_id,
    )
    assert setting[0][0] == "true"
    assert demo_modules.ASK_FLAG == "kb.ask.enabled"
    flag = _rows(
        admin_engine,
        "SELECT enabled FROM platform.feature_flags "
        "WHERE key = 'kb.ask.enabled' AND tenant_id = :t",
        seeded.live_tenant_id,
    )
    assert [bool(r[0]) for r in flag] == [True]
    audits = _rows(
        admin_engine,
        "SELECT summary->>'source' FROM platform.audit_events "
        "WHERE action = 'flag.override_set' AND subject_tenant_id = :t "
        "AND summary->>'key' = 'kb.ask.enabled'",
        seeded.live_tenant_id,
    )
    assert [r[0] for r in audits] == [demo_modules.FLAG_SOURCE]


def test_FR_DEMO_022_attendance_up_to_today(seeded: Seeded, admin_engine: Engine) -> None:
    rows = _rows(
        admin_engine,
        "SELECT max(on_date), count(DISTINCT on_date), count(*) FILTER (WHERE status = 'absent') "
        "FROM sis.attendance_marks WHERE tenant_id = :t",
        seeded.live_tenant_id,
    )
    last, days, absent = rows[0]
    if STARTS_ON + dt.timedelta(days=14) <= TODAY:
        assert days >= 10
        assert absent > 0
    # FR-SHW-026: today is in, except the sections left to be taken live; never a day that is off.
    today = _rows(
        admin_engine,
        "SELECT DISTINCT c.code || '-' || s.name FROM sis.attendance_marks AS a "
        "JOIN core.sections AS s ON s.tenant_id = a.tenant_id AND s.id = a.section_id "
        "JOIN core.classes AS c ON c.tenant_id = s.tenant_id AND c.id = s.class_id "
        f"WHERE a.tenant_id = :t AND a.on_date = DATE '{TODAY.isoformat()}'",
        seeded.live_tenant_id,
    )
    marked = {str(r[0]) for r in today}
    left = {f"{code}-{name}" for code, name in demo_modules.TODAY_LEFT}
    if demo.is_open(TODAY) and dt.date(YEAR + 1, 4, 30) >= TODAY:
        assert last == TODAY
        assert marked
        assert not marked & left
    else:
        assert not marked
    days_marked = _rows(
        admin_engine,
        "SELECT DISTINCT on_date FROM sis.attendance_marks WHERE tenant_id = :t",
        seeded.live_tenant_id,
    )
    assert [str(r[0]) for r in days_marked if not demo.is_open(r[0])] == []
    # The planted statuses are a pure function of the school, the child and the day.
    sid, day = uuid.uuid4(), dt.date(2026, 7, 1)
    first = demo_modules.attendance_status(seeded.live_tenant_id, sid, day)
    assert first == demo_modules.attendance_status(seeded.live_tenant_id, sid, day)


def test_FR_DEMO_023_024_report_cards_and_remarks(seeded: Seeded, admin_engine: Engine) -> None:
    rows = _rows(
        admin_engine,
        "SELECT c.code, s.name, b.status FROM sis.report_card_batches AS b "
        "JOIN core.sections AS s ON s.tenant_id = b.tenant_id AND s.id = b.section_id "
        "JOIN core.classes AS c ON c.tenant_id = s.tenant_id AND c.id = s.class_id "
        "WHERE b.tenant_id = :t",
        seeded.live_tenant_id,
    )
    if not HELD[0]:
        assert rows == []  # no exam yet, no card
        return
    by_section = {f"{r[0]}-{r[1]}": str(r[2]) for r in rows}
    assert by_section["VI-A"] == "approved"
    assert by_section["VII-A"] != "approved"  # waits for the principal
    remarks = _rows(
        admin_engine,
        "SELECT count(*) FROM sis.report_card_remarks WHERE tenant_id = :t",
        seeded.live_tenant_id,
    )
    assert remarks[0][0] > 0
    settings = _rows(
        admin_engine,
        "SELECT settings->>'remark_drafts', settings->'class_boards'->>'XII', "
        "settings->'class_boards'->>'X' FROM core.tenants WHERE id = :t",
        seeded.live_tenant_id,
    )
    assert tuple(settings[0]) == ("phrase_bank", "CBSE", "BSEAP")


def test_FR_DEMO_025_to_029_letters_ptm_checks_seating(
    seeded: Seeded, admin_engine: Engine
) -> None:
    created = seeded.first["tenants"][0]["created"]
    assert 1 <= created["attendance_letters"] <= demo_modules.LETTERS
    assert created["ptm_events"] == 1
    assert created["ptm_slots"] > 0
    assert created["safety_checks"] == len(demo_modules.CHECKS)
    assert created["seating_plans"] == 1
    assert "policies" not in created  # --no-documents: no policy PDF
    results = {
        str(r[0]): str(r[1])
        for r in _rows(
            admin_engine,
            "SELECT kind, result FROM ops.compliance_checks WHERE tenant_id = :t",
            seeded.live_tenant_id,
        )
    }
    assert results["fire_equipment_check"] == "action_needed"


def test_FR_DEMO_030_to_032_fees(seeded: Seeded, admin_engine: Engine) -> None:
    created = seeded.first["tenants"][0]["created"]
    assert created["fee_sponsorships"] == 1
    assert created["sibling_concession_requests"] >= 1
    assert created["fee_followups"] == len(demo_modules.FOLLOWUPS)
    sponsorships = _rows(
        admin_engine,
        "SELECT status FROM fin.fee_sponsorships WHERE tenant_id = :t",
        seeded.live_tenant_id,
    )
    assert [str(r[0]) for r in sponsorships] == ["approved"]
    pending = _rows(
        admin_engine,
        "SELECT count(*) FROM fin.concessions WHERE tenant_id = :t AND status = 'pending'",
        seeded.live_tenant_id,
    )
    assert pending[0][0] >= 1


def test_FR_SHW_021_fees_were_paid_during_the_year(seeded: Seeded, admin_engine: Engine) -> None:
    # Every receipt of the demo was dated the day of the run: the collection report had one day
    # and a family of June "had not paid yet" in December.
    rows = _rows(
        admin_engine,
        "SELECT receipt_date, receipt_number, issued_at FROM fin.receipts WHERE tenant_id = :t "
        "ORDER BY receipt_number",
        seeded.live_tenant_id,
    )
    days = [r[0] for r in rows]
    assert days == sorted(days)  # numbers follow the dates
    assert all(r[2].astimezone(IST).date() == r[0] for r in rows)
    before = [d for d in days if d < TODAY]
    due = dt.date(YEAR, 6, 15), dt.date(YEAR + 1, 1, 15)
    accounts = _rows(
        admin_engine,
        "SELECT count(*) FROM fin.student_fee_accounts AS a JOIN core.academic_years AS y "
        "ON y.tenant_id = a.tenant_id AND y.id = a.academic_year_id "
        f"WHERE a.tenant_id = :t AND y.label = '{demo.year_label(YEAR)}'",
        seeded.live_tenant_id,
    )[0][0]  # this school is smaller than the demo's 400 students
    planned = {p.paid_on for p in demo.payments(due, TODAY) if p.account < accounts}
    assert set(before) == planned
    assert before or due[0] >= TODAY
    assert all(demo.is_open(d) for d in before)
    closed = _rows(
        admin_engine,
        "SELECT close_date FROM fin.day_closes WHERE tenant_id = :t",
        seeded.live_tenant_id,
    )
    assert {r[0] for r in closed} == set(before)  # no "you forgot to close" beside them


def test_FR_SHW_025_the_brief_counts_what_the_screens_show(
    seeded: Seeded, admin_engine: Engine
) -> None:
    # It was built before the corrections and the fee follow-ups existed and said there are none.
    counts = _rows(
        admin_engine,
        "SELECT counts FROM ops.weekly_briefs WHERE tenant_id = :t",
        seeded.live_tenant_id,
    )[0][0]
    waiting = _rows(
        admin_engine,
        "SELECT count(*) FROM sis.change_requests WHERE tenant_id = :t AND status = 'pending'",
        seeded.live_tenant_id,
    )[0][0]
    assert waiting == 1
    assert counts["changes_waiting"] == waiting
    broken = [f for f in demo_modules.FOLLOWUPS if (f.promise_in_days or 0) < 0]
    assert counts["fees"]["followups"]["promises_broken"] == len(broken)


def test_FR_SHW_027_a_correction_waits_and_another_is_done(
    seeded: Seeded, admin_engine: Engine
) -> None:
    rows = _rows(
        admin_engine,
        "SELECT status, attribute_key, requested_by <> decided_by, student_id "
        "FROM sis.change_requests WHERE tenant_id = :t ORDER BY requested_at",
        seeded.live_tenant_id,
    )
    assert [(str(r[0]), str(r[1])) for r in rows] == [("approved", "dob"), ("pending", "dob")]
    assert rows[0][2] is True  # two people
    findings = {
        r[0]: str(r[1])
        for r in _rows(
            admin_engine,
            "SELECT student_id, status FROM sis.dq_findings WHERE tenant_id = :t "
            "AND rule_id = 'DQ-002'",
            seeded.live_tenant_id,
        )
    }
    assert findings[rows[0][3]] == "resolved"  # the register and Aadhaar agree now
    assert findings[rows[1][3]] == "open"
    assert sum(1 for state in findings.values() if state == "open") >= 2  # one to raise live


def test_FR_SHW_028_tasks_and_papers_belong_to_people(seeded: Seeded, admin_engine: Engine) -> None:
    tasks = _rows(
        admin_engine,
        "SELECT due_on, owner_membership_id FROM ops.tasks WHERE tenant_id = :t",
        seeded.live_tenant_id,
    )
    assert len(tasks) == len({r[1] for r in tasks}) == len(demo_story.TASKS)
    assert sum(1 for r in tasks if r[0] < TODAY) == 1
    teachers = _rows(
        admin_engine,
        "SELECT count(DISTINCT membership_id) FROM sis.subject_allocations WHERE tenant_id = :t",
        seeded.live_tenant_id,
    )
    assert teachers[0][0] >= 4


def test_FR_DEMO_028_policy_pdf_is_a_pdf() -> None:
    data = demo_modules.policy_pdf()
    assert data.startswith(b"%PDF-")
    assert b"%%EOF" in data[-16:]
    assert b"Synthetic" in data
    assert b"@" not in data


def test_FR_DEMO_003_rerun_is_idempotent(seeded: Seeded) -> None:
    a, b = seeded.first["tenants"][0], seeded.second["tenants"][0]
    assert seeded.second["generation"] == seeded.first["generation"]
    assert b["outcome"] == "unchanged"
    assert b["created"] == {}
    assert a["counts"] == b["counts"]


F4_ADDITIONS = ("exams", "marks", "insight_flags", "tc_requests", "sibling_links")


def test_FR_DEMO_020_additions_are_counts_and_a_rerun_creates_none(seeded: Seeded) -> None:
    """The wave F4 additions keep FR-DEMO-003 and report counts only (FR-DEMO-020); the
    local/ci guard (FR-DEMO-014) is covered by the refusal tests in test_demo_plan.py."""
    first = seeded.first["tenants"][0]["created"]
    # June and July: no marks yet, and nothing to raise a flag from (FR-SHW-020).
    later = () if HELD[0] else ("marks", "insight_flags")
    for key in (k for k in F4_ADDITIONS if k not in later):
        assert type(first[key]) is int, key
        assert first[key] > 0, key
    again = seeded.second["tenants"][0]
    assert again["outcome"] == "unchanged"
    assert not set(F4_ADDITIONS) & set(again["created"])
    assert all(type(n) is int for n in again["counts"].values())


def test_FR_DEMO_004_reset_purges_and_seeds_the_next_generation(
    seeded: Seeded, admin_engine: Engine
) -> None:
    assert seeded.reset["generation"] == seeded.first["generation"] + 1
    purged = [r for r in seeded.reset["reset"] if r["tenant_id"] == str(seeded.tenant_id)]
    assert purged
    assert purged[0]["rows_deleted"] > 0
    with admin_engine.connect() as c:
        status: str = c.execute(
            text("SELECT status FROM core.tenants WHERE id = :t"), {"t": seeded.tenant_id}
        ).scalar_one()
    assert status == "offboarding"
    assert all(n == 0 for n in _counts(admin_engine, seeded.tenant_id).values())
    fresh = _counts(admin_engine, seeded.live_tenant_id)
    assert all(fresh[t] >= n for t, n in EXPECTED_MIN.items() if _row_expected(t)), fresh
    assert seeded.reset["tenants"][0]["outcome"] == "created"


def test_FR_QA5_078_the_operators_see_the_demo_school_and_not_the_one_before(
    seeded: Seeded, admin_engine: Engine
) -> None:
    # Guide stop 15 ("Schools, plans, invoices") and "support looks at a problem" need it there:
    # only make seed-synthetic's schools had a fleet row, so the demo school was in no list.
    with admin_engine.connect() as c:
        rows = {
            r.tenant_id: r
            for r in c.execute(
                text(
                    "SELECT d.tenant_id, d.school_name, d.tenant_status, d.status,"
                    " (SELECT string_agg(p.code || ':' || s.status, ',')"
                    "    FROM platform.subscriptions s JOIN platform.plans p ON p.id = s.plan_id"
                    "   WHERE s.tenant_id = d.tenant_id) AS subscription,"
                    " (SELECT count(*) FROM platform.invoices i WHERE i.tenant_id = d.tenant_id"
                    "    AND i.status = 'issued') AS unpaid,"
                    " (SELECT count(*) FROM platform.invoices i WHERE i.tenant_id = d.tenant_id"
                    "    AND i.status = 'issued' AND i.due_date < current_date) AS overdue"
                    " FROM platform.deployments d WHERE d.tenant_id = ANY(:t)"
                ),
                {"t": [seeded.tenant_id, seeded.live_tenant_id]},
            )
        }
    live, old = rows[seeded.live_tenant_id], rows[seeded.tenant_id]
    assert live.school_name == demo.DEMO_SCHOOL_NAME
    assert (live.tenant_status, live.status) == ("active", "healthy")
    assert live.subscription == "shared:active"
    assert (live.unpaid, live.overdue) == (1, 0)
    assert (old.tenant_status, old.status) == ("deleted", "decommissioned")
    assert old.subscription == "shared:cancelled"
    assert old.unpaid == 0


def test_FR_QA5_086_the_demo_school_was_checked_once_whole_and_counted(
    seeded: Seeded, admin_engine: Engine
) -> None:
    # The worker's own small runs left findings, so the seed skipped the whole check and home said
    # "the checks have not run yet" beside 15 blocking problems; Plan and billing said "Students 0".
    with admin_engine.connect() as c:
        manual: int = c.execute(
            text(
                "SELECT count(*) FROM sis.dq_runs WHERE tenant_id = :t AND trigger = 'manual'"
                " AND status = 'completed'"
            ),
            {"t": seeded.live_tenant_id},
        ).scalar_one()
        students: int | None = c.execute(
            text("SELECT max(students_active) FROM platform.usage_daily WHERE tenant_id = :t"),
            {"t": seeded.live_tenant_id},
        ).scalar_one()
    assert manual >= 1
    assert students is not None
    assert students >= STUDENTS


def test_FR_DEMO_004_reset_touches_only_demo_schools(seeded: Seeded) -> None:
    touched = {r["code"] for r in seeded.reset["reset"]}
    assert touched
    assert all(demo.generation_of(code) is not None for code in touched)


def test_FR_DEMO_005_summary_has_no_names_or_contacts(seeded: Seeded) -> None:
    assert demo.DEMO_SCHOOL_NAME not in seeded.printed
    assert "@" not in seeded.printed
    assert "DEMO/" not in seeded.printed
