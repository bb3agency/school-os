"""Run SchoolOS locally with the app processes on this machine: API, worker, beat and web.

    make dev-host            (or: .venv/Scripts/python scripts/dev.py   on Windows)
    make dev-host ARGS=--raw   every log line exactly as the service printed it
    make dev-host ARGS=--keep-containers   use the containers that already run; download nothing
    make dev-stop              stop the backing containers (data volumes are kept)

When the host worker cannot print PDFs (Playwright's Chromium build for the project Python is
missing), the start-up prints the install command (``uv run python -m playwright install
chromium``) and carries on; it never downloads anything itself (FR-DEMO-042).

WHY THIS EXISTS NEXT TO ``make dev``. ``make dev`` builds images and runs everything in
containers, which is what CI and the dedicated hosts do and stays the reference. For day-to-day
work a rebuild per change is slow, so this runs only the backing services in Docker (Postgres,
Valkey, SeaweedFS) and the four app processes on the host with reload:

    api     uvicorn app.main:app --reload          http://localhost:8000   (SOS_API_PORT)
    worker  celery worker (all queues)             (solo pool on Windows: no prefork there)
    beat    celery beat
    web     next dev                               http://localhost:3000   (SOS_WEB_PORT)

PORTS. The api and web ports come from ``SOS_API_PORT`` / ``SOS_WEB_PORT`` in ``.env`` (defaults
8000 / 3000, as before), like ``SOS_DB_PORT`` and ``SOS_VALKEY_PORT`` for the stores. Every URL that
names one of them is derived here: ``API_INTERNAL_URL``, ``APP_BASE_URL`` and any other loopback
origin of the web app found in ``.env``, the sign-in addresses printed at the end. An unset or busy
port is replaced by the next free one above the default and saved in ``.env`` (``choose_ports``);
``SOS_AUTO_PORTS=0`` stops with the variable to set instead.

WHAT IT DOES FIRST, all idempotent and additive (it never drops, resets or deletes anything):

0. ``make dev-host`` first runs ``uv sync --locked --all-packages`` (a pull may add a dependency);
   run directly, this script checks the api and worker import and stops with that hint if not.
1. ``.env`` from ``.env.example`` if missing (the same as ``make dev``).
2. ``docker compose up -d --wait db valkey s3`` and the buckets (s3-init's logic, from the host).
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

5. ``python -m app.devtools.sign_ins``, also with ``--no-seed``: everybody in the synthetic schools
   and the demo school has a sign-in account with the documented password, people seeded by an older
   version included (FR-DEMO-048).

KEEPING THE CONTAINERS. ``docker compose up`` (step 1) downloads an image and makes a container
again when docker-compose.yml names a newer one. ``--keep-containers``
(or ``SOS_DEV_KEEP_CONTAINERS=1`` in ``.env``, which ``make seed-synthetic``, ``seed-demo`` and
``demo-reset`` follow too) never calls it: the containers that listen on the configured ports are
used as they are, and ``infra/db/bootstrap.sql`` is sent to the one that holds the database port, so
a database from before a role was added gets it (FR-DEMO-050).

SIGNING IN. The app signs people in itself (ADR-0080): the same pages and accounts as in
production, with the accounts the seeders make. Locally a right password counts as two-step
sign-in, so nobody needs a phone (``SOS_AUTH_LOCAL_MFA=assumed``, filled in here when ``.env`` does
not say; refused outside local and ci). The addresses, the sign-in names and the password of the
made-up people (``SOS_DEMO_PASSWORD``) are printed once everything runs.

E-MAILS. Nothing is sent. With ``SOS_ENV=local`` and no provider in ``.env`` every e-mail of the app
becomes a text file in ``.data/e-mails`` (``local_email_default``; FR-DEMO-049): "forgot password"
and set-up links are read there.

The issuers in ``.env`` are names, not addresses: every person belongs to one, so they stay the same
when a port moves (``local_issuers``).

HOST NAMES. docker-compose.yml gives the app containers in-network URLs (db, valkey, s3). Here every
process is on the host, so the same settings point at localhost. Secrets are read from ``.env`` into
the children's environment only; nothing here prints them.
"""

from __future__ import annotations

import contextlib
import ctypes
import http.client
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
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import IO

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl

ROOT = Path(__file__).resolve().parent.parent
API_DIR = ROOT / "apps" / "api"
PY = sys.executable
WINDOWS = os.name == "nt"

