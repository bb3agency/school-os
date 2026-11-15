"""SQLAlchemy Core tables for data-quality runs and findings (DDL in migration 0013_dq) and the
portal calendar (migration 0064_portal_calendar; ADR-0053)."""

from __future__ import annotations

from sqlalchemy import Column, Date, DateTime, Integer, MetaData, Table, Text, Uuid
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

metadata = MetaData(schema="sis")

dq_runs = Table(
    "dq_runs",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("trigger", Text, nullable=False),
    Column("event_type", Text),
    Column("scope", JSONB, nullable=False),
    Column("profile_key", Text),
    Column("status", Text, nullable=False),
    Column("started_by", Uuid),
    Column("requested_by_membership", Uuid),
    Column("created_at", DateTime(timezone=True)),
    Column("started_at", DateTime(timezone=True)),
    Column("finished_at", DateTime(timezone=True)),
    Column("stats", JSONB),
    Column("error_code", Text),
)

dq_findings = Table(
    "dq_findings",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("fingerprint", Text, nullable=False),
    Column("student_id", Uuid, nullable=False),
    Column("related_student_id", Uuid),
    Column("rule_id", Text, nullable=False),
    Column("rule_version", Integer, nullable=False),
    Column("profile_key", Text),
    Column("attribute_key", Text),
    Column("sources", ARRAY(Text), nullable=False),
    Column("match_class", Text),
    Column("severity", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("explanation_code", Text, nullable=False),
    Column("explanation_params", JSONB, nullable=False),
    Column("route_codes", ARRAY(Text), nullable=False),
    Column("details", JSONB, nullable=False),
    Column("conflict_hash", Text, nullable=False),
    Column("first_seen_run_id", Uuid),
    Column("last_seen_run_id", Uuid),
    Column("first_seen_at", DateTime(timezone=True)),
    Column("last_seen_at", DateTime(timezone=True)),
    Column("resolution", Text),
    Column("resolution_note", Text),
    Column("change_request_id", Uuid),
    Column("resolved_by", Uuid),
    Column("resolved_at", DateTime(timezone=True)),
    Column("waived_by", Uuid),
    Column("waived_at", DateTime(timezone=True)),
    Column("waived_reason", Text),
    Column("reopened_count", Integer, nullable=False),
    Column("created_at", DateTime(timezone=True)),
    Column("updated_at", DateTime(timezone=True)),
    Column("version", Integer, nullable=False),
)

# A-01: a blocker a write without evidence removed waits for a waive holder's confirmation
# (step-up) and stays unresolved until then: certificates and exports keep refusing.
NEEDS_CONFIRMATION = "needs_confirmation"
ACTIVE_STATUSES = ("open", "reopened", NEEDS_CONFIRMATION)


# --- portal calendar (ops; migration 0064_portal_calendar, FR-RDY-004..008) ---------------------

ops_metadata = MetaData(schema="ops")

portal_calendar_dates = Table(
    "portal_calendar_dates",
    ops_metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("academic_year_id", Uuid, nullable=False),
    Column("event_key", Text, nullable=False),
    Column("label", Text),
    Column("opens_on", Date, nullable=False),
    Column("closes_on", Date, nullable=False),
    Column("profile_keys", ARRAY(Text), nullable=False),
    Column("source_kind", Text, nullable=False),
    Column("document_id", Uuid),
    Column("owner_membership_id", Uuid),
    Column("confirmed_by", Uuid, nullable=False),
    Column("confirmed_by_membership", Uuid, nullable=False),
    Column("confirmed_at", DateTime(timezone=True), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    Column("version", Integer, nullable=False),
)

# Append-only: one row per (school, year, event, lead day) the reminder job has handled.
portal_reminders = Table(
    "portal_reminders",
    ops_metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("academic_year_id", Uuid, nullable=False),
    Column("event_key", Text, nullable=False),
    Column("lead_day", Integer, nullable=False),
    Column("closes_on", Date, nullable=False),
    Column("task_id", Uuid),
    Column("notified", Integer, nullable=False),
    Column("sent_at", DateTime(timezone=True), nullable=False),
)

# FO-02 UDISE+ correction requests to the MEO (migration 0092_udise_corrections). The values
# are read live when a letter is printed: these tables hold ids, field keys and dates only.
udise_correction_requests = Table(
    "udise_correction_requests",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("profile_key", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("lines_count", Integer, nullable=False),
    Column("students_count", Integer, nullable=False),
    Column("prepared_by", Uuid, nullable=False),
    Column("prepared_at", DateTime(timezone=True), nullable=False),
    Column("sent_on", Date),
    Column("sent_to", Text),
    Column("sent_by", Uuid),
    Column("closed_by", Uuid),
    Column("closed_at", DateTime(timezone=True)),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    Column("version", Integer, nullable=False),
)

udise_correction_lines = Table(
    "udise_correction_lines",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("request_id", Uuid, nullable=False),
    Column("student_id", Uuid, nullable=False),
    Column("attribute_key", Text, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

# FT-10 (0110_board_marks): which exam feeds each component of a board marks profile, or each
# attempt of the second exam (C1, no student data).
board_mark_sources = Table(
    "dq_board_mark_sources",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("academic_year_id", Uuid, nullable=False),
    Column("profile_key", Text, nullable=False),
    Column("component_key", Text, nullable=False),
    Column("exam_id", Uuid, nullable=False),
    Column("created_by", Uuid, nullable=False),
    Column("updated_by", Uuid, nullable=False),
    Column("created_at", DateTime(timezone=True)),
    Column("updated_at", DateTime(timezone=True)),
    Column("version", Integer, nullable=False),
)
