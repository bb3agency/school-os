"""Schema ``auth`` is reached by ``sos_auth`` alone, and reaches nothing else (ADR-0080 decision 3;
FR-ACC-001; SEC-056). Read from the catalog and tried."""

from __future__ import annotations

import ast
import sys
import uuid
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import DBAPIError, ProgrammingError

import app
from app.core.db import auth_session
from app.core.model_base import Base
from app.identity import accounts, auth_models
from app.identity.accounts import SYSTEM

pytestmark = pytest.mark.db
A = sys.modules["sos_test_auth_support"]
TABLES = {
    "accounts", "credentials", "authenticators", "recovery_codes", "sessions", "tickets", "links",
    "support_sessions", "events",
}  # fmt: skip
OTHERS = (
    "sos_app", "sos_platform", "sos_readonly", "sos_purger", "sos_definer", "sos_migrator",
)  # fmt: skip
PRIVILEGES = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")


def test_SEC_056_no_other_role_has_any_privilege_on_schema_auth(admin_engine: Engine) -> None:
    with admin_engine.connect() as c:
        tables: list[str] = list(
            c.execute(
                text(
                    "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace"
                    " WHERE n.nspname = 'auth' AND c.relkind IN ('r', 'p', 'v', 'm')"
                )
            ).scalars()
        )
        assert set(tables) == TABLES
        for role in OTHERS:
            usage: bool = c.execute(
                text("SELECT has_schema_privilege(:r, 'auth', 'USAGE, CREATE')"), {"r": role}
            ).scalar_one()
            assert not usage, role
            member: bool = c.execute(
                text("SELECT pg_has_role(:r, 'sos_auth', 'MEMBER')"), {"r": role}
            ).scalar_one()
            assert not member, role
            for table in tables:
                for privilege in PRIVILEGES:
                    held: bool = c.execute(
                        text("SELECT has_table_privilege(:r, :t, :p)"),
                        {"r": role, "t": f"auth.{table}", "p": privilege},
                    ).scalar_one()
                    assert not held, (role, table, privilege)
        # Nothing for PUBLIC either, and nobody gets more when a table is added.
        public: int = c.execute(
            text(
                "SELECT count(*) FROM information_schema.role_table_grants "
                "WHERE table_schema = 'auth' AND grantee NOT IN ('sos_auth', 'sos_owner')"
            )
        ).scalar_one()
        defaults: int = c.execute(
            text(
                "SELECT count(*) FROM pg_default_acl d JOIN pg_namespace n "
                "ON n.oid = d.defaclnamespace WHERE n.nspname = 'auth'"
            )
        ).scalar_one()
        assert (public, defaults) == (0, 0)


def test_SEC_056_sos_auth_reaches_schema_auth_only(admin_engine: Engine) -> None:
    with admin_engine.connect() as c:
        reached = c.execute(
            text(
                "SELECT n.nspname, c.relname FROM pg_class c "
                "JOIN pg_namespace n ON n.oid = c.relnamespace WHERE c.relkind IN ('r', 'p') "
                "AND n.nspname IN ('core','sis','kb','audit','ops','fin','msg','platform') "
                "AND (has_table_privilege('sos_auth', c.oid, 'SELECT, INSERT, UPDATE, DELETE') "
                " OR has_any_column_privilege('sos_auth', c.oid, 'SELECT, INSERT, UPDATE'))"
            )
        ).all()
        assert reached == []
        for schema in ("core", "sis", "kb", "audit", "ops", "fin", "msg", "platform"):
            usage: bool = c.execute(
                text("SELECT has_schema_privilege('sos_auth', :s, 'USAGE, CREATE')"), {"s": schema}
            ).scalar_one()
            assert not usage, schema
        role = c.execute(
            text(
                "SELECT rolsuper, rolbypassrls, rolcreaterole, rolcreatedb, rolcanlogin, rolconfig "
                "FROM pg_roles WHERE rolname = 'sos_auth'"
            )
        ).one()
        memberships: int = c.execute(
            text(
                "SELECT count(*) FROM pg_auth_members m JOIN pg_roles r ON r.oid = m.member "
                "WHERE r.rolname = 'sos_auth'"
            )
        ).scalar_one()
    assert tuple(role)[:5] == (False, False, False, False, True)
    assert "idle_in_transaction_session_timeout=30s" in role.rolconfig
    assert "statement_timeout=60s" in role.rolconfig
    assert memberships == 0


