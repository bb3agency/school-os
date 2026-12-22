"""The demo school plan and the demo CLI's guards (FA-12; FR-DEMO-001..004, FR-DEMO-013..015).
No database: the plan is pure and the guard runs before anything is imported."""

from __future__ import annotations

import datetime as dt
import io
import os
import subprocess
import sys
import uuid

import pytest
from pydantic import SecretStr

from app.core.config import Environment, KeyWrapperKind, Settings, get_settings
from app.devtools import academics_seeder, demo, finance_seeder, plan, seed_demo
from app.devtools.corpus import build_corpus
from app.devtools.plan import StaffSpec
from app.devtools.seed_demo import DemoTenant, next_generation
from app.devtools.students import build_students


def test_FR_DEMO_001_one_school_with_the_demo_name_and_boards() -> None:
    p = demo.build_demo_plan()
    assert len(p.tenants) == 1
    school = p.tenants[0]
    assert school.code == "demo-g1-a"
    assert school.name == demo.DEMO_SCHOOL_NAME
    assert "Synthetic" in school.name
    assert "Demo" in school.name
    assert school.boards == ("BSEAP", "CBSE")
    assert school.tenant_id == plan.tenant_id_for("demo-g1-a")


def test_FR_DEMO_002_people_carry_the_generator_markers() -> None:
    school = demo.build_demo_plan().tenants[0]
    roles = {s.role for s in school.staff}
    assert {"owner", "principal", "office_admin", "accountant", "class_teacher"} <= roles
    for s in school.staff:
        assert s.sign_in_name.endswith(".demo")
        assert s.email.endswith(".example.invalid")


def test_FR_DEMO_003_deterministic_per_seed_and_generation() -> None:
    a = demo.build_demo_plan(seed=7, generation=3)
    b = demo.build_demo_plan(seed=7, generation=3)
    assert a == b
    other = demo.build_demo_plan(seed=7, generation=4)
    assert other.tenants[0].code == "demo-g4-a"
    assert other.tenants[0].tenant_id != a.tenants[0].tenant_id


def test_FR_DEMO_003_generation_codes_round_trip() -> None:
    assert demo.generation_of(demo.code_for(12)) == 12
    for code in ("demo-a", "demo-g0-a", "demo-g1-b", "synth-a", "xdemo-g1-a", "demo-g1-a-x"):
        assert demo.generation_of(code) is None
    with pytest.raises(demo.DemoPlanError):
        demo.code_for(0)


def _t(gen: int, status: str) -> DemoTenant:
    return DemoTenant(uuid.uuid4(), demo.code_for(gen), gen, status)


def test_FR_DEMO_004_generations() -> None:
    assert next_generation([], after_reset=False) == 1
    assert next_generation([], after_reset=True) == 1
    assert next_generation([_t(1, "offboarding"), _t(2, "active")], after_reset=False) == 2
    assert next_generation([_t(1, "offboarding"), _t(2, "active")], after_reset=True) == 3
    # Nothing live (all purged): the next run starts a new generation.
    assert next_generation([_t(1, "offboarding")], after_reset=False) == 2


def test_FR_DEMO_009_scenario_data_is_marked_demo() -> None:
    assert all("DEMO" in c.reference_no for c in demo.CERTIFICATES)
    states = {c.valid_until_days is None or c.valid_until_days < 0 for c in demo.CERTIFICATES}
    assert states == {True, False}
    # No contact items in the disclosure draft: no phone number or e-mail is invented.
    assert not {"school_email", "contact_phone"} & set(demo.DISCLOSURE_INPUTS)


@pytest.mark.parametrize("env", [Environment.STAGING, Environment.PROD])
def test_FR_DEMO_014_refuses_outside_local_and_ci(env: Environment) -> None:
    settings = Settings(
        env=env,
        key_wrapper=KeyWrapperKind.KMS,
        database_url=SecretStr(
            "postgresql+psycopg://sos_app:secret@db.internal/schoolos?sslmode=verify-full"
        ),
        platform_database_url=SecretStr(
            "postgresql+psycopg://sos_platform:secret@db.internal/schoolos?sslmode=verify-full"
        ),
        service_token_key=SecretStr("x" * 48),
    )
    calls: list[uuid.UUID] = []

    def bootstrap(tenant_id: uuid.UUID, spec: StaffSpec, subject: str) -> None:
        calls.append(tenant_id)

    for argv in ([], ["--reset"]):
        out, err = io.StringIO(), io.StringIO()
        code = seed_demo.main(
            argv, settings=settings, stdout=out, stderr=err, owner_bootstrap=bootstrap
        )
        assert code == seed_demo.EXIT_REFUSED == 2
        assert "disabled outside local/ci" in err.getvalue()
        assert out.getvalue() == ""
    assert calls == []


