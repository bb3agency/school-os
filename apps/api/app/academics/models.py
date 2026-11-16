"""Attendance, exams, marks, school calendar and report-card tables (migrations
0035_student_insights, 0084_exam_lock_enrol, 0089_school_calendar, 0106_subject_catalogue,
0114_report_cards, 0129_attendance_eligibility, 0133_attendance_letters; docs/05 §6.4).

Typed mappings for queries only; DDL (RLS, CHECKs, composite FKs, column grants, the offboarding
purge policy) lives in the migration.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import Boolean, Date, Integer, LargeBinary, Numeric, SmallInteger, Text, Uuid, text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.model_base import Base


class AttendanceMark(Base):
    __tablename__ = "attendance_marks"
    __table_args__ = {"schema": "sis"}  # noqa: RUF012

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    student_id: Mapped[uuid.UUID]
    section_id: Mapped[uuid.UUID]
    on_date: Mapped[dt.date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(Text, server_default=text("'mark'"))
    recorded_by: Mapped[uuid.UUID]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))
    updated_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))


class Exam(Base):
    __tablename__ = "exams"
    __table_args__ = {"schema": "sis"}  # noqa: RUF012

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    academic_year_id: Mapped[uuid.UUID]
    name: Mapped[str] = mapped_column(Text)
    held_on: Mapped[dt.date] = mapped_column(Date)
    # FT-01 (0083): locked exams refuse marks writes; the last unlock and its reason.
    locked_at: Mapped[dt.datetime | None]
    locked_by: Mapped[uuid.UUID | None]
    unlocked_at: Mapped[dt.datetime | None]
    unlocked_by: Mapped[uuid.UUID | None]
    unlock_reason: Mapped[str | None] = mapped_column(Text)
    # FT-03 (0110): what the exam is in an assessment scheme (both or neither).
    scheme_key: Mapped[str | None] = mapped_column(Text)
    exam_type: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))
    updated_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))


class ExamMark(Base):
    __tablename__ = "exam_marks"
    __table_args__ = {"schema": "sis"}  # noqa: RUF012

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    exam_id: Mapped[uuid.UUID]
    student_id: Mapped[uuid.UUID]
    section_id: Mapped[uuid.UUID]
    subject: Mapped[str] = mapped_column(Text)
    # FT-02 (0106): the catalogue subject; None for free-text papers not mapped yet.
    subject_id: Mapped[uuid.UUID | None]
    max_marks: Mapped[Decimal] = mapped_column(Numeric(6, 2))
    marks: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    absent: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    source: Mapped[str] = mapped_column(Text, server_default=text("'mark'"))
    recorded_by: Mapped[uuid.UUID]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))
    updated_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))


class ExamMarkHistory(Base):
    """One change of a stored mark (append-only; FT-01, FR-MRK-012)."""

    __tablename__ = "exam_mark_history"
    __table_args__ = {"schema": "sis"}  # noqa: RUF012

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    exam_id: Mapped[uuid.UUID]
    mark_id: Mapped[uuid.UUID]
    student_id: Mapped[uuid.UUID]
    section_id: Mapped[uuid.UUID]
    subject: Mapped[str] = mapped_column(Text)
    previous_max_marks: Mapped[Decimal] = mapped_column(Numeric(6, 2))
    previous_marks: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    previous_absent: Mapped[bool] = mapped_column(Boolean)
    new_max_marks: Mapped[Decimal] = mapped_column(Numeric(6, 2))
    new_marks: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    new_absent: Mapped[bool] = mapped_column(Boolean)
    source: Mapped[str] = mapped_column(Text)
    after_lock: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    reason: Mapped[str | None] = mapped_column(Text)
    changed_by: Mapped[uuid.UUID]
    changed_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))


class SchoolCalendar(Base):
    """One academic year's weekly pattern (FT-06, FR-CAL-001)."""

    __tablename__ = "school_calendars"
    __table_args__ = {"schema": "sis"}  # noqa: RUF012

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    academic_year_id: Mapped[uuid.UUID]
    weekly_off: Mapped[list[int]] = mapped_column(ARRAY(SmallInteger))
    saturdays_off: Mapped[list[int]] = mapped_column(ARRAY(SmallInteger))
    created_by: Mapped[uuid.UUID]
    updated_by: Mapped[uuid.UUID]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))
    updated_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))


class CalendarEntry(Base):
    """A holiday, vacation or extra working day, whole school or one class (FR-CAL-002)."""

    __tablename__ = "calendar_entries"
    __table_args__ = {"schema": "sis"}  # noqa: RUF012

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    academic_year_id: Mapped[uuid.UUID]
    class_id: Mapped[uuid.UUID | None]
    kind: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    starts_on: Mapped[dt.date] = mapped_column(Date)
    ends_on: Mapped[dt.date] = mapped_column(Date)
    suggestion_key: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))


