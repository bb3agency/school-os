"""Control-plane code boundaries (ADR-0020, CLAUDE.md §4, ADR-0017; decision 2026-09-27).

``platform`` may call ``tenancy.service`` only for tenant lifecycle (register, initialise keys,
activate, suspend, reactivate, offboard, usage counts, and the school's board codes, ADR-0057)
and never reads tenant data. This test
parses every ``app/platform/**/*.py`` file and pins:

1. every ``app.*`` import: ``core``, ``authz``, ``audit`` and ``platform`` itself are free; each
   tenant-side import is listed below with the exact names it may bring in;
2. every attribute used on the imported ``tenancy`` service module (and nothing else may be
   done with that module object);
3. which files may open ``tenant_session()`` and which tenant-side relations raw SQL may name.

Changing any of these lists is a boundary change: update ADR-0020 in the same PR (or write a new
ADR if the decision changes).
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field
from pathlib import Path

import app.platform

PLATFORM_DIR = Path(app.platform.__file__).resolve().parent

FREE_PREFIXES = ("app.core", "app.authz", "app.audit", "app.platform")

TENANCY_SERVICE = "app.tenancy.service"
TENANCY_ALLOWED = frozenset(
    {
        # register + initialise keys
        "register_tenant",
        "initialise_tenant",
        # activate / suspend / reactivate / offboard (definer core.set_tenant_status)
        "activate_tenant",
        "suspend_tenant",
        "reactivate_tenant",
        "begin_offboarding",
        "set_tenant_status",
        # usage counts (definer core.tenant_usage_summary) and the fan-out over school IDs
        "tenant_usage",
        "list_tenant_ids",
        # offboard: the deletion job (ADR-0029, ADR-0020 amendment 2026-09-29). Each opens the
        # school's own tenant_session inside tenancy and returns counts and codes only.
        "tenant_data_inventory",
        "purge_tenant",
        "verify_tenant_purged",
        "destroy_tenant_keys",
        "purge_expired_audit_chain",
        # subscription: the AI answer bundle's included answers, the one number from which the
        # school's AI budget is derived (owner decision 2026-10-03; ADR-0020 amendment B3). Opens
        # the school's own tenant_session inside tenancy; takes a count in, returns a flag.
        "set_ai_answer_allowance",
        # board codes (ADR-0057, lead decision D78): the daily collector keeps
        # platform.deployments.boards current for billing's protected exam windows. Opens the
        # school's own tenant_session inside tenancy; returns board codes only.
        "tenant_board_codes",
        # offboard: legal holds in force, a count only (FR-PLT-031..034; ADR-0059 follow-up,
        # ADR-0020 amendment of D88). Opens the school's own tenant_session inside tenancy.
        "tenant_active_legal_holds",
    }
)

# Tenant-side imports other than ``app.tenancy.service``: module -> names allowed (``None`` =
# a bare ``import`` for its side effect only). Pinned as they exist on 2026-09-27.
TENANT_SIDE_IMPORTS: dict[str, frozenset[str] | None] = {
    # The input schema of core.provision_tenant (code, name, boards, tier): no tenant data.
    "app.tenancy.schemas": frozenset({"TenantProvisionIn"}),
    # Registers the system-role cloning hook for provision_dedicated (no names used).
    "app.identity.service": None,
    # The sign-in of a new school's first owner (ADR-0080 decision 7; FR-ACC-072; ADR-0020 amendment
    # of 2026-12-03). ``people`` writes schema ``auth`` and, to renew a lost first password while
    # nobody of the school has signed in, opens the school's own transaction itself. It returns the
    # sign-in name and the one-time password, once, and nothing else of the school.
    "app.identity.people": frozenset(
        {
            "check_new_name",
            "existing_account",
            "join_existing",
            "make_first_owner",
            "renew_first_owner",
        }
    ),
    "app.identity.accounts": frozenset({"Actor"}),
    "app.identity.schemas": frozenset({"CredentialOut", "Delivery", "SignInName"}),
    # Registers the owner-invitation email hook (audit.PLATFORM_EVENT_HOOKS) for
    # provision_dedicated (no names used; lead decision D62, ADR-0020 amendment 2026-11-05).
    "app.notifications.service": None,
    # FR-PLT-019 / FR-PLT-021 (lead decision D94, ADR-0020 amendment of 2026-11-16): the billing
    # e-mails of the control plane use only the e-mail transport of the invitations (provider,
    # message and error types). No template catalog, no outbox, no tenant session or table.
    "app.notifications.email": frozenset(
        {
            "EmailError",
            "EmailMessage",
            "EmailOutcomeUnknown",
            "EmailRejected",
            "EmailSender",
            "EmailUnavailable",
            "get_sender",
        }
    ),
    # Operator token verification and step-up (identity infrastructure, no tenant data).
    "app.identity.principal": frozenset(
        {"Principal", "get_operator_principal", "require_recent_auth"}
    ),
    # I1-5 (ADR-0080, ADR-0020 amendment of 2026-12-03): operators' own accounts (schema auth), the
    # break-glass hand-over, and a locked-out owner's recovery: the owners' names and sign-in state
    # and two resets, inside identity; never a student record.
    "app.identity": frozenset({"accounts", "owner_access", "support_access"}),
    # Heartbeat nonce replay stores (Valkey), shared with service tokens.
    "app.identity.service_token": frozenset(
        {"InMemoryReplayStore", "RedisReplayStore", "ReplayStore"}
    ),
    # FA-13 (ADR-0020 amendment 2026-11-13): the webhook guard and verifier registry of the
    # public surface (ADR-0047) for the Razorpay webhook of SchoolOS's own account. No tenant
    # data: the verifier resolves no school handle and the route reads platform rows only.
    "app.public.config": frozenset({"WebhookProvider"}),
    # FP-12 (ADR-0070, ADR-0020 amendment of 2026-11-15): the relay adds Meta's subscription
    # challenge for the WABA callback override; no tenant data, no school handle resolved.
    "app.public.guards": frozenset(
        {
            "WebhookCaller",
            "forget_event",
            "require_meta_verify_token",
            "require_webhook_signature",
        }
    ),
    "app.public.webhooks": frozenset(
        {
            "VerifiedWebhook",
            "WebhookRejected",
            "WebhookRequest",
            "WebhookUnknownRoute",
            "register_webhook_verifier",
            "webhook_verifier",
        }
    ),
    # Idempotency-Key replay on the KV store (ops.idempotency_keys is never touched).
    "app.ops.idempotency": frozenset(
        {
            "IdempotencyRecord",
            "IdempotencyStore",
            "KVIdempotencyStore",
            "check_key",
            "request_hash",
            "resolve_existing",
        }
    ),
}

# Files that may open ``tenant_session()`` (sos_app, RLS applies), and why.
TENANT_SESSION_FILES = frozenset(
    {
        "tenant_audit.py",  # deliver school-chain copies (audit.record) + dedupe check
        "usage.py",  # aggregate counts per school (active users, AI answers, students, files)
    }
)

# Tenant-side relations raw SQL (``text(...)``) may name, per file.
SQL_ALLOWED = frozenset(
    {
        ("tenant_audit.py", "audit.events"),  # does platform_event_id X exist? (dedupe)
        ("usage.py", "audit.events"),  # count(DISTINCT actor_id) for one day
        # questions and billable AI answers for one day (counts only; ADR-0020 B2, ADR-0038)
        ("usage.py", "kb.queries"),
        # active students, active documents and stored bytes (counts only, audit 2026-10-17 L-09;
        # ADR-0076 / ADR-0020 B9 fix this exact list, tests/platform/test_usage_meters.py:
        # per-student billing and the students/documents/storage limits need real numbers)
        ("usage.py", "sis.students"),
        ("usage.py", "kb.documents"),
        ("usage.py", "kb.document_versions"),
        # generated files in stored bytes (sizes recorded at write time, never S3; ADR-0076 as
        # amended 2026-11-16, FR-PLT-074..079): export, pre-check and print-job files until
        # their export is purged, and the full data export archive until it is purged
        ("usage.py", "ops.export_files"),
        ("usage.py", "ops.exports"),
        ("usage.py", "ops.tenant_exports"),
        ("service.py", "core.current_subscription"),  # definer, own school's billing
        ("repository.py", "core.create_owner_invite"),  # definer, first owner invite
    }
)
_RELATION = re.compile(r"\b(core|sis|kb|ops|audit|fin|msg)\.([a-z_][a-z0-9_]*)")


@dataclass
class Findings:
    imports: dict[str, set[str | None]] = field(default_factory=dict)
    tenancy_attrs: set[str] = field(default_factory=set)
    tenancy_misuse: list[str] = field(default_factory=list)
    tenant_session_files: set[str] = field(default_factory=set)
    sql_relations: set[tuple[str, str]] = field(default_factory=set)


def _sources() -> list[tuple[str, str]]:
    return [
        (str(path.relative_to(PLATFORM_DIR)), path.read_text("utf-8"))
        for path in sorted(PLATFORM_DIR.rglob("*.py"))
    ]


def _text_arg(node: ast.Call) -> str | None:
    if not node.args:
        return None
    arg = node.args[0]
    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
        return arg.value
    return None


def _scan(sources: list[tuple[str, str]]) -> Findings:  # noqa: PLR0912
    """One pass over each module's AST (``sources`` = [(relative path, source)])."""
    out = Findings()
    for rel, source in sources:
        tree = ast.parse(source, filename=rel)
        tenancy_aliases: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("app"):
                for alias in node.names:
                    full = f"{node.module}.{alias.name}"
                    if full == TENANCY_SERVICE:
                        tenancy_aliases.add(alias.asname or alias.name)
                        out.imports.setdefault(TENANCY_SERVICE, set())
                    elif node.module == TENANCY_SERVICE:
                        out.imports.setdefault(TENANCY_SERVICE, set()).add(alias.name)
                        out.tenancy_attrs.add(alias.name)
                    else:
                        out.imports.setdefault(node.module, set()).add(alias.name)
                    if alias.name == "tenant_session":
                        out.tenant_session_files.add(rel)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith("app"):
                        out.imports.setdefault(alias.name, set()).add(None)
                        if alias.name == TENANCY_SERVICE and alias.asname:
                            tenancy_aliases.add(alias.asname)
            elif isinstance(node, ast.Call):
                func = node.func
                name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
                sql = _text_arg(node) if name == "text" else None
                if sql is not None:
                    for m in _RELATION.finditer(sql):
                        out.sql_relations.add((rel, f"{m.group(1)}.{m.group(2)}"))
        if not tenancy_aliases:
            continue
        attr_values = {
            id(n.value)
            for n in ast.walk(tree)
            if isinstance(n, ast.Attribute)
            and isinstance(n.value, ast.Name)
            and n.value.id in tenancy_aliases
        }
        for n in ast.walk(tree):
            if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name):
                if n.value.id in tenancy_aliases:
                    out.tenancy_attrs.add(n.attr)
            elif (
                isinstance(n, ast.Name)
                and n.id in tenancy_aliases
                and id(n) not in attr_values
                and isinstance(n.ctx, ast.Load)
            ):
                out.tenancy_misuse.append(f"{rel}:{n.lineno} uses the tenancy module as a value")
    return out


