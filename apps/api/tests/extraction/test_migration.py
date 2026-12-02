"""0016_extraction on a populated database (CLAUDE.md §6.12, §8; docs/05 §5).

A fresh database is migrated to head and seeded with a synthetic school (``seed-synthetic``);
a register page is extracted and one row confirmed through the services, so all three
extraction tables, a student and its evidence-linked values hold data. The walk
head -> 0011 -> head -> 0011 -> head must succeed with that data present, and the tables must be
tenant-isolated (RLS ENABLE + FORCE, tenant_isolation) with DELETE revoked from the app role.
"""

from __future__ import annotations

import io
import sys
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from pydantic import SecretStr
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url

from app.core import db as core_db
from app.core.config import Environment, KeyWrapperKind, Settings
from app.core.crypto import LocalDevKeyWrapper
from app.core.db import tenant_session
from app.devtools import seed_synthetic as cli
from app.devtools import seeder
from app.extraction import service
from app.extraction.schemas import BatchCreate, ItemConfirm

# One school's story told in order (each test goes on from the last): `make test-order` moves the
# module, not its tests.
pytestmark = [pytest.mark.db, pytest.mark.random_order(disabled=True)]
X = sys.modules["sos_test_extraction_support"]
DB = "schoolos_extraction_migration"
TABLES = ("sis.extraction_batches", "sis.extraction_pages", "sis.extraction_items")
SETTINGS = Settings(
    env=Environment.CI,
    key_wrapper=KeyWrapperKind.LOCAL_DEV,
    local_dev_master_key=SecretStr("synthetic-ci-master-key-0123456789abcdef"),
)


def _below(cfg: Config) -> str:
    """The revision under 0016_extraction (0011 while developing; the lead relinks wave 2)."""
    from alembic.script import ScriptDirectory

    rev = ScriptDirectory.from_config(cfg).get_revision("0016_extraction")
    assert rev is not None
    down = rev.down_revision
    assert isinstance(down, str)
    return down


@pytest.fixture
def populated(
    test_database: Any, make_alembic_config: Callable[[str], Config]
) -> Iterator[tuple[Config, Engine]]:
    url = test_database.create_at_head(DB)
    cfg = make_alembic_config(url)
    engines = {
        "app": create_engine(test_database.url_for("sos_app", "test-app-pw", DB)),
        "platform": create_engine(test_database.url_for("sos_platform", "test-platform-pw", DB)),
        "admin": create_engine(
            make_url(test_database.admin_url).set(database=DB).render_as_string(hide_password=False)
        ),
    }
    saved = {k: core_db.get_engine(k) for k in ("app", "platform")}
    core_db.set_engine("app", engines["app"])
    core_db.set_engine("platform", engines["platform"])
    try:
        code = cli.main(
            ["--tenants", "1", "--code-prefix", "extm", "--no-operations", "--no-school-records"],
            settings=SETTINGS,
            stdout=io.StringIO(),
            stderr=io.StringIO(),
            wrapper=LocalDevKeyWrapper(SETTINGS),
            owner_bootstrap=seeder.PlatformOwnerBootstrap(),
        )
        assert code == cli.EXIT_OK
        _extract_and_confirm(engines["admin"])
        yield cfg, engines["admin"]
    finally:
        for kind, engine in saved.items():
            core_db.set_engine(kind, engine)
        for engine in engines.values():
            engine.dispose()


