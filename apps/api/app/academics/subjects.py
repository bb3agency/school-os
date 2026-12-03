"""Data-principal access report contribution of the academics module (R3-1A; FR-DPDP-009,
ADR-0048 decision 6, PRV-031).

A student's attendance as monthly counts per status, their marks per exam and subject (or
"Absent"), their confirmed annual results (FT-08), their board attendance condonation requests
(FT-07) and the attendance letters the school issued to their parents (FT-07, FR-ATT-077), and
(FT-03, FT-04) the computed term and annual results with their grade, the class teacher's
report-card remarks and the report cards generated for them. Attendance registers, marks,
results and report cards are school records (``refused_official_record``): this module never
erases.

F14 (lead decision D101, PO to confirm): a staff member (kind ``member``, or kind ``staff``
through the login linked to their register entry) sees their invigilation duties: exam, date,
session and room, never the students in the room.
"""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from decimal import Decimal
from typing import Final

from sqlalchemy.orm import Session

from app.academics import attendance_letters_repository as lrepo
from app.academics import eligibility_repository as erepo
from app.academics import report_card_repository as rrepo
from app.academics import repository as repo
from app.academics import subject_repository as srepo
from app.academics import year_end_repository as yrepo
from app.core.report_format import cap_rows, fmt_count, fmt_date, fmt_text
from app.core.subjects import MAX_SECTION_ROWS, ReportSection, Subject

CLASS_KEY: Final = "attendance_and_marks"
REPORT_CLASS_KEY: Final = "report_cards"
SEATING_CLASS_KEY: Final = "exam_seating"
SEAT_COLUMNS: Final = ("Exam", "Date", "Session", "Room", "Seat")
DUTY_COLUMNS: Final = ("Exam", "Date", "Session", "Room")
COMPUTED_COLUMNS: Final = ("Period", "Subject", "Result %", "Grade")
REMARK_COLUMNS: Final = ("Period", "Remark", "Written on")
CARD_COLUMNS: Final = ("Period", "Generated on", "Status")
STATUSES: Final = ("present", "late", "half_day", "absent", "leave")
ATTENDANCE_COLUMNS: Final = ("Month", "Present", "Late", "Half day", "Absent", "On leave")
MARKS_COLUMNS: Final = ("Exam", "Held on", "Subject", "Marks", "Maximum marks")
RESULT_COLUMNS: Final = ("Confirmed on", "Result", "Marks %", "Days attended", "Reason")
CONDONATION_COLUMNS: Final = ("Recorded on", "Reason", "Attendance %", "Status", "Decided on")
CONDONATION_STATUS: Final = {
    "draft": "Being prepared",
    "sent": "Sent to the board",
    "accepted": "Accepted by the board",
    "rejected": "Rejected by the board",
    "withdrawn": "Withdrawn",
}
LETTER_COLUMNS: Final = ("Issued on", "Letter", "Attendance %", "As of", "Delivered")
LETTER_KINDS: Final = {
    "watch": "Close to the board's threshold",
    "below_threshold": "Below the board's threshold",
    "final_notice": "Final letter before the cut-off",
}
LETTER_DELIVERY: Final = {"handed": "Handed", "posted": "Posted", "whatsapp": "WhatsApp"}
RESULT_LABELS: Final = {
    "passed": "Passed",
    "promoted": "Promoted",
    "detained": "Detained",
    "not_appeared": "Not appeared",
}


def _number(value: Decimal | None) -> str:
    """``45.00`` -> ``45``, ``45.50`` -> ``45.5``."""
    if value is None:
        return fmt_text(None)
    text = f"{value:f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def _attendance(session: Session, subject: Subject) -> ReportSection | None:
    months: dict[dt.date, dict[str, int]] = defaultdict(dict)
    for month, status, count in repo.attendance_by_month(session, subject.id):
        months[month][status] = count
    if not months:
        return None
    rows = [
        (month.strftime("%B %Y"), *(fmt_count(months[month].get(s, 0)) for s in STATUSES))
        for month in sorted(months, reverse=True)
    ]
    kept, note = cap_rows(rows)
    return ReportSection(
        class_key=CLASS_KEY,
        title="Attendance by month",
        columns=ATTENDANCE_COLUMNS,
        rows=tuple(kept),
        note=note,
    )


