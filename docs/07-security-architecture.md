# 07 · Security Architecture

| Field | Value |
|---|---|
| Version | 0.4 · 2026-09-27 |
| Target | OWASP ASVS (current version) Level 2 · OWASP API Security Top 10 · OWASP Top 10 for LLM Applications (2025) |
| Related | 05-Data model (RLS, encryption), 06-RAG, 08-Privacy, 10-Infrastructure, 11-Operations (incident response), 16-Platform admin panel, ADR-0013, ADR-0015, ADR-0017, ADR-0018 |
| Changes | 0.8 (2026-11-01, wave R3-2F): R3-2F as built: D48 closed-incident lock and two-operator reopen (§6.8 note, SEC-052; ADR-0054, `0068_incident_reopen`), cross-module privacy tests (SEC-049). R3 controls moved from "planned" to "built" (§6.8, §11.3, SEC-049, SEC-050, SEC-052; R3-1A..D built 2026-10-21); the disclosure route added to the penetration-test scope (`docs/security/pen-test-scope-r2.md`, NFR-SEC-008); lead decision D48 (closed incidents locked, reopen needs two operators) noted under §6.8, built in R3-2F. 0.7 (2026-10-21): R3 planned controls: threats T36-T39 (§4), planned permissions (§6.8), public disclosure page (§11.3), SEC-049..SEC-052 (§16); ADR-0048..ADR-0053. 0.6 (2026-10-21): R2 controls moved from "planned" to "built" (TB10-TB12, §6.7, §11.2, SEC-036..SEC-040 with what stays open); penetration-test scope for R2 linked from §11.2 and §15 (`docs/security/pen-test-scope-r2.md`, NFR-SEC-007). 0.5 (2026-10-14): R2 planned controls (approvers and hosts per owner decisions D17, D29 of 2026-10-14): trust boundaries TB10-TB12 (§3), threats T28-T35 (§4), planned permissions and non-member guards (§6.7), public endpoints and webhooks (§11.2), SEC-034..SEC-040 (§16); ADR-0042..ADR-0047. 0.4: logging and URLs (§11): personal data never in query strings because ALB access logs keep full URLs; `POST /students/search`; Caddy and WAF log redaction (SEC-008). 0.3: platform catalog files as built (§6.5); non-atomic school-chain copies of platform actions and suspended-school behaviour noted (§6.6); CODEOWNERS paths (§14). 0.2: role keys fixed and permissions split in the matrix (§6.2) with `tenant.structure.manage` and `tenant.billing.read`; platform roles × permissions (§6.5); privilege separation (§6.6); isolation layers incl. composite FKs and `definer_access` (§7); actors, trust boundaries and threats for the control plane, dedicated hosts and heartbeat (§2–4); SEC-026..030 (§16); MFA enforcement and step-up with Cognito (§5.1–5.2, ADR-0018). 0.1: baseline |

---

## 1. Security principles

1. **Least privilege everywhere:** people, services, database roles, IAM roles, AI tools.
2. **Defense in depth:** no single control protects children's data; tenant isolation exists at four layers.
3. **Fail closed:** missing tenant context returns no rows; unknown permission means deny; empty document ACL means restricted.
4. **Secure by default, configurable within limits:** schools can tighten, never loosen below baseline (e.g., MFA for privileged roles cannot be turned off).
5. **Minimize data:** don't collect it (Aadhaar numbers), don't send it (LLM context), don't keep it (retention).
6. **Everything auditable:** who did what, when, from where, with which approval.
7. **Assume breach:** encryption with per-tenant keys, immutable audit archive, rehearsed incident response.

## 2. Assets and actors

**Assets (by value to an attacker / harm if exposed):** student identity and sensitive data (C2/C3), guardian contact data, identity evidence scans, audit trail integrity, staff credentials and sessions, tenant encryption keys, LLM/API keys, source code and CI secrets, backups.

**Actors**

| Actor | Motivation | Capability |
|---|---|---|
| External attacker | Data theft, ransom, defacement | Internet scanning, credential stuffing, phishing |
| Malicious or curious insider (school staff) | Snooping on students/colleagues, covering mistakes | Valid account, possibly shared PC |
| Compromised staff account | Via phishing/shared password | Same as the user |
| Other tenant's user | Accidental or deliberate cross-school access | Valid account in another tenant |
| Malicious document author | Prompt injection via uploaded/circulated files | Content that reaches the knowledge base |
| Platform operator (SchoolOS staff) or compromised operator account | Error or abuse | Platform admin panel (control plane) with platform roles; infra access and deploy rights for engineers |
| Compromised control-plane code path | Bug or injected code in the `platform` module | Runs as `sos_platform`: no privileges on tenant tables (§6.6) |
| Attacker targeting a dedicated host | Data theft from one school; pivot to control plane | Internet-facing host (80/443), forged heartbeats |
| Supply-chain attacker | Backdoor via dependency/CI | Package or action compromise |

## 3. Trust boundaries

```mermaid
flowchart LR
  subgraph Internet
    B[Browser on school PC/phone]
  end
  subgraph Edge
    W[WAF + ALB]
  end
  subgraph appvpc["App VPC (private subnets)"]
    WEB[web / BFF]
    API[api]
    WK[workers]
  end
  subgraph datanet["Data subnets (no internet)"]
    PG[(PostgreSQL)]
    RD[(Valkey)]
  end
  S3[(S3 via VPC endpoint)]
  KMS[KMS]
  EXT[Third-party APIs: LLM, embeddings, OCR, IdP]
  B -->|"TB1: TLS + session cookie"| W --> WEB
  WEB -->|"TB2: service token + user context"| API
  API -->|"TB3: role sos_app + RLS"| PG
  API --> RD
  WK --> PG
  API -->|"TB4: IAM role"| S3
  API -->|"TB4"| KMS
  API -->|"TB5: egress allowlist, minimized data"| EXT
  WK -->|"TB5"| EXT
```

| Boundary | Key controls |
|---|---|
| TB1 Browser → edge | TLS 1.2+/HSTS, WAF managed rules + rate rules, HttpOnly `__Host-` session cookie, CSRF protection, CSP |
| TB2 BFF → API | mTLS or signed service token on internal network; user access token forwarded; API re-validates everything |
| TB3 API → DB | Least-privileged role, RLS FORCE, parameterized SQL, statement timeouts, no superuser |
| TB4 App → AWS services | Task IAM roles scoped per resource, VPC endpoints, KMS key policies |
| TB5 App → third parties | Egress allowlist, credentials in Secrets Manager (Vertex AI: workload identity federation or a service-account key, never a person's login; API keys for other providers), minimal data, no Aadhaar, ZDR set-up verified by the gateway (Vertex AI project caching off, ADR-0033), India-region AI endpoint, timeouts/circuit breakers |
| TB6 Operator browser → control plane (`admin.<domain>`) | Separate operator accounts and sign-in page (ADR-0080), MFA for every operator, step-up for ᴿ permissions, own `__Host-` session cookie, WAF, CSP; control plane connects to the DB as `sos_platform` only |
| TB7 Dedicated host → control plane (heartbeat) | Outbound only; HMAC-SHA256 per deployment, ±5 min timestamp window, nonce replay cache, strict schema without free text, rate limit; the control plane never connects into a host. The answer is signed with the same key and echoes the request nonce; the host refuses an unsigned, wrong or stale answer and keeps its last good state (ADR-0058) |
| TB8 Internet → dedicated host | Caddy TLS (ACME), security headers, only 80/443 open, no SSH (SSM), same app controls as the shared tier |
| TB9 Office PC edge agent → API (M6; behind flag; ADR Proposed, ADR-0032) | Outbound only; the agent sends only Tally `Export` requests to `localhost` and SchoolOS never connects to the PC. Enrolment by a one-time code (owner, step-up; hash stored, 30 minutes, once; refused with the same 401 as a wrong code when the school is not active). Enrolment limits (AA-15, owner decision 2026-10-07; `app/tally/config.yaml`), fixed hour windows in Valkey under hashed addresses, fail closed (503): 20 attempts per client address (any school, any outcome, charged first); then only **wrong codes** count, 10 per school per client address and 50 per school from all addresses (429). One outsider who knows a tenant id thus locks out only their own address, never the office PC; the school-wide cap bounds guessing from many addresses (a 12-character code from a 32-character alphabet, valid 30 minutes, cannot be guessed within it) at the cost that an attacker with five or more addresses can delay enrolment by up to an hour. Every later request HMAC-SHA256 signed (`require_edge_agent_signature()`): flag, active device and key read inside the school's `tenant_session` (no definer function), ±300 s, body ≤ 1 MB, constant-time compare, nonce replay cache (10 minutes), per-device rate limits; secret wrapped by the school's key wrapper, rotation with ≤ 7 days overlap, revocation erases keys. Server enforces the accountant's group selection; ≤ 5,000 ledgers per snapshot. The BFF refuses `/api/v1/edge/*`. The credential on the PC is DPAPI-protected (service-account scope); nothing personal is written to disk or logs |
| TB10 Payment provider → API (R2, built in R2-2D; ADR-0042) | Razorpay calls `/api/v1/webhooks/razorpay/{route}` straight to the API (ALB path rule); per-school route handle and secret; HMAC-SHA256 of the raw body; event-id dedupe; stored before 200; payments re-read from the provider API before any receipt. Outbound: only `app/fees/providers/*` to `api.razorpay.com` / `auth.razorpay.com` with the school's OAuth token (egress allowlist). No money flows through SchoolOS |
| TB11 Meta → API and API → Meta (R2, built in R2-1C and R2-3G; ADR-0043) | One callback `/api/v1/webhooks/meta`: verify-token challenge, `X-Hub-Signature-256` (app secret), WABA-id routing handle, stored before 200. Outbound: only `app/messaging/providers/*` to `graph.facebook.com` with the school's business token; phone numbers decrypted only in the sending worker |
| TB12 Internet → public parent origin (R2, built in R2-0, R2-1A and R2-3H; ADR-0045..0047) | Separate origin `SOS_PUBLIC_BASE_URL`; no staff cookies; BFF → API with the service token only; handle resolver as the only cross-tenant step; strict CSP, `no-referrer`, `no-store`, `noindex`; per-IP and per-handle limits, uniform 404 (§11.2) |

## 4. Threat model (STRIDE)

| # | Threat | STRIDE | Primary controls | Residual risk |
|---|---|---|---|---|
| T1 | Stolen staff credentials used on a shared office PC | S | MFA for privileged roles, 15-min idle lock, session list + revoke, new-device alerts, login throttling | Medium: non-privileged roles without MFA → encourage MFA for all |
| T2 | Forged or replayed access tokens | S | ES256 signature checked against the process's own public keys, issuer, audience and `token_use` checks, ≤ 10 min expiry, refresh rotation with reuse detection, BFF service token | Low |
| T3 | Identity data changed without authority | T | Maker-checker (DB CHECK against self-approval), evidence required, step-up MFA, audit | Low |
| T4 | Audit trail altered to hide actions | T/R | Append-only grants + trigger, per-tenant hash chain, daily signed export to S3 Object Lock | Low |
| T5 | Malicious upload (malware, parser exploit, polyglot) | T/E | Magic-byte allowlist, size limits, AV scan, parsing in isolated worker containers with no credentials beyond needed, never served inline | Low–medium |
| T6 | Staff deny making a change | R | Audit with actor, time, request ID, MFA context, IP hash | Low |
| T7 | Cross-tenant data exposure (missing filter/bug) | I | RLS FORCE on every tenant table, app role without BYPASSRLS, catalog test, cross-tenant test suite | Low |
| T8 | BOLA: guessing another student/document ID within tenant | I | Scoped repositories, UUIDs, 404 for out-of-scope, per-resource BOLA tests | Low |
| T9 | AI reveals data outside the user's scope | I | Filter-before-rank retrieval, tools run under user context, leakage evals as hard gate | Low |
| T10 | Prompt injection in documents causes data exfiltration or misleading answers | I/T | Content treated as data (prompt), no network/write tools, no external links in output, citation validation, injection eval set | Low–medium |
| T11 | PII leaks into logs, traces, error reports | I | Structured logging with allowlisted fields, `redact()`, log tests, no request-body logging; no personal data in URLs (edge access logs keep them; §11) | Low |
| T12 | Backup/snapshot exposure | I | KMS encryption, restricted IAM, separate backup vault account (Stage 1), crypto-shredding | Low |
| T13 | LLM provider retains/uses prompts | I | Google Cloud Vertex AI terms (no training), processing in asia-south1, ZDR configuration (project data caching disabled and checked by the gateway before sending, no request-response logging, abuse-monitoring logging exception requested), explicit caches hold only static prompt text, data minimization, sub-processor disclosure in DPA (ADR-0033) | Low–medium |
| T14 | Resource exhaustion (bulk uploads, OCR floods) | D | Per-tenant quotas, queue fairness, size/page limits, WAF rate rules | Low |
| T15 | AI cost abuse ("denial of wallet") | D | Per-user/tenant rate limits, monthly budgets, max tokens, anomaly alerts | Low |
| T16 | Privilege escalation via role changes | E | `role.assign` limited to owner/principal, step-up MFA, alerts on privileged grants; holders may only grant roles whose permissions they hold, for no more classes than they hold them (FR-IAM-033), except `owner` (root of trust, `assign_any_role`); the last active owner cannot be suspended or demoted | Low |
| T17 | Platform operator misuse | E/I | No standing data access, school-approved time-bound break-glass, actions visible to school | Low–medium |
| T18 | Injection (SQL, template, command) | T/E | Bound parameters only, no dynamic SQL from AI, auto-escaping templates, no shell calls with input | Low |
| T19 | Dependency or CI compromise | T/E | Pinned deps with hashes, SHA-pinned actions, OIDC to AWS (no stored keys), scans, SBOM, protected branches | Medium |
| T20 | Control-plane bug or compromise reads or changes student data | I/T | `sos_platform` has no privileges on tenant tables; only allowlisted definer functions; privilege-separation catalog test; alert on `permission denied` from the platform path | Low |
| T21 | Faulty `SECURITY DEFINER` function leaks across tenants | I/E | Pinned allowlist owned by `sos_definer` (NOBYPASSRLS); `definer_access` only on listed tables; minimal columns; `search_path` pinned; catalog tests | Low |
| T22 | Operator account takeover (phishing) used to provision, suspend or offboard schools | S/E | MFA for every operator, step-up ≤ 5 min for ᴿ permissions, two-person offboarding, alerts to all owners on risky actions, platform audit chain | Low–medium |
| T23 | Forged or replayed heartbeat hides an outage or injects false usage | S/T | Per-deployment HMAC keys (KMS-wrapped), timestamp window, nonce cache, schema validation, mismatch alerts | Low |
| T24 | Heartbeat or support ticket carries personal data to the control plane | I | Heartbeat schema has no free text; ticket form warning, `redact()` before storage, personal-data flag, 1-year retention | Low–medium |
| T25 | Dedicated host compromised or left unpatched | I/T/E | Hardening baseline (SEC-030), no SSH, monthly OS patching, fleet version tracking, own KMS key and bucket per host, backups off-host in ap-south-2 | Medium |
| T26 | Wrongful suspension cuts off a school during exams | D | Suspension never automatic; step-up + reason; exam-window rule with owner approval; audited | Low |
| T27 | Cross-tenant reference via foreign key (FK checks bypass RLS) | I/T | Composite `(tenant_id, x_id)` FKs on every tenant→tenant reference; test | Low |
| T28 | (R2) Forged "payment received" webhook creates a receipt for unpaid fees | S/T | Per-school webhook secret, signature over the raw body, re-fetch of the payment from the provider before posting, amount and reference checks, unique provider payment id (SEC-034) | Low |
| T29 | (R2) Replayed or duplicated webhook posts a payment twice | T | Event-id inbox unique key, unique provider payment id on receipts, idempotent processing (SEC-034) | Low |
| T30 | (R2) Staff member pockets cash and cancels or edits the receipt | T/R | Receipts never edited; cancellation and refunds need a second person with step-up; gap-free series; daily collection report by collector; audit (SEC-038) | Low–medium |
| T31 | (R2) Theft of a school's Razorpay or Meta token | I/E | Row-bound KMS wrapping, no API returns secrets, rotation, revocation on disconnect, provider-side revocation webhook (SEC-035) | Low |
| T32 | (R2) Guessing or harvesting parent links or certificate codes to read children's data | I | 256-bit tokens / 80-bit codes, hash-only storage, failed-lookup limits, uniform 404, minimal page content, expiry and revocation (SEC-036, SEC-037) | Low |
| T33 | (R2) Enumerating schools using SchoolOS through public URLs | I | No school identifier in URLs; resolver returns only ids; identical errors (SEC-036, SEC-039) | Low |
| T34 | (R2) Messages sent to parents who did not opt in, or after STOP; marketing sent as utility | R/I | Append-only opt-in with evidence, send-time eligibility check, STOP within 60 s, utility-only catalogue test, automatic pause on recategorisation (SEC-040; PRV-025) | Low |
| T35 | (R2) Phone numbers or payer details leak through logs, webhooks payload stores or link previews | I | Phone only in `sis.guardians` (C3), blind index elsewhere; webhook payloads encrypted and purged; preview fetchers get a generic page; log redaction tests for phone, UTR and tokens (SEC-008) | Low |

| T36 | (R3) An access report or erasure is released to someone who is not the parent, guardian or staff member | S/I | Recorded verification method required; release and erasure by a second person with step-up (DB `CHECK`); report scoped to one subject, no other child's data; 24-hour download; audit (SEC-049) | Low-medium |
| T37 | (R3) Student data published on the public disclosure page | I | Format without student items, small-count suppression, frozen snapshots, publisher confirmation, allowlist tests (SEC-050; §11.3) | Low |
| T38 | (R3) A family's RTE status (economic or social category) seen by teachers or leaked in prints, messages or AI answers | I | C3, `rte.read` only, never section-scoped, import-linter contracts keep `knowledge`, `messaging`, `public`, `certificates` from `rte` (SEC-051) | Low |
| T39 | (R3) Breach clocks missed, or personal data copied into the control plane while handling an incident | R/I | Incident records with categories and counts only (validated), 2P confirmation, automatic pull to schools, reminders at 24 h and 60 h (SEC-052) | Low-medium |

Review the model at each milestone and after any incident.

## 5. Authentication and sessions

### 5.1 Identity provider
- SchoolOS is its own sign-in provider (ADR-0080): `app/identity/` creates accounts, checks passwords and authenticator codes and signs ES256 access tokens. Accounts, password hashes, authenticators and sessions are in schema `auth`, which only the database role `sos_auth` reaches. No outside service is in the sign-in path; tokens never reach browser JavaScript.
- Login identifiers: username or email; phone as recovery where available. School staff without email get admin-created usernames with forced first-login password change.
- **Passwords** (policy aligned with NIST SP 800-63B principles): minimum 12 characters, no composition rules, screening against breached/common passwords, no periodic forced rotation, rotation on suspicion.
- **MFA:** mandatory for `owner`, `principal`, `office_admin` and every platform operator (TOTP authenticator or passkey); optional but encouraged for everyone else. Recovery codes issued once.
- **How two-step sign-in is enforced:** `staff` and `operator` accounts are separate, with separate issuers and pages. A token carries `sos:mfa = "true"` only after the authenticator (or a recovery code) was checked. The API refuses sessions whose active membership holds `owner`, `principal` or `office_admin` unless `sos:mfa` is true (`403 mfa_required`); every operator needs it. `SOS_AUTH_LOCAL_MFA=assumed` exists for laptops and CI only: staging and production refuse to start with it.
- **Platform operators** sign in with a separate operator account, their e-mail address and a password, on their own page (ADR-0080 decision 2), always with two steps, with their own session cookie (`__Host-sos_platform_session`), idle timeout 15 min and absolute 8 h (ADR-0013, ADR-0017). The first one is made in the admin shell with `python -m app.identity.bootstrap_operator`, which prints one set-up link and refuses once a platform owner can sign in (FR-ACC-080); every later one is invited by a platform owner and gets a set-up link by e-mail. A change of roles ends the operator's sessions; deactivating deletes the account, with its password, authenticator and every session, also an open support session on the shared tier (FR-ACC-082). An operator account opens no school: §6.4.
- **When somebody is locked out** (ADR-0030 D7.7, FR-ACC-083..085, FR-ACC-092..094; steps: docs/10 §11.4). A wait after wrong passwords or codes ends by itself. One rule does not (FR-ACC-023): after 100 wrong passwords in a row the password works only from an address the person signed in from in the last 30 days, until they do, reset it by e-mail or get a new one-time password; after 100 wrong codes the authenticator works again only after a recovery code, or the school takes it off. "Forgot your password?" never skips the second step, and works only with a confirmed e-mail address; a one-time password makes it unconfirmed (FR-ACC-026). A school helps only people whose account opens no other school; another school's unanswered invitation is no reason to refuse and ends with the help (FR-ACC-070, FR-ACC-074, FR-ACC-075). An operator who lost the phone and the recovery codes needs two other operators (`platform.operators.manage`), or, where there are not two others, the admin shell (`python -m app.identity.recover_operator`). A school's owner whom nobody in the school may help (FR-IAM-032) needs two operators with `platform.identity.recover`: one checks the person by the written procedure and asks, a different one confirms, with the waiting, role-age and independence rules of every two-person action (docs/16 §5.19). Only then the owner gets a one-time password (shown once, to the second operator) or loses the authenticator; every session of theirs ends. The school is told when it is asked for and when it is done, in its audit log and by a notice to its owner and principal. Of the school the control plane reads its owners' names and whether each can sign in, nothing else. On a school's own server the same is done there (`python -m app.identity.recover_owner`), because the control plane cannot reach it.
- **Throttling:** per-account and per-IP limits; progressive delays; lockout notifications to the user and school admins.
- **Throttling as built (ADR-0075, ADR-0080, SEC-054):** every password is typed into our own page, so SchoolOS sees every failure: they count per IP, per person + IP, per person from any address and overall, with "try again in N minutes". A refusal that starts a lockout is audited (`auth.login.locked`) and alarmed, and an office admin can clear it (`POST /users/{id}/sign-in-unlock`, `auth.login.unlocked`), 5 times a day for one person (FR-ACC-077). An unknown name, a wrong password and a switched-off account give one answer at one cost. New passwords go through the bundled breached/common password screen (`app/identity/password_screen.py`, no external call). Every `auth.login.locked` sends one in-app notice to the person and one to the school's user admins per 60-minute window, naming the member at read time only.
- **The secrets of sign-in** are `SOS_AUTH_SECRET` (password pepper and the keys of codes, links, sessions and authenticator secrets), `SOS_AUTH_SIGNING_KEYS` and `SOS_SUPPORT_ASSERTION_KEYS`. They are in Secrets Manager only: the api reads all three, the worker the first one (it makes the links it sends by e-mail), and web, beat, worker-pdf and migrate none. A copy of the database is no use without them, and the database's backups never hold them. Making, keeping, rotating and losing them: docs/10 §11.4.

### 5.2 Sessions (BFF)
- Server-side session in Valkey, referenced by a `__Host-sos_session` cookie: `HttpOnly; Secure; SameSite=Lax; Path=/`.
- Tokens stored server-side, encrypted; access token ≤ 10 min; refresh token rotated on every use; reuse detection revokes the whole session family.
- Idle timeout 15 min (tenant-configurable 5–30), absolute 12 h. Shared-PC mode shows a visible "Lock now" button. The session is shared by every tab: before the idle warning and before signing out, a tab re-reads the server's deadline (a read that does not slide it), so work in another tab keeps it signed in and a sign-out in another tab clears this one too (audit 2026-11-08 WS-02). Only an ended session (signed out, 401 or the deadline passed) signs the tab out: when the server cannot be reached (offline, 5xx) the tab keeps the session, says so in the idle dialog and asks again every 30 seconds and when back online; the server enforces the timeout on every request regardless (FR-UX-NAV-005, wave F13). Lock now and a new sign-in reach the other tabs at once, a page never sends what one person typed in the name of the next or into another school, nothing ("Leave site?") holds a page whose session is over, and the absolute limit counts from the sign-in, not from a step-up (FR-ACC-047 to FR-ACC-049).
- **Step-up authentication** (MFA within the last 5 minutes) for: approving identity changes, role/permission changes, waiving blockers, creating any export (board/portal pre-checks and student lists, ADR-0021; the audit log CSV export, FR-AUD-005), downloading an export another member requested (`export.download_any`), full tenant export, break-glass approval, and every platform permission marked ᴿ (§6.5). The API requires `sos:mfa = "true"` and `auth_time` within 5 minutes, otherwise returns `428 step_up_required`; the page then asks "Confirm it's you" in a dialog (the password, and the code when the account has two-step sign-in; ADR-0080, FR-ACC-036), the BFF posts it to `/api/v1/auth/step-up`, gives the session a new id with the fresh tokens, and the page sends the request once more. Only the password of the account in the session's own token is ever checked; if somebody else is signed in by then, nothing is sent. A support session (§6.4) has no password on the school's host: its step-up is a new hand-over from the admin panel, which only the same operator can get (FR-ACC-091).
- CSRF: synchronizer token on all state-changing BFF routes in addition to SameSite.
- Browser storage holds no tokens and no personal data. The one exception for records is a teacher's unsent attendance day (FT-11, FR-ATT-032): student ids, statuses and the versions read, kept in `localStorage` under `sos.draft.` for at most `draft_keep_hours` (default 24), per membership (another person's drafts are removed unread), and cleared on save, sign-out, Lock now, the idle timeout and the signed-out page. No service worker caches pages or the student list.
- Users can list and revoke sessions; admins can force sign-out for a user.
- Signing out ends the session in Valkey and revokes its refresh token at the API (NFR-PRD-007). Locking or signing out of the school console also ends a support session held by the same browser, so the console does not stay open as it (FR-DDA-556). Changing the password ends this person's other sessions at once; "Sign out everywhere" (in "Your account") ends them all, here and at the API (FR-ACC-040, FR-ACC-042).

