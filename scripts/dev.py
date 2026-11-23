"""Run SchoolOS locally with the app processes on this machine: API, worker, beat and web.

    make dev-host            (or: .venv/Scripts/python scripts/dev.py   on Windows)
    make dev-host ARGS=--raw   every log line exactly as the service printed it
    make dev-stop              stop the backing containers (data volumes are kept)
    make dev-restamp-issuer    after the sign-in port moved: synthetic and demo staff follow it

When the host worker cannot print PDFs (Playwright's Chromium build for the project Python is
missing), the start-up prints the install command (``uv run python -m playwright install
chromium``) and carries on; it never downloads anything itself (FR-DEMO-042).

WHY THIS EXISTS NEXT TO ``make dev``. ``make dev`` builds images and runs everything in
containers, which is what CI and the dedicated hosts do and stays the reference. For day-to-day
work a rebuild per change is slow, so this runs only the backing services in Docker (Postgres,
Valkey, SeaweedFS, the dev OIDC stub) and the four app processes on the host with reload:

    api     uvicorn app.main:app --reload          http://localhost:8000   (SOS_API_PORT)
    worker  celery worker (all queues)             (solo pool on Windows: no prefork there)
    beat    celery beat
    web     next dev                               http://localhost:3000   (SOS_WEB_PORT)

PORTS. The api, web and OIDC stub ports come from ``SOS_API_PORT`` / ``SOS_WEB_PORT`` /
``SOS_OIDC_PORT`` in ``.env`` (defaults 8000 / 3000 / 8080, as before), like ``SOS_DB_PORT`` and
``SOS_VALKEY_PORT`` for the stores. Every URL that names one of them is derived here: the issuers
and JWKS URLs, ``API_INTERNAL_URL``, ``APP_BASE_URL`` and any other loopback origin of the web app
or the stub found in ``.env``, the sign-in cheat sheet. An unset or busy port is replaced by the
next free one above the default and saved in ``.env`` (``choose_ports``; the sign-in port only
with a warning to run make dev-restamp-issuer or make demo-reset, never silently);
``SOS_AUTO_PORTS=0`` stops with the variable to set instead.

WHAT IT DOES FIRST, all idempotent and additive (it never drops, resets or deletes anything):

0. ``make dev-host`` first runs ``uv sync --locked --all-packages`` (a pull may add a dependency);
   run directly, this script checks the api and worker import and stops with that hint if not.
1. ``.env`` from ``.env.example`` if missing (the same as ``make dev``).
2. ``docker compose --profile dev up -d --wait db valkey s3 oidc`` and the buckets (s3-init's
   logic, from the host).
3. ``infra/db/bootstrap.sql`` again (idempotent, additive: roles such as ``sos_purger`` that were
   added after the Postgres volume was first created; ``make db-bootstrap``), then ``alembic
   upgrade head`` + audit partitions as ``sos_migrator`` (the compose ``migrate`` job).
4. ``python -m app.devtools.seed_synthetic``: synthetic data only (invariant 11). Run bare here it
   uses ``--profile none``: schools, structure and staff without students, plus the control plane
   (operators, plans, subscriptions, invoices, tickets, a school group, incidents, restore drills)
   and the first school's admissions desk, staff register, compliance register, committees, exam
   schedule and progress cards; ``make seed-synthetic`` adds students, documents, fees, messaging
   and certificates (``--profile full``).
   The tool refuses outside SOS_ENV=local|ci and re-running it is idempotent. ``--no-seed``
   skips it.

ASK THE SCHOOL. With ``SOS_ENV=local`` and no ``SOS_KB_ENABLED`` in ``.env``, the app processes and
the seeders run with ``SOS_KB_ENABLED=true``: the local provider mode is the offline fake, so this
needs no network and calls no real model. One line says so; ``SOS_KB_ENABLED=false`` in ``.env``
turns it off (``local_kb_default``; FR-DEMO-045).

Then it prints a "Sign in as" cheat sheet (synthetic staff and operator subjects from
``app.devtools.plan``, no database) and the dev sign-in page,
http://localhost:3000/dev/sign-in (on SOS_WEB_PORT). The local OIDC stub marks every staff
and operator sign-in as MFA, so typing a subject is enough; the app's MFA and step-up checks
are unchanged (apps/web/README.md, "Manual verification with the dev OIDC stub").

HOST NAMES. docker-compose.yml gives the app containers in-network URLs (db, valkey, s3, oidc).
Here every process is on the host, so the same settings point at localhost. The OIDC issuer is
``http://localhost:<SOS_OIDC_PORT>/...`` for the API, the BFF and the browser alike:
``oidc.localhost`` (used by the containers) resolves in browsers but not for Python or Node on
Windows, and the issuer in tokens must equal the one the BFF discovers. Secrets are read from
``.env`` into the children's environment only; nothing here prints them.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import IO

ROOT = Path(__file__).resolve().parent.parent
API_DIR = ROOT / "apps" / "api"
PY = sys.executable
WINDOWS = os.name == "nt"

BACKING = ["db", "valkey", "s3", "oidc"]
COMPOSE = ["docker", "compose", "--profile", "dev"]
# The db container's init script re-applies infra/db/bootstrap.sql (roles, schemas, extensions;
# idempotent). Docker runs init scripts only when the volume is first created, so a role added
# later (sos_purger, ADR-0029) would otherwise be missing from an existing volume.
BOOTSTRAP = [*COMPOSE, "exec", "-T", "db", "bash", "/docker-entrypoint-initdb.d/10-bootstrap.sh"]
QUEUES = "ingest,embed,ocr,dq,exports,pdf,maintenance"  # docker-compose.yml worker command
# Host ports of the app processes and the OIDC stub: (setting in .env, default). The defaults are
# the ports every earlier version used, so an .env without these names behaves as before.
PORT_VARS = {
    "api": ("SOS_API_PORT", 8000),
    "web": ("SOS_WEB_PORT", 3000),
    "oidc": ("SOS_OIDC_PORT", 8080),
}
# Which .env setting moves each backing-service port (shown when one is busy).
STORE_VARS = {
    "Postgres": "SOS_DB_PORT",
    "Valkey": "SOS_VALKEY_PORT",
    "OIDC stub": "SOS_OIDC_PORT",
}
WAIT_S = 120


@dataclass(frozen=True)
class Service:
    name: str
    command: list[str]
    cwd: Path
    url: str | None
    colour: str


# --- terminal ----------------------------------------------------------------------------

_COLOUR = sys.stdout.isatty()
_lock = threading.Lock()


def paint(text: str, code: str) -> str:
    return f"\033[{code}m{text}\033[0m" if _COLOUR else text


def emit(line: str) -> None:
    # Never let one line stop a pump: an unread pipe would stall that service.
    with _lock, contextlib.suppress(UnicodeError, OSError):
        print(line, flush=True)


AGAIN = "then run the same command again"
# What to do next when a setup step fails, in one plain sentence for whoever is at the keyboard
# (often a presenter, not a developer; FR-DEMO-043). Keyed by the step's label.
STEP_HINTS = {
    "buckets": "The file store did not answer: restart Docker Desktop, " + AGAIN + ".",
    "database roles (bootstrap.sql)": (
        "The database did not answer: check that Docker Desktop is running, " + AGAIN + "."
    ),
    "alembic upgrade head": (
        "The database could not be brought up to date: check that Docker Desktop is running, "
        + AGAIN
        + "; if it fails again, send the lines above to the developer."
    ),
    "audit partitions": "The database could not be prepared: " + AGAIN + ".",
    "synthetic schools": (
        "The synthetic schools were not finished: run make seed-synthetic, it carries on where "
        "it stopped."
    ),
    "demo school": (
        "The demo school was not finished: run make demo-reset to start again from a clean demo "
        "school."
    ),
    "sign-in addresses": (
        "The sign-in addresses were not updated: check that Docker Desktop is running, "
        + AGAIN
        + "."
    ),
}


def step(
    label: str,
    command: list[str],
    env: dict[str, str],
    cwd: Path = ROOT,
    stdin: str | None = None,
) -> bool:
    """Run a setup step; print its output only if it failed, then what to do next."""
    print(f"  {label}...", end="", flush=True)
    done = subprocess.run(
        command, cwd=cwd, env=env, capture_output=True, text=True, check=False, input=stdin
    )
    if done.returncode == 0:
        print(paint(" ok", "32"))
        return True
    print(paint(" failed", "1;31"))
    output = (done.stdout + done.stderr).strip()
    for line in output.splitlines()[-20:]:
        print(f"      {line}")
    hint = STEP_HINTS.get(label)
    if hint and hint not in output:
        print(paint(f"  {hint}", "1;31"))
    return False


# --- environment -------------------------------------------------------------------------


def read_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


class PortError(ValueError):
    """A port setting in .env that is not a whole number from 1 to 65535."""


def _port(env: dict[str, str], name: str, default: int) -> int:
    raw = (env.get(name) or "").strip()
    if not raw:
        return default
    if not raw.isdigit() or not 1 <= int(raw) <= 65535:
        raise PortError(f"{name}={raw} in .env is not a port (a whole number from 1 to 65535)")
    return int(raw)


def app_ports(env: dict[str, str]) -> dict[str, int]:
    """Host ports of the api, the web app and the OIDC stub (SOS_API_PORT, SOS_WEB_PORT,
    SOS_OIDC_PORT; defaults 8000, 3000, 8080). Raises PortError for an unusable value."""
    ports = {key: _port(env, name, default) for key, (name, default) in PORT_VARS.items()}
    if len(set(ports.values())) != len(ports):
        raise PortError(
            "SOS_API_PORT, SOS_WEB_PORT and SOS_OIDC_PORT must be three different ports"
        )
    return ports


def store_ports(env: dict[str, str]) -> dict[str, int]:
    """Host ports of the backing services (SOS_DB_PORT / SOS_VALKEY_PORT / SOS_OIDC_PORT, as in
    compose)."""
    return {
        "Postgres": _port(env, "SOS_DB_PORT", 5432),
        "Valkey": _port(env, "SOS_VALKEY_PORT", 6379),
        "SeaweedFS S3": 8333,
        "OIDC stub": app_ports(env)["oidc"],
    }


_LOOPBACK = ("localhost", "127.0.0.1")
# Loopback URLs in .env that name the web app, the API or the stub and so follow their port.
FOLLOW_WEB = (
    "APP_BASE_URL",
    "PUBLIC_BASE_URL",
    "VERIFY_BASE_URL",
    "SOS_PUBLIC_BASE_URL",
    "SOS_VERIFY_BASE_URL",
    "SOS_EMAIL_APP_URL",
)
FOLLOW_API = ("SOS_CONTROL_PLANE_URL",)
FOLLOW_OIDC = ("SOS_SUPPORT_OIDC_ISSUER", "SOS_SUPPORT_OIDC_JWKS_URI", "SUPPORT_OIDC_ISSUER")


def with_port(url: str, port: int) -> str:
    """``url`` with its port replaced, if it is an http(s) URL on a loopback host; else as is."""
    m = re.match(r"^(https?://)(localhost|127\.0\.0\.1)(?::\d+)?(/.*)?$", url.strip())
    if m is None:
        return url
    return f"{m.group(1)}{m.group(2)}:{port}{m.group(3) or ''}"


def local_urls(ports: dict[str, int]) -> dict[str, str]:
    """Every URL make dev-host builds from the three ports (the pure part of host_env)."""
    api, web, oidc = ports["api"], ports["web"], ports["oidc"]
    return {
        "SOS_OIDC_ISSUER": f"http://localhost:{oidc}/schoolos",
        "SOS_OIDC_JWKS_URI": f"http://127.0.0.1:{oidc}/schoolos/jwks",
        "SOS_PLATFORM_OIDC_ISSUER": f"http://localhost:{oidc}/platform",
        "SOS_PLATFORM_OIDC_JWKS_URI": f"http://127.0.0.1:{oidc}/platform/jwks",
        # Web (BFF) side.
        "API_INTERNAL_URL": f"http://127.0.0.1:{api}",
        "OIDC_ISSUER": f"http://localhost:{oidc}/schoolos",
        "PLATFORM_OIDC_ISSUER": f"http://localhost:{oidc}/platform",
        "APP_BASE_URL": f"http://localhost:{web}",
    }


def host_env(dotenv: dict[str, str]) -> dict[str, str]:
    """``.env`` plus the URLs docker-compose.yml builds for the containers, pointed at this machine.

    Server-to-server URLs use ``127.0.0.1``: the containers publish on IPv4 loopback only, and on
    Windows a Python/libpq connection to ``localhost`` tries ``::1`` first and waits about two
    seconds for the refusal, which pushed BFF-to-API calls past their 5-second timeout. URLs a
    browser sees or a token names (issuers, presigned file URLs, FILES_ORIGIN) keep ``localhost``.
    """
    env = {**os.environ, **dotenv}
    ports = store_ports(env)
    pg, valkey = ports["Postgres"], ports["Valkey"]
    app = app_ports(env)
    urls = local_urls(app)
    # A non-loopback APP_BASE_URL set on purpose is kept; a loopback one follows SOS_WEB_PORT.
    urls["APP_BASE_URL"] = with_port(env.get("APP_BASE_URL") or urls["APP_BASE_URL"], app["web"])
    for names, port in (
        (FOLLOW_WEB, app["web"]),
        (FOLLOW_API, app["api"]),
        (FOLLOW_OIDC, app["oidc"]),
    ):
        for name in names:
            if env.get(name):
                env[name] = with_port(env[name], port)

    def db(role: str, password_key: str) -> str:
        return f"postgresql+psycopg://{role}:{dotenv[password_key]}@127.0.0.1:{pg}/schoolos"

    env.update(
        {
            "SOS_DATABASE_URL": db("sos_app", "SOS_DB_APP_PASSWORD"),
            "SOS_PLATFORM_DATABASE_URL": db("sos_platform", "SOS_DB_PLATFORM_PASSWORD"),
            "SOS_MIGRATOR_DATABASE_URL": db("sos_migrator", "SOS_DB_MIGRATOR_PASSWORD"),
            "SOS_REDIS_URL": f"redis://127.0.0.1:{valkey}/0",
            "SOS_S3_ENDPOINT_URL": "http://127.0.0.1:8333",
            "SOS_S3_PRESIGN_ENDPOINT_URL": "http://localhost:8333",
            **urls,
            "REDIS_URL": f"redis://127.0.0.1:{valkey}/1",
            # Browser uploads go straight to presigned SeaweedFS URLs; next dev accepts this
            # plain-http loopback origin in img-src/connect-src (production is https-only).
            "FILES_ORIGIN": "http://localhost:8333",
            "PYTHONUNBUFFERED": "1",
            # The pumps read the children's pipes as UTF-8. Without this, Python on Windows
            # writes a pipe in the ANSI code page (cp1252), and a log line with a character it
            # cannot encode (Playwright's box-drawing error text) became "--- Logging error
            # --- UnicodeEncodeError" in the worker and the real error was lost.
            "PYTHONIOENCODING": "utf-8",
        }
    )
    return env


KB_VAR = "SOS_KB_ENABLED"
KB_NOTE = (
    "Ask the school is on, with the offline stand-in AI (no network, no real model; "
    "SOS_KB_ENABLED=true). To turn it off, set SOS_KB_ENABLED=false in .env."
)


def local_kb_default(env: dict[str, str]) -> bool:
    """Turn "Ask the school" on for the local processes when nothing says otherwise (FR-DEMO-045).

    Only with ``SOS_ENV=local`` (never ci, staging or prod), only when ``SOS_KB_ENABLED`` is not
    set in ``.env`` or the shell (an explicit value, ``false`` included, always wins), and only
    while the provider mode is the local default ``fake`` (unset or ``fake``): the offline,
    deterministic stand-in, so no network and no real model. A ``live`` mode set by hand is left
    alone. The staging/prod start-up guards in ``app/core/config.py`` are not touched. Returns
    whether it was turned on (the caller prints :data:`KB_NOTE`)."""
    if env.get("SOS_ENV") != "local" or env.get(KB_VAR, "").strip():
        return False
    if env.get("SOS_KB_PROVIDER_MODE", "").strip().lower() not in ("", "fake"):
        return False
    env[KB_VAR] = "true"
    return True


def listening(port: int) -> bool:
    with socket.socket() as probe:
        probe.settimeout(0.4)
        return probe.connect_ex(("127.0.0.1", port)) == 0


# --- setup -------------------------------------------------------------------------------


def container_ports(compose: list[str], env: dict[str, str]) -> set[int]:
    """Host ports already published by this project's own running containers."""
    done = subprocess.run(
        [*compose, "ps", "--format", "json"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    return {int(p) for p in re.findall(r'"PublishedPort":\s*(\d+)', done.stdout)} - {0}


SETUP_STOPPED = "  Setup stopped: do what the red line above says, " + AGAIN + "."
DOCKER_MISSING = "  Docker is not installed or not on PATH: install Docker Desktop, " + AGAIN + "."
DOCKER_STOPPED = (
    "  Docker Desktop is not running: start it, wait until it says it is running, " + AGAIN + "."
)


def docker_running(env: Mapping[str, str]) -> bool:
    """The Docker engine answers (Docker Desktop started, not only installed)."""
    try:
        done = subprocess.run(
            ["docker", "info", "--format", "{{.ServerVersion}}"],
            env=dict(env),
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 0 and bool(done.stdout.strip())


def start_backing(env: dict[str, str]) -> bool:
    if shutil.which("docker") is None:
        print(paint(DOCKER_MISSING, "1;31"))
        return False
    if not docker_running(env):
        print(paint(DOCKER_STOPPED, "1;31"))
        return False
    compose = COMPOSE
    ours = container_ports(compose, env)
    taken = [
        f"{name} :{port}"
        for name, port in store_ports(env).items()
        if port not in ours and listening(port)
    ]
    if taken:
        print(paint(f"  already in use by something else: {', '.join(taken)}", "1;31"))
        for hint in store_hints(env, ours):
            print(hint)
        return False
    if not step(
        "backing services (db, valkey, s3, oidc)",
        [*compose, "up", "-d", "--wait", "--wait-timeout", str(WAIT_S), *BACKING],
        env,
    ):
        return False
    missing = [f"{n} :{p}" for n, p in store_ports(env).items() if not listening(p)]
    if missing:
        print(paint(f"  not reachable from the host: {', '.join(missing)}", "1;31"))
        print(paint("  Restart Docker Desktop, " + AGAIN + ".", "1;31"))
        return False
    return True


STORE_EXAMPLES = {"SOS_DB_PORT": 5434, "SOS_VALKEY_PORT": 6381, "SOS_OIDC_PORT": 8180}


def store_hints(env: dict[str, str], ours: set[int]) -> list[str]:
    """One "set X in .env" line per busy backing-service port that a setting can move."""
    lines = []
    for name, port in store_ports(env).items():
        var = STORE_VARS.get(name)
        if port in ours or not listening(port):
            continue
        if var is None:
            lines.append(f"  {name} needs port {port}: stop what holds it.")
        else:
            lines.append(
                f"  {name} :{port} is taken: set {var} in .env to a free port, "
                f"for example {var}={STORE_EXAMPLES[var]}."
            )
    return lines


BUCKETS = """
import boto3, os
s3 = boto3.client("s3", endpoint_url=os.environ["SOS_S3_ENDPOINT_URL"],
                  region_name=os.environ.get("AWS_REGION", "ap-south-1"))
existing = {b["Name"] for b in s3.list_buckets().get("Buckets", [])}
for name in (os.environ["SOS_S3_BUCKET_FILES"], os.environ["SOS_S3_BUCKET_AUDIT"]):
    if name not in existing:
        s3.create_bucket(Bucket=name)
"""


# Every package the api, worker and beat import (a pull can add a dependency, e.g. google-auth
# for ADR-0033): checked before anything starts, so a stale venv is one clear message.
IMPORTS = "import app.main, sos_worker.celery_app"
SYNC_HINT = "  Python packages are out of date: run `uv sync --locked --all-packages`, then retry."


def prepare(env: dict[str, str], *, seed: bool) -> bool:
    if not step("python packages", [PY, "-c", IMPORTS], env):
        print(paint(SYNC_HINT, "1;31"))
        return False
    ok = (
        step("buckets", [PY, "-c", BUCKETS], env)
        and step("database roles (bootstrap.sql)", BOOTSTRAP, env)
        and step(
            "alembic upgrade head",
            [PY, "-m", "alembic", "-c", str(API_DIR / "alembic.ini"), "upgrade", "head"],
            env,
            API_DIR,
        )
        and step(
            "audit partitions",
            [PY, "-m", "app.audit.partitions", "--months-ahead", "12"],
            env,
            API_DIR,
        )
    )
    if ok and seed:
        ok = step("synthetic schools", [PY, "-m", "app.devtools.seed_synthetic"], env, API_DIR)
    return ok


# --- sign-in cheat sheet -----------------------------------------------------------------

# First person of each role in the first synthetic school, from the pure seed plan (no
# database, no secrets). Run with the project Python like the other steps so this file stays
# stdlib-only.
SIGN_IN_PLAN = """
import json
from app.devtools.plan import build_plan, operator_plan
school = build_plan().tenants[0]
print(json.dumps({"code": school.code,
                  "staff": [[s.role, s.subject] for s in school.staff if s.ordinal == 1],
                  "operators": [[o.role, o.subject] for o in operator_plan()]}))
"""
CHEAT_SHEET_ROLES = (
    "owner",
    "principal",
    "office_admin",
    "office_staff",
    "class_teacher",
    "teacher",
)


def dev_sign_in_url(web_port: int = 3000) -> str:
    return f"http://localhost:{web_port}/dev/sign-in"


def operator_sign_in_url(web_port: int = 3000) -> str:
    return f"http://localhost:{web_port}/platform"


DEV_SIGN_IN_URL = dev_sign_in_url()
OPERATOR_SIGN_IN_URL = operator_sign_in_url()


def sign_in_lines(plan_json: str, web_port: int = 3000) -> list[str]:
    """The "Sign in as" cheat sheet from SIGN_IN_PLAN's output (empty if it is unusable)."""
    try:
        plan = json.loads(plan_json)
        code = str(plan["code"])
        subjects = {str(role): str(subject) for role, subject in plan["staff"]}
    except (ValueError, KeyError, TypeError):
        return []
    lines = [f"  Sign in as ({code}; type the subject at the local sign-in page, no claims):"]
    lines += [
        f"    {role.ljust(14)} {subjects[role]}" for role in CHEAT_SHEET_ROLES if role in subjects
    ]
    lines.append(f"  All roles and schools: {dev_sign_in_url(web_port)}")
    try:
        operators = [(str(role), str(subject)) for role, subject in plan.get("operators", [])]
    except (ValueError, TypeError):
        operators = []
    if operators:
        lines.append(
            f"  Operators ({operator_sign_in_url(web_port)}; type the subject, no claims):"
        )
        lines += [f"    {role.ljust(17)} {subject}" for role, subject in operators]
    return lines


def print_sign_in(env: dict[str, str]) -> None:
    done = subprocess.run(
        [PY, "-c", SIGN_IN_PLAN],
        cwd=API_DIR,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    web = app_ports(env)["web"]
    lines = sign_in_lines(done.stdout, web) if done.returncode == 0 else []
    for line in lines or [f"  Dev sign-in: {dev_sign_in_url(web)}"]:
        print(paint(line, "2") if line.startswith("    ") else line)


# --- services ----------------------------------------------------------------------------


def services(beat_schedule: Path, ports: dict[str, int] | None = None) -> list[Service]:
    api, web = (ports or {}).get("api", 8000), (ports or {}).get("web", 3000)
    celery = [PY, "-m", "celery", "-A", "sos_worker.celery_app"]
    pool = ["--pool=solo"] if WINDOWS else ["--concurrency=2"]
    # next dev started with node directly: through npm.cmd, Ctrl-C on Windows stops at cmd's
    # "Terminate batch job (Y/N)?" prompt and can leave the dev server behind.
    node = shutil.which("node") or "node"
    next_bin = str(ROOT / "node_modules" / "next" / "dist" / "bin" / "next")
    return [
        Service(
            "api",
            [
                PY,
                "-m",
                "uvicorn",
                "app.main:app",
                "--reload",
                "--port",
                str(api),
                "--no-server-header",
            ],
            API_DIR,
            f"http://localhost:{api}/docs",
            "36",
        ),
        Service(
            "worker",
            [*celery, "worker", "-Q", QUEUES, "--loglevel=INFO", *pool],
            ROOT,
            None,
            "35",
        ),
        Service(
            "beat",
            [*celery, "beat", "--loglevel=INFO", f"--schedule={beat_schedule}"],
            ROOT,
            None,
            "34",
        ),
        Service(
            "web",
            [node, next_bin, "dev", "--port", str(web)],
            ROOT / "apps" / "web",
            f"http://localhost:{web}",
            "32",
        ),
    ]


_QUIET_KEYS = {"ts", "timestamp", "service", "version", "env", "logger", "level", "event"}


def compact(line: str) -> str:
    """One structured JSON log record as ``LEVEL event key=value ...`` (already redacted by
    the app's logging; this only reformats). Anything else passes through unchanged."""
    if not line.startswith("{"):
        return line
    try:
        record = json.loads(line)
    except json.JSONDecodeError:
        return line
    if not isinstance(record, dict) or "event" not in record:
        return line
    level = str(record.get("level", "")).upper()
    rest = " ".join(f"{k}={v}" for k, v in record.items() if k not in _QUIET_KEYS)
    text = f"{level:<7} {record['event']} {rest}".rstrip()
    if level in ("ERROR", "CRITICAL"):
        return paint(text, "31")
    if level == "WARNING":
        return paint(text, "33")
    return text


def pump(service: Service, stream: IO[str], raw: bool, tail: list[str]) -> None:
    label = paint(service.name.rjust(6), service.colour)
    for chunk in stream:
        line = chunk.rstrip("\n")
        tail.append(line)
        del tail[:-40]
        emit(f"{label} | {line if raw else compact(line)}")


# --- automatic ports (FR-DEMO-038) ---------------------------------------------------------

S3_PORT = 8333
SCAN = 200  # how far above the default a free port is looked for


@dataclass
class PortPlan:
    """The app ports to use, the .env lines to write, and what to tell the developer."""

    ports: dict[str, int]
    save: dict[str, str]
    notes: list[str]
    warnings: list[str]
    error: str | None = None


def auto_ports_on(env: Mapping[str, str]) -> bool:
    """``SOS_AUTO_PORTS=0`` keeps the refuse-with-a-hint behaviour; anything else picks."""
    return (env.get("SOS_AUTO_PORTS") or "1").strip() != "0"


def choose_ports(
    env: Mapping[str, str],
    *,
    app_busy: Callable[[int], bool],
    stub_busy: Callable[[int], bool],
    pick_app: bool = True,
) -> PortPlan:
    """Pick the api, web and OIDC stub ports (pure: the busy checks are passed in).

    A saved (or exported) port that is free is used as is, so ports stay stable. An unset port
    whose default is busy gets the next free port above the default, saved to .env. A saved api
    or web port that is busy now is picked again the same way. The OIDC port is never changed
    silently, because every person is tied to the issuer URL (ADR-0023): an unset one that has to
    move is saved with a warning to run make dev-restamp-issuer (FR-DEMO-041) or make
    demo-reset, and a saved one that is busy stops with a hint. ``pick_app=False`` (the seed
    commands, which may run beside make dev-host) leaves the api and web ports as they are.
    Never one of the other app ports, Postgres, Valkey or S3. Raises PortError for a value that
    is not a port.
    """
    explicit = {
        key: _port(dict(env), var, default)
        for key, (var, default) in PORT_VARS.items()
        if (env.get(var) or "").strip()
    }
    stores = {_port(dict(env), "SOS_DB_PORT", 5432), _port(dict(env), "SOS_VALKEY_PORT", 6379)}
    stores.add(S3_PORT)
    plan = PortPlan(ports={}, save={}, notes=[], warnings=[])
    for key, (var, default) in PORT_VARS.items():
        busy = stub_busy if key == "oidc" else app_busy
        others = {p for k, p in explicit.items() if k != key} | set(plan.ports.values())
        reserved = stores | others
        saved = explicit.get(key)
        if key != "oidc" and not pick_app:
            plan.ports[key] = saved if saved is not None else default
            continue
        current = saved if saved is not None else default
        if current not in reserved and not busy(current):
            plan.ports[key] = current
            continue
        why = "is one of the other ports" if current in reserved else "in use by another program"
        if key == "oidc" and saved is not None:
            plan.error = (
                f"the sign-in port :{saved} (SOS_OIDC_PORT in .env) is taken ({why}). It is not "
                "changed automatically because people sign in through it: free it, or set "
                "SOS_OIDC_PORT to a free port and run make dev-restamp-issuer (or make demo-reset)."
            )
            plan.ports[key] = saved
            continue
        new = next(
            (
                p
                for p in range(default + 1, min(default + SCAN, 65536))
                if p not in reserved and not busy(p)
            ),
            None,
        )
        if new is None:
            plan.error = f"no free port near {default} for {var}: set it in .env."
            plan.ports[key] = current
            continue
        plan.ports[key] = new
        plan.save[var] = str(new)
        label = "sign-in (OIDC stub)" if key == "oidc" else key
        where = f" (saved {var})" if saved is not None else ""
        plan.notes.append(
            f"{label} :{current}{where} is taken ({why}); using {new} and saving {var}={new} "
            "in .env"
        )
        if key == "oidc":
            plan.warnings.append(
                f"the sign-in port changed from {current} to {new}: run make dev-restamp-issuer "
                "before signing in (it keeps every school as it is), or make demo-reset for a "
                "fresh demo school"
            )
    return plan


def save_env_lines(path: Path, updates: Mapping[str, str]) -> None:
    """Write ``NAME=value`` for each update into .env: replace the line that sets it (the last one,
    if set twice) or append one; every other line, comment, blank and the order stay as they are,
    and so do the file's line endings."""
    if not updates:
        return
    text = path.read_bytes().decode("utf-8")
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines(keepends=True)
    for name, value in updates.items():
        pattern = re.compile(rf"^\s*{re.escape(name)}\s*=")
        hits = [i for i, line in enumerate(lines) if pattern.match(line)]
        if hits:
            i = hits[-1]
            ending = lines[i][len(lines[i].rstrip("\r\n")) :]
            lines[i] = f"{name}={value}{ending}"
        else:
            if lines and not lines[-1].endswith(("\n", "\r")):
                lines[-1] += newline
            lines.append(f"{name}={value}{newline}")
    path.write_bytes("".join(lines).encode("utf-8"))


def own_ports() -> set[int]:
    """Host ports published by this project's own containers (the OIDC stub on a later run)."""
    if shutil.which("docker") is None:
        return set()
    try:
        return container_ports(COMPOSE, dict(os.environ))
    except (OSError, ValueError):
        return set()


def apply_auto_ports(dotenv: dict[str, str], *, pick_app: bool) -> bool:
    """Choose ports for this run, save the automatic ones in .env and say so. False = stop."""
    merged = {**os.environ, **dotenv}
    if not auto_ports_on(merged):
        return True
    ours = own_ports()
    plan = choose_ports(
        merged,
        app_busy=listening,
        stub_busy=lambda port: port not in ours and listening(port),
        pick_app=pick_app,
    )
    for note in plan.notes:
        print(paint(f"  {note}", "33"))
    for warning in plan.warnings:
        print(paint(f"  WARNING: {warning}", "1;33"))
    if plan.error:
        print(paint(f"  {plan.error}", "1;31"))
        return False
    save_env_lines(ROOT / ".env", plan.save)
    dotenv.update(plan.save)
    return True


def preflight(*, check_ports: bool = True) -> dict[str, str] | None:
    """``.env`` (created if missing), SOS_ENV=local, free app ports (picked automatically unless
    SOS_AUTO_PORTS=0); the children's env."""
    if not (ROOT / ".env").exists():
        shutil.copyfile(ROOT / ".env.example", ROOT / ".env")
        print("  created .env from .env.example")
    try:
        dotenv = read_env_file(ROOT / ".env")
        if not apply_auto_ports(dotenv, pick_app=check_ports):
            return None
        env = host_env(dotenv)
    except PortError as problem:
        print(paint(f"  {problem}: fix it in .env, then retry.", "1;31"))
        return None
    if env.get("SOS_ENV") not in ("local", "ci"):
        print(paint("  SOS_ENV in .env must be local (or ci): refusing to start.", "1;31"))
        return None
    if local_kb_default(env):
        print(f"  {KB_NOTE}")
    ports = app_ports(env)
    busy = [k for k in ("api", "web") if check_ports and listening(ports[k])]
    if busy:
        print(paint(f"  already in use: {', '.join(f'{k} :{ports[k]}' for k in busy)}.", "1;31"))
        for line in busy_hints(busy, ports):
            print(line)
        return None
    return env


PORT_EXAMPLES = {"api": 8100, "web": 3100, "oidc": 8180}


def busy_hints(busy: list[str], ports: dict[str, int]) -> list[str]:
    """What to do when the api or web port is taken: the variable to set, and make dev's
    containers if they are the ones holding it."""
    lines = []
    for key in busy:
        var = PORT_VARS[key][0]
        lines.append(
            f"  {key} :{ports[key]} is taken: set {var} in .env to a free port, "
            f"for example {var}={PORT_EXAMPLES[key]}."
        )
    lines.append("  If `make dev` is running, stop its app containers instead:")
    lines.append("    docker compose stop api worker beat web")
    return lines


Running = list[tuple[Service, "subprocess.Popen[str]", list[str]]]


def launch(env: dict[str, str], schedule: Path, *, raw: bool) -> Running:
    procs: Running = []
    for service in services(schedule, app_ports(env)):
        # A new process group on Windows so Ctrl-C reaches this process first and the
        # shutdown below stops the children (no orphaned reloaders holding the ports).
        flags = subprocess.CREATE_NEW_PROCESS_GROUP if WINDOWS else 0
        proc = subprocess.Popen(
            service.command,
            cwd=service.cwd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            creationflags=flags,
        )
        tail: list[str] = []
        if proc.stdout is not None:
            threading.Thread(
                target=pump, args=(service, proc.stdout, raw, tail), daemon=True
            ).start()
        procs.append((service, proc, tail))
        where = paint(service.url, "4") if service.url else paint("(no port)", "2")
        print(f"  {service.name.ljust(7)} {where}")
    return procs


def supervise(procs: Running) -> None:
    """Until Ctrl-C or until one service exits (then say what it said, and stop the rest)."""
    try:
        while True:
            for service, proc, tail in procs:
                if proc.poll() is None:
                    continue
                emit(paint(f"\n  {service.name} exited ({proc.returncode}). Last output:", "1;31"))
                for line in tail[-20:]:
                    emit(f"    {line}")
                return
            time.sleep(0.4)
    except KeyboardInterrupt:
        pass


def stop(procs: Running) -> None:
    print(paint("\n  stopping...", "2"))
    for _, proc, _ in procs:
        if proc.poll() is None:
            if WINDOWS:
                proc.send_signal(signal.CTRL_BREAK_EVENT)
            else:
                proc.terminate()
    for _, proc, _ in procs:
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


def seed_args(argv: list[str]) -> list[str]:
    """Arguments after ``--`` go to the seeder (``make seed-synthetic`` PROFILE, SEED_ARGS)."""
    return argv[argv.index("--") + 1 :] if "--" in argv else []


def seed_only(argv: list[str]) -> int:
    """``make seed-synthetic``: the seeder with the same environment as ``make dev-host``.

    Settings read only ``SOS_*`` environment variables, never ``.env`` itself, so the seeder
    needs the host environment built here (database URLs, local-dev master key, S3). Backing
    services are started if needed and migrations applied first; the app may already be running.
    """
    env = preflight(check_ports=False)
    if env is None:
        return 2
    if not start_backing(env) or not prepare(env, seed=False):
        print(paint(SETUP_STOPPED, "1;31"))
        return 2
    command = [PY, "-m", "app.devtools.seed_synthetic", *seed_args(argv)]
    if not step("synthetic schools", command, env, API_DIR):
        return 1
    print_sign_in(env)
    return 0


def demo_only(argv: list[str]) -> int:
    """``make seed-demo`` / ``make demo-reset``: the demo school (FA-12, FR-DEMO-013) with the
    same environment as ``make seed-synthetic``. The demo seeder refuses outside local/ci itself.
    Its subjects depend on the generation (``synthetic|demo-g<n>-a|<role>|1``): see the summary
    line and the dev sign-in page."""
    env = preflight(check_ports=False)
    if env is None:
        return 2
    if not start_backing(env) or not prepare(env, seed=False):
        print(paint(SETUP_STOPPED, "1;31"))
        return 2
    command = [PY, "-m", "app.devtools.seed_demo", *seed_args(argv)]
    if not step("demo school", command, env, API_DIR):
        return 1
    url = dev_sign_in_url(app_ports(env)["web"])
    print(f"  Demo school ready. Sign in at {url} (docs/guides/demo-school.md)")
    return 0


def admin_database_url(env: Mapping[str, str]) -> str:
    """The database admin connection of the local Postgres container (compose: user postgres,
    SOS_DB_ADMIN_PASSWORD). Handed to a child on stdin only, never on its command line."""
    pg = store_ports(dict(env))["Postgres"]
    password = env.get("SOS_DB_ADMIN_PASSWORD", "")
    return f"postgresql+psycopg://postgres:{password}@127.0.0.1:{pg}/schoolos"


def restamp_only(argv: list[str]) -> int:
    """``make dev-restamp-issuer`` (FR-DEMO-041): tie the synthetic and demo staff to the current
    sign-in address after the sign-in port moved, keeping every school as it is. The tool itself
    refuses outside local/ci and touches only synthetic schools."""
    env = preflight(check_ports=False)
    if env is None:
        return 2
    if not start_backing(env) or not prepare(env, seed=False):
        print(paint(SETUP_STOPPED, "1;31"))
        return 2
    command = [PY, "-m", "app.devtools.restamp_issuer", "--admin-database-url", "-"]
    command += seed_args(argv)
    if not step("sign-in addresses", command, env, API_DIR, stdin=admin_database_url(env) + "\n"):
        return 1
    print(f"  Sign-in addresses now follow {env.get('SOS_OIDC_ISSUER', '')}.")
    print_sign_in(env)
    return 0


# --- PDF browser (the worker prints certificates, report cards and invoices) -------------------

PDF_BROWSER = """
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    print(p.chromium.executable_path)
"""
PDF_INSTALL = "uv run python -m playwright install chromium"


def pdf_browser_missing(executable: str) -> bool:
    """True when the Chromium build this Playwright version needs, or its headless shell (what
    a headless launch starts), is not on this machine. ``executable`` is Playwright's own path
    (``.../ms-playwright/chromium-<rev>/chrome-<os>/chrome[.exe]``)."""
    exe = Path(executable.strip())
    if not executable.strip() or not exe.is_file():
        return True
    build = exe.parent.parent  # chromium-<rev>
    revision = build.name.rpartition("-")[2]
    return not (build.parent / f"chromium_headless_shell-{revision}").is_dir()


def check_pdf_browser(env: dict[str, str]) -> bool:
    """Warn (never stop, never download) when the host worker cannot print PDFs (FR-DEMO-042)."""
    done = subprocess.run(
        [PY, "-c", PDF_BROWSER], cwd=API_DIR, env=env, capture_output=True, text=True, check=False
    )
    if done.returncode == 0 and not pdf_browser_missing(done.stdout):
        return True
    print(
        paint(
            "  WARNING: PDFs (certificates, report cards, invoices) cannot be printed on this "
            "machine: the browser that prints them is not installed.",
            "1;33",
        )
    )
    print(paint(f"  To install it (a one-time download), run: {PDF_INSTALL}", "1;33"))
    return False


def main() -> int:
    if "--seed-only" in sys.argv:
        return seed_only(sys.argv)
    if "--demo-only" in sys.argv:
        return demo_only(sys.argv)
    if "--restamp-only" in sys.argv:
        return restamp_only(sys.argv)
    raw = "--raw" in sys.argv
    seed = "--no-seed" not in sys.argv
    if isinstance(sys.stdout, io.TextIOWrapper):
        # UTF-8 whatever the console code page (cp1252 cannot print Next's banner), and a
        # character the terminal cannot show becomes "?" instead of killing a reader thread.
        sys.stdout.reconfigure(line_buffering=True, encoding="utf-8", errors="replace")
    env = preflight()
    if env is None:
        return 2
    print(paint("SchoolOS dev (host processes)", "1"))
    if not start_backing(env) or not prepare(env, seed=seed):
        print(paint(SETUP_STOPPED, "1;31"))
        return 2
    check_pdf_browser(env)
    schedule_dir = Path(tempfile.mkdtemp(prefix="schoolos-beat-"))
    procs: Running = []
    try:
        procs = launch(env, schedule_dir / "celerybeat-schedule", raw=raw)
        print_sign_in(env)
        print(paint("  Ctrl-C stops everything; `make dev-stop` stops the containers.", "2"))
        print(paint("  " + "-" * 70, "2"))
        supervise(procs)
    finally:
        stop(procs)
        shutil.rmtree(schedule_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
