"""A failed demo run never leaves a school stuck (FR-DEMO-039, FR-DEMO-040). Synthetic data only.

- FR-DEMO-039: a demo school left in ``provisioning`` (the school row registered, the keys and
  roles rolled back) is retired by ``--reset`` through the lifecycle (initialise, activate,
  offboard, purge), and a plain run retires such generations older than the live one.
- FR-DEMO-040: a run that stopped after the owner invite (provisioning, owner ``invited``) is
  finished by the next run instead of failing on every re-run.

The session database is shared: generations are taken above every demo school already there.
"""

from __future__ import annotations

import importlib.util
import sys
import uuid
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest
from pydantic import SecretStr
from sqlalchemy import Engine, text

from app.authz.kv import InMemoryKV, set_kv_store
from app.core.config import Environment, KeyWrapperKind, Settings
from app.core.crypto import LocalDevKeyWrapper
from app.core.db import platform_session
from app.devtools import demo, seeder, sign_ins
from app.devtools import seed_demo as cli
from app.devtools.plan import StaffSpec, TenantPlan
from app.documents import storage
from app.platform import service as platform_service
from app.students import crypto
from app.tenancy import service as tenancy
from app.tenancy.schemas import TenantProvisionIn

CI_SETTINGS = Settings(
    env=Environment.CI,
    key_wrapper=KeyWrapperKind.LOCAL_DEV,
    local_dev_master_key=SecretStr("synthetic-ci-master-key-0123456789abcdef"),
)


def _documents_support() -> ModuleType:
    name = "sos_test_documents_support_demo"
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[1] / "documents" / "support.py"
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def _t(generation: int, status: str) -> cli.DemoTenant:
    return cli.DemoTenant(uuid.uuid4(), demo.code_for(generation), generation, status)


def test_FR_DEMO_039_stale_is_provisioning_older_than_the_live_one() -> None:
    g1, g2, g3 = _t(1, "provisioning"), _t(2, "offboarding"), _t(3, "active")
    assert cli.stale([g1, g2, g3]) == [g1]
    # The newest live generation is the one a plain run resumes: never stale.
    g4 = _t(4, "provisioning")
    assert cli.stale([g1, g3, g4]) == [g1]
    assert cli.stale([g4]) == []
    assert cli.stale([]) == []


def test_FR_DEMO_039_reset_includes_provisioning() -> None:
    assert "provisioning" in cli.RESETTABLE
    assert cli.next_generation([_t(1, "provisioning"), _t(2, "active")], after_reset=True) == 3


def test_FR_DEMO_043_failure_messages_say_what_to_do() -> None:
    assert "Run make demo-reset" in cli.NEXT_STEP
    assert "Start Docker Desktop" in cli.DB_STEP


def _register(plan: TenantPlan) -> None:
    data = TenantProvisionIn(
        code=plan.code, name=plan.name, boards=list(plan.boards), plan_tier="shared"
    )
    with platform_session() as pdb:
        tenancy.register_tenant(pdb, data, tenant_id=plan.tenant_id)


def _status(admin: Engine, tenant_id: uuid.UUID) -> str:
    with admin.connect() as c:
        return str(
            c.execute(
                text("SELECT status FROM core.tenants WHERE id = :t"), {"t": tenant_id}
            ).scalar_one()
        )


def _next_plan() -> TenantPlan:
    known = [t.generation for t in cli.demo_tenants()]
    return demo.build_demo_plan(generation=max(known, default=0) + 1).tenants[0]


@pytest.fixture
def wrapper(
    admin_engine: Engine, app_engine: Engine, platform_engine: Engine
) -> Iterator[LocalDevKeyWrapper]:
    set_kv_store(InMemoryKV())
    storage.set_object_store(_documents_support().MemoryStore())
    key_wrapper = LocalDevKeyWrapper(CI_SETTINGS)
    crypto.set_key_wrapper(key_wrapper)
    yield key_wrapper
    storage.set_object_store(None)
    set_kv_store(None)


@pytest.mark.db
def test_FR_DEMO_039_reset_retires_a_school_stuck_in_provisioning(
    admin_engine: Engine, wrapper: LocalDevKeyWrapper
) -> None:
    school = _next_plan()
    _register(school)  # what the failed first run left: no key, no roles, no members
    stuck = [t for t in cli.demo_tenants() if t.tenant_id == school.tenant_id]
    assert [t.status for t in stuck] == ["provisioning"]

    done = cli.reset(stuck, wrapper=wrapper)

    assert [r["code"] for r in done] == [school.code]
    assert _status(admin_engine, school.tenant_id) == "offboarding"
    left = tenancy.verify_tenant_purged(school.tenant_id)
    assert not left.rows
    assert not left.objects
    with admin_engine.connect() as c:
        actions: set[str] = set(
            c.execute(
                text("SELECT action FROM audit.events WHERE tenant_id = :t"),
                {"t": school.tenant_id},
            ).scalars()
        )
    assert "tenant.key.created" in actions  # each lifecycle step audited by its service


@pytest.mark.db
def test_FR_DEMO_039_reset_without_a_wrapper_fails_closed(
    admin_engine: Engine, wrapper: LocalDevKeyWrapper
) -> None:
    school = _next_plan()
    _register(school)
    stuck = [t for t in cli.demo_tenants() if t.tenant_id == school.tenant_id]
    with pytest.raises(RuntimeError, match="key wrapper"):
        cli.reset(stuck)
    assert _status(admin_engine, school.tenant_id) == "provisioning"
    cli.reset(stuck, wrapper=wrapper)  # leave nothing provisioning behind


class _MustNotRun:
    def __call__(self, tenant_id: uuid.UUID, spec: StaffSpec, subject: str) -> None:
        raise AssertionError("the owner was already invited: the bootstrap must not run again")


@pytest.mark.db
def test_FR_DEMO_040_a_run_stopped_after_the_owner_invite_is_finished(
    admin_engine: Engine, wrapper: LocalDevKeyWrapper
) -> None:
    school = _next_plan()
    _register(school)
    tenancy.initialise_tenant(school.tenant_id, wrapper=wrapper)
    subjects = sign_ins.prepare_school(school.tenant_id, school.staff)
    with platform_session() as pdb:  # step 1 of PlatformOwnerBootstrap, then the run stopped
        platform_service.invite_school_owner(
            pdb,
            tenant_id=school.tenant_id,
            subject=subjects[school.owner.email],
            display_name=school.owner.display_name,
            email=school.owner.email,
            language=school.owner.preferred_language,
        )
    assert _status(admin_engine, school.tenant_id) == "provisioning"

    summary = seeder.seed_tenant(school, wrapper=wrapper, owner_bootstrap=_MustNotRun())

    assert _status(admin_engine, school.tenant_id) == "active"
    assert summary.counts["members_active"] == summary.counts["members"]
    stuck = [t for t in cli.demo_tenants() if t.tenant_id == school.tenant_id]
    cli.reset(stuck, wrapper=wrapper)
    assert _status(admin_engine, school.tenant_id) == "offboarding"