def _extract_and_confirm(admin: Engine) -> None:
    X.SW.configure_keyring()
    X.D.memory_store()
    with admin.connect() as c:
        row = c.execute(
            text(
                "SELECT m.tenant_id, m.user_id, m.id AS membership_id FROM core.memberships m "
                "WHERE m.status = 'active' ORDER BY m.created_at LIMIT 1"
            )
        ).one()
    person = X.W.Person("office_admin", row.user_id, row.membership_id, "sub", "Synthetic")
    ctx = X.SW.ctx_for(row.tenant_id, person, "office_admin")
    rows = [X.register_row(f"Synthetica Walk {i}") for i in range(3)]
    doc = X.register_scan(admin, row.tenant_id, row.user_id, X.page_png(rows))
    with tenant_session(row.tenant_id, row.user_id) as s:
        batch = service.create_batch(s, ctx, BatchCreate(document_ids=[doc]))
    service.process_batch(row.tenant_id, batch.id)
    items = X.item_ids(admin, batch.id)
    with tenant_session(row.tenant_id, row.user_id) as s:
        service.confirm_item(
            s, ctx, items[0], ItemConfirm(fields={"full_name": "Synthetica Walk 0"})
        )


def _scalar(admin: Engine, sql: str) -> Any:
    with admin.connect() as c:
        return c.execute(text(sql)).scalar_one()


def test_CLAUDE_6_12_extraction_migration_reversible_with_data(
    populated: tuple[Config, Engine],
) -> None:
    cfg, admin = populated
    below = _below(cfg)
    assert _scalar(admin, "SELECT count(*) FROM sis.extraction_items") == 3
    assert (
        _scalar(admin, "SELECT count(*) FROM sis.extraction_items WHERE status = 'confirmed'") == 1
    )
    students = _scalar(admin, "SELECT count(*) FROM sis.students")
    command.downgrade(cfg, below)
    for table in TABLES:
        assert _scalar(admin, f"SELECT to_regclass('{table}') IS NULL") is True
    assert _scalar(admin, "SELECT count(*) FROM sis.students") == students, "records untouched"
    command.upgrade(cfg, "0016_extraction")
    command.downgrade(cfg, below)
    command.upgrade(cfg, "head")
    for table in TABLES:
        assert _scalar(admin, f"SELECT count(*) FROM {table}") == 0


def test_SEC_001_extraction_tables_are_tenant_isolated(admin_engine: Engine) -> None:
    with admin_engine.connect() as c:
        for table in TABLES:
            schema, name = table.split(".")
            flags = c.execute(
                text(
                    "SELECT c.relrowsecurity, c.relforcerowsecurity FROM pg_class c "
                    "JOIN pg_namespace n ON n.oid = c.relnamespace "
                    "WHERE n.nspname = :s AND c.relname = :n"
                ),
                {"s": schema, "n": name},
            ).one()
            assert tuple(flags) == (True, True), table
            policies: set[str] = set(
                c.execute(
                    text(
                        "SELECT policyname FROM pg_policies "
                        "WHERE schemaname = :s AND tablename = :n"
                    ),
                    {"s": schema, "n": name},
                ).scalars()
            )
            # ADR-0029: plus the restrictive offboarding purge policy for sos_purger only
            # (its shape is pinned by tests/tenancy/test_offboarding_purge.py).
            assert policies == {"tenant_isolation", "offboarding_purge"}, table
            can_delete: object = c.execute(
                text("SELECT has_table_privilege('sos_app', :t, 'DELETE')"), {"t": table}
            ).scalar_one()
            assert can_delete is False, table


def test_SEC_001_other_school_rows_are_invisible(world: Any, admin_engine: Engine) -> None:
    item = X.pending_item(admin_engine, world.b)
    with tenant_session(world.a.tenant_id) as s:
        seen: object = s.execute(
            text("SELECT count(*) FROM sis.extraction_items WHERE id = :i"), {"i": item}
        ).scalar_one()
    assert seen == 0
    with tenant_session(world.b.tenant_id) as s:
        assert (
            s.execute(
                text("SELECT count(*) FROM sis.extraction_items WHERE id = :i"), {"i": item}
            ).scalar_one()
            == 1
        )


# --- 0018_extraction_redaction (PRV-016) ----------------------------------------------------

REDACTION = "0018_extraction_redaction"


