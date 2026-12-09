"""Control-plane rows for a school made by ``make seed-synthetic`` (FR-SEED-005; local/ci only).

The synthetic seed (``app.devtools.seeder``) registers its schools through
``tenancy.register_tenant`` with fixed IDs, which leaves them without a fleet row, a billing
account and a subscription, so the operator console showed no schools. Provisioning
(:mod:`app.platform.provisioning`) makes those rows only for a school it creates itself.
:func:`ensure_school_billing` adds them for a school that already exists, through the same
billing functions provisioning uses (``billing.insert_billing_account``,
``billing.insert_subscription``, ``billing.create_draft``), with the platform audit event
``tenant.synthetic_registered``.

Boundaries (ADR-0020): the caller passes the school's code, name and boards (from its own
synthetic plan); nothing here reads a tenant table, opens a ``tenant_session`` or calls
``tenancy``. Refused (``Forbidden``) unless ``SOS_ENV`` is ``local`` or ``ci``, so production
code paths can never reach it. Idempotent: an existing fleet row, account or live subscription
is kept and reported as not created.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final, Literal

from sqlalchemy import select, update

from app.core.config import Environment, get_settings
from app.core.db import platform_session
from app.core.errors import Forbidden
from app.core.ids import new_id
from app.platform import billing
from app.platform import models as m
from app.platform import repository as repo
from app.platform.common import SYSTEM, Actor, audit_platform, db_errors, now
from app.platform.schemas import BillingAccountIn

ALLOWED_ENVS: Final = frozenset({Environment.LOCAL, Environment.CI})
RETIRED_REASON: Final = "The demo school was made anew (make demo-reset)."


@dataclass(frozen=True)
class OperatorRow:
    id: uuid.UUID
    email: str
    subject: str


def operators_by_email() -> dict[str, OperatorRow]:
    """Every operator who was not deactivated, by lower-case e-mail."""
    _require_local()
    o = m.operators
    with platform_session() as s:
        rows = s.execute(
            select(o.c.id, o.c.email, o.c.idp_subject).where(o.c.status != "deactivated")
        ).all()
    return {str(r.email).lower(): OperatorRow(r.id, str(r.email), str(r.idp_subject)) for r in rows}


def link_operator(operator_id: uuid.UUID, *, email: str, subject: str) -> None:
    """Point a made-up operator at their sign-in account (ADR-0080; FR-DEMO-048): their address and
    identity come from an older version of the seeder. Audit ``operator.synthetic_linked``."""
    _require_local()
    with platform_session() as s, db_errors():
        row = repo.get(s, m.operators, operator_id, for_update=True)
        if row is None or not str(row["email"]).lower().endswith("example.invalid"):
            raise Forbidden("This is not a made-up operator.", code="not_local")
        repo.update_row(s, m.operators, operator_id, {"email": email, "idp_subject": subject})
        audit_platform(s, SYSTEM, "operator.synthetic_linked", "operator", operator_id, {})


@dataclass(frozen=True)
class SchoolBilling:
    subscription_id: uuid.UUID
    billing_account_id: uuid.UUID
    created: tuple[str, ...]
    """What this call added: ``deployment``, ``billing_account``, ``subscription``."""


def _require_local() -> None:
    if get_settings().env not in ALLOWED_ENVS:
        raise Forbidden("Synthetic schools exist only in local and CI.", code="not_local")


def retire_school(tenant_id: uuid.UUID) -> bool:
    """The control plane's side of ``make demo-reset`` (FR-QA5-078): the reset purges the school
    through the offboarding purge itself, not through an offboarding run, so its fleet row would
    stay active and billed for ever. Marks it deleted and decommissioned, ends its subscription and
    voids its unpaid invoices. False when there was nothing to do."""
    _require_local()
    with platform_session() as s:
        dep = repo.get_by(s, m.deployments, m.deployments.c.tenant_id == tenant_id)
        if dep is None or dep["tenant_status"] == "deleted":
            return False
        unpaid: list[uuid.UUID] = list(
            s.execute(
                select(m.invoices.c.id).where(
                    m.invoices.c.tenant_id == tenant_id,
                    m.invoices.c.status == "issued",
                    m.invoices.c.amount_paid_inr == 0,
                )
            ).scalars()
        )
    for invoice_id in unpaid:
        billing.void_invoice(SYSTEM, invoice_id, RETIRED_REASON)
    with platform_session() as s, db_errors():
        s.execute(
            update(m.subscriptions)
            .where(
                m.subscriptions.c.tenant_id == tenant_id,
                m.subscriptions.c.status != "cancelled",
            )
            .values(status="cancelled", cancelled_at=now(), cancel_reason=RETIRED_REASON)
        )
        repo.update_row(
            s,
            m.deployments,
            dep["id"],
            {
                "tenant_status": "deleted",
                "tenant_status_reason": "offboarding",
                "status": "decommissioned",
            },
        )
        audit_platform(
            s,
            SYSTEM,
            "tenant.synthetic_retired",
            "tenant",
            tenant_id,
            {"source": "demo_reset"},
            tenant_id=tenant_id,
        )
    return True


def ensure_school_billing(
    actor: Actor,
    *,
    tenant_id: uuid.UUID,
    code: str,
    school_name: str,
    boards: Sequence[str],
    plan_id: uuid.UUID,
    account: BillingAccountIn,
    start_as: Literal["trial", "active"],
    started_on: dt.date,
) -> SchoolBilling:
    """Fleet row (shared tier, active, healthy), billing account and subscription for an
    existing synthetic school. The subscription starts on ``started_on`` (its anchor day); an
    active one gets the draft invoice of its first period, as provisioning does."""
    _require_local()
    created: list[str] = []
    with platform_session() as s, db_errors():
        plan = billing.published_plan(s, plan_id)
        dep = repo.get_by(s, m.deployments, m.deployments.c.tenant_id == tenant_id)
        if dep is None:
            repo.insert_row(
                s,
                m.deployments,
                {
                    "id": new_id(),
                    "tenant_id": tenant_id,
                    "tenant_code": code,
                    "school_name": school_name,
                    "boards": list(boards),
                    "mode": "shared",
                    "tenant_status": "active",
                    "status": "healthy",
                },
            )
            created.append("deployment")
        acc = repo.get_by(s, m.billing_accounts, m.billing_accounts.c.tenant_id == tenant_id)
        if acc is None:
            acc = billing.insert_billing_account(s, tenant_id, account)
            created.append("billing_account")
        sub = repo.get_by(
            s,
            m.subscriptions,
            m.subscriptions.c.tenant_id == tenant_id,
            m.subscriptions.c.status != "cancelled",
        )
        if sub is None:
            sub = billing.insert_subscription(
                s,
                tenant_id=tenant_id,
                account_id=acc["id"],
                plan=plan,
                start_as=start_as,
                price_override=None,
                override_reason=None,
                today=started_on,
            )
            if sub["status"] == "active":
                billing.create_draft(s, SYSTEM, sub, started_on)
            created.append("subscription")
        if created:
            audit_platform(
                s,
                actor,
                "tenant.synthetic_registered",
                "tenant",
                tenant_id,
                {"created": created, "plan_id": str(plan["id"]), "source": "synthetic_seed"},
                tenant_id=tenant_id,
            )
        return SchoolBilling(
            subscription_id=sub["id"], billing_account_id=acc["id"], created=tuple(created)
        )
