"""The school's full data export through the service and worker (US-1201 AC1; FR-ADM-001,
BR-08; invariants 3, 4, 5, 7; docs/07 §5.2 step-up, §8 masking; synthetic data only)."""

from __future__ import annotations

import dataclasses
import datetime as dt
import hashlib
import json
import re
import sys
import uuid
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.admin import service as admin
from app.admin.config import load_config
from app.admin.schemas import TenantExportCreate
from app.core.db import tenant_session
from app.core.errors import Conflict, Forbidden, StepUpRequired
from app.core.languages import contains_telugu
from app.documents import service as documents_service
from app.students.schemas import ValueIn

pytestmark = pytest.mark.db
AD = sys.modules["sos_test_admin_support"]
SW = AD.SW
D = AD.D

NAME = "Synthetica Pallavi Varanasi"
_NOISE = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
    r"|[0-9a-fA-F]{16,}|[0-9]{5,}"
)


def _without_noise(text_: str) -> str:
    """The archive text without ids, hashes and long numbers (see the last4 check)."""
    return _NOISE.sub(" ", text_)


PRINTED = "Synthetica Printed Varanasi"
NOTE = "Synthetic inhaler note for Pallavi"
PHONE = "9876501234"
ADDRESS = "Synthetic Street 12, Guntur"
AAD = "aadhaar_as_printed"


@pytest.fixture(scope="module")
def records(school: Any, world: Any, admin_engine: Engine) -> dict[str, Any]:
    """One student with C2 and C3 values from several sources, a guardian with phone and
    address, a pending change request, a ready document; and a student of another school."""
    AD.install()
    sid = SW.create(
        school,
        name=NAME,
        section_key="section_9a",
        admission_no="ADM/EXP/1",
        extra=[
            ValueIn(attribute_key="category", source="parent_form", value="obc"),
            ValueIn(attribute_key="health_notes", source="parent_form", value=NOTE),
            ValueIn(attribute_key="aadhaar_last4", source=AAD, value="4821"),
            ValueIn(attribute_key="aadhaar_name_as_printed", source=AAD, value=PRINTED),
        ],
    )
    gid = SW.add_guardian(
        school, sid, full_name="Synthetica Guardian", phone=PHONE, address=ADDRESS
    )
    doc = D.make_document(admin_engine, school.tenant_id, school.people["owner"].user_id)
    other = SW.create(world.b, name="Synthetica Otherschool Student", section_key="section_9a")
    return {"student": sid, "guardian": gid, "document": doc, "other": other}


def _events(admin_engine: Engine, tenant_id: uuid.UUID, action: str) -> list[dict[str, Any]]:
    return [e for e in AD.W.audit_events(admin_engine, tenant_id) if e["action"] == action]


# --- requests -------------------------------------------------------------------------------------


def test_FR_ADM_001_owner_request_is_queued_audited_and_handed_to_the_worker(
    school: Any, admin_engine: Engine
) -> None:
    AD.settle(admin_engine, school)
    out = AD.request(school)
    assert out.status == "queued"
    assert out.own is True
    assert out.can_download is False
    assert out.include_sensitive is False
    row = AD.row(admin_engine, out.id)
    assert row["requested_by"] == school.people["owner"].user_id
    assert row["job_id"] is not None
    events = AD.audit_rows(admin_engine, school.tenant_id, out.id)
    assert [e["action"] for e in events] == ["admin.export.requested"]
    summary = events[0]["summary"]
    assert summary["include_sensitive"] is False
    assert summary["sensitive_columns"] == []
    assert summary["link_valid_hours"] == 24
    outbox = D.outbox_events(admin_engine, school.tenant_id, "admin.tenant_export.requested")
    assert {"tenant_export_id": str(out.id), "job_id": str(row["job_id"])} in outbox
    # One export at a time per school.
    with pytest.raises(Conflict) as exc:
        AD.request(school, role="owner_2", as_ctx=AD.ctx(school, school.people["owner_2"], "owner"))
    assert exc.value.code == "tenant_export_in_progress"
    AD.settle(admin_engine, school)


@pytest.mark.parametrize("role", ["principal", "office_admin", "accountant", "auditor_readonly"])
def test_FR_ADM_001_only_holders_of_tenant_export_all_may_request(school: Any, role: str) -> None:
    with pytest.raises(Forbidden):
        AD.request(school, role=role)


def test_SEC_005_request_needs_a_recent_mfa_sign_in(school: Any, admin_engine: Engine) -> None:
    AD.settle(admin_engine, school)
    owner = school.people["owner"]
    stale = dataclasses.replace(
        AD.ctx(school, owner, "owner"),
        auth_time=dt.datetime.now(dt.UTC) - dt.timedelta(minutes=6),
    )
    with pytest.raises(StepUpRequired):
        AD.request(school, as_ctx=stale)
    no_mfa = dataclasses.replace(AD.ctx(school, owner, "owner"), mfa=False)
    with pytest.raises(StepUpRequired):
        AD.request(school, as_ctx=no_mfa)


def test_FR_ADM_001_include_sensitive_needs_school_wide_read_sensitive(
    school: Any, admin_engine: Engine
) -> None:
    AD.settle(admin_engine, school)
    owner = school.people["owner"]
    base = AD.ctx(school, owner, "owner")
    without = dataclasses.replace(base, permissions=base.permissions - {"student.read_sensitive"})
    with pytest.raises(Forbidden) as exc:
        AD.request(school, include_sensitive=True, as_ctx=without)
    assert exc.value.code == "sensitive_not_allowed"


# --- the archive ----------------------------------------------------------------------------------


