# 04 · System Architecture

| Field | Value |
|---|---|
| Version | 0.5 · 2026-10-04 |
| Style | Modular monolith + async workers, multi-tenant (pool model with RLS); managed SaaS in a shared tier and a dedicated tier |
| Related | ADR-0001..0017, 05-Data model, 06-RAG, 07-Security, 10-Infrastructure, 16-Platform admin panel |
| Changes | 0.6 (2026-11-01, wave R3-2F): R3 modules as built (R3-1A..D, 2026-10-21): rows for `privacy` and `disclosure`, the portal calendar in `dq` and SchoolOS incidents in `platform`; R3 beat jobs (§6). The R2 modules (`fees`, `messaging`, `public`, `apaar`) still have no row here; their dependencies are pinned by import-linter. 0.5: §4 module rows checked against the code's imports (dependencies as built; rows for `extraction`, `breakglass`, `devtools`; duplicate `circulars` row removed; tenancy AI answer allowance, platform invoice payments list/reversal and ended announcements read-only). 0.4: modules `academics` and `insights` (M5) and their scheduled jobs. 0.3: `platform` dependencies as built (§4); tenancy provisioning functions; local stack table matches `docker-compose.yml` (§17). 0.2: deployment tiers and control plane (§16), local and CI stack (§17), `platform` module (§4), `set_config` tenant context (§5), Valkey replaces Redis (§3, §10, §12, §14), dedicated tier replaces the silo escape hatch (§9), flags moved to `platform.feature_flags` (§13), ADR index (§15). 0.1: baseline |

---

## 1. Architecture principles

1. **Boring core, sharp edges.** Proven components (Postgres, S3, Valkey, FastAPI, Next.js). Innovation lives in domain logic (per-source records, AP naming, grounded AI), not infrastructure.
2. **One database of record.** PostgreSQL holds relational data, full-text indexes and vectors. Fewer moving parts means fewer security boundaries and simpler backups (ADR-0002).
3. **Isolation in depth.** Tenant isolation at DB (RLS), service (scoped repositories), retrieval (SQL filters) and prompt (only permitted data reaches the LLM).
4. **Seams for scale.** Stateless services, queue-based work, provider interfaces, and module boundaries that can become services later only if needed.
5. **Human in the loop for official data.** AI suggests; people confirm.
6. **Everything observable and auditable.** Traces for engineers, audit events for schools.

## 2. System context (C4 level 1)

```mermaid
flowchart LR
  staff[School staff<br/>office, principal, teachers] -->|HTTPS| sos[SchoolOS<br/>shared tier or dedicated host]
  operator[Platform operator team] -->|HTTPS + MFA<br/>admin host| cp[SchoolOS control plane<br/>in shared deployment]
  sos -. heartbeat from dedicated hosts .-> cp
  sos -->|OIDC| idp[Identity provider<br/>Cognito reference]
  sos -->|Vertex AI generateContent<br/>asia-south1| llm[Google Gemini on Vertex AI]
  sos -->|Embeddings API| emb[Embeddings provider]
  sos -->|OCR/extraction| ocr[OCR provider]
  agent[Edge agent on office PC<br/>M6] -->|HTTPS outbound| sos
  tally[TallyPrime<br/>office PC] -->|XML over HTTP localhost| agent
  staff -. manual submission .-> portals[Govt/board portals<br/>UDISE+, CAREERS, ...]
```

SchoolOS never logs into government portals. It produces checked data and formatted sheets; staff submit. The edge agent (M6, built behind flag; ADR Proposed, ADR-0032) only sends `Export` requests to Tally on `localhost` and calls SchoolOS outbound over HTTPS with HMAC-signed requests (07 §3 TB9); SchoolOS never connects to the office PC. Operators use the control plane (§16); it has no access to school data.

## 3. Containers (C4 level 2)

```mermaid
flowchart TB
  subgraph Browser
    ui[Next.js UI]
  end
  subgraph aws["AWS ap-south-1"]
    waf[AWS WAF] --> alb[Application Load Balancer]
    alb --> web[web: Next.js server + BFF]
    web -->|internal HTTP, service token + user context| api[api: FastAPI]
    api --> pg[(RDS PostgreSQL<br/>pgvector, pg_trgm)]
    api --> redis[(Valkey: queue, rate limits, cache)]
    api --> s3[(S3: documents, exports, audit archive)]
    worker[worker: Celery<br/>ingestion, OCR, embeddings, DQ, exports, PDF] --> pg
    worker --> redis
    worker --> s3
    beat[scheduler: Celery beat] --> redis
    api --> kms[KMS]
    worker --> kms
    api --> sm[Secrets Manager]
  end
  ui --> waf
  api --> gw{{LLM gateway module}}
  worker --> gw
  gw --> llm[(Vertex AI Gemini, asia-south1)]
  worker --> emb[(Embeddings API)]
  worker --> ocr[(OCR API)]
```

| Container | Responsibility | Scales by |
|---|---|---|
| `web` | UI rendering, BFF (session cookie ↔ tokens), i18n, streaming proxy for Ask | CPU / requests |
| `api` | REST API, authz, business logic, transactions, audit | requests (stateless) |
| `worker` | Ingestion, OCR/extraction, embeddings, DQ batch runs, exports, PDF rendering, audit verification | queue depth per queue |
| `beat` | Scheduled jobs (audit chain verification, retention purges, budget resets; in the shared tier also invoice runs, usage collection and heartbeat staleness checks) | single instance |
| PostgreSQL | System of record, FTS, vectors, RLS | vertical → replicas → partitions |
| Valkey (ElastiCache; Redis protocol) | Celery broker/results, rate limiting, sessions, short-lived caches | vertical; cluster at Stage 2 |
| S3 | Files, derived artifacts, exports, audit archive (Object Lock) | managed |

## 4. Backend modules (bounded contexts)

