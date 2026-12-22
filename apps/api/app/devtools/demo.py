"""The demo school as pure data (FA-12; FR-DEMO-001..020; docs/guides/demo-school.md). NEVER real
data.

SYNTHETIC ONLY (CLAUDE.md invariant 11). The demo school is one school of the synthetic dataset
(:func:`app.devtools.plan.build_plan`, so every person and e-mail follows the generator's
markers and ``make synthetic-check`` finds it) with a fixed, clearly fictional name
and the boards that show the AP wedge (State Board SSC, UDISE+, APAAR) and the CBSE disclosure.
On top of the generator's students, documents and Class X fees, :mod:`app.devtools.demo_seeder`
applies the scenario below so that every screen built in feature waves F1/F2 has something to
show.

Generations (FR-DEMO-004): the school code is ``demo-g<n>-a``; a reset (``--reset``) deletes the
live generation through the offboarding purge and seeds generation ``n + 1``. Tenant IDs stay
UUIDv5 values of ``(dataset_version, code)``, so each generation is deterministic too.

Everything here is a pure function of ``(seed, generation, year)``; dates that must be "near
today" (certificates expiring, follow-ups overdue) are offsets applied to the day of the run.

The school year (FR-SHW-020) is the one the run falls in (June to May, :func:`school_year`), so
a demo in June 2027 shows 2027-28 and not a school whose year ended in April. A generation keeps
the year it was seeded with (:mod:`app.devtools.seed_demo` reads it back on a re-run).
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import random
import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Final, Literal

from app.devtools.plan import DatasetPlan, TenantPlan, YearSpec, build_plan, sign_in_names

DEMO_SEED: Final = 20270201
DEMO_STUDENTS: Final = 400
DEMO_CODE_PREFIX: Final = "demo"
# Sign-in names end in ".demo" whatever the generation (owner.demo, teacher6a.demo; FR-DEMO-047).
SIGN_IN_SUFFIX: Final = "demo"
DEMO_CODE_RE: Final = re.compile(r"^demo-g([1-9][0-9]{0,3})-a$")
MAX_GENERATION: Final = 9999
# "Synthetic" and "Demo" in the name: nobody mistakes it for a real school (FR-DEMO-002), and
# make synthetic-check recognises it like every generated school.
DEMO_SCHOOL_NAME: Final = "Sunrise Synthetic Demo School"
DEMO_BOARDS: Final = ("BSEAP", "CBSE")
FIRST_YEAR: Final = 2026  # the generator's dataset v1
YEAR_START_MONTH: Final = 6
SUNDAY: Final = 6
SATURDAY: Final = 5


class DemoPlanError(ValueError):
    """The requested demo generation is invalid."""


def code_for(generation: int) -> str:
    if not 1 <= generation <= MAX_GENERATION:
        raise DemoPlanError(f"generation must be between 1 and {MAX_GENERATION}")
    return f"{DEMO_CODE_PREFIX}-g{generation}-a"


def generation_of(code: str) -> int | None:
    """The generation of a demo school code, or None for any other code."""
    match = DEMO_CODE_RE.match(code)
    return int(match.group(1)) if match else None


def school_year(today: dt.date) -> int:
    """The calendar year in which the school year of ``today`` started (June to May)."""
    return today.year if today.month >= YEAR_START_MONTH else today.year - 1


def year_label(year: int) -> str:
    return f"{year}-{(year + 1) % 100:02d}"


def _year_spec(year: int, *, is_current: bool) -> YearSpec:
    return YearSpec(
        year_label(year), dt.date(year, 6, 1), dt.date(year + 1, 4, 30), is_current=is_current
    )


def build_demo_plan(
    *, seed: int = DEMO_SEED, generation: int = 1, year: int = FIRST_YEAR
) -> DatasetPlan:
    """One school: the generator's plan for ``demo-g<generation>-a`` with the demo name and boards
    (FR-DEMO-001, FR-DEMO-003). Deterministic for ``(seed, generation, year)``; ``year``: when
    its current school year starts (FR-SHW-020)."""
    code_for(generation)
    base = build_plan(seed=seed, tenants=1, code_prefix=f"{DEMO_CODE_PREFIX}-g{generation}")
    names = sign_in_names(SIGN_IN_SUFFIX)
    school: TenantPlan = dataclasses.replace(
        base.tenants[0],
        name=DEMO_SCHOOL_NAME,
        boards=DEMO_BOARDS,
        years=(_year_spec(year, is_current=True), _year_spec(year - 1, is_current=False)),
        staff=tuple(
            dataclasses.replace(s, sign_in_name=names[(s.role, s.ordinal)])
            for s in base.tenants[0].staff
        ),
    )
    return dataclasses.replace(base, tenants=(school,))


# --- the scenario (applied by app.devtools.demo_seeder) -------------------------------------------

# FR-DEMO-006 earlier-year dues: last year's Class IX fees, never paid by some of today's Class X.
ARREARS_CLASS: Final = "IX"
ARREARS_SECTION: Final = "A"
ARREARS_HEAD: Final = "TUI"
ARREARS_ANNUAL: Final = Decimal("10000.00")
# Class X fee accounts by admission number: the first four carry the generator's receipts.
ARREARS_ACCOUNTS: Final = slice(4, 10)


def arrears_plan_name(year: int) -> str:
    """Last year's Class IX plan, for the school year that starts in ``year``."""
    return f"Demo Class IX fees {year_label(year - 1)}"


