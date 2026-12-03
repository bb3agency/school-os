"""Provision the school on its dedicated host (FR-PLT-003, ADR-0015; docs/16 §13.2 step 4).

Run ON the dedicated host, after ``db-bootstrap`` and ``migrate``, against the host's own database
(settings from the environment, like every other container)::

    sudo scripts/compose.sh run --rm api python -m app.platform.provision_dedicated \\
        --tenant-id <tenant ID from the panel> --code <code> --name "<school name>" \\
        [--boards CISCE] --owner-name "<display name>" [--owner-email <email>] \\
        [--owner-sign-in-name <name>.<code>] [--owner-delivery one_time_password|email_link]

The control plane chose the tenant ID when the operator provisioned the school (docs/16 §5.4);
the host carries it as ``SOS_DEDICATED_TENANT_ID``. The command refuses unless
``SOS_DEPLOYMENT_MODE=dedicated`` and ``--tenant-id`` equals ``SOS_DEDICATED_TENANT_ID``, and it
refuses when the host already holds a different school (one school per host).

Steps (each resumable; a re-run continues where an interrupted run stopped):

1. ``tenancy.register_tenant`` in a ``platform_session`` with that tenant ID (status
   ``provisioning``) + platform event ``tenant.provisioned``;
2. ``tenancy.initialise_tenant``: wrapped DEK + HMAC key (KMS on hosts) and the system roles;
3. ``platform.service.invite_school_owner``: the invited owner (MFA required, ``owner`` role) with
   their own sign-in (``identity.people``, ADR-0080) +
   platform event ``tenant.owner_invite_created`` + school-chain ``tenant.owner_invited`` (its
   delivery queues the owner's invitation email tenant-side, D62) and ``tenant.provisioned``;
4. ``tenancy.activate_tenant`` + platform and school-chain ``tenant.activated``.

Platform events are ``actor_type = system``; school-chain events are ``actor_type = platform``,
queued in the same platform transaction and delivered right away (``platform.tenant_audit``;
the host's worker retries anything left undelivered, ADR-0020).
Printed: IDs and states, and **once** the owner's sign-in name with their one-time password (or
that a link went to their address). Hand it over in person. Lost or run out before the owner signed
in: the same command again with ``--new-owner-password``.
"""

from __future__ import annotations

import argparse
import sys
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final, TextIO

from pydantic import ValidationError

# Registers the system-role cloning hook in tenancy.POST_PROVISION_HOOKS (as in the worker), so
# step 2 gives the school its roles and the owner invite gets the ``owner`` role.
import app.identity.service  # isort: skip

# Registers the owner-invitation email hook for the school-chain event ``tenant.owner_invited``
# (audit.PLATFORM_EVENT_HOOKS, D62), so step 3's inline delivery queues the owner's email.
import app.notifications.service  # noqa: F401  isort: skip
from app.core.config import DeploymentMode, Settings, get_settings
from app.core.crypto import KeyWrapper, get_key_wrapper
from app.core.db import context_free_session, platform_session
from app.core.errors import Conflict, DomainError
from app.core.ids import new_id
from app.core.logging import get_logger
from app.identity.people import check_new_name, make_first_owner, renew_first_owner
from app.identity.schemas import CredentialOut
from app.platform import service as platform_service
from app.platform import tenant_audit
from app.platform.common import SYSTEM, audit_platform, db_errors
from app.platform.schemas import OwnerIn
from app.platform.tenants import account_actor
from app.tenancy import service as tenancy
from app.tenancy.schemas import TenantProvisionIn

EXIT_OK: Final = 0
EXIT_REFUSED: Final = 1
EXIT_INVALID: Final = 2
TIER: Final = "dedicated"

log = get_logger(__name__)