EXPECTED_TABLES = {
    "school",
    "academic_years",
    "classes",
    "sections",
    "staff",
    "roles",
    "students",
    "student_values",
    "enrollments",
    "guardians",
    "student_guardians",
    "promotion_runs",
    "promotion_items",
    # ADR-0071 (0128_senior_secondary): Class XI-XII streams and the students' streams.
    "senior_streams",
    "senior_stream_subjects",
    "senior_student_streams",
    "change_requests",
    "dq_runs",
    "dq_findings",
    # R3-1D (0064_portal_calendar, ADR-0053): confirmed portal dates and reminders sent.
    "portal_calendar_dates",
    "portal_reminders",
    # FO-01/FO-03 (0091_udise_followup): follow-up log and UDISE+ to-do ticks.
    "dq_followups",
    "udise_movement_marks",
    # FO-02 (0092_udise_corrections): UDISE+ correction requests to the MEO.
    "udise_correction_requests",
    "udise_correction_lines",
    "import_batches",
    "import_mapping_templates",
    "documents",
    "document_versions",
    "document_acl",
    "certificates",
    "certificate_counters",
    # R2-1A (0056_certificate_verifications, ADR-0045): printed verification codes.
    "certificate_verifications",
    # R1 (0051_apaar_consent_pen, ADR-0039): the APAAR consent register and form language.
    "apaar_consents",
    "apaar_consent_settings",
    "circular_readings",
    "circular_suggestions",
    "tasks",
    "parent_notices",
    # M5 (0035_student_insights; FR-EW-018): school records and restricted insights.
    "attendance_marks",
    "exams",
    "exam_marks",
    "exam_mark_history",  # FT-01 (0084_exam_lock_enrol)
    "school_calendars",  # FT-06 (0089_school_calendar)
    "calendar_entries",
    "year_results",  # FT-08 (0090_year_end)
    "subjects",  # FT-02 (0106_subject_catalogue)
    "subject_allocations",
    "class_schemes",  # FT-03 / FT-04 (0114_report_cards)
    "subject_results",
    "report_card_settings",
    "report_card_remarks",
    "report_card_batches",
    "report_cards",
    # FT-07 (0129_attendance_eligibility): counting windows and the condonation register.
    "attendance_eligibility_settings",
    "attendance_condonations",
    # FT-07 (0133_attendance_letters): the append-only parent letter register.
    "attendance_letters",
    # F10 (0134_exam_seating, ADR-0074): exam schedule, rooms, seating plans and duties.
    "exam_schedule_entries",
    "exam_rooms",
    "seating_plans",
    "seating_plan_rooms",
    "seat_assignments",
    "invigilation_duties",
    # ADR-0066 (0121_hpc_cards): holistic progress card formats, entries, batches and cards.
    "hpc_class_formats",
    "hpc_entries",
    "hpc_batches",
    "hpc_cards",
    "dq_board_mark_sources",  # FT-10 (0118_board_marks)
    "ptm_events",  # Wave F7 (0122_ptm_pack): parent-teacher meetings and slots
    "ptm_sections",
    "ptm_slots",
    # ADR-0067 (0124_staff_register): the staff register, verifications and trainings.
    "staff_members",
    "staff_verifications",
    "staff_trainings",
    "staff_training_attendees",
    "behaviour_notes",
    "insight_flags",
    "flag_actions",
    "insight_settings",
    # M6 Tally connector (0036_tally, ADR-0032): empty tables are still in the archive.
    "tally_devices",
    "tally_enrolment_codes",
    "tally_groups",
    "tally_syncs",
    "tally_parties",
    "tally_party_links",
    "tally_bills",  # D63 (0077_tally_bills)
    "tally_export_settings",  # FM-03 (0094_tally_vouchers)
    "tally_voucher_exports",
    "tally_exported_vouchers",
    # Ask memory (0038_ask_conversations, ADR-0034): each person's own items and switch.
    "ask_memories",
    "ask_memory_settings",
    # R2-1C WhatsApp (0057_messaging_core, ADR-0043): no secrets, blind indexes or variables.
    "messaging_accounts",
    "messaging_templates",
    "messaging_settings",
    "messaging_optins",
    "messaging_messages",
    # R3-1C (FR-DISC-012): the CBSE disclosure draft, snapshots and published documents.
    "disclosure_drafts",
    "disclosure_snapshots",
    "disclosure_snapshot_documents",
    # R2-3G sending (0061_messaging_sends): broadcast counts and automatic-run history.
    "messaging_broadcasts",
    "messaging_send_runs",
    # R3-1A privacy (0066_privacy_requests, FR-DPDP-018): texts only with include_sensitive.
    "privacy_notices",
    "privacy_requests",
    "privacy_request_events",
    "privacy_request_links",
    # FC-03 (0086_dpdp_readiness): readiness marks and notices given at admission.
    "privacy_readiness_marks",
    "privacy_admission_notices",
    # FC-12 (0087_legal_holds): holds without the reference text.
    "legal_holds",
    "retention_settings",
    # R2-1B fees (0058_fees_core, FR-FEE-027): every fin table, empty ones too.
    "fees_fee_settings",
    "fees_fee_heads",
    "fees_fee_plans",
    "fees_fee_plan_lines",
    "fees_fee_plan_instalments",
    "fees_student_fee_accounts",
    "fees_ledger_entries",
    "fees_concessions",
    "fees_adjustments",
    "fees_receipt_counters",
    "fees_receipts",
    "fees_receipt_allocations",
    # FM-06 (0083_fee_tax_cert): tuition fee certificates for income tax.
    "fees_tax_certificates",
    # FM-02 (0088_fee_addons): add-on fee templates and assignments.
    "fees_addons",
    "fees_addon_assignments",
    # FP-02 (0093_msg_reach_closure): urgent closure messages.
    "messaging_closures",
    "messaging_closure_reopenings",
    # FP-09 (0109_absence_replies): parents' quick replies to absence messages.
    "messaging_absence_replies",
    # Wave T2 (D102): printed join slips and change-of-number slips, without code hashes or
    # phone numbers (personal data since F14-5, docs/08 §29).
    "messaging_join_codes",
    "messaging_contact_changes",
    # Wave T2 (D102): answers the school's staff wrote and verified for Ask, and each member's
    # weekly brief choices.
    "ask_verified_answers",
    "brief_preferences",
    # FC-01 (0096_compliance_register): the school's certificate register.
    "compliance_certificates",
    # ADR-0061 (0117_admissions_enquiries): the admission enquiry register and its timeline.
    "admission_enquiries",
    "admission_enquiry_events",
    # FC-09/FC-10 (0098_drills_policies): the safety check log, policies and acknowledgements.
    "compliance_checks",
    "compliance_policies",
    "compliance_policy_acks",
    # FC-07 (0101_inspection_packs): the inspection pack log.
    "inspection_packs",
    # FC-05 (0123_committees): the committees register (phones and minutes masked by default).
    "committees",
    "committee_members",
    "committee_meetings",
    # FR-WEL (0116_wellbeing): the wellbeing guidelines records and the referral register
    # (ADR-0062: the full export is the only export it is in; notes masked by default).
    "wellbeing_profile",
    "wellbeing_services",
    "wellbeing_sessions",
    "wellbeing_session_attendees",
    "wellbeing_confirmations",
    "wellbeing_referral_settings",
    "wellbeing_referrals",
    # FO-09 (0102_tc_requests): the TC request log.
    "tc_requests",
    "fees_receipt_cancellations",
    "fees_refunds",
    "fees_day_closes",
    # R2-2E UPI (0060_fees_upi): no narration ciphertext, no file hash.
    "fees_upi_settings",
    "fees_bank_statement_imports",
    "fees_bank_statement_lines",
    "fees_upi_confirmations",
    # FM-08 (0103_bank_matching): cheque deposited / cleared / returned events.
    "fees_cheque_status_events",
    # ADR-0063 (0115_fee_financing): fee financing partners, financed payments, settlements and
    # the school's financing cost (no file hash).
    "fees_financing_settings",
    "fees_financing_partners",
    "fees_financed_payments",
    "fees_financing_settlement_imports",
    "fees_financing_settlement_lines",
    "fees_financing_cost_entries",
    # FM-11 (0125_fee_sponsors): sponsors (no contact ciphertext), sponsorships and payments.
    "fees_fee_sponsors",
    "fees_fee_sponsorships",
    "fees_sponsor_payments",
    "fees_sponsor_payment_receipts",
    # Sibling concessions (0131_sibling_concessions): the rule, rule requests and their ends.
    "fees_sibling_rules",
    "fees_sibling_concession_links",
    "fees_sibling_concession_ends",
    # 0135_f9_followups: families told about a new sibling suggestion (FR-FEE-266..275).
    "fees_sibling_suggestion_notices",
    # FM-09 (0136_fee_followups): the follow-up log, notes in clear, no ciphertext.
    "fees_fee_followups",
    # R2-2D online payments (the webhook inbox is not exported; no secret columns).
    "fees_payment_connections",
    "fees_payment_intents",
    "fees_provider_payments",
    "fees_reconciliation_runs",
    "fees_reconciliation_items",
    # ADR-0064 UPI Autopay (0112_upi_autopay): no payer detail or secret is stored.
    "fees_autopay_settings",
    "fees_autopay_plans",
    "fees_autopay_mandates",
    "fees_autopay_debits",
    # DL-07: restricted document files left out of an export without restricted details.
    "documents_withheld",
    # R3-1B (0067_consents_breach, FR-DPDP-018): consents and the breach register (no texts).
    "consent_purposes",
    "consents",
    "breach_records",
    "breach_affected",
    "breach_reminders",
}


