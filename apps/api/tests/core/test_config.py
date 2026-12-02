"""Settings guards: dev-only conveniences never run in staging/prod (SEC-009)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
from pydantic import SecretStr, ValidationError

from app.core.config import Environment, KeyWrapperKind, Settings

# Shared-tier staging/prod reach RDS over TLS that checks the certificate and the host name
# (Terraform writes these URLs: modules/secrets/main.tf).
TLS = "?sslmode=verify-full&sslrootcert=/etc/ssl/rds/global-bundle.pem"
APP_DB = "postgresql+psycopg://sos_app:x@db.example:5432/schoolos" + TLS
PLATFORM_DB = "postgresql+psycopg://sos_platform:y@db.example:5432/schoolos" + TLS


def test_local_defaults_are_allowed() -> None:
    assert Settings(env=Environment.LOCAL).key_wrapper is KeyWrapperKind.LOCAL_DEV


def test_prod_rejects_local_dev_key_wrapper() -> None:
    with pytest.raises(ValidationError, match="local-dev"):
        Settings(env=Environment.PROD, key_wrapper=KeyWrapperKind.LOCAL_DEV)


def test_prod_rejects_dev_only_secrets() -> None:
    with pytest.raises(ValidationError, match="dev-only"):
        Settings(env=Environment.STAGING, key_wrapper=KeyWrapperKind.KMS)


def test_prod_accepts_real_values() -> None:
    s = Settings(
        env=Environment.PROD,
        key_wrapper=KeyWrapperKind.KMS,
        database_url=SecretStr(APP_DB),
        platform_database_url=SecretStr(PLATFORM_DB),
        service_token_key=SecretStr("k" * 48),
        billing_supplier_legal_name="Example Technologies Private Limited",
        billing_supplier_gstin="37ABCDE1234F1Z5",
    )
    assert s.is_production_like


def _prod(**overrides: object) -> Settings:
    base: dict[str, object] = {
        "env": Environment.PROD,
        "key_wrapper": KeyWrapperKind.KMS,
        "database_url": SecretStr(APP_DB),
        "platform_database_url": SecretStr(PLATFORM_DB),
        "service_token_key": SecretStr("k" * 48),
        "billing_supplier_legal_name": "Example Technologies Private Limited",
        "billing_supplier_gstin": "37ABCDE1234F1Z5",
    }
    base.update(overrides)
    return Settings(**base)  # type: ignore[arg-type]


def test_FR_PLT_016_prod_rejects_placeholder_supplier_gstin() -> None:
    with pytest.raises(ValidationError, match="billing_supplier_gstin"):
        _prod(billing_supplier_gstin="37AAAAA0000A1Z5")


def test_FR_PLT_016_prod_rejects_dev_supplier_name() -> None:
    with pytest.raises(ValidationError, match="billing_supplier_legal_name"):
        _prod(billing_supplier_legal_name="SchoolOS Synthetic Supplier (dev)")


def test_FR_PLT_016_prod_accepts_real_supplier_identity() -> None:
    assert _prod().billing_supplier_gstin == "37ABCDE1234F1Z5"


def test_FR_PLT_016_dedicated_hosts_do_not_need_a_supplier_identity() -> None:
    from app.core.config import DEV_SUPPLIER_GSTIN, DEV_SUPPLIER_NAME, DeploymentMode

    s = _prod(
        deployment_mode=DeploymentMode.DEDICATED,
        billing_supplier_gstin=DEV_SUPPLIER_GSTIN,
        billing_supplier_legal_name=DEV_SUPPLIER_NAME,
    )
    assert s.deployment_mode is DeploymentMode.DEDICATED


def test_every_setting_is_documented_in_docs_10_section_11() -> None:
    """CLAUDE.md §4/§5: every SOS_* setting and its default is listed in docs/10 §11."""
    docs = (
        Path(__file__).resolve().parents[4] / "docs" / "10-infrastructure-and-devops.md"
    ).read_text("utf-8")
    section = docs[docs.index("## 11. Local development") : docs.index("## 12.")]
    documented = set(re.findall(r"`([A-Z][A-Z0-9_]+)`", section))
    names = set()
    for field_name, field in Settings.model_fields.items():
        alias = field.validation_alias
        names.add(alias if isinstance(alias, str) else f"SOS_{field_name.upper()}")
    assert sorted(names - documented) == []


def _settings_defaults() -> dict[str, object]:
    out: dict[str, object] = {}
    for field_name, field in Settings.model_fields.items():
        alias = field.validation_alias
        name = alias if isinstance(alias, str) else f"SOS_{field_name.upper()}"
        default = field.default
        if isinstance(default, SecretStr):
            default = default.get_secret_value()
        out[name] = getattr(default, "value", default)  # enums by value
    return out


def _variable_rows() -> list[tuple[list[str], str]]:
    """(names, default cell) for each row of the ``| Variable | Default | Purpose |`` tables in
    docs/10 §11 (the settings tables; the web and marketing tables use other headers)."""
    docs = (
        Path(__file__).resolve().parents[4] / "docs" / "10-infrastructure-and-devops.md"
    ).read_text("utf-8")
    section = docs[docs.index("## 11. Local development") : docs.index("## 12.")]
    rows: list[tuple[list[str], str]] = []
    in_table = False
    for line in section.splitlines():
        if line.startswith("| Variable | Default | Purpose |"):
            in_table = True
            continue
        if not line.startswith("|"):
            in_table = False
            continue
        if in_table and not line.startswith("|---"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            names = re.findall(r"`([A-Z][A-Z0-9_]+)`", cells[0])
            if names:
                rows.append((names, cells[1]))
    return rows


def test_SEC_009_every_documented_setting_exists() -> None:
    """The reverse of the check above: a name in a docs/10 §11 settings table that
    ``Settings`` does not read is a stale or never-built setting (T1, D100)."""
    known = set(_settings_defaults())
    stale = sorted({n for names, _ in _variable_rows() for n in names} - known)
    assert stale == [], f"docs/10 §11 lists names config.py never reads: {stale}"


_LITERAL = re.compile(r"^`?(?P<v>[A-Za-z0-9_.:/@+-]+)`?$")


def _same(default: object, written: str) -> bool:
    if default is None:
        return written.lower() in {"none", "unset", "empty"}
    if isinstance(default, bool):
        return written.lower() == str(default).lower()
    if isinstance(default, int | float):
        try:
            return float(written) == float(default)
        except ValueError:
            return False
    if isinstance(default, tuple | list | frozenset | set):
        return written == ",".join(str(v) for v in default)
    return written == str(default)


def test_SEC_009_documented_literal_defaults_match_settings() -> None:
    """Where docs/10 §11 writes a default as a plain literal (one per name, e.g. ``5000`` or
    ```shared```), it is the ``Settings`` default. Prose defaults ("local `sos_app` URL",
    "25 MiB", "unset: `fake` in local/ci") are left to review (T1, D100)."""
    defaults = _settings_defaults()
    wrong: list[str] = []
    checked = 0
    for names, cell in _variable_rows():
        parts = [p.strip() for p in re.split(r",\s*(?![^()]*\))", cell)]
        if len(parts) != len(names):
            continue
        for name, part in zip(names, parts, strict=True):
            m = _LITERAL.match(part)
            if m is None or name not in defaults or m["v"] in defaults:
                continue  # prose, an unknown name, or "defaults to another setting"
            checked += 1
            if not _same(defaults[name], m["v"]):
                wrong.append(f"{name}: docs {m['v']!r}, Settings {defaults[name]!r}")
    assert checked > 50, f"only {checked} literal defaults parsed: did the table format change?"
    assert wrong == [], wrong


@pytest.mark.parametrize(
    "url",
    [
        "http://admin.schoolos.example",
        "https://localhost:8000",
        "https://127.0.0.1",
        "ftp://admin.schoolos.example",
    ],
)
def test_SEC_009_prod_rejects_a_control_plane_url_that_is_not_public_https(url: str) -> None:
    """The heartbeat answer (announcements shown to school users) is not signed, so a
    dedicated host talks to the control plane over public https only (SEC-009, FR-PLT-026)."""
    from app.core.config import DeploymentMode

    with pytest.raises(ValidationError, match="SOS_CONTROL_PLANE_URL"):
        _prod(deployment_mode=DeploymentMode.DEDICATED, control_plane_url=url)


def test_SEC_009_prod_accepts_a_public_https_control_plane_url() -> None:
    from app.core.config import DeploymentMode

    s = _prod(
        deployment_mode=DeploymentMode.DEDICATED,
        control_plane_url="https://admin.schoolos.example",
    )
    assert s.control_plane_url == "https://admin.schoolos.example"


@pytest.mark.parametrize(
    "url",
    [
        "rediss://:token@valkey.example.internal:6379/0",
        "rediss://:token@valkey.example.internal:6379/0?ssl_cert_reqs=none",
        "rediss://:token@valkey.example.internal:6379/0?ssl_cert_reqs=CERT_NONE",
        "rediss://:token@valkey.example.internal:6379/0?ssl_cert_reqs=optional",
        "rediss://:token@valkey.example.internal:6379/0?ssl_cert_reqs=required&ssl_cert_reqs=none",
    ],
)
def test_SEC_011_prod_rejects_a_valkey_tls_url_without_certificate_checks(url: str) -> None:
    """The Celery broker (kombu) treats a rediss:// URL without ssl_cert_reqs as CERT_NONE, so
    the worker's TLS to Valkey would accept any certificate (audit 2026-10-05 P2-01)."""
    with pytest.raises(ValidationError, match="SOS_REDIS_URL"):
        _prod(redis_url=SecretStr(url))


