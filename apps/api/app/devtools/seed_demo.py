"""``make seed-demo`` / ``make demo-reset``: the demo school for sales demonstrations (FA-12;
FR-DEMO-001..015; docs/guides/demo-school.md). NEVER real data.

Usage::

    python -m app.devtools.seed_demo [--seed S] [--students N] [--no-documents] [--reset]
                                     [--out-dir DIR]

Seeds one synthetic school, "Sunrise Synthetic Demo School" (code ``demo-g<n>-a``), exactly as
``make seed-synthetic`` seeds a school (staff for every role, students with planted mismatches,
register pages and circulars, Class X fees and messaging), then applies the demo scenario of
:mod:`app.devtools.demo_seeder` (earlier-year dues, add-on fees, compliance certificates, the
school calendar, data-quality findings and UDISE+ follow-ups, a CBSE disclosure draft and the
weekly brief). Re-running is idempotent: it completes the live generation.

``--reset`` (FR-DEMO-004) deletes the live demo school through the offboarding purge (every row
and file of that school; the audit chain is kept as for any offboarded school) and seeds the
next generation ``demo-g<n+1>-a``, so a presenter starts every demo from the same state. Only
schools whose code is ``demo-g<n>-a`` AND whose ID is the generator's UUIDv5 for that code are
ever touched: a school created by hand is never deleted.

A failed run can leave a generation in ``provisioning`` (FR-DEMO-039; on 2026-11-22 the 0106
permission gap of FR-DEMO-033 rolled back ``tenancy.initialise_tenant`` after the school row was
registered, and the next ``--reset`` skipped that school for good). A plain re-run resumes the
newest live generation; a provisioning generation older than that one, and every provisioning
generation on ``--reset``, is retired through the same lifecycle as any school:
``initialise_tenant`` is finished (idempotent), then the school is activated, offboarded and
purged. Never a raw delete.

Refuses to run unless ``SOS_ENV`` is ``local`` or ``ci`` (exit code 2), with the same check as
``seed-synthetic`` (:func:`app.devtools.seed_synthetic.allowed`), before anything else is
imported; settings that fail validation are a refusal too. There is no demo environment: a demo
on a hosted server needs an ADR and an owner decision (FR-DEMO-015). stdout gets one JSON
summary with IDs, codes and counts only. Exit codes: 0 ok, 1 seeding failed, 2 refused or bad
arguments.
"""

from __future__ import annotations

import argparse
import datetime as dt
import importlib
import json
import sys
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final, TextIO
from zoneinfo import ZoneInfo

from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings, get_settings
from app.devtools.seed_synthetic import EXIT_FAILED, EXIT_OK, EXIT_REFUSED, allowed

if TYPE_CHECKING:
    from app.core.crypto import KeyWrapper
    from app.devtools.plan import TenantPlan
    from app.devtools.seeder import OwnerBootstrap
    from app.devtools.student_seeder import Uploader

IST: Final = ZoneInfo("Asia/Kolkata")
REFUSED_MESSAGE: Final = "seed-demo is disabled outside local/ci (SOS_ENV)\n"
DEFAULT_OUT_DIR: Final = ".data/demo"
LIVE: Final = frozenset({"provisioning", "active"})
RESETTABLE: Final = frozenset({"provisioning", "active", "suspended", "offboarding"})
# What a presenter reads when a run fails (FR-DEMO-043): one plain next step.
NEXT_STEP: Final = (
    "seed-demo: the demo school was not finished. Run make demo-reset to start again from a "
    "clean demo school.\n"
)
DB_STEP: Final = (
    "seed-demo: the database could not be reached or is not up to date. Start Docker Desktop, "
    "then run make demo-reset (it starts the database and applies the migrations).\n"
)


def _parser() -> argparse.ArgumentParser:
    from app.devtools import demo  # noqa: PLC0415 - only after the environment check

    p = argparse.ArgumentParser(
        prog="python -m app.devtools.seed_demo",
        description="Create (or reset) the SYNTHETIC demo school (local/ci only).",
    )
    p.add_argument("--seed", type=int, default=demo.DEMO_SEED, help="random seed")
    p.add_argument(
        "--students", type=int, default=demo.DEMO_STUDENTS, help="students in the demo school"
    )
    p.add_argument(
        "--no-documents", action="store_true", help="do not store register pages and circulars"
    )
    p.add_argument(
        "--reset",
        action="store_true",
        help="delete the live demo school (offboarding purge) and seed the next generation",
    )
    p.add_argument("--out-dir", default=DEFAULT_OUT_DIR, help="where the manifest is written")
    return p


