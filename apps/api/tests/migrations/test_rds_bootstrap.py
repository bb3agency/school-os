"""``infra/db/bootstrap.sql`` and every migration on a brand-new database whose admin is **not** a
superuser, as on Amazon RDS (FR-INF-001, NFR-AVL-002, ADR-0013; wave P1).

Everywhere else (compose, the other tests, dedicated hosts) the admin is ``postgres``, a superuser.
The RDS master user is not: it may create roles, and ``rds_superuser`` lets it install ``vector``,
but PostgreSQL refuses ``ALTER ROLE ... NOSUPERUSER`` from it. This database has such an admin.
"""

from __future__ import annotations

import subprocess
from collections.abc import Iterator

import pytest
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, text
from tests.conftest import (
    BOOTSTRAP_SQL,
    DB_NAME,
    PASSWORDS,
    PG_IMAGE,
    _psql_args,
    alembic_config,
    upgrade_head,
)

MASTER = "rds_like_master"


def _psql(
    container_id: str, user: str, dbname: str, sql: str
) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        ["docker", "exec", "-i", container_id, *_psql_args(), "-U", user, "-d", dbname],
        input=sql.encode(),
        check=False,
        capture_output=True,
    )


@pytest.fixture(scope="module")
def rds_like() -> Iterator[tuple[str, str]]:
    """``(container id, migrator URL)`` of a fresh cluster with a non-superuser admin."""
    from testcontainers.community.postgres import PostgresContainer

    container = PostgresContainer(
        PG_IMAGE, username="postgres", password="test-admin-pw", dbname="postgres", driver="psycopg"
    )
    with container:
        cid = container.get_wrapped_container().id
        assert cid is not None
        for dbname, sql in (
            ("postgres", f"CREATE ROLE {MASTER} LOGIN CREATEROLE CREATEDB;"),
            ("postgres", f"CREATE DATABASE {DB_NAME} OWNER {MASTER};"),
            # rds_superuser may install it; here it is the one thing the admin cannot do.
            (DB_NAME, "CREATE EXTENSION vector;"),
        ):
            done = _psql(cid, "postgres", dbname, sql)
            assert done.returncode == 0, done.stderr.decode()
        host, port = container.get_container_host_ip(), container.get_exposed_port(5432)
        password = PASSWORDS["migrator_password"]
        yield cid, f"postgresql+psycopg://sos_migrator:{password}@{host}:{port}/{DB_NAME}"


def test_FR_INF_001_bootstrap_and_migrations_run_with_the_rds_master_user(
    rds_like: tuple[str, str],
) -> None:
    cid, migrator_url = rds_like
    sql = BOOTSTRAP_SQL.read_text(encoding="utf-8")
    for attempt in ("first run", "run again (password rotation)"):
        done = _psql(cid, MASTER, DB_NAME, sql)
        assert done.returncode == 0, f"{attempt}: {done.stderr.decode()}"
    upgrade_head(migrator_url)

    head = ScriptDirectory.from_config(alembic_config(migrator_url)).get_current_head()
    engine = create_engine(migrator_url)
    try:
        with engine.connect() as conn:
            conn.execute(text("SET ROLE sos_owner"))
            version = conn.execute(text("SELECT version_num FROM ops.alembic_version")).scalar()
            assert version == head
            bad = conn.execute(
                text(
                    "SELECT rolname FROM pg_roles WHERE starts_with(rolname, 'sos_') AND "
                    "(rolsuper OR rolbypassrls OR rolreplication OR rolcreaterole OR rolcreatedb)"
                )
            ).all()
            assert bad == []
    finally:
        engine.dispose()


def test_FR_INF_001_bootstrap_never_leaves_a_role_with_superuser_or_bypassrls(
    rds_like: tuple[str, str],
) -> None:
    """Invariant 1: such a role that pre-exists loses the attribute when the admin is a superuser;
    an RDS-like admin cannot take it away, so the script stops with an error."""
    cid, _ = rds_like
    sql = BOOTSTRAP_SQL.read_text(encoding="utf-8")
    assert _psql(cid, "postgres", DB_NAME, sql).returncode == 0
    assert _psql(cid, "postgres", DB_NAME, "ALTER ROLE sos_app BYPASSRLS;").returncode == 0
    refused = _psql(cid, MASTER, DB_NAME, sql)
    assert refused.returncode != 0
    assert b"permission denied to alter role" in refused.stderr
    fixed = _psql(cid, "postgres", DB_NAME, sql)
    assert fixed.returncode == 0, fixed.stderr.decode()
    left = _psql(
        cid,
        "postgres",
        DB_NAME,
        "SELECT 'bypass=' || rolbypassrls FROM pg_roles WHERE rolname = 'sos_app';",
    )
    assert b"bypass=false" in left.stdout