@pytest.fixture(scope="module")
def masked_export(school: Any, records: dict[str, Any], admin_engine: Engine) -> uuid.UUID:
    """A ready full export of ``records``' school without restricted values."""
    export_id: uuid.UUID = AD.ready_export(admin_engine, school)
    return export_id


def test_US_1201_AC1_archive_holds_records_and_documents_masked_by_default(
    school: Any, records: dict[str, Any], masked_export: uuid.UUID, admin_engine: Engine
) -> None:
    export_id = masked_export
    row = AD.row(admin_engine, export_id)
    assert row["status"] == "ready"
    assert row["object_key"] == f"t/{school.tenant_id}/tenant-export/{export_id}.zip"
    assert row["expires_at"] - row["finished_at"] == dt.timedelta(hours=24)
    stored = D.memory_store().objects[row["object_key"]]
    assert stored.lifecycle == "tenant-export-2d"
    assert stored.content_type == "application/zip"
    assert len(stored.data) == row["size_bytes"]
    assert hashlib.sha256(stored.data).digest() == bytes(row["sha256"])

    zf = AD.archive(school, export_id)
    names = set(zf.namelist())
    assert {"README.txt", "manifest.json", "audit/audit-log.csv"} <= names
    for table in EXPECTED_TABLES:
        assert f"records/{table}.csv" in names, table
        assert f"records/{table}.json" in names, table
    # Documents as files, byte for byte.
    doc_path = f"documents/{records['document']}/v1.pdf"
    assert doc_path in names
    key = f"t/{school.tenant_id}/docs/{records['document']}/v1/original.pdf"
    assert zf.read(doc_path) == D.memory_store().objects[key].data

    values = [
        v
        for v in AD.records_csv(zf, "student_values")
        if v["student_id"] == str(records["student"])
    ]
    by_key = {v["attribute_key"]: v for v in values}
    assert by_key["full_name"]["value"] == NAME
    assert by_key["full_name"]["value_state"] == "value"
    for key_ in ("category", "health_notes", "aadhaar_last4"):
        assert by_key[key_]["value"] == "••••", key_
        assert by_key[key_]["value_state"] == "masked"
    assert by_key["aadhaar_name_as_printed"]["value"] == ""
    assert by_key["aadhaar_name_as_printed"]["value_state"] == "withheld"
    guardians = {g["id"]: g for g in AD.records_csv(zf, "guardians")}
    guardian = guardians[str(records["guardian"])]
    assert guardian["phone"] == "••••"
    assert guardian["address"] == "••••"
    as_json = AD.records_json(zf, "student_values")
    assert "c3_masked" in as_json["notes"]
    assert "aadhaar_as_printed_withheld" in as_json["notes"]

    everything = b"".join(zf.read(n) for n in names if not n.startswith("documents/"))
    for secret in (NOTE, PRINTED, PHONE, ADDRESS):
        assert secret.encode() not in everything, secret
    # The last four Aadhaar digits never appear, in any form ("4821", "XXXX XXXX 4821"). Four
    # digits also turn up by chance inside ids, hashes, microseconds and byte sizes, so those
    # tokens (UUIDs, hex runs of 16+, digit runs of 5+) are removed before looking: a leaked
    # last4 is a 4-digit run of its own and is still found.
    assert "4821" not in _without_noise(everything.decode("utf-8", errors="replace"))
    # Other schools' records never reach the archive (RLS, invariant 1).
    assert b"Otherschool" not in everything
    assert str(records["other"]).encode() not in everything


def test_ADR_0036_archive_readme_is_english_while_telugu_is_hidden(
    school: Any, masked_export: uuid.UUID
) -> None:
    readme = AD.archive(school, masked_export).read("README.txt").decode("utf-8")
    assert "SchoolOS full data export" in readme
    assert not contains_telugu(readme)


@pytest.mark.usefixtures("telugu_on")  # Telugu output: switched on (ADR-0036)
def test_US_1201_AC1_archive_holds_the_audit_log_a_manifest_and_a_bilingual_readme(
    school: Any, admin_engine: Engine
) -> None:
    # Its own export (the module's shared one is made with Telugu hidden, the default).
    export_id = AD.ready_export(admin_engine, school)
    row = AD.row(admin_engine, export_id)
    zf = AD.archive(school, export_id)
    audit_csv = zf.read("audit/audit-log.csv").decode("utf-8")
    assert audit_csv.startswith("﻿seq,occurred_at_utc")
    assert "admin.export.requested" in audit_csv
    manifest = json.loads(zf.read("manifest.json"))
    assert manifest["export_id"] == str(export_id)
    assert manifest["school"]["id"] == str(school.tenant_id)
    assert manifest["restricted_values"] == "masked"
    assert {t["name"] for t in manifest["tables"]} == EXPECTED_TABLES
    assert manifest["documents"]["files"] >= 1
    readme = zf.read("README.txt").decode("utf-8")
    assert "SchoolOS full data export" in readme
    assert "పూర్తి డేటా ఎగుమతి" in readme

    counts = row["counts"]
    assert counts["tables"]["students"] >= 1
    assert counts["documents"] >= 1
    assert counts["audit_events"] >= 1


