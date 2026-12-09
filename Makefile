# SchoolOS developer commands (CLAUDE.md §5). CI runs the same targets.
SHELL := /bin/bash
.SHELLFLAGS := -eu -o pipefail -c
.DEFAULT_GOAL := help

UV        ?= uv
COMPOSE   ?= docker compose
HAS_WEB   := $(wildcard package.json)
GITLEAKS_IMAGE  ?= zricethezav/gitleaks:v8.30.1
TRIVY_IMAGE     ?= aquasec/trivy:0.74.0
# semgrep 1.178.0 and every dependency, pinned with hashes (Scorecard Pinned-Dependencies).
SEMGREP_REQUIREMENTS := .github/tools/semgrep-requirements.txt
# Extra semgrep flags (CI adds --sarif-output=semgrep.sarif for code scanning).
SEMGREP_ARGS ?=
# make security: `.semgrep/` is excluded as a target because its files are deliberate bad-code
# fixtures for the custom rules (tested by `semgrep --test` in the ci-config job). The registry rule
# uv-missing-dependency-cooldown is satisfied ([tool.uv] exclude-newer = "7 days"). Turned off, with
# its reason (docs/13, dependencies; SEC-009):
#  - npm-missing-minimum-release-age: `min-release-age` needs npm 11.10+, newer than the npm
#    bundled with our Node (.nvmrc); package-lock.json and `ignore-scripts=true` cover installs.
SEMGREP_EXCLUDE_RULES := --exclude-rule package_managers.npm.npm-missing-minimum-release-age.npm-missing-minimum-release-age
# Same Terraform version as CI (.github/actions/install-tools); multi-arch index digest.
TERRAFORM_IMAGE ?= hashicorp/terraform:1.16.4@sha256:985cdc6c1d9b0a65b83377f666efd2f740b47f02ac55be1ced3d18f7d3b0e829

# CI installs gitleaks/trivy on PATH (.github/actions/install-tools); locally we fall back to pinned images.
GITLEAKS = $(if $(shell command -v gitleaks 2>/dev/null),gitleaks,docker run --rm -v "$(CURDIR):/repo" -w /repo $(GITLEAKS_IMAGE))
TRIVY    = $(if $(shell command -v trivy 2>/dev/null),trivy,docker run --rm -v "$(CURDIR):/repo" -w /repo $(TRIVY_IMAGE))

# ARGS: extra flags for dev-host (--raw, --no-seed, --keep-containers) and sync-system-roles (--apply, --prune, --tenant).
ARGS ?=
# seed-synthetic: PROFILE (students per school: none, small = 400, full = 2,000) and SEED_ARGS
# (e.g. "--tenants 3 --students 800 --no-documents"; see python -m app.devtools.seed_synthetic -h).
PROFILE   ?= full
SEED_ARGS ?=
# seed-demo / demo-reset: DEMO_ARGS (e.g. "--students 200 --no-documents"; see
# python -m app.devtools.seed_demo -h).
DEMO_ARGS ?=
# restore-drill: e.g. DRILL_ARGS="--tenants 3 --students 800 --report-dir /tmp/drills" (see -h).
DRILL_ARGS ?=
# test-order: ORDER_SEED (random by default; the run prints it) and ORDER_BUCKET (module, global).
ORDER_SEED   ?=
ORDER_BUCKET ?= module
# test-clock: CLOCK (default 180 days ahead) and CLOCK_PATHS (default: every Python test).
CLOCK       ?=
CLOCK_PATHS ?=
# test-api-shard: which part of the Python suite, e.g. SHARD=2/6 (scripts/test_shards.py).
SHARD ?=
# e2e: extra Playwright flags (CI shards with E2E_ARGS="--shard=1/4").
E2E_ARGS ?=
# e2e-audit: report and screenshot directory, relative to apps/web.
AUDIT_OUT ?= audit-out

.PHONY: help install dev dev-host dev-stop down logs migrate db-bootstrap seed-synthetic seed-demo demo-reset restore-drill release-check release-apply sync-system-roles telugu-review test test-api test-api-shard test-coverage test-web test-security test-perf test-fuzz web-budgets eval-live eval-embeddings eval-embeddings-live \
        migration-check e2e e2e-audit lint format typecheck security eval check db-shell openapi route-permissions tf-validate \
        test-order test-clock test-edge-agent eval-live-preflight synthetic-check \
        lint-python lint-web security-secrets security-sast security-deps security-trivy

