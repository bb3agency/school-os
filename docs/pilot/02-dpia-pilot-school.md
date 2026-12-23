# DPIA for a pilot school (pre-filled draft)

> **DRAFT for the owner and legal review; not legal advice.** Written by SchoolOS engineering
> (wave F16, lead decision D105, owner decision D30: no lawyer yet) from the product as built on
> `main` 96cbe101 (2026-11-23). It fills in the blank school template
> [docs/legal/dpia-template.md](../legal/dpia-template.md) v0.2 for a typical pilot school, so the
> school and the owner start from facts instead of a blank page. Every statement about the law
> rests on [docs/08](../08-privacy-and-compliance.md); every statement about the product names the
> code, setting or test it comes from. Points marked **DECIDE** need the owner, the school or a
> lawyer.

| Field | Value |
|---|---|
| Version | 0.1 (2026-11-23) |
| Fills in | [docs/legal/dpia-template.md](../legal/dpia-template.md) §1-§6 |
| Based on | docs/08 §1, §3, §4, §5, §7, §10, §11, §15.3, §16.3; [docs/05 §8 classification](../05-data-model.md); `apps/api/app/privacy/record_classes.yaml` (ADR-0048); [docs/07](../07-security-architecture.md); [controls-evidence.md](../security/controls-evidence.md) |
| Who completes it | The pilot school (data fiduciary) with SchoolOS (data processor). The school signs §6 |
| Recorded in the app | Privacy → DPDP readiness, item `dpia_done` (a date and an optional evidence document; `apps/api/app/privacy/readiness.yaml`) |
| Refresh | When the school turns on a feature marked "off" in §1.3, when SchoolOS adds a sub-processor ([03-sub-processors.md](03-sub-processors.md)), and before mid-May 2027 when DPDP's day-to-day duties start (docs/08 §2) |

**School:** `{{school_legal_name}}` · **Assessed by:** `{{assessor_name}}` with SchoolOS ·
**Date:** `{{assessment_date}}` · **Next review:** `{{next_review_date}}`

## 0. Is a DPIA required?

docs/08 records a DPIA as good practice and as a pilot-gate item (docs/14 §3), not as a quoted
legal duty: under the DPDP Act 2023 a periodic DPIA is a duty of a *Significant* Data Fiduciary,
and a private school is not one unless the Central Government notifies it. The pilot does one
anyway because the data is about children. **DECIDE (lawyer):** confirm that the school is not a
Significant Data Fiduciary and that this DPIA is voluntary.

## 1. The processing

### 1.1 Whose data and what kind

The school's data in SchoolOS falls into the record classes of
`apps/api/app/privacy/record_classes.yaml`. Each class carries a classification from docs/05
§8: **C1** internal (not about one person), **C2** confidential personal data, **C3** restricted
(harm if exposed: health, caste or category, Aadhaar last four digits and as-printed fields,
guardian phone and address, disciplinary notes, early-warning flags, identity evidence scans).
C3 values are encrypted with the school's own key (SEC-012). The classes a pilot school will
touch:

| Data principals | Record classes (classification) | Kept for (as configured) |
|---|---|---|
| Students | `student_identity` (C3), `attendance_and_marks` (C2), `report_cards` (C2), `certificates` (C2), `change_requests` (C3), `data_quality` (C2), `documents` (C2), `register_photos` (C3), `imports` (C2) | Admission-register data long term (school policy); imports 90 days after commit, the school may set 7-90; register photos for the life of the value they prove |
| Parents and guardians | `guardians` (C2), `consents` and `apaar_consents` (C2), `message_optins` (C2), `messages` (C2) | With the student record; messages 13 months, their encrypted variables 180 days |
| Staff | `staff_accounts` (C2), `staff_register` (C2), `staff_safety_records` (C3), `ask_history` (C3), `ask_memory` (C3), `policy_acknowledgements` (C1) | Accounts while employed, then kept for the audit trail; Ask history 180 days |
| Everyone | `audit` (C1: identifiers, codes and counts only), `breach_records` (C2), `exports` (C2) | Audit as ADR-0029; breaches 3 years after closing (D58); exports 7 days, the school may set 1-7 |