def arrears_instalments(year: int) -> tuple[tuple[int, str, dt.date], ...]:
    return (
        (1, "Term 1", dt.date(year - 1, 6, 15)),
        (2, "Term 2", dt.date(year, 1, 15)),
    )


def arrears_started_on(year: int) -> dt.date:
    return dt.date(year - 1, 6, 2)


def arrears_ended_on(year: int) -> dt.date:
    return dt.date(year, 4, 30)


# FR-SHW-021 fees paid earlier in the year. Without them nobody had paid since June except the
# four receipts of the day of the run. ``(account, days after the due date, mode)`` per term, by
# admission number; the accounts of the family, the sponsor and the follow-ups (10-15) still owe
# this year, so do most of the earlier-year dues accounts and the last two of the class.
PAYMENTS: Final[tuple[tuple[tuple[int, int, str], ...], ...]] = (
    (
        (16, -5, "cash"),
        (17, -3, "upi_qr"),
        (18, 0, "cash"),
        (19, 0, "upi_qr"),
        (20, 2, "cash"),
        (21, 9, "cash"),
        (4, 12, "cash"),
        (22, 20, "upi_qr"),
        (5, 33, "cash"),
        (23, 47, "cash"),
    ),
    (
        (16, -8, "upi_qr"),
        (18, -7, "cash"),
        (17, 4, "cash"),
        (19, 5, "upi_qr"),
        (20, 12, "cash"),
        (21, 26, "cash"),
    ),
)
# ... and two families who paid the first term only last week: (account, weekday).
LATE_PAYMENTS: Final = ((24, 1), (25, 3))


@dataclass(frozen=True, slots=True)
class PaymentSpec:
    paid_on: dt.date
    account: int
    term: int
    mode: str


def payments(due: tuple[dt.date, dt.date], today: dt.date) -> tuple[PaymentSpec, ...]:
    """The payments before ``today``, oldest first, on days the office is open (FR-SHW-021)."""
    out = [
        PaymentSpec(open_day(due_on + dt.timedelta(days=after)), account, term, mode)
        for term, (due_on, rows) in enumerate(zip(due, PAYMENTS, strict=True), start=1)
        for account, after, mode in rows
    ]
    last_monday = today - dt.timedelta(days=today.weekday() + 7)
    out += [
        PaymentSpec(open_day(last_monday + dt.timedelta(days=weekday)), account, 1, "cash")
        for account, weekday in LATE_PAYMENTS
        if last_monday > due[0]
    ]
    return tuple(
        sorted((p for p in out if p.paid_on < today), key=lambda p: (p.paid_on, p.term, p.account))
    )


@dataclass(frozen=True, slots=True)
class AddonSpec:
    head_code: str
    head_name: str
    head_kind: Literal["transport", "books", "other"]
    label: str
    per_instalment: Decimal
    accounts: slice
    """Which Class X fee accounts (by admission number) are put on it."""


# FR-DEMO-007 add-on fees: two transport bands on one head and one optional activity, charged on
# both instalments of the generator's Class X plan (app.devtools.finance_seeder.INSTALMENTS).
ADDON_INSTALMENTS: Final = (1, 2)
ADDONS: Final = (
    AddonSpec(
        "TRN", "Transport fee", "transport", "Band 1 (0-5 km)", Decimal("3000.00"), slice(0, 12)
    ),
    AddonSpec(
        "TRN", "Transport fee", "transport", "Band 2 (5-10 km)", Decimal("4500.00"), slice(12, 18)
    ),
    AddonSpec("ACT", "Activity fee", "other", "Robotics club", Decimal("1500.00"), slice(2, 6)),
)