help: ## List targets
	@grep -hE '^[a-zA-Z0-9_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*?## "}{printf "  %-21s %s\n",$$1,$$2}'

install: ## Install Python (uv) and Node (npm) dependencies from lockfiles
	$(UV) sync --locked --all-packages
ifneq ($(HAS_WEB),)
	npm ci
endif

.env:
	cp .env.example .env

dev: .env ## Start the local stack (postgres+pgvector, valkey, seaweedfs, api, worker, beat, web)
	$(COMPOSE) up -d --wait db
	$(MAKE) db-bootstrap
	$(COMPOSE) up -d --build --wait

dev-host: .env ## Backing services in Docker; api, worker, beat and web on this machine with reload
	$(UV) sync --locked --all-packages
	$(UV) run python scripts/dev.py $(ARGS)

dev-stop: ## Stop the dev-host backing containers (data volumes are kept)
	$(COMPOSE) stop db valkey s3

down: ## Stop the local stack
	$(COMPOSE) down

logs: ## Tail local stack logs
	$(COMPOSE) logs -f --tail=100

migrate: .env ## Re-run bootstrap.sql (roles), apply migrations and create audit partitions
	$(COMPOSE) up -d --wait db
	$(MAKE) db-bootstrap
	$(COMPOSE) run --rm migrate

db-bootstrap: .env ## Re-run infra/db/bootstrap.sql in the local db (idempotent; new roles such as sos_purger)
	$(COMPOSE) exec -T db bash /docker-entrypoint-initdb.d/10-bootstrap.sh

db-shell: ## psql into the local database as the admin
	$(COMPOSE) exec db psql -U postgres -d schoolos

seed-synthetic: .env ## Synthetic schools, staff, students, documents (NEVER real data; PROFILE=none|small|full)
	$(UV) run python scripts/dev.py --seed-only -- --profile $(PROFILE) $(SEED_ARGS)

seed-demo: .env ## Demo school for sales demos, synthetic only (FA-12; DEMO_ARGS, e.g. "--no-documents")
	$(UV) run python scripts/dev.py --demo-only -- $(DEMO_ARGS)

demo-reset: .env ## Delete the demo school (offboarding purge) and seed the next generation (local/ci only)
	$(UV) run python scripts/dev.py --demo-only -- --reset $(DEMO_ARGS)

restore-drill: ## Local backup/restore drill on synthetic data in throwaway containers (SEC-024; DRILL_ARGS)
	SOS_ENV=$${SOS_ENV:-local} SOS_LOG_LEVEL=$${SOS_LOG_LEVEL:-WARNING} $(UV) run python -m app.devtools.restore_drill $(DRILL_ARGS)

release-check: ## What a release still needs after its migrations (read-only; exit 1 if anything; docs/10 §8.2)
	$(UV) run python -m app.release check

release-apply: ## Run the post-migration steps of a release in order (safe to repeat; ARGS=--before-restart)
	$(UV) run python -m app.release apply $(ARGS)

sync-system-roles: ## Sync every school's system roles with roles.yaml (dry run; ARGS="--apply [--prune] [--tenant <id>]")
	$(UV) run python -m app.identity.sync_system_roles $(ARGS)

telugu-review: ## Checklist of parent-facing Telugu texts and their review records (FP-10; ARGS="--strict" | "--write-hashes")
	$(UV) run python -m app.core.telugu_review $(if $(ARGS),$(ARGS),--report)

openapi: ## Export the OpenAPI document and regenerate the TS client
	$(UV) sync --locked --all-packages
	$(UV) run python -m app.openapi_export > apps/api/openapi.json
ifneq ($(HAS_WEB),)
	npm run generate -w @schoolos/api-client
endif
	$(UV) run python -m app.route_permissions_export > apps/web/src/components/shell/route-permissions.json

route-permissions: ## Export the route permission map the web navigation is checked against (FR-UX-NAV-001)
	$(UV) run python -m app.route_permissions_export > apps/web/src/components/shell/route-permissions.json

test: test-api test-web ## Run all unit/integration tests