BACKING = ["db", "valkey", "s3"]
COMPOSE = ["docker", "compose"]
# The db container's init script re-applies infra/db/bootstrap.sql (roles, schemas, extensions;
# idempotent). Docker runs init scripts only when the volume is first created, so a role added
# later (sos_purger, ADR-0029) would otherwise be missing from an existing volume.
BOOTSTRAP = [*COMPOSE, "exec", "-T", "db", "bash", "/docker-entrypoint-initdb.d/10-bootstrap.sh"]
QUEUES = "ingest,embed,ocr,dq,exports,pdf,maintenance"  # docker-compose.yml worker command
# Host ports of the app processes: (setting in .env, default). The defaults are the ports every
# earlier version used, so an .env without these names behaves as before.
PORT_VARS = {
    "api": ("SOS_API_PORT", 8000),
    "web": ("SOS_WEB_PORT", 3000),
}
# Which .env setting moves each backing-service port (shown when one is busy), and the compose
# service behind it.
STORE_VARS = {
    "Postgres": "SOS_DB_PORT",
    "Valkey": "SOS_VALKEY_PORT",
    "SeaweedFS S3": "SOS_S3_PORT",
}
STORE_SERVICES = {"Postgres": "db", "Valkey": "valkey", "SeaweedFS S3": "s3"}
S3_PORT = 8333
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
    "sign-in accounts of the made-up people": (
        "The made-up people cannot sign in yet: do what the line above says, " + AGAIN + "."
    ),
    "synthetic schools": (
        "The synthetic schools were not finished: run make seed-synthetic, it carries on where "
        "it stopped."
    ),
    "demo school": (
        "The demo school was not finished: run make demo-reset to start again from a clean demo "
        "school."
    ),
}


# What a failed step printed, and the sentence that fits it better than the step's own hint.
NEWER_DATABASE = (
    "This database was last used with a newer version of SchoolOS than the one in this folder. "
    "Nothing was changed. Update this folder (git pull, or git checkout main), " + AGAIN + "."
)
OUTPUT_HINTS = (("Can't locate revision", NEWER_DATABASE),)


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
        command,
        cwd=cwd,
        env=env,
        capture_output=True,
        input=stdin,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if done.returncode == 0:
        print(paint(" ok", "32"))
        return True
    print(paint(" failed", "1;31"))
    output = (done.stdout + done.stderr).strip()
    for line in output.splitlines()[-20:]:
        print(f"      {line}")
    hint = next((h for said, h in OUTPUT_HINTS if said in output), STEP_HINTS.get(label))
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
    """Host ports of the api and the web app (SOS_API_PORT, SOS_WEB_PORT; defaults 8000, 3000).
    Raises PortError for an unusable value."""
    ports = {key: _port(env, name, default) for key, (name, default) in PORT_VARS.items()}
    if len(set(ports.values())) != len(ports):
        raise PortError("SOS_API_PORT and SOS_WEB_PORT must be two different ports")
    return ports


def store_ports(env: dict[str, str]) -> dict[str, int]:
    """Host ports of the backing services (the settings docker-compose.yml reads too)."""
    return {
        "Postgres": _port(env, "SOS_DB_PORT", 5432),
        "Valkey": _port(env, "SOS_VALKEY_PORT", 6379),
        "SeaweedFS S3": _port(env, "SOS_S3_PORT", S3_PORT),
    }


_LOOPBACK = ("localhost", "127.0.0.1")
# Loopback URLs in .env that name the web app or the API and so follow their port.
FOLLOW_WEB = (
    "APP_BASE_URL",
    "PUBLIC_BASE_URL",
    "VERIFY_BASE_URL",
    "SOS_PUBLIC_BASE_URL",
    "SOS_VERIFY_BASE_URL",
    "SOS_EMAIL_APP_URL",
)
FOLLOW_API = ("SOS_CONTROL_PLANE_URL",)

# The names people's accounts belong to (core.users.idp_issuer), not addresses anybody opens. Fixed,
# whatever the ports are: a school's people must still be themselves after a port moved.
LOCAL_ISSUERS = {
    "SOS_AUTH_STAFF_ISSUER": "http://localhost:3000/auth/staff",
    "SOS_AUTH_OPERATOR_ISSUER": "http://localhost:3000/auth/operator",
}


def local_issuers(env: Mapping[str, str]) -> dict[str, str]:
    """The two issuers, unless ``.env`` or the shell names others."""
    return {name: env.get(name) or default for name, default in LOCAL_ISSUERS.items()}


