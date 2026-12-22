# 16 · Platform Admin Panel (control plane)

| Field | Value |
|---|---|
| Version | 0.29 · 2026-12-02 |
| Changes | 0.30 (2026-12-03, wave I1-5, ADR-0080; FR-ACC-080..094, docs/03 §3.118): operators' own accounts and links (§5.16), opening a school by a signed hand-over (§5.15), helping somebody who is locked out (§5.20), first operator (docs/10 §11.4). 0.29 (2026-12-02, wave Y1, lead decision D111; FR-PYR-001..011, docs/03 §3.113): a subscription change prices the coming period's draft again (§5.7, §10.2), keep and start a subscription (§5.7, §9.1), voiding clears past due (§9.2), dashboard numbers open the list behind them (§5.1, §5.2), an operator who leaves and returns (§5.16). 0.28 (2026-12-02, wave A2, lead decision D107; FR-PLT-140..147): §5.12 decommissioned deployments and shared-tier hostnames are not editable, §5.19 withdrawing and expiry of incident confirmations and legal-hold overrides, §8 `If-Match` on plan change, manual draft, issue, discard and override removal, §15 support targets in calendar hours, auto-close and the P1 alert. 0.27 (2026-11-23, wave F15, lead decision D104): §5.7 subscription page `/[locale]/platform/subscriptions/{id}` and §5.17 job page `/[locale]/platform/jobs/{id}` (FR-PLT-118..121; no API change). 0.26 (2026-11-22, wave F14, lead decision D101): §5.12 deployment page `/[locale]/platform/fleet/{id}` with health, versions, heartbeat key ids and the WhatsApp relay of a dedicated host (FR-PLT-115..117; no API change). 0.25 (2026-11-16, wave F12, lead decision D95): §11 `storage_bytes` also counts export, pre-check and print-job files and the full data export (sizes recorded at write time, never S3; purged files excluded), `generated_file_bytes` (`0139_file_sizes`); §5.10 and §5.18 the documents / generated files split on the usage view and the Plan and billing page (`stored_files`); heartbeat `usage.generated_file_bytes` (optional); ADR-0076 amended, ADR-0020 B9a. 0.24 (2026-11-16, wave F11, lead decision D94): §5.8b billing e-mails from the control plane to the billing contact: payment reminders at issue, 3 days before due, on the due date, 7 and 14 days after (once each, `platform.invoice_reminders`, per-invoice pause), usage-threshold e-mails at 80 % and 100 % (`platform.usage_threshold_emails`); migration `0138_invoice_reminders`; §8.1 reminder routes; §9.2 reminders built; §11 and §5.10 billing contact; §16 new audit actions; ADR-0020 amendment (the platform imports the invitation e-mail transport only). 0.23 (2026-11-15, wave F8, ADR-0069): §5.9a school groups (trusts and societies), group billing accounts and the consolidated monthly invoice (a block of lines per school, group discount `verified: false`, GST on the whole); §6 `platform.groups.read` / `platform.groups.manage`; §7 `school_groups`, `school_group_members` and the `group_id` / `consolidated_into_id` columns (`0126_school_groups`); §8.1 group routes. 0.22 (2026-11-08, D79, ADR-0058): §12.4 the heartbeat answer is signed with the deployment key and verified by the host (W3-05); it carries the school's effective feature flags, the AI answer allowance and a billing summary, which the host applies (flags as its local per-school overrides, allowance through `tenancy.set_ai_answer_allowance`, summary on Plan and billing with the next invoice); §5.7, §5.18; §19 Q5, Q7 (billing part), Q19 closed (ADR-0058). 0.21 (2026-11-08, D78, ADR-0057): §7 `deployments.boards` kept current by the daily usage collector (audit `deployment.boards_synced`); §9.3 `protected_windows` seeded from the portal calendar's board windows, `verified: false` shown in the `409 exam_window` refusal and recorded on an owner override; §16 new audit action. 0.20 (2026-11-05, D70): §5.10 and §19 Q16 the hourly school pulls also e-mail the owner and principal at 100 % (AI answer bundle, plan limit), once per kind, period and recipient; 80 % stays in-app; no e-mail from the control plane. 0.19 (2026-11-05, D68): §16 `delivered_at` of a school-chain copy is set once (trigger `tenant_audit_outbox_set_once`, `0079_audit_outbox_set_once`); the nightly purge deletes a delivered copy only after confirming its `platform_event_id` in the school's chain and keeps and counts the others (`kept_unconfirmed`). 0.18 (2026-11-05, D67): §5.4, §5.5 an invited owner or principal of a suspended school can accept the invitation; other invited staff wait until it is active (ADR-0056, `0078_accept_invite_suspended`). 0.17 (2026-11-05, D51 for the control plane): §16 delivered school-chain copies in `platform.tenant_audit_outbox` deleted 30 days after delivery (`platform.purge_tenant_audit`, `0074_tenant_audit_retention`, audit `tenant_audit.copies_purged`); §17 purge failure alert. 0.16 (2026-11-05, D57 as built): §5.1 plan-limit tile `plan_limit_alerts`; §5.10 plan-limit crossings delivered (operators: `GET /platform/usage/limit-alerts`, tile and usage-page list; schools: hourly pull `notifications.plan_limit_sweep`, template `billing.plan_limit`); both school pulls read the previous and the current month or billing period; §8 new route; §19 Q16 month edge fixed. 0.15 (2026-11-04, lead decision D50): "remember this" replies in Ask (`route = memory`) are left out of the billed and live AI answer counts and the quota alerts (`ai_answers.excluded_routes`; §5.7, §5.10, §11). 0.14 (2026-11-03, platform audit fixes): §7 `platform.subscriptions.billing_anchor_day` and §10 periods roll from the anchor day (`0071_subscription_billing_anchor`, FR-PLT-015); §8 break-glass withdraw only by the requesting operator (404 otherwise); §5.15a clock alert log fields are the allowlisted `resource_type`/`resource_id`/`action`/`count`/`outcome`. 0.13 (2026-11-02, waves F1 and F2 as built): §5.1 incident clock tile; §5.15a in-console clock alerts (`GET /platform/incidents/clocks`) and the dedicated reopen-told record (`reopen:told`, D49); §5.10 AI answer quota alerts at 80 %/100 % (alert only) and plan-limit crossings corrected (recorded and audited, no e-mail to the school yet); §5.11 public override functions; §5.18 extra answers, `quota_alert` and the operator AI answers meter; §8 new routes; §16 audit actions; §19 Q16 built as alert only, with its open questions. 0.12 (2026-11-01, wave R3-2G as built; lead decision D49 parts 1-3): §5.15a close gate (409 `incident_cert_in_unreported`, `incident_school_not_notified`; `close_blocked_by`), reopen propagation to schools (`reopen_count`, `reopen_pulled`, migration `0069_incident_reopen_notice`) and clock alerts (`platform.incident_clock_alerts`); §8 PATCH codes; §16 incident audit actions; §17 incident clock alerts. 0.11 (2026-11-01, wave R3-2F): §5.15a incidents as built in R3-1B (statuses `open`, `contained`, `resolved`, `closed`; summary 10-500 characters) and lead decision D48 (closed incidents locked, reopen needs two operators; built R3-2F, ADR-0054, migration `0068_incident_reopen`); §8 incident routes with the three reopen routes. 0.10: reverse a payment end to end (owner request 2026-10-04): `GET /platform/invoices/{invoice_id}/payments`, `PaymentOut` reversal fields and operator names, the operator invoice page with its Payments table and "Reverse payment" (§5.8, §5.9, §8.1; FR-PLT-018). 0.9: owner decisions of 2026-10-03: a school's monthly AI budget is derived from its AI answer bundle (the included answers reach the school through `tenancy.set_ai_answer_allowance`, ADR-0020 amendment B3, ADR-0038 amendment C1), the 100 % AI budget alert, `usd_inr_rate` set to 95.97, ADR-0020 B2 approved; Q17 and Q18 closed, Q19 and Q20 added (§5.7, §5.10, §11, §19). 0.8: commercial catalogue (ADR-0038, migration `0041_billing_catalogue`): published Shared and Dedicated plans with a one-time implementation fee, AI answer bundles with an included monthly quota and overage per extra answer, `ai_answers` metering in the school's own session and in the heartbeat, invoice lines `one_time_fee`, `addon` and `usage_overage`, routes, audit events, `usd_inr_rate` review, Q15-Q17 (§5.6, §5.7, §7, §8.1, §10.2, §11, §12.3, §16, §18, §19; FR-PLT-010, FR-PLT-013, FR-PLT-015..017, FR-PLT-020). 0.7: offboarding deletion (M1, ADR-0029): export gate, deletion job as `sos_purger` in the school's own session, crypto-shredding, dedicated teardown confirmation, 30-day deadline alerts, bilingual certificate of deletion, retained audit chain deleted after its retention, `platform.offboarding_runs` and `platform.deletion_certificates` (migration `0032_offboarding`), routes, audit events, Q14 (§5.3, §5.5, §7, §8.1, §16–§19; FR-PLT-005). 0.6: invoice PDFs (M1): template v0 **pending CA review**, render on the `pdf` queue, control-plane storage, download route, `platform.invoice_pdfs` (migration `0029_invoice_pdfs`), audit events, open questions Q11-Q13 (§1, §5.8, §5.8.1, §7, §8.1, §16, §18, §19; FR-PLT-016, FR-PLT-017). 0.5: provisioning is a persisted, resumable state machine (`platform.provisioning_runs`, migration `0020_provisioning_runs`): request fingerprint, lease, failed state, `provisioning:resume`, go-live refused until provisioning completed (§5.3, §5.4, §7, §8.1, §16, §18; FR-PLT-002). 0.4: product decisions of 2026-09-27: suspended schools keep an allowlist of routes for the owner and principal (§5.5); school-chain copies of platform actions go through `platform.tenant_audit_outbox` and are delivered exactly once (§5.4, §16, §17; ADR-0020). 0.3: matches the M0 implementation: provisioning steps (§5.4), catalog files and `is_platform` (§6), DDL from `0005_platform` incl. `usage_threshold_events`, `breakglass_requests`, `plans.trial_days`, `deployments.boards`/`heartbeat_rotation_started_at`, `subscriptions.cancel_at_period_end`, `job_runs.created_by` (§7), route catalog reconciled with `apps/api/openapi.json` (§8), heartbeat check order (§12.2), audit events and the school-chain limitation (§16), Q2/Q6/Q8 settled (§19). 0.2: new document |
| Capability | C14 · Milestone M0 (roadmap Task 11) |
| Requirements | FR-PLT-001..030 (03-TRD §3.12) · stories US-1301..US-1310, US-1204 (02-PRD §4) |
| Decisions | ADR-0013 (privilege separation), ADR-0038 (commercial catalogue: one-time fee, AI answer bundles, overage), ADR-0029 (tenant data deletion at offboarding), ADR-0015 (tiers), ADR-0016 (payments, Proposed), ADR-0017 (architecture), ADR-0020 (control-plane boundaries, guaranteed audit copies), ADR-0080 (own accounts and sign-in, break-glass hand-over; amends ADR-0023), ADR-0024 (resumable provisioning, Proposed) |
| Related | 04 §16, 05 §3, 07 §6.5–6.6, 08 §14, 09 §4, 10 §15, 11 §11–12, 12 §4.8–4.13 |

---

## 1. Purpose and scope

The platform admin panel is the **control plane** of SchoolOS: the tool our own team uses to run the business and the fleet. It lets operators:

- provision schools on the shared tier or on a dedicated host, and suspend, reactivate or offboard them;
- manage plans, subscriptions, billing accounts, invoices and (manual) payments;
- see usage against plan limits, fleet health and AI spend;
- run feature flags and announcements;
- handle support tickets and see break-glass requests;
- manage operator accounts and read the platform audit log.

It **never shows student data**. Everything it shows about a school is the school's name, plan, status, deployment, counts and IDs.

The control plane runs **only in the shared deployment** (ADR-0015). On a dedicated host (`SOS_DEPLOYMENT_MODE=dedicated`) its routes and screens are not mounted.

Out of scope for M0: online payment collection (ADR-0016, Proposed), invoice PDFs (built in M1, template v0 pending CA review; §5.8.1), credit notes, self-serve sign-up, the break-glass *workflow* (M1; the panel only lists requests in M0).

## 2. Personas (platform operator team)

Operators are SchoolOS staff, not school users. One person may hold several roles; at Stage 0 the founder holds `platform_owner`.

| Role key | Who | Typical jobs |
|---|---|---|
| `platform_owner` | Founder / director | Everything; approves risky actions; second person for offboarding and emergency break-glass |
| `platform_engineer` | Engineer on call | Provision schools and dedicated hosts, run flags, watch the fleet, suspend for security reasons |
| `support_agent` | Support staff | Answer school tickets, post announcements, request break-glass access |
| `billing_admin` | Accounts / billing staff | Plans, subscriptions, invoices, recording payments, billing suspension |
| `platform_viewer` | Read-only (e.g., reviewer, auditor, new joiner) | Read every screen; change nothing |

`platform_support` is a different thing: the *tenant-side* temporary role used by break-glass inside a school (07 §6.4). Holding a platform role gives no access to any school's data.

## 3. Principles