# CI tiers (docs/12 §9.1, NFR-PERF-026..029): test-api leaves out the heavy perf and fuzz suites
# (pytest markers in pyproject.toml); they run in their own targets and CI jobs. `make check` runs
# all three, so it stays everything CI runs.
test-api: ## Python tests (real Postgres via testcontainers) with coverage; without the perf and fuzz tiers
	$(UV) run pytest -m "not perf and not fuzz" --cov --cov-report=term-missing:skip-covered --cov-report=xml

# CI runs test-api in parts, side by side, because one GitHub runner needs over an hour and a half
# (FR-QA5-007). Every folder is in exactly one part; test-coverage joins the parts' coverage and
# applies the same gate as test-api.
test-api-shard: ## One part of test-api: SHARD=2/6 (scripts/test_shards.py 6 lists the parts)
	paths="$$($(UV) run python scripts/test_shards.py "$(SHARD)")"; \
	  echo "part $(SHARD): $$paths"; \
	  COVERAGE_FILE="coverage-data/part-$(firstword $(subst /, ,$(SHARD)))" $(UV) run pytest $$paths \
	    -m "not perf and not fuzz" --cov --cov-report= --cov-fail-under=0 --durations=25

test-coverage: ## Coverage gate over all parts of test-api-shard (coverage-data/part-*)
	$(UV) run coverage combine --keep coverage-data/part-*
	$(UV) run coverage xml
	$(UV) run coverage report --skip-covered

test-perf: ## Large-school statement budgets and query plans (marker perf); SOS_PERF_REPORT=1 adds the latency report
	$(UV) run pytest -m perf apps/api/tests/perf -q

test-fuzz: ## API fuzz suite only (marker fuzz); SOS_FUZZ_EXAMPLES per operation (default 6, nightly 60)
	SOS_FUZZ_EXAMPLES=$${SOS_FUZZ_EXAMPLES:-6} $(UV) run pytest -m fuzz apps/api/tests/security -q

test-order: ## Python tests in a shuffled order (pytest-random-order); reproduce with ORDER_SEED=<printed seed>
	@# -q hides pytest's report header, where the plugin prints its seed: choose and print it here.
	@seed="$(or $(ORDER_SEED),$$(( RANDOM * 32768 + RANDOM )))"; \
	  echo "test-order: --random-order-bucket=$(ORDER_BUCKET) --random-order-seed=$$seed (reproduce: make test-order ORDER_SEED=$$seed)"; \
	  $(UV) run pytest -q -p no:cacheprovider --random-order-bucket=$(ORDER_BUCKET) --random-order-seed=$$seed

test-clock: ## Python tests on another day (tests/clock.py): CLOCK=<ISO moment>, default 180 days ahead at 00:02 IST
	SOS_TEST_CLOCK="$(or $(CLOCK),$$($(UV) run python -c 'import datetime as d; print((d.datetime.now(d.UTC) + d.timedelta(days=180)).strftime("%Y-%m-%dT18:32:00+00:00"))'))" \
	  $(UV) run pytest -q -p no:cacheprovider -m "not perf and not fuzz" $(CLOCK_PATHS)

test-edge-agent: ## Tally edge agent unit tests (synthetic Tally XML; ADR-0032)
	$(UV) run pytest apps/edge-agent/tests -q

test-security: ## Security suites: RLS catalog, tenant isolation, authz, BOLA
	$(UV) run pytest apps/api/tests/security -q

migration-check: ## Upgrade/downgrade round trip on a fresh database
	$(UV) run pytest apps/api/tests/migrations -q

web-budgets: ## First-load JS per route against apps/web/perf-budgets.json (after `next build`; NFR-PERF-030..032)
	node scripts/check-web-budgets.mjs --report

test-web: ## Web unit tests (vitest)
ifneq ($(HAS_WEB),)
	npm test
else
	@echo "web workspace not present; skipping"
endif

e2e: ## Playwright end-to-end tests (needs `next build` or E2E_BASE_URL; E2E_STAND_IN=1 signs in)
ifneq ($(HAS_WEB),)
	npm run e2e -w @schoolos/web -- $(E2E_ARGS)
else
	@echo "web workspace not present"
endif