def local_mfa_default(env: dict[str, str]) -> None:
    """``SOS_AUTH_LOCAL_MFA=assumed`` for the local processes when nothing says otherwise: a right
    password then counts as two-step sign-in. Only with ``SOS_ENV=local``; the API itself refuses
    the value outside local and ci."""
    if env.get("SOS_ENV") == "local" and not (env.get("SOS_AUTH_LOCAL_MFA") or "").strip():
        env["SOS_AUTH_LOCAL_MFA"] = "assumed"


def with_port(url: str, port: int) -> str:
    """``url`` with its port replaced, if it is an http(s) URL on a loopback host; else as is."""
    m = re.match(r"^(https?://)(localhost|127\.0\.0\.1)(?::\d+)?(/.*)?$", url.strip())
    if m is None:
        return url
    return f"{m.group(1)}{m.group(2)}:{port}{m.group(3) or ''}"


def local_urls(ports: dict[str, int]) -> dict[str, str]:
    """Every URL make dev-host builds from the two ports (the pure part of host_env)."""
    return {
        "API_INTERNAL_URL": f"http://127.0.0.1:{ports['api']}",
        "APP_BASE_URL": f"http://localhost:{ports['web']}",
    }


def host_env(dotenv: dict[str, str]) -> dict[str, str]:
    """``.env`` plus the URLs docker-compose.yml builds for the containers, pointed at this machine.

    Server-to-server URLs use ``127.0.0.1``: the containers publish on IPv4 loopback only, and on
    Windows a Python/libpq connection to ``localhost`` tries ``::1`` first and waits about two
    seconds for the refusal, which pushed BFF-to-API calls past their 5-second timeout. URLs a
    browser sees (presigned file URLs, FILES_ORIGIN) keep ``localhost``.
    """
    env = {**os.environ, **dotenv}
    ports = store_ports(env)
    pg, valkey, s3 = ports["Postgres"], ports["Valkey"], ports["SeaweedFS S3"]
    app = app_ports(env)
    urls = local_urls(app)
    # A non-loopback APP_BASE_URL set on purpose is kept; a loopback one follows SOS_WEB_PORT.
    urls["APP_BASE_URL"] = with_port(env.get("APP_BASE_URL") or urls["APP_BASE_URL"], app["web"])
    for names, port in (
        (FOLLOW_WEB, app["web"]),
        (FOLLOW_API, app["api"]),
    ):
        for name in names:
            if env.get(name):
                env[name] = with_port(env[name], port)

    def db(role: str, password_key: str, default: str | None = None) -> str:
        password = dotenv.get(password_key) or default or dotenv[password_key]
        return f"postgresql+psycopg://{role}:{password}@127.0.0.1:{pg}/schoolos"

    env.update(
        {
            "SOS_DATABASE_URL": db("sos_app", "SOS_DB_APP_PASSWORD"),
            "SOS_PLATFORM_DATABASE_URL": db("sos_platform", "SOS_DB_PLATFORM_PASSWORD"),
            "SOS_MIGRATOR_DATABASE_URL": db("sos_migrator", "SOS_DB_MIGRATOR_PASSWORD"),
            "SOS_AUTH_DATABASE_URL": db("sos_auth", "SOS_DB_AUTH_PASSWORD", AUTH_DB_DEFAULT),
            "SOS_REDIS_URL": f"redis://127.0.0.1:{valkey}/0",
            "SOS_S3_ENDPOINT_URL": f"http://127.0.0.1:{s3}",
            "SOS_S3_PRESIGN_ENDPOINT_URL": f"http://localhost:{s3}",
            **urls,
            **local_issuers(env),
            "REDIS_URL": f"redis://127.0.0.1:{valkey}/1",
            # Browser uploads go straight to presigned SeaweedFS URLs; next dev accepts this
            # plain-http loopback origin in img-src/connect-src (production is https-only).
            "FILES_ORIGIN": f"http://localhost:{s3}",
            "PYTHONUNBUFFERED": "1",
            # The pumps read the children's pipes as UTF-8. Without this, Python on Windows
            # writes a pipe in the ANSI code page (cp1252), and a log line with a character it
            # cannot encode (Playwright's box-drawing error text) became "--- Logging error
            # --- UnicodeEncodeError" in the worker and the real error was lost.
            "PYTHONIOENCODING": "utf-8",
        }
    )
    return env


