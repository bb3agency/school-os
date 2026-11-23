"""``make seed-synthetic``: deterministic synthetic schools, staff, students and documents
(docs/12 §3). NEVER real data.

Usage::

    python -m app.devtools.seed_synthetic [--tenants N] [--seed S] [--dataset-version v1]
                                          [--code-prefix synth] [--profile none|small|full]
                                          [--students N] [--no-documents] [--no-fees-messaging]
                                          [--out-dir DIR]

``--profile``: ``none`` seeds schools and staff only (the default of the bare CLI, so
``scripts/dev.py`` stays fast; ``make seed-synthetic`` passes ``full``); ``small`` adds 400
students per school, ``full`` 2,000 (``--students`` overrides the number), each with guardians,
enrolments and per-source values with mismatches injected at documented rates
(:mod:`app.devtools.students`), plus rendered register pages and circulars stored through the
documents service (``--no-documents`` skips them), and fee ledger plus WhatsApp messaging rows
(:mod:`app.devtools.finance_seeder`; ``--no-fees-messaging`` skips them; messaging only where
``SOS_MESSAGING_ENABLED`` makes it available). Every run also seeds the control plane
(:mod:`app.devtools.platform_seeder`: one operator per platform role, plans, each school's fleet
row, billing account and subscription, issued invoices with one paid and one overdue, support
tickets with a thread, announcements; ``--no-control-plane`` skips it) and the admissions desk
of the first school (:mod:`app.devtools.admissions_seeder`; ``--no-admissions`` skips it;
FR-SEED-001..012), the first school's staff register, compliance register and committees
(:mod:`app.devtools.records_seeder`), every school's exam schedule, progress cards, certificates
and CBSE disclosure draft (:mod:`app.devtools.academics_seeder`) and its recent attendance, exams
with marks, report cards, parent-teacher meetings and TC requests
(:mod:`app.devtools.activity_seeder`, FR-SEED-024..028; ``--no-school-records`` skips all three;
student steps only with students), and on the control plane a school group, incidents, restore
drills and an AI answer bundle (:mod:`app.devtools.ops_seeder`; ``--no-operations`` skips it;
FR-SEED-013..023). ``--tenants`` defaults to 3 here: the plan's third school is CBSE (wave F15).
For each school a manifest of the injected
mismatches and the expected findings (admission numbers and rule IDs only) is written to
``<out-dir>/manifest-<code>.json`` (default ``.data/synthetic``, git-ignored).

Refuses to run unless ``SOS_ENV`` is ``local`` or ``ci`` (exit code 2). The check runs before
anything else is imported, and settings that fail validation (e.g. staging/prod guards) are a
refusal too, so the tool fails closed.

The dataset is described by :mod:`app.devtools.plan` (pure, versioned, deterministic per seed)
and applied by :mod:`app.devtools.seeder` through the tenancy and identity services. Re-running
is idempotent. stdout gets one JSON summary with IDs, codes and counts only; progress goes to
the structured log (``app.core.logging``). Exit codes: 0 ok, 1 seeding failed, 2 refused or bad
arguments.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from typing import TYPE_CHECKING, Final, TextIO

from pydantic import ValidationError

from app.core.config import Environment, Settings, get_settings

if TYPE_CHECKING:
    from sqlalchemy import Engine

    from app.core.crypto import KeyWrapper
    from app.devtools.plan import DatasetPlan
    from app.devtools.platform_seeder import ControlPlaneSummary
    from app.devtools.seeder import OwnerBootstrap, SeedSummary
    from app.devtools.student_seeder import Uploader

ALLOWED_ENVS: Final = frozenset({Environment.LOCAL, Environment.CI})
EXIT_OK: Final = 0
EXIT_FAILED: Final = 1
EXIT_REFUSED: Final = 2
REFUSED_MESSAGE: Final = "seed-synthetic is disabled outside local/ci (SOS_ENV)\n"
DEFAULT_OUT_DIR: Final = ".data/synthetic"
CLI_DEFAULT_PROFILE: Final = "none"  # make seed-synthetic passes --profile full
# Three schools by default so the CBSE school (the plan's third) is seeded (wave F15, D104).
CLI_DEFAULT_TENANTS: Final = 3


def _parser() -> argparse.ArgumentParser:
    from app.devtools import plan, students  # noqa: PLC0415 - only after the environment check

    p = argparse.ArgumentParser(
        prog="python -m app.devtools.seed_synthetic",
        description="Create deterministic SYNTHETIC schools and staff (local/ci only).",
    )
    p.add_argument(
        "--tenants",
        type=int,
        default=CLI_DEFAULT_TENANTS,
        help="number of schools (the third is CBSE)",
    )
    p.add_argument("--seed", type=int, default=plan.DEFAULT_SEED, help="random seed")
    p.add_argument(
        "--dataset-version",
        default=plan.DEFAULT_DATASET_VERSION,
        help=f"one of {', '.join(plan.DATASET_VERSIONS)}",
    )
    p.add_argument(
        "--code-prefix",
        default=plan.DEFAULT_CODE_PREFIX,
        help="school codes are <prefix>-a, <prefix>-b, ...",
    )
    p.add_argument(
        "--profile",
        choices=sorted(students.PROFILES),
        default=CLI_DEFAULT_PROFILE,
        help="students per school: none (staff only), small (400) or full (2,000)",
    )
    p.add_argument(
        "--students",
        type=int,
        default=None,
        help=f"students per school (overrides the profile size; 0..{students.MAX_STUDENTS})",
    )
    p.add_argument(
        "--no-documents",
        action="store_true",
        help="do not store register-page images and circulars",
    )
    p.add_argument(
        "--no-fees-messaging",
        action="store_true",
        help="do not add fee ledger and WhatsApp messaging rows (added with students by default)",
    )
    p.add_argument(
        "--no-control-plane",
        action="store_true",
        help="do not add operators, plans, subscriptions, invoices, tickets and announcements",
    )
    p.add_argument(
        "--no-admissions",
        action="store_true",
        help="do not turn the admissions desk on in the first school or add its enquiries",
    )
    p.add_argument(
        "--no-school-records",
        action="store_true",
        help=(
            "do not add the first school's staff register, compliance register and committees, "
            "nor any school's exam schedule, progress cards, certificates, disclosure, "
            "attendance, marks, report cards, meetings and TC requests"
        ),
    )
    p.add_argument(
        "--no-operations",
        action="store_true",
        help="do not add school groups, incidents, restore drills and AI answer bundles",
    )
    p.add_argument(
        "--out-dir",
        default=DEFAULT_OUT_DIR,
        help="where the per-school mismatch manifests are written",
    )
    p.add_argument(
        "--admin-database-url",
        default=None,
        help=(
            "legacy: create each school's first owner with the database admin connection "
            "instead of the control-plane invite + acceptance path (default)"
        ),
    )
    return p


def allowed(settings: Settings | None) -> bool:
    if settings is None:
        try:
            settings = get_settings()
        except ValidationError:
            return False  # e.g. staging/prod guards rejected the configuration: fail closed
    return settings.env in ALLOWED_ENVS


def _owner_bootstrap(admin_url: str | None) -> tuple[OwnerBootstrap, Engine | None]:
    """The default first-owner path, or the legacy admin connection (``--admin-database-url``)."""
    from sqlalchemy import create_engine  # noqa: PLC0415

    from app.devtools import seeder  # noqa: PLC0415

    if not admin_url:
        return seeder.PlatformOwnerBootstrap(), None
    engine = create_engine(admin_url, pool_size=1, max_overflow=0)
    return seeder.AdminOwnerBootstrap(engine), engine


def _seed_extras(
    args: argparse.Namespace, plan: DatasetPlan, summary: SeedSummary
) -> ControlPlaneSummary | None:
    """The first school's admissions desk and records, and the control plane (FR-SEED-001..023)."""
    from app.devtools import (  # noqa: PLC0415
        academics_seeder,
        activity_seeder,
        admissions_seeder,
        ops_seeder,
        platform_seeder,
        records_seeder,
        seeder,
    )

    first, first_plan = summary.tenants[0], plan.tenants[0]
    if not args.no_admissions:
        first.created.update(admissions_seeder.seed_enquiries(first_plan, seed=plan.seed))
        first.counts.update(admissions_seeder.counts(first_plan))
    if not args.no_school_records:
        first.created.update(records_seeder.seed_records(first_plan, seed=plan.seed))
        first.counts.update(records_seeder.counts(first_plan))
        # Every school (wave F15): exam schedule, progress cards, certificates and the CBSE
        # disclosure, then attendance, marks, report cards, meetings and TC requests.
        for school, school_plan in zip(summary.tenants, plan.tenants, strict=True):
            school.created.update(academics_seeder.seed_academics(school_plan, seed=plan.seed))
            school.counts.update(academics_seeder.counts(school_plan))
            school.created.update(activity_seeder.seed_activity(school_plan))
            school.counts.update(activity_seeder.counts(school_plan))
    for school in summary.tenants:
        if school.outcome == "unchanged" and any(school.created.values()):
            school.outcome = "updated"
    if args.no_control_plane:
        return None
    control_plane = platform_seeder.seed_control_plane(
        plan,
        office_admins={t.tenant_id: seeder.actor(t, "office_admin").user_id for t in plan.tenants},
    )
    if not args.no_operations:
        ops_seeder.seed_operations(plan, control_plane)
    return control_plane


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
    from app.devtools import manifest, platform_seeder, seeder, student_seeder  # noqa: PLC0415
    from app.devtools.plan import PlanError, build_plan  # noqa: PLC0415
    from app.devtools.students import MAX_STUDENTS, build_students  # noqa: PLC0415
    from app.students import crypto as student_crypto  # noqa: PLC0415

    try:
        args = _parser().parse_args(argv)
    except SystemExit as exc:  # argparse already printed the usage error
        return EXIT_REFUSED if exc.code else EXIT_OK
    try:
        plan = build_plan(
            seed=args.seed,
            tenants=args.tenants,
            dataset_version=args.dataset_version,
            code_prefix=args.code_prefix,
        )
    except PlanError as exc:
        err.write(f"seed-synthetic: {exc}\n")
        return EXIT_REFUSED
    if args.students is not None and not 0 <= args.students <= MAX_STUDENTS:
        err.write(f"seed-synthetic: --students must be between 0 and {MAX_STUDENTS}\n")
        return EXIT_REFUSED
    options: seeder.StudentOptions | None = None
    if args.profile != "none" or args.students:
        profile, count = args.profile, args.students
        version, seed = plan.dataset_version, plan.seed
        options = seeder.StudentOptions(
            build=lambda t: build_students(
                t, dataset_version=version, seed=seed, profile=profile, count=count
            ),
            pages=lambda t, school: student_seeder.register_pages_for(
                t, school, dataset_version=version, seed=seed
            ),
            documents=not args.no_documents,
            uploader=uploader or student_seeder.http_uploader,
            fees_messaging=not args.no_fees_messaging,
        )
    log = get_logger("app.devtools.seed_synthetic")
    admin_engine: Engine | None = None
    if owner_bootstrap is None:
        owner_bootstrap, admin_engine = _owner_bootstrap(args.admin_database_url)
    control_plane: platform_seeder.ControlPlaneSummary | None = None
    key_wrapper = wrapper or get_key_wrapper(settings)
    # Admissions (and students) encrypt with the school key: unwrap it with the same wrapper.
    student_crypto.set_key_wrapper(key_wrapper)
    try:
        summary = seeder.seed(
            plan,
            wrapper=key_wrapper,
            owner_bootstrap=owner_bootstrap,
            students=options,
        )
        control_plane = _seed_extras(args, plan, summary)
    except (seeder.SeedError, platform_seeder.ControlPlaneSeedError, DomainError) as exc:
        log.error("devtools.seed_synthetic.failed", error_type=type(exc).__name__)
        err.write(f"seed-synthetic: {exc}\n")
        return EXIT_FAILED
    finally:
        if admin_engine is not None:
            admin_engine.dispose()
    result = summary.as_json()
    if control_plane is not None:
        result["control_plane"] = control_plane.as_json()
    if options is not None:
        written = manifest.write_manifests(summary, plan, out_dir=args.out_dir, options=options)
        result["manifests"] = [str(p) for p in written]
    out.write(json.dumps(result, ensure_ascii=False, sort_keys=True) + "\n")
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
