"""RLS catalog test (SEC-001, SEC-002, FR-TEN-002, ADR-0013, docs/12 §4.5).

Fails when any table in a tenant schema lacks ENABLE + FORCE RLS and its isolation policy,
when the definer escape hatch appears on an unlisted table, when a SECURITY DEFINER function
is not allowlisted, or when the platform/app privilege separation is broken.
"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

import pytest
import yaml
from sqlalchemy import Connection, Engine, text

ALLOWLIST: dict[str, Any] = yaml.safe_load(
    (Path(__file__).parent / "rls_allowlist.yaml").read_text(encoding="utf-8")
)

pytestmark = pytest.mark.db


def catalog_violations(conn: Connection, schemas: list[str]) -> list[str]:
    """Return human-readable violations for tables in ``schemas`` (pure catalog query)."""
    rows = conn.execute(
        text(
            """
            SELECT n.nspname AS schema, c.relname AS name, c.relkind,
                   c.relrowsecurity AS rls, c.relforcerowsecurity AS force,
                   EXISTS (SELECT 1 FROM pg_attribute a
                           WHERE a.attrelid = c.oid AND a.attname = 'tenant_id'
                             AND NOT a.attisdropped) AS has_tenant,
                   ARRAY(SELECT p.polname::text FROM pg_policy p
                         WHERE p.polrelid = c.oid) AS policies
            FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = ANY(:schemas) AND c.relkind IN ('r', 'p')
            ORDER BY 1, 2
            """
        ),
        {"schemas": schemas},
    ).mappings()
    variants: dict[str, str] = ALLOWLIST["policy_variants"]
    globals_: dict[str, str] = ALLOWLIST["global_tables"]
    definer_ok = set(ALLOWLIST["definer_access_tables"])
    problems: list[str] = []
    for r in rows:
        fq = f"{r['schema']}.{r['name']}"
        policies = set(r["policies"])
        if "definer_access" in policies and fq not in definer_ok:
            problems.append(f"{fq}: definer_access policy not allowlisted")
        if not r["has_tenant"] and fq not in variants:
            if fq not in globals_:
                problems.append(f"{fq}: no tenant_id column and not listed in global_tables")
            continue
        if not (r["rls"] and r["force"]):
            problems.append(f"{fq}: RLS must be ENABLED and FORCED")
        expected = variants.get(fq, "tenant_isolation")
        if expected not in policies:
            problems.append(f"{fq}: missing policy {expected}")
    return problems


def test_SEC_001_every_tenant_table_has_forced_rls_and_policy(
    app_engine: Engine, admin_engine: Engine
) -> None:
    with admin_engine.connect() as conn:
        problems = catalog_violations(conn, ALLOWLIST["tenant_schemas"])
    assert problems == []


def test_SEC_001_catalog_check_detects_a_bad_table(admin_engine: Engine) -> None:
    """Self-test: the check must flag a tenant table without RLS (guards against a vacuous pass)."""
    schema = f"rls_selftest_{uuid.uuid4().hex[:8]}"
    with admin_engine.begin() as conn:
        conn.execute(text(f"CREATE SCHEMA {schema}"))
        conn.execute(text(f"CREATE TABLE {schema}.leaky (id uuid, tenant_id uuid NOT NULL)"))
        conn.execute(text(f"CREATE TABLE {schema}.no_force (id uuid, tenant_id uuid NOT NULL)"))
        conn.execute(text(f"ALTER TABLE {schema}.no_force ENABLE ROW LEVEL SECURITY"))
        conn.execute(text(f"CREATE TABLE {schema}.orphan_global (id uuid)"))
        try:
            problems = catalog_violations(conn, [schema])
        finally:
            conn.execute(text(f"DROP SCHEMA {schema} CASCADE"))
    joined = "\n".join(problems)
    assert f"{schema}.leaky: RLS must be ENABLED and FORCED" in joined
    assert f"{schema}.no_force: RLS must be ENABLED and FORCED" in joined
    assert f"{schema}.leaky: missing policy tenant_isolation" in joined
    assert f"{schema}.orphan_global: no tenant_id column" in joined


def test_SEC_002_no_application_role_is_superuser_or_bypasses_rls(admin_engine: Engine) -> None:
    with admin_engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT rolname, rolsuper, rolbypassrls, rolcreaterole, rolcreatedb "
                "FROM pg_roles WHERE rolname LIKE 'sos\\_%'"
            )
        ).all()
    names = {r.rolname for r in rows}
    assert {
        "sos_owner",
        "sos_migrator",
        "sos_app",
        "sos_platform",
        "sos_readonly",
        "sos_definer",
    } <= names
    for r in rows:
        assert not r.rolsuper, r.rolname
        assert not r.rolbypassrls, r.rolname
        assert not r.rolcreaterole, r.rolname
        assert not r.rolcreatedb, r.rolname


def test_SEC_002_app_and_platform_roles_cannot_become_owner_or_definer(
    admin_engine: Engine,
) -> None:
    with admin_engine.connect() as conn:
        for member in ("sos_app", "sos_platform", "sos_readonly"):
            for target in ("sos_owner", "sos_definer", "sos_migrator"):
                can: bool = conn.execute(
                    text("SELECT pg_has_role(:m, :t, 'MEMBER')"), {"m": member, "t": target}
                ).scalar_one()
                assert can is False, f"{member} must not be a member of {target}"


def test_ADR_0013_security_definer_functions_are_allowlisted(admin_engine: Engine) -> None:
    with admin_engine.connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT n.nspname || '.' || p.proname AS fq, r.rolname AS owner,
                       coalesce(array_to_string(p.proconfig, ','), '') AS config
                FROM pg_proc p
                JOIN pg_namespace n ON n.oid = p.pronamespace
                JOIN pg_roles r ON r.oid = p.proowner
                WHERE p.prosecdef AND n.nspname = ANY(:schemas)
                """
            ),
            {"schemas": [*ALLOWLIST["tenant_schemas"], "platform"]},
        ).all()
    allowed = set(ALLOWLIST["definer_functions"])
    for r in rows:
        assert r.fq in allowed, f"SECURITY DEFINER function {r.fq} is not allowlisted"
        assert r.owner == "sos_definer", f"{r.fq} must be owned by sos_definer"
        assert "search_path=" in r.config, f"{r.fq} must pin search_path"


