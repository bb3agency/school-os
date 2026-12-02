"""The API, the worker and beat start with a complete production environment and refuse a wrong one
with a message that names what to set (wave P1-1, D108; NFR-PRD-006, SEC-009).

The environments are built from the names the deployment really passes (Terraform's ECS tasks, the
dedicated host's compose file), so a setting that becomes required and is not wired fails here."""

from __future__ import annotations

import base64
import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from pydantic import ValidationError

from app.core.config import DeploymentMode, Environment, Settings, get_settings
from app.core.startup import StartUpRefused, check_start_up, start_up_problems

TESTS = Path(__file__).resolve().parents[1]


def _load(name: str, path: Path) -> ModuleType:
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


PS = _load("sos_test_prod_support", TESTS / "prod_support.py")
EC = _load("sos_test_env_contract", TESTS / "deploy" / "test_env_contract.py")

HEARTBEAT_KEY = base64.urlsafe_b64encode(b"synthetic-heartbeat-key-32-bytes").decode().rstrip("=")
REAL_SHAPES = {
    "SOS_AUDIT_SIGNING_KEY_ARN": PS.SIGNING_KEY_ARN,
    "SOS_S3_KMS_KEY_ID": PS.DATA_KEY_ARN,
    "SOS_HEARTBEAT_KEY": HEARTBEAT_KEY,
    "SOS_S3_BUCKET_FILES": PS.FILES_BUCKET,
    "SOS_S3_BUCKET_AUDIT": PS.AUDIT_BUCKET,
}


def _settings(monkeypatch: pytest.MonkeyPatch, **overrides: str | None) -> Settings:
    PS.set_environment(monkeypatch, PS.api_environment(**overrides))
    return Settings()


def _host_environment(service: str) -> dict[str, str]:
    host = EC.dedicated_host_env()
    env = {k: EC.interpolate(v, host) for k, v in EC.compose_env(service).items()}
    return {**env, **{k: v for k, v in REAL_SHAPES.items() if k in env}}


# --- the right environment ------------------------------------------------------------------------


def test_NFR_PRD_006_a_complete_production_environment_is_accepted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert start_up_problems(_settings(monkeypatch)) == []


@pytest.mark.parametrize("env", ["staging", "prod"])
@pytest.mark.parametrize("module", ["api", "worker", "worker_pdf", "beat"])
def test_NFR_PRD_006_shared_tier_tasks_pass_the_start_up_check(
    monkeypatch: pytest.MonkeyPatch, module: str, env: str
) -> None:
    deployed = EC.terraform_container_env(module, env)
    deployed.update({k: v for k, v in REAL_SHAPES.items() if k in deployed})
    check_start_up(EC.build_settings(monkeypatch, deployed))


@pytest.mark.parametrize("service", ["api", "worker", "beat"])
def test_NFR_PRD_006_dedicated_containers_pass_the_start_up_check(
    monkeypatch: pytest.MonkeyPatch, service: str
) -> None:
    settings = EC.build_settings(monkeypatch, _host_environment(service))
    assert settings.deployment_mode is DeploymentMode.DEDICATED
    check_start_up(settings)


def test_NFR_PRD_006_local_and_ci_are_not_checked() -> None:
    for env in (Environment.LOCAL, Environment.CI):
        check_start_up(Settings(env=env))


# --- each wrong one -------------------------------------------------------------------------------