e2e-audit: ## Responsive sweep: ten viewports, en+te, screenshots + JSON in apps/web/$(AUDIT_OUT) (nightly)
ifneq ($(HAS_WEB),)
	AUDIT_OUT=$(AUDIT_OUT) npm exec -w @schoolos/web -- playwright test -c e2e/audit/audit.config.ts
else
	@echo "web workspace not present"
endif

# lint and security go on after a failure and fail at the end, so one run shows every problem and not
# only the first one (FR-QA5-001).
lint: ## ruff + format check + import-linter + eslint + prettier
	@$(MAKE) --no-print-directory --keep-going lint-python lint-web

lint-python: ## ruff, ruff format check, import-linter
	$(UV) run ruff check .
	$(UV) run ruff format --check .
	$(UV) run lint-imports --config .importlinter

lint-web: ## eslint and prettier
ifneq ($(HAS_WEB),)
	npm run lint
endif

format: ## Auto-format Python and TS
	$(UV) run ruff format .
	$(UV) run ruff check --fix .
ifneq ($(HAS_WEB),)
	npm run format
endif

typecheck: ## mypy --strict + tsc
	$(UV) run mypy apps/api apps/worker evals
	# The edge agent separately: its tests/conftest.py would clash with apps/api's as `tests.conftest`.
	# Twice, because it runs on the school's Windows PC and CI checks it on Linux: each platform hides
	# the other's errors (FR-QA5-002).
	$(UV) run mypy --platform linux apps/edge-agent
	$(UV) run mypy --platform win32 apps/edge-agent
ifneq ($(HAS_WEB),)
	npm run typecheck
endif

security: ## gitleaks, semgrep, pip-audit, npm audit, trivy (fs + config)
	@$(MAKE) --no-print-directory --keep-going security-secrets security-sast security-deps security-trivy

security-secrets: ## gitleaks over the whole git history
	# --verbose names each finding (commit, file, line); --redact hides its value.
	$(GITLEAKS) git --no-banner --redact --verbose --config .gitleaks.toml .

security-sast: ## semgrep (our rules and the registry packs)
	$(UV) run --with-requirements $(SEMGREP_REQUIREMENTS) --no-project semgrep scan --error --metrics=off $(SEMGREP_ARGS) \
	  --config .semgrep --config p/python --config p/typescript --config p/owasp-top-ten \
	  --exclude .venv --exclude node_modules --exclude docs --exclude .claude \
	  --exclude .semgrep $(SEMGREP_EXCLUDE_RULES) .

security-deps: ## pip-audit and npm audit
	$(UV) export --locked --all-packages --no-dev --no-emit-workspace --format requirements-txt > /tmp/sos-requirements.txt
	$(UV) run pip-audit --strict --disable-pip -r /tmp/sos-requirements.txt
ifneq ($(HAS_WEB),)
	npm audit --omit=dev --audit-level=high
	node scripts/npm-audit-check.mjs
endif

security-trivy: ## trivy: lock files, secrets and configuration
	$(TRIVY) fs --scanners vuln,secret --severity HIGH,CRITICAL --exit-code 1 --skip-dirs node_modules --skip-dirs .venv --skip-dirs .claude .
	$(TRIVY) config --severity HIGH,CRITICAL --exit-code 1 --skip-dirs node_modules --skip-dirs .claude .

tf-validate: ## terraform fmt/init/validate/test on every root, pinned image as CI (ONLY="modules/s3 ...")
	docker run --rm -v "$(CURDIR)/infra/terraform:/src:ro" -v sos-terraform-plugins:/plugins \
	  -e TF_PLUGIN_CACHE_DIR=/plugins -e ONLY -e SKIP_TESTS --entrypoint /bin/sh $(TERRAFORM_IMAGE) \
	  -c 'cp -R /src /work && exec /bin/sh /work/scripts/validate.sh'


# EVAL_SUITE: fast (pull requests) or full (nightly, release). EVAL_ADAPTER: stub-perfect (harness
# self-check), app-fake (the real knowledge service on a throwaway database with offline fake
# providers; needs Docker or SOS_TEST_ADMIN_DATABASE_URL; apps/api/tests/knowledge/eval_bridge.py;
# exits 3 when the harness's visibility oracle and the application disagree for an asker);
# stub-leaky and stub-injectable must fail (exit 1).
# EVAL_ARGS: extra flags, e.g. --fail-on-soft (release) or --out <dir>. Report: evals/reports/.
EVAL_SUITE   ?= fast
EVAL_ADAPTER ?= stub-perfect
EVAL_ARGS    ?=
EVAL_RUNNER  := $(if $(filter app-fake,$(EVAL_ADAPTER)),apps/api/tests/knowledge/eval_bridge.py,-m sos_evals)