def test_FR_ADM_001_archive_holds_tasks_and_parent_notices(
    school: Any, admin_engine: Engine
) -> None:
    """US-1201 "export all our data": the school's tasks and the parent notices it approved
    (M4, 0034_circulars) are school records and are in the archive."""
    owner = school.people["owner"]
    task_id, notice_id = uuid.uuid4(), uuid.uuid4()
    with admin_engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO ops.tasks (id, tenant_id, title, owner_membership_id, due_on, "
                "source, created_by, created_by_membership) VALUES (:i, :t, "
                "'Synthetic export task', :m, '2026-10-15', 'manual', :u, :m)"
            ),
            {"i": task_id, "t": school.tenant_id, "m": owner.membership_id, "u": owner.user_id},
        )
        c.execute(
            text(
                "INSERT INTO ops.parent_notices (id, tenant_id, source, title_en, body_en, "
                "created_by) VALUES (:i, :t, 'blank', 'Synthetic sports day', "
                "'Synthetic notice body', :u)"
            ),
            {"i": notice_id, "t": school.tenant_id, "u": owner.user_id},
        )
    export_id = AD.ready_export(admin_engine, school)
    zf = AD.archive(school, export_id)
    tasks = {t["id"]: t for t in AD.records_csv(zf, "tasks")}
    assert tasks[str(task_id)]["title"] == "Synthetic export task"
    assert "tenant_id" not in tasks[str(task_id)]
    notices = {n["id"]: n for n in AD.records_csv(zf, "parent_notices")}
    assert notices[str(notice_id)]["title_en"] == "Synthetic sports day"
    for table in ("circular_readings", "circular_suggestions"):
        assert f"records/{table}.csv" in zf.namelist(), table


def test_FR_ADM_001_archive_holds_the_tally_connector_records(
    school: Any, admin_engine: Engine
) -> None:
    """M6 (0036_tally, ADR-0032): the synced ledgers and their links are school records and are
    in the archive; wrapped device keys and enrolment-code hashes never are."""
    owner = school.people["owner"]
    code_id, device_id, sync_id, party_id = (uuid.uuid4() for _ in range(4))
    with admin_engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO ops.tally_enrolment_codes (id, tenant_id, code_hash, device_name, "
                "created_by, expires_at) VALUES (:i, :t, :h, 'Office PC', :u, "
                "now() + interval '30 minutes')"
            ),
            {"i": code_id, "t": school.tenant_id, "h": b"\x07" * 32, "u": owner.user_id},
        )
        c.execute(
            text(
                "INSERT INTO ops.tally_devices (id, tenant_id, name, enrolment_code_id, key_id, "
                "key_ciphertext, enrolled_by) VALUES (:i, :t, 'Office PC', :c, "
                "'tdk-abcdefghijklmnopqrst', :k, :u)"
            ),
            {
                "i": device_id,
                "t": school.tenant_id,
                "c": code_id,
                "k": b"\x09" * 40,
                "u": owner.user_id,
            },
        )
        c.execute(
            text(
                "INSERT INTO ops.tally_syncs (id, tenant_id, device_id, batch_id, company, as_of, "
                "groups, parties, created, updated, missing, total_due) VALUES (:i, :t, :d, :b, "
                "'Synthetic School', '2026-09-28', 1, 1, 1, 0, 0, 1500.00)"
            ),
            {"i": sync_id, "t": school.tenant_id, "d": device_id, "b": uuid.uuid4()},
        )
        c.execute(
            text(
                "INSERT INTO ops.tally_parties (id, tenant_id, company, ledger_name, group_name, "
                "closing_balance, as_of, last_sync_id) VALUES (:i, :t, 'Synthetic School', "
                "'Synthetic Export Ledger', 'Sundry Debtors', 1500.00, '2026-09-28', :s)"
            ),
            {"i": party_id, "t": school.tenant_id, "s": sync_id},
        )
    export_id = AD.ready_export(admin_engine, school)
    zf = AD.archive(school, export_id)
    parties = {p["id"]: p for p in AD.records_csv(zf, "tally_parties")}
    assert parties[str(party_id)]["ledger_name"] == "Synthetic Export Ledger"
    assert parties[str(party_id)]["closing_balance"] == "1500.00"
    devices = AD.records_csv(zf, "tally_devices")
    assert devices
    assert "key_ciphertext" not in devices[0]
    assert "next_key_ciphertext" not in devices[0]
    codes = AD.records_csv(zf, "tally_enrolment_codes")
    assert codes
    assert "code_hash" not in codes[0]
    for table in ("tally_groups", "tally_syncs", "tally_party_links"):
        assert f"records/{table}.csv" in zf.namelist(), table


def test_FR_ADM_001_completion_is_audited_notified_and_the_job_finished(
    school: Any, records: dict[str, Any], admin_engine: Engine
) -> None:
    export_id = AD.ready_export(admin_engine, school)
    actions = [e["action"] for e in AD.audit_rows(admin_engine, school.tenant_id, export_id)]
    assert actions == ["admin.export.requested", "admin.export.completed"]
    completed = AD.audit_rows(admin_engine, school.tenant_id, export_id)[1]["summary"]
    assert completed["tables"]["student_values"] >= 1
    assert completed["archive_kib"] >= 1
    # The audit CSV inside the archive is the audit module's export, itself audited.
    exported = _events(admin_engine, school.tenant_id, "audit.exported")
    assert exported
    notes = AD.notifications(admin_engine, school.tenant_id, export_id)
    assert notes == [
        (
            "admin.tenant_export.ready",
            school.people["owner"].membership_id,
            {"tenant_export_id": str(export_id), "hours": 24},
        )
    ]
    row = AD.row(admin_engine, export_id)
    with admin_engine.connect() as c:
        status: object = c.execute(
            text("SELECT status FROM ops.job_runs WHERE id = :j"), {"j": row["job_id"]}
        ).scalar_one()
    assert status == "succeeded"
    # Running a finished export again changes nothing (idempotent worker).
    assert AD.run(school, export_id) == "ready"
    assert len(AD.audit_rows(admin_engine, school.tenant_id, export_id)) == 2