STANDARD_ISOLATION = "(tenant_id = core.current_tenant())"
DEFINER_ACCESS = "(CURRENT_USER = 'sos_definer'::name)"
_IN_TENANT = "m.user_id = users.id AND m.tenant_id = core.current_tenant()"
# TI-05 (ADR-0028 amendment 2026-11-08): profile updates only through an active or suspended
# membership, or when this school's membership is the person's only one.
_UPDATE_REACH = (
    f"EXISTS (SELECT 1 FROM core.memberships m WHERE {_IN_TENANT} AND "
    "(m.status = ANY (ARRAY['active'::text, 'suspended'::text]) "
    "OR core.user_membership_count(users.id) = 1))"
)
# Reviewed permissive policies other than the standard tenant_isolation (rls_allowlist.yaml
# policy_variants and definer_access_tables), with their command and expressions (compared
# without parentheses and whitespace). Restrictive policies only narrow access.
PERMISSIVE_VARIANTS: dict[tuple[str, str], tuple[str, str, str | None]] = {
    ("core.tenants", "own_tenant"): (
        "*",
        "id = core.current_tenant()",
        "id = core.current_tenant()",
    ),
    ("core.users", "users_in_tenant"): (
        "r",
        f"EXISTS (SELECT 1 FROM core.memberships m WHERE {_IN_TENANT})",
        None,
    ),
    ("core.users", "users_in_tenant_update"): ("w", _UPDATE_REACH, _UPDATE_REACH),
    ("sis.attribute_definitions", "attrdef_read"): (
        "r",
        "core.current_tenant() IS NOT NULL AND (tenant_id IS NULL OR "
        "tenant_id = core.current_tenant())",
        None,
    ),
    ("sis.attribute_definitions", "attrdef_write"): (
        "*",
        "tenant_id = core.current_tenant()",
        "tenant_id = core.current_tenant()",
    ),
}


def _norm(expr: str | None) -> str | None:
    return None if expr is None else "".join(c for c in expr if c not in "() \n\t")


def _variant_problems(name: str, r: Any, cmd: str, qual: str, chk: str | None) -> list[str]:
    problems = []
    if not (r["polcmd"] == cmd and r["to_public"]):
        problems.append(f"{name}: must be FOR {cmd} TO PUBLIC")
    if _norm(r["qual"]) != _norm(qual) or _norm(r["chk"]) != _norm(chk):
        problems.append(f"{name}: expression differs from the reviewed one")
    return problems