| Module | Owns | Public service functions (examples) | May depend on |
|---|---|---|---|
| `core` | config, DB/session/tenant context, errors, logging, redaction, crypto helpers | `tenant_session()`, `redact()`, `encrypt_field()` | — |
| `identity` | users, OIDC, sessions, operator principals, BFF service tokens | `get_current_user()`, `revoke_sessions()` | core, authz, audit, tenancy (via service) |
| `authz` | roles, permissions, scopes, policy, break-glass guard | `require()`, `require_any()`, `scope_filter()`, `can()` | core, identity, audit (break-glass guard) |
| `audit` | audit events, chain verification, audit viewer and export routes | `record()`, `verify_chain()` | core; authz, identity (its routes only) |
| `tenancy` | tenants, years, classes, sections, enrolments, settings, tenant keys, the AI answer allowance set from the school's AI answer bundle (ADR-0038) | `register_tenant()` / `set_tenant_status()` (wrappers over the definer functions), `initialise_tenant()` (keys + post-provision hooks), `set_ai_answer_allowance()`, `ai_answer_allowance()` | core, authz, audit, identity, students (school data counts and key rotation, via service) |
| `students` | students, guardians, attribute values, canonical view | `get_profile()`, `record_value()`, `search()` | core, authz, audit, identity, tenancy, ops (via service) |
| `imports` | spreadsheet import batches, mappings, validation, commit and 24-hour revert, staged sheet with encrypted cell edits (`imports.cells`; editable until commit, then read-only: invariant 6) and its CSV/XLSX download (FR-IMP-008/009) | `create_import()`, `request_validation()`, `request_commit()`, `revert()`, `get_sheet()`, `edit_row()`, `export_sheet()` | core, authz, audit, identity, tenancy, students, documents, notifications, ops (via service) |
| `extraction` | register-photo extraction batches and the human verification queue (provider interface, Aadhaar masking; US-402, FR-IMP-020..024) | `create_batch()`, `process_batch()`, `confirm_item()`, `reject_item()` | core, authz, audit, tenancy, students, documents, notifications, ops (via service); `devtools` only for the local fake provider's synthetic names |
| `dq` | rules, name matching, findings | `run_checks()`, `resolve()` | core, authz, audit, identity, tenancy, students, changes, notifications, ops (via service) |
| `changes` | change requests | `submit()`, `approve()` | core, authz, audit, identity, tenancy, students, documents, notifications, ops (via service); never `dq` (`dq` calls `changes`) |
| `documents` | files, versions, ACLs, scanning; XLSX/CSV sheets read on request (`documents.sheets`, readers in `core.spreadsheet`), edits saved only as a new version through the normal scan and ingest path, downloads (FR-DOC-009..011) | `create_upload()`, `get_download_url()`, `get_sheet()`, `save_sheet_version()`, `export_sheet()` | core, authz, audit, identity, tenancy, notifications, ops (via service) |
| `knowledge` | ingestion, chunks, embeddings, retrieval, tools, gateway, evals | `ask()`, `ingest()` | core, authz, audit, identity, tenancy, documents, students, dq, changes, ops, tally (fees tool) (via service) |
| `exports` | export profiles, report generation | `generate()` | core, authz, audit, identity, tenancy, students, dq, documents, notifications, ops (via service) |
| `certificates` | certificate requests, serial numbers, TC/certificate registers, print views, certificate PDFs (M3; 05 §5.7) | `request_certificate()`, `approve()`, `render_pdf()`, `export_records()` | core, authz, audit, identity, students, dq, documents, tenancy, notifications, ops (via service) |
| `academics` | attendance marks, exams and marks per subject, register/marks sheet previews (M5; 05 §5.8) | `record_attendance()`, `attendance_month()`, `record_marks()`, `attendance_history()`, `exam_results()` | core, authz, audit, students, tenancy, documents, ops (via service); never `insights` |
| `insights` | early-warning rules engine (pure, no AI), flags, owners and action log, behaviour notes (C3), student timeline, reminders, retention (M5; 05 §5.8, 08 §4) | `evaluate()`, `list_flags()`, `add_action()`, `close_flag()`, `timeline()`, `purge_expired()` | core, authz, audit, students, tenancy, academics, certificates (timeline only), identity, notifications, ops (via service); never `knowledge` (import-linter) |
| `tally` | Tally read connector (M6; behind flag; ADR Proposed, ADR-0032): enrolment codes, edge-agent devices and their signed requests (`agent_auth.py`), ledger groups, synced party ledgers, person-made ledger ↔ student links, fee dues; the `/api/v1/edge/tally/*` routes (05 §7.4) | `create_enrolment_code()`, `enrol()`, `accept_sync()`, `link_party()`, `list_dues()`, `student_fee_dues()`, `fee_summary()`, `notify_silent_devices()`, `export_records()` | core, authz, audit, identity, tenancy, students, notifications (via service); `knowledge.tools.fees` reads it through `tally.service` |
| `circulars` | circular readings and deadline suggestions (storage and workflow; the AI call is `knowledge`'s), tasks and reminders, parent notices and their PDF/PNG (M4, 05 §6.3) | `on_version_indexed()`, `run_reading()`, `confirm_suggestion()`, `create_task()`, `send_reminders()`, `create_notice()`, `run_notice_draft()`, `render_notice()` | core, authz, audit, identity, tenancy, documents, knowledge, notifications, ops (via service) |
| `notifications` | in-app notifications, templates; email (provider interface: fake, Amazon SES) | `notify()`, `request_email()` | core, authz, audit, identity, tenancy, ops (via service) |
| `admin` | tenant admin, retention, full export | `export_tenant()` | all services (read) |
| `ops` | job runs, outbox, idempotency keys, break-glass grants (tenant-side) | `grant_break_glass()`, `claim_outbox()` | core, authz, audit, tenancy |
| `breakglass` | break-glass support access, school side: pulls operator requests into `ops.break_glass_grants`, approve (step-up), deny, revoke, expiry sweep, outcome report (US-103, FR-OPS-004, SEC-021) | `sync_school()`, `approve()`, `deny()`, `revoke()`, `sweep_school()`, `report_outcomes()` | core, authz, audit, identity, tenancy, notifications, `platform.service` (the sanctioned bridge; absent from the tenant-side import-linter contract) |
| `platform` | control plane: operators, school registry and provisioning, plans, subscriptions, billing accounts, invoices, payments (record, list per invoice, reverse with a reason; FR-PLT-018), usage, fleet/deployments and heartbeat, feature flags, announcements (read-only once ended; FR-PLT-026), support tickets, platform audit viewer (ADR-0017; 16) | `current_subscription()`, `invite_school_owner()`, `open_ticket_from_tenant()`, `is_flag_enabled()` | core, audit, authz, identity (operator principal, service-token replay store), ops (idempotency keys), `tenancy.service` (provisioning/lifecycle, usage counts and board codes; ADR-0020, ADR-0057); tenant rows only through allowlisted definer functions (ADR-0013, Amendment A10); never `exports` (PDFs through `core.pdf`) |
| `privacy` | (R3-1A/B, ADR-0048..0050) notices and notice records, data-principal requests and grievances (events, counters, letters), access reports (export kind `subject_report`) and erasure plans through the contributor and eraser registry `subjects.yaml`, record classes (`record_classes.yaml`), nominations; consents for optional purposes (`consents_*.py`, export kind `consent_forms`); the school's breach register with duties, clocks, reminders and drafts (`breach_*.py`) and the pull of SchoolOS incident notices (`breach_sync.py`) | `consent_state()`, `record_withdrawal_from_request()`, `contributors()`, `subject_report` contributors in each module | core, authz, audit, identity, tenancy, students, apaar, changes, circulars, documents, exports, messaging, notifications (via service); `platform.service` only for the incident pull (break-glass pattern, pinned in `tests/platform/test_boundaries.py`); every module with personal data contributes through its own `service.py` |
| `brief` | (FA-05, FR-BRF-001..015) weekly management brief for the owner and principal: school-level counts only (readiness, findings, corrections waiting, certificates issued, portal deadlines, fee totals, AI answers), small cells hidden, stored weekly by the Monday job `brief.build_weekly`, in-app notice and opt-in e-mail through `notifications`; no insights, no AI text | `build_week()`, `latest()`, `subject_report` / `erase_for_subject` (members' delivery choice) | core, authz, audit, tenancy, dq, changes, certificates, fees, knowledge, notifications (via service); import-linter forbids `insights` and `knowledge.gateway` |
| `disclosure` | (R3-1C, ADR-0051) CBSE Appendix IX format file, draft, frozen snapshots, withdraw, link rotation, HTML and PDF files; the public routes `/api/v1/public/disclosure/*` live in its `public_router` so `public` does not import it | `put_draft()`, `publish()`, `withdraw()`, `rotate_link()` | core, authz, audit, identity, tenancy, documents, fees, ops, public (handles) (via service) |
| `admissions` | (ADR-0061, FR-ENQ-001..040) admissions desk: the staff-entered enquiry register of prospective families (guardian name and phone encrypted, phone blind index), follow-ups and reminders, stage pipeline, duplicate and sibling suggestions, the WhatsApp appointment confirmation (outbox consumer `admissions.send_confirmation`), admit, reports, retention (`admissions.purge_closed`), access report and erasure; switched on per school (`admissions_enabled`) | `create()`, `search()`, `move_stage()`, `log_call()`, `admit()`, `report()`, `subject_report()`, `erase_for_subject()` | core, authz, audit, identity, tenancy, students (create student, guardians, phone index, admission number), fees (`collect_admission_fee`), dq (`name_match_class`), messaging (`queue_message`, `deliver`), notifications, ops (via service) |
| `hpc` | (ADR-0066, FR-HPC-001..040) holistic progress cards for Classes I-VIII: versioned PARAKH-shaped format files (`verified: false`), format per class, the entry grid (teacher, self, peer, parent, about me; keyed in by staff from paper, no peer named), frozen cards per section and term with attendance, principal approval, A4 print views and PDFs on the `pdf` queue (`hpc.render_card`), access report; switched on per school (`hpc_enabled`); never read by insights, brief, knowledge, dq or exports (import-linter) | `set_class_format()`, `entries()`, `save_entries()`, `generate()`, `approve()`, `subject_report()`, `export_records()` | core, authz, audit, tenancy, students (roster), academics (`attendance_summary`), documents (generated documents), ops (outbox) (via service) |
| `staff` | (ADR-0067, FR-STF-001..040) the staff register: people with and without a login, UDISE+ teacher fields (`verified: false`), encrypted phone, optional membership link; verification status (C3, never content) with re-verification reminders (`staff.verification_reminders`) and retention (`staff.purge_verifications`); trainings with attendance ticks; switched on per school (`staff_register_enabled`); counts only leave the module; never read by knowledge, insights, brief, public or messaging (import-linter) | `register()`, `add_member()`, `record_verification()`, `safety_overview()`, `record_training()`, `staff_counts()`, `wellbeing_trainings_since()`, `policy_briefed_counts()`, `subject_report()`, `export_records()` | core, authz, audit, tenancy, identity (members), documents (evidence), notifications, students (crypto, phone format) (via service) |
| `devtools` | synthetic data generator and seeders (`make seed-synthetic`; refuses outside `SOS_ENV=local\|ci`) | `seed_synthetic` entry point | core, authz, audit, identity, tenancy, students, documents, dq, platform (seeding only) |

**R3 additions inside existing modules (built 2026-10-21):** `dq` owns the portal calendar and readiness reminders (`calendar.py`, `calendar_service.py`, `portal_tasks.py`, `config/portal_calendar.yaml`; R3-1D, ADR-0053) and creates tasks through `circulars.service`; `platform` owns SchoolOS incident records (`incidents.py`; R3-1B, ADR-0050) with two-operator confirmation and never writes tenant tables (schools pull notices). Lead decision D48 (closed incidents locked, reopen needs two operators) is being implemented in R3-2F.

**F3 addition inside `dq` (FA-08, FR-DQ-049..060):** fix-owner letters (`fix_letters.py`, `fix_letter_page.py`, `fix_letter_api.py`, `config/fix_letters.yaml`): versioned templates (no AI) for the parent Aadhaar-update letter and the board registration correction letter, filled from the live readiness differences; prints audited `dq.fix_letter.printed`; "letters given" records the follow-up step through `dq.followups`. No new table. The UDISE+ letter to the MEO stays in `udise_corrections.py` (FO-02).

**Dependency rules (enforced by import-linter in CI):** modules use other modules only through `service.py` (each module's repository and models are private); `core` imports no feature module; feature modules do not form cycles, but the building blocks do call each other through their services (`authz` ↔ `identity`, `authz` ↔ `audit`, `identity` ↔ `tenancy`, `tenancy` ↔ `students`), which import-linter does not forbid; `knowledge.tools` call other modules' services under the caller's user context (never raw repositories). `platform` uses `core.db.platform_session()` (role `sos_platform`) for its own data and never imports tenant modules' repositories or models; as built it also calls `tenancy.service` for provisioning and lifecycle (and, in the daily usage collector, for the school's board codes only, ADR-0057) and opens `tenant_session()` for school-chain audit events, the school-side billing/announcement/support routes and the active-user count (ADR-0013 Amendment A10; pending product-owner confirmation, 14 · M0 status). import-linter forbids every tenant-side module from importing `platform`; the only tenant-side callers of `platform.service` are `breakglass` (the sanctioned bridge for operator support requests, left out of that contract on purpose) and `platform.tenant_api` itself (`devtools`, local and CI only, also seeds platform rows), and `platform` never imports `exports` (invoice PDFs go through `core.pdf`).

## 5. Request lifecycle

```
Browser → WAF → ALB → web (BFF)
  - session cookie (HttpOnly, Secure, SameSite=Lax) → server-side session in Valkey
  - attaches the user's access token (Authorization: Bearer), a 60 s signed service token
    (X-Service-Token) and a request ID; CSRF check on state-changing requests
→ api middleware chain
  1. request ID + trace context (OpenTelemetry)
  2. authenticate: verify the BFF service token (X-Service-Token) and the user JWT (issuer, audience —
     for Cognito client_id + token_use —, expiry, signature via JWKS cache; ADR-0018)
  3. resolve tenant: active membership for token subject; reject if suspended
     (except the owner's Plan & billing and full-export routes, 16 §5.5)
  4. rate limit: per user, per tenant, per route class (Valkey token bucket)
  5. authorize: route's require(permission, scope) → 403 on failure
  6. handler → service → repository inside core.db.tenant_session():
       BEGIN;
       SELECT set_config('app.tenant_id', :tenant_id, true), set_config('app.user_id', :user_id, true);
       ...   -- transaction-local, same effect as SET LOCAL, but with bound parameters
       COMMIT
  7. audit.record(...) in the same transaction for audited actions
  8. response (problem+json on errors; no internal details)
```

Signed-out browsers: every school console page needs a staff session and sends a visitor to staff sign-in (`/bff/auth/login?next=<path>`), except the bare school home `/`, which shows the public welcome page `/welcome` (no session; product overview and a "Sign in" link). Operator pages always go to operator sign-in (`apps/web/README.md`).

## 6. Asynchronous processing

- **Queues:** `ingest` (scan, extract, chunk), `embed`, `ocr`, `dq`, `exports`, `pdf`, `maintenance`. Separate queues prevent a large OCR batch from delaying exports.
- **Task contract:** every tenant task receives `tenant_id`, `actor_user_id`, `idempotency_key`, `correlation_id`; opens its own `tenant_session()`; is **idempotent** (safe to retry); records progress in `ops.job_runs` (`tenant_id NOT NULL`). Platform tasks (invoice runs, usage collection, fleet checks) use `platform_session()` and record progress in `platform.job_runs`.
- **Retries:** exponential backoff per task (3 to 10 attempts). There is no dead-letter queue: the record of the work is `ops.outbox`, and an event that nobody finished is relayed again (§6.1).
- **Suspended schools (audit 2026-10-05 A-12, BR-08):** every outbox consumer has the `ops.service.TenantTask` base, which checks the school before each delivery and each retry. While the school is `suspended` or `offboarding` the work is **held**: the same message is sent again after 10 minutes (`HOLD_COUNTDOWN_SECONDS`, below the broker visibility timeout) and runs once the school is active again; a `deleted` school's work is dropped. Exempt (`RUN_WHILE_SUSPENDED`): the owner's full data export (on the BR-08 allowlist), key-rotation re-encryption, the on-demand audit-chain check, file deletion and index removal/ACL refresh; none calls an OCR, LLM or email provider. Beat jobs: reminders, early-warning rules and Tally checks run for active schools only; retention purges, change-request expiry and the break-glass sweep (it ends grants and serves incident response) still run for suspended schools.
- **At-least-once delivery, effects once (audit 2026-10-17 L-05, L-14):** the dispatcher relays outbox events inside the transaction that claims them, so a broker refusal rolls the claim back and the batch is relayed again; with `acks_late` a consumer may therefore receive an event twice. Consumers with outside effects (`ops.service.DEDUPE_BY_EVENT`: emails, certificate, export and notice PDFs, circular readings and notice drafts, register-photo OCR, document scans, knowledge ingestion and conversation summaries, the full data export) run once per `event_id`: `TenantTask` takes a Valkey lease `sos:outbox-done:<task>:<event_id>` (2 h) before the body runs, marks it done for 7 days on success and frees it on failure, so a Celery retry still runs. Without Valkey the check fails open (the work runs).
- **Fairness:** per-tenant concurrency caps (Valkey semaphore) so one school's bulk upload cannot starve others.
- **A send to the whole school** (NFR-PERF-038, lead decision D110, PO to confirm) is queued inside the request that confirms it: `messaging.service.queue_messages` writes 2,500 messages and their audit events in about 50 statements and one transaction, then the outbox event wakes the sender (`messaging.send_due`; every minute `messaging.send_sweep`), which checks each message again and hands it to Meta. There is no expansion step in a worker.
- **Scheduling:** Celery beat for audit verification (daily), retention purges (daily), budget resets (monthly), stale verified-answer review (daily). M5 adds the daily early-warning evaluation, overdue-flag reminders and the notes/closed-flags purge (queue `maintenance`, `insights.*` beat entries in `sos_worker.celery_app`). R3 adds the privacy request due-date reminder (07:00 IST), the breach reminders and the minute-by-minute pull of SchoolOS incident notices (`privacy.breach_sweep`), and the portal-calendar reminders (`dq.send_portal_reminders`, 07:30 IST, queue `maintenance`). Wave F4 adds the overdue TC request reminder to holders of `certificate.approve` and `certificate.issue` (`certificates.tc_overdue_reminders`, 07:15 IST, queue `maintenance`; FR-CERT-045): the count of overdue requests in each recipient's own reach, once a day per recipient.

### 6.1 States that only a worker can end

Lead decision D110 (wave B1-2). For each: what ends it when the message is lost (Valkey restarted without its data), when the worker dies half way, and when the outside service is down for a day. Three nets, in this order:

1. **The same message again.** `acks_late` and `task_reject_on_worker_lost`: a dead worker's message goes back to the queue (at the latest after the 2 h visibility timeout). A broker that refuses rolls the relay back (L-05).
2. **The record (FR-OPS-030).** Every outbox consumer has the base `ops.service.TenantTask`, which stamps `ops.outbox.consumed_at` when the consumer returned. The sweep `ops.redeliver_unfinished` (every 5 minutes) relays again what was relayed and not finished: 30 minutes, 2, 8 and 32 hours after the last sign of life. This covers a lost message, a hard time limit and any unhandled error such as a database restart. After that `ops.outbox.undelivered` is logged as an error once: an operator looks at the event's consumer.
3. **A state of its own.** Work that is not an outbox event is found by its own sweep.

| State a person sees | Consumer or job | Message lost, or worker dead half way | Outside service down for a day |
|---|---|---|---|
| Import `parsing`, checking, `committing`, `reverting` | `imports.parse`, `.validate`, `.commit`, `.revert` | Relayed again; the batch status gates the work and each step is one transaction. The undo can also be asked for again after 30 minutes (FR-IMP-055) | Storage only: parse and check retry, then "failed" / back to the mapping with the reason; commit and undo go back with the reason |
| Register photos `queued`, `processing` | `extraction.process_batch` | Relayed again; pages already read are skipped | 5 retries, then the batch is `failed` with a notice; upload it again |
| Document "being checked" (scan) | `documents.scan` | Relayed again | 6 retries (about 30 minutes), then `failed` with the reason; upload it again |
| Document not yet in Ask; access change; removal of passages | `knowledge.ingest_version`, `.refresh_acl`, `.remove_document` | Relayed again; idempotent per version | 5 retries, then unfinished: relayed again for up to 42 hours. An access change itself is applied in the request (YK-01); the job rewrites the search filters |
| Circular "being read", notice draft, notice PDF | `circulars.read_version`, `.draft_notice`, `.render_notice` | Relayed again | `needs_review` / `failed` with "Try again" |
| Exports, print jobs, access reports, PTM and inspection packs, hall tickets (`queued`, `running`) | `exports.generate`, `exports.render` | Relayed again; `running` is resumed | 3 retries, then `failed`; ask again |
| Full data export | `admin.tenant_export` (also while suspended) | Relayed again | `failed`; ask again |
| Certificate, report card, progress card, receipt, fee certificate, disclosure PDF (`queued`) | `certificates.render`, `academics.render_report_card`, `hpc.render_card`, `fees.render_receipt`, `fees.render_tax_certificate`, `disclosure.render_files` | Relayed again; only a `queued` PDF is built | Storage only: 3 retries, then `failed` with "Try again" |
| Data check `queued`, `running`; re-checks after a change | `dq.execute_run`, `dq.run_incremental`, `dq.link_change_request`, `dq.unlink_change_request` | Relayed again | None is used |
| Online refund `approved`, `processing` | `fees.send_online_refund`, hourly `fees.payments_hourly` | Relayed again; the hourly job also asks again, with the refund id as the provider's reference | Asked every hour until it answers |
| Payment made, not yet on the account; link to cancel | `fees.process_payment_events` (also every minute), `fees.cancel_payment_links`, hourly and morning reconciliation | The inbox row stays and the sweep takes it | Reconciled when the provider is back |
| WhatsApp message `queued`, broadcast `sending`, inbox, templates | `messaging.send_sweep` and `.sweep_inbox` (every minute), `.sync_accounts` (hourly), and the outbox consumers that wake them | The row is the record; a claim lease ends by itself | 3 attempts, then `failed` with the reason; resend the notice. Confirmations to one number are sent once |
| E-mail of an invitation or notice | `notifications.send_email` | Relayed again unless it may have gone out (at most once, YM-06) | 6 retries, then unfinished: relayed again for up to 42 hours; the in-app notice is there at once and an invitation can be sent again |
| Deleted or discarded files | `documents.purge_objects`, `.discard_object`, `.discard_unused_object`, daily `documents.sweep_discarded_objects` | Relayed again; also while suspended | 8 retries, then unfinished: relayed again |
| Erasure, change requests, corrections, approvals | None: done in the request, in one transaction | Not possible | Not possible |
| Re-encryption after a key rotation | `maintenance.reencrypt_tenant` | Relayed again; continues from the recorded batch | KMS: as above |
| Audit-chain check on demand | `audit.verify_chain` | Relayed again; the nightly run covers every school | None is used |
| AI cost of a call the budget store refused | `knowledge.settle_spend` | Relayed again; once per reservation | 10 retries, then unfinished: relayed again |
| Early-warning rules after attendance or marks | `insights.evaluate_students`, daily `insights.evaluate_all` | Relayed again; the daily run covers everyone | None is used |
| School being set up; school being deleted | `platform.provisioning_runs` (operator's "Resume", lease), `offboarding.process` (every 10 minutes, lease), `offboarding.certify` | No queue message: the run's row and its lease are the record | The step fails with its code and is tried again |
| Invoice PDF, invoice run, billing e-mails, announcements, support answers, incident notices | Beat sweeps that look for what is not done yet | Found by the next run | Found by a later run |

Held work of a suspended school is not lost work: the sweep leaves it alone until the school is active (only `RUN_WHILE_SUSPENDED` consumers are relayed again). Known limit: if Valkey is lost while a school is suspended for more than 30 days, its held events are older than the outbox keeps them (D51); "Try again" or a new request is needed for what was pending.

## 7. Key flows

### 7.1 Excel import → validation → commit

```mermaid
sequenceDiagram
  participant U as Office admin
  participant W as web/BFF
  participant A as api
  participant Q as worker
  participant DB as Postgres
  participant S as S3
  U->>W: upload file + choose source
  W->>A: POST /imports (multipart)
  A->>S: store raw file (tenant prefix, SSE-KMS)
  A->>DB: create import_batch(status=uploaded)
  A->>Q: enqueue validate(batch)
  Q->>DB: parse rows, suggest mapping, validate, write import_rows with errors
  U->>W: review mapping + errors
  W->>A: POST /imports/{id}/commit
  A->>DB: one transaction: insert values (source) + audit event
  A->>Q: enqueue dq.run_checks(scope=batch)
```

### 7.2 Register photo extraction → human verification

```mermaid
sequenceDiagram
  participant U as Office admin
  participant A as api
  participant Q as worker
  participant O as OCR/extraction provider
  participant DB as Postgres
  U->>A: upload page photos
  A->>Q: enqueue extract(pages)
  Q->>O: image → structured rows + confidence
  Q->>Q: redact Aadhaar-like numbers (Verhoeff)
  Q->>DB: extraction_items(status=pending_review)
  U->>A: confirm/edit each row (image shown alongside)
  A->>DB: record values (source admission_register, evidence page image, verified) + audit
```

### 7.3 Document ingestion → searchable

```mermaid
sequenceDiagram
  participant A as api
  participant Q as worker
  participant S as S3
  participant E as Embeddings API
  participant DB as Postgres
  A->>S: store original
  A->>Q: enqueue ingest(doc_version)
  Q->>Q: malware scan → type detect → text layer or OCR
  Q->>Q: clean → language detect → structure-aware chunking
  Q->>Q: redact Aadhaar-like numbers
  Q->>E: embed chunks (batched)
  Q->>DB: upsert document_chunks (vector, tsvector, metadata, ACL copy)
  Q->>DB: document_version.status = ready
```

### 7.4 Ask the school

```mermaid
sequenceDiagram
  participant U as Staff
  participant W as web/BFF
  participant A as api (knowledge)
  participant G as LLM gateway
  participant DB as Postgres
  U->>W: question (EN/TE/mixed)
  W->>A: POST /knowledge/ask (SSE)
  A->>A: authz kb.ask, budget check, language detect
  A->>G: call answer model with tool definitions
  G-->>A: tool calls (e.g., find_students, search_documents)
  A->>DB: execute tools under user scope (RLS + scoped repositories)
  A->>G: tool results as numbered passages (max 3 tool rounds)
  G-->>A: streamed text + [n] passage markers mapped to citations
  A->>A: validate citations against retrieved sources, redact
  A-->>W: SSE tokens + citation events
  A->>DB: kb_queries log + audit event
```

### 7.5 Identity correction (maker-checker)

`office_admin` submits change request with evidence → `principal` receives notification → re-auth with MFA → approve → transaction: new verified value, supersede old, re-run DQ for student, audit both actions → printable correction memo.

## 8. Storage architecture

### 8.1 PostgreSQL layout
Schemas: `core` (tenancy, identity, authz), `sis` (students, guardians, attribute values, change requests, DQ), `kb` (documents, versions, chunks, queries, verified answers), `audit` (events), `ops` (tenant jobs, outbox, idempotency keys, break-glass), `platform` (control plane: operators, billing, fleet, flags, announcements, support, platform audit; no student data, no RLS, reachable only by `sos_platform`). One database per deployment; RLS on all tenant tables. Details: 05-Data model; `platform` DDL in 16 §7.

### 8.2 Object storage layout (S3, private, SSE-KMS, versioning on)

```
s3://sos-<env>-files/
  t/<tenant_id>/docs/<document_id>/v<version>/original.<ext>
  t/<tenant_id>/docs/<document_id>/v<version>/derived/text.json      # extracted text + layout
  t/<tenant_id>/docs/<document_id>/v<version>/derived/pages/<n>.png  # page renders for citations
  t/<tenant_id>/imports/<batch_id>/raw.<ext>
  t/<tenant_id>/exports/<export_id>/<file>                            # lifecycle: delete after 7 days
  t/<tenant_id>/tenant-export/<export_id>.zip                         # FR-ADM-001; purged 24 h after ready, lifecycle backstop 2 days
s3://sos-<env>-audit-archive/  (Object Lock, compliance mode)
  t/<tenant_id>/yyyy/mm/dd/audit-<date>.jsonl.gz + .sig
```

- Bucket policies deny non-TLS access and any public ACL; access only via the service IAM roles.
- IAM policies scope the app role to the bucket; per-tenant prefixes enable tenant-level lifecycle and deletion.
- Large files are uploaded via presigned POST directly from the browser to S3 (size/type constrained), then registered via the API.

### 8.3 Vectors
Stored in `kb.document_chunks.embedding` (pgvector). Index: HNSW (cosine). Filtered by `tenant_id` and ACL in the same query. Dimension and precision (`vector` vs `halfvec`) chosen by evaluation (06 §6).

## 9. Multi-tenancy

- **Model:** pool (shared schema) with `tenant_id` + RLS (ADR-0003). Cheapest to run and simplest to operate at this stage.
- **Isolation layers:** (1) RLS policies with FORCE; (2) no role with BYPASSRLS; (3) composite tenant foreign keys `(tenant_id, x_id) → (tenant_id, id)` so rows cannot reference another tenant's rows; (4) scoped repositories requiring a `UserContext`; (5) retrieval SQL filters; (6) tenant-prefixed S3 keys and per-tenant DEKs; (7) cross-tenant test suite in CI. Cross-tenant paths are limited to the allowlisted definer functions (ADR-0013; 05 §3.4).
- **Noisy neighbours:** per-tenant rate limits, job concurrency caps, AI budgets.
- **Dedicated tier (replaces the v0.1 silo escape hatch):** a school that needs isolation runs as a one-tenant install on its own host with the same images and schema, RLS still on (ADR-0015; §16).

## 10. Caching

| Cache | Store | TTL | Key includes tenant? |
|---|---|---|---|
| JWKS keys | in-process | 1 h | n/a |
| Permission snapshot per session | Valkey | 60 s (invalidated on change) | yes |
| Embedding of identical chunk text | Postgres (hash → vector) | permanent per model | yes (never shared across tenants) |
| Query embedding | Valkey | 10 min | yes |
| Active announcements | Valkey | until next publish (≤ 1 min) | no (no personal data; filtered by tier/tenant on read) |
| Rendered page images | S3 | document lifetime | yes |

Never cache AI answers across users. Never build cache keys without `tenant_id`.

## 11. Scalability path and triggers

| Stage | Compute | Database | Search | Trigger to move on |
|---|---|---|---|---|
| **0 · Pilot** | 1 service each for web/api/worker (ECS Fargate or a single container host) | RDS single-AZ, PITR | pgvector HNSW | > 5 schools or any SLO breach |
| **1 · Growth** | Autoscaling services; separate worker pools per queue | RDS Multi-AZ; RDS Proxy/PgBouncer; read replica for exports/analytics | pgvector with `halfvec`, tuned HNSW, iterative filtered scans | p95 retrieval > 500 ms, chunks > 10M, DB CPU > 60% sustained |
| **2 · Scale** | Per-queue autoscaling; ingestion service may split out | Partition `document_chunks` by hash(tenant_id); `audit.events` by month; silo large tenants | Consider dedicated vector engine behind the same retrieval interface | Business need + ADR |

## 12. Availability and failure modes

| Failure | Detection | Behaviour |
|---|---|---|
| LLM API errors/timeouts | gateway error rate, circuit breaker | Ask falls back to search-only (ranked snippets with citations, no generated prose); banner shown |
| Embeddings API down | task failures | Ingestion paused/queued; existing index serves; retries with backoff |
| OCR provider down | task failures | Extraction queue waits; users see "processing delayed" |
| Valkey loss | health checks | Sessions invalidated (re-login); queues rebuilt from `ops.job_runs` / `platform.job_runs` pending records |
| Control plane down | health checks, synthetic probe | Schools keep working; heartbeats retried by hosts; provisioning and billing wait (NFR-AVL-006) |
| Dedicated host down | missed heartbeat (20 min) | Alert; restore per runbook (RTO ≤ 8 h); other schools unaffected |
| DB primary failure | RDS events | Multi-AZ failover (Stage 1+); Stage 0: restore from PITR per runbook |
| S3 regional issue | error rates | Reads fail gracefully; writes retried; backups in ap-south-2 |
| Bad deploy | error budget burn, smoke tests | Automatic rollback to previous task definition |

## 13. Configuration and feature flags

- 12-factor config via environment; secrets from Secrets Manager at startup; no secrets in images.
- `platform.feature_flags` (global with % rollout, and per-tenant overrides) for gradual rollout: e.g., `kb.ask.enabled`, `imports.photo_extraction`. Managed in the platform admin panel; the tenant app has SELECT only (16 §5.11).
- `SOS_DEPLOYMENT_MODE` (`shared` | `dedicated`) decides whether control-plane routes and schedules exist.
- `tally.connector.enabled` (M6, per school, default off; behind flag; ADR Proposed): while off every `/tally/*` and `/edge/tally/*` route answers 404, the menu items are hidden and `get_fee_dues` is not offered. It must not be switched on before ADR-0032 is accepted.
- Model IDs, prompt versions, DQ thresholds and export profiles are versioned config files in the repo, loaded at startup, with tenant overrides where allowed.

## 14. Technology choices

| Concern | Choice | Why | Alternatives considered |
|---|---|---|---|
| Backend | Python + FastAPI + SQLAlchemy 2 | Strong AI/NLP ecosystem, typed models, OpenAPI | Node/NestJS, Go |
| Workers | Celery + Valkey (Redis protocol; ADR-0014) | Mature retries, routing, scheduling; permissive licence | Dramatiq, Postgres-backed queues |
| Frontend | Next.js + TS + Tailwind | SSR, BFF route handlers, ecosystem | Remix, SvelteKit |
| DB | PostgreSQL + pgvector | One store for relational, FTS, vectors; RLS | Separate vector DB |
| Files | S3 | Durable, lifecycle, Object Lock | GCS, Azure Blob |
| Identity | OIDC provider (Cognito ref.) | Managed MFA and account security | Keycloak, Auth0 |
| LLM | Google Gemini on Vertex AI via gateway (ADR-0033) | India region (asia-south1), low cost Flash/Flash-Lite, tool use, structured output, ZDR configuration | Anthropic Claude (config-selectable fallback), other providers via same gateway |
| Embeddings | Provider interface; Voyage as default candidate | Multilingual retrieval models; chosen by eval | Open-source multilingual models self-hosted |
| PDF | Chromium (Playwright) | Correct Telugu shaping (needed again when `SOS_TELUGU_ENABLED` is on; English only by default, ADR-0036), CSS print | WeasyPrint |
| IaC/CI | Terraform + GitHub Actions | Standard, reviewable, OIDC to AWS | Pulumi, CDK |
| Telemetry | OpenTelemetry → CloudWatch/X-Ray (or Grafana stack) | Vendor-neutral, India region | Datadog |

## 15. Decisions index

See [`docs/adr/`](adr/README.md): ADR-0001 modular monolith · 0002 Postgres+pgvector · 0003 pool tenancy with RLS · 0004 stack · 0005 LLM gateway & provider · 0006 embeddings by evaluation · 0007 no Aadhaar storage · 0008 tools not text-to-SQL · 0009 AWS India hosting · 0010 maker-checker · 0011 hash-chained audit · 0012 managed OIDC identity · 0013 cross-tenant access paths and platform privilege separation · 0014 local/CI service images (SeaweedFS, Valkey) · 0015 deployment and commercial model (shared and dedicated tiers) · 0016 payments provider (Proposed) · 0017 platform admin panel architecture.

## 16. Deployment tiers and control plane

SchoolOS is a managed SaaS with two tiers from one codebase and one set of images (ADR-0015).

| | Shared tier | Dedicated tier |
|---|---|---|
| Who | Default plan | Premium plan |
| Compute | ECS Fargate services (web, api, worker, beat) | One EC2 host per school running `deploy/dedicated/compose.yaml` (caddy, web, api, worker, beat, postgres + pgvector, valkey) |
| Database | RDS PostgreSQL 16 + pgvector, pooled tenants | PostgreSQL on the host, one tenant |
| Cache/queue | ElastiCache for Valkey | Valkey container |
| Files | Shared S3 bucket, tenant prefixes, shared CMKs | Own S3 bucket and own KMS key |
| Domain | SchoolOS domain | Optional custom domain, TLS via Caddy (ACME) |
| Backups | RDS PITR + snapshot copies to ap-south-2 | WAL-G + nightly `pg_dump`, encrypted, to S3 ap-south-2 |
| Tenant isolation | RLS + all layers in §9 | Same code: `tenant_id` + RLS stay on |
| Control plane | **Runs here** (`SOS_DEPLOYMENT_MODE=shared`) | Disabled (`SOS_DEPLOYMENT_MODE=dedicated`) |

**Control plane vs data plane.** The *data plane* is everything that serves a school: the shared stack's tenant routes and every dedicated host. The *control plane* is the platform admin panel, billing and fleet registry (module `platform`, schema `platform`, role `sos_platform`). It runs only in the shared deployment, never pulls data from a school, and reaches tenant rows only through the allowlisted definer functions. Dedicated hosts talk to it only by an outbound, HMAC-signed heartbeat.

```mermaid
flowchart LR
  subgraph shared["Shared deployment (AWS ap-south-1)"]
    subgraph cp["Control plane"]
      adminweb[admin host<br/>web route group /platform]
      papi[api: /api/v1/platform/*<br/>role sos_platform]
      hb[api: POST /api/v1/fleet/heartbeat<br/>HMAC]
      pschema[(schema platform<br/>no student data)]
    end
    subgraph dp1["Data plane: shared tier"]
      tweb[web: school app]
      tapi[api: tenant routes<br/>role sos_app + RLS]
      tdb[(core, sis, kb, audit, ops<br/>pooled tenants)]
    end
    papi --> pschema
    hb --> pschema
    papi -. "allowlisted definer functions only" .-> tdb
    tapi --> tdb
    tapi -. "SELECT platform.feature_flags<br/>core.current_subscription()" .-> pschema
  end
  subgraph ded["Data plane: dedicated host (one school)"]
    caddy[caddy TLS<br/>custom domain] --> dweb[web] --> dapi[api<br/>SOS_DEPLOYMENT_MODE=dedicated]
    dapi --> ddb[(postgres: same schema,<br/>one tenant, RLS on)]
    dbeat[beat] -->|"outbound heartbeat<br/>versions, health, counts"| hb
  end
  operator[Operator + MFA] --> adminweb --> papi
  staff1[Staff, shared-tier school] --> tweb --> tapi
  staff2[Staff, dedicated school] --> caddy
```

Rules:
- The control plane MUST NOT open connections to a dedicated host's database, files or API. Host changes go through the deploy pipeline (10 §15).
- Heartbeats carry versions, health, backup state and aggregate counts only (16 §12).
- A school's day-to-day work never depends on the control plane (NFR-AVL-006).

## 17. Local and CI stack

The local stack mirrors a dedicated host plus the control plane, using permissive-licence images (ADR-0014). Details and commands: 10 §11.

| Service | Image | Port | Role |
|---|---|---|---|
| `db` | `pgvector/pgvector:0.8.7-pg16-bookworm` | 5432 | PostgreSQL; `infra/db/bootstrap.sql` runs on first start (roles, schemas, extensions) |
| `valkey` | `valkey/valkey:8.1-alpine` | 6379 | Celery broker, rate limits, sessions, caches |
| `s3` | `chrislusf/seaweedfs` (pinned release) | 8333 | S3-compatible object storage |
| `s3-init` | api image | — | One-off: creates `SOS_S3_BUCKET_FILES` and `SOS_S3_BUCKET_AUDIT` |
| `migrate` | api image | — | One-off: `alembic upgrade head` + `python -m app.audit.partitions --months-ahead 12` as `sos_migrator` |
| `api` | api image | 8000 | FastAPI (tenant and platform routes; `SOS_DEPLOYMENT_MODE=shared` locally) |
| `worker` | api image | — | Celery worker (`sos_worker.celery_app`), queues `ingest,embed,ocr,dq,exports,pdf,maintenance` |
| `beat` | api image | — | Celery beat |
| `web` | web image | 3000 | Next.js school app and platform route group |
| `oidc` (profile `dev`) | `ghcr.io/navikt/mock-oauth2-server` (pinned) | 8080 | Dev OIDC stub for staff and operators; never in staging/prod |

CI starts the same `db`, `valkey` and `s3` images through testcontainers so integration tests match local behaviour. An OpenTelemetry collector is not part of the local stack; set `SOS_OTEL_EXPORTER_OTLP_ENDPOINT` to export traces.

