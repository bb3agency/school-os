"""A synthetic large school for the hot-path budgets (NFR-PERF-016..025; synthetic data only).

Loaded by path from ``tests/perf/conftest.py`` (pytest runs with ``--import-mode=importlib``).
:func:`build` makes, once per session, a school the size the pilots expect:

    3 academic years   this one and the two before it, 1 June to 31 May (so today is always a
                       day of the current year, whenever the suite runs)
    12 classes         I..XII, 5 sections each per year (60 sections a year)
    2,500 students     names from ``app.devtools.names``; enrolled in each year they were at
                       school (class - 1 the year before, class - 2 the year before that)
    120 staff          owner, principal, office admin, accountant, exam coordinator, one class
                       teacher per current section, subject teachers for the rest
    attendance         every student, every Monday-Saturday of each year (the current one up
                       to yesterday): about 1.6 million marks
    marks              4 exams a year x 6 catalogue subjects x every enrolled student
    fees               one active plan per class of the current year applied to every student
                       (accounts and charges through ``app.fees.service``), plus cash receipts
                       through the service for the first students of the probe section
    DQ findings        one or two per student (rules DQ-002/DQ-003 shape)
    certificates       issued bonafide/study certificates (register rows) and pending requests
    documents          circulars and register scans with one ready version each, plus restricted
                       files given to the probe section or linked to its students
    values             40 values for every student outside the probe section (a year of use)
    leavers            three more students who left the probe section ten days ago
    WhatsApp           connected; a parent with a phone and an opt-in per student, two dozen
                       sent notices to every family (history), inbound messages, a few STOPs

The probe section (Class X-A of the current year) gets its students through
``app.students.service`` (values from two sources and a guardian), so the profile and
attendance screens see real-shaped rows; everything else is bulk-inserted with the admin engine
(the shape the services write, much faster). A smaller "noise" school with its own students,
attendance and findings shares the tables, as on the shared tier, so plans are checked against
more than one tenant. Builds in about a minute; ``ANALYZE`` runs at the end.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import importlib.util
import json
import random
import sys
import uuid
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from typing import Any

from sqlalchemy import Engine, text

from app.core.db import tenant_session
from app.core.textnorm import comparison_key
from app.devtools.names import generate_name
from app.fees import service as fees
from app.fees.schemas import (
    FeePlanCreate,
    HeadCreate,
    InstalmentIn,
    PlanApplyIn,
    PlanLineIn,
    ReceiptCreate,
)
from app.public import service as public
from app.students import crypto
from app.students import service as students
from app.students.schemas import GuardianCreate, StudentCreate, ValueIn
from app.students.search import translit_key
from app.tenancy import service as tenancy
from app.tenancy.schemas import AcademicYearCreate, ClassCreate, SectionCreate

_HERE = Path(__file__).resolve()


def _load(name: str, path: Path) -> ModuleType:
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


W = _load("sos_test_api_world", _HERE.parents[1] / "api" / "world.py")
SW = _load("sos_test_student_world", _HERE.parents[1] / "students" / "student_world.py")
F = _load("sos_test_fees_support", _HERE.parents[1] / "fees" / "support.py")
S = _load("sos_test_messaging_sends_support", _HERE.parents[1] / "messaging" / "sends_support.py")

CLASSES = ("I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII")
SECTION_NAMES = ("A", "B", "C", "D", "E")


def _years(today: dt.date) -> tuple[tuple[str, dt.date, dt.date, bool], ...]:
    """(label, starts, ends, current) of the academic year of ``today`` and the two before it."""
    first = today.year if today.month >= 6 else today.year - 1
    return tuple(
        (f"{y}-{(y + 1) % 100:02d}", dt.date(y, 6, 1), dt.date(y + 1, 5, 31), y == first)
        for y in range(first - 2, first + 1)
    )


YEARS = _years(F.today())
SUBJECTS = (
    ("ENG", "English"),
    ("TEL", "Telugu"),
    ("HIN", "Hindi"),
    ("MAT", "Mathematics"),
    ("SCI", "Science"),
    ("SOC", "Social studies"),
)
EXAMS = ("Formative 1", "Formative 2", "Summative 1", "Formative 3")
PROBE_CLASS, PROBE_SECTION = "X", "A"
PROBE_STUDENTS = 42
RECEIPTS = 20
STAFF = 120
LEAVERS = 3
VALUES_PER_STUDENT = 40
NOTICES_SENT = 24
INBOUND = 6000


@dataclass(frozen=True)
class Size:
    students: int = 2500
    years: int = 3
    staff: int = STAFF
    fees: bool = True
    probe_via_service: bool = True
    messaging: bool = True


LARGE = Size()
NOISE = Size(students=1200, years=1, staff=8, fees=False, probe_via_service=False, messaging=False)


@dataclass
class LargeSchool:
    tenant_id: uuid.UUID
    people: dict[str, Any] = field(default_factory=dict)
    years: dict[str, uuid.UUID] = field(default_factory=dict)
    classes: dict[str, uuid.UUID] = field(default_factory=dict)
    sections: dict[tuple[str, str, str], uuid.UUID] = field(default_factory=dict)
    exams: dict[tuple[str, str], uuid.UUID] = field(default_factory=dict)
    probe_students: list[uuid.UUID] = field(default_factory=list)
    accounts: list[uuid.UUID] = field(default_factory=list)
    leavers: list[uuid.UUID] = field(default_factory=list)
    guardians: list[uuid.UUID] = field(default_factory=list)
    """One parent with a phone and an opt-in per student, the probe section's first."""
    dues_key: str = ""
    """The parent link of the first probe account's dues page."""
    counts: dict[str, int] = field(default_factory=dict)

    @property
    def current_year(self) -> uuid.UUID:
        return self.years[YEARS[-1][0]]

    @property
    def probe_section(self) -> uuid.UUID:
        return self.sections[(YEARS[-1][0], PROBE_CLASS, PROBE_SECTION)]

    @property
    def probe_exam(self) -> uuid.UUID:
        return self.exams[(YEARS[-1][0], EXAMS[0])]


