"""SQLAlchemy Core tables for schema ``platform`` (DDL lives in migration 0005_platform).

Only the columns the service uses are declared; the database enforces the rest (CHECKs,
triggers). Everything here is reached through ``core.db.platform_session()`` (sos_platform).
"""

from __future__ import annotations

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    Date,
    DateTime,
    Integer,
    LargeBinary,
    MetaData,
    Numeric,
    SmallInteger,
    Table,
    Text,
    Uuid,
)
from sqlalchemy.dialects.postgresql import ARRAY, CITEXT, JSONB

metadata = MetaData(schema="platform")

operators = Table(
    "operators",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("idp_subject", Text),
    Column("email", CITEXT, nullable=False),
    Column("display_name", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("mfa_enrolled", Boolean, nullable=False),
    Column("invited_by", Uuid),
    Column("created_at", DateTime(timezone=True)),
    Column("last_login_at", DateTime(timezone=True)),
    Column("deactivated_at", DateTime(timezone=True)),
    Column("updated_at", DateTime(timezone=True)),
    Column("version", Integer),
)

operator_roles = Table(
    "operator_roles",
    metadata,
    Column("operator_id", Uuid, primary_key=True),
    Column("role_key", Text, primary_key=True),
    Column("granted_by", Uuid),
    Column("granted_at", DateTime(timezone=True)),
)

plans = Table(
    "plans",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("code", Text, nullable=False),
    Column("version", Integer, nullable=False),
    Column("name", Text, nullable=False),
    Column("tier", Text, nullable=False),
    Column("billing_period", Text, nullable=False),
    Column("pricing_model", Text, nullable=False),
    Column("base_price_inr", Numeric(14, 2), nullable=False),
    Column("per_student_price_inr", Numeric(14, 2)),
    Column("included_students", Integer),
    Column("gst_rate", Numeric(5, 2), nullable=False),
    Column("sac_code", Text, nullable=False),
    Column("trial_days", Integer, nullable=False),
    Column("limits", JSONB, nullable=False),
    Column("features", JSONB, nullable=False),
    Column("status", Text, nullable=False),
    Column("published_at", DateTime(timezone=True)),
    # NULL = seeded by a catalogue migration (0041_billing_catalogue).
    Column("created_by", Uuid),
    Column("created_at", DateTime(timezone=True)),
    Column("updated_at", DateTime(timezone=True)),
    Column("one_time_fee_inr", Numeric(14, 2), nullable=False),
    Column("description", Text),
    # Edit counter for If-Match on draft edits (0043); not the catalogue ``version``.
    Column("row_version", Integer, nullable=False, server_default="1"),
)

# AI answer bundles (0041_billing_catalogue): published or retired, prices never change.
ai_bundles = Table(
    "ai_bundles",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("code", Text, nullable=False),
    Column("version", Integer, nullable=False),
    Column("name", Text, nullable=False),
    Column("included_answers", Integer, nullable=False),
    Column("price_inr", Numeric(14, 2), nullable=False),
    Column("overage_rate_inr", Numeric(14, 2), nullable=False),
    Column("status", Text, nullable=False),
    Column("published_at", DateTime(timezone=True)),
    Column("created_at", DateTime(timezone=True)),
    Column("updated_at", DateTime(timezone=True)),
)

billing_accounts = Table(
    "billing_accounts",
    metadata,
    Column("id", Uuid, primary_key=True),
    # Exactly one of tenant_id (a school's account) and group_id (a school group's; 0123).
    Column("tenant_id", Uuid),
    Column("group_id", Uuid),
    Column("legal_name", Text, nullable=False),
    Column("gstin", Text),
    Column("pan", Text),
    Column("billing_email", CITEXT, nullable=False),
    Column("billing_contact_name", Text),
    Column("billing_phone", Text),
    Column("address_line1", Text, nullable=False),
    Column("address_line2", Text),
    Column("city", Text, nullable=False),
    Column("district", Text),
    Column("postal_code", Text, nullable=False),
    Column("state_code", Text, nullable=False),
    Column("po_reference", Text),
    Column("created_at", DateTime(timezone=True)),
    Column("updated_at", DateTime(timezone=True)),
    Column("version", Integer),
)

deployments = Table(
    "deployments",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("tenant_code", Text, nullable=False),
    Column("school_name", Text, nullable=False),
    Column("boards", ARRAY(Text), nullable=False),
    Column("mode", Text, nullable=False),
    Column("region", Text),
    Column("backup_region", Text),
    Column("host_ref", Text),
    Column("hostname", Text),
    Column("custom_domain", CITEXT),
    Column("tenant_status", Text, nullable=False),
    Column("tenant_status_reason", Text),
    # Operator security hold, independent of a billing suspension (audit 2026-10-06 R-18).
    Column("security_hold", Boolean, nullable=False, server_default="false"),
    Column("status", Text, nullable=False),
    Column("app_version", Text),
    Column("target_version", Text),
    Column("last_heartbeat_at", DateTime(timezone=True)),
    Column("last_heartbeat", JSONB),
    Column("heartbeat_key_id", Text),
    Column("heartbeat_key_ciphertext", LargeBinary),
    Column("heartbeat_next_key_id", Text),
    Column("heartbeat_next_key_ciphertext", LargeBinary),
    Column("heartbeat_rotation_started_at", DateTime(timezone=True)),
    Column("offboard_requested_by", Uuid),
    Column("offboard_requested_at", DateTime(timezone=True)),
    Column("offboard_reason", Text),
    Column("offboard_approved_by", Uuid),
    Column("offboard_approved_at", DateTime(timezone=True)),
    Column("deletion_certificate_ref", Text),
    Column("created_at", DateTime(timezone=True)),
    Column("updated_at", DateTime(timezone=True)),
    Column("version", Integer),
)

subscriptions = Table(
    "subscriptions",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("billing_account_id", Uuid, nullable=False),
    Column("plan_id", Uuid, nullable=False),
    Column("pending_plan_id", Uuid),
    Column("status", Text, nullable=False),
    Column("trial_ends_at", DateTime(timezone=True)),
    Column("current_period_start", Date, nullable=False),
    Column("current_period_end", Date, nullable=False),
    Column("billing_anchor_day", SmallInteger),
    Column("price_override_inr", Numeric(14, 2)),
    Column("override_reason", Text),
    Column("past_due_since", Date),
    Column("grace_ends_on", Date),
    Column("suspended_at", DateTime(timezone=True)),
    Column("suspended_by", Uuid),
    Column("suspension_reason", Text),
    Column("exam_window_override_by", Uuid),
    Column("cancel_at_period_end", Boolean, nullable=False),
    Column("cancelled_at", DateTime(timezone=True)),
    Column("cancel_reason", Text),
    Column("ai_bundle_id", Uuid),
    Column("ai_bundle_from", Date),
    Column("created_at", DateTime(timezone=True)),
    Column("updated_at", DateTime(timezone=True)),
    Column("version", Integer),
)

invoice_sequences = Table(
    "invoice_sequences",
    metadata,
    Column("financial_year", Text, primary_key=True),
    Column("prefix", Text),
    Column("last_number", Integer, nullable=False),
    Column("updated_at", DateTime(timezone=True)),
)

invoices = Table(
    "invoices",
    metadata,
    Column("id", Uuid, primary_key=True),
    # A school invoice has tenant_id and subscription_id; a group's consolidated invoice has
    # group_id instead (0123, ADR-0069). consolidated_into_id marks a school draft it bills.
    Column("tenant_id", Uuid),
    Column("subscription_id", Uuid),
    Column("group_id", Uuid),
    Column("consolidated_into_id", Uuid),
    Column("billing_account_id", Uuid, nullable=False),
    Column("status", Text, nullable=False),
    Column("financial_year", Text),
    Column("sequence_no", Integer),
    Column("invoice_number", Text),
    Column("period_start", Date, nullable=False),
    Column("period_end", Date, nullable=False),
    Column("issue_date", Date),
    Column("due_date", Date),
    Column("currency", Text),
    Column("supplier_legal_name", Text, nullable=False),
    Column("supplier_gstin", Text, nullable=False),
    Column("supplier_state_code", Text, nullable=False),
    Column("recipient_legal_name", Text, nullable=False),
    Column("recipient_gstin", Text),
    Column("recipient_address", JSONB, nullable=False),
    Column("place_of_supply_state_code", Text, nullable=False),
    Column("tax_type", Text, nullable=False),
    Column("taxable_value_inr", Numeric(14, 2), nullable=False),
    Column("cgst_inr", Numeric(14, 2), nullable=False),
    Column("sgst_inr", Numeric(14, 2), nullable=False),
    Column("igst_inr", Numeric(14, 2), nullable=False),
    Column("total_inr", Numeric(14, 2), nullable=False),
    Column("amount_paid_inr", Numeric(14, 2), nullable=False),
    Column("tds_inr", Numeric(14, 2), nullable=False),
    Column("notes", Text),
    Column("issued_by", Uuid),
    Column("issued_at", DateTime(timezone=True)),
    Column("voided_by", Uuid),
    Column("voided_at", DateTime(timezone=True)),
    Column("void_reason", Text),
    Column("created_at", DateTime(timezone=True)),
    Column("updated_at", DateTime(timezone=True)),
    Column("version", Integer),
)

invoice_lines = Table(
    "invoice_lines",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("invoice_id", Uuid, nullable=False),
    Column("line_no", Integer, nullable=False),
    Column("kind", Text, nullable=False),
    Column("description", Text, nullable=False),
    Column("sac_code", Text, nullable=False),
    Column("quantity", Numeric(12, 3), nullable=False),
    Column("unit_price_inr", Numeric(14, 2), nullable=False),
    Column("amount_inr", Numeric(14, 2), nullable=False),
    Column("gst_rate", Numeric(5, 2), nullable=False),
    Column("usage_month", Date),
    # Lines of a consolidated group invoice: the school and the draft they bill (0123).
    Column("tenant_id", Uuid),
    Column("source_invoice_id", Uuid),
)

payments = Table(
    "payments",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("invoice_id", Uuid, nullable=False),
    # Exactly one of tenant_id and group_id (a group invoice's payment; 0123).
    Column("tenant_id", Uuid),
    Column("group_id", Uuid),
    Column("provider", Text, nullable=False),
    Column("method", Text, nullable=False),
    Column("amount_inr", Numeric(14, 2), nullable=False),
    Column("tds_inr", Numeric(14, 2), nullable=False),
    Column("received_on", Date, nullable=False),
    Column("reference", Text, nullable=False),
    Column("provider_payment_id", Text),
    Column("status", Text, nullable=False),
    Column("notes", Text),
    # NULL for a provider payment applied by the signed webhook (0106, FA-13).
    Column("recorded_by", Uuid),
    Column("recorded_at", DateTime(timezone=True)),
    Column("reversed_by", Uuid),
    Column("reversed_at", DateTime(timezone=True)),
    Column("reversal_reason", Text),
)

# FA-13 (0106): Razorpay payment links of SchoolOS invoices (SchoolOS is the merchant).
invoice_payment_links = Table(
    "invoice_payment_links",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("invoice_id", Uuid, nullable=False),
    # Exactly one of tenant_id and group_id (a group invoice's link; 0123).
    Column("tenant_id", Uuid),
    Column("group_id", Uuid),
    Column("provider", Text, nullable=False),
    Column("provider_link_id", Text, nullable=False),
    Column("short_url", Text, nullable=False),
    Column("amount_inr", Numeric(14, 2), nullable=False),
    Column("status", Text, nullable=False),
    Column("expire_by", DateTime(timezone=True), nullable=False),
    Column("created_by", Uuid, nullable=False),
    Column("created_at", DateTime(timezone=True)),
    Column("payment_id", Uuid),
    Column("provider_payment_id", Text),
    Column("settled_at", DateTime(timezone=True)),
    Column("review_reason", Text),
    Column("cancelled_by", Uuid),
    Column("cancelled_at", DateTime(timezone=True)),
    Column("updated_at", DateTime(timezone=True)),
    Column("version", Integer),
)

usage_daily = Table(
    "usage_daily",
    metadata,
    Column("tenant_id", Uuid, primary_key=True),
    Column("usage_date", Date, primary_key=True),
    Column("source", Text, nullable=False),
    Column("active_users", Integer, nullable=False),
    Column("staff_users", Integer, nullable=False),
    Column("students_active", Integer, nullable=False),
    Column("storage_bytes", BigInteger, nullable=False),
    Column("documents", Integer, nullable=False),
    Column("ai_queries", Integer, nullable=False),
    Column("ai_input_tokens", BigInteger, nullable=False),
    Column("ai_output_tokens", BigInteger, nullable=False),
    Column("ai_cost_usd", Numeric(14, 4), nullable=False),
    Column("ai_cost_inr", Numeric(14, 2), nullable=False),
    Column("ai_answers", Integer, nullable=False),
    # Part of storage_bytes that is generated files (ADR-0076 amendment; 0141); None = unknown.
    Column("generated_file_bytes", BigInteger),
    Column("collected_at", DateTime(timezone=True)),
)

usage_threshold_events = Table(
    "usage_threshold_events",
    metadata,
    Column("tenant_id", Uuid, primary_key=True),
    Column("metric", Text, primary_key=True),
    Column("threshold", SmallInteger, primary_key=True),
    Column("period_start", Date, primary_key=True),
    Column("usage_value", Numeric(20, 2), nullable=False),
    Column("limit_value", Numeric(20, 2), nullable=False),
    Column("crossed_at", DateTime(timezone=True)),
)

feature_flags = Table(
    "feature_flags",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("key", Text, nullable=False),
    Column("tenant_id", Uuid),
    Column("enabled", Boolean, nullable=False),
    Column("rollout_percent", SmallInteger),
    Column("description", Text),
    Column("updated_by", Uuid),
    Column("updated_at", DateTime(timezone=True)),
    Column("version", Integer),
)

announcements = Table(
    "announcements",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("title_en", Text, nullable=False),
    Column("title_te", Text, nullable=False),
    Column("body_en", Text, nullable=False),
    Column("body_te", Text, nullable=False),
    Column("severity", Text, nullable=False),
    Column("audience", Text, nullable=False),
    Column("audience_tier", Text),
    Column("audience_tenant_ids", ARRAY(Uuid), nullable=False),
    Column("starts_at", DateTime(timezone=True), nullable=False),
    Column("ends_at", DateTime(timezone=True), nullable=False),
    Column("status", Text, nullable=False),
    Column("created_by", Uuid, nullable=False),
    # A critical announcement needs a second operator (0049_open_items; audit 2026-10-05).
    Column("submitted_by", Uuid),
    Column("submitted_at", DateTime(timezone=True)),
    Column("approved_by", Uuid),
    Column("approved_at", DateTime(timezone=True)),
    Column("created_at", DateTime(timezone=True)),
    Column("updated_at", DateTime(timezone=True)),
    Column("version", Integer),
)

support_tickets = Table(
    "support_tickets",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("ticket_no", BigInteger),
    Column("tenant_id", Uuid, nullable=False),
    Column("opened_by_user_id", Uuid),
    Column("opened_by_operator_id", Uuid),
    Column("channel", Text, nullable=False),
    Column("category", Text, nullable=False),
    Column("priority", Text, nullable=False),
    Column("subject", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("assigned_to", Uuid),
    Column("first_response_due_at", DateTime(timezone=True), nullable=False),
    Column("resolution_due_at", DateTime(timezone=True), nullable=False),
    Column("first_responded_at", DateTime(timezone=True)),
    Column("resolved_at", DateTime(timezone=True)),
    Column("closed_at", DateTime(timezone=True)),
    Column("personal_data_flagged", Boolean, nullable=False),
    Column("purge_after", Date),
    Column("created_at", DateTime(timezone=True)),
    Column("updated_at", DateTime(timezone=True)),
    Column("version", Integer),
)

support_messages = Table(
    "support_messages",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("ticket_id", Uuid, nullable=False),
    Column("author_type", Text, nullable=False),
    Column("author_id", Uuid),
    Column("body", Text, nullable=False),
    Column("internal_note", Boolean, nullable=False),
    Column("created_at", DateTime(timezone=True)),
)

breakglass_requests = Table(
    "breakglass_requests",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("requested_by", Uuid, nullable=False),
    Column("reason_code", Text, nullable=False),
    Column("reason", Text, nullable=False),
    Column("scope", JSONB, nullable=False),
    Column("duration_minutes", Integer, nullable=False),
    Column("emergency", Boolean, nullable=False),
    Column("status", Text, nullable=False),
    Column("emergency_confirmed_by_1", Uuid),
    Column("emergency_confirmed_by_2", Uuid),
    Column("emergency_confirmed_at", DateTime(timezone=True)),
    Column("created_at", DateTime(timezone=True)),
    Column("updated_at", DateTime(timezone=True)),
    Column("version", Integer),
)

account_recoveries = Table(
    "account_recoveries",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("kind", Text, nullable=False),
    Column("operator_id", Uuid),
    Column("tenant_id", Uuid),
    Column("membership_id", Uuid),
    Column("status", Text, nullable=False),
    Column("requested_by", Uuid, nullable=False),
    Column("confirmed_by", Uuid),
    Column("confirmed_at", DateTime(timezone=True)),
    Column("created_at", DateTime(timezone=True)),
    Column("updated_at", DateTime(timezone=True)),
    Column("version", Integer),
)

job_runs = Table(
    "job_runs",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("task_name", Text, nullable=False),
    Column("idempotency_key", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("attempts", Integer, nullable=False),
    Column("progress", JSONB),
    Column("error", Text),
    Column("created_by", Uuid),
    Column("started_at", DateTime(timezone=True)),
    Column("finished_at", DateTime(timezone=True)),
    Column("created_at", DateTime(timezone=True)),
    Column("updated_at", DateTime(timezone=True)),
)

audit_events = Table(
    "audit_events",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("seq", BigInteger, nullable=False),
    Column("occurred_at", DateTime(timezone=True), nullable=False),
    Column("actor_type", Text, nullable=False),
    Column("actor_id", Uuid),
    Column("action", Text, nullable=False),
    Column("resource_type", Text, nullable=False),
    Column("resource_id", Uuid),
    Column("subject_tenant_id", Uuid),
    Column("summary", JSONB, nullable=False),
    Column("request_id", Text),
)

# 0015_platform_decisions: school-chain copies of platform actions (ADR-0020, docs/16 §16).
tenant_audit_outbox = Table(
    "tenant_audit_outbox",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("seq", BigInteger),  # GENERATED ALWAYS AS IDENTITY: never inserted by the app
    Column("tenant_id", Uuid, nullable=False),
    Column("action", Text, nullable=False),
    Column("resource_type", Text, nullable=False),
    Column("resource_id", Uuid),
    Column("summary", JSONB, nullable=False),
    Column("actor_id", Uuid),
    Column("request_id", Text),
    Column("created_at", DateTime(timezone=True)),
    Column("delivered_at", DateTime(timezone=True)),
    Column("attempts", Integer, nullable=False),
    Column("last_error", Text),
)

# 0020_provisioning_runs: resumable provisioning state, one row per school (FR-PLT-002).
provisioning_runs = Table(
    "provisioning_runs",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("tenant_code", Text, nullable=False),
    Column("tier", Text, nullable=False),
    Column("request_sha256", Text),
    Column("state", Text, nullable=False),
    Column("failed_step", Text),
    Column("last_error", Text),
    Column("attempts", Integer, nullable=False),
    Column("lease_id", Uuid),
    Column("lease_expires_at", DateTime(timezone=True)),
    Column("owner_subject", Text),
    Column("owner_display_name", Text),
    Column("owner_email", CITEXT),
    Column("owner_language", Text),
    Column("owner_sign_in_name", Text),  # 0147: until the run completes; never a password
    Column("owner_delivery", Text),
    Column("created_by", Uuid),
    Column("created_at", DateTime(timezone=True)),
    Column("updated_at", DateTime(timezone=True)),
    Column("completed_at", DateTime(timezone=True)),
)


# 0029_invoice_pdfs: rendered invoice PDFs, one per issued invoice, append-only (docs/16 §5.8).
invoice_pdfs = Table(
    "invoice_pdfs",
    metadata,
    Column("invoice_id", Uuid, primary_key=True),
    Column("template_version", Text, nullable=False),
    Column("object_key", Text, nullable=False),
    Column("sha256", Text, nullable=False),
    Column("size_bytes", Integer, nullable=False),
    Column("rendered_at", DateTime(timezone=True)),
)


# 0032_offboarding: offboarding from approval to certificate, one row per school (ADR-0029).
offboarding_runs = Table(
    "offboarding_runs",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("tier", Text, nullable=False),
    Column("state", Text, nullable=False),
    Column("approved_at", DateTime(timezone=True), nullable=False),
    Column("deadline_at", DateTime(timezone=True), nullable=False),
    Column("export_basis", Text),
    Column("export_reference", Text),
    Column("export_confirmed_by", Uuid),
    Column("export_confirmed_at", DateTime(timezone=True)),
    Column("kms_deletion_reference", Text),
    Column("host_teardown_reference", Text),
    Column("teardown_confirmed_by", Uuid),
    Column("teardown_confirmed_at", DateTime(timezone=True)),
    Column("inventory", JSONB),
    Column("objects_before", Integer),
    Column("deleted", JSONB),
    Column("objects_deleted", Integer),
    Column("remaining", JSONB),
    Column("profiles_cleared", Integer),
    Column("keys_destroyed", Integer),
    Column("deletion_started_at", DateTime(timezone=True)),
    Column("data_deleted_at", DateTime(timezone=True)),
    Column("keys_destroyed_at", DateTime(timezone=True)),
    Column("completed_at", DateTime(timezone=True)),
    Column("audit_delete_after", DateTime(timezone=True)),
    Column("audit_deleted_at", DateTime(timezone=True)),
    Column("audit_events_deleted", Integer),
    Column("failed_step", Text),
    Column("last_error", Text),
    Column("attempts", Integer, nullable=False),
    Column("lease_id", Uuid),
    Column("lease_expires_at", DateTime(timezone=True)),
    Column("due_soon_alerted_at", DateTime(timezone=True)),
    Column("overdue_alerted_at", DateTime(timezone=True)),
    Column("hold_override_requested_by", Uuid),
    Column("hold_override_requested_at", DateTime(timezone=True)),
    Column("hold_override_reason", Text),
    Column("hold_override_holds", Integer),
    Column("hold_override_approved_by", Uuid),
    Column("hold_override_approved_at", DateTime(timezone=True)),
    Column("created_at", DateTime(timezone=True)),
    Column("updated_at", DateTime(timezone=True)),
)

# 0032_offboarding: certificates of deletion, append-only (FR-PLT-005).
deletion_certificates = Table(
    "deletion_certificates",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("template_version", Text, nullable=False),
    Column("content", JSONB, nullable=False),
    Column("content_sha256", Text, nullable=False),
    Column("object_key", Text, nullable=False),
    Column("pdf_sha256", Text, nullable=False),
    Column("size_bytes", Integer, nullable=False),
    Column("issued_at", DateTime(timezone=True)),
)

# R3-1B (0067_consents_breach; ADR-0050): SchoolOS's incident records. Categories and counts
# only; never student or staff data. The school side reads its notices through
# app.platform.service (break-glass pull pattern).
incidents = Table(
    "incidents",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("opened_at", DateTime(timezone=True), nullable=False),
    Column("severity", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("summary", Text, nullable=False),
    Column("cert_in_required", Boolean, nullable=False),
    Column("cert_in_reported_at", DateTime(timezone=True)),
    Column("lead_operator_id", Uuid, nullable=False),
    Column("created_by", Uuid, nullable=False),
    Column("confirmed_by", Uuid),
    Column("first_confirmed_at", DateTime(timezone=True)),
    Column("second_confirmed_by", Uuid),
    Column("confirmed_at", DateTime(timezone=True)),
    # 0068_incident_reopen (D48): a pending two-operator reopen request of a closed incident.
    Column("reopen_requested_by", Uuid),
    Column("reopen_requested_at", DateTime(timezone=True)),
    Column("reopen_reason", Text),
    # 0069_incident_reopen_notice (D49): confirmed reopens, pulled by each school.
    Column("reopen_count", Integer, nullable=False),
    Column("last_reopened_at", DateTime(timezone=True)),
    # 0137_drills (F11-E): a drill never reaches a school; frozen by a trigger.
    Column("is_drill", Boolean, nullable=False),
    Column("created_at", DateTime(timezone=True)),
    Column("updated_at", DateTime(timezone=True)),
    Column("version", Integer),
)

incident_schools = Table(
    "incident_schools",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("incident_id", Uuid, nullable=False),
    Column("tenant_id", Uuid, nullable=False),
    Column("categories", ARRAY(Text), nullable=False),
    Column("approx_people", Integer, nullable=False),
    Column("window_from", DateTime(timezone=True)),
    Column("window_to", DateTime(timezone=True)),
    Column("school_notified_at", DateTime(timezone=True)),
    Column("pulled_at", DateTime(timezone=True)),
    # 0069_incident_reopen_notice (D49): the reopen count this school last stored.
    Column("reopen_pulled", Integer, nullable=False),
    Column("reopen_pulled_at", DateTime(timezone=True)),
    Column("created_at", DateTime(timezone=True)),
)

# 0137_drills (F11-E; FR-PLT-090..109): the drill timeline, the CERT-In point of contact (name
# and role only) and restore drill records. No school data.
incident_drill_steps = Table(
    "incident_drill_steps",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("incident_id", Uuid, nullable=False),
    Column("step", Text, nullable=False),
    Column("at", DateTime(timezone=True), nullable=False),
    Column("source", Text, nullable=False),
    Column("recorded_by", Uuid),
    Column("created_at", DateTime(timezone=True)),
)

cert_in_contacts = Table(
    "cert_in_contacts",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("name", Text, nullable=False),
    Column("role_title", Text, nullable=False),
    Column("designated_by", Uuid, nullable=False),
    Column("designated_at", DateTime(timezone=True), nullable=False),
    Column("ended_at", DateTime(timezone=True)),
    Column("ended_by", Uuid),
    Column("created_at", DateTime(timezone=True)),
)

restore_drills = Table(
    "restore_drills",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("environment", Text, nullable=False),
    Column("host_label", Text),
    Column("backup_point_at", DateTime(timezone=True), nullable=False),
    Column("failure_at", DateTime(timezone=True), nullable=False),
    Column("restore_started_at", DateTime(timezone=True), nullable=False),
    Column("restore_finished_at", DateTime(timezone=True), nullable=False),
    Column("checks", JSONB, nullable=False),
    Column("result", Text, nullable=False),
    Column("rpo_target_minutes", Integer, nullable=False),
    Column("rto_target_minutes", Integer, nullable=False),
    Column("recorded_by", Uuid, nullable=False),
    Column("created_at", DateTime(timezone=True)),
)


# School groups: trusts and societies running several schools (0123; FA-09, ADR-0069).
school_groups = Table(
    "school_groups",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("name", Text, nullable=False),
    Column("legal_name", Text, nullable=False),
    Column("kind", Text, nullable=False),
    Column("gstin", Text),
    Column("pan", Text),
    Column("notes", Text),
    Column("status", Text, nullable=False),
    Column("created_by", Uuid, nullable=False),
    Column("created_at", DateTime(timezone=True)),
    Column("updated_at", DateTime(timezone=True)),
    Column("version", Integer),
)
school_group_members = Table(
    "school_group_members",
    metadata,
    Column("tenant_id", Uuid, primary_key=True),
    Column("group_id", Uuid, nullable=False),
    Column("attached_by", Uuid, nullable=False),
    Column("attached_at", DateTime(timezone=True)),
)

# FP-12 WhatsApp relay for dedicated hosts (0123; ADR-0070). No readable personal data: the
# envelopes are sealed to the host's public key (app.core.sealed); the control plane has no
# private key.
whatsapp_relay_routes = Table(
    "whatsapp_relay_routes",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("deployment_id", Uuid, nullable=False),
    Column("tenant_id", Uuid, nullable=False),
    Column("route_key", Text, nullable=False),
    Column("waba_id", Text, nullable=False),
    Column("enabled", Boolean, nullable=False),
    Column("host_public_key", LargeBinary),
    Column("host_key_fp", Text),
    Column("host_key_registered_at", DateTime(timezone=True)),
    Column("last_pull_at", DateTime(timezone=True)),
    Column("created_by", Uuid, nullable=False),
    Column("created_at", DateTime(timezone=True)),
    Column("updated_at", DateTime(timezone=True)),
    Column("version", Integer, nullable=False),
)

whatsapp_relay_envelopes = Table(
    "whatsapp_relay_envelopes",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("route_id", Uuid, nullable=False),
    Column("deployment_id", Uuid, nullable=False),
    Column("key_fp", Text, nullable=False),
    Column("body_sha256", Text, nullable=False),
    Column("sealed", LargeBinary, nullable=False),
    Column("received_at", DateTime(timezone=True)),
    Column("expires_at", DateTime(timezone=True), nullable=False),
)

# Billing e-mails from the control plane (0138; FR-PLT-019, FR-PLT-021; D94). No address,
# subject or body is stored; no student data.
invoice_reminders = Table(
    "invoice_reminders",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("invoice_id", Uuid, nullable=False),
    Column("reminder_key", Text, nullable=False),
    Column("offset_days", SmallInteger, nullable=False),
    Column("send_on", Date, nullable=False),
    Column("status", Text, nullable=False),
    Column("template_key", Text, nullable=False),
    Column("template_version", SmallInteger, nullable=False),
    Column("with_payment_link", Boolean, nullable=False),
    Column("error_code", Text),
    Column("claimed_at", DateTime(timezone=True)),
    Column("sent_at", DateTime(timezone=True)),
)

invoice_reminder_pauses = Table(
    "invoice_reminder_pauses",
    metadata,
    Column("invoice_id", Uuid, primary_key=True),
    Column("paused_by", Uuid, nullable=False),
    Column("paused_at", DateTime(timezone=True)),
    Column("reason", Text, nullable=False),
)

# Trial-end reminders (0158; FR-SHW-043), once per subscription, step and trial end.
trial_reminders = Table(
    "trial_reminders",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("subscription_id", Uuid, nullable=False),
    Column("reminder_key", Text, nullable=False),
    Column("trial_ends_on", Date, nullable=False),
    Column("status", Text, nullable=False),
    Column("template_key", Text, nullable=False),
    Column("template_version", SmallInteger, nullable=False),
    Column("error_code", Text),
    Column("claimed_at", DateTime(timezone=True)),
    Column("sent_at", DateTime(timezone=True)),
)

usage_threshold_emails = Table(
    "usage_threshold_emails",
    metadata,
    Column("tenant_id", Uuid, primary_key=True),
    Column("metric", Text, primary_key=True),
    Column("threshold", SmallInteger, primary_key=True),
    Column("period_start", Date, primary_key=True),
    Column("status", Text, nullable=False),
    Column("template_key", Text, nullable=False),
    Column("template_version", SmallInteger, nullable=False),
    Column("error_code", Text),
    Column("claimed_at", DateTime(timezone=True)),
    Column("sent_at", DateTime(timezone=True)),
)
