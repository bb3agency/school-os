"""``make seed-synthetic`` fills the control plane and the admissions desk (FR-SEED-001..012;
docs/12 §3). Synthetic data only (invariant 11).

One dataset is seeded per module with a unique code prefix (the session database is shared with
other suites) and seeded again to prove that a second run adds nothing. Operators, plans and
announcements are shared by every synthetic dataset, so their checks look for the synthetic rows
only and never assume an empty control plane.
"""

from __future__ import annotations

import datetime as dt
import io
import json
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import pytest
from pydantic import SecretStr
from sqlalchemy import Engine, text

from app.audit import service as audit
from app.authz.kv import InMemoryKV, set_kv_store
from app.core.config import Environment, KeyWrapperKind, Settings
from app.core.crypto import LocalDevKeyWrapper
from app.core.db import platform_session, tenant_session
from app.core.errors import Forbidden
from app.devtools import admissions_seeder, platform_seeder, seeder
from app.devtools import plan as synth
from app.devtools import seed_synthetic as cli
from app.platform import billing, synthetic, tenants
from app.platform.common import Actor, today_ist
from app.platform.permissions import catalog

pytestmark = pytest.mark.db

SEED = 31
CI_SETTINGS = Settings(
    env=Environment.CI,
    key_wrapper=KeyWrapperKind.LOCAL_DEV,
    local_dev_master_key=SecretStr("synthetic-ci-master-key-0123456789abcdef"),
)


def _run(*args: str, settings: Settings = CI_SETTINGS) -> tuple[int, dict[str, Any], str]:
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        list(args),
        settings=settings,
        stdout=out,
        stderr=err,
        wrapper=LocalDevKeyWrapper(CI_SETTINGS),
        owner_bootstrap=seeder.PlatformOwnerBootstrap(),
    )
    return code, (json.loads(out.getvalue()) if out.getvalue() else {}), err.getvalue()


@dataclass
class Seeded:
    plan: synth.DatasetPlan
    first: dict[str, Any]
    second: dict[str, Any]


@pytest.fixture(scope="module")
def seeded(admin_engine: Engine, app_engine: Engine, platform_engine: Engine) -> Iterator[Seeded]:
    set_kv_store(InMemoryKV())
    prefix = f"c{uuid.uuid4().hex[:8]}"
    argv = ("--code-prefix", prefix, "--seed", str(SEED), "--tenants", "2")
    try:
        code, first, err = _run(*argv)
        assert code == 0, err
        code, second, err = _run(*argv)
        assert code == 0, err
        yield Seeded(synth.build_plan(seed=SEED, code_prefix=prefix, tenants=2), first, second)
    finally:
        set_kv_store(None)


# --- what a fresh stack shows -------------------------------------------------------------------


def test_FR_SEED_001_one_active_operator_per_platform_role(seeded: Seeded) -> None:
    counts = seeded.first["control_plane"]["counts"]
    roles = list(catalog().roles)
    assert counts["operators"] == counts["operators_active"] == len(roles) == 5
    by_email = {o.email: o for o in platform_seeder._all_operators()}
    for spec in synth.operator_plan(seed=SEED):
        row = by_email[spec.email]
        assert row.status == "active"
        assert spec.role in row.roles
        assert spec.subject == f"synthetic|operator|{spec.role}|1"
        assert spec.email.endswith("@operator.example.invalid")


def test_FR_SEED_002_plans_one_published_one_draft(seeded: Seeded) -> None:
    counts = seeded.first["control_plane"]["counts"]
    assert counts["plans"] >= 2
    statuses = {(p.code, p.status) for p in billing.list_plans()}
    assert (platform_seeder.PUBLISHED_PLAN, "published") in statuses
    assert (platform_seeder.DRAFT_PLAN, "draft") in statuses


