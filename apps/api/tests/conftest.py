"""Shared test fixtures: a real PostgreSQL 16 + pgvector database with the production role model.

Database lifecycle (session scope):
1. Start ``pgvector/pgvector:0.8.7-pg16-bookworm`` via testcontainers, or reuse the admin URL in
   ``SOS_TEST_ADMIN_DATABASE_URL`` (psql must then be on PATH).
2. Run ``infra/db/bootstrap.sql`` as the admin (roles, schemas, extensions, grants).
3. ``alembic upgrade head`` as ``sos_migrator``.
Tests then connect as ``sos_app`` / ``sos_platform`` exactly like production. Nothing is skipped
when Docker is missing: DB tests fail loudly instead (never weaken tests).
"""

from __future__ import annotations

import contextlib
import importlib.util
import os
import shutil
import subprocess
import threading
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from pydantic import SecretStr
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url

from app.core import db as core_db
from app.core import ratelimit
from app.core.config import get_settings

# ``SOS_TEST_CLOCK=<ISO moment>``: run on another day (tests/clock.py; ``make test-clock``). Here,
# before any test module works out its "today".
TEST_CLOCK = os.environ.get("SOS_TEST_CLOCK", "")
CLOCK_SHIFT = 0
if TEST_CLOCK:
    _spec = importlib.util.spec_from_file_location(
        "sos_test_clock", Path(__file__).with_name("clock.py")
    )
    assert _spec is not None
    assert _spec.loader is not None
    clock = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(clock)
    CLOCK_SHIFT = clock.seconds_to(TEST_CLOCK)
    clock.move_python(CLOCK_SHIFT)

# Synthetic supplier identity so tests that build staging/prod Settings pass the invoice guard
# (FR-PLT-016). Tests of the guard itself pass the dev placeholders explicitly.
os.environ.setdefault("SOS_BILLING_SUPPLIER_LEGAL_NAME", "Synthetic Test Supplier Private Limited")
os.environ.setdefault("SOS_BILLING_SUPPLIER_GSTIN", "37ABCDE1234F1Z5")
# Importing app.core.ratelimit above already built and cached Settings (its module-level
# get_logger() calls get_settings()), so without this the supplier identity set here was only
# seen after some other test happened to clear the cache (tests/devtools/test_seed_synthetic.py):
# test_invoice_pdf.py::test_FR_PLT_017_issued_* failed when run alone.
get_settings.cache_clear()

REPO_ROOT = Path(__file__).resolve().parents[3]
BOOTSTRAP_SQL = REPO_ROOT / "infra" / "db" / "bootstrap.sql"
ALEMBIC_INI = REPO_ROOT / "apps" / "api" / "alembic.ini"
PG_IMAGE = "pgvector/pgvector:0.8.7-pg16-bookworm"
DB_NAME = "schoolos"
# TestDatabase.create_at_head(): a database bootstrapped and migrated to head once per process.
HEAD_TEMPLATE = "schoolos_head_template"
_HEAD_TEMPLATE_LOCK = threading.Lock()
_HEAD_TEMPLATE_READY: list[bool] = []

PASSWORDS = {
    "app_password": "test-app-pw",
    "migrator_password": "test-migrator-pw",
    "platform_password": "test-platform-pw",
    "readonly_password": "test-readonly-pw",
    "auth_password": "test-auth-pw",
}


