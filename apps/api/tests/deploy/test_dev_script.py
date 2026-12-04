"""`make seed-synthetic` runs with the same environment as `make dev-host` (invariant 11).

Settings read only ``SOS_*`` environment variables (never ``.env`` itself), so the seeder run bare
from the Makefile had no database URL or local-dev master key. It now goes through
``scripts/dev.py --seed-only``, which builds the host environment from ``.env``.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[4]


DEMO_NAME = re.compile(r"\b[a-z0-9-]+\.(?:demo|synth-a)\b")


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

PORT_NAMES = ("SOS_API_PORT", "SOS_WEB_PORT")
DOTENV = {
    "SOS_DB_APP_PASSWORD": "dev-only-app",
    "SOS_DB_PLATFORM_PASSWORD": "dev-only-platform",
    "SOS_DB_MIGRATOR_PASSWORD": "dev-only-migrator",
    "SOS_DB_AUTH_PASSWORD": "dev-only-auth",
}
# What scripts/dev.py hard-coded before the ports were configurable: the defaults must equal it.
BEFORE = {
    "API_INTERNAL_URL": "http://127.0.0.1:8000",
    "APP_BASE_URL": "http://localhost:3000",
}


AUTH_LOCAL = ("SOS_AUTH_STAFF_ISSUER", "SOS_AUTH_OPERATOR_ISSUER", "SOS_AUTH_LOCAL_MFA")


@pytest.fixture
def clean_ports(monkeypatch: pytest.MonkeyPatch) -> None:
    """No port or URL override leaks in from the developer's shell."""
    for name in (*PORT_NAMES, *BEFORE, "SOS_DB_PORT", "SOS_VALKEY_PORT", "SOS_CONTROL_PLANE_URL"):
        monkeypatch.delenv(name, raising=False)
    for name in ("PUBLIC_BASE_URL", "VERIFY_BASE_URL", "SOS_AUTO_PORTS", *AUTH_LOCAL):
        monkeypatch.delenv(name, raising=False)


def test_FR_DEMO_035_default_ports_change_nothing(clean_ports: None) -> None:
    dev = _dev()
    assert dev.app_ports({}) == {"api": 8000, "web": 3000}
    assert dev.local_urls(dev.app_ports({})) == BEFORE
    env = dev.host_env(dict(DOTENV))
    assert {k: env[k] for k in BEFORE} == BEFORE
    assert dev.sign_in_url() == "http://localhost:3000/sign-in"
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
        # Loopback origins written for the old ports follow the new ones.
        "APP_BASE_URL": "http://localhost:3000",
        "PUBLIC_BASE_URL": "http://localhost:3000",
        "VERIFY_BASE_URL": "http://localhost:3000",
        "SOS_CONTROL_PLANE_URL": "http://localhost:8000",
    }
    env = dev.host_env(dotenv)
    assert env["API_INTERNAL_URL"] == "http://127.0.0.1:8100"
    assert env["SOS_CONTROL_PLANE_URL"] == "http://localhost:8100"
    assert env["APP_BASE_URL"] == "http://localhost:3100"
    assert env["PUBLIC_BASE_URL"] == env["VERIFY_BASE_URL"] == "http://localhost:3100"
    # No URL in the children's environment still names a default port of a moved service.
    stale = {
        k: v
        for k, v in env.items()
        if k in dotenv or k in BEFORE
        if re.search(r"//(localhost|127\.0\.0\.1):(8000|3000)\b", v)
    }
    assert stale == {}
    api, _worker, _beat, web = dev.services(Path("beat"), dev.app_ports(env))
    assert api.command[api.command.index("--port") + 1] == "8100"
    assert web.command[web.command.index("--port") + 1] == "3100"
    assert api.url == "http://localhost:8100/docs"


def test_FR_DEMO_035_a_public_app_base_url_is_kept(clean_ports: None) -> None:
    dev = _dev()
    env = dev.host_env({**DOTENV, "SOS_WEB_PORT": "3100", "APP_BASE_URL": "https://demo.example"})
    assert env["APP_BASE_URL"] == "https://demo.example"
    assert dev.with_port("https://demo.example/x", 9) == "https://demo.example/x"
    assert dev.with_port("http://127.0.0.1:8000/p?q=1", 81) == "http://127.0.0.1:81/p?q=1"
    assert dev.with_port("http://localhost", 81) == "http://localhost:81"


