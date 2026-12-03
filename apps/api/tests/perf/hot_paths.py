"""The hot screens of the school console and the API calls behind them (NFR-PERF-016..025).

Each :class:`HotPath` names the request a screen sends on the large school, who sends it, and
the statement budget it must stay within (``budget``: SQL statements per request, measured on
2026-11-17 and set a few above the measurement; raise one only with a note in the PR). The same
list drives the query budgets, the EXPLAIN checks and the latency notes in
``docs/perf/large-school.md``. Synthetic data only.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from zoneinfo import ZoneInfo

from app.identity.service_token import SERVICE_TOKEN_HEADER, issue_service_token
from app.public.guards import PUBLIC_TOKEN_HEADER

Json = dict[str, Any]
IST = ZoneInfo("Asia/Kolkata")


@dataclass(frozen=True)
class HotPath:
    key: str
    screen: str
    who: str
    method: str
    path: Callable[[Any], str]
    budget: int
    body: Callable[[Any], Json] | None = None
    headers: Callable[[Any], dict[str, str]] | None = None
    repeat_limit: int = 3
    """Times one statement may repeat (query_budget.REPEAT_LIMIT); raised only for a write that
    records a fixed number of audit events, never for a list."""


def _attendance_today(s: Any) -> Json:
    today = dt.datetime.now(IST).date().isoformat()
    return {
        "entries": [
            {"student_id": str(sid), "on_date": today, "status": "present"}
            for sid in s.probe_students
        ]
    }


def _leavers_month(s: Any) -> str:
    """The month in which the probe section's leavers had their last day (large_school.py)."""
    last = dt.datetime.now(IST).date() - dt.timedelta(days=10)
    return f"/api/v1/sections/{s.probe_section}/attendance/month?month={last:%Y-%m}"


def _marks(s: Any) -> Json:
    return {
        "entries": [
            {"student_id": str(sid), "subject": subject, "max_marks": "100", "marks": "71"}
            for sid in s.probe_students
            for subject in ("English", "Mathematics")
        ],
        "reason": "Synthetic correction",
    }


