"""``make seed-synthetic`` fills the first school's staff register, compliance register and
committees (FR-SEED-017..019; docs/12 §3). Synthetic data only (invariant 11).

One dataset (a single school, staff only, no control plane) is seeded with a unique code prefix,
then :func:`app.devtools.records_seeder.seed_records` runs twice to prove that a second run adds
nothing. Rows are read back through the owning services as the office admin.
"""

from __future__ import annotations

import io
import json
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import pytest
from pydantic import SecretStr
from sqlalchemy import Engine

from app.audit import service as audit
from app.authz.kv import InMemoryKV, set_kv_store
from app.compliance import committees
from app.compliance import service as compliance
from app.core.config import Environment, KeyWrapperKind, Settings
from app.core.crypto import LocalDevKeyWrapper
from app.core.db import tenant_session
from app.devtools import plan as synth
from app.devtools import records_seeder, seeder
from app.devtools import seed_synthetic as cli
from app.staff import service as staff

pytestmark = pytest.mark.db

SEED = 37
CI_SETTINGS = Settings(
    env=Environment.CI,
    key_wrapper=KeyWrapperKind.LOCAL_DEV,
    local_dev_master_key=SecretStr("synthetic-ci-master-key-0123456789abcdef"),
)


@dataclass
class Seeded:
    plan: synth.TenantPlan
    first: dict[str, int]
    second: dict[str, int]
    counts: dict[str, int]


@pytest.fixture(scope="module")
def seeded(admin_engine: Engine, app_engine: Engine, platform_engine: Engine) -> Iterator[Seeded]:
    set_kv_store(InMemoryKV())
    prefix = f"r{uuid.uuid4().hex[:8]}"
    argv = [
        *("--code-prefix", prefix, "--seed", str(SEED), "--tenants", "1"),
        *("--no-school-records", "--no-operations", "--no-control-plane", "--no-admissions"),
    ]
    try:
        out, err = io.StringIO(), io.StringIO()
        code = cli.main(
            argv,
            settings=CI_SETTINGS,
            stdout=out,
            stderr=err,
            wrapper=LocalDevKeyWrapper(CI_SETTINGS),
            owner_bootstrap=seeder.PlatformOwnerBootstrap(),
        )
        assert code == 0, err.getvalue()
        school = synth.build_plan(seed=SEED, code_prefix=prefix, tenants=1).tenants[0]
        first = records_seeder.seed_records(school, seed=SEED)
        second = records_seeder.seed_records(school, seed=SEED)
        yield Seeded(school, first, second, records_seeder.counts(school))
    finally:
        set_kv_store(None)


def _office(school: synth.TenantPlan) -> Any:
    return seeder.actor(school, "office_admin")


def test_FR_SEED_017_staff_register_with_and_without_logins(seeded: Seeded) -> None:
    assert seeded.first["staff_register_settings"] == 1
    assert seeded.first["staff_members"] == len(records_seeder.STAFF) == 9
    assert seeded.first["staff_trainings"] == len(records_seeder.TRAININGS)
    assert seeded.counts["staff.working"] == 8
    assert seeded.counts["staff.left"] == 1
    assert seeded.counts["staff.without_login"] == 4
    actor = _office(seeded.plan)
    with tenant_session(seeded.plan.tenant_id, actor.user_id) as session:
        register = staff.register(session, actor.ctx)
        linked = [r for r in register.items if r.login is not None]
        assert len(linked) == 4
        assert all(r.phone_last4 is None for r in register.items)
        teaching = [r for r in register.items if r.category == "teaching" and r.working]
        assert sum(1 for r in teaching if not r.udise_missing) == 1
        states = {s.state for r in register.items if r.safety is not None for s in [r.safety]}
        assert {"clear", "due_soon", "lapsed", "pending", "missing"} <= states
        trainings = staff.trainings(session, actor.ctx).items
        assert {t.topic for t in trainings} >= {"child_protection", "fire_safety", "first_aid"}
        assert all(t.attendees > 0 for t in trainings)


def test_FR_SEED_018_compliance_register_in_every_state(seeded: Seeded) -> None:
    assert seeded.first["compliance_certificates"] == len(records_seeder.CERTIFICATES)
    for state in ("valid", "expiring", "expired", "no_expiry"):
        assert seeded.counts[f"compliance.{state}"] == 1, state
    actor = _office(seeded.plan)
    with tenant_session(seeded.plan.tenant_id, actor.user_id) as session:
        register = compliance.register(session, actor.ctx)
    held = [r for r in register.rows if r.certificate is not None]
    assert all(r.certificate and r.certificate.reference_no for r in held)
    assert register.counts.missing > 0  # the rest of the catalogue stays to be recorded


def test_FR_SEED_019_committees_with_members_and_meetings(seeded: Seeded) -> None:
    assert seeded.first["committees"] == len(records_seeder.COMMITTEES) == 2
    assert seeded.first["committee_meetings"] == 2
    assert seeded.counts["committees"] == 2
    actor = _office(seeded.plan)
    with tenant_session(seeded.plan.tenant_id, actor.user_id) as session:
        overview = committees.overview(session, actor.ctx)
        by_kind = {c.kind: c for c in overview.items}
        safety = by_kind["school_safety_committee"]
        pta = by_kind["parent_teacher_association"]
        assert safety.meeting_state == "ok"
        assert safety.composition_state == "ok"
        assert pta.meeting_state == "overdue"
        assert pta.term_state == "ending"
        assert pta.composition_state == "ok"
        detail = committees.detail(session, actor.ctx, safety.id)
    assert {m.category for m in detail.members} == {"staff", "parent"}
    assert all(not m.has_phone for m in detail.members)
    assert detail.meetings[0].action_points


def test_FR_SEED_010_second_records_run_adds_nothing(seeded: Seeded) -> None:
    assert not any(seeded.second.values()), seeded.second


def test_FR_SEED_011_records_audit_chain_verifies(seeded: Seeded) -> None:
    with tenant_session(seeded.plan.tenant_id) as session:
        result = audit.verify_chain(session, seeded.plan.tenant_id)
    assert result.ok, result


def test_SEC_008_records_summary_has_no_names(seeded: Seeded) -> None:
    printed = json.dumps(seeded.first) + json.dumps(seeded.counts)
    names = set(records_seeder._typed_names(seeded.plan, SEED, "staff", 9))
    names |= {s.display_name for s in seeded.plan.staff}
    for name in names:
        assert name not in printed, name
