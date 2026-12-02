"""One command for everything a release needs after its migrations (FR-REL-001..006; docs/10 §8.2).

    python -m app.release check                   # read-only: what is still to do (exit 1 if any)
    python -m app.release apply --before-restart  # only what is safe while the old code runs
    python -m app.release apply                   # every step, once every service runs the new code

Steps, in order:

1. ``schema``: the database is at this code's migration head. Only checked, never migrated, and
   only where the migrator's address is set (the migrate task and container); otherwise
   ``not_checked``.
2. ``roles``: every school's system roles have the grants of ``roles.yaml`` (ADR-0022), exactly as
   ``python -m app.identity.sync_system_roles --apply``. Never ``--prune``: grants that
   ``roles.yaml`` no longer lists are printed and kept, because removing access is a person's
   decision. Safe before the restart: the running code ignores permissions it does not know.
3. ``knowledge`` (after the restart only): documents indexed under older ``index_rules``
   (``chunking.yaml``) are queued for indexing again, once per school, as
   ``python -m app.knowledge.backfill --apply`` would. An older worker would index them under the
   old rules, so this waits until none is left.

Safe to repeat (a second ``apply`` changes nothing) and on several hosts at once (an advisory
lock: the second run waits, then finds nothing to do). Both tiers; a dedicated host handles only
``SOS_DEDICATED_TENANT_ID``. Every change to a school is audited in its own chain, in the same
transaction, by the step that makes it. Output and logs carry ids, permission keys and counts
only.

Exit codes: 0 nothing to do, or everything applied · 1 something is still to do (``check``) or a
step failed or was left unfinished (``apply``) · 2 invalid arguments · 3 refused (wrong database
role, migrations not applied, or another run held the lock for too long); nothing was changed.
"""

from __future__ import annotations

import argparse
import sys
import time
import uuid
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Final, TextIO

from sqlalchemy import Engine, create_engine, pool, text

from app.core.config import Settings, get_settings
from app.core.db import context_free_session, get_engine
from app.core.logging import get_logger
from app.identity import sync_system_roles as roles
from app.knowledge import backfill
from app.tenancy import service as tenancy

EXIT_OK: Final = 0
EXIT_TO_DO: Final = 1
EXIT_INVALID: Final = 2
EXIT_REFUSED: Final = 3

DONE: Final = "done"
TO_DO: Final = "to_do"
FAILED: Final = "failed"
NOT_CHECKED: Final = "not_checked"

LOCK_KEY: Final = "schoolos:release"
LOCK_WAIT_SECONDS: Final = 600.0
LOCK_POLL_SECONDS: Final = 2.0

log = get_logger(__name__)


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m app.release", description="Post-migration steps of a release."
    )
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("check", help="read-only: print what is still to do (exit 1 if anything is)")
    apply = sub.add_parser("apply", help="run the idempotent steps in order")
    apply.add_argument(
        "--before-restart",
        action="store_true",
        help="only the steps that are safe while the previous release still runs",
    )
    return p


@contextmanager
def release_lock(engine: Engine, *, wait_seconds: float = LOCK_WAIT_SECONDS) -> Iterator[None]:
    """One ``apply`` at a time per database: wait for another run, then go on. The lock is the
    session's (no transaction stays open) and goes when the process ends, however it ends."""
    deadline = time.monotonic() + wait_seconds
    key = {"k": LOCK_KEY}
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        while not conn.execute(
            text("SELECT pg_try_advisory_lock(hashtextextended(:k, 0))"), key
        ).scalar_one():
            if time.monotonic() >= deadline:
                raise roles.Refused("another_release_is_running")
            time.sleep(LOCK_POLL_SECONDS)
        try:
            yield
        finally:
            conn.execute(text("SELECT pg_advisory_unlock(hashtextextended(:k, 0))"), key)


def _alembic_ini() -> Path | None:
    """``/app/alembic.ini`` in the image (the working directory), ``apps/api`` in the repository."""
    for folder in (Path.cwd(), Path(__file__).resolve().parents[1]):
        if (folder / "alembic.ini").is_file() and (folder / "migrations").is_dir():
            return folder / "alembic.ini"
    return None