def policy_violations(conn: Connection, schemas: list[str]) -> list[str]:
    """Permissive policies are OR-ed, so one extra permissive policy (``USING (true)``) or a
    weakened ``tenant_isolation`` opens a table to every school while the name check above still
    passes. Every permissive policy must be the exact standard one, ``definer_access`` or a
    reviewed variant."""
    rows = conn.execute(
        text(
            """
            SELECT n.nspname || '.' || c.relname AS fq, p.polname, p.polpermissive, p.polcmd,
                   p.polroles = '{0}'::oid[] AS to_public,
                   pg_get_expr(p.polqual, p.polrelid) AS qual,
                   pg_get_expr(p.polwithcheck, p.polrelid) AS chk
            FROM pg_policy p JOIN pg_class c ON c.oid = p.polrelid
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = ANY(:schemas) AND NOT c.relispartition AND p.polpermissive
            """
        ),
        {"schemas": schemas},
    ).mappings()
    problems: list[str] = []
    for r in rows:
        name = f"{r['fq']}.{r['polname']}"
        variant = PERMISSIVE_VARIANTS.get((r["fq"], r["polname"]))
        if variant is not None:
            problems.extend(_variant_problems(name, r, *variant))
            continue
        if r["polname"] == "tenant_isolation":
            expected = STANDARD_ISOLATION
        elif r["polname"] == "definer_access":
            expected = DEFINER_ACCESS
        else:
            problems.append(f"{name}: permissive policy not reviewed")
            continue
        if not (r["polcmd"] == "*" and r["to_public"]):
            problems.append(f"{name}: must be FOR ALL TO PUBLIC")
        if r["qual"] != expected or r["chk"] != expected:
            problems.append(f"{name}: expression is not {expected}")
    return problems


def test_TI_03_SEC_001_permissive_policies_are_exactly_the_reviewed_ones(
    admin_engine: Engine,
) -> None:
    with admin_engine.connect() as conn:
        problems = policy_violations(conn, ALLOWLIST["tenant_schemas"])
    assert problems == []


def test_TI_03_policy_check_detects_a_widening_policy(admin_engine: Engine) -> None:
    """Self-test: an extra permissive policy and a weakened tenant_isolation are both flagged."""
    schema = f"rls_selftest_{uuid.uuid4().hex[:8]}"
    with admin_engine.begin() as conn:
        conn.execute(text(f"CREATE SCHEMA {schema}"))
        conn.execute(text(f"CREATE TABLE {schema}.t (id uuid, tenant_id uuid NOT NULL)"))
        conn.execute(
            text(
                f"CREATE POLICY tenant_isolation ON {schema}.t "
                "USING (tenant_id = core.current_tenant()) "
                "WITH CHECK (tenant_id = core.current_tenant())"
            )
        )
        conn.execute(text(f"CREATE POLICY peek ON {schema}.t FOR SELECT USING (true)"))
        conn.execute(text(f"CREATE TABLE {schema}.w (id uuid, tenant_id uuid NOT NULL)"))
        conn.execute(text(f"CREATE POLICY tenant_isolation ON {schema}.w USING (true)"))
        try:
            problems = policy_violations(conn, [schema])
        finally:
            conn.execute(text(f"DROP SCHEMA {schema} CASCADE"))
    joined = "\n".join(problems)
    assert f"{schema}.t.peek: permissive policy not reviewed" in joined
    assert f"{schema}.w.tenant_isolation: expression is not" in joined
    assert f"{schema}.t.tenant_isolation" not in joined


