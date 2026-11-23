"""`make seed-synthetic` runs with the same environment as `make dev-host` (invariant 11).

Settings read only ``SOS_*`` environment variables (never ``.env`` itself), so the seeder run bare
from the Makefile had no database URL or local-dev master key. It now goes through
``scripts/dev.py --seed-only``, which builds the host environment from ``.env``.
"""

from __future__ import annotations

import importlib.util
import os
import re
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[4]


def _dev() -> ModuleType:
    spec = importlib.util.spec_from_file_location("sos_dev_script", ROOT / "scripts" / "dev.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_INV_011_seed_synthetic_target_uses_the_dev_host_environment() -> None:
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    recipe = re.search(r"^seed-synthetic:.*\n\t(.+)$", makefile, re.M)
    assert recipe is not None
    assert "scripts/dev.py --seed-only" in recipe.group(1)
    assert "--profile $(PROFILE)" in recipe.group(1)


def test_INV_011_seed_only_passes_the_seeder_arguments_through() -> None:
    dev = _dev()
    argv = ["dev.py", "--seed-only", "--", "--profile", "small", "--tenants", "3"]
    assert dev.seed_args(argv) == ["--profile", "small", "--tenants", "3"]
    assert dev.seed_args(["dev.py", "--seed-only"]) == []


def test_INV_011_seed_only_does_not_need_free_app_ports() -> None:
    # `make seed-synthetic` is also run while `make dev-host` is up (ports busy).
    dev = _dev()
    assert "check_ports" in dev.preflight.__code__.co_varnames


def test_ADR_0029_dev_host_reapplies_bootstrap_sql_before_migrations(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A Postgres volume created before a new role (sos_purger, ADR-0029) was added to
    # infra/db/bootstrap.sql never re-runs the init script, so 0032 failed on `make dev-host`.
    # bootstrap.sql is idempotent and additive; dev-host re-applies it before alembic.
    dev = _dev()
    labels: list[str] = []
    commands: list[list[str]] = []

    def fake_step(label: str, command: list[str], env: dict[str, str], cwd: Path = ROOT) -> bool:
        labels.append(label)
        commands.append(command)
        return True

    monkeypatch.setattr(dev, "step", fake_step)
    assert dev.prepare({}, seed=False)
    roles = next(i for i, label in enumerate(labels) if "bootstrap.sql" in label)
    migrations = next(i for i, label in enumerate(labels) if "alembic" in label)
    assert roles < migrations
    assert commands[roles][-2:] == ["bash", "/docker-entrypoint-initdb.d/10-bootstrap.sh"]
    assert "exec" in commands[roles]
    assert "-T" in commands[roles]


def test_ADR_0029_make_dev_reapplies_bootstrap_sql_before_the_stack() -> None:
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    recipe = re.search(r"^dev: .*\n((?:\t.+\n)+)", makefile, re.M)
    assert recipe is not None
    lines = recipe.group(1).splitlines()
    bootstrap = next(i for i, line in enumerate(lines) if "db-bootstrap" in line)
    stack = next(i for i, line in enumerate(lines) if "--build" in line)
    assert bootstrap < stack


def test_make_dev_host_syncs_python_packages_first() -> None:
    # A pull that adds a dependency (google-auth, ADR-0033) left the host venv behind, so the
    # api, worker and beat died on import. `make dev-host` now syncs every workspace package.
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    recipe = re.search(r"^dev-host: .*\n((?:\t.+\n)+)", makefile, re.M)
    assert recipe is not None
    lines = recipe.group(1).splitlines()
    sync = next(i for i, line in enumerate(lines) if "sync --locked --all-packages" in line)
    start = next(i for i, line in enumerate(lines) if "scripts/dev.py" in line)
    assert sync < start


def test_dev_host_checks_the_app_imports_before_starting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Run directly (`.venv/Scripts/python scripts/dev.py`), dev.py itself stops with a clear
    # "uv sync" hint instead of four crashing processes when the venv is out of date.
    dev = _dev()
    labels: list[str] = []
    commands: list[list[str]] = []

    def fake_step(label: str, command: list[str], env: dict[str, str], cwd: Path = ROOT) -> bool:
        labels.append(label)
        commands.append(command)
        return "packages" not in label

    monkeypatch.setattr(dev, "step", fake_step)
    assert dev.prepare({}, seed=False) is False
    assert "packages" in labels[0]
    assert "app.main" in commands[0][-1]
    assert "sos_worker.celery_app" in commands[0][-1]
    assert len(labels) == 1  # nothing else runs on a stale venv


# --- Makefile hygiene (T1, D100) -----------------------------------------------------------------

CLAUDE_MD_TARGETS = [
    "install",
    "dev",
    "dev-host",
    "migrate",
    "seed-synthetic",
    "openapi",
    "test",
    "test-security",
    "test-perf",
    "test-fuzz",
    "web-budgets",
    "migration-check",
    "e2e",
    "lint",
    "typecheck",
    "security",
    "eval",
    "check",
    "down",
    "logs",
    "db-shell",
    "format",
]


def _make_targets() -> dict[str, str]:
    """target -> rest of its rule line, for every real target (not .env or .PHONY)."""
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    return {
        m.group(1): m.group(2)
        for m in re.finditer(r"^([a-z][a-z0-9-]*):(?!=)(.*)$", makefile, re.M)
    }


def test_every_make_target_has_a_help_comment_and_is_phony() -> None:
    """`make help` lists a target only if its rule line has `## ` (and names with digits, such as
    e2e, must match the help pattern); a non-phony target is skipped when a file of that name
    exists."""
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    targets = _make_targets()
    help_rule = re.search(r"^help:.*\n\t@grep -hE '(?P<pattern>[^']+)'", makefile, re.M)
    assert help_rule is not None
    pattern = re.compile(help_rule["pattern"].replace(".*?", ".*"))
    phony_text = re.search(r"^\.PHONY:((?:.*\\\n)*.*)$", makefile, re.M)
    assert phony_text is not None
    phony = set(phony_text.group(1).replace("\\\n", " ").split())
    no_help = sorted(t for t, rest in targets.items() if "## " not in rest)
    hidden = sorted(t for t, rest in targets.items() if not pattern.match(f"{t}:{rest}"))
    assert no_help == [], f"add a `## ` comment: {no_help}"
    assert hidden == [], f"make help does not list: {hidden}"
    assert sorted(set(targets) - phony) == [], "add to .PHONY"
    assert sorted(phony - set(targets)) == [], "stale .PHONY entries"


def test_claude_md_commands_exist() -> None:
    """CLAUDE.md §5 names these targets; each must exist."""
    targets = set(_make_targets())
    assert sorted(set(CLAUDE_MD_TARGETS) - targets) == []
    claude = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    named = set(re.findall(r"`make ([a-z][a-z0-9-]*)`", claude))
    named |= set(re.findall(r"^make ([a-z][a-z0-9-]*)", claude, re.M))
    assert sorted(named - targets) == []


# --- configurable local ports (FR-DEMO-035..037) --------------------------------------------------

PORT_NAMES = ("SOS_API_PORT", "SOS_WEB_PORT", "SOS_OIDC_PORT")
DOTENV = {
    "SOS_DB_APP_PASSWORD": "dev-only-app",
    "SOS_DB_PLATFORM_PASSWORD": "dev-only-platform",
    "SOS_DB_MIGRATOR_PASSWORD": "dev-only-migrator",
}
# What scripts/dev.py hard-coded before the ports were configurable: the defaults must equal it.
BEFORE = {
    "SOS_OIDC_ISSUER": "http://localhost:8080/schoolos",
    "SOS_OIDC_JWKS_URI": "http://127.0.0.1:8080/schoolos/jwks",
    "SOS_PLATFORM_OIDC_ISSUER": "http://localhost:8080/platform",
    "SOS_PLATFORM_OIDC_JWKS_URI": "http://127.0.0.1:8080/platform/jwks",
    "API_INTERNAL_URL": "http://127.0.0.1:8000",
    "OIDC_ISSUER": "http://localhost:8080/schoolos",
    "PLATFORM_OIDC_ISSUER": "http://localhost:8080/platform",
    "APP_BASE_URL": "http://localhost:3000",
}


@pytest.fixture
def clean_ports(monkeypatch: pytest.MonkeyPatch) -> None:
    """No port or URL override leaks in from the developer's shell."""
    for name in (*PORT_NAMES, *BEFORE, "SOS_DB_PORT", "SOS_VALKEY_PORT", "SOS_CONTROL_PLANE_URL"):
        monkeypatch.delenv(name, raising=False)
    for name in ("PUBLIC_BASE_URL", "VERIFY_BASE_URL", "SOS_SUPPORT_OIDC_ISSUER", "SOS_AUTO_PORTS"):
        monkeypatch.delenv(name, raising=False)


def test_FR_DEMO_035_default_ports_change_nothing(clean_ports: None) -> None:
    dev = _dev()
    assert dev.app_ports({}) == {"api": 8000, "web": 3000, "oidc": 8080}
    assert dev.local_urls(dev.app_ports({})) == BEFORE
    env = dev.host_env(dict(DOTENV))
    assert {k: env[k] for k in BEFORE} == BEFORE
    assert dev.store_ports(env)["OIDC stub"] == 8080
    assert dev.DEV_SIGN_IN_URL == "http://localhost:3000/dev/sign-in"
    api, _worker, _beat, web = dev.services(Path("beat"), dev.app_ports(env))
    assert api.command[api.command.index("--port") + 1] == "8000"
    assert web.command[web.command.index("--port") + 1] == "3000"
    assert (api.url, web.url) == ("http://localhost:8000/docs", "http://localhost:3000")


def test_FR_DEMO_035_overrides_flow_into_every_derived_url(clean_ports: None) -> None:
    dev = _dev()
    dotenv = {
        **DOTENV,
        "SOS_API_PORT": "8100",
        "SOS_WEB_PORT": "3100",
        "SOS_OIDC_PORT": "8180",
        # Loopback origins written for the old ports follow the new ones.
        "APP_BASE_URL": "http://localhost:3000",
        "PUBLIC_BASE_URL": "http://localhost:3000",
        "VERIFY_BASE_URL": "http://localhost:3000",
        "SOS_CONTROL_PLANE_URL": "http://localhost:8000",
        "SOS_SUPPORT_OIDC_ISSUER": "http://localhost:8080/platform",
    }
    env = dev.host_env(dotenv)
    assert env["SOS_OIDC_ISSUER"] == "http://localhost:8180/schoolos"
    assert env["OIDC_ISSUER"] == env["SOS_OIDC_ISSUER"]  # the BFF discovers what tokens name
    assert env["SOS_OIDC_JWKS_URI"] == "http://127.0.0.1:8180/schoolos/jwks"
    assert env["SOS_PLATFORM_OIDC_ISSUER"] == "http://localhost:8180/platform"
    assert env["PLATFORM_OIDC_ISSUER"] == env["SOS_PLATFORM_OIDC_ISSUER"]
    assert env["SOS_PLATFORM_OIDC_JWKS_URI"] == "http://127.0.0.1:8180/platform/jwks"
    assert env["SOS_SUPPORT_OIDC_ISSUER"] == "http://localhost:8180/platform"
    assert env["API_INTERNAL_URL"] == "http://127.0.0.1:8100"
    assert env["SOS_CONTROL_PLANE_URL"] == "http://localhost:8100"
    assert env["APP_BASE_URL"] == "http://localhost:3100"
    assert env["PUBLIC_BASE_URL"] == env["VERIFY_BASE_URL"] == "http://localhost:3100"
    # No URL in the children's environment still names a default port of a moved service.
    stale = {
        k: v
        for k, v in env.items()
        if k in dotenv or k in BEFORE
        if re.search(r"//(localhost|127\.0\.0\.1):(8000|3000|8080)\b", v)
    }
    assert stale == {}
    assert dev.store_ports(env)["OIDC stub"] == 8180
    api, _worker, _beat, web = dev.services(Path("beat"), dev.app_ports(env))
    assert api.command[api.command.index("--port") + 1] == "8100"
    assert web.command[web.command.index("--port") + 1] == "3100"
    assert api.url == "http://localhost:8100/docs"
    assert dev.dev_sign_in_url(3100) == "http://localhost:3100/dev/sign-in"


def test_FR_DEMO_035_a_public_app_base_url_is_kept(clean_ports: None) -> None:
    dev = _dev()
    env = dev.host_env({**DOTENV, "SOS_WEB_PORT": "3100", "APP_BASE_URL": "https://demo.example"})
    assert env["APP_BASE_URL"] == "https://demo.example"
    assert dev.with_port("https://demo.example/x", 9) == "https://demo.example/x"
    assert dev.with_port("http://127.0.0.1:8000/p?q=1", 81) == "http://127.0.0.1:81/p?q=1"
    assert dev.with_port("http://localhost", 81) == "http://localhost:81"


def test_FR_DEMO_035_cheat_sheet_names_the_web_port() -> None:
    dev = _dev()
    plan = '{"code": "demo-g5-a", "staff": [["principal", "s|p"]], "operators": [["o", "s|o"]]}'
    lines = dev.sign_in_lines(plan, 3100)
    assert any("http://localhost:3100/dev/sign-in" in line for line in lines)
    assert any("http://localhost:3100/platform" in line for line in lines)
    assert not any(":3000" in line for line in lines)


@pytest.mark.parametrize(
    "dotenv",
    [
        {"SOS_API_PORT": "eighty"},
        {"SOS_OIDC_PORT": "0"},
        {"SOS_WEB_PORT": "70000"},
        {"SOS_API_PORT": "8100", "SOS_OIDC_PORT": "8100"},
    ],
)
def test_FR_DEMO_037_unusable_ports_are_refused_with_the_variable(
    dotenv: dict[str, str], clean_ports: None
) -> None:
    dev = _dev()
    with pytest.raises(dev.PortError, match=r"SOS_(API|WEB|OIDC)_PORT"):
        dev.host_env({**DOTENV, **dotenv})


def test_FR_DEMO_037_busy_port_names_the_variable_to_set(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    clean_ports: None,
) -> None:
    # Another project's containers on 8000 and 8080 (the owner's laptop, 2026-11-22), with the
    # automatic choice switched off (SOS_AUTO_PORTS=0, FR-DEMO-038): refuse with the hint.
    dev = _dev()
    (tmp_path / ".env").write_text(
        "SOS_ENV=local\nSOS_AUTO_PORTS=0\n" + "".join(f"{k}={v}\n" for k, v in DOTENV.items()),
        encoding="utf-8",
    )
    monkeypatch.setattr(dev, "ROOT", tmp_path)
    monkeypatch.setattr(dev, "own_ports", set)
    monkeypatch.setattr(dev, "listening", lambda port: port in (8000, 8080))
    assert dev.preflight() is None
    out = capsys.readouterr().out
    assert "api :8000" in out
    assert "SOS_API_PORT" in out
    assert "SOS_API_PORT=8100" in out
    # The stub's port is checked with the backing services; its hint names SOS_OIDC_PORT.
    hints = dev.store_hints(dev.host_env(dict(DOTENV)), set())
    assert any("SOS_OIDC_PORT" in h and ":8080" in h for h in hints)
    # Moved ports: nothing busy, nothing printed.
    (tmp_path / ".env").write_text(
        "SOS_ENV=local\nSOS_AUTO_PORTS=0\nSOS_API_PORT=8100\nSOS_OIDC_PORT=8180\n"
        + "".join(f"{k}={v}\n" for k, v in DOTENV.items()),
        encoding="utf-8",
    )
    env = dev.preflight()
    assert env is not None
    assert env["SOS_OIDC_ISSUER"] == "http://localhost:8180/schoolos"
    assert dev.store_hints(env, set()) == []


def test_FR_DEMO_037_bad_port_value_stops_preflight(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    clean_ports: None,
) -> None:
    dev = _dev()
    (tmp_path / ".env").write_text("SOS_ENV=local\nSOS_OIDC_PORT=abc\n", encoding="utf-8")
    monkeypatch.setattr(dev, "ROOT", tmp_path)
    monkeypatch.setattr(dev, "own_ports", set)
    assert dev.preflight() is None
    assert "SOS_OIDC_PORT=abc" in capsys.readouterr().out


# --- automatic ports (FR-DEMO-038) ---------------------------------------------------------------


def _busy(*ports: int) -> Callable[[int], bool]:
    taken = set(ports)
    return lambda port: port in taken


def test_FR_DEMO_038_free_defaults_are_used_and_nothing_is_saved() -> None:
    dev = _dev()
    plan = dev.choose_ports({}, app_busy=_busy(), stub_busy=_busy())
    assert plan.ports == {"api": 8000, "web": 3000, "oidc": 8080}
    assert (plan.save, plan.notes, plan.warnings, plan.error) == ({}, [], [], None)


def test_FR_DEMO_038_busy_defaults_get_the_next_free_port() -> None:
    # speech_platform holds 8000 and 8080; 8001 is taken too.
    dev = _dev()
    plan = dev.choose_ports({}, app_busy=_busy(8000, 8001, 8080), stub_busy=_busy(8000, 8001, 8080))
    assert plan.ports == {"api": 8002, "web": 3000, "oidc": 8081}
    assert plan.save == {"SOS_API_PORT": "8002", "SOS_OIDC_PORT": "8081"}
    assert plan.notes[0] == (
        "api :8000 is taken (in use by another program); using 8002 and saving "
        "SOS_API_PORT=8002 in .env"
    )
    assert plan.error is None


def test_FR_DEMO_038_never_another_app_store_or_s3_port() -> None:
    dev = _dev()
    env = {"SOS_DB_PORT": "8001", "SOS_VALKEY_PORT": "8002", "SOS_WEB_PORT": "8003"}
    plan = dev.choose_ports(env, app_busy=_busy(8000), stub_busy=_busy())
    assert plan.ports["api"] == 8004
    plan = dev.choose_ports({"SOS_OIDC_PORT": "8331"}, app_busy=_busy(), stub_busy=_busy())
    assert plan.ports["oidc"] == 8331  # a saved free port is kept as is
    plan = dev.choose_ports({}, app_busy=_busy(), stub_busy=_busy(*range(8080, 8200)))
    assert plan.ports["oidc"] == 8200
    # A saved port on SeaweedFS's 8333 is never used.
    plan = dev.choose_ports({"SOS_API_PORT": "8333"}, app_busy=_busy(), stub_busy=_busy())
    assert plan.ports["api"] == 8001
    assert "is one of the other ports" in plan.notes[0]
    # Nothing free near the default: stop and say which variable to set.
    plan = dev.choose_ports({}, app_busy=_busy(*range(8000, 8300)), stub_busy=_busy())
    assert plan.error is not None
    assert "SOS_API_PORT" in plan.error


def test_FR_DEMO_038_a_saved_free_port_is_reused() -> None:
    dev = _dev()
    saved = {"SOS_API_PORT": "8001", "SOS_OIDC_PORT": "8081"}
    plan = dev.choose_ports(saved, app_busy=_busy(8000, 8080), stub_busy=_busy(8000, 8080))
    assert plan.ports == {"api": 8001, "web": 3000, "oidc": 8081}
    assert (plan.save, plan.notes, plan.warnings) == ({}, [], [])


def test_FR_DEMO_038_a_saved_busy_api_or_web_port_is_picked_again() -> None:
    dev = _dev()
    plan = dev.choose_ports(
        {"SOS_API_PORT": "8001", "SOS_WEB_PORT": "3000"},
        app_busy=_busy(8000, 8001, 3000),
        stub_busy=_busy(),
    )
    assert plan.ports["api"] == 8002
    assert plan.ports["web"] == 3001
    assert plan.save == {"SOS_API_PORT": "8002", "SOS_WEB_PORT": "3001"}
    assert "api :8001 (saved SOS_API_PORT) is taken" in plan.notes[0]


def test_FR_DEMO_038_an_oidc_change_warns_and_a_saved_one_is_never_moved() -> None:
    dev = _dev()
    plan = dev.choose_ports({}, app_busy=_busy(), stub_busy=_busy(8080))
    assert plan.ports["oidc"] == 8081
    assert plan.save == {"SOS_OIDC_PORT": "8081"}
    assert plan.warnings == [
        "the sign-in port changed from 8080 to 8081: run make dev-restamp-issuer before signing "
        "in (it keeps every school as it is), or make demo-reset for a fresh demo school"
    ]
    # People are tied to a saved sign-in port: busy means stop with a hint, never a silent move.
    plan = dev.choose_ports({"SOS_OIDC_PORT": "8081"}, app_busy=_busy(), stub_busy=_busy(8081))
    assert plan.error is not None
    assert "SOS_OIDC_PORT" in plan.error
    assert "make demo-reset" in plan.error
    assert "make dev-restamp-issuer" in plan.error  # FR-DEMO-041: the alternative to a reset
    assert plan.save == {}


def test_FR_DEMO_038_seed_commands_leave_the_app_ports_alone() -> None:
    # make demo-reset runs beside make dev-host, whose api and web hold their ports.
    dev = _dev()
    plan = dev.choose_ports({}, app_busy=_busy(8000, 3000), stub_busy=_busy(8080), pick_app=False)
    assert plan.ports["api"] == 8000
    assert plan.ports["web"] == 3000
    assert plan.save == {"SOS_OIDC_PORT": "8081"}


def test_FR_DEMO_038_env_rewrite_keeps_every_other_line(tmp_path: Path) -> None:
    dev = _dev()
    env = tmp_path / ".env"
    original = (
        "# SchoolOS local settings\r\n"
        "SOS_ENV=local\r\n"
        "\r\n"
        "# SOS_API_PORT=8000\r\n"
        "SOS_API_PORT=8001\r\n"
        "SOS_DB_PORT=5434  \r\n"
        "APP_BASE_URL=http://localhost:3000"
    )
    env.write_bytes(original.encode("utf-8"))
    dev.save_env_lines(env, {"SOS_API_PORT": "8002", "SOS_OIDC_PORT": "8081"})
    assert env.read_bytes().decode("utf-8") == (
        "# SchoolOS local settings\r\n"
        "SOS_ENV=local\r\n"
        "\r\n"
        "# SOS_API_PORT=8000\r\n"  # the comment is not touched
        "SOS_API_PORT=8002\r\n"
        "SOS_DB_PORT=5434  \r\n"
        "APP_BASE_URL=http://localhost:3000\r\n"
        "SOS_OIDC_PORT=8081\r\n"
    )
    dev.save_env_lines(env, {})
    assert env.read_bytes().decode("utf-8").count("SOS_OIDC_PORT") == 1


def test_FR_DEMO_038_preflight_picks_saves_and_reuses(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    clean_ports: None,
) -> None:
    dev = _dev()
    body = "SOS_ENV=local\n# keep me\n" + "".join(f"{k}={v}\n" for k, v in DOTENV.items())
    (tmp_path / ".env").write_text(body, encoding="utf-8")
    monkeypatch.setattr(dev, "ROOT", tmp_path)
    monkeypatch.setattr(dev, "own_ports", set)
    monkeypatch.setattr(dev, "listening", lambda port: port in (8000, 8080))
    env = dev.preflight()
    assert env is not None
    out = capsys.readouterr().out
    assert "using 8001 and saving SOS_API_PORT=8001 in .env" in out
    assert "the sign-in port changed from 8080 to 8081" in out
    assert env["API_INTERNAL_URL"] == "http://127.0.0.1:8001"
    assert env["SOS_OIDC_ISSUER"] == "http://localhost:8081/schoolos"
    saved = (tmp_path / ".env").read_text(encoding="utf-8")
    assert saved.startswith(body)
    assert saved.endswith("SOS_API_PORT=8001\nSOS_OIDC_PORT=8081\n")
    # Next run: the saved ports are free, so they are kept and nothing is printed or written.
    env = dev.preflight()
    assert env is not None
    assert "saving" not in capsys.readouterr().out
    assert (tmp_path / ".env").read_text(encoding="utf-8") == saved
    # The project's own stub container holding its saved port is not "busy".
    monkeypatch.setattr(dev, "listening", lambda port: port in (8000, 8080, 8081))
    monkeypatch.setattr(dev, "own_ports", lambda: {8081})
    env = dev.preflight()
    assert env is not None
    assert env["SOS_OIDC_ISSUER"] == "http://localhost:8081/schoolos"


def test_FR_DEMO_038_auto_ports_off_refuses_and_writes_nothing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    clean_ports: None,
) -> None:
    dev = _dev()
    body = "SOS_ENV=local\nSOS_AUTO_PORTS=0\n" + "".join(f"{k}={v}\n" for k, v in DOTENV.items())
    (tmp_path / ".env").write_text(body, encoding="utf-8")
    monkeypatch.setattr(dev, "ROOT", tmp_path)
    monkeypatch.setattr(dev, "own_ports", set)
    monkeypatch.setattr(dev, "listening", lambda port: port == 8000)
    assert dev.preflight() is None
    assert "set SOS_API_PORT in .env" in capsys.readouterr().out
    assert (tmp_path / ".env").read_text(encoding="utf-8") == body


# --- T2 robustness: restamp, PDF browser, plain next steps (FR-DEMO-041..043) -------------------


def test_FR_DEMO_041_restamp_target_hands_the_admin_url_on_stdin(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dev = _dev()
    seen: dict[str, object] = {}
    env = {"SOS_DB_ADMIN_PASSWORD": "dev-only-admin", "SOS_DB_PORT": "5434"}
    monkeypatch.setattr(dev, "preflight", lambda check_ports=True: dict(env))
    monkeypatch.setattr(dev, "start_backing", lambda e: True)
    monkeypatch.setattr(dev, "prepare", lambda e, seed: True)
    monkeypatch.setattr(dev, "print_sign_in", lambda e: None)

    def fake_step(
        label: str,
        command: list[str],
        env: dict[str, str],
        cwd: Path = ROOT,
        stdin: str | None = None,
    ) -> bool:
        seen.update(label=label, command=command, stdin=stdin)
        return True

    monkeypatch.setattr(dev, "step", fake_step)
    assert dev.restamp_only(["dev.py", "--restamp-only", "--", "--dry-run"]) == 0
    command = seen["command"]
    assert isinstance(command, list)
    assert command[1:3] == ["-m", "app.devtools.restamp_issuer"]
    assert command[-3:] == ["--admin-database-url", "-", "--dry-run"]
    assert not any("dev-only-admin" in part for part in command)  # never on the command line
    url = "postgresql+psycopg://postgres:dev-only-admin@127.0.0.1:5434/schoolos"
    assert seen["stdin"] == url + "\n"
    assert "dev-restamp-issuer" in _make_targets()


def test_FR_DEMO_042_pdf_browser_detection(tmp_path: Path) -> None:
    dev = _dev()
    exe = tmp_path / "chromium-1194" / "chrome-win" / "chrome.exe"
    assert dev.pdf_browser_missing(str(exe))  # not installed
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"")
    assert dev.pdf_browser_missing(str(exe))  # no headless shell of the same build
    (tmp_path / "chromium_headless_shell-1194").mkdir()
    assert not dev.pdf_browser_missing(f"{exe}\n")
    assert dev.pdf_browser_missing("")


def test_FR_DEMO_042_missing_browser_prints_the_command_and_downloads_nothing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    dev = _dev()
    calls: list[list[str]] = []

    class Done:
        returncode = 0
        stdout = str(tmp_path / "chromium-1194" / "chrome-win" / "chrome.exe")

    def fake_run(command: list[str], **kwargs: object) -> Done:
        calls.append(command)
        return Done()

    monkeypatch.setattr(dev.subprocess, "run", fake_run)
    assert dev.check_pdf_browser({}) is False
    out = capsys.readouterr().out
    assert "uv run python -m playwright install chromium" in out
    assert len(calls) == 1
    assert "install" not in " ".join(calls[0])  # it only asks Playwright where the browser is


def test_FR_DEMO_043_docker_not_running_says_start_it(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    dev = _dev()
    monkeypatch.setattr(dev.shutil, "which", lambda name: "docker")
    monkeypatch.setattr(dev, "docker_running", lambda env: False)
    assert dev.start_backing({}) is False
    out = capsys.readouterr().out
    assert "Docker Desktop is not running: start it" in out
    assert "run the same command again" in out


def test_FR_DEMO_043_a_failed_step_ends_with_one_next_step(
    capsys: pytest.CaptureFixture[str],
) -> None:
    dev = _dev()
    fail = [sys.executable, "-c", "import sys; print('boom'); sys.exit(1)"]
    assert dev.step("demo school", fail, dict(os.environ)) is False
    out = capsys.readouterr().out
    assert "boom" in out
    assert out.count("run make demo-reset") == 1
    # The tool already said it: not printed twice.
    said = dev.STEP_HINTS["demo school"]
    echo = [sys.executable, "-c", f"import sys; print({said!r}); sys.exit(1)"]
    assert dev.step("demo school", echo, dict(os.environ)) is False
    assert capsys.readouterr().out.count(said) == 1


def test_FR_DEMO_043_every_setup_step_has_a_next_step() -> None:
    dev = _dev()
    for label in (
        "buckets",
        "database roles (bootstrap.sql)",
        "alembic upgrade head",
        "audit partitions",
        "synthetic schools",
        "demo school",
        "sign-in addresses",
    ):
        hint = dev.STEP_HINTS[label]
        assert hint.endswith("."), label
    assert "run the same command again" in dev.SETUP_STOPPED


def test_FR_DEMO_042_children_write_utf8_to_the_pumps(clean_ports: None) -> None:
    """The pumps decode the app processes' pipes as UTF-8; on Windows a child Python writes a pipe
    in the ANSI code page unless told otherwise, and the worker's logging then failed with
    "UnicodeEncodeError: 'charmap' codec" on Playwright's error text (found on the real stack,
    wave Q4)."""
    dev = _dev()
    env = dev.host_env(dict(DOTENV))
    assert env["PYTHONIOENCODING"] == "utf-8"


@pytest.mark.parametrize(
    ("extra", "turned_on"),
    [
        ({"SOS_ENV": "local"}, True),
        ({"SOS_ENV": "local", "SOS_KB_ENABLED": ""}, True),
        ({"SOS_ENV": "local", "SOS_KB_PROVIDER_MODE": "fake"}, True),
        # An explicit value always wins, false included.
        ({"SOS_ENV": "local", "SOS_KB_ENABLED": "false"}, False),
        ({"SOS_ENV": "local", "SOS_KB_ENABLED": "true"}, False),
        # A real provider set by hand is never switched on by default.
        ({"SOS_ENV": "local", "SOS_KB_PROVIDER_MODE": "live"}, False),
        # Never outside local.
        ({"SOS_ENV": "ci"}, False),
        ({"SOS_ENV": "staging"}, False),
        ({"SOS_ENV": "prod"}, False),
        ({}, False),
    ],
)
def test_FR_DEMO_045_ask_is_on_locally_unless_env_says_otherwise(
    extra: dict[str, str], turned_on: bool
) -> None:
    dev = _dev()
    env = {**DOTENV, **extra}
    before = dict(env)
    assert dev.local_kb_default(env) is turned_on
    if turned_on:
        assert env == {**before, "SOS_KB_ENABLED": "true"}
    else:
        assert env == before


def test_FR_DEMO_045_preflight_says_ask_is_on_and_how_to_turn_it_off(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    clean_ports: None,
) -> None:
    dev = _dev()
    monkeypatch.delenv("SOS_KB_ENABLED", raising=False)
    monkeypatch.delenv("SOS_KB_PROVIDER_MODE", raising=False)
    body = "SOS_ENV=local\n" + "".join(f"{k}={v}\n" for k, v in DOTENV.items())
    (tmp_path / ".env").write_text(body, encoding="utf-8")
    monkeypatch.setattr(dev, "ROOT", tmp_path)
    monkeypatch.setattr(dev, "own_ports", set)
    monkeypatch.setattr(dev, "listening", lambda port: False)
    env = dev.preflight()
    assert env is not None
    assert env["SOS_KB_ENABLED"] == "true"
    out = capsys.readouterr().out
    assert out.count("Ask the school is on") == 1
    assert "SOS_KB_ENABLED=false in .env" in out
    # .env is never written for it: the default lives in the children's environment only.
    assert (tmp_path / ".env").read_text(encoding="utf-8") == body
    # Turned off in .env: no line, and the value reaches the children unchanged.
    (tmp_path / ".env").write_text(body + "SOS_KB_ENABLED=false\n", encoding="utf-8")
    env = dev.preflight()
    assert env is not None
    assert env["SOS_KB_ENABLED"] == "false"
    assert "Ask the school" not in capsys.readouterr().out
    # ci (and anything but local): never.
    (tmp_path / ".env").write_text(body.replace("local", "ci"), encoding="utf-8")
    env = dev.preflight()
    assert env is not None
    assert "SOS_KB_ENABLED" not in env
