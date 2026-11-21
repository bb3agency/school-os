"""``make seed-synthetic`` fills the first school's exam schedule, holistic progress cards,
certificates and (for a CBSE school) the disclosure draft (T1, FR-SEED-020..023; docs/12 §3).
Synthetic data only (invariant 11).

Two schools are seeded with unique code prefixes (the session database is shared with other
suites): one with a few students, one without (``--profile none``, as ``make dev-host`` runs it).
The CLI runs with every other extra turned off, then the academics seed runs twice to prove that
a second run adds nothing.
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

from app.academics import exam_schedule
from app.academics import service as academics
from app.authz.kv import InMemoryKV, set_kv_store
from app.certificates import service as certificates
from app.core.config import Environment, KeyWrapperKind, Settings
from app.core.crypto import LocalDevKeyWrapper
from app.core.db import tenant_session
from app.devtools import academics_seeder, seeder
from app.devtools import plan as synth
from app.devtools import seed_synthetic as cli
from app.disclosure import service as disclosure
from app.documents.schemas import UploadOut
from app.hpc import service as hpc
from app.students import crypto
from app.tenancy import service as tenancy
from app.tenancy.schemas import TenantSettingsPatch

pytestmark = pytest.mark.db

SEED = 41
CI_SETTINGS = Settings(
    env=Environment.CI,
    key_wrapper=KeyWrapperKind.LOCAL_DEV,
    local_dev_master_key=SecretStr("synthetic-ci-master-key-0123456789abcdef"),
)
ONLY_SCHOOLS = (
    "--no-school-records",
    "--no-operations",
    "--no-control-plane",
    "--no-admissions",
    "--no-documents",
    "--no-fees-messaging",
)


def _upload(presigned: UploadOut, data: bytes, content_type: str, filename: str) -> None:
    raise AssertionError("no documents are stored with --no-documents")


def _run(*args: str) -> tuple[int, str]:
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        list(args),
        settings=CI_SETTINGS,
        stdout=out,
        stderr=err,
        wrapper=LocalDevKeyWrapper(CI_SETTINGS),
        owner_bootstrap=seeder.PlatformOwnerBootstrap(),
        uploader=_upload,
    )
    return code, err.getvalue()


@dataclass
class Seeded:
    plan: synth.TenantPlan
    first: dict[str, int]
    second: dict[str, int]
    counts: dict[str, int]


def _seed(profile_args: tuple[str, ...], *, cbse: bool = False) -> Seeded:
    prefix = f"a{uuid.uuid4().hex[:8]}"
    code, err = _run(
        "--code-prefix", prefix, "--seed", str(SEED), "--tenants", "1", *ONLY_SCHOOLS, *profile_args
    )
    assert code == 0, err
    plan = synth.build_plan(seed=SEED, code_prefix=prefix, tenants=1).tenants[0]
    if cbse:
        owner = seeder.actor(plan, "owner")
        with tenant_session(plan.tenant_id, owner.user_id) as session:
            tenancy.update_tenant_settings(
                session,
                TenantSettingsPatch.model_validate({"boards": ["CBSE"]}),
                expected_version=tenancy.get_tenant(session).version,
            )
    first = academics_seeder.seed_academics(plan, seed=SEED)
    second = academics_seeder.seed_academics(plan, seed=SEED)
    return Seeded(plan, first, second, academics_seeder.counts(plan))


@pytest.fixture(scope="module")
def kv(admin_engine: Engine, app_engine: Engine, platform_engine: Engine) -> Iterator[None]:
    set_kv_store(InMemoryKV())
    crypto.set_key_wrapper(LocalDevKeyWrapper(CI_SETTINGS))
    try:
        yield
    finally:
        set_kv_store(None)


@pytest.fixture(scope="module")
def with_students(kv: None) -> Seeded:
    return _seed(("--profile", "small", "--students", "60"))


@pytest.fixture(scope="module")
def no_students(kv: None) -> Seeded:
    return _seed(("--profile", "none"), cbse=True)


def _principal(plan: synth.TenantPlan) -> Any:
    return seeder.actor(plan, "principal")


def test_FR_SEED_020_exam_schedule_rooms_and_papers(with_students: Seeded) -> None:
    created = with_students.first
    assert created["exams"] == 1
    assert created["exam_rooms"] == len(academics_seeder.ROOMS)
    assert created["catalogue_subjects"] > 0
    classes = len(academics_seeder.SCHEDULE_CLASSES)
    assert created["exam_papers"] == classes * academics_seeder.PAPERS_PER_CLASS
    actor = seeder.actor(with_students.plan, "exam_coordinator")
    with tenant_session(with_students.plan.tenant_id, actor.user_id) as session:
        exam = next(
            e
            for e in academics.list_exams(session, actor.ctx)
            if e.name == academics_seeder.EXAM_NAME
        )
        schedule = exam_schedule.get_schedule(session, actor.ctx, exam.id)
        assert len(schedule.entries) == created["exam_papers"]
        assert all(e.sits_on.weekday() != academics_seeder.SUNDAY for e in schedule.entries)
        assert {r.name for r in exam_schedule.list_rooms(session, actor.ctx).items} >= {
            r.name for r in academics_seeder.ROOMS
        }


def test_FR_SEED_021_progress_cards_entries_and_a_batch(with_students: Seeded) -> None:
    created = with_students.first
    assert created["hpc_settings"] == 1
    assert created["hpc_class_formats"] == len(academics_seeder.HPC_CLASSES)
    assert created["hpc_entries"] > 0
    assert created["hpc_batches"] == 1
    actor = _principal(with_students.plan)
    with tenant_session(with_students.plan.tenant_id, actor.user_id) as session:
        batches = hpc.list_batches(session, actor.ctx, None).batches
    assert [b.status for b in batches] == ["pending_approval"]
    assert batches[0].cards > 0


def test_FR_SEED_022_certificates_issued_without_approval(with_students: Seeded) -> None:
    assert with_students.first["certificates"] == len(academics_seeder.CERTIFICATES)
    actor = seeder.actor(with_students.plan, "office_admin")
    with tenant_session(with_students.plan.tenant_id, actor.user_id) as session:
        page = certificates.list_certificates(session, actor.ctx, limit=50)
    assert len(page.data) == len(academics_seeder.CERTIFICATES)
    assert {c.status for c in page.data} == {"issued"}
    assert {c.certificate_type for c in page.data} == {"bonafide", "study"}


def test_FR_SEED_023_no_disclosure_for_a_school_without_cbse(with_students: Seeded) -> None:
    assert "disclosure_drafts" not in with_students.first


def test_FR_SEED_020_023_second_run_adds_nothing(
    with_students: Seeded, no_students: Seeded
) -> None:
    assert with_students.second == {}
    assert no_students.second == {}


def test_FR_SEED_021_022_without_students_only_the_setup(no_students: Seeded) -> None:
    created = no_students.first
    assert created["exams"] == 1
    assert created["exam_papers"] > 0
    assert created["hpc_class_formats"] == len(academics_seeder.HPC_CLASSES)
    for key in ("hpc_entries", "hpc_batches", "certificates"):
        assert key not in created


def test_FR_SEED_023_disclosure_draft_for_a_cbse_school(no_students: Seeded) -> None:
    assert no_students.first["disclosure_drafts"] == 1
    actor = _principal(no_students.plan)
    with tenant_session(no_students.plan.tenant_id, actor.user_id) as session:
        draft = disclosure.get_draft(session, actor.ctx)
    assert draft.version == 1
    assert draft.inputs["affiliation_no"] == "SYNTH-000000"


def test_FR_SEED_020_counts_are_counts_only(with_students: Seeded) -> None:
    assert with_students.counts
    assert all(isinstance(v, int) and v > 0 for v in with_students.counts.values())
    assert json.dumps(with_students.counts)
