# Architecture Decision Records (ADRs)

An ADR records one significant decision: what we chose, why, and what it costs us. ADRs let a future reader (or a coding assistant) understand why the system looks the way it does before changing it.

## When to write an ADR

Write one before you:

- change anything listed in CLAUDE.md §3 (tech stack) or §11 (never do this);
- add a sub-processor, a new data class, a new deployment shape, or AI write capability (14-roadmap §5);
- add a new cross-tenant access path, database role, or `SECURITY DEFINER` function;
- add a runtime dependency with a licence other than a permissive one;
- make any change that would be expensive to undo later.

If you are unsure, write a short ADR with status **Proposed** and ask for review.

## Process

1. Copy the template below into `docs/adr/ADR-XXXX-short-title.md`. Use the next free number; numbers are never reused.
2. Fill it in with plain language. Link requirement IDs (`FR-…`, `NFR-…`, `SEC-…`, `PRV-…`) and the docs affected.
3. Open a PR with the ADR and the doc changes it implies. Status stays **Proposed** until the product owner approves.
4. On approval set **Accepted** and the date. Add the ADR to the index below.
5. **Accepted ADRs are not rewritten.** When a later decision changes one, write a new ADR. The only edit allowed on an accepted ADR is to its status line:
   - `Amended by ADR-00yy` when the new ADR changes part of the decision and the rest still holds;
   - `Superseded by ADR-00yy` when the new ADR replaces it completely.

   **Amendment policy** (product owner, 2026-09-27): an accepted ADR MAY get a dated **Amendments** section appended at the end. It may record only **implementation facts that do not change the decision**: names, grants, signatures, file locations, which later ADR settles an open point. **Any change to the decision itself** (what is allowed, what is promised, who may do what) **requires a new ADR** that amends or supersedes the old one, plus the status-line edit above. If code is found to deviate from an accepted ADR, record the fact in a dated Amendments entry marked **(deviation)**, list it for a product decision in the roadmap, and resolve it with a new ADR (or by fixing the code), never by rewording the Amendments entry. Example: ADR-0013's Amendments (2026-09-26) recorded deviations A6 and A10; [ADR-0020](ADR-0020-control-plane-boundaries-and-guaranteed-audit-copies.md) decided them.
6. A rejected proposal keeps its file with status **Rejected** and a one-line reason, so the idea is not re-proposed without new facts.

### Status values

| Status | Meaning |
|---|---|
| Proposed | Under discussion; do not build on it yet |
| Accepted | In force |
| Accepted (recorded retroactively 2026-09-26) | The decision was already stated in the v0.1 docs; the ADR writes it down in one place |
| Amended by ADR-00yy | Still in force, but read the amending ADR for the parts it changes |
| Superseded by ADR-00yy | No longer in force |
| Rejected | Considered and declined |

## Template (MADR-style)

```markdown
# ADR-XXXX: <decision in a few words>

| Field | Value |
|---|---|
| Status | Proposed |
| Date | YYYY-MM-DD |
| Deciders | <names or roles> |
| Amends / supersedes | <ADR IDs or "none"> |

## Context
What problem are we solving? What forces are at play (users, law, budget, team size, existing decisions)?
State facts with the date they were checked if they may change.

## Decision
What we will do, stated so that someone can check whether code follows it.
Use MUST / SHOULD / MAY (RFC 2119) where it helps.

## Consequences
- Good: …
- Bad / costs: …
- Follow-up work: …

## Alternatives considered
| Option | Why not chosen |
|---|---|
| … | … |

## Related requirements
FR-…, NFR-…, SEC-…, PRV-…; docs sections affected.
```

## Index

