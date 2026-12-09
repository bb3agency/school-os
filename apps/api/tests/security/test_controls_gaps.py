"""Gap tests from the SEC control evidence matrix (docs/security/controls-evidence.md, wave F11-D).

Each test closes a gap the matrix found: a control that was built but that no test pinned.

- SEC-040: only the pinned provider and gateway modules import an HTTP client. The import-linter
  contracts list source modules one by one, so a new module in ``fees`` or ``messaging`` (or any
  other module) that imported ``httpx`` would not be caught; this scan covers the whole package.
- SEC-035 (and SEC-028 for heartbeat keys): the response fields that can carry a secret are a
  pinned, reviewed set (the "shown once" answers). A new response field named like a secret fails
  until it is reviewed and added here.
- SEC-009 and SEC-041: the CI ``security`` job really runs gitleaks over the full history and the
  production ``npm audit`` at ``high`` (the controls lived only in the Makefile and workflow).
- SEC-014, SEC-029, SEC-038, SEC-049: every maker-checker and two-person rule that docs/07 says the
  database enforces exists as a validated ``CHECK`` comparing the two people; dropping one in a
  later migration fails here, not only in the owning module's tests.
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path
from typing import Any

import pytest
import yaml
from sqlalchemy import Engine, text

REPO = Path(__file__).resolve().parents[4]
APP = REPO / "apps" / "api" / "app"

# --- SEC-040: HTTP egress only from pinned modules ---------------------------------------------

HTTP_CLIENTS = frozenset(
    {"httpx", "requests", "aiohttp", "urllib3", "urllib.request", "http.client"}
)

# Module -> why it may talk HTTP. Payment and messaging hosts only from providers/ (ADR-0042,
# ADR-0043); the LLM and embedding providers only from knowledge/gateway (ADR-0005); the IdP's
# JWKS from identity; the fleet heartbeat and WhatsApp relay clients on dedicated hosts
# (ADR-0058, ADR-0070); the synthetic seeder calls the local API only (local/ci).
PINNED_HTTP_MODULES: dict[str, str] = {
    "app.devtools.student_seeder": "local/ci synthetic seeding against the local API",
    "app.fees.providers.razorpay": "Razorpay (school as merchant)",
    "app.fees.providers.razorpay_autopay": "Razorpay UPI Autopay",
    "app.knowledge.gateway.embeddings_vertex": "Vertex AI embeddings",
    "app.knowledge.gateway.embeddings_voyage": "Voyage embeddings (fallback)",
    "app.knowledge.gateway.factory": "LLM gateway client construction",
    "app.knowledge.gateway.gemini_auth": "Vertex AI service identity",
    "app.knowledge.gateway.gemini_transport": "Vertex AI Gemini",
    "app.knowledge.gateway.rerank_vertex": "Vertex AI ranking",
    "app.knowledge.gateway.rerank_voyage": "Voyage rerank (fallback)",
    "app.messaging.providers.meta_cloud": "Meta WhatsApp Cloud API",
    "app.platform.heartbeat_client": "dedicated host heartbeat to the control plane",
    "app.platform.link_providers.razorpay": "Razorpay payment links for SchoolOS invoices",
    "app.platform.whatsapp_relay_client": "dedicated host pull from the WhatsApp relay",
}


def _module_name(path: Path) -> str:
    rel = path.relative_to(APP.parent).with_suffix("")
    parts = list(rel.parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _http_imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: set[str] = set()
    for node in ast.walk(tree):
        names: list[str] = []
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names = [node.module] + [f"{node.module}.{a.name}" for a in node.names]
        for name in names:
            for client in HTTP_CLIENTS:
                if name == client or name.startswith(client + "."):
                    found.add(client)
    return found


def test_SEC_040_only_pinned_modules_import_an_http_client() -> None:
    importing = {
        _module_name(p): sorted(_http_imports(p))
        for p in sorted(APP.rglob("*.py"))
        if _http_imports(p)
    }
    unexpected = sorted(set(importing) - set(PINNED_HTTP_MODULES))
    assert not unexpected, (
        "These modules import an HTTP client but are not in the egress pin (SEC-040, docs/07 "
        f"§16): {unexpected}. Move the call behind a providers/ or gateway/ module."
    )
    stale = sorted(set(PINNED_HTTP_MODULES) - set(importing))
    assert not stale, f"Pinned egress modules no longer import an HTTP client; unpin: {stale}"


def test_SEC_040_payment_and_messaging_hosts_appear_only_in_providers_and_config() -> None:
    """The provider host names live in provider modules and versioned config, never elsewhere."""
    hosts = re.compile(r"(api|auth)\.razorpay\.com|graph\.facebook\.com")
    allowed_prefixes = (
        "app/fees/providers/",
        "app/platform/link_providers/",
        "app/messaging/providers/",
    )
    allowed_files = {
        "app/core/config.py",  # settings guards on provider URLs
        "app/fees/payments.yaml",
        "app/fees/payments_config.py",
        "app/messaging/config.py",
        "app/messaging/config.yaml",
        "app/platform/billing.yaml",
        "app/public/config.yaml",
    }
    offenders = []
    for path in sorted(APP.rglob("*")):
        if path.suffix not in {".py", ".yaml", ".yml"} or not path.is_file():
            continue
        rel = path.relative_to(APP.parent).as_posix()
        if rel.startswith(allowed_prefixes) or rel in allowed_files:
            continue
        if hosts.search(path.read_text(encoding="utf-8")):
            offenders.append(rel)
    assert not offenders, f"Provider hosts named outside providers/ and config: {offenders}"


# --- SEC-035: secrets only in pinned "shown once" responses ------------------------------------

SECRET_NAME = re.compile(
    r"(secret|password|passwd|private_key|api_key|apikey|credential|heartbeat_key|"
    r"(^|_)pin$|(^|_)token$)",
    re.IGNORECASE,
)

# (response schema, field): each is shown once, on a POST answered with Cache-Control: no-store
# and kept out of the idempotency store (docs/07 §11.2, SEC-035; docs/16 for heartbeat keys).
PINNED_SECRET_RESPONSE_FIELDS: dict[tuple[str, str], str] = {
    ("EnrolOut", "secret"): "Tally edge agent enrolment secret (shown once)",
    ("KeyRotationOut", "secret"): "Tally edge agent rotated secret (shown once)",
    ("WebhookSetupOut", "secret"): "Razorpay webhook secret at connect/rotate (shown once)",
    ("HeartbeatKeyOut", "heartbeat_key"): "dedicated host heartbeat key at rotation (shown once)",
    ("ProvisionOut", "heartbeat_key"): (
        "dedicated host heartbeat key at provisioning, first response only; the idempotent "
        "replay (provisioning.provision_result) never repeats it"
    ),
    # I1 accounts (ADR-0080): the web server's tokens never reach the browser.
    ("TokensOut", "access_token"): "session tokens to the web server",
    ("TokensOut", "refresh_token"): "session tokens to the web server",
    ("SupportTokensOut", "access_token"): "support session tokens to the web server",
    ("SupportTokensOut", "refresh_token"): "support session tokens to the web server",
    ("MfaSetupOut", "secret"): "authenticator secret, shown once at set-up",
    ("CredentialOut", "one_time_password"): "works once; shown once to who hands the slip over",
    ("PersonOut", "credential"): "the new person's CredentialOut; a replayed request answers null",
    ("BatchRowOut", "credential"): "the new person's CredentialOut, first answer only",
    ("ProvisionOut", "owner_credential"): "the new owner's CredentialOut, first answer only",
    ("OwnerCredentialOut", "one_time_password"): "works once; shown once to the second operator",
    ("RecoveryDoneOut", "credential"): "the same one-time password (FR-ACC-092)",
}

# Response fields named like a secret that carry none.
NOT_SECRETS: dict[tuple[str, str], str] = {
    ("PaymentConnectionOut", "secret_rotated_at"): "a timestamp",
    ("MessagingAccountOut", "manual_token_allowed"): "a boolean",
    ("SecurityOut", "password_changed_at"): "a timestamp",
    ("SchoolOwnerOut", "has_password"): "a boolean",
    ("SignInStatusOut", "password"): "own, one_time or none: a word about it",
}
# Field names that are never a credential wherever they appear: key ids name a key, and
# ``preview_token`` is a SHA-256 digest of the previewed audience that the confirm call must
# match (app/messaging/sends/*: ``Plan.token()``); it opens nothing.
NOT_SECRET_NAMES = re.compile(r"(_id|^preview_token)$")


def _refs(node: Any) -> set[str]:
    found: set[str] = set()
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str) and ref.startswith("#/components/schemas/"):
            found.add(ref.rsplit("/", 1)[1])
        for value in node.values():
            found |= _refs(value)
    elif isinstance(node, list):
        for value in node:
            found |= _refs(value)
    return found


def _response_schemas(doc: dict[str, Any]) -> set[str]:
    schemas: dict[str, Any] = doc["components"]["schemas"]
    todo: set[str] = set()
    for item in doc["paths"].values():
        for op in item.values():
            if isinstance(op, dict):
                todo |= _refs(op.get("responses", {}))
    seen: set[str] = set()
    while todo:
        name = todo.pop()
        if name in seen or name not in schemas:
            continue
        seen.add(name)
        todo |= _refs(schemas[name]) - seen
    return seen


@pytest.fixture(scope="module")
def openapi_doc() -> dict[str, Any]:
    from app.openapi_export import document

    doc = json.loads(document())
    assert isinstance(doc, dict)
    return doc


def test_SEC_035_only_pinned_response_fields_carry_a_secret(openapi_doc: dict[str, Any]) -> None:
    schemas = openapi_doc["components"]["schemas"]
    found = {
        (name, prop)
        for name in _response_schemas(openapi_doc)
        for prop in (schemas[name].get("properties") or {})
        if SECRET_NAME.search(prop)
        and not NOT_SECRET_NAMES.search(prop)
        and (name, prop) not in NOT_SECRETS
    }
    unexpected = sorted(found - set(PINNED_SECRET_RESPONSE_FIELDS))
    assert not unexpected, (
        "A response field is named like a secret (SEC-035: secrets are never returned except "
        f"once, pinned here after review): {unexpected}"
    )
    missing = sorted(set(PINNED_SECRET_RESPONSE_FIELDS) - found)
    assert not missing, f"Pinned shown-once fields are gone; unpin them: {missing}"


def test_SEC_035_shown_once_secrets_are_only_on_post_routes(openapi_doc: dict[str, Any]) -> None:
    """A secret is handed out by an action, never by a GET that a cache or a retry could repeat."""
    holders = {name for name, _ in PINNED_SECRET_RESPONSE_FIELDS}
    schemas = openapi_doc["components"]["schemas"]
    offenders = []
    for path, item in openapi_doc["paths"].items():
        for method, op in item.items():
            if not isinstance(op, dict):
                continue
            direct = _refs(op.get("responses", {}))
            reach = set(direct)
            todo = set(direct)
            while todo:
                name = todo.pop()
                more = _refs(schemas.get(name, {})) - reach
                reach |= more
                todo |= more
            if reach & holders and method.lower() != "post":
                offenders.append(f"{method.upper()} {path}")
    assert not offenders, f"Secrets returned by non-POST routes: {offenders}"


# --- SEC-009, SEC-041: the CI security job runs the scanners ----------------------------------


def _ci_security_job() -> dict[str, Any]:
    doc = yaml.safe_load((REPO / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
    job = doc["jobs"]["security"]
    assert isinstance(job, dict)
    return job


def _make_target(name: str) -> str:
    """The recipe of ``name``, with the recipes of the targets it runs through ``$(MAKE)``
    (``security`` runs ``security-secrets``, ``security-deps``, ...; FR-QA5-194)."""
    lines = (REPO / "Makefile").read_text(encoding="utf-8").splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith(f"{name}:"))
    body = []
    for line in lines[start + 1 :]:
        if line and not line[0].isspace() and not line.startswith(("ifneq", "ifeq", "endif")):
            break
        body.append(line)
    targets = {line.split(":", 1)[0] for line in lines if re.match(r"^[\w-]+:", line)}
    called = [
        word
        for line in body
        if "$(MAKE)" in line
        for word in line.split()
        if word in targets and word != name
    ]
    return "\n".join([*body, *(_make_target(t) for t in called)])


def test_SEC_009_ci_security_job_runs_gitleaks_over_the_full_history() -> None:
    job = _ci_security_job()
    steps = job["steps"]
    checkout = next(s for s in steps if str(s.get("uses", "")).startswith("actions/checkout@"))
    assert checkout["with"]["fetch-depth"] == 0, "gitleaks must see the full history"
    runs = "\n".join(str(s.get("run", "")) for s in steps)
    assert "make security" in runs
    target = _make_target("security")
    assert re.search(r"\$\(GITLEAKS\) git .*--config \.gitleaks\.toml", target)
    assert (REPO / ".gitleaks.toml").is_file()


def test_SEC_041_ci_security_job_runs_the_production_npm_audit_at_high() -> None:
    runs = "\n".join(str(s.get("run", "")) for s in _ci_security_job()["steps"])
    assert "make security" in runs
    target = _make_target("security")
    assert "npm audit --omit=dev --audit-level=high" in target
    assert "node scripts/npm-audit-check.mjs" in target
    assert (REPO / "scripts" / "npm-audit-check.mjs").is_file()


# --- SEC-014, SEC-029, SEC-038, SEC-049: maker-checker in the database ------------------------

# (table, constraint, the two columns that must differ). Source: docs/07 §16 and the migrations.
TWO_PERSON_CHECKS: list[tuple[str, str, str, str]] = [
    # SEC-014 identity-field changes
    ("sis.change_requests", "change_requests_no_self_approval", "decided_by", "requested_by"),
    # SEC-029 offboarding and emergency break-glass; SEC-021 school break-glass approval
    (
        "platform.deployments",
        "deployments_offboard_two_person",
        "offboard_approved_by",
        "offboard_requested_by",
    ),
    (
        "platform.breakglass_requests",
        "breakglass_two_person",
        "emergency_confirmed_by_2",
        "emergency_confirmed_by_1",
    ),
    (
        "ops.break_glass_grants",
        "break_glass_grants_no_self_approval",
        "approved_by_membership",
        "membership_id",
    ),
    ("platform.operator_roles", "operator_roles_no_self_grant", "granted_by", "operator_id"),
    # SEC-038 financial integrity
    ("fin.concessions", "concessions_maker_checker", "decided_by", "requested_by"),
    ("fin.adjustments", "adjustments_maker_checker", "decided_by", "requested_by"),
    (
        "fin.receipt_cancellations",
        "receipt_cancellations_maker_checker",
        "decided_by",
        "requested_by",
    ),
    ("fin.refunds", "refunds_maker_checker", "decided_by", "requested_by"),
    # SEC-049 data-principal requests
    ("ops.privacy_requests", "privacy_requests_decided_by_other", "decided_by", "logged_by"),
    (
        "ops.privacy_requests",
        "privacy_requests_released_by_other",
        "report_released_by",
        "logged_by",
    ),
    # SEC-029 somebody is locked out (I1-5, FR-ACC-084, FR-ACC-092)
    (
        "platform.account_recoveries",
        "account_recoveries_two_person",
        "confirmed_by",
        "requested_by",
    ),
    ("platform.account_recoveries", "account_recoveries_not_own", "operator_id", "requested_by"),
    # SEC-052 incident confirmation
    ("platform.incidents", "incidents_two_people", "second_confirmed_by", "confirmed_by"),
]


@pytest.mark.db
def test_SEC_014_every_maker_checker_check_is_in_the_database(admin_engine: Engine) -> None:
    with admin_engine.connect() as c:
        rows = c.execute(
            text(
                "SELECT conrelid::regclass::text AS tbl, conname, convalidated, "
                "pg_get_constraintdef(oid) AS def FROM pg_constraint "
                "WHERE contype = 'c' AND conname = ANY(:names)"
            ),
            {"names": [name for _, name, _, _ in TWO_PERSON_CHECKS]},
        ).mappings()
        found = {(r["tbl"], r["conname"]): (r["convalidated"], r["def"]) for r in rows}
    problems = []
    for table, name, left, right in TWO_PERSON_CHECKS:
        got = found.get((table, name))
        if got is None:
            problems.append(f"{table}.{name}: missing")
            continue
        validated, definition = got
        if not validated:
            problems.append(f"{table}.{name}: NOT VALID")
        if "<>" not in definition and "IS DISTINCT FROM" not in definition.upper():
            problems.append(f"{table}.{name}: compares nothing: {definition}")
        if left and not re.search(rf"\b{left}\b\s*<>\s*\b{right}\b", definition):
            problems.append(f"{table}.{name}: expected {left} <> {right}: {definition}")
    assert not problems, "Two-person rules missing in the database: " + "; ".join(problems)
