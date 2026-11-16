# ADR-0015: Deployment and commercial model: managed SaaS with shared and dedicated tiers

| Field | Value |
|---|---|
| Status | Accepted · Amended by ADR-0038 (commercial catalogue) |
| Date | 2026-09-26 |
| Deciders | Founder (product owner approval of build proposals B1–B25) |
| Amends / supersedes | Supersedes the "pool only, silo as escape hatch" part of [ADR-0003](ADR-0003-pool-tenancy-rls.md) and the "ECS-only hosting" part of [ADR-0009](ADR-0009-aws-india-hosting.md); the rest of both stays in force |

## Context

The v0.1 docs described a pooled multi-tenant SaaS and left the commercial model as hypotheses (01-BRD §11). Conversations with schools raised three recurring asks:

- Most schools want the lowest price and no IT work.
- Some larger or more cautious schools (or groups) ask for "our own server", their own web address, and a clear answer to "who else is on this machine?".
- Every school expects one supplier to run it, patch it, back it up and answer the phone.

Installing software on the school's own premises would make patching, backups, physical security and incident response impossible to guarantee, and SchoolOS would still be the Data Processor answerable for safeguards (08 §3). We need a model that is one codebase, one release process and one security baseline, with a premium option for isolation.

## Decision

### Commercial model

- SchoolOS is a **managed SaaS** run by us. Schools pay a **recurring subscription** in INR (monthly or annual; GST extra), billed by the platform admin panel (16 §9–10).
- **Shared tier** (default plan): the school is a tenant on the pooled platform.
- **Dedicated tier** (premium plan): the school gets its own isolated host, its own storage bucket and encryption key, and an **optional custom domain** (for example `office.<school>.edu.in`).
- Pilot schools may start with a trial; price and conversion trigger are still agreed before the pilot (01-BRD §11).

### Shared tier

Pooled platform in AWS ap-south-1: ECS Fargate (web, api, worker, beat), RDS PostgreSQL 16 + pgvector, ElastiCache for Valkey, S3, KMS, Cognito; backups copied to ap-south-2 (ADR-0009). Tenant isolation per ADR-0003 and ADR-0013.

### Dedicated tier

- **One isolated EC2 host per school** in ap-south-1, created by the Terraform module `dedicated_host`.
- The host runs the **same container images** through `deploy/dedicated/compose.yaml`: `caddy`, `web`, `api`, `worker`, `beat`, `postgres` (+ pgvector), `valkey`.
- A dedicated host is a **one-tenant install**: `tenant_id`, RLS, roles and every invariant stay on exactly as in the shared tier. No code path is "dedicated-only".
- `SOS_DEPLOYMENT_MODE=dedicated` **disables the control-plane routes** (`/api/v1/platform/*`) and the platform web route group on that host.
- Own S3 bucket and own KMS key per host; optional custom domain with TLS from Caddy (ACME).
- Backups: continuous WAL archiving and nightly base backups with WAL-G, plus a nightly `pg_dump`, encrypted, to S3 in **ap-south-2**.
- Hardening, patching and fleet upgrades follow 10 §15 and SEC-030.

### Control plane

- The **control plane** (platform admin panel, billing, fleet registry) runs **only in the shared deployment** (ADR-0017).
- Dedicated hosts send an **outbound heartbeat** every 5 minutes to `POST /api/v1/fleet/heartbeat` carrying version, health and aggregate usage counts, **never personal data**, signed with a per-deployment HMAC key (16 §12; SEC-028).
- **The control plane never pulls data from a school** and has no inbound access path to a dedicated host's database or files. Operational access to a host is through the deploy pipeline and SSM, under the same break-glass rules as the shared tier.

### Recovery targets

| Tier | RPO | RTO | Notes |
|---|---|---|---|
| Shared | ≤ 15 min (Stage 0–1) | ≤ 4 h | RDS PITR + snapshot copies (NFR-AVL-002) |
| Dedicated | ≤ 15 min | ≤ 8 h | WAL-G archiving; rebuild host from Terraform and restore (NFR-AVL-005) |

## Consequences

- Good: one codebase and one release train serve both tiers; the dedicated tier is the v0.1 "silo escape hatch" turned into a product.
- Good: schools that need isolation get it without on-premise risk; data stays in India in both tiers.
- Good: control plane stays small and cannot reach school data.
- Bad: each dedicated host is a server we must patch, monitor, back up and upgrade; fleet tooling (heartbeat, upgrade waves, backup checks) is required before the first dedicated school.
- Bad: a single host has no automatic failover; recovery is by rebuild and restore (RTO ≤ 8 h).
- Bad: version skew between shared and dedicated deployments must be tracked; migrations must stay backward compatible (CLAUDE.md §6 invariant 12).
- Bad: identity for dedicated hosts (callback URLs on custom domains) needs per-deployment OIDC app clients (16 §19).
- Follow-up: 01 §11, 04 §16, 10 §15, 11 §11, NFR-AVL-005, NFR-FLT-001..002, SEC-028, SEC-030, roadmap Task 11.