# An .env written before ADR-0080 has no SOS_DB_AUTH_PASSWORD; infra/docker/db-init.sh and
# docker-compose.yml fall back to the same dev-only value.
AUTH_DB_DEFAULT = "dev-only-auth"

# The password of every made-up person; app/identity/synthetic.py has the same default.
DEMO_PASSWORD = "green-mango-tree"  # noqa: S105 - made-up people on this machine only
OUTBOX = Path(".data") / "e-mails"


def local_email_default(env: dict[str, str]) -> Path | None:
    """The app processes write their e-mails to files when nothing says otherwise (FR-DEMO-049).

    Only with ``SOS_ENV=local`` and no provider (or the local ``fake`` one) in ``.env``: an explicit
    ``off`` or ``ses`` wins. Returns the folder. The seeders run without it, so a seeded school does
    not write an invitation per person."""
    if env.get("SOS_ENV") != "local":
        return None
    if (env.get("SOS_EMAIL_PROVIDER") or "").strip().lower() not in ("", "fake"):
        return None
    folder = Path(env.get("SOS_EMAIL_OUTBOX_DIR") or ROOT / OUTBOX)
    env["SOS_EMAIL_PROVIDER"] = "fake"
    env["SOS_EMAIL_OUTBOX_DIR"] = str(folder)
    env["SOS_EMAIL_FROM"] = env.get("SOS_EMAIL_FROM") or "SchoolOS (local) <no-reply@localhost>"
    env["SOS_EMAIL_APP_URL"] = env.get("SOS_EMAIL_APP_URL") or env["APP_BASE_URL"]
    return folder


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


KEEP_VAR = "SOS_DEV_KEEP_CONTAINERS"
KEEP_FLAG = "--keep-containers"
KEEP_TRIES = 10


def keeps_containers(env: Mapping[str, str]) -> bool:
    return (env.get(KEEP_VAR) or "").strip().lower() in ("1", "true", "yes")


def running_backing(env: dict[str, str]) -> bool:
    """``--keep-containers``: every store answers on its port, whoever started it. Nothing is
    started, made again or downloaded; a stopped one is named with the command that starts it."""
    ports = store_ports(env)
    for attempt in range(KEEP_TRIES):  # a busy computer answers late
        missing = [name for name, port in ports.items() if not listening(port)]
        if not missing:
            return True
        if attempt + 1 < KEEP_TRIES:
            time.sleep(1)
    where = ", ".join(f"{name} :{ports[name]}" for name in missing)
    print(paint(f"  not running: {where}", "1;31"))
    stopped = [name for store in missing if (name := container_of(STORE_SERVICES[store], env))]
    if stopped:
        print(paint(f"  Run `docker start {' '.join(stopped)}`, " + AGAIN + ".", "1;31"))
    else:
        print(
            paint(
                "  There is no stopped container to start. If Docker has just started, wait a "
                f"minute, {AGAIN}. Otherwise run make dev-host once without {KEEP_FLAG} and "
                f"without {KEEP_VAR} (it downloads what is missing).",
                "1;31",
            )
        )
    return False


STOPPED = ("--filter", "status=exited", "--filter", "status=created")


def _docker_names(filters: list[str], env: Mapping[str, str]) -> list[str]:
    command = ["docker", "ps", *filters, "--format", "{{.Names}}"]
    done = subprocess.run(command, env=dict(env), capture_output=True, text=True, check=False)
    return done.stdout.split()


def container_of(service: str, env: Mapping[str, str]) -> str | None:
    """This project's stopped container of a compose service."""
    labels = ("project=schoolos", f"service={service}")
    found = _docker_names(
        [
            "-a",
            *STOPPED,
            *(x for label in labels for x in ("--filter", f"label=com.docker.compose.{label}")),
        ],
        env,
    )
    return found[0] if found else None