def schema_state(settings: Settings) -> str:
    """Whether the database is at this code's migration head. ``sos_app`` may not read the version
    table, so only a process that has the migrator's address can tell."""
    url = settings.migrator_database_url.get_secret_value()
    ini = _alembic_ini()
    if ini is None or (settings.is_production_like and "dev-only" in url):
        return NOT_CHECKED
    from alembic.config import Config  # noqa: PLC0415 - only the migrate task has the scripts
    from alembic.script import ScriptDirectory  # noqa: PLC0415

    heads = set(ScriptDirectory.from_config(Config(str(ini))).get_heads())
    engine = create_engine(url, poolclass=pool.NullPool)
    try:
        with engine.begin() as conn:
            conn.execute(text("SET TRANSACTION READ ONLY"))
            conn.execute(text("SET LOCAL ROLE sos_owner"))
            rows: Sequence[object] = (
                conn.execute(text("SELECT version_num FROM ops.alembic_version")).scalars().all()
            )
            return DONE if {str(r) for r in rows} == heads else TO_DO
    finally:
        engine.dispose()


def _roles(schools: Sequence[uuid.UUID], *, apply: bool, out: TextIO) -> str:
    code = roles.run(schools, apply=apply, prune=False, out=out)
    return {roles.EXIT_OK: DONE, roles.EXIT_PENDING: TO_DO}.get(code, FAILED)


def _knowledge(schools: Sequence[uuid.UUID], *, apply: bool, out: TextIO) -> str:
    with context_free_session() as session:
        active = set(tenancy.list_tenant_ids(session))
    state = DONE
    for tenant_id in (t for t in schools if t in active):
        try:
            plan = backfill.reindex_school(tenant_id, apply=apply)
        except Exception as exc:  # the other schools still go on
            log.exception(
                "release.knowledge_failed", tenant_id=str(tenant_id), error_type=type(exc).__name__
            )
            out.write(f"tenant={tenant_id} result=failed error={type(exc).__name__}\n")
            state = FAILED
            continue
        if plan.in_line:
            continue
        result = "queued" if apply else "pending"
        out.write(
            f"tenant={tenant_id} result={result} documents={plan.documents} pruned={plan.pruned}\n"
        )
        if not apply and state == DONE:
            state = TO_DO
    return state


def run(
    *,
    apply: bool,
    before_restart: bool = False,
    settings: Settings,
    out: TextIO,
) -> int:
    """Run the steps and print one ``step=`` line each; raises ``Refused`` before any change."""
    schema = schema_state(settings)
    if apply and schema == TO_DO:
        raise roles.Refused("migrations_not_applied")
    if schema == TO_DO:
        # The other steps read tables of this release: say the one thing that comes first.
        out.write("step=schema result=to_do\nto do: run the migrations, then check again\n")
        return EXIT_TO_DO
    out.write(f"step=schema result={schema}\n")
    roles.preflight()
    schools = roles.targets(settings, None)

    results = {"roles": _roles(schools, apply=apply, out=out)}
    out.write(f"step=roles result={results['roles']}\n")
    if not before_restart:
        results["knowledge"] = _knowledge(schools, apply=apply, out=out)
        out.write(f"step=knowledge result={results['knowledge']}\n")

    left = [step for step, result in results.items() if result != DONE]
    log.info(
        "release.finished",
        action="apply" if apply else "check",
        count=len(schools),
        outcome=",".join(left) or DONE,
    )
    if not left:
        out.write("nothing left to do\n")
        return EXIT_OK
    out.write(f"to do: {', '.join(left)}{'' if apply else ' (python -m app.release apply)'}\n")
    return EXIT_TO_DO


def main(
    argv: Sequence[str] | None = None,
    *,
    settings: Settings | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
    lock_wait_seconds: float = LOCK_WAIT_SECONDS,
) -> int:
    out = stdout or sys.stdout
    err = stderr or sys.stderr
    try:
        args = _parser().parse_args(argv)
    except SystemExit as exc:  # argparse already printed the usage error
        return EXIT_OK if exc.code == 0 else EXIT_INVALID
    settings = settings or get_settings()
    try:
        if args.command == "check":
            return run(apply=False, settings=settings, out=out)
        with release_lock(get_engine("app"), wait_seconds=lock_wait_seconds):
            return run(apply=True, before_restart=args.before_restart, settings=settings, out=out)
    except roles.Refused as exc:
        err.write(f"refused: {exc.code}\n")
        log.warning("release.refused", reason=exc.code)
        return EXIT_REFUSED


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