def test_TI_02_SEC_001_every_plpgsql_or_sql_function_pins_search_path(
    admin_engine: Engine,
) -> None:
    """Audit 2026-11-08 TI-02: every function in the tenant and platform schemas (trigger guards,
    purge checks, definer functions) runs with a pinned ``search_path``, so a caller's
    ``search_path`` (``pg_temp`` first) can never change what a guard resolves. The two 0067
    consent trigger functions were the exceptions. ``core.current_tenant()`` and
    ``core.current_user_id()`` are one-line SQL functions on ``current_setting`` that RLS inlines
    (a ``SET`` clause would stop the inlining), so they are the reviewed exceptions."""
    inlined = {"core.current_tenant", "core.current_user_id"}
    with admin_engine.connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT n.nspname || '.' || p.proname AS fq,
                       coalesce(array_to_string(p.proconfig, ','), '') AS config
                FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
                JOIN pg_language l ON l.oid = p.prolang
                WHERE n.nspname = ANY(:schemas) AND l.lanname IN ('plpgsql', 'sql')
                """
            ),
            {"schemas": [*ALLOWLIST["tenant_schemas"], "platform"]},
        ).all()
    assert rows
    unpinned = sorted(r.fq for r in rows if "search_path=" not in r.config and r.fq not in inlined)
    assert unpinned == []


def test_ADR_0013_platform_role_has_no_access_to_tenant_tables(admin_engine: Engine) -> None:
    """Every table privilege, TRUNCATE included: it is not subject to RLS (FR-SHW-040)."""
    with admin_engine.connect() as conn:
        leaked: list[str] = list(
            conn.execute(
                text(
                    """
                SELECT n.nspname || '.' || c.relname
                FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = ANY(:schemas) AND c.relkind IN ('r','p','v','m')
                  AND (has_table_privilege('sos_platform', c.oid, 'SELECT')
                    OR has_table_privilege('sos_platform', c.oid, 'INSERT')
                    OR has_table_privilege('sos_platform', c.oid, 'UPDATE')
                    OR has_table_privilege('sos_platform', c.oid, 'DELETE')
                    OR has_table_privilege('sos_platform', c.oid, 'TRUNCATE')
                    OR has_table_privilege('sos_platform', c.oid, 'REFERENCES')
                    OR has_table_privilege('sos_platform', c.oid, 'TRIGGER'))
                """
                ),
                {"schemas": ALLOWLIST["tenant_schemas"]},
            )
            .scalars()
            .all()
        )
    assert leaked == []


def test_ADR_0013_app_role_cannot_touch_platform_tables(admin_engine: Engine) -> None:
    readable = set(ALLOWLIST["platform_tables_readable_by_app"])
    with admin_engine.connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT n.nspname || '.' || c.relname AS fq, r.role,
                       has_table_privilege(r.role, c.oid, 'SELECT') AS sel,
                       has_table_privilege(r.role, c.oid, 'INSERT')
                       OR has_table_privilege(r.role, c.oid, 'UPDATE')
                       OR has_table_privilege(r.role, c.oid, 'DELETE')
                       OR has_table_privilege(r.role, c.oid, 'TRUNCATE')
                       OR has_table_privilege(r.role, c.oid, 'REFERENCES')
                       OR has_table_privilege(r.role, c.oid, 'TRIGGER') AS write
                FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                CROSS JOIN (VALUES ('sos_app'), ('sos_readonly')) AS r(role)
                WHERE n.nspname = 'platform' AND c.relkind IN ('r','p','v','m')
                """
            )
        ).all()
    for r in rows:
        assert not r.write, f"{r.role} must not write {r.fq}"
        if r.sel:
            assert r.role == "sos_app", f"{r.role} must not read {r.fq}"
            assert r.fq in readable, f"sos_app must not read {r.fq}"


def test_ADR_0013_definer_access_allowlist_matches_the_catalog_exactly(
    admin_engine: Engine,
) -> None:
    """The allowlist must list exactly the tables that carry ``definer_access`` (no stale rows)."""
    with admin_engine.connect() as conn:
        carrying: set[str] = set(
            conn.execute(
                text(
                    "SELECT n.nspname || '.' || c.relname FROM pg_policy p "
                    "JOIN pg_class c ON c.oid = p.polrelid "
                    "JOIN pg_namespace n ON n.oid = c.relnamespace "
                    "WHERE p.polname = 'definer_access' AND NOT c.relispartition"
                )
            ).scalars()
        )
    assert set(ALLOWLIST["definer_access_tables"]) == carrying


def test_D14_r2_tenant_schemas_exist_with_the_tenant_grants(admin_engine: Engine) -> None:
    """``fin`` and ``msg`` (R2, owner decision D14; docs/05 §15) come from bootstrap.sql: owned by
    sos_owner, usable by the tenant roles, covered by this catalog test, closed to the control
    plane; no application role may create objects in them."""
    assert {"fin", "msg"} <= set(ALLOWLIST["tenant_schemas"])
    with admin_engine.connect() as conn:
        for schema in ("fin", "msg"):
            owner = conn.execute(
                text(
                    "SELECT r.rolname FROM pg_namespace n JOIN pg_roles r ON r.oid = n.nspowner "
                    "WHERE n.nspname = :s"
                ),
                {"s": schema},
            ).scalar_one_or_none()
            assert owner == "sos_owner", schema
            for role in ("sos_app", "sos_readonly", "sos_definer", "sos_purger"):
                usable: bool = conn.execute(
                    text("SELECT has_schema_privilege(:r, :s, 'USAGE')"), {"r": role, "s": schema}
                ).scalar_one()
                assert usable, f"{role} needs USAGE on {schema}"
            for role in ("sos_app", "sos_readonly", "sos_platform", "sos_definer", "sos_purger"):
                creates: bool = conn.execute(
                    text("SELECT has_schema_privilege(:r, :s, 'CREATE')"),
                    {"r": role, "s": schema},
                ).scalar_one()
                assert not creates, f"{role} must not CREATE in {schema}"
            platform: bool = conn.execute(
                text("SELECT has_schema_privilege('sos_platform', :s, 'USAGE')"), {"s": schema}
            ).scalar_one()
            assert not platform, f"sos_platform must not use {schema}"