def bootstrap_kept(env: dict[str, str]) -> tuple[list[str], str] | None:
    """How to run bootstrap.sql in the database container that is already there: the command and
    what goes into its stdin. The files come from this checkout, not from the container, whose
    mounts may be of an older version. Passwords travel by name (``docker exec -e NAME``), never in
    the command."""
    found = _docker_names(["--filter", f"publish={store_ports(env)['Postgres']}"], env)
    if not found:
        return None
    script = (ROOT / "infra" / "docker" / "db-init.sh").read_text(encoding="utf-8")
    names = [f"SOS_DB_{role}_PASSWORD" for role in ("APP", "MIGRATOR", "PLATFORM", "READONLY")]
    if env.get("SOS_DB_AUTH_PASSWORD"):
        names.append("SOS_DB_AUTH_PASSWORD")
    passed = [x for name in names for x in ("-e", name)]
    command = ["docker", "exec", "-i", *passed, "-e", "SOS_BOOTSTRAP_SQL=-", found[0]]
    sql = (ROOT / "infra" / "db" / "bootstrap.sql").read_text(encoding="utf-8")
    return [*command, "bash", "-c", script], sql


def roles_step(env: dict[str, str]) -> bool:
    label = "database roles (bootstrap.sql)"
    if not keeps_containers(env):
        return step(label, BOOTSTRAP, env)
    kept = bootstrap_kept(env)
    if kept is None:
        port = store_ports(env)["Postgres"]
        print(paint(f"  no running container publishes the database port {port}", "1;31"))
        return False
    return step(label, kept[0], env, stdin=kept[1])


def start_backing(env: dict[str, str]) -> bool:
    """The stores answer on their ports: the containers that run (``--keep-containers``), or
    ``docker compose up``."""
    if shutil.which("docker") is None:
        print(paint(DOCKER_MISSING, "1;31"))
        return False
    if not docker_running(env):
        print(paint(DOCKER_STOPPED, "1;31"))
        return False
    return running_backing(env) if keeps_containers(env) else compose_up(env)


def compose_up(env: dict[str, str]) -> bool:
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
        "backing services (db, valkey, s3)",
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


STORE_EXAMPLES = {"SOS_DB_PORT": 5434, "SOS_VALKEY_PORT": 6381, "SOS_S3_PORT": 8334}


def store_hints(env: dict[str, str], ours: set[int]) -> list[str]:
    """One "set X in .env" line per busy backing-service port that a setting can move."""
    lines = []
    for name, port in store_ports(env).items():
        var = STORE_VARS[name]
        if port in ours or not listening(port):
            continue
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


WEB_HINT = "  The web app's packages are out of date: run `npm ci` in this folder, " + AGAIN + "."


def web_packages_current(root: Path = ROOT) -> bool:
    """``node_modules`` holds the versions of package-lock.json (a pull can change them, and
    ``next dev`` then stops with a page of "Cannot find module"; FR-QA5-077). npm keeps what it
    installed in ``node_modules/.package-lock.json``."""
    try:
        wanted = json.loads((root / "package-lock.json").read_text(encoding="utf-8"))["packages"]
        hidden = root / "node_modules" / ".package-lock.json"
        here = json.loads(hidden.read_text(encoding="utf-8"))["packages"]
    except (OSError, ValueError, KeyError):
        return False
    return all(
        here.get(name, {}).get("version") == package.get("version")
        for name, package in wanted.items()
        if name.startswith("node_modules/")
        and not package.get("link")
        # A package for another operating system is never installed here.
        and not (package.get("optional") and name not in here)
    )