def _page_flags(admin: Engine) -> tuple[Any, ...]:
    with admin.connect() as c:
        return tuple(
            c.execute(
                text(
                    "SELECT p.aadhaar_detected, p.image_withheld, b.pages_withheld "
                    "FROM sis.extraction_pages p JOIN sis.extraction_batches b "
                    "ON b.tenant_id = p.tenant_id AND b.id = p.batch_id"
                )
            ).one()
        )


def test_PRV_016_downgrade_refuses_while_redacted_pages_exist_and_round_trips_otherwise(
    populated: tuple[Config, Engine],
) -> None:
    from sqlalchemy.exc import DBAPIError

    cfg, admin = populated
    with admin.begin() as c:
        c.execute(
            text("UPDATE sis.extraction_pages SET aadhaar_detected = true, image_redacted = true")
        )
    assert _page_flags(admin) == (True, False, 0)
    before = _scalar(admin, "SELECT version_num FROM ops.alembic_version")
    # head (each later revision is added here)
    assert before in {
        REDACTION,
        "0019_export_access",
        "0020_provisioning_runs",
        "0021_kb_tables",
        "0022_promotions",
        "0023_api_gaps",
        "0026_dek_rotation",
        "0024_kb_metering",
        "0027_identity_issuer",
        "0028_profile_scope",
        "0029_invoice_pdfs",
        "0029_kb_v2",
        "0030_import_cell_edits",
        "0031_admin",
        "0032_offboarding",
        "0033_certificates",
        "0034_circulars",
        "0035_student_insights",
        "0036_tally",
        "0037_notice_drafting",
        "0038_ask_conversations",
        "0040_contextual_retrieval",
        "0041_billing_catalogue",
        "0042_apaar_id",
        "0043_plan_row_version",
        "0044_purge_flag_role",
        "0045_invitation_consent",
        "0046_audit_append_guard",
        "0047_security_decisions",
        "0048_narrow_app_grants",
        "0049_open_items",
        "0050_verified_answer_drafter",
        "0051_apaar_consent_pen",
        "0052_boards_import_presets",
        "0053_readiness",
        "0054_r1_finish",
        "0055_public_handles",
        "0057_messaging_core",  # R2-1C
        "0056_certificate_verifications",
        "0058_fees_core",
        "0060_fees_upi",  # R2-2E (R2-2D adds 0059; re-chained at merge)
        "0059_payments_online",  # R2-2D
        "0061_messaging_sends",  # R2-3G
        "0062_messaging_finish",  # R2-3J
        "0063_r2_closeout",  # R2-4
        "0064_portal_calendar",  # R3-1D
        "0065_disclosure",  # R3-1C
        "0066_privacy_requests",  # R3-1A (re-chained at merge)
        "0067_consents_breach",  # R3-1B
        "0068_incident_reopen",  # R3-2F (D48)
        "0069_incident_reopen_notice",  # R3-2G track A (D49)
        "0071_subscription_billing_anchor",  # FR-PLT-015 billing day anchor
        "0072_outbox_retention",  # D51 outbox retention
        "0073_admission_no_ci",  # D53
        "0074_tenant_audit_retention",  # D51 for the control plane
        "0075_breach_retention",  # D58 breach register retention
        "0076_drop_adm_no_exact",  # D64 contract step after D53
        "0077_tally_bills",  # D63 bill-wise Tally dues
        "0078_accept_invite_suspended",  # D67 (ADR-0056)
        "0079_audit_outbox_set_once",  # D68 delivered_at set once
        "0080_audit_ti_fixes",  # audit 2026-11-08 TI-01, TI-02
        "0081_audit_bl_fixes",  # audit 2026-11-08 BL-05 claimed messages count in the cap
        "0082_audit_ym_fixes",  # audit 2026-11-09 YM-06 e-mail sent at most once per event
        "0083_fee_tax_cert",  # FM-06 tuition fee certificate for income tax (D84)
        "0084_exam_lock_enrol",  # D84 exam lock, marks history, enrolment start (FT-01, FT-09)
        "0085_fee_arrears",  # FM-01 fee write-off reason (D84)
        "0086_dpdp_readiness",  # FC-03 / FP-13 DPDP readiness, notice at admission, WhatsApp
        "0087_legal_holds",  # FC-12 legal holds (ADR-0059)
        "0088_fee_addons",  # FM-02 per-student add-on fees (D85)
        "0089_school_calendar",  # FT-06 school calendar (D85)
        "0090_year_end",  # FT-08 year-end results (D85)
        "0091_udise_followup",  # FO-01/FO-03 follow-ups and UDISE+ to-do ticks
        "0092_udise_corrections",  # FO-02 UDISE+ correction requests, FO-04 UDISE+ row matches
        "0093_msg_reach_closure",  # FP-02 urgent closure messages (D85)
        "0094_tally_vouchers",  # FM-03 Tally voucher export (D85)
        "0095_weekly_brief",  # FA-05 weekly management brief
        "0096_compliance_register",  # FC-01 compliance certificate register
        "0097_ew_followups",  # FT-13 flag reviews, FT-14 completeness permissions
        "0098_drills_policies",  # FC-09/FC-10 safety checks, policies and acknowledgements
        "0099_knowledge_gaps",  # FA-06 knowledge gaps
        "0100_closure_reopen",  # FP-02 closure parent page and reopening message (D86)
        "0101_inspection_packs",  # FC-07/FO-12 inspection readiness packs
        "0102_tc_requests",  # FO-09 TC request log
        "0103_bank_matching",  # FM-08 cheque and bank transfer matching
        "0104_board_candidate",  # FO-10 board candidate medium, languages, subjects, photo tick
        "0105_invoice_payment_links",  # FA-13 SchoolOS invoice payment links
        "0106_subject_catalogue",  # FT-02 subject catalogue and subject teachers
        "0107_contact_changes",  # FP-06 guardian phone changes
        "0108_f5_leftovers",  # F5 follow-ups
        "0109_absence_replies",  # FP-09 absence alert replies
        "0110_exam_fee_reminders",  # FR-FEE-143 dues before exams
        "0111_notice_draft_role",  # FR-KB-108 notice drafts
        "0112_upi_autopay",  # ADR-0064 UPI Autopay
        "0113_parent_checks",  # FR-APC/FR-DPDP parent checks
        "0114_report_cards",  # FT-03/FT-04 schemes and report cards
        "0115_fee_financing",  # ADR-0063 fee financing
        "0116_wellbeing",  # FR-WEL student wellbeing guidelines and referrals (ADR-0062)
        "0117_admissions_enquiries",  # ADR-0061 admissions desk
        "0118_board_marks",  # FT-10 board marks pre-check, second exam list (D89)
        "0119_report_card_remark_drafts",  # ADR-0065 remark draft role and feature (D90)
        "0120_parent_report_card_link",  # F7 report card parent links (FR-PUB-017..030)
        "0121_hpc_cards",  # ADR-0066 holistic progress cards (D90)
        "0122_ptm_pack",  # F7 parent-teacher meetings and the PTM pack
        "0123_committees",  # FC-05 committees register (ADR-0068)
        "0124_staff_register",  # F8 staff register and staff safety register (ADR-0067)
        "0125_fee_sponsors",  # FM-11 sponsor and scheme payers
        "0126_school_groups",  # FA-09 school groups and consolidated invoices
        "0127_whatsapp_relay",  # FP-12 WhatsApp relay for dedicated schools (ADR-0070)
        "0128_senior_secondary",  # F9 CBSE Classes XI-XII streams (ADR-0071)
        "0129_attendance_eligibility",  # FT-07 board attendance eligibility (FR-ATT-036)
        "0130_dedicated_public",  # ADR-0072 template URL origin for dedicated parent pages
        "0131_sibling_concessions",  # FR-FEE-226..245 sibling concessions
        "0132_followups",  # F9 follow-ups (disclosure teachers, PTM cancellation, Tally, staff)
        "0133_attendance_letters",  # FT-07 attendance-shortage parent letters (FR-ATT-061)
        "0134_exam_seating",  # F10 exam schedule, seating plans and hall tickets (ADR-0074)
        "0135_f9_followups",  # F10 follow-ups (sibling suggestion notices)
        "0136_fee_followups",  # FM-09 fee follow-up log (ADR-0073)
        "0137_drills",  # F11-E incident and restore drills, CERT-In contact (platform only)
        "0138_invoice_reminders",  # FR-PLT-019/021 billing e-mails from the control plane (D94)
        "0139_file_sizes",  # FR-PLT-074..079 generated-file bytes in the usage row (D95)
        "0140_f14_demo",  # FR-DEMO-033 catalog repair: 0106's three permissions
        "0141_f14_ports",  # FR-DEMO-036 owner invite takes the identity issuer (ADR-0023)
        "0142_f16_edge",  # FR-TALLY-055 edge agent automatic-update switch (ADR-0079)
        "0143_p1_findings",  # wave P1: FR-MSG-125 grant, NFR-PERF-035 evidence indexes
        "0144_b1_sends",  # NFR-PERF-038 audit events of a bulk action in one statement (D110)
        "0145_b1_jobs",  # wave B1: FR-OPS-030 events nobody finished are sent again
    }
    with pytest.raises(DBAPIError, match="irreversible: redacted register pages exist"):
        command.downgrade(cfg, "0017_exports")
    # The refused walk changes nothing: the database stays at the revision it was at.
    assert _scalar(admin, "SELECT version_num FROM ops.alembic_version") == before
    assert _scalar(admin, "SELECT image_redacted FROM sis.extraction_pages") is True

    # Without redacted pages (a withheld one here) the walk is clean.
    with admin.begin() as c:
        c.execute(
            text("UPDATE sis.extraction_pages SET image_redacted = false, image_withheld = true")
        )
    command.downgrade(cfg, "0017_exports")
    assert _page_flags(admin) == (True, True, 0)
    assert (
        _scalar(
            admin,
            "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'sis' "
            "AND table_name = 'extraction_pages' AND column_name = 'image_redacted'",
        )
        == 0
    )
    command.upgrade(cfg, "head")
    assert _scalar(admin, "SELECT image_redacted FROM sis.extraction_pages") is False
    assert _page_flags(admin) == (True, True, 0)


@pytest.mark.parametrize(
    ("detected", "withheld", "redacted", "ok"),
    [
        (False, False, False, True),
        (True, True, False, True),
        (True, False, True, True),
        (True, False, False, False),  # a page that showed a number is withheld or redacted
        (True, True, True, False),  # ... not both
        (False, True, False, False),
        (False, False, True, False),
    ],
)
def test_PRV_016_page_image_state_follows_detection(  # noqa: PLR0917 - parametrized
    world: Any,
    admin_engine: Engine,
    detected: bool,
    withheld: bool,
    redacted: bool,
    ok: bool,
) -> None:
    from sqlalchemy.exc import IntegrityError

    item = X.pending_item(admin_engine, world.a)
    page_id = X.row_of(admin_engine, "sis.extraction_items", item)["page_id"]
    stmt = text(
        "UPDATE sis.extraction_pages SET aadhaar_detected = :d, image_withheld = :w, "
        "image_redacted = :r WHERE id = :p"
    )
    params = {"d": detected, "w": withheld, "r": redacted, "p": page_id}
    if ok:
        with admin_engine.begin() as c:
            c.execute(stmt, params)
    else:
        with pytest.raises(IntegrityError), admin_engine.begin() as c:
            c.execute(stmt, params)