def test_FR_SEED_003_schools_are_on_the_operator_schools_list(seeded: Seeded) -> None:
    listed, _ = tenants.list_tenants(q=seeded.plan.tenants[0].code[:9], limit=50)
    by_id = {t.tenant_id: t for t in listed}
    first, second = seeded.plan.tenants
    assert by_id[first.tenant_id].plan_code == platform_seeder.PUBLISHED_PLAN
    assert by_id[first.tenant_id].subscription_status == "active"
    assert by_id[second.tenant_id].subscription_status == "trial"
    assert by_id[first.tenant_id].tenant_status == "active"


def test_FR_SEED_006_invoices_one_paid_one_overdue(seeded: Seeded) -> None:
    counts = seeded.first["control_plane"]["counts"]
    assert counts["subscriptions_active"] == 1
    assert counts["subscriptions_trial"] == 1
    assert counts["invoices_paid"] == 1
    assert counts["invoices_issued"] == 1
    assert counts["invoices_overdue"] == 1
    assert counts["payments"] == 1
    invoices = platform_seeder._live_invoices(seeded.plan.tenants[0].tenant_id)
    paid = next(i for i in invoices if i.status == "paid")
    overdue = next(i for i in invoices if i.status == "issued")
    assert paid.invoice_number
    assert overdue.invoice_number
    assert overdue.due_date is not None
    assert overdue.due_date < today_ist()
    assert overdue.balance_due_inr == overdue.total_inr > 0
    assert platform_seeder._live_invoices(seeded.plan.tenants[1].tenant_id) == []


def test_FR_SEED_007_tickets_with_a_thread(seeded: Seeded) -> None:
    counts = seeded.first["control_plane"]["counts"]
    assert counts["tickets"] == 2
    # school ticket: question, operator reply, school reply; phone ticket: body, internal note
    assert counts["ticket_messages"] == 5
    tickets = platform_seeder._tickets(seeded.plan.tenants[0].tenant_id)
    school = tickets[platform_seeder.SCHOOL_TICKET.subject]
    assert school.channel == "app"
    assert school.first_responded_at is not None


def test_FR_SEED_008_announcements(seeded: Seeded) -> None:
    assert seeded.first["control_plane"]["counts"]["announcements"] == 2


def test_FR_SEED_009_admissions_enquiries_in_several_stages(seeded: Seeded) -> None:
    first, second = seeded.first["tenants"]
    counts = first["counts"]
    assert counts["enquiries"] == len(admissions_seeder.ENQUIRIES) == 10
    stages = {k.removeprefix("enquiries."): v for k, v in counts.items() if "." in k}
    expected: dict[str, int] = {}
    for spec in admissions_seeder.ENQUIRIES:
        expected[spec.stage] = expected.get(spec.stage, 0) + 1
    assert {k: v for k, v in stages.items() if k in expected} == expected
    assert len(expected) >= 8
    assert counts["enquiries_with_follow_up"] == 9
    assert "enquiries" not in second["counts"], "only the first school has the desk"


# --- idempotency, audit, privacy -----------------------------------------------------------------


def test_FR_SEED_010_second_run_adds_nothing(seeded: Seeded, admin_engine: Engine) -> None:
    assert seeded.first["control_plane"]["created"]["invoices_issued"] == 2
    assert seeded.second["control_plane"]["created"] == {}
    assert seeded.second["control_plane"]["counts"] == seeded.first["control_plane"]["counts"]
    for a, b in zip(seeded.first["tenants"], seeded.second["tenants"], strict=True):
        assert b["created"] == {}
        assert b["outcome"] == "unchanged"
        assert a["counts"] == b["counts"]
    with admin_engine.connect() as c:
        ops: int = c.execute(
            text("SELECT count(*) FROM platform.operators WHERE idp_subject LIKE :p"),
            {"p": "synthetic|operator|%"},
        ).scalar_one()
        subs: int = c.execute(
            text("SELECT count(*) FROM platform.subscriptions WHERE tenant_id = ANY(:t)"),
            {"t": [t.tenant_id for t in seeded.plan.tenants]},
        ).scalar_one()
        deps: int = c.execute(
            text("SELECT count(*) FROM platform.deployments WHERE tenant_id = ANY(:t)"),
            {"t": [t.tenant_id for t in seeded.plan.tenants]},
        ).scalar_one()
    assert ops == 5
    assert subs == deps == 2