def test_SEC_056_every_table_has_forced_rls_with_the_one_policy(admin_engine: Engine) -> None:
    with admin_engine.connect() as c:
        rows = c.execute(
            text(
                "SELECT c.relname, c.relrowsecurity AND c.relforcerowsecurity AS forced, "
                "r.rolname AS owner, "
                "(SELECT array_agg(p.polname || ':' || p.polcmd::text || ':' || "
                "(SELECT string_agg(g.rolname, ',') FROM pg_roles g WHERE g.oid = ANY(p.polroles)))"
                " FROM pg_policy p WHERE p.polrelid = c.oid) AS policies FROM pg_class c "
                "JOIN pg_namespace n ON n.oid = c.relnamespace "
                "JOIN pg_roles r ON r.oid = c.relowner"
                " WHERE n.nspname = 'auth' AND c.relkind = 'r'"
            )
        ).all()
    assert {r.relname for r in rows} == TABLES
    for r in rows:
        assert r.forced, r.relname
        assert r.owner == "sos_owner", r.relname
        assert r.policies == ["sign_in_only:*:sos_auth"], r.relname


@pytest.mark.parametrize("engine", ["app_engine", "platform_engine", "readonly_engine"])
def test_SEC_056_other_roles_are_refused_by_the_database(
    engine: str, request: pytest.FixtureRequest
) -> None:
    role: Engine = request.getfixturevalue(engine)
    for table in TABLES:
        with (
            pytest.raises(ProgrammingError, match="permission denied for schema auth"),
            role.connect() as c,
        ):
            c.execute(text(f"SELECT 1 FROM auth.{table}"))
    with pytest.raises(DBAPIError, match="permission denied to set role"), role.connect() as c:
        c.execute(text("SET ROLE sos_auth"))


def test_FR_ACC_017_events_are_append_only(auth_engine: Engine, admin_engine: Engine) -> None:
    who = A.person(password=None)

    def attempt(engine: Engine, sql: str) -> None:
        with engine.begin() as c:
            c.execute(text(sql), {"a": who.id})

    for sql in (
        "UPDATE auth.events SET action = 'auth.x.y' WHERE account_id = :a",
        "UPDATE auth.events SET account_id = gen_random_uuid() WHERE account_id = :a",
    ):
        with pytest.raises(DBAPIError, match="permission denied"):
            attempt(auth_engine, sql)
        with pytest.raises(DBAPIError, match="append-only"):  # the owner of the server, too
            attempt(admin_engine, sql)
    for sql in ("DELETE FROM auth.events WHERE account_id = :a", "TRUNCATE auth.events"):
        with pytest.raises(DBAPIError, match=r"append-only|may be deleted"):
            attempt(admin_engine, sql)
    attempt(auth_engine, "UPDATE auth.events SET delivered_at = now() WHERE account_id = :a")
    with pytest.raises(DBAPIError, match="append-only"):
        attempt(auth_engine, "UPDATE auth.events SET delivered_at = NULL WHERE account_id = :a")
    with pytest.raises(DBAPIError, match="may be deleted"):  # delivered, but not 180 days old
        attempt(auth_engine, "DELETE FROM auth.events WHERE account_id = :a")


def test_FR_ACC_001_models_match_the_tables(admin_engine: Engine) -> None:
    mapped = {t.name: t for t in Base.metadata.tables.values() if t.schema == auth_models.SCHEMA}
    assert set(mapped) == TABLES
    with admin_engine.connect() as c:
        for name, table in mapped.items():
            found = {
                r.column_name: r.is_nullable == "YES"
                for r in c.execute(
                    text(
                        "SELECT column_name, is_nullable FROM information_schema.columns "
                        "WHERE table_schema = 'auth' AND table_name = :t"
                    ),
                    {"t": name},
                )
            }
            assert found == {col.name: bool(col.nullable) for col in table.columns}, name