def test_DL_07_restricted_document_files_are_withheld_unless_restricted_details_are_asked(
    school: Any, records: dict[str, Any], admin_engine: Engine
) -> None:
    owner = school.people["owner"].user_id
    c3_bytes = b"%PDF-1.4 synthetic restricted evidence DL07"
    sheet_bytes = b"name,category\r\nSynthetica,obc\r\n"
    c3_doc = D.make_document(
        admin_engine,
        school.tenant_id,
        owner,
        sensitivity="C3",
        purpose="evidence",
        doc_type="other",
        data=c3_bytes,
    )
    sheet_doc = D.make_document(
        admin_engine,
        school.tenant_id,
        owner,
        purpose="import_file",
        doc_type="other",
        data=sheet_bytes,
        mime_type="text/csv",
        ext="csv",
    )

    masked_id = AD.ready_export(admin_engine, school)
    zf = AD.archive(school, masked_id)
    names = set(zf.namelist())
    assert f"documents/{c3_doc}/v1.pdf" not in names
    assert f"documents/{sheet_doc}/v1.csv" not in names
    assert f"documents/{records['document']}/v1.pdf" in names  # C2 files still shipped
    everything = b"".join(zf.read(n) for n in names)
    assert c3_bytes not in everything
    assert sheet_bytes not in everything
    withheld = {r["document_id"]: r for r in AD.records_csv(zf, "documents_withheld")}
    assert set(withheld) >= {str(c3_doc), str(sheet_doc)}
    assert str(records["document"]) not in withheld
    row = withheld[str(c3_doc)]
    assert row["title"] == "Synthetic circular"
    assert row["classification"] == "C3"
    assert row["version_no"] == "1"
    assert row["reason"] == "restricted, not included"
    assert withheld[str(sheet_doc)]["reason"] == "restricted, not included"
    manifest = json.loads(zf.read("manifest.json"))
    assert manifest["documents"]["withheld"] >= 2
    assert manifest["documents"]["files"] == len([n for n in names if n.startswith("documents/")])

    full_id = AD.ready_export(admin_engine, school, include_sensitive=True)
    full = AD.archive(school, full_id)
    assert full.read(f"documents/{c3_doc}/v1.pdf") == c3_bytes
    assert full.read(f"documents/{sheet_doc}/v1.csv") == sheet_bytes
    assert AD.records_csv(full, "documents_withheld") == []
    assert json.loads(full.read("manifest.json"))["documents"]["withheld"] == 0


def test_FR_ADM_001_include_sensitive_shows_c3_but_never_aadhaar_as_printed(
    school: Any, records: dict[str, Any], admin_engine: Engine
) -> None:
    export_id = AD.ready_export(admin_engine, school, include_sensitive=True)
    requested = AD.audit_rows(admin_engine, school.tenant_id, export_id)[0]["summary"]
    assert requested["include_sensitive"] is True
    assert {"category", "health_notes", "aadhaar_last4", "guardian_phone"} <= set(
        requested["sensitive_columns"]
    )
    assert "aadhaar_name_as_printed" not in requested["sensitive_columns"]
    zf = AD.archive(school, export_id)
    values = [
        v
        for v in AD.records_csv(zf, "student_values")
        if v["student_id"] == str(records["student"])
    ]
    by_key = {v["attribute_key"]: v for v in values}
    assert by_key["category"]["value"] == "obc"
    assert by_key["health_notes"]["value"] == NOTE
    assert by_key["aadhaar_last4"]["value"] == "XXXX XXXX 4821"  # PRV-014
    assert by_key["aadhaar_name_as_printed"]["value_state"] == "withheld"
    assert PRINTED.encode() not in b"".join(zf.read(n) for n in zf.namelist())
    guardian = {g["id"]: g for g in AD.records_csv(zf, "guardians")}[str(records["guardian"])]
    assert guardian["phone"] == PHONE
    assert guardian["address"] == ADDRESS
    assert "c3_masked" not in AD.records_json(zf, "student_values")["notes"]


# --- downloads ------------------------------------------------------------------------------------


def test_FR_ADM_001_download_link_is_short_lived_audited_and_for_holders_only(
    school: Any, records: dict[str, Any], admin_engine: Engine
) -> None:
    export_id = AD.ready_export(admin_engine, school)
    store = D.memory_store()
    for role, person in (("owner", school.people["owner"]), ("owner", school.people["owner_2"])):
        with tenant_session(school.tenant_id, person.user_id) as db:
            link = admin.download_url(db, AD.ctx(school, person, role), export_id)
        assert link.filename.startswith("schoolos-export-")
        assert link.filename.endswith(".zip")
        assert link.content_type == "application/zip"
        assert store.gets[-1]["ttl"] <= 300
        assert store.gets[-1]["key"] == f"t/{school.tenant_id}/tenant-export/{export_id}.zip"
    downloads = [
        e["summary"]
        for e in AD.audit_rows(admin_engine, school.tenant_id, export_id)
        if e["action"] == "admin.export.downloaded"
    ]
    assert [d["own_export"] for d in downloads] == [True, False]
    principal = school.people["principal"]
    with (
        tenant_session(school.tenant_id, principal.user_id) as db,
        pytest.raises(Forbidden),
    ):
        admin.download_url(db, AD.ctx(school, principal, "principal"), export_id)
    owner = school.people["owner"]
    stale = dataclasses.replace(AD.ctx(school, owner, "owner"), auth_time=None)
    with tenant_session(school.tenant_id, owner.user_id) as db, pytest.raises(StepUpRequired):
        admin.download_url(db, stale, export_id)


def test_FR_ADM_001_download_states_not_ready_failed_and_expired(
    school: Any, admin_engine: Engine
) -> None:
    owner = school.people["owner"]
    queued = AD.queued_export(admin_engine, school)
    with tenant_session(school.tenant_id, owner.user_id) as db, pytest.raises(Conflict) as exc:
        admin.download_url(db, AD.ctx(school, owner, "owner"), queued)
    assert exc.value.code == "export_not_ready"
    assert admin.abandon(school.tenant_id, queued) is True
    with tenant_session(school.tenant_id, owner.user_id) as db, pytest.raises(Conflict) as exc:
        admin.download_url(db, AD.ctx(school, owner, "owner"), queued)
    assert exc.value.code == "export_failed"
    ready = AD.ready_export(admin_engine, school)
    with admin_engine.begin() as c:
        c.execute(
            text(
                "UPDATE ops.tenant_exports SET expires_at = now() - interval '1 minute' "
                "WHERE id = :i"
            ),
            {"i": ready},
        )
    with tenant_session(school.tenant_id, owner.user_id) as db, pytest.raises(Conflict) as exc:
        admin.download_url(db, AD.ctx(school, owner, "owner"), ready)
    assert exc.value.code == "export_expired"


def test_FR_ADM_001_archive_is_purged_24_hours_after_it_was_ready(
    school: Any, admin_engine: Engine
) -> None:
    export_id = AD.ready_export(admin_engine, school)
    key = f"t/{school.tenant_id}/tenant-export/{export_id}.zip"
    store = D.memory_store()
    assert key in store.objects
    admin.purge_expired(school.tenant_id, now=dt.datetime.now(dt.UTC) + dt.timedelta(hours=23))
    assert key in store.objects, "kept while the link is valid"
    admin.purge_expired(school.tenant_id, now=dt.datetime.now(dt.UTC) + dt.timedelta(hours=25))
    assert key not in store.objects
    # docs/08 §7: an automatic retention deletion discards (tag for the 1-day bucket rule).
    assert key in store.discarded
    row = AD.row(admin_engine, export_id)
    assert row["status"] == "expired"
    assert row["files_deleted_at"] is not None
    expired = [
        e
        for e in AD.audit_rows(admin_engine, school.tenant_id, export_id)
        if e["action"] == "admin.export.expired"
    ]
    assert expired
    assert expired[0]["actor_type"] == "system"
    owner = school.people["owner"]
    with tenant_session(school.tenant_id, owner.user_id) as db:
        out = admin.get_export(db, AD.ctx(school, owner, "owner"), export_id)
    assert out.status == "expired"
    assert out.can_download is False
    assert out.size_bytes is None