@pytest.mark.parametrize(("env", "wrapper"), [("staging", "kms"), ("prod", "local-dev")])
def test_FR_DEMO_014_module_entrypoint_refuses(env: str, wrapper: str) -> None:
    child_env = {k: v for k, v in os.environ.items() if not k.startswith("SOS_")}
    child_env.update({"SOS_ENV": env, "SOS_KEY_WRAPPER": wrapper})
    res = subprocess.run(
        [sys.executable, "-m", "app.devtools.seed_demo", "--reset"],
        env=child_env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert res.returncode == 2, res.stderr
    assert "disabled outside local/ci" in res.stderr
    assert "Traceback" not in res.stderr
    assert res.stdout == ""


def test_FR_DEMO_014_invalid_settings_are_a_refusal(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SOS_ENV", "prod")
    monkeypatch.setenv("SOS_KEY_WRAPPER", "local-dev")
    get_settings.cache_clear()
    try:
        out, err = io.StringIO(), io.StringIO()
        assert seed_demo.main(["--reset"], stdout=out, stderr=err) == seed_demo.EXIT_REFUSED
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()
    assert "disabled outside local/ci" in err.getvalue()


def test_FR_DEMO_014_bad_arguments() -> None:
    ci = Settings(
        env=Environment.CI,
        key_wrapper=KeyWrapperKind.LOCAL_DEV,
        local_dev_master_key=SecretStr("synthetic-ci-master-key-0123456789abcdef"),
    )
    out, err = io.StringIO(), io.StringIO()
    assert seed_demo.main(["--students", "0"], settings=ci, stdout=out, stderr=err) == 2
    assert "--students" in err.getvalue()


def test_FR_DEMO_016_marks_are_deterministic_and_fictional() -> None:
    key = "demo-tenant:DEMO-0001"
    assert demo.demo_mark(key, 0, "English") == demo.demo_mark(key, 0, "English")
    values = [
        demo.demo_mark(f"demo-tenant:{n}", e, s)
        for n in range(400)
        for e in range(len(demo.EXAMS))
        for s in demo.MARKS_SUBJECTS
    ]
    for m in values:
        assert m.absent == (m.marks is None)
        assert m.marks is None or 0 <= m.marks <= demo.MARKS_MAX
    assert any(m.absent for m in values)
    assert all("(demo)" in e.name for e in demo.EXAMS)


def _percent(key: str, exam: int) -> float:
    marks = [demo.demo_mark(key, exam, s) for s in demo.MARKS_SUBJECTS]
    got = [float(m.marks) for m in marks if m.marks is not None]
    return sum(got) / (len(got) * float(demo.MARKS_MAX))


def test_FR_DEMO_017_some_students_fall_low_or_drop() -> None:
    keys = [f"demo-tenant:{n}" for n in range(400)]
    low = [k for k in keys if _percent(k, 1) < 0.35]
    drop = [k for k in keys if _percent(k, 0) - _percent(k, 1) >= 0.15]
    assert 5 <= len(low) <= 60
    assert 5 <= len(drop) <= 80
    assert len(low) + len(drop) < len(keys) // 2


def test_FR_DEMO_018_019_tc_requests_and_siblings() -> None:
    days = [r.days_ago for r in demo.TC_REQUESTS]
    assert sum(1 for d in days if d > 7) == 2  # overdue after 7 days (D86)
    assert 0 in days
    first, second = demo.SIBLING_ACCOUNTS
    assert first != second
    assert first >= (demo.ARREARS_ACCOUNTS.stop or 0)  # not an earlier-year dues account


@pytest.mark.parametrize(
    ("today", "year"),
    [
        (dt.date(2026, 12, 22), 2026),
        (dt.date(2027, 3, 10), 2026),
        (dt.date(2027, 5, 31), 2026),
        (dt.date(2027, 6, 1), 2027),
    ],
)
def test_FR_SHW_020_the_school_year_is_the_one_of_the_run(today: dt.date, year: int) -> None:
    # The year was fixed at 2026-27: from June 2027 the demo's "current" year was over.
    assert demo.school_year(today) == year
    school = demo.build_demo_plan(year=year).tenants[0]
    assert school.current_year.label == f"{year}-{year % 100 + 1}"
    assert school.current_year.starts_on == dt.date(year, 6, 1)
    assert demo.arrears_plan_name(year).endswith(f"{year - 1}-{year % 100}")


def test_FR_SHW_020_the_children_belong_to_that_year() -> None:
    school = demo.build_demo_plan(year=2027).tenants[0]
    made = build_students(
        school, dataset_version="v1", seed=demo.DEMO_SEED, profile="small", count=400
    )
    admitted = {
        dt.date.fromisoformat(value)
        for s in made.students
        for key, _source, value in s.values
        if key == "admission_date"
    }
    assert max(admitted).year == 2027


@pytest.mark.parametrize("year", [2026, 2027, 2028])
def test_FR_SHW_021_payments_come_on_open_days_in_order(year: int) -> None:
    due = finance_seeder.due_dates(year)
    for today in (dt.date(year, 6, 3), dt.date(year, 12, 22), dt.date(year + 1, 3, 10)):
        found = demo.payments(due, today)
        assert [p.paid_on for p in found] == sorted(p.paid_on for p in found)
        assert all(p.paid_on < today and demo.is_open(p.paid_on) for p in found)
        # The family, the sponsored child and the follow-ups still owe: other screens need them.
        assert not {p.account for p in found} & set(range(10, 16))
        assert not {p.account for p in found} & {0, 1, 2, 3}  # the receipts of the day
        assert len({(p.account, p.term) for p in found}) == len(found)
    assert demo.payments(due, dt.date(year, 6, 3)) == ()


def test_FR_SHW_022_no_school_on_a_fixed_holiday_or_a_sunday() -> None:
    for year in (2026, 2027):
        for day in (dt.date(year, 8, 15), dt.date(year, 12, 25), dt.date(year + 1, 1, 26)):
            assert not demo.is_open(day)
    assert demo.is_open(dt.date(2026, 12, 13))  # the annual day, a Sunday
    assert demo.open_day(dt.date(2026, 12, 25)) == dt.date(2026, 12, 24)
    assert demo.weekday_before(dt.date(2026, 12, 22), 2) == dt.date(2026, 12, 19)


@pytest.mark.parametrize("year", [2026, 2027])
def test_FR_SHW_023_the_circulars_agree_with_the_records(year: int) -> None:
    # The fee policy named three terms and Rs 9,000 beside a plan of two terms of Rs 6,500, and
    # the exam circular called parents to school on a second Saturday, which is off.
    docs = {d.key: " ".join(d.paragraphs) for d in build_corpus("S", year)}
    term = sum(annual for *_, annual in finance_seeder.HEADS) / 2
    english = docs[f"fee-policy-{demo.year_label(year)}-en"]
    assert f"Rs {term:,.0f} per term" in english
    for due_on in finance_seeder.due_dates(year):
        assert f"{due_on.day} {due_on:%B}" in english
    first_paper = dt.date(year, 6, 1) + dt.timedelta(
        days=academics_seeder.EXAM_DAYS_AFTER_YEAR_START
    )
    assert f"{first_paper.day} {first_paper:%B %Y}" in docs["circular-half-yearly-exams"]
    meeting = docs["circular-half-yearly-exams"].split("on Saturday, ")[1].split(".")[0]
    assert demo.is_open(dt.datetime.strptime(meeting, "%d %B %Y").date())  # noqa: DTZ007
    for entry in demo.calendar_entries(year):
        if entry.kind == "vacation":
            assert f"{entry.starts_on.day} {entry.starts_on:%B %Y}" in docs["academic-calendar"]
            assert f"{entry.ends_on.day} {entry.ends_on:%B %Y}" in docs["academic-calendar"]