def _yesterday() -> dt.date:
    today: dt.date = F.today()
    return today - dt.timedelta(days=1)


def _structure(school: LargeSchool, owner: Any, size: Size) -> None:
    years = YEARS[-size.years :]
    with tenant_session(school.tenant_id, owner.user_id) as db:
        for label, starts, ends, current in years:
            school.years[label] = tenancy.create_academic_year(
                db,
                AcademicYearCreate(label=label, starts_on=starts, ends_on=ends, is_current=current),
            ).id
        for order, code in enumerate(CLASSES, start=1):
            school.classes[code] = tenancy.create_class(
                db, ClassCreate(code=code, display_en=f"Class {code}", sort_order=order * 10)
            ).id
        for label, *_ in years:
            for code in CLASSES:
                for name in SECTION_NAMES:
                    school.sections[(label, code, name)] = tenancy.create_section(
                        db,
                        SectionCreate(
                            academic_year_id=school.years[label],
                            class_id=school.classes[code],
                            name=name,
                        ),
                    ).id


def _staff(school: LargeSchool, admin: Engine, size: Size) -> None:
    add = W.add_member
    tid = school.tenant_id
    for role in ("principal", "office_admin", "accountant", "exam_coordinator"):
        school.people[role] = add(admin, tid, [role])
    current = YEARS[-1][0]
    current_sections = [(c, n) for c in CLASSES for n in SECTION_NAMES]
    made = 5
    for code, name in current_sections:
        if made >= size.staff:
            break
        sec = school.sections[(current, code, name)]
        person = add(admin, tid, ["class_teacher"], scopes=[("section", sec)])
        if (code, name) == (PROBE_CLASS, PROBE_SECTION):
            school.people["class_teacher"] = person
        made += 1
    i = 0
    while made < size.staff:
        code = CLASSES[i % len(CLASSES)]
        add(admin, tid, ["teacher"], scopes=[("class", school.classes[code])])
        made += 1
        i += 1


def _probe_students(school: LargeSchool, size: Size) -> None:
    """The probe section's students through the real service (two sources, one guardian)."""
    rng = random.Random(20261116)
    owner = school.people["owner"]
    ctx = SW.ctx_for(school.tenant_id, owner, "office_admin")
    with tenant_session(school.tenant_id, owner.user_id) as db:
        for i in range(PROBE_STUDENTS if size.probe_via_service else 0):
            name = generate_name(rng)
            father = generate_name(rng, gender="m")
            reg, aad = "admission_register", "udise_plus"
            dob = dt.date(2011, 1, 1) + dt.timedelta(days=rng.randrange(700))
            values = [
                ValueIn(attribute_key="full_name", source=reg, value=name.canonical),
                ValueIn(attribute_key="full_name", source=aad, value=name.canonical),
                ValueIn(attribute_key="dob", source=reg, value=dob.isoformat()),
                ValueIn(attribute_key="dob", source=aad, value=dob.isoformat()),
                ValueIn(attribute_key="gender", source=reg, value="male"),
                ValueIn(attribute_key="father_name", source=reg, value=father.canonical),
                ValueIn(attribute_key="admission_no", source=reg, value=f"P/{i:04d}"),
            ]
            out = students.create_student(
                db, ctx, StudentCreate(values=values, section_id=school.probe_section)
            )
            students.add_guardian(
                db,
                ctx,
                out.id,
                GuardianCreate(relationship="father", full_name=father.canonical),
            )
            school.probe_students.append(out.id)