@dataclass(frozen=True)
class TestDatabase:
    admin_url: str
    host: str
    port: int
    container_id: str | None = None

    def url_for(self, role: str, password: str, dbname: str = DB_NAME) -> str:
        return f"postgresql+psycopg://{role}:{password}@{self.host}:{self.port}/{dbname}"

    def create_fresh(self, dbname: str) -> str:
        """Create and bootstrap an empty database; return its migrator URL (not migrated)."""
        engine = create_engine(self.admin_url, isolation_level="AUTOCOMMIT")
        with engine.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{dbname}" WITH (FORCE)'))
            conn.execute(text(f'CREATE DATABASE "{dbname}"'))
        engine.dispose()
        if self.container_id:
            run_bootstrap_in_container(self.container_id, dbname)
        else:
            admin = make_url(self.admin_url).set(database=dbname)
            run_bootstrap_with_local_psql(admin.render_as_string(hide_password=False))
        return self.url_for("sos_migrator", PASSWORDS["migrator_password"], dbname)

    def create_at_head(self, dbname: str) -> str:
        """``create_fresh(dbname)`` followed by ``alembic upgrade head``, in about a second.

        The first call per process bootstraps and migrates a template database
        (``HEAD_TEMPLATE``); every call then clones it with ``CREATE DATABASE ... TEMPLATE``.
        The clone is a file-level copy of the same database: every schema, table, policy,
        grant and default privilege made by bootstrap.sql and the migrations, and the alembic
        version row. Roles and their settings are cluster-wide, so they are shared anyway.
        Migration tests that start from head use this instead of running every migration again
        (about 20 s each); tests/migrations/test_migrations.py still runs the full upgrade.
        ``SOS_TEST_NO_DB_TEMPLATE=1`` runs the full upgrade every time instead (to compare)."""
        if os.environ.get("SOS_TEST_NO_DB_TEMPLATE") == "1":
            url = self.create_fresh(dbname)
            upgrade_head(url)
            return url
        with _HEAD_TEMPLATE_LOCK:
            if not _HEAD_TEMPLATE_READY:
                upgrade_head(self.create_fresh(HEAD_TEMPLATE))
                _HEAD_TEMPLATE_READY.append(True)
            engine = create_engine(self.admin_url, isolation_level="AUTOCOMMIT")
            try:
                with engine.connect() as conn:
                    conn.execute(text(f'DROP DATABASE IF EXISTS "{dbname}" WITH (FORCE)'))
                    # A template must have no other sessions (alembic's engine may linger).
                    conn.execute(
                        text(
                            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                            "WHERE datname = :t AND pid <> pg_backend_pid()"
                        ),
                        {"t": HEAD_TEMPLATE},
                    )
                    conn.execute(text(f'CREATE DATABASE "{dbname}" TEMPLATE "{HEAD_TEMPLATE}"'))
            finally:
                engine.dispose()
        return self.url_for("sos_migrator", PASSWORDS["migrator_password"], dbname)

    @property
    def app_url(self) -> str:
        return self.url_for("sos_app", PASSWORDS["app_password"])

    @property
    def platform_url(self) -> str:
        return self.url_for("sos_platform", PASSWORDS["platform_password"])

    @property
    def auth_url(self) -> str:
        return self.url_for("sos_auth", PASSWORDS["auth_password"])

    @property
    def migrator_url(self) -> str:
        return self.url_for("sos_migrator", PASSWORDS["migrator_password"])

    @property
    def readonly_url(self) -> str:
        return self.url_for("sos_readonly", PASSWORDS["readonly_password"])


def _psql_args() -> list[str]:
    args = ["psql", "-v", "ON_ERROR_STOP=1", "-q"]
    for key, value in PASSWORDS.items():
        args += ["-v", f"{key}={value}"]
    return args


def run_bootstrap_in_container(container_id: str, dbname: str = DB_NAME) -> None:
    sql = BOOTSTRAP_SQL.read_text(encoding="utf-8")
    subprocess.run(
        ["docker", "exec", "-i", container_id, *_psql_args(), "-U", "postgres", "-d", dbname],
        input=sql.encode(),
        check=True,
        capture_output=True,
    )


def run_bootstrap_with_local_psql(admin_url: str) -> None:
    if shutil.which("psql") is None:
        raise RuntimeError("SOS_TEST_ADMIN_DATABASE_URL requires psql on PATH")
    url = make_url(admin_url).set(drivername="postgresql")
    subprocess.run(
        [*_psql_args(), url.render_as_string(hide_password=False), "-f", str(BOOTSTRAP_SQL)],
        check=True,
        capture_output=True,
    )


def alembic_config(migrator_url: str) -> Config:
    cfg = Config(str(ALEMBIC_INI))
    cfg.attributes["url"] = migrator_url
    return cfg