## 6. Authorization

### 6.1 Model
- **RBAC:** roles are sets of `resource.action` permissions (catalog in `core.permissions`). System roles are cloned per tenant at provisioning; tenants may create custom roles from the catalog, but cannot grant platform permissions: `platform.*` keys exist in `core.permissions` only with `is_platform = true` (a CHECK ties the flag to the prefix) and a trigger on `core.role_permissions` refuses to grant them; platform roles are not tenant roles (§6.5). Every active member also holds the implicit `session.authenticated` permission (never stored in `role_permissions`), which guards routes that only need a signed-in member.
- **Scopes (ABAC):** each membership has scopes (`school`, `class:<id>`, `section:<id>`). Scope is applied by **scoped repositories** on every read path: lists, search, exports and AI tools.
- **Students are reached through the current academic year** (owner decision 2026-10-09). A `class` or `section` scope (class teacher, teacher, any custom role, which is always scoped) reaches a student only through an ACTIVE enrolment in one of its sections, or a section of one of its classes, in the CURRENT academic year. A student whose only matching enrolment is in an earlier year (a teacher's former class, a student who left) is out of reach: `404` on reads and writes, left out of lists, search (also when another `academic_year_id` is asked for: that year only gives the class and section shown), exports, DQ runs, insights, rosters and the Ask record tools. With no current year a scoped holder reaches no student. A `school` scope is unchanged and reaches every year. One place decides it: `students.service` (`_allowed_sections` over the current year's structure, used by `ensure_in_scope`, `list_students_in_scope`, `summaries` and `search`; the other modules call these). Tests: `apps/api/tests/students/test_past_year_reach.py`.
- **Sensitivity:** C3 data requires `student.read_sensitive` in addition to basic read, with a scope that reaches the student or file itself.
- **Two roles do not multiply** (FR-IAM-038..040): each permission keeps its own reach. When a person holds one permission for the whole school and another for some classes (e.g. exam coordinator and class teacher), an action that needs both reaches only what both reach. `ctx.has()` alone is never the check for a permission that can be held for some classes (`tests/security/test_scoped_permission_checks.py`). Restricted files: docs/05 §6.1.
- **Enforcement points:** (1) route dependency `require(permission, scope)`; (2) service-level checks for object state (e.g., cannot approve own request); (3) scoped repositories; (4) RLS for tenant; (5) retrieval ACL filters; (6) AI tool gating.

```python
@router.post("/students/{student_id}/change-requests/{cr_id}/approve")
def approve(
    cr_id: UUID,
    ctx: UserContext = Depends(require("student.identity_change.approve", step_up=True)),
):
    return changes.service.approve(
        ctx, cr_id
    )  # service re-checks requester != approver, state = pending
```

### 6.2 Roles × permissions (defaults)

Legend: ✓ = school-wide · S = limited to own classes/sections · ✓ᴿ = requires step-up MFA · — = no access. Role keys are exactly those of FR-IAM-010.