## Alternatives considered

| Option | Why not chosen |
|---|---|
| On-premise install at the school | Patching, backups, physical security and incident response cannot be guaranteed; still our processor liability |
| Silo database per school behind the shared app | Kept possible; does not answer the "own server / own domain" ask and adds routing complexity to the shared app |
| Separate AWS account or ECS stack per dedicated school | Stronger isolation but much higher fixed cost and operational load at our size; revisit for large groups |
| Kubernetes namespace per school | Violates CLAUDE.md §11 without clear benefit |
| Shared tier only | Loses schools that require isolation; no premium plan |

## Related requirements

FR-PLT-002, FR-PLT-003, FR-PLT-023..025, NFR-AVL-002, NFR-AVL-005, NFR-FLT-001, NFR-FLT-002, NFR-PRV-001, SEC-028, SEC-030; 01 §11; 04 §16; 08 §1, §14; 10 §15; 16.


## Amendment 2026-11-17: host and control-plane version skew (wave F12-H)

**Context.** Dedicated hosts and the control plane run different releases for days at a time (NFR-FLT-002 allows one release of lag). Until now every model a host sends refused unknown fields (`extra="forbid"`), so a host one release *newer* than the control plane, for example one sending the optional `usage.generated_file_bytes` before the control plane knew it, would have had its whole signed heartbeat refused, gone `unreachable` after 20 minutes and stopped reporting usage. The only protection was the upgrade order.

**Decision.** A written compatibility policy for every machine-to-machine schema between a host and the control plane (docs/16 §12.6; FR-PLT-106..112):

1. **Inbound (host → control plane): lenient on names, strict on values.** The models a host sends (`HeartbeatIn` and its blocks, `RelayPullIn`; pinned in `app/platform/host_compat.py::LENIENT_HOST_MODELS`) ignore unknown fields (`extra="ignore"`). The control plane never refuses a heartbeat or a relay pull because of an unknown field from a host up to one release newer. Known fields stay typed and constrained: an unknown enum value, a wrong type or a new `schema_version` is still `422`.
2. **Ignored is never stored.** What is stored (`platform.deployments.last_heartbeat`, the usage rows) is written from the validated model, so an ignored field never reaches storage. Its dotted name (shape-checked; any other name shows as `?`) and the count are logged once per request (`fleet.heartbeat.unknown_fields`, `fleet.whatsapp_relay.unknown_fields`), never its value.
3. **Authentication unchanged.** The HMAC is checked first, over the exact raw bytes received, before parsing. Ignoring fields comes after authentication and changes neither the signature, the key, the clock window, the size limit, the nonce nor the rate limit.
4. **Outbound (control plane → host).** Hosts ignore unknown fields in every answer (`HeartbeatOut` with its flags, AI allowance and billing summary; `RelayPullOut`); none of those models may use `extra="forbid"`. A host stores only its own parsed model (for example the billing summary), so a newer field is not kept either.
5. **Required fields only in steps.** A new field ships optional with a safe default (expand); it becomes required only after every host and the control plane send it (contract), at least one release later. Removing or retyping a field, a new enum value the older side cannot read, or a changed meaning is a breaking change: it bumps `schema_version`, and the receiving side ships support for the new version first.
6. **Version recorded.** Each accepted heartbeat records the host's `app_version` on the deployment (the fleet versions view, `GET /api/v1/platform/fleet/versions`) and its `schema_version`, `git_sha` and `db_revision` in `last_heartbeat`.
7. **Upgrade order.** The control plane (the shared stack) is upgraded first, then the dedicated hosts in waves (docs/10 §15.5). The lenient inbound models are the safety net when that order slips, not a replacement for it.

The other control-plane reads of the school side (AI answer quota alerts, `notifications.quota_sync`; SchoolOS incident notices, `privacy.breach_sync`) run inside the shared deployment through `app.platform.service`, in the same release, so they cross no version boundary. The Tally edge agent talks to the school's own API, not the control plane, and keeps its own contract (ADR-0032).

**Consequences.** Good: a host released ahead of the control plane keeps reporting; additive changes no longer need a lock-step release. Bad: a host bug that misspells a field name is no longer refused; the name shows in the `unknown_fields` log line instead, and that field's data is lost until fixed. Neutral: SEC-028 "strict schema" now reads "typed schema, unknown names ignored and never stored".