def prepare(env: dict[str, str], *, seed: bool, people: bool = False) -> bool:
    if not step("python packages", [PY, "-c", IMPORTS], env):
        print(paint(SYNC_HINT, "1;31"))
        return False
    ok = (
        step("buckets", [PY, "-c", BUCKETS], env)
        and roles_step(env)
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
    if ok and people:
        command = [PY, "-m", "app.devtools.sign_ins"]
        ok = step("sign-in accounts of the made-up people", command, env, API_DIR)
    return ok


# --- signing in --------------------------------------------------------------------------


def sign_in_url(web_port: int = 3000) -> str:
    return f"http://localhost:{web_port}/sign-in"


def operator_sign_in_url(web_port: int = 3000) -> str:
    return f"http://localhost:{web_port}/platform/sign-in"


PEOPLE = (
    ("Demo school", "owner.demo, principal.demo, office.demo, accounts.demo, exams.demo"),
    ("", "teacher6a.demo (class teacher of VI-A), subject1.demo"),
    ("Synthetic schools", "the same names with synth-a, synth-b or synth-c: owner.synth-a"),
)
OPERATORS = "operator.owner@example.invalid (also .support, .billing, .engineer, .viewer)"


def print_sign_in(env: dict[str, str]) -> None:
    """Where to sign in, as whom and with which password (made-up people only; FR-DEMO-046)."""
    web = app_ports(env)["web"]
    print(f"  Sign in: {sign_in_url(web)}")
    for who, names in PEOPLE:
        print(f"    {who:<18} {names}")
    print(f"  Operators: {operator_sign_in_url(web)}")
    print(f"    {'':<18} {OPERATORS}")
    given = env.get("SOS_DEMO_PASSWORD")
    print(f"  Password of all of them: {given or DEMO_PASSWORD}")


# --- one copy at a time (FR-QA5-076) ------------------------------------------------------

RUNNING = Path(".data") / "dev-host.lock"
WEB_LOCK = Path("apps") / "web" / ".next" / "dev" / "lock"  # written by `next dev`


def only_copy(path: Path | None = None) -> IO[str] | None:
    """Hold a lock for as long as this program lives; None when another copy holds it. The
    operating system lets go of it however that copy ended, so it is never left behind."""
    path = path or ROOT / RUNNING
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = path.open("a+", encoding="utf-8")
    try:
        if sys.platform == "win32":
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    return handle


def already_running() -> str:
    saved = read_env_file(ROOT / ".env") if (ROOT / ".env").exists() else {}
    port = (saved.get("SOS_WEB_PORT") or "").strip() or PORT_VARS["web"][1]
    return (
        "  SchoolOS is already running from this folder, in another window: use it at "
        f"http://localhost:{port}, or press Ctrl-C there, {AGAIN}."
    )


def _node_reads(path: Path) -> str:
    """Windows: while ``next dev`` runs, only a program that lets it delete the file may open it.
    Node does; Python's ``open`` is refused."""
    node = shutil.which("node")
    if node is None or not path.exists():
        return ""
    command = [node, "-p", "require('fs').readFileSync(process.argv[1], 'utf8')", str(path)]
    return subprocess.run(command, capture_output=True, text=True, check=False).stdout


def left_behind(path: Path | None = None) -> str | None:
    """A web app of this folder that still runs although nothing looks after it: a second one would
    stop at once, after the api had already moved to another port. Says how to end it."""
    path = path or ROOT / WEB_LOCK
    try:
        said = json.loads(path.read_text(encoding="utf-8") if not WINDOWS else _node_reads(path))
        pid, port = int(said["pid"]), int(said["port"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not listening(port):
        return None
    end = f"taskkill /PID {pid} /T /F" if WINDOWS else f"kill {pid}"
    return (
        f"  The web app of an earlier start still runs on port {port}: close its window, or run "
        f"`{end}`, {AGAIN}."
    )


def end_together() -> None:
    """Windows: whatever ends this program (Ctrl-C, a closed window, a crash) ends the services too.

    ``uvicorn --reload`` and ``next dev`` start processes of their own; ending only the parent left
    those on their ports, and the next start had to move to others. A job object with
    KILL_ON_JOB_CLOSE ends them all. Elsewhere the terminal's hang-up signal does this.
    """
    if sys.platform != "win32":
        return

    class Limits(ctypes.Structure):  # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
        _fields_ = (
            ("times", ctypes.c_int64 * 2),
            ("flags", ctypes.c_uint32),
            ("sets", ctypes.c_size_t * 2),
            ("active", ctypes.c_uint32),
            ("affinity", ctypes.c_size_t),
            ("priority", ctypes.c_uint32 * 2),
            ("io", ctypes.c_uint64 * 6),
            ("memory", ctypes.c_size_t * 4),
        )

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = ctypes.c_void_p
    kernel.GetCurrentProcess.restype = ctypes.c_void_p
    job = ctypes.c_void_p(kernel.CreateJobObjectW(None, None))
    limits = Limits(flags=0x2000)  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
    # Best effort: refused only inside some other program's job; stop() still runs on Ctrl-C.
    # The handle is never closed here: Windows closes it when this process ends.
    kernel.AssignProcessToJobObject(job, ctypes.c_void_p(kernel.GetCurrentProcess()))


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
            [node, *WEB_HERE_ONLY, next_bin, "dev", "--hostname", "localhost", "--port", str(web)],
            ROOT / "apps" / "web",
            f"http://localhost:{web}",
            "32",
        ),
    ]


# Without a host name `next dev` listens on every network this computer is in (a school's wifi),
# where anybody could sign in with the password printed below (FR-ACC-058). The host must be
# "localhost": with an address Next.js takes its own rewrites for another site. The flag makes that
# name 127.0.0.1, which listening() and the containers use, also where Windows would say ::1.
WEB_HERE_ONLY = ("--dns-result-order=ipv4first",)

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

SCAN = 200  # how far above the default a free port is looked for


@dataclass
class PortPlan:
    """The app ports to use, the .env lines to write, and what to tell the developer."""

    ports: dict[str, int]
    save: dict[str, str]
    notes: list[str]
    error: str | None = None


def auto_ports_on(env: Mapping[str, str]) -> bool:
    """``SOS_AUTO_PORTS=0`` keeps the refuse-with-a-hint behaviour; anything else picks."""
    return (env.get("SOS_AUTO_PORTS") or "1").strip() != "0"


def choose_ports(env: Mapping[str, str], *, busy: Callable[[int], bool]) -> PortPlan:
    """Pick the api and web ports (pure: the busy check is passed in).

    A saved (or exported) port that is free is used as is, so ports stay stable. An unset port whose
    default is busy, and a saved port that is busy now, get the next free port above the default,
    saved to .env. Never the other app port, Postgres, Valkey or S3. Raises PortError for a value
    that is not a port.
    """
    explicit = {
        key: _port(dict(env), var, default)
        for key, (var, default) in PORT_VARS.items()
        if (env.get(var) or "").strip()
    }
    stores = set(store_ports(dict(env)).values())
    plan = PortPlan(ports={}, save={}, notes=[])
    for key, (var, default) in PORT_VARS.items():
        others = {p for k, p in explicit.items() if k != key} | set(plan.ports.values())
        reserved = stores | others
        saved = explicit.get(key)
        current = saved if saved is not None else default
        if current not in reserved and not busy(current):
            plan.ports[key] = current
            continue
        why = "is one of the other ports" if current in reserved else "in use by another program"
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
        where = f" (saved {var})" if saved is not None else ""
        plan.notes.append(
            f"{key} :{current}{where} is taken ({why}); using {new} and saving {var}={new} in .env"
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


def apply_auto_ports(dotenv: dict[str, str]) -> bool:
    """Choose ports for this run, save the automatic ones in .env and say so. False = stop."""
    merged = {**os.environ, **dotenv}
    if not auto_ports_on(merged):
        return True
    plan = choose_ports(merged, busy=listening)
    for note in plan.notes:
        print(paint(f"  {note}", "33"))
    if plan.error:
        print(paint(f"  {plan.error}", "1;31"))
        return False
    save_env_lines(ROOT / ".env", plan.save)
    dotenv.update(plan.save)
    return True


def options(argv: list[str]) -> list[str]:
    """This script's own flags: what stands before ``--`` (the rest is the seeder's)."""
    return argv[: argv.index("--")] if "--" in argv else argv


def preflight(*, check_ports: bool = True) -> dict[str, str] | None:
    """``.env`` (created if missing), SOS_ENV=local, free app ports (picked automatically unless
    SOS_AUTO_PORTS=0); the children's env."""
    if not (ROOT / ".env").exists():
        shutil.copyfile(ROOT / ".env.example", ROOT / ".env")
        print("  created .env from .env.example")
    try:
        dotenv = read_env_file(ROOT / ".env")
        # The seed commands run beside make dev-host, which holds the app ports: leave them.
        if check_ports and not apply_auto_ports(dotenv):
            return None
        env = host_env(dotenv)
    except PortError as problem:
        print(paint(f"  {problem}: fix it in .env, then retry.", "1;31"))
        return None
    if env.get("SOS_ENV") not in ("local", "ci"):
        print(paint("  SOS_ENV in .env must be local (or ci): refusing to start.", "1;31"))
        return None
    if KEEP_FLAG in options(sys.argv):
        env[KEEP_VAR] = "1"
    local_mfa_default(env)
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


PORT_EXAMPLES = {"api": 8100, "web": 3100}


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
    same environment as ``make seed-synthetic``. The demo seeder refuses outside local/ci itself."""
    env = preflight(check_ports=False)
    if env is None:
        return 2
    if not start_backing(env) or not prepare(env, seed=False):
        print(paint(SETUP_STOPPED, "1;31"))
        return 2
    command = [PY, "-m", "app.devtools.seed_demo", *seed_args(argv)]
    if not step("demo school", command, env, API_DIR):
        return 1
    print("  Demo school ready (docs/guides/demo-school.md).")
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


PDF_VAR = "SOS_PDF_BROWSER"
SHELL_NAMES = ("chrome-headless-shell.exe", "headless_shell.exe", "chrome-headless-shell")
INSTALLED_BROWSERS = (
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/usr/bin/google-chrome",
    "/usr/bin/chromium",
)


def other_pdf_browser(
    playwright: Path, installed: tuple[str, ...] = INSTALLED_BROWSERS
) -> Path | None:
    """A browser on this computer that prints as well (FR-QA5-085): the newest headless shell of
    another Playwright (the web tests install one), else Edge or Chrome."""

    def revision(folder: Path) -> int:
        number = folder.name.rpartition("-")[2]
        return int(number) if number.isdigit() else 0

    for build in sorted(playwright.glob("chromium_headless_shell-*"), key=revision, reverse=True):
        for name in SHELL_NAMES:
            for found in build.glob(f"*/{name}"):
                return found
    return next((Path(path) for path in installed if Path(path).is_file()), None)


def check_pdf_browser(env: dict[str, str]) -> bool:
    """Find another browser, or warn (never stop, never download), when Playwright's own build that
    prints PDFs is missing (FR-DEMO-042, FR-QA5-085)."""
    if (env.get(PDF_VAR) or "").strip():
        return True
    done = subprocess.run(
        [PY, "-c", PDF_BROWSER], cwd=API_DIR, env=env, capture_output=True, text=True, check=False
    )
    if done.returncode == 0 and not pdf_browser_missing(done.stdout):
        return True
    wanted = Path(done.stdout.strip() or ".")  # .../ms-playwright/chromium-<rev>/<os>/chrome.exe
    other = other_pdf_browser(wanted.parent.parent.parent) if done.returncode == 0 else None
    if other is not None:
        env[PDF_VAR] = str(other)
        print(f"  PDFs are printed with {other}")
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


def api_answers(port: int) -> bool:
    """The API itself answers: with ``--reload`` its port is open long before."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=2) as answer:
            return bool(answer.status == 200)
    except (OSError, http.client.HTTPException):
        return False


def announce(env: dict[str, str], outbox: Path | None) -> None:
    """Once the API and the web app answer: the addresses, the names and the password. Earlier, the
    first sign-in would only meet "not available right now"."""
    ports = app_ports(env)
    while not (api_answers(ports["api"]) and listening(ports["web"])):
        time.sleep(0.5)
    with _lock:
        print(paint("  " + "-" * 70, "2"))
        print_sign_in(env)
        print("  The demo school is there after make demo-reset (docs/guides/demo-school.md).")
        if outbox is not None:
            print(f"  E-mails are not sent: each one is a text file in {outbox}")
        print(paint("  Ctrl-C stops everything; `make dev-stop` stops the containers.", "2"))
        print(paint("  " + "-" * 70, "2"), flush=True)


def main() -> int:
    if "--seed-only" in sys.argv:
        return seed_only(sys.argv)
    if "--demo-only" in sys.argv:
        return demo_only(sys.argv)
    raw = "--raw" in sys.argv
    seed = "--no-seed" not in sys.argv
    if isinstance(sys.stdout, io.TextIOWrapper):
        # UTF-8 whatever the console code page (cp1252 cannot print Next's banner), and a
        # character the terminal cannot show becomes "?" instead of killing a reader thread.
        sys.stdout.reconfigure(line_buffering=True, encoding="utf-8", errors="replace")
    held = only_copy()  # kept until this program ends
    problem = (
        already_running()
        if held is None
        else left_behind() or (not web_packages_current() and WEB_HINT)
    )
    if problem:
        print(paint(problem, "1;31"))
        return 2
    end_together()
    env = preflight()
    if env is None:
        return 2
    print(paint("SchoolOS dev (host processes)", "1"))
    if not start_backing(env) or not prepare(env, seed=seed, people=True):
        print(paint(SETUP_STOPPED, "1;31"))
        return 2
    check_pdf_browser(env)
    outbox = local_email_default(env)
    schedule_dir = Path(tempfile.mkdtemp(prefix="schoolos-beat-"))
    procs: Running = []
    try:
        procs = launch(env, schedule_dir / "celerybeat-schedule", raw=raw)
        print(paint("  Starting. Who signs in, and where, is printed when it is ready.", "2"))
        threading.Thread(target=announce, args=(env, outbox), daemon=True).start()
        supervise(procs)
    finally:
        stop(procs)
        shutil.rmtree(schedule_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