def _bulk_students(school: LargeSchool, admin: Engine, size: Size) -> None:
    """The other students, enrolled in each year they were at school (bulk insert)."""
    rng = random.Random(hash(school.tenant_id) & 0xFFFF)
    labels = [y[0] for y in YEARS[-size.years :]]
    current = labels[-1]
    others = [
        (c, n)
        for c in CLASSES
        for n in SECTION_NAMES
        if not (size.probe_via_service and (c, n) == (PROBE_CLASS, PROBE_SECTION))
    ]
    remaining = size.students - (PROBE_STUDENTS if size.probe_via_service else 0)
    rows, profiles, enrolments = [], [], []
    rolls: dict[uuid.UUID, int] = {}
    for i in range(remaining):
        sid = uuid.uuid4()
        code, sname = others[i % len(others)]
        name = generate_name(rng)
        father = generate_name(rng, gender="m")
        full = name.canonical
        section = school.sections[(current, code, sname)]
        rows.append({"id": sid, "t": school.tenant_id, "adm": f"L/{i:05d}"})
        profiles.append(
            {
                "t": school.tenant_id,
                "s": sid,
                "full": full,
                "norm": comparison_key(full),
                "translit": translit_key([full, name.canonical]),
                "father": comparison_key(father.canonical),
                "section": section,
                "dob": dt.date(2009, 1, 1) + dt.timedelta(days=rng.randrange(3000)),
            }
        )
        level = CLASSES.index(code)
        for back, label in enumerate(reversed(labels)):
            if level - back < 0:
                break
            sec = school.sections[(label, CLASSES[level - back], sname)]
            rolls[sec] = rolls.get(sec, 0) + 1
            enrolments.append(
                {
                    "id": uuid.uuid4(),
                    "t": school.tenant_id,
                    "s": sid,
                    "sec": sec,
                    "y": school.years[label],
                    "roll": str(rolls[sec]),
                    "st": "active" if label == current else "completed",
                }
            )
    with admin.begin() as c:
        c.execute(
            text("INSERT INTO sis.students (id, tenant_id, admission_no) VALUES (:id, :t, :adm)"),
            rows,
        )
        c.execute(
            text(
                "INSERT INTO sis.student_profiles (tenant_id, student_id, full_name, "
                "full_name_norm, full_name_translit, father_name_norm, current_section_id, "
                "status, dob, gender, search_tsv) VALUES (:t, :s, :full, :norm, :translit, "
                ":father, :section, 'active', :dob, 'female', to_tsvector('simple', :norm))"
            ),
            profiles,
        )
        c.execute(
            text(
                "INSERT INTO sis.enrollments (id, tenant_id, student_id, section_id, "
                "academic_year_id, roll_no, status) VALUES (:id, :t, :s, :sec, :y, :roll, :st)"
            ),
            enrolments,
        )
    school.counts["students"] = remaining + len(school.probe_students)
    school.counts["enrollments"] = len(enrolments) + len(school.probe_students)


def _attendance(school: LargeSchool, admin: Engine, size: Size) -> None:
    """Every enrolled student, Monday to Saturday, from the year's start to its end (the
    current year up to yesterday); about one absence in twelve."""
    recorder = school.people["owner"].user_id
    with admin.begin() as c:
        for label, starts, ends, _current in YEARS[-size.years :]:
            last = min(ends, _yesterday())
            c.execute(
                text(
                    "INSERT INTO sis.attendance_marks (id, tenant_id, student_id, section_id, "
                    "on_date, status, recorded_by) "
                    "SELECT gen_random_uuid(), e.tenant_id, e.student_id, e.section_id, d::date, "
                    "CASE WHEN abs(hashtext(e.student_id::text || d::date::text)) % 12 = 0 "
                    "THEN 'absent' ELSE 'present' END, :rec "
                    "FROM sis.enrollments e "
                    "CROSS JOIN generate_series(CAST(:a AS date), CAST(:b AS date), "
                    "interval '1 day') d "
                    "WHERE e.tenant_id = :t AND e.academic_year_id = :y "
                    "AND extract(isodow FROM d) < 7"
                ),
                {
                    "t": school.tenant_id,
                    "y": school.years[label],
                    "a": starts,
                    "b": last,
                    "rec": recorder,
                },
            )
        school.counts["attendance_marks"] = int(
            c.execute(
                text("SELECT count(*) FROM sis.attendance_marks WHERE tenant_id = :t"),
                {"t": school.tenant_id},
            ).scalar_one()
        )


def _subjects_and_marks(school: LargeSchool, admin: Engine, size: Size) -> None:
    """Six catalogue subjects per class and year; four exams a year with every student's
    marks (the last exam of the current year is not written yet)."""
    owner = school.people["owner"].user_id
    tid = school.tenant_id
    with admin.begin() as c:
        for label, starts, _ends, current in YEARS[-size.years :]:
            yid = school.years[label]
            subject_rows = [
                {
                    "id": uuid.uuid4(),
                    "t": tid,
                    "y": yid,
                    "c": school.classes[code],
                    "code": scode,
                    "name": sname,
                    "pos": pos,
                    "u": owner,
                }
                for code in CLASSES
                for pos, (scode, sname) in enumerate(SUBJECTS)
            ]
            c.execute(
                text(
                    "INSERT INTO sis.subjects (id, tenant_id, academic_year_id, class_id, code, "
                    "name, position, created_by, updated_by) "
                    "VALUES (:id, :t, :y, :c, :code, :name, :pos, :u, :u)"
                ),
                subject_rows,
            )
            for n, exam in enumerate(EXAMS):
                eid = uuid.uuid4()
                held = starts + dt.timedelta(days=30 + 45 * n)
                school.exams[(label, exam)] = eid
                c.execute(
                    text(
                        "INSERT INTO sis.exams (id, tenant_id, academic_year_id, name, held_on, "
                        "created_by) VALUES (:i, :t, :y, :n, :h, :u)"
                    ),
                    {"i": eid, "t": tid, "y": yid, "n": exam, "h": held, "u": owner},
                )
                if current and held >= _yesterday():
                    continue
                c.execute(
                    text(
                        "INSERT INTO sis.exam_marks (id, tenant_id, exam_id, student_id, "
                        "section_id, subject, subject_id, max_marks, marks, absent, "
                        "recorded_by) "
                        "SELECT gen_random_uuid(), e.tenant_id, :x, e.student_id, e.section_id, "
                        "s.name, s.id, 100, "
                        "CASE WHEN abs(hashtext(e.student_id::text || s.code)) % 40 = 0 "
                        "THEN NULL ELSE 35 + abs(hashtext(e.student_id::text || s.code || :x2)) "
                        "% 66 END, abs(hashtext(e.student_id::text || s.code)) % 40 = 0, :u "
                        "FROM sis.enrollments e JOIN core.sections sec "
                        "ON sec.tenant_id = e.tenant_id AND sec.id = e.section_id "
                        "JOIN sis.subjects s ON s.tenant_id = e.tenant_id "
                        "AND s.academic_year_id = e.academic_year_id AND s.class_id = sec.class_id "
                        "WHERE e.tenant_id = :t AND e.academic_year_id = :y"
                    ),
                    {"x": eid, "x2": str(eid), "t": tid, "y": yid, "u": owner},
                )
        school.counts["exam_marks"] = int(
            c.execute(
                text("SELECT count(*) FROM sis.exam_marks WHERE tenant_id = :t"), {"t": tid}
            ).scalar_one()
        )