# --- failures -------------------------------------------------------------------------------------


def test_FR_ADM_001_export_fails_when_the_requester_lost_the_permission(
    school: Any, admin_engine: Engine
) -> None:
    AD.settle(admin_engine, school)
    person = AD.W.add_member(admin_engine, school.tenant_id, ["owner"])
    school.people["temp_owner"] = person
    c = AD.ctx(school, person, "owner")
    with tenant_session(school.tenant_id, person.user_id) as db:
        out = admin.request_export(db, c, TenantExportCreate())
    with admin_engine.begin() as conn:
        conn.execute(
            text("DELETE FROM core.membership_roles WHERE membership_id = :m"),
            {"m": person.membership_id},
        )
    # The worker re-reads the requester's roles from the database (no cache involved).
    assert AD.run(school, out.id) == "failed"
    row = AD.row(admin_engine, out.id)
    assert row["error_code"] == "permission_revoked"
    actions = [e["action"] for e in AD.audit_rows(admin_engine, school.tenant_id, out.id)]
    assert actions == ["admin.export.requested", "admin.export.failed"]
    notes = AD.notifications(admin_engine, school.tenant_id, out.id)
    assert [n[0] for n in notes] == ["admin.tenant_export.failed"]
    assert f"t/{school.tenant_id}/tenant-export/{out.id}.zip" not in D.memory_store().objects