WRONG: list[tuple[dict[str, str | None], str]] = [
    ({"SOS_KMS_DATA_KEY_ARN": None}, "SOS_KMS_DATA_KEY_ARN must be the ARN"),
    ({"SOS_KMS_DATA_KEY_ARN": "alias/sos-prod-data"}, "SOS_KMS_DATA_KEY_ARN must be the ARN"),
    ({"SOS_AUDIT_SIGNING_KEY_ARN": None}, "SOS_AUDIT_SIGNING_KEY_ARN must be the ARN"),
    ({"SOS_AUDIT_SIGNING_KEY_ARN": PS.DATA_KEY_ARN}, "must be the signing key, not the data key"),
    ({"SOS_S3_KMS_KEY_ID": None}, "SOS_S3_KMS_KEY_ID must be the ARN"),
    ({"SOS_S3_BUCKET_FILES": None}, "SOS_S3_BUCKET_FILES must be the name"),
    ({"SOS_S3_BUCKET_FILES": "files.schoolos.in"}, "SOS_S3_BUCKET_FILES must be the name"),
    ({"SOS_S3_BUCKET_AUDIT": None}, "SOS_S3_BUCKET_AUDIT must be the name"),
    ({"SOS_S3_BUCKET_AUDIT": PS.FILES_BUCKET}, "SOS_S3_BUCKET_AUDIT must be a bucket of its own"),
    ({"SOS_S3_ENDPOINT_URL": "http://s3:8333"}, "SOS_S3_ENDPOINT_URL is for local"),
    ({"SOS_S3_PRESIGN_ENDPOINT_URL": "http://localhost:8333"}, "SOS_S3_PRESIGN_ENDPOINT_URL is"),
    ({"SOS_OIDC_ISSUER": None}, "SOS_OIDC_ISSUER must be the public https address"),
    ({"SOS_OIDC_AUDIENCE": None}, "SOS_OIDC_AUDIENCE must be the app client id"),
    ({"SOS_OIDC_JWKS_URI": "http://oidc:8080/jwks"}, "SOS_OIDC_JWKS_URI must be a public https"),
    ({"SOS_PLATFORM_OIDC_AUDIENCE": None}, "SOS_PLATFORM_OIDC_AUDIENCE must be the app client id"),
    ({"SOS_PLATFORM_OIDC_AUDIENCE": PS.STAFF_CLIENT}, "must not be the staff app client"),
    ({"SOS_SERVICE_TOKEN_KEY": "short-key"}, "SOS_SERVICE_TOKEN_KEY must be at least 32"),
    ({"SOS_VERSION": None}, "SOS_VERSION must be the release"),
    ({"SOS_BILLING_SUPPLIER_ADDRESS": None}, "SOS_BILLING_SUPPLIER_ADDRESS must be the registered"),
    ({"SOS_BILLING_SUPPLIER_STATE_CODE": "36"}, "SOS_BILLING_SUPPLIER_STATE_CODE must be"),
]
REFUSED_BY_SETTINGS: list[tuple[dict[str, str | None], str]] = [
    ({"SOS_KEY_WRAPPER": "local-dev"}, "SOS_KEY_WRAPPER=local-dev is not allowed"),
    ({"SOS_DATABASE_URL": None}, "database_url uses a dev-only default"),
    ({"SOS_REDIS_URL": "redis://api:x@valkey.example:6379/0"}, "SOS_REDIS_URL must be a rediss://"),
    ({"SOS_REDIS_URL": "rediss://api:x@valkey.example:6379/0"}, "ssl_cert_reqs=required"),
    ({"SOS_BILLING_SUPPLIER_GSTIN": None}, "billing_supplier_gstin uses the dev placeholder"),
    ({"SOS_EMAIL_PROVIDER": "fake"}, "SOS_EMAIL_PROVIDER=fake is not allowed"),
    ({"SOS_EMAIL_FROM": None}, "SOS_EMAIL_FROM must be set"),
    ({"SOS_EMAIL_APP_URL": "http://localhost:3000"}, "SOS_EMAIL_APP_URL must be a public https"),
    ({"SOS_RATE_LIMIT_ENABLED": "false"}, "SOS_RATE_LIMIT_ENABLED must stay true"),
    ({"SOS_PAYMENTS_PROVIDER_MODE": "fake"}, "SOS_PAYMENTS_PROVIDER_MODE=fake is not allowed"),
    ({"SOS_KB_PROVIDER_MODE": "fake"}, "SOS_KB_PROVIDER_MODE=fake is not allowed"),
    ({"SOS_KB_ENABLED": "true"}, "SOS_KB_ENABLED needs SOS_LLM_GCP_PROJECT"),
    ({"SOS_MESSAGING_ENABLED": "true"}, "SOS_META_APP_ID and SOS_META_APP_SECRET are required"),
    ({"SOS_PUBLIC_BASE_URL": PS.APP_ORIGIN}, "must not be the staff app's origin"),
    ({"SOS_SUPPORT_OIDC_AUDIENCE": PS.STAFF_CLIENT}, "must be a dedicated app client"),
    (
        {"SOS_COGNITO_AUTH_EVENTS_SECRET": "short"},
        "SOS_COGNITO_AUTH_EVENTS_SECRET must be the real",
    ),
    ({"SOS_LLM_GCP_LOCATION": "us-central1"}, "SOS_LLM_GCP_LOCATION must be an India region"),
    ({"SOS_RAZORPAY_OAUTH_MODE": "test"}, "SOS_RAZORPAY_OAUTH_MODE must be live in prod"),
    ({"SOS_PLATFORM_PAYMENTS_ENABLED": "true"}, "SOS_PLATFORM_RAZORPAY_KEY_ID is required"),
    ({"SOS_TRUSTED_PROXIES": "0.0.0.0/0"}, "must not trust every address"),
]