def upgrade_head(migrator_url: str) -> None:
    command.upgrade(alembic_config(migrator_url), "head")


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """On another day the S3 container still lives today and refuses our signatures: its own tests
    (and only those) have nothing to say about dates."""
    if not TEST_CLOCK:
        return
    for item in items:
        if item.path.name == "test_storage_s3.py":
            item.add_marker(pytest.mark.skip(reason="the S3 container's clock is not moved"))


def pytest_report_header() -> list[str]:
    return [f"test clock: {TEST_CLOCK}"] if TEST_CLOCK else []


@pytest.fixture(scope="session")
def test_database() -> Iterator[TestDatabase]:
    external = os.environ.get("SOS_TEST_ADMIN_DATABASE_URL")
    if external and TEST_CLOCK:
        raise RuntimeError("SOS_TEST_CLOCK needs the test container: its own database moves too")
    if external:
        url = make_url(external)
        db = TestDatabase(external, url.host or "localhost", url.port or 5432)
        run_bootstrap_with_local_psql(external)
        upgrade_head(db.migrator_url)
        core_db.set_engine("auth", create_engine(db.auth_url, future=True, pool_size=5))
        yield db
        return

    from testcontainers.community.postgres import PostgresContainer

    container = PostgresContainer(
        PG_IMAGE, username="postgres", password="test-admin-pw", dbname=DB_NAME, driver="psycopg"
    )
    if TEST_CLOCK:
        clock.move_container(container, CLOCK_SHIFT)
    with container:
        host = container.get_container_host_ip()
        port = int(container.get_exposed_port(5432))
        admin_url = f"postgresql+psycopg://postgres:test-admin-pw@{host}:{port}/{DB_NAME}"
        run_bootstrap_in_container(container.get_wrapped_container().id)
        db = TestDatabase(admin_url, host, port, container.get_wrapped_container().id)
        upgrade_head(db.migrator_url)
        # The seeders make sign-in accounts (ADR-0080): also for a test that seeds a database of
        # its own with the app and platform roles only, they go into this one.
        core_db.set_engine("auth", create_engine(db.auth_url, future=True, pool_size=5))
        yield db


@pytest.fixture(scope="session")
def admin_engine(test_database: TestDatabase) -> Iterator[Engine]:
    """Superuser engine: ONLY for test setup/teardown and tamper simulations."""
    engine = create_engine(test_database.admin_url, future=True)
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def auth_engine(test_database: TestDatabase) -> Iterator[Engine]:
    """Role ``sos_auth``: schema ``auth`` only (ADR-0080)."""
    engine = create_engine(test_database.auth_url, future=True, pool_size=5, max_overflow=20)
    core_db.set_engine("auth", engine)
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def app_engine(test_database: TestDatabase, auth_engine: Engine) -> Iterator[Engine]:
    del auth_engine  # a person's sign-in account may be touched wherever the app's role is used
    engine = create_engine(test_database.app_url, future=True, pool_size=5)
    core_db.set_engine("app", engine)
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def platform_engine(test_database: TestDatabase) -> Iterator[Engine]:
    engine = create_engine(test_database.platform_url, future=True, pool_size=2)
    core_db.set_engine("platform", engine)
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def readonly_engine(test_database: TestDatabase) -> Iterator[Engine]:
    # sos_readonly has idle_session_timeout = 30min (infra/db/bootstrap.sql): in a full run that
    # lasts longer, the server closes the pooled connection, so check it before reuse.
    engine = create_engine(test_database.readonly_url, future=True, pool_size=2, pool_pre_ping=True)
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def make_alembic_config() -> type[Config] | object:
    return alembic_config


MESSAGING_TEST_SETTINGS = {
    "messaging_enabled": True,
    "messaging_manual_token_allowed": True,
    "meta_app_secret": SecretStr("synthetic-meta-app-secret-for-tests-only"),
}


@pytest.fixture(autouse=True, scope="session")
def _messaging_on() -> Iterator[None]:
    """R2-1C WhatsApp messaging (ADR-0043) on for the suite: shared tier, fake provider, the
    pilot manual-token mode and a synthetic Meta app secret. Patched for messaging only
    (``app.messaging.runtime``), so settings tests keep building their own environments; tests of
    the switch itself patch it off."""
    from app.messaging import runtime

    runtime.patch_for_tests(MESSAGING_TEST_SETTINGS)
    yield
    runtime.patch_for_tests(None)


