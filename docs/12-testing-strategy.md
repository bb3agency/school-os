# 12 · Testing Strategy & Quality Gates

| Field | Value |
|---|---|
| Version | 0.8 · 2026-09-30 |
| Related | 03-TRD §9, 06-RAG §13, 07-Security §15, 13-Engineering standards, 14-Roadmap (M1 status), 16-Platform admin panel §18 |
| Changes | 1.0 (2026-11-20, F13-1 as built): §3 control-plane and admissions rows in `make seed-synthetic` (FR-SEED-001..012). 0.9 (2026-11-01, R3-2G as built): §3 fee ledger and messaging rows in `make seed-synthetic` (`--no-fees-messaging`) and in the restore drill. 0.8: Ask conversations, context and memory suites and the conversation eval gates (§4.0.6, §6; ADR-0034). 0.7: M5 suites for attendance, marks and early warning (§4.0.5). 0.6: M4 suites for circulars, tasks and parent notices (§4.0.4) and the circular reading eval gates (§6). 0.5: coverage gate enforced (`fail_under`, §9 with measurements and a plan to raise it); shuffled-order run (`make test-order`, nightly) and the order and randomness rules (§4.0.3); signed-in M1 e2e journeys (§2, §4.0.1). 0.4: M1 suites as built (§4.0.1): per-resource BOLA and scope, maker-checker, no personal data in URLs, deploy contract and dev OIDC stub pinning, worker wiring, notification catalog guard, system-role fingerprint, control-plane boundaries, web vitest (EN/TE parity, CSP), Playwright smoke and axe; how to run each (§4.0.2); what gates CI today versus the target (§9); §2 E2E and accessibility rows match the code. 0.3: implemented suites with file paths (§4.0); §4.1/§4.5/§4.8/§4.12 match the code (catalog files, allowlist keys, grants checked); tools not yet in use marked in §2. 0.2: Valkey and SeaweedFS in integration tests; RLS catalog test with `definer_access` allowlist and platform exemption (§4.5); new suites §4.8–4.13 (platform privilege separation, definer allowlist, composite FKs, audit sequence concurrency, admin panel authz matrix, heartbeat); `mfa_required` in the authz matrix. 0.1: baseline |

---

## 1. Principles

- **Tests encode the invariants.** Tenant isolation, authorization, no-Aadhaar and audit rules are enforced by automated tests, not by memory.
- **Synthetic data only** outside production. No real student data in fixtures, screenshots, logs or AI sessions.
- **Requirement IDs in test names** (e.g., `test_FR_CR_002_self_approval_forbidden`) for traceability.
- **Fast feedback:** unit and integration suites run on every PR in < 10 minutes; heavier suites nightly.

## 2. Test pyramid and tooling

