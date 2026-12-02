"""Application settings (12-factor). The ONLY place that reads the environment.

Secrets arrive via environment variables injected from AWS Secrets Manager (or a local
``.env`` in development). Never read ``os.environ`` anywhere else.
"""

from __future__ import annotations

import base64
import ipaddress
import json
import re
from collections.abc import Mapping
from enum import StrEnum
from functools import lru_cache
from typing import Literal
from urllib.parse import parse_qsl, urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Environment(StrEnum):
    LOCAL = "local"
    CI = "ci"
    STAGING = "staging"
    PROD = "prod"


class DeploymentMode(StrEnum):
    SHARED = "shared"
    DEDICATED = "dedicated"


class KeyWrapperKind(StrEnum):
    KMS = "kms"
    LOCAL_DEV = "local-dev"


class AvScannerKind(StrEnum):
    """Malware scanner for uploads (FR-DOC-002). ``dev-noop`` refuses to run in staging/prod."""

    CLAMAV = "clamav"
    DEV_NOOP = "dev-noop"


class ExtractionProviderKind(StrEnum):
    """Register-photo extraction provider (FR-IMP-024). ``fake`` is synthetic and refuses to run
    in staging/prod; ``not-configured`` fails every batch with an operator-facing error until a
    real provider (OCR, or a vision model via ``knowledge/gateway``; ADR-0033) is chosen by
    evaluation."""

    FAKE = "fake"
    NOT_CONFIGURED = "not-configured"


class KnowledgeProviderMode(StrEnum):
    """How the knowledge module reaches model providers (docs/06, ADR-0005, ADR-0006, ADR-0033).

    ``fake`` is offline and deterministic (local/CI; refused in staging/prod). ``live`` uses the
    providers and models named in ``app/knowledge/config/*.yaml`` (invariant 13) through
    ``knowledge/gateway`` with the credentials below."""

    FAKE = "fake"
    LIVE = "live"


class MessagingProviderMode(StrEnum):
    """WhatsApp provider (ADR-0043 decision 1): ``fake`` = deterministic offline provider for
    local and CI (refused in staging/prod); ``live`` = the Meta Cloud API."""

    FAKE = "fake"
    LIVE = "live"


class PaymentsProviderMode(StrEnum):
    """Payment provider (ADR-0042 decision 3; FR-PAY-001): ``fake`` = deterministic offline
    provider for local and CI (refused in staging/prod); ``live`` = Razorpay."""

    FAKE = "fake"
    LIVE = "live"


class LlmCredentialsSource(StrEnum):
    """How the gateway authenticates to Vertex AI (ADR-0033; invariant 10: a service identity,
    never a person's account). ``workload-identity``: an AWS -> Google workload identity
    federation configuration (no secret; the task/host AWS role is exchanged for a short-lived
    token). ``service-account-key``: a service-account JSON key held in Secrets Manager."""

    WORKLOAD_IDENTITY = "workload-identity"
    SERVICE_ACCOUNT_KEY = "service-account-key"


INDIA_GCP_LOCATIONS: frozenset[str] = frozenset({"asia-south1", "asia-south2"})
"""Vertex AI locations product AI traffic may use in staging/prod (Mumbai, Delhi; ADR-0033)."""
_SERVICE_ACCOUNT_DOMAIN = ".gserviceaccount.com"


def gcp_credential_problem(  # noqa: PLR0911 - one reason per refusal
    source: LlmCredentialsSource, raw: str
) -> str | None:
    """Why this Google credential JSON may not be used for product traffic (None if it may).

    Checks only the ``type``, the service-account e-mail domain and the federation shape; key
    material is never inspected or echoed. ``authorized_user`` (a person's ``gcloud`` login) is
    always refused (invariant 10)."""
    try:
        info = json.loads(raw)
    except ValueError:
        return "is not JSON"
    if not isinstance(info, dict):
        return "is not a JSON object"
    kind = info.get("type")
    if kind == "authorized_user":
        return "is a person's login (authorized_user); use a service identity"
    if source is LlmCredentialsSource.SERVICE_ACCOUNT_KEY:
        if kind != "service_account":
            return "must be a service_account key"
        if not str(info.get("client_email", "")).endswith(_SERVICE_ACCOUNT_DOMAIN):
            return "must belong to a Google service account"
        return None
    if kind != "external_account":
        return "must be an external_account (workload identity federation) configuration"
    credential_source = info.get("credential_source")
    environment = (
        str(credential_source.get("environment_id", ""))
        if isinstance(credential_source, dict)
        else ""
    )
    if not environment.startswith("aws"):
        return "must federate the AWS identity (credential_source.environment_id aws1)"
    for key in ("audience", "subject_token_type", "token_url"):
        if not isinstance(info.get(key), str) or not info[key]:
            return f"has no {key}"
    impersonate = str(info.get("service_account_impersonation_url", ""))
    if not impersonate.startswith("https://iamcredentials.googleapis.com/"):
        return "must impersonate the Vertex service account (service_account_impersonation_url)"
    return None


class EmailProviderKind(StrEnum):
    """Email delivery for invitations and other notices (docs/03 §5 integrations: Amazon SES).

    ``off`` (default) sends nothing and queues nothing. ``fake`` keeps messages in memory and
    logs that one was "sent" (local/CI; refused in staging/prod). ``ses`` uses Amazon SES v2 in
    ``AWS_REGION`` with the task role's credentials."""

    OFF = "off"
    FAKE = "fake"
    SES = "ses"


MIB = 1024 * 1024
_LOCAL_HOSTS = frozenset(
    {"localhost", "127.0.0.1", "::1", "0.0.0.0", "oidc", "mock-oauth2-server"}  # noqa: S104
)