def _fees(school: LargeSchool, admin: Engine) -> None:
    """Heads, one active plan per class (two instalments, the first overdue), applied to every
    student, and cash receipts for the first probe students (all through the fee service)."""
    F.enable(admin, school.tenant_id)
    acc = school.people["accountant"]
    ctx = SW.ctx_for(school.tenant_id, acc, "accountant")
    year = school.current_year
    _, starts, ends, _ = YEARS[-1]
    today = F.today()
    with tenant_session(school.tenant_id, acc.user_id) as db:
        tui = fees.create_head(
            db, ctx, HeadCreate(code="TUI", name="Tuition fee", kind="tuition", gst_exempt=True)
        ).id
        exm = fees.create_head(
            db, ctx, HeadCreate(code="EXM", name="Exam fee", kind="exam", gst_exempt=True)
        ).id
        annual = {tui: Decimal("24000.00"), exm: Decimal("2000.00")}
        for code in CLASSES:
            plan = fees.create_plan(
                db,
                ctx,
                FeePlanCreate(
                    academic_year_id=year,
                    class_id=school.classes[code],
                    name=f"Class {code} fees",
                    lines=[PlanLineIn(head_id=h, annual_amount=a) for h, a in annual.items()],
                    instalments=[
                        InstalmentIn(
                            instalment_no=1,
                            label="Term 1",
                            due_on=max(today - dt.timedelta(days=30), starts),
                            amounts={h: a / 2 for h, a in annual.items()},
                        ),
                        InstalmentIn(
                            instalment_no=2,
                            label="Term 2",
                            due_on=min(today + dt.timedelta(days=30), ends),
                            amounts={h: a / 2 for h, a in annual.items()},
                        ),
                    ],
                ),
            )
            plan = fees.activate_plan(db, ctx, plan.id, expected_version=plan.version)
            fees.apply_plan(db, ctx, plan.id, PlanApplyIn(include_past_instalments=True))
    with admin.connect() as c:
        school.accounts = [
            r[0]
            for r in c.execute(
                text(
                    "SELECT a.id FROM fin.student_fee_accounts a WHERE a.tenant_id = :t "
                    "AND a.student_id = ANY(:s) ORDER BY a.id"
                ),
                {"t": school.tenant_id, "s": school.probe_students},
            )
        ]
    for i, account in enumerate(school.accounts[:RECEIPTS]):
        with tenant_session(school.tenant_id, acc.user_id) as db:
            fees.issue_receipt(
                db,
                ctx,
                ReceiptCreate(
                    account_id=account, amount=Decimal(2000 + 500 * (i % 4)), mode="cash"
                ),
            )
    with admin.connect() as c:
        for table in ("student_fee_accounts", "ledger_entries", "receipts"):
            school.counts[f"fin_{table}"] = int(
                c.execute(
                    text(f"SELECT count(*) FROM fin.{table} WHERE tenant_id = :t"),
                    {"t": school.tenant_id},
                ).scalar_one()
            )


def _hex(*parts: object) -> str:
    return hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()


