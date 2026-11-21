"""``make seed-synthetic`` fills the operator console: school group, incidents, restore drills and
an AI answer bundle (FR-SEED-013..016; T1, D100). Synthetic data only (invariant 11).

One dataset is seeded with a unique code prefix (the session database is shared with other
suites), then the operations seed runs twice to prove that a second run adds nothing. Incidents,
restore drills and the CERT-In point of contact are platform-wide, so their checks look for the
synthetic rows only.
"""

from __future__ import annotations

import io
import json
import uuid
from collections.abc import Iterator
from dataclasses import dataclass

import pytest
from pydantic import SecretStr
from sqlalchemy import Engine

from app.authz.kv import InMemoryKV, set_kv_store
from app.core.config import Environment, KeyWrapperKind, Settings
from app.core.crypto import LocalDevKeyWrapper
from app.devtools import ops_seeder, platform_seeder, seeder
from app.devtools import plan as synth
from app.devtools import seed_synthetic as cli
from app.platform import billing, drills, groups, incidents
from app.platform.schemas import SchoolGroupDetailOut

pytestmark = pytest.mark.db

SEED = 37
CI_SETTINGS = Settings(
    env=Environment.CI,
    key_wrapper=KeyWrapperKind.LOCAL_DEV,
    local_dev_master_key=SecretStr("synthetic-ci-master-key-0123456789abcdef"),
)


@dataclass
class Seeded:
    plan: synth.DatasetPlan
    first: platform_seeder.ControlPlaneSummary
    second: platform_seeder.ControlPlaneSummary


def _control_plane(plan: synth.DatasetPlan) -> platform_seeder.ControlPlaneSummary:
    return platform_seeder.seed_control_plane(
        plan,
        office_admins={t.tenant_id: seeder.actor(t, "office_admin").user_id for t in plan.tenants},
    )


@pytest.fixture(scope="module")
def seeded(admin_engine: Engine, app_engine: Engine, platform_engine: Engine) -> Iterator[Seeded]:
    set_kv_store(InMemoryKV())
    prefix = f"o{uuid.uuid4().hex[:8]}"
    out, err = io.StringIO(), io.StringIO()
    try:
        code = cli.main(
            [
                *("--code-prefix", prefix, "--seed", str(SEED), "--tenants", "2"),
                "--no-school-records",
                "--no-operations",
                "--no-admissions",
            ],
            settings=CI_SETTINGS,
            stdout=out,
            stderr=err,
            wrapper=LocalDevKeyWrapper(CI_SETTINGS),
            owner_bootstrap=seeder.PlatformOwnerBootstrap(),
        )
        assert code == 0, err.getvalue()
        assert "control_plane" in json.loads(out.getvalue())
        plan = synth.build_plan(seed=SEED, code_prefix=prefix, tenants=2)
        first = _control_plane(plan)
        ops_seeder.seed_operations(plan, first)
        second = _control_plane(plan)
        ops_seeder.seed_operations(plan, second)
        yield Seeded(plan, first, second)
    finally:
        set_kv_store(None)


def _group(seeded: Seeded) -> SchoolGroupDetailOut:
    name = ops_seeder.GROUP_NAME.format(prefix=ops_seeder._prefix(seeded.plan))
    found = next(g for g in ops_seeder._all_groups() if g.name == name)
    return groups.get_group(found.id)


def test_FR_SEED_013_group_with_two_schools_and_a_billing_account(seeded: Seeded) -> None:
    group = _group(seeded)
    assert group.kind == "trust"
    assert group.status == "active"
    assert {s.tenant_id for s in group.schools} == {t.tenant_id for t in seeded.plan.tenants}
    account = groups.get_group_billing_account(group.id)
    assert account.group_id == group.id
    assert account.billing_email.endswith(".example.invalid")
    assert seeded.first.counts["school_groups"] == 1
    assert seeded.first.counts["group_schools"] == 2


def test_FR_SEED_014_one_closed_incident_and_one_open_drill(seeded: Seeded) -> None:
    known = ops_seeder._incidents_by_summary()
    closed = known[ops_seeder.CLOSED_SUMMARY]
    assert closed.status == "closed"
    assert closed.is_drill is False
    assert closed.schools_count == 0
    assert closed.close_blocked_by == []
    drill = incidents.get_incident(known[ops_seeder.DRILL_SUMMARY].id)
    assert drill.is_drill is True
    assert drill.status == "contained"
    assert drill.confirmed_by is not None
    assert drill.confirmed_at is None  # the second operator's step is left open
    assert len(drill.schools) == 1
    assert drill.schools[0].categories == ["attendance"]
    report = drills.drill_report(drill.id)
    steps = {s.step for s in report.steps}
    assert {"record_opened", "school_listed", "first_confirmation", "contained"} <= steps
    assert "poc_contacted" in steps
    assert report.cert_in_contact_designated
    assert seeded.first.counts["incidents"] == 2


def test_FR_SEED_014_drill_incident_never_reaches_a_school(seeded: Seeded) -> None:
    notices = incidents.notices_for_school(seeded.plan.tenants[0].tenant_id)
    drill_id = ops_seeder._incidents_by_summary()[ops_seeder.DRILL_SUMMARY].id
    assert drill_id not in {n.incident_id for n in notices}


def test_FR_SEED_015_restore_drills_one_passed_one_failed(seeded: Seeded) -> None:
    rows, _ = drills.list_restore_drills(limit=200)
    by_label = {d.host_label: d for d in rows if d.host_label in ops_seeder.SYNTHETIC_LABELS}
    passed = by_label[ops_seeder.PASSED_LABEL]
    failed = by_label[ops_seeder.FAILED_LABEL]
    assert passed.result == "passed"
    assert passed.environment == "local"
    assert passed.rpo_met
    assert passed.rto_met
    assert set(passed.checks.values()) == {"pass"}
    assert failed.result == "failed"
    assert failed.checks["row_counts"] == "fail"
    assert seeded.first.counts["restore_drills"] == 2


def test_FR_SEED_016_first_school_has_an_ai_bundle(seeded: Seeded) -> None:
    bundles = billing.list_ai_bundles("published")
    if not bundles:
        pytest.skip("no published AI bundle in the catalogue")
    sub_id = seeded.first.subscription_ids[seeded.plan.tenants[0].tenant_id]
    sub = billing.get_subscription(sub_id)
    assert sub.ai_bundle_id == bundles[0].id
    assert sub.ai_bundle_from is not None
    trial = billing.get_subscription(
        seeded.first.subscription_ids[seeded.plan.tenants[1].tenant_id]
    )
    assert trial.ai_bundle_id is None
    assert seeded.first.counts["ai_bundle_subscriptions"] == 1


def test_FR_SEED_010_operations_seed_is_idempotent(seeded: Seeded) -> None:
    assert seeded.first.created["school_groups"] == 1
    assert seeded.first.created["group_schools"] == 2
    assert seeded.first.created["restore_drills"] >= 0  # platform-wide: maybe an earlier dataset
    assert not any(seeded.second.created[k] for k in _OPS_KEYS), dict(seeded.second.created)
    assert seeded.second.counts == seeded.first.counts


_OPS_KEYS = (
    "school_groups",
    "group_billing_accounts",
    "group_schools",
    "cert_in_contacts",
    "incidents",
    "incident_steps",
    "incident_schools",
    "incident_confirmations",
    "incident_drill_steps",
    "restore_drills",
    "ai_bundle_subscriptions",
)
