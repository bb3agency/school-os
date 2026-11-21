"""`make seed-synthetic` runs with the same environment as `make dev-host` (invariant 11).

Settings read only ``SOS_*`` environment variables (never ``.env`` itself), so the seeder run bare
from the Makefile had no database URL or local-dev master key. It now goes through
``scripts/dev.py --seed-only``, which builds the host environment from ``.env``.
"""

from __future__ import annotations

import importlib.util
import re
import sys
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