def test_FR_DEMO_035_the_sign_in_addresses_name_the_web_port(
    capsys: pytest.CaptureFixture[str],
) -> None:
    dev = _dev()
    dev.print_sign_in({"SOS_WEB_PORT": "3100"})
    out = capsys.readouterr().out
    assert "http://localhost:3100/sign-in\n" in out
    assert "http://localhost:3100/platform/sign-in" in out
    assert ":3000" not in out


def test_FR_ACC_058_issuers_stay_the_same_when_a_port_moves(clean_ports: None) -> None:
    # They are names that every account belongs to. With the old sign-in stub they were addresses,
    # and a moved port made every person of the demo school a stranger (FR-DEMO-041, now gone).
    dev = _dev()
    at_home = dev.host_env(dict(DOTENV))
    moved = dev.host_env({**DOTENV, "SOS_WEB_PORT": "3100", "SOS_API_PORT": "8100"})
    for name in ("SOS_AUTH_STAFF_ISSUER", "SOS_AUTH_OPERATOR_ISSUER"):
        assert moved[name] == at_home[name] == dev.LOCAL_ISSUERS[name]
    own = dev.host_env({**DOTENV, "SOS_AUTH_STAFF_ISSUER": "http://localhost:3000/other"})
    assert own["SOS_AUTH_STAFF_ISSUER"] == "http://localhost:3000/other"


def test_FR_ACC_058_an_env_file_from_before_still_starts(clean_ports: None) -> None:
    dev = _dev()
    old = {k: v for k, v in DOTENV.items() if k != "SOS_DB_AUTH_PASSWORD"}
    url = "postgresql+psycopg://sos_auth:dev-only-auth@127.0.0.1:5432/schoolos"
    assert dev.host_env(old)["SOS_AUTH_DATABASE_URL"] == url
    assert dev.host_env(dict(DOTENV))["SOS_AUTH_DATABASE_URL"] == url


@pytest.mark.parametrize(
    ("extra", "value"),
    [
        ({"SOS_ENV": "local"}, "assumed"),
        ({"SOS_ENV": "local", "SOS_AUTH_LOCAL_MFA": "required"}, "required"),
        ({"SOS_ENV": "ci"}, None),
        ({"SOS_ENV": "prod"}, None),
        ({}, None),
    ],
)
def test_FR_ACC_058_nobody_needs_a_phone_locally_and_only_locally(
    extra: dict[str, str], value: str | None
) -> None:
    dev = _dev()
    env = dict(extra)
    dev.local_mfa_default(env)
    assert env.get("SOS_AUTH_LOCAL_MFA") == value