eval: ## RAG evaluation harness with hard gates (docs/06 §13); non-zero exit when a gate fails
	$(UV) run python -m sos_evals generate --check
	$(UV) run python $(EVAL_RUNNER) run --adapter $(EVAL_ADAPTER) --suite $(EVAL_SUITE) $(EVAL_ARGS)

# Live evaluation (docs/06 §13.7; ADR-0033): the app-fake run, but every model call goes to the live
# provider of its role in models.yaml (Vertex AI Gemini). Needs Docker (or
# SOS_TEST_ADMIN_DATABASE_URL), SOS_LLM_GCP_PROJECT / _CREDENTIALS_SOURCE / _CREDENTIALS_JSON of a
# NON-production project and SOS_EVAL_LIVE_ACK=synthetic-only (the synthetic corpus is sent to the
# provider and billed). Soft gates count (--fail-on-soft): a role goes live only on a full pass.
eval-live: ## Live model evaluation against Vertex AI (synthetic data only; docs/06 §13.7)
	@test "$$SOS_EVAL_LIVE_ACK" = synthetic-only || { echo "set SOS_EVAL_LIVE_ACK=synthetic-only (docs/06 §13.7)"; exit 2; }
	$(UV) run python -m sos_evals generate --check
	$(UV) run python apps/api/tests/knowledge/eval_bridge.py run --adapter app-live --suite $(EVAL_SUITE) --fail-on-soft $(EVAL_ARGS)

# Offline preflight for eval-live (no network, no model call): provider and model per role, India
# region, service identity (variable names only, never values), SOS_LLM_ZDR_CONFIRMED, datasets
# with the English-first sets, hard gates and budget limits. Exit 1 lists what is missing.
eval-live-preflight: ## Offline check of everything make eval-live needs (docs/06 §13.7; ADR-0033)
	$(UV) run python apps/api/tests/knowledge/eval_preflight.py $(ARGS)

# ADR-0006 embeddings comparison (FA-03; docs/06 §13.14): Recall@10/MRR@10 per candidate, model and
# dimension, per locale, vector-only (optionally + a reranker). Offline: the fake floor and the
# harness plumbing, network candidates listed as unavailable. Live: vertex and voyage on the
# synthetic corpus; needs SOS_EVAL_LIVE_ACK=synthetic-only and a READY
# `make eval-live-preflight ARGS="--embeddings"`. EVAL_ARGS e.g. --candidates vertex_gemini
# --rerankers vertex. Report-only: selects nothing (embeddings.yaml `selected` stays null).
eval-embeddings: ## ADR-0006 embeddings comparison, offline (fake floor; harness self-check)
	$(UV) run python apps/api/tests/knowledge/embeddings_eval.py --suite $(EVAL_SUITE) $(EVAL_ARGS)

eval-embeddings-live: ## ADR-0006 embeddings comparison against Vertex AI / Voyage (synthetic data only)
	@test "$$SOS_EVAL_LIVE_ACK" = synthetic-only || { echo "set SOS_EVAL_LIVE_ACK=synthetic-only (docs/06 §13.14)"; exit 2; }
	$(UV) run python apps/api/tests/knowledge/embeddings_eval.py --live --suite $(EVAL_SUITE) $(EVAL_ARGS)

# Read-only report of schools and rows made by seed-synthetic (docs/12 §3; invariant 11). Uses
# SOS_DATABASE_URL (or ARGS="--database-url ..."); exit 1 in staging/prod when synthetic data is
# present ("purge before real data"); ARGS="--json" or "--fail-if-found".
synthetic-check: ## Read-only: synthetic schools and rows left by seed-synthetic (exit 1 in staging/prod)
	$(UV) run python -m app.devtools.synthetic_check $(ARGS)

check: lint typecheck test test-perf test-fuzz security ## Everything CI runs (test-api + test-perf + test-fuzz = the whole Python suite)