class YearResultRow(Base):
    """A student's confirmed annual result (FT-08, 0090_year_end; FR-YRE-004)."""

    __tablename__ = "year_results"
    __table_args__ = {"schema": "sis"}  # noqa: RUF012

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    academic_year_id: Mapped[uuid.UUID]
    student_id: Mapped[uuid.UUID]
    section_id: Mapped[uuid.UUID]
    result: Mapped[str] = mapped_column(Text)
    proposed_result: Mapped[str | None] = mapped_column(Text)
    percent: Mapped[Decimal | None] = mapped_column(Numeric(4, 1))
    days_attended: Mapped[int | None] = mapped_column(Integer)
    working_days: Mapped[int | None] = mapped_column(Integer)
    reason: Mapped[str | None] = mapped_column(Text)
    rule_version: Mapped[int] = mapped_column(Integer)
    confirmed_by: Mapped[uuid.UUID]
    confirmed_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))
    created_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))
    updated_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))


class Subject(Base):
    """A subject of a class in one academic year (FT-02, FR-MRK-026)."""

    __tablename__ = "subjects"
    __table_args__ = {"schema": "sis"}  # noqa: RUF012

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    academic_year_id: Mapped[uuid.UUID]
    class_id: Mapped[uuid.UUID]
    code: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    max_marks: Mapped[Decimal] = mapped_column(Numeric(6, 2))
    optional: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    language_group: Mapped[str | None] = mapped_column(Text)
    # FT-10 (0110): the board subject codes this subject stands for (board marks pre-check).
    board_codes: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=text("'{}'"))
    position: Mapped[int] = mapped_column(SmallInteger, server_default=text("0"))
    source: Mapped[str] = mapped_column(Text, server_default=text("'school'"))
    retired_at: Mapped[dt.datetime | None]
    created_by: Mapped[uuid.UUID]
    updated_by: Mapped[uuid.UUID]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))
    updated_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))


class SubjectAllocation(Base):
    """Teacher membership x section x subject (FT-02, FR-MRK-030; not a timetable)."""

    __tablename__ = "subject_allocations"
    __table_args__ = {"schema": "sis"}  # noqa: RUF012

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    membership_id: Mapped[uuid.UUID]
    section_id: Mapped[uuid.UUID]
    subject_id: Mapped[uuid.UUID]
    created_by: Mapped[uuid.UUID]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))


class ClassScheme(Base):
    """The assessment scheme of a class in one academic year (FT-03, FR-MRK-042)."""

    __tablename__ = "class_schemes"
    __table_args__ = {"schema": "sis"}  # noqa: RUF012

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    academic_year_id: Mapped[uuid.UUID]
    class_id: Mapped[uuid.UUID]
    scheme_key: Mapped[str] = mapped_column(Text)
    scheme_version: Mapped[int] = mapped_column(Integer)
    weights: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_by: Mapped[uuid.UUID]
    updated_by: Mapped[uuid.UUID]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))
    updated_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))


class SubjectResult(Base):
    """A derived weighted result per student, subject and period (FT-03, FR-MRK-044)."""

    __tablename__ = "subject_results"
    __table_args__ = {"schema": "sis"}  # noqa: RUF012

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    academic_year_id: Mapped[uuid.UUID]
    class_id: Mapped[uuid.UUID]
    student_id: Mapped[uuid.UUID]
    subject_id: Mapped[uuid.UUID]
    period: Mapped[str] = mapped_column(Text)
    scheme_key: Mapped[str] = mapped_column(Text)
    scheme_version: Mapped[int] = mapped_column(Integer)
    percent: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    grade: Mapped[str | None] = mapped_column(Text)
    points: Mapped[int | None] = mapped_column(SmallInteger)
    components: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    exam_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(Uuid))
    computed_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))


class ReportCardSettings(Base):
    """One school's report-card settings (FT-04, FR-RC-004)."""

    __tablename__ = "report_card_settings"
    __table_args__ = {"schema": "sis"}  # noqa: RUF012

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    print_rank: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    logo_document_id: Mapped[uuid.UUID | None]
    # FR-PUB-023 (0120_parent_report_card_link): report card links for parents, off by default.
    parent_links_enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    updated_by: Mapped[uuid.UUID]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))
    updated_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))


class ReportCardRemark(Base):
    """The class teacher's remark per student and period (FT-04, FR-RC-008)."""

    __tablename__ = "report_card_remarks"
    __table_args__ = {"schema": "sis"}  # noqa: RUF012

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    academic_year_id: Mapped[uuid.UUID]
    student_id: Mapped[uuid.UUID]
    section_id: Mapped[uuid.UUID]
    period: Mapped[str] = mapped_column(Text)
    remark: Mapped[str] = mapped_column(Text)
    written_by: Mapped[uuid.UUID]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))
    updated_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))


class ReportCardBatch(Base):
    """A section's report cards for one period (FT-04, FR-RC-012)."""

    __tablename__ = "report_card_batches"
    __table_args__ = {"schema": "sis"}  # noqa: RUF012

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    academic_year_id: Mapped[uuid.UUID]
    section_id: Mapped[uuid.UUID]
    period: Mapped[str] = mapped_column(Text)
    scheme_key: Mapped[str] = mapped_column(Text)
    scheme_version: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(Text, server_default=text("'pending_approval'"))
    generation: Mapped[int] = mapped_column(Integer, server_default=text("1"))
    print_rank: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    generated_by: Mapped[uuid.UUID]
    generated_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))
    approved_by: Mapped[uuid.UUID | None]
    approved_at: Mapped[dt.datetime | None]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))
    updated_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))