@dataclass(frozen=True, slots=True)
class DemoTenant:
    tenant_id: uuid.UUID
    code: str
    generation: int
    status: str


def demo_tenants() -> list[DemoTenant]:
    """Every demo school of this database, by generation (IDs, codes and statuses only)."""
    from app.core.db import context_free_session, tenant_session  # noqa: PLC0415
    from app.devtools import demo, plan  # noqa: PLC0415
    from app.tenancy import service as tenancy  # noqa: PLC0415

    with context_free_session() as session:
        ids = tenancy.list_tenant_ids(session, None)
    found: list[DemoTenant] = []
    for tenant_id in ids:
        with tenant_session(tenant_id) as session:
            tenant = tenancy.get_tenant(session)
        generation = demo.generation_of(tenant.code)
        if generation is None or tenant_id != plan.tenant_id_for(tenant.code):
            continue
        found.append(DemoTenant(tenant_id, tenant.code, generation, tenant.status))
    return sorted(found, key=lambda t: t.generation)


def stale(tenants: Sequence[DemoTenant]) -> list[DemoTenant]:
    """Provisioning generations older than the newest live one (FR-DEMO-039): what a failed
    earlier run left behind. A plain re-run resumes the newest live generation instead."""
    live = [t.generation for t in tenants if t.status in LIVE]
    if not live:
        return []
    newest = max(live)
    return [t for t in tenants if t.status == "provisioning" and t.generation < newest]


def _retire_provisioning(t: DemoTenant, wrapper: KeyWrapper) -> None:
    """Move a half-provisioned demo school to ``active`` with the lifecycle's own steps, so that
    it can be offboarded (FR-DEMO-039): the database allows provisioning -> active (with a key)
    -> offboarding only, and the purge needs ``offboarding``. ``initialise_tenant`` is idempotent
    while the school is provisioning; each step is audited by its service as for any school."""
    from app.core.db import platform_session  # noqa: PLC0415
    from app.tenancy import service as tenancy  # noqa: PLC0415

    tenancy.initialise_tenant(t.tenant_id, wrapper=wrapper)
    with platform_session() as pdb:
        tenancy.activate_tenant(pdb, t.tenant_id)


def reset(
    tenants: Sequence[DemoTenant], *, wrapper: KeyWrapper | None = None
) -> list[dict[str, Any]]:
    """Offboard and purge every demo school that still holds data (FR-DEMO-004), a stuck
    provisioning one included (FR-DEMO-039; ``wrapper`` finishes its keys first). Fails closed
    when anything is left after the purge."""
    # Every module must have registered its purge owner, as in the worker (the purge refuses
    # otherwise: 409 purge_owner_missing). The app entry point imports them all; it is loaded by
    # name so that devtools takes no static dependency on the leaf modules behind it.
    importlib.import_module("app.main")
    from app.core.db import platform_session  # noqa: PLC0415
    from app.platform import synthetic as platform_synthetic  # noqa: PLC0415
    from app.tenancy import service as tenancy  # noqa: PLC0415

    done: list[dict[str, Any]] = []
    for t in tenants:
        if t.status not in RESETTABLE:
            continue
        if t.status == "provisioning":
            if wrapper is None:
                raise RuntimeError(f"demo school {t.code} is provisioning: a key wrapper is needed")
            _retire_provisioning(t, wrapper)
        if t.status != "offboarding":
            with platform_session() as pdb:
                tenancy.begin_offboarding(pdb, t.tenant_id)
        purged = tenancy.purge_tenant(t.tenant_id)
        left = tenancy.verify_tenant_purged(t.tenant_id)
        if left.rows or left.objects:
            raise RuntimeError(f"demo school {t.code}: data remains after the purge")
        platform_synthetic.retire_school(t.tenant_id)
        done.append(
            {
                "tenant_id": str(t.tenant_id),
                "code": t.code,
                "rows_deleted": sum(purged.rows.values()),
                "objects_deleted": purged.objects_deleted,
            }
        )
    return done


