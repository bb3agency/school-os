"""``make dev-restamp-issuer``: tie the synthetic and demo staff to the current sign-in address
(FR-DEMO-041). Local/ci only. NEVER touches a school that is not synthetic.

Usage::

    python -m app.devtools.restamp_issuer --admin-database-url URL|- [--dry-run]

Why: every person is the identity ``(idp_issuer, idp_subject)`` (ADR-0023). When ``make
dev-host`` moves the dev OIDC stub to another port (FR-DEMO-038), ``SOS_OIDC_ISSUER`` changes
with it and the people seeded under the old port can no longer sign in. ``make demo-reset``
fixes the demo school by seeding a new generation; this command keeps every school as it is and
re-stamps the issuer instead.

What it changes: ``core.users.idp_issuer`` of a person when ALL of these hold:

- the person carries the generator's markers (IdP subject ``synthetic|...`` or an e-mail under
  ``.example.invalid``; :mod:`app.devtools.synthetic_check`);
- every school the person belongs to is synthetic, by the same detection ``make
  synthetic-check`` uses (the generator's UUIDv5 id or "Synthetic" in the name), and there is
  at least one;
- the stored issuer is a local dev stub issuer (``http://localhost|127.0.0.1|oidc.localhost
  [:port]/schoolos``) other than the current one, and the current ``SOS_OIDC_ISSUER`` is one too.

No application role may change an identity's issuer (by design), so the write uses the database
admin connection like the seeder's ``AdminOwnerBootstrap``. ``-`` reads that URL from stdin so it
never shows in a process list (``scripts/dev.py`` does this). Each school's changes and its audit
event ``user.issuer_restamped`` (counts and the new issuer only, actor ``system``) are written in
one transaction. Re-running changes nothing. stdout gets one JSON summary (codes, IDs and
counts). Exit codes: 0 ok, 1 failed, 2 refused or bad arguments.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Final, TextIO

from app.core.config import Settings, get_settings
from app.devtools.seed_synthetic import EXIT_FAILED, EXIT_OK, EXIT_REFUSED, allowed

if TYPE_CHECKING:
    from sqlalchemy import Engine

REFUSED_MESSAGE: Final = "dev-restamp-issuer is disabled outside local/ci (SOS_ENV)\n"
AUDIT_ACTION: Final = "user.issuer_restamped"
AUDIT_SOURCE: Final = "devtools_restamp_issuer"
REQUEST_ID: Final = "dev-restamp-issuer"
LOCAL_ISSUER: Final = re.compile(
    r"^https?://(localhost|127\.0\.0\.1|oidc\.localhost)(:[0-9]{1,5})?/schoolos$"
)


def local_issuer(issuer: str) -> bool:
    """An issuer of the local dev OIDC stub (staff realm), on any port."""
    return LOCAL_ISSUER.match(issuer) is not None


@dataclass
class SchoolResult:
    tenant_id: uuid.UUID
    code: str
    users: int = 0


@dataclass
class Summary:
    issuer: str
    dry_run: bool
    schools: list[SchoolResult] = field(default_factory=list)
    skipped_other_school: int = 0
    """Marked people who also belong to a school that is not synthetic: never touched."""

    def as_json(self) -> dict[str, Any]:
        return {
            "event": "restamp_issuer.summary",
            "issuer": self.issuer,
            "dry_run": self.dry_run,
            "users": sum(s.users for s in self.schools),
            "schools": [
                {"tenant_id": str(s.tenant_id), "code": s.code, "users": s.users}
                for s in self.schools
                if s.users
            ],
            "skipped_other_school": self.skipped_other_school,
        }


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m app.devtools.restamp_issuer",
        description=(
            "Re-stamp the synthetic and demo staff to the current SOS_OIDC_ISSUER (local/ci only)."
        ),
    )
    p.add_argument(
        "--admin-database-url",
        required=True,
        help="database admin connection URL, or - to read it from stdin",
    )
    p.add_argument("--dry-run", action="store_true", help="count, change nothing")
    return p


# The people to re-stamp, with every school they belong to (LIKE patterns are bound, escaped).
_CANDIDATES = """
SELECT u.id AS user_id, u.idp_issuer, m.tenant_id
FROM core.users AS u LEFT JOIN core.memberships AS m ON m.user_id = u.id
WHERE u.idp_issuer <> :issuer
  AND (u.idp_subject LIKE :subject ESCAPE '\\' OR u.email ILIKE :email ESCAPE '\\')