FINDINGS = _scan(_sources())


def test_ADR_0020_platform_calls_tenancy_service_only_for_lifecycle() -> None:
    assert FINDINGS.tenancy_attrs, "the scan found the tenancy calls"
    assert FINDINGS.tenancy_attrs <= TENANCY_ALLOWED, sorted(
        FINDINGS.tenancy_attrs - TENANCY_ALLOWED
    )
    assert FINDINGS.tenancy_misuse == []


def test_ADR_0020_platform_imports_only_pinned_tenant_side_modules() -> None:
    problems: list[str] = []
    for module, names in sorted(FINDINGS.imports.items(), key=lambda kv: kv[0]):
        if module.startswith(FREE_PREFIXES) or module == TENANCY_SERVICE:
            continue
        # ``from app.tenancy import service`` is recorded under the package itself.
        if module == "app.tenancy" and names <= {"service"}:
            continue
        if module not in TENANT_SIDE_IMPORTS:
            problems.append(f"{module} is not an allowed import for platform")
            continue
        allowed = TENANT_SIDE_IMPORTS[module]
        got = {n for n in names if n is not None}
        if allowed is None:
            if got:
                problems.append(f"{module}: side-effect import only, got {sorted(got)}")
        elif not got <= allowed:
            problems.append(f"{module}: {sorted(got - allowed)} not allowed")
    assert problems == []