The full list (78 classes, each with its retention, erasure rule and basis) is the record-class
register; the school sees it under Settings → Privacy (`GET /api/v1/privacy/record-classes`). It
is also DPA Annex D.

### 1.2 Where the data comes from

- **The school's own lists** imported by its office (XLSX or CSV, up to 10 MB and 5,000 rows;
  `apps/api/app/imports/config.yaml`) and **photographs of its registers**, under the
  data-handling permission ([01-data-handling-permission.md](01-data-handling-permission.md)).
- Staff typing into SchoolOS (attendance, marks, notes, certificates, fees).
- Parents only through what the office records for them: SchoolOS has no parent accounts and no
  parent writes (ADR-0046). Parents read short-lived link pages (ADR-0046) and can reply STOP on
  WhatsApp.

### 1.3 Features in use at the pilot (tick with the school)

| Feature | Switch | Default | In pilot? |
|---|---|---|---|
| Student records, imports, data-quality checks, certificates, attendance, marks | always on | on | yes |
| Register-photo reading | `SOS_EXTRACTION_PROVIDER` | `not-configured` in staging/prod: every batch fails with an operator message; no photograph leaves AWS | **DECIDE**: off until a provider is chosen (see 03 §2) |
| "Ask the school" (AI) | `SOS_KB_ENABLED` plus the school flag `kb.ask.enabled` | off; staging/prod refuse to start it without `SOS_LLM_ZDR_CONFIRMED=true` | **DECIDE** |
| Student insights (early warning, M5) | role permissions `insights.read` + `student.read_sensitive` | class teacher and principal only | **DECIDE** |
| WhatsApp messages to parents | school connects its own WhatsApp Business Account (ADR-0043) | not connected | **DECIDE** |
| Online fee payments | school connects its own Razorpay account (ADR-0042) | not connected | **DECIDE** |
| Wellbeing referral register | per-school switch (ADR-0062) | off | recommend **off** for the pilot |
| Admissions desk, HPC, staff register | `admissions_enabled`, `hpc_enabled`, `staff_register_enabled` | off | **DECIDE** |

Mark the features the school does not use; their rows in §3 drop out.

### 1.4 Where it is stored and who receives it

Stored in India: AWS ap-south-1 (Mumbai), backups ap-south-2 (Hyderabad), both tiers (docs/08
§1, §3 PRV-012). Third parties that may receive any of it are listed, with what each receives and
when it is switched on, in [03-sub-processors.md](03-sub-processors.md).

## 2. Necessity and proportionality

| Purpose | Basis the school relies on (school decides) | Why this much data and no more |
|---|---|---|
| Keeping the admission register and student records; board and portal submissions (UDISE+, board registration) | Legal obligation; legitimate use for educational activities | The fields are those the register and portals ask for. Full Aadhaar numbers are never stored, only the last four digits and the as-printed name, date of birth and gender (invariant 4, docs/08 §5) |
| Finding mismatches between sources before a portal submission | Legitimate use (accuracy of official records) | Compares the same fields from each source. SchoolOS never corrects a record itself: a mismatch becomes a finding and a change needs maker-checker with evidence (invariant 6, SEC-014) |
| Attendance, marks, report cards, certificates | Legal obligation; educational activities | School records |
| Early-warning insights (if used) | Educational-institution exemption of the DPDP Rules, Fourth Schedule Part A item 3, only for educational activities and child safety (docs/08 §4) | Fixed published rules, no AI, no score or label, a person acts on every flag (PRV-005) |
| Fee accounts and receipts | Legal obligation (accounts); contract with the family | Amounts and receipts; payment links carry no names (PRV-022) |
| Messages to parents (if used) | Consent recorded as an opt-in, with STOP | Phone number and template variables only (ADR-0043) |
| Ask the school (if used) | Legitimate use (staff tools) | The model receives only fields and passages the asking user may see and the question needs (invariant 8; `apps/api/app/knowledge/config/data_handling.yaml`) |