@pytest.mark.parametrize(
    "url",
    [
        "rediss://:token@valkey.example.internal:6379/0?ssl_cert_reqs=required",
        "rediss://:token@valkey.example.internal:6379/0?ssl_cert_reqs=CERT_REQUIRED",
    ],
)
def test_SEC_011_prod_accepts_a_verified_or_internal_valkey_url(url: str) -> None:
    assert _prod(redis_url=SecretStr(url)).redis_url.get_secret_value() == url


@pytest.mark.parametrize("env", [Environment.STAGING, Environment.PROD])
@pytest.mark.parametrize(
    "url",
    ["redis://:token@valkey.example.internal:6379/0", "redis://:token@10.0.3.17:6379/0"],
)
def test_YA_07_SEC_011_shared_tier_refuses_a_plaintext_valkey_url(
    env: Environment, url: str
) -> None:
    """Audit 2026-11-09 YA-07: on the shared tier the broker and cache are reached across the
    VPC, so a plaintext ``redis://`` URL would carry task arguments and sessions unencrypted.
    Postgres already had the matching guard (``sslmode=verify-full``)."""
    with pytest.raises(ValidationError, match=r"SOS_REDIS_URL must be a rediss://"):
        _prod(env=env, redis_url=SecretStr(url))


def test_YA_07_dedicated_hosts_keep_plaintext_valkey_on_the_compose_network() -> None:
    # Dedicated hosts: plaintext on the internal, isolated compose network (docs/10 §15).
    from app.core.config import DeploymentMode

    url = "redis://:token@valkey:6379/0"
    s = _prod(deployment_mode=DeploymentMode.DEDICATED, redis_url=SecretStr(url))
    assert s.redis_url.get_secret_value() == url