HOT_PATHS: tuple[HotPath, ...] = (
    HotPath(
        "student_list",
        "Students: list of a section",
        "office_admin",
        "GET",
        lambda s: f"/api/v1/students?section_id={s.probe_section}&limit=50",
        budget=10,
    ),
    HotPath(
        "student_list_school",
        "Students: whole school, first page",
        "office_admin",
        "GET",
        lambda s: "/api/v1/students?limit=50",
        budget=10,
    ),
    HotPath(
        "student_search",
        "Students: search by name",
        "office_admin",
        "POST",
        lambda s: "/api/v1/students/search?limit=50",
        budget=10,
        body=lambda s: {"query": "venkata sai"},
    ),
    HotPath(
        "student_profile",
        "Student profile",
        "office_admin",
        "GET",
        lambda s: f"/api/v1/students/{s.probe_students[0]}",
        budget=13,
    ),
    HotPath(
        "attendance_get",
        "Attendance entry: the day's register",
        "class_teacher",
        "GET",
        lambda s: f"/api/v1/sections/{s.probe_section}/attendance",
        budget=18,
    ),
    HotPath(
        "attendance_post",
        "Attendance entry: save the day",
        "class_teacher",
        "POST",
        lambda s: f"/api/v1/sections/{s.probe_section}/attendance",
        budget=27,
        body=_attendance_today,
    ),
    HotPath(
        # Wave N1 (FR-FIT-084): every class's strength and who is away, on one page.
        "attendance_day_across",
        "Attendance: the day across classes",
        "principal",
        "GET",
        lambda s: "/api/v1/attendance/day",
        budget=16,
    ),
    HotPath(
        # Wave R1: with students who left in the month (FR-ATT-095).
        "attendance_month",
        "Attendance: the month's register",
        "class_teacher",
        "GET",
        _leavers_month,
        # Wave N1 (FR-FIT-083): 22 before the year's totals per child (stays, sections, marks) and
        # the school's name on the paper; the year and its calendar are not read again.
        budget=23,
    ),
    HotPath(
        "marks_grid",
        "Marks entry grid",
        "exam_coordinator",
        "GET",
        lambda s: f"/api/v1/sections/{s.probe_section}/exams/{s.probe_exam}/marks",
        budget=20,
    ),
    HotPath(
        "marks_post",
        "Marks entry: save two subjects",
        "exam_coordinator",
        "POST",
        lambda s: f"/api/v1/sections/{s.probe_section}/exams/{s.probe_exam}/marks",
        budget=29,
        body=_marks,
    ),
    HotPath(
        "fee_dues",
        "Fees: dues list of a section",
        "accountant",
        "GET",
        lambda s: f"/api/v1/fees/dues?section_id={s.probe_section}",
        budget=29,
    ),
    HotPath(
        "fee_dues_school",
        "Fees: dues list, whole school",
        "accountant",
        "GET",
        lambda s: "/api/v1/fees/dues",
        budget=25,
    ),
    HotPath(
        "fee_statement",
        "Fees: student ledger",
        "accountant",
        "GET",
        lambda s: f"/api/v1/fees/accounts/{s.accounts[0]}/statement",
        budget=12,
    ),
    HotPath(
        "fee_account",
        "Fees: student dues at the counter",
        "accountant",
        "GET",
        lambda s: f"/api/v1/fees/accounts/{s.accounts[0]}",
        budget=24,
    ),
    HotPath(
        "dq_findings",
        "DQ findings list",
        "office_admin",
        "GET",
        lambda s: "/api/v1/dq/findings?limit=50",
        # FR-FIT-064: each student's class: year, sections, classes, enrolments, once per page.
        budget=11,
    ),
    HotPath(
        "home_dq_summary",
        "Home: checks summary",
        "principal",
        "GET",
        lambda s: "/api/v1/dq/summary",
        budget=9,
    ),
    HotPath(
        "home_changes",
        "Home: pending change requests",
        "principal",
        "GET",
        lambda s: "/api/v1/change-requests?status=pending&limit=50",
        budget=9,
    ),
    HotPath(
        "home_fee_day",
        "Home: today's collections",
        "accountant",
        "GET",
        lambda s: "/api/v1/fees/reports/daily",
        budget=16,
    ),
    HotPath(
        "certificates_list",
        "Certificates list",
        "office_admin",
        "GET",
        lambda s: "/api/v1/certificates?limit=50",
        budget=9,
    ),
    HotPath(
        # FR-CERT-014: issuing is a write (NFR-PERF-002); a bonafide certificate issues at once
        # (no approval), so every call adds one to the register. It records four audit events
        # (each one chain step of the same statements, two tenant lookups each), not a row loop.
        "certificate_issue",
        "Certificates: issue a bonafide certificate",
        "office_admin",
        "POST",
        lambda s: f"/api/v1/students/{s.probe_students[0]}/certificates",
        budget=60,
        body=lambda s: {"certificate_type": "bonafide", "inputs": {"purpose": "scholarship"}},
        repeat_limit=8,
    ),
    HotPath(
        "certificates_register",
        "Certificate issue register (print)",
        "principal",
        "GET",
        lambda s: f"/api/v1/registers/certificates?academic_year_id={s.current_year}",
        budget=16,
    ),
    HotPath(
        "documents_list",
        "Documents list",
        "office_admin",
        "GET",
        lambda s: "/api/v1/documents?limit=50",
        budget=10,
    ),
    HotPath(
        # Wave R1: every row a restricted file, whose content the teacher may open only when it is
        # about the own class (FR-IAM-038): asked once for the page, never per row.
        "documents_list_class_scope",
        "Documents list: restricted files of a class teacher",
        "class_teacher",
        "GET",
        lambda s: "/api/v1/documents?limit=50&purpose=evidence",
        budget=19,
    ),
    HotPath(
        # Wave R1: the page a parent opens from a fee reminder (US-2403); no user, a link token.
        "parent_dues",
        "Parent link: what is due",
        "owner",
        "GET",
        lambda s: "/api/v1/public/links/current",
        budget=39,
        headers=lambda s: {
            SERVICE_TOKEN_HEADER: issue_service_token(),
            PUBLIC_TOKEN_HEADER: s.dues_key,
        },
        repeat_limit=4,  # the school's own row: its name, languages, settings and phone
    ),
)


def call(api: Any, school: Any, hp: HotPath) -> Any:
    kwargs: dict[str, Any] = {}
    if hp.body is not None:
        kwargs["json"] = hp.body(school)
    headers = hp.headers(school) if hp.headers else None
    return api.call(school.people[hp.who], hp.method, hp.path(school), headers=headers, **kwargs)