def year_for(tenants: Sequence[DemoTenant], generation: int, today: dt.date) -> int:
    """The school year of the generation this run seeds (FR-SHW-020): the one it was seeded with
    when it is there already, else the one ``today`` falls in."""
    from app.core.db import tenant_session  # noqa: PLC0415
    from app.devtools import demo  # noqa: PLC0415
    from app.tenancy import service as tenancy  # noqa: PLC0415

    held = next((t for t in tenants if t.generation == generation and t.status in LIVE), None)
    if held is not None:
        with tenant_session(held.tenant_id) as session:
            year = tenancy.get_current_academic_year(session)
        if year is not None:
            return year.starts_on.year
    return demo.school_year(today)


def clean_up(
    *, after_reset: bool, wrapper: KeyWrapper
) -> tuple[list[DemoTenant], list[dict[str, Any]]]:
    """Purge what this run replaces: every demo school on ``--reset``, else only the stale
    provisioning generations (FR-DEMO-039). Returns the demo schools as they are afterwards and
    the purge summary."""
    existing = demo_tenants()
    purged = reset(existing if after_reset else stale(existing), wrapper=wrapper)
    if purged and not after_reset:
        existing = demo_tenants()  # the retired generations are offboarding now
    return existing, purged


def next_generation(tenants: Sequence[DemoTenant], *, after_reset: bool) -> int:
    """The live generation to complete, or the next one after a reset (or when none is live)."""
    if not tenants:
        return 1
    live = [t.generation for t in tenants if t.status in LIVE]
    if live and not after_reset:
        return max(live)
    return max(t.generation for t in tenants) + 1


def failure_message(exc: Exception) -> str:
    """What a presenter reads when a run fails (FR-DEMO-043). A database error never echoes the
    driver's message, which can name the connection URL."""
    if isinstance(exc, SQLAlchemyError):
        return DB_STEP
    return f"seed-demo: {exc}\n{NEXT_STEP}"


def _plus(total: dict[str, int], more: dict[str, int]) -> dict[str, int]:
    """``more`` added to the counts already in ``total`` (two steps may create the same kind)."""
    return {k: total.get(k, 0) + v for k, v in more.items()}


def _made(total: dict[str, int], more: dict[str, int]) -> dict[str, int]:
    """Everything this run created, by name."""
    return {k: v for k, v in sorted((total | _plus(total, more)).items()) if v}


def _apply_scenario(school: TenantPlan, seed: int, uploader: Uploader | None) -> dict[str, int]:
    """Everything on top of the synthetic school, in order (``uploader`` None: no documents)."""
    from app.devtools import (  # noqa: PLC0415 - only after the environment check
        academics_seeder,
        admissions_seeder,
        demo_modules,
        demo_seeder,
        demo_story,
        platform_seeder,
        records_seeder,
    )

    scenario = demo_seeder.seed_scenario(school)
    # Wave F14 (FR-DEMO-021..034): the newer modules, through the T1 seeders where they fit.
    scenario.update(_plus(scenario, demo_modules.prepare_school(school)))
    scenario.update(_plus(scenario, admissions_seeder.seed_enquiries(school, seed=seed)))
    scenario.update(_plus(scenario, records_seeder.seed_records(school, seed=seed)))
    scenario.update(_plus(scenario, academics_seeder.seed_academics(school, seed=seed)))
    # Wave V1 (FR-SHW-020..026): what makes the year hang together; the brief counts it all.
    scenario.update(_plus(scenario, demo_story.seed_story(school, uploader=uploader)))
    scenario.update(_plus(scenario, demo_modules.seed_modules(school, uploader=uploader)))
    scenario.update(_plus(scenario, demo_seeder.ensure_brief(school)))
    return _made(scenario, dict(platform_seeder.seed_demo_school(school)))