def test_SEC_011_local_allows_rediss_without_certificate_checks() -> None:
    url = "rediss://localhost:6380/0"
    assert Settings(env=Environment.LOCAL, redis_url=SecretStr(url)).redis_url is not None


def test_SEC_009_local_allows_a_plain_http_control_plane_url() -> None:
    s = Settings(env=Environment.LOCAL, control_plane_url="http://localhost:8000")
    assert s.control_plane_url == "http://localhost:8000"


@pytest.mark.parametrize(
    "field", ["database_url", "platform_database_url", "migrator_database_url"]
)
@pytest.mark.parametrize(
    "query",
    [
        "",
        "?sslmode=require",
        "?sslmode=verify-ca",
        "?sslmode=disable",
        "?sslmode=prefer",
        "?sslmode=verify-full&sslmode=disable",
        "?SSLMODE=verify-full",
    ],
)
def test_SEC_011_shared_prod_requires_verify_full_tls_to_postgres(field: str, query: str) -> None:
    """Audit 2026-10-05 (platform hardening, "TLS guard for Postgres"): in the shared tier the
    database is RDS across the VPC, so every database URL the process is given must check the
    server certificate and host name (``sslmode=verify-full``, exactly once)."""
    url = f"postgresql+psycopg://sos_role:z@db.example:5432/schoolos{query}"
    with pytest.raises(ValidationError, match="sslmode=verify-full"):
        _prod(**{field: SecretStr(url)})


def test_SEC_011_shared_prod_accepts_verify_full_and_an_unset_migrator_url() -> None:
    s = _prod()  # the api containers do not set SOS_MIGRATOR_DATABASE_URL (dev-only default)
    assert "verify-full" in s.database_url.get_secret_value()
    migrator = "postgresql+psycopg://sos_migrator:m@db.example:5432/schoolos" + TLS
    assert _prod(migrator_database_url=SecretStr(migrator)).migrator_database_url


def test_SEC_011_dedicated_hosts_and_local_do_not_need_postgres_tls() -> None:
    """A dedicated host's database is on its own compose network; local and CI use Docker."""
    from app.core.config import DeploymentMode

    plain = SecretStr("postgresql+psycopg://sos_app:x@db:5432/schoolos")
    s = _prod(deployment_mode=DeploymentMode.DEDICATED, database_url=plain)
    assert s.deployment_mode is DeploymentMode.DEDICATED
    assert Settings(env=Environment.LOCAL, database_url=plain).database_url == plain


def test_CP_01_SEC_009_prod_rejects_razorpay_oauth_test_mode() -> None:
    """Audit 2026-11-08 CP-01: Razorpay test mode moves no money; in production its "captured"
    payments would become real receipts in the school's gap-free series."""
    with pytest.raises(ValidationError, match="SOS_RAZORPAY_OAUTH_MODE"):
        _prod(razorpay_oauth_mode="test")