class ReportCard(Base):
    """One student's frozen report card in a batch (FT-04, FR-RC-013)."""

    __tablename__ = "report_cards"
    __table_args__ = {"schema": "sis"}  # noqa: RUF012

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    batch_id: Mapped[uuid.UUID]
    student_id: Mapped[uuid.UUID]
    generation: Mapped[int] = mapped_column(Integer)
    content: Mapped[dict[str, Any]] = mapped_column(JSONB)
    content_sha256: Mapped[bytes] = mapped_column(LargeBinary)
    document_id: Mapped[uuid.UUID | None]
    pdf_generation: Mapped[int | None] = mapped_column(Integer)
    pdf_status: Mapped[str] = mapped_column(Text, server_default=text("'none'"))
    pdf_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))
    updated_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))


class EligibilitySettingsRow(Base):
    """FT-07 (0129_attendance_eligibility): a school's counting window and classes per year and
    board (FR-ATT-038)."""

    __tablename__ = "attendance_eligibility_settings"
    __table_args__ = {"schema": "sis"}  # noqa: RUF012

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    academic_year_id: Mapped[uuid.UUID]
    board: Mapped[str] = mapped_column(Text)
    starts_on: Mapped[dt.date] = mapped_column(Date)
    ends_on: Mapped[dt.date] = mapped_column(Date)
    class_codes: Mapped[list[str]] = mapped_column(ARRAY(Text))
    updated_by: Mapped[uuid.UUID]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))
    updated_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))


class CondonationRow(Base):
    """FT-07 (0129_attendance_eligibility): one condonation request of the school's register
    (FR-ATT-045..FR-ATT-054). ``reason`` is a category only; no diagnosis text is stored."""

    __tablename__ = "attendance_condonations"
    __table_args__ = {"schema": "sis"}  # noqa: RUF012

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    academic_year_id: Mapped[uuid.UUID]
    student_id: Mapped[uuid.UUID]
    section_id: Mapped[uuid.UUID]
    board: Mapped[str] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(Text)
    document_id: Mapped[uuid.UUID | None]
    note: Mapped[str | None] = mapped_column(Text)
    days_requested: Mapped[int | None] = mapped_column(SmallInteger)
    percent_shown: Mapped[Decimal | None] = mapped_column(Numeric(4, 1))
    attended_shown: Mapped[int | None] = mapped_column(SmallInteger)
    counted_shown: Mapped[int | None] = mapped_column(SmallInteger)
    rule_version: Mapped[int] = mapped_column(Integer)
    recommendation: Mapped[str | None] = mapped_column(Text)
    recommended_by: Mapped[uuid.UUID | None]
    recommended_at: Mapped[dt.datetime | None]
    status: Mapped[str] = mapped_column(Text, server_default=text("'draft'"))
    sent_on: Mapped[dt.date | None] = mapped_column(Date)
    decided_on: Mapped[dt.date | None] = mapped_column(Date)
    board_reference: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID]
    updated_by: Mapped[uuid.UUID]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))
    updated_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))


class AttendanceLetterRow(Base):
    """FT-07 (0133_attendance_letters): one parent letter of the school's append-only letter
    register (FR-ATT-061..FR-ATT-080). The figures are those printed on the letter."""

    __tablename__ = "attendance_letters"
    __table_args__ = {"schema": "sis"}  # noqa: RUF012

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    academic_year_id: Mapped[uuid.UUID]
    batch_id: Mapped[uuid.UUID]
    student_id: Mapped[uuid.UUID]
    section_id: Mapped[uuid.UUID]
    board: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(Text)
    delivery: Mapped[str] = mapped_column(Text)
    as_of: Mapped[dt.date] = mapped_column(Date)
    percent: Mapped[Decimal] = mapped_column(Numeric(4, 1))
    attended_days: Mapped[int] = mapped_column(SmallInteger)
    counted_days: Mapped[int] = mapped_column(SmallInteger)
    threshold_percent: Mapped[int] = mapped_column(SmallInteger)
    window_starts_on: Mapped[dt.date] = mapped_column(Date)
    cutoff_on: Mapped[dt.date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(Text)
    rule_version: Mapped[int] = mapped_column(Integer)
    text_version: Mapped[int] = mapped_column(Integer)
    issued_by: Mapped[uuid.UUID]
    issued_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))


__all__ = [
    "AttendanceLetterRow",
    "AttendanceMark",
    "CalendarEntry",
    "ClassScheme",
    "CondonationRow",
    "EligibilitySettingsRow",
    "Exam",
    "ExamMark",
    "ExamMarkHistory",
    "ReportCard",
    "ReportCardBatch",
    "ReportCardRemark",
    "ReportCardSettings",
    "SchoolCalendar",
    "Subject",
    "SubjectAllocation",
    "SubjectResult",
    "YearResultRow",
]