def _marks(session: Session, subject: Subject) -> ReportSection | None:
    found, total = repo.marks_of_student(session, subject.id, limit=MAX_SECTION_ROWS)
    if total == 0:
        return None
    rows = [
        (
            fmt_text(exam.name),
            fmt_date(exam.held_on),
            fmt_text(mark.subject),
            "Absent" if mark.absent else _number(mark.marks),
            _number(mark.max_marks),
        )
        for mark, exam in found
    ]
    kept, note = cap_rows(rows, total)
    return ReportSection(
        class_key=CLASS_KEY,
        title="Exam marks",
        columns=MARKS_COLUMNS,
        rows=tuple(kept),
        note=note,
    )


def _year_results(session: Session, subject: Subject) -> ReportSection | None:
    found = yrepo.results_of_student(session, subject.id)
    if not found:
        return None
    rows = [
        (
            fmt_date(row.confirmed_at.date()),
            RESULT_LABELS.get(row.result, row.result),
            _number(row.percent),
            fmt_text(None if row.days_attended is None else str(row.days_attended)),
            fmt_text(row.reason),
        )
        for row in reversed(found)
    ]
    kept, note = cap_rows(rows)
    return ReportSection(
        class_key=CLASS_KEY,
        title="Annual results",
        columns=RESULT_COLUMNS,
        rows=tuple(kept),
        note=note,
    )


def _condonations(session: Session, subject: Subject) -> ReportSection | None:
    """FT-07 (FR-ATT-058): the board attendance condonation requests the school recorded (the
    reason category only; a typed note is shown, a supporting document is not)."""
    from app.academics.eligibility_config import load_rules  # noqa: PLC0415 - pure config

    found = erepo.condonations_of_student(session, subject.id, limit=MAX_SECTION_ROWS)
    if not found:
        return None
    labels = {r.key: r.label for r in load_rules().reasons}
    rows = [
        (
            fmt_date(row.created_at.date()),
            fmt_text(labels.get(row.reason, row.reason)),
            _number(row.percent_shown),
            CONDONATION_STATUS.get(row.status, row.status),
            fmt_date(row.decided_on) if row.decided_on else fmt_text(None),
        )
        for row in found
    ]
    kept, note = cap_rows(rows)
    return ReportSection(
        class_key=CLASS_KEY,
        title="Attendance condonation requests",
        columns=CONDONATION_COLUMNS,
        rows=tuple(kept),
        note=note,
    )


def _letters(session: Session, subject: Subject) -> ReportSection | None:
    """FT-07 (FR-ATT-077): the attendance letters the school issued about the student."""
    found = lrepo.letters_of_student(session, subject.id, limit=MAX_SECTION_ROWS)
    if not found:
        return None
    rows = [
        (
            fmt_date(row.issued_at.date()),
            LETTER_KINDS.get(row.kind, row.kind),
            _number(row.percent),
            fmt_date(row.as_of),
            LETTER_DELIVERY.get(row.delivery, row.delivery),
        )
        for row in found
    ]
    kept, note = cap_rows(rows)
    return ReportSection(
        class_key=CLASS_KEY,
        title="Attendance letters to parents",
        columns=LETTER_COLUMNS,
        rows=tuple(kept),
        note=note,
    )