class Refused(Exception):
    """The host is not in a state where this command may run (reason code only)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True, slots=True)
class Result:
    tenant_id: uuid.UUID
    outcome: str  # created | resumed | already_active
    status: str
    owner_invite: str  # created | pending_role | existing
    owner_membership_id: uuid.UUID | None = None
    credential: CredentialOut | None = None


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m app.platform.provision_dedicated",
        description="Create this dedicated host's school, owner invite and keys (idempotent).",
    )
    p.add_argument("--tenant-id", required=True, help="tenant ID chosen by the control plane")
    p.add_argument("--code", required=True, help="school code (same as in the panel)")
    p.add_argument("--name", required=True, help="school name")
    p.add_argument("--boards", default="", help="comma-separated board codes, e.g. CISCE")
    p.add_argument("--owner-name", required=True)
    p.add_argument("--owner-email", default=None)
    p.add_argument("--owner-sign-in-name", default=None, help="left out: SchoolOS chooses one")
    p.add_argument(
        "--owner-delivery",
        default=None,
        help="one_time_password or email_link; left out: a link when there is an address and "
        "e-mail is on",
    )
    p.add_argument("--owner-language", default="en", help="en or te")
    p.add_argument(
        "--new-owner-password",
        action="store_true",
        help="only a new one-time password, while nobody of the school has signed in",
    )
    return p


def _tenant_ids(statuses: Sequence[str] | None) -> set[uuid.UUID]:
    with context_free_session() as session:
        return set(tenancy.list_tenant_ids(session, statuses))


def _register(tenant_id: uuid.UUID, school: TenantProvisionIn, settings: Settings) -> None:
    with platform_session() as s, db_errors():
        tenancy.register_tenant(s, school, tenant_id=tenant_id)
        audit_platform(
            s,
            SYSTEM,
            "tenant.provisioned",
            "tenant",
            tenant_id,
            {"tier": TIER, "code": school.code}
            | ({"deployment_id": settings.deployment_id} if settings.deployment_id else {}),
            tenant_id=tenant_id,
        )


def _invite_owner(
    tenant_id: uuid.UUID, code: str, owner: OwnerIn, key_version: int
) -> tuple[str, uuid.UUID | None, CredentialOut | None]:
    """Invite the first owner and make their sign-in; ``existing`` when an earlier run already did
    (resume)."""
    account_id = new_id()
    try:
        with platform_session() as s, db_errors():
            user_id, membership_id, role_assigned = platform_service.invite_school_owner(
                s,
                tenant_id=tenant_id,
                subject=str(account_id),
                display_name=owner.display_name,
                email=owner.email,
                language=owner.language,
            )
            if owner.sign_in_name is not None:
                check_new_name(owner.sign_in_name, code)
            credential = make_first_owner(
                s,
                account_id,
                school_code=code,
                display_name=owner.display_name,
                email=owner.email,
                sign_in_name=owner.sign_in_name,
                delivery=owner.delivery or ("email_link" if owner.email else "one_time_password"),
                actor=account_actor(SYSTEM, tenant_id),
            )
            audit_platform(
                s,
                SYSTEM,
                "tenant.owner_invite_created",
                "membership",
                membership_id,
                {"owner_role_assigned": role_assigned},
                tenant_id=tenant_id,
            )
            tenant_audit.enqueue_owner_invited(
                s,
                tenant_id,
                SYSTEM,
                user_id=user_id,
                membership_id=membership_id,
                owner_role_assigned=role_assigned,
                setup_link=credential.one_time_password is None,
            )
            tenant_audit.enqueue(
                s,
                tenant_id,
                SYSTEM,
                "tenant.provisioned",
                {"tier": TIER, "key_version": key_version},
            )
    except Conflict as exc:
        if exc.code in ("sign_in_name_taken", "email_taken", "account_disabled"):
            raise
        # core.create_owner_invite refuses once the school has members: the invite exists.
        return "existing", None, None
    finally:
        tenant_audit.deliver_now(tenant_id)
    return ("created" if role_assigned else "pending_role"), membership_id, credential


def _activate(tenant_id: uuid.UUID) -> None:
    change = {"from": "provisioning", "to": "active"}
    with platform_session() as s, db_errors():
        tenancy.activate_tenant(s, tenant_id)
        audit_platform(
            s,
            SYSTEM,
            "tenant.activated",
            "tenant",
            tenant_id,
            {**change, "tier": TIER},
            tenant_id=tenant_id,
        )
        tenant_audit.enqueue(s, tenant_id, SYSTEM, "tenant.activated", change)
    tenant_audit.deliver_now(tenant_id)


def provision(
    tenant_id: uuid.UUID,
    school: TenantProvisionIn,
    owner: OwnerIn,
    *,
    settings: Settings,
    wrapper: KeyWrapper,
) -> Result:
    if settings.deployment_mode is not DeploymentMode.DEDICATED:
        raise Refused("not_dedicated")
    configured = settings.dedicated_tenant_id
    try:
        matches = configured is not None and uuid.UUID(configured) == tenant_id
    except ValueError:
        matches = False
    if not matches:
        raise Refused("tenant_mismatch")

    everyone = _tenant_ids(None)
    if everyone - {tenant_id}:
        raise Refused("host_has_other_tenant")
    if tenant_id in _tenant_ids(("active",)):
        return Result(tenant_id, "already_active", "active", "existing")
    outcome = "resumed"
    if tenant_id not in everyone:
        _register(tenant_id, school, settings)
        outcome = "created"
    elif tenant_id not in _tenant_ids(("provisioning",)):
        raise Refused("tenant_not_provisioning")  # suspended, offboarding or deleted

    key_version, _key_id = tenancy.initialise_tenant(tenant_id, wrapper=wrapper)
    invite, membership_id, credential = _invite_owner(tenant_id, school.code, owner, key_version)
    if invite == "pending_role":
        raise Refused("owner_role_missing")  # never activate a school without an owner
    _activate(tenant_id)
    log.info("platform.dedicated.provisioned", tenant_id=str(tenant_id), outcome=outcome)
    return Result(tenant_id, outcome, "active", invite, membership_id, credential)


def renew_owner(tenant_id: uuid.UUID, *, settings: Settings) -> Result:
    """``--new-owner-password``: the owner never signed in and their password is lost or ran out."""
    if settings.deployment_mode is not DeploymentMode.DEDICATED:
        raise Refused("not_dedicated")
    if _tenant_ids(("active",)) != {tenant_id}:
        raise Refused("tenant_mismatch")
    with platform_session() as s:
        audit_platform(
            s, SYSTEM, "tenant.owner_password_issued", "tenant", tenant_id, {}, tenant_id=tenant_id
        )
        credential = renew_first_owner(tenant_id, actor=account_actor(SYSTEM, tenant_id))
    return Result(tenant_id, "owner_password_renewed", "active", "existing", None, credential)


def main(
    argv: Sequence[str] | None = None,
    *,
    settings: Settings | None = None,
    wrapper: KeyWrapper | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
) -> int:
    out = stdout or sys.stdout
    err = stderr or sys.stderr
    args = _parser().parse_args(argv)
    try:
        tenant_id = uuid.UUID(args.tenant_id)
        school = TenantProvisionIn(
            code=args.code,
            name=args.name,
            boards=[b.strip() for b in args.boards.split(",") if b.strip()],
            plan_tier=TIER,
            deployment_mode=TIER,
        )
        owner = OwnerIn(
            display_name=args.owner_name,
            email=args.owner_email,
            sign_in_name=args.owner_sign_in_name,
            delivery=args.owner_delivery,
            language=args.owner_language,
        )
    except (ValueError, ValidationError):
        err.write(
            "invalid input: check the tenant ID, code, boards and the owner's email, delivery and "
            "language\n"
        )
        return EXIT_INVALID
    settings = settings or get_settings()
    try:
        result = (
            renew_owner(tenant_id, settings=settings)
            if args.new_owner_password
            else provision(
                tenant_id,
                school,
                owner,
                settings=settings,
                wrapper=wrapper or get_key_wrapper(settings),
            )
        )
    except Refused as exc:
        err.write(f"refused: {exc.code}\n")
        return EXIT_REFUSED
    except DomainError as exc:
        err.write(f"refused: {exc.code}\n")
        return EXIT_REFUSED
    out.write(f"tenant_id={result.tenant_id}\n")
    out.write(f"outcome={result.outcome}\n")
    out.write(f"status={result.status}\n")
    out.write(f"owner_invite={result.owner_invite}\n")
    if result.owner_membership_id is not None:
        out.write(f"owner_membership_id={result.owner_membership_id}\n")
    if result.credential is not None:
        given = result.credential
        out.write(f"owner_sign_in_name={given.sign_in_name}\n")
        out.write(f"owner_one_time_password={given.one_time_password or 'link sent by e-mail'}\n")
        out.write(f"owner_password_works_until={given.expires_at.isoformat()}\n")
    return EXIT_OK


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