@dataclass(frozen=True, slots=True)
class CertificateSpec:
    kind: str
    reference_no: str
    issued_by: str
    valid_from_days: int
    valid_until_days: int | None
    """Offsets from the day of the run (negative: in the past); None: does not expire."""


# FR-DEMO-009 compliance register: one valid, one expiring within 30 days, one expired, one
# without expiry; every reference number says DEMO.
CERTIFICATES: Final = (
    CertificateSpec("building_safety", "DEMO/BS/0001", "Demo Municipal Engineer", -200, 530),
    CertificateSpec("fire_noc", "DEMO/FIRE/0001", "Demo Fire Station Officer", -340, 21),
    CertificateSpec("water_safety", "DEMO/WATER/0001", "Demo Public Health Lab", -380, -15),
    CertificateSpec(
        "trust_registration", "DEMO/TRUST/0001", "Demo Registrar of Societies", -3650, None
    ),
)


@dataclass(frozen=True, slots=True)
class CalendarEntrySpec:
    kind: Literal["holiday", "vacation", "working_day"]
    name: str
    starts_on: dt.date
    ends_on: dt.date


# FR-DEMO-010 school calendar of the year: Sundays and second Saturdays off (the D85 default), two
# vacations, the fixed holidays and one extra working day. Demo dates, not an official calendar.
CALENDAR_WEEKLY_OFF: Final = (6,)
CALENDAR_SATURDAYS_OFF: Final = (2,)


def _nth(year: int, month: int, weekday: int, n: int) -> dt.date:
    first = dt.date(year, month, 1)
    return first + dt.timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))


def calendar_entries(year: int) -> tuple[CalendarEntrySpec, ...]:
    """The entries of the school year that starts in ``year``. Independence Day and Christmas are
    there because attendance is seeded for every working day (FR-SHW-022)."""
    annual_day = _nth(year, 12, SUNDAY, 2)

    def one(name: str, day: dt.date) -> CalendarEntrySpec:
        return CalendarEntrySpec("holiday", name, day, day)

    return (
        one("Independence Day", dt.date(year, 8, 15)),
        CalendarEntrySpec(
            "vacation", "Dasara holidays (demo)", dt.date(year, 10, 2), dt.date(year, 10, 14)
        ),
        CalendarEntrySpec(
            "working_day", "Annual day (extra working day, demo)", annual_day, annual_day
        ),
        one("Christmas Day", dt.date(year, 12, 25)),
        CalendarEntrySpec(
            "vacation",
            "Sankranti holidays (demo)",
            dt.date(year + 1, 1, 10),
            dt.date(year + 1, 1, 18),
        ),
        one("Republic Day", dt.date(year + 1, 1, 26)),
    )


def is_open(day: dt.date) -> bool:
    """A working day of the demo's own calendar (the pattern and the entries above)."""
    entries = [e for e in calendar_entries(school_year(day)) if e.starts_on <= day <= e.ends_on]
    if entries:
        return entries[0].kind == "working_day"
    return day.weekday() != SUNDAY and day != _nth(day.year, day.month, SATURDAY, 2)


def weekday_before(today: dt.date, days_ago: int) -> dt.date:
    """``days_ago`` days before ``today``, or the Saturday before when that is a Sunday: no parent
    calls and no drill is held on a Sunday (FR-SHW-022)."""
    day = today - dt.timedelta(days=days_ago)
    return day - dt.timedelta(days=1) if days_ago and day.weekday() == SUNDAY else day


def open_day(day: dt.date) -> dt.date:
    """``day``, or the last working day before it: nobody comes to the office on a Sunday."""
    while not is_open(day):
        day -= dt.timedelta(days=1)
    return day


# FR-DEMO-008 UDISE+ follow-ups on fixes outside the school (FO-01): slips given to parents, and
# requests sent to the MEO long enough ago to be overdue (14 days, D85).
# The SSC 2027 readiness check (classes IX and X) names the parent (Aadhaar) and the MEO
# (UDISE+) as fix owners; its follow-up page is where the demo shows them.
READINESS_PROFILE: Final = "bseap-ssc-2027"
FOLLOWUP_SLIPS: Final = 4
FOLLOWUP_REQUESTS: Final = 2
FOLLOWUP_REQUEST_DAYS_AGO: Final = 20

