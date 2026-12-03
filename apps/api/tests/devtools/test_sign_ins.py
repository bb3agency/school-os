"""Made-up people sign in with real accounts (ADR-0080; FR-DEMO-046..048). Synthetic data only.

One small demo school per module, above every demo generation that is already in the shared
session database. Nothing is replaced: the real API, real hashing, real tokens.
"""

from __future__ import annotations

import importlib.util
import io
import json
import sys
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from pydantic import SecretStr
from sqlalchemy import Engine, text

from app.authz.kv import InMemoryKV, set_kv_store
from app.core.config import Environment, KeyWrapperKind, Settings, get_settings
from app.core.crypto import LocalDevKeyWrapper
from app.core.errors import Forbidden
from app.devtools import demo, seed_demo, seeder, sign_ins
from app.devtools import plan as synth
from app.devtools.plan import TenantPlan
from app.documents import storage
from app.identity import accounts, synthetic
from app.identity.accounts import SYSTEM
from app.identity.password_screen import screen_password
from app.main import create_app
from app.platform import synthetic as platform_synthetic
from app.students import crypto

TESTS = Path(__file__).resolve().parents[1]
STUB_ISSUER = "http://localhost:8080/schoolos"  # where people seeded before ADR-0080 came from
CI_SETTINGS = Settings(
    env=Environment.CI,
    key_wrapper=KeyWrapperKind.LOCAL_DEV,
    local_dev_master_key=SecretStr("synthetic-ci-master-key-0123456789abcdef"),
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


A = _load("sos_test_auth_support", TESTS / "identity" / "auth_support.py")
DOCUMENTS = _load("sos_test_documents_support_demo", TESTS / "documents" / "support.py")


# --- names (pure) --------------------------------------------------------------------------------


def test_FR_DEMO_046_names_a_presenter_remembers() -> None:
    names = {s.key: s.sign_in_name for s in demo.build_demo_plan(generation=7).tenants[0].staff}
    expected = {
        "owner.1": "owner.demo",
        "principal.1": "principal.demo",
        "office_admin.1": "office.demo",
        "office_staff.2": "clerk2.demo",
        "accountant.1": "accounts.demo",
        "exam_coordinator.1": "exams.demo",
        "class_teacher.1": "teachernura.demo",
        "class_teacher.27": "teacher6a.demo",
        "class_teacher.43": "teacher10a.demo",
        "teacher.1": "subject1.demo",
        "auditor_readonly.1": "auditor.demo",
    }
    assert {k: names[k] for k in expected} == expected
    assert len(set(names.values())) == len(names)
    assert all(accounts.SIGN_IN_NAME.fullmatch(n) for n in names.values())
    synth_names = {s.sign_in_name for s in synth.build_plan(tenants=1).tenants[0].staff}
    assert {"owner.synth-a", "teacher6a.synth-a"} <= synth_names


def test_FR_DEMO_047_people_added_during_a_demo_get_the_short_ending_too() -> None:
    for generation in (1, 12):
        code = demo.code_for(generation)
        assert accounts.school_suffix(code) == f".{demo.SIGN_IN_SUFFIX}"
    assert accounts.school_suffix("demo-public-school") == ".demo-public-school"
    assert accounts.school_suffix("synth-a") == ".synth-a"


def test_FR_DEMO_046_operators_sign_in_with_a_short_address() -> None:
    assert [s.email for s in synth.operator_plan()] == [
        "operator.owner@example.invalid",
        "operator.engineer@example.invalid",
        "operator.support@example.invalid",
        "operator.billing@example.invalid",
        "operator.viewer@example.invalid",
    ]


# --- the password and the guards -----------------------------------------------------------------


def test_FR_DEMO_046_the_documented_password_is_one_the_product_accepts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert screen_password(synthetic.DEFAULT_PASSWORD).accepted
    assert synthetic.demo_password() == synthetic.DEFAULT_PASSWORD
    own = get_settings().model_copy(update={"demo_password": SecretStr("violet-kettle-morning")})
    monkeypatch.setattr(synthetic, "get_settings", lambda: own)
    assert synthetic.demo_password() == "violet-kettle-morning"
    weak = own.model_copy(update={"demo_password": SecretStr("password1234")})
    monkeypatch.setattr(synthetic, "get_settings", lambda: weak)
    with pytest.raises(synthetic.SyntheticAccountError) as refused:
        synthetic.demo_password()
    assert "password1234" not in str(refused.value)


@pytest.mark.parametrize("env", [Environment.STAGING, Environment.PROD])
def test_FR_DEMO_046_refused_outside_local_and_ci(
    env: Environment, monkeypatch: pytest.MonkeyPatch
) -> None:
    there = get_settings().model_copy(update={"env": env})
    out, err = io.StringIO(), io.StringIO()
    assert sign_ins.main(settings=there, stdout=out, stderr=err) == seed_demo.EXIT_REFUSED == 2
    assert "disabled outside local/ci" in err.getvalue()
    monkeypatch.setattr(synthetic, "get_settings", lambda: there)
    monkeypatch.setattr(platform_synthetic, "get_settings", lambda: there)
    person = synthetic.MadeUpPerson("operator", "x@example.invalid", "Synthetic Person")
    for call in (
        synthetic.demo_password,
        lambda: synthetic.ensure_accounts([person]),
        lambda: synthetic.relink_staff([(uuid.uuid4(), "x")]),
        platform_synthetic.operators_by_email,
        lambda: platform_synthetic.link_operator(uuid.uuid4(), email="x", subject="y"),
    ):
        with pytest.raises(Forbidden):
            call()


@pytest.mark.parametrize("name", ["demo_password", "email_outbox_dir"])
def test_FR_DEMO_046_049_staging_and_prod_do_not_start_with_the_local_settings(name: str) -> None:
    value: Any = SecretStr("green-mango-tree") if name == "demo_password" else Path("x")
    with pytest.raises(ValueError, match=f"SOS_{name.upper()} must not be set in prod"):
        Settings(
            env=Environment.PROD,
            key_wrapper=KeyWrapperKind.KMS,
            database_url=SecretStr(
                "postgresql+psycopg://sos_app:secret@db.internal/schoolos?sslmode=verify-full"
            ),
            platform_database_url=SecretStr(
                "postgresql+psycopg://sos_platform:secret@db.internal/schoolos?sslmode=verify-full"
            ),
            service_token_key=SecretStr("x" * 48),
            **{name: value},
        )


# --- against the database ------------------------------------------------------------------------


@dataclass
class World:
    school: TenantPlan
    wrapper: LocalDevKeyWrapper
    app: Any

    def sign_in(self, name: str, realm: str = "staff") -> Any:
        """A fresh address each time: the suite shares one throttle."""
        return A.Bff(self.app, A.new_address()).sign_in(name, synthetic.DEFAULT_PASSWORD, realm)


def _seed(school: TenantPlan, wrapper: LocalDevKeyWrapper) -> None:
    seeder.seed_tenant(school, wrapper=wrapper, owner_bootstrap=seeder.PlatformOwnerBootstrap())


@pytest.fixture(scope="module")
def world(admin_engine: Engine, app_engine: Engine, platform_engine: Engine) -> Iterator[World]:
    set_kv_store(InMemoryKV())
    storage.set_object_store(DOCUMENTS.MemoryStore())
    ring = crypto._keyring
    wrapper = LocalDevKeyWrapper(CI_SETTINGS)
    crypto.set_key_wrapper(wrapper)
    above = max((t.generation for t in seed_demo.demo_tenants()), default=0) + 1
    school = demo.build_demo_plan(generation=above).tenants[0]
    _seed(school, wrapper)
    try:
        yield World(school, wrapper, create_app())
    finally:
        live = [t for t in seed_demo.demo_tenants() if t.generation >= above]
        seed_demo.reset(live, wrapper=wrapper)
        crypto._keyring = ring
        storage.set_object_store(None)
        set_kv_store(None)


def _one(admin: Engine, sql: str, **params: Any) -> Any:
    with admin.connect() as c:
        return c.execute(text(sql), params).scalar_one()


@pytest.fixture
def as_migrator(test_database: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """``scripts/dev.py`` gives the migrator's URL to the seeders."""
    with_url = get_settings().model_copy(
        update={"migrator_database_url": SecretStr(test_database.migrator_url)}
    )
    monkeypatch.setattr(synthetic, "get_settings", lambda: with_url)


@pytest.mark.db
def test_FR_DEMO_046_everybody_has_a_real_account_of_their_own(
    world: World, admin_engine: Engine
) -> None:
    with admin_engine.connect() as c:
        rows = c.execute(
            text(
                "SELECT a.sign_in_name, a.email_confirmed_at, c.password_hash, c.one_time "
                "FROM core.memberships m JOIN core.users u ON u.id = m.user_id "
                "JOIN auth.accounts a ON a.id::text = u.idp_subject "
                "JOIN auth.credentials c ON c.account_id = a.id "
                "WHERE m.tenant_id = :t AND u.idp_issuer = :i"
            ),
            {"t": world.school.tenant_id, "i": get_settings().staff_issuer},
        ).all()
    assert {r.sign_in_name for r in rows} == {s.sign_in_name for s in world.school.staff}
    assert all(r.email_confirmed_at is not None and not r.one_time for r in rows)
    # One salt and one real Argon2 computation per person, although the password is the same.
    assert len({r.password_hash for r in rows}) == len(rows) == len(world.school.staff)
    assert all(r.password_hash.startswith("$argon2id$v=19$m=19456,t=2,p=1$") for r in rows)


@pytest.mark.db
def test_FR_DEMO_046_the_demo_people_sign_in_with_the_documented_password(world: World) -> None:
    for name in ("accounts.demo", "teacher6a.demo", "exams.demo"):
        res = world.sign_in(name)
        assert res.status_code == 200, res.text
        assert res.json()["status"] == "signed_in"
    # The owner needs two-step sign-in, here as in production (SOS_AUTH_LOCAL_MFA=required).
    assert world.sign_in("owner.demo").json()["status"] == "mfa_setup_required"
    by_mail = next(s.email for s in world.school.staff if s.role == "accountant")
    assert world.sign_in(by_mail).json()["status"] == "signed_in"


@pytest.mark.db
def test_FR_DEMO_046_a_run_puts_right_what_was_tried_and_writes_nothing_otherwise(
    world: World, admin_engine: Engine
) -> None:
    subjects = sign_ins.prepare_school(world.school.tenant_id, world.school.staff)
    clerk = next(s for s in world.school.staff if s.sign_in_name == "clerk1.demo")
    stamp = "SELECT max(set_at) FROM auth.credentials WHERE account_id = ANY(:ids)"
    ids = [uuid.UUID(s) for s in subjects.values()]
    before = _one(admin_engine, stamp, ids=ids)
    assert sign_ins.prepare_school(world.school.tenant_id, world.school.staff) == subjects
    assert _one(admin_engine, stamp, ids=ids) == before

    account = uuid.UUID(subjects[clerk.email])
    accounts.issue_one_time_password(account, actor=SYSTEM)
    accounts.disable_account(account, actor=SYSTEM)
    assert world.sign_in("clerk1.demo").status_code == 401
    assert sign_ins.prepare_school(world.school.tenant_id, world.school.staff) == subjects
    assert world.sign_in("clerk1.demo").json()["status"] == "signed_in"

    # A phone that only the last demonstration had, and a pause after wrong passwords.
    bff = A.Bff(world.app, "127.0.0.1")
    token = bff.signed_in("clerk1.demo", synthetic.DEFAULT_PASSWORD)["access_token"]
    bff.enrol(token)
    assert world.sign_in("clerk1.demo").json()["status"] == "mfa_required"
    while (last := bff.sign_in("clerk2.demo", "not-the-password")).status_code == 401:
        pass
    assert last.status_code == 429
    assert bff.sign_in("clerk2.demo", synthetic.DEFAULT_PASSWORD).status_code == 429
    assert sign_ins.prepare_school(world.school.tenant_id, world.school.staff) == subjects
    assert world.sign_in("clerk1.demo").json()["status"] == "signed_in"
    assert bff.sign_in("clerk2.demo", synthetic.DEFAULT_PASSWORD).json()["status"] == "signed_in"


@pytest.mark.db
def test_FR_DEMO_047_the_short_names_go_to_the_newest_demo_school(
    world: World, admin_engine: Engine, as_migrator: None
) -> None:
    generation = demo.generation_of(world.school.code)
    assert generation is not None
    newer = demo.build_demo_plan(generation=generation + 1).tenants[0]
    old_owner = _subject(admin_engine, world.school.owner.email)
    _seed(newer, world.wrapper)
    assert accounts.get_account(uuid.UUID(old_owner)) is None
    now = accounts.account_by_sign_in_name("owner.demo")
    assert now is not None
    assert now.subject == _subject(admin_engine, newer.owner.email)
    assert world.sign_in("accounts.demo").json()["status"] == "signed_in"
    # The older school is still there: at the next start its people have names of their own.
    sign_ins.prepare_everybody()
    res = world.sign_in(f"accounts.{world.school.code}")
    assert res.json()["status"] == "signed_in"
    assert accounts.account_by_sign_in_name("owner.demo") == now
    # A reset deletes the accounts with the school, and the older one gets the short names back.
    seed_demo.reset(
        [t for t in seed_demo.demo_tenants() if t.code == newer.code], wrapper=world.wrapper
    )
    assert accounts.get_account(now.id) is None
    sign_ins.prepare_everybody()
    again = accounts.account_by_sign_in_name("owner.demo")
    assert again is not None
    assert again.subject == _subject(admin_engine, world.school.owner.email)


def _subject(admin: Engine, email: str) -> str:
    return str(_one(admin, "SELECT idp_subject FROM core.users WHERE email = :e", e=email))


@pytest.mark.db
def test_FR_DEMO_047_a_name_of_somebody_else_is_never_taken(world: World) -> None:
    tag = uuid.uuid4().hex[:8]
    real = accounts.create_account(
        realm="staff", display_name="Synthetic Person", actor=SYSTEM, sign_in_name=f"owner.{tag}"
    )
    person = synthetic.MadeUpPerson(
        "staff", f"owner.1@{tag}.example.invalid", "Synthetic Person", f"owner.{tag}"
    )
    with pytest.raises(synthetic.SyntheticAccountError, match="did not make"):
        synthetic.ensure_accounts([person])
    assert accounts.get_account(real.id) is not None
    outside = synthetic.MadeUpPerson("staff", "a@example.test", "Synthetic", f"a.{tag}")
    with pytest.raises(synthetic.SyntheticAccountError, match=r"example\.invalid"):
        synthetic.ensure_accounts([outside])


@pytest.mark.db
def test_FR_DEMO_048_people_seeded_by_an_older_version_sign_in_without_a_reset(
    world: World, admin_engine: Engine, as_migrator: None
) -> None:
    """The state of a database from before ADR-0080: identities of the sign-in stub, no accounts."""
    with admin_engine.begin() as c:
        ids: Any = c.execute(
            text(
                "SELECT u.idp_subject FROM core.users u JOIN core.memberships m "
                "ON m.user_id = u.id WHERE m.tenant_id = :t"
            ),
            {"t": world.school.tenant_id},
        ).scalars()
        c.execute(text("DELETE FROM auth.accounts WHERE id::text = ANY(:i)"), {"i": list(ids)})
        c.execute(
            text(
                "UPDATE core.users u SET idp_issuer = :i, idp_subject = 'synthetic|' || "
                "u.email::text FROM core.memberships m "
                "WHERE m.user_id = u.id AND m.tenant_id = :t"
            ),
            {"t": world.school.tenant_id, "i": STUB_ISSUER},
        )
    assert world.sign_in("accounts.demo").status_code == 401
    out = io.StringIO()
    assert sign_ins.main(stdout=out, stderr=io.StringIO()) == 0
    assert json.loads(out.getvalue())["staff"] >= len(world.school.staff)
    tokens = world.sign_in("accounts.demo").json()["tokens"]
    me = A.Bff(world.app, A.new_address()).call("GET", "/me", token=tokens["access_token"])
    assert me.status_code == 200, me.text
    assert me.json()["tenant_id"] == str(world.school.tenant_id)
    # The grant the move needed is gone again (ADR-0013: nobody may rewrite an identity).
    assert not _one(
        admin_engine,
        "SELECT has_column_privilege('sos_definer', 'core.users', 'idp_subject', 'UPDATE')",
    )


@pytest.mark.db
def test_FR_DEMO_048_operators_move_to_their_account_and_new_address(
    world: World, admin_engine: Engine
) -> None:
    spec = synth.operator_plan()[4]  # platform_viewer
    with admin_engine.begin() as c:
        c.execute(
            text("UPDATE platform.operators SET email = 'gone-' || id WHERE email = ANY(:e)"),
            {"e": [spec.email, spec.former_email]},
        )
        c.execute(
            text(
                "INSERT INTO platform.operators (id, idp_subject, email, display_name, status, "
                "mfa_enrolled) VALUES (:i, :s, :e, 'Synthetic Viewer', 'active', true)"
            ),
            {"i": uuid.uuid4(), "s": f"synthetic|{uuid.uuid4()}", "e": spec.former_email},
        )
    subject = sign_ins.prepare_operators([spec])[spec.email]
    row = platform_synthetic.operators_by_email()[spec.email]
    assert row.subject == subject
    assert spec.former_email not in platform_synthetic.operators_by_email()
    assert world.sign_in(spec.email, "operator").json()["status"] == "mfa_setup_required"
    with admin_engine.begin() as c:  # the other suites seed an operator of their own
        c.execute(
            text("UPDATE platform.operators SET email = 'gone-' || id WHERE id = :i"), {"i": row.id}
        )
    with admin_engine.begin() as c:  # an operator who is not made up is never touched
        real: uuid.UUID = c.execute(
            text(
                "INSERT INTO platform.operators (id, idp_subject, email, display_name, status, "
                "mfa_enrolled) VALUES (:i, :s, :e, 'Synthetic', 'active', true) RETURNING id"
            ),
            {"i": uuid.uuid4(), "s": uuid.uuid4().hex, "e": f"{uuid.uuid4().hex}@example.test"},
        ).scalar_one()
    with pytest.raises(Forbidden):
        platform_synthetic.link_operator(real, email="x@example.invalid", subject="y")