1. **No standing access to school data (BR-09).** The panel works with counts, statuses and IDs. The database enforces this: the control plane connects as `sos_platform`, which has no privileges on `core`, `sis`, `kb`, `audit` or `ops` tables (ADR-0013; SEC-026).
2. **Narrow bridges only.** The control plane touches tenant data only through the allowlisted definer functions (05 §3.4). Adding a bridge needs an ADR.
3. **Everything is audited** in the hash-chained platform log, in the same transaction as the action. Actions that change a school also appear in the school's own audit log.
4. **Step-up for risk, two people for the irreversible.** ᴿ permissions need MFA within 5 minutes; offboarding and emergency break-glass need a second operator (SEC-027, SEC-029).
5. **Nothing punitive happens automatically.** Suspension is always a human decision with a reason. A **billing** suspension never happens during a board exam window without `platform_owner` approval (§9.3). A **security** suspension (`platform.tenants.suspend`: incident, abuse, the school's request) is immediate, also inside an exam window, and needs no extra approval: delaying it would keep a compromised or abused school open (owner decision 2026-10-07, audit AA-16); it is audited (`tenant.suspended`) with its reason stored on the school.
6. **Money is exact.** `numeric(14,2)` INR, issued invoices are immutable, invoice numbers are gapless per financial year.
7. **Same codebase, same rules.** Same stack, i18n (`en`, `te`), accessibility, logging and error conventions as the school app.

## 4. Where it runs

| Aspect | Decision |
|---|---|
| Module | `apps/api/app/platform/` (ADR-0017); billing is part of it |
| API routes | `/api/v1/platform/*` with `require_platform("platform.<…>")`; heartbeat `POST /api/v1/fleet/heartbeat` with `require_fleet_signature()` |
| DB access | `core.db.platform_session()` as `sos_platform` (`SOS_PLATFORM_DATABASE_URL`). Exceptions (ADR-0013 Amendment A10): `tenant_session()` for school-chain audit events (§16), the school-side routes (§8.3) and the daily active-user count (§11); `app.tenancy.service` wrappers for the definer functions |
| Web | Next.js route group `app/[locale]/platform/*`, served at `/platform/*` (no URL carries a locale, ADR-0036 note); production host `admin.<domain>`; own `__Host-sos_platform_session` cookie; BFF handlers mirror API paths |
| Identity | Separate operator accounts with their own issuer (`SOS_AUTH_OPERATOR_ISSUER`) and sign-in page (ADR-0080); two-step sign-in mandatory for every operator (claim `sos:mfa`) |
| Jobs | Shared `worker`/`beat`; progress in `platform.job_runs` |
| Dedicated hosts | Routers and web route group not mounted; platform beat schedules not registered |

Operator session rules: idle timeout 15 minutes, absolute 8 hours, step-up window 5 minutes, no "remember this device" for step-up.

## 5. Features and screens

Each screen lists the permission needed to see it; actions list their own permission. Screens are usable at 1366×768 and by keyboard.

### 5.1 Dashboard
*Permission:* any platform role; each tile appears only if the operator holds its read permission.

| Tile | Content | Source |
|---|---|---|
| MRR / ARR | Monthly recurring revenue: sum of monthly-equivalent subscription prices (annual ÷ 12) for `active` and `past_due` subscriptions, excluding GST and trials; ARR = MRR × 12 | `subscriptions`, `plans` |
| Schools | Counts by tenant status (active, suspended, offboarding) and tier (shared, dedicated) | `deployments` |
| Trials | Trials running; trials ending in the next 14 days. Trials whose end has passed are a "needs attention" item of their own (`trials_ended`), since nothing happens by itself (§9.2) | `subscriptions` |
| Overdue invoices | Count and amount outstanding; oldest overdue invoice. Opens the invoice list's **Overdue** filter: a suspended, cancelled or closed school's invoice counts too | `invoices` |
| No subscription | Schools still served without a live subscription (`schools_without_subscription`; a "needs attention" item linking to the schools list): start a new subscription (§5.7) or offboard the school | `deployments`, `subscriptions` |
| Fleet health | Deployments in service by status (healthy, degraded, unreachable); version skew. Decommissioned hosts and deleted schools are not counted | `deployments` |
| AI spend | Month-to-date AI cost (INR) overall and top 5 schools vs their allowance | `usage_daily` |
| Open tickets | By priority; SLA breaches | `support_tickets` |
| Plan limits | Schools at 100 % and at 80 % of a plan limit in their current billing period, each counted once at its highest threshold (`plan_limit_alerts`, keys `"80"`/`"100"`; `null` without `platform.usage.read`; D57). A non-zero total adds a "needs attention" item linking to the usage page | `usage_threshold_events`, `subscriptions` |
| Incident clocks | Open incident clocks that are due soon or overdue, most urgent first (`incident_clocks`, `null` without `platform.incidents.read`; D49 part 2, built F1): severity, clock (`cert_in` or `school_notice`), stage, deadline, minutes left and, for a school clock, the school. The same rules as the beat alerts (§5.15a); reading it never alerts or audits | `incidents`, `incident_schools` |

### 5.2 Schools list
*Permission:* `platform.tenants.read`. Columns: school name, code, tier, plan, subscription status, tenant status, deployment status, version (dedicated), students (count), last heartbeat (dedicated), open tickets. Filters: status, tier, plan, "trial ending" (in the next 14 days), "trial has ended", "past due", "no subscription", search by name/code. No student names anywhere.

### 5.3 School detail
*Permission:* `platform.tenants.read`. Tabs:
- **Overview:** code, name, boards, state, tier, tenant status (with reason and who changed it), created date, owner invite status (sent/accepted; email masked), provisioning state (`provisioning`: state, failed step and error code, attempts, `in_progress`, `resumable`; a **Resume provisioning** action when resumable).
- **Plan & subscription** (`platform.subscriptions.read`): plan and version, status, period, trial end, past-due and grace dates (a warning while past due), cancellation, price override and reason, pending plan change; a summary of the subscription page (§5.7), which it links to for the AI answer bundle, invoices and audit (FR-PLT-122, D105).
- **Billing account** (`platform.subscriptions.read` or `platform.invoices.read`): legal name, GSTIN, billing email, address, state code.
- **Invoices** (`platform.invoices.read`): list with number, period, total, paid, status.
- **Usage** (`platform.usage.read`): 90-day chart of daily aggregates vs plan limits.
- **Deployment** (`platform.fleet.read`): mode, region, host, domain, version, last heartbeat, backup status.
- **Flags** (`platform.flags.read`): effective flags and per-school overrides.
- **Tickets** (`platform.support.read`).
- **Activity** (`platform.audit.read`): platform audit events for this school.
- **Offboarding** (`platform.tenants.read`; shown once offboarding is approved): state, the 30-day deadline (due soon / overdue), export confirmation, rows per category before deletion, what verification still finds, files and keys, failed step and error code, and the certificate download (§5.5).

### 5.4 Provision school
*Permission:* `platform.tenants.provision` (ᴿ). A wizard:

1. **School:** name, short code (slug, unique), boards, state (default AP), preferred languages.
2. **Tier:** shared or dedicated. For dedicated: region (ap-south-1), optional custom domain.
3. **Owner** (shared tier, required): display name and optional email. SchoolOS makes the owner's sign-in (FR-ACC-072): with an email and e-mail switched on they get a set-up link, otherwise the last page shows their sign-in name and a one-time password **once**, as a slip to print. An owner who already signs in for another school is named by that sign-in name instead. Stored only for the invite, never a password.
4. **Plan:** plan and version; trial (length from the plan's `trial_days`, default 30) or active; optional negotiated price with reason.
5. **Billing account:** legal name, GSTIN (optional), billing email, address, state code.
6. **Review and confirm** (step-up).

Result for **shared** (`app/platform/provisioning.py`). The steps run in different sessions (control plane, then the school's own `tenant_session`) and cannot share one transaction, so every provisioning is a persisted state machine in `platform.provisioning_runs` (one row per school; §7):

```
registered --(2: keys + roles)--> initialised --(3: owner invite + school-chain event)--> completed
     |                                 |
     +------------- a step fails ------+--> failed --(resume)--> continues from the failed step
```

1. **Register**, one `platform_session()` transaction: `core.provision_tenant(...)` (tenant row, status `provisioning`), deployment, billing account, subscription (and, when started as `active`, the first period's draft invoice), platform event `tenant.provisioned` and the run (`registered`, holding this request's lease, the request fingerprint and the owner invite parameters). A failure leaves none of them.
2. **Initialise**: `tenancy.initialise_tenant` in the new school's own `tenant_session`: KMS (or the local-dev wrapper) generates and wraps the DEK and HMAC key into `core.tenant_keys`; post-provision hooks clone the system roles from `apps/api/app/authz/roles.yaml`. Keys and hooks share that transaction; an existing key is kept, and concurrent calls for one school are serialised (advisory lock), so a retry never creates a second key. The run becomes `initialised`.
3. **Invite and finish**, one platform transaction: `core.create_owner_invite(...)` (public wrapper `platform.service.invite_school_owner(platform_db, tenant_id=, subject=, display_name=, email=, language=)`: an `invited` owner membership with `mfa_required`, school scope and the `owner` role; platform event `tenant.owner_invite_created`), `tenant.owner_invited` and `tenant.provisioned` queued for the school's own audit chain (`actor_type = 'platform'`; delivered exactly once, §16) and the run `completed` with the owner parameters cleared. All or nothing, so the school-chain events are queued once (the owner's invitation email follows from `tenant.owner_invited`, below).

**Idempotency, retries and failures** (FR-PLT-002):

- **Same request again.** The run stores a SHA-256 fingerprint of the request. Submitting the same request again, with any `Idempotency-Key` and by any operator, resumes an unfinished provisioning or replays a finished one (`201`, same school; `owner_invite = existing`). The same code with a different request is `409 duplicate`. Retrying with the same `Idempotency-Key` still replays from the 24-hour key store (§8).
- **Double submit.** Two concurrent submissions create one school: the second waits on the code's unique index, then finds the run and either replays it or gets `409 provisioning_in_progress`.
- **Lease.** One runner at a time holds the run's lease (`provisioning.lease_seconds` in `apps/api/app/platform/billing.yaml`, 120 s); every state change is fenced on it, so a runner that lost its lease cannot change the run. While a lease is live other attempts get `409 provisioning_in_progress`. A crashed process leaves its lease to expire; the next attempt takes over.
- **Failed.** A step that raises marks the run `failed` with `failed_step` (`initialise` or `owner_invite`) and an error code (never a message), releases the lease and records `tenant.provisioning_failed`; the request gets `503 provisioning_failed` (or the step's own domain error). The school detail shows it. An operator resumes it with `POST /platform/tenants/{id}/provisioning:resume` (no body: the owner invite parameters are kept in the run until the invite exists) or by submitting the same request again; each resume records `tenant.provisioning_resumed`.
- **Go-live guard.** `POST /platform/tenants/{id}/activate` is refused with `409 provisioning_incomplete` until the run is `completed` (keys alone would satisfy the database).
- **Before `0020`.** Schools provisioned earlier got a backfilled run: `completed` when the platform log has `tenant.owner_invite_created` (or the school is dedicated), otherwise `registered` without fingerprint or owner parameters. Such a run resumes only from the same request again (same code, tier and school name; the owner comes from the request); `provisioning:resume` answers `409 resume_needs_request`.

**The owner's first password** (FR-ACC-072). **Email the owner again** sends a new set-up link (or the invitation, to an owner who has a password). **New password for the owner** (`POST /platform/tenants/{id}/owner-password`, `platform.tenants.provision` ᴿ) shows another one-time password once, while nobody of the school has ever signed in; after that it answers `409 owner_signed_in`. Audited `tenant.owner_password_issued` here and `auth.password.one_time_issued` in the school's chain.

An existing sign-in given as the owner that is unknown, or has not chosen its own password yet, is refused before anything is registered, so the school code stays free (FR-ACC-072, FR-DDA-225). The owner accepts the invite on first sign-in (`POST /api/v1/me/accept-invitations`, ADR-0019) once the school is `active`; an operator makes it live with `POST /platform/tenants/{id}/activate` (refused until provisioning completed, and by the database until a data key exists). **Owner invitation email** (lead decision D62, FR-PLT-002): the owner's invite goes by email through the same path as staff invitations (docs/10 §5.2; template `invitation.staff`), never from the control plane. Step 3 queues a second school-chain event, `tenant.owner_invited` (resource: the owner's user ID; summary `membership_id`, `owner_role_assigned`; IDs only), in the invite's platform transaction. When `platform.tenant_audit` writes it into the school's chain, a tenant-side hook (`audit.on_platform_event`, registered by `app.notifications.service`) queues the email (`notification.email.requested` outbox event + `notification.email_requested` audit, `via = owner_invite`, actor `system`) **in that same school transaction**, so it is queued exactly once per invite: resumes, replays and a deliverer that crashed before marking the copy delivered never queue it twice (the copy is written once, §16). The worker resolves the address from the owner's profile and sends; a temporary provider failure is retried by `notifications.send_email`, and a failure to queue leaves the copy undelivered for the scheduled deliverer to retry, so provisioning never fails because of email. `tenant.owner_invited` and `tenant.owner_invite_resent` are hooked actions: a process without the hook leaves them undelivered (`last_error = hook_missing`) for the worker rather than delivering them without the email. Nothing is queued while email is off (`SOS_EMAIL_PROVIDER=off`). When the invited owner already worked in another school and that school (or SchoolOS) gave them a new password before they answered, their invitation ended (FR-ACC-074); as long as nobody has joined the new school, the re-send opens it again, also with email off, once they have chosen a password of their own. Re-send (lead decision D65): `POST /platform/tenants/{id}/owner-invite:resend` is allowed while the school is `provisioning`, `active` or `suspended` (suspended too, so the owner can sort out the subscription) and refused with 409 `invalid_state` once it is `offboarding` or `deleted`. It records `tenant.owner_invite_sent` and queues school-chain `tenant.owner_invite_resent`, and answers `202 {"status": "queued"}`: queued, not sent. The control plane cannot see memberships, so whether the owner is still only invited is decided school-side by the hook: it emails the school's invited owner again (`via = owner_resend`) unless one went within the staff invitation cool-down (`invitation.resend_cooldown_s`, 10 minutes); when the owner already accepted it sends nothing and logs only the outcome code `owner_not_invited` (also `invitation_expired`, `email_missing`, `cooldown`). Both chains record every re-send either way. The operator school detail shows "Re-send owner invitation" in those three statuses, with a note after go-live that nothing is sent once the owner has accepted. In a `suspended` school the invited owner (or principal) can accept and then reaches only the suspended-school allowlist (§5.5; lead decision D67, ADR-0056); other invited staff wait until the school is active again. Approvals stay in-app (no approval emails).

Result for **dedicated**: the deployment row (`status = provisioning`), billing account, subscription, a new heartbeat key and a `completed` run are created in one control-plane transaction; the tenant row itself is created **on the host** by the provisioning runbook (§13) with the tenant ID chosen here. The heartbeat key is returned once in the `201` response (`heartbeat_key_id`, `heartbeat_key`) and never again: submitting the same request again replays the result without it (rotate the key if the first response was lost).

### 5.5 Suspend, reactivate, offboard
- **Suspend (security hold)** — `platform.tenants.suspend` (ᴿ): reason required (security incident, abuse, school's written request). Sets `deployments.security_hold` and calls `core.set_tenant_status(tenant, 'suspended')` for shared; for dedicated, the engineer runs the fleet command (§13.3). Billing suspensions go through the subscription (§5.7).
- **The hold is independent of billing** (audit 2026-10-06 R-18, migration 0047). The school is active only when it has neither a security hold nor a billing suspension. An operator can place a hold on a school already suspended for billing (it stays suspended; event `tenant.security_hold_placed`); the hold is lifted only by its own release, never by paying or reactivating the subscription; `409 already_on_hold` when it is already held.
- **Reactivate (lift the hold)** — same permission and step-up; reason required. When the school is also suspended for billing (shared tier), lifting the hold leaves it suspended with reason `billing` (event `tenant.security_hold_lifted`); the subscription lifts that. Without a hold, a billing suspension is lifted from the subscription instead (`409 billing_suspension`), also when a dedicated school was first held and its subscription was suspended meanwhile (audit 2026-10-05 A-08).
- **Activate (go-live)** — `platform.tenants.provision` (ᴿ): `provisioning → active` through `core.set_tenant_status`, which refuses a tenant without an unretired data key.
- **What suspension does** (decided 2026-09-27; BR-08, FR-PLT-004): while a school is `suspended` (and also while it is `offboarding`), the school's **owner and principal** may still use only these routes, and every other school route answers `403 tenant_suspended` for every role. The problem detail says in plain language that Plan & billing and the data export remain available to the owner and principal. The allowlist is one explicit list of (method, route template, roles), `SUSPENDED_SCHOOL_ALLOWLIST` in `apps/api/app/authz/resolver.py`, pinned by `tests/authz/test_suspended_allowlist.py` and an enumeration over every school route (`tests/api/test_suspended_school.py`). The route permission still applies on top (for example `tenant.billing.read`).

  | Method | Route | Why |
  |---|---|---|
  | GET | `/api/v1/me` | Who am I in this school |
  | POST | `/api/v1/me/active-tenant` | Choose the suspended school (users with several schools) |
  | POST | `/api/v1/me/login-event` | Sign-in event (`auth.login.succeeded`); other roles get `auth.login.denied` with reason `tenant_suspended` |
  | GET | `/api/v1/tenant/billing`, `/api/v1/tenant/billing/invoices` | Plan & billing (FR-PLT-030) |
  | POST | `/api/v1/admin/tenant-export` | Request the full data export (FR-ADM-001; `tenant.export_all` + step-up, so the owner by default) |
  | GET | `/api/v1/admin/tenant-export`, `/api/v1/admin/tenant-export/{tenant_export_id}`, `…/{tenant_export_id}/download-url` | Follow it and download the archive while it exists (24 h; download always step-up). The worker builds exports of suspended and offboarding schools too |

  `GET /me/schools` and `POST /me/accept-invitations` never resolve a school and are not affected; an invitation into a suspended school is answered (at sign-in or on `/me/invitations`) only when the invited membership holds the owner or principal role, the same role keys as the allowlist (`core.accept_invitations`, `core.pending_invitations`, `core.respond_to_invitation`; D67, ADR-0056, migration `0078_accept_invite_suspended`); other invitations wait until the school is active; `/me/schools` reports the school's `status`, which the web app uses to show the suspended banner. No data is deleted. Scheduled tenant jobs pause, except audit verification and retention purges.
- **Offboard** — `platform.tenants.offboard` (ᴿ, **two-person**): operator A records the request (reason, reference to the school's written request); operator B (a different operator holding the permission) approves with step-up. Then: tenant status `offboarding` → school confirms it has its export (or the export is delivered by us per R8) → access disabled → deletion job removes tenant data **within 30 days** → wrapped keys destroyed (crypto-shredding; for dedicated, the host's KMS key is scheduled for deletion and the host destroyed) → certificate of deletion issued → status `deleted`. Invoices and the billing account stay in `platform` as business records (retention in 08 §14). The request expires, can be withdrawn and is re-checked at approval (§5.19). **Approval ends the school's subscription at once** (`subscription.cancelled`, summary `school_closing`), and no draft invoice (monthly run or manual) is ever made for a school that is `offboarding` or `deleted` (audit 2026-10-05 hardening; issued invoices stay, open drafts are left for the billing admin to discard).

#### 5.5.1 Offboarding deletion (M1, built; ADR-0029, FR-PLT-005)

The approval transaction creates the school's run in `platform.offboarding_runs` (§7) with `deadline_at` = approval + 30 days. Progress lives on the run; the school stays `offboarding` until the certificate exists (there is no `deleting` status).

```
awaiting_export --(confirm-export)--> scheduled
shared:    scheduled --(inventory)--> deleting --(purge, verify, destroy keys)--> keys_destroyed
dedicated: scheduled --(confirm-teardown: KMS key deletion + host destroyed)--> keys_destroyed
keys_destroyed --(certificate, pdf queue)--> completed   (school status deleted)
```

1. **Export gate.** An operator with `platform.tenants.offboard` (ᴿ) records `POST …/offboarding:confirm-export` with `basis` = `school_confirmed` (the school confirmed it has its full export) or `delivered_by_us` (runbook R8) and a short `reference` (letter or ticket number; no personal data). Nothing is deleted before this. The school takes its full data export itself with FR-ADM-001 (`POST /api/v1/admin/tenant-export`, owner with fresh MFA; built, and still allowed while the school is `offboarding`); the operator records the confirmation either way. There is no code dependency between the two. Audit `tenant.export_confirmed` (+ T).
2. **Deletion job** (shared tier; beat `offboarding.process`, queue `maintenance`, every 10 minutes). Under the run's lease (`offboarding.lease_seconds`, 900 s; a crashed runner's lease expires and the next run resumes from the recorded state):
   - *Inventory* (once, before deleting): rows per category (the owning module) and files, stored on the run so a crash never loses them. Audit `tenant.deletion_started`.
   - *Purge* (modules in `app/tenancy/offboarding.yaml`: knowledge, extraction, dq, changes, students, imports, documents, exports, admin, notifications, breakglass, ops, identity, tenancy): `tenancy.service.purge_tenant` runs in the **school's own `tenant_session`** as `sos_app`. Each module that owns school tables registers `tenant_data_counts` / `purge_tenant_data` (order in `app/tenancy/offboarding.yaml`; the purge refuses to start when one is missing). In **one transaction**: counts; identity clears the profiles of people whose only school this is (name, email, phone, last sign-in; people who also work at another school keep their shared profile, ADR-0028); the school's settings become `{}`; `SET LOCAL ROLE sos_purger` + a transaction-local flag; every module deletes its rows, children before parents; back to `sos_app`; school audit event `tenant.data_purged`. The database lets `sos_purger` see or delete rows only while the school is `offboarding` and the flag names it (`core.tenant_purge_allowed()`), so a school two operators did not approve cannot be purged. Then every file under `t/<tenant_id>/` is tagged `sos-lifecycle=discarded` and deleted (its noncurrent version expires after a day).
   - *Verify*: every catalog table with `tenant_id` (so tables no module registered too) is counted, except the retained audit chain and the keys, plus the files. Anything left fails the step (`data_remaining`) and the keys stay.
   - *Destroy keys* (crypto-shredding): every `core.tenant_keys` row of the school is deleted and cached keys dropped; audit `tenant.keys_destroyed` on both chains (versions and key id only). Refused while data remains.
   - A step that raises records `failed_step` and an error **code** (never a message), releases the lease and writes `tenant.deletion_failed`; the next beat run retries. The school detail shows it.
3. **Dedicated tier.** The control plane cannot reach the host. After the export gate, operators run the Terraform teardown (§13.4: host KMS key scheduled for deletion, host destroyed; no AWS call from the app) and record `POST …/offboarding:confirm-teardown` with both references. This crypto-shreds the host's data and backups. Audit `tenant.teardown_confirmed`.
4. **Certificate of deletion** (beat `offboarding.certify`, queue `pdf`). The content (JSON in `platform.deletion_certificates`, append-only) has the school's ID, code and registered name, tier, operator IDs (requested, approved, export confirmed, teardown confirmed), the dates, rows per category, files and keys deleted, and:
   - **retained, then deleted:** the school audit log (IDs, codes and counts only) with the date it will be deleted (certificate + 366 days); the signed audit archives (S3 Object Lock, expire after 3 years); invoices and the billing account (business records, 08 §14);
   - **backups:** shared tier: the date by which the last backup that can hold the school's data expires (`shared_backup_max_age_days`, 365; docs/10 §9); dedicated: crypto-shredded with the KMS and teardown references;
   - nothing is pending: the sign-in accounts (password, authenticator, sessions) of people who worked only in this school are deleted with it and counted (ADR-0080, FR-ACC-020).
   The SHA-256 of the canonical JSON and of the PDF are stored. The PDF (bilingual English/Telugu labels; **Telugu wording pending review**, Q14; English labels only and no Telugu font while Telugu is hidden, ADR-0036) is rendered by `app.core.pdf` and stored under `platform/deletion-certificates/<tenant_id>/` (never under `t/`). The same platform transaction sets the school `deleted` (`core.set_tenant_status`, deployment row, `tenant.deleted` + T, `tenant.deletion_certified`). Operators with `platform.tenants.read` download it (`GET …/deletion-certificate/download-url`, presigned ≤ 5 minutes, audited `tenant.deletion_certificate_downloaded`).
5. **Deadline.** `platform.offboarding.due_soon` (warning, 7 days before) and `platform.offboarding.overdue` (error; audit `tenant.deletion_overdue`) are logged once per run (§17).
6. **Retained audit chain.** On `audit_delete_after` the beat deletes the school's audit chain and head (`tenancy.service.purge_expired_audit_chain`, as `sos_purger`; the database allows it only for a `deleted` school, with the flag, for events older than 365 days; UPDATE and TRUNCATE stay refused for everyone). Audit `tenant.audit_chain_deleted`.
7. **Deploy order:** `infra/db/bootstrap.sql` (creates `sos_purger`) must be re-run before migration `0032` (docs/10 §9).

> **People who also work in another school** keep their account and profile. The `core.users` rows of the others stay as empty placeholders (no name, address or phone), because audit events and records refer to their id.

### 5.6 Plans and pricing
*Permission:* read with `platform.subscriptions.read`; change with `platform.plans.manage` (ᴿ).
Fields: code, version, name, description (plain wording, up to 300 characters), tier, billing period (monthly/annual), pricing model (flat or per student), base price (INR), per-student price, included students, **one-time fee** (INR, default 0), GST rate (default 18%), SAC code, limits (students, staff users, storage GB, documents, AI tokens per month), included features (flag defaults). Plans are **versioned**: a published plan's prices and limits never change; editing creates a new draft version. Retiring a plan stops new subscriptions; existing ones continue.

**Edit a draft (built, 2026-10-04).** The plans screen offers **Edit** on draft rows only (published and retired rows have none; "New version" is how a published plan changes) to operators holding `platform.plans.manage` (ᴿ; hidden from others, the API checks). The form, prefilled from the draft, changes only what `PATCH /platform/plans/{plan_id}` accepts: name, base price, per-student price (per-student plans only, required there), included students, trial days, one-time fee (empty means 0), description and limits (empty means no limit); code, tier, billing period, pricing model, GST rate and SAC code are listed read-only. Every editable field is sent, so what the form shows is what is saved. **Version check (owner decision 2026-10-04):** `GET` and `PATCH /platform/plans/{plan_id}` return `ETag: "<row_version>"`; `row_version` (migration `0043_plan_row_version`, default 1) counts draft edits and is separate from the catalogue `version`, and the freeze trigger keeps it fixed after publication. PATCH requires `If-Match` like every platform edit (audit 2026-10-04 AA-13: `400 if_match_required` without it): a stale one answers `412 precondition_failed` and changes nothing. The form sends `If-Match` with the version read when the dialog opened; on 412 it says someone else changed the draft first and reloads the plans, so a reopened form starts from the saved draft. The route takes no `Idempotency-Key` and is not two-person; other errors read in plain words: `409 plan_published` (published meanwhile, checked before the ETag: make a new version), 422 on the field, 403, and 428 step-up.

**Catalogue (owner, 2026-10-01; ADR-0038).** Prices are ex-GST starting prices; GST is added on the invoice (§10.2). Seeded as published data by migration `0041_billing_catalogue` (`created_by` NULL) and pinned by `tests/platform/test_catalogue.py`:

| Plan (code) | Monthly | One-time "Implementation and data verification" | Wording |
|---|---|---|---|
| Shared (`shared`) | ₹4,999 | ₹15,000 | Your school runs as a separate, isolated school on the managed SchoolOS platform in AWS Mumbai. |
| Dedicated (`dedicated`) | ₹9,900 | ₹49,000 | A managed, isolated SchoolOS environment with your own domain, a dedicated database and a documented data export. (Never "your own server".) |

| AI answer bundle (code) | Answers included a month | Monthly | Each extra answer |
|---|---|---|---|
| Lite (`ai-lite`) | 300 | ₹699 | ₹1.50 |
| Standard (`ai-standard`) | 1,000 | ₹1,499 | ₹1.50 |
| High (`ai-high`) | 3,000 | ₹3,499 | ₹1.50 |

- **One-time fee:** charged once, on the subscription's first invoice (the draft made at activation, §10.1). A new draft gets the line when no live (non-void) invoice of the subscription carries one, so a voided first invoice moves it to the next new invoice and nothing charges it twice. To waive it, keep the line and add an equal discount line.
- **AI answer bundles** (`GET /platform/ai-bundles`, read with the plans permission): a monthly add-on with an included number of AI answers a calendar month and a price per extra answer. Never "unlimited"; schools never see tokens. Rows are versioned and frozen like plans (a trigger allows only published → retired and refuses deletes); a new price is a new version from a catalogue migration. The plans screen lists them under the plans.

### 5.7 Subscriptions
*Permission:* read `platform.subscriptions.read`; actions `platform.subscriptions.manage` (ᴿ).
List with filters by status; each row shows the plan (and its one-time fee, "on the first invoice") and the AI answer bundle with the month it counts from. Actions: activate (trial → active), extend trial, change plan (takes effect at the next period; no proration in M0), **choose, change or remove the AI answer bundle** (monthly plans only, `409 ai_bundle_needs_monthly_plan`; a new bundle counts from the first full calendar month after today, a trial's from the month after activation, so trial answers are free (while in trial there are no quota alerts, extra answers or overage shown, FR-DDA-156); a change applies to the next invoice and to any month not yet billed, nothing is prorated; the school's **AI budget follows the bundle at once**, see below), set, change or remove a negotiated price (reason required; built in the operator UI, see below), **suspend** (only from `past_due` after the grace period, §9), reactivate, cancel. The screen shows whether today falls inside a protected board-exam window (§9.3).

**A change reaches the coming period's draft (wave Y1; FR-PYR-001..002).** The monthly run drafts a period weeks before it starts. A plan change, a negotiated price and an AI bundle change therefore discard that draft and make it again in the same transaction (audited `invoice.draft_discarded`, cause `subscription_changed`), so the draft, the school's own estimate and the subscription agree. A draft an operator edited, or one on a group's consolidated invoice, is never thrown away: `409 next_period_draft_edited` (discard it first). When the coming period already has a numbered invoice (the school's own, or its group's consolidated invoice that bills it; FR-DDA-150), a plan change and a cancellation answer `409 next_period_invoiced`: void it, or wait until that period has started; a price or bundle change then applies to the invoice after it.

**Keep and start (wave Y1; FR-PYR-005..006).** A cancellation waiting for the period end can be taken back (**Keep subscription**, `POST …/{sub_id}/keep`). A school without a live subscription (its trial was ended or its plan cancelled) gets a new one on its Plan & subscription tab (**Start subscription**, `POST /platform/tenants/{tenant_id}/subscription`: plan of its tier, paid from today or trial, its existing billing account). Refused while an earlier invoice is overdue (`409 overdue_invoices`), while it has a live subscription (`subscription_exists`) and when it is closing (`invalid_state`). It lifts a billing suspension, never a security hold. The plan's one-time fee is charged per subscription (ADR-0038): the new draft carries it, and the operator removes the line when the school already paid it.

**Subscription page (wave F15, D104; FR-PLT-120..121).** Each row of the list (and the school's Subscription tab) links to `/[locale]/platform/subscriptions/{id}` (`GET /platform/subscriptions/{sub_id}`, `platform.subscriptions.read`): plan and next-period plan, status, period, trial end, past-due and grace dates (a warning while past due), cancellation, negotiated price and reason, AI answer bundle, the same actions as the list, and links to the school, its invoices and its audit events, each shown only with the permission that reads it.

**Negotiated price (built, 2026-10-04; FR-PLT-013).** On the school's Plan & subscription tab and the subscriptions list, operators with `platform.subscriptions.manage` (ᴿ) see **Set negotiated price** (or **Change negotiated price** when one is set) and **Remove negotiated price** with a confirm dialog; operators without it see only the current amount. Set calls `PUT /platform/subscriptions/{sub_id}/price-override` with the amount and a reason (10 to 500 characters); remove calls `DELETE`. The amount is entered by the operator in rupees before GST for each billing period, zero or more (₹0 is allowed, for example a free pilot: owner decision 2026-10-04), at most two decimals. It replaces the plan's base price on the subscription line of the coming period's draft and of invoices made from then on (§10.2); per-student lines, the current period's draft and issued invoices do not change. Neither action is two-person or takes an `Idempotency-Key`; both require `If-Match` with the subscription's ETag (the version read when the dialog opened; `400 if_match_required` without it, `412` when stale; AA-13), as do the AI-bundle routes; there is no validity window (from/to). The audit event `subscription.price_override_set` records, on every set, change and clear, `change` (`set`, `changed`, `cleared`), the `plan_id`, the previous and new amounts (null when none) and a SHA-256 of the previous and new reasons (`previous_reason_sha256`, `reason_sha256`, hex written with the letters a-p), so each event is bound to the exact reason given then; the reason text itself stays on the subscription only (the chain holds ids, codes and amounts, never free text; api-auth audit 2026-10-04 hardening note). `SubscriptionOut` returns the reason as `override_reason` (operators only; the school's own billing page uses its own schema), and the Subscription tab shows it under the price (§5.3).

**Suspend for non-payment (built, 2026-10-04; FR-PLT-014).** A **Suspend subscription** action appears only on a `past_due` subscription, for operators with `platform.subscriptions.manage` (ᴿ; hidden from others). It is a *billing* suspension and the wording keeps it apart from the school suspension on the Overview tab (`platform.tenants.suspend`, security or abuse; that dialog now points to the subscription for non-payment). The confirm dialog gives the date the grace period ended and a reason (10 to 500 characters), and states the effect: for a shared-tier school that is active, the school is suspended too (tenant status `suspended`, reason `billing`) and staff can't sign in until the subscription is reactivated; for a dedicated school only the subscription changes, and its environment is not switched off from here. A `platform_owner` also sees a checkbox to approve a suspension inside a protected board-exam window (`exam_window_override`, §9.3); the API ignores it for anyone else. `POST /platform/subscriptions/{sub_id}/suspend` is not two-person and takes no `If-Match` or `Idempotency-Key`; refusals read in plain words: `409 grace_not_over`, `409 exam_window`, `409 invalid_state`, and 428 step-up. **Reactivate** (`POST …/reactivate`, already on the screen) now says overdue invoices must be paid first (`409 overdue_invoices`); for a school suspended for billing it lifts the school suspension too.

**The school's AI budget follows its bundle (owner decision 2026-10-03; ADR-0038 amendment C1, ADR-0020 amendment B3).** After a bundle is chosen, changed or removed, the control plane hands the bundle's included answers (one number, nothing else) to a shared-tier school with `tenancy.service.set_ai_answer_allowance`, which writes it in the school's own session and audits `tenant.ai_allowance_set` in the school's chain. Ask then caps the school's monthly AI spend at included answers × $0.06 × 1.5 at `usd_inr_rate` (`knowledge/config/models.yaml` → `budget.bundle`; about ₹2,591 / ₹8,637 / ₹25,912 for Lite / Standard / High) instead of the school's own `ai_monthly_budget_inr`, which applies only without a bundle. The write runs after the platform transaction; if it fails (`platform.ai_allowance.sync_failed`, ids only) the operator's action stands and the daily usage collector (§11) reconciles every live school. Dedicated hosts receive the same number in the signed heartbeat answer and apply it through the same call (§12.4, ADR-0058).

**"Remember this" replies are free (lead decision D50, ADR-0038 amendment 2026-11-04).** A reply to a "remember that ..." instruction in Ask (`kb.queries.route = 'memory'`) calls no answer model, so it never counts against the bundle: neither in the school's live count (`GET /knowledge/usage`) nor in the collector's billed count (§11), the heartbeat's `ai_answers` or the quota alerts (§5.10). The rule is `ai_answers.excluded_routes` (`[memory]`) in `billing.yaml`, kept equal to `budget.bundle.excluded_routes` in `knowledge/config/models.yaml` by a test.

### 5.8 Invoices and billing accounts
*Permission:* read `platform.invoices.read`; actions `platform.invoices.manage`.
- **Invoice list:** number, school, period, issue date, due date, total, paid, status; filters by status, financial year, school.
- **Invoice detail:** supplier and recipient blocks (legal names, GSTINs, addresses, place of supply), lines (description, SAC, quantity, unit price, amount), taxable value, CGST/SGST or IGST, total, payments, balance due.
- **Actions:** edit draft lines; discard draft (a draft that bills service from after its subscription ended is never issued: 409 `after_subscription_end`, FR-DDA-149); **create a draft for one period by hand** on the subscription's page (§5.7; FR-UX-ERR-005: days, plan and price shown first, a covered period refused, and one that starts inside the current period and runs into the next (409 `runs_into_next_period`, FR-PLT-149), `If-Match`), e.g. for the period in which a suspended school came back: bill the whole period and change its price line; **issue** (assigns the next number, freezes the invoice); **void** (issued, unpaid; reason required; number is kept); record payment and reverse a payment (§5.9); **download PDF** of any numbered invoice (§5.8.1).
- **Billing account** (edit with `platform.subscriptions.manage`, ᴿ): legal name, GSTIN (validated format; its first two digits must match the state code), PAN (optional), billing email, billing contact name and phone, address, district, PIN code, state code, PO reference. Changes apply to future invoices only; issued invoices keep their snapshot.

### 5.8.1 Invoice PDFs (M1)

> **Template v0: pending CA review** (§19 Q2, Q3, Q11-Q13). The layout, wording, SAC code and number format must be confirmed by the supplier's chartered accountant before the first paid invoice. The marker lives here and in `billing.yaml`, never on the PDF. Synthetic samples for the CA, rendered from the same template and renderer settings: [`samples/invoice-template-v0-sample.pdf`](samples/invoice-template-v0-sample.pdf) and its HTML [`samples/invoice-template-v0-sample.html`](samples/invoice-template-v0-sample.html) (synthetic supplier and school; intra-state CGST + SGST, a per-student line and a discount).

- **What is printed** (CGST Rule 46): title "Tax Invoice"; supplier legal name, registered address (`SOS_BILLING_SUPPLIER_ADDRESS`, `;` separates lines) and GSTIN; invoice number (at most 16 characters) and date, due date, service period; recipient (the school's billing entity) legal name, address and GSTIN ("Unregistered" when empty); state codes with names and the place of supply; per line: description, SAC, quantity, rate, GST rate, taxable value; taxable value, CGST + SGST (intra-state) or IGST (inter-state) with the rate, total; amount in words (Indian system); "tax payable on reverse charge: No"; invoice notes; a zero-rate note when every line has GST 0 (§19 Q3); a signatory block; "computer-generated invoice". A4 portrait, bundled font (only while Telugu is shown; none while it is hidden, ADR-0036), JavaScript off, no network (ADR-0025). **English only** (a tax document for the school's accounts office; the panel itself stays bilingual, §3 principle 7; Telugu labels are Q12). No student data: only the invoice snapshot taken at issue (supplier, billing entity, lines, totals).
- **When:** every numbered invoice (issued, paid or void) gets exactly one PDF. The beat task `billing.render_invoice_pdfs` (every minute, queue `pdf`, the Chromium workers) renders those without one, oldest first, 20 per run; a failure is logged (IDs and error type) and retried on the next run. The worker refuses to render in staging/prod while the supplier address is the dev placeholder. Drafts never have a PDF.
- **Idempotent per invoice:** `platform.invoice_pdfs` (primary key `invoice_id`) records template version, object key, SHA-256 and size in the same transaction as `invoice.pdf_rendered`. Each render writes its own object; a render that loses the insert deletes its object. The table is append-only (`sos_platform` has SELECT and INSERT only; a trigger refuses UPDATE, DELETE and TRUNCATE). A voided invoice keeps its original PDF (the list shows the void).
- **Where:** the control-plane bucket/prefix `platform/invoices/<financial_year>/<invoice_id>/<render_id>.pdf` (`SOS_PLATFORM_INVOICE_BUCKET`, default the files bucket), never under a school prefix, so offboarding keeps invoices as business records (ADR-0017 Amendment 2026-09-28).
- **Download:** `GET /platform/invoices/{id}/download-url` (`platform.invoices.read`): a presigned GET of at most 5 minutes with `Content-Disposition: attachment` and the file name `invoice-SOS-26-27-000123.pdf`; `409 invoice_draft` for a draft, `409 invoice_pdf_pending` until rendered, 404 for an unknown ID; audited as `invoice.pdf_downloaded`. Emailing PDFs to schools and the school-side download are not built (§5.18, §19 Q13).

### 5.9 Payments
*Permission:* `platform.invoices.manage`.
M0 has one provider, `manual`: a billing admin records a payment against an issued invoice: method (bank transfer, UPI, cheque, other), amount, received date, reference (UTR, UPI reference or cheque number), TDS deducted by the school (if any), notes. Partial payments are allowed. The invoice becomes `paid` when payments plus TDS cover the total.

- **List:** `GET /platform/invoices/{invoice_id}/payments` (`platform.invoices.read`) returns the invoice's payments as a plain list (like `/tenants/{id}/usage`), newest received first, reversed ones included; 404 for an unknown invoice. Each `PaymentOut` has amount, TDS, method, received date, reference and notes (operator-entered), `status` (`recorded`/`reversed`), `recorded_by`/`recorded_at`, `reversed_by`/`reversed_at`/`reversal_reason`, and `recorded_by_name`/`reversed_by_name` (the operators' display names from `platform.operators`; no school data). Reads are not audited, like the other invoice reads.
- **Reverse:** a payment recorded in error (or a bounced cheque) is **reversed** with a reason of 10–500 characters, never deleted: `POST /platform/payments/{payment_id}/reverse` (`platform.invoices.manage`; no step-up, not two-person); only a `recorded` payment, else `409 invalid_state`; audited as `payment.reversed`. The response is the updated `PaymentOut`. The invoice is re-settled in the same transaction: a payment is always more than ₹0 and payments can never exceed the balance, so the invoice is **`issued`** afterwards (a `paid` one goes back to `issued`) and its balance due rises by the payment's amount plus TDS. The subscription's status is not changed at once: if the due date has passed, the daily sweep (`billing.daily`) marks it `past_due` with the grace period (§9); nothing is suspended automatically. Nothing is sent to the school; its Plan & billing page shows the amount as due again.
- **Operator UI:** the invoice number in every invoice table opens `/platform/invoices/{id}`: period, dates, total, amount received, TDS, balance due, the PDF and a **Payments** table (received date, amount and TDS, method, reference, recorded by, a Recorded/Reversed pill; reversed rows show who reversed them, when and why). **Reverse payment** is offered on recorded payments to operators with `platform.invoices.manage`; its dialog says the invoice goes back to Issued (unpaid) and by how much its balance rises, that the school is not told automatically, and when the subscription becomes past due. After a reversal (or a `409`/`404` that means the list is stale) the invoice and its payments are fetched again. Supplier/recipient blocks and lines are on the PDF; the page does not repeat them yet.

**Online payment (FA-13; ADR-0016; FR-PAY-017..030).** SchoolOS is the merchant for its own invoices: a payment link is on **SchoolOS's** Razorpay account (`SOS_PLATFORM_RAZORPAY_*`), never a school's. Off until `SOS_PLATFORM_PAYMENTS_ENABLED` (shared tier only); links only, no UPI Autopay or e-mandate (lead default D87).

- **Links:** `GET /platform/invoices/{id}/payment-links` (`platform.invoices.read`; `{enabled, data}` newest first) and `POST` (`platform.invoices.manage`, `Idempotency-Key`): one `active` link per issued invoice for its balance due (409 `online_payments_off`, `invalid_state`, `link_exists`, `invoice_changed`; 502 `payment_link_failed`; 503 when Razorpay does not answer). The link has no customer object and Razorpay sends nothing; it expires after `payment_links.expiry_days` (30). `POST /platform/payment-links/{id}/cancel` cancels at Razorpay first; `POST /platform/payment-links/{id}/check` re-fetches a link and applies a captured payment the webhook missed. Audit `payment_link.created`, `payment_link.cancelled`, `payment_link.needs_review`, `payment.online_received`.
- **Webhook:** `POST /api/v1/webhooks/schoolos-billing` (`require_webhook_signature("razorpay_schoolos")`, public allowlist): only `payment_link.paid`, ids only; the link and the payment are re-fetched and must be captured, of the link's amount and order, before a `platform.payments` row (provider `razorpay`, method `upi`/`online`, `recorded_by` NULL) is written and the invoice is re-settled as for a manual payment. Replays and repeats change nothing (unique `(provider, provider_payment_id)`). A payment that no longer fits (invoice voided or settled by hand, balance lower than the link) leaves the link **Needs review** with the reason; refund it in Razorpay's dashboard (refunds are not built).
- **Operator UI:** an **Online payment** card under Payments on `/platform/invoices/{id}`: "Create payment link" (when enabled, issued, a balance and no active link), the links (created and payable-until dates, amount, status pill, the short link with "Copy link" while active, the review reason), "Cancel link" on the active one, and "Check payment" on every link not yet paid or under review (an expired or cancelled link may have been paid first). Online payments appear in the Payments table as "Online (Razorpay)" or UPI, recorded by "Razorpay (automatic)", and can be reversed like any payment.
- **School:** the Plan & billing page shows **Pay online** (new tab, Razorpay's hosts only) for an open invoice whose active link asks exactly the amount still to pay (`payment_url` of `GET /api/v1/tenant/billing/invoices`).

### 5.8b Billing e-mails: payment reminders and usage thresholds (wave F11; FR-PLT-019, FR-PLT-021; FR-PLT-061..069, FR-PLT-080..082; lead decision D94, PO to confirm)
*Permission:* `platform.invoices.read` to see an invoice's reminders; `platform.invoices.manage` to pause and resume them (no new permission, no step-up, one operator).

The control plane now e-mails the school's **billing contact**: the billing account's `billing_email` (the school's own account, or its group's for a consolidated invoice; §5.6, §5.9a). The billing contact is not a SchoolOS user, so these e-mails come from the control plane, not from the school-side pulls of §5.10 (which keep e-mailing the owner and principal at 100 %, D70). The transport is the invitation e-mail provider (`app.notifications.email`; `SOS_EMAIL_PROVIDER`, SES in staging and production; ADR-0020 amendment of D94: only the transport, pinned in `tests/platform/test_boundaries.py`). **While no provider is configured nothing is sent or recorded**, like the invitations. One daily beat task, `billing.send_emails` (09:00 IST, shared deployment only, after `billing.daily` and the usage collector), does both kinds. Templates: `app/platform/email_templates.yaml` (`version` 2, plain English like the invoice PDF, exactly the declared placeholders; no student, guardian or staff data; never the AI cost or tokens).

- **Payment reminders (FR-PLT-019).** Steps from `billing.yaml` `billing_emails.invoice_reminders.schedule`: `issued` (the issue date), `due_soon` (3 days before due), `due_today`, `overdue_7`, `overdue_14`. Each day the job takes every issued invoice with a balance due whose reminders are not paused, and sends the latest step whose day is today or up to `catch_up_days` (2) earlier and not before the issue date. Each step goes **once**: `platform.invoice_reminders` is unique per invoice and step; the row is claimed (`sending`) and committed before the provider is called, then settled `sent`, `outcome_unknown` or `rejected` with the audit event `invoice.reminder_emailed` (system; invoice number, step, template, outcome, `with_payment_link`) in the same transaction. A provider failure that certainly did not send releases the claim, so a later run inside the window tries again; a time-out or a crash leaves `outcome_unknown` and is never sent again. Paid, void and draft invoices get nothing; neither do schools that are `offboarding` or `deleted` (`skip_school_statuses`); suspended schools are reminded (paying lifts a billing suspension). The e-mail gives the recipient's legal name, invoice number, amount still due (₹ with Indian grouping), due date and service period (first day to last day billed, as on the invoice); the overdue ones say how many days overdue and that nothing has been switched off, or, for a suspended school, that its access is paused (FR-DDA-154). The first reminder points to the school's Plan and billing page only when that page lists the invoice (shared platform, not a group's invoice; FR-DDA-155). While `SOS_PLATFORM_PAYMENTS_ENABLED` is on and the invoice has an active, unexpired payment link (§5.9) asking exactly the balance due, the link and its payable-until date are in the e-mail; otherwise it says to quote the invoice number and to ask SchoolOS support for the bank details if the invoice copy does not show them (FR-DDA-155).
- **Reminder history and pause (FR-PLT-067, FR-PLT-068).** `GET /platform/invoices/{id}/reminders` lists every step with its day, status (`sent` with `sent_at`, `outcome_unknown`, `rejected`, `scheduled`, `not_sent`) and whether the payment link was included, plus `enabled` and the pause. `POST …/reminders/pause` (reason 10-500 characters) and `POST …/reminders/resume` stop and restart one issued invoice's reminders (`platform.invoice_reminder_pauses`; 409 `invalid_state`, `already_paused`, `not_paused`); audited `invoice.reminders_paused` / `invoice.reminders_resumed` (invoice number only; the reason stays on the pause row). Steps whose day passes while paused are not sent later than the catch-up window. The operator invoice page `/platform/invoices/{id}` has a "Payment reminders" card (wave F11-F): each step with its day, status and payment link, an e-mail-off note, the pause with who, when and why, and Pause / Resume for `platform.invoices.manage`.
- **Usage thresholds to the billing contact (FR-PLT-021, FR-PLT-069..072).** The same job e-mails each new crossing in `platform.usage_threshold_events` (plan limits and the AI answer bundle, 80 % and 100 %; §5.10) not older than `threshold_emails.max_age_days` (3), once per crossing (`platform.usage_threshold_emails`, same claim and outcome rules; audit `usage.threshold_emailed`: metric, threshold, period, template, outcome). When 80 % and 100 % of the same metric and period are both new only 100 % is sent (80 % recorded `superseded`). Templates `usage_threshold.limit_near`, `limit_reached`, `ai_answers_near`, `ai_answers_used_up`: the school's name, the metric (or the included answers) and the percentage; they say limits never block work. Operators keep the console (tile, lists) and the `platform.usage.threshold_crossed` log line; no operator e-mail digest (D94).
- **Trial end (§9.2; FR-SHW-043).** The same job e-mails the billing contact of a school in trial 14 and 3 days before the trial ends (`billing.yaml` `billing_emails.trial_reminders`), once per step and end date (`platform.trial_reminders`, same claim and outcome rules; audit `subscription.trial_reminder_emailed`: step, end date, template, outcome), so an extended trial is reminded again. A step missed by more than 2 days, one before the trial began, and anything on or after the end is never sent; suspended, offboarding and deleted schools get none. Template `trial_reminder.ends_soon`: nothing is switched off by itself and there is no invoice for the trial. *(Lead decision D116, PO to confirm.)*
- Addresses, subjects and bodies are never logged, audited or stored (log lines `platform.billing_email.reminder` / `.trial_reminder` / `.threshold` / `.skipped` / `.failed` carry IDs, the template key and outcome codes only). Not built: e-mailing the invoice PDF (§19 Q13).

### 5.9a School groups and consolidated invoices (FA-09; ADR-0069; FR-PLT-035..051)
*Permission:* `platform.groups.read` to view (platform_owner, billing_admin, platform_viewer); `platform.groups.manage` (ᴿ) to create, edit and archive a group, attach and detach schools and set its billing account (platform_owner, billing_admin). The consolidated invoice uses `platform.invoices.read` (preview) and `platform.invoices.manage` (draft, issue, payments, void). No two-person rule (roles.yaml names none for billing; lead default, pinned by a test).

A **school group** is a trust, society or company that runs several schools (`platform.school_groups`): name (unique), legal name, kind (`trust`, `society`, `company`, `other`), optional GSTIN and PAN, operator notes, status `active` or `archived` (only once no school is attached). Operators attach schools to it (`platform.school_group_members`; a school is in at most one group; a school that is offboarding or deleted is refused; at most `groups.max_schools`, 50). The group page lists its schools in attach order with code, tier, school status and live subscription status: platform rows only, nothing from the school.

**Group billing account.** A group may have one billing account (the school account's fields and GST checks; `PUT /platform/groups/{id}/billing-account`, 201 on create, `If-Match` once it exists). Without one, its schools are invoiced one by one as before.

**Consolidated invoice.** The monthly run keeps drafting per subscription (§10). On the group page the operator picks a month and sees a **preview** (`GET …/invoice-preview?month=YYYY-MM`, nothing written): every free draft of the group's schools whose period starts in that month, one block of lines per school (`<school>: <line>`), the group discount and GST on the whole invoice at the group's place of supply; schools left out say why (`no_draft`, `already_billed`, `closing`). **Make draft invoice** (`POST …/invoices {month}`) creates one draft of the group (`group_id`, no `tenant_id` or `subscription_id`) made out to the group's billing account, and marks each school draft it bills (`consolidated_into_id`). A marked draft stays a draft (so the overlap, one-time fee and overage-month rules keep holding) and cannot be edited, issued or discarded (409 `consolidated`); the group draft's lines cannot be edited (409 `group_invoice_lines`; discard and make it again). The draft is then issued, numbered in the same gapless series, downloaded as PDF, paid by hand or by payment link, and voided on the ordinary invoice page; discarding or voiding it frees the school drafts. An overdue group invoice makes each billed school's subscription past due and paying it clears them (suspension stays manual, §9.3).

**Group discount** (`billing.yaml` `groups.discount`, `verified: false`, PENDING PRODUCT OWNER): the school at position *p* on the invoice (attach order) gets the percentage of the highest band whose `from_school` *p* reaches (default 5 % from the 2nd school, 10 % from the 5th) off its `subscription` and `per_student` lines, one `discount` line per SAC and GST rate, half-up to paise, before GST. The preview and the console show the rule is unconfirmed.

**What a school sees.** Nothing new: a group invoice has no `tenant_id`, so the school's Plan and billing page (§5.18), `core.current_subscription()` and the dedicated-host billing summary leave it out (it names the other schools). A month billed through the group shows no invoice on the school's page (owner question, ADR-0069).

Audit: `group.created`, `group.updated`, `group.school_attached` / `group.school_detached` (school as subject), `billing_account.created` / `updated` (with `group_id`), `invoice.group_created`, then the ordinary invoice and payment actions. Out of scope: the overview for the trust's own people, group circulars and a group dedicated host (FA-09 parts 2-4).

### 5.10 Usage and quotas
*Permission:* `platform.usage.read`.
Daily aggregates per school: active users, staff users, active students, storage (with the generated-files part as its own column: certificates, receipts, report cards, exports, print jobs, full data exports; FR-PLT-077), documents, AI queries, AI tokens and AI cost. Each metric shows its plan limit and a bar at 80% and 100%. Crossing 80% or 100% is recorded once per metric per billing period (`platform.usage_threshold_events`, `period_start` = the subscription's `current_period_start`), audited (`usage.limit_threshold_crossed`) and logged (`platform.usage.threshold_crossed`).

**Plan-limit crossings delivered** (D57; FR-PLT-021). *Operators:* `GET /platform/usage/limit-alerts?period=current|previous` (`platform.usage.read`; default `current`) lists every crossing (school, metric, threshold, value counted, limit, `crossed_at`) in each school's current (or previous) billing period, newest first, for schools with a live (not cancelled) subscription; the usage page shows it above the AI answer quota alerts and the dashboard has a tile (§5.1). Reads are not audited. *Schools:* the hourly school-side pull `notifications.plan_limit_sweep` (`app/notifications/quota_sync.py`, shared deployment only; active and suspended schools, like the AI quota pull) reads the school's highest crossing per metric in its previous and current billing period through `platform.service.plan_limit_alerts_for_school` (metric codes and counts only) and notifies the owner and principal with template `billing.plan_limit` (params `metric`, `threshold`), once per period, metric and threshold through the notification dedupe key `billing.plan_limit:<period_start>:<metric>:<threshold>`. The message says limits never block work (for `ai_budget_inr` it says Ask answers search-only once the AI budget is used up). The previous period is read so a crossing recorded just before the period rolls still reaches the school; the dedupe key stops repeats. No migration was needed. **E-mail at 100 % (D70):** when a 100 % crossing is new for the owner or principal (AI answer bundle used up, or a plan limit reached), the same pull, in the same transaction as the in-app notice, also queues an e-mail through the staff-invitation SES path (§5.2 of docs/10; templates `billing.ai_answers_used_up` and `billing.plan_limit_reached` in `app/notifications/email_templates.yaml`) to each such recipient who is an active member with an address. The notice's dedupe key makes it once per kind, billing period (or month) and recipient, across reruns and the previous-period read; no migration. The outbox event carries IDs only (`user_id`, `template_key`, `notification_id`); the worker reads the counts and codes from the recipient's notice. The e-mail says what was reached, that nothing is switched off (for `ai_budget_inr`: apart from Ask answering search-only) and to open Settings > Plan and billing; it carries the school's name, the included answers and the metric only. Suspended schools are e-mailed like their in-app notice; 80 % stays in-app only; nothing goes to parents; the control plane's own e-mails go only to the billing contact (§5.8b, wave F11). A failure to queue an e-mail is logged (codes only) and leaves the notice in place, without a later retry; a provider failure after commit is retried by the e-mail worker. E-mail must be switched on (`SOS_EMAIL_PROVIDER`); while it is off, nothing is queued and nothing is sent later. **Billing contact (wave F11, D94):** the control plane's daily job also e-mails the school's billing contact at 80 % and 100 % (§5.8b). **Not built:** a daily e-mail digest for operators (D94: the console tile and lists are the operator notice). **Limits never block school work** in M0; the only automatic limit is the existing AI budget, which degrades Ask to search-only (FR-KB-011); with an AI answer bundle that budget is derived from the bundle (§5.7). The AI budget's own 80 % and 100 % alerts are gateway log events `kb.budget.alert_crossed` (`action` `alert` or `exhausted`; docs/06 §12): 100 % is the first call refused for budget in the school's month (owner decision 2026-10-03).

**AI answer quota alerts** (ADR-0038 follow-up, §19 Q16; FR-PLT-020, FR-PLT-030; built F2). For a school with an AI answer bundle, the usage collector (`usage.collect_daily`, and the heartbeat for a dedicated host) calls `usage.check_ai_quota` after each day's aggregates: the first time the month's billable answers ("remember this" replies excluded, D50, §5.7) reach each percentage in `ai_answers.quota_alert_thresholds` (`[80, 100]`, `app/platform/billing.yaml`) of the bundle's included answers, it records a row in `platform.usage_threshold_events` (metric `ai_answers`, period = the calendar month; once per school, month and threshold, safe to re-run), audits `usage.ai_quota_threshold_crossed` (system; `metric`, `threshold`, `month`) and logs `platform.usage.ai_quota_threshold_crossed`. Nothing happens without a bundle or while the month is before `ai_bundle_from`. **Alert only:** nothing is switched off at 100 %; Ask keeps answering and extra answers are billed in arrears (ADR-0038 §3). Operators see the month's alerts (one row per school with its highest threshold, the answers counted and the included answers) through `GET /platform/usage/ai-quota-alerts?month=` (`platform.usage.read`; default this month, IST) on the usage page, and the school detail's AI answers meter (`GET /platform/tenants/{tenant_id}/ai-answers`) shows `quota_alert`. Schools are told in the app (§5.18): the hourly school-side pull `notifications.ai_quota_sweep` (`app/notifications/quota_sync.py`, shared deployment only) reads each school's highest alert of the previous and of the current month through `platform.service.ai_quota_alerts_for_school` and notifies its owner and principal with template `billing.ai_answers_quota` (levels `near` and `used_up`, and `near_last_month` / `used_up_last_month` for last month's; once per month and threshold through the notification dedupe key `billing.ai_quota:<YYYY-MM>:<threshold>`). Reading last month too fixes the month edge (§19 Q16, D57): the last day of a month is collected on the 1st and recorded under that month. A dedicated host has no control plane, so its crossings are seen by operators only. At 100 % the owner and principal are also e-mailed once per month (D70; see plan-limit crossings above); 80 % stays in-app.

### 5.11 Feature flags
*Permission:* read `platform.flags.read`; change `platform.flags.manage` (ᴿ).
Global flags (on/off with optional % rollout) and per-school overrides. The school app reads flags from `platform.feature_flags` (its only grant on the `platform` schema). Evaluation: a school override wins; otherwise the global value, and for a % rollout the school is in when `hash(flag_key, tenant_id) mod 100 < rollout_percent`. Every change is audited with before/after values.

**Public override functions** (FR-PLT-022; built F2). Other modules and dev tooling set or remove one school's override through `platform.service.set_school_flag_override(key, tenant_id, enabled, *, source)` and `clear_school_flag_override(key, tenant_id, *, source)` (`app/platform/flags.py`), not through the operator routes. They act as the system actor, audit `flag.override_set` / `flag.override_removed` on the platform chain with `source`, set an absolute value (no `If-Match`; a no-op writes nothing) and return whether anything changed. They work for any school the database knows, including a shared-tier school without a `platform.deployments` row (checked through `tenancy.list_tenant_ids`); a malformed key is 422 `invalid_flag_key` and an unknown school 404. The finance seeder (`app/devtools/finance_seeder.py`) uses them.

### 5.12 Fleet
*Permission:* read `platform.fleet.read`; change `platform.fleet.manage` (ᴿ).
One row per deployment: school, mode, region, host (EC2 instance ID), hostname and custom domain, running version, target version, last heartbeat, status, backup status, TLS certificate expiry. Actions: set target version, set or change custom domain, rotate heartbeat key, mark decommissioned. Details in §12.

**Deployment page (wave F14; FR-PLT-115..117; lead decision D101).** Each row links ("Deployment details") to `/[locale]/platform/fleet/{id}` (`GET /platform/deployments/{id}`, `platform.fleet.read`; hidden and not requested without it): **Health** (status, last heartbeat age and time, the school and its status), **Version** (running and target, "upgrade pending" while they differ), **Where it runs** (mode, region, backup region, hostname, custom domain, EC2 instance ID), **Heartbeat key** (current and next key id, "rotation in progress" while a next key is set; ids only, a new key is shown once by the rotate dialog) and the same fleet actions as the row (`platform.fleet.manage`, step-up). For a dedicated deployment a **WhatsApp relay** card (`GET /platform/deployments/{id}/whatsapp-relay`, `platform.fleet.read`): state, WABA id, callback URL while on, host key fingerprint and registration time, last pull, waiting deliveries (a count and the oldest time), with the "relay server is off" notice and the "host stopped pulling" warning; switching the relay stays on the WhatsApp relay screen (linked). A shared deployment asks nothing about the relay. An unknown id shows "not found" with the way back to Fleet. Read-only apart from the existing actions; control-plane data only.

### 5.13 Announcements
*Permission:* `platform.announcements.manage` (viewing needs any platform role).

**Critical banners are two-person** (audit 2026-10-05 hardening, owner decision 2026-10-07). A `critical` announcement saved as scheduled (new or edited) is stored as `pending_approval` with `submitted_by`/`submitted_at`; schools do not see it. A different operator holding `platform.announcements.manage` approves it with `POST /platform/announcements/{id}/approve` (→ `scheduled`, `approved_by`/`approved_at`; audit `announcement.approved`), under the rules of §5.19 (`409 same_operator`, `request_expired`, `requester_not_authorised`, `approver_not_eligible`). Any later change sends it back for approval; cancelling withdraws it. The DB CHECK `announcements_critical_two_person` (migration `0049_open_items`, `NOT VALID` so older banners stay readable) refuses a scheduled critical banner without a second operator. Info, maintenance and warning banners stay single-operator. The list shows **Waiting for approval**, the approve-by time and an **Approve** button.
Bilingual banners (English and Telugu title and body; **while Telugu is hidden (ADR-0036, `SOS_TELUGU_ENABLED` off) only the English title and body are required**: an empty Telugu text is stored as the English one on create (the columns are `NOT NULL`), an update keeps the stored one, and the operator list and the school-side feed return `title_te`/`body_te` empty), severity (info, maintenance, warning, critical), audience (all schools, one tier, or listed schools), start and end time (IST shown, UTC stored). Delivery in §14.

**Edit** (built 2026-10-04). Every announcement that has not ended and is not cancelled shows **Edit** to holders of `platform.announcements.manage` (hidden from other operators). The dialog has the same fields and limits as a new announcement, filled from the stored one (times shown in IST), and sends `PATCH /platform/announcements/{id}` with `If-Match` (the version the operator opened). The API replaces the whole banner (the body is `AnnouncementIn`, not a partial update), so the web sends every field; while Telugu is hidden it sends the Telugu texts empty so the stored ones are kept. Draft, scheduled and live announcements can be edited. **An announcement that has ended is read-only** (owner decision 2026-10-04): once its end time has passed (`ends_at <= now`, server clock, UTC; the same rule that stops the school-side banner, which shows while `starts_at <= now < ends_at`) the API refuses the edit with 409 `invalid_state`, whatever its stored status (a draft whose window has passed has ended too), and a new window does not reopen it: create a new announcement instead. A cancelled one cannot be edited either (409 `invalid_state`). **Cancel** follows the same rule (owner decision 2026-10-04: an ended announcement is fully read-only): `POST /platform/announcements/{id}/cancel` on an ended announcement answers 409 `invalid_state` ("An announcement that has ended cannot change.", checked after the 404, nothing stored); cancelling one that is already cancelled still returns it unchanged (200), ended or not. If it ends while the cancel dialog is open, the 409 is explained in the dialog ("This announcement can't be changed any more") and the list refreshes, as for an edit. An edit may move the end to now or earlier ("end now"), as a new announcement may have any window whose end follows its start; from then on it is read-only. The operator list shows such an announcement as **Ended** (derived from its end time in the browser and re-read every minute) and offers neither **Edit** nor **Cancel**. No step-up (the permission has `step_up: false`) and no `Idempotency-Key` (the update is idempotent with `If-Match`). Someone else's change first (412 `precondition_failed`), or the announcement ending or being cancelled while the dialog is open (409), refreshes the list and says so in plain language (the dialog stays open with the explanation; the refreshed row shows its new status without **Edit**); 422 errors show on their fields. Pinned by `apps/web/src/features/platform/announcements.test.tsx`.

### 5.14 Support tickets
*Permission:* read `platform.support.read`; act `platform.support.manage`.
Queue with SLA timers, filters by status, priority, school, assignee. Ticket view: subject, category, messages, internal notes, status history. Details in §15.

### 5.15 Break-glass requests
*Permission:* `platform.breakglass.request` to create (M1); any platform role to view the list.
M0 shows the list and status of requests (requested, approved, active, expired, revoked, denied) with school, reason, scope and times. The approval workflow lives in the school app (07 §6.4) and arrives in M1. Emergency access without school approval needs `platform.breakglass.emergency` (ᴿ, two-person) and is reported to the school within 24 hours. **Using an active grant** (ADR-0080 decision 11; how it works and what it proves: 07 §6.4): the list gives the operator who asked, and nobody else, `open_url` on an `active` request, the address of the school's own host (`app_origin`, or the deployment's `hostname` on the dedicated tier), behind the button **Open the school**. It comes back to `/platform/break-glass/open`, which asks "Confirm it's you" when the last confirmation is older than 5 minutes, calls `POST /platform/break-glass-requests/{id}/handover` and goes on to the school. The school app shows a read-only "SchoolOS support" banner and a sign-out button. The session start is recorded as `breakglass.session_started` in both chains. Without private keys in `SOS_SUPPORT_ASSERTION_KEYS` the hand-over answers `409 support_handover_off` (fail closed). A dedicated school does not receive requests yet. **Emergency rules (audit 2026-10-05 A-13):** `emergency=true` needs `reason_code` `security_incident` or `legal_obligation` (422 otherwise); both confirmations must come within the request lifetime (`confirm_by` in the list), and the second re-checks the first confirmer and its own role age (§5.19). A request still `requested` can be **withdrawn** (`POST /platform/break-glass-requests/{id}/withdraw`, `platform.breakglass.request`; audit `breakglass.withdrawn`): it ends as `revoked`, the school stops seeing it and a school approval answers `409 request_withdrawn`.

### 5.15a Incidents (R3-1B; ADR-0050)
*Permission:* `platform.incidents.read` to view (platform_owner, platform_engineer, support_agent, platform_viewer); `platform.incidents.manage` (ᴿ, two-person) to open, update and confirm (platform_owner, platform_engineer).
SchoolOS's own incident records: T0 (noticed), severity P1-P4, status, status (`open`, `contained`, `resolved`, `closed`), a summary of **categories and counts only** (10-500 characters; a run of 6 or more digits or an e-mail address is refused, in the form and by the database), CERT-In flag with its clock (T0 + 6 h) and report time, lead operator. Affected schools: category codes, approximate number of people, window; two different operators confirm the list (two-person rules of §5.19); adding a school clears a first confirmation, and the list is frozen after the second. Each shared-tier school's worker then pulls the notice into its breach register (school notified when pulled; clock confirmation + 24 h); for a dedicated school the operator records the phone or e-mail notice (`notified_tenant_ids`). Everything is in the platform audit chain; never a name, number or record.

**Closed incidents (lead decision D48, 2026-11-01; ADR-0054; built R3-2F, migration `0068_incident_reopen`).** Once an incident is `closed` it is locked: `PATCH`, adding a school and confirming answer 409 `incident_closed`, and the console shows the record read-only with a "Reopen" card. Reopening is its own action: one operator with `platform.incidents.manage` (ᴿ) asks with a reason (the summary rule: 10-500 characters, categories and counts only, no run of 6+ digits, no e-mail address or Aadhaar number); a second, different eligible operator confirms within the two-person window (the rules of §5.19, `two_person_request_ttl_hours`), and the status goes back to `open`; a waiting (or expired) request can be withdrawn and the incident stays closed. One live request at a time (409 `reopen_requested`; an expired one is replaced, FR-PLT-142). The record shows who asked, when, the reason and `reopen_confirm_by`. Audit `incident.reopen_requested`, `incident.reopened`, `incident.reopen_withdrawn` (never the reason text). The database keeps a pending request only on a closed incident, with all three columns set together and the reason checked like the summary (docs/05 §16.3).

**Close gate (lead decision D49 part 1, 2026-11-01; built R3-2G).** `PATCH` with `status: closed` answers 409 `incident_cert_in_unreported` while CERT-In reporting is required and `cert_in_reported_at` is not recorded, and 409 `incident_school_not_notified` while an affected school has no `school_notified_at`; the school check applies only once the school list is two-operator confirmed (an unconfirmed list was never sent to anyone). One `PATCH` may record the missing facts (`cert_in_reported_at`, `cert_in_required: false`, `notified_tenant_ids`) and close in the same request. `IncidentOut.close_blocked_by` lists the codes a close would meet now (empty when it can be closed), so the console shows why before the operator submits.

**Reopen reaches the schools (D49 part 3; built R3-2G, migration `0069_incident_reopen_notice`).** A confirmed reopen counts up `reopen_count` and sets `last_reopened_at` on `platform.incidents` (audit `incident.reopened` with `reopen`). Each affected school row keeps `reopen_pulled` / `reopen_pulled_at` (`IncidentSchoolOut`): a shared-tier school whose `reopen_pulled` is behind the incident's `reopen_count` gets the notice again on its next pull, carrying `reopen_seq` and `reopened_at`. The school side (`breach_service.record_processor_reopen`) records the reopen on its breach once (`platform_reopen_seq`, `platform_reopened_at` on `ops.breach_records`; `BreachOut.platform_reopens`, `platform_reopened_at`), puts a closed breach back to `open` for review (`close_reason` kept; the school closes it again as usual), audits `privacy.breach.incident_reopened` (actor `platform`) and sends the urgent notification `privacy.breach.incident_reopened` to the owner and principal. The worker then reports it through `platform.service.record_incident_reopen_pulled` (audit `incident.school_reopen_pulled`, ids and the reopen count). Repeated pulls add nothing. A dedicated-host school has no pull: the operator tells it by phone, e-mail or in person and records that with `POST /platform/incidents/{incident_id}/reopen:told` (`platform.incidents.manage` ᴿ; built F1, D49 open item; FR-DPDP-031, FR-DPDP-032). The body is `tenant_id`, `reopen_seq` (the reopen count the school was told of) and `channel`, how it was told: `phone`, `email` or `in_person` (required; D56: no free-text note, a `note` field answers 422). It sets `reopen_pulled` and `reopen_pulled_at` for that school as a pull would and audits `incident.school_reopen_told` (`source: operator`, `reopen`, `channel`; never free text). Rows audited before D56 keep their note in the append-only chain, but the platform audit viewer and its CSV show only `channel` (null for those rows). No column holds the channel (no migration): the audit event is the record. 404 when the school is not on the incident; 409 `school_pulls` for a shared-tier school (its register pulls the reopen), `reopen_not_pending` when the school has no reopen waiting, `reopen_changed` when the incident's reopen count is no longer `reopen_seq` (reload). It takes no `Idempotency-Key`: a repeat answers 409 `reopen_not_pending`. The incident page offers it on each dedicated school row with a reopen waiting, with a choice of the three channels.

**Clock alerts (D49 part 2; built R3-2G).** Beat task `platform.incident_clock_alerts` (every 300 s, queue `maintenance`, shared deployment only; `app/platform/incident_alerts.py`) checks every incident that is not `closed`: the CERT-In clock (T0 + 6 h while required and not reported) and each unnotified school's notice clock (confirmation + 24 h). A clock with `incident_alerts.due_soon_minutes` (120, `app/platform/billing.yaml`) or less left is `due_soon`; past its deadline it is `overdue`. Each incident × clock (`cert_in`, `school_notice`) × school × stage alerts once: a log line `platform.incident.clock_due_soon` (warning) or `platform.incident.clock_overdue` (error) with the allowlisted log fields `resource_type` `incident`, `resource_id` (the incident id), `action` (the clock), `count` (minutes left, negative when overdue), `outcome` (the stage) and, for a school clock, `tenant_id` (never the summary, a name or a count), and the platform audit event `incident.clock_alert` (`clock`, `stage`, `minutes_left`) in the same transaction, which is also the dedupe key. CloudWatch alarms on both lines (§17; docs/11 runbook "Incident clock due soon / overdue"). **In the console** (built F1): holders of `platform.incidents.read` see the same clocks on the dashboard tile (`DashboardOut.incident_clocks`, §5.1) and as a banner above the incidents list (`GET /platform/incidents/clocks`, `IncidentClockOut`: incident id, severity, clock, stage, `due_at`, `minutes_left` (negative when overdue), and for a school clock `tenant_id` and `tenant_code`; most urgent first). `incident_alerts.open_clocks` reads without locking and never alerts or audits. Ids, codes and times only: never the summary, a school name or a count.

**Drills (wave F11-E; FR-PLT-090..105; migration `0137_drills`; runbook docs/runbooks/drills.md).** An incident opened with `is_drill: true` (a checkbox in the open dialog; frozen afterwards) runs the same timeline, clocks, confirmations and close gate, but never reaches a school (left out of the notice pull, refused by `mark_notice_pulled`) and never alerts the on-call (left out of the clock alerts and the banner). Its page shows a "Drill" badge and a **Drill report** card (`GET /platform/incidents/{id}/drill-report`): the steps with their times (recorded by SchoolOS as they happen, or by hand with `POST …/drill-steps`, `platform.incidents.manage` ᴿ) and the minutes to each deadline of `app/platform/drills.yaml` against its target. A new **Drills** screen (`/[locale]/platform/drills`) shows SchoolOS's **CERT-In point of contact** (`GET`/`PUT /platform/settings/cert-in-contact`, the `PUT` with `If-Match` of the state's `version`, FR-QA5-167; name and role only; designated by `platform.incidents.contact` ᴿ, platform owners) and the **restore drills** (`GET`/`POST /platform/restore-drills`, `GET …/{id}`; `platform.drills.read` / `platform.drills.manage` ᴿ): environment, host label, backup point, failure, restore start and finish, the checklist and result, with the achieved RPO and RTO against the targets. Audit `incident.drill_step_recorded`, `incident.cert_in_contact_designated`, `restore_drill.recorded`. **Restore drill page (wave F13; FR-PLT-113..114; lead decision D99):** each row of the restore drills list (cursor-paged, "Show more") links to `/[locale]/platform/drills/restore/{id}` (`GET /platform/restore-drills/{id}`, `platform.drills.read`; hidden and not requested without it): the facts, RPO and RTO against their targets, the checklist with each result, the result and when it was recorded. Read-only; an unknown id shows "not found".

### 5.16 Operators and roles
*Permission:* `platform.operators.manage` (ᴿ).
Invite (email, name, roles), send the link again, assign or remove roles, send a new-password link, report a lost phone, deactivate. No id is ever typed (FR-ACC-081): SchoolOS makes the operator's account and e-mails them a set-up link that works for 72 hours; they choose a password, set up the authenticator app and are active from that first sign-in. Without e-mail nobody can be invited (`409 email_disabled`). The first operator comes from the admin shell (docs/10 §11.4). An operator cannot change their own roles, deactivate themselves or send themselves a link. At least one active `platform_owner` must remain. Changing roles signs the operator out everywhere. Deactivating deletes their account (password, authenticator, recovery codes, sessions, an open support session too) and takes them off their open tickets (FR-PYR-010). Somebody who returns is invited again with the same email: a new account, the same operator record with its history, and roles granted anew. A **lost phone** needs two other operators (§5.20). Changing roles keeps the original `granted_at`/`granted_by` of every role that stays (only added roles get new rows), because the two-person waiting period counts from the real grant (§5.19, audit 2026-10-05 A-14).

### 5.17 Platform audit log
*Permission:* `platform.audit.read`.
Filter by operator, action, school, date; export CSV; **Verify chain** runs the verification job and shows the result (first bad sequence number if any).

**Job page (wave F15, D104; FR-PLT-118..119).** `/[locale]/platform/jobs/{id}` shows one `platform.job_runs` row through `GET /platform/jobs/{job_id}` (the job's creator or `platform.audit.read`; 404 otherwise): the task in words, status, start and finish times, run key, the counts it recorded and its error; a running job is read again every few seconds. The invoice run dialog (§5.8), the Verify chain result and audit rows about a job link to it. Read-only, control-plane data only.

### 5.18 School-side "Plan & billing" page (FR-PLT-030)
In the **school** app, for holders of `tenant.billing.read` (owner, principal, accountant): current plan, status, period, trial end; usage vs limits (latest daily aggregates); invoices list (number, period, total, status, amount due). Data comes from `core.current_subscription()`, which returns only the current tenant's own records.

**AI answers card** (ADR-0038; built 2026-10-04). `GET /api/v1/tenant/billing` also returns `ai_bundle`: the bundle of that subscription (`code`, `name`, `included_answers` a month, `price_inr` a month and `overage_rate_inr` per extra answer, both ex-GST from the catalogue row), `counts_from` (`ai_bundle_from`), `month_start` (the current calendar month, IST), `answers_used` (billable answers of that month so far, summed from `platform.usage_daily.ai_answers`) and `answers_counted_to` (the last day collected; the collector adds each day the next morning), or `null` without a bundle. `answers_used` is `null` while the month is before `counts_from` (a newly chosen bundle counts from the next month). These are platform rows read by `platform.service.school_ai_bundle(tenant_id, subscription_id)` for the caller's own tenant and the subscription the definer returned (`platform_session`, the same path as announcements and tickets): no tenant-table read, no definer function, no migration. Same permission (`tenant.billing.read`) and suspended-school rules as the rest of the page. The card shows the bundle name, included answers, a usage meter (answers this month of the included number), the bundle price and the price per extra answer (both "plus GST"), and, without a bundle, "No AI answer bundle. Ask SchoolOS support to add one." It shows facts only: no estimate of the overage charge (open question §19 Q21), never tokens. Pinned by `apps/api/tests/platform/test_school_ai_bundle.py` and `apps/web/src/features/school/school.test.tsx`.

**Extra answers and quota alert** (docs/18 R4, F2; FR-PLT-020, FR-PLT-030). `ai_bundle` also carries `extra_answers` (the month's answers above `included_answers` so far) and `overage_so_far_inr` (their ex-GST amount at `overage_rate_inr`, billed in arrears on the next invoice, ADR-0038 §3), both `null` with `answers_used`; the card shows them under the meter once there are extra answers. `quota_alert` is the highest AI answer quota alert (80 or 100) the usage collector recorded for this month, or `null` (§5.10). At 80 the card shows an information message ("80% of this month's answers used": Ask keeps answering, answers above the included number are billed on next month's invoice); at 100 a warning ("All included answers used; extra answers are ₹… each": each extra answer costs the bundle's price per extra answer plus GST, billed on next month's invoice; contact SchoolOS support to change the bundle). The owner and principal are also told by an in-app notification (`billing.ai_answers_quota`, §5.10). Alert only: nothing is switched off.

**Operator meter.** `GET /platform/tenants/{tenant_id}/ai-answers` (`platform.usage.read`; `TenantAiAnswersOut`) returns the same `SchoolAiBundle` numbers for operators on the school detail page (`bundle` `null` without a bundle, 404 for an unknown school). Platform tables only: counts and catalogue prices, never a question, an answer or a person.

On a dedicated host the page shows the billing summary of the last verified heartbeat answer (§12.4, ADR-0058): plan, status, period, amount due and the next invoice, with `summary_as_of` (when it was received), and the usage list: the latest counts the control plane holds for the school (its own heartbeat counts: students, staff users, documents, storage, AI tokens and cost) against the plan's limits, `usage_date` and `usage` of `HbBillingSummary`, built by `app/platform/meters.py` like the shared tier's list (ADR-0076, FR-PLT-071; empty before the first counted day; older hosts ignore the fields). On both tiers `GET /tenant/billing` also carries `stored_files` (`documents_bytes`, `generated_bytes`: the storage of that usage day split into the school's documents and the files SchoolOS generated; `null` while not known; byte counts only, FR-PLT-077, `HbBillingSummary.stored_files` on a dedicated host), shown under the storage meter. There is no AI answer card there, and invoices are sent by email. Before the first verified answer the page says the plan is not available. On both tiers `GET /tenant/billing` carries `next_invoice_on` (the start of the next period not yet invoiced, billed in advance; `null` in trial, while suspended or when the subscription ends at the period end) and `next_invoice_amount_inr` (an estimate including GST of the plan price or override and the AI answer bundle; per-student lines and last month's overage are added when the invoice is drafted).

### 5.19 Two-person requests: expiry, withdrawal, re-checks (audit 2026-10-05 A-13, A-14)

Owner decision 2026-10-07 (the audit's recommendation). The three two-person flows (offboarding
§5.5, emergency break-glass §5.15, critical announcements §5.13) share these rules, implemented
once in `apps/api/app/platform/two_person.py`; the values live in
`apps/api/app/platform/roles.yaml`:

- **Expiry** (`two_person_request_ttl_hours`, 72): the second step must come within 72 hours of
  the request (offboarding: `offboard_requested_at`; break-glass: the request's `created_at`;
  announcement: `submitted_at`), else `409 request_expired`. The detail and list responses carry
  the deadline (`offboard_request_expires_at`, `confirm_by`, `approval_expires_at`). An expired
  request never blocks a new one (FR-PLT-142): offboarding, a legal-hold override and an incident
  reopen are simply asked for again, and after an expired first confirmation of an incident's
  schools the next confirmation, by either operator, counts as the first.
- **Withdrawal**: `POST /platform/tenants/{id}/offboarding:withdraw`
  (`platform.tenants.offboard`; audit `tenant.offboard_withdrawn`), `POST
  /platform/break-glass-requests/{id}/withdraw`, and cancelling a pending announcement. The web
  shows a **Withdraw** button where the request is shown. FR-PLT-142: `POST
  /platform/tenants/{id}/offboarding:hold-override:withdraw` (audit
  `tenant.legal_hold_override_withdrawn`) and `POST /platform/incidents/{id}/confirm:withdraw` (audit
  `incident.confirmation_withdrawn`), each only by the operator who asked (409 `not_requester`).
- **Re-check of the first operator** at the second step: still `active` and still holding the
  permission through a role, else `409 requester_not_authorised` (A leaves or is demoted; B can
  no longer finish alone).
- **Second operator's eligibility** (`two_person_min_role_age_days`, 7): B must have held a role
  granting the permission for at least 7 days, and neither operator's qualifying role may have
  been granted by the other, else `409 approver_not_eligible`. One owner can therefore not invite
  a second account they control, make it an owner and approve their own request with it; nor can
  that account ask and its inviter approve. Making operators' accounts and giving roles
  stay one permission (`platform.operators.manage`): splitting it needs a new catalog permission
  and seed migration, and the grant-source rule above already closes the self-approval path.
- All checks run under the row lock of the request; `same_operator` keeps its service check and
  DB CHECK.
- Tests: `apps/api/tests/platform/test_two_person_requests.py`,
  `apps/web/src/features/platform/two-person.test.tsx`.

### 5.20 Somebody is locked out (I1-5; ADR-0080 decision 8, ADR-0030 D7.7; FR-ACC-084, FR-ACC-092..094)
Two different operators, with the rules of §5.19. `platform.account_recoveries` (§7) holds ids only.

- **A colleague's authenticator** (*Permission:* `platform.operators.manage`, ᴿ): **Lost phone** on the operators page asks (`POST /platform/operators/{id}/two-step-reset`), another operator confirms. Neither can be the colleague. Audit `operator.two_step_reset_requested`, `operator.two_step_reset`.
- **A school's owner** (*Permission:* `platform.identity.recover`, ᴿ 2P): the tab **Locked-out owner** of the school's page lists the owners by name with whether each has a password, an authenticator and a confirmed e-mail (`GET /platform/tenants/{id}/owners`; no address, no sign-in name). The first operator ticks the two checks of the written procedure (docs/10 §11.4) and says what was lost (`POST …/owner-recoveries`); the second confirms (`POST /platform/recoveries/{id}/confirm`) and, for a password, sees the one-time password once. Audit `owner_recovery.requested`, `.done`, `.withdrawn`, each copied to the school's chain (`tenant.owner_recovery_*`), with a notice to the school's owner and principal when asked and when done; the change itself is `auth.password.one_time_issued` or `auth.two_step.reset` in the school's chain. A school on its own server answers `409 dedicated_host`.
- The operators page lists what waits for a second operator (`GET /platform/recoveries`). Who asked can withdraw (404 for anyone else); a request expires after 72 hours and is then in nobody's way.

Tests: `apps/api/tests/platform/test_recovery.py`, `test_operators.py`, `apps/web/src/features/platform/recoveries.test.tsx`.

**An owner who also works at another school** is marked so in the list of owners, and the audit event says it (FR-ACC-028): the same password opens that school, so check the person with it too. The number on this school's contract alone proves nothing about the other one.

## 6. Permissions

Catalog: the `platform.*` entries of `apps/api/app/authz/permissions.yaml` (descriptions, sensitivity, step-up; `is_platform: true`) plus the role matrix and two-person list in `apps/api/app/platform/roles.yaml`. The platform authz tests are generated from them and pin this table (it must stay identical to 07 §6.5). Platform permissions exist in `core.permissions` with `is_platform = true` but can never be granted to tenant roles (CHECK ties the flag to the `platform.` prefix; trigger `role_permissions_not_platform`); platform roles are not `core.roles` rows. ᴿ = step-up MFA within 5 minutes. **2P** = two different operators.

| Permission | platform_owner | platform_engineer | support_agent | billing_admin | platform_viewer |
|---|---|---|---|---|---|
| `platform.tenants.read` | ✓ | ✓ | ✓ | ✓ | ✓ |
| `platform.tenants.provision` ᴿ | ✓ | ✓ | — | — | — |
| `platform.tenants.suspend` ᴿ | ✓ | ✓ | — | — | — |
| `platform.tenants.offboard` ᴿ 2P | ✓ | — | — | — | — |
| `platform.plans.manage` ᴿ | ✓ | — | — | ✓ | — |
| `platform.subscriptions.read` | ✓ | — | — | ✓ | ✓ |
| `platform.subscriptions.manage` ᴿ | ✓ | — | — | ✓ | — |
| `platform.invoices.read` | ✓ | — | — | ✓ | ✓ |
| `platform.invoices.manage` | ✓ | — | — | ✓ | — |
| `platform.flags.read` | ✓ | ✓ | — | — | ✓ |
| `platform.flags.manage` ᴿ | ✓ | ✓ | — | — | — |
| `platform.usage.read` | ✓ | ✓ | ✓ | ✓ | ✓ |
| `platform.fleet.read` | ✓ | ✓ | ✓ | — | ✓ |
| `platform.fleet.manage` ᴿ | ✓ | ✓ | — | — | — |
| `platform.announcements.manage` | ✓ | — | ✓ | — | — |
| `platform.support.read` | ✓ | ✓ | ✓ | — | ✓ |
| `platform.support.manage` | ✓ | — | ✓ | — | — |
| `platform.breakglass.request` | ✓ | ✓ | ✓ | — | — |
| `platform.breakglass.emergency` ᴿ 2P | ✓ | — | — | — | — |
| `platform.operators.manage` ᴿ | ✓ | — | — | — | — |
| `platform.identity.recover` ᴿ 2P | ✓ | — | — | — | — |
| `platform.audit.read` | ✓ | ✓ | — | — | ✓ |
| `platform.incidents.read` | ✓ | ✓ | ✓ | — | ✓ |
| `platform.incidents.manage` ᴿ 2P | ✓ | ✓ | — | — | — |
| `platform.groups.read` | ✓ | — | — | ✓ | ✓ |
| `platform.groups.manage` ᴿ | ✓ | — | — | ✓ | — |
| `platform.incidents.contact` ᴿ | ✓ | — | — | — | — |
| `platform.drills.read` | ✓ | ✓ | — | — | ✓ |
| `platform.drills.manage` ᴿ | ✓ | ✓ | — | — | — |

Notes:
- Two-person permissions held only by `platform_owner` mean **at least two active owners** are needed to offboard a school, use emergency break-glass or help a locked-out school owner (see §19, Q1).
- Suspending a subscription inside a protected exam window additionally needs a `platform_owner` approval recorded on the action (§9.3).

## 7. Data model (schema `platform`)

Rules for this schema:
- Owned by `sos_owner`; DML granted to `sos_platform` only, through default privileges (audit tables: events SELECT + INSERT, head SELECT + UPDATE). `sos_app` has only `SELECT` on `platform.feature_flags`. `sos_definer` gets `SELECT` on the tables `core.current_subscription()` reads (`plans`, `subscriptions`, `invoices`, `usage_daily`).
- No RLS (no student data; not tenant-owned). `tenant_id` columns here are plain references to `core.tenants.id`; there is no cross-schema FK because dedicated schools' tenant rows live on their own hosts.
- No personal data about students. Personal data here is limited to operators and school billing/support contacts (08 §14).
- Money is `numeric(14,2)` in INR. Dates of business meaning (`period_start`, `issue_date`) are IST calendar dates; timestamps are `timestamptz` UTC.
- `platform.audit_events` and `platform.audit_chain_head` are created by `0002_audit` (DDL in [05 §7.1](05-data-model.md#71-audit-adr-0011-as-amended-by-adr-0013)); everything else below by `0005_platform`, verbatim.

```sql
-- Schema, USAGE and default privileges come from infra/db/bootstrap.sql (05 §3.1):
--   GRANT USAGE ON SCHEMA platform TO sos_app, sos_platform, sos_definer;
--   ALTER DEFAULT PRIVILEGES FOR ROLE sos_owner IN SCHEMA platform
--     GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO sos_platform;

CREATE TABLE platform.operators (
  id              uuid PRIMARY KEY,
  idp_subject     text UNIQUE CHECK (char_length(idp_subject) BETWEEN 1 AND 255),
  email           public.citext NOT NULL UNIQUE,
  display_name    text NOT NULL CHECK (char_length(display_name) BETWEEN 1 AND 200),
  status          text NOT NULL CHECK (status IN ('invited','active','deactivated')),
  mfa_enrolled    boolean NOT NULL DEFAULT false,
  invited_by      uuid REFERENCES platform.operators(id),
  created_at      timestamptz NOT NULL DEFAULT now(),
  last_login_at   timestamptz,
  deactivated_at  timestamptz,
  updated_at      timestamptz NOT NULL DEFAULT now(),
  version         int NOT NULL DEFAULT 1 CHECK (version >= 1),
  CONSTRAINT operators_deactivated_at CHECK ((status = 'deactivated') = (deactivated_at IS NOT NULL)),
  CONSTRAINT operators_active_needs_mfa
    CHECK (status <> 'active' OR (idp_subject IS NOT NULL AND mfa_enrolled))
);

CREATE TABLE platform.operator_roles (
  operator_id  uuid NOT NULL REFERENCES platform.operators(id),
  role_key     text NOT NULL CHECK (role_key IN
                 ('platform_owner','platform_engineer','support_agent','billing_admin',
                  'platform_viewer')),
  granted_by   uuid REFERENCES platform.operators(id),
  granted_at   timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (operator_id, role_key),
  CONSTRAINT operator_roles_no_self_grant CHECK (granted_by IS NULL OR granted_by <> operator_id)
);

CREATE TABLE platform.plans (
  id                     uuid PRIMARY KEY,
  code                   text NOT NULL CHECK (code ~ '^[a-z0-9][a-z0-9-]{1,40}$'),
  version                int  NOT NULL CHECK (version >= 1),
  name                   text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 100),
  tier                   text NOT NULL CHECK (tier IN ('shared','dedicated')),
  billing_period         text NOT NULL CHECK (billing_period IN ('monthly','annual')),
  pricing_model          text NOT NULL CHECK (pricing_model IN ('flat','per_student')),
  base_price_inr         numeric(14,2) NOT NULL CHECK (base_price_inr >= 0),
  per_student_price_inr  numeric(14,2) CHECK (per_student_price_inr >= 0),
  included_students      int CHECK (included_students >= 0),
  gst_rate               numeric(5,2) NOT NULL DEFAULT 18.00 CHECK (gst_rate IN (0, 5, 12, 18, 28)),
  sac_code               text NOT NULL CHECK (sac_code ~ '^[0-9]{6}$'),
  trial_days             int NOT NULL DEFAULT 30 CHECK (trial_days BETWEEN 0 AND 365),
  limits                 jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(limits) = 'object'),
  features               jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(features) = 'object'),
  status                 text NOT NULL CHECK (status IN ('draft','published','retired')),
  published_at           timestamptz,
  created_by             uuid NOT NULL REFERENCES platform.operators(id),
  created_at             timestamptz NOT NULL DEFAULT now(),
  updated_at             timestamptz NOT NULL DEFAULT now(),
  UNIQUE (code, version),
  CONSTRAINT plans_per_student_price
    CHECK ((pricing_model = 'per_student') = (per_student_price_inr IS NOT NULL)),
  CONSTRAINT plans_published_at CHECK ((status = 'draft') = (published_at IS NULL))
);

CREATE TABLE platform.billing_accounts (
  id                    uuid PRIMARY KEY,
  tenant_id             uuid NOT NULL UNIQUE,
  legal_name            text NOT NULL CHECK (char_length(legal_name) BETWEEN 1 AND 200),
  gstin                 text CHECK (gstin ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$'),
  pan                   text CHECK (pan ~ '^[A-Z]{5}[0-9]{4}[A-Z]$'),
  billing_email         public.citext NOT NULL,
  billing_contact_name  text,
  billing_phone         text CHECK (billing_phone ~ '^\+?[0-9]{10,13}$'),
  address_line1         text NOT NULL,
  address_line2         text,
  city                  text NOT NULL,
  district              text,
  postal_code           text NOT NULL CHECK (postal_code ~ '^[1-9][0-9]{5}$'),
  state_code            text NOT NULL CHECK (state_code ~ '^[0-9]{2}$'),
  po_reference          text,
  created_at            timestamptz NOT NULL DEFAULT now(),
  updated_at            timestamptz NOT NULL DEFAULT now(),
  version               int NOT NULL DEFAULT 1 CHECK (version >= 1),
  CONSTRAINT billing_accounts_gstin_state CHECK (gstin IS NULL OR substr(gstin, 1, 2) = state_code),
  CONSTRAINT billing_accounts_gstin_pan
    CHECK (gstin IS NULL OR pan IS NULL OR substr(gstin, 3, 10) = pan)
);

CREATE TABLE platform.deployments (
  id                        uuid PRIMARY KEY,
  tenant_id                 uuid NOT NULL UNIQUE,
  tenant_code               text NOT NULL UNIQUE CHECK (tenant_code ~ '^[a-z][a-z0-9-]{1,31}$'),
  school_name               text NOT NULL CHECK (char_length(school_name) BETWEEN 1 AND 200),
  boards                    text[] NOT NULL DEFAULT '{}',
  mode                      text NOT NULL CHECK (mode IN ('shared','dedicated')),
  region                    text NOT NULL DEFAULT 'ap-south-1' CHECK (region = 'ap-south-1'),
  backup_region             text NOT NULL DEFAULT 'ap-south-2' CHECK (backup_region = 'ap-south-2'),
  host_ref                  text CHECK (host_ref ~ '^i-[0-9a-f]{8,17}$'),
  hostname                  text CHECK (hostname ~ '^[a-z0-9.-]{1,253}$'),
  custom_domain             public.citext UNIQUE CHECK (custom_domain ~ '^[a-z0-9.-]{1,253}$'),
  tenant_status             text NOT NULL CHECK (tenant_status IN
                              ('provisioning','active','suspended','offboarding','deleted')),
  tenant_status_reason      text,
  security_hold             boolean NOT NULL DEFAULT false,  -- operator hold, independent of billing (0047, R-18)
  status                    text NOT NULL CHECK (status IN
                              ('provisioning','healthy','degraded','unreachable','decommissioned')),
  app_version               text,
  target_version            text,
  last_heartbeat_at         timestamptz,
  last_heartbeat            jsonb,
  heartbeat_key_id          text,
  heartbeat_key_ciphertext  bytea,
  heartbeat_next_key_id     text,
  heartbeat_next_key_ciphertext bytea,
  heartbeat_rotation_started_at timestamptz,
  offboard_requested_by     uuid REFERENCES platform.operators(id),
  offboard_requested_at     timestamptz,
  offboard_reason           text,
  offboard_approved_by      uuid REFERENCES platform.operators(id),
  offboard_approved_at      timestamptz,
  deletion_certificate_ref  text,
  created_at                timestamptz NOT NULL DEFAULT now(),
  updated_at                timestamptz NOT NULL DEFAULT now(),
  version                   int NOT NULL DEFAULT 1 CHECK (version >= 1),
  CONSTRAINT deployments_shared_has_no_host
    CHECK (mode = 'dedicated' OR (host_ref IS NULL AND custom_domain IS NULL
                                  AND heartbeat_key_id IS NULL)),
  CONSTRAINT deployments_dedicated_has_key
    CHECK (mode = 'shared' OR status = 'decommissioned' OR heartbeat_key_ciphertext IS NOT NULL),
  CONSTRAINT deployments_key_pair CHECK ((heartbeat_key_id IS NULL) = (heartbeat_key_ciphertext IS NULL)),
  CONSTRAINT deployments_next_key_pair
    CHECK ((heartbeat_next_key_id IS NULL) = (heartbeat_next_key_ciphertext IS NULL)),
  CONSTRAINT deployments_rotation_started
    CHECK ((heartbeat_next_key_id IS NULL) = (heartbeat_rotation_started_at IS NULL)),
  CONSTRAINT deployments_offboard_request
    CHECK ((offboard_requested_by IS NULL) = (offboard_requested_at IS NULL)),
  CONSTRAINT deployments_offboard_approved_at
    CHECK ((offboard_approved_by IS NULL) = (offboard_approved_at IS NULL)),
  -- SEC-029: two different operators request and approve offboarding.
  CONSTRAINT deployments_offboard_two_person
    CHECK (offboard_approved_by IS NULL
           OR (offboard_requested_by IS NOT NULL AND offboard_approved_by <> offboard_requested_by)),
  CONSTRAINT deployments_suspension_reason
    CHECK (tenant_status <> 'suspended' OR tenant_status_reason IS NOT NULL),
  CONSTRAINT deployments_security_hold_not_active
    CHECK (NOT security_hold OR tenant_status <> 'active')
);

CREATE TABLE platform.subscriptions (
  id                    uuid PRIMARY KEY,
  tenant_id             uuid NOT NULL REFERENCES platform.deployments(tenant_id),
  billing_account_id    uuid NOT NULL REFERENCES platform.billing_accounts(id),
  plan_id               uuid NOT NULL REFERENCES platform.plans(id),
  pending_plan_id       uuid REFERENCES platform.plans(id),
  status                text NOT NULL CHECK (status IN ('trial','active','past_due','suspended','cancelled')),
  trial_ends_at         timestamptz,
  current_period_start  date NOT NULL,
  current_period_end    date NOT NULL,
  billing_anchor_day    smallint CHECK (billing_anchor_day BETWEEN 1 AND 31),  -- 0071 (FR-PLT-015)
  price_override_inr    numeric(14,2) CHECK (price_override_inr >= 0),
  override_reason       text,
  past_due_since        date,
  grace_ends_on         date,
  suspended_at          timestamptz,
  suspended_by          uuid REFERENCES platform.operators(id),
  suspension_reason     text,
  exam_window_override_by uuid REFERENCES platform.operators(id),
  cancel_at_period_end  boolean NOT NULL DEFAULT false,
  cancelled_at          timestamptz,
  cancel_reason         text,
  created_at            timestamptz NOT NULL DEFAULT now(),
  updated_at            timestamptz NOT NULL DEFAULT now(),
  version               int NOT NULL DEFAULT 1 CHECK (version >= 1),
  CONSTRAINT subscriptions_period CHECK (current_period_end > current_period_start),
  CONSTRAINT subscriptions_trial_end CHECK (status <> 'trial' OR trial_ends_at IS NOT NULL),
  CONSTRAINT subscriptions_override_reason
    CHECK ((price_override_inr IS NULL) = (override_reason IS NULL)),
  CONSTRAINT subscriptions_past_due_fields
    CHECK (status NOT IN ('past_due','suspended')
           OR (past_due_since IS NOT NULL AND grace_ends_on IS NOT NULL)),
  CONSTRAINT subscriptions_grace_15_days
    CHECK (grace_ends_on IS NULL OR grace_ends_on >= past_due_since + 15),
  CONSTRAINT subscriptions_suspension_fields
    CHECK (status <> 'suspended'
           OR (suspended_at IS NOT NULL AND suspended_by IS NOT NULL AND suspension_reason IS NOT NULL)),
  CONSTRAINT subscriptions_cancelled_at CHECK ((status = 'cancelled') = (cancelled_at IS NOT NULL)),
  CONSTRAINT subscriptions_cancel_reason CHECK (NOT cancel_at_period_end OR cancel_reason IS NOT NULL)
);
CREATE UNIQUE INDEX one_live_subscription ON platform.subscriptions (tenant_id)
  WHERE status <> 'cancelled';

CREATE TABLE platform.invoice_sequences (
  financial_year  text PRIMARY KEY CHECK (financial_year ~ '^[0-9]{4}-[0-9]{2}$'),
  prefix          text NOT NULL DEFAULT 'SOS' CHECK (prefix ~ '^[A-Z]{2,5}$'),
  last_number     int  NOT NULL DEFAULT 0 CHECK (last_number >= 0),
  updated_at      timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE platform.invoices (
  id                          uuid PRIMARY KEY,
  tenant_id                   uuid NOT NULL,
  subscription_id             uuid NOT NULL REFERENCES platform.subscriptions(id),
  billing_account_id          uuid NOT NULL REFERENCES platform.billing_accounts(id),
  status                      text NOT NULL CHECK (status IN ('draft','issued','paid','void')),
  financial_year              text REFERENCES platform.invoice_sequences(financial_year),
  sequence_no                 int CHECK (sequence_no > 0),
  -- CGST Rule 46: at most 16 characters, e.g. 'SOS/26-27/000123'.
  invoice_number              text UNIQUE CHECK (invoice_number ~ '^[A-Z0-9/-]{1,16}$'),
  period_start                date NOT NULL,
  period_end                  date NOT NULL,
  issue_date                  date,
  due_date                    date,
  currency                    char(3) NOT NULL DEFAULT 'INR' CHECK (currency = 'INR'),
  supplier_legal_name         text NOT NULL,
  supplier_gstin              text NOT NULL,
  supplier_state_code         text NOT NULL CHECK (supplier_state_code ~ '^[0-9]{2}$'),
  recipient_legal_name        text NOT NULL,
  recipient_gstin             text,
  recipient_address           jsonb NOT NULL,
  place_of_supply_state_code  text NOT NULL CHECK (place_of_supply_state_code ~ '^[0-9]{2}$'),
  tax_type                    text NOT NULL CHECK (tax_type IN ('cgst_sgst','igst')),
  taxable_value_inr           numeric(14,2) NOT NULL DEFAULT 0 CHECK (taxable_value_inr >= 0),
  cgst_inr                    numeric(14,2) NOT NULL DEFAULT 0 CHECK (cgst_inr >= 0),
  sgst_inr                    numeric(14,2) NOT NULL DEFAULT 0 CHECK (sgst_inr >= 0),
  igst_inr                    numeric(14,2) NOT NULL DEFAULT 0 CHECK (igst_inr >= 0),
  total_inr                   numeric(14,2) NOT NULL DEFAULT 0,
  amount_paid_inr             numeric(14,2) NOT NULL DEFAULT 0 CHECK (amount_paid_inr >= 0),
  tds_inr                     numeric(14,2) NOT NULL DEFAULT 0 CHECK (tds_inr >= 0),
  notes                       text CHECK (char_length(notes) <= 1000),
  issued_by                   uuid REFERENCES platform.operators(id),
  issued_at                   timestamptz,
  voided_by                   uuid REFERENCES platform.operators(id),
  voided_at                   timestamptz,
  void_reason                 text,
  created_at                  timestamptz NOT NULL DEFAULT now(),
  updated_at                  timestamptz NOT NULL DEFAULT now(),
  version                     int NOT NULL DEFAULT 1 CHECK (version >= 1),
  CONSTRAINT invoices_period CHECK (period_end > period_start),
  CONSTRAINT invoices_total CHECK (total_inr = taxable_value_inr + cgst_inr + sgst_inr + igst_inr),
  CONSTRAINT invoices_tax_type CHECK (tax_type = CASE WHEN place_of_supply_state_code = supplier_state_code
                         THEN 'cgst_sgst' ELSE 'igst' END),
  CONSTRAINT invoices_tax_split CHECK ((tax_type = 'igst' AND cgst_inr = 0 AND sgst_inr = 0)
      OR (tax_type = 'cgst_sgst' AND igst_inr = 0 AND cgst_inr = sgst_inr)),
  CONSTRAINT invoices_number_iff_not_draft CHECK ((status = 'draft') = (invoice_number IS NULL)),
  CONSTRAINT invoices_number_fields CHECK ((invoice_number IS NULL) = (financial_year IS NULL AND sequence_no IS NULL
                                     AND issue_date IS NULL AND due_date IS NULL AND issued_at IS NULL)),
  CONSTRAINT invoices_due_after_issue CHECK (due_date IS NULL OR due_date >= issue_date),
  CONSTRAINT invoices_void_fields CHECK ((status = 'void') = (voided_at IS NOT NULL AND void_reason IS NOT NULL)),
  CONSTRAINT invoices_paid_covered CHECK (status <> 'paid' OR amount_paid_inr + tds_inr >= total_inr),
  UNIQUE (financial_year, sequence_no)
);
CREATE UNIQUE INDEX one_invoice_per_period ON platform.invoices (subscription_id, period_start)
  WHERE status <> 'void';
CREATE INDEX invoices_tenant ON platform.invoices (tenant_id, period_start DESC);
CREATE INDEX invoices_status_due ON platform.invoices (status, due_date);

CREATE TABLE platform.invoice_lines (
  id              uuid PRIMARY KEY,
  invoice_id      uuid NOT NULL REFERENCES platform.invoices(id) ON DELETE CASCADE,
  line_no         int  NOT NULL CHECK (line_no >= 1),
  kind            text NOT NULL CHECK (kind IN
                    ('subscription','per_student','addon','usage_overage','discount','adjustment')),
  description     text NOT NULL CHECK (char_length(description) BETWEEN 1 AND 200),
  sac_code        text NOT NULL CHECK (sac_code ~ '^[0-9]{6}$'),
  quantity        numeric(12,3) NOT NULL CHECK (quantity > 0),
  unit_price_inr  numeric(14,2) NOT NULL,
  amount_inr      numeric(14,2) NOT NULL,
  gst_rate        numeric(5,2) NOT NULL CHECK (gst_rate IN (0, 5, 12, 18, 28)),
  UNIQUE (invoice_id, line_no),
  CONSTRAINT invoice_lines_sign CHECK (CASE kind WHEN 'discount'   THEN amount_inr <= 0
                   WHEN 'adjustment' THEN true
                   ELSE amount_inr >= 0 END)
);

CREATE TABLE platform.payments (
  id                   uuid PRIMARY KEY,
  invoice_id           uuid NOT NULL REFERENCES platform.invoices(id),
  tenant_id            uuid NOT NULL,
  provider             text NOT NULL CHECK (provider IN ('manual')),
  method               text NOT NULL CHECK (method IN ('bank_transfer','upi','cheque','other')),
  amount_inr           numeric(14,2) NOT NULL CHECK (amount_inr > 0),
  tds_inr              numeric(14,2) NOT NULL DEFAULT 0 CHECK (tds_inr >= 0),
  received_on          date NOT NULL,
  reference            text NOT NULL CHECK (reference ~ '^[A-Za-z0-9/_.-]{1,64}$'),
  provider_payment_id  text,
  status               text NOT NULL CHECK (status IN ('recorded','reversed')),
  notes                text CHECK (char_length(notes) <= 500),
  recorded_by          uuid NOT NULL REFERENCES platform.operators(id),
  recorded_at          timestamptz NOT NULL DEFAULT now(),
  reversed_by          uuid REFERENCES platform.operators(id),
  reversed_at          timestamptz,
  reversal_reason      text,
  UNIQUE (tenant_id, method, reference),
  CONSTRAINT payments_reversal_fields CHECK ((status = 'reversed') = (reversed_by IS NOT NULL AND reversed_at IS NOT NULL
                                  AND reversal_reason IS NOT NULL))
);
CREATE INDEX payments_invoice ON platform.payments (invoice_id);

CREATE TABLE platform.usage_daily (
  tenant_id         uuid NOT NULL,
  usage_date        date NOT NULL,
  source            text NOT NULL CHECK (source IN ('shared_collector','heartbeat')),
  active_users      int NOT NULL CHECK (active_users >= 0),
  staff_users       int NOT NULL CHECK (staff_users >= 0),
  students_active   int NOT NULL CHECK (students_active >= 0),
  storage_bytes     bigint NOT NULL CHECK (storage_bytes >= 0),
  documents         int NOT NULL CHECK (documents >= 0),
  ai_queries        int NOT NULL DEFAULT 0 CHECK (ai_queries >= 0),
  ai_input_tokens   bigint NOT NULL DEFAULT 0 CHECK (ai_input_tokens >= 0),
  ai_output_tokens  bigint NOT NULL DEFAULT 0 CHECK (ai_output_tokens >= 0),
  ai_cost_usd       numeric(14,4) NOT NULL DEFAULT 0 CHECK (ai_cost_usd >= 0),
  ai_cost_inr       numeric(14,2) NOT NULL DEFAULT 0 CHECK (ai_cost_inr >= 0),
  -- 0139_file_sizes: generated part of storage_bytes (NULL = not known; <= storage_bytes)
  generated_file_bytes bigint,
  collected_at      timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (tenant_id, usage_date)
);

-- 80% / 100% crossings are reported once per metric per billing period (FR-PLT-021).
CREATE TABLE platform.usage_threshold_events (
  tenant_id     uuid NOT NULL,
  metric        text NOT NULL CHECK (metric ~ '^[a-z_]{1,40}$'),
  threshold     smallint NOT NULL CHECK (threshold IN (80, 100)),
  period_start  date NOT NULL,
  usage_value   numeric(20,2) NOT NULL,
  limit_value   numeric(20,2) NOT NULL,
  crossed_at    timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (tenant_id, metric, threshold, period_start)
);

CREATE TABLE platform.feature_flags (
  id               uuid PRIMARY KEY,
  key              text NOT NULL CHECK (key ~ '^[a-z0-9_]+(\.[a-z0-9_]+)+$'),
  tenant_id        uuid,
  enabled          boolean NOT NULL,
  rollout_percent  smallint CHECK (rollout_percent BETWEEN 0 AND 100),
  description      text CHECK (char_length(description) <= 300),
  updated_by       uuid REFERENCES platform.operators(id),
  updated_at       timestamptz NOT NULL DEFAULT now(),
  version          int NOT NULL DEFAULT 1 CHECK (version >= 1),
  UNIQUE NULLS NOT DISTINCT (key, tenant_id),
  CONSTRAINT feature_flags_rollout_global_only CHECK (tenant_id IS NULL OR rollout_percent IS NULL)
);

CREATE TABLE platform.announcements (
  id                   uuid PRIMARY KEY,
  title_en             text NOT NULL CHECK (char_length(title_en) BETWEEN 1 AND 120),
  title_te             text NOT NULL CHECK (char_length(title_te) BETWEEN 1 AND 120),
  body_en              text NOT NULL CHECK (char_length(body_en) BETWEEN 1 AND 1000),
  body_te              text NOT NULL CHECK (char_length(body_te) BETWEEN 1 AND 1000),
  severity             text NOT NULL CHECK (severity IN ('info','maintenance','warning','critical')),
  audience             text NOT NULL CHECK (audience IN ('all','tier','tenants')),
  audience_tier        text CHECK (audience_tier IN ('shared','dedicated')),
  audience_tenant_ids  uuid[] NOT NULL DEFAULT '{}',
  starts_at            timestamptz NOT NULL,
  ends_at              timestamptz NOT NULL,
  status               text NOT NULL CHECK (status IN ('draft','pending_approval','scheduled','cancelled')),
  created_by           uuid NOT NULL REFERENCES platform.operators(id),
  -- 0049_open_items: a critical banner needs a second operator (§5.13, §5.19).
  submitted_by         uuid REFERENCES platform.operators(id),
  submitted_at         timestamptz,
  approved_by          uuid REFERENCES platform.operators(id),
  approved_at          timestamptz,
  created_at           timestamptz NOT NULL DEFAULT now(),
  updated_at           timestamptz NOT NULL DEFAULT now(),
  version              int NOT NULL DEFAULT 1 CHECK (version >= 1),
  CONSTRAINT announcements_window CHECK (ends_at > starts_at),
  CONSTRAINT announcements_tier CHECK ((audience = 'tier') = (audience_tier IS NOT NULL)),
  CONSTRAINT announcements_tenants CHECK ((audience = 'tenants') = (cardinality(audience_tenant_ids) > 0)),
  CONSTRAINT announcements_critical_two_person CHECK (severity <> 'critical' OR status <> 'scheduled'
    OR (approved_by IS NOT NULL AND submitted_by IS NOT NULL AND approved_by <> submitted_by)) -- NOT VALID
  -- plus announcements_submitted, announcements_approved, announcements_pending_submitted (pairs)
);

CREATE TABLE platform.support_tickets (
  id                      uuid PRIMARY KEY,
  ticket_no               bigint GENERATED ALWAYS AS IDENTITY UNIQUE,
  tenant_id               uuid NOT NULL,
  opened_by_user_id       uuid,
  opened_by_operator_id   uuid REFERENCES platform.operators(id),
  channel                 text NOT NULL CHECK (channel IN ('app','email','phone','whatsapp')),
  category                text NOT NULL CHECK (category IN
                            ('access','import','data_quality','exports','documents','ask','billing','bug','other')),
  priority                text NOT NULL CHECK (priority IN ('p1','p2','p3','p4')),
  subject                 text NOT NULL CHECK (char_length(subject) BETWEEN 1 AND 200),
  status                  text NOT NULL CHECK (status IN
                            ('open','in_progress','waiting_on_school','resolved','closed')),
  assigned_to             uuid REFERENCES platform.operators(id),
  first_response_due_at   timestamptz NOT NULL,
  resolution_due_at       timestamptz NOT NULL,
  first_responded_at      timestamptz,
  resolved_at             timestamptz,
  closed_at               timestamptz,
  personal_data_flagged   boolean NOT NULL DEFAULT false,
  purge_after             date,
  created_at              timestamptz NOT NULL DEFAULT now(),
  updated_at              timestamptz NOT NULL DEFAULT now(),
  version                 int NOT NULL DEFAULT 1 CHECK (version >= 1),
  CONSTRAINT support_tickets_opener CHECK ((opened_by_user_id IS NULL) <> (opened_by_operator_id IS NULL)),
  CONSTRAINT support_tickets_app_channel CHECK ((channel = 'app') = (opened_by_user_id IS NOT NULL)),
  CONSTRAINT support_tickets_closed CHECK ((status = 'closed') = (closed_at IS NOT NULL AND purge_after IS NOT NULL)),
  CONSTRAINT support_tickets_purge_after
    CHECK (purge_after IS NULL OR purge_after >= (closed_at AT TIME ZONE 'Asia/Kolkata')::date + 365)
);
CREATE INDEX tickets_queue ON platform.support_tickets (status, priority, resolution_due_at);
CREATE INDEX tickets_tenant ON platform.support_tickets (tenant_id, created_at DESC);

CREATE TABLE platform.support_messages (
  id             uuid PRIMARY KEY,
  ticket_id      uuid NOT NULL REFERENCES platform.support_tickets(id) ON DELETE CASCADE,
  author_type    text NOT NULL CHECK (author_type IN ('school_user','operator','system')),
  author_id      uuid,
  body           text NOT NULL CHECK (char_length(body) BETWEEN 1 AND 5000),
  internal_note  boolean NOT NULL DEFAULT false,
  created_at     timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT support_messages_internal CHECK (NOT internal_note OR author_type = 'operator'),
  CONSTRAINT support_messages_author CHECK (author_type = 'system' OR author_id IS NOT NULL)
);
CREATE INDEX support_messages_ticket ON platform.support_messages (ticket_id, created_at);

-- Break-glass requests as seen by the control plane (07 §6.4; workflow M1). Emergency access
-- without school approval needs two different operators holding platform.breakglass.emergency.
CREATE TABLE platform.breakglass_requests (
  id                    uuid PRIMARY KEY,
  tenant_id             uuid NOT NULL,
  requested_by          uuid NOT NULL REFERENCES platform.operators(id),
  reason_code           text NOT NULL CHECK (reason_code IN
                          ('support_request','security_incident','legal_obligation')),
  reason                text NOT NULL CHECK (char_length(reason) BETWEEN 10 AND 500),
  scope                 jsonb NOT NULL CHECK (jsonb_typeof(scope) = 'object'),
  duration_minutes      int NOT NULL CHECK (duration_minutes BETWEEN 15 AND 480),
  emergency             boolean NOT NULL DEFAULT false,
  status                text NOT NULL CHECK (status IN
                          ('requested','approved','active','expired','revoked','denied')),
  emergency_confirmed_by_1 uuid REFERENCES platform.operators(id),
  emergency_confirmed_by_2 uuid REFERENCES platform.operators(id),
  emergency_confirmed_at   timestamptz,
  created_at            timestamptz NOT NULL DEFAULT now(),
  updated_at            timestamptz NOT NULL DEFAULT now(),
  version               int NOT NULL DEFAULT 1 CHECK (version >= 1),
  CONSTRAINT breakglass_emergency_only
    CHECK (emergency OR (emergency_confirmed_by_1 IS NULL AND emergency_confirmed_by_2 IS NULL)),
  CONSTRAINT breakglass_second_after_first
    CHECK (emergency_confirmed_by_2 IS NULL OR emergency_confirmed_by_1 IS NOT NULL),
  -- SEC-029: the two emergency confirmations come from different operators.
  CONSTRAINT breakglass_two_person
    CHECK (emergency_confirmed_by_2 IS NULL OR emergency_confirmed_by_2 <> emergency_confirmed_by_1),
  CONSTRAINT breakglass_confirmed_at
    CHECK ((emergency_confirmed_by_2 IS NULL) = (emergency_confirmed_at IS NULL))
);
CREATE INDEX breakglass_tenant ON platform.breakglass_requests (tenant_id, created_at DESC);

CREATE TABLE platform.job_runs (
  id               uuid PRIMARY KEY,
  task_name        text NOT NULL CHECK (task_name ~ '^[a-z_]+(\.[a-z_]+)+$'),
  idempotency_key  text NOT NULL UNIQUE CHECK (char_length(idempotency_key) BETWEEN 1 AND 200),
  status           text NOT NULL CHECK (status IN ('pending','running','succeeded','failed','dead')),
  attempts         int NOT NULL DEFAULT 0 CHECK (attempts >= 0),
  progress         jsonb,
  error            text CHECK (char_length(error) <= 500),
  created_by       uuid REFERENCES platform.operators(id),
  started_at       timestamptz,
  finished_at      timestamptz,
  created_at       timestamptz NOT NULL DEFAULT now(),
  updated_at       timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT job_runs_finished_after_start CHECK (finished_at IS NULL OR started_at IS NOT NULL)
);
```

Triggers, grants and definer functions of `0005_platform`:

```sql
-- updated_at triggers (platform.tg_set_updated_at) on operators, plans, billing_accounts, deployments,
-- subscriptions, invoices, announcements, support_tickets, breakglass_requests, job_runs,
-- feature_flags, invoice_sequences.

-- FR-PLT-010: plans_freeze BEFORE UPDATE OR DELETE ON platform.plans
--   once status <> 'draft' nothing but status (published -> retired) and updated_at may change;
--   published/retired plans cannot be deleted (constraint name plans_frozen).
-- FR-PLT-016: invoices_freeze BEFORE UPDATE OR DELETE ON platform.invoices
--   after issue only status, amount_paid_inr, tds_inr, voided_by, voided_at, void_reason, updated_at,
--   version may change; status moves only issued<->paid and issued->void; only drafts can be deleted.
-- invoice_lines_draft_only BEFORE INSERT OR UPDATE OR DELETE ON platform.invoice_lines
--   lines of a non-draft invoice cannot change (constraint name invoices_frozen).

GRANT SELECT ON platform.feature_flags TO sos_app;
GRANT SELECT ON platform.plans, platform.subscriptions, platform.invoices, platform.usage_daily
  TO sos_definer;                                           -- core.current_subscription()
GRANT INSERT ON core.memberships, core.membership_scopes, core.membership_roles TO sos_definer;
GRANT SELECT ON core.roles TO sos_definer;                  -- core.create_owner_invite()
-- definer_access on core.roles, core.membership_roles, core.membership_scopes (if absent)
-- Definer functions core.current_subscription() (sos_app) and core.create_owner_invite(...)
-- (sos_platform): 05 §3.4.
```

Platform chain write (inside the action's transaction, `audit.service.record_platform()`): `SELECT last_seq, last_hash FROM platform.audit_chain_head FOR UPDATE` → `seq = last_seq + 1` → `hash = sha256(last_hash || jcs(event without hash))` (RFC 8785) → insert event → update head. Same algorithm as the tenant chain (05 §7.1).

Notes on columns that are easy to miss:
- `plans.trial_days` (default 30, 0–365): trial length for subscriptions started as `trial` on that plan (not a global config value).
- Migration `0041_billing_catalogue` (ADR-0038): `plans.one_time_fee_inr` (`numeric(14,2) NOT NULL DEFAULT 0`, CHECK ≥ 0), `plans.description` (1–300 characters), `plans.created_by` nullable (NULL = seeded by a catalogue migration); `platform.ai_bundles` (`id`, `code` + `version` unique, `name`, `included_answers` > 0, `price_inr` ≥ 0, `overage_rate_inr` > 0, `status` `published`/`retired`, `published_at`, `created_at`, `updated_at`; trigger `ai_bundles_freeze`: only published → retired, no delete); `subscriptions.ai_bundle_id` (FK) and `ai_bundle_from` (first day of a month; both set or both NULL); `invoice_lines.kind` adds `one_time_fee`, `invoice_lines.usage_month` (first day of the month an `usage_overage` line bills; NULL on every other kind); `usage_daily.ai_answers` (int ≥ 0, default 0). Default privileges give `sos_platform` DML on `ai_bundles`; nothing new for `sos_app`, `sos_definer` or `sos_readonly`. The downgrade refuses while a subscription uses a seeded plan or any bundle, or an overage line records its month.
- Migration `0043_plan_row_version` (owner decision 2026-10-04): `plans.row_version` (`int NOT NULL DEFAULT 1`, CHECK ≥ 1), the edit counter behind the plan ETag (`If-Match` on draft edits, §5.6); not the catalogue `version`. Bumped on each draft edit; the `plans_freeze` trigger keeps it fixed after publication. Expand-only; the downgrade drops it.
- `deployments.boards` (copied from provisioning; for a shared school the daily usage collector `usage.collect_daily` then copies the school's current board codes through `tenancy.service.tenant_board_codes` when the set differs and audits `deployment.boards_synced` with `boards` and `previous`, codes only; ADR-0057. A dedicated host's heartbeat carries no boards, so its value stays the provisioning one), `deployments.heartbeat_rotation_started_at` (set iff a next key exists; the old key stops working 7 days after it, `fleet.key_rotation_overlap_days`), `heartbeat_key_ciphertext`/`heartbeat_next_key_ciphertext`: the 32-byte keys **wrapped** with the KMS data key (local-dev wrapper outside AWS), not hashed, because the control plane must recompute each HMAC.
- `subscriptions.cancel_at_period_end` (+ `cancel_reason`): `cancel` on a paid subscription ends it at period end; a trial is cancelled at once.
- `usage_threshold_events`: one row per (school, metric, 80/100, billing period) records the first crossing (FR-PLT-021).
- `account_recoveries` (migration `0148_i1_operators`, §5.20): `kind` (`operator_two_step`, `owner_password`, `owner_two_step`), the operator or the school's membership it is for, `status` (`requested`, `done`, `withdrawn`, `expired`), who asked and who confirmed. CHECKs: two different operators, never the colleague themselves; one open request per person. `sos_platform` may insert, read and finish a row, not delete it.
- `breakglass_requests`: the control-plane side of break-glass (07 §6.4); two different emergency confirmers (`breakglass_two_person`). Tenant-side grants live in `ops.break_glass_grants` (05 §7.2).
- `provisioning_runs` (migration `0020_provisioning_runs`): one row per school (`tenant_id` → `deployments.tenant_id`, `tenant_code` unique), `tier`, `request_sha256` (NULL for runs backfilled from before `0020`), `state` (`registered`, `initialised`, `completed`, `failed`), `failed_step` + `last_error` (a code; set exactly when `failed`), `attempts`, `lease_id` + `lease_expires_at`, `owner_subject`/`owner_display_name`/`owner_email`/`owner_language` and, since `0147_i1_people`, `owner_sign_in_name`/`owner_delivery` (the owner invite parameters; `owner_subject` is the id the account will get, `owner_delivery` is NULL for an owner who already has a sign-in; never a password; held only until the invite exists: a CHECK requires them empty once `completed`, and dedicated runs never hold them), `created_by`, `completed_at`. `sos_platform` may `SELECT`, `INSERT`, `UPDATE` (no `DELETE`); `sos_app` and `sos_readonly` nothing. API responses show only state, step, error code and attempts (§5.4).
- `job_runs.created_by`: the operator who started a job (`GET /platform/jobs/{id}` shows a job to its creator or to holders of `platform.audit.read`).
- `invoices.invoice_number` is at most 16 characters (CGST Rule 46), e.g. `SOS/26-27/000123`.
- `offboarding_runs` (migration `0032_offboarding`; ADR-0029): one row per school from approval to certificate: `tier`, `state` (`awaiting_export`, `scheduled`, `deleting`, `keys_destroyed`, `completed`), `approved_at`, `deadline_at`, export confirmation (`export_basis`, `export_reference`, by, at), dedicated teardown (`kms_deletion_reference`, `host_teardown_reference`, by, at), counts (`inventory` per category, `objects_before`, `deleted`, `objects_deleted`, `remaining`, `profiles_cleared`, `keys_destroyed`), step dates, `audit_delete_after`/`audit_deleted_at`/`audit_events_deleted`, `failed_step`, `last_error` (code), `attempts`, lease, `due_soon_alerted_at`, `overdue_alerted_at`. CHECKs: export fields all or none, no state past `awaiting_export` without the export, teardown only on dedicated. `sos_platform` SELECT, INSERT, UPDATE. Backfilled for schools already `offboarding`.
- `deletion_certificates` (migration `0032_offboarding`): `id`, `tenant_id` (unique), `template_version`, `content` (jsonb; §5.5.1), `content_sha256`, `object_key` (control-plane prefix, CHECK: never `t/…`), `pdf_sha256`, `size_bytes`, `issued_at`. Append-only (trigger refuses UPDATE, DELETE, TRUNCATE; `sos_platform` SELECT, INSERT only).
- `invoice_pdfs` (migration `0029_invoice_pdfs`): `invoice_id` (primary key, one PDF per invoice), `template_version` (`v0`…), `object_key` (control-plane prefix, CHECK: never `t/…`), `sha256`, `size_bytes`, `rendered_at`. Append-only: `sos_platform` has SELECT and INSERT only and a trigger refuses UPDATE, DELETE and TRUNCATE; `sos_app` and `sos_readonly` nothing (§5.8.1).
- Migration `0126_school_groups` (FA-09; ADR-0069): `school_groups` (`id`, `name` unique case-insensitive, `legal_name`, `kind` `trust`/`society`/`company`/`other`, `gstin`, `pan` (GSTIN characters 3-12 = PAN), `notes` ≤ 1000, `status` `active`/`archived`, `created_by`, `version`); `school_group_members` (`tenant_id` primary key → `deployments.tenant_id`, so a school is in at most one group; `group_id`, `attached_by`, `attached_at`); `billing_accounts.group_id` (unique; `billing_accounts_owner`: exactly one of `tenant_id`, `group_id`); `invoices.group_id` and `consolidated_into_id` (`invoices_owner`: a group invoice has no `tenant_id` or `subscription_id`, a school invoice has both; `invoices_consolidated_draft`: only a school draft may be marked); `invoice_lines.tenant_id` and `source_invoice_id` (the school and the draft a group line bills); `payments.group_id` and `invoice_payment_links.group_id` (exactly one of `tenant_id`, `group_id`; manual references unique per group, `payments_group_reference`). Written by `sos_platform` only; `sos_definer` keeps its SELECT on `invoices` and reads only rows of the calling school, so group invoices never reach `core.current_subscription()`. Downgrade refused once a group invoice, group billing account or group payment exists.
- Migration `0138_invoice_reminders` (wave F11; FR-PLT-019, FR-PLT-021; §5.8b): `invoice_reminders` (`id`, `invoice_id` → `invoices`, `reminder_key`, `offset_days`, `send_on`, `status` `sending`/`sent`/`outcome_unknown`/`rejected`, `template_key`, `template_version`, `with_payment_link`, `error_code`, `claimed_at`, `sent_at`; UNIQUE `(invoice_id, reminder_key)`); `invoice_reminder_pauses` (`invoice_id` primary key → `invoices`, `paused_by` → `operators`, `paused_at`, `reason` 10-500 characters; resuming deletes the row); `usage_threshold_emails` (primary key and FK = the crossing of `usage_threshold_events`, `status` as above plus `superseded`, `template_key`, `template_version`, `error_code`, `claimed_at`, `sent_at`). No address, subject or body is stored; no student data. Written by `sos_platform` only (default privileges); nothing for `sos_app`. Downgrade drops the three tables (the history is lost; invoices and crossings stay).
- Migration `0158_v1_trial_reminders` (wave V1; FR-SHW-043; §5.8b): `trial_reminders` (`id`, `subscription_id` → `subscriptions`, `reminder_key`, `trial_ends_on`, `status` as `invoice_reminders`, `template_key`, `template_version`, `error_code`, `claimed_at`, `sent_at`; UNIQUE `(subscription_id, reminder_key, trial_ends_on)`). No address, subject or body; written by `sos_platform` only.

## 8. API endpoint catalog

Conventions from 09 §2 apply (problem+json, `Idempotency-Key` on creating POSTs, `ETag`/`If-Match`, cursor pagination). Base path `/api/v1`. The committed `apps/api/openapi.json` is the authoritative route list (a test fails when it is stale; `make openapi` regenerates it and the TypeScript client). "ᴿ" = step-up (`428 step_up_required` otherwise); step-up follows the catalog flag of the permission that admits the operator (the first listed one they hold, FR-IAM-035), except `GET /platform/operators`, which is a read without step-up. Every control-plane update of an existing row (plan, billing account, invoice draft, deployment, announcement, ticket, price override, AI bundle, flag and school override, an operator's roles) requires `If-Match` with the ETag it was read with: `400 if_match_required` without it (the school routes' answer), `412 precondition_failed` when stale; `GET` by id and every such update return the `ETag` (audit 2026-10-04 AA-13). A flag or school override that does not exist yet is created without `If-Match` (sent anyway, it answers 412). Control-plane idempotency keys are kept for 24 hours in Valkey (operator ID + key → request hash, status and resource ID; no personal data); the in-progress marker before that lives only 60 seconds, as on the school routes, so a request that died does not block retries (`409 idempotency_in_progress`) for a day (AA-14). They live in Valkey because `sos_platform` cannot use `ops.idempotency_keys`.

"Any operator" means the guard `require_platform("platform.tenants.read")`, which every platform role holds (§6); the constant is `ANY_OPERATOR` in `app/platform/permissions.py`.

### 8.1 Control plane (`/api/v1/platform/*`, operators only)

| Method | Path | Permission | Status | Notes |
|---|---|---|---|---|
| GET | `/platform/me` | any operator | 200 | Operator, roles, effective permissions, step-up freshness |
| GET | `/platform/dashboard` | any operator | 200 | Tiles filtered by the caller's read permissions (§5.1) |
| GET | `/platform/tenants` | `platform.tenants.read` | 200 | Filters: `status`, `tier`, `plan`, `q`, `trial_ending`, `past_due`; cursor |
| POST | `/platform/tenants` | `platform.tenants.provision` ᴿ | 201 | Provision shared or dedicated (§5.4); `Idempotency-Key`; the same request again resumes or replays (`409 duplicate` for the same code with a different request, `409 provisioning_in_progress`, `503 provisioning_failed`); the dedicated heartbeat key is returned only in the first response |
| GET | `/platform/tenants/{tenant_id}` | `platform.tenants.read` | 200 | Registry, statuses, subscription summary, counts, provisioning state (codes only) |
| POST | `/platform/tenants/{tenant_id}/provisioning:resume` | `platform.tenants.provision` ᴿ | 200 | Resume an unfinished or failed provisioning (§5.4) and return its result; a finished one is returned as it is; `409 provisioning_in_progress` while another request holds it; `409 resume_needs_request` for a run from before `0020` |
| POST | `/platform/tenants/{tenant_id}/activate` | `platform.tenants.provision` ᴿ | 200 | Go-live `provisioning → active`; `409 provisioning_incomplete` until provisioning completed; the database refuses without a data key (`core.set_tenant_status`) |
| POST | `/platform/tenants/{tenant_id}/owner-invite:resend` | `platform.tenants.provision` ᴿ | 202 | While `provisioning`, `active` or `suspended` (409 `invalid_state` once `offboarding`/`deleted`; D65); answers `queued`; records `tenant.owner_invite_sent` and queues school-chain `tenant.owner_invite_resent`, whose school-side hook emails the invited owner again unless the owner already accepted (staff invitation cool-down; §5.4) |
| POST | `/platform/tenants/{tenant_id}/suspend` · `/reactivate` | `platform.tenants.suspend` ᴿ | 200 | Reason required; place or lift the security hold, independent of billing (R-18: a billing-suspended school can be held; lifting keeps the billing suspension; `409 already_on_hold`); a billing suspension is lifted from the subscription (`409 billing_suspension`) |
| POST | `/platform/tenants/{tenant_id}/offboarding` | `platform.tenants.offboard` ᴿ | 202 | Two-person step 1: request (`409 already_requested` on repeat) |
| POST | `/platform/tenants/{tenant_id}/offboarding:approve` | `platform.tenants.offboard` ᴿ | 200 | Step 2 by a different operator (`409 same_operator`; DB CHECK too; `request_expired`, `requester_not_authorised`, `approver_not_eligible`, §5.19); body `requested_at` (the request on the approver's screen, sent by the console): a request withdrawn and asked again since answers `409 request_changed` (FR-QA5-121); tenant → `offboarding`; creates the offboarding run (deadline + 30 days); ends the subscription |
| POST | `/platform/tenants/{tenant_id}/offboarding:withdraw` | `platform.tenants.offboard` ᴿ | 200 | Withdraw a pending request (`409 not_requested`; §5.19) |
| GET | `/platform/tenants/{tenant_id}/offboarding` | `platform.tenants.read` | 200 | Offboarding progress (§5.5.1); `409 not_offboarding` if never approved |
| POST | `/platform/tenants/{tenant_id}/offboarding:confirm-export` | `platform.tenants.offboard` ᴿ | 200 | Export gate: `{basis: school_confirmed \| delivered_by_us, reference}`; `409 export_already_confirmed` |
| POST | `/platform/tenants/{tenant_id}/offboarding:confirm-teardown` | `platform.tenants.offboard` ᴿ | 200 | Dedicated: `{kms_deletion_reference, host_teardown_reference}`; `409 not_dedicated`, `409 invalid_state` before the export gate |
| GET | `/platform/tenants/{tenant_id}/deletion-certificate/download-url` | `platform.tenants.read` | 200 | Presigned GET (≤ 5 min) of the certificate PDF; `409 certificate_pending`; audited |
| GET | `/platform/tenants/{tenant_id}/usage` | `platform.usage.read` | 200 | Daily aggregates (`from`, `to`) |
| GET | `/platform/usage` | `platform.usage.read` | 200 | All schools |
| GET | `/platform/tenants/{tenant_id}/ai-answers` | `platform.usage.read` | 200 | This month's AI answers against the school's bundle (`TenantAiAnswersOut`: `bundle` with included, used, extra answers, ex-GST overage so far, `quota_alert`; `null` without a bundle); 404 unknown school (docs/18 R4; §5.18) |
| GET | `/platform/usage/ai-quota-alerts` | `platform.usage.read` | 200 | `month` (default this month, IST): one row per school with its highest AI answer quota alert (80 or 100), answers counted and included answers (`AiQuotaAlertOut`); alert only (§5.10, §19 Q16) |
| GET | `/platform/usage/limit-alerts` | `platform.usage.read` | 200 | `period` (`current` default, or `previous`): each plan-limit crossing in each school's current (previous) billing period, newest first (`PlanLimitAlertOut`: `tenant_id`, `metric`, `threshold`, `period_start`, `usage_value`, `limit_value`, `crossed_at`); 422 for another `period`; not audited (§5.10, D57) |
| GET | `/platform/tenants/{tenant_id}/billing-account` | `platform.subscriptions.read` or `platform.invoices.read` | 200 | |
| PUT | `/platform/tenants/{tenant_id}/billing-account` | `platform.subscriptions.manage` ᴿ | 200 | Affects future invoices only |
| GET | `/platform/plans` · `/platform/plans/{plan_id}` | `platform.subscriptions.read`, `platform.plans.manage` or `platform.tenants.provision` | 200 | Provisioners read the catalogue to pick the school's plan (F13, lead decision D99, PO to confirm); admitted by `platform.tenants.provision` alone they need step-up (FR-IAM-035) |
| POST | `/platform/plans` | `platform.plans.manage` ᴿ | 201 | Creates a draft (new code or new version) |
| PATCH | `/platform/plans/{plan_id}` | `platform.plans.manage` ᴿ | 200 | Drafts only; `If-Match` = `row_version` ETag required (400 `if_match_required`; 412 when stale) |
| POST | `/platform/plans/{plan_id}/publish` · `/retire` | `platform.plans.manage` ᴿ | 200 | |
| GET | `/platform/ai-bundles` | `platform.subscriptions.read` or `platform.plans.manage` | 200 | AI answer bundles (§5.6); filter `status` (`published`, `retired`) |
| GET | `/platform/subscriptions` · `/platform/subscriptions/{sub_id}` | `platform.subscriptions.read` | 200 | Filter by `status` |
| POST | `/platform/subscriptions/{sub_id}/activate` · `/extend-trial` · `/change-plan` · `/cancel` | `platform.subscriptions.manage` ᴿ | 200 | Plan change at the next period (immediately for a trial; `If-Match` with the subscription's ETag, FR-PLT-140); cancel at period end (a trial at once) |
| PUT · DELETE | `/platform/subscriptions/{sub_id}/price-override` | `platform.subscriptions.manage` ᴿ | 200 | Amount + reason; DELETE clears |
| PUT · DELETE | `/platform/subscriptions/{sub_id}/ai-bundle` | `platform.subscriptions.manage` ᴿ | 200 | Body `ai_bundle_id`; `422 ai_bundle_not_available` for an unknown or retired bundle, `409 ai_bundle_needs_monthly_plan`, `409 invalid_state` when cancelled; DELETE removes it (§5.7) |
| POST | `/platform/subscriptions/{sub_id}/suspend` | `platform.subscriptions.manage` ᴿ | 200 | Only `past_due` after grace; exam-window rule (§9.3) |
| POST | `/platform/subscriptions/{sub_id}/reactivate` | `platform.subscriptions.manage` ᴿ | 200 | |
| GET | `/platform/invoices` · `/platform/invoices/{invoice_id}` | `platform.invoices.read` | 200 | Filters: `status`, `financial_year`, `tenant_id` |
| GET | `/platform/invoices/{invoice_id}/download-url` | `platform.invoices.read` | 200 | Presigned PDF download ≤ 5 min (§5.8.1); `409 invoice_draft`, `409 invoice_pdf_pending` |
| POST | `/platform/subscriptions/{sub_id}/keep` | `platform.subscriptions.manage` ᴿ | 200 | Takes back a cancellation at period end; 409 `invalid_state` when none is pending |
| POST | `/platform/tenants/{tenant_id}/subscription` | `platform.subscriptions.manage` ᴿ | 201 | New subscription for a school without one; `Idempotency-Key`; 409 `subscription_exists`, `overdue_invoices`, `tier_change`, `invalid_state` |
| POST | `/platform/invoices` | `platform.invoices.manage` | 201 | Manual draft for a subscription and period; `If-Match` with the **subscription's** ETag, because the draft is priced from it (FR-PLT-140); 409 `duplicate` (days already billed), `runs_into_next_period` (FR-PLT-149), `invalid_state` (trial, cancelled, or days after the end) |
| PATCH | `/platform/invoices/{invoice_id}` | `platform.invoices.manage` | 200 | Draft lines and notes only |
| DELETE | `/platform/invoices/{invoice_id}` | `platform.invoices.manage` | 204 | Drafts only (`If-Match`, FR-PLT-140) |
| POST | `/platform/invoices/{invoice_id}/issue` | `platform.invoices.manage` | 200 | Assigns the number (§10.3); `If-Match`: a draft changed since it was read answers 412 and uses no number (FR-PLT-140) |
| POST | `/platform/invoices/{invoice_id}/void` | `platform.invoices.manage` | 200 | Issued and unpaid; reason required |
| GET | `/platform/invoices/{invoice_id}/reminders` | `platform.invoices.read` | 200 | Payment reminder steps, what was e-mailed, the pause (§5.8b) |
| POST | `/platform/invoices/{invoice_id}/reminders/pause` | `platform.invoices.manage` | 200 | Issued invoice; reason required; 409 `invalid_state`, `already_paused` |
| POST | `/platform/invoices/{invoice_id}/reminders/resume` | `platform.invoices.manage` | 200 | 409 `not_paused` |
| GET | `/platform/invoices/{invoice_id}/payments` | `platform.invoices.read` | 200 | The invoice's payments, newest received first, incl. reversed (plain list; §5.9); 404 unknown invoice |
| POST | `/platform/invoices/{invoice_id}/payments` | `platform.invoices.manage` | 201 | Record manual payment (§5.9) |
| POST | `/platform/payments/{payment_id}/reverse` | `platform.invoices.manage` | 200 | Reason 10–500 characters; `recorded` only (`409 invalid_state`); invoice back to `issued` (§5.9) |
| POST | `/platform/invoice-runs` | `platform.invoices.manage` | 202 | Generate drafts for a month now (idempotent per month) |
| GET | `/platform/flags` | `platform.flags.read` | 200 | Global rows and overrides |
| PUT | `/platform/flags/{key}` | `platform.flags.manage` ᴿ | 200 | Global value and rollout % |
| PUT · DELETE | `/platform/flags/{key}/tenants/{tenant_id}` | `platform.flags.manage` ᴿ | 200 · 204 | Per-school override; removing it needs `If-Match` with the override's ETag (FR-PLT-140) |
| GET | `/platform/deployments` · `/platform/deployments/{deployment_id}` | `platform.fleet.read` | 200 | List: newest first, cursor-paged (`limit` 1-200, default 50; `cursor`; `next_cursor`), optional `status` and `tenant_id` (audit 2026-10-06 R-14) |
| PATCH | `/platform/deployments/{deployment_id}` | `platform.fleet.manage` ᴿ | 200 | `target_version`, `custom_domain`, `hostname`, `host_ref` (the last three dedicated only: 409 `shared_tier`; `If-Match`); 409 `deployment_decommissioned` once decommissioned (FR-PLT-141) |
| POST | `/platform/deployments/{deployment_id}/heartbeat-key:rotate` | `platform.fleet.manage` ᴿ | 200 | Returns the new key **once** for the runbook; `409 rotation_pending` while an earlier rotation is inside its 7-day overlap (audit 2026-10-06 R-15) |
| POST | `/platform/deployments/{deployment_id}/decommission` | `platform.fleet.manage` ᴿ | 200 | After an approved offboarding |
| GET | `/platform/fleet/versions` | `platform.fleet.read` | 200 | Running versions across deployments (version skew) |
| GET | `/platform/announcements` | any operator | 200 | Newest first, cursor-paged (`limit` 1-200, default 50; `cursor`; `next_cursor`; audit 2026-10-06 R-14) |
| POST | `/platform/announcements` | `platform.announcements.manage` | 201 | |
| PATCH | `/platform/announcements/{announcement_id}` | `platform.announcements.manage` | 200 | |
| POST | `/platform/announcements/{announcement_id}/approve` | `platform.announcements.manage` | 200 | Second operator approves a critical banner (§5.13, §5.19) |
| POST | `/platform/announcements/{announcement_id}/cancel` | `platform.announcements.manage` | 200 | |
| GET | `/platform/support/tickets` · `/{ticket_id}` | `platform.support.read` | 200 | |
| POST | `/platform/support/tickets` | `platform.support.manage` | 201 | Operator-created (email/phone/WhatsApp) |
| POST | `/platform/support/tickets/{ticket_id}/messages` | `platform.support.manage` | 201 | Reply or internal note |
| PATCH | `/platform/support/tickets/{ticket_id}` | `platform.support.manage` | 200 | Status, priority, assignee, personal-data flag |
| GET | `/platform/break-glass-requests` | any operator | 200 | Status list, newest first, cursor-paged (`limit` 1-200, default 50; `cursor`; `next_cursor`; audit 2026-10-06 R-14), optional `tenant_id` |
| POST | `/platform/break-glass-requests` | `platform.breakglass.request` | 201 | Records the request (school approval workflow: M1). `scope` is `{}` (the whole school) or `section_id` and/or `class_id` (UUIDs); any other key is `422` (audit DL-10) |
| POST | `/platform/break-glass-requests/{request_id}/emergency-confirm` | `platform.breakglass.emergency` ᴿ | 200 | Two different operators (SEC-029), within the request lifetime, with the re-checks of §5.19 |
| POST | `/platform/break-glass-requests/{request_id}/handover` | `platform.breakglass.request` ᴿ (always step-up) | 200 | Opens the school of an `active` request (§5.15): `{challenge}` → `{assertion, redeem_url, expires_in_s}`, `no-store`; only who asked (404), `409 breakglass_grant_inactive`, `support_handover_off`, `no_host_address` |
| POST | `/platform/break-glass-requests/{request_id}/withdraw` | `platform.breakglass.request` | 200 | Withdraw a waiting request (→ `revoked`; `409 invalid_state` otherwise); only the operator who made the request, `404` for anyone else |
| GET | `/platform/incidents` · `/{incident_id}` | `platform.incidents.read` | 200 | Newest first, cursor-paged; clocks (R3-1B, §5.15a); `close_blocked_by`, `reopen_count`, `last_reopened_at`, per school `reopen_pulled`, `reopen_pulled_at` (D49) |
| GET | `/platform/incidents/clocks` | `platform.incidents.read` | 200 | Open incident clocks due soon or overdue, most urgent first (`IncidentClockOut`; D49 part 2); read-only, never alerts or audits (§5.15a) |
| POST | `/platform/incidents` | `platform.incidents.manage` ᴿ | 201 | Summary: categories and counts only (422 otherwise) |
| PATCH | `/platform/incidents/{incident_id}` | `platform.incidents.manage` ᴿ | 200 | `If-Match` (400 `if_match_required`); status, CERT-In report (422 `before_t0` when before T0, `date_in_future`), schools told by phone or e-mail; 409 `incident_closed` once `closed` (D48); `status: closed` answers 409 `incident_cert_in_unreported` or `incident_school_not_notified` (D49; the same request may record the missing facts and close) |
| POST | `/platform/incidents/{incident_id}/schools` | `platform.incidents.manage` ᴿ | 200 | Upsert per school; 409 `incident_confirmed` after the second confirmation, `incident_closed` once closed |
| POST | `/platform/incidents/{incident_id}/confirm` | `platform.incidents.manage` ᴿ 2P | 200 | Two different operators (409 `same_operator`, `no_schools`, two-person codes, `incident_closed`); `If-Match` with the incident read (sent by the console): a school added or a confirmation given since answers 412 (FR-QA5-123); an expired first confirmation no longer counts and the next one is a first confirmation again (FR-PLT-142) |
| POST | `/platform/incidents/{incident_id}/confirm:withdraw` | `platform.incidents.manage` ᴿ | 200 | The operator who confirmed first takes it back, expired or not; 409 `not_requester`, `no_confirmation`, `incident_confirmed`, `incident_closed` (FR-PLT-142) |
| POST | `/platform/incidents/{incident_id}/reopen` | `platform.incidents.manage` ᴿ | 200 | Ask to reopen a closed incident with `reason` (summary rule, 422 otherwise); 409 `incident_not_closed`, `reopen_requested` (D48; an expired request is replaced, FR-PLT-142) |
| POST | `/platform/incidents/{incident_id}/reopen:confirm` | `platform.incidents.manage` ᴿ 2P | 200 | A different operator confirms; status back to `open`; 409 `no_reopen_request`, `same_operator`, `request_expired`, `requester_not_authorised`, `approver_not_eligible` |
| POST | `/platform/incidents/{incident_id}/reopen:withdraw` | `platform.incidents.manage` ᴿ | 200 | Withdraw a waiting or expired request; the incident stays closed; 409 `no_reopen_request` |
| POST | `/platform/incidents/{incident_id}/reopen:told` | `platform.incidents.manage` ᴿ | 200 | A dedicated-host school was told of a reopen: `{tenant_id, reopen_seq, channel}` (`phone`, `email`, `in_person`; a `note` field answers 422, D56); sets `reopen_pulled`; 404 school not on the incident; 409 `school_pulls` (shared tier), `reopen_not_pending`, `reopen_changed`; no `Idempotency-Key` (a repeat answers `reopen_not_pending`) (D49) |
| GET | `/platform/groups` | `platform.groups.read` | 200 | School groups, newest first, cursor-paged (`limit` 1-200); school count, `has_billing_account` (§5.9a) |
| POST | `/platform/groups` | `platform.groups.manage` ᴿ | 201 | `Idempotency-Key`; 409 `duplicate` (name) |
| GET | `/platform/groups/{group_id}` | `platform.groups.read` | 200 | The group and its schools in attach order (deployment and live subscription status only) |
| PATCH | `/platform/groups/{group_id}` | `platform.groups.manage` ᴿ | 200 | `If-Match`; `status: archived` 409 `group_has_schools` |
| GET | `/platform/groups/{group_id}/billing-account` | `platform.groups.read` or `platform.invoices.read` | 200 | 404 without one |
| PUT | `/platform/groups/{group_id}/billing-account` | `platform.groups.manage` ᴿ | 201 / 200 | Create, or replace with `If-Match` (400 `if_match_required`, 412) |
| POST | `/platform/groups/{group_id}/schools` | `platform.groups.manage` ᴿ | 200 | `{tenant_id}`; 404 unknown school; 409 `already_in_group`, `group_archived`, `school_closing`, `group_full`; no `Idempotency-Key` (a repeat answers `already_in_group`) |
| DELETE | `/platform/groups/{group_id}/schools/{tenant_id}` | `platform.groups.manage` ᴿ | 200 | 404 not in this group; 409 `group_draft_open` |
| GET | `/platform/groups/{group_id}/invoice-preview?month=YYYY-MM` | `platform.invoices.read` | 200 | Writes nothing; 409 `no_group_billing_account` |
| POST | `/platform/groups/{group_id}/invoices` | `platform.invoices.manage` | 201 | `{month}`, `Idempotency-Key`; one consolidated draft; 409 `nothing_to_consolidate`, `empty_invoice`, `group_archived`, `no_group_billing_account`. `GET /platform/invoices?group_id=` lists a group's invoices |
| GET | `/platform/operators` | `platform.operators.manage` (no step-up) | 200 | |
| POST | `/platform/operators` | `platform.operators.manage` ᴿ | 201 | Invite: `{email, display_name, roles}`; the set-up link goes by e-mail. `409 email_disabled`, `email_taken`, `duplicate` |
| PUT | `/platform/operators/{operator_id}/roles` | `platform.operators.manage` ᴿ | 200 | Not own roles; keep ≥ 1 owner; `If-Match` with the operator's `version` (400 `if_match_required`, 412 when another operator changed the roles first; FR-QA5-120) |
| POST | `/platform/operators/{operator_id}/deactivate` | `platform.operators.manage` ᴿ | 200 | Deletes their account |
| POST | `/platform/operators/{operator_id}/send-link` | `platform.operators.manage` ᴿ | 200 | `{purpose: setup\|reset, expires_at}`; to their own address, never your own account |
| POST | `/platform/operators/{operator_id}/two-step-reset` | `platform.operators.manage` ᴿ | 201 | Step 1 of 2 (§5.20); `409 own_account`, `invalid_state`, `recovery_open` |
| GET | `/platform/tenants/{tenant_id}/owners` | `platform.identity.recover` ᴿ | 200 | Owners by name and whether each can sign in; `409 dedicated_host` |
| POST | `/platform/tenants/{tenant_id}/owner-recoveries` | `platform.identity.recover` ᴿ | 201 | Step 1 of 2: `{membership_id, what: password\|two_step, written_request: true, called_back: true}`; `404 owner_not_found`, `409 recovery_open`, `two_step_off` |
| GET | `/platform/recoveries` | `platform.identity.recover` or `platform.operators.manage` (no step-up) | 200 | Only the kinds the operator may act on; optional `tenant_id`; cursor-paged |
| POST | `/platform/recoveries/{recovery_id}/confirm` | the permission of its kind ᴿ | 200 | Step 2 of 2, `no-store`: `{recovery, credential?}`; `409 same_operator`, `own_account`, `request_expired`, `requester_not_authorised`, `approver_not_eligible`, `invalid_state` |
| POST | `/platform/recoveries/{recovery_id}/withdraw` | the permission of its kind ᴿ | 200 | Only who asked (404 otherwise) |
| GET | `/platform/audit/events` | `platform.audit.read` | 200 | Filters: `actor`, `action`, `tenant_id`, `from`, `to` (`[from, to)`, times with an explicit offset, 422 without one); CSV via `Accept: text/csv` |
| POST | `/platform/audit/verify` | `platform.audit.read` | 202 | Runs verification; result in the job. One per operator every 10 minutes (`platform_audit_verify`, `429 rate_limited`; audit 2026-10-06 R-19) |
| GET | `/platform/jobs/{job_id}` | any operator | 200 | Visible to the job's creator or holders of `platform.audit.read`; otherwise 404 |

### 8.2 Fleet (machine to machine)

| Method | Path | Authentication | Notes |
|---|---|---|---|
| POST | `/fleet/heartbeat` | `require_fleet_signature()` (HMAC, §12.2) | 200; not routed through the BFF or the dedicated edge; rate limit 1 per minute per deployment |

### 8.3 School app additions (tenant API, `sos_app`)

Served by `app/platform/tenant_api.py` in the caller's `tenant_session`.

| Method | Path | Permission | Status | Notes |
|---|---|---|---|---|
| GET | `/tenant/billing` | `tenant.billing.read` | 200 | Plan, status, period, trial end, usage vs limits (via `core.current_subscription()`); `ai_bundle` (bundle, included answers, ex-GST prices, this month's answers, `extra_answers`, `overage_so_far_inr`, `quota_alert`) or `null` (§5.18) |
| GET | `/tenant/billing/invoices` | `tenant.billing.read` | 200 | Own issued invoices, newest first (last 24): number, period, total, amount due, status |
| GET | `/announcements` | any active member (`session.authenticated`) | 200 | Active announcements for this school, EN and TE (§14) |
| POST | `/support/tickets` | `support.ticket.create` | 201 | Opens a ticket via `platform.service.open_ticket_from_tenant`; text redacted before storage |
| GET | `/support/tickets` · `/support/tickets/{ticket_id}` | `support.ticket.create` | 200 | The tickets the caller opened, or every ticket of the school with `support.manage` (owner, principal, office admin); others' tickets answer 404 (audit 2026-10-06 R-17); internal notes never shown |
| POST | `/support/tickets/{ticket_id}/messages` | `support.ticket.create` | 200 | Reply on a ticket the caller opened, or on any ticket of the school with `support.manage` |

## 9. Billing lifecycle

### 9.1 States

```mermaid
stateDiagram-v2
  [*] --> trial: provisioned with trial
  [*] --> active: provisioned as paid
  trial --> active: billing_admin activates (step-up)
  trial --> cancelled: school declines
  active --> past_due: issued invoice unpaid after due date (daily job)
  past_due --> active: payments cover all overdue invoices (automatic)
  past_due --> suspended: billing_admin, step-up, after 15-day grace, exam-window rule
  suspended --> active: payment recorded and billing_admin reactivates
  active --> cancelled
  past_due --> cancelled
  suspended --> cancelled
  cancelled --> trial: new subscription for a school that stays or returns
  cancelled --> active: new subscription, paid from today
  cancelled --> [*]
```

### 9.2 Rules

| Rule | Detail |
|---|---|
| Payment terms | Due date = issue date + `billing.payment_terms_days` (default 15) |
| Past due | The daily job (`billing.mark_past_due`, 06:00 IST) sets `past_due` when any issued invoice is unpaid after its due date; `past_due_since` = first such day; `grace_ends_on` = `past_due_since` + 15 days |
| Grace | **15 days**. During grace nothing changes for the school except reminder emails and a banner on its Plan & billing page |
| Suspension | **Never automatic.** Only a `billing_admin` (or `platform_owner`) with step-up, after `grace_ends_on`, with a reason. The service re-checks every condition |
| Reactivation | Automatic back to `active` when a past-due school pays or its overdue invoice is voided (FR-PYR-003); a subscription with nothing overdue cannot be suspended (`409 nothing_overdue`); from `suspended`, a billing admin reactivates after payment. A school on a security hold stays suspended until an operator lifts the hold (§5.5, R-18) |
| Trial end | The school's billing contact is e-mailed 14 and 3 days before (§5.8b, FR-SHW-043); operators see the trials ending in the next 14 days on the dashboard; nothing happens automatically at the end; the dashboard lists expired trials for a decision |
| Reminders | Billing email at issue, 3 days before due, on the due date, and 7 and 14 days after, to the billing account's address, once each, pausable per invoice (built wave F11, §5.8b; English templates, `app/platform/email_templates.yaml`) |
| Cancellation | Stops future invoices; issued invoices stay payable; offboarding is a separate, explicit flow (§5.5) |
| Plan change | Takes effect at the next period start; no proration in M0 |

### 9.3 Protected board-exam windows

Suspension for non-payment must not cut off a school during board exams or registration deadlines. This protects billing suspensions only: a security suspension (principle 5) is immediate inside a window too (AA-16). Windows are configured in `apps/api/app/platform/billing.yaml` (`protected_windows`: key, name, boards, start, end, verified). Since D78 (ADR-0057) they are a copy of every board window of the portal calendar (`app/dq/config/portal_calendar.yaml`: CBSE registration and list of candidates including the Class X second exam LOC, CISCE registration, AP SSC nominal roll and exam fee), with the calendar's `verified: false`; the all-school portals (UDISE+, APAAR) and the school's administrative deadlines (`school_admin`: SARAS, OASIS, disclosure; ADR-0057 amendment A1) are not copied, and board exam sittings are not in the calendar yet. `tests/platform/test_board_sync.py` keeps the copy equal to the calendar (the control plane never imports `app.dq`). A window matches through `deployments.boards`, which the daily collector keeps current (§7). If today is inside a window that applies to the school's boards, suspension additionally requires `exam_window_override_by` = a `platform_owner` who approves with step-up; the event records both operators. The `409 exam_window` refusal names the window and, for an unverified one, its expected dates with "not verified"; the override's `subscription.suspended` summary records `exam_window` (key) and `exam_window_verified`. There is no automatic dunning step today (suspension is always manual); any future one must check the same windows.

## 10. Invoice generation job

### 10.1 Schedule and idempotency
- Beat task `billing.generate_invoices` runs daily at 02:00 IST; only the first run of a month does work (and on demand via `POST /platform/invoice-runs`). Beat task `billing.daily` (06:00 IST) rolls ended periods and marks past-due subscriptions. Each subscription rolls in its own transaction, so one that fails (logged by id, tried again the next day) holds back no other (FR-DDA-226). When it rolls an active or past-due subscription it also makes the draft of each period it moves through (idempotent per period), so periods skipped while the job did not run are still invoiced (audit 2026-10-17 L-11). Periods roll from the subscription's **billing anchor day** (`billing_anchor_day`, migration `0071_subscription_billing_anchor`; FR-PLT-015): the day of the month it was first billed (set when it starts active or a trial is activated; backfilled from its earliest non-void invoice). Each period ends on that day clamped to the month's length, so a subscription billed on the 31st runs 31 Jan → 28 Feb → 31 Mar → 30 Apr instead of staying on the 28th; a subscription that had already drifted returns to its anchor day on its next roll. Drafts for the subscription's own periods use the same rule; a manual draft for another start date covers plain months from that date.
- An operator can run the current month or an earlier one only (422 `month_not_started` otherwise, FR-DDA-151): an early run would bill a half-collected month of AI answers and students.
- It records a `platform.job_runs` row with `idempotency_key = 'invoices.generate:<YYYY-MM>'`; a rerun resumes rather than duplicates. The unique index `one_invoice_per_period` guarantees at most one live invoice per subscription and period.

### 10.2 What it creates
- For each subscription in `active` or `past_due` whose next period starts in the run month (monthly: every month; annual: on the anniversary month): one **draft** invoice for the coming period (billing in advance). Trials and cancelled or suspended subscriptions are skipped.
- Lines, in this order (ADR-0038), all with the plan's SAC code and GST rate:
  1. `subscription`: plan base price (or the negotiated price override) for the period;
  2. `one_time_fee`: "Implementation and data verification (one-time)" at the plan's one-time fee, when it is above 0 and no live invoice of the subscription carries one (§5.6);
  3. `per_student`: for per-student plans, `max(students_active, included_students) − included_students` extra students at the per-student price, where `students_active` is taken from `usage_daily` on the last day of the previous month;
  4. `addon`: the AI answer bundle for the period, billed in advance ("AI answers: Standard bundle, 1,000 answers a month (start to end)");
  5. `usage_overage`: the AI answers above the bundle's quota in the calendar month **before** the month the period starts in (M), billed in arrears: "AI answers above the Standard bundle, March 2027: 250 extra answers × ₹1.50" (quantity 250 at ₹1.50 = ₹375.00; `usage_month` = M). Only when M is on or after the bundle's `ai_bundle_from` and no live invoice of the subscription already bills M. Answers = the sum of `usage_daily.ai_answers` over M's IST days (§11); the draft run on the 1st at 02:00 IST follows the collector's 01:30 IST run for the month's last day. **Closing invoice** (audit 2026-10-17 L-11): when a subscription ends at period end, `billing.daily` makes one draft dated the day after the end (period of one day, no service line) with the overage of every month not billed yet, from the month before its last period began to the month of its last day; the one-line-per-month rule still holds. Before that it discards the subscription's own drafts for periods from the end on (the monthly run may already have drafted the coming period before the cancel was asked; audited `invoice.draft_discarded`, cause `subscription_ended`; a draft a group's consolidated invoice bills is left for the billing admin; audit A1 2026-11-24).
- Tax: place of supply = billing account state code. If it equals the supplier's state code (supplier legal name, GSTIN and state code from `SOS_BILLING_SUPPLIER_LEGAL_NAME`, `SOS_BILLING_SUPPLIER_GSTIN`, `SOS_BILLING_SUPPLIER_STATE_CODE`; AP = 37; the API refuses to start in staging/prod with the dev placeholders), CGST 9% + SGST 9%; otherwise IGST 18%. Line amounts are rounded half-up to paise; each tax is computed on the taxable value and rounded half-up to paise.
- Drafts appear in the invoice list for review; a billing admin issues them (usually the same day).
- **Guards (audit 2026-10-05 hardening):** no draft (run or manual) for a school that is `offboarding` or `deleted`; a draft whose period overlaps any live (not void) invoice of the subscription is not made (manual: `409 duplicate`, "An invoice already covers this period or part of it"); a line's `unit_price_inr` may be negative only on an `adjustment` line (a credit; there are no credit notes): a `discount` is entered positive and stored as a deduction, and the total can never go below zero (`negative_total`).

### 10.3 Numbering (on issue)
- Financial year runs 1 April to 31 March (IST): an issue date in April 2026–March 2027 belongs to `2026-27`.
- In the issuing transaction: `INSERT INTO platform.invoice_sequences (financial_year) VALUES (:fy) ON CONFLICT DO NOTHING`, then `SELECT last_number FROM platform.invoice_sequences WHERE financial_year = :fy FOR UPDATE`, increment, update, and set `invoice_number = 'SOS/' || :fy_short || '/' || lpad(:n::text, 6, '0')` (e.g., `SOS/26-27/000123`, 16 characters).
- Numbers are **gapless**: drafts have no number; voided invoices keep theirs; numbers are never reused.
- The format is config (`billing.invoice_number_format = "{prefix}/{fy_short}/{seq:06d}"` in `apps/api/app/platform/billing.yaml`), giving 16 characters, the CGST Rule 46 limit; the column CHECK allows at most 16. Confirm with a CA before the first real invoice (§19, Q2).

## 11. Usage metering

| Metric | Definition (per school, per IST day) |
|---|---|
| `active_users` | Distinct users with at least one sign-in or audited action that day |
| `staff_users` | Active memberships at end of day |
| `students_active` | Students with status `active` when counted (the school's current roll; provisional, left and graduated students do not count; ADR-0076, D94) |
| `storage_bytes` | Sum of the recorded sizes of every stored file: document versions (uploads, import files and generated certificate, receipt and report card PDFs; quarantined versions excluded), export, pre-check and print-job files until their export is purged, and the full data export until it is purged (ADR-0076 as amended, FR-PLT-074..079; S3 is never read) |
| `generated_file_bytes` | The part of `storage_bytes` that SchoolOS generated (everything but the school's own uploads); `null` = not known (days before `0139_file_sizes`, older dedicated hosts) |
| `documents` | Active documents |
| `ai_queries` | Questions asked in Ask (`kb.queries` rows created that IST day) |
| `ai_answers` | **Billable AI answers**: those rows with a status in `billing.yaml` → `ai_answers.billable_statuses` (`answered`; `not_found`, `refused`, `search_only` and `error` are free), except rows on a route in `ai_answers.excluded_routes` (`memory`: "remember this" replies, D50). Billed against the AI answer bundle (§10.2) |
| `ai_input_tokens`, `ai_output_tokens`, `ai_cost_usd` | From the LLM gateway's per-tenant meters (operators only; never shown to schools) |
| `ai_cost_inr` | `ai_cost_usd` × FX rate from config (`billing.usd_inr_rate`): an **estimate** of our AI spend, never a price a school pays |

- **Shared tier:** beat task `usage.collect_daily` (01:30 IST) calls `core.list_tenant_ids(ARRAY['active','suspended'])` and, for each school, `core.tenant_usage_summary(tenant_id)` (memberships, users, sections and years; **counts only**; it will not grow, ADR-0076), plus aggregate counts in the school's own `tenant_session` (distinct users with audited actions that IST day, Ask questions and billable answers, active students, active documents and stored bytes; ADR-0020 B2 and B9, ADR-0076); results are upserted into `platform.usage_daily` with `source = 'shared_collector'`.
- **Coverage:** `active_users`, `staff_users` (active memberships), `ai_queries` and `ai_answers` are real. The two AI counts are taken in the school's own `tenant_session` like the active-user count (RLS applies; only `status`, `tenant_id` and `created_at` are read and only the numbers leave; ADR-0020 amendment B2, ADR-0038). `students_active` (students with status `active`), `documents` (active documents) and `storage_bytes` (the size of every stored document version, import files included; quarantined versions are discarded and do not count; since wave F12 also export, pre-check and print-job files and the full data export until purged, with the generated part in `generated_file_bytes`, `usage.stored_bytes`, D95) are real too since audit 2026-10-17 L-09: one aggregate query in the school's own `tenant_session` (`usage.holdings`; counts only; the relations and columns it may read are fixed by [ADR-0076](adr/ADR-0076-usage-meters-student-document-and-storage-counts.md) and pinned in `tests/platform/test_boundaries.py` and `test_usage_meters.py`; no definer function or `definer_access` policy, D94), taken when the collector runs (01:30 IST, about end of day). Per-student invoice lines (§10.2) and the `students`, `documents` and `storage_gb` limit alerts use them. The AI tokens and cost are still recorded as 0 until the gateway meters join the snapshot. **Dedicated hosts** send the same three numbers in the heartbeat `usage` block (schema version 1 already carries them, so no control-plane change comes first): a host on a release before this fix keeps sending 0 until it is upgraded.
- **`usd_inr_rate`** (`billing.yaml`, with `usd_inr_rate_reviewed_on`; equal to `knowledge/config/models.yaml` `budget.usd_inr_rate`, pinned by a test): reviewed on the first working day of each month against the RBI reference rate (published by FBIL) and changed by a normal PR when it differs by more than 2%. It only converts cost estimates (AI spend on the dashboard, the school AI budget); plans, bundles and overage are fixed INR prices. **95.97** since the 2026-10-03 review: the FBIL USD/INR reference rate of 28 Sep 2026 (95.968), the latest that could be confirmed that day; it replaced the stale 84.00 of September 2026 (§19 Q17).
- **AI answer allowance:** after the counts, the collector calls `billing.sync_ai_allowance` for every live school, so the bundle's included answers in the school's session match its subscription (§5.7; ADR-0020 amendment B3). Idempotent; a failure is logged with ids only.
- **Dedicated tier:** the host computes the same function (`usage.snapshot`, its own `tenant_session`) locally and sends the numbers in its heartbeat `usage` block; the control plane upserts them with `source = 'heartbeat'`. The signed answer's billing summary carries the latest counts back against the plan's limits for the school's own Plan and billing page (ADR-0076).
- **Thresholds:** after each upsert, compare with plan limits; on first crossing of 80% and 100% per metric per billing period, record a row in `platform.usage_threshold_events` and `usage.limit_threshold_crossed` in the platform audit log. Schools learn of crossings through the hourly school-side pulls (§5.10: in-app, and e-mail to the owner and principal at 100 %, D70) and, since wave F11, an e-mail to the school's billing contact at 80 % and 100 % (§5.8b); operators see them in the console (no e-mail digest, D94).

## 12. Fleet and heartbeat protocol

### 12.1 Sending
- Every dedicated host's `beat` sends `POST https://<control-plane-host>/api/v1/fleet/heartbeat` every **5 minutes** (±30 s jitter), outbound only.
- Shared-tier deployments do not send heartbeats; the shared stack is monitored directly (11).

**Usage window (audit AA-09, owner decision 2026-10-04).** `usage.date` counts only for today or yesterday (IST): an older day is ignored (the heartbeat still counts; logged `fleet.heartbeat.usage_too_old` with IDs only) and a future day is refused (`422 usage_date_in_future`). Tests: `tests/platform/test_heartbeat.py` `test_AA_09_*`.

### 12.2 Authentication (SEC-028)

| Header | Value |
|---|---|
| `X-SOS-Deployment` | deployment UUID |
| `X-SOS-Key-Id` | key identifier (current or next key) |
| `X-SOS-Timestamp` | Unix time in seconds (UTC) |
| `X-SOS-Signature` | `v1=` + lowercase hex of `HMAC-SHA256(key, timestamp + "." + raw_body)` |
| `X-SOS-Signature-V2` | `v2=` + lowercase hex of `HMAC-SHA256(key, "req." + timestamp + "." + raw_body)`; sent alongside v1 and checked first when present (a wrong v2 is refused); v1 alone is accepted while `SOS_HEARTBEAT_ACCEPT_V1_SIGNATURE` (default true; ADR-0058 amendment, audit CP-03) |

The control plane (`require_fleet_signature()` in `app/platform/fleet.py`) checks, in this order, storing nothing on any failure:
1. deployment and key ID known, and the key currently valid (current key, or the next key during a rotation; the old key stops working at the first accepted heartbeat signed with the next key, and at the latest 7 days after rotation started: audit 2026-11-09 CP-02) → else `401`, no detail;
2. `|now − timestamp| ≤ 300 s` (**5-minute skew window**) → else `401`;
3. body ≤ 16 KB → else `422`;
4. HMAC over the exact bytes received, compared in constant time → else `401`;
5. typed schema (no free text; a field the control plane does not know yet is ignored, never stored and never a reason to refuse, §12.6) → else `422`;
6. `deployment_id` and `tenant_id` in the body match the registry → else `401`;
7. `nonce` not seen in the last 10 minutes (Valkey, per deployment) → else `409 replay`;
8. at most one accepted heartbeat per deployment per minute → else `429`.

Rejections are logged as `fleet.heartbeat.rejected` with a reason code (not audited individually).

Keys are 32 random bytes, one per deployment, generated at provisioning and on rotation, stored **wrapped** (KMS; the local-dev wrapper outside AWS) in `platform.deployments` — not hashed, because the control plane must recompute the HMAC — and on the host in AWS Secrets Manager (read at start-up by `deploy/dedicated/scripts/fetch-secrets.sh` into a 0600 env file). Rotation keeps the old and new keys valid together for 7 days (`fleet.key_rotation_overlap_days` in `billing.yaml`). A second rotation inside that overlap answers `409 rotation_pending`: it would otherwise promote the pending key and drop the one the host may still sign with (double click or retry; the new key is shown once, so the request cannot be replayed). After the overlap the pending key is promoted first and the rotation proceeds (audit 2026-10-06 R-15). The first accepted heartbeat signed with the next key promotes it at once and ends the old key (audit `deployment.heartbeat_key_promoted`; audit 2026-11-09 CP-02, as the Tally agent does, ADR-0032), so after a leak the operator rotates, installs the new key and the leaked key stops working at the host's next heartbeat; a new rotation is then accepted straight away.

### 12.3 Payload (schema version 1)

No personal data: no names, emails, phone numbers, free text from users, file names or document titles. Only versions, states, timings and counts.

```json
{
  "schema_version": 1,
  "deployment_id": "0192…",
  "tenant_id": "0192…",
  "sent_at": "2026-09-26T04:35:00Z",
  "nonce": "0192…",
  "app_version": "2026.10.1",
  "git_sha": "3f2c1ab",
  "db_revision": "0006_ops",
  "health": { "api": "ok", "worker": "ok", "beat": "ok", "db": "ok", "valkey": "ok", "s3": "ok" },
  "queues": { "ingest": {"depth": 0, "oldest_s": 0}, "exports": {"depth": 1, "oldest_s": 12} },
  "errors_5xx_rate_15m": 0.0,
  "host": { "disk_used_pct": 41.5, "mem_used_pct": 63.0, "load_1m": 0.4, "uptime_s": 864000 },
  "db": { "size_bytes": 5368709120, "connections": 18 },
  "backup": { "last_base_backup_at": "2026-09-25T20:31:00Z", "wal_archive_lag_s": 42,
              "last_pg_dump_at": "2026-09-25T21:05:00Z", "status": "ok" },
  "tls": { "cert_expires_at": "2026-12-01T00:00:00Z" },
  "audit": { "last_verified_at": "2026-09-26T00:10:00Z", "result": "ok" },
  "usage": { "date": "2026-09-25", "active_users": 23, "staff_users": 41, "students_active": 1984,
             "storage_bytes": 21474836480, "documents": 812, "ai_queries": 57,
             "ai_answers": 49,
             "ai_input_tokens": 410000, "ai_output_tokens": 52000, "ai_cost_usd": 3.1200 }
}
```

`usage` is the latest complete IST day; the control plane upserts it once per day. `ai_answers` (billable AI answers, §11) is optional: hosts older than `0041_billing_catalogue` omit it and it is stored as 0. The control plane is upgraded before the hosts (§12.6); a field it does not know yet is ignored, not refused.

### 12.4 Response

`200` with:

```json
{ "received_at": "2026-09-26T04:35:01Z", "target_version": "2026.10.1", "min_supported_version": "2026.09.2",
  "announcements": [ { "id": "0192…", "severity": "maintenance", "title_en": "…", "title_te": "…",
                       "body_en": "…", "body_te": "…", "starts_at": "…", "ends_at": "…" } ] }
```

Since 2026-11-08 (ADR-0058, W3-05) the answer also carries `request_nonce` (the request's nonce), `feature_flags` (every flag the school is subject to, evaluated for it: key → on/off), `ai_allowance.included_answers` (the live subscription's bundle; `null`: no bundle) and `billing` (plan code, name, tier and period, status, current period, trial, past-due and grace dates, `cancel_at_period_end`, `amount_due_inr`, `next_invoice_on`, `next_invoice_amount_inr`, and since 2026-11-16 `usage_date` and `usage`: the latest counts the control plane holds for the school, from its own heartbeat, against the plan's limits, `metric`, `used`, `limit`, `percent` per metric, ADR-0076; `null`: no live subscription). Platform rows of that one school only, never student data (counts only).

**Signed answer.** The control plane signs the answer with the key that verified the request: `X-SOS-Key-Id`, `X-SOS-Timestamp`, `X-SOS-Signature: v1=<hex HMAC-SHA256(key, timestamp + "." + raw_body)>` and `X-SOS-Signature-V2: v2=<hex HMAC-SHA256(key, "ans." + timestamp + "." + raw_body)>` (the direction label means a signed request can never pass as an answer, or the reverse; ADR-0058 amendment, audit CP-03). The host checks v2 when present and v1 alone only while `SOS_HEARTBEAT_ACCEPT_V1_SIGNATURE` is true. The host (`heartbeat_client.verify_answer`) refuses an answer that is unsigned, has another key id, a timestamp more than 300 s off, a wrong signature (constant-time compare), an invalid body or another `request_nonce`; it then applies nothing, keeps its last good state and logs `fleet.heartbeat.answer_rejected` with the reason code only (`unsigned`, `unknown_key`, `bad_timestamp`, `stale`, `bad_signature`, `schema`, `nonce_mismatch`). For one release `SOS_HEARTBEAT_ANSWER_UNSIGNED_OK=true` lets a host take an unsigned answer for announcements only (docs/10 §11).

**What the host applies** (`app/platform/heartbeat_apply.py`; three independent, idempotent steps, each keeping the last good state when it fails, `fleet.heartbeat.apply_failed` with the step in `action`):
- announcements: cached in its Valkey for the school app (§14), as before;
- `feature_flags`: written as the school's overrides in the host's own `platform.feature_flags` as `sos_platform` (`flags.apply_deployment_flags`); an override whose key is no longer sent is removed; each change audited `flag.override_set` / `flag.override_removed` (actor `system`, `source: heartbeat`) on the host's platform chain. `sos_app` still only reads the table (§19 Q5);
- `ai_allowance`: `tenancy.service.set_ai_answer_allowance` (ADR-0020 B3; audited `tenant.ai_allowance_set` on the school chain when it changes; §5.7, §19 Q19);
- `billing`: stored in the host's Valkey (no expiry, replaced by each verified answer) for the Plan and billing page (§5.18, §19 Q7).

The answer never carries commands; host changes go through the deploy pipeline.

### 12.5 Deployment status

| Status | Condition |
|---|---|
| `provisioning` | Created; no valid heartbeat yet |
| `healthy` | Valid heartbeat within 20 minutes and all `health` values `ok` |
| `degraded` | Valid heartbeat within 20 minutes with any value not `ok`, backup older than 26 hours, WAL lag over 15 minutes, disk over 85%, or certificate expiring in under 14 days |
| `unreachable` | No valid heartbeat for **20 minutes** (checked every 5 minutes by `fleet.check_staleness`) |
| `decommissioned` | Offboarded and host destroyed |

Status changes are written to the platform audit log (`actor_type = 'system'`) and drive alerts (11 §11). Every accepted heartbeat updates `last_heartbeat_at`, `last_heartbeat` and `app_version`; individual heartbeats are not audited.

### 12.6 Version skew between hosts and the control plane (ADR-0015 amendment 2026-11-17; FR-PLT-106..112)

| Channel | Direction | Model | Unknown fields |
|---|---|---|---|
| `POST /api/v1/fleet/heartbeat` | host → control plane | `HeartbeatIn` (`health`, `queues.*`, `host`, `db`, `backup`, `tls`, `audit`, `usage`) | ignored, name logged, never stored |
| heartbeat answer | control plane → host | `HeartbeatOut` (`announcements`, `feature_flags`, `ai_allowance`, `billing` with `usage` and `stored_files`) | ignored by the host |
| `POST /api/v1/fleet/whatsapp-relay/pull` | host → control plane | `RelayPullIn` | ignored, name logged, never stored |
| relay pull answer | control plane → host | `RelayPullOut` (`envelopes`) | ignored by the host |

- **Lenient on names, strict on values.** The inbound models are pinned in `app/platform/host_compat.py::LENIENT_HOST_MODELS` (`extra="ignore"`); every other `In` model of the control plane keeps `extra="forbid"`. A known field with a wrong type or an unknown enum value, and any `schema_version` other than 1, is still `422`.
- **Never stored, never logged by value.** Storage is written from the validated model only. One log line per request lists the ignored dotted names in `action` (at most 10, then `+N`; a name not shaped like `[a-z][a-z0-9_]*` shows as `?`) and their number in `count`: `fleet.heartbeat.unknown_fields` / `fleet.whatsapp_relay.unknown_fields`, `outcome: ignored`.
- **Authentication first, unchanged.** The HMAC covers the exact raw body and is checked before parsing; a field added after signing is a `401`.
- **Expand → migrate → contract.** A new field ships optional with a safe default; it is made required only when both sides send it, a release later at the earliest. A breaking change bumps `schema_version`, and the receiver supports the new version first.
- **Recorded.** `app_version` per deployment (fleet versions view, `GET /platform/fleet/versions`); `schema_version`, `git_sha` and `db_revision` in `last_heartbeat`.
- **Counted per deployment** (FR-PLT-130..132, lead decision D104). How many heartbeat fields were ignored is kept with the last accepted heartbeat (`last_heartbeat._ignored_field_count`, a count only, replaced by each heartbeat; no column). It is shown as `ignored_field_count` on `GET /platform/deployments[/{id}]` and on the deployment page, with "upgrade the control plane first" while it is above 0. Relay pulls are not counted (log line only).
- **Order.** Control plane first, then hosts (docs/10 §15.5).
- Not crossing a version boundary: `notifications.quota_sync` and `privacy.breach_sync` (incident notices) read the control plane in-process on the shared deployment, in the same release.

## 13. Dedicated-tier provisioning runbook (outline)

Full steps live in the ops runbook (11 §8, R10). Outline:

### 13.1 Before
1. Signed order and DPA; plan is a dedicated-tier plan; billing account complete.
2. Custom domain decided (optional) and the school's IT contact knows how to add a DNS record.

### 13.2 Build
1. **Panel:** Provision school → Dedicated (step-up). Creates the deployment (`provisioning`), subscription, billing account, tenant ID and heartbeat key; shows the key **once**.
2. **Terraform:** `infra/terraform/envs/dedicated-template` with one tfvars file and one backend config per school, using module `dedicated_host`: EC2 in ap-south-1 (encrypted EBS, IMDSv2 only, no SSH, SSM agent), security group allowing only 80/443 inbound, host KMS key, files bucket and backup bucket (ap-south-2) encrypted with that key, instance role limited to those buckets, keys and its Secrets Manager secrets, CloudWatch log group (400 days).
3. **Secrets:** database passwords, `SOS_SERVICE_TOKEN_KEY`, `SESSION_SECRET` and the heartbeat key into AWS Secrets Manager under `sos/dedicated/<code>/`, and the host's sign-in secret with its sealed copy (docs/10 §11.4).
4. **Host bootstrap** (SSM document): apply the OS hardening baseline (SEC-030), install the container runtime, pull images **by digest**, write `deploy/dedicated/compose.yaml` with `SOS_DEPLOYMENT_MODE=dedicated`, run `infra/db/bootstrap.sql`, run the `migrate` service, then provision the tenant with the chosen tenant ID and create the owner invite. The host-side command is `python -m app.platform.provision_dedicated` (docs/10 §15; `deploy/dedicated/README.md`, Provisioning step 6).
5. **Identity:** nothing to create: the host has its own accounts (ADR-0080). To allow break-glass access, its sign-in secret holds the control plane's public keys (docs/10 §11.4).
6. **DNS and TLS:** default host name, and the school's CNAME for the custom domain; Caddy obtains certificates via ACME; HSTS on.
7. **Backups:** enable WAL-G archiving and nightly base backup + `pg_dump` to the ap-south-2 bucket; **run a restore test** to a scratch host before go-live.

### 13.3 Verify and hand over
1. First valid heartbeat → status `healthy`; smoke tests pass; audit chain verified.
2. Owner accepts invite and enrols MFA; tenant status `active`; platform audit records go-live.
3. For later changes (suspend, reactivate, upgrade), engineers run fleet commands through the deploy pipeline (SSM Run Command), never by logging into the host.

### 13.4 Decommission
After offboarding approval (§5.5): final export delivered → data deleted → host KMS key scheduled for deletion (crypto-shredding of host storage and backups) → Terraform destroy → buckets emptied and removed after the backup retention window → deployment `decommissioned` → certificate of deletion.

## 14. Announcements

- Operators create a bilingual announcement with severity, audience and schedule (§5.13). Both languages are required while Telugu is shown; English only while it is hidden (ADR-0036).
- **Delivery to shared-tier schools:** the `sos_app` role cannot read `platform.announcements`. A platform job (`announcements.publish`, every minute and on every change) writes the currently active announcements (no personal data) to a Valkey key; `GET /api/v1/announcements` in the school app reads that key and filters by the school's tier and ID.
- **Delivery to dedicated hosts:** included in the heartbeat response (§12.4) and cached on the host.
- The school app shows them as a dismissible banner (critical: not dismissible until it ends) in the user's language.
- **Banner only** (owner decision 2026-10-04): an announcement creates no school notification (no bell item, no email). The control plane never writes school notifications (ADR-0020), so the `announcement.new` notification template, which nothing sent, was removed.
- Cancelling removes it from the next publish (within one minute on shared; next heartbeat on dedicated).

## 15. Support tickets

- **Opening:** school staff open tickets in the school app (Help → Contact support); the school API calls `platform.service.open_ticket_from_tenant(ctx, …)`, which writes through `platform_session()`. Operators can also open tickets on a school's behalf from email, phone or WhatsApp.
- **No student data.** The form shows a clear warning in English and Telugu: "Don't include student names, dates of birth, Aadhaar or phone numbers. Use the student's SchoolOS ID if needed." Every message is passed through `redact()` (Aadhaar and phone masking) before storage. Operators flag tickets that still contain personal data (`personal_data_flagged`); flagged messages are redacted by an operator edit that is audited.
- **Statuses:** `open` → `in_progress` → `waiting_on_school` ↔ `in_progress` → `resolved` → `closed` (auto-close 7 days after `resolved` without reply).
- **Auto-close (FR-PLT-144):** the daily job `support.auto_close` (02:40 IST, shared deployment only) closes a ticket that has been `resolved` for 7 days (`auto_close_days_after_resolved`, `billing.yaml`) when neither the school nor an operator wrote on it in those days; internal notes do not count. The school's reply to a resolved ticket reopens it (`in_progress`) and the 7 days start again when it is next resolved. A closed ticket stays closed (`409 ticket_closed`): the school opens a new one. Each is audited `support.ticket_updated` (actor system, `reason: auto_close`).
- **Answers reach the school (FR-WALK-006):** every five minutes the school side (`app/notifications/support_sync.py`, beat `notifications.support_reply_sweep`, shared deployment only) reads the newest operator answer per ticket of the last four days and puts a notice in the bell of the person who opened the ticket and of the holders of `support.manage`, once per answer: ticket id and number only, never for an internal note. The control plane writes nothing into the school (ADR-0020).
- **P1 alert (FR-PLT-145):** opening a P1 ticket (by a school or an operator), and raising an open one to P1, writes the log line `platform.support.p1_ticket` (ticket and school ids and `outcome`: `opened` or `raised`; never the subject, the message or a name). Like the incident clocks, a CloudWatch metric filter turns it into the alarm `<prefix>-support-p1-ticket` on the operators' alarm topic (§17). A dedicated host has no such alarms.
- **Support targets** (**calendar hours** from opening, nights, Sundays and holidays included; `support.sla_hours` in `apps/api/app/platform/billing.yaml`; lead decision D107, PO to confirm: the document follows the code; the owner may choose school hours instead). They are set when the ticket is opened. Raising the priority recalculates them from the time of the change, never later than they were (the first response's target stays once the school was answered); lowering it does not move them (FR-PLT-148, lead decision D108, PO to confirm):

| Priority | Example | First response | Resolution target |
|---|---|---|---|
| P1 | School cannot sign in; suspected data exposure | 1 hour | 8 hours |
| P2 | Import or export blocked before a deadline | 4 hours | 48 hours |
| P3 | Something is wrong but there is a workaround | 24 hours | 120 hours (5 days) |
| P4 | Question or suggestion | 48 hours | 720 hours (30 days; best effort) |

- **Retention:** tickets and messages are deleted **1 year after closing** (`purge_after`) by the daily purge job; the audit log keeps only IDs and status changes.
- Data needed to diagnose a problem inside a school's records is never pasted into a ticket; it is reached only through break-glass (07 §6.4).

## 16. Audit events

Written with `audit.service.record_platform(...)` in `platform.audit_events`, in the same transaction as the change. Actions marked (+ T) are **also** copied into the school's own chain (`actor_type = 'platform'`; shared tier, and on a dedicated host by its own provisioning command) through a transactional outbox ([ADR-0020](adr/ADR-0020-control-plane-boundaries-and-guaranteed-audit-copies.md)):

1. `platform.tenant_audit.enqueue(...)` writes a row to `platform.tenant_audit_outbox` **in the same platform transaction** as the change and its platform event (all commit or none do). The summary is validated like any audit summary (IDs, codes, counts only) before anything is written.
2. `platform.deliver_tenant_audit` (Celery, queue `maintenance`, every minute, both modes; also tried right after the action commits) locks each school's oldest undelivered row (`FOR UPDATE SKIP LOCKED`), writes `audit.record()` in that school's `tenant_session` and marks the row delivered. Per school the order is the queue order; schools do not wait for each other.
3. Exactly once: the row ID is stored in the school event's summary as `platform_event_id`. A retry after a crash between the school commit and marking the row delivered finds that event and does not write it again (advisory lock + lookup in the school's session).

`platform.tenant_audit_outbox`: `id` (the platform event ID), `seq` (identity), `tenant_id`, `action`, `resource_type`, `resource_id`, `summary` jsonb, `actor_id`, `request_id`, `created_at`, `delivered_at`, `attempts`, `last_error` (code). `sos_platform` may `SELECT`, `INSERT`, update only `delivered_at`, `attempts`, `last_error`, and `DELETE` delivered rows only (`0074_tenant_audit_retention`: trigger `tenant_audit_outbox_delivered_only` refuses, SQLSTATE 55000, any delete that touches a row with `delivered_at IS NULL`, so even an unfiltered `DELETE` fails as a whole; the platform schema has no RLS, so a trigger is the guard, as for `plans_freeze`/`invoices_freeze`); nobody else has access. Lead decision D68 (`0079_audit_outbox_set_once`): `BEFORE UPDATE` trigger `tenant_audit_outbox_set_once`, for every role, sets `delivered_at` once (from NULL to a time not after `clock_timestamp()` + 5 s and not before `created_at`; never changed or cleared) and keeps the copy's other columns unchanged (only `attempts` and `last_error` move); refusals raise SQLSTATE 55000 without values. The deliverer stamps `delivered_at = clock_timestamp()`. Thresholds (`stuck_after_attempts`, `backlog_alert_minutes`, `delivered_retention_days`) are in `apps/api/app/platform/billing.yaml` → `tenant_audit`.

4. Retention (lead decision D51 for the control plane): `platform.purge_tenant_audit` (Celery, queue `maintenance`, nightly 02:50 IST, both modes, `platform_session()`) deletes copies delivered more than `tenant_audit.delivered_retention_days` (30) ago, using the partial index `tenant_audit_outbox_delivered`. Undelivered copies are always kept. D68: a delivered copy is deleted only after its `platform_event_id` is found in that school's audit chain (per school, in batches of 500 by `seq`, read-only in the school's `tenant_session`); a copy that cannot be confirmed (marked delivered but missing, or the school could not be read) is kept and counted, with the log line `platform.tenant_audit.kept_unconfirmed` (school id and count only; `platform.tenant_audit.confirm_failed` adds the error type). The confirmed copies are deleted in one platform transaction with the audit event. A purge can never cause a redelivery: the deliverer claims only undelivered rows, and the school side dedupes on `platform_event_id`. Audited as `tenant_audit.copies_purged` (system; `count`, `kept_unconfirmed`, `retention_days`), like `support.tickets_purged`; the task returns `purged` and `kept_unconfirmed`; the log line `platform.tenant_audit.purged` carries the count only.

| Area | Actions |
|---|---|
| Operators | `operator.invited`, `operator.activated` (first sign-in with two steps), `operator.bootstrapped` and `operator.link_made` (system, admin shell), `operator.link_sent`, `operator.roles_changed`, `operator.deactivated`, `operator.two_step_reset_requested` / `_withdrawn` and `operator.two_step_reset`; their accounts' own events (`auth.signed_in`, `auth.password.*`, `auth.two_step.*`) come from `auth.events`. Owners who are locked out: `owner_recovery.requested`, `.done`, `.withdrawn` (copied to the school's chain) |
| Schools | `tenant.provisioned` (+ T), `tenant.provisioning_failed` (step, error code, attempt), `tenant.provisioning_resumed` (from state, attempt), `tenant.owner_invite_created` (+ T as `tenant.owner_invited`, D62), `tenant.owner_invite_sent` (+ T as `tenant.owner_invite_resent`, D62), `tenant.activated` (+ T), `tenant.suspended` (+ T), `tenant.reactivated` (+ T), `tenant.security_hold_placed` (+ T), `tenant.security_hold_lifted` (+ T), `tenant.offboard_requested`, `tenant.offboard_withdrawn`, `tenant.offboard_approved` (+ T), `tenant.export_confirmed` (+ T), `tenant.deletion_started` (system), `tenant.data_deleted` (system), `tenant.keys_destroyed` (system), `tenant.teardown_confirmed`, `tenant.deletion_failed` (system; step, error code, attempt), `tenant.deletion_certified` (system), `tenant.deleted` (+ T, system), `tenant.deletion_overdue` (system), `tenant.deletion_certificate_downloaded`, `tenant.audit_chain_deleted` (system). The school chain also gets `tenant.data_purged` and `tenant.keys_destroyed` from the purge itself |
| Plans | `plan.created`, `plan.updated`, `plan.published`, `plan.retired` |
| Subscriptions | `subscription.started`, `subscription.activated`, `subscription.trial_extended`, `subscription.plan_changed`, `subscription.price_override_set`, `subscription.ai_bundle_set` (bundle code and version), `subscription.ai_bundle_removed`, `subscription.past_due` (system), `subscription.suspended` (summary records `exam_window_override`), `subscription.reactivated`, `subscription.cancelled` |
| Billing | `billing_account.updated`, `invoice.created` (manual draft), `invoice.generated` (system), `invoice.updated`, `invoice.draft_discarded`, `invoice.issued`, `invoice.voided`, `payment.recorded`, `payment.reversed`, `invoice.paid` (system), `invoice.pdf_rendered` (system; number, template version, size), `invoice.pdf_downloaded`, `invoice.reminder_emailed` (system; number, step, template, outcome, `with_payment_link`; §5.8b), `invoice.reminders_paused`, `invoice.reminders_resumed` (number only) |
| Usage | `usage.limit_threshold_crossed` (system), `usage.ai_quota_threshold_crossed` (system; `metric: ai_answers`, `threshold`, `month`; §5.10), `subscription.trial_reminder_emailed` (system; step, end date, template, outcome), `usage.threshold_emailed` (system; metric, threshold, period, template, outcome; §5.8b) |
| Flags | `flag.updated`, `flag.override_set`, `flag.override_removed` (from the public override functions: actor `system`, with `source`; §5.11) |
| Fleet | `deployment.created`, `deployment.updated`, `deployment.boards_synced` (system; `boards`, `previous`, codes only; ADR-0057), `deployment.first_heartbeat`, `deployment.status_changed` (system), `deployment.heartbeat_key_rotated`, `deployment.heartbeat_key_promoted` (system; the first heartbeat signed with the next key, CP-02), `deployment.decommissioned`, `deployment.whatsapp_relay_activated` / `deployment.whatsapp_relay_deactivated` (operator; WABA last four digits, purged count) and `deployment.whatsapp_relay_key_registered` (system; key fingerprint; ADR-0070) (rejected heartbeats and relay pulls are logged, not audited) |
| Announcements | `announcement.created`, `announcement.updated`, `announcement.approved` (critical, second operator), `announcement.cancelled` |
| Support | `support.ticket_opened`, `support.ticket_updated`, `support.personal_data_flagged`, `support.tickets_purged` (system) |
| School-chain copies | `tenant_audit.copies_purged` (system; `count`, `kept_unconfirmed`, `retention_days`; nightly retention, D51, D68) |
| Break-glass | `breakglass.requested`, `breakglass.emergency_confirmed` (M1), `breakglass.withdrawn`; `breakglass.handover_issued` (its id); outcomes reported by the school (`breakglass.active`, `.denied`, `.expired`, `.revoked`) and `breakglass.session_started` (ADR-0023; grant ID and a session reference only) |
| Incidents | `incident.opened`, `incident.school_added`, `incident.confirmed` (first and second operator; `replaced_expired` when it takes the place of an expired first one), `incident.confirmation_withdrawn`, `incident.updated` (fields, status, severity, schools told by hand), `incident.school_notified` (`source: school_pull`), `incident.reopen_requested`, `incident.reopened` (with the `reopen` count), `incident.reopen_withdrawn`, `incident.school_reopen_pulled` (system; `source: school_pull`, `reopen`; D49), `incident.school_reopen_told` (`source: operator`, `reopen`, `channel`: phone, email or in_person; never free text; a dedicated school told by hand; D49, D56), `incident.clock_alert` (system; `clock`, `stage`, `minutes_left`; D49). Never the summary or reason text |
| Audit | `audit.verify_run` |

Summaries hold IDs, field names and before/after values of non-personal fields (e.g., plan code, status, amounts). Never ticket text, emails or phone numbers.

## 17. SLOs and alerts

| SLO | Target | Measurement |
|---|---|---|
| Control-plane API availability | 99.5% monthly | ALB + OTel for `/api/v1/platform/*` |
| Heartbeat ingest availability | 99.9% monthly | Accepted / valid heartbeats received |
| Heartbeat processing latency | p95 < 500 ms | OTel |
| Invoice run | 100% of due drafts generated by the 2nd of the month | `platform.job_runs` |
| Usage collection freshness | Previous day's usage present for 100% of schools by 06:00 IST | `usage_daily` |
| Platform audit integrity | 100% daily verification success | beat job |

Alerts specific to the control plane (full table in 11 §11–12):

| Alert | Condition | Severity |
|---|---|---|
| Heartbeat missed | Deployment `unreachable` (no valid heartbeat 20 min) | P2 in school hours, P3 otherwise |
| Dedicated backup stale | Base backup older than 26 h or WAL lag > 15 min | P2 |
| Dedicated host degraded | Disk > 85%, certificate < 14 days, health not `ok` | P3 |
| Version skew | Host more than one release behind 14 days after release | P3 |
| Heartbeat signature failures | > 5 rejected per deployment per hour | P2 security |
| Platform audit chain broken | Verification failure | **P1 security** |
| School-chain audit copies stuck | `platform.tenant_audit.backlog` (oldest undelivered copy older than 15 min) or `platform.tenant_audit.stuck` | P2 |
| School-chain copy purge failed | `platform.purge_tenant_audit` task failure (delivered copies older than 30 days not deleted; retried next night, nothing is lost) | P3 |
| `sos_platform` permission denied | Any `permission denied` on `core`/`sis`/`kb`/`audit`/`ops` from the platform path | **P1 security** |
| Invoice run failed | Job `failed` or `dead` | P2 |
| Invoices overdue | School past grace | Info (daily digest) |
| Operator role change or new owner | Any | Info (notify all owners) |
| Offboarding approved / emergency break-glass | Any | Info (notify all owners) |
| Offboarding due soon | `platform.offboarding.due_soon` (7 days before the 30-day deadline, run not completed) | P3 |
| Offboarding overdue | `platform.offboarding.overdue` (deadline passed; also audited `tenant.deletion_overdue`) | P2 |
| Offboarding step failed | `platform.offboarding.step_failed` (retried every 10 minutes; `data_remaining` means verification found rows or files) | P2 |
| P1 support ticket | `platform.support.p1_ticket` (a ticket was opened as P1 or raised to it; alarm `<prefix>-support-p1-ticket`, metric `SupportP1Tickets`; FR-PLT-145) | **P1** |
| Incident clock due soon | `platform.incident.clock_due_soon` (a CERT-In or school-notice clock has ≤ 120 min left; alarm `<prefix>-incident-clock-due-soon`, metric `IncidentClockDueSoon`; D49) | P2 security |
| Incident clock overdue | `platform.incident.clock_overdue` (the deadline passed; alarm `<prefix>-incident-clock-overdue`, metric `IncidentClockOverdue`; D49) | **P1 security** |

## 18. Testing requirements

In addition to the general suites (12 §4):

| Test | What it proves | Ref |
|---|---|---|
| Privilege separation catalog | `sos_platform` has no privileges on any table in `core`/`sis`/`kb`/`audit`/`ops`; `sos_app`/`sos_readonly` have none on `platform` except `SELECT platform.feature_flags`; live query as `sos_platform` against `sis.students` fails with `permission denied` | 12 §4.8 |
| Definer allowlist | Exactly the functions in 05 §3.4 are `SECURITY DEFINER`, owned by `sos_definer`, with `search_path` set; `definer_access` policies exist only on the allowlisted tables | 12 §4.9 |
| Platform authz matrix | For every `/api/v1/platform/*` route and every platform role: allowed → 2xx, not allowed → 403, missing step-up → 428; tenant users' tokens → 401 | 12 §4.12 |
| Two-person rules | Same operator cannot request and approve offboarding (API 409 and DB CHECK); requests expire, can be withdrawn, re-check the first operator, and the second operator's role must be 7 days old and not granted by the first; critical announcements are two-person (`test_two_person_requests.py`) | SEC-029, audit 2026-10-05 A-13, A-14 |
| Offboarding deletion | Every tenant table populated for a school (`tests/tenancy/purge_support.py`); after the purge zero rows in every catalog table with `tenant_id` except the retained audit chain; other school untouched; files deleted; idempotent; a failing module rolls back everything and the run resumes; refused unless `offboarding` (also by the database for `sos_purger`); keys destroyed and decryption fails; audit chain deleted only when `deleted` and older than a year; `sos_purger` narrow (`tests/tenancy/test_offboarding_purge.py`). Control plane: export gate, lease and resume, failure codes, deadline alerts once, dedicated teardown, certificate content without personal data, hash, download audited (`tests/platform/test_offboarding.py`, `test_deletion_certificate.py`) | FR-PLT-005 |
| Dedicated mode | With `SOS_DEPLOYMENT_MODE=dedicated`, every platform route returns 404 and platform beat tasks are absent | ADR-0017 |
| Heartbeat | Valid signature accepted; wrong key, altered body, stale or future timestamp (> 300 s), replayed nonce, unknown field, oversized body, mismatched tenant all rejected | 12 §4.13 |
| Heartbeat privacy | Schema has no free-text fields; fuzzed payloads with personal-looking values in unknown fields are rejected | 12 §4.13 |
| Invoice numbering | Concurrent issues in one financial year produce consecutive, unique numbers with no gaps; FY boundary on 1 April IST | FR-PLT-016 |
| GST | Intra-state → CGST = SGST; inter-state → IGST; totals equal sum; rounding half-up to paise (table-driven) | FR-PLT-017 |
| Immutability | Issued invoice fields other than status/payments/void cannot change; published plan prices cannot change | FR-PLT-010, FR-PLT-016 |
| Invoice PDFs | Template content (Rule 46 fields, CGST/SGST vs IGST, escaping, no URL but the bundled font, no student fields) always runs; the real Chromium render is checked by text extraction (number, totals, GSTINs) and skipped only without Chromium; render once per invoice (concurrent render keeps one document), drafts never, append-only table, placeholder supplier refused in prod; download route: roles with `platform.invoices.read` only, 404/409 cases, audit (`tests/platform/test_invoice_pdf_template.py`, `test_invoice_pdf.py`) | FR-PLT-016, FR-PLT-017, FR-PLT-028 |
| Lifecycle | Past-due after due date; never auto-suspended; suspension before grace end → 409; inside exam window without owner approval → 409 | FR-PLT-014 |
| Provisioning | The first provisioning transaction is atomic (failure leaves no tenant, subscription or deployment); a failure or crash at each later step is recorded (or leaves a lease that expires), and a retry or resume converges on exactly one tenant, key, owner membership and school-chain `tenant.provisioned`; concurrent double submission yields one school; a runner that lost its lease cannot change the run; go-live is refused until provisioning completed (`tests/platform/test_provisioning_resume.py`, `test_provisioning_migration.py`) | FR-PLT-002 |
| Platform audit chain | Every mutating platform route writes exactly one event in the same transaction; tamper and gap detection | FR-PLT-029 |
| Support redaction | Aadhaar-like and phone numbers in ticket messages are masked before storage | FR-PLT-027 |
| School billing page | `core.current_subscription()` returns only the caller's tenant; other roles get 403 | FR-PLT-030 |
| Commercial catalogue | Seeded plans and bundles match the owner's prices, Dedicated wording never says "server", bundles frozen; one-time fee on the first invoice only (a rerun or a later draft never repeats it; a voided first invoice moves it to the next new one); bundle line and overage maths (1,250 answers on Standard = 250 × ₹1.50 = ₹375.00), a month billed once, months before `ai_bundle_from` free; CGST + SGST and IGST totals; bundle routes 403 for other roles and 428 without step-up, 404 unknown subscription, 422 unknown bundle, 409 annual plan; AI answers counted per school and IST day in the school's own session, other statuses and schools excluded; heartbeat `ai_answers` optional (`tests/platform/test_catalogue.py`); boundary pin (`test_boundaries.py`) | ADR-0038, FR-PLT-010, FR-PLT-015..017, FR-PLT-020 |

## 19. Open questions

| # | Question | Proposed default | Owner |
|---|---|---|---|
| Q1 | Two-person permissions are held only by `platform_owner`; with one founder, offboarding and emergency break-glass cannot happen. Who is the second owner? | Appoint a trusted second `platform_owner` (co-founder or advisor) before the first paid school; alternatively accept the school owner's written confirmation as the second person for offboarding only (needs an ADR) | Founder |
| Q2 | Invoice number format: CGST Rule 46 allows 16 characters. | **Implemented** as `SOS/26-27/000123` (16 characters, config `invoice_number_format`); still confirm with a CA before the first issued invoice | Founder + CA |
| Q3 | GST registration and SAC code. Below the registration threshold SchoolOS may not charge GST; the correct SAC for SaaS needs confirming; services to schools are generally taxable at 18% but check exemptions. TDS deducted by schools also needs handling. | Confirm with a CA; until registered, issue invoices with GST rate 0 and a note; keep `tds_inr` in payments | Founder + CA |
| Q4 | Identity for dedicated hosts | Answered (ADR-0080): each host has its own accounts in its own database; operators reach it only with a break-glass hand-over | Engineering |
| Q5 | Feature flags on dedicated hosts: the host's local `platform.feature_flags` cannot be written by the control plane. | **Closed 2026-11-08 (D79, ADR-0058):** the signed heartbeat answer carries the school's effective flags; the host writes them as its per-school overrides as `sos_platform`, audited with `source: heartbeat` (§12.4) | Engineering |
| Q6 | Opening tickets from the school app needs a tenant permission. | **Settled:** `support.ticket.create` is in the catalog and granted to every staff role (07 §6.2); school routes in §8.3. A member reads only the tickets they opened; `support.manage` (owner, principal, office admin) reads every ticket of the school (audit 2026-10-06 R-17, migration 0047; existing schools get the grant from `python -m app.identity.sync_system_roles --apply`) | Product owner |
| Q7 | Dedicated schools' Plan & billing page and in-app tickets need data from the control plane. | **Billing closed 2026-11-08 (D79, ADR-0058):** the signed heartbeat answer carries a billing summary shown on Plan and billing (§5.18, §12.4). Tickets: still email/phone until an authenticated outbound ticket call is designed | Product owner |
| Q8 | Default trial length and pilot terms. | **Implemented** per plan: `platform.plans.trial_days` (default 30), extendable by billing admin; design partner per signed pilot terms | Founder |
| Q9 | Should `admin.<domain>` be restricted by IP allowlist in addition to MFA? | Not at Stage 0 (operators travel); WAF rate rules and geo-restriction to India; revisit at Stage 1 | Engineering |
| Q10 | E-invoicing (IRN) applies above a turnover threshold. | Not needed at Stage 0; add to the compliance calendar | Founder + CA |
| Q11 | Invoice PDF template v0 (§5.8.1): layout and wording, "Tax Invoice" vs "Bill of Supply" while unregistered (Q3), the zero-rate note, a digital signature or "authorised signatory" block (Rule 46(q)), whether bank/UPI payment details, supplier PAN, contact or CIN should be printed, rounding line. | **Implemented as v0, pending CA review**; a CA-approved layout becomes `v1` (`billing.yaml`) and applies to invoices rendered after the change (stored PDFs never change) | Founder + CA |
| Q12 | Language of invoice PDFs. | English only in v0; add Telugu labels only if schools ask (needs reviewed tax terms) | Product owner |
| Q13 | Sending invoice PDFs to schools (email at issue, FR-PLT-019) and a download on the school-side billing page (§5.18). | Not built; operators download and send manually. Reminder e-mails exist since wave F11 (§5.8b), without the PDF | Product owner |
| Q14 | Telugu wording of the certificate of deletion (§5.5.1) | **Implemented** with English and Telugu labels; Telugu marked for review (`billing.yaml` → `offboarding.certificate.telugu_review: pending`) | Product owner + reviewer |
| Q15 | Which answers count against an AI bundle? A reused cached answer costs no model call; "not found in school records" does call the model. | **Implemented:** `answered` only, cached reuses included (the school got an answer); `not_found`, `refused`, `search_only`, `error` free. Change `ai_answers.billable_statuses` if the owner decides otherwise | Product owner |
| Q16 | AI bundles on annual plans, and alerts before a school runs past its quota. | Refused on annual plans (`409 ai_bundle_needs_monthly_plan`) until a rule is set (12 × the monthly price in advance, overage monthly or yearly?); **80 %/100 % quota alerts built (F2, alert only; §5.10, §5.18):** recorded once per school, month and threshold, shown to operators and on the school billing card, owner and principal told in the app; nothing is switched off. **Month edge fixed (D57):** the school pulls read the previous and the current month (AI answers) or billing period (plan limits), so a crossing recorded on the 1st under the previous month still reaches the school, once. Plan-limit crossings now reach operators (tile and list) and the owner and principal (in-app, `billing.plan_limit`). **E-mail at 100 % built (D70):** the owner and principal are also e-mailed once per kind, period and recipient when the AI answer bundle is used up or a plan limit is reached (80 % stays in-app; nothing is switched off; no e-mail from the control plane; nothing to parents). Still open: what should happen at 100 % beyond the alert (today Ask keeps answering and extra answers are billed in arrears); whether to e-mail a separate billing contact; alerts come at most a day late (daily collector), not near real time | Product owner |
| Q17 | `usd_inr_rate` was 84.00 (September 2026) and stale; it only converts AI cost estimates. | **Closed 2026-10-03:** set to 95.97 in `billing.yaml` and `knowledge/config/models.yaml` from the FBIL USD/INR reference rate of 28 Sep 2026 (95.968; `usd_inr_rate_reviewed_on` 2026-10-03); the billing admin reviews it monthly (§11) | Founder |
| Q18 | ADR-0020 amendment B2: may the usage collector count answered `kb.queries` rows inside the school's `tenant_session` (counts only)? | **Closed: approved by the product owner 2026-10-03** (recorded in ADR-0020); no code change | Product owner |
| Q19 | Dedicated hosts: the school's AI answer allowance (the budget follows the bundle, §5.7) cannot be written from the shared control plane. | **Closed 2026-11-08 (D79, ADR-0058):** the signed heartbeat answer carries `ai_allowance`; the host applies it through `tenancy.set_ai_answer_allowance` (§12.4). Without a bundle the school's own `ai_monthly_budget_inr` applies | Engineering |
| Q20 | Cost per AI answer: the budget estimate is $0.06 (≈ ₹5.76) per answered question, above the ₹1.50 overage price and the bundles' price per included answer (₹2.33 / ₹1.50 / ₹1.17). | Measure the real cost per answered question from `kb.llm_calls` after the live evaluation; then re-check `budget.bundle.cost_per_answer_usd` and the bundle and overage prices | Product owner |
| Q21 | School-side AI answers card (§5.18): should a school see an estimate of this month's overage charge (extra answers × rate), and an alert near the quota? | Not shown: the card shows only the bundle, included answers, this month's answers, the price and the price per extra answer. The month's count is incomplete until the 1st of the next month, and overage is billed in arrears (ADR-0038 §3); decide with Q16's quota alerts | **Decided 2026-10-04 (product owner):** no overage estimate for now; the card shows only the facts. The school usage card no longer lists AI tokens (`ai_tokens_month`); operators still see tokens | Product owner |

## 20. Requirement map

| Requirement | Sections |
|---|---|
| FR-PLT-001..005 | §5.2–5.5, §13 |
| FR-PLT-010..014 | §5.6, §5.7, §9 |
| FR-PLT-015..019 | §5.8, §5.9, §10 |
| FR-PLT-020..021 | §5.10, §11 |
| FR-PLT-022 | §5.11 |
| FR-PLT-023..025 | §5.12, §12 |
| FR-PLT-026 | §5.13, §14 |
| FR-PLT-027 | §5.14, §15 |
| FR-PLT-028 | §2, §5.16, §6 |
| FR-PLT-029 | §5.17, §16 |
| FR-PLT-030 | §5.18 |
| FR-PLT-035..051 | §5.9a, §6, §7, §8.1 |
