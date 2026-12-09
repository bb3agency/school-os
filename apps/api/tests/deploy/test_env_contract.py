"""Deploy configuration vs the settings contract (SEC-009, SEC-011, NFR-AVL-002, FR-PLT-016/024).

``apps/api/app/core/config.py`` is the only code that reads the environment. Every variable that
Terraform (shared tier, ECS) or ``deploy/dedicated/compose.yaml`` (dedicated tier) hands to an app
container must therefore be a known ``Settings`` name, and each container's environment must pass
the staging/prod start-up guards on its own. These tests parse the deploy files directly (no
Terraform or Docker needed) so a renamed or missing variable fails CI instead of a deploy.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
import yaml

from app.core.config import (
    DEV_SUPPLIER_GSTIN,
    DEV_SUPPLIER_NAME,
    DeploymentMode,
    Environment,
    KeyWrapperKind,
    Settings,
)
from app.identity import make_keys

REPO = Path(__file__).resolve().parents[4]
DEDICATED = REPO / "deploy" / "dedicated"
COMPOSE = DEDICATED / "compose.yaml"
ENV_TEMPLATE = DEDICATED / ".env.template"
SHARED = REPO / "infra" / "terraform" / "modules" / "shared_platform"
HOST = REPO / "infra" / "terraform" / "modules" / "dedicated_host"
CLOUD_INIT = HOST / "templates" / "cloud-init.yaml.tftpl"

APP_CONTAINERS = ("api", "worker", "beat", "migrate")
# Shared tier: the same, plus worker_pdf (queue pdf on the sandbox capacity, ADR-0025).
SHARED_TASKS = (*APP_CONTAINERS, "worker_pdf")

# Names app containers receive that are NOT Settings fields, and who reads them. Keep it short:
# anything else must be a Settings field (or be removed from the deploy files).
NOT_SETTINGS: dict[str, str] = {
    # boto3 / AWS CLI read it directly; Settings uses AWS_REGION.
    "AWS_DEFAULT_REGION": "AWS SDK default region on dedicated hosts",
    # Mount point of /var/lib/schoolos/state (backup.json from scripts/backup.sh) for the heartbeat.
    "SOS_HOST_STATE_DIR": "dedicated host state mount",
    # botocore reads it: the per-container credential_process config (audit W3-06, dedicated).
    "AWS_CONFIG_FILE": "dedicated per-container AWS credentials",
}

SYNTHETIC_KEY_SET = make_keys.key_set([make_keys.new_signing_key()])
SYNTHETIC_TENANT = "0192a0de-0000-7000-8000-00000000a001"
SYNTHETIC_DEPLOYMENT = "0192a0de-0000-7000-8000-00000000d001"


def settings_env_names() -> set[str]:
    names: set[str] = set()
    for field_name, field in Settings.model_fields.items():
        alias = field.validation_alias
        names.add(alias if isinstance(alias, str) else f"SOS_{field_name.upper()}")
    return names


# --- dedicated tier: compose ----------------------------------------------------------------------

_INTERPOLATION = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?:(:?[-?])([^}]*))?\}")


def interpolate(value: str, env: Mapping[str, str]) -> str:
    """Docker Compose variable interpolation (``${X}``, ``${X:-d}``, ``${X:?}``, ``$$``)."""

    def repl(match: re.Match[str]) -> str:
        name, op, arg = match.group(1), match.group(2), match.group(3) or ""
        current = env.get(name)
        if op in (":?", "?"):
            if current is None or (op == ":?" and current == ""):
                raise KeyError(f"compose requires {name}, which the host env does not provide")
            return current
        if op == ":-":
            return current if current else arg
        if op == "-":
            return current if current is not None else arg
        return current or ""

    return _INTERPOLATION.sub(repl, value.replace("$$", "\0")).replace("\0", "$")


def compose_doc() -> dict[str, Any]:
    doc = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))
    assert isinstance(doc, dict)
    return doc


def compose_env(service: str) -> dict[str, str]:
    services = compose_doc()["services"]
    assert isinstance(services, dict)
    env = services[service].get("environment", {})
    assert isinstance(env, dict), f"{service}: environment must be a mapping"
    return {str(k): str(v) for k, v in env.items()}


def _template_sections() -> dict[str, list[str]]:
    sections: dict[str, list[str]] = {}
    current = ""
    for line in ENV_TEMPLATE.read_text(encoding="utf-8").splitlines():
        header = re.match(r"^# --- (.+?) -+$", line)
        if header:
            current = header.group(1)
            continue
        sections.setdefault(current, []).append(line)
    return sections


def template_assignments(section_prefix: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for title, lines in _template_sections().items():
        if not title.startswith(section_prefix):
            continue
        for line in lines:
            m = re.match(r"^([A-Z][A-Z0-9_]*)=(.*)$", line)
            if m:
                out[m.group(1)] = m.group(2).strip().strip('"')
    return out


def template_secret_names() -> set[str]:
    names: set[str] = set()
    for title, lines in _template_sections().items():
        if title.startswith("secrets.env keys"):
            for line in lines:
                body = line.lstrip("#").split(":", 1)[-1]
                names.update(re.findall(r"\b[A-Z][A-Z0-9_]{2,}\b", body))
    return names


def template_derived_names() -> set[str]:
    """compose.env keys scripts/lib.sh derives from secrets (P2-06 Valkey users)."""
    names: set[str] = set()
    for title, lines in _template_sections().items():
        if title.startswith("compose.env derived keys"):
            for line in lines:
                names.update(re.findall(r"\b[A-Z][A-Z0-9]*_[A-Z0-9_]+\b", line))
    return names


def synthetic_secret(name: str) -> str:
    if name == "SOS_HEARTBEAT_KEY_ID":
        return "hb-synthetickeyidab"
    if name in ("SOS_AUTH_SIGNING_KEYS", "SOS_SUPPORT_ASSERTION_KEYS"):
        return SYNTHETIC_KEY_SET
    return f"synthetic-{name.lower().replace('_', '-')}-0123456789abcdef"


def host_secret(name: str) -> str:
    """As on a school's own server: the control plane's public assertion keys only (FR-ACC-089)."""
    if name == "SOS_SUPPORT_ASSERTION_KEYS":
        return make_keys.public_key_set(SYNTHETIC_KEY_SET)
    return synthetic_secret(name)


def dedicated_host_env() -> dict[str, str]:
    """What scripts/lib.sh renders into compose.env: host.env + version/release + secrets.env."""
    env = template_assignments("host.env")
    env.update(template_assignments("version.env"))
    env.update({name: host_secret(name) for name in template_secret_names()})
    env.update({name: synthetic_secret(name) for name in template_derived_names()})
    return env


# --- shared tier: Terraform (minimal HCL reading; enough for maps of NAME = value) ----------------


def _brace_body(text: str, start: int) -> str:
    """Body of the block whose opening ``{`` is the first one at/after ``start``."""
    open_at = text.index("{", start)
    depth = 0
    for i in range(open_at, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return text[open_at + 1 : i]
    raise ValueError("unbalanced braces")


def _attributes(body: str) -> dict[str, str]:
    """Top-level ``name = expression`` pairs of an HCL block body (nested blocks ignored)."""
    attrs: dict[str, str] = {}
    name: str | None = None
    buf: list[str] = []
    depth = 0
    for raw in body.splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", "//")):
            continue
        m = re.match(r"^([a-z_][a-z0-9_]*)\s*=\s*(.*)$", line)
        if depth == 0 and m:
            if name is not None:
                attrs[name] = "\n".join(buf)
            name, buf = m.group(1), [m.group(2)]
        elif depth == 0 and re.match(r"^[a-z_\"][\w\" -]*\{$", line):
            if name is not None:
                attrs[name] = "\n".join(buf)
            name, buf = None, []
        else:
            buf.append(line)
        depth += sum(line.count(c) for c in "{[(") - sum(line.count(c) for c in "}])")
    if name is not None:
        attrs[name] = "\n".join(buf)
    return attrs


class Hcl:
    def __init__(self, *files: Path) -> None:
        self.text = "\n".join(f.read_text(encoding="utf-8") for f in files)
        self.locals: dict[str, str] = {}
        for m in re.finditer(r"(?m)^locals\s*\{", self.text):
            self.locals.update(_attributes(_brace_body(self.text, m.start())))
        self.var_defaults: dict[str, str] = {}
        for m in re.finditer(r'(?m)^variable\s+"(\w+)"\s*\{', self.text):
            default = _attributes(_brace_body(self.text, m.start())).get("default")
            if default is not None:
                self.var_defaults[m.group(1)] = default

    def block(self, kind: str, name: str) -> dict[str, str]:
        m = re.search(rf'(?m)^{kind}\s+"{re.escape(name)}"\s*\{{', self.text)
        assert m, f'{kind} "{name}" not found'
        return _attributes(_brace_body(self.text, m.start()))

    def map_entries(self, expr: str, seen: frozenset[str] = frozenset()) -> dict[str, str]:
        """NAME => value expression for every UPPER_CASE key a map expression produces."""
        out: dict[str, str] = {}
        for ref_kind, ref in re.findall(r"\b(local|var)\.([a-z_][a-z0-9_]*)", expr):
            key = f"{ref_kind}.{ref}"
            source = self.locals if ref_kind == "local" else self.var_defaults
            if key in seen or ref not in source:
                continue
            out.update(self.map_entries(source[ref], seen | {key}))
        for m in re.finditer(r'\b([A-Z][A-Z0-9_]*)\s*=\s*("(?:[^"\\]|\\.)*"|[^,\n}]+)', expr):
            out[m.group(1)] = m.group(2).strip()
        return out

    def container_env(self, module: str) -> dict[str, str]:
        attrs = self.block("module", module)
        env = self.map_entries(attrs.get("environment", "{}"))
        env.update(self.map_entries(attrs.get("secrets", "{}")))
        return env


def shared_hcl() -> Hcl:
    return Hcl(SHARED / "main.tf", SHARED / "variables.tf")


def host_hcl() -> Hcl:
    return Hcl(HOST / "main.tf", HOST / "variables.tf")


def _hcl_literal(expr: str) -> str | None:
    m = re.fullmatch(r'"([^"$]*)"', expr.strip())
    return m.group(1) if m else None


def synthetic_value(name: str) -> str:
    """A syntactically valid, obviously synthetic value for a computed/secret variable."""
    if name.endswith("DATABASE_URL"):
        # The shape modules/secrets writes: TLS that checks the certificate and host name.
        return (
            f"postgresql+psycopg://sos_role:synthetic-{name.lower()}@db.example.test:5432/sos"
            "?sslmode=verify-full&sslrootcert=/etc/ssl/rds/global-bundle.pem"
        )
    values = {
        # The shape modules/redis writes (url_template): TLS with certificate checks.
        "SOS_REDIS_URL": "rediss://:synthetic@valkey.example.test:6379/0?ssl_cert_reqs=required",
        "SOS_BILLING_SUPPLIER_GSTIN": "37ABCDE1234F1Z5",
        "SOS_BILLING_SUPPLIER_STATE_CODE": "37",
        "SOS_BILLING_SUPPLIER_LEGAL_NAME": "Synthetic Staging Supplier Private Limited",
        "SOS_DEDICATED_TENANT_ID": SYNTHETIC_TENANT,
        "SOS_DEPLOYMENT_ID": SYNTHETIC_DEPLOYMENT,
        "AWS_REGION": "ap-south-1",
        "SOS_LOG_LEVEL": "INFO",
        # Email on (the stricter start-up path): Terraform's `email_provider` is off or ses.
        "SOS_EMAIL_PROVIDER": "ses",
        "SOS_EMAIL_FROM": "SchoolOS <no-reply@mail.example.test>",
        "SOS_EMAIL_APP_URL": "https://app.example.test",
        "SOS_EMAIL_SES_CONFIGURATION_SET": "sos-staging-email",
        "SOS_BILLING_SUPPLIER_ADDRESS": "Synthetic Plot 1; Synthetic Road; Vijayawada 520001",
        # Terraform `anthropic_zdr_confirmed` (bool, default false), rendered with tostring().
        "SOS_ANTHROPIC_ZDR_CONFIRMED": "false",
        # module.network.vpc_cidr_block (P2-07: the ALB and BFF are the trusted proxies).
        "SOS_TRUSTED_PROXIES": "10.20.0.0/16",
        "SOS_AUDIT_ARCHIVE_RETENTION_DAYS": "1096",
        # Parent pages and certificate checks on their own hosts (D29), webhooks on the staff host.
        "SOS_PUBLIC_BASE_URL": "https://my.example.test",
        "SOS_VERIFY_BASE_URL": "https://verify.example.test",
        "SOS_WEBHOOK_BASE_URL": "https://app.example.test",
    }
    if name in values:
        return values[name]
    if name.endswith("_ISSUER"):
        # "https://${var.app_domain}/auth/staff" and "/auth/operator": public https URLs.
        realm = name.removeprefix("SOS_AUTH_").removesuffix("_ISSUER").lower()
        return f"https://app.example.test/auth/{realm}"
    if name.endswith("_ARN"):
        return "arn:aws:kms:ap-south-1:111122223333:key/00000000-0000-0000-0000-000000000001"
    return synthetic_secret(name)


def terraform_container_env(module: str, env: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for name, expr in shared_hcl().container_env(module).items():
        literal = _hcl_literal(expr)
        if expr.strip() == "var.env":
            out[name] = env
        elif literal is not None:
            out[name] = literal
        else:
            out[name] = synthetic_value(name)
    return out


def build_settings(monkeypatch: pytest.MonkeyPatch, env: Mapping[str, str]) -> Settings:
    """Settings from exactly ``env`` (the test process's own SOS_* variables are removed)."""
    for name in list(os.environ):
        if name.startswith("SOS_") or name in ("AWS_REGION", "AWS_DEFAULT_REGION"):
            monkeypatch.delenv(name)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    return Settings()


# --- names ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("service", APP_CONTAINERS)
def test_SEC_009_dedicated_compose_passes_only_settings_names(service: str) -> None:
    known = settings_env_names() | set(NOT_SETTINGS)
    unknown = set(compose_env(service)) - known
    assert not unknown, f"compose service {service} sets names config.py never reads: {unknown}"


@pytest.mark.parametrize("module", SHARED_TASKS)
def test_SEC_009_shared_tier_tasks_pass_only_settings_names(module: str) -> None:
    names = set(shared_hcl().container_env(module))
    assert names, f"no environment parsed for module {module}"
    unknown = names - settings_env_names() - set(NOT_SETTINGS)
    assert not unknown, f"ECS task {module} sets names config.py never reads: {unknown}"


def test_SEC_009_allowlist_entries_are_really_used() -> None:
    used: set[str] = set()
    for service in APP_CONTAINERS:
        used |= set(compose_env(service))
    for module in SHARED_TASKS:
        used |= set(shared_hcl().container_env(module))
    stale = set(NOT_SETTINGS) - used
    assert not stale, f"remove stale NOT_SETTINGS entries: {stale}"
    assert not set(NOT_SETTINGS) & settings_env_names(), "allowlisted names are Settings fields"


# --- start-up guards per container ----------------------------------------------------------------


@pytest.mark.parametrize("service", APP_CONTAINERS)
def test_NFR_AVL_002_dedicated_containers_start_in_prod(
    service: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    host_env = dedicated_host_env()
    env = {k: interpolate(v, host_env) for k, v in compose_env(service).items()}
    settings = build_settings(monkeypatch, env)  # raises if a start-up guard refuses
    assert settings.env is Environment.PROD
    assert settings.deployment_mode is DeploymentMode.DEDICATED
    assert settings.key_wrapper is KeyWrapperKind.KMS
    assert settings.kms_data_key_arn, "SOS_KEY_WRAPPER=kms needs SOS_KMS_DATA_KEY_ARN"
    assert settings.audit_signing_key_arn, "audit archives are signed (FR-AUD-004)"
    # Heartbeat identity (FR-PLT-024): beat schedules it, the worker sends it.
    assert settings.control_plane_url
    assert settings.deployment_id
    assert settings.dedicated_tenant_id
    assert settings.heartbeat_key_id
    assert settings.heartbeat_key is not None
    assert settings.version != "0.0.0-dev"
    if service == "migrate":
        assert "dev-only" not in settings.migrator_database_url.get_secret_value()


@pytest.mark.parametrize("env", ["staging", "prod"])
@pytest.mark.parametrize("module", SHARED_TASKS)
def test_NFR_AVL_002_shared_tier_tasks_start(
    module: str, env: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = build_settings(monkeypatch, terraform_container_env(module, env))
    assert settings.env.value == env
    assert settings.deployment_mode is DeploymentMode.SHARED
    assert settings.key_wrapper is KeyWrapperKind.KMS
    assert settings.kms_data_key_arn, "SOS_KEY_WRAPPER=kms needs SOS_KMS_DATA_KEY_ARN"
    assert settings.audit_signing_key_arn, "audit archives are signed (FR-AUD-004)"
    assert settings.billing_supplier_gstin != DEV_SUPPLIER_GSTIN
    assert settings.billing_supplier_legal_name != DEV_SUPPLIER_NAME
    assert settings.version != "0.0.0-dev"
    if module == "migrate":
        assert "dev-only" not in settings.migrator_database_url.get_secret_value()


# --- every setting has a way in (FR-INF-004) -----------------------------------------------------

# Settings no deployment sets: the default is the production value, or they are local/ci only.
# A new field of Settings must be wired in both tiers or get a line here with its reason.
DEFAULT_IS_RIGHT: dict[str, str] = {
    "SOS_CLAMAV_TIMEOUT_S": "tuning; code default",
    "SOS_DB_POOL_SIZE": "tuning; code default",
    "SOS_DB_STATEMENT_TIMEOUT_MS": "tuning; code default",
    "SOS_WORKER_STATEMENT_TIMEOUT_MS": "tuning; code default",
    "SOS_DOCUMENTS_ALLOWED_KINDS": "product limits; code default",
    "SOS_DOCUMENTS_DOWNLOAD_URL_TTL_S": "product limits; code default",
    "SOS_DOCUMENTS_IMPORT_ALLOWED_KINDS": "product limits; code default",
    "SOS_DOCUMENTS_IMPORT_MAX_UPLOAD_BYTES": "product limits; code default",
    "SOS_DOCUMENTS_MAX_UPLOAD_BYTES": "product limits; code default",
    "SOS_DOCUMENTS_UPLOAD_URL_TTL_S": "product limits; code default",
    "SOS_EXTRACTION_LOW_CONFIDENCE_THRESHOLD": "tuning; code default",
    "SOS_EXTRACTION_PROVIDER": "unset = not-configured outside local/ci (OCR waits on the owner)",
    "SOS_KB_PROVIDER_MODE": "unset = live; fake is refused in staging/prod",
    "SOS_MESSAGING_PROVIDER_MODE": "unset = live; fake is refused in staging/prod",
    "SOS_PAYMENTS_PROVIDER_MODE": "unset = live; fake is refused in staging/prod",
    "SOS_PLATFORM_PAYMENTS_PROVIDER_MODE": "unset = live; fake is refused in staging/prod",
    "SOS_LLM_VERIFY_CACHE_CONFIG": "must stay on in staging/prod",
    "SOS_RATE_LIMIT_ENABLED": "must stay on in staging/prod",
    "SOS_LOCAL_DEV_MASTER_KEY": "local/ci key wrapper only",
    "SOS_S3_ENDPOINT_URL": "SeaweedFS locally and in CI only",
    "SOS_S3_PRESIGN_ENDPOINT_URL": "SeaweedFS locally and in CI only",
    "SOS_AUTH_LOCAL_MFA": "required is the default; anything else is refused outside local/ci",
    "SOS_DEMO_PASSWORD": "made-up people of the seeders; refused outside local/ci",
    "SOS_PDF_BROWSER": "another installed browser for PDFs; refused outside local/ci",
    "SOS_EMAIL_OUTBOX_DIR": "e-mails as files for a developer; refused outside local/ci",
    "SOS_HEARTBEAT_ANSWER_UNSIGNED_OK": "one-release transition switch (ADR-0058)",
    "SOS_OTEL_EXPORTER_OTLP_ENDPOINT": "no collector is deployed yet (docs/11)",
    "SOS_TELUGU_ENABLED": "hidden until the owner decides (ADR-0036)",
}
# Secrets an operator adds to the shared tier through operator_secrets and operator_secret_env.
SHARED_OPERATOR_SECRETS = {
    "SOS_LLM_GCP_CREDENTIALS_JSON",
    "SOS_META_APP_SECRET",
    "SOS_META_WEBHOOK_VERIFY_TOKEN",
    "SOS_RAZORPAY_PARTNER_CLIENT_SECRET",
    "SOS_PLATFORM_RAZORPAY_KEY_SECRET",
    "SOS_PLATFORM_RAZORPAY_WEBHOOK_SECRET",
}
DEDICATED_ONLY = {
    "SOS_CONTROL_PLANE_URL",
    "SOS_DEPLOYMENT_ID",
    "SOS_DEDICATED_TENANT_ID",
    "SOS_HEARTBEAT_KEY",
    "SOS_HEARTBEAT_KEY_ID",
    "SOS_WHATSAPP_RELAY_ENABLED",
    "SOS_WHATSAPP_RELAY_CALLBACK_URL",
    "SOS_WHATSAPP_RELAY_PRIVATE_KEY",
}
SHARED_ONLY: dict[str, str] = {
    "SOS_BILLING_SUPPLIER_ADDRESS": "invoices (control plane)",
    "SOS_BILLING_SUPPLIER_GSTIN": "invoices (control plane)",
    "SOS_BILLING_SUPPLIER_LEGAL_NAME": "invoices (control plane)",
    "SOS_BILLING_SUPPLIER_STATE_CODE": "invoices (control plane)",
    "SOS_PLATFORM_INVOICE_BUCKET": "invoices (control plane)",
    "SOS_PLATFORM_PAYMENTS_ENABLED": "SchoolOS's own invoices",
    "SOS_PLATFORM_RAZORPAY_KEY_ID": "SchoolOS's own invoices",
    "SOS_PLATFORM_RAZORPAY_KEY_SECRET": "SchoolOS's own invoices",
    "SOS_PLATFORM_RAZORPAY_WEBHOOK_SECRET": "SchoolOS's own invoices",
    "SOS_WHATSAPP_RELAY_SERVER_ENABLED": "relay server (control plane)",
    "SOS_META_APP_ID": "ADR-0070: no Meta app on a host",
    "SOS_META_APP_SECRET": "ADR-0070: no Meta app on a host",
    "SOS_META_EMBEDDED_SIGNUP_CONFIG_ID": "ADR-0070: no Meta app on a host",
    "SOS_META_GRAPH_API_VERSION": "pinned in app/messaging/config.yaml",
    # Online fee payments on a dedicated host wait for the webhook route (ADR-0072 follow-up 3).
    "SOS_WEBHOOK_BASE_URL": "ADR-0072 follow-up 3",
    "SOS_RAZORPAY_MANUAL_KEYS_ALLOWED": "ADR-0072 follow-up 3",
    "SOS_RAZORPAY_OAUTH_MODE": "ADR-0072 follow-up 3",
    "SOS_RAZORPAY_OAUTH_REDIRECT_URI": "ADR-0072 follow-up 3",
    "SOS_RAZORPAY_PARTNER_CLIENT_ID": "ADR-0072 follow-up 3",
    "SOS_RAZORPAY_PARTNER_CLIENT_SECRET": "ADR-0072 follow-up 3",
    # Staff invitation email needs an SES identity per host account: not built (docs/10 §15.1).
    "SOS_EMAIL_PROVIDER": "no SES on a host",
    "SOS_EMAIL_FROM": "no SES on a host",
    "SOS_EMAIL_SES_CONFIGURATION_SET": "no SES on a host",
    "SOS_KB_CONTEXTUAL_CHUNKS": "the value in retrieval.yaml",
    "SOS_KB_RERANK": "the value in retrieval.yaml",
    "SOS_CLAMAV_PORT": "the clamav service's port, the default",
    "SOS_HEARTBEAT_ACCEPT_V1_SIGNATURE": "set false on the control plane first (ADR-0058)",
}


def app_settings_allowlist() -> set[str]:
    """The names ``var.app_settings`` accepts (its validation, modules/shared_platform)."""
    text = shared_hcl().text
    start = text.index('variable "app_settings"')
    body = _brace_body(text, start)
    return set(re.findall(r'"(SOS_[A-Z0-9_]+)"', body.split("setsubtract", 1)[1].split("])", 1)[0]))


def test_FR_INF_004_app_settings_are_known_and_never_secret() -> None:
    allowed = app_settings_allowlist()
    assert allowed, "no names parsed from var.app_settings"
    assert allowed <= settings_env_names()
    for field_name, field in Settings.model_fields.items():
        if f"SOS_{field_name.upper()}" in allowed:
            assert "SecretStr" not in str(field.annotation), f"{field_name} is a secret"
    hcl = shared_hcl()
    for module in ("api", "worker"):
        assert "local.feature_env" in hcl.block("module", module)["environment"], module
    assert "var.app_settings" in hcl.locals["feature_env"]


def test_FR_INF_004_every_setting_can_be_set_on_the_shared_tier() -> None:
    passed: set[str] = set()
    for module in SHARED_TASKS:
        passed |= set(shared_hcl().container_env(module))
    reachable = passed | app_settings_allowlist() | SHARED_OPERATOR_SECRETS
    missing = settings_env_names() - reachable - set(DEFAULT_IS_RIGHT) - DEDICATED_ONLY
    assert missing == set(), f"no way to set these in staging/prod: {sorted(missing)}"
    assert not reachable & set(DEFAULT_IS_RIGHT), "stale DEFAULT_IS_RIGHT entries"


def test_FR_INF_004_every_setting_can_be_set_on_a_dedicated_host() -> None:
    passed: set[str] = set()
    for service in APP_CONTAINERS:
        passed |= set(compose_env(service))
    missing = settings_env_names() - passed - set(DEFAULT_IS_RIGHT) - set(SHARED_ONLY)
    assert missing == set(), f"no way to set these on a dedicated host: {sorted(missing)}"
    stale = passed & (set(SHARED_ONLY) | set(DEFAULT_IS_RIGHT))
    assert not stale, f"passed, so not shared-only: {sorted(stale)}"


@pytest.mark.parametrize("env_dir", ["staging", "prod"])
def test_FR_INF_004_envs_pass_hosts_settings_and_secrets_through(env_dir: str) -> None:
    root = REPO / "infra" / "terraform" / "envs" / env_dir
    platform = Hcl(root / "main.tf", root / "variables.tf").block("module", "platform")
    for name in (
        "public_domain",
        "verify_domain",
        "app_settings",
        "operator_secrets",
        "operator_secret_env",
    ):
        assert platform.get(name) == f"var.{name}", name


# --- the web container (FR-INF-004) --------------------------------------------------------------

WEB_SRC = REPO / "apps" / "web" / "src"
# Read by the web but set by neither tier: Node/Next.js themselves, tests, or the dormant Telugu UI.
WEB_NOT_DEPLOYED = {
    "CI",
    "NEXT_RUNTIME",
    "TZ",
    "SOS_TELUGU_ENABLED",
    "SOS_WEB_TEST_LOGS",
}
# What apps/web/src/server/config.ts requires at start-up, in both tiers.
WEB_REQUIRED = {
    "APP_BASE_URL",
    "SESSION_SECRET",
    "SOS_SERVICE_TOKEN_KEY",
    "REDIS_URL",
    "API_INTERNAL_URL",
}


def web_env_names() -> set[str]:
    """Environment names the web server code reads (``env.X``, ``env["X"]``, config.ts helpers)."""
    names: set[str] = set()
    for path in sorted(WEB_SRC.rglob("*.ts*")):
        if ".test." in path.name:
            continue
        text = path.read_text(encoding="utf-8")
        names |= set(re.findall(r"\benv\.([A-Z][A-Z0-9_]+)\b", text))
        names |= set(re.findall(r"\benv\[[\"']([A-Z][A-Z0-9_]+)[\"']\]", text))
    config = (WEB_SRC / "server" / "config.ts").read_text(encoding="utf-8")
    names |= set(re.findall(r'"([A-Z_]+_SECRET)"', config))
    return names


def test_FR_INF_004_web_gets_what_its_code_reads_in_both_tiers() -> None:
    shared = set(shared_hcl().container_env("web"))
    dedicated = set(compose_env("web"))
    read = web_env_names()
    assert read | {"REDIS_URL", "SOS_SERVICE_TOKEN_KEY"} >= WEB_REQUIRED
    assert shared >= WEB_REQUIRED
    assert dedicated >= WEB_REQUIRED
    # The host's own mode and domain, and where the admin panel is (break-glass, FR-ACC-086).
    dedicated_only = {"SOS_DEPLOYMENT_MODE", "SOS_CUSTOM_DOMAIN", "SOS_CONTROL_PLANE_URL"}
    missing = read - shared - WEB_NOT_DEPLOYED - dedicated_only
    assert missing == set(), f"the web task never gets {sorted(missing)}"
    missing = read - dedicated - WEB_NOT_DEPLOYED - set(PUBLIC_SITE)
    assert missing == set(), f"the dedicated web container never gets {sorted(missing)}"
    for tier, passed in (("shared", shared), ("dedicated", dedicated)):
        unread = passed - read - WEB_REQUIRED - {"SOS_ENV"}
        assert unread == set(), f"{tier}: the web never reads {sorted(unread)}"


# --- our own sign-in (ADR-0080; FR-ACC-050..053) -------------------------------------------------

AUTH_WORKER_SECRETS = ("SOS_AUTH_DATABASE_URL", "SOS_AUTH_SECRET")
AUTH_API_SECRETS = (*AUTH_WORKER_SECRETS, "SOS_AUTH_SIGNING_KEYS", "SOS_SUPPORT_ASSERTION_KEYS")
AUTH_ISSUERS = ("SOS_AUTH_STAFF_ISSUER", "SOS_AUTH_OPERATOR_ISSUER")
# Who gets which secret, in both tiers. The api signs tokens; the worker delivers auth.events and
# derives emailed links; nobody else checks a password or a token, so nobody else gets anything.
AUTH_SECRETS_OF: dict[str, tuple[str, ...]] = {
    "api": AUTH_API_SECRETS,
    "worker": AUTH_WORKER_SECRETS,
    "worker_pdf": (),
    "beat": (),
    "migrate": (),
    "web": (),
}


def auth_secret_keys() -> set[str]:
    """The JSON keys of a dedicated host's sign-in secret (modules/dedicated_host)."""
    text = host_hcl().text
    body = _brace_body(text, text.index('resource "aws_secretsmanager_secret_version" "auth"'))
    return set(re.findall(r"\b(SOS_[A-Z_]+)\s*=", body))


def _is_auth(name: str) -> bool:
    return name.startswith("SOS_AUTH_") or name == "SOS_SUPPORT_ASSERTION_KEYS"


@pytest.mark.parametrize("module", sorted(AUTH_SECRETS_OF))
def test_FR_ACC_051_shared_tier_gives_each_task_only_its_sign_in_secrets(module: str) -> None:
    hcl = shared_hcl()
    attrs = hcl.block("module", module)
    secrets = {n for n in hcl.map_entries(attrs["secrets"]) if _is_auth(n)}
    assert secrets == set(AUTH_SECRETS_OF[module])
    environment = {n for n in hcl.map_entries(attrs["environment"]) if _is_auth(n)}
    expected = set() if module == "web" else set(AUTH_ISSUERS)
    assert environment == expected, "the issuers are names, not secrets; everything else is"


@pytest.mark.parametrize("service", ["api", "worker", "beat", "migrate", "web"])
def test_FR_ACC_051_a_dedicated_host_gives_each_container_only_its_sign_in_secrets(
    service: str,
) -> None:
    names = {n for n in compose_env(service) if _is_auth(n)}
    expected = set(AUTH_SECRETS_OF[service]) | (set() if service == "web" else set(AUTH_ISSUERS))
    assert names == expected


def test_FR_ACC_051_the_execution_roles_can_read_what_the_tasks_are_given_and_no_more() -> None:
    """ECS reads a task's secrets with the execution role, whose policy lists ``secret_arns``."""
    hcl = shared_hcl()
    assert "local.auth_api_secret_arns" in hcl.block("module", "api")["secret_arns"]
    assert "local.auth_worker_secret_arns" in hcl.block("module", "worker")["secret_arns"]
    for module in ("web", "worker_pdf", "beat", "migrate"):
        arns = hcl.block("module", module)["secret_arns"]
        assert "auth" not in arns, module
    worker = hcl.locals["auth_worker_secret_arns"]
    assert "auth_signing_keys" not in worker
    assert "support_assertion_keys" not in worker


def test_FR_ACC_053_the_sign_in_secret_is_never_regenerated_by_terraform() -> None:
    """``generated_secret_version`` and ``random_secrets`` throw the old value away. The sign-in
    secret is the password pepper: that would lock every person out."""
    generated = host_hcl().locals["generated_keys"]
    assert "SOS_AUTH_DB_PASSWORD" in generated  # a role password like the others
    assert "SOS_AUTH_SECRET" not in generated
    assert "SOS_AUTH_SIGNING_KEYS" not in generated
    secrets = shared_hcl().block("module", "secrets")
    assert "auth" not in secrets["random_secrets"]
    assert "local.auth_operator_secrets" in secrets["operator_secrets"]
    # Terraform's placeholder is refused by the code and, on a host, by fetch-secrets.sh.
    with pytest.raises(make_keys.Refused):
        make_keys.entries(make_keys.SECRET, "__SET_ME__")


@pytest.mark.parametrize("env_dir", ["staging", "prod"])
def test_FR_ACC_052_the_sign_in_secrets_have_a_copy_in_hyderabad(env_dir: str) -> None:
    root = REPO / "infra" / "terraform" / "envs" / env_dir
    hcl = Hcl(root / "main.tf", root / "variables.tf")
    replica = hcl.block("module", "platform")["auth_secrets_replica"]
    assert '"ap-south-2"' in replica
    assert 'module.kms_dr.key_arns["secrets"]' in replica, "not the key of the database backups"
    host = host_hcl().text
    body = _brace_body(host, host.index('resource "aws_secretsmanager_secret" "auth"'))
    assert re.search(r"replica \{\s*region\s*= var\.backup_region", body)


def test_FR_ACC_050_both_tiers_create_the_sign_in_role_with_its_own_password() -> None:
    bootstrap = (REPO / "infra" / "db" / "bootstrap.sql").read_text(encoding="utf-8")
    assert ":'auth_password'" in bootstrap
    command = shared_hcl().block("module", "db_bootstrap")["command"]
    assert "getenv auth_password SOS_AUTH_PASSWORD" in command
    assert 'username = "sos_auth"' in (
        REPO / "infra/terraform/modules/secrets/variables.tf"
    ).read_text("utf-8")
    service = compose_doc()["services"]["db-bootstrap"]
    assert "getenv auth_password SOS_AUTH_DB_PASSWORD" in service["command"][0]
    assert service["environment"]["SOS_AUTH_DB_PASSWORD"] == "${SOS_AUTH_DB_PASSWORD:?}"
    local = (REPO / "infra" / "docker" / "db-init.sh").read_text(encoding="utf-8")
    assert "-v auth_password=" in local
    for service_name in ("api", "worker"):
        assert "//sos_auth:" in compose_env(service_name)["SOS_AUTH_DATABASE_URL"]


def test_FR_ACC_050_break_glass_is_off_on_a_host_until_the_public_keys_are_pinned() -> None:
    """SEC-021, ADR-0080 decision 11: a new host has no support keys (fail closed), and what it gets
    later holds no private half."""
    text = host_hcl().text
    body = _brace_body(text, text.index('resource "aws_secretsmanager_secret_version" "auth"'))
    assert 'SOS_SUPPORT_ASSERTION_KEYS = ""' in body
    assert compose_env("api")["SOS_SUPPORT_ASSERTION_KEYS"] == "${SOS_SUPPORT_ASSERTION_KEYS:-}"


@pytest.mark.parametrize("env", ["staging", "prod"])
def test_FR_ACC_050_the_shared_api_and_worker_pass_their_sign_in_checks(
    env: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    api = build_settings(monkeypatch, terraform_container_env("api", env))
    assert api.checked_auth_database_url()
    assert api.checked_auth_secret()
    assert api.checked_auth_signing_keys() == SYNTHETIC_KEY_SET
    worker = build_settings(monkeypatch, terraform_container_env("worker", env))
    assert worker.checked_auth_database_url()
    assert worker.checked_auth_secret()
    with pytest.raises(ValueError, match="SOS_AUTH_SIGNING_KEYS"):
        worker.checked_auth_signing_keys()


def test_FR_ACC_050_a_dedicated_api_and_worker_pass_their_sign_in_checks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    host_env = dedicated_host_env()
    for service in ("api", "worker"):
        env = {k: interpolate(v, host_env) for k, v in compose_env(service).items()}
        settings = build_settings(monkeypatch, env)
        assert settings.checked_auth_database_url()
        assert settings.checked_auth_secret()
        assert settings.auth_staff_issuer == f"https://{host_env['SOS_PUBLIC_HOST']}/auth/staff"
        assert settings.auth_operator_issuer == f"{host_env['SOS_CONTROL_PLANE_URL']}/auth/operator"
        # The name a break-glass hand-over must carry is the host's own, as the web's (FR-ACC-086).
        assert settings.app_origin == interpolate(compose_env("web")["APP_BASE_URL"], host_env)


# Names a deploy file may never mention again (FR-ACC-050). GitHub's own sign-in to AWS is another
# thing (modules/ci_oidc, its variables and the workflows' "GitHub OIDC" comments).
OUTSIDE_PROVIDER = re.compile(r"cognito|oidc", re.IGNORECASE)
GITHUB_TO_AWS = re.compile(
    r"ci_oidc|github_oidc_provider|create_oidc_provider|existing_oidc_provider_arn"
    r"|GitHub OIDC|credentials \(OIDC\)",
    re.IGNORECASE,
)


def test_FR_ACC_050_no_deploy_file_names_an_outside_sign_in_provider() -> None:
    files = [REPO / n for n in ("docker-compose.yml", ".env.example", "Makefile", "scripts/dev.py")]
    for folder in ("deploy", "infra", ".github"):
        files += [p for p in (REPO / folder).rglob("*") if p.is_file()]
    found = []
    for path in files:
        # __pycache__: left beside deploy/dedicated/security/derive-seccomp.py by the test loading
        # it, unless Python is told to write no bytecode (FR-QA5-003).
        ignored = {"ci_oidc", ".terraform", "__pycache__"}
        if ignored & set(path.parts) or path.suffix == ".pem":
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if "strcontains(" in line:
                continue  # a Terraform test that checks the same thing
            if OUTSIDE_PROVIDER.search(GITHUB_TO_AWS.sub("", line)):
                found.append(f"{path.relative_to(REPO).as_posix()}:{number}")
    assert found == []


# --- staff invitation email (US-102, FR-IAM-013) --------------------------------------------------


def test_US_102_email_settings_reach_only_api_and_worker() -> None:
    """The api queues invitation emails and the worker sends them (notifications.send_email);
    staging/prod refuse the fake provider and non-https links, so the link is the https app URL."""
    hcl = shared_hcl()
    email = hcl.map_entries(hcl.locals["email_env"])
    assert email["SOS_EMAIL_PROVIDER"] == "var.email_provider"
    assert email["SOS_EMAIL_APP_URL"] == '"https://${var.app_domain}"'
    assert "module.ses" in email["SOS_EMAIL_SES_CONFIGURATION_SET"]
    assert "off" in hcl.var_defaults["email_provider"]
    for module in ("api", "worker"):
        assert "local.email_env" in hcl.block("module", module)["environment"], module
        assert "SOS_EMAIL_PROVIDER" in hcl.container_env(module)
    for module in ("worker_pdf", "beat", "migrate"):
        assert "SOS_EMAIL_PROVIDER" not in hcl.container_env(module), module


def test_FR_ACC_050_slips_and_hand_overs_name_the_real_address_without_email_too() -> None:
    """Found in X1-2: with email off (the default) the shared tier's api did not know its own
    address, so a slip told people to sign in at localhost and a support hand-over went there."""
    terraform = (SHARED / "main.tf").read_text(encoding="utf-8")
    always = terraform.split("email_env = merge(", 1)[1].split("var.email_from == null", 1)[0]
    assert 'SOS_EMAIL_APP_URL  = "https://${var.app_domain}"' in always
    app_env = compose_doc()["x-app-env"]
    assert app_env["SOS_EMAIL_APP_URL"] == "https://${SOS_PUBLIC_HOST:?}"


# --- Claude safety lock (owner decision 2026-10-01; docs/10 §11) ---------------------------------


@pytest.mark.parametrize("module", SHARED_TASKS)
def test_SEC_020_shared_tier_tasks_get_the_anthropic_zdr_confirmation(module: str) -> None:
    """Every app container runs the start-up lock (API and every Celery process), so each gets
    SOS_ANTHROPIC_ZDR_CONFIRMED from the Terraform variable, which defaults to false."""
    hcl = shared_hcl()
    assert hcl.container_env(module).get("SOS_ANTHROPIC_ZDR_CONFIRMED") == (
        "tostring(var.anthropic_zdr_confirmed)"
    )
    assert hcl.var_defaults["anthropic_zdr_confirmed"] == "false"


@pytest.mark.parametrize("service", APP_CONTAINERS)
def test_SEC_020_dedicated_anthropic_zdr_confirmation_defaults_to_false(
    service: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert compose_env(service).get("SOS_ANTHROPIC_ZDR_CONFIRMED") == (
        "${SOS_ANTHROPIC_ZDR_CONFIRMED:-false}"
    )
    host_env = dedicated_host_env()
    env = {k: interpolate(v, host_env) for k, v in compose_env(service).items()}
    assert build_settings(monkeypatch, env).anthropic_zdr_confirmed is False


# --- public marketing site (shared tier only; docs/17 §5.6, docs/10 §11) ------------------------

PUBLIC_SITE = {
    "SOS_PUBLIC_CONTACT_EMAIL": "public_contact_email",
    "SOS_PUBLIC_COMPANY_NAME": "public_company_name",
    "SOS_PUBLIC_COMPANY_ADDRESS": "public_company_address",
    "SOS_PUBLIC_WHATSAPP_NUMBER": "public_whatsapp_number",
}


def test_SEC_009_shared_tier_web_gets_the_public_site_settings() -> None:
    """apps/web/src/features/marketing/settings.ts reads these at request time; empty = hidden."""
    hcl = shared_hcl()
    environment = hcl.map_entries(hcl.block("module", "web")["environment"])
    for name, variable in PUBLIC_SITE.items():
        assert environment.get(name) == f"var.{variable}", name
        assert hcl.var_defaults[variable] == '""', f"{variable} must default to empty (hidden)"
    secrets = hcl.map_entries(hcl.block("module", "web")["secrets"])
    assert not set(PUBLIC_SITE) & set(secrets), "public site settings are not secrets"
    for module in SHARED_TASKS:
        assert not set(PUBLIC_SITE) & set(hcl.container_env(module)), module


@pytest.mark.parametrize("env_dir", ["staging", "prod"])
def test_SEC_009_envs_pass_the_public_site_settings_through(env_dir: str) -> None:
    root = REPO / "infra" / "terraform" / "envs" / env_dir
    hcl = Hcl(root / "main.tf", root / "variables.tf")
    platform = hcl.block("module", "platform")
    example = (root / "terraform.tfvars.example").read_text(encoding="utf-8")
    for variable in PUBLIC_SITE.values():
        assert platform.get(variable) == f"var.{variable}", variable
        assert hcl.var_defaults[variable] == '""', variable
        assert re.search(rf"(?m)^# {variable}\s+=", example), f"commented example for {variable}"


def test_SEC_009_dedicated_hosts_do_not_get_the_public_site_settings() -> None:
    """Marketing pages answer 404 on a dedicated host (docs/17 §5.6)."""
    assert not set(PUBLIC_SITE) & set(compose_env("web"))


def test_SEC_009_guard_really_refuses_a_bare_task(monkeypatch: pytest.MonkeyPatch) -> None:
    """The check above is meaningful: SOS_ENV alone (the old beat/migrate env) is refused."""
    with pytest.raises(ValueError, match="local-dev"):
        build_settings(monkeypatch, {"SOS_ENV": "prod", "SOS_LOG_LEVEL": "INFO"})


# --- dedicated host: Terraform <-> template <-> compose -------------------------------------------


def _cloud_init_host_env() -> set[str]:
    text = CLOUD_INIT.read_text(encoding="utf-8")
    start = text.index("path: /etc/schoolos/host.env")
    end = text.index("- path:", start + 1)
    return set(re.findall(r"(?m)^\s+([A-Z][A-Z0-9_]*)=", text[start:end]))


def test_SEC_009_cloud_init_host_env_matches_template() -> None:
    rendered = _cloud_init_host_env()
    # cloud-init also seeds the first release's SOS_VERSION; version.env overrides it later.
    documented = set(template_assignments("host.env")) | {"SOS_VERSION"}
    assert rendered == documented, {
        "rendered_not_documented": rendered - documented,
        "documented_not_rendered": documented - rendered,
    }


def test_SEC_009_host_secret_keys_match_template() -> None:
    hcl = host_hcl()
    generated = set(re.findall(r'"([A-Z][A-Z0-9_]*)"', hcl.locals["generated_keys"]))
    operator = set(re.findall(r'"([A-Z][A-Z0-9_]*)"', hcl.var_defaults["operator_secret_keys"]))
    auth = auth_secret_keys()
    assert generated
    assert operator
    assert auth == set(AUTH_API_SECRETS) - {"SOS_AUTH_DATABASE_URL"}
    assert generated | operator | auth == template_secret_names()
    ids = hcl.text.split("secret_json_ids", 1)[1].splitlines()[0]
    for resource in ("generated", "operator", "auth"):
        assert f"aws_secretsmanager_secret.{resource}.arn" in ids, "fetch-secrets.sh reads it"


def test_SEC_009_compose_needs_only_what_the_host_provides() -> None:
    host_env = dedicated_host_env()
    for service, spec in compose_doc()["services"].items():
        for value in (spec.get("environment") or {}).values():
            interpolate(str(value), host_env)  # KeyError names the missing variable
        assert service


@pytest.mark.parametrize("compose_file", ["compose.yaml", "compose.walg.yaml"])
def test_SEC_009_every_compose_variable_without_a_default_is_provided(compose_file: str) -> None:
    """Anywhere in the dedicated compose files (environment, commands, limits, images), a
    ``${X}`` or ``${X:?}`` with no default must be a name scripts/lib.sh renders into compose.env;
    a plain ``${X}`` that nobody provides silently becomes "" (T1, D100)."""
    provided = set(dedicated_host_env())
    provided |= {"SOS_API_IMAGE", "SOS_WEB_IMAGE", "SOS_WORKER_IMAGE"}  # release.env pins
    for title, lines in _template_sections().items():
        if title.startswith("compose.env derived origins"):
            provided |= {n for line in lines for n in re.findall(r"\b(SOS_[A-Z0-9_]+)\b", line)}
    text = (DEDICATED / compose_file).read_text(encoding="utf-8").replace("$$", "")
    body = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    missing = sorted(
        {m.group(1) for m in _INTERPOLATION.finditer(body) if m.group(2) not in (":-", "-")}
        - provided
    )
    assert missing == [], f"{compose_file} needs names compose.env never gets: {missing}"


def test_FR_PLT_024_heartbeat_key_is_an_operator_secret() -> None:
    operator = host_hcl().var_defaults["operator_secret_keys"]
    assert '"SOS_HEARTBEAT_KEY"' in operator
    assert '"SOS_HEARTBEAT_KEY_ID"' in operator


# --- Celery queues --------------------------------------------------------------------------------


def _queues(value: str) -> set[str]:
    return {q.strip() for q in value.split(",") if q.strip()}


def test_NFR_AVL_002_workers_consume_every_celery_queue() -> None:
    from sos_worker.celery_app import QUEUES

    worker = compose_doc()["services"]["worker"]
    command = worker["command"]
    compose_queues = interpolate(command[command.index("-Q") + 1], {})
    assert _queues(compose_queues) == set(QUEUES)
    # Shared tier: the Fargate worker takes every queue but pdf; worker-pdf (EC2 sandbox capacity,
    # ADR-0025) takes exactly pdf. Together: every queue, each consumed by one service.
    hcl = shared_hcl()
    fargate = _queues(hcl.var_defaults["worker_queues"].strip().strip('"'))
    pdf = _queues(hcl.locals["pdf_worker_queues"].strip().strip('"'))
    assert fargate | pdf == set(QUEUES)
    assert not fargate & pdf
    assert pdf == {"pdf"}, "only the sandbox capacity renders PDFs (Chromium sandbox on)"
    worker_pdf = hcl.block("module", "worker_pdf")
    assert "local.pdf_worker_queues" in worker_pdf["command"]
    assert worker_pdf["capacity_provider_name"] == "one(module.cluster.ec2_capacity_providers)"
    assert "var.worker_queues" in hcl.block("module", "worker")["command"]


# --- files bucket: SSE-KMS key and lifecycle tags (SEC-011, FR-EXP-003) ---------------------------

WRITERS = ("api", "worker")  # the containers that put objects into the files bucket
SHARED_WRITERS = (*WRITERS, "worker_pdf")  # worker_pdf stores the rendered PDFs


@pytest.mark.parametrize("module", SHARED_WRITERS)
def test_SEC_011_shared_tier_uploads_use_the_files_bucket_key(module: str) -> None:
    """CLAUDE.md §3 (SSE-KMS): uploads name the files bucket's CMK, so presigned POST policies
    require it and server-side writes send it (app/documents/storage.py)."""
    hcl = shared_hcl()
    assert hcl.container_env(module).get("SOS_S3_KMS_KEY_ID") == "local.kms_data"
    assert hcl.block("module", "s3")["data_kms_key_arn"] == "local.kms_data"


@pytest.mark.parametrize("env", ["staging", "prod"])
@pytest.mark.parametrize("module", SHARED_WRITERS)
def test_SEC_011_shared_tier_settings_carry_the_s3_kms_key(
    module: str, env: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = build_settings(monkeypatch, terraform_container_env(module, env))
    assert settings.s3_kms_key_id


@pytest.mark.parametrize("service", WRITERS)
def test_SEC_011_dedicated_uploads_use_the_host_key(
    service: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The dedicated files bucket is encrypted with the host key (dedicated_host: module "files"
    kms_key_arn = var.kms_key_arn), which host.env carries as SOS_KMS_DATA_KEY_ARN."""
    assert host_hcl().block("module", "files")["kms_key_arn"] == "var.kms_key_arn"
    assert "SOS_KMS_DATA_KEY_ARN=${kms_key_arn}" in CLOUD_INIT.read_text(encoding="utf-8")
    host_env = dedicated_host_env()
    env = {k: interpolate(v, host_env) for k, v in compose_env(service).items()}
    settings = build_settings(monkeypatch, env)
    assert settings.s3_kms_key_id == host_env["SOS_KMS_DATA_KEY_ARN"]


def _lifecycle_rule(text: str, rule_id: str) -> str:
    m = re.search(r'id\s*=\s*"' + re.escape(rule_id) + r'"[^}]*\}[^}]*\}?', text)
    assert m, f"lifecycle rule {rule_id} not found"
    return m.group(0)


@pytest.mark.parametrize("module_dir", [REPO / "infra/terraform/modules/s3", HOST])
def test_FR_EXP_003_export_lifecycle_rule_matches_the_tag_the_app_sets(module_dir: Path) -> None:
    """docs/05 §13: export files are deleted after 7 days. Keys start with the tenant
    (t/<tenant_id>/exports/...), and lifecycle filters match only a literal prefix, so the rule
    selects the tag app/documents/storage.py puts on every export file. The bucket is versioned:
    the rule also expires the noncurrent version, so no copy outlives the 7 days by the 90-day
    recovery window meant for documents."""
    from app.documents.storage import LIFECYCLE_EXPORT, LIFECYCLE_TAG

    rule = _lifecycle_rule((module_dir / "main.tf").read_text(encoding="utf-8"), "exports-7d")
    assert f'"{LIFECYCLE_TAG}" = "{LIFECYCLE_EXPORT}"' in rule
    assert re.search(r"\bexpiration_days\s*=\s*7\b", rule)
    assert re.search(r"\bnoncurrent_version_expiration_days\s*=\s*1\b", rule)


@pytest.mark.parametrize("module_dir", [REPO / "infra/terraform/modules/s3", HOST])
def test_FR_ADM_001_full_export_lifecycle_rule_matches_the_tag_the_app_sets(
    module_dir: Path,
) -> None:
    """FR-ADM-001: the school's full data export is downloadable for 24 hours; the purge job
    deletes it then and the bucket rule ``tenant-export-2d`` is the backstop. It selects the tag
    the app sets on the archive (documents.storage open_writer) and expires the noncurrent copy
    after one day, so the archive never outlives its link by the 90-day recovery window."""
    from app.documents.storage import LIFECYCLE_TAG, LIFECYCLE_TENANT_EXPORT

    text = (module_dir / "main.tf").read_text(encoding="utf-8")
    rule = _lifecycle_rule(text, "tenant-export-2d")
    assert f'"{LIFECYCLE_TAG}" = "{LIFECYCLE_TENANT_EXPORT}"' in rule
    assert re.search(r"\bexpiration_days\s*=\s*2\b", rule)
    assert re.search(r"\bnoncurrent_version_expiration_days\s*=\s*1\b", rule)


# --- local compose ports (make dev; FR-DEMO-035) -------------------------------------------------

LOCAL_COMPOSE = REPO / "docker-compose.yml"
_LOCAL_VAR = re.compile(r"\$\{(?P<name>[A-Z0-9_]+)(?::-(?P<default>[^}]*))?\}")


def _local(value: object, env: Mapping[str, str]) -> str:
    """``${NAME:-default}`` as docker compose interpolates it (only the forms this file uses)."""
    return _LOCAL_VAR.sub(lambda m: env.get(m["name"]) or (m["default"] or ""), str(value))


def _local_services(env: Mapping[str, str]) -> dict[str, dict[str, Any]]:
    doc = yaml.safe_load(LOCAL_COMPOSE.read_text(encoding="utf-8"))
    out: dict[str, dict[str, Any]] = {}
    for name, spec in doc["services"].items():
        out[name] = {
            "ports": [_local(p, env) for p in spec.get("ports", [])],
            "environment": {k: _local(v, env) for k, v in (spec.get("environment") or {}).items()},
        }
    return out


@pytest.mark.parametrize(
    ("env", "api", "web"),
    [({}, 8000, 3000), ({"SOS_API_PORT": "8100", "SOS_WEB_PORT": "3100"}, 8100, 3100)],
)
def test_FR_DEMO_035_local_compose_derives_every_url_from_the_ports(
    env: dict[str, str], api: int, web: int
) -> None:
    services = _local_services(env)
    assert services["api"]["ports"] == [f"127.0.0.1:{api}:8000"]
    assert services["web"]["ports"] == [f"127.0.0.1:{web}:3000"]
    web_env = services["web"]["environment"]
    assert web_env["APP_BASE_URL"] == f"http://localhost:{web}"
    assert web_env["API_INTERNAL_URL"] == "http://api:8000"  # in-network, never the host port


def test_FR_ACC_058_local_issuers_are_names_that_do_not_move_with_a_port() -> None:
    """Every person belongs to an issuer: one that followed SOS_WEB_PORT would turn the demo
    school's people into strangers when the port moved."""
    doc = yaml.safe_load(LOCAL_COMPOSE.read_text(encoding="utf-8"))
    moved = {"SOS_API_PORT": "8100", "SOS_WEB_PORT": "3100"}
    for env in ({}, moved):
        app_env = {k: _local(v, env) for k, v in doc["x-python-app"]["environment"].items()}
        assert app_env["SOS_AUTH_STAFF_ISSUER"] == "http://localhost:3000/auth/staff"
        assert app_env["SOS_AUTH_OPERATOR_ISSUER"] == "http://localhost:3000/auth/operator"
        assert app_env["SOS_AUTH_LOCAL_MFA"] == "assumed"
        assert app_env["SOS_AUTH_DATABASE_URL"].startswith("postgresql+psycopg://sos_auth:")


def test_FR_DEMO_035_no_local_compose_url_hard_codes_a_movable_port() -> None:
    text = LOCAL_COMPOSE.read_text(encoding="utf-8")
    body = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    body = re.sub(r"SOS_AUTH_\w+_ISSUER: .*", "", body)  # names, not addresses (FR-ACC-058)
    assert not re.search(r"localhost:(8000|3000)\b", body)
    assert not re.search(r'"127\.0\.0\.1:(8000|3000):', body)