| ADR | Title | Status |
|---|---|---|
| [ADR-0001](ADR-0001-modular-monolith.md) | Modular monolith with async workers | Accepted (recorded retroactively 2026-09-26) |
| [ADR-0002](ADR-0002-postgresql-pgvector.md) | PostgreSQL with pgvector as the single store of record | Accepted (recorded retroactively 2026-09-26) |
| [ADR-0003](ADR-0003-pool-tenancy-rls.md) | Pool multi-tenancy with row-level security | Accepted (recorded retroactively 2026-09-26) · Amended by ADR-0013, ADR-0015 |
| [ADR-0004](ADR-0004-technology-stack.md) | Technology stack | Accepted (recorded retroactively 2026-09-26) · Amended by ADR-0014 |
| [ADR-0005](ADR-0005-llm-gateway-and-provider.md) | LLM gateway and provider (Anthropic Claude) | Accepted (recorded retroactively 2026-09-26) · Amended by ADR-0033 |
| [ADR-0006](ADR-0006-embeddings-by-evaluation.md) | Embeddings provider chosen by evaluation | Accepted (recorded retroactively 2026-09-26); amendment 2026-11-15 (Vertex AI candidates, FA-03) Proposed |
| [ADR-0007](ADR-0007-no-aadhaar-storage.md) | Never store Aadhaar numbers | Accepted (recorded retroactively 2026-09-26) |
| [ADR-0008](ADR-0008-tools-not-text-to-sql.md) | Read-only typed tools instead of text-to-SQL | Accepted (recorded retroactively 2026-09-26) · Amended by ADR-0034 |
| [ADR-0009](ADR-0009-aws-india-hosting.md) | Host on AWS in India | Accepted (recorded retroactively 2026-09-26) · Amended by ADR-0015 |
| [ADR-0010](ADR-0010-maker-checker.md) | Maker-checker for identity changes | Accepted (recorded retroactively 2026-09-26) |
| [ADR-0011](ADR-0011-hash-chained-audit.md) | Hash-chained, append-only audit log | Accepted (recorded retroactively 2026-09-26) · Amended by ADR-0013 |
| [ADR-0012](ADR-0012-managed-oidc-identity.md) | Managed OIDC identity provider | Accepted (recorded retroactively 2026-09-26) · Amended by ADR-0013, ADR-0018, ADR-0023 |
| [ADR-0013](ADR-0013-cross-tenant-access-and-platform-privilege-separation.md) | Cross-tenant access paths, platform privilege separation and platform identity | Accepted · Amended by ADR-0018, ADR-0019, ADR-0020, ADR-0023, ADR-0028, ADR-0047 · implementation amendments 2026-09-26, 2026-09-27 |
| [ADR-0014](ADR-0014-local-ci-service-images.md) | Local and CI service images: SeaweedFS and Valkey | Accepted |
| [ADR-0015](ADR-0015-deployment-and-commercial-model.md) | Deployment and commercial model: managed SaaS, shared and dedicated tiers | Accepted · Amended by ADR-0038 |
| [ADR-0016](ADR-0016-payments-provider.md) | Payments provider (SchoolOS's own invoices; Razorpay, owner D5) | Accepted 2026-10-14 · amendment 2026-10-14 |
| [ADR-0017](ADR-0017-platform-admin-panel-architecture.md) | Platform admin panel (control plane) architecture | Accepted · Amended by ADR-0020 |
| [ADR-0018](ADR-0018-mfa-and-step-up-with-cognito.md) | MFA enforcement and step-up with Amazon Cognito | Accepted · Amended by ADR-0023 |
| [ADR-0019](ADR-0019-invitation-acceptance-on-first-sign-in.md) | Invitation acceptance on first sign-in | Accepted |
| [ADR-0020](ADR-0020-control-plane-boundaries-and-guaranteed-audit-copies.md) | Control-plane boundaries and guaranteed audit copies | Accepted · implementation amendments 2026-09-29, 2026-10-01 (ADR-0038) |
| [ADR-0021](ADR-0021-export-access-and-step-up.md) | Export access and step-up | Accepted |
| [ADR-0022](ADR-0022-system-role-sync-for-existing-schools.md) | System-role sync for existing schools | Accepted · Amended by ADR-0026 |
| [ADR-0023](ADR-0023-operator-sign-in-for-break-glass-across-user-pools.md) | Operator sign-in for break-glass across the two user pools | Accepted · implementation amendments 2026-09-27 |
| [ADR-0024](ADR-0024-resumable-school-provisioning.md) | Resumable school provisioning instead of one transaction | Accepted |
| [ADR-0025](ADR-0025-chromium-sandbox-for-pdf-rendering.md) | Chromium sandbox for PDF rendering on Fargate and dedicated hosts | Accepted |
| [ADR-0026](ADR-0026-dedicated-upgrades-apply-system-role-sync.md) | Dedicated upgrades apply the system-role sync | Accepted |
| [ADR-0027](ADR-0027-pdf-text-layer-extraction.md) | PDF text-layer extraction library for knowledge ingestion | Accepted |
| [ADR-0028](ADR-0028-profiles-shared-across-schools.md) | A person's profile is shared across schools | Accepted |
| [ADR-0029](ADR-0029-tenant-data-deletion-at-offboarding.md) | Deleting a school's data at offboarding (purge role, crypto-shredding, certificate) | Accepted |
| [ADR-0030](ADR-0030-in-house-identity-and-sessions.md) | In-house sign-in, MFA and sessions (replacing the managed OIDC provider) | Proposed |
| [ADR-0032](ADR-0032-tally-edge-agent.md) | Tally edge agent, device credentials and the `get_fee_dues` tool (M6) | Proposed |
| [ADR-0033](ADR-0033-gemini-on-vertex-ai-for-all-llm-roles.md) | Google Gemini on Vertex AI for every LLM role (amends ADR-0005) | Accepted |
| [ADR-0034](ADR-0034-ask-conversations-and-memory.md) | Ask conversations, context and per-user memory (amends FR-KB-012 and ADR-0008) | Accepted |
| [ADR-0035](ADR-0035-contextual-retrieval-and-reranking.md) | Contextual chunk headers and a reranker for "Ask the school" (behind switches, off) | Proposed |
| [ADR-0036](ADR-0036-english-first-telugu-hidden.md) | English first; Telugu hidden behind one switch (`SOS_TELUGU_ENABLED`, off) | Accepted · Amended by ADR-0044 |
| [ADR-0037](ADR-0037-apaar-id.md) | Store the APAAR ID (and UDISE+ PEN) as student attributes with provenance | Accepted · Amended by ADR-0039 |
| [ADR-0038](ADR-0038-commercial-catalogue-one-time-fee-and-ai-answer-bundles.md) | Commercial catalogue: one-time fee and AI answer bundles with overage (amends ADR-0015) | Accepted |
| [ADR-0039](ADR-0039-apaar-consent-register-and-pen.md) | APAAR consent register, the 11-digit PEN and the transfer-in duplicate guard (amends ADR-0037) | Accepted · Amended by ADR-0044 |
| [ADR-0040](ADR-0040-board-and-portal-readiness.md) | Board and portal readiness: exact cross-source diff with fix owners | Proposed |
| [ADR-0041](ADR-0041-boards-import-presets-and-alongside-mode.md) | Boards per school, CBSE/CISCE profiles from public sources, import presets and the "alongside your current ERP" mode | Proposed |
| [ADR-0042](ADR-0042-fee-ledger-receipts-and-payment-links.md) | Fee ledger, receipts and payment links (school is the merchant; Razorpay first; reverses the BRD §7.3 fee non-goal) | Accepted 2026-10-14 (owner D4, D5; P1-P10 by D12-D30) |
| [ADR-0043](ADR-0043-whatsapp-parent-messages-via-meta-cloud-api.md) | WhatsApp parent messages through the Meta Cloud API (school's own number; school pays Meta) | Accepted 2026-10-14 (owner D6, D7, D13, D22-D27) |
| [ADR-0044](ADR-0044-parent-facing-language-per-school.md) | Parent-facing language per school (amends ADR-0036 and ADR-0039) | Accepted 2026-10-14 (owner D9, D23) |
| [ADR-0045](ADR-0045-ap-transfer-certificate-and-public-verification.md) | AP transfer certificate format and public certificate verification | Accepted 2026-10-14 (R2 scope; D15, D29) |
| [ADR-0046](ADR-0046-parent-link-pages-and-tokens.md) | Parent link pages: short-lived, unguessable pages without a parent login | Accepted 2026-10-14 (R2 scope; D22, D29) |
| [ADR-0047](ADR-0047-routing-public-requests-and-webhooks-to-a-school.md) | Routing public requests and webhooks to a school (`core.public_handles`, `core.resolve_public_handle`; amends ADR-0013) | Accepted 2026-10-14 (D12) · Amended by ADR-0051 (handle kind `school_disclosure`) |
| [ADR-0048](ADR-0048-dpdp-processor-pack-and-data-principal-requests.md) | DPDP processor pack: legal templates, record classes and one register for data-principal requests and grievances | Accepted (lead, 2026-10-21; owner may revisit; D36-D39) |
| [ADR-0049](ADR-0049-consent-register-for-optional-purposes.md) | Consent register for optional purposes, beside the APAAR register and WhatsApp opt-ins | Accepted (lead, 2026-10-21; owner may revisit; D40); amended by ADR-0054 |
| [ADR-0050](ADR-0050-breach-handling-processor-incidents-and-school-breach-register.md) | Breach handling: SchoolOS incident records, a breach register for each school, clocks and templates | Accepted (lead, 2026-10-21; owner may revisit; D41); amended by ADR-0054 |
| [ADR-0051](ADR-0051-cbse-appendix-ix-public-disclosure-page.md) | CBSE Appendix IX disclosure: published, frozen page on the public origin and a file for the school's website (amends ADR-0047) | Accepted (lead, 2026-10-21; owner may revisit; D42); amended 2026-11-09 (format version 2, counts only; D84) |
| [ADR-0052](ADR-0052-rte-25-percent-register.md) | RTE 25% register: admissions, documents and reimbursement claims | Accepted as a design (lead, 2026-10-21); **not scheduled** while owner decision D10 stands (D43, D44) |
| [ADR-0053](ADR-0053-portal-calendar-and-readiness-reminders.md) | Portal calendar and readiness reminders | Accepted (lead, 2026-10-21; owner may revisit; D45) |
| [ADR-0054](ADR-0054-english-consent-forms-and-locked-closed-incidents.md) | English consent forms while Telugu is off; closed SchoolOS incidents locked, two-operator reopen (amends ADR-0049, ADR-0050) | Accepted (owner, 2026-11-01; D47, D48) |
| [ADR-0055](ADR-0055-records-and-readiness-entry-tier.md) | "Records & Readiness" entry tier sold beside an existing ERP (would amend ADR-0015, ADR-0038; reopens D8) | Proposed |
| [ADR-0056](ADR-0056-invited-owner-of-suspended-school-may-accept.md) | An invited owner or principal of a suspended school may accept the invitation (migration 0078; D67) | Accepted (lead, 2026-11-05; owner may revisit; D67) |
| [ADR-0057](ADR-0057-board-sync-and-protected-windows.md) | Board codes reach the control plane (daily collector) and protected exam windows come from the portal calendar (amends ADR-0020; D78) | Accepted (lead, 2026-11-08; owner may revisit; D78) |
| [ADR-0058](ADR-0058-signed-heartbeat-answer.md) | The heartbeat answer is signed and carries flags, the AI answer allowance and a billing summary (W3-05; docs/16 §19 Q5, Q7, Q19) | Accepted (lead, 2026-11-08; owner may revisit; D79) |
| [ADR-0059](ADR-0059-legal-holds.md) | Legal holds suspend retention and erasure for a student or a record class (maker-checker, review dates; FC-12) | Accepted (lead, 2026-11-09; owner may revisit; D84) |
| [ADR-0060](ADR-0060-subject-teacher-marks-scope.md) | Subject teachers reach marks through subject allocations (section x subject): `marks.subject.*` and `subject.allocate`, not a new grant mode (FT-02) | Accepted (lead, 2026-11-15; owner may revisit; D88, PO to confirm) |
| [ADR-0061](ADR-0061-admissions-enquiry-register.md) | Admissions desk: a staff-entered enquiry register for a new data class "prospective families" (admission follow-up only, one utility WhatsApp template, retention 12 months after the season, switch off by default) | Accepted (lead, 2026-11-15; privacy review is the release gate; D89, PO to confirm) |
| [ADR-0062](ADR-0062-student-wellbeing-referrals.md) | Student wellbeing referral register: C3, minimal fields, principal and designated counsellor only, every view audited, behind a per-school switch off by default (Sukdeb Saha guidelines; FR-WEL-031..040) | Accepted (lead, 2026-11-15; D89, PO to confirm); privacy review is the release gate |
| [ADR-0063](ADR-0063-fee-financing-partners.md) | Fee financing partners: SchoolOS records the partner's settlement as a receipt and the subvention as the school's cost; no lending, no data shared with the partner (extends ADR-0042) | Accepted (lead, 2026-11-15; owner may revisit; D89, PO to confirm); privacy review gates any future data sharing |
| [ADR-0064](ADR-0064-upi-autopay-fee-mandates.md) | UPI Autopay mandates for monthly fees on the school's own payment account: ₹15,000 limit, 24-hour notice, no VPA stored, `parent_autopay` link (amends ADR-0046, FR-PAY-016) | Accepted (lead, 2026-11-15; privacy review is the release gate; D89, PO to confirm) |
| [ADR-0065](ADR-0065-report-card-remark-drafts.md) | Report-card remark drafts: phrase bank first, an optional AI rewrite from the child's minimum facts under a name placeholder, checked per child, draft-only, per-school setting off by default (reverses the 2026-11-features "not worth building" call; FT-04 follow-up) | Accepted (lead, 2026-11-15; D90, PO to confirm); privacy review is the release gate for the AI rewrite |
| [ADR-0066](ADR-0066-holistic-progress-cards.md) | Holistic progress cards for Classes I-VIII: versioned PARAKH-shaped format files (`verified: false`), self, peer and parent sections keyed in by staff from paper (no student or parent login, no peer named), purpose-limited, behind a per-school switch off by default | Accepted (lead, 2026-11-15; privacy review is the release gate; D90, PO to confirm) |
| [ADR-0067](ADR-0067-staff-register.md) | Staff register and staff safety register: people with and without a login, UDISE+ teacher fields (`verified: false`), encrypted phone, verification status only (never content), trainings with ticks that feed the wellbeing checklist and policy briefings, counts-only provider, per-school switch off by default (FO-07, FC-04) | Accepted (lead, 2026-11-15; privacy review is the release gate; wave F8, PO to confirm) |
| [ADR-0068](ADR-0068-committees-register.md) | Committees register in the compliance module: versioned catalogue of statutory and board-required committees (`verified: false`, a source per kind) with composition hints, adults only (typed phones encrypted), confidential proceedings as documents only, reminders for terms and meetings, Appendix IX SMC/PTA links (FC-05) | Accepted (lead, 2026-11-15; privacy review is the release gate; wave F8, PO to confirm) |
| [ADR-0069](ADR-0069-school-groups.md) | School groups (trusts and societies running several schools): a control-plane group with an optional billing account and one consolidated invoice a month built from its schools' drafts (a block of lines per school, group discount in billing.yaml `verified: false`, GST on the whole); no new tenant read, no definer function (FA-09) | Accepted (lead, 2026-11-15; wave F8; PO to confirm the discount rule) |
| [ADR-0070](ADR-0070-whatsapp-relay-for-dedicated-hosts.md) | WhatsApp for dedicated-tier schools through a signed relay: Meta posts to the shared relay (WABA callback override, app secret stays shared), deliveries are stored only sealed to the host's X25519 key, the host pulls them signed with its heartbeat key; sends go straight to Meta (amends ADR-0043 decision 12, ADR-0020; FP-12) | Accepted (lead, 2026-11-15; owner may revisit); privacy and security reviews are the release gates |
| [ADR-0071](ADR-0071-senior-secondary.md) | CBSE Classes XI and XII: the CBSE scheme of studies as versioned configuration (`verified: false`), the ordered subject choice stored as the FO-10 board candidate values (DQ-032 `too_few` / `exclusive`, registration and LOC exports, Class XII marks pre-check from the student's subjects), school-defined streams in `sis` with school rules that are never findings, no new permission, shown only where XI or XII follows CBSE | Accepted (lead, 2026-11-16; wave F9, PO to confirm) |

| [ADR-0072](ADR-0072-dedicated-parent-pages.md) | Parent link pages on dedicated hosts: one parent host of the school's own host (`parent_host`, Caddy serves only `/p`, `/v`, `/d` there; never the shared tier), templates remember their URL origin (0128), the `/api/v1/webhooks/*` ALB rule with the WAF scope-down for webhook bodies, the relay's operator screen and stale-pull alarms (closes ADR-0070's follow-ups) | Accepted (lead, 2026-11-16; owner may revisit); security review is the release gate |
| [ADR-0074](ADR-0074-exam-schedule-and-seating.md) | Internal exam schedule, seating plans, hall tickets and invigilation inside `app.academics`: the school's own exams only (never a class timetable), deterministic `interleave-v1` seating (classes alternate so neighbours differ), plans lock when printed and unlock with an audited reason, hall tickets never check fees (D16) | Accepted (lead, 2026-11-16; wave F10, PO to confirm) |

| [ADR-0073](ADR-0073-fee-follow-up-log.md) | Fee follow-up log: append-only coded entries per fee account (what staff did, outcome, promise to pay, reminder pause with a coded reason) and a short note under the school's key; corrections are new entries; every fee reminder send skips paused accounts and counts them; counts only in the dues list and the brief; purpose-limited, `fee.followup.record` for the principal and the accountant (FM-09) | Accepted (lead, 2026-11-16; wave F10, D93-A, PO to confirm); privacy review is the release gate |
| [ADR-0075](ADR-0075-login-protection.md) | Login protection: per-account sign-in backoff (any address) beside the per-IP and per-person + IP ones, in the BFF and the API, counted only after the IdP accepted the credentials; the refusal that starts a lockout audited `auth.login.locked` with the denial, office-admin unlock audited `auth.login.unlocked`; bundled breached/common password screen with no caller (no Cognito trigger sees passwords); resets left unaudited; Essentials kept for the pilot, Plus is the PO decision (FR-IAM-005, FR-IAM-015..018) | Accepted (lead, 2026-11-16; wave F11, D94, PO to confirm) |
| [ADR-0076](ADR-0076-usage-meters-student-document-and-storage-counts.md) | Usage meters: active students, active documents and stored bytes counted in each school's own `tenant_session` (RLS, numbers only; pinned relations `sis.students`, `kb.documents`, `kb.document_versions` next to `audit.events` and `kb.queries`), no definer function or `definer_access`; dedicated hosts send them in the heartbeat and get them back against plan limits for the school's own page (amends ADR-0020, B9) | Accepted (lead, 2026-11-16; wave F11, D94, PO to confirm) |
| [ADR-0077](ADR-0077-cognito-sign-in-events-into-the-school-audit-chain.md) | Cognito sign-in events into the school audit chain: a staff-pool trigger Lambda posts `{v, kind, sub, ts, nonce}` HMAC-signed to `POST /api/v1/webhooks/cognito-auth-events` (`require_webhook_signature("cognito")`, clock window, nonce replay store, no migration); the subject is mapped through `core.resolve_login` and audited in each school; lockouts (SchoolOS, or Cognito on Plus with an operator rule) send in-app notices to the person and the user admins once per window, the member named at read time only (FR-IAM-019..030, SEC-055) | Accepted (lead, 2026-11-16; wave F12, D95, PO to confirm) |
| [ADR-0078](ADR-0078-unsaved-entry-drafts-in-the-browser.md) | Unsaved entry drafts in the browser on shared office PCs: ids and codes only (never names), `localStorage` per screen, school, member and scope for 12 h, other people's drafts removed unread, all drafts cleared on sign-out, lock, idle timeout and school switch; a kept draft is offered (Restore / Discard) and never sent on its own; a failed save keeps the entries with Retry under the same `Idempotency-Key` (the marks save now accepts one); leave warning and offline line, Baseline only; HPC gets no device draft | Accepted (lead, 2026-11-17; wave F12, D95, PO to confirm) |
