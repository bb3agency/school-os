"""Start-up check of the API, the worker and beat in staging and production (NFR-PRD-006).

``Settings`` itself refuses what must never run there (a local key wrapper, dev secrets,
unverified TLS). It cannot ask for everything a service needs: the migrate and bootstrap commands
load the same settings without it. A missing key ARN, bucket or sign-in pool therefore let the API
start and answer every request that needed it with an error. :func:`check_start_up` runs in
``create_app`` and ``create_celery`` and refuses to start, naming every problem at once by the
environment variable to set. Values are never repeated (some are secrets).
"""

from __future__ import annotations

import base64
import re
import uuid

from pydantic import SecretStr

from app.core.config import (
    DEV_SUPPLIER_ADDRESS,
    DeploymentMode,
    Settings,
    _is_public_https,
)

MIN_SERVICE_TOKEN_KEY_BYTES = 32
HEARTBEAT_KEY_BYTES = 32
_KMS_KEY = re.compile(
    r"arn:aws[a-z-]*:kms:[a-z0-9-]+:[0-9]{12}:(?:key/[0-9a-fA-F-]{1,64}|key/mrk-[0-9a-f]{32}"
    r"|alias/[A-Za-z0-9/_-]{1,250})"
)
# A dot would put the bucket outside S3's wildcard certificate (virtual-hosted addressing).
_BUCKET = re.compile(r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]")


class StartUpRefused(RuntimeError):
    """The environment of this staging/production process is incomplete or wrong."""


def _default(name: str) -> object:
    return Settings.model_fields[name].default


def _aws_problems(s: Settings) -> list[str]:
    problems = [
        f"{name} must be the ARN of a KMS key"
        for name, value in (
            ("SOS_KMS_DATA_KEY_ARN", s.kms_data_key_arn),
            ("SOS_AUDIT_SIGNING_KEY_ARN", s.audit_signing_key_arn),
            ("SOS_S3_KMS_KEY_ID", s.s3_kms_key_id),
        )
        if not _KMS_KEY.fullmatch(value or "")
    ]
    if s.audit_signing_key_arn and s.audit_signing_key_arn == s.kms_data_key_arn:
        problems.append("SOS_AUDIT_SIGNING_KEY_ARN must be the signing key, not the data key")
    buckets = {
        "SOS_S3_BUCKET_FILES": (s.s3_bucket_files, _default("s3_bucket_files")),
        "SOS_S3_BUCKET_AUDIT": (s.s3_bucket_audit, _default("s3_bucket_audit")),
    }
    problems += [
        f"{name} must be the name of the environment's bucket (letters, digits and hyphens)"
        for name, (value, local) in buckets.items()
        if value == local or not _BUCKET.fullmatch(value)
    ]
    if s.s3_bucket_files == s.s3_bucket_audit:
        problems.append("SOS_S3_BUCKET_AUDIT must be a bucket of its own (Object Lock)")
    problems += [
        f"{name} is for local development (SeaweedFS); leave it unset to use Amazon S3"
        for name, value in (
            ("SOS_S3_ENDPOINT_URL", s.s3_endpoint_url),
            ("SOS_S3_PRESIGN_ENDPOINT_URL", s.s3_presign_endpoint_url),
        )
        if value
    ]
    return problems


def _sign_in_problems(s: Settings) -> list[str]:
    """The sign-in pools: never the local stub. Operator sign-in exists on the shared tier only."""
    pools = [("SOS_OIDC", s.oidc_issuer, s.oidc_jwks_uri, s.oidc_audience, "oidc_audience")]
    if s.deployment_mode is DeploymentMode.SHARED:
        pools.append(
            (
                "SOS_PLATFORM_OIDC",
                s.platform_oidc_issuer,
                s.platform_oidc_jwks_uri,
                s.platform_oidc_audience,
                "platform_oidc_audience",
            )
        )
    problems: list[str] = []
    for prefix, issuer, jwks, audience, field in pools:
        if not _is_public_https(issuer):
            problems.append(f"{prefix}_ISSUER must be the public https address of the user pool")
        if jwks and not _is_public_https(jwks):
            problems.append(f"{prefix}_JWKS_URI must be a public https address (or unset)")
        if not audience.strip() or audience == _default(field):
            problems.append(f"{prefix}_AUDIENCE must be the app client id of the user pool")
    if len(pools) == 2 and s.oidc_audience == s.platform_oidc_audience:
        problems.append("SOS_PLATFORM_OIDC_AUDIENCE must not be the staff app client")
    return problems


def _is_uuid(value: str | None) -> bool:
    try:
        uuid.UUID(value or "")
    except ValueError:
        return False
    return True


def _is_key(value: SecretStr | None) -> bool:
    raw = "" if value is None else value.get_secret_value()
    try:
        return len(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))) == HEARTBEAT_KEY_BYTES
    except ValueError:
        return False


def _host_problems(s: Settings) -> list[str]:
    """A dedicated host knows its school and its heartbeat identity (ADR-0015, FR-PLT-024)."""
    checks = {
        "SOS_CONTROL_PLANE_URL must be the control plane's address": bool(s.control_plane_url),
        "SOS_DEPLOYMENT_ID must be the host's id (a UUID)": _is_uuid(s.deployment_id),
        "SOS_DEDICATED_TENANT_ID must be the school's id (a UUID)": _is_uuid(s.dedicated_tenant_id),
        "SOS_HEARTBEAT_KEY_ID must be the id of the heartbeat key": bool(s.heartbeat_key_id),
        "SOS_HEARTBEAT_KEY must be the 32-byte heartbeat key": _is_key(s.heartbeat_key),
    }
    return [message for message, ok in checks.items() if not ok]


def start_up_problems(s: Settings) -> list[str]:
    """What is missing or wrong, one sentence each; empty outside staging/production."""
    if not s.is_production_like:
        return []
    problems = [*_aws_problems(s), *_sign_in_problems(s)]
    if len(s.service_token_key.get_secret_value().encode()) < MIN_SERVICE_TOKEN_KEY_BYTES:
        problems.append("SOS_SERVICE_TOKEN_KEY must be at least 32 characters")
    if s.version == _default("version"):
        problems.append("SOS_VERSION must be the release that is running")
    if s.deployment_mode is DeploymentMode.SHARED:
        if s.billing_supplier_address == DEV_SUPPLIER_ADDRESS:
            problems.append("SOS_BILLING_SUPPLIER_ADDRESS must be the registered address")
        if not s.billing_supplier_gstin.startswith(s.billing_supplier_state_code):
            problems.append("SOS_BILLING_SUPPLIER_STATE_CODE must be the GSTIN's first two digits")
    else:
        problems += _host_problems(s)
    return problems


def check_start_up(s: Settings) -> None:
    """Refuse to start a staging/production process that could not do its work."""
    problems = start_up_problems(s)
    if problems:
        raise StartUpRefused(
            f"SchoolOS cannot start in {s.env}: " + "; ".join(problems) + " (docs/10 §11)"
        )


__all__ = ["StartUpRefused", "check_start_up", "start_up_problems"]