**DECIDE (school, lawyer):** the basis per purpose. The education exemption covers educational
activities and child safety only; it does not cover marketing, fundraising or anything else.

## 3. Risks and the controls that exist

Likelihood and severity are for the school to score (low / medium / high). The "Evidence" column
names tests that fail if the control breaks; more in [controls-evidence.md](../security/controls-evidence.md).

| # | Risk | Where it could happen | Controls in SchoolOS (as built) | Evidence (tests) | School's score |
|---|---|---|---|---|---|
| R1 | One school sees another school's records | Shared tier | Row-level security forced on every tenant table; no role bypasses it; tenant context per transaction (invariant 1, SEC-001, SEC-002); the control plane cannot read tenant tables (SEC-026) | `tests/security/test_rls_catalog.py::test_SEC_001_every_tenant_table_has_forced_rls_and_policy`, `tests/security/test_tenant_isolation.py::test_FR_TEN_002_every_tenant_table_is_empty_without_context`, `tests/platform/test_schema_platform.py::test_SEC_026_platform_role_cannot_read_tenant_tables_live` | |
| R2 | A staff member sees a child they should not (wrong section, wrong role) | Shared office PCs, teacher logins | Permission on every route, scoped repositories, 404 outside scope (invariants 2-3, SEC-003, SEC-015); 15-minute idle and 12-hour absolute sessions (SEC-006); MFA for privileged roles and fresh sign-in for exports and approvals (SEC-005, ADR-0018, ADR-0021) | `tests/security/test_route_enumeration.py::test_SEC_003_every_route_has_exactly_one_known_guard`, `tests/security/test_bola.py::test_SEC_015_section_outside_scope_is_404`, `tests/security/test_authz_matrix.py::test_SEC_005_step_up_routes_need_recent_mfa` | |
| R3 | Bulk copy of children's data leaves the school | Exports, prints, downloads | Fresh MFA sign-in for every export; restricted columns only on explicit request and audited (ADR-0021); exports deleted after 7 days or sooner; formula-safe spreadsheets (SEC-017); insights cannot be exported at all | `tests/insights/test_api.py::test_FR_EW_016_no_route_exports_or_downloads_insights`, `tests/admin/test_archive.py::test_SEC_017_csv_neutralises_formulas_and_masks_aadhaar_like_numbers` | |
| R4 | Full Aadhaar numbers are collected or leak | Imports, photos, typed notes, logs, AI prompts | A cell of a sheet with a full number is skipped and not saved in any record; 12-digit numbers passing the Verhoeff check are masked in OCR text, logs, prompts and exports (invariant 4, SEC-013, PRV-015) | `tests/imports/test_validation.py::test_SEC_013_FR_DDA_562_a_cell_with_a_full_aadhaar_is_skipped_and_never_kept`, `tests/extraction/test_api.py::test_SEC_013_confirm_refuses_a_full_aadhaar_roll_number`, `tests/core/test_redaction.py::test_PRV_015_verhoeff_known_vectors` | |
| R5 | Wrong child, wrong certificate, wrong official record | Imports, duplicates, transfers | Nothing read from a file or photo becomes a record until a person confirms; imports can be reverted for 24 hours; identity changes need a second person and evidence, enforced in the database (invariant 6, SEC-014) | `tests/changes/test_schema.py::test_SEC_014_database_refuses_self_approval_by_direct_update`, `tests/security/test_controls_gaps.py::test_SEC_014_every_maker_checker_check_is_in_the_database` | |
| R6 | Over-monitoring of children | Early-warning insights | Only the class teacher of the current section and the principal see them; others get 404; fixed rules, no AI, no scores; notes 365 days; every read audited (docs/08 §4, PRV-004, PRV-005); progress-card self and peer sections never read by insights (ADR-0066) | `tests/security/test_bola.py::test_SEC_015_insights_of_students_outside_scope_are_404`, `tests/hpc/test_hpc.py::test_FR_HPC_035_insights_brief_and_ask_never_read_hpc` | |
| R7 | AI gives a wrong or unsupported answer, or shows data the user may not see | Ask the school | Retrieval filtered by school and permission in SQL before ranking; restricted (C3) documents never retrieved; citations checked server-side, unsupported statements dropped (invariant 8, SEC-018); tools read-only, three tool rounds at most, kill switch (invariant 9, SEC-020); prompt-injection hard gate (SEC-019) | `tests/knowledge/test_retrieval_acl.py::test_SEC_018_c3_documents_are_never_retrieved`, `tests/knowledge/test_answer_streaming.py::test_FR_KB_005_invalid_citation_after_streaming_replaces_the_preview`, `tests/knowledge/test_gateway.py::test_SEC_020_kill_switch_stops_every_call` | |
| R8 | The AI provider keeps or reuses the school's data | Ask, notices, circulars | Vertex AI in India only (asia-south1/asia-south2 enforced in staging/prod); project caching must be off or nothing is sent (`SOS_LLM_VERIFY_CACHE_CONFIG`); Ask cannot start without `SOS_LLM_ZDR_CONFIRMED`; Anthropic refused unless its ZDR and DPA are confirmed (ADR-0033, docs/10 §11.1) | `tests/knowledge/test_embeddings_vertex.py::test_FR_KB_098_vertex_location_must_be_in_india`, `tests/knowledge/test_data_handling.py::test_FR_KB_119_zero_data_retention_is_not_confirmed_until_the_setting_says_so`, `tests/knowledge/test_anthropic_lock.py::test_SEC_020_anthropic_role_is_refused_without_confirmation` | |
| R9 | Sensitive status revealed (caste, category, health, a referral) | Lists, prints, messages | C3 values encrypted with the school's key and shown only with `student.read_sensitive` (SEC-012); never in logs, notifications or audit (invariant 5, SEC-008); wellbeing register off by default and never reaches AI, prints or messages (ADR-0062) | `tests/changes/test_memo_and_sensitive.py::test_SEC_012_c3_values_are_encrypted_and_bound_to_the_row`, `tests/api/test_log_redaction.py::test_SEC_008_api_calls_do_not_log_names_or_emails`, `tests/security/test_no_pii_in_urls.py` | |
| R10 | A forwarded parent link shows a child's data to someone else | WhatsApp, parent pages | Links are unguessable, short-lived (7 to 90 days by kind, `apps/api/app/public/config.yaml`), revocable, and carry no name in the URL; STOP revokes a guardian's links (ADR-0046, ADR-0047) | `tests/public/test_handles.py::test_FR_PUB_011_unknown_expired_revoked_and_malformed_resolve_to_nothing`, `tests/messaging/test_api.py::test_FR_MSG_010_stop_opts_out_everything_revokes_links_and_confirms` | |
| R11 | Records are lost (deletion, outage, ransomware) | Database, files | Backups in India with a cross-region copy; restore drill with RPO 15 min and RTO 4 h (shared) or 8 h (dedicated) (`apps/api/app/platform/drills.yaml`); audit chain verified daily (SEC-007, SEC-024) | `tests/devtools/test_restore_drill.py::test_SEC_024_small_restore_drill_passes`, `tests/audit/test_tamper.py::test_SEC_007_intact_chain_verifies` | Staging and prod drills not run yet ([06 tracker](06-pilot-gate-tracker.md), row 2) |
| R12 | SchoolOS staff look at the school's data | Support | No standing access; support access only after the school approves, read-only, time-limited, shown in the school's audit log; emergency access needs two operators and is reported within 24 hours (docs/07 §6.4, SEC-021, SEC-029, ADR-0023) | `tests/breakglass/test_breakglass.py::test_SEC_021_support_access_is_read_only_and_scope_limited`, `tests/breakglass/test_breakglass.py::test_SEC_029_emergency_access_needs_two_operators_and_notifies_the_school` | |
| R13 | A breach is noticed late or reported late | Anywhere | Incident record with the CERT-In 6-hour clock and school-notice clock, alerts when due soon and overdue, close refused while a notice is owed; the school's breach register shows its own clocks and reminds at 24 h and 60 h (ADR-0050, D49) | `tests/platform/test_incident_drill.py::test_SEC_024_incident_drill_cert_in_6h_school_clocks_and_locked_close`, `tests/privacy/test_breach_clocks.py::test_FR_DPDP_035_no_reminder_once_the_board_report_is_recorded` | Tabletop with people not held yet ([04 rehearsal](04-incident-rehearsal.md)) |
| R14 | A parent's request (access, correction, erasure) is mishandled | Privacy desk | Request register with a 7-day target; access reports released only by a second staff member with fresh sign-in; official records refused for erasure with the reason given (ADR-0048) | `tests/privacy/test_api.py::test_FR_DPDP_010_release_needs_a_second_person_with_step_up`, `tests/privacy/test_api.py::test_FR_DPDP_014_official_records_cannot_be_erased` | |
| R15 | Data left on a shared office PC | Browser | Unsaved entry drafts (marks, progress cards) stay in the browser at most 12 hours (`ENTRY_DRAFT_KEEP_HOURS`), only for the same school and member, and every draft is removed on sign-out (ADR-0078) | `apps/web/src/lib/entry-drafts.test.ts` | |
| R16 | Synthetic test data mixed with real data | Production | `make synthetic-check` must exit 0 in production before the first real import; the generator refuses to run outside local and CI | `tests/devtools/test_synthetic_check.py::test_invariant11_staging_prod_must_purge` | Run in prod not done yet |