"""
_UPDATE = """
UPDATE core.users SET idp_issuer = :issuer, version = version + 1
WHERE id = ANY(:ids) AND idp_issuer <> :issuer RETURNING id
"""


def restamp(
    admin: Engine, *, issuer: str, synthetic: dict[uuid.UUID, str], dry_run: bool
) -> Summary:
    """Re-stamp the marked people of the ``synthetic`` schools (id -> code) to ``issuer``."""
    from sqlalchemy import text  # noqa: PLC0415
    from sqlalchemy.orm import Session  # noqa: PLC0415

    from app.audit import service as audit  # noqa: PLC0415
    from app.devtools.synthetic_check import marker_patterns  # noqa: PLC0415

    summary = Summary(issuer=issuer, dry_run=dry_run)
    with admin.connect() as conn:
        rows = conn.execute(
            text(_CANDIDATES),
            {"issuer": issuer, **marker_patterns()},
        ).all()
    schools_of: dict[uuid.UUID, set[uuid.UUID]] = {}
    for row in rows:
        if not local_issuer(str(row.idp_issuer)):
            continue
        schools = schools_of.setdefault(row.user_id, set())
        if row.tenant_id is not None:
            schools.add(row.tenant_id)
    by_school: dict[uuid.UUID, list[uuid.UUID]] = {}
    for user_id, schools in schools_of.items():
        if not schools:
            continue  # no school at all (a purged generation): nobody signs in as them
        if not schools.issubset(synthetic):
            summary.skipped_other_school += 1
            continue
        by_school.setdefault(min(schools), []).append(user_id)
    for tenant_id, code in sorted(synthetic.items(), key=lambda kv: kv[1]):
        ids = sorted(by_school.get(tenant_id, []))
        result = SchoolResult(tenant_id=tenant_id, code=code, users=len(ids))
        summary.schools.append(result)
        if not ids or dry_run:
            continue
        with Session(bind=admin) as session, session.begin():
            changed = len(session.execute(text(_UPDATE), {"issuer": issuer, "ids": ids}).all())
            session.execute(
                text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant_id)}
            )
            audit.record(
                session,
                action=AUDIT_ACTION,
                resource_type="tenant",
                resource_id=tenant_id,
                summary={"users": changed, "issuer": issuer, "source": AUDIT_SOURCE},
                actor_type="system",
                request_id=REQUEST_ID,
            )
            result.users = changed
    return summary


def synthetic_schools(settings: Settings, engine: Engine | None = None) -> dict[uuid.UUID, str]:
    """Synthetic schools (id -> code), detected exactly as ``make synthetic-check`` does (read
    only, as ``sos_app``, each school in its own tenant transaction)."""
    from app.devtools import synthetic_check  # noqa: PLC0415

    own = engine is None
    reader = engine or synthetic_check.read_only_engine(settings.database_url.get_secret_value())
    try:
        report = synthetic_check.scan(reader, settings.env)
    finally:
        if own:
            reader.dispose()
    return {uuid.UUID(s.tenant_id): s.code for s in report.schools if s.synthetic_school}


def main(
    argv: Sequence[str] | None = None,
    *,
    settings: Settings | None = None,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
    reader: Engine | None = None,
) -> int:
    out = stdout or sys.stdout
    err = stderr or sys.stderr
    if not allowed(settings):
        err.write(REFUSED_MESSAGE)
        return EXIT_REFUSED
    settings = settings or get_settings()

    from sqlalchemy import create_engine  # noqa: PLC0415
    from sqlalchemy.exc import SQLAlchemyError  # noqa: PLC0415

    from app.core.logging import get_logger  # noqa: PLC0415

    try:
        args = _parser().parse_args(argv)
    except SystemExit as exc:
        return EXIT_REFUSED if exc.code else EXIT_OK
    url = args.admin_database_url
    if url == "-":
        url = (stdin or sys.stdin).readline().strip()
    if not url:
        err.write("dev-restamp-issuer: no admin database URL was given\n")
        return EXIT_REFUSED
    issuer = settings.oidc_issuer
    if not local_issuer(issuer):
        err.write(
            "dev-restamp-issuer: SOS_OIDC_ISSUER is not the local dev sign-in stub; "
            "nothing was changed\n"
        )
        return EXIT_REFUSED
    log = get_logger("app.devtools.restamp_issuer")
    admin = create_engine(url, pool_size=1, max_overflow=0)
    try:
        schools = synthetic_schools(settings, reader)
        summary = restamp(admin, issuer=issuer, synthetic=schools, dry_run=args.dry_run)
    except SQLAlchemyError as exc:  # never echo the driver message: it can name the URL
        log.error("devtools.restamp_issuer.failed", error_type=type(exc).__name__)
        err.write(
            "dev-restamp-issuer: the database could not be updated. Start Docker Desktop, then "
            "run make dev-restamp-issuer again.\n"
        )
        return EXIT_FAILED
    finally:
        admin.dispose()
    result = summary.as_json()
    log.info("devtools.restamp_issuer.done", count=result["users"], outcome="ok")
    out.write(json.dumps(result, sort_keys=True) + "\n")
    return EXIT_OK


__all__ = [
    "EXIT_FAILED",
    "EXIT_OK",
    "EXIT_REFUSED",
    "local_issuer",
    "main",
    "restamp",
    "synthetic_schools",
]

if __name__ == "__main__":
    raise SystemExit(main())