@pytest.mark.parametrize(("change", "message"), WRONG, ids=[m for _, m in WRONG])
def test_NFR_PRD_006_a_wrong_environment_is_refused_by_name(
    monkeypatch: pytest.MonkeyPatch, change: dict[str, str | None], message: str
) -> None:
    settings = _settings(monkeypatch, **change)
    with pytest.raises(StartUpRefused, match="cannot start in prod") as caught:
        check_start_up(settings)
    assert message in str(caught.value)
    assert len(start_up_problems(settings)) == 1  # the one thing that is wrong, nothing else
    for value in change.values():
        assert value is None or len(value) < 3 or value not in str(caught.value)


@pytest.mark.parametrize(
    ("change", "message"), REFUSED_BY_SETTINGS, ids=[m for _, m in REFUSED_BY_SETTINGS]
)
def test_NFR_PRD_006_settings_refuse_what_must_never_run_in_production(
    monkeypatch: pytest.MonkeyPatch, change: dict[str, str | None], message: str
) -> None:
    with pytest.raises(ValidationError) as caught:
        _settings(monkeypatch, **change)
    assert message in str(caught.value)


@pytest.mark.parametrize(
    "name",
    [
        "SOS_CONTROL_PLANE_URL",
        "SOS_DEPLOYMENT_ID",
        "SOS_DEDICATED_TENANT_ID",
        "SOS_HEARTBEAT_KEY_ID",
        "SOS_HEARTBEAT_KEY",
    ],
)
def test_NFR_PRD_006_a_dedicated_host_without_its_identity_is_refused(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    env = _host_environment("worker")
    del env[name]
    problems = start_up_problems(EC.build_settings(monkeypatch, env))
    assert [p.split(" ", 1)[0] for p in problems] == [name]


def test_NFR_PRD_006_every_problem_is_named_at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _settings(monkeypatch, SOS_KMS_DATA_KEY_ARN=None, SOS_VERSION=None)
    with pytest.raises(StartUpRefused) as caught:
        check_start_up(settings)
    assert "SOS_KMS_DATA_KEY_ARN" in str(caught.value)
    assert "SOS_VERSION" in str(caught.value)


# --- the processes --------------------------------------------------------------------------------


def test_NFR_PRD_006_api_worker_and_beat_start_or_refuse(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.main import create_app
    from sos_worker import celery_app

    def start(**change: str | None) -> tuple[Any, Any]:
        settings = _settings(monkeypatch, **change)
        monkeypatch.setattr(celery_app, "get_settings", lambda: settings)
        return create_app(settings), celery_app.create_celery()

    try:
        api, celery = start()
        assert api.openapi_url is None  # no API schema or docs in production
        broker = celery.connection_for_write()
        assert broker.ssl  # the certificate of the broker is checked
        assert "required" in str(broker.ssl).lower() or "CERT_REQUIRED" in str(broker.ssl)
        schedule = celery.conf.beat_schedule
        celery.loader.import_default_modules()
        unknown = {e["task"] for e in schedule.values()} - set(celery.tasks)
        assert not unknown, unknown
        with pytest.raises(StartUpRefused, match="SOS_S3_KMS_KEY_ID"):
            start(SOS_S3_KMS_KEY_ID=None)
        with pytest.raises(StartUpRefused, match="SOS_S3_KMS_KEY_ID"):
            celery_app.create_celery()
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()
        create_app()  # logging and tracing as the other tests expect them