def test_FR_ACC_058_only_this_computer_reaches_the_local_app() -> None:
    """Found in X1-2: ``next dev`` without a host name listens on every network, and everybody's
    password is printed and documented: on a school's wifi anybody could sign in as an operator."""
    dev = _dev()
    api, _worker, _beat, web = dev.services(Path("beat"), dev.app_ports({}))
    assert web.command[web.command.index("--hostname") + 1] == "localhost"
    # "localhost" is 127.0.0.1 for it, also on Windows; before the script, or node ignores it.
    flag = web.command.index("--dns-result-order=ipv4first")
    assert flag < next(i for i, part in enumerate(web.command) if "next" in Path(part).name)
    assert "--host" not in api.command  # uvicorn's default is 127.0.0.1
    package = json.loads((dev.ROOT / "apps" / "web" / "package.json").read_text(encoding="utf-8"))
    assert "--hostname localhost" in package["scripts"]["dev"]
    compose = (dev.ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    published = re.findall(r'ports: \["([^"]+)"', compose)
    assert len(published) >= 5
    assert all(port.startswith("127.0.0.1:") for port in published)


def test_FR_ACC_058_dev_host_starts_no_sign_in_service() -> None:
    dev = _dev()
    assert dev.BACKING == ["db", "valkey", "s3"]
    assert set(dev.store_ports({})) == {"Postgres", "Valkey", "SeaweedFS S3"}


@pytest.mark.parametrize(
    "dotenv",
    [
        {"SOS_API_PORT": "eighty"},
        {"SOS_API_PORT": "0"},
        {"SOS_WEB_PORT": "70000"},
        {"SOS_API_PORT": "8100", "SOS_WEB_PORT": "8100"},
    ],
)
def test_FR_DEMO_037_unusable_ports_are_refused_with_the_variable(
    dotenv: dict[str, str], clean_ports: None
) -> None:
    dev = _dev()
    with pytest.raises(dev.PortError, match=r"SOS_(API|WEB)_PORT"):
        dev.host_env({**DOTENV, **dotenv})


def test_FR_DEMO_037_busy_port_names_the_variable_to_set(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    clean_ports: None,
) -> None:
    # Another project's container on 8000 (the owner's laptop, 2026-11-22), with the
    # automatic choice switched off (SOS_AUTO_PORTS=0, FR-DEMO-038): refuse with the hint.
    dev = _dev()
    (tmp_path / ".env").write_text(
        "SOS_ENV=local\nSOS_AUTO_PORTS=0\n" + "".join(f"{k}={v}\n" for k, v in DOTENV.items()),
        encoding="utf-8",
    )
    monkeypatch.setattr(dev, "ROOT", tmp_path)
    monkeypatch.setattr(dev, "listening", lambda port: port in (8000, 6379))
    assert dev.preflight() is None
    out = capsys.readouterr().out
    assert "api :8000" in out
    assert "SOS_API_PORT" in out
    assert "SOS_API_PORT=8100" in out
    # A store's port is checked with the backing services; its hint names its own variable.
    hints = dev.store_hints(dev.host_env(dict(DOTENV)), set())
    assert any("SOS_VALKEY_PORT" in h and ":6379" in h for h in hints)
    # Moved ports: nothing busy, nothing printed.
    (tmp_path / ".env").write_text(
        "SOS_ENV=local\nSOS_AUTO_PORTS=0\nSOS_API_PORT=8100\nSOS_VALKEY_PORT=6381\n"
        + "".join(f"{k}={v}\n" for k, v in DOTENV.items()),
        encoding="utf-8",
    )
    env = dev.preflight()
    assert env is not None
    assert env["API_INTERNAL_URL"] == "http://127.0.0.1:8100"
    assert dev.store_hints(env, set()) == []


def test_FR_DEMO_037_bad_port_value_stops_preflight(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    clean_ports: None,
) -> None:
    dev = _dev()
    (tmp_path / ".env").write_text("SOS_ENV=local\nSOS_WEB_PORT=abc\n", encoding="utf-8")
    monkeypatch.setattr(dev, "ROOT", tmp_path)
    assert dev.preflight() is None
    assert "SOS_WEB_PORT=abc" in capsys.readouterr().out


# --- automatic ports (FR-DEMO-038) ---------------------------------------------------------------


def _busy(*ports: int) -> Callable[[int], bool]:
    taken = set(ports)
    return lambda port: port in taken


def test_FR_DEMO_038_free_defaults_are_used_and_nothing_is_saved() -> None:
    dev = _dev()
    plan = dev.choose_ports({}, busy=_busy())
    assert plan.ports == {"api": 8000, "web": 3000}
    assert (plan.save, plan.notes, plan.error) == ({}, [], None)


def test_FR_DEMO_038_busy_defaults_get_the_next_free_port() -> None:
    # speech_platform holds 8000; 8001 is taken too.
    dev = _dev()
    plan = dev.choose_ports({}, busy=_busy(8000, 8001, 3000))
    assert plan.ports == {"api": 8002, "web": 3001}
    assert plan.save == {"SOS_API_PORT": "8002", "SOS_WEB_PORT": "3001"}
    assert plan.notes[0] == (
        "api :8000 is taken (in use by another program); using 8002 and saving "
        "SOS_API_PORT=8002 in .env"
    )
    assert plan.error is None


def test_FR_DEMO_038_never_another_app_store_or_s3_port() -> None:
    dev = _dev()
    env = {"SOS_DB_PORT": "8001", "SOS_VALKEY_PORT": "8002", "SOS_WEB_PORT": "8003"}
    plan = dev.choose_ports(env, busy=_busy(8000))
    assert plan.ports["api"] == 8004
    plan = dev.choose_ports({"SOS_WEB_PORT": "8331"}, busy=_busy())
    assert plan.ports["web"] == 8331  # a saved free port is kept as is
    # A saved port on SeaweedFS's 8333 is never used.
    plan = dev.choose_ports({"SOS_API_PORT": "8333"}, busy=_busy())
    assert plan.ports["api"] == 8001
    assert "is one of the other ports" in plan.notes[0]
    # Nothing free near the default: stop and say which variable to set.
    plan = dev.choose_ports({}, busy=_busy(*range(8000, 8300)))
    assert plan.error is not None
    assert "SOS_API_PORT" in plan.error


def test_FR_DEMO_038_a_saved_free_port_is_reused() -> None:
    dev = _dev()
    plan = dev.choose_ports({"SOS_API_PORT": "8001"}, busy=_busy(8000))
    assert plan.ports == {"api": 8001, "web": 3000}
    assert (plan.save, plan.notes) == ({}, [])


def test_FR_DEMO_038_a_saved_busy_port_is_picked_again() -> None:
    dev = _dev()
    saved = {"SOS_API_PORT": "8001", "SOS_WEB_PORT": "3000"}
    plan = dev.choose_ports(saved, busy=_busy(8000, 8001, 3000))
    assert plan.ports == {"api": 8002, "web": 3001}
    assert plan.save == {"SOS_API_PORT": "8002", "SOS_WEB_PORT": "3001"}
    assert "api :8001 (saved SOS_API_PORT) is taken" in plan.notes[0]


def test_FR_DEMO_038_seed_commands_leave_the_app_ports_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, clean_ports: None
) -> None:
    # make demo-reset runs beside make dev-host, whose api and web hold their ports.
    dev = _dev()
    body = "SOS_ENV=local\n" + "".join(f"{k}={v}\n" for k, v in DOTENV.items())
    (tmp_path / ".env").write_text(body, encoding="utf-8")
    monkeypatch.setattr(dev, "ROOT", tmp_path)
    monkeypatch.setattr(dev, "listening", lambda port: port in (8000, 3000))
    env = dev.preflight(check_ports=False)
    assert env is not None
    assert dev.app_ports(env) == {"api": 8000, "web": 3000}
    assert (tmp_path / ".env").read_text(encoding="utf-8") == body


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
    dev.save_env_lines(env, {"SOS_API_PORT": "8002", "SOS_WEB_PORT": "3001"})
    assert env.read_bytes().decode("utf-8") == (
        "# SchoolOS local settings\r\n"
        "SOS_ENV=local\r\n"
        "\r\n"
        "# SOS_API_PORT=8000\r\n"  # the comment is not touched
        "SOS_API_PORT=8002\r\n"
        "SOS_DB_PORT=5434  \r\n"
        "APP_BASE_URL=http://localhost:3000\r\n"
        "SOS_WEB_PORT=3001\r\n"
    )
    dev.save_env_lines(env, {})
    assert env.read_bytes().decode("utf-8").count("SOS_WEB_PORT") == 1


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
    monkeypatch.setattr(dev, "listening", lambda port: port in (8000, 3000))
    env = dev.preflight()
    assert env is not None
    out = capsys.readouterr().out
    assert "using 8001 and saving SOS_API_PORT=8001 in .env" in out
    assert env["API_INTERNAL_URL"] == "http://127.0.0.1:8001"
    assert env["APP_BASE_URL"] == "http://localhost:3001"
    saved = (tmp_path / ".env").read_text(encoding="utf-8")
    assert saved.startswith(body)
    assert saved.endswith("SOS_API_PORT=8001\nSOS_WEB_PORT=3001\n")
    # Next run: the saved ports are free, so they are kept and nothing is printed or written.
    env = dev.preflight()
    assert env is not None
    assert "saving" not in capsys.readouterr().out
    assert (tmp_path / ".env").read_text(encoding="utf-8") == saved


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
    monkeypatch.setattr(dev, "listening", lambda port: port == 8000)
    assert dev.preflight() is None
    assert "set SOS_API_PORT in .env" in capsys.readouterr().out
    assert (tmp_path / ".env").read_text(encoding="utf-8") == body


