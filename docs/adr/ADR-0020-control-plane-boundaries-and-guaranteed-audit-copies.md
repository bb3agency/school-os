# ADR-0020: Control-plane boundaries and guaranteed audit copies

| Field | Value |
|---|---|
| Status | Accepted · implementation amendments 2026-09-29 (ADR-0029), 2026-10-01 (ADR-0038; B2 approved by the product owner 2026-10-03), 2026-10-03 (B3, AI budget from the bundle) · amended 2026-11-08 by ADR-0057 (board codes) · amended 2026-11-16 by ADR-0076 (usage meters, B9) |
| Date | 2026-09-27 |
| Deciders | Founder (product owner decisions of 2026-09-27 on the M0 "decisions needed" list, [14 · M0 status](../14-roadmap.md#m0-status-2026-09-26)) |
| Amends / supersedes | Amends [ADR-0013](ADR-0013-cross-tenant-access-and-platform-privilege-separation.md) (settles Amendments A6 and A10) and [ADR-0017](ADR-0017-platform-admin-panel-architecture.md) (what `platform` may call on the tenant side) |

## Context

The M0 build left two deviations open (ADR-0013 Amendments A6 and A10, recorded in 14 · M0 status):

1. **School-chain copies of platform actions were best effort.** Lifecycle actions (`tenant.provisioned`, `tenant.activated`, `tenant.suspended`, `tenant.reactivated`, `tenant.offboard_approved`) must appear in the school's own audit chain (FR-AUD-001, CLAUDE.md invariant 7) as well as in `platform.audit_events`. The code wrote the school event in a `sos_app` transaction that committed right **after** the platform transaction. A failure between the two commits left the platform change without its school-chain event. One database transaction cannot span the `sos_platform` and `sos_app` connections, and a `SECURITY DEFINER` function that writes tenant audit events would widen the pinned allowlist (ADR-0013 §2).
2. **Code boundaries.** CLAUDE.md §4 and ADR-0017 said `platform` uses only `platform_session()` and never imports tenant modules. In fact `platform` calls `app.tenancy.service` (definer-function wrappers, key initialisation, usage counts) and opens `tenant_session()` for a few narrow purposes. The rule needed to say what is allowed, and a test needed to hold it.

## Decision

### 1. Transactional outbox for school-chain copies

- Table **`platform.tenant_audit_outbox`** (migration `0015_platform_decisions`), owned by `sos_owner`, schema `platform` (no RLS, no student data): `id` (UUIDv7, the **platform event ID**), `seq` (identity, delivery order), `tenant_id`, `action`, `resource_type`, `resource_id`, `summary` (jsonb object), `actor_id` (operator, or null for the system), `request_id`, `created_at`, `delivered_at`, `attempts`, `last_error` (a code).
- Grants: `sos_platform` has `SELECT, INSERT` and `UPDATE (delivered_at, attempts, last_error)` only. No `DELETE` or `TRUNCATE`, so queued copies cannot be dropped by the app. `sos_app`, `sos_readonly` and `sos_definer` get nothing.
- A control-plane action that needs a school-chain copy MUST call `app.platform.tenant_audit.enqueue(platform_session, tenant_id, actor, action, summary)` **inside the same platform transaction** as the change and its `record_platform()` event. The change, the platform event and the queued copy commit together or not at all. `enqueue` validates the summary exactly as `audit.record` does (IDs, codes and counts only; personal keys, emails, phone-like digit runs are rejected), so a bad summary fails the platform action rather than a later delivery.
- Dedicated-tier schools get no copy from the shared control plane (their rows live on their host). On the host itself, `provision_dedicated` queues copies in the host's own `platform` schema.
- **Delivery:** the Celery task `platform.deliver_tenant_audit` (queue `maintenance`, every minute, **both** deployment modes) calls `deliver_pending()`. Per row, in one `platform_session` transaction:
  1. Lock the oldest undelivered row whose school has no older undelivered row (`FOR UPDATE SKIP LOCKED`). A school's rows are therefore delivered strictly in `seq` order, while different schools proceed in parallel and concurrent workers never take the same row.
  2. Open that school's `tenant_session` (role `sos_app`, RLS applies). Take a transaction-level advisory lock on the event ID. Look for an `audit.events` row of that school whose summary carries `platform_event_id = <id>`. If none exists, write it with `audit.record(..., actor_type="platform")` (the summary includes `platform_event_id`). Commit.
  3. Mark the outbox row delivered and commit.
- **Exactly once:** a crash after step 2 and before step 3 leaves the row undelivered. The retry finds the event by its `platform_event_id` and only marks the row delivered. The advisory lock covers the case where two deliverers reach the same row (for example, a platform connection dropped while a tenant write was in flight).
- **Failures:** a failing row keeps `attempts` and a `last_error` code (`db_error`, `summary_rejected`, `no_tenant_context`, `delivery_failed`). It blocks only its own school's later rows. The worker logs `platform.tenant_audit.failed` (and `platform.tenant_audit.stuck` from the configured attempt count). It logs `platform.tenant_audit.backlog` when the oldest undelivered row is older than the configured minutes (`apps/api/app/platform/billing.yaml` → `tenant_audit`).
- **Latency:** after its platform transaction commits, the action calls `deliver_now(tenant_id)` as a best-effort delivery for that school. In the common case the school sees the event immediately. The scheduled task guarantees delivery.

### 2. What the control plane may call on the tenant side

`platform` uses `core.db.platform_session()` for its own data. It MAY call `app.tenancy.service` **only for tenant lifecycle**:
- register (`register_tenant`);
- initialise keys (`initialise_tenant`);
- activate, suspend, reactivate, offboard (`activate_tenant`, `suspend_tenant`, `reactivate_tenant`, `begin_offboarding`, `set_tenant_status`);
- usage counts (`tenant_usage`, and `list_tenant_ids` for the daily fan-out);
- the AI answer allowance of the school's subscription (`set_ai_answer_allowance`, amendment B3);
- the school's board codes (`tenant_board_codes`, called only by `platform/usage.py`; [ADR-0057](ADR-0057-board-sync-and-protected-windows.md)).

It MUST NOT read tenant data. Pinned tenant-side imports, with the names they may bring in:
- `app.tenancy.schemas.TenantProvisionIn`;
- `app.identity.service` (a side-effect import that registers the role-cloning hook, used by `provision_dedicated` only);
- `app.identity.principal` (`Principal`, `get_operator_principal`, `require_recent_auth`);
- `app.identity.service_token` (replay stores);
- `app.ops.idempotency` (KV-backed `Idempotency-Key` helpers; `ops.idempotency_keys` is never touched).

`core`, `authz` and `audit` stay free for every module (CLAUDE.md §4). `platform` never imports any module's `repository` or `models`, nor `students`, `documents`, `dq`, `changes` or `imports`.

`tenant_session()` MAY be opened only in:
- `platform/tenant_audit.py`: delivery and its dedupe lookup of one event ID;
- `platform/usage.py`: aggregate counts per school per day (active users; questions and billable AI answers, amendment B2; active students, active documents and stored bytes, amendment B9 and ADR-0076).

The school-side routes in `platform/tenant_api.py` use the request's `TenantDB` like every tenant route. Raw SQL in `platform` may name only these tenant-side relations:
- `audit.events`, in those two files, and `kb.queries` (amendment B2), `sis.students`, `kb.documents` and `kb.document_versions` (amendment B9, ADR-0076), `ops.export_files`, `ops.exports` and `ops.tenant_exports` (amendment B9a) in `usage.py` (counts only);
- the definer functions `core.current_subscription()` and `core.create_owner_invite()`.

`apps/api/tests/platform/test_boundaries.py` enforces all of this with an AST scan of `app/platform/**/*.py`. Changing any of its lists is a boundary change: update this ADR in the same PR, or write a new ADR if the decision changes.

## Consequences

- Good: FR-AUD-001 / invariant 7 hold for platform actions: the platform change and the school's copy are committed atomically (as a queued copy) and delivered exactly once, in order per school. No new definer function or `definer_access` policy.
- Good: the control plane's reach into tenant code is explicit, small and tested; a new call fails CI until someone decides it is lifecycle.
- Bad / costs: the school's copy can lag the platform change by up to a minute when the inline delivery fails, and it sits in `platform` until then (IDs and codes only). One more table and beat task, in both modes. A permanently failing row blocks that school's later copies until fixed (by design; it alerts).
- Follow-up: add the backlog alert to 11 §11–12 dashboards; the `tenant.deleted` event (M1 deletion job) must use `enqueue` too.

## Alternatives considered

| Option | Why not chosen |
|---|---|
| Keep the post-commit best-effort write (ADR-0013 A6) | Loses the school-chain event if the second commit fails; violates invariant 7 |
| `SECURITY DEFINER` function that writes `audit.events` from the platform transaction | Widens the pinned definer allowlist to tenant audit writes; the hash chain would then be written by two code paths |
| Write the copy into `ops.outbox` | `sos_platform` has no privileges on tenant tables (invariant 1); granting them breaks privilege separation |
| Two-phase commit across the two connections | Operational complexity (prepared transactions) for a rare, low-volume event |
| Dedupe by a unique index on `audit.events` | Needs a schema change on the partitioned, append-only audit table; the summary key plus advisory lock is enough at this volume |

## Related requirements

FR-AUD-001, FR-PLT-002, FR-PLT-004, FR-PLT-005, SEC-007, SEC-026; CLAUDE.md §4 and invariant 7; docs/16 §5.4, §16, §17; 14 · M0 status.

## Amendments (2026-09-29)

Implementation facts only; the decision stands (policy in docs/adr/README.md).

**B1 · Offboarding lifecycle calls (ADR-0029, approved by the product owner 2026-09-29).** The
"offboard" lifecycle family now includes the deletion job's calls, which `platform` makes through
`app.tenancy.service`: `tenant_data_inventory`, `purge_tenant`, `verify_tenant_purged`,
`destroy_tenant_keys` and `purge_expired_audit_chain`. Each opens the school's own
`tenant_session` inside `tenancy` and returns counts and codes only; `platform` still opens no
`tenant_session`, imports no new tenant-side module and names no new tenant relation in SQL.
`TENANCY_ALLOWED` in `apps/api/tests/platform/test_boundaries.py` lists the five names. The
`tenant.deleted` school-chain copy goes through `tenant_audit.enqueue` in the certificate
transaction (the follow-up above).

## Amendments (2026-10-01)

**B2 · Billable AI answer count (ADR-0038).** `platform/usage.py` already opens the school's own
`tenant_session` for one aggregate count per school per day (distinct active users from
`audit.events`). In the same pattern it now also counts, per IST day, the school's `kb.queries`
rows and those with a billable status (`billing.yaml` → `ai_answers.billable_statuses`) and
stores only the two numbers (`platform.usage_daily.ai_queries`, `ai_answers`). RLS applies (the
query runs as `sos_app` with the school's tenant context); no column other than `status`,
`tenant_id` and `created_at` is read; no question, answer, person or ID leaves the session. No
definer function, `definer_access` policy or grant was added, and `platform` imports no new
tenant-side module. `SQL_ALLOWED` in `apps/api/tests/platform/test_boundaries.py` gains
(`usage.py`, `kb.queries`); `TENANT_SESSION_FILES` is unchanged. A dedicated host runs the same
function locally and sends the count in its heartbeat.

*Approved by the product owner on 2026-10-03* (counts only, in the school's own
`tenant_session`); docs/16 §19 Q18 is closed. No code change.

## Amendments (2026-10-03)

**B3 · AI answer allowance from the bundle (ADR-0038 amendment 2026-10-03; owner decision
2026-10-03).** A school's monthly AI budget is derived from its AI answer bundle. The bundle lives
in `platform.ai_bundles`; the tenant side may not read it. The control plane hands over **one
number**, the bundle's included answers a month, through a new lifecycle-style call
`app.tenancy.service.set_ai_answer_allowance(tenant_id, answers | None)`. Like the B1 calls it
opens the school's own `tenant_session` inside `tenancy` (sos_app, RLS `own_tenant`), stores
the number under its own key `ai_answers_per_month` in `core.tenants.settings` (not a school
setting: the settings form can neither show nor change it, and a settings edit keeps it), bumps
`version`, audits `tenant.ai_allowance_set` (`included_answers`, system actor) in the same
transaction and returns only whether it changed. It is idempotent.
`platform/billing.py` calls it after a bundle is chosen, changed or removed (after the platform
transaction commits; a failure is logged `platform.ai_allowance.sync_failed`, ids only, and the
operator's action stands), and `platform/usage.py` calls it for every live school in the daily
collector, which repairs a missed write. Only shared-tier schools are reached; a dedicated host's
school keeps its own budget setting until the heartbeat response can carry the allowance
(docs/16 §19 Q19). No migration, definer function, `definer_access` policy or grant was added;
`platform` imports no new tenant-side module, opens no new `tenant_session` and names no new
tenant relation in SQL. `TENANCY_ALLOWED` in `apps/api/tests/platform/test_boundaries.py` gains
`set_ai_answer_allowance`. Rejected alternatives: a value in `platform.feature_flags` (the table
has no value column, so it would need a migration, and dedicated hosts' flags are written by the
deploy pipeline, docs/16 §19 Q5); extending the definer `core.current_subscription()` to the
bundle (a wider definer read, ADR-0013).

## Amendments (2026-11-02)

Implementation facts only; the decision stands.

**B4 · AI answer quota alerts reach schools by a school-side pull (ADR-0038 amendment
2026-11-02).** `app.notifications.quota_sync` is a sanctioned pull bridge, like
`app.privacy.breach_sync` and `app.breakglass`: on the shared deployment only, the hourly beat
task `notifications.ai_quota_sweep` lists school IDs with `tenancy.list_tenant_ids`, calls
`app.platform.service.ai_quota_alert_for_school(tenant_id)` (a threshold and two counts, read as
`sos_platform` from `platform.usage_threshold_events`) and writes the in-app notification for the
school's owner and principal in the school's own `tenant_session`. The control plane never writes
school tables. It is the only `app.notifications` module that imports `app.platform`; the
import-linter contract `tenant-side-without-control-plane` lists every other one.

**B5 · Public per-school flag override.** `app/platform/flags.py` checks that a school exists
through `tenancy.list_tenant_ids` (a shared-tier school may have no `platform.deployments` row)
before `set_school_flag_override` / `clear_school_flag_override` write `platform.feature_flags`.
`list_tenant_ids` was already in `TENANCY_ALLOWED` (`apps/api/tests/platform/test_boundaries.py`);
no new tenant access, `tenant_session` or tenant relation in SQL.

## Amendments (2026-11-05)

Implementation facts only; the decision stands.

**B6 · Tenant-side reactions to school-chain copies (lead decision D62).** The owner's invitation
email at provisioning must be queued tenant-side, exactly once, without the control plane
reading the owner's address. `platform.tenant_audit` now runs the hooks registered for a copy's
action (`app.audit.service.on_platform_event`, a registry in the shared `audit` module because
tenant-side modules may not import `app.platform`) in the same `tenant_session` transaction that
writes the copy, so a reaction happens exactly when the copy is written, once. New school-chain
events `tenant.owner_invited` (shared and dedicated provisioning, in the invite's platform
transaction) and `tenant.owner_invite_resent` (`owner-invite:resend`) carry IDs only; their hooks
in `app.notifications.service` queue the ordinary invitation email. Both are fail-closed hooked
actions (`HOOKED_ACTIONS`): a process without the hook leaves them undelivered (`hook_missing`).
`app.platform.provision_dedicated` imports `app.notifications.service` for its side effect only
(hook registration, like its existing `app.identity.service` import); pinned in
`apps/api/tests/platform/test_boundaries.py` (`TENANT_SIDE_IMPORTS`). No new `tenant_session`
file, tenant relation in SQL or `tenancy` call.

## Amendments (2026-11-08)

**B7 · Board codes for protected exam windows ([ADR-0057](ADR-0057-board-sync-and-protected-windows.md),
lead decision D78).** What `platform` may read from a school now includes its board codes:
`tenancy.service.tenant_board_codes` (the school's own `tenant_session`, codes only) is added
to `TENANCY_ALLOWED`, called only by `platform/usage.py`, whose daily collector keeps
`platform.deployments.boards` current (audit `deployment.boards_synced`). No new `tenant_session`
file, tenant relation in SQL or tenant-side import; `platform` still never imports `app.dq` (the
protected windows are a tested copy of the portal calendar in `billing.yaml`).

## Amendments (2026-11-13, FA-13)

`platform/payment_webhook.py` imports the public surface's webhook guard and verifier registry
(`app.public.guards`: `WebhookCaller`, `forget_event`, `require_webhook_signature`;
`app.public.webhooks`: the verifier types and `register_webhook_verifier` / `webhook_verifier`;
`app.public.config`: `WebhookProvider`) for the Razorpay webhook of SchoolOS's own account
(provider `razorpay_schoolos`, ADR-0016 amendment 2026-11-13). Pinned in
`tests/platform/test_boundaries.py`. The verifier resolves no school handle and the route reads
and writes platform rows only; no new `tenant_session` file, tenant relation in SQL or
`tenancy.service` call. The school's billing page reads the links of its own invoices through
`platform.service.school_payment_urls` (platform rows of the caller's own tenant, like
`school_ai_bundle`).

## Amendments (2026-11-15, D88)

**B8 · Legal holds in force before deletion ([ADR-0059](ADR-0059-legal-holds.md) follow-up,
FR-PLT-031..034).** What `platform` may read from a school now includes the number of legal holds
in force: `tenancy.service.tenant_active_legal_holds` (the school's own `tenant_session`, a count
only, through `app.core.holds.active_count`, which `app.privacy.service` registers) is added to
`TENANCY_ALLOWED`, called by `platform/offboarding.py` (the warning, the deletion job's wait and
the two-person override) and `platform/tenants.py` (the count in the request and approval audit
summaries). No `SECURITY DEFINER` function or `definer_access` policy, no new `tenant_session`
file, tenant relation in SQL or tenant-side import. Pinned in `tests/platform/test_boundaries.py`.

## Amendments (2026-11-15, FP-12; ADR-0070)

The WhatsApp relay for dedicated schools (ADR-0070) is control-plane code that touches the
public surface only: `app.public.guards.require_meta_verify_token` joins the pinned names (Meta's
subscription challenge for the WABA callback override, next to the FA-13 webhook guard). The
relay resolves no school handle, opens no `tenant_session`, names no tenant relation and stores
Meta's deliveries only sealed to the dedicated host's public key (`platform.whatsapp_relay_*`,
migration `0127_whatsapp_relay`); the control plane holds no key to open them. The host side
(`app.messaging.relay_sync`) is a sanctioned bridge like `app.privacy.breach_sync`: it pulls
through `app.platform.service.pull_whatsapp_relay` and stores in the school's own inbox. Pinned
in `tests/platform/test_boundaries.py` and the import-linter contract
`tenant-side-without-control-plane`.

## Amendments (2026-11-16, ADR-0076)

**B9 · Usage meters: student, document and storage counts ([ADR-0076](ADR-0076-usage-meters-student-document-and-storage-counts.md),
lead decision D94).** `platform/usage.py` also counts, in the school's own `tenant_session`
(the B2 pattern; RLS applies, only numbers leave), its active students (`sis.students`, status
only), active documents (`kb.documents`, status only) and stored bytes (`kb.document_versions`,
`size_bytes` of versions not quarantined). This was built by the audit fix of 2026-10-17 (L-09)
and is recorded here. The tenant-side relations raw SQL in `platform` may name are therefore:
`audit.events` (in `tenant_audit.py` and `usage.py`); `kb.queries`, `sis.students`,
`kb.documents` and `kb.document_versions` (in `usage.py` only); and the definer functions
`core.current_subscription()` and `core.create_owner_invite()`. No `SECURITY DEFINER` function,
`definer_access` policy, grant, new `tenant_session` file, `tenancy` call or tenant-side import.
The signed heartbeat answer's billing summary carries the same counts against the plan's limits
for a dedicated school's own page (platform rows of that one school). Pinned in
`tests/platform/test_boundaries.py` and `tests/platform/test_usage_meters.py`.

**B9a · Generated files in stored bytes (2026-11-16, wave F12; ADR-0076 amendment, lead
decision D95, PO to confirm).** Stored bytes also count the files SchoolOS generated for the
school, from sizes recorded at write time (never S3): generated documents (split by
`kb.documents.purpose`), export, pre-check and print-job files (`ops.export_files`, while
`ops.exports.files_deleted_at` is null) and the full data export (`ops.tenant_exports`, while
not purged). `usage.py` may therefore also name `ops.export_files`, `ops.exports` and
`ops.tenant_exports`, still only inside the school's own `tenant_session`, sums only. No
definer function, policy, grant or new `tenant_session` file. Pinned in the same tests.

## Amendments (2026-11-16, D94; wave F11)

**B10 · Billing e-mails from the control plane (FR-PLT-019, FR-PLT-021; docs/16 §5.8b).** The control
plane e-mails the school's billing contact (the billing account's `billing_email`, a platform
row) about SchoolOS's own invoices and plan usage. `platform/billing_emails.py` may import the
invitation e-mail **transport** from `app.notifications.email` (`get_sender`, `EmailSender`,
`EmailMessage` and the `EmailError` family) and nothing else of `app.notifications`: no template
catalog, no outbox, no notice. Its templates are its own (`app/platform/email_templates.yaml`).
It opens no `tenant_session`, names no tenant relation in SQL and calls no `tenancy.service`
function; recipients and contents come from platform rows only (invoice snapshot, payment link,
`deployments.school_name`, the crossing's counts). Pinned in `tests/platform/test_boundaries.py`
(`TENANT_SIDE_IMPORTS` and `test_D94_billing_emails_use_only_the_email_transport`). The earlier
statement of D70 that "the control plane sends no e-mail" is superseded for the billing contact
only; owners and principals keep being told by the school-side pulls.

## Amendments (2026-12-03, ADR-0080; wave I1-5)

**B11 · Operators' accounts and a school owner who is locked out (FR-ACC-081..093).** `platform` may
import three modules of `app.identity`: `accounts` (an operator's own account in schema `auth`: make,
send a link, sign out, delete; role `sos_auth`, no tenant table), `support_access` (sign the
break-glass hand-over of ADR-0080 decision 11; no table of a school) and `owner_access`. The last one
is the only new look into a school: in the school's own `tenant_session` it reads the **names of its
active owners** (memberships and roles, RLS applies) and, from schema `auth`, whether each has a
password, an authenticator and a confirmed e-mail; it can give one of them a one-time password or
remove an authenticator. It returns no address and no sign-in name, except the sign-in name together
with the one-time password to the second operator. Used by `platform/recovery.py` only, always by two
different operators. Nothing is stored on the control plane but IDs (`platform.account_recoveries`),
and the school sees every step (its own chain, a notice to its owner and principal). No
`SECURITY DEFINER` function, `definer_access` policy, grant on a tenant table, new `tenant_session`
file or tenant relation in SQL inside `platform`. Pinned in `tests/platform/test_boundaries.py`.

**B12 · The first owner's sign-in (ADR-0080 decision 7; FR-ACC-072; 2026-12-03).** The operator's "new
school" makes the owner's account instead of taking an id somebody made elsewhere. `platform` may
import from `app.identity.people` exactly `check_new_name`, `existing_account`, `join_existing`,
`make_first_owner` and `renew_first_owner`, the `Actor` of `app.identity.accounts` and three schema
types. They write schema `auth` (accounts, no school data). `renew_first_owner` opens the school's own
`tenant_session` inside `identity`, like the lifecycle functions of `tenancy`, to check that the
school has one member, its owner, and that nobody of it has ever signed in; it returns the sign-in
name and the one-time password, and nothing else. Once somebody has signed in it refuses, so the
control plane cannot enter a school that is in use. No new SQL relation and no new file that opens a
`tenant_session`. Pinned in `tests/platform/test_boundaries.py` (`TENANT_SIDE_IMPORTS`).