def test_FR_ADM_001_too_large_fails_without_storing_anything(
    school: Any, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    AD.settle(admin_engine, school)
    D.make_document(admin_engine, school.tenant_id, school.people["owner"].user_id)
    cfg = load_config()
    small = cfg.model_copy(
        update={"tenant_export": cfg.tenant_export.model_copy(update={"max_document_bytes": 1})}
    )
    monkeypatch.setattr(admin, "load_config", lambda: small)
    out = AD.request(school)
    assert AD.run(school, out.id) == "failed"
    assert AD.row(admin_engine, out.id)["error_code"] == "too_large"
    writer = D.memory_store().writers[-1]
    assert writer.aborted
    assert f"t/{school.tenant_id}/tenant-export/{out.id}.zip" not in D.memory_store().objects


def test_FR_ADM_001_a_changed_document_is_never_shipped(school: Any, admin_engine: Engine) -> None:
    AD.settle(admin_engine, school)
    doc = D.make_document(admin_engine, school.tenant_id, school.people["owner"].user_id)
    key = f"t/{school.tenant_id}/docs/{doc}/v1/original.pdf"
    store = D.memory_store()
    original = store.objects[key]
    store.objects[key] = dataclasses.replace(original, data=original.data + b"tampered")
    try:
        out = AD.request(school)
        assert AD.run(school, out.id) == "failed"
        assert AD.row(admin_engine, out.id)["error_code"] == "integrity_mismatch"
        assert store.writers[-1].aborted
    finally:
        store.objects[key] = original


def test_FR_ADM_001_transient_errors_abort_the_upload_and_retry(
    school: Any, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    AD.settle(admin_engine, school)
    out = AD.request(school)

    def boom(*_: Any, **__: Any) -> list[Any]:
        raise RuntimeError("synthetic storage outage")

    monkeypatch.setattr(documents_service, "export_files", boom)
    with pytest.raises(RuntimeError):
        AD.run(school, out.id)
    assert D.memory_store().writers[-1].aborted
    assert AD.row(admin_engine, out.id)["status"] == "running"
    monkeypatch.undo()
    assert AD.run(school, out.id) == "ready"  # the retry starts again from nothing


def test_FR_ADM_001_an_archive_stored_before_the_export_failed_is_purged(
    school: Any, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The upload completed but recording ``ready`` failed until the worker gave up: the row is
    ``failed`` without an object key, yet the whole school's archive is in the bucket. The purge
    deletes it at its fixed key (docs/05 §7.3) instead of leaving it to the bucket backstop."""
    AD.settle(admin_engine, school)
    out = AD.request(school)

    def lost(*_: Any, **__: Any) -> str:
        raise RuntimeError("synthetic database outage")

    monkeypatch.setattr(admin, "_complete", lost)
    with pytest.raises(RuntimeError):
        AD.run(school, out.id)
    monkeypatch.undo()
    key = f"t/{school.tenant_id}/tenant-export/{out.id}.zip"
    store = D.memory_store()
    assert key in store.objects
    assert admin.abandon(school.tenant_id, out.id) is True
    assert AD.row(admin_engine, out.id)["object_key"] is None
    admin.purge_expired(school.tenant_id, now=dt.datetime.now(dt.UTC) + dt.timedelta(hours=25))
    assert key not in store.objects
    assert key in store.discarded
    assert AD.row(admin_engine, out.id)["files_deleted_at"] is not None


def test_FR_ADM_001_staff_table_leaves_out_break_glass_support_memberships(
    school: Any, admin_engine: Engine
) -> None:
    """07 §6.4: a temporary platform_support membership is SchoolOS support staff, not the
    school's staff; its operator's name and email never go into the school's archive."""
    bg = AD._load("sos_test_breakglass_objects", AD._HERE.parents[1] / "breakglass" / "objects.py")
    bg.active_grant(school.tenant_id, school.people["owner"])
    with admin_engine.connect() as c:
        support: set[object] = set(
            c.execute(
                text(
                    "SELECT mr.membership_id FROM core.membership_roles mr "
                    "JOIN core.roles r ON r.id = mr.role_id "
                    "WHERE mr.tenant_id = :t AND r.key = 'platform_support'"
                ),
                {"t": school.tenant_id},
            ).scalars()
        )
    assert support
    export_id = AD.ready_export(admin_engine, school)
    staff = AD.records_csv(AD.archive(school, export_id), "staff")
    assert {r["membership_id"] for r in staff}.isdisjoint({str(m) for m in support})
    assert str(school.people["owner"].membership_id) in {r["membership_id"] for r in staff}


def test_FR_ADM_003_archive_holds_join_slips_contact_slips_verified_answers_and_brief_choices(
    school: Any, records: dict[str, Any], admin_engine: Engine
) -> None:
    """Wave T2 (D102; docs/08 §29): join slips and change-of-number slips are about a parent
    (F14-5), so they are in the archive, without the code's hash or any part of a phone
    number; the school's verified Ask answers and each member's weekly brief choices too."""
    owner = school.people["owner"]
    join_id, change_id, answer_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    with admin_engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO msg.join_codes (id, tenant_id, code_hash, guardian_id, categories, "
                "expires_at, created_by) VALUES (:i, :t, :h, :g, ARRAY['notices','fees'], "
                "now() + interval '30 days', :u)"
            ),
            {
                "i": join_id,
                "t": school.tenant_id,
                "h": b"\x11" * 32,
                "g": records["guardian"],
                "u": owner.user_id,
            },
        )
        c.execute(
            text(
                "INSERT INTO msg.contact_changes (id, tenant_id, guardian_id, code_hash, "
                "categories, expires_at, old_phone_bidx, old_phone_key_version, old_last4, "
                "created_by) VALUES (:i, :t, :g, :h, ARRAY['notices'], "
                "now() + interval '30 days', :b, 1, '1234', :u)"
            ),
            {
                "i": change_id,
                "t": school.tenant_id,
                "g": records["guardian"],
                "h": b"\x12" * 32,
                "b": b"\x13" * 32,
                "u": owner.user_id,
            },
        )
        c.execute(
            text(
                "INSERT INTO kb.verified_answers (id, tenant_id, question_canonical, language, "
                "answer_text, citations, verified_by, verified_at) VALUES (:i, :t, "
                "'Synthetic school timings?', 'en', 'Synthetic: 9 to 4', "
                "CAST(:c AS jsonb), :m, now())"
            ),
            {
                "i": answer_id,
                "t": school.tenant_id,
                "c": json.dumps([{"source": "sos://synthetic", "cited_text": "9 to 4"}]),
                "m": owner.membership_id,
            },
        )
        c.execute(
            text(
                "INSERT INTO ops.brief_preferences (tenant_id, membership_id, in_app, email) "
                "VALUES (:t, :m, false, true) ON CONFLICT (tenant_id, membership_id) "
                "DO UPDATE SET in_app = false, email = true"
            ),
            {"t": school.tenant_id, "m": owner.membership_id},
        )
    export_id = AD.ready_export(admin_engine, school)
    zf = AD.archive(school, export_id)

    joins = {r["id"]: r for r in AD.records_csv(zf, "messaging_join_codes")}
    join = joins[str(join_id)]
    assert join["guardian_id"] == str(records["guardian"])
    assert set(json.loads(join["categories"])) == {"notices", "fees"}
    assert join["used_at"] == ""
    assert {"code_hash", "tenant_id"}.isdisjoint(join)

    changes = {r["id"]: r for r in AD.records_csv(zf, "messaging_contact_changes")}
    change = changes[str(change_id)]
    assert change["guardian_id"] == str(records["guardian"])
    assert change["status"] == "issued"
    never = {
        "code_hash",
        "old_phone_bidx",
        "old_phone_key_version",
        "old_last4",
        "new_phone_ciphertext",
        "new_last4",
        "tenant_id",
    }
    assert never.isdisjoint(change)

    answers = {r["id"]: r for r in AD.records_csv(zf, "ask_verified_answers")}
    assert answers[str(answer_id)]["answer_text"] == "Synthetic: 9 to 4"
    assert answers[str(answer_id)]["verified_by"] == str(owner.membership_id)

    prefs = {r["membership_id"]: r for r in AD.records_csv(zf, "brief_preferences")}
    assert prefs[str(owner.membership_id)]["in_app"] == "false"
    assert prefs[str(owner.membership_id)]["email"] == "true"


# Every tenant table whose record class holds personal data (app/privacy/record_classes.yaml,
# erasure other than no_personal_data; the F14-5 coverage, docs/08 §29) is either in the archive
# (as the named records/<file>) or left out for the reason given here, which docs/05 §7.3 also
# lists. A new personal-data table fails this test until it is placed in one of the two.
EXPORTED_AS: dict[str, str] = {
    "sis.students": "students",
    "sis.enrollments": "enrollments",
    "sis.attribute_values": "student_values",
    "sis.promotion_runs": "promotion_runs",
    "sis.promotion_items": "promotion_items",
    "sis.senior_student_streams": "senior_student_streams",
    "sis.guardians": "guardians",
    "sis.student_guardians": "student_guardians",
    "core.memberships": "staff",
    "core.membership_roles": "staff",  # the "roles" column of each member
    "core.membership_scopes": "staff",  # the "scopes" column of each member
    "core.roles": "roles",
    "core.role_permissions": "roles",  # the "permissions" column of each role
    "kb.documents": "documents",
    "kb.document_versions": "document_versions",
    "kb.document_acl": "document_acl",
    "kb.verified_answers": "ask_verified_answers",
    "kb.user_memories": "ask_memories",
    "kb.user_memory_settings": "ask_memory_settings",
    "kb.circular_readings": "circular_readings",
    "kb.circular_suggestions": "circular_suggestions",
    "ops.parent_notices": "parent_notices",
    "ops.tasks": "tasks",
    "sis.certificates": "certificates",
    "sis.certificate_counters": "certificate_counters",
    "sis.certificate_verifications": "certificate_verifications",
    "sis.tc_requests": "tc_requests",
    "sis.attendance_marks": "attendance_marks",
    "sis.exams": "exams",
    "sis.exam_marks": "exam_marks",
    "sis.exam_mark_history": "exam_mark_history",
    "sis.year_results": "year_results",
    "sis.attendance_condonations": "attendance_condonations",
    "sis.attendance_letters": "attendance_letters",
    "sis.exam_schedule_entries": "exam_schedule_entries",
    "sis.exam_rooms": "exam_rooms",
    "sis.seating_plans": "seating_plans",
    "sis.seating_plan_rooms": "seating_plan_rooms",
    "sis.seat_assignments": "seat_assignments",
    "sis.invigilation_duties": "invigilation_duties",
    "sis.subject_results": "subject_results",
    "sis.report_card_remarks": "report_card_remarks",
    "sis.report_card_batches": "report_card_batches",
    "sis.report_cards": "report_cards",
    "sis.behaviour_notes": "behaviour_notes",
    "sis.insight_flags": "insight_flags",
    "sis.flag_actions": "flag_actions",
    "sis.insight_settings": "insight_settings",
    "sis.change_requests": "change_requests",
    "sis.dq_findings": "dq_findings",
    "sis.dq_runs": "dq_runs",
    "sis.dq_followups": "dq_followups",
    "sis.udise_movement_marks": "udise_movement_marks",
    "sis.udise_correction_requests": "udise_correction_requests",
    "sis.udise_correction_lines": "udise_correction_lines",
    "ops.disclosure_drafts": "disclosure_drafts",
    "ops.disclosure_snapshots": "disclosure_snapshots",
    "ops.disclosure_snapshot_documents": "disclosure_snapshot_documents",
    "ops.compliance_policy_acks": "compliance_policy_acks",
    "ops.committees": "committees",
    "ops.committee_meetings": "committee_meetings",
    "ops.committee_members": "committee_members",
    "ops.wellbeing_session_attendees": "wellbeing_session_attendees",
    "sis.wellbeing_referrals": "wellbeing_referrals",
    "sis.ptm_events": "ptm_events",
    "sis.ptm_sections": "ptm_sections",
    "sis.ptm_slots": "ptm_slots",
    "ops.staff_members": "staff_members",
    "ops.staff_verifications": "staff_verifications",
    "ops.staff_trainings": "staff_trainings",
    "ops.staff_training_attendees": "staff_training_attendees",
    "sis.import_batches": "import_batches",
    "sis.import_mapping_templates": "import_mapping_templates",
    "msg.messages": "messaging_messages",
    "msg.send_runs": "messaging_send_runs",
    "msg.broadcasts": "messaging_broadcasts",
    "msg.closures": "messaging_closures",
    "msg.closure_reopenings": "messaging_closure_reopenings",
    "msg.optins": "messaging_optins",
    "msg.contact_changes": "messaging_contact_changes",
    "msg.absence_replies": "messaging_absence_replies",
    "msg.join_codes": "messaging_join_codes",
    "sis.apaar_consents": "apaar_consents",
    "sis.apaar_consent_settings": "apaar_consent_settings",
    "sis.consents": "consents",
    "ops.breach_records": "breach_records",
    "ops.breach_affected": "breach_affected",
    "ops.breach_reminders": "breach_reminders",
    "ops.tally_parties": "tally_parties",
    "ops.tally_bills": "tally_bills",
    "ops.tally_party_links": "tally_party_links",
    "ops.tally_groups": "tally_groups",
    "ops.tally_devices": "tally_devices",
    "ops.tally_enrolment_codes": "tally_enrolment_codes",
    "ops.tally_export_settings": "tally_export_settings",
    "ops.tally_voucher_exports": "tally_voucher_exports",
    "ops.tally_exported_vouchers": "tally_exported_vouchers",
    "audit.events": "audit/audit-log.csv",
    "ops.privacy_requests": "privacy_requests",
    "ops.privacy_request_events": "privacy_request_events",
    "ops.privacy_request_links": "privacy_request_links",
    "ops.legal_holds": "legal_holds",
    "ops.privacy_admission_notices": "privacy_admission_notices",
    "ops.brief_preferences": "brief_preferences",
    "sis.admission_enquiries": "admission_enquiries",
    "sis.admission_enquiry_events": "admission_enquiry_events",
    "sis.hpc_entries": "hpc_entries",
    "sis.hpc_batches": "hpc_batches",
    "sis.hpc_cards": "hpc_cards",
}
# The fees module names each fin table fees_<table> (FR-FEE-027).
_FIN_EXPORTED = [
    "fee_settings",
    "fee_heads",
    "fee_plans",
    "fee_plan_lines",
    "fee_plan_instalments",
    "student_fee_accounts",
    "concessions",
    "adjustments",
    "payment_connections",
    "payment_intents",
    "receipt_counters",
    "receipts",
    "receipt_allocations",
    "receipt_cancellations",
    "refunds",
    "ledger_entries",
    "day_closes",
    "provider_payments",
    "reconciliation_runs",
    "reconciliation_items",
    "upi_settings",
    "upi_confirmations",
    "tax_certificates",
    "cheque_status_events",
    "financing_settings",
    "financing_partners",
    "financed_payments",
    "financing_settlement_imports",
    "financing_settlement_lines",
    "financing_cost_entries",
    "fee_sponsors",
    "fee_sponsorships",
    "sponsor_payments",
    "sponsor_payment_receipts",
    "sibling_rules",
    "sibling_concession_links",
    "sibling_concession_ends",
    "sibling_suggestion_notices",
    "autopay_settings",
    "autopay_plans",
    "autopay_mandates",
    "autopay_debits",
    "fee_followups",
    "bank_statement_imports",
    "bank_statement_lines",
]
EXPORTED_AS.update({f"fin.{t}": f"fees_{t}" for t in _FIN_EXPORTED})
EXPORTED_AS.update(
    {"fin.fee_addons": "fees_addons", "fin.fee_addon_assignments": "fees_addon_assignments"}
)

NOT_EXPORTED: dict[str, str] = {
    "sis.student_profiles": "derived search projection of student_values",
    "kb.upload_intents": "short-lived upload bookkeeping; the uploaded versions are exported",
    "kb.document_chunks": "derived search index of the documents, whose files are exported",
    "kb.embedding_cache": "derived vectors of document and question text",
    "kb.queries": "the Ask query log is not exported (docs/05 §12)",
    "kb.conversations": "the Ask conversations are not exported (docs/05 §12)",
    "kb.knowledge_gaps": "redacted, pooled working list with no asker (docs/05 §12)",
    "kb.knowledge_gap_queries": "links of the pooled gaps to the query log",
    "fin.provider_events": "the payment webhook inbox (encrypted payloads, short-lived)",
    "msg.inbound_events": "kind and time with a phone blind index only; nothing readable",
    "msg.provider_events": "the WhatsApp webhook inbox (encrypted payloads, short-lived)",
    "sis.import_rows": "parsed import rows; their values are in student_values",
    "sis.import_cell_edits": "staged cell edits; their values are in student_values",
    "sis.extraction_batches": "register-photo working data, deleted after review",
    "sis.extraction_pages": "register-photo working data, deleted after review",
    "sis.extraction_items": "register-photo working data, deleted after review",
    "ops.exports": "pre-check export records (the files expire in days)",
    "ops.export_files": "pre-check export files (they expire in days)",
    "ops.notifications": "in-app notifications (working messages)",
    "core.public_handles": "link secrets; the records they point at are exported",
    "ops.break_glass_grants": "SchoolOS support staff; every request, decision and use is in "
    "the audit log",
    "audit.chain_heads": "hash-chain bookkeeping of the exported audit log",
    "audit.chain_verifications": "hash-chain bookkeeping of the exported audit log",
    "ops.privacy_request_counters": "reference-number counters (bookkeeping)",
}


def _personal_data_tables() -> set[str]:
    from app.privacy import config as privacy_config

    return {
        table
        for cls in privacy_config.record_classes().classes.values()
        if cls.erasure != "no_personal_data"
        for table in cls.tables
    }


def test_FR_ADM_003_every_personal_data_table_is_exported_or_left_out_for_a_reason() -> None:
    """Wave T2 (D102): the F14-5 coverage marks which tables hold personal data; each one is in
    the school's full export or listed with the reason it is left out (docs/05 §7.3)."""
    personal = _personal_data_tables()
    assert not set(EXPORTED_AS) & set(NOT_EXPORTED)
    placed = set(EXPORTED_AS) | set(NOT_EXPORTED)
    assert personal - placed == set(), "place each in EXPORTED_AS or NOT_EXPORTED"
    assert placed - personal == set(), "no longer a personal-data table"
    archive_files = {f for f in EXPORTED_AS.values() if not f.startswith("audit/")}
    assert archive_files <= EXPECTED_TABLES, archive_files - EXPECTED_TABLES
