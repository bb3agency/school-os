# 13 · Engineering Standards

| Field | Value |
|---|---|
| Version | 0.5 · 2026-10-17 |
| Applies to | All code, infra, prompts and docs in this repository |
| Related | CLAUDE.md, 07-Security, 12-Testing, 16-Platform admin panel |
| Changes | 0.5: layout and CODEOWNERS name the in-package config, prompts and `evals/` as built (no root `config/`). 0.4: no personal data in URLs (§6, §8; SEC-008). 0.3: repository layout as built (config inside the API package, `infra/docker/`, terraform roots; `evals/` and root `config/` planned); CODEOWNERS paths (§13). 0.2: layout adds `platform/`, `deploy/dedicated/`, `infra/db/`, platform config; session-branch policy for AI-assisted work (§2); security review scope incl. `platform/` (§3); ownership and CODEOWNERS (§13). 0.1: baseline |

---

## 1. Repository layout (monorepo)

```
schoolos/
├── apps/
│   ├── api/                 FastAPI app (package: app) + Alembic migrations
│   │   ├── app/             modules (see CLAUDE.md §4); versioned config ships next to the module that
│   │   │                    reads it (no root config/): authz/{permissions,roles}.yaml, platform/{roles,billing}.yaml,
│   │   │                    knowledge/config/models.yaml, knowledge/prompts/, dq/config/ (rules, profiles), …
│   │   ├── migrations/
│   │   ├── tests/           per-module tests + cross-module suites: security/, migrations/, api/, deploy/, perf/
│   │   └── openapi.json     committed OpenAPI document (make openapi)
│   ├── worker/              Celery entrypoint (imports app.*)
│   ├── edge-agent/          Tally edge agent for the school's PC (ADR-0032; Windows installer)
│   └── web/                 Next.js (app router), BFF route handlers, i18n
├── packages/
│   └── api-client/          TS client generated from OpenAPI
├── evals/                   RAG evaluation harness (package sos_evals): synthetic datasets, baselines, gates.toml
├── infra/
│   ├── terraform/           bootstrap/ + modules/ (incl. shared_platform, dedicated_host) + envs/ (staging, prod, dedicated-template)
│   ├── docker/              local-only: db init script, SeaweedFS config
│   └── db/                  bootstrap.sql (roles, schemas, extensions; run as DB admin)
├── deploy/
│   └── dedicated/           compose.yaml + Caddyfile for dedicated-tier hosts
├── docs/                    documentation, ADRs, guides, runbooks
├── scripts/                 dev.py (make dev-host), web budget and npm audit checks, check_doc_links.py, check_requirement_tests.py, check_error_texts.py (every API error code has its text in the web)
├── .github/                 workflows, PR template, CODEOWNERS
├── CLAUDE.md  README.md  SECURITY.md  Makefile  .env.example  docker-compose.yml  .importlinter
```

## 2. Git workflow

- **Trunk-based:** short-lived branches (`feat/…`, `fix/…`, `chore/…`), merged to `main` via PR within days.
- **Conventional Commits** with requirement IDs: `feat(changes): block self-approval in DB (FR-CR-002)`.
- Squash merge; PR title becomes the commit message.
- `main` is always deployable; protected with required checks and linear history.
- Tags: CalVer (`2026.10.1`); CHANGELOG generated from commits.
- **Session branches for AI-assisted work:** a build session works on one session branch (e.g., `claude/<session-name>`). When several agents work in parallel, each commits only the files it owns in its own git worktree and branch; the lead reviews and merges them into the session branch, and the session branch reaches `main` through a normal PR with all checks. Agents never push to `main` and never edit files owned by another agent; they ask the owner instead.

## 3. Pull requests