def main(
    argv: Sequence[str] | None = None,
    *,
    settings: Settings | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
    wrapper: KeyWrapper | None = None,
    owner_bootstrap: OwnerBootstrap | None = None,
    uploader: Uploader | None = None,
) -> int:
    out = stdout or sys.stdout
    err = stderr or sys.stderr
    if not allowed(settings):
        err.write(REFUSED_MESSAGE)
        return EXIT_REFUSED
    settings = settings or get_settings()

    # Imported only now: these modules read settings and configure logging at import time.
    from app.core.crypto import get_key_wrapper  # noqa: PLC0415
    from app.core.errors import DomainError  # noqa: PLC0415
    from app.core.logging import get_logger  # noqa: PLC0415
    from app.devtools import (  # noqa: PLC0415
        demo,
        demo_modules,
        demo_seeder,
        demo_story,
        finance_seeder,
        manifest,
        platform_seeder,
        seeder,
        student_seeder,
    )
    from app.devtools.students import MAX_STUDENTS, build_students  # noqa: PLC0415

    try:
        args = _parser().parse_args(argv)
    except SystemExit as exc:  # argparse already printed the usage error
        return EXIT_REFUSED if exc.code else EXIT_OK
    if not 1 <= args.students <= MAX_STUDENTS:
        err.write(f"seed-demo: --students must be between 1 and {MAX_STUDENTS}\n")
        return EXIT_REFUSED
    log = get_logger("app.devtools.seed_demo")
    try:
        key_wrapper = wrapper or get_key_wrapper(settings)
        existing, purged = clean_up(after_reset=args.reset, wrapper=key_wrapper)
        generation = next_generation(existing, after_reset=args.reset)
        year = year_for(existing, generation, dt.datetime.now(IST).date())
        plan = demo.build_demo_plan(seed=args.seed, generation=generation, year=year)
        school = plan.tenants[0]
        version, seed, count = plan.dataset_version, plan.seed, args.students
        options = seeder.StudentOptions(
            build=lambda t: build_students(
                t, dataset_version=version, seed=seed, profile="small", count=count
            ),
            pages=lambda t, s: student_seeder.register_pages_for(
                t, s, dataset_version=version, seed=seed
            ),
            documents=not args.no_documents,
            uploader=uploader or student_seeder.http_uploader,
            fees_messaging=True,
            fee_history=demo_story.fee_history,
        )
        summary = seeder.seed(
            plan,
            wrapper=key_wrapper,
            owner_bootstrap=owner_bootstrap or seeder.PlatformOwnerBootstrap(),
            students=options,
        )
        scenario = _apply_scenario(school, seed, None if args.no_documents else options.uploader)
    except (
        seeder.SeedError,
        demo_seeder.DemoSeedError,
        demo_modules.DemoModulesError,
        demo.DemoPlanError,
        platform_seeder.ControlPlaneSeedError,
        RuntimeError,
        DomainError,
        SQLAlchemyError,
    ) as exc:
        log.error("devtools.seed_demo.failed", error_type=type(exc).__name__)
        err.write(failure_message(exc))
        return EXIT_FAILED
    tenant = summary.tenants[0]
    tenant.created.update(scenario)
    tenant.counts.update(finance_seeder.counts(school.tenant_id))
    tenant.counts.update(demo_seeder.counts(school.tenant_id))
    tenant.counts.update(demo_modules.counts(school.tenant_id))
    if scenario and tenant.outcome == "unchanged":
        tenant.outcome = "updated"
    result = summary.as_json()
    result["event"] = "seed_demo.summary"
    result["generation"] = generation
    result["reset"] = purged
    written = manifest.write_manifests(summary, plan, out_dir=args.out_dir, options=options)
    result["manifests"] = [str(p) for p in written]
    log.info("devtools.seed_demo.done", tenant_id=str(school.tenant_id), outcome=tenant.outcome)
    out.write(json.dumps(result, ensure_ascii=False, sort_keys=True) + "\n")
    return EXIT_OK


__all__ = [
    "EXIT_FAILED",
    "EXIT_OK",
    "EXIT_REFUSED",
    "DemoTenant",
    "clean_up",
    "demo_tenants",
    "failure_message",
    "main",
    "next_generation",
    "reset",
    "stale",
    "year_for",
]

if __name__ == "__main__":
    raise SystemExit(main())