def test_FR_ACC_001_constraints_hold_whatever_the_code_does(auth_engine: Engine) -> None:
    account = {
        "id": uuid.uuid4(), "realm": "staff", "name": "ok.synth", "email": None, "confirmed": None
    }  # fmt: skip
    sql = text(
        "INSERT INTO auth.accounts (id, realm, sign_in_name, email, email_confirmed_at, "
        "display_name) VALUES (:id, :realm, :name, :email, :confirmed, 'Synthetic')"
    )
    for change in (
        {"name": "Has.Capitals"}, {"name": "a@b.c"}, {"name": None}, {"name": "-x.y"},
        {"realm": "operator", "name": None}, {"realm": "parent"}, {"confirmed": "2026-12-01"},
    ):  # fmt: skip
        with pytest.raises(DBAPIError), auth_engine.begin() as c:
            c.execute(sql, {**account, **change})


def test_FR_ACC_001_migration_goes_down_and_up_again(
    test_database: Any, make_alembic_config: Any
) -> None:
    name = "schoolos_i1_auth"
    url = test_database.create_at_head(name)
    cfg = make_alembic_config(url)
    auth = create_engine(test_database.url_for("sos_auth", "test-auth-pw", name))
    try:
        with auth.begin() as c:
            c.execute(
                text(
                    "INSERT INTO auth.accounts (id, realm, sign_in_name, display_name) "
                    "VALUES (gen_random_uuid(), 'staff', 'kept.synth', 'Synthetic')"
                )
            )
        auth.dispose()
        command.downgrade(cfg, "0145_b1_jobs")
        with pytest.raises(ProgrammingError, match="does not exist"), auth.connect() as c:
            c.execute(text("SELECT 1 FROM auth.accounts"))
        auth.dispose()
        command.upgrade(cfg, "head")
        with auth.connect() as c:
            assert c.execute(text("SELECT count(*) FROM auth.accounts")).scalar_one() == 0
        auth.dispose()
        # bootstrap.sql not run again: the migration says what to do and changes nothing.
        command.downgrade(cfg, "0145_b1_jobs")
        admin = create_engine(
            test_database.admin_url.rsplit("/", 1)[0] + f"/{name}", isolation_level="AUTOCOMMIT"
        )
        with admin.connect() as c:
            c.execute(text("DROP SCHEMA auth CASCADE"))
        admin.dispose()
        with pytest.raises(RuntimeError, match=r"run infra/db/bootstrap\.sql again"):
            command.upgrade(cfg, "head")
    finally:
        auth.dispose()


def test_SEC_056_only_identity_opens_the_auth_session() -> None:
    """``auth_session`` and the tables behind it are used inside ``app.identity`` only."""
    root = Path(app.__file__).resolve().parent
    outside = []
    for path in root.rglob("*.py"):
        if path.parent.name == "identity" or path.name == "db.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | {
            a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for a in n.names
        }
        if names & {"auth_session", "auth_repository", "auth_models"}:
            outside.append(str(path.relative_to(root)))
    assert outside == []


def test_FR_ACC_020_deleting_an_account_leaves_only_its_events(
    auth_engine: Engine, admin_engine: Engine
) -> None:
    who = A.person()
    accounts.make_setup_link(who.id, actor=SYSTEM)
    assert accounts.delete_account(who.id, actor=SYSTEM)
    assert not accounts.delete_account(who.id, actor=SYSTEM)
    with auth_session() as session:
        for table in TABLES - {"accounts", "events", "support_sessions"}:  # ended, FR-ACC-090
            left: int = session.execute(
                text(f"SELECT count(*) FROM auth.{table} WHERE account_id = :a"), {"a": who.id}
            ).scalar_one()
            assert left == 0, table
    assert accounts.get_account(who.id) is None
    assert A.events(admin_engine, who)[-1] == "auth.account.deleted"
