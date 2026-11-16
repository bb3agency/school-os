"""Exam schedule, rooms, seating plans and invigilation duties (0134_exam_seating; ADR-0074;
docs/05 §6.4c).

Typed mappings for queries only; DDL (RLS, CHECKs, composite FKs, column grants, the offboarding
purge policy) lives in the migration.
"""

from __future__ import annotations

import datetime as dt
import uuid

from sqlalchemy import Boolean, Date, Integer, SmallInteger, Text, Time, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.model_base import Base


class ExamScheduleEntry(Base):
    """One paper of an exam: a class, a catalogue subject, a date, a session and a window."""

    __tablename__ = "exam_schedule_entries"
    __table_args__ = {"schema": "sis"}  # noqa: RUF012

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    exam_id: Mapped[uuid.UUID]
    class_id: Mapped[uuid.UUID]
    subject_id: Mapped[uuid.UUID]
    sits_on: Mapped[dt.date] = mapped_column(Date)
    session: Mapped[str] = mapped_column(Text)
    starts_at: Mapped[dt.time] = mapped_column(Time)
    ends_at: Mapped[dt.time] = mapped_column(Time)
    created_by: Mapped[uuid.UUID]
    updated_by: Mapped[uuid.UUID]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))
    updated_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))


class ExamRoom(Base):
    """A room of the school with its bench grid (rows x columns) and seats per bench."""

    __tablename__ = "exam_rooms"
    __table_args__ = {"schema": "sis"}  # noqa: RUF012

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    name: Mapped[str] = mapped_column(Text)
    bench_rows: Mapped[int] = mapped_column(SmallInteger)
    bench_columns: Mapped[int] = mapped_column(SmallInteger)
    seats_per_bench: Mapped[int] = mapped_column(SmallInteger)
    active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    created_by: Mapped[uuid.UUID]
    updated_by: Mapped[uuid.UUID]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))
    updated_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))


class SeatingPlan(Base):
    """One exam session's seating plan (draft or locked once printed)."""

    __tablename__ = "seating_plans"
    __table_args__ = {"schema": "sis"}  # noqa: RUF012

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    exam_id: Mapped[uuid.UUID]
    sits_on: Mapped[dt.date] = mapped_column(Date)
    session: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default=text("'draft'"))
    algorithm: Mapped[str] = mapped_column(Text)
    students: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    same_class_neighbours: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    locked_at: Mapped[dt.datetime | None]
    locked_by: Mapped[uuid.UUID | None]
    unlocked_at: Mapped[dt.datetime | None]
    unlocked_by: Mapped[uuid.UUID | None]
    unlock_reason: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID]
    updated_by: Mapped[uuid.UUID]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))
    updated_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))


class SeatingPlanRoom(Base):
    """A room of a plan, in order, with the grid as it was when the plan was made."""

    __tablename__ = "seating_plan_rooms"
    __table_args__ = {"schema": "sis"}  # noqa: RUF012

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    plan_id: Mapped[uuid.UUID]
    room_id: Mapped[uuid.UUID]
    position: Mapped[int] = mapped_column(SmallInteger)
    bench_rows: Mapped[int] = mapped_column(SmallInteger)
    bench_columns: Mapped[int] = mapped_column(SmallInteger)
    seats_per_bench: Mapped[int] = mapped_column(SmallInteger)
    created_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))


class SeatAssignment(Base):
    """One sitting student's seat in a plan."""

    __tablename__ = "seat_assignments"
    __table_args__ = {"schema": "sis"}  # noqa: RUF012

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    plan_id: Mapped[uuid.UUID]
    room_id: Mapped[uuid.UUID]
    student_id: Mapped[uuid.UUID]
    section_id: Mapped[uuid.UUID]
    bench_row: Mapped[int] = mapped_column(SmallInteger)
    bench_column: Mapped[int] = mapped_column(SmallInteger)
    bench_seat: Mapped[int] = mapped_column(SmallInteger)
    updated_by: Mapped[uuid.UUID]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))
    updated_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))


class InvigilationDuty(Base):
    """A staff membership on duty in one room of a plan."""

    __tablename__ = "invigilation_duties"
    __table_args__ = {"schema": "sis"}  # noqa: RUF012

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID]
    plan_id: Mapped[uuid.UUID]
    room_id: Mapped[uuid.UUID]
    membership_id: Mapped[uuid.UUID]
    created_by: Mapped[uuid.UUID]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=text("now()"))


__all__ = [
    "ExamRoom",
    "ExamScheduleEntry",
    "InvigilationDuty",
    "SeatAssignment",
    "SeatingPlan",
    "SeatingPlanRoom",
]