PAYMENTS_TEST_SETTINGS = {
    "razorpay_manual_keys_allowed": True,
    "webhook_base_url": "https://app.example.test",
}


@pytest.fixture(autouse=True, scope="session")
def _payments_pilot_mode() -> Iterator[None]:
    """R2-2D online payments (ADR-0042): the fake provider (local/CI default), the pilot
    manual-keys connection and a synthetic webhook origin, patched for payments only
    (``app.fees.payments_runtime``); tests of the switches patch them themselves."""
    from app.fees import payments_runtime

    payments_runtime.patch_for_tests(PAYMENTS_TEST_SETTINGS)
    yield
    payments_runtime.patch_for_tests(None)


@pytest.fixture(autouse=True, scope="module")
def _runtime_patches_restored(request: pytest.FixtureRequest) -> Iterator[None]:
    """Each test module leaves the messaging and payments settings patches as it found them.

    A module that turned on, say, ``SOS_PUBLIC_BASE_URL`` for messaging and never switched it
    off made later modules pass or fail by file order (tests/messaging/sends_support.py did, up
    to wave T1). A leak is put right here, so the next module is unaffected, and reported as an
    error of the leaking module."""
    from app.fees import payments_runtime
    from app.messaging import runtime

    before = (runtime.current_patch(), payments_runtime.current_patch())
    yield
    after = (runtime.current_patch(), payments_runtime.current_patch())
    if after != before:
        runtime.patch_for_tests(before[0])
        payments_runtime.patch_for_tests(before[1])
        pytest.fail(
            f"{request.node.nodeid} left the messaging/payments settings patched: "
            f"{after} (expected {before}); restore them in the fixture that sets them",
            pytrace=False,
        )


@pytest.fixture(autouse=True)
def _full_rate_limit_budgets() -> None:
    """Every test starts with full rate-limit budgets, like a fresh minute. Limiting itself stays
    ON in tests (tests/core/test_ratelimit.py proves it); only the per-process counters of the
    previous test are forgotten, so suites that share one synthetic school do not add up."""
    limiter = ratelimit.get_rate_limiter()
    if isinstance(limiter.store, ratelimit.InMemoryRateLimitStore):
        limiter.store.reset()
    limiter.fallback.reset()


@pytest.fixture
def tenant_ids() -> tuple[uuid.UUID, uuid.UUID]:
    """Two fresh synthetic tenant IDs (A, B) for cross-tenant tests."""
    return uuid.uuid4(), uuid.uuid4()


@contextlib.contextmanager
def _coverage_paused() -> Iterator[None]:
    """Stop coverage tracing (``make test-api`` runs with ``--cov``) for a timed block.

    Branch tracing adds ~25% CPU time to tight Python loops, and more when the host is busy, so
    a CPU-time budget measured under ``--cov`` measures the tracer, not the code. The block's
    lines are covered by the functional tests; the budget itself is unchanged.
    """
    import coverage

    cov = coverage.Coverage.current()
    if cov is None:
        yield
        return
    cov.stop()
    try:
        yield
    finally:
        cov.start()


@pytest.fixture
def coverage_paused() -> Callable[[], contextlib.AbstractContextManager[None]]:
    """Context manager factory for timing tests: ``with coverage_paused(): ...``."""
    return _coverage_paused


def execute_admin(engine: Engine, sql: str) -> None:
    with engine.begin() as conn:
        conn.execute(text(sql))


@pytest.fixture
def telugu_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """Switch Telugu back on for one test (ADR-0036: ``SOS_TELUGU_ENABLED``, default off).

    The Telugu paths stay dormant, not deleted, so they keep their tests: a test that asserts
    Telugu output asks for this fixture. Every module reads the switch through
    ``app.core.languages``, so patching the settings that module sees is enough
    (``get_settings()`` itself is cached and shared).
    """
    from app.core import config, languages

    def settings_with_telugu() -> config.Settings:
        return config.get_settings().model_copy(update={"telugu_enabled": True})

    monkeypatch.setattr(languages, "get_settings", settings_with_telugu)