- Small (aim < 400 changed lines excluding generated files), one story or fix per PR.
- Description: what/why, requirement IDs, screenshots for UI (synthetic data), risk and rollback notes, `make check` summary.
- Template: `.github/pull_request_template.md` (security/privacy checklist included).
- **Merge gate:** the single required check `ci-ok` (`.github/workflows/ci.yml`) needs every other job: `lint`, `typecheck`, `test (test-api 1/6)` to `(6/6)` with `coverage`, `test (test-web)`, `perf`, `edge-agent`, `e2e (1/4)` to `(4/4)` (the whole Playwright suite with the stand-in IdP and canned API: journeys, axe, keyboard, responsive layout; docs/12 §9), `migrations`, `authz-suite`, `security`, `ci-config`, `terraform` and `images`. `make check` does not build the web app, so for UI changes also run `npm run build -w @schoolos/web` and `E2E_STAND_IN=1 make e2e` locally (Valkey at `REDIS_URL`; apps/web/README.md).
- **Review rules:** even as a solo developer, every PR gets a structured self-review against the checklist plus an independent AI review pass (fresh session, reviewer instructions, no write access). Changes to `core/`, `authz/` (incl. `permissions.yaml`, `roles.yaml`), `audit/`, `platform/` (incl. `roles.yaml`, `billing.yaml`), `knowledge/gateway/`, migrations, `tests/security/rls_allowlist.yaml`, crypto, `infra/` (incl. `infra/db/`) and `deploy/dedicated/` require the full security checklist and a second review sitting on a different day.

## 4. Python standards (API/workers)

