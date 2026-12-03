"""The only owner of a school on its own server is locked out (ADR-0080 decision 8; FR-ACC-094).

    python -m app.identity.recover_owner --sign-in-name lakshmi.sunrise --what password|two-step

A dedicated host has no operators and the control plane cannot reach it, so the two operators of
the runbook (docs/10 §11.4) do it in the host's admin shell: one checked the person and wrote the
ticket, the other runs this. Refused on the shared platform, where the operator console does it, and
for anybody who is not an active owner of this host's school.

``password`` prints a one-time password once (works for 7 days, replaced at the first sign-in);
``two-step`` removes the lost authenticator. Either ends the person's sessions, is written to the
school's audit chain, and tells the person and the school's other owners.

Exit codes: 0 done, 1 refused.
"""

from __future__ import annotations

import argparse
import sys
import uuid
from collections.abc import Sequence

from app.core.config import DeploymentMode, get_settings
from app.core.errors import Conflict, DomainError, NotFound
from app.identity import accounts, owner_access
from app.identity.accounts import Actor


def _owner(sign_in_name: str) -> tuple[uuid.UUID, owner_access.SchoolOwner]:
    settings = get_settings()
    if settings.deployment_mode is DeploymentMode.SHARED or not settings.dedicated_tenant_id:
        raise Conflict("Use the operator console: the school's page.", code="use_console")
    tenant_id = uuid.UUID(settings.dedicated_tenant_id)
    account = accounts.account_by_sign_in_name(sign_in_name)
    for owner in owner_access.school_owners(tenant_id):
        if account is not None and owner.account_id == account.id:
            return tenant_id, owner
    raise NotFound("No active owner of this school has this sign-in name.", code="owner_not_found")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.identity.recover_owner",
        description="Help the locked-out owner of the school on this server.",
    )
    parser.add_argument("--sign-in-name", required=True)
    parser.add_argument("--what", required=True, choices=["password", "two-step"])
    args = parser.parse_args(argv)
    try:
        tenant_id, owner = _owner(args.sign_in_name)
        by = Actor("system", tenant_id=tenant_id)
        if args.what == "two-step":
            owner_access.remove_authenticator(tenant_id, owner, by)
            sys.stdout.write("Done. They sign in with their password and set up a new app.\n")
            return 0
        given = owner_access.give_one_time_password(tenant_id, owner, by)
    except DomainError as exc:
        sys.stderr.write(f"refused: {exc.detail or exc.title} ({exc.code})\n")
        return 1
    sys.stderr.write(
        f"Read this out to the owner. It works once, until {given.expires_at:%d %b %Y}, "
        "and is shown only now:\n"
    )
    sys.stdout.write(f"{given.password}\n")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
