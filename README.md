# SchoolOS

> The memory and operations layer for Indian private schools, starting with the admin office.
> Working name · Milestones M0–M6, R1–R3 (the RTE register is designed only, D10) and feature waves F1–F13 built; the pilot-ready gate still has open items ([roadmap](docs/14-roadmap.md), [pilot-ready gate](docs/14-roadmap.md#3-pilot-ready-gate-before-any-real-student-data)) · Region: Andhra Pradesh, India

SchoolOS lets a school office **enter student details once and use them everywhere**: board and government portal submissions, certificates, registers, parent notices, and an **"Ask the school"** assistant that answers questions from the school's own records and documents, always with sources.

The product is built **module by module** on a shared core that does not change as features grow:

| Core | What it is |
|---|---|
| **Knowledge core** | Hybrid RAG over documents + permission-aware, read-only tools over structured records, with citations |
| **Storage core** | PostgreSQL (pgvector, pg_trgm) as the system of record; S3-compatible object storage for files |
| **Security core** | Tenant isolation via Postgres Row-Level Security, RBAC with scopes, maker-checker, tamper-evident audit log |
| **Platform core** | Modular monolith (FastAPI) + workers (Celery), Next.js web app, OpenTelemetry, Terraform, GitHub Actions |

## Documentation map

| # | Document | Answers |
|---|---|---|
| 01 | [Business Requirements (BRD)](docs/01-BRD.md) | Why, for whom, business rules, objectives, KPIs, risks |
| 02 | [Product Requirements (PRD)](docs/02-PRD.md) | Core capabilities, user stories, acceptance criteria, UX principles |
| 03 | [Technical Requirements (TRD)](docs/03-TRD.md) | FR/NFR with IDs, interfaces, constraints, traceability |
| 04 | [System Architecture](docs/04-system-architecture.md) | Components, flows, deployment, scaling path, failure modes |
| 05 | [Data Model](docs/05-data-model.md) | Schema, per-source student attributes, RLS, classification, retention |
| 06 | [RAG Architecture](docs/06-rag-architecture.md) | Ingestion, retrieval, tools, prompts, citations, evaluation |
| 07 | [Security Architecture](docs/07-security-architecture.md) | Threat model, AuthN/AuthZ, RBAC matrix, encryption, LLM security |
| 08 | [Privacy & Compliance](docs/08-privacy-and-compliance.md) | DPDP Act/Rules, children's data, Aadhaar, CERT-In, processor duties |
| 09 | [API Specification](docs/09-api-specification.md) | Conventions and core endpoints |
| 10 | [Infrastructure & DevOps](docs/10-infrastructure-and-devops.md) | Environments, AWS layout, CI/CD, backups, DR |
| 11 | [Observability & Operations](docs/11-observability-and-operations.md) | Telemetry, SLOs, alerts, runbooks, incident response |
| 12 | [Testing Strategy](docs/12-testing-strategy.md) | Test layers, authz/RLS tests, RAG evals, security testing |
| 13 | [Engineering Standards](docs/13-engineering-standards.md) | Repo layout, conventions, reviews, AI-assisted development |
| 14 | [Roadmap](docs/14-roadmap.md) | Milestones M0–M7 with exit criteria; M0 status, remaining work and open decisions |
| 15 | [Glossary](docs/15-glossary.md) | Domain, technical, platform and billing terms |
| 16 | [Platform Admin Panel](docs/16-platform-admin-panel.md) | Control plane: provisioning (shared and dedicated tiers), plans, invoices, usage, fleet heartbeat, support, operators |
| 17 | [UI Design System](docs/17-ui-design-system.md) | Web tokens, components, contrast, print |
| 18 | [Product plan 2026-27](docs/18-product-plan-2026-27.md) | From market research to build order (R1–R4) |
| — | [Decisions to confirm](docs/decisions-to-confirm.md) | Every lead decision still waiting for the product owner, by area, in one list |
| — | [ADRs](docs/adr/README.md) | Architecture decisions and why they were made (process, template, index) |
| — | [CLAUDE.md](CLAUDE.md) | Operating contract for AI coding assistants |
| — | [SECURITY.md](SECURITY.md) | Vulnerability reporting |

### Architecture decisions

The index of every ADR, with its title and status, is in [docs/adr/README.md](docs/adr/README.md).

## Reading order

- **Starting to build (with AI):** `CLAUDE.md` → `14-roadmap.md` (status and open decisions) → `04` → `05` → `07` → `13` → ADRs 0013–0019
- **Building the platform admin panel (control plane):** `16` → ADR-0013, ADR-0015, ADR-0017 → `05` §3 → `07` §6.5–6.6 → `12` §4.8–4.13
- **Setting up a dedicated-tier school:** ADR-0015 → `10` §15 → `16` §12–13 → `11` §11
- **Building the knowledge core:** `06` → `05` (kb schema) → `07` §LLM security → `12` §RAG evaluation
- **Before the first real school data:** `08` → `07` → `10` §Backups → `14` §Pilot-ready gate
- **Talking to a school:** `01` (incl. §11 commercial model) → `02`

## Document conventions

- IDs: `BO-` business objective · `BR-` business rule · `US-` user story · `FR-` functional req · `NFR-` non-functional req · `SEC-` security control · `PRV-` privacy control · `ADR-` decision
- Normative keywords per RFC 2119: **MUST**, **SHOULD**, **MAY**
- Code and docs change in the **same PR** when behaviour changes; ADRs are never rewritten after acceptance, only amended or superseded (an appended, dated Amendments section may record implementation facts; see the ADR process)
- Facts about laws, portals, boards and vendors were checked in **September 2026**. They change. Re-verify via the References sections before relying on them. Nothing here is legal advice.

## Getting started

**Prerequisites:** Docker (with Compose v2), [uv](https://docs.astral.sh/uv/) 0.12.19 (pinned by `required-version` in `pyproject.toml`; uv fetches Python 3.12 itself), Node 24 LTS (`.nvmrc`; 22.12+ works), GNU make (on Windows, Git Bash with `make` on the PATH runs every target below).

```bash
make install                  # uv sync --locked --all-packages (Python 3.12) + npm ci (web)
make dev-host                 # backing services in Docker (db, valkey, s3); api, worker, beat, web
                              # on this machine with reload; migrates, seeds synthetic schools and staff, prints
                              # the sign-in addresses, names and password (creates .env if missing);
                              # ARGS=--keep-containers uses the containers that already run
make dev                      # everything in containers instead (postgres+pgvector, valkey, seaweedfs, migrate,
                              # api, worker, beat, web); also creates .env
make seed-synthetic           # synthetic data only (refuses unless SOS_ENV is local/ci): schools, staff, students,
                              # documents, fees, messaging, the control plane and the first school's records
make seed-demo                # the sales demo school, synthetic only (docs/guides/demo-school.md)
make migrate                  # re-run migrations + audit partitions (as sos_migrator); dev and dev-host already do
make help                     # every target with one line each
make check                    # lint + typecheck + tests + security scans (what CI runs)
```

- API: <http://localhost:8000/healthz>, <http://localhost:8000/readyz>, OpenAPI at `/api/v1/docs` (off in staging/prod); the committed contract is `apps/api/openapi.json` (`make openapi`)
- Web: <http://localhost:3000> (school app at `/`, platform admin panel at `/platform`; no URL carries a locale: the language comes from the `NEXT_LOCALE` cookie, old `/en/...` and `/te/...` links redirect to the same path without the prefix; Telugu is hidden while `SOS_TELUGU_ENABLED=false`, the default, ADR-0036). Sign in at <http://localhost:3000/sign-in> (operators: `/platform/sign-in`) with the names and the password `make dev-host` prints (made-up people only; for example `owner.synth-a`, or `owner.demo` after `make demo-reset`): the same pages as in production, and a right password counts as two-step sign-in (`SOS_AUTH_LOCAL_MFA=assumed`, ADR-0080)
- Ports: the API and the web app use 8000 and 3000 unless `.env` sets `SOS_API_PORT` or `SOS_WEB_PORT` (Postgres, Valkey and the file store: `SOS_DB_PORT`, `SOS_VALKEY_PORT`, `SOS_S3_PORT`). `make dev` and `make dev-host` derive every local URL from them (`API_INTERNAL_URL`, `APP_BASE_URL`, the sign-in page). When one is busy, `make dev-host` picks the next free port, saves it in `.env` and says so (`SOS_AUTO_PORTS=0` stops with a hint instead; `make dev` cannot pick). Then use the URLs above with your ports (docs/10 §11 "Local ports", docs/guides/demo-school.md)
- Tests need Docker: they start PostgreSQL 16 + pgvector with testcontainers and run `infra/db/bootstrap.sql` + migrations, then connect as the real `sos_app` role (RLS enforced). `make test-security` runs only the security suites; `make migration-check` the migration round trips.
- Run `uv run pre-commit install` once to get ruff, mypy, eslint, prettier and gitleaks on every commit.

## Version history

| Version | Date | Author | Notes |
|---|---|---|---|
| 0.1 | 2026-09-26 | Founder | Initial documentation baseline |
| 0.3 | 2026-09-26 | Documentation owner | Docs reconciled with the merged M0 code (migrations 0001–0007, OpenAPI, settings); M0 status |
