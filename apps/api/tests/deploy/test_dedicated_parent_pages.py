"""Parent link pages on dedicated hosts (ADR-0072; FR-DED-001..FR-DED-012; SEC-036).

A dedicated school's parent pages (``/p/*``), certificate checks (``/v``) and disclosure page
(``/d/*``) are served by its **own host**, on a parent host name of their own (``SOS_PARENT_HOST``,
Terraform ``parent_host``), never by the shared tier. These tests pin the deploy side from the
files themselves (no Docker, Caddy or Terraform needed): the host env, compose, the Caddyfile and
the API's start-up guards. Synthetic host names only.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError
from tests.deploy.test_env_contract import (
    APP_CONTAINERS,
    build_settings,
    compose_env,
    dedicated_host_env,
    interpolate,
)

from app.core.config import DeploymentMode, Environment, Settings

REPO = Path(__file__).resolve().parents[4]
DEDICATED = REPO / "deploy" / "dedicated"
CADDYFILE = DEDICATED / "Caddyfile"
LIB = DEDICATED / "scripts" / "lib.sh"
HOST_MODULE = REPO / "infra" / "terraform" / "modules" / "dedicated_host"
CLOUD_INIT = HOST_MODULE / "templates" / "cloud-init.yaml.tftpl"

PARENT_HOST = "parents.demo-school.example.test"
PARENT_ORIGIN = f"https://{PARENT_HOST}"
STAFF_HOST = "demo-school.example.test"


def _block(text: str, header: str) -> str:
    start = text.index("{", text.index(header) + len(header.rstrip("{ ")))
    depth = 0
    for i in range(start, len(text)):
        depth += {"{": 1, "}": -1}.get(text[i], 0)
        if depth == 0:
            return text[start + 1 : i]
    raise AssertionError(f"unbalanced block after {header!r}")


def _site() -> str:
    return _block(
        CADDYFILE.read_text(encoding="utf-8"),
        "{$SOS_PUBLIC_HOST} {$SOS_CUSTOM_DOMAIN} {$SOS_PARENT_HOST}",
    )


def _host_env(parent_host: str | None) -> dict[str, str]:
    """compose.env as scripts/lib.sh renders it, with ``SOS_PARENT_BASE_URL`` derived."""
    env = dedicated_host_env()
    env["SOS_PARENT_HOST"] = parent_host or ""
    env["SOS_PARENT_BASE_URL"] = f"https://{parent_host}" if parent_host else ""
    return env


# --- host env and compose --------------------------------------------------------------------


def test_FR_DED_001_parent_host_comes_from_terraform_into_host_env() -> None:
    assert "SOS_PARENT_HOST=${parent_host}" in CLOUD_INIT.read_text(encoding="utf-8")
    variables = (HOST_MODULE / "variables.tf").read_text(encoding="utf-8")
    parent = _block(variables, 'variable "parent_host"')
    assert 'default     = ""' in parent, "off unless the operator sets it"
    assert "public_host" in parent, "never the staff host"
    assert "custom_domain" in parent, "never the school's custom domain"


@pytest.mark.parametrize("service", APP_CONTAINERS)
def test_FR_DED_002_every_app_container_gets_the_one_parent_origin(service: str) -> None:
    env = compose_env(service)
    assert env["SOS_PUBLIC_BASE_URL"] == "${SOS_PARENT_BASE_URL:-}"
    assert env["SOS_VERIFY_BASE_URL"] == "${SOS_PARENT_BASE_URL:-}"
    assert "SOS_PARENT_HOST" not in env, "only Caddy routes by the host name"


def test_FR_DED_002_web_and_caddy_get_the_parent_host() -> None:
    web = compose_env("web")
    assert web["PUBLIC_BASE_URL"] == "${SOS_PARENT_BASE_URL:-}"
    assert web["VERIFY_BASE_URL"] == "${SOS_PARENT_BASE_URL:-}"
    assert web["APP_BASE_URL"] == "https://${SOS_PUBLIC_HOST:?}"
    assert compose_env("caddy")["SOS_PARENT_HOST"] == "${SOS_PARENT_HOST:-}"


@pytest.mark.parametrize("service", APP_CONTAINERS)
def test_FR_DED_002_containers_start_without_a_parent_host(
    service: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    host_env = _host_env(None)
    env = {k: interpolate(v, host_env) for k, v in compose_env(service).items()}
    settings = build_settings(monkeypatch, env)
    assert settings.public_base_url is None
    assert settings.verify_base_url is None


@pytest.mark.parametrize("service", APP_CONTAINERS)
def test_FR_DED_002_containers_start_with_a_parent_host(
    service: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    host_env = _host_env(PARENT_HOST)
    env = {k: interpolate(v, host_env) for k, v in compose_env(service).items()}
    settings = build_settings(monkeypatch, env)
    assert settings.deployment_mode is DeploymentMode.DEDICATED
    assert settings.public_base_url == PARENT_ORIGIN
    assert settings.verify_base_url == PARENT_ORIGIN


@pytest.mark.skipif(
    sys.platform == "win32" or shutil.which("bash") is None, reason="needs a POSIX bash"
)
@pytest.mark.parametrize(
    ("parent", "custom", "expected"),
    [
        ("", "", "SOS_PARENT_BASE_URL="),
        (PARENT_HOST, "", f"SOS_PARENT_BASE_URL={PARENT_ORIGIN}"),
        ("Parents.Demo-School.example.test", "", f"SOS_PARENT_BASE_URL={PARENT_ORIGIN}"),
        (STAFF_HOST, "", None),
        ("office.demo-school.example.test", "office.demo-school.example.test", None),
        (f"{PARENT_ORIGIN}/p", "", None),
        (f"{PARENT_HOST}:8443", "", None),
    ],
)
def test_FR_DED_003_lib_derives_the_parent_origin_and_refuses_staff_hosts(
    parent: str, custom: str, expected: str | None
) -> None:
    script = f'. "{LIB.as_posix()}"; logger() {{ :; }}; parent_base_url_line'
    result = subprocess.run(
        ["bash", "-c", script],
        env={
            "PATH": "/usr/bin:/bin",
            "SOS_PUBLIC_HOST": STAFF_HOST,
            "SOS_CUSTOM_DOMAIN": custom,
            "SOS_PARENT_HOST": parent,
        },
        capture_output=True,
        text=True,
        check=False,
    )
    if expected is None:
        assert result.returncode != 0, result.stdout
        assert "SOS_PARENT_HOST" in result.stderr
    else:
        assert result.returncode == 0, result.stderr
        assert result.stdout.strip() == expected


def test_FR_DED_003_lib_renders_the_parent_origin_into_compose_env() -> None:
    text = LIB.read_text(encoding="utf-8")
    render = text[text.index("render_compose_env() {") :]
    assert 'parent_line="$(parent_base_url_line)"' in render
    assert 'echo "$parent_line"' in render


# --- API start-up guards ---------------------------------------------------------------------


def _dedicated_prod(**overrides: object) -> Settings:
    from tests.core.test_config import _prod

    base: dict[str, object] = {
        "deployment_mode": DeploymentMode.DEDICATED,
        "control_plane_url": "https://admin.schoolos.example",
    }
    base.update(overrides)
    return _prod(**base)


def test_FR_DED_004_dedicated_parent_origin_accepted() -> None:
    s = _dedicated_prod(public_base_url=PARENT_ORIGIN, verify_base_url=PARENT_ORIGIN)
    assert s.env is Environment.PROD
    assert s.public_base_url == s.verify_base_url == PARENT_ORIGIN


def test_FR_DED_004_dedicated_verify_origin_must_be_the_parent_origin() -> None:
    with pytest.raises(ValidationError, match="must equal SOS_PUBLIC_BASE_URL"):
        _dedicated_prod(
            public_base_url=PARENT_ORIGIN, verify_base_url="https://verify.example.test"
        )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("public_base_url", "https://admin.schoolos.example"),
        ("verify_base_url", "https://admin.schoolos.example"),
    ],
)
def test_FR_DED_005_dedicated_parent_origin_is_never_the_control_plane(
    field: str, value: str
) -> None:
    with pytest.raises(ValidationError, match="never the shared tier"):
        _dedicated_prod(**{field: value})


def test_FR_DED_005_dedicated_parent_origin_is_never_the_relay_host() -> None:
    with pytest.raises(ValidationError, match="never the shared tier"):
        _dedicated_prod(
            public_base_url="https://relay.schoolos.example",
            whatsapp_relay_callback_url=(
                "https://relay.schoolos.example/api/v1/webhooks/meta-relay/" + "a" * 32
            ),
        )


def test_FR_DED_004_shared_tier_keeps_its_two_origins() -> None:
    """D29 on the shared tier is unchanged: separate parent and verify hosts."""
    from tests.core.test_config import _prod

    s = _prod(
        public_base_url="https://my.example.test", verify_base_url="https://verify.example.test"
    )
    assert s.public_base_url != s.verify_base_url


# --- Caddy -------------------------------------------------------------------------------------


def test_FR_DED_006_caddy_serves_the_parent_host_with_the_staff_hosts() -> None:
    text = CADDYFILE.read_text(encoding="utf-8")
    assert re.search(
        r"(?m)^\{\$SOS_PUBLIC_HOST\} \{\$SOS_CUSTOM_DOMAIN\} \{\$SOS_PARENT_HOST\} \{$", text
    )
    # An empty SOS_PARENT_HOST must never turn a matcher into "any host".
    for line in re.findall(r"(?m)^.*host \{\$SOS_PARENT_HOST[^}]*\}.*$", text):
        assert "{$SOS_PARENT_HOST:parent-host.invalid}" in line, line


def test_FR_DED_007_parent_host_proxies_only_the_public_pages_to_the_web() -> None:
    parent = _block(_site(), "handle @parent_site {")
    paths = re.search(r"@parent_pages path (.+)", parent)
    assert paths
    assert paths.group(1).split() == ["/p", "/p/*", "/v", "/v/*", "/d/*", "/_next/static/*"]
    assert re.findall(r"reverse_proxy\s+(\S+)", parent) == ["web:3000"]
    assert "api:8000" not in parent
    assert "-X-Service-Token" in parent
    fallback = _block(parent, "\t\thandle {")
    assert 'respond "Not found" 404' in fallback
    body = re.search(r"request_body\s*\{\s*max_size\s+(\S+)\s*\}", parent)
    assert body
    assert body.group(1) == "64KB"


def test_FR_DED_008_staff_and_tally_handles_never_answer_on_the_parent_host() -> None:
    site = _site()
    tally = _block(site, "@tally_edge {")
    assert "not host {$SOS_PARENT_HOST:parent-host.invalid}" in tally
    invalid = r"\{\$SOS_PARENT_HOST:parent-host\.invalid\}$"
    assert re.search(r"(?m)^\s*@staff_site not host " + invalid, site)
    assert re.search(r"(?m)^\s*@parent_site host " + invalid, site)


def test_FR_DED_009_parent_host_headers() -> None:
    text = CADDYFILE.read_text(encoding="utf-8")
    snippet = _block(text, "(security_headers)")
    parent = _block(snippet, "header @parent_headers {")
    assert 'Referrer-Policy "no-referrer"' in parent
    assert 'X-Robots-Tag "noindex, nofollow"' in parent
    assert re.search(
        r'header @parent_headers Strict-Transport-Security "max-age=63072000"\n', snippet
    ), "HSTS without includeSubDomains or preload (the name may be the school's)"
    staff = _block(snippet, "header @staff_headers {")
    assert "strict-origin-when-cross-origin" in staff


def test_FR_DED_010_parent_tokens_are_redacted_in_the_host_log() -> None:
    log = _block(_site(), "log {")
    uri = _block(log, "request>uri multiple {")
    assert 'regexp "^/p/[A-Za-z0-9_-]{43}" "/p/REDACTED"' in uri
    assert "query {" in uri, "the query redactions stay"