def _computed(session: Session, subject: Subject) -> list[ReportSection]:
    results = rrepo.results_of_student(session, subject.id)
    found = srepo.subjects_by_id(session, {r.subject_id for r in results})
    names = {k: v.name for k, v in found.items()}
    out: list[ReportSection] = []
    if results:
        rows = [
            (
                fmt_text("Annual" if r.period == "annual" else r.period),
                fmt_text(names.get(r.subject_id)),
                _number(r.percent),
                fmt_text(r.grade),
            )
            for r in results
        ]
        kept, note = cap_rows(rows)
        out.append(
            ReportSection(
                class_key=REPORT_CLASS_KEY,
                title="Computed results",
                columns=COMPUTED_COLUMNS,
                rows=tuple(kept),
                note=note,
            )
        )
    remarks = rrepo.remarks_of_student(session, subject.id)
    if remarks:
        remark_rows = [
            (
                fmt_text("Annual" if r.period == "annual" else r.period),
                fmt_text(r.remark),
                fmt_date(r.updated_at.date()),
            )
            for r in remarks
        ]
        remark_kept, remark_note = cap_rows(remark_rows)
        out.append(
            ReportSection(
                class_key=REPORT_CLASS_KEY,
                title="Report-card remarks",
                columns=REMARK_COLUMNS,
                rows=tuple(remark_kept),
                note=remark_note,
            )
        )
    cards = rrepo.cards_with_batches_of_student(session, subject.id)
    if cards:
        card_rows = [
            (
                fmt_text("Annual" if b.period == "annual" else b.period),
                fmt_date(b.generated_at.date()),
                "Approved" if b.status == "approved" else "Waiting for approval",
            )
            for _, b in cards
        ]
        card_kept, card_note = cap_rows(card_rows)
        out.append(
            ReportSection(
                class_key=REPORT_CLASS_KEY,
                title="Report cards",
                columns=CARD_COLUMNS,
                rows=tuple(card_kept),
                note=card_note,
            )
        )
    return out


def _exam_seats(session: Session, subject: Subject) -> ReportSection | None:
    """ADR-0074 (FR-EXM-045): where the student sat each internal exam session."""
    from app.academics.exam_schedule import seats_of_student  # noqa: PLC0415 - avoids a cycle

    found = seats_of_student(session, subject.id)
    if not found:
        return None
    rows = [
        (fmt_text(s.exam_name), fmt_date(s.sits_on), s.session_label, fmt_text(s.room_name), s.seat)
        for s in found
    ]
    kept, note = cap_rows(rows)
    return ReportSection(
        class_key=SEATING_CLASS_KEY,
        title="Exam seats",
        columns=SEAT_COLUMNS,
        rows=tuple(kept),
        note=note,
    )


def _duties(session: Session, subject: Subject) -> list[ReportSection]:
    """F14 (D101): the invigilation duties of a staff member's login."""
    from app.academics.exam_schedule import duties_of_member_report  # noqa: PLC0415 - cycle
    from app.staff import service as staff  # noqa: PLC0415 - staff imports nothing of ours

    membership_id = staff.subject_login(session, subject)
    if membership_id is None:
        return []
    found = duties_of_member_report(session, membership_id)
    if not found:
        return []
    rows = [
        (fmt_text(d.exam_name), fmt_date(d.sits_on), d.session_label, fmt_text(d.room_name))
        for d in found
    ]
    kept, note = cap_rows(rows)
    return [
        ReportSection(
            class_key=SEATING_CLASS_KEY,
            title="Invigilation duties",
            columns=DUTY_COLUMNS,
            rows=tuple(kept),
            note=note,
        )
    ]


def subject_report(session: Session, subject: Subject) -> list[ReportSection]:
    """The student's monthly attendance and exam marks, newest first; a staff member's
    invigilation duties; [] for other subject kinds or when nothing is recorded."""
    if subject.kind in ("member", "staff"):
        return _duties(session, subject)
    if subject.kind != "student":
        return []
    sections = [
        _attendance(session, subject),
        _marks(session, subject),
        _year_results(session, subject),
        _condonations(session, subject),
        _letters(session, subject),
        _exam_seats(session, subject),
    ]
    return [s for s in sections if s is not None] + _computed(session, subject)


__all__ = ["subject_report"]