# FR-DEMO-012 CBSE disclosure draft: fictional values only, nothing published (publishing is a
# step-up action the presenter shows live). Contact items stay empty: no phone or e-mail.
DISCLOSURE_INPUTS: Final[dict[str, object]] = {
    "affiliation_no": "DEMO-000000",
    "school_code": "DEMO-00000",
    "principal_qualification": "M.Sc., B.Ed. (demo)",
    "vice_principal_count": 1,
    "campus_area": 6000,
    "library_area": 120,
}


# FR-DEMO-016 exams and marks (FT-08 year-end, FT-14 completeness, M5 early warning). Two exams of
# the current year, dated from the year's first day; marks out of 100 for the subjects below in
# every section of MARKS_CLASSES, once the exam has been held. The latest exam with marks is left
# unfinished on purpose (the second of these, until the half-yearly marks of
# app.devtools.demo_story are in: FR-SHW-024): the last
# MARKS_NOT_STARTED sections have no marks yet and the MARKS_PARTIAL sections before them miss
# the last subject, so the completeness page shows "not started" and "partly entered".


@dataclass(frozen=True, slots=True)
class ExamSpec:
    name: str
    days_after_year_start: int


EXAMS: Final = (
    ExamSpec("Unit test 1 (demo)", 49),
    ExamSpec("Quarterly exam (demo)", 112),
)
MARKS_CLASSES: Final = ("VI", "VII", "VIII", "IX", "X")
MARKS_SUBJECTS: Final = ("English", "Telugu", "Mathematics", "Science", "Social studies")
MARKS_MAX: Final = Decimal("100")
MARKS_NOT_STARTED: Final = 2
MARKS_PARTIAL: Final = 2
# Of 100 students, this many fall below the pass mark in the second exam (early-warning rule
# course_low, 35 %) and this many drop by 15 points or more between the exams (course_decline).
MARKS_LOW_PER_100: Final = 5
MARKS_DROP_PER_100: Final = 5
MARKS_ABSENT_PER_1000: Final = 8


@dataclass(frozen=True, slots=True)
class DemoMark:
    marks: Decimal | None
    absent: bool


HALF_YEARLY_MARKED_AFTER: Final = 197  # days after the year start: a week after its first paper


def half_yearly_marked(starts_on: dt.date, today: dt.date) -> bool:
    """The teachers have had time to enter the half-yearly marks (FR-SHW-024)."""
    return today >= starts_on + dt.timedelta(days=HALF_YEARLY_MARKED_AFTER)


def demo_mark(key: str, exam_index: int, subject: str) -> DemoMark:
    """The fictional mark of one student (``key``: tenant and admission number), exam and subject.
    Pure: the same key always gives the same marks (FR-DEMO-003)."""
    profile = random.Random(f"demo-marks:{key}")  # noqa: S311 - fictional demo data
    band = profile.randrange(100)
    base = profile.randint(48, 88)
    first, second = base, base + profile.randint(-6, 6)
    if band < MARKS_LOW_PER_100:
        first, second = profile.randint(36, 46), profile.randint(18, 30)
    elif band < MARKS_LOW_PER_100 + MARKS_DROP_PER_100:
        first, second = profile.randint(70, 84), profile.randint(45, 52)
    paper = random.Random(f"demo-marks:{key}:{exam_index}:{subject}")  # noqa: S311
    if paper.randrange(1000) < MARKS_ABSENT_PER_1000:
        return DemoMark(None, True)
    centre = first if exam_index == 0 else second
    value = min(int(MARKS_MAX), max(0, centre + paper.randint(-5, 5)))
    return DemoMark(Decimal(value), False)


@dataclass(frozen=True, slots=True)
class TcRequestSpec:
    days_ago: int
    channel: Literal["paper", "phone", "in_person", "other"]
    leaving_reason: Literal["parent_request", "parent_transferred", "course_completed", "other"]
    prepare: bool
    """Move it to "in preparation" (the clerk started the TC)."""


# FR-DEMO-018 TC requests (FO-09): two overdue (7 days, D86), one recent, one received today; the
# students are the last Class X students by admission number. No TC is prepared or issued.
TC_REQUESTS: Final = (
    TcRequestSpec(12, "paper", "parent_transferred", False),
    TcRequestSpec(9, "in_person", "parent_request", True),
    TcRequestSpec(3, "phone", "parent_transferred", False),
    TcRequestSpec(0, "paper", "parent_request", False),
)

# FR-DEMO-019 one family (FM-07): two Class X students (by admission number, after the earlier-
# year dues accounts) share the first one's primary guardian, so the family counter shows two
# siblings with fees due. The link is made on the student record like staff do (FR-STU-008).
SIBLING_ACCOUNTS: Final = (10, 11)