## 4. Controls the school must run

| Control | Suggested by SchoolOS | School's answer |
|---|---|---|
| Who holds which role (owner, principal, office, accountant, exam coordinator, class teacher) | Fewest people with `student.read_sensitive` and export rights; review each term | |
| Staff training and confidentiality | The role guides in [docs/guides/](../guides/README.md) | |
| Notices to parents and staff before data is entered | Templates in [docs/legal/](../legal/README.md); record the issue in Privacy → Notices (the app stores the template version) | |
| Answering requests and grievances within 7 days | Privacy → Requests | |
| Office PC rules | Own sign-in per person, lock the screen, no shared passwords, no downloads to shared folders | |
| Signed consent forms | Keep the paper; record the decision and how the parent was checked (DPDP Rule 10; PRV-039) | |
| Approving SchoolOS support access | Approve only for a named ticket; revoke when done | |
| Breach duties | Board without delay, families without delay, detailed report in 72 hours ([breach runbook](../legal/breach-runbook.md) §3) | |

## 5. Points to decide before sign-off

1. **DECIDE (lawyer):** whether this DPIA is voluntary (§0).
2. **DECIDE (school):** the lawful basis per purpose (§2) and the features in use (§1.3).
3. **DECIDE (owner):** whether register-photo reading stays off for the pilot until a provider is
   chosen and added to the sub-processor list; until then the photographs are only stored as
   evidence and typed in by staff.
4. **DECIDE (owner):** whether Ask is on at the pilot. If yes, the Vertex AI ZDR set-up and the
   live evaluation (docs/14 §3 rows 5 and 6) come first, and an embeddings provider must be
   chosen (none is selected: `selected: null` in `apps/api/app/knowledge/config/embeddings.yaml`).
5. **DECIDE (school, lawyer):** the open points of docs/08 §16.4 and of the wellbeing register,
   if the school wants it on.
6. **DECIDE (owner):** whether Google's abuse-monitoring prompt logging, until Google grants the
   exception, is an accepted residual risk (docs/08 §1).

## 6. Residual risk and sign-off

| Residual risk | Accepted by | Date |
|---|---|---|
| Restore and incident drills rehearsed only locally and in tests until the staging drills run | | |
| AWS controls (WAF, GuardDuty, CloudTrail lock) written in Terraform but not yet applied (SEC-022, SEC-023) | | |
| Provider-side abuse-monitoring retention until the exception is granted (R8) | | |
| | | |

Signed for the school: `{{school_signatory}}` · Reviewed for SchoolOS: `{{schoolos_signatory}}`