| Permission | owner | principal | office_admin | office_staff | accountant | exam_coordinator | class_teacher | teacher | auditor_readonly |
|---|---|---|---|---|---|---|---|---|---|
| tenant.settings.manage | ✓ᴿ | ✓ᴿ | — | — | — | — | — | — | — |
| tenant.structure.manage (academic years, classes, sections; also reads the go-live checklist, FA-11 school side, counts only, FR-ONB-018) | ✓ | ✓ | ✓ | — | — | — | — | — | — |
| tenant.billing.read (Plan & billing page) | ✓ | ✓ | — | — | ✓ | — | — | — | — |
| support.ticket.create (open support tickets; read and reply on the ones you opened; no student data) | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | — |
| support.manage (read and reply on every support ticket of the school; audit 2026-10-06 R-17) | ✓ | ✓ | ✓ | — | — | — | — | — | — |
| user.manage (invite, deactivate; inviting a scoped role such as class teacher with a `school` scope also needs role.assign: A-19) | ✓ᴿ | ✓ᴿ | ✓ᴿ | — | — | — | — | — | — |
| role.assign | ✓ᴿ | ✓ᴿ | — | — | — | — | — | — | — |
| student.read_basic | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | S | S | ✓ |
| student.read_sensitive | ✓ | ✓ | ✓ | — | — | — | S | — | — |
| student.create | — | ✓ | ✓ | ✓ | — | — | — | — | — |
| student.update_nonidentity | — | ✓ | ✓ | ✓ | — | — | — | — | — |
| student.identity_change.request | — | ✓ | ✓ | ✓ | — | ✓ | — | — | — |
| student.identity_change.approve | ✓ᴿ | ✓ᴿ | — | — | — | — | — | — | — |
| student.export (bulk) | ✓ᴿ | ✓ᴿ | ✓ᴿ | — | — | ✓ᴿ | — | — | — |
| import.run | — | ✓ | ✓ | ✓ | — | ✓ | — | — | — |
| import.commit (also updates existing students in scope with non-sensitive values, from sheets and the register-photo queue; writing a C3 value to an existing student also needs student.read_sensitive: A-10, owner decision 2026-10-07; parents need student.update_nonidentity in the same classes, and a parent's number or address for an existing student also student.read_sensitive reaching that student, as every C3 value: FR-IMP-049) | — | ✓ | ✓ | — | — | ✓ | — | — | — |
| dq.findings.read | ✓ | ✓ | ✓ | ✓ | — | ✓ | S | — | ✓ |
| dq.findings.resolve | — | ✓ | ✓ | ✓ | — | ✓ | — | — | — |
| dq.findings.waive | — | ✓ᴿ | ✓ᴿ | — | — | — | — | — | — |
| dq.readiness.read (board and portal readiness, parent verification slips; Aadhaar-as-printed values on them only with student.read_sensitive; ADR-0040) | ✓ | ✓ | ✓ | ✓ | — | ✓ | S | — | ✓ |
| dq.readiness.manage (run readiness checks that store DQ-030 findings) | — | ✓ | ✓ | ✓ | — | ✓ | — | — | — |
| readiness.calendar.manage (R3-1D: confirm portal dates, add the school's own events, choose owners; linking a circular task also needs task.manage; ADR-0053) | — | ✓ | ✓ | — | — | ✓ | — | — | — |
| document.upload (new versions and metadata edits only of documents the caller uploaded, unless they also hold document.manage_acl; AA-10) | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | S | — | — |
| document.read | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | S | S | ✓ |
| document.manage_acl (also gates document delete) | ✓ | ✓ | ✓ | — | — | — | — | — | — |
| kb.ask | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | S | S | — |
| kb.verified_answer.manage | — | ✓ | ✓ | — | — | — | — | — | — |
| export.board (create board pre-checks; step-up, ADR-0021) | — | ✓ᴿ | ✓ᴿ | — | — | ✓ᴿ | — | — | — |
| export.portal (create portal pre-checks; step-up, ADR-0021) | — | ✓ᴿ | ✓ᴿ | — | — | ✓ᴿ | — | — | — |
| export.read_all (see every export's details, not its files; ADR-0021) | ✓ | ✓ | ✓ | — | — | — | — | — | — |
| export.download_any (download other staff's exports; ADR-0021) | ✓ᴿ | — | — | — | — | — | — | — | — |
| audit.read | ✓ | ✓ | ✓ | — | — | — | — | — | ✓ |
| finance.read (M6; from R2-1B also fee accounts, dues, the daily collection report and plans) | ✓ | ✓ | — | — | ✓ | — | — | — | ✓ |
| insights.read (M5: see behaviour notes, flags, indicators and the student timeline; educational roles only, 08 PRV-004, so not the owner; also needs student.read_sensitive in the same scope; proposed, PO to confirm) | — | ✓ | — | — | — | — | S | — | — |
| insights.note (M5: write behaviour notes) | — | ✓ | — | — | — | — | S | — | — |
| insights.act (M5: record actions on flags, raise and close flags) | — | ✓ | — | — | — | — | S | — | — |
| insights.manage (M5: reassign flags, set thresholds within bounds, erase notes or flags) | — | ✓ᴿ | — | — | — | — | — | — | — |
| insights.counts_read (FT-13: early-warning follow-up counts for the whole school, no names, flags or notes; management, PRV-004; D86) | ✓ | — | — | — | — | — | — | — | — |
| attendance.record (M5: mark and import attendance) | — | ✓ | ✓ | — | — | — | S | — | — |
| attendance.read (M5: attendance registers) | — | ✓ | ✓ | — | — | — | S | — | — |
| exam.manage (M5: add exams to the year; FT-01: lock an exam's marks) | — | ✓ | — | — | — | ✓ | — | — | — |
| exam.unlock (FT-01: unlock a locked exam with a reason so its marks can be corrected) | — | ✓ᴿ | — | — | — | — | — | — | — |
| marks.record (M5: enter and import marks) | — | ✓ | — | — | — | ✓ | S | — | — |
| marks.read (M5: see marks) | — | ✓ | — | — | — | ✓ | S | — | — |
| marks.subject.record (FT-02: enter and import marks for the allocated section and subject pairs only; S here is the subject allocation list, never the membership's scopes; ADR-0060) | — | ✓ | — | — | — | — | — | S | — |
| marks.subject.read (FT-02: see marks for the allocated section and subject pairs only; ADR-0060) | — | ✓ | — | — | — | — | — | S | — |
| subject.allocate (FT-02: choose which teacher teaches which subject in which section; not a timetable; ADR-0060) | — | ✓ | — | — | — | ✓ | — | — | — |
| year_result.read (FT-08: annual results, held-back suggestions, UDISE+ progression sheet; school-wide only) | — | ✓ | ✓ | — | — | ✓ | — | — | — |
| year_result.confirm (FT-08: confirm each student's annual result; detained needs a reason) | — | ✓ | — | — | — | — | — | — | — |
| attendance_eligibility.read (FT-07: board attendance % against the threshold, below-threshold list and A4 sheet, condonation register; the attendance letter register and its A4 letters, wave F10; information only, never blocks an admit card or exam) | — | ✓ | ✓ | — | — | ✓ | S | — | — |
| attendance_eligibility.manage (FT-07: counting window and classes; condonation register: reason category, supporting document, sent / accepted / rejected as recorded by staff; issuing attendance letters to parents, wave F10) | — | ✓ | — | — | — | ✓ | — | — | — |
| attendance_eligibility.recommend (FT-07: the principal's recommendation on a condonation request) | — | ✓ | — | — | — | — | — | — | — |
| report_card.read (FT-04: report-card batches, A4 print previews and the stored PDFs; S = the class teacher's sections; D89) | — | ✓ | ✓ | — | — | ✓ | S | — | — |
| report_card.remark (FT-04: the class teacher's typed remark per student and term; length-limited, Aadhaar-checked, never derived from flags or behaviour notes; D89) | — | ✓ | — | — | — | — | S | — | — |
| report_card.generate (FT-04: generate and regenerate a section's report cards from locked exams only; school-wide; D89) | — | ✓ | — | — | — | ✓ | — | — | — |
| report_card.approve (FT-04: approve and release a section's report cards, and the report-card settings: rank on or off, letterhead logo; D89) | — | ✓ | — | — | — | — | — | — | — |
| report_card.share (FR-PUB-017..FR-PUB-030: send the read-only parent link of approved report cards on WhatsApp to opted-in guardians, copy or print a link; S = the class teacher's sections; the school's switch is report_card.approve; ADR-0046 amendment of 2026-11-15) | — | ✓ | ✓ | — | — | — | S | — | — |
| hpc.read (ADR-0066: holistic progress card entries, batches, A4 print previews and the stored PDFs; S = the class teacher's sections; D90) | — | ✓ | — | — | — | ✓ | S | — | — |
| hpc.record (ADR-0066: key in entries from the paper sheets, including the self, peer and parent sections; no peer is named; D90) | — | ✓ | — | — | — | ✓ | S | — | — |
| hpc.setup (ADR-0066: the format each class follows in a year; school-wide; D90) | — | ✓ | — | — | — | ✓ | — | — | — |
| hpc.generate (ADR-0066: generate and regenerate a section's cards for a term; school-wide; D90) | — | ✓ | — | — | — | ✓ | — | — | — |
| hpc.approve (ADR-0066: approve and release a section's cards for printing; D90) | — | ✓ | — | — | — | — | — | — | — |
| ptm.read (F7: parent-teacher meetings, slots, who came and the section's PTM pack PDF; S = the class teacher's sections; FR-PTM-001) | — | ✓ | ✓ | — | — | — | S | — | — |
| ptm.manage (F7: plan a parent-teacher meeting, its sections and the families' slots; staff assign slots, parents never book; school-wide; FR-PTM-001) | — | ✓ | ✓ | — | — | — | — | — | — |
| ptm.attendance (F7: tick which families came to a parent-teacher meeting, from the meeting day; FR-PTM-001) | — | ✓ | ✓ | — | — | — | S | — | — |
| exam.schedule.read (F10: the internal exam schedule of the classes in reach, your own invigilation duties, a section's hall tickets (print and PDF; never a fee check, D16); seating plans, door lists and the duty chart school-wide only; S = the class teacher's sections or the teacher's classes; ADR-0074, FR-EXM-001) | — | ✓ | ✓ | — | — | ✓ | S | S | — |
| exam.schedule.manage (F10: plan the exam schedule, rooms, seating plans and invigilation duties; swap seats; unlock a printed plan with a reason; school-wide; ADR-0074, FR-EXM-001) | — | ✓ | ✓ | — | — | ✓ | — | — | — |
| completeness.read (FT-14: attendance and marks entry completeness per section, counts and the class teacher it waits on; never a teacher score or ranking; D86) | — | ✓ | — | — | — | ✓ | — | — | — |
| completeness.remind (FT-14: in-app reminder to a section's class teacher; refused while reminders are off, the default; D86) | — | ✓ | — | — | — | — | — | — | — |
| tally.device.manage (M6: enrol the Tally edge agent with a one-time code, revoke it; ADR-0032 Proposed, behind a flag) | ✓ᴿ | — | — | — | — | — | — | — | — |
| tally.configure (M6: choose Tally ledger groups, link Tally ledgers to students; ADR-0032 Proposed, behind a flag) | ✓ | ✓ | — | — | ✓ | — | — | — | — |
| breakglass.approve | ✓ᴿ | ✓ᴿ | — | — | — | — | — | — | — |
| tenant.export_all | ✓ᴿ | — | — | — | — | — | — | — | — |
| certificate.read (see, print and download certificates; M3) | ✓ | ✓ | ✓ | ✓ | — | — | — | — | ✓ |
| certificate.issue (prepare and issue certificates; M3) | — | ✓ | ✓ | ✓ | — | — | — | — | — |
| certificate.approve (approve TCs, cancel certificates; maker-checker; M3) | ✓ᴿ | ✓ᴿ | — | — | — | — | — | — | — |
| register.read (print the TC, certificate and admission and withdrawal registers; M3) | ✓ᴿ | ✓ᴿ | ✓ᴿ | — | — | — | — | — | ✓ᴿ |
| apaar.consent.read (R1: parents' APAAR consent decisions, class summary, pending list, print consent forms; ADR-0039) | ✓ | ✓ | ✓ | ✓ | — | ✓ | S | — | ✓ |
| apaar.consent.record (R1: record a parent's APAAR consent decision with the signed form; ADR-0039) | — | ✓ | ✓ | ✓ | — | — | — | — | — |
| circular.review (M4: read circulars again with AI, confirm or dismiss suggested deadlines, mark reviewed; proposed, PO to confirm) | ✓ | ✓ | ✓ | ✓ | — | — | — | — | — |
| task.read (M4: see and update your own tasks) | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | — |
| task.read_all (M4: every task of the school) | ✓ | ✓ | ✓ | — | — | — | — | — | — |
| task.manage (M4: create, assign, change, cancel tasks) | ✓ | ✓ | ✓ | — | — | — | — | — | — |
| notice.draft (M4: draft and edit parent notices, download approved ones) | ✓ | ✓ | ✓ | ✓ | — | — | — | — | — |
| notice.approve (M4: approve parent notices) | ✓ | ✓ | — | — | — | — | — | — | — |
| messaging.configure (R2-1C: connect or disconnect WhatsApp, sync templates, switches and times, resume after a pause; ADR-0043) | ✓ᴿ | ✓ᴿ | — | — | — | — | — | — | — |
| messaging.optin.record (R2-1C: record opt-in/opt-out with evidence, print join slips) | — | ✓ | ✓ | ✓ | — | — | S | — | — |
| message.read (R2-1C: delivery log, message history, opt-in states) | ✓ | ✓ | ✓ | ✓ | ✓ | — | S | — | ✓ |
| message.send (R2-3G: send an approved notice on WhatsApp, send again with a reason, revoke a parent link) | — | ✓ | ✓ | — | — | — | — | — | — |
| message.closure.send (FP-02: send an urgent school closure message on WhatsApp, also during quiet hours, 06:00-21:30 IST; ADR-0043 amendment, lead decision D85) | — | ✓ᴿ | — | — | — | — | — | — | — |
| fee.collect (R2-1B: take payments at the counter, issue receipts, request receipt cancellations; fee permissions are school-wide only, FR-FEE-024) | — | ✓ | ✓ | ✓ | ✓ | — | — | — | — |
| fee.manage (R2-1B: fee heads, plans, applying plans, adjustment requests, fee settings, day close) | — | ✓ | — | — | ✓ | — | — | — | — |
| fee.concession.request (R2-1B) | — | ✓ | ✓ | — | ✓ | — | — | — | — |
| fee.concession.approve (R2-1B: concessions and adjustments; maker-checker; principal or accountant, D17) | — | ✓ᴿ | — | — | ✓ᴿ | — | — | — | — |
| fee.receipt.cancel (R2-1B: approve a receipt cancellation; maker-checker; principal or accountant, D17) | — | ✓ᴿ | — | — | ✓ᴿ | — | — | — | — |
| fee.refund.request (R2-1B) | — | ✓ | — | — | ✓ | — | — | — | — |
| fee.refund.approve (R2-1B: maker-checker; principal or accountant, D17) | — | ✓ᴿ | — | — | ✓ᴿ | — | — | — | — |
| fee.report (R2-1B: download the day book and dues lists, bulk personal financial data) | ✓ᴿ | ✓ᴿ | — | — | ✓ᴿ | — | — | — | ✓ᴿ |
| fee.reconcile (R2-2E: import bank statements, confirm UPI receipts seen in the bank, work through UPI exceptions; school-wide only) | — | ✓ | — | — | ✓ | — | — | — | — |
| fee.addon.read (FM-02: who is on each add-on fee, such as a transport band, hostel or activity, without amounts; for a transport in-charge; school-wide only) | — | ✓ | ✓ | — | ✓ | — | — | — | — |
| fee.followup.record (FM-09: log fee follow-ups on a student's dues, promises to pay and reminder pauses, and read the short notes; reading the log needs finance.read; school-wide only; ADR-0073, D93-A) | — | ✓ | — | — | ✓ | — | — | — | — |
| payments.configure (R2-2D: connect, test, rotate the webhook secret of, or disconnect the school's own Razorpay account; ADR-0042) | ✓ᴿ | — | — | — | — | — | — | — | — |
| consent.read (R3-1B: optional-purpose consents, the consent view with APAAR and WhatsApp opt-ins, section counts, print consent forms; ADR-0049) | ✓ | ✓ | ✓ | ✓ | — | ✓ | S | — | ✓ |
| consent.record (R3-1B: record a family's decision with the signed form, print forms; ADR-0049) | — | ✓ | ✓ | ✓ | — | — | — | — | — |
| privacy.breach.read (R3-1B: the school's breach register, duties, clocks and drafts; ADR-0050) | ✓ | ✓ | — | — | — | — | — | — | ✓ |
| privacy.breach.manage (R3-1B: record and update breaches, duties, affected people, the parent-notice draft) | ✓ᴿ | ✓ᴿ | — | — | — | — | — | — | — |
| privacy.hold.manage (FC-12: see legal holds, place or lift one; two different people, one asks, another approves; ADR-0059, D84) | ✓ᴿ | ✓ᴿ | — | — | — | — | — | — | — |
| brief.read (FA-05: the weekly management brief, counts only, and the member's own delivery choice; D85) | ✓ | ✓ | — | — | — | — | — | — | — |
| disclosure.edit (R3-1C: edit the CBSE Appendix IX draft, see the published history, download the published files; CBSE schools only; ADR-0051) | ✓ | ✓ | ✓ | — | — | — | — | — | — |
| disclosure.publish (R3-1C: publish the disclosure, withdraw it, change its public link; ADR-0051) | ✓ᴿ | ✓ᴿ | — | — | — | — | — | — | — |
| compliance.read (FC-01: the school's compliance certificate register, states, renewal history and dashboard counts; school-level facts, no personal data; D85) | ✓ | ✓ | ✓ | — | — | — | — | — | ✓ |
| compliance.manage (FC-01: record, renew, correct and remove the school's certificates, choose who renews them; D85) | ✓ | ✓ | ✓ | — | — | — | — | — | — |
| committees.read (FC-05, ADR-0068: the committees register, members' names and roles, terms, meeting dates, composition hints and typed minutes of committees that are not confidential; no phones) | ✓ | ✓ | ✓ | — | — | — | — | — | ✓ |
| committees.manage (FC-05, ADR-0068: set up and dissolve committees, add and remove members with their encrypted phones, record meetings, minutes and action points) | ✓ | ✓ | ✓ | — | — | — | — | — | — |
| wellbeing.referral.manage (ADR-0062: the student wellbeing referral register, only while the school has switched it on; the service also requires the principal role or being the designated counsellor, who gets the key through a custom role; C3, every view audited; D89) | — | ✓ | — | — | — | — | — | — | — |
| staff.read (ADR-0067: the staff register, people with and without a login, their designations, dates and UDISE+ teacher fields (phone: last four digits), and the staff training log; only while the school has switched the register on; FR-STF-002) | — | ✓ | ✓ | — | — | — | — | — | — |
| staff.manage (ADR-0067: add and correct register people, see one person's full phone (audited), record trainings and tick who attended; FR-STF-002) | — | ✓ | ✓ | — | — | — | — | — | — |
| staff.safety.read (ADR-0067: police and character verification, psychometric evaluation and reference status and dates (C3, never the report's content), who works with children without a current clear check; every view audited; FR-STF-002) | — | ✓ | ✓ | — | — | — | — | — | — |
| staff.safety.manage (ADR-0067: record and correct verification status, dates, issuer and evidence; FR-STF-002) | — | ✓ | ✓ | — | — | — | — | — | — |
| admissions.read (ADR-0061: the admission enquiry register, prospective families' names and phones, stages, follow-ups and timeline; admission follow-up only; D89) | — | ✓ | ✓ | ✓ | — | — | — | — | — |
| admissions.manage (ADR-0061: record and edit enquiries, assign them, log calls, move stages, mark duplicates, send the WhatsApp appointment confirmation; D89) | — | ✓ | ✓ | ✓ | — | — | — | — | — |
| admissions.admit (ADR-0061: admit an enquiry, creating the student, guardian, admission number and admission fee receipt; also needs student.create and, for the fee, fee.collect; D89) | — | ✓ | ✓ | — | — | — | — | — | — |
| admissions.reports (ADR-0061: admission counts by source, stage, class and week, conversion and overdue follow-ups; counts only; D89) | ✓ | ✓ | — | — | — | — | — | — | — |
| privacy.read (R3-1A: requests and grievances list and detail within the reader's student reach, notice records, record classes) | ✓ | ✓ | ✓ | — | — | — | — | — | ✓ |
| privacy.request.manage (R3-1A: log requests and grievances, record verification, link change requests, build access reports, record notice issues, write responses) | ✓ | ✓ | ✓ | — | — | — | — | — | — |
| privacy.request.decide (R3-1A: release an access report, approve an erasure, close an access, erasure or grievance request; maker-checker against the person who logged it) | ✓ᴿ | ✓ᴿ | — | — | — | — | — | — | — |

`auditor_readonly` memberships are time-bound (default 14 days) and read-only. The end date goes when the role is taken off, and the last owner never gets one (FR-QA5-010, FR-QA5-011).

`accountant` and `auditor_readonly` hold step-up permissions that `office_admin` does not, so only a holder of `role.assign` invites them or changes their sign-in, status or profile; otherwise the office could create or take over the second person of its own fee request (FR-DDA-413; lead decision D117, PO to confirm).

These defaults are copied into a school at provisioning. When a release changes them, existing schools are brought in line only by the operator command `python -m app.identity.sync_system_roles` (ADR-0022): per school in its own `tenant_session` as `sos_app` (no new definer function), dry run by default, grants removed only with `--prune`, custom roles never changed, every change audited in the school's chain. Lockout guard: the grants listed in `apps/api/app/authz/protected_grants.yaml` (the owner's `user.manage`, `role.assign` and `tenant.settings.manage`) are never removed, not even with `--prune`; such a removal is reported as a conflict (exit 4) and not applied (ADR-0022 amendment 2026-09-27).

### 6.3 Maker-checker (ADR-0010)
- Applies to identity attributes (`is_identity = true`), waiving blocker findings, and custom-role creation.
- Requester ≠ approver, enforced in service code **and** by a DB `CHECK` constraint.
- Evidence document mandatory for identity changes; the approver sees old/new values, evidence preview and requester.
- Approvals expire after 30 days; all transitions audited.

### 6.4 Break-glass (platform support access)
- The platform operator has **no standing access** to tenant data. Operator console shows health and usage only.
- A support request names reason, scope (e.g., "read import batch X") and duration (≤ 8 h). A tenant `owner`/`principal` approves with step-up MFA.
- Access is implemented as a temporary, scoped membership with a special `platform_support` role; it is visibly flagged in the school's audit viewer and auto-expires; the school can revoke at any time.
- Emergency access without approval exists only for legal obligation or active security incident, requires two operator-side confirmations (`platform.breakglass.emergency`, two different operators, step-up), and is reported to the school within 24 hours.
- Operators request access with `platform.breakglass.request`; the platform admin panel lists requests and their status (16 §5.15). The workflow ships in M1.

**How it works (M1, `app/breakglass`, US-103, FR-OPS-004).** The control plane never writes tenant tables: the school side pulls its open requests (worker every minute, and when the list is opened) into `ops.break_glass_grants`, audits `breakglass.requested` in the school's chain and notifies every holder of `breakglass.approve`. Approval (step-up) runs in the school's own transaction: the operator's identity `(operator issuer, operator account id)` is created or found with `core.create_user_for_invite` (the approver is the inviter; no new definer function; a staff account with the same subject is a different identity and never gets the membership, ADR-0023) and receives a temporary membership holding only `platform_support`, MFA required, scoped like the request (`section_id` / `class_id`, else the whole school; these are the only scope keys `POST /platform/break-glass-requests` accepts, any other key is `422`, because it would read as narrow to the approver but grant the whole school; the approval screen states the real reach and shows an empty scope as "The whole school", audit DL-10, owner decision 2026-10-04) and expiring with the grant; sign-in resolution refuses it the moment it expires. The approver can never be the person who gets access (service check + DB `CHECK`); unanswered requests expire after 24 h; the school can revoke at any time. Emergency requests confirmed by two different operators are opened when pulled and the owner and principal are notified immediately (in-app notification + audit), which satisfies "reported within 24 hours"; an operator without an existing SchoolOS sign-in gets no access this way (fail closed). Every decision is audited in the school's chain and reported to the control-plane chain. A `platform_support` session is read-only (`require()` and `require_any()` refuse non-GET calls, also on its own notifications, 403 `breakglass_read_only`; only starting the session is a write, FR-IAM-034) and every call it makes is written to the school's audit log as `breakglass.access` with `via_breakglass: true`, the route and the IDs in the path. **Opening the school (ADR-0080 decision 11, FR-ACC-086..091).** An operator has an account on the control plane only. For their own `active` request the admin panel links to the school's host, `/bff/auth/support/start?request=<request id>&tenant=<school id>`. That host keeps a random secret in a sealed cookie of this browser and goes back to the panel with its SHA-256. The panel confirms it's the operator (password and code within 5 minutes) and the control plane signs an ES256 **assertion** (`POST /platform/break-glass-requests/{id}/handover`, `app/identity/support_access.py`) that names the operator, the request, the school, this one host and the secret's hash, and lives 60 seconds. It travels in a URL fragment to `/support-sign-in`, which posts it once to its own host: no address a server logs ever holds it. The host checks it with the pinned keys of `SOS_SUPPORT_ASSERTION_KEYS` (a key ring used for nothing else; a school's own server has the public halves only and refuses to start with a private one), wants the secret, and spends the assertion's id in `auth.support_sessions` (UNIQUE). So a replayed, late or copied hand-over, or one for another host, school or browser, opens nothing, with one answer for all of them (`401 support_handover_invalid`). The session has the usual 10-minute access token (operator issuer, audience `schoolos-support`, bound to the one school) and a rotating refresh token, lasts at most 8 hours, and lives in its own `__Host-sos_support_session` cookie; `POST /api/v1/breakglass/support-session` then checks the grant and writes `breakglass.session_started` in the school's chain (on the shared tier in the control plane's too, next to `breakglass.handover_issued`), and `/me/login-event` writes `auth.login.succeeded` with `issuer_kind: operator_support`. Tenant routes never accept an operator's admin-panel token, and `/api/v1/platform/*` never accepts a support token. What a support principal reaches is unchanged (ADR-0023): only memberships holding exactly `platform_support` with an active grant (`core.resolve_login` filters, the authz resolver checks the grant on every request: 403 `breakglass_only` / `breakglass_grant_inactive`); a staff principal never reaches a `platform_support` membership. A host without keys keeps break-glass access unusable (fail closed). *Not built:* a school on its own server does not receive support requests yet (they would travel with the heartbeat), so there is no grant there to open; the host's half of the hand-over is ready and tested. `platform_support` is not an FR-IAM-010 system role: it is defined in `roles.yaml` (`breakglass_role`), created in a school on first approval, hidden from role assignment and never assignable by staff. Its permissions (all scoped to the membership's scopes):

| Permission | Why support needs it |
|---|---|
| `student.read_basic` | See the student records a request is about (C2 only; never C3) |
| `dq.findings.read` | See the data-quality findings the school asks about |
| `document.read` | Open the uploaded file or register photo behind an import problem |

Not granted: `student.read_sensitive`, `audit.read` (the audit log is how the school watches support, T17), `kb.ask`, exports and every write permission.

### 6.5 Platform roles × permissions

Platform roles belong to SchoolOS staff (operators), not to schools (ADR-0013). Catalog: the `platform.*` entries (`is_platform: true`) of `apps/api/app/authz/permissions.yaml` and the role matrix in `apps/api/app/platform/roles.yaml`; the platform authz tests are generated from them. ᴿ = step-up MFA within 5 minutes; 2P = two different operators. This matrix and 16 §6 must stay identical.

| Permission | platform_owner | platform_engineer | support_agent | billing_admin | platform_viewer |
|---|---|---|---|---|---|
| platform.tenants.read | ✓ | ✓ | ✓ | ✓ | ✓ |
| platform.tenants.provision ᴿ | ✓ | ✓ | — | — | — |
| platform.tenants.suspend ᴿ | ✓ | ✓ | — | — | — |
| platform.tenants.offboard ᴿ 2P | ✓ | — | — | — | — |
| platform.plans.manage ᴿ | ✓ | — | — | ✓ | — |
| platform.subscriptions.read | ✓ | — | — | ✓ | ✓ |
| platform.subscriptions.manage ᴿ | ✓ | — | — | ✓ | — |
| platform.invoices.read | ✓ | — | — | ✓ | ✓ |
| platform.invoices.manage | ✓ | — | — | ✓ | — |
| platform.flags.read | ✓ | ✓ | — | — | ✓ |
| platform.flags.manage ᴿ | ✓ | ✓ | — | — | — |
| platform.usage.read | ✓ | ✓ | ✓ | ✓ | ✓ |
| platform.fleet.read | ✓ | ✓ | ✓ | — | ✓ |
| platform.fleet.manage ᴿ | ✓ | ✓ | — | — | — |
| platform.announcements.manage | ✓ | — | ✓ | — | — |
| platform.support.read | ✓ | ✓ | ✓ | — | ✓ |
| platform.support.manage | ✓ | — | ✓ | — | — |
| platform.breakglass.request | ✓ | ✓ | ✓ | — | — |
| platform.breakglass.emergency ᴿ 2P | ✓ | — | — | — | — |
| platform.operators.manage ᴿ | ✓ | — | — | — | — |
| platform.identity.recover ᴿ 2P (I1-5: help a school's owner who is locked out) | ✓ | — | — | — | — |
| platform.audit.read | ✓ | ✓ | — | — | ✓ |
| platform.incidents.read (R3-1B; ADR-0050) | ✓ | ✓ | ✓ | — | ✓ |
| platform.incidents.manage ᴿ 2P (R3-1B: incident records; two operators confirm the affected schools) | ✓ | ✓ | — | — | — |
| platform.groups.read (FA-09, ADR-0069: school groups and their schools) | ✓ | — | — | ✓ | ✓ |
| platform.groups.manage ᴿ (create groups, attach and detach schools, the group billing account) | ✓ | — | — | ✓ | — |
| platform.incidents.contact ᴿ (F11-E: designate SchoolOS's CERT-In point of contact, name and role only) | ✓ | — | — | — | — |
| platform.drills.read (F11-E: restore drill records, RPO/RTO against targets) | ✓ | ✓ | — | — | ✓ |
| platform.drills.manage ᴿ (F11-E: record restore drills) | ✓ | ✓ | — | — | — |

`platform_support` is unrelated: it is the tenant-side temporary role granted by break-glass (§6.4).

### 6.6 Privilege separation (control plane vs tenant data)

| Control | Detail |
|---|---|
| Separate DB role | Control-plane code uses `core.db.platform_session()` as `sos_platform`: DML on schema `platform`, **no privileges on any table in `core`, `sis`, `kb`, `audit`, `ops`** |
| Tenant app cannot read platform data | `sos_app` and `sos_readonly` have no privileges on `platform` except `SELECT platform.feature_flags` (for `sos_app`) |
| Narrow bridges only | Cross-tenant work goes through the allowlisted `SECURITY DEFINER` functions owned by `sos_definer` (NOLOGIN, NOBYPASSRLS), which reach only tables carrying the `definer_access` policy (05 §3.3–3.4) |
| No BYPASSRLS anywhere | No role in any environment has `BYPASSRLS` or superuser at runtime |
| Separate identity | Operators are `platform.operators` rows with platform roles, separate operator accounts and issuer (ADR-0080), MFA always |
| Separate audit | Control-plane actions are recorded in the hash-chained `platform.audit_events` in the same transaction; actions changing a school also appear in its own audit log, written in a separate `sos_app` transaction committed right after (not atomic; ADR-0013 Amendment A6) |
| Dedicated hosts | `SOS_DEPLOYMENT_MODE=dedicated` removes control-plane routes; the control plane never connects into a host |
| Verified by | Catalog tests (12 §4.8–4.9), platform authz matrix (12 §4.12), alert on any `permission denied` from the platform path (11 §12) |

**Go-live checklist (FA-11 school side, wave F10; FR-ONB-001..020).** `GET /go-live` is read with `tenant.structure.manage` and stays inside the school's tenant: every count is taken in the caller's own `tenant_session` through each module's `service.py`, nothing is stored and nothing reaches `app.platform` (import-linter `golive-is-a-leaf`, `golive-counts-only`; `tests/golive/test_config.py`; `tests/platform/test_boundaries.py` unchanged). A step whose screen the reader cannot open is `restricted` and carries no counts, so the checklist never widens what a person sees. The staff register step (wave F13, FR-ONB-031, D99) reads `app.staff.service.staff_counts` only: `golive-counts-only` forbids the register's internals, and the safety count (people without a clear check) is not passed on. The operator onboarding board (the other half of FA-11) needs an ADR-0020 amendment first (owner decision).

### 6.7 R2 permissions (planned 2026-10-14; all in the catalog since R2-2E)

**Status: built (R2-1B, R2-1C, R2-2D, R2-2E, R2-3G; 2026-10-17..18).** Every key below is now in `app/authz/permissions.yaml`, `roles.yaml` and the §6.2 matrix (which `tests/authz/test_catalog.py` compares with `roles.yaml` exactly); the table is kept as the record of the plan, and the wave notes after it say where each key landed. Originally: each R2 wave adds its keys to the catalog, `roles.yaml` and the §6.2 table in the same change, and the release runs the system-role sync (ADR-0022). Same legend as §6.2. Fee permissions are school-wide only (never section-scoped): a class teacher sees no fee data (FR-FEE-024).

| Permission | owner | principal | office_admin | office_staff | accountant | exam_coord | class_teacher | teacher | auditor_ro |
|---|---|---|---|---|---|---|---|---|---|
| finance.read (existing; from R2 also fee accounts, dues, daily report, message history of fee messages) | ✓ | ✓ | — | — | ✓ | — | — | — | ✓ |
| fee.collect (take payments, issue receipts, request cancellations, send payment links) | — | ✓ | ✓ | ✓ | ✓ | — | — | — | — |
| fee.manage (fee heads, plans, applying plans, UPI settings, adjustments requests, day close) | — | ✓ | — | — | ✓ | — | — | — | — |
| fee.concession.request | — | ✓ | ✓ | — | ✓ | — | — | — | — |
| fee.concession.approve (concessions and adjustments; maker-checker; principal or accountant, D17) | — | ✓ᴿ | — | — | ✓ᴿ | — | — | — | — |
| fee.receipt.cancel (approve a receipt cancellation; maker-checker; principal or accountant, D17) | — | ✓ᴿ | — | — | ✓ᴿ | — | — | — | — |
| fee.refund.request | — | ✓ | — | — | ✓ | — | — | — | — |
| fee.refund.approve (maker-checker; principal or accountant, D17) | — | ✓ᴿ | — | — | ✓ᴿ | — | — | — | — |
| fee.reconcile (bank statement import, UPI confirmations, reconciliation items) | — | ✓ | — | — | ✓ | — | — | — | — |
| fee.report (download the day book and dues lists: bulk personal financial data) | ✓ᴿ | ✓ᴿ | — | — | ✓ᴿ | — | — | — | ✓ᴿ |

`messaging.configure`, `messaging.optin.record` and `message.read` moved to the §6.2 matrix when wave R2-1C built them (2026-10-17, migration `0057_messaging_core`). `message.send` moved there with wave R2-3G (2026-10-18, migration `0061_messaging_sends`; principal and office admin, school-wide, no step-up; run the system-role sync after migrating). The reports (`GET /messaging/broadcasts*`, `/notices/{id}/broadcasts`, `/messaging/automatic`) need `message.read`; a class teacher's section-scoped grant counts only the messages about the students of their sections (the automatic-run totals are whole-school counts without names or numbers).

**R2-1B (2026-10-18):** the eight `fee.*` keys of the table above except `fee.reconcile` (R2-2E) are in the catalog, `roles.yaml` and the §6.2 matrix; every fee route requires them school-wide (a section-scoped custom role holding `fee.collect` gets 403). `finance.read` now also reads fee accounts, plans, dues and the daily report. The messaging keys moved with R2-1C.

**R2-2D (2026-10-18):** `payments.configure`ᴿ (owner) is in the catalog, `roles.yaml` and the §6.2 matrix (migration `0059_payments_online`). Payment links use `fee.collect` (reads also `finance.read`); online refunds keep `fee.refund.request` / `fee.refund.approve`ᴿ (maker-checker before anything is sent to Razorpay); the online reconciliation list is read with `finance.read` or `fee.manage` and an exception is explained with `fee.manage` (principal, accountant: the holders `fee.reconcile` will have; the lead may switch the explain route to `fee.reconcile` when R2-2E lands).

**R2-2E (2026-10-18):** `fee.reconcile` is in the catalog, `roles.yaml` and the §6.2 matrix (principal and accountant, school-wide, no step-up; migration `0060_fees_upi`). It guards statement import, proposals review, confirmations (bulk and one by one), dismissing a credit, "find matches again" and the UPI exceptions list; the UPI report also opens to `finance.read`. Since the merge with R2-2D, the online reconciliation list and summary (`GET /fees/reconciliation/online*`) need `fee.reconcile` or `finance.read` and explaining an online item needs `fee.reconcile` (was `fee.manage`). UPI settings are read by any of `fee.collect`, `fee.manage`, `finance.read`, `fee.reconcile` and changed with `fee.manage`; the counter's UTR check needs `fee.collect`. Release note: run the system-role sync after migrating.

Unchanged keys used by R2: `certificate.approve`ᴿ (add or withdraw a verification code), `tenant.settings.manage`ᴿ (parent language, TC format), `student.update_nonidentity` (guardian language), `tenant.billing.read` (AI answer usage numbers).

**Machine and public guards (R2; not permissions; built in R2-0, 2026-10-17, `app/public/guards.py`).** Routes without a member use only these dependencies, each pinned to its paths in `app/public/public_routes.yaml` by the route-enumeration test (invariant 2; ADR-0047): `require_public_handle(kind)` (parent and verification pages through the BFF's service token), `require_webhook_signature("razorpay")`, `require_webhook_signature("meta")`, `require_meta_verify_token()`. They join `require_fleet_signature()` and the Tally agent guards as the only non-member guards.

**FM-11 sponsor payers (wave F8, 2026-11-15; lead default, PO to confirm):** no new permission. Sponsors are kept with `fee.manage`; sponsorships are requested with `fee.concession.request` and decided (and ended) with `fee.concession.approve`ᴿ by a second person (DB CHECK); sponsor payments are recorded with `fee.collect`; statements and the utilisation report are read with `finance.read` or `fee.manage`. The sponsor's contact is DEK ciphertext shown to `fee.manage` / `finance.read` holders only.

**Sibling concessions (wave F9, 2026-11-16; lead default D92-C, PO to confirm):** no new permission. The school's rule is kept with `fee.manage`; suggestions are turned into ordinary `sibling` concession requests with `fee.concession.request` and decided one by one with `fee.concession.approve`ᴿ by a second person (DB CHECK, step-up); ending is an ordinary `concession_reversal` adjustment requested with `fee.manage` and approved by a second person; the report is read with `finance.read` or `fee.manage`. Ids in request bodies are re-read under RLS: another school's ids are skipped, never revealed. Wave F10 (FR-FEE-266..275): the notice of new suggestions goes to `fee.concession.request` holders only, with counts (no names or ids); `fin.sibling_suggestion_notices` is append-only (`sos_app` SELECT and INSERT), RLS forced; a notice never creates a request.

**Fee follow-up log (wave F10, 2026-11-16; ADR-0073; lead default D93-A, PO to confirm):** new permission `fee.followup.record` (sensitive, no step-up) for the principal and the accountant; writing also needs `finance.read`; the log's codes are read with `finance.read`, the note text only with `fee.followup.record`. The table is append-only for `sos_app` (UPDATE only on the note ciphertext for key rotation, DELETE only for the retention job); the note is ciphertext under the school's DEK (SEC-012) and never logged or audited. Another school's account is 404 like a random id (BOLA suite). Import contract `fee-followups-purpose` keeps insights, Ask, parent pages, DQ and exports away from it (invariant 14).

**Sibling concessions (wave F9, 2026-11-16; lead default D92-C, PO to confirm):** no new permission. The school's rule is kept with `fee.manage`; suggestions are turned into ordinary `sibling` concession requests with `fee.concession.request` and decided one by one with `fee.concession.approve`ᴿ by a second person (DB CHECK, step-up); ending is an ordinary `concession_reversal` adjustment requested with `fee.manage` and approved by a second person; the report is read with `finance.read` or `fee.manage`. Ids in request bodies are re-read under RLS: another school's ids are skipped, never revealed.

### 6.8 R3 permissions (built 2026-10-21 in R3-1A..D; all in the catalog)

**Status: built (R3-1A..D, 2026-10-21; ADR-0048..ADR-0053; lead decisions D36-D48).** Every R3-1 key is in `app/authz/permissions.yaml`, `roles.yaml` and the §6.2 matrix (the catalog test compares §6.2 with `roles.yaml` exactly); the platform keys are in §6.5 and `app/platform/roles.yaml`. Only the R3-2E `rte.*` keys below are still designed and not in the catalog (not scheduled while D10 stands). Release note: run `python -m app.identity.sync_system_roles --apply` after migrating to `0067` (ADR-0022). Same legend as §6.2. Privacy, breach, disclosure and RTE permissions are school-wide only; `consent.read` follows `apaar.consent.read` (section-scoped for class teachers).

**R3-1A (built 2026-10-21, migration `0066_privacy_requests`):** `privacy.read`, `privacy.request.manage` and `privacy.request.decide`ᴿ moved to the §6.2 matrix, `permissions.yaml` and `roles.yaml`. Reads apply the reader's `student.read_basic` reach (a request about a student outside it, or about a guardian of none of the reader's students, is 404; requests about staff members are visible to every `privacy.read` holder). Closing an access, erasure or grievance request, releasing a report and erasing need `privacy.request.decide` with step-up by someone other than the person who logged the request (service and DB `CHECK`); other kinds close with `privacy.request.manage`. Release note: run the system-role sync after migrating.

| Permission | owner | principal | office_admin | office_staff | accountant | exam_coord | class_teacher | teacher | auditor_ro |
|---|---|---|---|---|---|---|---|---|---|
| rte.read (R3-2E, not scheduled: RTE register and claims, C3; ADR-0052) | ✓ | ✓ | ✓ | — | ✓ | — | — | — | ✓ |
| rte.manage (R3-2E: record RTE admissions and documents, request the RTE concession) | — | ✓ | ✓ | — | — | — | — | — | — |
| rte.claim.manage (R3-2E: prepare, submit and record reimbursement claims) | — | ✓ | ✓ | — | ✓ | — | — | — | — |

The table lists only the R3-2E keys (designed, not in the catalog). `disclosure.edit`, `disclosure.publish`ᴿ (R3-1C, migration `0065_disclosure`) and `readiness.calendar.manage` (R3-1D, migration `0064_portal_calendar`: principal, office admin, exam coordinator) are built and live in §6.2.

Unchanged keys used by R3: `tenant.settings.manage`ᴿ (privacy contact, request target, consent purposes, `rte_applicable`), `student.read_basic` (the reach of request lists), `dq.readiness.read` (calendar), `task.read` (portal tasks), `fee.concession.request` is **not** needed for "Request RTE concession" (the RTE module asks `fees.service` with the caller's `rte.manage`; the approval still needs `fee.concession.approve`ᴿ).

**Built by R3-1B (2026-10-21, migration `0067_consents_breach`):** `consent.read`, `consent.record`, `privacy.breach.read`, `privacy.breach.manage`ᴿ are in the catalog, `roles.yaml` and the §6.2 matrix; `platform.incidents.read` (platform_owner, platform_engineer, support_agent, platform_viewer) and `platform.incidents.manage` ᴿ 2P (platform_owner, platform_engineer; marking schools affected needs two different operators) are in §6.5 and `app/platform/roles.yaml`.

**Closed incidents (lead decision D48, 2026-11-01; ADR-0054; built R3-2F, migration `0068_incident_reopen`).** Once an incident is `closed` it is locked: `PATCH /platform/incidents/{id}`, `POST .../schools` and `POST .../confirm` answer 409 `incident_closed`. Reopening is its own recorded action under the two-person rules of `app/platform/two_person.py` (SEC-029): one operator with `platform.incidents.manage`ᴿ asks with a reason (`POST .../reopen`; the summary rule: 10-500 characters, no run of 6+ digits, no `@`, no Aadhaar number), a **different** eligible operator confirms within the two-person window (`POST .../reopen:confirm`; 409 `same_operator`, `request_expired`, `requester_not_authorised`, `approver_not_eligible`, `no_reopen_request`), which sets the status back to `open`; a waiting request can be withdrawn (`POST .../reopen:withdraw`). Audit `incident.reopen_requested`, `incident.reopened`, `incident.reopen_withdrawn` in the platform chain, never with the reason text. The database keeps a pending request only on a closed incident and checks its reason (`incidents_reopen_whole`, `incidents_reopen_closed`, `incidents_reopen_reason_check`).

**Public guard (R3-1C, built):** `require_public_handle("school_disclosure", key="path", param="key")` on `GET /api/v1/public/disclosure/{key}` and `…/documents/{n}`, listed in `app/public/public_routes.yaml` (§11.3).

## 7. Tenant isolation (four layers)

| Layer | Control | Verified by |
|---|---|---|
| Database | RLS ENABLE + FORCE on every tenant table and every audit partition; no role has BYPASSRLS; context via transaction-local `set_config('app.tenant_id', :t, true)` (same effect as `SET LOCAL`, bound parameters); fail closed when unset; composite `(tenant_id, x_id)` foreign keys; cross-tenant reach only through allowlisted definer functions on tables with the `definer_access` policy | RLS catalog test, definer allowlist test, composite-FK test in CI; cross-tenant integration suite |
| Service | Scoped repositories require `UserContext`; no raw ID lookups | BOLA tests per resource |
| Retrieval / AI | ACL + scope filters inside retrieval SQL; tools execute under caller context | Leakage eval (hard gate) |
| Storage & crypto | Tenant-prefixed S3 keys; per-tenant DEKs; exports scoped by tenant | S3 key tests; crypto AAD includes tenant ID |

Workers never run "for all tenants" in one transaction; batch jobs get tenant IDs from `core.list_tenant_ids()` and open a separate `tenant_session()` per tenant.

**Definer access, not BYPASSRLS.** `sos_definer` is NOLOGIN and NOBYPASSRLS (Amazon RDS restricts granting BYPASSRLS, and a bypass role would open every table). Inside a `SECURITY DEFINER` function `current_user` is `sos_definer`; the permissive policy `definer_access USING (current_user = 'sos_definer') WITH CHECK (current_user = 'sos_definer')` exists only on the tables those functions must touch, pinned by a catalog test (05 §3.3; ADR-0013).

**Dedicated tier.** A dedicated host is a one-tenant install with the same roles, RLS and tests; isolation from other schools is additionally physical (own host, bucket and KMS key).

## 8. Data protection and key management

- **In transit:** TLS 1.2+ (prefer 1.3) at the edge; TLS to RDS (`sslmode=verify-full`) and Valkey (in-transit encryption); HTTPS to all third parties.
- **At rest:** RDS, snapshots, S3 and Valkey (ElastiCache) encrypted with KMS customer-managed keys (separate CMKs for data, audit archive, backups, logs and release artifacts; the artifacts bucket has its own key because every dedicated host may decrypt it, audit 2026-10-05).
- **Application-layer encryption** for C3 fields (05 §9): AES-256-GCM, per-tenant DEK wrapped by KMS, AAD binds ciphertext to tenant/table/column/row.
- **Machine secrets bound to their row** (data-protection audit H-03): Tally device secrets and dedicated-host heartbeat keys are wrapped with the KMS encryption context `{tenant_id, resource: "tally_device/<id>" | "deployment/<id>"}` (local-dev wrapper: the same in the AAD), stored with the marker `SOSb1:` (`core.crypto.wrap_bound`). A wrapped secret copied to another row of the same school does not unwrap. Secrets wrapped before (no marker, tenant id only) keep working until their next rotation, which rewraps them bound; stripping the marker makes a bound value fail.
- **Key rotation:** CMKs rotated annually (automatic; the key ARN stays the same, so wrapped DEKs keep unwrapping). DEKs rotated on schedule or incident with background re-encryption (SEC-012; runbook 10 §9.1):
  - *Rotate* (`python -m app.tenancy.rotate_keys --tenant <id> --apply`): adds the next `core.tenant_keys` version with a fresh DEK wrapped by the configured wrapper (KMS, encryption context = tenant id). The newest unretired version is used for new ciphertext; older versions stay for decryption. The blind-index HMAC key is carried over unless `--new-hmac-key` (incident). Audit `tenant.key.rotated`.
  - *Re-encrypt* (`maintenance.reencrypt_tenant`, started by the `keys.rotated` outbox event, or `--reencrypt --apply`): per school in its own `tenant_session`, batches of locked rows re-encrypted in place (same AAD) and guardian-phone blind indexes recomputed; idempotent and resumable; audit `tenant.key.reencrypted` (counts only); progress in `ops.job_runs`. History rows and decided change requests may change only this way (migration `0026_dek_rotation`).
  - *Retire* (`--retire --apply`): only a non-current version that no stored ciphertext references (census over the ciphertext header of every tenant-DEK column, pinned by a catalog test) and only once the unwrapped-key cache (≤ 15 min) has expired since the rotation. Retiring never deletes the wrapped key or KMS material; key destruction is only the offboarding crypto-shredding step. Audit `tenant.key.retired`.
  - *Policy (owner decision 2026-09-27):* every school's DEK is rotated **yearly** (within 12 months of the previous rotation, the first within 12 months of go-live) and **on demand after a suspected incident** (key material, a host, a backup or an operator account possibly exposed; then with `--new-hmac-key`). A rotation is **started by a platform owner and approved by a second person** (another platform owner, or the security lead) before `--apply`. The platform's two-person mechanism (`app/platform/roles.yaml` `two_person`: a second operator confirms in the control plane) covers only offboarding and emergency break-glass; rotation is a command-line task, not a control-plane action, so today the second approval is a procedural control recorded outside the app (10 §9.1). **Follow-up:** enforce it technically (a two-person `platform.tenants.rotate_keys` request that the school side pulls, or a GitHub Actions `workflow_dispatch` in a protected environment with a required reviewer who is not the requester). **Retired wrapped DEKs are kept until offboarding**: destroying them earlier would make restored backups unreadable; only the offboarding crypto-shredding step destroys keys.
- **Crypto-shredding:** deleting a tenant's wrapped keys renders remaining ciphertext unreadable. Built for offboarding (ADR-0029, docs/16 §5.5.1): after the purge is verified (no row in any tenant table, no file), `tenancy.service.destroy_tenant_keys` deletes every `core.tenant_keys` row of the school as the NOLOGIN role `sos_purger` (reachable only by `SET LOCAL ROLE` from `sos_app`, and only for a school in `offboarding`) and drops cached keys. Shared-tier backups keep the wrapped DEK until they expire (date on the certificate); dedicated hosts are crypto-shredded by scheduling the host KMS key for deletion.
- **Masking:** C3 values masked in UI by default ("show" click is audited), in exports unless explicitly included by a holder of `student.read_sensitive` (`include_sensitive`, with step-up; the audit event names the included columns, never their values, ADR-0021; the full data export also leaves restricted document files out unless `include_sensitive`, listing them as withheld, DL-07), in print views the same way (the parent verification slips mask Aadhaar-as-printed values unless `include_sensitive=true`, which needs `student.read_sensitive` for every student on the page and step-up; the screen confirms the sign-in with `check=true` first and the print is audited with the students whose values it showed, SEC-043, SEC-045), and always in logs.
- **Aadhaar:** never stored (ADR-0007); Verhoeff-based redaction in all text pipelines. Any 12 digits that pass Verhoeff are refused on input and masked (`XXXX XXXX 1234`): ungrouped; groups joined by any whitespace or Cf gap of any width, or a dash with any gaps around it (audit 2026-11-08 DPA-01: the maskers now join every gap the input check collapses); or 4-4-4 with 1-3 separator characters (whitespace incl. NBSP and every Zs, dashes, dot, slash, underscore, Cf format characters) in any mix, a single comma, or one table separator `|`, `:` or `*` with any whitespace around it (`2345 | 6789 | 0124`; lead decision 2026-11-08 extending D52, DPA-03; `x` and parentheses are not separators, and a colon never joins clock times). Over-masking is accepted, under-masking is not (D52, docs/08 PRV-015). The AI stream masker holds back every character that may continue such a number (DPA-02). Gaps, separators and digits are disjoint classes, so adversarial input is scanned in linear time (tested).

## 9. Secrets management

- All secrets (DB credentials, API keys, the sign-in secret, signing keys) in AWS Secrets Manager; fetched at startup via the task role; never in images, repos, CI logs or `.env` files committed to git.
- DB credentials rotated ≤ 90 days (managed rotation); API keys rotated ≤ 180 days or on staff/device change.
- Separate secrets per environment; staging never holds production keys.
- `gitleaks` in pre-commit and CI; GitHub secret scanning with push protection enabled.
- Product runtime authenticates to AI providers with **service identities** only: Vertex AI through AWS -> Google workload identity federation (no stored secret; restricted to the API/worker task roles and dedicated host roles) or a service-account key in Secrets Manager rotated ≤ 90 days; organization API keys for a fallback provider. A person's Google login (`authorized_user`), consumer accounts, Gemini Developer API keys and developers' personal/consumer AI subscriptions are never used for product traffic; the settings guard refuses them at start-up (ADR-0033, invariant 10).

## 10. Input, file and output security

- **Validation:** Pydantic schemas with strict types, lengths and enums on every input; unknown fields rejected (prevents mass assignment).
- **Output shaping:** response models are explicit allowlists of fields (prevents excessive data exposure); C3 fields only in responses for permitted callers.
- **Files:** magic-byte type allowlist; size and page limits; AV scan before processing; parsing in worker containers with minimal IAM; uploads via presigned POST with content-length-range and content-type constraints; downloads via presigned GET ≤ 5 min with `Content-Disposition: attachment` and `X-Content-Type-Options: nosniff` (the one `inline` exception: the cited page of an Ask source, D73, only for PDF, JPEG and PNG, enforced in `ObjectStore.presigned_get`).
- **Browser uploads and CORS:** the browser posts the file straight to the presigned POST URL; the BFF never carries file bodies. In staging/prod the API presigns with virtual-hosted, regional addressing (pinned in `documents/storage.py`, asserted by `tests/documents/test_storage_origin.py`), so every presigned POST and GET uses the files origin `https://<files-bucket>.s3.ap-south-1.amazonaws.com` (never the legacy global host, which redirects and breaks a cross-origin POST; bucket names therefore contain no dots). Only the files bucket has a CORS configuration (Terraform `s3_bucket` `cors_rules`), with one rule: `POST` from the app origin(s) only (shared tier `https://<app_domain>`, not the admin domain; dedicated tier `https://<public_host>` plus `https://<custom_domain>` when set), allowed header `content-type`, nothing exposed, preflight cache 1 h. Origins are validated as exact https origins (no path, no wildcard). `GET` is not allowed cross-origin because previews load with `<img>` and downloads are navigations, neither of which uses CORS; the audit, logs and artifacts buckets have no CORS at all.
- **Spreadsheets:** formulas never evaluated; exported cells beginning with `= + - @` are prefixed to prevent CSV/formula injection.
- **PDF rendering:** templates auto-escape; Chromium runs sandboxed with network disabled except for local assets.
- **Rich text:** none in core; if added later, sanitize server-side with an allowlist.

## 11. Web and API security

**Headers (set by web and API):**
```
Strict-Transport-Security: max-age=63072000; includeSubDomains; preload
Content-Security-Policy: default-src 'self'; script-src 'self' 'nonce-{n}' 'strict-dynamic'; style-src 'self';
  img-src 'self' data: blob: https://{files-domain}; connect-src 'self' https://{files-domain}; font-src 'self'; object-src 'none';
  base-uri 'none'; frame-ancestors 'none'; form-action 'self'; upgrade-insecure-requests
X-Content-Type-Options: nosniff
Referrer-Policy: strict-origin-when-cross-origin
Permissions-Policy: camera=(self), microphone=(), geolocation=(), payment=()
Cross-Origin-Opener-Policy: same-origin
Cross-Origin-Resource-Policy: same-origin
```
(`camera=(self)` allows photographing register pages from a phone browser. The files domain is in `connect-src` so the browser can send presigned-POST uploads straight to storage (§10); it is added only when configured, as an https origin without path or wildcard (under `next dev` only, a plain-http loopback origin such as the local SeaweedFS `http://localhost:8333` is accepted too; production never accepts http). The web app reads it from `FILES_ORIGIN`; in staging/prod that is the files bucket's regional origin `https://<files-bucket>.s3.ap-south-1.amazonaws.com` (the same origin the API presigns with and the bucket's CORS rule serves, §10), set by Terraform on the shared-tier web task and derived from `SOS_S3_BUCKET_FILES` and `AWS_REGION` in `deploy/dedicated/compose.yaml`. The correction memo, served through the BFF, keeps the API's own policy only when every directive allows nothing but `'none'` or hash-pinned blocks.)

**OWASP API Security Top 10 mapping**

| Risk | Control |
|---|---|
| API1 Broken object level authorization | Scoped repositories, UUIDs, 404 on out-of-scope, BOLA tests |
| API2 Broken authentication | Own sign-in behind the BFF (§5.1, ADR-0080): Argon2id, MFA, short tokens, refresh rotation, throttling |
| API3 Broken object property level authorization | Explicit request/response schemas; C3 gating |
| API4 Unrestricted resource consumption | Layered rate limits (per IP, person, school, operator and per route; GCRA in Valkey; 09 §2.7), WAF rate rules, pagination caps, file/page limits, AI budgets, statement timeouts |
| API5 Broken function level authorization | `require()` on every route, route-enumeration test |
| API6 Unrestricted access to sensitive business flows | Step-up MFA and throttles on exports, approvals, role changes |
| API7 SSRF | No user-supplied URL fetching in core; egress allowlist |
| API8 Security misconfiguration | IaC with policy checks, security headers, no debug in prod, CIS-aligned images |
| API9 Improper inventory management | Single versioned OpenAPI, no undocumented endpoints, staging isolated |
| API10 Unsafe consumption of APIs | Validate third-party responses, timeouts, circuit breakers, treat LLM output as untrusted |

**Logging and URLs (SEC-008, CLAUDE.md invariant 5).** Our own logs are structured and allowlisted: the API access log records the route template (`GET /api/v1/students/{student_id}`), never the concrete path or query string (uvicorn's access log is off), and the BFF logs only event names, codes, statuses, methods and request IDs. The edge is different:

- **Shared tier:** the ALB access log (S3, prefix `alb/`) records the full request line, query string included, for every request, and cannot filter or redact parameters. WAF logs redact `Authorization`, `Cookie`, `X-Service-Token` and the whole query string (`infra/terraform/modules/alb_waf`).
- **Dedicated tier:** Caddy logs JSON with `request>uri` through a `query` filter that replaces the values of `code`, `state`, `token` and `ticket` (credentials) and of `query`, `q`, `admission_no`, `name`, `phone`, `email`, `dob` and `address` with `REDACTED`, and deletes the `Authorization`, `Cookie` and `Set-Cookie` headers (`deploy/dedicated/Caddyfile`). This is defense in depth, not permission.

Therefore: **No personal data in URLs.** Names (student, parent, staff), phone numbers, emails, dates of birth, addresses, admission numbers, Aadhaar-like input and free-text searches never go in a path or query string: the shared-tier ALB access logs record every full request URL in S3 and cannot filter parameters, and proxies and browsers keep URLs too. Searches and filters that can carry such values use `POST …/search` with a JSON body (e.g. `POST /api/v1/students/search`); query strings carry only IDs, codes, enums, record dates, cursors and page sizes. `apps/api/tests/security/test_no_pii_in_urls.py` fails on a new tenant query parameter that looks like personal data or free text (SEC-008). `GET /api/v1/students?query=&admission_no=` still works for old clients but is deprecated (OpenAPI `deprecated`, `Deprecation` and `Link: rel="successor-version"` headers); the web app uses `POST /api/v1/students/search`.

**Other:** CORS disabled for API (BFF same-origin); request size limits; idempotency keys on POSTs that create resources; `statement_timeout` 5 s for API transactions (longer for workers); problem+json errors without stack traces; 404 (not 403) when revealing existence would leak information.

### 11.1 Anti-automation and failed sign-in monitoring (ASVS 2.2.1, 11.1.4; audit 2026-10-05 P2-07)

- **Edge (shared tier):** WAF rate-based rules per IP: all traffic, `/bff/auth/*`, the machine paths (`/api/v1/fleet/`, `/api/v1/edge/`) and, since R2-4, the public surface (`/p/` and `/v/` 300 per 5 minutes, `/api/v1/webhooks/` 2,000 per 5 minutes because Razorpay and Meta send every school's events from shared addresses; variables in docs/10 §5); they answer 429 with `Retry-After`. Dedicated hosts have no WAF and Caddy has no built-in rate limiter (only the third-party `caddy-ratelimit` plugin), so they rely on the application limits below.
- **BFF:** per-IP limit on every credential post (sign-in, codes, new passwords, links, step-up, "Your account") and on support starts and callbacks; wrong passwords, codes and links count per IP with exponential backoff, and wrong step-ups also per person; Valkey down falls back to a per-process limiter. Before there is a session a credential post must show `Origin` or `Sec-Fetch-Site` of this site (login CSRF, FR-ACC-031).
- **API:** per IP (before authentication), per person, per school, per operator and per route, weighted for writes; credential and sign-in paths fail closed (09 §2.7). The client IP comes from `X-Forwarded-For` only from `SOS_TRUSTED_PROXIES`.
- **Soft lockout, then a per-account one (FR-IAM-015, ADR-0075):** failures are counted per IP and per person + IP, with an exponential delay capped at 15 minutes (ASVS 2.2.1), and since F11 also per person from any address (10 free, then 60 s doubling to 30 minutes; API `auth_failures.subject`, BFF `accountFailures`). Since ADR-0080 a wrong password counts too; these waits always end by themselves (the rule of 100 failures in a row is not a wait and does not: §5.1), and an address the person signed in from before is not refused by the wait that other addresses start, so an outsider cannot keep somebody out of their own office. Nor can somebody on the office's own network by typing wrong names: who signed in from there before, with no wrong password of their own in the last hour, passes the address's wait 5 times in 15 minutes (FR-ACC-076). The price: while the address waits, somebody on that network can learn once per name and hour whether it signed in from there in the last 30 days. Nothing can be learned from anywhere else, and the same reads are made for every name. They can still make one colleague wait by typing that colleague's real name with a wrong password, or use up the address's number of requests (300 in 5 minutes at the BFF, 150 at the WAF); that is a person in the building, and the log names the address. The refusal that starts a lockout is audited `auth.login.locked` in the school's chain with the denial (same transaction) and alarmed (`security.auth.locked`, `auth_account_locked`); `POST /users/{id}/sign-in-unlock` (`user.manage`, step-up) clears it, audited `auth.login.unlocked`. In front of all that, WAF on the shared tier answers 429 after 150 sign-in posts in 5 minutes from one address (`rate-limit-sign-in`, FR-ACC-054), and its two body-inspecting rule groups skip `/bff/auth/`: a match would refuse a good password and write a piece of it into the WAF log. A dedicated host has no limiter at its edge; the BFF and the API are the cap there.
- **Monitoring:** `security.rate_limited`, `security.auth.failed`, `security.auth.locked`, `security.rate_limit.unavailable` (API) and `signin_failed`, `step_up_failed`, `auth_rate_limited`, `auth_account_locked` (BFF; `account_hash` is a keyed hash of issuer + subject) carry IDs and `ip_hash` (keyed HMAC of the address) only. CloudWatch metric filters turn them into `SchoolOS/Security/<env>` metrics with alarms (docs/10 §12); the event names are pinned by `tests/deploy/test_security_log_events.py`.

### 11.2 Public endpoints and webhooks (R2, built in R2-0..R2-3H; ADR-0042, ADR-0043, ADR-0045, ADR-0046, ADR-0047)

**Razorpay webhook as built (R2-2D, 2026-10-18).** `POST /api/v1/webhooks/razorpay/{route}`: the route value is a 24-character `razorpay_route` handle made at connect (unknown, revoked or disconnected: 404 before any secret is read); the verifier reads the school's current and, for 7 days after a rotation, previous secret in that school's own `tenant_session`; `X-Razorpay-Signature` must be 64 hex characters equal (constant time) to HMAC-SHA256 of the raw body (anything else 401 without detail, logged as `security.webhook.rejected` with a reason code); `x-razorpay-event-id` is required; body ≤ 256 KB (413 before verification); the event is stored minimised and encrypted, then 200; a duplicate event id is 200 without effect. Nothing on the webhook path creates a receipt: the worker re-fetches the payment and its order from Razorpay with the school's credentials first (T28), and a receipt is unique per provider payment and per link (T29). Secrets (SEC-035) are wrapped bound to the connection row, shown once (connect, rotate) with `Cache-Control: no-store` and kept out of the idempotency store, exports, audit summaries and logs.

R2 adds the first internet-facing routes that take no staff session: parent link pages (`/p/*`), certificate verification (`/v/*`), and provider webhooks (`/api/v1/webhooks/razorpay/{route}`, `/api/v1/webhooks/meta`).

**Topology.** Parent pages: browser → `SOS_PUBLIC_BASE_URL` (for example `my.schoolos.in`); certificate verification: browser → `SOS_VERIFY_BASE_URL` (a separate `verify.` host, D29); both separate origins from the staff app with no staff cookies → web `(public)` route group → BFF → API `/api/v1/public/*` with the service token and no user token. Webhooks: provider → ALB path rule `/api/v1/webhooks/*` → API directly (like `/api/v1/fleet/*`); the BFF refuses `/api/v1/webhooks/*`. On a dedicated host the same paths live on the school's host; Meta webhooks are not offered there in R2 (ADR-0043 decision 12).

**Threats and controls**

| Threat | Control |
|---|---|
| Guessing parent tokens or verification codes | 256-bit parent tokens and 80-bit certificate codes from the OS CSPRNG; only SHA-256 stored; per-IP failed-lookup budget 20 per 10 minutes, fail closed (docs/09 §2.7 `public_lookup_fail`); global alarm on failed lookups; WAF rate rule on `/p/` and `/v/` |
| Enumerating schools or students | No school id, code or name in any public URL; one resolver (ADR-0047) that returns only a school id and handle id; identical 404 body for unknown, expired, revoked and suspended; no search by serial, name or date of birth; pages show only the handle's own target |
| Token leakage (logs, referrers, history, forwarding) | Token only in the path, exchanged for a `__Host-` cookie and redirected (303) to a token-free URL; `Referrer-Policy: no-referrer`; `Cache-Control: private, no-store`; `noindex`; short lifetimes and revocation (ADR-0046); minimal page content; the shared ALB log line with the token is accepted (restricted bucket, 13 months, expiring token) |
| Forged or replayed webhooks | Razorpay: per-school secret, hex HMAC-SHA256 of the raw body (`X-Razorpay-Signature`), event id dedupe; Meta: app secret, `X-Hub-Signature-256` over the raw body, dedupe per event key; constant-time compare; body limits (256 KB / 3 MB); events stored before 200; processing re-reads payments from the provider API before any receipt (a forged "paid" event alone can never create a receipt) |
| Webhook routed to the wrong school | Razorpay route handle per school (random, revocable); Meta WABA id handle; processing re-checks that the payment's account id or WABA id equals the school's connection |
| Secret theft (per-school provider tokens) | Wrapped with the school's key wrapper bound to the row (`wrap_bound`, KMS encryption context `{tenant_id, resource}`); never returned by an API, exported, logged or readable by `sos_readonly`; rotation and revocation (FR-PAY-012..014, FR-MSG-002); platform secrets (Meta app secret, Razorpay partner client secret, verify token) only in Secrets Manager |
| Cross-site attacks on the public origin | Own origin, strict CSP (`default-src 'self'`, no third-party scripts; Meta's SDK only on the staff WhatsApp settings route; Razorpay only as a navigation target), `frame-ancestors 'none'`, no state-changing GET except the "Pay online" POST with a CSRF token bound to the parent cookie |
| Abuse of "Pay online" to spam links | 5 new intents per token per day; intents reused while valid; links carry no personal data |
| Denial of service on public routes | Per-IP layer before any database work, resolver is one indexed lookup, pages cached nowhere but rendered cheaply; WAF rules (shared tier) |
| Opt-in fraud (someone opts in another parent's number) | Join code is single-use and accepted only from the guardian's own number (blind-index match); `in_person` opt-ins name the recorder; STOP always wins |

**As built in R2-0 (2026-10-17).** Guards carry the pseudo-permissions `public.handle`, `public.webhook`, `public.meta_verify` (not in the catalog, not grantable) and are pinned to `app/public/public_routes.yaml` by `tests/security/test_route_enumeration.py` (unlisted, misplaced and unguarded public routes fail; synthetic-app self-tests). `require_public_handle` refuses a user token and a missing service token (401), checks room in `public_lookup_fail` before any lookup (`ratelimit.ensure_room`: a used-up budget refuses even a valid key, so it cannot be used as an oracle), charges the failure (cost 2) after a miss and `public_token` per handle after a hit; every dead key gets the same 404 body (no `detail`). The webhook guard looks up the provider's registered verifier (404 while none), enforces the provider's body limit (413), answers 401 without detail for a bad signature and 404 for an unknown route, charges `webhook_route` per route handle and marks replayed event ids `duplicate` (Valkey `SET NX`, 72 h; Valkey down = 503). The parent cookie carries the token itself (`__Host-sos_parent`, HttpOnly, Secure, SameSite=Lax); the BFF sends it to the API in `X-SOS-Public-Token`, never in a URL. Unlinking a guardian or changing their phone revokes their open parent links. Tests in `apps/api/tests/public/` and `tests/security/`.

**As built in R2-1A (2026-10-17; ADR-0045).** Certificate verification codes are 80 random bits (Crockford base32, `secrets.randbits`), never derived from the serial, student or school; only their SHA-256 is the `cert_verify` handle key; the printed code is kept in `sis.certificate_verifications` (not readable by `sos_readonly`) and never written to audit summaries or logs (`tests/certificates/test_verification.py::test_SEC_037_codes_never_reach_the_logs`). `GET /api/v1/public/certificates/{code}` is pinned in `public_routes.yaml` with `require_public_handle("cert_verify")`; every lookup first spends `cert_verify_ip` (20 / 600 s per IP, fail closed, before the resolve: a used-up budget answers 429 for any code), misses also spend `public_lookup_fail`; unknown, mistyped, withdrawn and malformed codes get the same 404 body; the route re-reads handle, code and certificate under RLS and returns only the frozen printed content (none for a cancelled certificate or a copy of a cancelled original). Withdrawing a code (`certificate.approve`ᴿ, `If-Match`) revokes its handle in the same transaction. The web serves `/v` only on `VERIFY_BASE_URL` (the proxy answers 404 for `/v` on the staff and parent hosts and for staff or parent paths on the verification host, except a dedicated host where the parent and verification origins are the school's own) with the public CSP and no-leak headers; the code box posts to `/v/check`, which only normalises and redirects (303) to `/v/{code}`. Printing religion and caste (`print_restricted_tc_fields`) is a per-school exception to FR-CERT-009 for the TC only, changed with `tenant.settings.manage`ᴿ and audited with the field keys; the values are never logged.

**As built in R2-1C (2026-10-17).** `require_webhook_signature("meta")` uses `app.messaging.webhook.MetaWebhookVerifier`, registered by the API factory: `X-Hub-Signature-256` `sha256=` + HMAC-SHA256 of the raw body with `SOS_META_APP_SECRET` (read per call; unset, or messaging off on the deployment = every delivery 404 like an unmounted route, before any signature check: FR-DED-017, wave F14), constant-time compare, `object = whatsapp_business_account` required, each `entry[].id` resolved through the `meta_waba` handle (unknown ones dropped and counted). The API's body-size middleware allows `/api/v1/webhooks/meta` up to Meta's 3 MB (`app/public/config.yaml`), other routes keep 1 MiB. Events are re-checked under RLS against the school's live account and its handle before they are stored. Meta's SDK is loaded only on `/settings/whatsapp`, whose CSP adds `connect.facebook.net` (script), `www/web.facebook.com` (frames) and `graph.facebook.com` (connect) and whose `Cross-Origin-Opener-Policy` is `same-origin-allow-popups` (the sign-up window posts back to the opener); every other page is unchanged. Tests: `apps/api/tests/messaging/test_webhook.py` (valid, invalid, missing, tampered, other school's WABA, unknown WABA, replay, fake verifier, 3 MB limit, challenge), `test_api.py` (log capture: no phone, token, app secret or message text).

**As built in R2-3H (2026-10-18; ADR-0046).** Page content is assembled in `app/public/pages.py` from other modules' services only, inside the link's school's `tenant_session`; each response is an explicit allowlist and the tests assert that no phone, address, date of birth, Aadhaar, guardian, student, account, tenant or handle id appears anywhere in it. A handle opens its page only for its pinned target type (`PARENT_TARGET_TYPES`) and, for receipt, dues and opt-in, while its guardian is still linked to the child (BOLA across guardians); a target of another school is invisible under RLS; all of these are the uniform 404 body. The two posts (`/p/pay`, `/p/optin`) are plain HTML forms: the BFF accepts them only with the parent cookie (SameSite=Lax), an HMAC CSRF token bound to the cookie's token (key derived from the service-token key) and an Origin equal to the public origin (else `Sec-Fetch-Site: same-origin`); the public CSP's `form-action` adds only `https://rzp.io`, `https://razorpay.com` and their subdomains on the parent pages (not on `/v`), and both the API (`pay_redirect_hosts`) and the BFF refuse any other redirect target. `public_pay` is charged only for a new payment link (a reused one is free), so retries never lock a parent out. Log lines carry no key, name, amount or URL.

**Penetration-test scope (NFR-SEC-007, SEC-036).** The external test of this surface, the BFF, the operator console, the dedicated tier, the edge agent and sign-in is scoped in [`docs/security/pen-test-scope-r2.md`](security/pen-test-scope-r2.md) (areas, objectives, out of scope, rules of engagement, test accounts). It runs on staging with synthetic data before the first school uses the public surface.

Tests (planned 2026-10-14, `apps/api/tests/security/`; built across R2-0..R2-3H and the R2-3I hardening suites, docs/14 R2-3I status): route enumeration with the new guards and allowlist; uniform 404 shape and timing band for unknown/expired/revoked handles; rate-limit behaviour; signature tests (valid, invalid, wrong school's secret, rotated secret, replayed event id, oversized body); resolver catalog and isolation tests; no token in any log line (log capture test); public responses are field allowlists (snapshot tests).

### 11.3 Public disclosure page (R3; ADR-0051; built R3-1C)

**As built (R3-1C, `wip/r3-disclosure`, migration `0065_disclosure`, 2026-10-21).** The two routes live in `app/disclosure/api.py` (`public_router`, like certificate verification) and are in `tests/public/test_surface_security.py` (uniform 404 for unknown, malformed, revoked, other-kind, unpublished and suspended-school keys; failure budget; service token only; headers). The snapshot allowlist, small-count suppression, withdrawn and suspended cases are in `tests/disclosure/test_api.py`. The route is in the penetration-test scope since R3-2F (2026-11-01; [`docs/security/pen-test-scope-r2.md`](security/pen-test-scope-r2.md) §2.1 and §3, NFR-SEC-008); the test itself is not yet scheduled.

The Appendix IX page adds one read-only public route family on the parent origin (TB12): `GET /api/v1/public/disclosure/{key}` and `/documents/{n}`, through the BFF with the service token and no user token, guarded by `require_public_handle("school_disclosure")`.

| Threat | Control |
|---|---|
| Student data published by mistake | The format has no student item; counts below 10 suppressed; derived values only from school-level services; the publisher confirms the documents hold no student data (step-up, audited); snapshot allowlist test (SEC-050) |
| Live data leaking through the page | The page reads only the frozen snapshot, never live tables; documents only by version ids recorded in the snapshot |
| Enumerating SchoolOS schools | Opaque 128-bit key; no school code in the URL; uniform 404 for unknown, revoked, withdrawn and suspended; `noindex`; `public_lookup_fail` budget |
| Document links reused or shared widely | Presigned ≤ 5 minutes, only from the page; the documents are published by the school's choice (C0) |
| Defacement through inputs | Inputs are plain text rendered escaped; links must be https; no HTML or Markdown accepted; the downloadable HTML file has no scripts |

Tests (built in R3-1C): the route in the public-surface suite (`tests/public/test_surface_security.py` picks it up from `public_routes.yaml`), snapshot field-allowlist test, small-count suppression test, withdrawn and suspended cases, headers. Open: the penetration test itself (scope above) before the first CBSE school publishes.

## 12. LLM application security (OWASP Top 10 for LLM Applications, 2025)

| Risk | Controls in SchoolOS |
|---|---|
| LLM01 Prompt injection | System prompt states tool content is data; documents can't trigger tools with side effects (all tools read-only, no network); output limited to text + internal citations; injection red-team set is a hard eval gate |
| LLM02 Sensitive information disclosure | Filter-before-rank; tools under user scope; C3 minimization; no Aadhaar anywhere (masked before any provider call; images only after redaction); Vertex AI ZDR set-up verified before sending; logs store encrypted Q/A only |
| LLM03 Supply chain | Providers behind gateway/interfaces; provider and model per role pinned in config (`models.yaml`); plain REST to Vertex AI (no provider SDK in the request path; `google-auth` only for tokens); dependency scanning |
| LLM04 Data and model poisoning | No model training/fine-tuning on school data; knowledge base changes are authenticated, versioned and audited; verified answers require authorized approval |
| LLM05 Improper output handling | Output rendered as restricted markdown; no HTML; citations validated; AI output never executed or used in SQL |
| LLM06 Excessive agency | Read-only whitelisted tools; max tool rounds; writes only through human-confirmed endpoints |
| LLM07 System prompt leakage | System prompt contains no secrets or other tenants' data; treat as public |
| LLM08 Vector and embedding weaknesses | Per-tenant filters and RLS on chunks; embedding cache per tenant; ACL copies updated on change; no cross-tenant similarity search |
| LLM09 Misinformation | Grounding + citations + "not found" behaviour; `[n]` passage markers mapped server-side to this request's passages, dropped when the passage lacks the statement's numbers (ADR-0033); faithfulness and correctness gates; "as of" dates; verified answers |
| LLM10 Unbounded consumption | Rate limits, token caps per request, per-tenant budgets, anomaly alerts |

## 13. Infrastructure security (AWS)

- **Accounts:** AWS Organizations with separate `prod` and `staging` accounts (plus `log-archive`/`security` from Stage 1). Humans use IAM Identity Center with MFA; no IAM users with long-lived keys.
- **Guardrails:** SCPs deny actions outside ap-south-1/ap-south-2 (except global services), deny disabling CloudTrail/GuardDuty/Config, deny public S3.
- **Network:** RDS and ElastiCache for Valkey in private data subnets with no internet route; security groups allow only app tasks; Valkey has one ACL/RBAC user per service and the BFF reaches only its own keys (10 §5.3, P2-06); S3/KMS/Secrets Manager/ECR via VPC endpoints where cost-justified; egress allowlist to required third-party domains (via proxy or firewall rules at Stage 1).
- **Access to hosts/DB:** no SSH; SSM Session Manager with logging; DB admin access only through a break-glass role with approval and session recording.
- **Detection (SEC-023):** Terraform `modules/security_baseline` in the staging and prod accounts (never local/ci; 10 §5.1). Stage 0: a multi-region **account** trail per workload account (management events read and write, S3 object-level events on the files and audit-archive buckets and, in prod, every dedicated host's `sos-ded-*` buckets), log file validation, SSE-KMS with its own rotating CMK, delivered to a dedicated bucket in ap-south-1 with **S3 Object Lock** (prod COMPLIANCE, 400 days; staging GOVERNANCE, 180 days; never below the CERT-In 180 days in India) and a bucket policy that denies deletes and governance bypass to every principal; GuardDuty (S3 Protection everywhere, Malware Protection for EC2/EBS and RDS/Lambda protection in ap-south-1), AWS Config (all resource types, managed rules for CloudTrail, encryption, public access, root MFA) and Security Hub (AWS Foundational Security Best Practices + CIS AWS Foundations v3.0.0) in **ap-south-1 and ap-south-2**, with ap-south-2 aggregated into ap-south-1; account-level S3 Block Public Access and EBS default encryption. Stage 1: an organization trail to the `log-archive` account and GuardDuty/Security Hub delegated administration in the `security` account replace the per-account trail (10 §2). Also: WAF logs, VPC flow logs (all traffic, 10-minute aggregation; audit 2026-10-05), and an S3 gateway endpoint policy that reaches only this account's buckets plus read-only AWS-owned buckets (ECR layers, dnf repositories, agents).
- **Detection alerts:** EventBridge in ap-south-1 → KMS-encrypted SNS topic `sos-<env>-security-alerts` → on-call (11 §6): GuardDuty findings with severity ≥ 7 from either region (P1 security, runbook R5, which starts the CERT-In 6-hour clock when the incident is reportable), new CRITICAL Security Hub findings (HIGH added after the first-run triage, owner decision 2026-09-27), any API call that stops or blinds CloudTrail, GuardDuty (including suppression filters and trusted IP lists), Config or Security Hub, disables or schedules deletion of a KMS key, or changes account S3 Block Public Access, and any policy, lifecycle, lock, logging or encryption change on the two log buckets. Delivery is email for the pilot, with a documented upgrade to paging on the same topic (10 §5.1). Not covered yet: root console sign-in and IAM API calls reach EventBridge only in us-east-1 (CloudTrail still records them; SCPs deny root use; see 10 §5.1). The management account's own trail is a manual step until Stage 1 (10 §5.1).
- **Evidence preservation (11 §7.3):** CloudTrail files cannot be altered or deleted before their retain-until date and their digest files prove integrity (`aws cloudtrail validate-logs`). During an incident, place an S3 Legal Hold on the relevant objects (the log-bucket tampering alert fires on it; expected) and copy what the investigation needs; exports stay in India.
- **CI/CD access:** GitHub Actions assumes deploy roles via OIDC with branch/environment conditions; production deploy requires manual approval.
- **Containers:** minimal base images, non-root user, read-only root filesystem, no privileged mode, resource limits, image scanning before deploy.
- **Dedicated hosts (SEC-030):** CIS-aligned OS baseline, IMDSv2 only, encrypted EBS, no SSH (SSM Session Manager with logging), only 80/443 inbound, Postgres and Valkey bound to internal container networks (web not on the database network), automatic security updates with a monthly reboot window, clock sync to Amazon Time Sync, logs shipped to CloudWatch in ap-south-1 (400 days), images pulled by digest, own KMS key and buckets (10 §15).

## 14. Supply chain security

- Lockfiles with hashes (Python via `uv`/pip-tools, npm lockfile); Renovate/Dependabot updates weekly; auto-merge only for patch updates passing CI.
- Scans: `pip-audit`, `npm audit`/OSV-Scanner, Trivy (images, IaC), Semgrep (SAST), `gitleaks`.
- npm install scripts are disabled (`.npmrc` `ignore-scripts=true`) and registry signatures are checked with `npm audit signatures`; dependencies that need an install-time native build or download are avoided (docs/13 §9).
- SBOM generated per build (Syft) and stored with the release; images tagged by commit SHA and optionally signed (cosign).
- GitHub Actions pinned to commit SHAs; `GITHUB_TOKEN` least privilege; protected `main` with required checks; CODEOWNERS on `apps/api/app/{core,authz,audit,platform}/` (which includes the permission and billing YAML), `knowledge/gateway/`, migrations, `apps/api/tests/security/` (incl. `rls_allowlist.yaml`), `infra/`, `deploy/`, `.github/`, `.semgrep/`, `.importlinter`, `Makefile`, `CLAUDE.md` and `SECURITY.md` (owner handle is a placeholder until branch protection is configured).
- Licence policy: permissive licences preferred; no AGPL/SSPL in core runtime without an ADR. Local/CI service images follow the same rule (ADR-0014: SeaweedFS, Valkey).

## 15. Security monitoring, vulnerability management, testing

**Security events alerted:** logging or detection switched off or blinded (CloudTrail, GuardDuty, Config, Security Hub, KMS key disable/deletion, account Block Public Access, log-bucket policy or lock changes); new CRITICAL Security Hub findings; repeated login failures / lockouts; MFA reset or disable; privileged role grants; bulk exports; tenant data export; break-glass requests and use; RLS violation errors or tenant-context-missing errors; unusual AI query volume per user; WAF blocks spike; GuardDuty high findings; secrets access anomalies; operator role changes and new operators; `permission denied` on tenant tables from the platform path; platform audit chain failures; heartbeat signature failures; offboarding approvals; tenant suspensions.

**Vulnerability SLAs:** critical ≤ 7 days, high ≤ 30 days, medium ≤ 90 days; exceptions recorded with compensating controls.

**Testing:** authz matrix and BOLA tests (CI), cross-tenant suite (CI), ZAP baseline against staging (nightly), dependency/SAST/IaC scans (CI), RAG leakage/injection evals (CI), external penetration test before first paid go-live and annually (consider a CERT-In empanelled auditor for credibility with schools; the R2 public surface is tested before the first school uses it, scope in [`docs/security/pen-test-scope-r2.md`](security/pen-test-scope-r2.md), NFR-SEC-007; the same engagement covers the R3 disclosure route before the first CBSE school publishes, NFR-SEC-008), restore and incident drills quarterly.

**Disclosure:** `SECURITY.md` defines how researchers report issues and response timelines.

## 16. Security controls checklist (with milestones)

Evidence per control (status, tests, Terraform, what the live account must show) is in [`docs/security/controls-evidence.md`](security/controls-evidence.md). Its "Pilot-gate verification" table splits each pilot-gate control (SEC-001..017, 021..024, 026..029) into parts and gives each part's asserting test and verdict (wave F16-3, 2026-11-23). `apps/api/tests/security/test_controls_evidence.py` keeps both tables in step with this list and with the tests.

| ID | Control | Milestone |
|---|---|---|
| SEC-001 | RLS ENABLE+FORCE on all tenant tables + catalog test | M0 |
| SEC-002 | App DB role without BYPASSRLS; migrator role separate | M0 |
| SEC-003 | `require()` (or `require_any()` for reads shared by several permissions) on every route + route-enumeration test | M0 |
| SEC-004 | Our own sign-in through the BFF (ADR-0080); HttpOnly session cookie; CSRF tokens | M0 |
| SEC-005 | MFA enforced for privileged roles; step-up for sensitive actions | M0 |
| SEC-006 | Idle/absolute session timeouts; session revocation | M0 |
| SEC-007 | Hash-chained append-only audit + daily verification | M0 |
| SEC-008 | Structured logging with redaction; log tests | M0 |
| SEC-009 | Secrets Manager; gitleaks; push protection | M0 |
| SEC-010 | Security headers + CSP | M0 |
| SEC-011 | KMS encryption for RDS/S3/Valkey/backups | M0 |
| SEC-012 | Per-tenant DEKs; C3 field encryption | M1 |
| SEC-013 | Aadhaar input rejection + Verhoeff redaction in pipelines | M1 |
| SEC-014 | Maker-checker with DB constraint | M1 |
| SEC-015 | Scoped repositories + BOLA tests per resource | M1 |
| SEC-016 | File upload controls (allowlist, AV, presigned, limits) | M1 |
| SEC-017 | Formula-injection-safe spreadsheet exports | M1 |
| SEC-018 | Retrieval ACL filters + leakage eval hard gate | M2 |
| SEC-019 | Prompt-injection red-team set as hard gate | M2 |
| SEC-020 | Read-only AI tools; max tool rounds; token/budget limits | M2 |
| SEC-021 | Break-glass workflow visible to school | M1 |
| SEC-022 | WAF managed + rate rules | Pilot gate |
| SEC-023 | GuardDuty, CloudTrail (Object Lock), Config, Security Hub (`infra/terraform/modules/security_baseline`, `security_detection`; staging + prod; 10 §5.1) | Pilot gate |
| SEC-024 | Restore drill passed; incident runbook rehearsed | Pilot gate |
| SEC-025 | External penetration test; findings fixed per SLA | Before paid go-live |
| SEC-026 | Platform privilege separation: `sos_platform` has no privileges on tenant tables; `sos_app`/`sos_readonly` none on `platform` (except flags SELECT); definer functions pinned, owned by `sos_definer` (NOBYPASSRLS), `definer_access` only on listed tables; catalog tests | M0 |
| SEC-027 | Operator identity: separate operator accounts and issuer (ADR-0080), MFA for every operator, step-up ≤ 5 min for ᴿ platform permissions, separate session and host | M0 |
| SEC-028 | Heartbeat authentication: per-deployment HMAC-SHA256 keys (KMS-wrapped, rotatable), ±5 min timestamp window, nonce replay cache, strict schema without personal data, rate limit; the answer signed with the same key and verified by the host (ADR-0058, W3-05, 2026-11-08) | M0 |
| SEC-029 | Two-person rule for tenant offboarding (M0) and emergency break-glass (M1), enforced in service and DB | M0 / M1 |
| SEC-030 | Dedicated host hardening baseline (§13), patching SLAs, off-host encrypted backups, restore test before go-live | Before first dedicated-tier school |
| SEC-034 | (R2; Meta built in R2-1C, Razorpay built in R2-2D 2026-10-18, §11.2) Webhook authentication: per-school Razorpay secrets and the Meta app secret, HMAC-SHA256 over the raw body in constant time, body limits, event-id dedupe, store-before-acknowledge, provider re-fetch before money is recorded; signature and replay tests | R2 wave 1-2 |
| SEC-035 | (R2; built for Meta in R2-1C and Razorpay in R2-2D: `fin.payment_connections`, refresh, rotation and revocation jobs) Per-school provider secrets (Razorpay OAuth tokens or keys, webhook secrets, Meta business token, number PIN) wrapped bound to their row; never returned, exported or logged; refresh, rotation and revocation jobs; platform secrets in Secrets Manager | R2 wave 1-2 |
| SEC-036 | (R2; built in R2-0, R2-1A and R2-3H, hardening suite R2-3I 2026-10-21, WAF rate rules on `/p/`, `/v/` and `/api/v1/webhooks/` in `infra/terraform/modules/alb_waf` R2-4 2026-10-21 (not yet applied or validated with Terraform); open: the penetration test, scope in [`docs/security/pen-test-scope-r2.md`](security/pen-test-scope-r2.md)) Public surface: separate origin, strict CSP, no staff cookies, BFF service token, uniform 404, `no-referrer`, `no-store`, `noindex`, per-IP and per-handle rate limits, WAF rules on `/p/` and `/v/`; penetration test before first use (NFR-SEC-007) | R2 wave 0-3 |
| SEC-037 | (R2; built in R2-0, R2-3G and R2-3H; revocation on notice withdrawal built 2026-10-21, R2-3J, `tests/public/test_notice_withdrawal.py`) Parent link tokens: 256-bit random, SHA-256 only stored, per guardian, expiry, automatic and manual revocation, exchange-and-redirect to a cookie, minimal content | R2 wave 0, 3 |
| SEC-038 | (R2; built in R2-1B, 2026-10-18, with online refunds in R2-2D) Financial integrity: append-only ledger, frozen receipts, gap-free receipt and refund series, maker-checker with DB `CHECK` on concessions, adjustments, cancellations and refunds, step-up on approvals, daily collection report per collector | R2 wave 1 |
| SEC-039 | (R2; foundation built in R2-0, 2026-10-17) Public handle resolver `core.resolve_public_handle` pinned in the definer allowlist, two return columns, `definer_access` only on `core.public_handles` and `core.tenants` (ADR-0047) | R2 wave 0 |
| SEC-040 | (R2; built in R2-1C and R2-2D: import-linter contracts `messaging-provider-egress` and `fees-provider-egress`, fake providers refused in staging/prod by the settings guard, `test_FR_MSG_005_catalogue_is_utility_only`) Provider egress and code boundaries: only `app/fees/providers/*` and `app/messaging/providers/*` call payment and messaging hosts (import-linter, egress allowlist); fake providers refused in staging/prod; utility-only template catalogue test | R2 wave 1-2 |
| SEC-041 | Web runtime dependencies without known high advisories (`npm audit --omit=dev` clean; Next.js 16.3.8; audit 2026-10-17) | R1 |
| SEC-042 | A PEN or APAAR ID clash in an import names the other record only when the importer may read it, as on `POST /students` (audit 2026-10-17) | R1 |
| SEC-043 | A slip print that shows restricted (C3) values audits whose they were (student ids only), for a section as for one student (audit 2026-10-17) | R1 |
| SEC-044 | A readiness run is limited by the `dq.readiness.manage` grant's own scope, besides `student.read_basic` and `dq.findings.read` (audit 2026-10-17) | R1 |
| SEC-045 | Print views mask C3 values unless `include_sensitive` is asked for, with `student.read_sensitive` and step-up, like exports (parent verification slips; audit 2026-10-17) | R1 |
| SEC-047 | Print templates never show the typed APAAR ID through the Aadhaar mask (guard test; the exports carry it unmasked as `TypedDigits12`, ADR-0037; audit 2026-10-17) | R1 |
| SEC-049 | (R3; ADR-0048; **built R3-1A**, migration `0066`; cross-module access-report, erasure and log-redaction tests built R3-2F, 2026-11-01) Data-principal requests: verification method recorded before any decision; access-report release and erasure by a second person with step-up (DB `CHECK` `decided_by <> logged_by`); report scoped to one subject; request texts encrypted and never logged; registry test that every module contributes (NFR-PRV-007) | R3 wave 1 |
| SEC-050 | (R3; ADR-0051; **built R3-1C**; in the pen-test scope since R3-2F, test not yet run) Public disclosure: frozen snapshots only, field allowlist, no student items, counts below 10 suppressed, opaque handle, uniform 404, `noindex`, rate limits; route in the public-surface suite and the penetration-test scope (§11.3, NFR-SEC-008) | R3 wave 1 |
| SEC-051 | (R3, planned; ADR-0052; not scheduled while D10 stands) RTE register as C3: `rte.read` only, never section-scoped, allotment references encrypted, no Aadhaar or income values, import-linter contracts keeping it out of Ask, messages, public pages and certificates | R3 wave 2 (gated) |
| SEC-052 | (R3; ADR-0050; **built R3-1B**, migration `0067`; D48 closed-incident lock and two-operator reopen built R3-2F, migration `0068_incident_reopen`, ADR-0054; D49 close gate, clock alarms and reopen pulled to schools built R3-2G, migration `0069_incident_reopen_notice`) Breach handling: control-plane incident records without personal data (validated summary, category codes, counts), two-operator confirmation, pull to schools as break-glass (no control-plane write to tenant tables), breach descriptions encrypted, clocks and reminders tested | R3 wave 1 |
| SEC-053 | (F8, FP-12; ADR-0070; **built 2026-11-15, off by default**, migration `0127_whatsapp_relay`) WhatsApp relay for dedicated hosts: the Meta app secret stays on the shared deployment; relay deliveries are verified (`X-Hub-Signature-256`, constant time, replay by body hash, entries of other WABAs dropped) and stored only sealed to the host's X25519 public key (`app.core.sealed`, AES-256-GCM, AAD bound to deployment and envelope; the control plane holds no private key), deleted on acknowledgement, switch-off or after 72 h; the host pulls outbound only, signed with its heartbeat key under the relay's own direction labels (`rlq`/`rla`, v2 only, ±300 s, nonce once, ids matched), and refuses an answer not signed for its nonce; the host never holds the app secret. Tests: `tests/core/test_sealed.py`, `tests/platform/test_whatsapp_relay.py`, `tests/messaging/test_relay_host.py`. Release gate: a security review of this design before production use (FR-MSG-110) | F8 |
| SEC-054 | (F11, FR-IAM-005, FR-IAM-015..018; ADR-0075; **built 2026-11-16**, no migration) Login protection: per-IP, per-person + IP and per-person (any address) sign-in backoff in the BFF and the API, numbers in versioned files (`app/core/rate_limits.yaml` `auth_failures`, `apps/web/src/server/auth/login-protection.json`; a test keeps them equal), fail closed while Valkey is down; per-account counts only after the IdP accepted the credentials; the refusal that starts a lockout audited `auth.login.locked` with `auth.login.denied` in one transaction, metric alarms on `security.auth.locked` and `auth_account_locked`; office-admin unlock `POST /users/{id}/sign-in-unlock` (`user.manage`, step-up, audited `auth.login.unlocked`); "try again in N minutes" on the signed-out page; IDs, codes and keyed hashes only in logs. Bundled breached/common password screen (`app/identity/password_screen.py`, `common_passwords.txt`, `password_screen.yaml`; NIST SP 800-63B §5.1.1.2; no external call), called for every new password since wave I1 (`app/identity/sign_in.py`; ADR-0080). The gaps ADR-0075 listed for Cognito (its own lockout and self-service resets that SchoolOS could not see, no lockout notices) went with Cognito in wave I1: every password is typed into our own page, and lockout notices are sent by SchoolOS (§ throttling as built). Tests: `tests/api/test_login_protection.py`, `tests/identity/test_password_screen.py`, `tests/identity/test_login_protection_config.py`, `apps/web/src/server/auth/rate-limit.test.ts` | F11 |
| SEC-055 | *Withdrawn (wave I1, ADR-0080; was F12, ADR-0077).* Signed Cognito sign-in events into the school's audit chain: there is no Cognito any more. Password resets, lockouts and every other account event are written by `app/identity` itself and delivered to the schools' chains (SEC-056) | — |
| SEC-056 | (I1, FR-ACC-001..024; ADR-0080; **built 2026-12-03**, migration `0146_i1_auth`) Our own accounts and sign-in. Schema `auth` for role `sos_auth` alone (catalog and grant tests; that role reaches nothing else). Argon2id (19 MiB, 2 passes) over an HMAC pepper from `SOS_AUTH_SECRET`, a ring that is never in the database and can be rotated without signing anyone out; bounded checks per process. Same answer and one Argon2 check for an unknown name, wrong password, switched-off account and expired one-time password; waits per typed name and address, per name, per address and per account for codes, atomic before the check, ending by themselves, and not keeping a person out of an address they signed in from (FR-ACC-076 says what that tells). TOTP with each code spent once; keyed recovery codes; tickets of 10 minutes for one step of one account, dead after anything they relied on changed; links single use and never skipping two-step; ES256 access tokens of 10 minutes checked with our own public keys; rotating refresh tokens whose reuse ends the session (`security.auth.refresh_reuse`); an ended session refused on the next request (`app/identity/ended_sessions.py`, fail closed); 100 wrong passwords or codes in a row counted in the database (this one ends with a sign-in from a known address, a new password or a recovery code, not by itself); tokens derived from rows, not stored. Sign-in routes answer 404 without the BFF's service token and are pinned in `public_routes.yaml`. Append-only `auth.events` delivered exactly once into the audit chains. Tests: `tests/identity/test_auth_sign_in.py`, `test_auth_sessions.py`, `test_auth_limits.py`, `test_auth_grants.py`, `test_auth_delivery.py`, `test_auth_redaction.py`, `test_auth_attacks.py`, `test_auth_same_network.py`, `test_people_invited_elsewhere.py`. Release gate: an outside security test of this module before a real school uses it (ADR-0080) | I1 |