def _findings(school: LargeSchool, admin: Engine) -> None:
    """Open DQ findings: a date-of-birth blocker for every third student, a gender finding for
    every fifth (the rows the engine writes for those rules)."""
    tid = school.tenant_id
    with admin.begin() as c:
        ids = [
            r[0]
            for r in c.execute(
                text("SELECT id FROM sis.students WHERE tenant_id = :t ORDER BY id"), {"t": tid}
            )
        ]
        rows = []
        # The certificate_issue hot path's student (FR-CERT-014) stays issuable: a blocker on it
        # would refuse the issue (409 certificate_blocked), and bulk ids are random, so without
        # this the probe student would sometimes be "every third".
        issuable = set(school.probe_students[:1])
        for n, sid in enumerate(ids):
            if sid in issuable:
                continue
            for rule, attr, sev, every in (
                ("DQ-002", "dob", "blocker", 3),
                ("DQ-003", "gender", "high", 5),
            ):
                if n % every:
                    continue
                rows.append(
                    {
                        "i": uuid.uuid4(),
                        "t": tid,
                        "fp": _hex(tid, sid, rule),
                        "s": sid,
                        "r": rule,
                        "a": attr,
                        "sev": sev,
                        "h": _hex(sid, rule, "conflict"),
                    }
                )
        c.execute(
            text(
                "INSERT INTO sis.dq_findings (id, tenant_id, fingerprint, student_id, rule_id, "
                "rule_version, attribute_key, sources, severity, status, explanation_code, "
                "route_codes, conflict_hash) VALUES (:i, :t, :fp, :s, :r, 1, :a, "
                "ARRAY['admission_register', 'aadhaar_as_printed'], :sev, 'open', :r, "
                "ARRAY['ROUTE-UIDAI', 'ROUTE-SCHOOL-CR'], :h)"
            ),
            rows,
        )
    school.counts["dq_findings"] = len(rows)


def _content(kind: str, no: int, n: int) -> dict[str, Any]:
    """The frozen printed values of an issued certificate (CertificateContent's shape)."""
    title = "Bonafide certificate" if kind == "bonafide" else "Study certificate"
    return {
        "certificate_type": kind,
        "title_en": title,
        "title_te": title,
        "serial": f"{kind[:2].upper()}/2026-27/{no:04d}",
        "academic_year_label": "2026-27",
        "issued_on": "2026-11-06",
        "school_name_en": "Synthetic Large Model School",
        "school_name_te": "Synthetic Large Model School",
        "school_address_en": "Synthetic road 1",
        "school_address_te": "Synthetic road 1",
        "school_affiliation": "Synthetic board",
        "school_place": "Synthetic town",
        "student_name": f"Synthetic Student {n:05d}",
        "admission_no": f"L/{n:05d}",
        "class_label_en": "Class X",
        "class_label_te": "Class X",
        "fields": [],
        "details": [],
        "blanks": [],
    }


def _certificates(school: LargeSchool, admin: Engine) -> None:
    """Issued bonafide and study certificates of the current year for every fourth student
    (register rows) and pending conduct requests for every tenth."""
    tid = school.tenant_id
    issuer = school.people["principal"].membership_id
    clerk = school.people["office_admin"].membership_id
    year = school.current_year
    with admin.begin() as c:
        ids = [
            r[0]
            for r in c.execute(
                text("SELECT id FROM sis.students WHERE tenant_id = :t ORDER BY id"), {"t": tid}
            )
        ]
        issued, pending = [], []
        serial = {"bonafide": 0, "study": 0}
        for n, sid in enumerate(ids):
            if n % 4 == 0:
                kind = "bonafide" if n % 8 == 0 else "study"
                serial[kind] += 1
                issued.append(
                    {
                        "i": uuid.uuid4(),
                        "t": tid,
                        "s": sid,
                        "k": kind,
                        "y": year,
                        "no": serial[kind],
                        "serial": f"{kind[:2].upper()}/2026-27/{serial[kind]:04d}",
                        "sha": hashlib.sha256(f"{sid}{kind}".encode()).digest(),
                        "content": json.dumps(_content(kind, serial[kind], n)),
                        "req": clerk,
                        "iss": issuer,
                    }
                )
            if n % 10 == 0:
                pending.append({"i": uuid.uuid4(), "t": tid, "s": sid, "req": clerk})
        c.execute(
            text(
                "INSERT INTO sis.certificates (id, tenant_id, student_id, certificate_type, "
                "status, academic_year_id, serial_no, serial, content, content_sha256, "
                "template_version, requested_by, issued_by, issued_at) VALUES (:i, :t, :s, :k, "
                "'issued', :y, :no, :serial, CAST(:content AS jsonb), :sha, 'v1', "
                ":req, :iss, now() - interval '10 days')"
            ),
            issued,
        )
        c.execute(
            text(
                "INSERT INTO sis.certificates (id, tenant_id, student_id, certificate_type, "
                "requested_by) VALUES (:i, :t, :s, 'conduct', :req)"
            ),
            pending,
        )
        # The serial counters the issued rows used, as issuing keeps them (FR-CERT-006): the
        # certificate_issue hot path (FR-CERT-014) takes the next number, not a used one.
        c.execute(
            text(
                "INSERT INTO sis.certificate_counters (id, tenant_id, certificate_type, "
                "academic_year_id, last_no) VALUES (:i, :t, :k, :y, :n)"
            ),
            [
                {"i": uuid.uuid4(), "t": tid, "k": kind, "y": year, "n": last}
                for kind, last in serial.items()
            ],
        )
    school.counts["certificates"] = len(issued) + len(pending)