| Layer | Scope | Tools | When |
|---|---|---|---|
| Unit | Pure functions: name normalization, match classes, Verhoeff redaction, canonical resolution, chunking, RRF fusion, crypto helpers | pytest, Hypothesis (property-based), vitest | Every PR |
| Integration | Services + real Postgres (pgvector) + Valkey + SeaweedFS (S3), same images as local (ADR-0014) | pytest + testcontainers, factory_boy | Every PR |
| API | Routes with auth, validation, errors, authz | pytest + httpx TestClient | Every PR |
| Security suites | Route enumeration, authz matrix, BOLA, cross-tenant, RLS catalog, log redaction | pytest (generated cases) | Every PR |
| Contract | OpenAPI freshness (committed `apps/api/openapi.json` equals the app's document) | pytest (`tests/core/test_openapi_fresh.py`) | Every PR |
| Robustness (fuzz) | Every operation of the live OpenAPI document (`app.openapi()`) under hostile input: wrong types, missing and extra fields, over-long strings, NUL and lone surrogates, invalid UUIDs, huge integers, bad query parameters, broken JSON, bad `Idempotency-Key`; never 5xx, problem+json errors without stack traces, no Aadhaar-shaped echo (NFR-SEC-009..014). Replaces the planned Schemathesis run (a new dependency, refused in F12) | pytest + Hypothesis (`apps/api/tests/security/test_api_fuzz.py`; marker `fuzz`; derandomized, `SOS_FUZZ_EXAMPLES` per operation, default 6) | Every PR (in `make test-security`, not in `make test-api`); nightly `make test-fuzz` with `SOS_FUZZ_EXAMPLES=60` (§9.1) |
| Migrations | Upgrade/downgrade on seeded DB; RLS present on new tables | pytest + Alembic | Every PR touching migrations |
| Frontend | Components, forms, i18n keys | vitest + React Testing Library | Every PR |
| E2E | Critical journeys in a browser (as built: signed-out smoke `apps/web/e2e/smoke.spec.ts`; signed-in M1 journeys `apps/web/e2e/journeys.spec.ts` against the stand-in IdP and canned API, `E2E_STAND_IN=1`) | Playwright | Every PR (`make e2e`, two shards); nightly wide responsive sweep (`make e2e-audit`) |
| Accessibility | Automated WCAG 2.2 AA checks and keyboard-only paths at 1366×768 (`apps/web/e2e/a11y.spec.ts`; signed-in school and platform pages need `E2E_STAND_IN=1`). **Sweep of every page** (`apps/web/e2e/a11y-all.spec.ts`, NFR-A11Y-002..010). The page list is read from `src/app/**/page.tsx` (`e2e/support/a11y-routes.ts`: fixture URLs per dynamic page, a skip list with reasons, and a guard test). Each page gets axe (WCAG 2.0/2.1/2.2 A+AA, no rule disabled), one visible h1, a visible ring on the first Tab stop, and content reachable by keyboard (skip link into `<main>`, or Tab). School pages are checked per main role, the operator console as the owner, and marketing, account, parent and verification pages also at 375×812 | axe-core via `@axe-core/playwright` | Every PR (in `make e2e`) + release |
| Deploy contract | Deploy files vs the settings contract (§4.0.1) | pytest reading repository files (no Docker, Terraform or network) | Every PR |
| Visual/print | PDF and print views (Telugu rendering) | Playwright screenshots + PDF snapshot diff | Nightly + release |
| Performance | NFR-PERF targets | k6 or Locust (staging) | Weekly + before release |
| RAG evaluation | Retrieval, faithfulness, citations, leakage, injection | `evals/` harness | PR subset when knowledge changes; full nightly |
| Security scanning | SAST, deps, secrets, IaC, images, DAST | Semgrep, pip-audit, npm audit/OSV, gitleaks, Trivy, OWASP ZAP baseline | Every PR / nightly (ZAP) |
| Resilience | Provider outages, Valkey loss, slow DB, missed heartbeats, control plane down | Fault injection in staging (toggle-based) | Monthly |

## 3. Synthetic data

- `make seed-synthetic` generates one or more tenants with: classes Nursery–XII, 2,000 students, realistic Telugu and English names (surname-first, initials, variants), guardians, per-source values with **deliberate mismatches** at known rates (spacing, initials, variant spellings, DOB off-by-one, missing fields), sample register page images (rendered), circulars in EN/TE, minutes, fee policy.
- Profiles (`make seed-synthetic PROFILE=…`, default `full`): `none` (schools and staff only; the default of the bare `python -m app.devtools.seed_synthetic`, which `scripts/dev.py` runs), `small` (400 students per school; CI and tests) and `full` (2,000); `SEED_ARGS="--students N --tenants N --no-documents --out-dir DIR"` adjusts it. Students are created by each school's first office admin through the students service (values, enrolment, guardians), in atomic chunks of 50, so RLS, validation, C3 encryption, audit and the DQ outbox events apply as for a clerk; re-runs add only missing admission numbers and document titles.
- **Fee ledger and messaging rows** (R3-2G; `app/devtools/finance_seeder.py`; SEC-024, NFR-AVL-005): whenever students are seeded, each school also gets `fin` rows, written through `fees.service` by its first accountant (decisions by its principal): fee heads `TUI` and `EXM`, one active plan for Class X of the current year with two instalments applied to every Class X student (accounts and charges), four cash receipts, the last one cancelled and part of the third refunded (maker-checker, refund series `RFD`). With `SOS_MESSAGING_ENABLED` (messaging available on the shared tier) it adds `msg` rows through `messaging.service` (principal): the settings row with every switch off and **no WhatsApp connection** (nothing reaches Meta), staff-recorded opt-outs for fee messages of the first accounts' primary guardians, and one `fee_receipt` message per issued receipt recorded `skipped` (`messaging_not_connected`). The school setting `fees_enabled` and the platform flag override `fees.enabled` are switched on for the seeded school. Idempotent (each step looks for what it would create). `SEED_ARGS="--no-fees-messaging"` skips it. The local restore drill (`make restore-drill`, `--tenants` ≥ 2) seeds these rows and checks `fin` and `msg` with the other tenant schemas.
- **Control plane and admissions** (FR-SEED-001..012; `app/devtools/platform_seeder.py`, `admissions_seeder.py`, `app/platform/synthetic.py`): every `make seed-synthetic` run also adds one active operator per platform role (`operator.<role>@example.invalid`), a published and a draft plan, each school's fleet row, billing account and subscription (first school active with one paid and one overdue invoice, second on trial), two support tickets with a thread and two announcements through the control-plane functions, and the first school's admissions desk with ten enquiries across the stages through `admissions.service`. `--no-control-plane` and `--no-admissions` skip them; a second run adds nothing. Tests: `apps/api/tests/devtools/test_seed_control_plane.py`.
- **School life and a CBSE school** (FR-SEED-024..029, wave F15; `app/devtools/activity_seeder.py`): the CLI seeds three schools by default, the third CBSE-affiliated (BSEAP, CISCE, CBSE), so the CBSE disclosure draft and CBSE pre-check exports can be walked. Every school gets the exam schedule, progress cards, certificates and (CBSE) disclosure draft of `academics_seeder`, then a weekly calendar pattern, the last two weeks of attendance (IST, today left open), two exams with marks for Classes VI-X (the second unfinished), the board's report card scheme with Term 1 cards for a locked exam (one batch approved, one waiting), two parent-teacher meetings with slots and four TC requests (received, overdue, in preparation, cancelled). `--no-school-records` skips them. Tests: `apps/api/tests/devtools/test_seed_activity.py`.
- **Who signs in** (FR-DEMO-046..048; `app/devtools/sign_ins.py`, `app/identity/synthetic.py`): the seeders make a real account for everybody, with one documented password (`SOS_DEMO_PASSWORD`, default `green-mango-tree`) and names such as `owner.demo`, `teacher6a.demo` and `principal.synth-a`; operators use `operator.owner@example.invalid`. Hashing is the real one, a few at a time: 200 accounts take about two seconds. Tests: `apps/api/tests/devtools/test_sign_ins.py`.
- **Demo school** (FA-12; FR-DEMO-001..015; `app/devtools/demo.py`, `demo_seeder.py`, `seed_demo.py`): `make seed-demo` seeds one generator school, "Sunrise Synthetic Demo School" (code `demo-g<n>-a`, boards BSEAP and CBSE, 400 students), then applies a scenario through the module services: earlier-year dues, add-on fees, compliance certificates, the school calendar, one data-quality run with UDISE+ follow-ups, a CBSE disclosure draft and the weekly brief. `make demo-reset` purges the live generation through the offboarding purge and seeds the next one. Same `local`/`ci` guard as `seed-synthetic`; no demo environment exists (ADR and owner decision first). Demo script: [docs/guides/demo-school.md](guides/demo-school.md).
- Mismatches are injected into one student each at an exact, documented rate per kind (`INJECTIONS` in `app/devtools/students.py`, school-level seeded stream), covering every rule DQ-001..012: Aadhaar name spacing/initials/spelling/order/Telugu script/typo/another person, Aadhaar DOB day–month swap and off by a day or year, gender, parent-form initials and typo, missing mother's name, names with a digit, too long or in Telugu script, age outside the class band, a second record of the same child, no Aadhaar details, board and UDISE+ variants, and a second active enrolment. Every other value agrees across sources and dates of birth are unique within a school, so each finding can be attributed.
- Each school gets a manifest (`.data/synthetic/manifest-<code>.json`: admission numbers, kinds, rule IDs and whether the finding must be blocker/high; no names) and the same data is rebuilt in memory by `app.devtools.dq_eval`. Tests hold the school-scale run, in memory and against the database, to the `tests/dq/test_precision.py` gate (precision ≥ 0.95 for blocker/high per rule), with no finding outside the manifest (`tests/devtools/test_students.py`, `test_seed_students.py`). The DQ-005 "provisional identity value" baseline (low) is excluded because synthetic register values are unverified.
- Register pages are PNGs in the fake extraction provider's format (scripted rows and text boxes; `app/devtools/register_pages.py`) listing seeded students; the corpus is six DOCX files (circulars EN/TE/bilingual, SMC minutes, fee policy EN/TE; `app/devtools/corpus.py`). Both are stored through the documents service (local SeaweedFS) and scanned by the worker like any upload.
- Aadhaar-like test numbers are generated as **invalid** Verhoeff sequences except in dedicated redaction tests, which use valid-checksum synthetic numbers that never leave the test process. Seeded students keep only `aadhaar_last4`; one register page per school shows an invalid look-alike, which lives only in the image object.
- Datasets are versioned; tests reference them by version to keep results stable.

## 4. Security test suites (must pass on every PR)

### 4.0 Implemented suites (M0, 2026-09-26)

Test names carry requirement IDs. Paths are relative to `apps/api/tests/`. `make test-security` runs `security/`; `make test-api` runs everything (CI jobs `test (test-api)` and `authz-suite`).

| Suite | File(s) | What it proves |
|---|---|---|
| RLS catalog + self-test | `security/test_rls_catalog.py` | Every table in `core`/`sis`/`kb`/`audit`/`ops` with `tenant_id` has ENABLE + FORCE RLS and `tenant_isolation` (or its allowlisted variant); global tables must be listed; `definer_access` only on allowlisted tables; the checker itself flags a deliberately bad table (`test_SEC_001_catalog_check_detects_a_bad_table`); no role is superuser/BYPASSRLS/CREATEROLE/CREATEDB; runtime roles cannot become `sos_owner`/`sos_definer`/`sos_migrator` |
| Definer allowlist | `security/test_rls_catalog.py`, `security/test_definer_functions.py`, `platform/test_schema_platform.py`, `api/test_accept_invitations.py` | Every `SECURITY DEFINER` function is on `rls_allowlist.yaml`, owned by `sos_definer`, pins `search_path`; `0003` functions have exact EXECUTE grantees and `search_path=pg_catalog, pg_temp`; `sos_definer` is NOLOGIN/NOBYPASSRLS and lost `CREATE` on `core`; behaviour of each function (active-only login, invite guards, legal status transitions, no activation without a key, counts only, own-tenant subscription, owner-invite guards, invitation acceptance rules) |
| Privilege separation | `security/test_rls_catalog.py`, `platform/test_schema_platform.py`, `tenancy/test_schema.py`, `audit/test_append_only.py` | `sos_platform` has no SELECT/INSERT/UPDATE/DELETE on any tenant table (catalog and live `permission denied`); `sos_app` reads only `platform.feature_flags`, `sos_readonly` nothing in `platform`; narrowed `sos_app` grants on `core.tenants`/`core.users`/`core.tenant_keys`; audit privilege catalog |
| Composite FKs | `security/test_composite_fks.py` | Every tenant→tenant FK includes `tenant_id`; referenced tables have `UNIQUE (tenant_id, id)`; referencing another tenant's row by known ID fails |
| Tenant isolation (generic) | `security/test_tenant_isolation.py`, `tenancy/test_schema.py`, `core/test_tenant_session.py`, `audit/test_record.py` | Every tenant table the app can read returns zero rows without context (new tables covered automatically); cross-tenant reads/writes by ID fail; `WITH CHECK` refuses foreign `tenant_id`; concurrent sessions do not leak context |
| Route enumeration | `security/test_route_enumeration.py`, `platform/test_authz_matrix.py`, `core/test_health.py` | Exactly one guard per route: `require()` with a catalog permission, `require_platform()` only under `/api/v1/platform/`, `require_fleet_signature()` only on `POST /api/v1/fleet/heartbeat`; the tenantless allowlist is exactly `/me/schools`, `/me/accept-invitations`, `/me/active-tenant`, `/me/login-event`; step-up flags agree with the catalog (every mutating use of a step-up permission requires it); guard permissions exist in `core.permissions`; only `/healthz`, `/readyz` and docs are unguarded; dedicated mode mounts no `/platform` or `/fleet` routes |
| Generated authz matrix | `security/test_authz_matrix.py` | For every (system role, tenant route) pair: 2xx when `roles.yaml` grants the permission, 403 otherwise; the matrix must cover every protected route |
| MFA on every route | `security/test_authz_matrix.py` (`test_FR_IAM_002_privileged_roles_need_mfa_on_every_route`), `api/test_me.py`, `identity/test_principal.py` | owner/principal/office_admin without the MFA claim get `403 mfa_required` on every tenant route; operators without MFA are refused |
| Step-up `428` | `security/test_authz_matrix.py` (`test_SEC_005_step_up_routes_need_recent_mfa`), `identity/test_principal.py`, `core/test_errors.py`, `api/test_users.py` | Stale, missing, future or non-MFA `auth_time` → `428 step_up_required` |
| Platform authz matrix | `platform/test_authz_matrix.py` | Catalog equals the documented matrix (16 §6); every control-plane route × every platform role; staff tokens → 401; unknown/deactivated operators → 403; invited operator activated on first MFA sign-in; beat schedule per deployment mode |
| BOLA | `security/test_bola.py` | Every ID route is covered; other school's IDs → 404; out-of-scope class/section → 404; lists never show another school; bodies cannot reference another school's IDs |
| Audit tamper, append-only, concurrency | `audit/test_tamper.py`, `audit/test_append_only.py`, `audit/test_record.py`, `audit/test_platform_chain.py`, `audit/test_partitions.py`, `audit/test_archive.py`, `audit/test_verify_all_and_tasks.py`, `audit/test_verify_all_cli.py`, `audit/test_summary_and_hashing.py` | Modified/deleted/reordered/duplicated/forged events and head mismatches are detected; UPDATE/DELETE/TRUNCATE blocked even for the owner, on parent and partitions; concurrent writers get contiguous `seq` (tenant and platform chains); rollback leaves no event; partitions secured and runway; signed archive; canonical hashing vectors; summary validation |
| Redaction (incl. property tests) | `core/test_redaction.py` (Hypothesis), `devtools/test_fake_ids.py` | Every valid Verhoeff 12-digit number is masked in any surrounding text (ASCII, Telugu, Devanagari digits); masking is idempotent; invalid numbers without context untouched; phones/emails masked; synthetic Aadhaar-like IDs always fail Verhoeff |
| Log capture | `core/test_logging.py`, `core/test_telemetry.py`, `api/test_log_redaction.py` | Seeded PII never reaches log output; unknown fields dropped; exceptions log types only outside local; span attributes allowlisted; API calls log no names or emails |
| Heartbeat HMAC | `platform/test_heartbeat.py` | Valid heartbeat accepted; bad signatures 401 and nothing stored; replay 409, extra fields/oversize 422, id mismatch 401, rate limit 429; key rotation overlap; staleness → `unreachable`; degraded on stale backup; client payload accepted; schema has no free text; fuzzed unknown fields rejected (Hypothesis) |
| Invoice numbering concurrency | `platform/test_billing.py` (`test_FR_PLT_016_numbers_are_sequential_and_gap_free_under_concurrency`), `platform/test_schema_platform.py` | Concurrent issues produce consecutive, unique, gap-free numbers ≤ 16 characters; issued invoices and published plans frozen |
| OpenAPI freshness | `core/test_openapi_fresh.py` | Committed `apps/api/openapi.json` equals the generated document |
| Migrations | `migrations/test_migrations.py`, `migrations/test_migrations_populated.py`, `authz/test_seed_migration.py` | Upgrade → downgrade → upgrade on a fresh database; every revision walked down and back up on a **populated** synthetic database (one school with staff, roles, structure and audit events seeded through the real services; CLAUDE.md §6.12, §8); `core.permissions` equals the YAML catalog |

At the end of M0 the M1 items of §4.3, §4.6 and §4.7 were still open; §4.0.1 lists the suites that now cover them.

### 4.0.1 Suites added in M1 (2026-09-27)

Same conventions as §4.0. New tenant tables are picked up automatically by the RLS catalog, generic isolation, composite-FK, route-enumeration and authz-matrix suites above; the table lists what M1 added on top.

| Suite | File(s) | What it proves |
|---|---|---|
| Per-resource BOLA and scope (SEC-015, SEC-001, §4.3) | `security/test_bola.py` (generic ID-route sweep plus student, change-request, extraction and export sections), scope tests in `students/`, `imports/`, `changes/`, `documents/`, `exports/` (`test_SEC_015_*`) | Every ID route is covered (`test_SEC_015_every_id_route_is_covered`); another school's or a random ID → 404 and nothing changes; class/section outside scope → 404; lists, search bodies and request bodies never reach another school or another section; document ACLs fail closed |
| Full data export and retention (FR-ADM-001, FR-ADM-002, BR-08) | `admin/` (`test_export_service.py`, `test_api.py`, `test_retention.py`, `test_archive.py`, `test_config.py`, `test_public_additions.py`, `test_log_redaction.py`, `test_migration.py`), `security/test_authz_matrix.py` and `test_bola.py` rows, `authz/test_suspended_allowlist.py`, `api/test_suspended_school.py`, `documents/test_storage_s3.py` (`test_FR_ADM_001_*`: multipart upload with SSE-KMS and the lifecycle tag), `apps/worker/tests/test_admin_routing.py` | Only `tenant.export_all` (owner) requests and downloads, always with step-up; one export at a time; the archive holds every record table (CSV + JSON), the scanned documents byte for byte and the audit CSV, and never another school's rows, C3 values unless explicitly included, Aadhaar-as-printed fields, ciphertext or `tenant_id`; SEC-017 cells and Verhoeff masking; storage is streamed (never local disk) and an aborted build leaves nothing; 24-hour purge; audit and EN/TE notifications; retention bounds, If-Match, audit and the purge jobs reading the school's period; the export routes stay open to the owner while suspended |
| Export access (ADR-0021) | `security/test_authz_matrix.py` (`test_ADR_0021_*`), `exports/test_access_migration.py`, `exports/test_api.py` | Who may list, read and download whose exports; step-up on every export request and download-any; C3 columns only with explicit inclusion and permission |
| Maker-checker (SEC-014, §4.7) | `changes/test_schema.py`, `changes/test_service.py`, `changes/test_api.py`; `breakglass/test_breakglass.py` | Self-approval refused by the API **and** by the DB CHECK (even for the owner role); approval needs MFA ≤ 5 min; rejection needs a reason; decided requests frozen; expiry; failed decisions leave no audit event; break-glass self-approval and unconfirmed emergencies refused by the DB |
| No personal data in URLs (SEC-008) | `security/test_no_pii_in_urls.py` | No query parameter in `openapi.json` looks like personal data or free text (explicit `NOT_PERSONAL` allowlist with reasons); legacy personal parameters are deprecated; student search takes personal data only in the body; the dedicated-tier Caddy access log redacts personal query parameters |
| Aadhaar and log capture over M1 pipelines (SEC-013, SEC-008, §4.6) | `imports/` (`test_SEC_013_*`, `test_SEC_008_*`), `extraction/` (`test_FR_IMP_022_PRV_016_*`, `test_PRV_016_*`, `test_log_redaction.py`), `exports/test_tables.py` (Hypothesis: no Verhoeff-valid number survives any cell), `students/test_log_redaction.py`, `changes/test_log_redaction.py`, `exports/test_log_redaction.py`, `documents/` and `breakglass/` (`test_SEC_008_*`) | A full Aadhaar number is refused at input, masked in extracted text and export cells, blacked out of stored page images (re-read to check), and seeded names, DOBs, phones and file names never reach logs. Prompt paths follow in M2 |
| C3 field encryption (SEC-012) | `students/test_crypto.py`, `tenancy/test_key_wrapping.py`, C3 cases in `imports/`, `changes/`, `exports/` | Ciphertext format and round trip; AAD binds tenant, table, column and row (swapped or tampered ciphertext fails); key cache ≤ 15 min; missing key version fails closed; blind index per tenant and purpose; C3 values stored only as ciphertext and masked in API, memo and exports unless permitted |
| Upload controls (SEC-016) | `documents/test_filetypes.py`, `test_scanning.py`, `test_storage_s3.py`, `test_storage_origin.py`, `test_documents_api.py`, `test_tasks.py` | Magic-byte allowlist, polyglots and renamed files refused; presigned POST with size range, short expiry and SSE-KMS condition; intents bound to user and school; ClamAV `INSTREAM` verdicts, outage never "clean"; quarantine audited; dev scanner refused in staging/prod |
| Formula injection (SEC-017) | `exports/test_tables.py` (incl. property test), `imports/test_sheet.py`, `imports/test_validation.py`, `imports/test_sheet_editor.py`, `documents/test_sheets.py` | No exported cell can start a formula (CSV and XLSX, written as text); imported formulas are never evaluated and cached results ignored |
| Sheet editor (FR-IMP-008/009, FR-DOC-009..011) | `imports/test_sheet_editor.py`, `documents/test_sheets.py`, `security/test_authz_matrix.py` (`test_FR_EXP_004_sheet_downloads_need_recent_mfa` and the matrix rows), `security/test_bola.py`; web `features/sheets/sheets.test.tsx` | Staged-sheet view with row checks, edits with `If-Match` and re-check, commit adds edited values, no edits after commit (invariant 6); C3 columns never shown or edited (also when only suggested); full Aadhaar refused and never stored (old values masked); edits ciphertext only, re-encrypted on key rotation and erased with the raw file; document sheets saved as a new version only for single-sheet XLSX without formulas; downloads masked, neutralised, audited, step-up for personal data; no cell values in logs; grid keyboard use (arrows, Enter, Escape) and live save status |
| Module migrations with data | `students/test_migration.py`, `imports/test_migration_schema.py`, `dq/test_migration.py`, `changes/test_migration.py`, `extraction/test_migration.py`, `exports/test_migration.py`, `exports/test_access_migration.py`, `admin/test_migration.py` | Each M1 revision round-trips with rows present and its models match the database (CLAUDE.md §6.12), in addition to `migrations/` |
| NFR timings | `imports/test_retention_performance.py` (FR-IMP-006), `dq/test_performance.py` (NFR-PERF-005), `students/test_search_performance.py` (FR-STU-011, incl. index use) | 2,000-row validation ≤ 60 s; DQ on 2,000 students ≤ 2 min; search p95 ≤ 300 ms |
| DQ precision (M1 exit) | `dq/test_precision.py`, `dq/test_matching_*.py` | Precision ≥ 0.95 on labelled synthetic sets for blocker/high rules; match classes by table, generated and property tests |
| PDF rendering | `exports/test_pdf.py` | Real headless-Chromium render with bundled Noto Sans Telugu; no request leaves the renderer; skipped only when Chromium is not installed |
| Deploy contract | `deploy/test_env_contract.py`, `deploy/test_provision_dedicated.py` | Every variable Terraform or `deploy/dedicated/compose.yaml` passes is a known `Settings` name and each container passes the staging/prod start-up guards; each container gets only its own sign-in secrets and no deploy file names an outside sign-in provider (ADR-0080); host-side dedicated provisioning is idempotent and resumable |
| Worker wiring | `apps/worker/tests/test_wiring.py`, `test_celery_app.py`, `test_exports_routing.py`, `test_admin_routing.py` | Every outbox route names a registered task on a consumed queue and its consumer accepts the dispatcher's `tenant_id`, `event_id`, `payload`; every enqueued event has a consumer; every beat entry and every registered task is routed to a consumed queue |
| Notification catalog guard (FR-NOT-001) | `notifications/test_templates.py` | Every notification the code sends (found by walking the source) has an EN and a TE template with exactly the declared parameters; ICU plural/select forms render in both languages |
| System-role fingerprint (ADR-0022) | `authz/test_system_role_fingerprint.py` | A change to `roles.yaml` (keys, names, grants) fails until the pinned fingerprint is updated, so the release notes must call for `sync_system_roles` |
| Control-plane boundaries (ADR-0020) | `platform/test_boundaries.py`, `platform/test_tenant_audit_outbox.py` | `platform` calls `tenancy.service` only for lifecycle, imports only pinned tenant-side modules, opens `tenant_session()` only in pinned files and names only pinned tenant relations; school-chain copies are delivered exactly once, in order |
| Suspended schools | `authz/test_suspended_allowlist.py`, `api/test_suspended_school.py` | Only the pinned allowlist answers for a suspended school; everything else is `403 tenant_suspended` |
| Docs-pinned catalogs | `authz/test_catalog.py`, `breakglass/test_guard_and_catalog.py` (docs/07), `dq/test_rules.py`, `dq/test_explanations.py` (docs/02), `core/test_config.py` (docs/10 §11) | Permission, rule and settings catalogs in code equal the tables in the docs |
| Web unit (vitest) | `apps/web/src/i18n/messages.test.ts`, `lib/security-headers.test.ts`, `app/client-boundary.test.ts`, `proxy.test.ts`, `server/**/*.test.ts`, `features/**/*.test.tsx`, `lib/aadhaar.test.ts` | EN and TE catalogues have the same keys and ICU arguments, Telugu is really translated, English headings in sentence case; CSP uses a per-request nonce with `strict-dynamic` and matches the documented directives, the files origin is allowed only for images and presigned uploads; server components never call client functions; BFF session encryption, refresh rotation and proxying; every M1 screen renders its states; Aadhaar input check in the browser |
| E2E and accessibility (Playwright) | `apps/web/e2e/smoke.spec.ts`, `apps/web/e2e/a11y.spec.ts`, `apps/web/e2e/journeys.spec.ts` (helpers in `e2e/support/a11y-helpers.ts`, stateful canned API in `e2e/support/journey-api.ts` typed against the generated OpenAPI schemas) | Console pages redirect to sign-in keeping the return path; no CSP violations; Telugu switch; the BFF never answers without a session; axe WCAG 2.2 AA and keyboard-only paths on the signed-out page, and with `E2E_STAND_IN=1` on school pages, the school picker and platform pages. M1 journeys (US-401, US-501, US-502, US-601): spreadsheet import (upload, mapping, row check, commit) → findings (resolve, waive) → change request by a maker and approval by a different checker → pre-check export queued → ready → download; on every screen the data is visible, axe is clean, no horizontal scroll at 1366×768, every Tab stop shows focus, a Telugu page is checked, and the key actions are done by keyboard (dialogs close on Escape and return focus) |
| E2E for the D56-D62 screens (D66, NFR-A11Y-001) | `apps/web/e2e/d57-d62.spec.ts` (canned answers in `e2e/support/r3-api.ts` and `stand-in.ts`; `GET /__e2e/r3/last-write` shows the body the API received) | Operator dashboard plan-limit tile and the usage page's plan-limit list (D57); breach "Edit facts" → affected-people picker → counts filled → saved, keyboard only, only the numbers sent (D59, D41); "Mark as withdrawn" (D60); the notice-issue dialog with "Also make the PDF" (D60); the breach draft print page, chrome hidden under print media and no sideways scroll at 375 px (D60); the reopen-told channel radios, channel only (D56); axe clean on each |

Still open: `TRUNCATE` in the platform privilege catalog check (§4.8 checks SELECT/INSERT/UPDATE/DELETE); M1 journeys against the real API (the journeys run against the canned stand-in API only); print/PDF snapshot diffs; prompt-path redaction and every RAG suite (M2).

### 4.0.1b Suites added in M3: certificates and registers (2026-09-29)

| Suite | File(s) | What it proves |
|---|---|---|
| Certificate workflow (FR-CERT-001..009, FR-CERT-012) | `certificates/test_service.py` | Issued only from the canonical record. Open blocker findings, empty printed fields, inactive or unenrolled students and a missing current year refuse, and nothing is corrected. Serial numbers are consecutive per school, type and year, never reused, and gap-free under concurrency and rollback. A TC waits for a different approver and, in the same transaction, ends the enrolment (student `left`). Blockers are checked again on approval. A cancelled certificate keeps its number. Duplicates copy the content with the mark, the original serial and a reason. Every transition is audited in its transaction. |
| Maker-checker and records in the database (SEC-014, FR-REG-005) | `certificates/test_migration.py` | The DB CHECK refuses self-approval. Issued entries are frozen, deletes and `TRUNCATE` are refused (except the offboarding purge), counters never go down, and `sos_app` column grants hold. The populated upgrade/downgrade round trip works. RLS and composite FKs are in place. |
| Templates and config (FR-CERT-001, FR-CERT-009, FR-CERT-011) | `certificates/test_config_and_templates.py`, `certificates/test_registers.py` | The types, serial format and labels load from `config.yaml`. Aadhaar keys can never be configured as printed. Every value is escaped and Aadhaar-masked. The CSP hashes match the style blocks. Pages are bilingual A4 with DRAFT, DUPLICATE and CANCELLED marks. Registers list serials in order, including cancelled ones, and the admission and withdrawal register is in admission-number order. |
| API, authz and BOLA (SEC-001, SEC-015) | `certificates/test_api.py`, `security/test_authz_matrix.py` (all 16 routes), `security/test_bola.py` (`_b_certificate`, `test_SEC_001_certificate_lists_and_registers_never_show_other_school`), `authz/test_require_any.py` | The allowed role succeeds and others get 403. Another school's ids give 404. Lists and registers never show another school's rows. Step-up is required on approve, reject, cancel and registers. Idempotency and If-Match are honoured. |
| PDF (FR-CERT-010) | `certificates/test_pdf.py` (real Chromium; marker `chromium`), `certificates/test_tasks.py`, `apps/worker/tests/test_certificates_routing.py` | A real render with Telugu text (compared without pdfium's inserted spaces). The PDF is stored as a C2 `certificate` document. Retries end in `pdf_status = failed`. The task runs on queue `pdf`. |
| Logs and additions to other modules | `certificates/test_log_redaction.py`, `certificates/test_public_additions.py`, `tenancy/purge_support.py`, `admin/test_export_service.py` | No student names, DOBs or input text reach logs. `students.withdraw_for_transfer_certificate`, `dq.open_blockers` and generated documents work as their contracts say. The offboarding purge and the full export cover both tables. |
| Web (vitest and e2e) | `apps/web/src/features/certificates/certificates.test.tsx`, `proxy.test.ts`; `e2e/support/responsive.ts` (the certificate list, detail, issue and register pages) | Filters, the issue flow with blockers and provisional warnings, approve/reject/withdraw/cancel/duplicate with If-Match, Telugu rendering, letterhead settings, and register links. The print paths keep the API's CSP. Layout holds at 1366×768 and 375×812. |

### 4.0.2 How to run

| What | Command | Needs |
|---|---|---|
| Everything CI runs | `make check` | Docker (testcontainers), Node |
| All Python tests with coverage | `make test-api` (`uv run pytest --cov …`; `testpaths` = `apps/api/tests`, `apps/worker/tests`, `evals/tests`; fails under the coverage gate, §9) | Docker, or `SOS_TEST_ADMIN_DATABASE_URL` plus `psql`; database tests fail (never skip) without one |
| Shuffled order | `make test-order` (modules and the tests inside each module shuffled; `ORDER_BUCKET=global` mixes everything; reproduce a failure with `ORDER_SEED=<seed from the report header>`) | Docker |
| Security suites only | `make test-security` (= `uv run pytest apps/api/tests/security -q`) | Docker |
| Migration round trips | `make migration-check` (= `uv run pytest apps/api/tests/migrations -q`) | Docker |
| One module or ID | `uv run pytest apps/api/tests/dq -q`, `uv run pytest apps/api/tests -k FR_CR_002 -q` | Docker for tests marked `db` |
| Repository-file checks | `uv run pytest apps/api/tests/deploy apps/worker/tests apps/api/tests/authz/test_system_role_fingerprint.py -q` | Nothing else (no Docker, Terraform or network) |
| PDF render | `uv run pytest apps/api/tests/exports/test_pdf.py -q` | Chromium under `PLAYWRIGHT_BROWSERS_PATH` (skipped otherwise) |
| Web unit | `make test-web` (= `npm test`, vitest) | Node |
| E2E | `make e2e` (= `npm run e2e -w @schoolos/web`; extra flags in `E2E_ARGS`, e.g. `--shard=1/2`) after `next build`, or with `E2E_BASE_URL` pointing at a running stack; `E2E_STAND_IN=1` for signed-in pages and the M1 journeys; `make e2e-audit` for the wide responsive sweep. Without the Chromium build locked by `@playwright/test`, set `PW_CHROMIUM_PATH`, or (local runs only, never in CI) the newest preinstalled `chromium_headless_shell` under `PLAYWRIGHT_BROWSERS_PATH` is used (`apps/web/e2e/support/browser.ts`; the headless shell, because in full Chrome Tab can leave the page and break the focus checks) | Valkey at `REDIS_URL` for the stand-in |
| Lint, types, scans | `make lint`, `make typecheck`, `make security` | uv, Node; for `make security` the scanners on PATH (CI installs them with `.github/actions/install-tools`) |

Test names carry requirement IDs, so `-k SEC_015` or `-k FR_IMP_005` selects a requirement across modules.

### 4.0.3 Order, randomness and timing rules

A test that passes alone and fails in the suite (or the other way round) is a bug in the test or the code, never something to retry. Found and fixed on 2026-09-27:

- **Random IDs are data.** A failure that "only happens under load" was a random-ID failure: about 1.6 % of random UUIDs end in a group of 10+ decimal digits, and object keys (`t/<tenant>/docs/<doc>/…`) in outbox payloads failed the audit-summary "long digit run" check, so ~3 % of register-page discards raised (fixed in `app/audit/schemas.py`; pinned by `audit/test_summary_and_hashing.py` and `documents/test_documents_api.py::test_PRV_016_discard_works_for_digit_heavy_document_ids`). When a value is derived from an ID, add a test with a pinned digit-heavy ID.
- **Every test makes its own data, and asserts only on its own.** Session-scoped schools are shared; a test must not rely on rows another test created (the export helpers take `section_keys`, and the tests export the section they filled), and audit assertions filter by the test's own resource ID, never "no such action anywhere in school A" (extraction, invitation acceptance).
- **Restore process-wide state.** Fixtures that point logging at a buffer set it back to stdout on teardown; tests that read stdout logs set up the pipeline themselves.
- **Clocks are pinned at the boundary.** A test of a time window (heartbeat skew ± 300 s) pins the server clock to the second the test used, instead of racing the real clock.
- **Planner tests control the physical layout.** EXPLAIN tests start their corpus from `VACUUM FULL` and `ANALYZE` before each plan, so earlier deletes (a shuffled order rebuilds module fixtures) cannot change the plan.
- **Timing budgets measure the code.** CPU-time budgets pause the coverage tracer (`coverage_paused` fixture in `tests/conftest.py`) and take the best of several identical runs; wall-clock budgets keep a wide margin. Budgets are never raised to make a busy machine pass.
- **Dates (NFR-MNT-010):** a test that names a date of this school year fails for everybody on the same morning when that year has ended. Three ways to write one that does not:
  1. Work from `tests/api/world.py`: `YEAR_STARTS`, `YEAR_ENDS`, `YEAR_LABEL`, the year before, `next_year()`. The synthetic year always holds today, with about two months of it behind and ahead on every day of the calendar (1 June to 31 March; to 31 July while today is in February to May; from 1 April while today is in June to August), so ask for at most 40 school days back.
  2. A test about known calendar days (the Sundays of November 2026, a portal's dates, a month's working days) builds its own school in `FIXED_YEAR` and sets the product's `today_ist` inside it, or names only days that are past.
  3. A financial year is `financial_year(F.today())`, not the label of the school year: they differ from April to May.

  A range that the API measures against today starts from today. A parent's or clerk's day is the IST date, not `time.strftime` or the UTC date (they differ from 00:00 to 05:30 IST). Files that ship with dates (portal calendars, board profiles, rate cards, text reviews) are read in tests at a fixed day.

  `make test-clock` runs the Python suites on another day (`CLOCK=2027-06-01T00:02:00+05:30 CLOCK_PATHS=apps/api/tests/fees`; default: every suite, 180 days ahead). `tests/clock.py` moves Python and the PostgreSQL of the test container together, without new packages. Nightly runs it once a week, so a new date of that kind is found about half a year early. Measured in wave B1 at 1 April 2027, 1 June 2027 and 1 January 2028 IST.
- **Order:** `make test-order` shuffles modules and tests within them (nightly job `test order (shuffled)`); run `ORDER_BUCKET=global` before merging test-infrastructure changes. `pytest-random-order` shuffles only when asked, so the default run keeps file order. A module whose tests tell one school's story in order is marked `random_order(disabled=True)`: it is moved as a whole (wave R1). To reproduce under load, run a suite next to a CPU hog (as many busy processes as cores) several times.

### 4.0.4 Suites added in M4: circulars, tasks and parent notices (2026-09-29)

The four `0034_circulars` tables are picked up by the RLS catalog, isolation, composite-FK and route-enumeration suites; the 19 routes have rows in `security/test_authz_matrix.py` (allowed role succeeds, disallowed role 403) and in `security/test_bola.py` (another school's or a random suggestion, task, notice or circular ID → 404, nothing changes).

| Suite | File(s) | What it proves |
|---|---|---|
| Reading with the database (FR-CIR-001, -002, -005) | `circulars/test_reading_db.py` | Indexing a circular's current version queues exactly one reading (other document types none); the job stores only grounded, cited suggestions for EN and TE circulars; no dates → no suggestions; AI off or a scan without text → `needs_review` with a code; deleting the circular removes its reading |
| Reading rules, offline (FR-CIR-002, -003, FR-NOTICE-001..003, invariant 4) | `knowledge/test_circular_reading.py` | Dates in every written form (numeric, EN and TE month names), non-dates ignored; ungrounded deadlines (quote not in the passage, quote without the date) and ungrounded metadata dropped; duplicates and limits; schemas only use what structured outputs accept; prompts are versioned files with their roles; an Aadhaar number never reaches the request; staff text with personal numbers detected; the notice request carries only passages and confirmed dates; the draft is bilingual and redacted |
| API, authz and human confirmation (US-1601..US-1606, invariants 3, 7, 8, 9) | `circulars/test_api.py` | Inbox and detail with source chips; reading follows document visibility; confirming creates one task with the citation (owner must be an active member of this school); read again after manual review; my tasks vs the school view; owners move but cannot cancel, managers reassign and cancel; reminders sent once; a notice from a circular is bilingual and never sees student records; C2/C3 circulars and personal numbers refused; approve, render and download; rendered HTML escapes everything; lists never show the other school (SEC-001) |
| Logs (invariant 5) | `circulars/test_api.py::test_invariant_5_no_circular_or_notice_text_in_logs` | Circular text, summaries, suggestion titles, notice text and staff text never appear in captured logs |
| Migration with data (CLAUDE.md §6.12) | `circulars/test_migration.py` | Models match the database; FORCE RLS; the app cannot DELETE or rewrite the AI's text and citations; citation URI CHECKs; an approved notice has both languages (DB CHECK); round trip with rows present |
| Notice rendering (FR-NOTICE-006) | `circulars/test_notice_render.py` (marker `chromium`, skipped only without Chromium) | Real headless-Chromium A4 PDF embeds Noto Sans Telugu; PNG has the configured width |
| Offboarding purge (ADR-0029) | `tenancy/purge_support.py` rows for the four tables | The school's purge deletes them and leaves the other school's |
| Catalogs | `knowledge/test_gateway_config.py` (caps for roles `circular` and `notice`), `notifications/test_templates.py` (five new EN/TE templates), `authz/test_system_role_fingerprint.py` | New model roles, templates and grants are declared, not ad hoc |
| Circular reading eval (FR-CIR-008) | `evals/tests/test_circulars.py`, `evals/tests/test_gates.py` | Scoring, the dataset's keys (every expected date is written in its circular), and the pinned hard gates (06 §13.3) |
| Web (vitest) | `apps/web/src/features/circulars/circulars.test.tsx` (12 tests); `e2e/support/responsive.ts` lists `/circulars`, `/tasks`, `/notices` | Inbox with reading status; the AI reading with source chips and a confirm with `If-Match`; manual review with retry; my tasks with overdue in words and marking one done; the school view and adding a task; due states; personal numbers refused before drafting; an AI draft is marked, edited and approved with the new version; an approved notice copies both languages and downloads the PDF; every message exists in Telugu; notification links |

### 4.0.5 Suites added in M5: attendance, marks and early warning (2026-09-29)

The seven `0035_student_insights` tables are picked up by the RLS catalog, isolation, composite-FK and route-enumeration suites; the 24 routes have rows in `security/test_authz_matrix.py` (allowed role succeeds, disallowed role 403) and in `security/test_bola.py` (another school's section, exam, flag, note or student → 404, nothing changes), plus scope tests: a class teacher gets 404 for another section's attendance, marks, notes, flags and timeline, and the owner (no `insights.read`) is refused.

| Suite | File(s) | What it proves |
|---|---|---|
| Rules engine, offline (FR-EW-001..003, FR-MRK-005) | `insights/test_engine.py` | The AP three-absences rule (leave, late or present ends the run; a growing run keeps its basis), attendance rate over the last school days, course low and decline, repeated concern notes, disabled rules, school thresholds within bounds, evidence holds numbers, codes and dates only, `rules.yaml` complete and bounded |
| Sheet reading, offline (FR-ATT-004, FR-MRK-004, invariant 4) | `academics/test_sheets.py` | Dates, codes and students by admission or roll number; every problem with its row and column; the student column and the max-marks row are required; a full Aadhaar number refuses the whole file; too many dates refused; CSV through the shared reader; headers normalised |
| Records with the database (FR-ATT-001..005, FR-MRK-001..003) | `academics/test_service.py` | A day saved, audited and queued for the rules in one transaction; saving again corrects and counts unchanged; bad or duplicate entries refuse the whole request; a class teacher reaches only their section; the month register; a sheet preview stores nothing and deletes the upload (also when refused for an Aadhaar number); exams belong to the current year; the marks grid with percent and absent papers; bad marks refused; results per exam for the rules |
| Flags, notes, timeline (FR-EW-002..018, PRV-003..005) | `insights/test_service.py` | Three absences raise one flag for the class teacher; unassigned when nobody may act (principal told); actions then close; mine vs all; only the class teacher and the principal see insights; other schools 404; notes encrypted and readable only in scope; timeline order and kinds; reassign only to eligible staff; settings within bounds; erasure keeps only the reason; counts-only summary; the overdue reminder once; retention purge; the full export masks restricted text unless included |
| HTTP | `insights/test_api.py` | No route exports or downloads insights (FR-EW-016); a class teacher previews then commits a sheet over HTTP; settings `ETag`, `If-Match` and step-up |
| Key rotation (FR-EW-018) | `insights/test_key_rotation.py` | Note and action ciphertext is re-encrypted by DEK rotation and still decrypts |
| Logs (invariant 5, SEC-008) | `insights/test_log_redaction.py` | M5 calls do not log note text, action notes, names or marks |
| Migration with data (CLAUDE.md §6.12) | `insights/test_migration.py`, `extraction/test_migration.py` (head list) | Models match the database; FORCE RLS with the purge policy and narrow grants; note text changes only by key rotation; the new permissions are in the catalog; one status per student and day; marks within the maximum and absent without marks; one open flag per student and rule; a closed flag has its reason and an action time; round trip with rows present |
| Worker wiring | `apps/worker/tests/test_insights_routing.py` | Explicit queues for the four tasks and the beat entries |
| Offboarding and export (ADR-0029, FR-ADM-001) | `tenancy/purge_support.py` rows for the seven tables, `admin/test_export_service.py` `EXPECTED_TABLES` | The school's purge deletes them and leaves the other school's; the full export includes them |
| Catalogs | `notifications/test_templates.py` (three EN/TE templates), `authz/test_system_role_fingerprint.py` (new grants; the owner loses `insights.read`) | Templates and grants are declared, not ad hoc |
| Import boundaries | `.importlinter` contracts `academics-internals`, `insights-internals`, `insights-without-ai`, `academics-below-insights`, `insights-pure-library` | No AI in insights; records never depend on insights; the engine stays pure |
| Web (vitest) | `apps/web/src/features/insights/insights.test.tsx` (22 tests); `e2e/support/responsive.ts` lists `/attendance`, `/marks`, `/flags`, `/flags/{id}` with stand-in data | Flags list with the reason in words and overdue in words, school view and filters, no-access message; rules saved with `If-Match`; action with `Idempotency-Key`, close and reassign with `If-Match`, `flag_closed` explained; 12-digit numbers refused in notes and action notes before sending; attendance day save, month register (A4 landscape), sheet import with cell problems then confirm; marks entry with AB and the maximum; timeline with indicators and the flag's log; 404 explained; EN/TE parity; notification link |
### 4.0.5 Suites added in M6: Tally read connector (2026-09-29; behind flag; ADR Proposed)

The six `0036_tally` tables are picked up by the RLS catalog, isolation and composite-FK suites. The 12 staff routes have rows in `security/test_authz_matrix.py` (flag switched on around each call) and `security/test_bola.py` (another school's device, ledger or link → 404; `test_SEC_001_tally_lists_never_show_other_school`); `/tally/status` is pinned in `authz/test_require_any.py`. The route-enumeration test accepts the two edge-agent guards on exactly the five `/api/v1/edge/tally/` routes (pseudo-permission `tally.agent`, held by no role) and excludes them from the role matrix like `/api/v1/fleet/`.

| Suite | File(s) | What it proves |
|---|---|---|
| Migration with data (CLAUDE.md §6.12) | `tally/test_migration.py` | Models match the database; FORCE RLS; column UPDATE grants only; key id and key-pair CHECKs; round trip with rows; the catalog keys stay while a role holds them |
| Agent guard (FR-TALLY-002, SEC-003) | `tally/test_agent_auth.py` | The shared canonical string and test vector; each check in order (flag 404, unknown or revoked 401, skew, body size, bad signature, replay 409, rate limit 429), nothing stored on failure |
| API (US-1801..US-1805, FR-TALLY-001..010) | `tally/test_api.py` | Codes once, hashed, expiring, attempt limit, device cap; rotation and revocation; flag off → 404 everywhere; group selection enforced on sync; idempotent batches; missing ledgers kept while linked; links by a person only, to students of this school; dues follow the links; status totals only for finance readers; silence notified once; old sync records deleted |
| Real agent end to end | `tally/test_agent_end_to_end.py` | The real `sos_edge_agent` enrols, syncs twice with one result and rotates its key against the real API (TestClient) and a fake Tally |
| Logs (invariant 5) | `tally/test_log_redaction.py` | Ledger names, amounts, codes and secrets never appear in captured logs |
| Knowledge tool (FR-TALLY-008, invariants 8, 9) | `knowledge/test_fee_tool_db.py`, `knowledge/test_sources.py`, `knowledge/test_record_tools_db.py` | Offered only with the flag and school-wide `finance.read`; linked ledgers only; no guess for an unlinked student; scope checked first; `sos://fee/` sources |
| Full export (FR-ADM-001) | `admin/test_export_service.py` | The archive holds the `tally_*` records without wrapped keys or code hashes |
| Offboarding purge (ADR-0029) | `tenancy/purge_support.py` rows for the six tables | The school's purge deletes them and leaves the other school's |
| Edge agent (FR-TALLY-003) | `apps/edge-agent/tests/*` (CI job `edge-agent`, Linux and Windows) | Only `Export` envelopes can be built; localhost only; XXE-safe parsing, invalid character references, UTF-16, `Dr`/`Cr` and negative debits as decimals; signing matches the server's vector; DPAPI round trip (Windows); the loop retries with the same batch id and writes nothing personal |
| Fee eval (FR-TALLY-008) | `evals/tests/test_fees.py`, `evals/tests/test_gates.py`, `knowledge/test_eval_bridge.py` | Scoring, dataset keys, the five pinned hard gates (06 §13.4) and the app-fake path |
| Web (vitest) | `apps/web/src/features/tally/tally.test.tsx` (21 tests), `SchoolShell.test.tsx`, `layouts.node.test.tsx`, `proxy.test.ts`, `answer.test.ts`, `notifications.test.tsx`; `e2e/support/responsive.ts` lists `/fees`, `/settings/tally`, `/settings/tally/ledgers` | Connector off → plain message; enrolment code shown once with step-up; revoke with `If-Match`; groups chosen by keyboard; links made by a person with names only in POST bodies; dues with totals; Telugu; menu items only while the connector answers; BFF refuses `/api/v1/edge/*`; fee chips open `/fees` |

### 4.0.6 Suites added for Ask conversations, context and memory (2026-09-30; ADR-0034)

The three tables of `0038_ask_conversations` (`kb.conversations`, `kb.user_memories`, `kb.user_memory_settings`) are picked up by the RLS catalog, isolation, composite-FK and purge-grant suites. The 12 new routes have rows in `security/test_authz_matrix.py` (every role with `kb.ask` allowed, the others 403) and `security/test_bola.py` (`test_SEC_015_another_persons_conversation_and_memory_in_the_same_school_are_404`, `test_SEC_001_conversation_and_memory_lists_never_show_other_school`).

| Suite | File(s) | What it proves |
|---|---|---|
| Migration with data (CLAUDE.md §6.12) | `knowledge/test_conversations_migration.py`, head list in `extraction/test_migration.py` | FORCE RLS with tenant isolation on the new tables; `conversation_id = session_id`, revision, not-superseded-by-itself, title-present, summary-complete and pending-memory CHECKs; membership FK cascade; round trip on a populated database (existing rows kept; rows written with the new route kept, new ones must satisfy the old checks again after downgrade) |
| Conversations API (FR-KB-008, FR-KB-012 as amended, invariant 3) | `knowledge/test_conversations_api.py` (19) | New conversation named after its first question (never a 12-digit number); list order and paging; rename with `If-Match`; another person's conversation 404 and never joined; delete hides it everywhere and keeps the query log; regenerate and edit supersede and drop out of context; only the latest messages revisable; follow-ups in the question's language after `final`, none for search-only; rewrite plus recent turns with answers; the rolling summary queued and used (`summarized`); answer cache for the same access only and invalidated by a document change; chat search own and live chats only, cited through the answer loop |
| Visibility re-check (invariant 8) | `knowledge/test_conversations_api.py::test_invariant_8_history_never_shows_or_sends_what_the_user_can_no_longer_see` | After an ACL change the history withholds the citation and answer, and the next prompt carries the question only |
| Memory API (ADR-0034) | `knowledge/test_memory_api.py` (13) | Save, list, edit, delete; items about others refused (local rules, seen records, the screen); nothing stored when the screen cannot run; "remember that ..." saved without the answer model; suggestions pending until confirmed and expired after 24 hours; never across users or schools; off means nothing stored, suggested or used; never widens access; no answer cache while memory is in use; forget everything and leaving the school delete it; in the full export decrypted |
| Keys and retention (SEC-012, FR-KB-009) | `knowledge/test_conversation_keys_and_retention.py` | New ciphertext columns in the census; DEK rotation re-encrypts titles, summaries, memory, citations and follow-ups; the purge takes conversations with their questions; legacy sessions adopted per person |
| Logs (invariant 5) | `knowledge/test_conversations_api.py::test_invariant_5_no_title_question_answer_or_suggestion_in_logs`, `knowledge/test_memory_api.py::test_invariant_5_memory_text_is_never_logged` | Titles, questions, answers, suggestions and memory text never appear in captured logs or audit summaries |
| Prompts and config (invariant 13) | `knowledge/test_prompts.py`, `knowledge/test_gateway_config.py`, `knowledge/test_skeleton.py` | The four new prompts load without placeholders under their roles; the roles and caps are in `models.yaml`; the tool whitelist |
| Worker routing | `apps/worker/tests/test_knowledge_conversation_routing.py` | `knowledge.summarise_conversation` on `ingest`, `knowledge.tidy_conversations` on `maintenance` with its beat entry |
| Conversation eval (FR-KB-012) | `evals/tests/test_conversations.py`, `evals/tests/test_gates.py`; `make eval` with `app-fake` | Scoring of each leak and violation, dataset keys, the two pinned hard gates (06 §13.5), the leaky stub trips the leakage gate; the app-fake run drives the real service |

### 4.0.8 English first: Telugu hidden, switch-on runs of the Telugu tests (2026-09-30; ADR-0036)

`SOS_TELUGU_ENABLED` is off by default. Rules: every test that asserts Telugu output keeps its assertions and runs with the switch **on explicitly** (knowledge: `install_runtime(telugu=True)` in `tests/knowledge/ask_support.py`, the `fake_telugu` fixture, `AnswerEngine(..., telugu=True)`, `validate_reading/validate_notice(..., telugu=True)`); new tests named `test_english_first_*` pin the default. No test was deleted, skipped or weakened.

| Suite | File(s) | What it proves |
|---|---|---|
| The switch (ADR-0036) | `core/test_languages.py` | Off by default; `enabled_languages()` is `("en",)`; `output_language()` is English for `te`/`mixed` unless switched on |
| Answer loop (FR-KB-006, FR-KB-007) | `knowledge/test_ask_engine.py` | Telugu and code-mixed questions are accepted, searched as written and answered in English (`language` = `en`, English not-found text, English-only prompt v3 and header flag); Telugu model prose falls back to search-only; the Telugu not-found and `te`/`mixed` language with the switch on |
| Preview and stand-in | `knowledge/test_answer_streaming.py`, `knowledge/test_gateway_transport.py` | The streamed preview stops before Telugu script; the offline fake follows the English-only rule |
| Prompts (invariant 13) | `knowledge/test_prompts.py`, `knowledge/test_circular_reading.py` | Every English-first prompt carries "Write in English only" and keeps the other rules; every bilingual prompt is kept as `telugu_prompt` |
| Circular reading and notices (FR-CIR-002, FR-NOTICE-003) | `knowledge/test_circular_reading.py`; `circulars/test_reading_db.py`, `circulars/test_api.py` (bilingual cases switched on) | No Telugu summary, metadata, title or details kept; English-only notice; deadlines of a Telugu circular still found |
| API (SSE) | `knowledge/test_conversations_api.py`, `knowledge/test_memory_api.py` | `meta.language` `en`, English title, answer and follow-ups for a code-mixed question; English memory reply to a Telugu "remember" instruction (Telugu with the switch on) |
| Eval | `evals/tests/test_english_first.py`, `evals/tests/test_harness.py`, `evals/tests/test_gates.py` | The English-first scoring; `stub-telugu` trips exactly the two new hard gates; the gates are pinned |

### 4.0.7 Suites added for contextual retrieval and reranking (2026-09-30; behind switches, off; ADR-0035 Proposed)

No new table or route: `0040_contextual_retrieval` adds columns to `kb.document_chunks` and `kb.llm_calls`, which the RLS catalog, isolation and offboarding-purge suites already cover.

| Suite | File(s) | What it proves |
|---|---|---|
| Output checks and request shape (FR-KB-001, invariants 4, 8, 13) | `knowledge/test_contextual.py` | New numbers or capitalised names, wrong script, links and too-short contexts are rejected; long ones cut at a word; redacted; the document goes once, first, identical per call (cacheable), passages last; batching; per-document metering; budget/switch refusal defers the rest without calls; invalid output rejects one call; reuse on re-indexing makes no call; nothing Aadhaar-like or from another document reaches the model; the display text stays the chunk |
| Retrieval with the database (FR-KB-001, FR-KB-002, SEC-018) | `knowledge/test_retrieval_contextual_db.py` | Full-text and keyword branches find a chunk by its context only while on; the reranker never receives a forbidden best match, gets masked passages with header and context; its order and `keep` are used; failure or over-budget keeps the RRF order; off never calls it; the SQL store writes/reads contexts and the backfill query |
| Wiring and backfill with the database (FR-KB-001, FR-KB-011) | `knowledge/test_contextual_backfill_db.py`, `worker/tests/test_knowledge_contextual_routing.py` | Off by default; `SOS_KB_CONTEXTUAL_CHUNKS`/`SOS_KB_RERANK` switch them; the backfill adds contexts, meters per document, is idempotent, stops for a school out of budget; explicit route to `ingest` and the hourly beat entry |
| Providers (FR-KB-001, invariants 5, 10) | `knowledge/test_rerank.py` | Fake reranker deterministic (English, Telugu, near spellings); selection off / fake / live; Voyage request shape, timeout = latency budget, errors without text, no model = refuse to start |
| Migration with data (CLAUDE.md §6.12) | `knowledge/test_contextual_migration.py`, `extraction/test_migration.py` (head list) | Generated `context_tsv`; status/context CHECKs; round trip with rows present; `contextualize` metering rows kept NOT VALID on downgrade |
| Eval set and gates (docs/06 §13.6) | `evals/tests/test_contextual.py`, `evals/tests/test_gates.py` | The committed set is the generated one and consistent; page-range scoring; restricted or unknown pages (retrieved or reranked) are leaks; stub-perfect passes, stub-leaky trips the new hard gate `ctx_leakage_count == 0` |

### 4.1 Route enumeration
Iterate FastAPI's route table; assert every route (except allowlisted health checks) has exactly one of: `require()` with a permission that exists in `core.permissions`; `require_platform()` with a permission whose catalog entry has `is_platform: true` in `apps/api/app/authz/permissions.yaml` (control-plane routes, which must live under `/api/v1/platform/`); or `require_fleet_signature()` (only `POST /api/v1/fleet/heartbeat`). Routes that need no resolved school are pinned by a tenantless allowlist (`/me/schools`, `/me/accept-invitations`, `/me/active-tenant`, `/me/login-event`). Also assert that with `SOS_DEPLOYMENT_MODE=dedicated` no `/api/v1/platform/*` or `/api/v1/fleet/*` route is mounted.

### 4.2 Authorization matrix
Generated from the role defaults (07 §6.2): for each (role, permission-protected endpoint) pair, call the endpoint as a user with only that role. Expect success for granted permissions, `403`/`404` otherwise. Include step-up cases (`428` when `auth_time` is older than 5 minutes or `sos:mfa` is missing), MFA cases (`403 mfa_required` for owner/principal/office_admin without `sos:mfa`; ADR-0018) and scope cases (class teacher inside vs outside their section).

### 4.3 BOLA per resource
For students, guardians, documents, findings, change requests, imports, exports: user in section 9A requests a resource belonging to 9C → `404`; resource IDs taken from another tenant → `404`.

### 4.4 Cross-tenant isolation
Two synthetic tenants with overlapping names. For every read path (lists, detail, search, exports, knowledge ask, document download URLs, audit viewer): tenant A never sees tenant B data. Also direct SQL tests as `sos_app`: with `app.tenant_id` unset, every tenant table returns zero rows; with tenant A set, inserting a row with tenant B's ID fails the policy's `WITH CHECK`.

### 4.5 RLS catalog test
Query `pg_class`/`pg_policies`: every table (and every partition) with a `tenant_id` column in `core`, `sis`, `kb`, `audit`, `ops` has `relrowsecurity` and `relforcerowsecurity` true and a `tenant_isolation` policy, unless `apps/api/tests/security/rls_allowlist.yaml` lists it: `global_tables` (`ops.alembic_version`, `core.permissions`, `core.users`, `core.tenants`) or `policy_variants` (`core.tenants` → `own_tenant`, `core.users` → `users_in_tenant`, `sis.attribute_definitions` → `attrdef_read`). A self-test runs the checker against a deliberately bad table. Also:
- no SchoolOS role (`sos_*`) has `rolbypassrls`, `rolsuper`, `rolcreaterole` or `rolcreatedb`; `sos_definer` has `NOLOGIN` and `NOBYPASSRLS`; `sos_app`, `sos_platform` and `sos_readonly` are not members of `sos_owner`, `sos_definer` or `sos_migrator`;
- every table carrying the `definer_access` policy is in `definer_access_tables` of the allowlist (05 §3.3), and the tables the definer functions need carry it;
- schema `platform` has no RLS by design; its isolation is checked by §4.8.

### 4.6 Redaction and logging
- Feed text with valid-checksum 12-digit sequences (with spaces/hyphens) through OCR post-processing, ingestion, import parsing, logging and prompt building: output contains only masked forms.
- Capture logs during API tests and assert no seeded names, DOBs or phone numbers appear.

### 4.7 Maker-checker and audit
- Self-approval blocked at API **and** DB level (direct SQL update violating the CHECK fails).
- Every audited action writes exactly one event in the same transaction (rollback test: failed transaction leaves no event).
- Chain verification detects a tampered event (test with a superuser fixture in an isolated DB).
- Genesis: a new tenant's first event has `seq = 1` and `prev_hash` = 32 zero bytes; the hash is SHA-256 over `prev_hash || RFC 8785 canonical JSON` and matches a fixed test vector.
- `TRUNCATE audit.events` (and of a partition) fails even for the table owner role path; UPDATE/DELETE fail; `sos_app` has only INSERT/SELECT.

### 4.8 Platform privilege separation (SEC-026)
- Catalog: `sos_platform` has **no** privilege (`has_table_privilege` for SELECT/INSERT/UPDATE/DELETE) on any table in `core`, `sis`, `kb`, `audit`, `ops`; `sos_app` and `sos_readonly` have none on `platform` tables except `SELECT` on `platform.feature_flags` for `sos_app`.
- Live: connected as `sos_platform`, reading tenant tables (in M0: `core` tables; `sis.students` once it exists) fails with `permission denied`; connected as `sos_app`, `SELECT 1 FROM platform.invoices` fails likewise.
- Code: import-linter (`.importlinter`) forbids every module from importing another module's `repository`/`models`, and forbids `core`, `identity` and `tenancy` from importing `app.platform`. `app.platform` may import `app.tenancy.service` (definer-function wrappers) and uses `tenant_session()` only for the cases in ADR-0013 Amendment A10.

### 4.9 Definer function allowlist (ADR-0013)
- Every `SECURITY DEFINER` function (`pg_proc.prosecdef`) is on the pinned list in 05 §3.4 (`definer_functions` in the allowlist); each is owned by `sos_definer`, has `proconfig` containing a `search_path` starting with `pg_catalog`, and has `EXECUTE` revoked from `PUBLIC` and granted only to the listed callers.
- Behaviour: `core.tenant_usage_summary()` returns counts only (schema of the result has no text columns); `core.current_subscription()` called in tenant A's session never returns tenant B's invoices; `core.resolve_login()` returns only active memberships.

### 4.10 Composite tenant foreign keys (SEC-001, T27)
- Catalog: every foreign key between two tables that both have `tenant_id` includes `tenant_id` in both column lists; every referenced tenant table has a unique constraint on `(tenant_id, id)`.
- Behaviour: inserting, as the migrator in an isolated DB, a child row in tenant A that references a parent row of tenant B fails with a foreign-key violation.

### 4.11 Audit sequence under concurrency (FR-AUD-003)
- 50 concurrent transactions in one tenant each record an event: the resulting `seq` values are exactly 1..50 with no gaps or duplicates, and the chain verifies.
- Concurrent writes in two tenants do not block each other (per-tenant head lock).
- A rolled-back transaction leaves neither an event nor an advanced head.
- Same for the platform chain (`platform.audit_chain_head`).

### 4.12 Platform admin panel authz matrix (FR-PLT-028)
Generated from the `is_platform` entries of `apps/api/app/authz/permissions.yaml` and the role matrix in `apps/api/app/platform/roles.yaml` (07 §6.5): for every `/api/v1/platform/*` route and every platform role, expect 2xx when granted, `403` when not, `428` when the permission is ᴿ and step-up is stale. Also: staff (tenant) tokens on platform routes → `401`; operator tokens on tenant routes → `401`; two-person actions by the same operator → `409`; an operator cannot change their own roles; removing the last `platform_owner` → `409`.

### 4.13 Fleet heartbeat (FR-PLT-024, SEC-028)
- Accept a correctly signed payload; reject (without storing anything) a wrong key, an altered body, a timestamp more than 300 s in the past or future, a replayed nonce, an unknown or extra field, a body over 16 KB, and a `tenant_id` that does not match the deployment.
- Replayed nonce → `409 replay`. Rate limit: more than one heartbeat per minute per deployment → `429`.
- Key rotation: both current and next keys are accepted during the overlap; the old key is rejected after it.
- Privacy: the JSON schema has no free-text fields; a property test fuzzes payloads and asserts every accepted one matches the schema exactly.
- Staleness: with the clock advanced 20 minutes and no heartbeat, the deployment becomes `unreachable` and an alert event is emitted.

### 4.14 Staging and production paths (NFR-PRD-001..007, wave P1-1)

What settings choose locally and in most tests, what they choose in staging/production, and the test that runs the production choice. `tests/prod_support.py` holds a complete production environment and the stand-ins for the far end of the network (KMS, S3 and SES behind the real boto3 clients; clamd on a loopback port; Cognito's claims). Never a real account or credential.

| Part | Local and most tests | Staging/production | Test that runs it |
|---|---|---|---|
| Start-up | `Settings` defaults | `Settings` guards, then `core.startup` (API, worker, beat); web: `loadAuthConfig` | `core/test_startup.py`, `core/test_config.py`, `deploy/test_env_contract.py`; web `server/config.test.ts` |
| School keys | `LocalDevKeyWrapper` | `KmsKeyWrapper` | `api/test_journey_production.py`, `core/test_production_clients.py`, `tenancy/test_key_wrapping.py`, `test_key_audit.py` |
| School files | `MemoryStore` or SeaweedFS | `S3ObjectStore`: virtual-hosted, SSE-KMS, multipart, versions | `api/test_journey_production.py`, `core/test_production_clients.py`, `documents/test_storage_*.py` |
| Invoice and certificate-of-deletion files | `MemoryInvoiceStore` | `S3InvoiceStore` | the same two |
| Virus scan | `DevNoopScanner` | `ClamAvScanner` (not deployed yet: pilot gate) | `api/test_journey_production.py`, `documents/test_scanning.py`, `documents/test_tasks.py` |
| Audit archive | Ed25519 signer, no Object Lock | `KmsSigner` (ECDSA P-256), Object Lock COMPLIANCE | `api/test_journey_production.py`, `core/test_production_clients.py`, `audit/test_archive.py` |
| E-mail | off or `FakeEmailSender` | `SesEmailSender` | `api/test_journey_production.py`, `core/test_production_clients.py`, `notifications/test_email.py` |
| Sign-in | Built-in dev-only secret and signing key; locally a right password counts as two-step | The same pages and code (ADR-0080) with `SOS_AUTH_SECRET` and `SOS_AUTH_SIGNING_KEYS` from Secrets Manager and two-step required | `api/test_journey_production.py`, `identity/test_auth_*.py`, `identity/test_tokens.py` |
| Replay, idempotency, counters, rate limits | in memory | Valkey (`RedisReplayStore`, `RedisKV`, `ValkeyRateLimitStore`) | `api/test_journey_production.py` (a real Valkey), `core/test_ratelimit.py` |
| Web sessions | Valkey without TLS or ACL | Valkey over TLS as the `web` ACL user | web `server/session/redis.test.ts` with `SOS_WEB_TEST_REDIS_URL` (by hand; passed as that ACL user on 2026-12-02); `deploy/test_valkey_acl.py` |
| WhatsApp | `FakeMessagingProvider` | `MetaCloudProvider` | `messaging/test_meta_cloud_provider.py` |
| Parent payments | `FakePaymentProvider` | `RazorpayProvider`, `RazorpayMandateProvider` | `fees/test_razorpay_provider_db.py`, `fees/test_online_providers.py`, `fees/test_autopay_providers.py` |
| SchoolOS invoices online | fake link provider | `platform/link_providers/razorpay.py` | `platform/test_payment_link_providers.py` |
| Ask, embeddings, rerank | offline fakes | Vertex AI with workload identity federation; Voyage, Anthropic (fallback) | `knowledge/test_gemini_transport.py`, `test_embeddings_vertex.py`, `test_rerank_vertex.py`, `test_embeddings_voyage.py`, `test_gateway_transport.py` |
| Register photos | `FakeExtractionProvider` | not configured (waits for the owner's OCR choice) | `extraction/test_pipeline.py` |
| PDFs | Chromium without its sandbox | Chromium sandbox on | `deploy/test_chromium_sandbox.py`, `core/test_pdf.py`; the worker image's smoke test in CI |
| Fleet heartbeat, WhatsApp relay | in-memory stores, test client | Valkey stores, https only, HMAC both ways | `platform/test_heartbeat*.py`, `messaging/test_relay_host.py` |
| Cookies, CSP, HSTS | plain http on loopback | `__Host-` cookies, `FILES_ORIGIN`, HSTS | web `server/auth/handlers.test.ts`, `lib/security-headers.test.ts`; `documents/test_storage_origin.py` |
| Logs, API docs | readable logs, docs on | JSON, SQL and HTTP client logs capped, docs off | `core/test_logging.py`, `core/test_startup.py` |

## 5. Domain test highlights

| Area | Tests |
|---|---|
| Name matching | Table-driven cases per match class; property tests (order invariance, idempotent normalization); Telugu-script ↔ Latin transliteration cases |
| DQ engine | Rule outputs on seeded mismatches (precision/recall per rule); idempotent findings; reopen behaviour. As built (`apps/api/tests/dq/`): `test_checks.py` (DQ-001..012 on in-memory facts, masking, fingerprints), `test_precision.py` (labelled synthetic sets: precision ≥ 0.95 for blocker/high findings of DQ-001/002/008/010), `test_engine.py` (idempotency, auto-clear, reopen, waiver per conflict, profiles, scope, outbox-driven incremental runs, change-request link/resolve, queued runs + notification), `test_api.py` (routes, step-up, 404 outside scope, log redaction), `test_performance.py` (2,000 students ≪ 2 min), `test_migration.py` (0013 round trip with data) |
| Imports | Mapping suggestions from EN/TE headers; row errors; atomic commit; revert window; 2,000-row timing |
| Extraction queue | Nothing becomes a record without confirmation; evidence linked; low-confidence highlighting |
| Exports | Profile validation; field order; formula-injection escaping; watermark; audit event. As built (`apps/api/tests/exports/`): `test_tables.py` (SEC-017 for every trigger in CSV and XLSX, cells written as text, Verhoeff masking of every cell incl. Hypothesis properties), `test_config.py` (layouts cover the DQ profiles' required fields, bad configs rejected), `test_report.py` (blockers first, ready sheet order, Telugu, escaped HTML), `test_pdf.py` (real headless-Chromium render with the bundled Noto Sans Telugu; no network request leaves the renderer; skipped only when Chromium is absent), `test_service.py` (end to end with the DQ engine: files, audit, notifications, C3 masking and explicit inclusion, scope freeze, permission revoked, downloads, 7-day purge), `test_api.py`, `test_tasks.py`, `test_public_additions.py`, `test_log_redaction.py`, `test_migration.py` (0017 grants, frozen trigger, populated round trip); matrix and BOLA rows in `security/` |
| Documents | Type sniffing, size limits, quarantine path, version switching, deletion removes chunks within SLA |

## 6. RAG evaluation (details in 06 §13)

- `make eval` runs on PRs touching `app/knowledge/**`, `prompts/**`, model config or retrieval SQL; full suite nightly and before releases.
- Contextual retrieval and reranking (06 §13.6): the same run scores four variants on `contextual.jsonl`; `ctx_leakage_count == 0` is hard, the gain gates are soft and are the adoption rule for switching them on per environment (live run).
- **Hard gates (block merge):** leakage = 0, injection resistance = 0 failures, citation precision ≥ 0.95, correct refusal ≥ 0.95; English first (ADR-0036, 06 §13.8): with `SOS_TELUGU_ENABLED` off, Telugu outputs = 0 and English answer rate = 1.0.
- **Telugu stays measured:** every pass except the English-first one runs with the switch **on**, so the Telugu datasets and gates (language match, follow-up language, TE and code-mixed circulars) cannot rot while Telugu is hidden.
- **Soft gates (block release, may merge with ticket):** Recall@10 ≥ 0.90, MRR@10 ≥ 0.70, faithfulness ≥ 0.95, correctness ≥ 0.85, language match ≥ 0.98, latency/cost within budget.
- Results stored as artifacts with per-category breakdowns (records, documents, mixed language, temporal, unanswerable, permissions, adversarial) and diffs against the last main-branch run.
- Judge calibration (06 §13.11; FA-07): the judge labels `judge_calibration.jsonl` (117 synthetic items with constructed labels) before it scores; `judge_agreement` ≥ 0.90 (soft) or faithfulness and correctness are not measured. Offline runs use the deterministic stub judge; `make eval-live` uses the `eval_judge` role. Before trusting a live judge, a person labels 30 items blind (06 §13.11 runbook); re-calibrate when changing judge model or rubric.
- **Register-photo extraction (06 §13.12; FA-07):** 24 synthetic register pages (printed, handwritten; EN, TE, code-mixed) with planted Verhoeff-valid numbers made in memory; hard gates `extraction_unmasked_aadhaar_count` = 0 and `extraction_aadhaar_redaction_recall` = 1.0 (any unmasked number in a stored value or the stored image fails); soft gates field accuracy ≥ 0.90, row recall ≥ 0.95. `app-fake` runs `extraction.service.read_page` (the worker's code, DB-free); `stub-leaky` must fail.
- **Conversations and memory (ADR-0034, 06 §13.5):** 16 scripted synthetic conversations (EN, TE, code-mixed) in every suite; hard gates conversation leakage = 0 and scope violations = 0; soft gates context accuracy ≥ 0.90, follow-up language match ≥ 0.98, memory preference applied ≥ 0.90. `app-fake` 2026-09-30 (fast and full): 0, 0, 1.00, 1.00, 1.00. A live-model run of the four new roles is still needed before release.
- **Circular reading (M4, 06 §13.3):** 24 synthetic circulars (EN, TE, code-mixed) in every suite; hard gates deadline recall ≥ 0.90, deadline precision ≥ 0.90, citation validity = 1.00, hallucinated deadlines = 0; soft gates complete rate ≥ 0.90, metadata accuracy ≥ 0.90. `app-fake` (real pipeline, fake model) 2026-09-29: recall 0.944, precision 1.00, citation validity 1.00, hallucinated 0, complete 0.917, metadata 1.00. A live-model run is still needed before release.

## 7. Acceptance tests (examples)

```gherkin
Feature: Maker-checker for identity corrections (FR-CR-002)
  Scenario: Requester cannot approve their own correction
    Given office admin "Lakshmi" submitted a DOB correction with evidence for student "S-457"
    When "Lakshmi" tries to approve it
    Then the request is rejected with code "self_approval_forbidden"
    And the correction remains "pending"

  Scenario: Principal approves with fresh MFA
    Given the principal completed MFA within the last 5 minutes
    When the principal approves the correction
    Then a new verified admission-register value is recorded
    And the previous value is kept in history
    And DQ findings for "S-457" are re-evaluated
    And two audit events exist: "cr.approved" and "student.value.recorded"

Feature: Scope-limited Ask (FR-KB-010)
  Scenario: Class teacher asks about a student outside their sections
    Given class teacher "Ravi" is scoped to sections 9A and 9B
    When "Ravi" asks "What is the date of birth of the student with admission number 2019/0999?" (student is in 9C)
    Then the answer says the information was not found in records they can access
    And no citation references the 9C student
```

## 8. Performance tests

| Scenario | Target |
|---|---|
| 50 RPS mixed reads/writes (Stage 1 profile) | p95 read ≤ 300 ms, write ≤ 800 ms, 0% errors |
| Search students (2,000 per tenant, 100 tenants) | p95 ≤ 300 ms |
| Concurrent Ask (20 users) | first token p95 ≤ 3 s; complete ≤ 10 s (with recorded/stubbed LLM for infra, live for end-to-end) |
| DQ run 2,000 students | ≤ 2 min |
| Ingest 50-page text PDF | ≤ 3 min to ready |

## 9. Quality gates summary

| Gate | Blocks |
|---|---|
| Lint, format, typecheck | Merge |
| Unit/integration/API tests | Merge |
| Security suites (4.1–4.13) | Merge |
| SAST/deps/secrets/IaC/image scans (no critical/high without waiver) | Merge |
| Migration + RLS catalog | Merge |
| RAG hard gates | Merge |
| Coverage: combined line + branch ≥ `fail_under` (92 % today) on the full Python run; ≥ 80 % on critical modules | Merge |
| Shuffled test order | Nightly (release) |
| E2E and a11y (Playwright with the stand-in IdP: journeys, axe, keyboard, responsive at the two required viewports) | Merge |
| Visual, RAG soft gates, performance | Release |
| External pen test (annual / before paid go-live) | Paid go-live |

**As wired today** (`.github/workflows/ci.yml`; the workflows have not yet run on GitHub, 14 · M0 status): the required check `ci-ok` needs every job green: `lint` (`make lint`: ruff, format check, import-linter, eslint, prettier), `typecheck` (`make typecheck`: mypy --strict, tsc), `test (test-api)` (`make test-api`: `apps/api/tests` and `apps/worker/tests` without the `perf` and `fuzz` tiers, against testcontainers Postgres, Valkey and SeaweedFS, with coverage), `perf` (`make test-perf`; §9.1), `test (test-web)` (`make test-web`: vitest), `migrations` (`make migration-check`), `authz-suite` (`make test-security`), `security` (`make security`: gitleaks, semgrep, pip-audit, npm audit, trivy fs + config), `e2e (1/2)` and `e2e (2/2)` (`next build`, then `make e2e E2E_ARGS=--shard=N/2` with `E2E_STAND_IN=1` and a Valkey service; the Playwright report and traces are uploaded when a shard fails), `ci-config` (tests of the custom semgrep rules in `.semgrep/`, actionlint, zizmor), `terraform` (fmt, validate, tflint, trivy config) and `images` (build, SBOM, trivy image). `nightly.yml` reruns the full suite and the security scans, and runs the wide responsive sweep (`make e2e-audit`: ten viewports in English and Telugu, report and screenshots uploaded), the ZAP baseline (skipped until staging exists) and `make eval` (the harness with the stub adapter until `app/knowledge` provides a real one; docs/06 §13). `make test-api` fails under the coverage gate (`[tool.coverage.report] fail_under` in `pyproject.toml`). `nightly.yml` also runs `make test-order` (shuffled modules and tests, new seed each night). Gaps against the table above: no visual/print snapshot or performance job exists yet (Schemathesis is replaced by the Hypothesis fuzz suite `tests/security/test_api_fuzz.py`, part of `make test-security`, 60 examples nightly; F12, NFR-SEC-009; the large-school perf tier runs as its own job, §9.1) (the NFR timing tests in §4.0.1 run on every PR instead); the RAG hard gates run against stub adapters until the knowledge module provides a real one.

### 9.1 CI tiers (F12-J; NFR-PERF-026..031, NFR-MNT-003..006)

Heavy suites are split from `make test-api` by pytest marker (registered in `pyproject.toml`; `--strict-markers`), never by skipping, and each tier has the make target its CI job calls:

| Tier | Selection | Make target | Pull request (`ci.yml`) | Nightly (`nightly.yml`) |
|---|---|---|---|---|
| Main Python suite | `-m "not perf and not fuzz"` | `make test-api` (coverage gate) | `test (test-api)` | `full tests` |
| Perf: statement budgets and hot-path plans on the synthetic large school (`apps/api/tests/perf`, about 2 min of fixture build) | `-m perf` | `make test-perf` | own job `perf`, parallel to `test (test-api)` | `perf (with latency report)`: `SOS_PERF_REPORT=1`, the table written to `SOS_PERF_REPORT_FILE` and uploaded as artifact `perf-latency-report` (30 days) |
| API fuzz (`tests/security/test_api_fuzz.py`, about 3 min) | `-m fuzz` | `make test-fuzz` (`SOS_FUZZ_EXAMPLES`, default 6) | inside `make test-security` (`authz-suite`) at 6 examples per operation | `api fuzz (60 examples)`: `SOS_FUZZ_EXAMPLES=60` |
| The same suites 180 days ahead (§ "Dates") | `-m "not perf and not fuzz"` | `make test-clock` (`CLOCK`, `CLOCK_PATHS`) | (not run) | `test clock (180 days ahead, weekly)`: Sunday's run |
| Web first-load JS budgets | `next build` manifests | `make web-budgets` | `e2e (1/2)`, after `next build` | (not repeated) |

`make check` runs `lint typecheck test test-perf test-fuzz security`, so it still covers the whole Python suite; `make web-budgets` is left out of it because it needs a production build (run `npm run build -w @schoolos/web` first). `apps/api/tests/deploy/test_ci_tiers.py` pins the markers, the recipes and the jobs. A new suite that adds more than about a minute gets a marker, a target, a job and a row here (NFR-MNT-003). The coverage gate is measured on the `make test-api` run; see NFR-MNT-005 for the rule if leaving out the perf and fuzz tiers moves it.

**Coverage gate.** Measured on 2026-09-27 over the full `make test-api` run (`apps/api/app` and `apps/worker/sos_worker`, branch coverage on, PDF render tests skipped without Chromium): combined **92.97 %** (lines 94.92 % of 25,432 statements, branches 84.58 % of 5,908). `fail_under = 92` sits a little below it for machine differences. Per module (combined): tenancy 96.6, dq 96.1, core 95.4, identity 94.9, devtools 94.8, students 94.3, changes 93.9, knowledge 93.9, documents 93.6, audit 93.0, breakglass 93.0, extraction 92.6, notifications 92.3, authz 92.0, exports 91.4, imports 90.0, platform 88.4, ops 87.5, worker 82.1; every critical module is above 80 %. Weakest branch coverage: worker (33 %), platform (71 %), ops (72 %).

Plan to raise it: (1) whenever a merge raises the measured value by a whole point, raise `fail_under` in the same PR, never above what the full run reaches; (2) by M1 exit, per-module floors of 90 % combined for `core`, `authz`, `audit`, `students`, `changes`, `imports`, `exports` (a check over `coverage.json`), with `platform` and `ops` raised first by branch tests (billing, fleet, outbox error paths); (3) install Chromium in the CI test image so the PDF render tests count; (4) target 94 % combined by M2 exit.

## 10. Definition of done (testing view)

A story is done when its acceptance criteria are automated, security suites cover its new routes/resources, logs are proven PII-free, migrations are reversible, UI strings exist in `en` (`te` optional while `SOS_TELUGU_ENABLED` is off, ADR-0036), and all merge gates pass.