# --- T2 robustness: PDF browser, plain next steps (FR-DEMO-042, FR-DEMO-043) ----------------------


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
    monkeypatch.setattr(dev, "other_pdf_browser", lambda playwright: None)
    assert dev.check_pdf_browser({}) is False
    out = capsys.readouterr().out
    assert "uv run python -m playwright install chromium" in out
    assert len(calls) == 1
    assert "install" not in " ".join(calls[0])  # it only asks Playwright where the browser is


def test_FR_QA5_085_another_installed_browser_prints_the_pdfs(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    # The laptop had two newer headless shells, Edge and Chrome, and no certificate, receipt or
    # letter could be printed: the project's Python wanted its own build.
    dev = _dev()
    edge = tmp_path / "msedge.exe"
    assert dev.other_pdf_browser(tmp_path, (str(edge),)) is None
    edge.write_bytes(b"")
    assert dev.other_pdf_browser(tmp_path, (str(edge),)) == edge
    for build in ("999", "1234", "1243"):
        shell = (
            tmp_path / f"chromium_headless_shell-{build}" / "win64" / "chrome-headless-shell.exe"
        )
        shell.parent.mkdir(parents=True)
        shell.write_bytes(b"")
    assert dev.other_pdf_browser(tmp_path, (str(edge),)) == shell

    class Done:
        returncode = 0
        stdout = str(tmp_path / "chromium-1194" / "chrome-win" / "chrome.exe")

    monkeypatch.setattr(dev.subprocess, "run", lambda *_, **__: Done())
    env: dict[str, str] = {}
    assert dev.check_pdf_browser(env) is True
    assert env == {"SOS_PDF_BROWSER": str(shell)}
    assert "WARNING" not in capsys.readouterr().out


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
        "sign-in accounts of the made-up people",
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


# --- made-up people, their e-mails, and the containers that already run (wave I1-6) ---------------


def test_FR_DEMO_046_dev_host_prints_who_signs_in_and_the_password(
    capsys: pytest.CaptureFixture[str],
) -> None:
    from app.devtools import demo, plan
    from app.identity import synthetic

    dev = _dev()
    assert dev.DEMO_PASSWORD == synthetic.DEFAULT_PASSWORD
    dev.print_sign_in({})
    out = capsys.readouterr().out
    assert f"Password of all of them: {synthetic.DEFAULT_PASSWORD}" in out
    made = {s.sign_in_name for s in demo.build_demo_plan().tenants[0].staff}
    made |= {s.sign_in_name for s in plan.build_plan(tenants=1).tenants[0].staff}
    printed = set(DEMO_NAME.findall(out))
    assert {"owner.demo", "teacher6a.demo", "owner.synth-a"} <= printed
    assert printed <= made, "a printed name that nobody has"
    for spec in plan.operator_plan():
        who, _, domain = spec.email.partition("@")
        assert spec.email in out or f".{who.partition('.')[2]}" in out
        assert domain in out
    dev.print_sign_in({"SOS_DEMO_PASSWORD": "violet-kettle-morning"})
    assert "Password of all of them: violet-kettle-morning" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("extra", "on"),
    [
        ({"SOS_ENV": "local"}, True),
        ({"SOS_ENV": "local", "SOS_EMAIL_PROVIDER": "fake"}, True),
        ({"SOS_ENV": "local", "SOS_EMAIL_PROVIDER": "off"}, False),
        ({"SOS_ENV": "local", "SOS_EMAIL_PROVIDER": "ses"}, False),
        ({"SOS_ENV": "ci"}, False),
        ({"SOS_ENV": "prod"}, False),
        ({}, False),
    ],
)
def test_FR_DEMO_049_local_e_mails_become_files_and_only_locally(
    extra: dict[str, str], on: bool
) -> None:
    dev = _dev()
    env = {"APP_BASE_URL": "http://localhost:3100", **extra}
    before = dict(env)
    folder = dev.local_email_default(env)
    if not on:
        assert folder is None
        assert env == before
        return
    assert folder == ROOT / ".data" / "e-mails"
    assert env["SOS_EMAIL_PROVIDER"] == "fake"
    assert env["SOS_EMAIL_OUTBOX_DIR"] == str(folder)
    assert env["SOS_EMAIL_APP_URL"] == "http://localhost:3100"  # links open the page that runs here
    assert "@" in env["SOS_EMAIL_FROM"]


