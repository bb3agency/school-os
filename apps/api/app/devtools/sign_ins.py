"""Who signs in to the made-up schools, and with which name (ADR-0080; FR-DEMO-046..048).

Usage::

    python -m app.devtools.sign_ins      (``make dev-host`` runs it at every start)

The seeders (:mod:`app.devtools.seeder`, :mod:`app.devtools.platform_seeder`) call
:func:`prepare_school` and :func:`prepare_operators` before they add the people. Run by itself this
module does the same for everybody who is already in the local database, so a school seeded by an
older version, the demo school included, keeps working without a reset: its people get an account
and the documented password, and their identity of the old sign-in stub is replaced.

Names are in :func:`app.devtools.plan.sign_in_name_for`: ``owner.demo``, ``teacher6a.demo``,
``principal.synth-a``. The short ending ``.demo`` always belongs to the newest demo school, whatever
its generation; an older one that is still there uses its own code.

Refused unless ``SOS_ENV`` is ``local`` or ``ci``, before anything else is imported. stdout gets one
JSON line with counts. Exit codes: 0 ok, 1 failed, 2 refused.
"""

from __future__ import annotations

import json
import re
import sys
import uuid
from collections.abc import Iterable, Mapping, Sequence
from typing import TYPE_CHECKING, Final, TextIO

from app.core.config import Settings, get_settings
from app.devtools.seed_synthetic import EXIT_FAILED, EXIT_OK, EXIT_REFUSED, allowed

if TYPE_CHECKING:
    from app.devtools.plan import OperatorSpec, StaffSpec
    from app.identity.synthetic import MadeUpPerson, Member

REFUSED_MESSAGE: Final = "sign-ins of made-up people are disabled outside local/ci (SOS_ENV)\n"
STAFF_EMAIL: Final = re.compile(r"^([a-z-]+)\.([1-9][0-9]*)@([a-z0-9-]+)\.example\.invalid$")


def _apply(people: Sequence[MadeUpPerson], members: Mapping[str, Member]) -> dict[str, str]:
    """Accounts for these people; those already in the school are pointed at theirs."""
    from app.identity import service as identity  # noqa: PLC0415
    from app.identity import synthetic  # noqa: PLC0415

    subjects = synthetic.ensure_accounts(people)
    issuer = identity.staff_issuer()
    synthetic.relink_staff(
        (members[email].user_id, subject)
        for email, subject in subjects.items()
        if email in members and (members[email].issuer, members[email].subject) != (issuer, subject)
    )
    return subjects


def _members(tenant_id: uuid.UUID) -> dict[str, Member]:
    from app.core.db import tenant_session  # noqa: PLC0415
    from app.identity import synthetic  # noqa: PLC0415

    with tenant_session(tenant_id) as session:
        return {m.email: m for m in synthetic.members(session) if synthetic.is_made_up(m.email)}


def prepare_school(tenant_id: uuid.UUID, staff: Iterable[StaffSpec]) -> dict[str, str]:
    """An account for everybody of a school's plan, before they are added to it. Returns
    ``{e-mail: subject}``. Works for a school that does not exist yet."""
    from app.identity.synthetic import MadeUpPerson  # noqa: PLC0415

    members = _members(tenant_id)
    people = [
        MadeUpPerson(
            realm="staff",
            email=spec.email,
            display_name=spec.display_name,
            sign_in_name=spec.sign_in_name,
            subject=members[spec.email].subject if spec.email in members else None,
        )
        for spec in staff
    ]
    return _apply(people, members)