def _documents(school: LargeSchool, admin: Engine, n: int = 1500) -> None:
    """Circulars and register scans (school-wide ACL default) with one ready version each."""
    tid = school.tenant_id
    owner = school.people["owner"].user_id
    docs, versions = [], []
    for i in range(n):
        did, vid = uuid.uuid4(), uuid.uuid4()
        kind = "circular" if i % 3 else "register_scan"
        docs.append(
            {
                "i": did,
                "t": tid,
                "p": kind,
                "d": kind,
                "title": f"Synthetic {kind.replace('_', ' ')} {i:04d}",
                "u": owner,
                "y": school.current_year if i % 2 else None,
            }
        )
        versions.append(
            {
                "i": vid,
                "t": tid,
                "d": did,
                "k": f"t/{tid}/docs/{did}/v1/original.pdf",
                "sha": hashlib.sha256(str(did).encode()).digest(),
                "u": owner,
            }
        )
    with admin.begin() as c:
        c.execute(
            text(
                "INSERT INTO kb.documents (id, tenant_id, purpose, doc_type, title, "
                "academic_year_id, language, sensitivity, created_by) "
                "VALUES (:i, :t, :p, :d, :title, :y, 'en', 'C1', :u)"
            ),
            docs,
        )
        c.execute(
            text(
                "INSERT INTO kb.document_versions (id, tenant_id, document_id, version_no, "
                "object_key, sha256, mime_type, size_bytes, page_count, status, created_by) "
                "VALUES (:i, :t, :d, 1, :k, :sha, 'application/pdf', 20480, 1, 'ready', :u)"
            ),
            versions,
        )
        c.execute(
            text(
                "UPDATE kb.documents d SET current_version_id = v.id FROM kb.document_versions v "
                "WHERE v.tenant_id = d.tenant_id AND v.document_id = d.id AND d.tenant_id = :t"
            ),
            {"t": tid},
        )
    school.counts["documents"] = n


def _leavers(school: LargeSchool, admin: Engine) -> None:
    """Students who left the probe section ten days ago; their marks of the last weeks stay in
    its register (FR-ATT-089, FR-ATT-095)."""
    tid, owner = school.tenant_id, school.people["owner"]
    _, starts, _, _ = YEARS[-1]
    last = max(starts, F.today() - dt.timedelta(days=10))
    ctx = SW.ctx_for(tid, owner, "office_admin")
    with tenant_session(tid, owner.user_id) as db:
        for i in range(LEAVERS):
            values = [
                ValueIn(attribute_key=k, source="admission_register", value=v)
                for k, v in (
                    ("full_name", f"Synthetica Leaver {'ABC'[i]}"),
                    ("dob", "2011-05-05"),
                    ("admission_no", f"Q/{i:04d}"),
                )
            ]
            out = students.create_student(
                db, ctx, StudentCreate(values=values, section_id=school.probe_section)
            )
            school.leavers.append(out.id)
    ids = {"t": tid, "s": school.leavers}
    with admin.begin() as c:
        c.execute(
            text(
                "UPDATE sis.enrollments SET status = 'transferred', started_on = :a, "
                "ended_on = :b WHERE tenant_id = :t AND student_id = ANY(:s)"
            ),
            {**ids, "a": starts, "b": last},
        )
        c.execute(
            text(
                "UPDATE sis.student_profiles SET status = 'transferred', "
                "current_section_id = NULL WHERE tenant_id = :t AND student_id = ANY(:s)"
            ),
            ids,
        )
        c.execute(
            text(
                "INSERT INTO sis.attendance_marks (id, tenant_id, student_id, section_id, "
                "on_date, status, recorded_by) SELECT gen_random_uuid(), :t, s, :sec, d::date, "
                "'present', :u FROM unnest(CAST(:s AS uuid[])) s CROSS JOIN generate_series("
                "CAST(:a AS date), CAST(:b AS date), interval '1 day') d "
                "WHERE extract(isodow FROM d) < 7"
            ),
            {**ids, "sec": school.probe_section, "u": owner.user_id, "a": starts, "b": last},
        )


def _values(school: LargeSchool, admin: Engine) -> None:
    """``sis.attribute_values`` is the largest table of a school after the registers (one value in
    twenty is backed by a document), and decided change requests pile up; without these rows the
    planner sees tiny tables."""
    owner = school.people["owner"]
    ids = {"t": school.tenant_id, "u": owner.user_id, "m": owner.membership_id}
    a_document = (
        "(SELECT d.id FROM kb.documents d WHERE d.tenant_id = s.tenant_id "
        "ORDER BY d.id OFFSET (hashtext(s.id::text) & 255) LIMIT 1)"
    )
    with admin.begin() as c:
        c.execute(
            text(
                "INSERT INTO sis.attribute_values (id, tenant_id, student_id, attribute_key, "
                "source, value_text, evidence_document_id, recorded_by) SELECT gen_random_uuid(), "
                "s.tenant_id, s.id, 'synthetic_' || n, 'manual_entry', 'Synthetic ' || n, "
                f"CASE WHEN mod(n, 20) = 0 THEN {a_document} END, :u FROM sis.students s "
                "CROSS JOIN generate_series(1, :n) n WHERE s.tenant_id = :t "
                "AND NOT s.id = ANY(CAST(:probe AS uuid[]))"
            ),
            {
                **ids,
                "n": VALUES_PER_STUDENT,
                "probe": [*school.probe_students, *school.leavers],
            },
        )
        c.execute(
            text(
                "INSERT INTO sis.change_requests (id, tenant_id, student_id, attribute_key, "
                "new_value_text, reason, evidence_document_id, status, requested_by, "
                "requested_at, decided_at, expires_at) SELECT gen_random_uuid(), s.tenant_id, "
                f"s.id, 'synthetic_1', 'Synthetic', 'Synthetic reason text', {a_document}, "
                "'cancelled', :m, now(), now(), now() + interval '30 days' "
                "FROM sis.students s WHERE s.tenant_id = :t LIMIT 2000"
            ),
            ids,
        )


