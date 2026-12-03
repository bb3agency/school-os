"""An environment that is weeks behind is brought to this release (FR-REL-005; invariant 12).

A populated synthetic database at a November revision (``OLD``: the schema before waves F9..F16)
is upgraded to head while its data stays, the release's post-migration steps run
(``python -m app.release``), and the application works on it: sign-in context, reads, RLS on
every table, system roles in line, audit chain intact.

The data is written at head by the real services and then taken down to ``OLD`` by the
migrations' own downgrades, which is how it gets valid for that revision (today's code cannot
write into an old schema). Permissions that came later are removed with their grants, so the
schools look as that release left them.
"""

from __future__ import annotations

import importlib.util
import io
import sys
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from pydantic import SecretStr
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url

from app import release
from app.audit import service as audit
from app.authz.catalog import system_roles
from app.authz.kv import InMemoryKV, set_kv_store
from app.core import db as core_db
from app.core.config import Environment, KeyWrapperKind, Settings
from app.core.crypto import LocalDevKeyWrapper
from app.core.db import tenant_session
from app.devtools import seed_synthetic as cli
from app.devtools import seeder
from app.students import crypto

pytestmark = pytest.mark.db

OLD = "0130_dedicated_public"
DB = "schoolos_release_upgrade"
NEW_SINCE_OLD = (
    "exam.schedule.read",
    "exam.schedule.manage",
    "fee.followup.record",
    "platform.drills.read",
    "platform.drills.manage",
    "platform.incidents.contact",
    "platform.identity.recover",
    # 0106's, missing from every database that was past 0004 then (0140 repairs it)
    "marks.subject.record",
    "marks.subject.read",
    "subject.allocate",
)


def _load(name: str, path: Path) -> ModuleType:
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


TESTS = Path(__file__).resolve().parents[1]
W = _load("sos_test_api_world", TESTS / "api" / "world.py")
RLS = _load("sos_test_release_rls_catalog", TESTS / "security" / "test_rls_catalog.py")