def prepare_operators(specs: Iterable[OperatorSpec]) -> dict[str, str]:
    """An account for every made-up operator. One who is there already (under the address of an
    older version too) is pointed at it. Returns ``{e-mail: subject}``."""
    from app.identity import synthetic  # noqa: PLC0415
    from app.platform import synthetic as platform_synthetic  # noqa: PLC0415

    specs = list(specs)
    rows = platform_synthetic.operators_by_email()
    known = {s.email: rows.get(s.email) or rows.get(s.former_email) for s in specs}
    people = []
    for spec in specs:
        row = known[spec.email]
        people.append(
            synthetic.MadeUpPerson(
                realm="operator",
                email=spec.email,
                display_name=spec.display_name,
                subject=row.subject if row is not None else None,
            )
        )
    subjects = synthetic.ensure_accounts(people)
    for spec in specs:
        row = known[spec.email]
        if row is not None and (row.email, row.subject) != (spec.email, subjects[spec.email]):
            platform_synthetic.link_operator(row.id, email=spec.email, subject=subjects[spec.email])
    return subjects


# --- everybody who is already there --------------------------------------------------------------


def _existing_staff(code: str, suffix: str, members: Mapping[str, Member]) -> list[MadeUpPerson]:
    from app.devtools import plan  # noqa: PLC0415
    from app.identity.synthetic import MadeUpPerson  # noqa: PLC0415

    names = plan.sign_in_names(suffix)
    out = []
    for email, member in members.items():
        match = STAFF_EMAIL.fullmatch(email)
        if match is None or match.group(3) != code:
            continue
        name = names.get((match.group(1).replace("-", "_"), int(match.group(2))))
        if name is not None:
            out.append(MadeUpPerson("staff", email, member.display_name, name, member.subject))
    return out


def prepare_everybody() -> dict[str, int]:
    """Every made-up person in this database can sign in. Counts only."""
    from app.core.db import context_free_session, tenant_session  # noqa: PLC0415
    from app.devtools import demo, plan  # noqa: PLC0415
    from app.platform import synthetic as platform_synthetic  # noqa: PLC0415
    from app.tenancy import service as tenancy  # noqa: PLC0415

    schools: list[tuple[int, str, uuid.UUID]] = []
    with context_free_session() as session:
        ids = tenancy.list_tenant_ids(session, None)
    for tenant_id in ids:
        with tenant_session(tenant_id) as session:
            tenant = tenancy.get_tenant(session)
        made_here = any(
            tenant_id == plan.tenant_id_for(tenant.code, v) for v in plan.DATASET_VERSIONS
        )
        if made_here and tenant.status != "offboarding":
            schools.append((demo.generation_of(tenant.code) or 0, tenant.code, tenant_id))
    schools.sort()  # an older demo school gives up the short names before the newest takes them
    newest = max((generation for generation, _, _ in schools), default=0)
    staff = 0
    for generation, code, tenant_id in schools:
        suffix = demo.SIGN_IN_SUFFIX if generation and generation == newest else code
        members = _members(tenant_id)
        people = _existing_staff(code, suffix, members)
        if people:
            staff += len(_apply(people, members))
    there = platform_synthetic.operators_by_email()
    specs = [s for s in plan.operator_plan() if s.email in there or s.former_email in there]
    operators = len(prepare_operators(specs)) if specs else 0
    return {"schools": len(schools), "staff": staff, "operators": operators}


def main(
    *,
    settings: Settings | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
) -> int:
    out, err = stdout or sys.stdout, stderr or sys.stderr
    if not allowed(settings):
        err.write(REFUSED_MESSAGE)
        return EXIT_REFUSED
    get_settings()

    from sqlalchemy.exc import SQLAlchemyError  # noqa: PLC0415

    from app.core.errors import DomainError  # noqa: PLC0415
    from app.identity.synthetic import SyntheticAccountError  # noqa: PLC0415

    try:
        counts = prepare_everybody()
    except (SyntheticAccountError, DomainError) as exc:
        err.write(f"sign-ins: {exc}\n")
        return EXIT_FAILED
    except SQLAlchemyError as exc:  # the driver's message can name the connection URL
        err.write(f"sign-ins: the database refused ({type(exc).__name__})\n")
        return EXIT_FAILED
    out.write(json.dumps({"event": "sign_ins.summary", **counts}, sort_keys=True) + "\n")
    return EXIT_OK


__all__ = ["main", "prepare_everybody", "prepare_operators", "prepare_school"]

if __name__ == "__main__":
    raise SystemExit(main())