def _restricted_documents(school: LargeSchool, admin: Engine, n: int = 120) -> None:
    """Restricted (C3) files the probe section's class teacher sees in the documents list: all
    given to the section, half also linked to one of its students as evidence (FR-IAM-038)."""
    tid, owner = school.tenant_id, school.people["owner"].user_id
    rows = []
    for i in range(n):
        doc = uuid.uuid4()
        rows.append(
            {
                "t": tid,
                "d": doc,
                "v": uuid.uuid4(),
                "u": owner,
                "title": f"Synthetic restricted file {i:04d}",
                "sec": str(school.probe_section),
                "h": hashlib.sha256(str(doc).encode()).digest(),
                "k": f"t/{tid}/docs/{doc}/v1/original.pdf",
                "s": school.probe_students[i % len(school.probe_students)],
                "n": i,
            }
        )
    with admin.begin() as c:
        for sql, part in (
            (
                "INSERT INTO kb.documents (id, tenant_id, purpose, doc_type, title, language, "
                "sensitivity, created_by) VALUES (:d, :t, 'evidence', 'evidence', :title, 'en', "
                "'C3', :u)",
                rows,
            ),
            (
                "INSERT INTO kb.document_versions (id, tenant_id, document_id, version_no, "
                "object_key, sha256, mime_type, size_bytes, page_count, status, created_by) "
                "VALUES (:v, :t, :d, 1, :k, :h, 'application/pdf', 20480, 1, 'ready', :u)",
                rows,
            ),
            (
                "UPDATE kb.documents SET current_version_id = :v WHERE tenant_id = :t AND id = :d",
                rows,
            ),
            (
                "INSERT INTO kb.document_acl (tenant_id, document_id, principal_type, "
                "principal_ref) VALUES (:t, :d, 'section', :sec)",
                rows,
            ),
            (
                # A value that was replaced since: the link stays, the profile does not show it.
                "INSERT INTO sis.attribute_values (id, tenant_id, student_id, attribute_key, "
                "source, value_text, evidence_document_id, recorded_by, superseded_by) "
                "SELECT gen_random_uuid(), :t, :s, av.attribute_key, av.source, 'Synthetic old', "
                ":d, :u, av.id FROM sis.attribute_values av WHERE av.tenant_id = :t "
                "AND av.student_id = :s AND av.superseded_by IS NULL "
                "ORDER BY av.attribute_key, av.source LIMIT 1",
                rows[::2],
            ),
        ):
            c.execute(text(sql), part)