def test_ADR_0020_platform_never_imports_tenant_repositories_or_models() -> None:
    bad = [
        m
        for m in FINDINGS.imports
        if not m.startswith("app.platform")
        and (m.endswith((".repository", ".models")) or ".repository." in m or ".models." in m)
    ]
    assert bad == []
    # Modules holding student, document or knowledge data are never imported at all.
    data_modules = ("app.students", "app.documents", "app.dq", "app.changes", "app.imports")
    assert not [m for m in FINDINGS.imports if m.startswith(data_modules)]


def test_ADR_0020_only_pinned_files_open_tenant_sessions() -> None:
    assert FINDINGS.tenant_session_files == TENANT_SESSION_FILES


def test_ADR_0020_raw_sql_names_only_pinned_tenant_relations() -> None:
    assert FINDINGS.sql_relations <= SQL_ALLOWED, sorted(FINDINGS.sql_relations - SQL_ALLOWED)
    assert ("tenant_audit.py", "audit.events") in FINDINGS.sql_relations


def test_ADR_0020_scanner_detects_violations() -> None:
    """Self-check: the same scan flags a non-lifecycle call, the module used as a value, a
    stray tenant import, a tenant_session and raw SQL on a student table."""
    source = (
        "from app.tenancy import service as tenancy\n"
        "from app.students import service as students\n"
        "from app.core.db import tenant_session\n"
        "from sqlalchemy import text\n"
        "def f(s):\n"
        "    tenancy.list_classes(s)\n"
        "    helper = tenancy\n"
        "    s.execute(text('SELECT * FROM sis.students'))\n"
    )
    found = _scan([("rogue.py", source)])
    assert found.tenancy_attrs - TENANCY_ALLOWED == {"list_classes"}
    assert found.tenancy_misuse == ["rogue.py:7 uses the tenancy module as a value"]
    assert "app.students" in found.imports
    assert "app.students" not in TENANT_SIDE_IMPORTS
    assert found.tenant_session_files == {"rogue.py"}
    assert found.sql_relations == {("rogue.py", "sis.students")}