def test_FR_SEED_011_audit_chains_verify(seeded: Seeded, admin_engine: Engine) -> None:
    first = seeded.plan.tenants[0]
    with tenant_session(first.tenant_id) as session:
        result = audit.verify_chain(session, first.tenant_id)
    assert result.ok, result
    with platform_session() as session:
        assert audit.verify_platform_chain(session).ok
    with admin_engine.connect() as c:
        school: set[str] = set(
            c.execute(
                text("SELECT DISTINCT action FROM audit.events WHERE tenant_id = :t"),
                {"t": first.tenant_id},
            ).scalars()
        )
        control: set[str] = set(
            c.execute(
                text(
                    "SELECT DISTINCT action FROM platform.audit_events WHERE subject_tenant_id = :t"
                ),
                {"t": first.tenant_id},
            ).scalars()
        )
    assert {
        "admissions.enquiry.created",
        "admissions.enquiry.stage_changed",
        "admissions.enquiry.call_logged",
        "support.ticket_opened",
    } <= school
    assert {
        "tenant.synthetic_registered",
        "invoice.issued",
        "payment.recorded",
        "support.ticket_opened",
    } <= control


def test_SEC_008_summary_has_no_names(seeded: Seeded) -> None:
    printed = json.dumps(seeded.first) + json.dumps(seeded.second)
    secrets = {s.display_name for s in synth.operator_plan(seed=SEED)}
    secrets |= {s.email for s in synth.operator_plan(seed=SEED)}
    for school in seeded.plan.tenants:
        secrets.add(school.name)
    for child, guardian in admissions_seeder._names(seeded.plan.tenants[0], SEED):
        secrets.update({child, guardian})
    for secret in secrets:
        assert secret not in printed, secret


# --- refusals ------------------------------------------------------------------------------------


@pytest.mark.parametrize("env", [Environment.STAGING, Environment.PROD])
def test_FR_SEED_012_platform_side_refuses_outside_local_and_ci(
    env: Environment, monkeypatch: pytest.MonkeyPatch
) -> None:
    class _Env:
        pass

    fake = _Env()
    fake.env = env  # type: ignore[attr-defined]
    monkeypatch.setattr(synthetic, "get_settings", lambda: fake)
    with pytest.raises(Forbidden):
        synthetic.ensure_school_billing(
            Actor(None),
            tenant_id=uuid.uuid4(),
            code="x-a",
            school_name="X",
            boards=[],
            plan_id=uuid.uuid4(),
            account=platform_seeder._account(synth.build_plan(tenants=1).tenants[0]),
            start_as="trial",
            started_on=dt.date(2026, 1, 1),
        )


def test_FR_SEED_012_cli_refuses_outside_local_and_ci() -> None:
    settings = Settings(
        env=Environment.STAGING,
        key_wrapper=KeyWrapperKind.KMS,
        database_url=SecretStr(
            "postgresql+psycopg://sos_app:secret@db.internal/schoolos?sslmode=verify-full"
        ),
        platform_database_url=SecretStr(
            "postgresql+psycopg://sos_platform:secret@db.internal/schoolos?sslmode=verify-full"
        ),
        service_token_key=SecretStr("x" * 48),
    )
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(["--tenants", "1"], settings=settings, stdout=out, stderr=err)
    assert code == cli.EXIT_REFUSED
    assert out.getvalue() == ""


def test_FR_SEED_operator_plan_is_pure_and_covers_roles_yaml() -> None:
    a = synth.operator_plan(seed=SEED)
    assert a == synth.operator_plan(seed=SEED)
    assert [s.role for s in a] == list(catalog().roles)
    assert len({s.display_name for s in a}) == len(a)