def _messaging(school: LargeSchool, admin: Engine) -> None:
    """WhatsApp connected, one parent per student with a phone and a notices opt-in, half a year
    of sent notices and inbound messages. The parents' numbers go through the service's own
    encryption; the history is rows of the shape the sender leaves."""
    tid, owner = school.tenant_id, school.people["owner"]
    with S.public_origin():  # templates with a parent link need the origin
        S.M.connect(school)
        S.settings(school)
    with admin.connect() as c:
        placed: list[uuid.UUID] = list(
            c.execute(
                text(
                    "SELECT student_id FROM sis.enrollments WHERE tenant_id = :t "
                    "AND academic_year_id = :y AND status = 'active' "
                    "ORDER BY section_id <> :probe, student_id"
                ),
                {"t": tid, "y": school.current_year, "probe": school.probe_section},
            ).scalars()
        )
    rows = []
    with tenant_session(tid, owner.user_id) as db:
        for n, student_id in enumerate(placed):
            gid, phone = uuid.uuid4(), f"9{n:09d}"
            blob, version = crypto.encrypt_value(
                db, phone, table="sis.guardians", column="phone_ciphertext", row_id=gid
            )
            rows.append(
                {
                    "t": tid,
                    "g": gid,
                    "s": student_id,
                    "o": uuid.uuid4(),
                    "ct": blob,
                    "bidx": students.phone_index(db, phone, key_version=version).digest,
                    "kv": version,
                    "u": owner.user_id,
                    "m": owner.membership_id,
                }
            )
    school.guardians = [r["g"] for r in rows]
    with admin.begin() as c:
        for sql in (
            "INSERT INTO sis.guardians (id, tenant_id, full_name, full_name_norm, "
            "phone_ciphertext, phone_blind_index, key_version) VALUES (:g, :t, "
            "'Synthetic Parent', 'synthetic parent', :ct, :bidx, :kv)",
            "INSERT INTO sis.student_guardians (tenant_id, student_id, guardian_id, "
            "relationship, is_primary) VALUES (:t, :s, :g, 'mother', false)",
            "INSERT INTO msg.optins (id, tenant_id, guardian_id, category, seq, status, method, "
            "wording_version, decided_on, phone_bidx, phone_key_version, recorded_by, "
            "recorded_by_membership) VALUES (:o, :t, :g, 'notices', 1, 'opted_in', 'in_person', "
            "'synthetic-wording-v1', current_date - 60, :bidx, :kv, :u, :m)",
            "INSERT INTO msg.optins (id, tenant_id, guardian_id, category, seq, status, method, "
            "wording_version, decided_on, phone_bidx, phone_key_version, recorded_by, "
            "recorded_by_membership) VALUES (gen_random_uuid(), :t, :g, 'fees', 1, 'opted_in', "
            "'in_person', 'synthetic-wording-v1', current_date - 60, :bidx, :kv, :u, :m)",
        ):
            c.execute(text(sql), rows)
        # Every notice went to every family, the newest three days ago.
        c.execute(
            text(
                "INSERT INTO msg.messages (id, tenant_id, purpose, kind, template_key, "
                "template_version, language, guardian_id, student_id, source_type, source_id, "
                "dedupe_key, phone_bidx, phone_key_version, phone_last4, status, queued_at, "
                "sent_at, delivered_at, created_by) SELECT gen_random_uuid(), g.tenant_id, "
                "'school_notice', 'template', 'school_notice', 1, 'en', g.id, sg.student_id, "
                "'parent_notice', x.id, 'notice', g.phone_blind_index, g.key_version, '0000', "
                "'delivered', x.at, x.at + interval '5 minutes', x.at + interval '6 minutes', :u "
                "FROM sis.guardians g JOIN sis.student_guardians sg ON sg.tenant_id = g.tenant_id "
                "AND sg.guardian_id = g.id CROSS JOIN (SELECT gen_random_uuid() AS id, "
                "now() - make_interval(days => 3 + 7 * n) AS at "
                "FROM generate_series(0, :n) n) x "
                "WHERE g.tenant_id = :t AND g.phone_ciphertext IS NOT NULL"
            ),
            {"t": tid, "u": owner.user_id, "n": NOTICES_SENT - 1},
        )
        # Parents write back; every hundredth message is a STOP from a number nobody knows.
        c.execute(
            text(
                "INSERT INTO msg.inbound_events (id, tenant_id, kind, phone_bidx, "
                "phone_key_version, received_at) SELECT gen_random_uuid(), :t, "
                "CASE WHEN n % 100 = 0 THEN 'stop' ELSE 'other' END, "
                "sha256(convert_to('synthetic ' || n, 'UTF8')), :kv, "
                "now() - make_interval(mins => n * 20) FROM generate_series(1, :n) n"
            ),
            {"t": tid, "n": INBOUND, "kv": rows[0]["kv"]},
        )
        school.counts["messages"] = int(
            c.execute(
                text("SELECT count(*) FROM msg.messages WHERE tenant_id = :t"), {"t": tid}
            ).scalar_one()
        )
        child: uuid.UUID = c.execute(
            text("SELECT student_id FROM fin.student_fee_accounts WHERE id = :a"),
            {"a": school.accounts[0]},
        ).scalar_one()
    with tenant_session(tid) as db:
        issued = public.issue_parent_link(
            db,
            kind="parent_dues",
            target_id=school.accounts[0],
            guardian_id=next(r["g"] for r in rows if r["s"] == child),
        )
    assert issued.key is not None
    school.dues_key = issued.key


def build(admin: Engine, size: Size = LARGE) -> LargeSchool:
    SW.configure_keyring()
    F.install()
    school = LargeSchool(W.provision_school())
    owner = W.add_member(admin, school.tenant_id, ["owner"])
    school.people["owner"] = owner
    _structure(school, owner, size)
    _staff(school, admin, size)
    _probe_students(school, size)
    _bulk_students(school, admin, size)
    _attendance(school, admin, size)
    _subjects_and_marks(school, admin, size)
    if size.fees:
        _fees(school, admin)
    _findings(school, admin)
    _certificates(school, admin)
    _documents(school, admin, 1500 if size.fees else 600)
    if size.probe_via_service:
        _leavers(school, admin)
        _restricted_documents(school, admin)
    _values(school, admin)
    if size.messaging:
        _messaging(school, admin)
    return school


ANALYZED = (
    "sis.students",
    "sis.student_profiles",
    "sis.enrollments",
    "sis.attribute_values",
    "sis.change_requests",
    "sis.guardians",
    "sis.student_guardians",
    "sis.attendance_marks",
    "sis.exams",
    "sis.exam_marks",
    "sis.subjects",
    "sis.dq_findings",
    "sis.certificates",
    "kb.documents",
    "kb.document_versions",
    "kb.document_acl",
    "msg.messages",
    "msg.optins",
    "msg.inbound_events",
    "fin.student_fee_accounts",
    "fin.ledger_entries",
    "fin.receipts",
    "core.sections",
    "core.memberships",
)


def analyze(admin: Engine) -> None:
    with admin.connect().execution_options(isolation_level="AUTOCOMMIT") as c:
        for table in ANALYZED:
            c.execute(text(f"ANALYZE {table}"))