def test_FR_DEMO_050_keeping_the_containers_never_calls_compose(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    dev = _dev()
    calls: list[list[str]] = []
    monkeypatch.setattr(dev.shutil, "which", lambda name: "docker")
    monkeypatch.setattr(dev, "docker_running", lambda env: True)
    monkeypatch.setattr(dev, "listening", lambda port: True)

    def names(filters: list[str], env: object) -> list[str]:
        calls.append(filters)
        return ["some-db-1"]

    def no_compose(env: object) -> bool:
        raise AssertionError("docker compose up must not run")

    monkeypatch.setattr(dev, "_docker_names", names)
    monkeypatch.setattr(dev, "compose_up", no_compose)
    env = {**DOTENV, "SOS_DEV_KEEP_CONTAINERS": "1", "SOS_DB_PORT": "5434"}
    assert dev.start_backing(env) is True

    steps: list[tuple[str, list[str], str | None]] = []

    def fake_step(
        label: str, command: list[str], env: object, cwd: Path = ROOT, stdin: str | None = None
    ) -> bool:
        steps.append((label, command, stdin))
        return True

    monkeypatch.setattr(dev, "step", fake_step)
    assert dev.prepare(env, seed=False, people=True)
    assert [label for label, _, _ in steps][-1] == "sign-in accounts of the made-up people"
    _, command, sql = next(s for s in steps if "bootstrap.sql" in s[0])
    assert calls == [["--filter", "publish=5434"]]
    assert command[:3] == ["docker", "exec", "-i"]
    assert "some-db-1" in command
    assert "compose" not in command
    # Whole files of this checkout, so a container made before role sos_auth gets it; no password
    # in a command line.
    assert sql == (ROOT / "infra" / "db" / "bootstrap.sql").read_text(encoding="utf-8")
    assert "sos_auth" in sql
    assert command[-1] == (ROOT / "infra" / "docker" / "db-init.sh").read_text(encoding="utf-8")
    for secret in ("dev-only-app", "dev-only-platform", "dev-only-migrator"):
        assert not any(secret in part for part in command)
    assert "SOS_DB_APP_PASSWORD" in command


def test_FR_DEMO_050_a_stopped_container_is_named_not_started(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    dev = _dev()
    monkeypatch.setattr(dev, "listening", lambda port: port == 5432)
    monkeypatch.setattr(dev.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(
        dev, "container_of", lambda service, env: {"valkey": "schoolos-valkey-1"}.get(service)
    )
    assert dev.running_backing({}) is False
    out = capsys.readouterr().out
    assert "not running: Valkey :6379, SeaweedFS S3 :8333" in out
    assert "docker start schoolos-valkey-1" in out
    monkeypatch.setattr(dev, "container_of", lambda service, env: None)
    assert dev.running_backing({}) is False
    assert "run make dev-host once without --keep-containers" in capsys.readouterr().out
    # A busy computer answers late: asked again before anything is said.
    answers = iter([False, True, True, True, True, True, True])
    monkeypatch.setattr(dev, "listening", lambda port: next(answers))
    assert dev.running_backing({}) is True
    assert capsys.readouterr().out == ""


def test_FR_DEMO_050_the_flag_is_dev_pys_own_and_env_works_for_the_seeders() -> None:
    dev = _dev()
    assert dev.options(["dev.py", "--keep-containers"]) == ["dev.py", "--keep-containers"]
    assert dev.KEEP_FLAG not in dev.options(["dev.py", "--demo-only", "--", dev.KEEP_FLAG])
    assert dev.keeps_containers({"SOS_DEV_KEEP_CONTAINERS": "1"})
    assert not dev.keeps_containers({"SOS_DEV_KEEP_CONTAINERS": "0"})
    assert not dev.keeps_containers({})


def test_FR_DEMO_050_the_file_store_port_can_move(clean_ports: None) -> None:
    dev = _dev()
    env = dev.host_env({**DOTENV, "SOS_S3_PORT": "8444"})
    assert env["SOS_S3_ENDPOINT_URL"] == "http://127.0.0.1:8444"
    assert env["SOS_S3_PRESIGN_ENDPOINT_URL"] == env["FILES_ORIGIN"] == "http://localhost:8444"
    assert dev.host_env(dict(DOTENV))["FILES_ORIGIN"] == "http://localhost:8333"
    assert "${SOS_S3_PORT:-8333}:8333" in (ROOT / "docker-compose.yml").read_text(encoding="utf-8")


def test_FR_DEMO_046_the_names_are_printed_once_the_app_answers(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    dev = _dev()
    up: set[int] = set()
    waits: list[float] = []

    def wait(seconds: float) -> None:
        waits.append(seconds)
        assert capsys.readouterr().out == ""  # nothing yet: a sign-in would be refused
        up.add({1: 3000, 2: 8000}[len(waits)])

    monkeypatch.setattr(dev, "listening", lambda port: port in up)
    monkeypatch.setattr(dev, "api_answers", lambda port: port in up)
    monkeypatch.setattr(dev.time, "sleep", wait)
    dev.announce({}, ROOT / ".data" / "e-mails")
    out = capsys.readouterr().out
    assert len(waits) == 2
    assert "owner.demo" in out
    assert "e-mails" in out


# --- starting again (FR-QA5-076, FR-QA5-077) ----------------------------------------------


def test_FR_QA5_076_a_second_copy_is_told_where_the_first_one_is(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Two copies of one folder: the second moved to the next ports and saved them in .env, then its
    # web app stopped ("another next dev server is already running") and with it everything else.
    dev = _dev()
    monkeypatch.setattr(dev, "ROOT", tmp_path)
    (tmp_path / ".env").write_text("SOS_ENV=local\nSOS_WEB_PORT=3017\n", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["dev.py"])
    monkeypatch.setattr(dev, "preflight", lambda **_: pytest.fail("nothing is chosen or saved"))
    first = dev.only_copy()
    assert first is not None
    assert dev.main() == 2
    said = capsys.readouterr().out
    assert "already running" in said
    assert "http://localhost:3017" in said
    first.close()
    again = dev.only_copy()  # however the first copy ended, its lock went with it
    assert again is not None
    again.close()


def test_FR_QA5_076_a_web_app_left_running_is_named_with_the_command_that_ends_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dev = _dev()
    lock = tmp_path / "lock"
    assert dev.left_behind(lock) is None
    lock.write_text('{"pid": 4711, "port": 3000}', encoding="utf-8")
    monkeypatch.setattr(dev, "_node_reads", lambda path: path.read_text(encoding="utf-8"))
    monkeypatch.setattr(dev, "listening", lambda port: False)
    assert dev.left_behind(lock) is None  # an old file, nothing runs
    monkeypatch.setattr(dev, "listening", lambda port: port == 3000)
    said = dev.left_behind(lock)
    assert "port 3000" in said
    assert "4711" in said
    assert "kill" in said


def test_FR_QA5_077_web_packages_behind_the_lock_file_are_one_sentence(tmp_path: Path) -> None:
    dev = _dev()
    wanted = {
        "apps/web": {"version": "0.0.0"},
        "node_modules/next": {"version": "16.4.5"},
        "node_modules/shared": {"link": True},
        "node_modules/only-elsewhere": {"version": "1.0.0", "optional": True},
    }
    (tmp_path / "package-lock.json").write_text(json.dumps({"packages": wanted}), encoding="utf-8")
    assert not dev.web_packages_current(tmp_path)  # never installed
    hidden = tmp_path / "node_modules" / ".package-lock.json"
    hidden.parent.mkdir()
    for version, current in (("16.4.4", False), ("16.4.5", True)):
        here = {"packages": {"node_modules/next": {"version": version}}}
        hidden.write_text(json.dumps(here), encoding="utf-8")
        assert dev.web_packages_current(tmp_path) is current
    assert "npm ci" in dev.WEB_HINT


def test_FR_QA5_077_a_database_of_a_newer_version_is_said_in_words(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # "Check that Docker Desktop is running" sent people the wrong way.
    dev = _dev()
    said = "print(\"Can't locate revision identified by '0199_later'\"); raise SystemExit(1)"
    assert not dev.step("alembic upgrade head", [sys.executable, "-c", said], dict(os.environ))
    out = capsys.readouterr().out
    assert "newer version of SchoolOS" in out
    assert "git pull" in out
    assert "Docker Desktop" not in out