def test_ADR_0050_incident_records_never_reach_tenant_data() -> None:
    """R3-1B: the incident module of the control plane (``incidents.py``) imports nothing from
    the tenant side, opens no tenant session and names no tenant relation; schools pull their
    notices through ``app.platform.service`` (break-glass pattern), never the other way."""
    source = (PLATFORM_DIR / "incidents.py").read_text("utf-8")
    found = _scan([("incidents.py", source)])
    tenant_side = [m for m in found.imports if not m.startswith(FREE_PREFIXES)]
    assert tenant_side == []
    assert found.tenant_session_files == set()
    assert found.sql_relations == set()
    assert "tenant_session" not in source
    # The school-side pull reads only these two functions of the control plane.
    from app.platform import service

    assert {"incident_notices_for_school", "record_incident_notice_pulled"} <= set(service.__all__)


def test_ADR_0057_board_codes_are_read_only_by_the_usage_collector() -> None:
    """Lead decision D78: only ``usage.py`` reads a school's board codes, and the protected
    windows are a copy in billing.yaml, so the control plane never imports ``app.dq``."""
    readers = {
        rel
        for rel, source in _sources()
        if "tenant_board_codes" in _scan([(rel, source)]).tenancy_attrs
    }
    assert readers == {"usage.py"}
    assert not [m for m in FINDINGS.imports if m.startswith("app.dq")]


def test_D94_billing_emails_use_only_the_email_transport() -> None:
    """FR-PLT-019, FR-PLT-021 (D94): ``billing_emails.py`` is the only control-plane file that
    imports ``app.notifications.email``; it opens no tenant session, names no tenant relation and
    calls no tenancy function. Its recipients are billing accounts (platform rows)."""
    importers = {
        rel
        for rel, source in _sources()
        if "app.notifications.email" in _scan([(rel, source)]).imports
    }
    assert importers == {"billing_emails.py"}
    found = _scan([("billing_emails.py", (PLATFORM_DIR / "billing_emails.py").read_text("utf-8"))])
    assert found.tenancy_attrs == set()
    assert found.tenant_session_files == set()
    assert found.sql_relations == set()


def test_ADR_0058_dedicated_host_applies_the_answer_only_through_pinned_paths() -> None:
    """The host side of the signed heartbeat answer (ADR-0058): ``heartbeat_apply`` reaches the
    tenant side only through ``tenancy.set_ai_answer_allowance`` (ADR-0020 B3) and writes flags
    through ``platform.flags`` (``sos_platform``); the client imports no tenant module. Neither
    opens a tenant session nor names a tenant relation."""
    for name, tenancy_calls in (
        ("heartbeat_apply.py", {"set_ai_answer_allowance"}),
        ("heartbeat_client.py", set()),
    ):
        found = _scan([(name, (PLATFORM_DIR / name).read_text("utf-8"))])
        tenant_side = {
            m for m in found.imports if not m.startswith(FREE_PREFIXES) and m != TENANCY_SERVICE
        }
        assert tenant_side == set(), name
        assert found.tenancy_attrs == tenancy_calls, name
        assert found.tenant_session_files == set(), name
        assert found.sql_relations == set(), name