- Python 3.12+; `ruff` (lint + format), `mypy --strict`; no `# type: ignore` without a reason comment.
- Layering: `api.py` (HTTP only) → `service.py` (business rules, transactions) → `repository.py` (queries). No SQL in services; no business logic in routes or repositories.
- Pydantic v2 models for all request/response and task payloads; `model_config = ConfigDict(extra="forbid")`.
- SQLAlchemy 2.x typed ORM/Core; bound parameters only; explicit `select()` columns for large tables; no lazy-loading surprises in API paths (use eager options).
- Transactions: one per request/job via `tenant_session()`; no implicit autocommit; audit in the same transaction.
- Time: `datetime` with `timezone.utc` only; convert to IST at presentation.
- Text: normalize with `unicodedata.normalize("NFC", s)` at the boundary.
- Errors: raise domain exceptions (`NotFound`, `Forbidden`, `Conflict`, `ValidationFailed`, `StepUpRequired`) mapped centrally to problem+json.
- HTTP clients: `httpx` with explicit timeouts, retries with jitter for idempotent calls, circuit breakers for providers.
- Celery tasks: idempotent, small payloads (IDs), `acks_late=True`, explicit queues, time limits.
- Config via `pydantic-settings`; no `os.environ` reads scattered in code.
- Testing notes (robustness, NFR-SEC-009..014): `apps/api/tests/security/test_api_fuzz.py` sends Hypothesis-built hostile requests to every operation of `app.openapi()`, so a new route is fuzzed the day it is mounted. A 500 from bad input is a bug in the owning module: validate in the request model (lengths, ranges, formats; `extra="forbid"`), and leave what only the database can refuse (NUL, lone surrogates, out-of-range numbers, CHECKs) to the central handlers in `app/core/errors.py`, which answer 422 without echoing the value. Never catch a refusal by widening `except Exception`. Keep test data independent of what other suites add to the session-wide synthetic schools (bound loops by the test's own rows, not by "everything in school A"), and never page a list one row per request against a rate-limited route.
- Identifiers that people see or that go into audit summaries must not look like numbers (the summary check and `core.redaction` refuse digit groups that read as an Aadhaar or mobile number): show hashes and fingerprints in a letter form (`core.sealed.display_fingerprint`).

## 5. TypeScript/Next.js standards

- `strict: true`, `noUncheckedIndexedAccess: true`; no `any` (use `unknown` + narrowing).
- ESLint + Prettier; React Server Components by default; client components only when interactive.
- Data fetching via generated API client + TanStack Query in client components; server-side fetches through BFF helpers that attach the session's token.
- Forms: `react-hook-form` + `zod`; server errors mapped to fields by `field` + `message_key`.
- i18n: all strings in `messages/en.json`; `messages/te.json` stays in the repository, dormant behind `SOS_TELUGU_ENABLED` (ADR-0036): new `te` keys are optional while the switch is off and existing ones are kept; ICU message format; no string concatenation for sentences. Server code asks `app.core.languages` (`telugu_enabled()`, `enabled_languages()`, `output_language()`), never the setting; Telugu behaviour keeps its tests, run with the switch on explicitly.
- Accessibility: semantic HTML, labels for all inputs, visible focus, keyboard paths, `prefers-reduced-motion` respected.
- UI: build screens from `components/ui` primitives and the design tokens (docs/17-ui-design-system.md); no one-off colours, no inline styles.
- Browser support: Baseline Widely Available; check current guidance before adopting newer web platform features.
- Weight (slow office lines, CLAUDE.md §10; NFR-PERF-030..032): every route has a first-load JS budget in `apps/web/perf-budgets.json` (gzip, measured + 10 %), checked after `next build` by `make web-budgets` in CI. Shared code (the console shell, `components/ui`, `lib/`) imports only what it uses: a constant or type a feature also needs goes in a small module of its own, never in the feature's controller (the Ask sidebar list once pulled the chat and zod into every page). Heavy client-only pieces (charts, grids, PDF previews, rarely opened dialogs) load with `next/dynamic` or stay server components. A new page adds its budget with `node scripts/check-web-budgets.mjs --update`; a raised budget needs a PR note (docs/perf/web-budgets.md).
- Security: no `dangerouslySetInnerHTML`; CSP nonces; no tokens in `localStorage`/`sessionStorage` (and no personal data: the only records kept there are unsent drafts through `lib/device-drafts`, ids and statuses only, cleared on sign-out; FT-11, FR-ATT-032); no third-party scripts or font CDNs.

## 6. API design rules

- Resource-oriented nouns, plural collections; actions as sub-resources (`/change-requests/{id}/approve`).
- Every endpoint: permission declared, request/response models, examples, error codes documented.
- Backward-compatible changes only within `/v1`; never repurpose a field.
- Pagination mandatory for collections; hard caps on `limit`.
- Idempotency keys on create/start-job POSTs.
- **No personal data in URLs** (paths or query strings): names, phones, emails, DOB, addresses, admission numbers, Aadhaar-like input and free-text search go in a JSON body (`POST …/search` for searches). Load-balancer and proxy access logs keep full URLs. Query parameters are for IDs, codes, enums, record dates, cursors and limits; `tests/security/test_no_pii_in_urls.py` enforces it from the OpenAPI document.

## 7. Database rules

- Every tenant table: `tenant_id`, RLS ENABLE+FORCE, policy in the same migration, `tenant_id` leading in indexes.
- Constraints in the DB for invariants (FKs, CHECKs like no self-approval, partial unique indexes like one current value). Validate in the request model or service too; a CHECK refusal that still reaches the API answers 422 `invalid_value` through the central handler and logs `db.check_violation` (warning, constraint name only), so a missing input check shows up in the logs (D55; docs/09 §3).
- No destructive migration without an expand/contract plan; no data backfills inside schema migrations for large tables.
- Query review: `EXPLAIN (ANALYZE, BUFFERS)` for new heavy queries against seeded data; add to performance tests when critical.

## 8. Logging, errors, observability

- Use `core.logging.get_logger(__name__)` with structured fields; never f-string personal data into messages.
- Never log a concrete URL or query string (log the route template); edge access logs are covered by the no-personal-data-in-URLs rule (§6).
- One `INFO` business event per meaningful action; `ERROR` only for actionable failures.
- Add spans for new external calls and heavy computations; attributes allowlisted.

## 9. Dependencies

- Add only with a reason in the PR: maintenance activity, licence (permissive preferred; no AGPL/SSPL in runtime without ADR), security history, size.
- Pin with lockfiles and hashes; weekly automated update PRs; remove unused dependencies promptly.
- **Taking update PRs.** Patch and minor updates are taken in one change per ecosystem once they pass lint, type checks, the affected tests and the audits; each is recorded below with its licence and the advisories checked. Dependabot branches are re-created on the current `main` rather than merged when their lockfile is stale. Majors and anything that fails a check wait for their own decision. A version pinned in root `overrides` (`eslint`) is bumped with its direct dependency, or the override silently keeps the old version.
- **Update log.**
  - *2026-11-18 (SEC-041), Next.js security release, owner-approved.* `next build` on 16.4.3 exited 1 with `SecurityFatalError`. Applied: npm `next` and `eslint-config-next` 16.4.3 → 16.4.5 (exact pins; MIT), the smallest patched 16.x version. Fixes GHSA-mfr8-8qww-v76h (CVE-2026-119790) and GHSA-vc7v-qv4w-wrv8 (CVE-2026-119351), both moderate cross-root-param leaks in `use cache`, and the other advisories in the 16.4.5 security release (GHSA-vvgp-ww4w-46vf, GHSA-rhh4-g77r-r9qj, GHSA-pc58-hwjq-p385, GHSA-7qx7-33qx-rqx2, GHSA-f3mh-rxg3-f5g2). 16.4.4 (between) carries only backported bug fixes; no breaking change listed. The lockfile change is limited to `next`, `@next/*` and `eslint-config-next`. `npm audit fix` was not run. Still open afterwards (unchanged by this upgrade, waiting for the owner): GHSA-fc5q-39xc-vjpf (`picomatch`, high), which also reaches production through `next-intl` → `@parcel/watcher` and so fails `npm audit --omit=dev --audit-level=high` and `scripts/npm-audit-check.mjs`, and GHSA-g3hv-75wg-m249 (`minimatch`, moderate, dev-only eslint chain).
  - *2026-11-08 (D80, SEC-041), 19 dependabot branches triaged.* Applied: npm `next` and `eslint-config-next` 16.3.8 → 16.4.3 (fixes GHSA-2464-fhr4-w9xw and GHSA-673q-mjm6-r5xr, critical RCE, and GHSA-p3m5-59mp-jv5r), `zod` 4.6.5 → 4.6.7 (fixes GHSA-mrhx-c7xc-m3w5), `vite` 8.3.1 → 8.3.5 and `vitest` 5.0.2 → 5.0.5 (dev; fix the `vite`, `@vitest/mocker` and `undici` advisories), `react`/`react-dom` 19.3.1, `@tanstack/react-query` 5.104.5, `jose` 6.2.13, `@redis/client` 6.3.0, `lenis` 1.3.27, `motion` 13.5.1, `next-intl` 4.14.9, `prettier` 3.9.10, `@axe-core/playwright` 4.14.0, `@playwright/test` 1.64.1, `@testing-library/user-event` 14.6.8, `@vitejs/plugin-react` 6.1.2, `eslint` 10.13.0, `jsdom` 30.1.3, `typescript-eslint` 8.72.0 (all MIT except `@axe-core/playwright` MPL-2.0 and `@playwright/test` Apache-2.0; no new package outside MIT, ISC, MIT-0, Apache-2.0, MPL-2.0; full-tree audit afterwards: 0 high or critical, 10 moderate, all from `minimatch` GHSA-g3hv-75wg-m249 in the dev-only eslint chain). GitHub Actions: `astral-sh/setup-uv` 10.3.3, `actions/setup-node` 7.1.0, `actions/upload-artifact` 7.0.2, `actions/download-artifact` 8.0.2, `github/codeql-action` 4.39.1 (MIT; SHAs checked against the tags; no advisory). Images: `pgvector/pgvector` 0.8.7-pg16-bookworm (PostgreSQL licence; fixes an IVFFlat index-build buffer overflow) in local, CI tests and dedicated hosts; `clamav/clamav` 1.5 (GPL-2.0, separate local-only container, never linked); `ghcr.io/navikt/mock-oauth2-server` 6.1.4 (MIT, dev only; stricter OAuth conformance). Left for a later decision (majors): `typescript` 7, `@types/node` 26 (the runtime is Node 24), `valkey/valkey` 9.1 (local and dedicated).
- npm dependencies never run install scripts (`.npmrc` `ignore-scripts=true`); choose packages that ship prebuilt platform binaries through `optionalDependencies`. `npm audit signatures` must pass. `eslint-import-resolver-typescript` is pinned to 3.7.0 (pure JavaScript) through root `overrides`, so the `unrs-resolver`/`napi-postinstall` native chain is never installed.
- **Scan exceptions (`make security`, SEC-009).** `npm audit --omit=dev --audit-level=high` runs with no exceptions. The full tree (dev included) goes through `scripts/npm-audit-check.mjs`, which fails on any high or critical advisory not listed in `.npm-audit-exceptions.json`, on a listed one that reaches a production dependency, on an entry past its `review_by` date and on an entry that no longer matches. The list is empty: the one former entry, `braces` GHSA-vfj7-8cjw-p6xm (dev-only, added 2026-10-05), was removed on 2026-11-08 (D80) because GitHub withdrew the advisory on 2026-10-23. Semgrep does not scan `.semgrep/` (deliberate bad-code fixtures for our rules, tested by `semgrep --test`). It turns off two registry supply-chain rules, with reasons in the Makefile: `uv-missing-dependency-cooldown` (`exclude-newer = "7 days"` breaks `uv sync --locked`) and `npm-missing-minimum-release-age` (needs npm 11.10+). Three false positives carry inline `nosemgrep` with a reason: the issuer-only JWT decode in `identity/tokens.py`, the ALB `ssl_policy` variable (validated to `ELBSecurityPolicy-TLS13-1-2-Res-*` or `ELBSecurityPolicy-TLS13-1-3-*`) and rotation on asymmetric KMS keys.

## 10. Documentation

- Behaviour change → doc change in the same PR (PRD/TRD/API/data model as relevant).
- Decisions → ADR (`docs/adr/`, template in `docs/adr/README.md`); accepted ADRs are immutable; supersede with a new ADR.
- Public functions in services have docstrings stating permissions assumed, side effects, audit events emitted.

## 11. AI-assisted development (Claude Code and similar)

**Workflow**
1. Start each session by loading `CLAUDE.md` and the specific doc sections for the story (e.g., PRD US-601, TRD FR-CR-*, 05 §5 change_requests, 07 §6.3).
2. Ask the assistant to restate acceptance criteria, applicable invariants and the files it plans to touch **before** it writes code.
3. Work in vertical slices: tests first (including authz denial and cross-tenant cases), then implementation, then docs.
4. Run `make check` locally; paste results into the PR.
5. Review every diff line; reject changes outside the planned files unless justified.
6. For security-sensitive paths, run a separate reviewer session with the checklist in `.github/pull_request_template.md` and 07 §16.

**Rules**
- Never paste real student data, production logs, secrets, API keys or school documents into AI tools. Use synthetic data.
- Development tools (e.g., Claude Code on the developer's plan) are for writing code only; the **product** calls the LLM exclusively via organization API keys through `knowledge/gateway`.
- Don't accept generated code that disables tests, weakens RLS, broadens permissions, logs bodies, or adds dependencies silently.
- Product prompts are code: versioned files, reviewed, evaluated (`make eval`) before merge.
- Keep sessions focused; restart with fresh context for unrelated work to avoid drift.

## 12. Definition of done (engineering view)

See CLAUDE.md §8 and 12-Testing §10. In short: tests (incl. security suites) green, docs updated, i18n complete, migrations reversible, observability added, no PII in logs, reviewed against the checklist.

## 13. Ownership and CODEOWNERS

Each area has an owner who reviews every change to it (`.github/CODEOWNERS`). At Stage 0 the founder owns everything; the table records which review lens applies so it scales when people join.

| Path | Owner (role) | Review lens |
|---|---|---|
| `apps/api/app/core/`, `authz/`, `audit/` | Platform security owner | Tenant isolation, authz, audit invariants |
| `apps/api/app/platform/` | Control-plane owner | Privilege separation (ADR-0013), billing correctness, platform audit |
| `apps/api/app/knowledge/gateway/`, `apps/api/app/knowledge/prompts/`, `apps/api/app/knowledge/config/` (incl. `models.yaml`) | Knowledge owner | ADR-0005, evals |
| `apps/api/migrations/` | Data owner | Expand/contract, RLS, composite FKs, definer allowlists |
| `infra/terraform/`, `infra/db/`, `deploy/dedicated/` | Infrastructure owner | Least privilege, encryption, hardening (SEC-030) |
| `apps/api/app/authz/permissions.yaml`, `apps/api/app/platform/roles.yaml`, `apps/api/app/platform/billing.yaml`, `apps/api/tests/security/rls_allowlist.yaml` | Control-plane owner + security owner | Permission matrix (07 §6.5), definer allowlist (ADR-0013), money rules |
| `docs/` (incl. `docs/adr/`), `CLAUDE.md`, `SECURITY.md` | Documentation owner | Consistency with code and ADRs |

The `platform` module has one owner. Other modules call it only through `platform.service`; it never imports tenant modules' repositories or models (it calls `tenancy.service` for provisioning and lifecycle; ADR-0013 Amendment A10).