@dataclass
class Env:
    cfg: Config
    admin: Engine
    settings: Settings
    tenant_id: uuid.UUID

    def scalar(self, sql: str, **params: Any) -> Any:
        with self.admin.connect() as c:
            return c.execute(text(sql), params).scalar_one()

    def run(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        code = release.main(list(argv), settings=self.settings, stdout=out, stderr=err)
        return code, out.getvalue(), err.getvalue()

    def chain_length(self) -> int:
        return int(
            self.scalar(
                "SELECT last_seq FROM audit.chain_heads WHERE tenant_id = :t", t=self.tenant_id
            )
        )

    def row_counts(self) -> dict[str, int]:
        with self.admin.connect() as c:
            names: list[str] = list(
                c.execute(
                    text(
                        "SELECT n.nspname || '.' || c.relname FROM pg_class c JOIN pg_namespace "
                        "n ON n.oid = c.relnamespace WHERE c.relkind IN ('r', 'p') AND NOT "
                        "c.relispartition AND n.nspname IN ('core', 'sis', 'kb', 'audit', "
                        "'ops', 'fin', 'msg', 'platform')"
                    )
                ).scalars()
            )
            return {
                n: int(c.execute(text(f"SELECT count(*) FROM {n}")).scalar_one()) for n in names
            }


# Tables that may be large in production: no index without CONCURRENTLY, no rewrite. These are the
# existing tables that got one since OLD, and why that was no problem.
INDEXED_SINCE_OLD = {
    # 0132: partial index over a column added in the same statement batch, a few hundred rows a year
    "ops.privacy_requests",
    # 0143: the evidence document of a value and of a change request. Built before the first release
    # and the first school in production; about 75,000 short rows per 2,500 students, and nearly
    # none of the values has a document (partial index), so each build is a fraction of a second.
    "sis.attribute_values",
    "sis.change_requests",
    # 0145: partial index over a column added in the same migration, so no row is in it when it is
    # built; the scan of 30 days of events takes a fraction of a second.
    "ops.outbox",
    # 0150: partial index over the messages still waiting to be sent, a handful at any time; built
    # before the first school in production, so there is no history to scan.
    "msg.messages",
    # 0151: over a column added in the same statement batch, empty when the index is built.
    "sis.student_profiles",
    # 0155: the school's own papers, a few dozen rows per school.
    "ops.compliance_certificates",
    # 0156: partial index over the live transfer certificates, a few hundred rows a year per
    # school; built before the first school in production.
    "sis.certificates",
}


@dataclass
class Shape:
    """What the previous release's code relies on, read from the catalog."""

    columns: dict[tuple[str, str], tuple[str, bool, bool]]
    """(table, column) -> type, NOT NULL, has a default (or is generated)."""
    files: dict[str, int]
    """table -> storage file: another number after an upgrade means the table was rewritten."""
    indexes: dict[str, str]
    privileges: set[tuple[str, str, str]]
    functions: set[str]


_SCHEMAS = "n.nspname IN ('core', 'sis', 'kb', 'audit', 'ops', 'fin', 'msg', 'platform')"


def _shape(admin: Engine) -> Shape:
    with admin.connect() as c:
        columns = c.execute(
            text(
                "SELECT n.nspname || '.' || t.relname, a.attname, "
                "format_type(a.atttypid, a.atttypmod), a.attnotnull, a.atthasdef "
                "FROM pg_attribute a JOIN pg_class t ON t.oid = a.attrelid JOIN pg_namespace n ON "
                f"n.oid = t.relnamespace WHERE {_SCHEMAS} AND t.relkind IN ('r', 'p') AND NOT "
                "t.relispartition AND a.attnum > 0 AND NOT a.attisdropped"
            )
        ).all()
        files = c.execute(
            text(
                "SELECT n.nspname || '.' || t.relname, pg_relation_filenode(t.oid) FROM pg_class t "
                f"JOIN pg_namespace n ON n.oid = t.relnamespace WHERE {_SCHEMAS} AND "
                "t.relkind = 'r'"
            )
        ).all()
        indexes = c.execute(
            text(
                "SELECT n.nspname || '.' || i.relname, n.nspname || '.' || t.relname FROM pg_index "
                "x JOIN pg_class i ON i.oid = x.indexrelid JOIN pg_class t ON t.oid = x.indrelid "
                f"JOIN pg_namespace n ON n.oid = t.relnamespace WHERE {_SCHEMAS}"
            )
        ).all()
        privileges = c.execute(
            text(
                "SELECT table_schema || '.' || table_name || '.' || column_name, grantee, "
                "privilege_type FROM information_schema.column_privileges WHERE grantee IN "
                "('sos_app', 'sos_platform', 'sos_readonly', 'sos_definer', 'sos_purger')"
            )
        ).all()
        functions = c.execute(
            text(
                "SELECT n.nspname || '.' || p.proname || '(' || oidvectortypes(p.proargtypes) || "
                f"')' FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace WHERE {_SCHEMAS}"
            )
        ).all()
    return Shape(
        {(t, name): (kind, nn, default) for t, name, kind, nn, default in columns},
        {t: int(f) for t, f in files},
        {str(i): str(t) for i, t in indexes},
        {(o, g, k) for o, g, k in privileges},
        {f for (f,) in functions},
    )


def _assert_the_previous_release_keeps_working(old: Shape, new: Shape) -> None:
    """Invariant 12, read from the two catalogs: whatever the running code reads, writes or calls is
    still there while the services are replaced, and no existing table is rewritten (a rewrite
    or a plain CREATE INDEX blocks every writer of a large table)."""
    old_tables = {t for t, _ in old.columns}
    assert {c for c in old.columns if c not in new.columns} == set(), "dropped or renamed"
    changed = {c for c, spec in old.columns.items() if new.columns[c][0] != spec[0]}
    assert changed == set(), "another type"
    stricter = {c for c, s in old.columns.items() if new.columns[c][1] and not s[1]}
    assert stricter == set(), "became NOT NULL"
    required = {
        c
        for c, (_, not_null, default) in new.columns.items()
        if c not in old.columns and c[0] in old_tables and not_null and not default
    }
    assert required == set(), "new NOT NULL column without a default: the old INSERT fails"
    assert old.functions - new.functions == set(), "a function the old code calls is gone"
    assert old.privileges - new.privileges == set(), "a privilege the old code uses is gone"
    assert {t for t, f in old.files.items() if new.files.get(t) != f} == set(), "rewritten"
    indexed = {t for i, t in new.indexes.items() if i not in old.indexes and t in old_tables}
    assert indexed == INDEXED_SINCE_OLD, "a new index on an existing table (use CONCURRENTLY)"


def _no_upload(*_: object) -> None:
    raise AssertionError("no documents are stored with --no-documents")


@pytest.fixture
def old_env(test_database: Any, make_alembic_config: Callable[[str], Config]) -> Iterator[Env]:
    migrator_url = test_database.create_at_head(DB)
    settings = Settings(
        env=Environment.CI,
        key_wrapper=KeyWrapperKind.LOCAL_DEV,
        local_dev_master_key=SecretStr("synthetic-ci-master-key-0123456789abcdef"),
        migrator_database_url=SecretStr(migrator_url),
    )
    engines = {
        "app": create_engine(test_database.url_for("sos_app", "test-app-pw", DB)),
        "platform": create_engine(test_database.url_for("sos_platform", "test-platform-pw", DB)),
    }
    admin = create_engine(
        make_url(test_database.admin_url).set(database=DB).render_as_string(hide_password=False)
    )
    saved = {kind: core_db.get_engine(kind) for kind in engines}
    for kind, engine in engines.items():
        core_db.set_engine(kind, engine)
    set_kv_store(InMemoryKV())
    ring = crypto._keyring
    try:
        out, err = io.StringIO(), io.StringIO()
        code = cli.main(
            ["--tenants", "1", "--code-prefix", "relup", "--students", "200", "--no-documents"],
            settings=settings,
            stdout=out,
            stderr=err,
            wrapper=LocalDevKeyWrapper(settings),
            owner_bootstrap=seeder.PlatformOwnerBootstrap(),
            uploader=_no_upload,
        )
        assert code == cli.EXIT_OK, err.getvalue()
        cfg = make_alembic_config(migrator_url)
        command.downgrade(cfg, OLD)
        keys = {"keys": list(NEW_SINCE_OLD)}
        with admin.begin() as c:
            c.execute(
                text("DELETE FROM core.role_permissions WHERE permission_key = ANY(:keys)"), keys
            )
            c.execute(text("DELETE FROM core.permissions WHERE key = ANY(:keys)"), keys)
            tenant_id: object = c.execute(text("SELECT id FROM core.tenants")).scalar_one()
        yield Env(cfg, admin, settings, uuid.UUID(str(tenant_id)))
    finally:
        crypto._keyring = ring  # the seeder replaced it; later suites set theirs only once
        set_kv_store(None)
        for kind, engine in saved.items():
            core_db.set_engine(kind, engine)
        for engine in [*engines.values(), admin]:
            engine.dispose()


def test_FR_REL_005_an_old_populated_environment_reaches_this_release(old_env: Env) -> None:
    env = old_env
    before = env.row_counts()
    for table in ("sis.students", "sis.enrollments", "fin.ledger_entries", "audit.events"):
        assert before[table] > 0, table
    # Before the migrations: check says so and changes nothing, apply refuses.
    code, out, _ = env.run("check")
    assert code == release.EXIT_TO_DO
    assert "run the migrations" in out
    code, _, err = env.run("apply")
    assert (code, err) == (release.EXIT_REFUSED, "refused: migrations_not_applied\n")

    shape = _shape(env.admin)
    command.upgrade(env.cfg, "head")
    _assert_the_previous_release_keeps_working(shape, _shape(env.admin))
    after = env.row_counts()
    # Nothing is lost and no table goes; only the two catalogs grow: permissions, and the columns of
    # the admission register that 0151 added.
    assert {t: after.get(t, 0) - n for t, n in before.items() if after.get(t) != n} == {
        "core.permissions": len(NEW_SINCE_OLD),
        "sis.attribute_definitions": 10,
    }

    # The release steps: to do, done, then nothing left, however often they run.
    code, out, _ = env.run("check")
    assert code == release.EXIT_TO_DO
    assert "step=schema result=done" in out
    assert "step=roles result=to_do" in out
    for argv in (("apply", "--before-restart"), ("apply",)):
        code, out, err = env.run(*argv)
        assert code == release.EXIT_OK, out + err
    length = env.chain_length()
    assert env.run("check")[0] == release.EXIT_OK
    assert env.run("apply")[0] == release.EXIT_OK
    assert env.chain_length() == length

    with env.admin.connect() as c:
        assert RLS.catalog_violations(c, RLS.ALLOWLIST["tenant_schemas"]) == []
        granted = {
            (str(k), str(p))
            for k, p in c.execute(
                text(
                    "SELECT r.key, rp.permission_key FROM core.role_permissions rp JOIN "
                    "core.roles r ON r.tenant_id = rp.tenant_id AND r.id = rp.role_id "
                    "WHERE r.is_system"
                )
            )
        }
    assert {(k, p) for k, r in system_roles().items() for p in r.permission_keys} <= granted
    with tenant_session(env.tenant_id) as s:
        assert audit.verify_chain(s, env.tenant_id).ok

    _the_app_works(env)
    _code_that_does_not_know_a_newer_grant_works(env)


def _the_app_works(env: Env) -> None:
    """Sign-in context and reads over the upgraded rows, as people of the school."""
    people = {
        role: W.add_member(env.admin, env.tenant_id, [role])
        for role in ("owner", "principal", "accountant", "office_admin")
    }
    year = env.scalar("SELECT id FROM core.academic_years WHERE is_current")
    account = env.scalar("SELECT id FROM fin.student_fee_accounts LIMIT 1")
    student = env.scalar("SELECT id FROM sis.students LIMIT 1")
    reads = (
        ("principal", "/api/v1/students?limit=5"),
        ("principal", f"/api/v1/students/{student}"),
        ("principal", f"/api/v1/exams?academic_year_id={year}"),
        ("principal", "/api/v1/roles"),
        ("principal", "/api/v1/messaging/templates"),  # 0130 added a column
        ("principal", "/api/v1/exports"),  # 0134 rebuilt its CHECKs
        ("accountant", f"/api/v1/fees/accounts/{account}"),
        ("office_admin", "/api/v1/students?limit=5"),
        ("owner", "/api/v1/audit/events?limit=5"),
    )
    for api in W.make_client():
        me = api.call(people["principal"], "GET", "/api/v1/me", tenant=env.tenant_id)
        assert me.status_code == 200, me.text
        assert "exam.schedule.read" in me.text  # a permission this release added
        failed = []
        for role, path in reads:
            res = api.call(people[role], "GET", path, tenant=env.tenant_id)
            if res.status_code != 200:
                failed.append((role, path, res.status_code, res.text[:300]))
        assert failed == []


def _code_that_does_not_know_a_newer_grant_works(env: Env) -> None:
    """The roles are synced before the services restart, so the previous release serves a while
    with grants its catalog does not have: they are ignored, nothing fails."""
    principal = W.add_member(env.admin, env.tenant_id, ["principal"])
    with env.admin.begin() as c:
        c.execute(
            text(
                "INSERT INTO core.permissions (key, description, sensitivity, step_up, "
                "is_platform) VALUES ('future.thing.read', 'A later release', 'normal', false, "
                "false)"
            )
        )
        c.execute(
            text(
                "INSERT INTO core.role_permissions (tenant_id, role_id, permission_key) SELECT "
                "tenant_id, id, 'future.thing.read' FROM core.roles WHERE key = 'principal'"
            )
        )
    for api in W.make_client():
        for path in ("/api/v1/me", "/api/v1/roles", "/api/v1/students?limit=1"):
            res = api.call(principal, "GET", path, tenant=env.tenant_id)
            assert res.status_code == 200, (path, res.text)