def _is_public_https(url: str) -> bool:
    """https and not a loopback / dev-stub host (same idea as identity.tokens.is_dev_issuer)."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    return (
        parts.scheme == "https"
        and bool(host)
        and host not in _LOCAL_HOSTS
        and not host.endswith(".localhost")
        and not host.startswith("127.")
    )


def _tls_without_certificate_check(url: str) -> bool:
    """A ``rediss://`` URL whose TLS would not verify the server certificate.

    The Celery broker (kombu) reads ``ssl_cert_reqs`` from the URL and uses CERT_NONE when it
    is missing; the result backend refuses such a URL. Only an explicit, single
    ``ssl_cert_reqs=required`` (or ``CERT_REQUIRED``) counts as verified. Plain ``redis://``
    (dedicated hosts, internal compose network) is not TLS and is not judged here.
    """
    parts = urlsplit(url)
    if parts.scheme.lower() != "rediss":
        return False
    values = [
        value.strip().lower()
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if key == "ssl_cert_reqs"
    ]
    return values not in (["required"], ["cert_required"])


def _is_loopback_host(host: str | None) -> bool:
    """``localhost`` or a loopback address (``127.0.0.0/8``, ``::1``)."""
    if not host:
        return False
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _postgres_tls_verified(url: str) -> bool:
    """A database URL whose TLS checks the server certificate AND host name: exactly one
    ``sslmode=verify-full`` (libpq keywords are lower-case; anything else means no TLS, TLS
    without checks, or an ambiguous URL)."""
    values = [
        value.strip()
        for key, value in parse_qsl(urlsplit(url).query, keep_blank_values=True)
        if key == "sslmode"
    ]
    return values == ["verify-full"]


# Placeholder supplier identity for local/CI invoices; refused in staging/prod (FR-PLT-016).
DEV_SUPPLIER_NAME = "SchoolOS Synthetic Supplier (dev)"
DEV_SUPPLIER_GSTIN = "37AAAAA0000A1Z5"
# Invoice PDFs refuse to render with this in staging/prod (app/platform/invoice_files.py).
DEV_SUPPLIER_ADDRESS = "Synthetic supplier address (dev); Vijayawada 520001, Andhra Pradesh"


# Audiences (``aud``) of access tokens: the web app's staff and operator sides (ADR-0080).
STAFF_AUDIENCE = "schoolos-staff"
OPERATOR_AUDIENCE = "schoolos-operator"
DEV_AUTH_SECRET = "dev-only-auth-secret-never-used-outside-a-laptop-or-ci"  # noqa: S105
MIN_AUTH_SECRET_CHARS = 32


def auth_secret_entries(raw: str) -> tuple[str, ...]:
    """The entries of a comma-separated ``SOS_AUTH_SECRET`` ring, newest first. Never echoed."""
    entries = tuple(e.strip() for e in raw.split(",") if e.strip())
    if not entries or any(len(e) < MIN_AUTH_SECRET_CHARS for e in entries):
        raise ValueError(
            f"every entry of SOS_AUTH_SECRET must have at least {MIN_AUTH_SECRET_CHARS} characters"
        )
    if len(set(entries)) != len(entries):
        raise ValueError("SOS_AUTH_SECRET lists the same entry twice")
    return entries


class Settings(BaseSettings):
    """Typed settings; env prefix ``SOS_``."""

    model_config = SettingsConfigDict(env_prefix="SOS_", extra="ignore", frozen=True)

    env: Environment = Environment.LOCAL
    deployment_mode: DeploymentMode = DeploymentMode.SHARED
    service_name: str = "api"
    version: str = "0.0.0-dev"
    log_level: str = "INFO"

    # English first (ADR-0036, product owner 2026-09-30): Telugu screens, text, PDFs, notices and
    # AI answers are hidden unless this is true. Read through app.core.languages, never directly.
    telugu_enabled: bool = False

    # Database: the app role is subject to RLS; the platform role only sees schema `platform`.
    database_url: SecretStr = SecretStr(
        "postgresql+psycopg://sos_app:dev-only-app@localhost:5432/schoolos"
    )
    platform_database_url: SecretStr = SecretStr(
        "postgresql+psycopg://sos_platform:dev-only-platform@localhost:5432/schoolos"
    )
    migrator_database_url: SecretStr = SecretStr(
        "postgresql+psycopg://sos_migrator:dev-only-migrator@localhost:5432/schoolos"
    )
    db_pool_size: int = 10
    db_statement_timeout_ms: int = Field(default=5000, ge=100)
    worker_statement_timeout_ms: int = Field(default=120_000, ge=100)

    redis_url: SecretStr = SecretStr("redis://localhost:6379/0")

    s3_endpoint_url: str | None = None
    s3_bucket_files: str = "sos-local-files"
    s3_bucket_audit: str = "sos-local-audit-archive"
    aws_region: str = Field(default="ap-south-1", validation_alias="AWS_REGION")
    # Endpoint used only to SIGN browser-facing presigned URLs (the browser must reach it);
    # locally http://localhost:8333 while the API itself talks to http://s3:8333.
    s3_presign_endpoint_url: str | None = None
    # KMS key for SSE-KMS on uploaded files (FR-DOC-003). Unset locally (SeaweedFS).
    s3_kms_key_id: str | None = None

    # Documents and uploads (FR-DOC-001..004, SEC-016, docs/07 §10).
    documents_max_upload_bytes: int = Field(default=25 * MIB, ge=1, le=100 * MIB)
    documents_import_max_upload_bytes: int = Field(default=10 * MIB, ge=1, le=100 * MIB)
    # Presigned POST lifetime (<= 10 min) and presigned GET lifetime (<= 5 min, FR-DOC-004).
    documents_upload_url_ttl_s: int = Field(default=600, ge=30, le=600)
    documents_download_url_ttl_s: int = Field(default=300, ge=30, le=300)
    # Kinds accepted by magic bytes (never by extension); subset of pdf, jpg, png, docx, xlsx.
    documents_allowed_kinds: tuple[str, ...] = ("pdf", "jpg", "png", "docx", "xlsx")
    # Spreadsheet imports: xlsx by magic bytes, csv by text sniffing (UTF-8, no NUL bytes).
    documents_import_allowed_kinds: tuple[str, ...] = ("xlsx", "csv")
    av_scanner: AvScannerKind = AvScannerKind.DEV_NOOP
    clamav_host: str = "localhost"
    clamav_port: int = Field(default=3310, ge=1, le=65535)
    clamav_timeout_s: float = Field(default=30.0, gt=0, le=300)

    # Register-photo extraction (US-402, FR-IMP-020..024). Unset: ``fake`` in local/ci,
    # ``not-configured`` in staging/prod. Fields read with a confidence below the threshold are
    # highlighted for the reviewer (US-402 AC4).
    extraction_provider: ExtractionProviderKind | None = None
    extraction_low_confidence_threshold: float = Field(default=0.8, gt=0, le=1)

    # Knowledge / "Ask the school" (M2; docs/06, ADR-0005, ADR-0006, ADR-0033). Off by default; a
    # school also needs the feature flag kb.ask.enabled. Unset mode: ``fake`` in local/ci, ``live``
    # in staging/prod. Providers, model IDs, budgets and thresholds are versioned files, not
    # settings (app/knowledge/config/*.yaml, invariant 13). Credentials: service identities and
    # organization API keys only, never a personal subscription or login (invariant 10).
    kb_enabled: bool = False
    kb_provider_mode: KnowledgeProviderMode | None = None
    # Anthropic (fallback provider since ADR-0033): needed only while a role in models.yaml uses
    # provider anthropic.
    anthropic_api_key: SecretStr | None = None
    # Claude safety lock (owner decision 2026-10-01): in staging/prod the API and the worker refuse
    # to start while any models.yaml role uses provider anthropic, unless this confirms that the
    # Anthropic Zero Data Retention agreement and DPA are signed (docs/08 §8, docs/10 §11). The
    # check reads models.yaml, so it lives in the knowledge module (core imports no feature module):
    # knowledge.gateway.factory.require_provider_agreements, run by create_app and the worker.
    anthropic_zdr_confirmed: bool = False
    embeddings_api_key: SecretStr | None = None
    # Google Gemini on Vertex AI (ADR-0033; the default LLM provider). Project and location of the
    # Vertex endpoint (product traffic only in India: asia-south1 or asia-south2 in staging/prod),
    # the service-identity credentials (JSON from Secrets Manager: a workload identity federation
    # configuration or a service-account key; never a person's login) and the operator's
    # confirmation that the project is set up for Zero Data Retention (docs/08 §8, docs/10 §11).
    llm_gcp_project: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9\-]{4,28}[a-z0-9]$")
    llm_gcp_location: str = Field(default="asia-south1", pattern=r"^(global|[a-z]+-[a-z]+[0-9]+)$")
    llm_gcp_credentials_source: LlmCredentialsSource | None = None
    llm_gcp_credentials_json: SecretStr | None = None
    # Set to true only after the ZDR steps of docs/10 §11 are done on the Vertex project (data
    # caching disabled, request-response logging off, abuse-monitoring exception requested).
    llm_zdr_confirmed: bool = False
    # Before the first call, read the project's cacheConfig and refuse to send anything unless
    # caching is disabled (fail closed). Always on in staging/prod.
    llm_verify_cache_config: bool = True

    @field_validator(
        "llm_gcp_project",
        "llm_gcp_credentials_source",
        "llm_gcp_credentials_json",
        # FP-12 (ADR-0070): optional on a dedicated host (deploy/dedicated/compose.yaml).
        "whatsapp_relay_private_key",
        "whatsapp_relay_callback_url",
        "meta_webhook_verify_token",
        # ADR-0072: the parent origin, empty on a dedicated host without a parent host.
        "public_base_url",
        "verify_base_url",
        # ADR-0080: not given to processes that sign nobody in.
        "auth_secret",
        "auth_signing_keys",
        "auth_staff_issuer",
        "auth_operator_issuer",
        "support_assertion_keys",
        mode="before",
    )
    @classmethod
    def _empty_is_unset(cls, value: object) -> object:
        """Compose passes ``${VAR:-}`` as an empty string: that means "not set"."""
        if isinstance(value, str) and not value.strip():
            return None
        return value

    # Contextual retrieval and reranking switches per environment (docs/06 §4.11, §6; PO
    # 2026-09-30). Unset = the value in app/knowledge/config/retrieval.yaml (both off). Sizes,
    # budgets and model IDs stay in that file (invariant 13). Reranking with voyage reuses
    # SOS_EMBEDDINGS_API_KEY (same organization account).
    kb_contextual_chunks: Literal["off", "on"] | None = None
    kb_rerank: Literal["off", "voyage", "vertex"] | None = None

    # --- Accounts and sign-in (ADR-0080; FR-ACC-001..029; SEC-056) ------------------------------
    # SchoolOS signs people in itself. Role ``sos_auth`` reaches only schema ``auth``. The secret
    # is a ring, comma separated: every entry (32 characters or more) still verifies, the first
    # is used for new values. The signing keys are a JWK Set (ES256, with ``d``): the first signs,
    # every one verifies. Both come from Secrets Manager and only the processes that need them
    # have them; unset, staging/prod refuse where they are used (``checked_auth_*``) and the API
    # refuses to start (app/core/startup.py). Local and CI have built-in dev-only values. The
    # issuers default to the app's own address; a change of the staff issuer orphans
    # core.users.idp_issuer, so production sets them once.
    auth_database_url: SecretStr = SecretStr(
        "postgresql+psycopg://sos_auth:dev-only-auth@localhost:5432/schoolos"
    )
    auth_secret: SecretStr | None = None
    auth_signing_keys: SecretStr | None = None
    auth_staff_issuer: str | None = None
    auth_operator_issuer: str | None = None
    # ``assumed`` (local and CI only): a right password counts as two-step, so a demo needs no
    # phone.
    auth_local_mfa: Literal["required", "assumed"] = "required"
    # Break-glass hand-over (ADR-0080 decision 11): the control plane's JWK Set with private
    # keys; on a dedicated host the public keys only (empty: break-glass is off there).
    support_assertion_keys: SecretStr | None = None
    # SchoolOS support sign-in to a school during break-glass (ADR-0023 option C): a dedicated
    # app client in the OPERATOR pool. Off unless the audience (support app client ID) is set;
    # a host without it keeps break-glass access unusable (fail closed). The issuer defaults to
    # the operator issuer. (ADR-0080 decision 11 replaces this with the hand-over.)
    support_oidc_issuer: str | None = None
    support_oidc_audience: str | None = None
    support_oidc_jwks_uri: str | None = None
    service_token_key: SecretStr = SecretStr("dev-only-service-token-key-change-me-0123456789")

    key_wrapper: KeyWrapperKind = KeyWrapperKind.LOCAL_DEV
    local_dev_master_key: SecretStr | None = None
    kms_data_key_arn: str | None = None
    # Asymmetric KMS key (ECC_NIST_P256, SIGN_VERIFY) for signing daily audit archives.
    audit_signing_key_arn: str | None = None
    audit_archive_retention_days: int = Field(default=3 * 365 + 1, ge=1)

    otel_exporter_otlp_endpoint: str | None = None

    # API rate limiting (app/core/ratelimit.py, budgets in app/core/rate_limits.yaml; docs/09
    # §2.7, audit 2026-10-05 P2-07). Must stay on in staging/prod. Trusted proxies: comma-separated
    # CIDRs (or addresses) whose X-Forwarded-For names the client: the ALB and web/BFF subnets on
    # the shared tier (the VPC CIDR), Caddy and web on a dedicated host (its container network).
    # Unset: X-Forwarded-For is ignored and the TCP peer is the client.
    rate_limit_enabled: bool = True
    trusted_proxies: str | None = None

    @field_validator("trusted_proxies")
    @classmethod
    def _valid_proxies(cls, value: str | None) -> str | None:
        for item in (v.strip() for v in (value or "").split(",")):
            if not item:
                continue
            try:
                net = ipaddress.ip_network(item, strict=False)
            except ValueError as exc:
                raise ValueError("SOS_TRUSTED_PROXIES must list CIDRs or IP addresses") from exc
            if net.prefixlen == 0:
                raise ValueError("SOS_TRUSTED_PROXIES must not trust every address")
        return value

    @property
    def trusted_proxy_networks(self) -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
        return tuple(
            ipaddress.ip_network(v.strip(), strict=False)
            for v in (self.trusted_proxies or "").split(",")
            if v.strip()
        )

    # Email (invitations; app/notifications/email.py). Off by default. ``email_from`` is the
    # verified SES sender ("SchoolOS <no-reply@example.org>"); ``email_app_url`` is the web app
    # address put in links (each dedicated host has its own). Never logged with recipients.
    email_provider: EmailProviderKind = EmailProviderKind.OFF
    email_from: str | None = None
    email_app_url: str | None = None
    email_ses_configuration_set: str | None = None

    # R2 public surface (ADR-0046, ADR-0045, ADR-0047; docs/10 §11). Origins only (scheme, host,
    # optional port). Unset: no parent link pages / no verification links. The web app answers
    # the (public) route group only on these hosts. Meta's webhook verify token is a platform
    # secret (Secrets Manager); unset, GET /api/v1/webhooks/meta always answers 403.
    public_base_url: str | None = None
    verify_base_url: str | None = None
    meta_webhook_verify_token: SecretStr | None = None

    # --- R2-1C WhatsApp messaging (ADR-0043; docs/10 §11; FR-MSG-001..003, FR-MSG-024) ----------
    # Master switch (shared tier only in R2, owner decision D24: refused on a dedicated host).
    # Provider mode: unset = "fake" in local/ci, "live" in staging/prod; "fake" is refused in
    # staging/prod. The Meta app secret verifies X-Hub-Signature-256 and exchanges Embedded
    # Signup codes (Secrets Manager); the app id and the Embedded Signup configuration id are
    # public values the settings page also gets. The Graph API version is pinned in
    # app/messaging/config.yaml; the override is for a tested upgrade only. The manual-token
    # connection is for pilots until SchoolOS is a Meta Tech Provider (ADR-0043 decision 5, D13).
    messaging_enabled: bool = False
    messaging_provider_mode: MessagingProviderMode | None = None
    meta_app_id: str | None = Field(default=None, pattern=r"^[0-9]{1,32}$")
    meta_app_secret: SecretStr | None = None
    meta_embedded_signup_config_id: str | None = Field(default=None, pattern=r"^[0-9]{1,32}$")
    meta_graph_api_version: str | None = Field(default=None, pattern=r"^v[0-9]{1,3}\.[0-9]$")
    messaging_manual_token_allowed: bool = False

    # --- R2-2D online payments (ADR-0042 decisions 3, 6; docs/10 §11; FR-PAY-001..004) ----------
    # Provider mode: unset = "fake" in local/ci, "live" (Razorpay) in staging/prod; "fake" is
    # refused in staging/prod. The partner client id and secret are SchoolOS's Razorpay
    # Technology Partner application (Secrets Manager); unset, the OAuth connection is not
    # offered. Each school's own keys, tokens and webhook secrets are never settings: they are
    # wrapped in fin.payment_connections (SEC-035). The manual-keys connection is for pilots
    # until partner approval (ADR-0042 P1, D13). SOS_WEBHOOK_BASE_URL is the origin Razorpay
    # posts to (the ALB routes /api/v1/webhooks/* to the API); unset, the settings page shows
    # the path only.
    payments_provider_mode: PaymentsProviderMode | None = None
    razorpay_partner_client_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_]{1,64}$")
    razorpay_partner_client_secret: SecretStr | None = None
    razorpay_oauth_redirect_uri: str | None = None
    razorpay_oauth_mode: Literal["live", "test"] = "live"
    razorpay_manual_keys_allowed: bool = False
    webhook_base_url: str | None = None

    # --- FA-13 online payment of SchoolOS's own invoices (ADR-0016; FR-PAY-017..030) -----------
    # SchoolOS is the merchant: these are SchoolOS's own Razorpay key and webhook secret
    # (Secrets Manager), never a school's. Off by default: no payment link is offered and the
    # webhook answers 404 until enabled. Provider mode as for fees: unset = "fake" in local/ci,
    # "live" in staging/prod; "fake" is refused in staging/prod. Shared tier only (the control
    # plane); links only, no UPI Autopay or e-mandate (lead default D87).
    platform_payments_enabled: bool = False
    platform_payments_provider_mode: PaymentsProviderMode | None = None
    platform_razorpay_key_id: str | None = Field(
        default=None, pattern=r"^rzp_(live|test)_[A-Za-z0-9]{6,40}$"
    )
    platform_razorpay_key_secret: SecretStr | None = None
    platform_razorpay_webhook_secret: SecretStr | None = None

    # --- F12 Cognito sign-in events (ADR-0077; FR-IAM-019..030, SEC-055) ----------------------
    # Shared HMAC-SHA256 key of the Cognito trigger Lambda that posts password-reset and lockout
    # events to POST /api/v1/webhooks/cognito-auth-events (Secrets Manager; the same secret is
    # given to the Lambda). Unset: the route answers 404 (fail closed). Staging/prod: at least 32
    # characters, never a dev-only value.
    cognito_auth_events_secret: SecretStr | None = None

    # Control plane / fleet (docs/16 §10, §12; ADR-0015). Supplier identity for GST invoices.
    billing_supplier_legal_name: str = DEV_SUPPLIER_NAME
    billing_supplier_gstin: str = DEV_SUPPLIER_GSTIN
    billing_supplier_state_code: str = Field(default="37", pattern=r"^[0-9]{2}$")
    # Registered address printed on invoice PDFs (CGST Rule 46(a)); ";" separates printed lines.
    billing_supplier_address: str = Field(
        default=DEV_SUPPLIER_ADDRESS, min_length=1, max_length=300
    )
    # Control-plane bucket for invoice PDFs (ADR-0017 Amendment 2026-09-28). Unset: the files
    # bucket, under the control-plane prefix of app/platform/billing.yaml (never a school prefix).
    platform_invoice_bucket: str | None = None
    # Dedicated hosts: where and as whom the heartbeat client reports (outbound only).
    control_plane_url: str | None = None
    deployment_id: str | None = None
    dedicated_tenant_id: str | None = None
    heartbeat_key_id: str | None = None
    heartbeat_key: SecretStr | None = None
    # ADR-0058: the host refuses an unsigned heartbeat answer. True only for the one release in
    # which a host may still talk to a control plane that does not sign yet: an unsigned answer
    # then refreshes announcements only and applies no flags, allowance or billing summary.
    # Remove in the release after 2026.11.
    heartbeat_answer_unsigned_ok: bool = False
    # ADR-0058 amendment (audit CP-03): heartbeats and answers carry a direction-labelled
    # X-SOS-Signature-V2 next to the v1 header; a verifier checks v2 when present. True: a
    # v1-only signature (a peer on an older release) is still accepted. Set false on both sides
    # once every host and the control plane send v2.
    heartbeat_accept_v1_signature: bool = True

    # --- FP-12 WhatsApp relay for dedicated hosts (ADR-0070; FR-MSG-089..110, SEC-053) ----------
    # Shared deployment (control plane): accept Meta events for dedicated schools at
    # /api/v1/webhooks/meta-relay/{route} (Meta app secret, SOS_META_APP_SECRET) and let hosts
    # pull them sealed to their public key. Off: both routes answer 404.
    whatsapp_relay_server_enabled: bool = False
    # Dedicated host: pull this school's sealed Meta events from SOS_CONTROL_PLANE_URL (signed
    # with the heartbeat key) and open them with SOS_WHATSAPP_RELAY_PRIVATE_KEY (X25519, 32
    # bytes, URL-safe base64; Secrets Manager). SOS_WHATSAPP_RELAY_CALLBACK_URL is the relay
    # URL the operator was shown when activating the relay; the host gives it to Meta as the
    # WABA's callback override. Turning this on is what allows SOS_MESSAGING_ENABLED on a
    # dedicated host (ADR-0043 decision 12 as amended by ADR-0070); the Meta app secret is
    # never set on a host.
    whatsapp_relay_enabled: bool = False
    whatsapp_relay_private_key: SecretStr | None = None
    whatsapp_relay_callback_url: str | None = None

    @property
    def is_production_like(self) -> bool:
        return self.env in (Environment.STAGING, Environment.PROD)

    def checked_migrator_url(self) -> str:
        """The migrator URL for the migrate entrypoint (Alembic, audit partitions).

        Not a start-up guard: the api and worker never set SOS_MIGRATOR_DATABASE_URL in
        staging/prod, so only the migrate task refuses the dev-only default (audit 2026-10-04).
        """
        url = self.migrator_database_url.get_secret_value()
        if self.is_production_like and "dev-only" in url:
            raise ValueError(f"SOS_MIGRATOR_DATABASE_URL uses a dev-only default in {self.env}")
        return url

    # --- accounts and sign-in (ADR-0080) ---------------------------------------------------------

    @property
    def app_origin(self) -> str:
        return (self.email_app_url or "http://localhost:3000").rstrip("/")

    @property
    def staff_issuer(self) -> str:
        """``iss`` of staff access tokens and ``core.users.idp_issuer`` of staff accounts."""
        return (self.auth_staff_issuer or f"{self.app_origin}/auth/staff").strip()

    @property
    def operator_issuer(self) -> str:
        """``iss`` of operator access tokens."""
        return (self.auth_operator_issuer or f"{self.app_origin}/auth/operator").strip()

    def checked_auth_database_url(self) -> str:
        url = self.auth_database_url.get_secret_value()
        if self.is_production_like and "dev-only" in url:
            raise ValueError(f"SOS_AUTH_DATABASE_URL is not set in {self.env}")
        return url

    def checked_auth_secret(self) -> tuple[str, ...]:
        """The entries of the ``SOS_AUTH_SECRET`` ring, newest first."""
        if self.auth_secret is None:
            if self.is_production_like:
                raise ValueError(f"SOS_AUTH_SECRET is not set in {self.env}")
            return (DEV_AUTH_SECRET,)
        return auth_secret_entries(self.auth_secret.get_secret_value())

    def checked_auth_signing_keys(self) -> str | None:
        """The JWK Set that signs access tokens; ``None`` = the built-in local/CI key."""
        if self.auth_signing_keys is None:
            if self.is_production_like:
                raise ValueError(f"SOS_AUTH_SIGNING_KEYS is not set in {self.env}")
            return None
        return self.auth_signing_keys.get_secret_value()

    def _guard_auth(self) -> None:
        """What was given is usable everywhere; staging/prod refuse dev-only and weak values. What
        is missing is refused where it is used (several processes never sign anyone in)."""
        if self.staff_issuer.rstrip("/") == self.operator_issuer.rstrip("/"):
            raise ValueError("SOS_AUTH_OPERATOR_ISSUER must differ from SOS_AUTH_STAFF_ISSUER")
        if self.auth_secret is not None:
            entries = auth_secret_entries(self.auth_secret.get_secret_value())
            if self.is_production_like and any("dev-only" in e for e in entries):
                raise ValueError(f"SOS_AUTH_SECRET uses a dev-only value in {self.env}")
        if not self.is_production_like:
            return
        if self.auth_local_mfa != "required":
            raise ValueError(f"SOS_AUTH_LOCAL_MFA must be required in {self.env}")
        for name, value in (
            ("SOS_AUTH_STAFF_ISSUER", self.auth_staff_issuer),
            ("SOS_AUTH_OPERATOR_ISSUER", self.auth_operator_issuer),
        ):
            if value is not None and not _is_public_https(value):
                raise ValueError(f"{name} must be a public https URL in {self.env}")

    @property
    def support_enabled(self) -> bool:
        """True when the break-glass support app client is configured (ADR-0023)."""
        return bool(self.support_oidc_audience and self.support_oidc_audience.strip())

    @property
    def resolved_support_issuer(self) -> str:
        """The operator pool issuer that support tokens and operator identities come from."""
        value = (self.support_oidc_issuer or "").strip()
        return value or self.operator_issuer

    def _guard_support_client(self) -> None:
        """ADR-0023: the support client lives in the operator pool and is never one of the other
        app clients, so no token can be accepted in two places (T1/T2 token confusion)."""
        if not self.support_enabled:
            return
        issuer = self.resolved_support_issuer
        audience = (self.support_oidc_audience or "").strip()
        if issuer.rstrip("/") == self.staff_issuer.rstrip("/"):
            raise ValueError("SOS_SUPPORT_OIDC_ISSUER must not be the staff issuer")
        if audience in (STAFF_AUDIENCE, OPERATOR_AUDIENCE):
            raise ValueError(
                "SOS_SUPPORT_OIDC_AUDIENCE must be a dedicated app client "
                "(not the staff or operator admin client)"
            )
        if self.deployment_mode is DeploymentMode.SHARED and issuer.rstrip(
            "/"
        ) != self.operator_issuer.rstrip("/"):
            raise ValueError("SOS_SUPPORT_OIDC_ISSUER must be the operator pool issuer")
        if self.is_production_like:
            for name, url in (
                ("SOS_SUPPORT_OIDC_ISSUER", issuer),
                ("SOS_SUPPORT_OIDC_JWKS_URI", self.support_oidc_jwks_uri),
            ):
                if url is not None and not _is_public_https(url):
                    raise ValueError(f"{name} must be a public https URL in {self.env}")

    @property
    def resolved_kb_provider_mode(self) -> KnowledgeProviderMode:
        """The configured mode; unset means ``fake`` locally/in CI and ``live`` elsewhere."""
        if self.kb_provider_mode is not None:
            return self.kb_provider_mode
        if self.is_production_like:
            return KnowledgeProviderMode.LIVE
        return KnowledgeProviderMode.FAKE

    def _guard_llm_credentials(self) -> None:
        """Everywhere: Google credentials are a service identity of the named kind."""
        raw = self.llm_gcp_credentials_json
        if raw is None or not raw.get_secret_value().strip():
            return
        if self.is_production_like and "dev-only" in raw.get_secret_value():
            raise ValueError(f"llm_gcp_credentials_json uses a dev-only value in {self.env}")
        if self.llm_gcp_credentials_source is None:
            raise ValueError(
                "SOS_LLM_GCP_CREDENTIALS_JSON needs SOS_LLM_GCP_CREDENTIALS_SOURCE "
                "(workload-identity or service-account-key)"
            )
        problem = gcp_credential_problem(self.llm_gcp_credentials_source, raw.get_secret_value())
        if problem is not None:
            raise ValueError(f"SOS_LLM_GCP_CREDENTIALS_JSON {problem}")

    def _guard_knowledge(self) -> None:
        """Staging/prod: no fake providers; live AI needs Vertex AI in an India region with a
        service identity and the operator's Zero Data Retention confirmation (ADR-0033)."""
        if self.kb_provider_mode is KnowledgeProviderMode.FAKE:
            raise ValueError(f"SOS_KB_PROVIDER_MODE=fake is not allowed in {self.env}")
        for name in ("anthropic_api_key", "embeddings_api_key", "llm_gcp_credentials_json"):
            key: SecretStr | None = getattr(self, name)
            if key is not None and "dev-only" in key.get_secret_value():
                raise ValueError(f"{name} uses a dev-only value in {self.env}")
        if not self.llm_verify_cache_config:
            raise ValueError(f"SOS_LLM_VERIFY_CACHE_CONFIG must stay on in {self.env}")
        if self.llm_gcp_location not in INDIA_GCP_LOCATIONS:
            raise ValueError(
                f"SOS_LLM_GCP_LOCATION must be an India region "
                f"({', '.join(sorted(INDIA_GCP_LOCATIONS))}) in {self.env}"
            )
        if not self.kb_enabled:
            return
        if not self.llm_gcp_project:
            raise ValueError(f"SOS_KB_ENABLED needs SOS_LLM_GCP_PROJECT in {self.env}")
        raw = self.llm_gcp_credentials_json
        if self.llm_gcp_credentials_source is None or raw is None or not raw.get_secret_value():
            raise ValueError(
                f"SOS_KB_ENABLED needs SOS_LLM_GCP_CREDENTIALS_SOURCE and "
                f"SOS_LLM_GCP_CREDENTIALS_JSON in {self.env}"
            )
        if not self.llm_zdr_confirmed:
            raise ValueError(
                f"SOS_KB_ENABLED needs SOS_LLM_ZDR_CONFIRMED=true in {self.env} "
                "(Vertex project set up for Zero Data Retention, docs/10 §11)"
            )

    @property
    def email_enabled(self) -> bool:
        return self.email_provider is not EmailProviderKind.OFF

    def _guard_email(self) -> None:
        """Email that is on needs a sender and a link target; staging/prod: never the fake
        provider, and links only to a public https address."""
        if not self.email_enabled:
            return
        if self.email_provider is EmailProviderKind.FAKE and self.is_production_like:
            raise ValueError(f"SOS_EMAIL_PROVIDER=fake is not allowed in {self.env}")
        if not (self.email_from or "").strip() or "@" not in (self.email_from or ""):
            raise ValueError("SOS_EMAIL_FROM must be set to a sender address when email is on")
        if not (self.email_app_url or "").strip():
            raise ValueError("SOS_EMAIL_APP_URL must be set when email is on")
        if self.is_production_like and not _is_public_https(self.email_app_url or ""):
            raise ValueError(f"SOS_EMAIL_APP_URL must be a public https URL in {self.env}")

    def _guard_public_origins(self) -> None:
        """``SOS_PUBLIC_BASE_URL`` / ``SOS_VERIFY_BASE_URL`` (docs/10 §11): an origin without a
        path anywhere; in staging/prod a public https origin that is not the staff app's, and on
        the shared tier the verification host differs from the parent host (owner decision D29).
        Locally http on a loopback host is fine (``next dev`` serves both on one origin)."""
        origins: dict[str, str] = {}
        for name, value in (
            ("SOS_PUBLIC_BASE_URL", self.public_base_url),
            ("SOS_VERIFY_BASE_URL", self.verify_base_url),
        ):
            if value is None:
                continue
            parts = urlsplit(value)
            if (
                parts.scheme not in ("http", "https")
                or not parts.hostname
                or parts.path not in ("", "/")
                or parts.query
                or parts.fragment
                or parts.username
                or parts.password
            ):
                raise ValueError(f"{name} must be an origin (scheme and host, no path)")
            origin = f"{parts.scheme}://{parts.netloc}".lower()
            if self.is_production_like:
                if not _is_public_https(value):
                    raise ValueError(f"{name} must be a public https origin in {self.env}")
                if self.email_app_url is not None:
                    app_parts = urlsplit(self.email_app_url)
                    if origin == f"{app_parts.scheme}://{app_parts.netloc}".lower():
                        raise ValueError(f"{name} must not be the staff app's origin")
            origins[name] = origin
        if (
            self.is_production_like
            and self.deployment_mode is DeploymentMode.SHARED
            and len(origins) == 2
            and origins["SOS_PUBLIC_BASE_URL"] == origins["SOS_VERIFY_BASE_URL"]
        ):
            raise ValueError("SOS_VERIFY_BASE_URL must differ from SOS_PUBLIC_BASE_URL (D29)")
        if self.is_production_like and self.deployment_mode is not DeploymentMode.SHARED:
            self._guard_dedicated_public_origins(origins)
        token = self.meta_webhook_verify_token
        if token is not None and self.is_production_like:
            value = token.get_secret_value()
            if "dev-only" in value or len(value) < 32:
                raise ValueError(
                    "SOS_META_WEBHOOK_VERIFY_TOKEN must be a random value of 32 or more "
                    f"characters in {self.env}"
                )

    def _guard_dedicated_public_origins(self, origins: Mapping[str, str]) -> None:
        """ADR-0072 (FR-DED-004, FR-DED-005): a dedicated school's parent pages, certificate
        checks and disclosure page live on **one** parent host of its own host (the host's
        Caddy, ``SOS_PARENT_HOST``), never on the shared tier: the parent origin may not be the
        control plane's host or the relay's (both shared), and ``SOS_VERIFY_BASE_URL`` equals
        ``SOS_PUBLIC_BASE_URL`` when both are set (D29's separate ``verify.`` host is the
        shared tier's)."""
        if len(origins) == 2 and origins["SOS_PUBLIC_BASE_URL"] != origins["SOS_VERIFY_BASE_URL"]:
            raise ValueError(
                "On a dedicated host SOS_VERIFY_BASE_URL must equal SOS_PUBLIC_BASE_URL "
                "(the school's parent host, ADR-0072)"
            )
        shared_hosts = {
            (urlsplit(url).hostname or "").lower()
            for url in (self.control_plane_url, self.whatsapp_relay_callback_url)
            if url
        }
        for name, origin in origins.items():
            if (urlsplit(origin).hostname or "").lower() in shared_hosts:
                raise ValueError(
                    f"{name} must be the school's own parent host, never the shared tier (ADR-0072)"
                )

    @property
    def effective_messaging_provider_mode(self) -> MessagingProviderMode:
        """``SOS_MESSAGING_PROVIDER_MODE``, else ``fake`` locally and in CI, ``live`` elsewhere."""
        if self.messaging_provider_mode is not None:
            return self.messaging_provider_mode
        return MessagingProviderMode.LIVE if self.is_production_like else MessagingProviderMode.FAKE

    def _guard_messaging(self) -> None:
        """WhatsApp messaging (ADR-0043; FR-MSG-001, FR-MSG-024): never on a dedicated host in
        R2 (owner decision D24); staging/prod never use the fake provider, and live messaging
        needs the Meta app id and secret (no ``dev-only`` values)."""
        self._guard_whatsapp_relay()
        if not self.messaging_enabled:
            return
        dedicated = self.deployment_mode is not DeploymentMode.SHARED
        if dedicated and not self.whatsapp_relay_enabled:
            raise ValueError(
                "SOS_MESSAGING_ENABLED on a dedicated host needs SOS_WHATSAPP_RELAY_ENABLED "
                "(D24, ADR-0070)"
            )
        if self.is_production_like and dedicated:
            if self.effective_messaging_provider_mode is MessagingProviderMode.FAKE:
                raise ValueError(f"SOS_MESSAGING_PROVIDER_MODE=fake is not allowed in {self.env}")
            return
        if self.is_production_like:
            if self.effective_messaging_provider_mode is MessagingProviderMode.FAKE:
                raise ValueError(f"SOS_MESSAGING_PROVIDER_MODE=fake is not allowed in {self.env}")
            secret = self.meta_app_secret
            if self.meta_app_id is None or secret is None:
                raise ValueError(
                    f"SOS_META_APP_ID and SOS_META_APP_SECRET are required in {self.env}"
                )
            if "dev-only" in secret.get_secret_value() or len(secret.get_secret_value()) < 16:
                raise ValueError(f"SOS_META_APP_SECRET must be the real app secret in {self.env}")

    def _guard_whatsapp_relay(self) -> None:
        """FP-12 relay (ADR-0070; FR-MSG-089, FR-MSG-090): the relay server runs only with the
        control plane (shared); a host pulls only as a dedicated host with its heartbeat
        identity, its relay private key, the relay callback URL and the verify token Meta's
        challenge needs, and it never holds the Meta app secret (ADR-0043 decision 12)."""
        shared = self.deployment_mode is DeploymentMode.SHARED
        if self.whatsapp_relay_server_enabled and not shared:
            raise ValueError("SOS_WHATSAPP_RELAY_SERVER_ENABLED runs on the shared tier only")
        if not self.whatsapp_relay_enabled:
            return
        if shared:
            raise ValueError("SOS_WHATSAPP_RELAY_ENABLED is for dedicated hosts only")
        if self.meta_app_secret is not None:
            raise ValueError("SOS_META_APP_SECRET is never set on a dedicated host (ADR-0070)")
        required = {
            "SOS_CONTROL_PLANE_URL": self.control_plane_url,
            "SOS_DEPLOYMENT_ID": self.deployment_id,
            "SOS_DEDICATED_TENANT_ID": self.dedicated_tenant_id,
            "SOS_HEARTBEAT_KEY_ID": self.heartbeat_key_id,
            "SOS_HEARTBEAT_KEY": self.heartbeat_key,
            "SOS_WHATSAPP_RELAY_PRIVATE_KEY": self.whatsapp_relay_private_key,
            "SOS_WHATSAPP_RELAY_CALLBACK_URL": self.whatsapp_relay_callback_url,
            "SOS_META_WEBHOOK_VERIFY_TOKEN": self.meta_webhook_verify_token,
        }
        missing = [name for name, value in required.items() if not value]
        if missing:
            raise ValueError(f"SOS_WHATSAPP_RELAY_ENABLED needs {', '.join(missing)}")
        key = self.whatsapp_relay_private_key
        assert key is not None  # noqa: S101 - checked just above
        raw = key.get_secret_value()
        padded = raw + "=" * (-len(raw) % 4)
        try:
            decoded = base64.urlsafe_b64decode(padded)
        except ValueError:
            decoded = b""
        if len(decoded) != 32:
            raise ValueError("SOS_WHATSAPP_RELAY_PRIVATE_KEY must be 32 bytes, URL-safe base64")
        callback = str(self.whatsapp_relay_callback_url)
        parts = urlsplit(callback)
        if (
            parts.scheme not in ("http", "https")
            or not parts.hostname
            or re.fullmatch(r"/api/v1/webhooks/meta-relay/[A-Za-z0-9_-]{22,64}", parts.path) is None
            or parts.query
            or parts.fragment
            or parts.username
            or parts.password
        ):
            raise ValueError(
                "SOS_WHATSAPP_RELAY_CALLBACK_URL must be the relay URL shown when the relay "
                "was activated (/api/v1/webhooks/meta-relay/<route>)"
            )
        if self.is_production_like and not _is_public_https(callback):
            raise ValueError(f"SOS_WHATSAPP_RELAY_CALLBACK_URL must be public https in {self.env}")

    @property
    def effective_payments_provider_mode(self) -> PaymentsProviderMode:
        """``SOS_PAYMENTS_PROVIDER_MODE``, else ``fake`` locally and in CI, ``live`` elsewhere."""
        if self.payments_provider_mode is not None:
            return self.payments_provider_mode
        return PaymentsProviderMode.LIVE if self.is_production_like else PaymentsProviderMode.FAKE

    def _guard_payments(self) -> None:
        """Online payments (ADR-0042; FR-PAY-001): staging/prod never use the fake provider; the
        partner secret is a real one; the OAuth redirect and the webhook origin are public https
        URLs there (the webhook origin without a path)."""
        if self.webhook_base_url is not None:
            parts = urlsplit(self.webhook_base_url)
            if (
                parts.scheme not in ("http", "https")
                or not parts.hostname
                or parts.path not in ("", "/")
                or parts.query
                or parts.fragment
                or parts.username
                or parts.password
            ):
                raise ValueError(
                    "SOS_WEBHOOK_BASE_URL must be an origin (scheme and host, no path)"
                )
        if not self.is_production_like:
            return
        if self.effective_payments_provider_mode is PaymentsProviderMode.FAKE:
            raise ValueError(f"SOS_PAYMENTS_PROVIDER_MODE=fake is not allowed in {self.env}")
        # Audit 2026-11-08 CP-01: test mode moves no money, so in production its "captured"
        # payments would become real receipts. Test mode is for staging only (docs/10 §11).
        if self.env is Environment.PROD and self.razorpay_oauth_mode != "live":
            raise ValueError("SOS_RAZORPAY_OAUTH_MODE must be live in prod")
        secret = self.razorpay_partner_client_secret
        if secret is not None and (
            "dev-only" in secret.get_secret_value() or len(secret.get_secret_value()) < 16
        ):
            raise ValueError(
                f"SOS_RAZORPAY_PARTNER_CLIENT_SECRET must be the real secret in {self.env}"
            )
        for name, value in (
            ("SOS_RAZORPAY_OAUTH_REDIRECT_URI", self.razorpay_oauth_redirect_uri),
            ("SOS_WEBHOOK_BASE_URL", self.webhook_base_url),
        ):
            if value is not None and not _is_public_https(value):
                raise ValueError(f"{name} must be a public https URL in {self.env}")

    @property
    def effective_platform_payments_provider_mode(self) -> PaymentsProviderMode:
        """``SOS_PLATFORM_PAYMENTS_PROVIDER_MODE``, else ``fake`` locally and in CI, ``live``
        elsewhere (FA-13)."""
        if self.platform_payments_provider_mode is not None:
            return self.platform_payments_provider_mode
        return PaymentsProviderMode.LIVE if self.is_production_like else PaymentsProviderMode.FAKE

    def _guard_platform_payments(self) -> None:
        """FA-13 (FR-PAY-026): when SchoolOS's own invoice payments are on in staging/prod, the
        provider is live, the key id, key secret and webhook secret are all set and real, and
        production uses a live key (a test key moves no money, so its "captured" payments would
        mark real invoices paid; same reasoning as CP-01)."""
        if not (self.platform_payments_enabled and self.is_production_like):
            return
        if self.effective_platform_payments_provider_mode is PaymentsProviderMode.FAKE:
            raise ValueError(
                f"SOS_PLATFORM_PAYMENTS_PROVIDER_MODE=fake is not allowed in {self.env}"
            )
        if self.deployment_mode is not DeploymentMode.SHARED:
            raise ValueError("SOS_PLATFORM_PAYMENTS_ENABLED is for the shared tier only")
        key_id = self.platform_razorpay_key_id
        if key_id is None:
            raise ValueError(f"SOS_PLATFORM_RAZORPAY_KEY_ID is required in {self.env}")
        if self.env is Environment.PROD and not key_id.startswith("rzp_live_"):
            raise ValueError("SOS_PLATFORM_RAZORPAY_KEY_ID must be a live key in prod")
        for name, value in (
            ("SOS_PLATFORM_RAZORPAY_KEY_SECRET", self.platform_razorpay_key_secret),
            ("SOS_PLATFORM_RAZORPAY_WEBHOOK_SECRET", self.platform_razorpay_webhook_secret),
        ):
            raw = None if value is None else value.get_secret_value()
            if raw is None or "dev-only" in raw or len(raw) < 16:
                raise ValueError(f"{name} must be the real secret in {self.env}")

    def _guard_cognito_auth_events(self) -> None:
        """F12 (SEC-055, ADR-0077): in staging/prod the Cognito event key, when set, is a real
        secret (at least 32 characters, no dev-only value)."""
        secret = self.cognito_auth_events_secret
        if secret is None or not self.is_production_like:
            return
        raw = secret.get_secret_value()
        if "dev-only" in raw or len(raw) < 32:
            raise ValueError(
                f"SOS_COGNITO_AUTH_EVENTS_SECRET must be the real secret in {self.env}"
            )

    def _guard_postgres_tls(self) -> None:
        """Shared tier, staging/prod: the database is RDS across the VPC, so TLS must check the
        server's certificate and host name (audit 2026-10-05; Terraform writes
        ``sslmode=verify-full``, modules/secrets). The migrator URL is set only in the migrate
        task (the api keeps the dev-only default it never uses). Dedicated hosts reach their
        database on the host's own compose network."""
        if self.deployment_mode is not DeploymentMode.SHARED:
            return
        for name in (
            "database_url",
            "platform_database_url",
            "migrator_database_url",
            "auth_database_url",
        ):
            url = getattr(self, name).get_secret_value()
            if name in ("migrator_database_url", "auth_database_url") and "dev-only" in url:
                continue
            if not _postgres_tls_verified(url):
                raise ValueError(f"SOS_{name.upper()} must set sslmode=verify-full in {self.env}")
        # The broker and cache (ElastiCache) are reached across the VPC too: plaintext redis://
        # would carry task arguments, idempotency records and sessions unencrypted (YA-07). The
        # certificate check of a rediss:// URL is enforced in _guard_production (SEC-011). Only
        # the loopback default is let through: nothing crosses the network, and with no Valkey
        # on the task's own host it cannot connect at all.
        redis = urlsplit(self.redis_url.get_secret_value())
        if redis.scheme.lower() != "rediss" and not _is_loopback_host(redis.hostname):
            raise ValueError(f"SOS_REDIS_URL must be a rediss:// URL in {self.env}")

    @model_validator(mode="after")
    def _guard_production(self) -> Settings:
        """Fail closed: dev-only conveniences can never run in staging or production."""
        self._guard_auth()
        self._guard_support_client()
        self._guard_email()
        self._guard_llm_credentials()
        self._guard_public_origins()
        self._guard_messaging()
        self._guard_payments()
        self._guard_platform_payments()
        self._guard_cognito_auth_events()
        if self.is_production_like:
            # Anti-automation is a production control (OWASP API4:2023, ASVS 2.2.1).
            if not self.rate_limit_enabled:
                raise ValueError(f"SOS_RATE_LIMIT_ENABLED must stay true in {self.env}")
            if self.key_wrapper is KeyWrapperKind.LOCAL_DEV:
                raise ValueError("SOS_KEY_WRAPPER=local-dev is not allowed in staging/prod")
            for name in ("database_url", "platform_database_url", "service_token_key"):
                value: SecretStr = getattr(self, name)
                if "dev-only" in value.get_secret_value():
                    raise ValueError(f"{name} uses a dev-only default in {self.env}")
            self._guard_postgres_tls()
            # TLS to Valkey must check the certificate: the Celery broker would otherwise
            # accept anyone's (SEC-011, ASVS 9.2.1).
            if _tls_without_certificate_check(self.redis_url.get_secret_value()):
                raise ValueError(
                    f"SOS_REDIS_URL must set ssl_cert_reqs=required for rediss:// in {self.env}"
                )
            # TLS protects the heartbeat in transit (SEC-009); the answer is also HMAC-signed with
            # the deployment's key and verified by the host (ADR-0058, W3-05).
            if self.control_plane_url is not None and not _is_public_https(self.control_plane_url):
                raise ValueError(f"SOS_CONTROL_PLANE_URL must be a public https URL in {self.env}")
            # Invoices are tax documents: never issue them with the placeholder supplier. Only the
            # shared tier runs the control plane (billing); dedicated hosts never invoice.
            invoicing = self.deployment_mode is DeploymentMode.SHARED
            if invoicing and self.billing_supplier_gstin == DEV_SUPPLIER_GSTIN:
                raise ValueError(f"billing_supplier_gstin uses the dev placeholder in {self.env}")
            if invoicing and self.billing_supplier_legal_name == DEV_SUPPLIER_NAME:
                raise ValueError(
                    f"billing_supplier_legal_name uses the dev placeholder in {self.env}"
                )
            self._guard_knowledge()
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