def test_CP_01_staging_allows_razorpay_oauth_test_mode() -> None:
    s = _prod(env=Environment.STAGING, razorpay_oauth_mode="test")
    assert s.razorpay_oauth_mode == "test"
    assert _prod().razorpay_oauth_mode == "live"


# --- local ports (FR-DEMO-035) -------------------------------------------------------------------

LOCAL_PORTS = {"SOS_API_PORT": "8000", "SOS_WEB_PORT": "3000", "SOS_OIDC_PORT": "8080"}


def _ports_table() -> dict[str, str]:
    """name -> default of the ``| Variable | Default | Read by |`` table in docs/10 §11."""
    docs = (
        Path(__file__).resolve().parents[4] / "docs" / "10-infrastructure-and-devops.md"
    ).read_text("utf-8")
    section = docs[docs.index("## 11. Local development") : docs.index("## 12.")]
    start = section.index("| Variable | Default | Read by |")
    rows: dict[str, str] = {}
    for line in section[start:].splitlines()[2:]:
        if not line.startswith("|"):
            break
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        names = re.findall(r"`([A-Z][A-Z0-9_]+)`", cells[0])
        for name, default in zip(names, re.split(r",\s*", cells[1]), strict=True):
            rows[name] = default
    return rows


def test_FR_DEMO_035_local_ports_are_documented_with_their_defaults() -> None:
    table = _ports_table()
    assert {k: table.get(k) for k in LOCAL_PORTS} == LOCAL_PORTS


def test_FR_DEMO_035_local_ports_are_launcher_variables_not_settings() -> None:
    # The API never reads a port: dev.py and compose turn them into the URLs Settings reads.
    names = {
        f.validation_alias if isinstance(f.validation_alias, str) else f"SOS_{n.upper()}"
        for n, f in Settings.model_fields.items()
    }
    assert names.isdisjoint(LOCAL_PORTS)
    assert names.isdisjoint(_ports_table())


# --- accounts and sign-in (ADR-0080; FR-ACC-002; SEC-056) -----------------------------------------


def test_FR_ACC_002_issuers_default_to_the_apps_own_address() -> None:
    from app.identity.tokens import is_dev_issuer

    local = Settings(env=Environment.LOCAL, email_app_url=None)
    assert local.staff_issuer == "http://localhost:3000/auth/staff"
    assert local.operator_issuer == "http://localhost:3000/auth/operator"
    assert is_dev_issuer(local.staff_issuer)
    own = Settings(env=Environment.LOCAL, email_app_url="https://app.example.test/")
    assert own.staff_issuer == "https://app.example.test/auth/staff"
    with pytest.raises(ValueError, match="SOS_AUTH_OPERATOR_ISSUER must differ"):
        Settings(auth_staff_issuer="https://x.test/a", auth_operator_issuer="https://x.test/a/")


def test_SEC_056_the_secret_ring_refuses_weak_repeated_and_dev_only_entries() -> None:
    good, older = "n" * 40, "o" * 40
    ring = Settings(auth_secret=SecretStr(f"{good}, {older}")).checked_auth_secret()
    assert ring == (good, older)
    for bad in ("short", f"{good},short", f"{good},{good}", "__SET_ME__"):
        with pytest.raises(ValueError, match="SOS_AUTH_SECRET") as caught:
            Settings(auth_secret=SecretStr(bad))
        assert good not in str(caught.value)
    production: dict[str, Any] = {
        "env": Environment.PROD,
        "key_wrapper": KeyWrapperKind.KMS,
        "database_url": SecretStr("postgresql+psycopg://a:x@db/s?sslmode=verify-full"),
        "platform_database_url": SecretStr("postgresql+psycopg://p:x@db/s?sslmode=verify-full"),
        "service_token_key": SecretStr("k" * 48),
    }
    # A process that signs nobody in has none of them; it is refused where it would use one.
    beat = Settings(**production)
    for use in (
        beat.checked_auth_secret,
        beat.checked_auth_signing_keys,
        beat.checked_auth_database_url,
    ):
        with pytest.raises(ValueError, match="SOS_AUTH_"):
            use()
    for change, message in (
        ({"auth_secret": SecretStr("dev-only-" + "x" * 40)}, "SOS_AUTH_SECRET uses a dev-only"),
        ({"auth_local_mfa": "assumed"}, "SOS_AUTH_LOCAL_MFA must be required"),
        ({"auth_staff_issuer": "http://localhost:3000/auth/staff"}, "SOS_AUTH_STAFF_ISSUER must"),
        (
            {"auth_database_url": SecretStr("postgresql+psycopg://sos_auth:x@db/s")},
            "SOS_AUTH_DATABASE_URL must set sslmode=verify-full",
        ),
    ):
        with pytest.raises(ValueError, match=message):
            Settings(**{**production, **change})
