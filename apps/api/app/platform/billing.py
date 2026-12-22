"""Plans, subscriptions, billing accounts, GST invoices and payments (FR-PLT-010..019).

Rules (docs/16 §5.6-5.9, §9, §10):
- Plans are versioned; a published plan never changes (DB trigger); a price change is a new
  version.
- Plan changes take effect at the next period (no proration in M0); a cancellation takes effect
  at period end (a trial is cancelled at once).
- Past due is set by a daily sweep; suspension is NEVER automatic: an operator with step-up,
  after the 15-day grace, outside protected exam windows unless a platform_owner overrides.
- Invoices: drafts are generated per subscription and period (idempotent); issuing assigns the
  next gapless number of the Indian financial year under a row lock; issued invoices are frozen.
- GST 18% by default: CGST + SGST when the place of supply equals the supplier's state (AP = 37),
  IGST otherwise; half-up rounding to paise.
- Commercial catalogue (ADR-0038): a plan's one-time "Implementation and data verification" fee
  is charged once, on the subscription's first invoice (the next new invoice if that one is
  voided). An AI answer bundle is a monthly add-on billed in advance with the plan; answers above
  its quota in a calendar month are billed on the next invoice (``usage_month`` stops a second
  charge). Answers are counts from ``platform.usage_daily``, never tenant data.
"""

from __future__ import annotations

import calendar
import datetime as dt
import hashlib
import unicodedata
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Final

from sqlalchemy import RowMapping, and_, func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import platform_session
from app.core.errors import Conflict, NotFound, PreconditionFailed, ValidationFailed
from app.core.ids import new_id
from app.core.logging import get_logger
from app.core.redaction import hex_as_letters
from app.platform import meters, tenant_audit
from app.platform import models as m
from app.platform import repository as repo
from app.platform.common import (
    SYSTEM,
    Actor,
    add_months,
    audit_platform,
    billing_cfg,
    clamp_limit,
    db_errors,
    must,
    now,
    parse_cursor,
    today_ist,
)
from app.platform.payments import get_provider
from app.platform.schemas import (
    AiBundleOut,
    BillingAccountIn,
    BillingAccountOut,
    HbBillingSummary,
    InvoiceLineIn,
    InvoiceOut,
    JobOut,
    PaymentIn,
    PaymentOut,
    PlanIn,
    PlanOut,
    PlanPatch,
    SchoolAiBundle,
    SubscriptionOut,
    SubscriptionStartIn,
    TenantAiAnswersOut,
)
from app.tenancy import service as tenancy

log = get_logger(__name__)
PAISE = Decimal("0.01")


# --- money and GST (pure) ---------------------------------------------------------------------


def round_paise(value: Decimal) -> Decimal:
    return value.quantize(PAISE, rounding=ROUND_HALF_UP)


@dataclass(frozen=True, slots=True)
class TaxTotals:
    tax_type: str
    taxable_value_inr: Decimal
    cgst_inr: Decimal
    sgst_inr: Decimal
    igst_inr: Decimal
    total_inr: Decimal


def compute_tax(
    lines: Iterable[tuple[Decimal, Decimal]], *, supplier_state: str, place_of_supply: str
) -> TaxTotals:
    """``lines`` = (amount_inr, gst_rate). Tax per rate group on the group's taxable value.

    Intra-state (place of supply == supplier state): CGST = SGST = rate/2 each; otherwise IGST.
    """
    by_rate: dict[Decimal, Decimal] = {}
    for amount, rate in lines:
        by_rate[Decimal(rate)] = by_rate.get(Decimal(rate), Decimal("0")) + round_paise(amount)
    taxable = sum(by_rate.values(), Decimal("0"))
    if taxable < 0:
        raise ValidationFailed(
            [{"field": "lines", "code": "negative_total", "message_key": "errors.negative_total"}]
        )
    intra = place_of_supply == supplier_state
    cgst = sgst = igst = Decimal("0.00")
    for rate, base in by_rate.items():
        if intra:
            half = round_paise(base * rate / Decimal(200))
            cgst += half
            sgst += half
        else:
            igst += round_paise(base * rate / Decimal(100))
    return TaxTotals(
        tax_type="cgst_sgst" if intra else "igst",
        taxable_value_inr=round_paise(taxable),
        cgst_inr=round_paise(cgst),
        sgst_inr=round_paise(sgst),
        igst_inr=round_paise(igst),
        total_inr=round_paise(taxable + cgst + sgst + igst),
    )


def financial_year(day: dt.date) -> tuple[str, str]:
    """Indian financial year (1 April - 31 March) as ('2026-27', '26-27')."""
    start = day.year if day.month >= 4 else day.year - 1
    end = (start + 1) % 100
    return f"{start}-{end:02d}", f"{start % 100:02d}-{end:02d}"


def format_invoice_number(prefix: str, fy_short: str, seq: int) -> str:
    number = str(billing_cfg()["invoice_number_format"]).format(
        prefix=prefix, fy_short=fy_short, seq=seq
    )
    if len(number) > 16:  # CGST Rule 46
        raise Conflict("Invoice number would exceed 16 characters.", code="invoice_number_length")
    return number


def _period_months(plan: Mapping[Any, Any]) -> int:
    return 12 if plan["billing_period"] == "annual" else 1


def _period_end(start: dt.date, plan: Mapping[Any, Any], anchor: int | None) -> dt.date:
    """The end of the period starting on ``start``: one billing period later, on the
    subscription's anchor day clamped to that month's length (FR-PLT-015). So a subscription
    billed on the 31st goes 31 Jan -> 28 Feb -> 31 Mar -> 30 Apr instead of staying on the 28th.
    Without an anchor the day is only clamped (the old rule)."""
    end = add_months(start, _period_months(plan))
    if anchor is None:
        return end
    return end.replace(day=min(anchor, calendar.monthrange(end.year, end.month)[1]))


def previous_period_start(start: dt.date, plan: Mapping[Any, Any], anchor: int | None) -> dt.date:
    """The start of the billing period before the one starting on ``start`` (the inverse of
    ``_period_end`` under the current plan's length; D57: the school pull also reads the
    previous period so a crossing recorded just before the roll still reaches the school)."""
    before = add_months(start, -_period_months(plan))
    if anchor is None:
        return before
    return before.replace(day=min(anchor, calendar.monthrange(before.year, before.month)[1]))


# --- one-time fee, AI bundles and overage (pure) ----------------------------------------------

ONE_TIME_FEE_TEXT = "Implementation and data verification (one-time)"


def next_month(day: dt.date) -> dt.date:
    """The first day of the calendar month after ``day``."""
    return add_months(day.replace(day=1), 1)


def ai_overage(answers: int, included: int, rate: Decimal) -> tuple[int, Decimal]:
    """(extra answers, amount) for one calendar month: answers above the bundle's quota."""
    extra = max(int(answers) - int(included), 0)
    return extra, round_paise(Decimal(extra) * Decimal(rate))


def _rupees(amount: Decimal) -> str:
    return f"₹{Decimal(amount):,.2f}"


def overage_description(bundle_name: str, month: dt.date, extra: int, rate: Decimal) -> str:
    return (
        f"AI answers above the {bundle_name} bundle, {calendar.month_name[month.month]} "
        f"{month.year}: {extra:,} extra answers \N{MULTIPLICATION SIGN} {_rupees(rate)}"
    )


def bundle_description(bundle: Mapping[Any, Any], start: dt.date, last_day: dt.date) -> str:
    return (
        f"AI answers: {bundle['name']} bundle, {int(bundle['included_answers']):,} answers a "
        f"month ({start:%d/%m/%Y} to {last_day:%d/%m/%Y})"
    )


# --- plans ------------------------------------------------------------------------------------


def _plan_values(data: PlanIn | PlanPatch) -> dict[str, Any]:
    values = data.model_dump(exclude_unset=isinstance(data, PlanPatch), mode="python")
    if "limits" in values and values["limits"] is not None:
        values["limits"] = {
            k: (str(v) if isinstance(v, Decimal) else v)
            for k, v in values["limits"].items()
            if v is not None
        }
    if "gst_rate" in values:
        values["gst_rate"] = Decimal(values["gst_rate"])
    if values.get("one_time_fee_inr", 0) is None:  # omitted or null: the default 0, or keep
        del values["one_time_fee_inr"]
    return values


def create_plan(actor: Actor, data: PlanIn) -> PlanOut:
    values = _plan_values(data)
    values.setdefault("sac_code", None)
    if values["sac_code"] is None:
        values["sac_code"] = str(billing_cfg()["default_sac_code"])
    with platform_session() as s, db_errors():
        s.execute(select(func.pg_advisory_xact_lock(func.hashtext("platform.plan:" + data.code))))
        version = repo.next_plan_version(s, data.code)
        row = repo.insert_row(
            s,
            m.plans,
            {
                **values,
                "id": new_id(),
                "version": version,
                "status": "draft",
                "created_by": actor.operator_id,
            },
        )
        audit_platform(
            s, actor, "plan.created", "plan", row["id"], {"code": data.code, "version": version}
        )
        return PlanOut.model_validate(dict(row))


def list_plans(status: str | None = None) -> list[PlanOut]:
    with platform_session() as s:
        stmt = select(m.plans).order_by(m.plans.c.code, m.plans.c.version.desc())
        if status:
            stmt = stmt.where(m.plans.c.status == status)
        return [PlanOut.model_validate(dict(r)) for r in s.execute(stmt).mappings()]


def get_plan(plan_id: uuid.UUID) -> PlanOut:
    with platform_session() as s:
        row = repo.get(s, m.plans, plan_id)
    if row is None:
        raise NotFound("Plan not found")
    return PlanOut.model_validate(dict(row))


def update_plan(
    actor: Actor, plan_id: uuid.UUID, data: PlanPatch, *, expected_version: int | None = None
) -> PlanOut:
    """Edit a draft. ``expected_version`` is the If-Match ``row_version`` (412 when stale); a
    published plan answers 409 ``plan_published`` whatever the ETag."""
    with platform_session() as s, db_errors():
        row = repo.get(s, m.plans, plan_id, for_update=True)
        if row is None:
            raise NotFound("Plan not found")
        if row["status"] != "draft":
            raise Conflict(
                "Published plans cannot change; create a new version.", code="plan_published"
            )
        if expected_version is not None and row["row_version"] != expected_version:
            raise PreconditionFailed()
        values = _plan_values(data)
        merged = {**dict(row), **values}
        if (merged["pricing_model"] == "per_student") != (
            merged["per_student_price_inr"] is not None
        ):
            raise ValidationFailed(
                [
                    {
                        "field": "per_student_price_inr",
                        "code": "invalid",
                        "message_key": "errors.invalid",
                    }
                ]
            )
        # ``version`` is the catalogue version and never moves; the edit counter does.
        row = repo.update_row(
            s,
            m.plans,
            plan_id,
            {**values, "row_version": m.plans.c.row_version + 1},
            bump_version=False,
        )
        audit_platform(s, actor, "plan.updated", "plan", plan_id, {"fields": sorted(values)})
        return PlanOut.model_validate(dict(row))


def set_plan_status(actor: Actor, plan_id: uuid.UUID, status: str) -> PlanOut:
    allowed = {"published": "draft", "retired": "published"}
    with platform_session() as s, db_errors():
        row = repo.get(s, m.plans, plan_id, for_update=True)
        if row is None:
            raise NotFound("Plan not found")
        if row["status"] != allowed[status]:
            raise Conflict(f"Only a {allowed[status]} plan can be {status}.", code="invalid_state")
        values: dict[str, Any] = {"status": status}
        if status == "published":
            values["published_at"] = now()
        row = repo.update_row(s, m.plans, plan_id, values, bump_version=False)
        audit_platform(
            s,
            actor,
            f"plan.{status}",
            "plan",
            plan_id,
            {"code": row["code"], "version": row["version"]},
        )
        return PlanOut.model_validate(dict(row))


# --- billing accounts -------------------------------------------------------------------------


def insert_billing_account(s: Session, tenant_id: uuid.UUID, data: BillingAccountIn) -> RowMapping:
    return repo.insert_row(
        s, m.billing_accounts, {**data.model_dump(), "id": new_id(), "tenant_id": tenant_id}
    )


def get_billing_account(tenant_id: uuid.UUID) -> BillingAccountOut:
    with platform_session() as s:
        row = repo.get_by(s, m.billing_accounts, m.billing_accounts.c.tenant_id == tenant_id)
    if row is None:
        raise NotFound("Billing account not found")
    return BillingAccountOut.model_validate(dict(row))


def put_billing_account(
    actor: Actor, tenant_id: uuid.UUID, data: BillingAccountIn, *, expected_version: int | None
) -> BillingAccountOut:
    """Changes apply to future invoices only (issued invoices keep their snapshot)."""
    with platform_session() as s, db_errors():
        row = repo.get_by(
            s, m.billing_accounts, m.billing_accounts.c.tenant_id == tenant_id, for_update=True
        )
        if row is None:
            raise NotFound("Billing account not found")
        if expected_version is not None and row["version"] != expected_version:
            raise PreconditionFailed()
        values = data.model_dump()
        changed = sorted(k for k, v in values.items() if row[k] != v)
        row = repo.update_row(s, m.billing_accounts, row["id"], values)
        audit_platform(
            s,
            actor,
            "billing_account.updated",
            "billing_account",
            row["id"],
            {"fields": changed},
            tenant_id=tenant_id,
        )
        return BillingAccountOut.model_validate(dict(row))


# --- subscriptions ----------------------------------------------------------------------------


def published_plan(s: Session, plan_id: uuid.UUID) -> RowMapping:
    plan = repo.get(s, m.plans, plan_id)
    if plan is None or plan["status"] != "published":
        raise ValidationFailed(
            [{"field": "plan_id", "code": "plan_not_available", "message_key": "errors.plan"}]
        )
    return plan


def insert_subscription(
    s: Session,
    *,
    tenant_id: uuid.UUID,
    account_id: uuid.UUID,
    plan: RowMapping,
    start_as: str,
    price_override: Decimal | None,
    override_reason: str | None,
    today: dt.date,
) -> RowMapping:
    trial = start_as == "trial"
    trial_days = int(plan["trial_days"])
    end = (
        today + dt.timedelta(days=max(trial_days, 1))
        if trial
        else _period_end(today, plan, today.day)
    )
    return repo.insert_row(
        s,
        m.subscriptions,
        {
            "id": new_id(),
            "tenant_id": tenant_id,
            "billing_account_id": account_id,
            "plan_id": plan["id"],
            "status": "trial" if trial else "active",
            "trial_ends_at": (dt.datetime.combine(end, dt.time(), dt.UTC) if trial else None),
            "current_period_start": today,
            "current_period_end": end,
            "billing_anchor_day": today.day,
            "price_override_inr": price_override,
            "override_reason": override_reason,
        },
    )


def _sub_or_404(s: Session, sub_id: uuid.UUID) -> RowMapping:
    row = repo.get(s, m.subscriptions, sub_id, for_update=True)
    if row is None:
        raise NotFound("Subscription not found")
    return row


def list_subscriptions(
    status: str | None = None, limit: int = 50, cursor: str | None = None
) -> tuple[list[SubscriptionOut], str | None]:
    limit = clamp_limit(limit)
    conds = [m.subscriptions.c.status == status] if status else []
    with platform_session() as s:
        rows = repo.list_rows(s, m.subscriptions, *conds, limit=limit, cursor=parse_cursor(cursor))
    items = [SubscriptionOut.model_validate(dict(r)) for r in rows[:limit]]
    return items, (str(rows[limit - 1]["id"]) if len(rows) > limit else None)


def get_subscription(sub_id: uuid.UUID) -> SubscriptionOut:
    with platform_session() as s:
        row = repo.get(s, m.subscriptions, sub_id)
    if row is None:
        raise NotFound("Subscription not found")
    return SubscriptionOut.model_validate(dict(row))


def activate_subscription(
    actor: Actor, sub_id: uuid.UUID, *, today: dt.date | None = None
) -> SubscriptionOut:
    today = today or today_ist()
    with platform_session() as s, db_errors():
        sub = _sub_or_404(s, sub_id)
        if sub["status"] != "trial":
            raise Conflict("Only a trial can be activated.", code="invalid_state")
        plan = repo.get(s, m.plans, sub["pending_plan_id"] or sub["plan_id"])
        plan = must(plan)
        values: dict[str, Any] = {
            "status": "active",
            "plan_id": plan["id"],
            "pending_plan_id": None,
            "current_period_start": today,
            "current_period_end": _period_end(today, plan, today.day),
            "billing_anchor_day": today.day,
        }
        if sub["ai_bundle_id"] is not None:
            # Trial answers are free: the bundle counts from the month after activation.
            values["ai_bundle_from"] = max(sub["ai_bundle_from"], next_month(today))
        sub = repo.update_row(s, m.subscriptions, sub_id, values)
        audit_platform(
            s,
            actor,
            "subscription.activated",
            "subscription",
            sub_id,
            {},
            tenant_id=sub["tenant_id"],
        )
        # Billing in advance: the first period's draft invoice.
        create_draft(s, SYSTEM, sub, today)
        return SubscriptionOut.model_validate(dict(sub))


def extend_trial(actor: Actor, sub_id: uuid.UUID, trial_ends_at: dt.datetime) -> SubscriptionOut:
    with platform_session() as s, db_errors():
        sub = _sub_or_404(s, sub_id)
        if sub["status"] != "trial":
            raise Conflict("Only a trial can be extended.", code="invalid_state")
        if trial_ends_at <= max(sub["trial_ends_at"], now()):
            raise ValidationFailed(
                [{"field": "trial_ends_at", "code": "not_later", "message_key": "errors.not_later"}]
            )
        end_day = today_ist(trial_ends_at)  # billing days are IST days (audit L-07)
        sub = repo.update_row(
            s,
            m.subscriptions,
            sub_id,
            {
                "trial_ends_at": trial_ends_at,
                "current_period_end": max(
                    end_day, sub["current_period_start"] + dt.timedelta(days=1)
                ),
            },
        )
        audit_platform(
            s,
            actor,
            "subscription.trial_extended",
            "subscription",
            sub_id,
            {"trial_ends_on": end_day.isoformat()},
            tenant_id=sub["tenant_id"],
        )
        return SubscriptionOut.model_validate(dict(sub))


def _coming_invoices(s: Session, sub: Mapping[Any, Any]) -> list[RowMapping]:
    """The subscription's own live (not void) invoices for periods after the current one: the
    monthly run and the operators bill a period before it starts."""
    i = m.invoices
    return list(
        s.execute(
            select(i)
            .where(
                i.c.subscription_id == sub["id"],
                i.c.status != "void",
                i.c.period_start >= sub["current_period_end"],
            )
            .order_by(i.c.period_start, i.c.id)
        ).mappings()
    )


def _numbered(s: Session, row: Mapping[Any, Any]) -> Mapping[Any, Any] | None:
    """The numbered invoice that bills an invoice row: the row itself, or the group's numbered
    invoice that bills this school draft (ADR-0069; FR-DDA-150). ``None`` while it is a draft."""
    if row["status"] != "draft":
        return row
    if row["consolidated_into_id"] is None:
        return None
    group = must(repo.get(s, m.invoices, row["consolidated_into_id"]))
    return None if group["status"] == "draft" else group


def _refuse_when_invoiced(s: Session, sub: Mapping[Any, Any]) -> None:
    """409 ``next_period_invoiced`` when a coming period already has a numbered invoice: that
    invoice is frozen at the old plan and covers its days, so a plan change or a cancellation
    "at the next period" could not be billed as it says (FR-PYR-002)."""
    for row in _coming_invoices(s, sub):
        invoiced = _numbered(s, row)
        if invoiced is not None:
            raise Conflict(
                f"The period from {row['period_start'].isoformat()} is already invoiced "
                f"({invoiced['invoice_number']}). Void that invoice first, or do this after "
                "that period has started.",
                code="next_period_invoiced",
            )


def _redraft_coming_periods(s: Session, actor: Actor, sub: Mapping[Any, Any]) -> None:
    """Price the drafts of coming periods again after the subscription changed (FR-PYR-001).

    ``sub`` is the row after the change. The monthly run drafts a period weeks before it starts;
    kept as it was, that draft billed the old plan and, after a move to yearly billing, one month
    of the year only, because the year's own draft overlapped it and was never made. A draft an
    operator edited, or one a group's consolidated invoice bills, is never thrown away: 409
    ``next_period_draft_edited`` and the change is undone with it.

    Everyone else locks an invoice before its subscription; here the subscription is locked
    already, so the drafts are taken with SKIP LOCKED and never waited for."""
    i = m.invoices
    for row in _coming_invoices(s, sub):
        if _numbered(s, row) is not None:
            continue
        if row["consolidated_into_id"] is not None or row["version"] != 1:
            raise Conflict(
                f"The draft invoice for the period from {row['period_start'].isoformat()} was "
                "changed by hand or is on a group's invoice. Discard that draft first; a new one "
                "is made by itself.",
                code="next_period_draft_edited",
            )
        locked = s.execute(
            select(i.c.id)
            .where(i.c.id == row["id"], i.c.status == "draft", i.c.version == 1)
            .with_for_update(skip_locked=True)
        ).first()
        if locked is None:
            raise Conflict("The invoice changed. Reload and try again.", code="invoice_changed")
        repo.delete_row(s, i, row["id"])
        audit_platform(
            s,
            actor,
            "invoice.draft_discarded",
            "invoice",
            row["id"],
            {"cause": "subscription_changed", "subscription_id": str(sub["id"])},
            tenant_id=sub["tenant_id"],
        )
        create_draft(s, SYSTEM, sub, row["period_start"])


def change_plan(
    actor: Actor, sub_id: uuid.UUID, plan_id: uuid.UUID, *, expected_version: int | None = None
) -> SubscriptionOut:
    """Takes effect at the next period (a trial's at once). Drafts of coming periods are made
    again with the new plan; 409 ``next_period_invoiced`` or ``next_period_draft_edited``."""
    with platform_session() as s, db_errors():
        sub = _sub_or_404(s, sub_id)
        _check_sub_version(sub, expected_version)
        if sub["status"] == "cancelled":
            raise Conflict("The subscription is cancelled.", code="invalid_state")
        new_plan = published_plan(s, plan_id)
        current = repo.get(s, m.plans, sub["plan_id"])
        current = must(current)
        if new_plan["tier"] != current["tier"]:
            raise Conflict("Moving between tiers needs a migration project.", code="tier_change")
        if sub["ai_bundle_id"] is not None:
            _monthly_only([new_plan])
        if sub["status"] == "trial":
            values: dict[str, Any] = {"plan_id": plan_id, "pending_plan_id": None}
        else:
            _refuse_when_invoiced(s, sub)
            values = {"pending_plan_id": None if plan_id == sub["plan_id"] else plan_id}
        sub = repo.update_row(s, m.subscriptions, sub_id, values)
        _redraft_coming_periods(s, actor, sub)
        audit_platform(
            s,
            actor,
            "subscription.plan_changed",
            "subscription",
            sub_id,
            {"plan_id": str(plan_id), "effective": "now" if "plan_id" in values else "next_period"},
            tenant_id=sub["tenant_id"],
        )
        return SubscriptionOut.model_validate(dict(sub))


def _check_sub_version(sub: Mapping[Any, Any], expected_version: int | None) -> None:
    """The If-Match of a subscription action (412 when stale; audit 2026-10-06 R-04). The API
    always passes it; only in-process callers (seeders, jobs) leave it out."""
    if expected_version is not None and sub["version"] != expected_version:
        raise PreconditionFailed()


def set_price_override(
    actor: Actor,
    sub_id: uuid.UUID,
    amount: Decimal | None,
    reason: str | None,
    *,
    expected_version: int | None = None,
) -> SubscriptionOut:
    with platform_session() as s, db_errors():
        before = _sub_or_404(s, sub_id)
        _check_sub_version(before, expected_version)
        sub = repo.update_row(
            s, m.subscriptions, sub_id, {"price_override_inr": amount, "override_reason": reason}
        )
        _redraft_coming_periods(s, actor, sub)
        was = before["price_override_inr"]
        audit_platform(
            s,
            actor,
            "subscription.price_override_set",
            "subscription",
            sub_id,
            {
                "change": "cleared" if amount is None else "set" if was is None else "changed",
                "plan_id": before["plan_id"],
                "previous_price_override_inr": _money_text(was),
                "price_override_inr": _money_text(amount),
                "previous_reason_sha256": _reason_digest(before["override_reason"]),
                "reason_sha256": _reason_digest(reason),
            },
            tenant_id=sub["tenant_id"],
        )
        return SubscriptionOut.model_validate(dict(sub))


def _money_text(value: Decimal | None) -> str | None:
    return None if value is None else f"{Decimal(value):.2f}"


def _reason_digest(reason: str | None) -> str | None:
    """SHA-256 of an operator's free-text reason, for the audit chain (api-auth audit 2026-10-04
    hardening note): every event is bound to the exact reason given then, while the chain keeps
    ids, codes and amounts only (docs/05 §5, docs/16 §16). The 64 hex digits are written with
    the letters a-p (0 -> a ... f -> p), so the summary's personal-data check (digit runs, phone
    numbers) never meets a digest."""
    if reason is None:
        return None
    raw = hashlib.sha256(unicodedata.normalize("NFC", reason).encode()).hexdigest()
    return hex_as_letters(raw)


def list_ai_bundles(status: str | None = None) -> list[AiBundleOut]:
    with platform_session() as s:
        stmt = select(m.ai_bundles).order_by(
            m.ai_bundles.c.included_answers, m.ai_bundles.c.version.desc()
        )
        if status:
            stmt = stmt.where(m.ai_bundles.c.status == status)
        return [AiBundleOut.model_validate(dict(r)) for r in s.execute(stmt).mappings()]


def _monthly_only(plans: Iterable[Mapping[Any, Any] | None]) -> None:
    if any(p is not None and p["billing_period"] != "monthly" for p in plans):
        raise Conflict(
            "AI answer bundles are monthly; they need a monthly plan.",
            code="ai_bundle_needs_monthly_plan",
        )


def set_ai_bundle(
    actor: Actor,
    sub_id: uuid.UUID,
    bundle_id: uuid.UUID | None,
    *,
    today: dt.date | None = None,
    expected_version: int | None = None,
) -> SubscriptionOut:
    """Choose, change or remove the AI answer bundle (docs/16 §5.7).

    A new bundle counts from the first full calendar month after today (a trial's from the month
    after activation). A change keeps that month and applies to the next invoice and to the quota
    of any month not yet billed; nothing already invoiced is prorated.
    """
    today = today or today_ist()
    with platform_session() as s, db_errors():
        sub = _sub_or_404(s, sub_id)
        _check_sub_version(sub, expected_version)
        if sub["status"] == "cancelled":
            raise Conflict("The subscription is cancelled.", code="invalid_state")
        if bundle_id is None:
            values: dict[str, Any] = {"ai_bundle_id": None, "ai_bundle_from": None}
            action, summary = "subscription.ai_bundle_removed", {}
        else:
            bundle = repo.get(s, m.ai_bundles, bundle_id)
            if bundle is None or bundle["status"] != "published":
                raise ValidationFailed(
                    [
                        {
                            "field": "ai_bundle_id",
                            "code": "ai_bundle_not_available",
                            "message_key": "errors.ai_bundle",
                        }
                    ]
                )
            plan_ids = (sub["plan_id"], sub["pending_plan_id"])
            _monthly_only(repo.get(s, m.plans, p) for p in plan_ids if p is not None)
            values = {
                "ai_bundle_id": bundle_id,
                "ai_bundle_from": sub["ai_bundle_from"] or next_month(today),
            }
            action = "subscription.ai_bundle_set"
            summary = {"ai_bundle_code": bundle["code"], "ai_bundle_version": bundle["version"]}
        sub = repo.update_row(s, m.subscriptions, sub_id, values)
        _redraft_coming_periods(s, actor, sub)
        audit_platform(
            s, actor, action, "subscription", sub_id, summary, tenant_id=sub["tenant_id"]
        )
        out = SubscriptionOut.model_validate(dict(sub))
    _sync_ai_allowance_now(out.tenant_id)
    return out


# --- the school's AI budget follows its bundle (owner decision 2026-10-03; ADR-0020 B3) -------


def ai_allowance_for(s: Session, tenant_id: uuid.UUID) -> int | None:
    """Included answers a month of the school's live subscription's bundle (platform data
    only), or ``None`` without a bundle or a live subscription."""
    stmt = (
        select(m.ai_bundles.c.included_answers)
        .select_from(
            m.subscriptions.join(m.ai_bundles, m.ai_bundles.c.id == m.subscriptions.c.ai_bundle_id)
        )
        .where(m.subscriptions.c.tenant_id == tenant_id, m.subscriptions.c.status != "cancelled")
        .order_by(m.subscriptions.c.created_at.desc())
        .limit(1)
    )
    value = s.execute(stmt).scalar_one_or_none()
    return None if value is None else int(value)


def sync_ai_allowance(tenant_id: uuid.UUID) -> bool:
    """Hand the bundle's included answers to a shared-tier school (``True`` if it changed).

    The school derives its monthly AI budget from this number (``knowledge.policy``). The only
    tenant-side step is the lifecycle-style ``tenancy.set_ai_answer_allowance`` (ADR-0020
    amendment B3): one count in, a flag out, in the school's own session. Idempotent; called
    after a bundle change and by the daily collector, which repairs a missed or failed write.
    Dedicated-tier schools live on their own host and are not reached from here (docs/16 §19
    Q18).
    """
    with platform_session() as s:
        dep = repo.get_by(s, m.deployments, m.deployments.c.tenant_id == tenant_id)
        if dep is None or dep["mode"] != "shared":
            return False
        answers = ai_allowance_for(s, tenant_id)
    return tenancy.set_ai_answer_allowance(tenant_id, answers)


def _sync_ai_allowance_now(tenant_id: uuid.UUID) -> None:
    """Best effort after the platform change has committed: a failure is logged (ids only) and
    the daily collector catches up; the operator's action stands."""
    try:
        sync_ai_allowance(tenant_id)
    except Exception as exc:
        log.warning(
            "platform.ai_allowance.sync_failed",
            tenant_id=str(tenant_id),
            error_type=type(exc).__name__,
        )


def cancel_subscription(actor: Actor, sub_id: uuid.UUID, reason: str) -> SubscriptionOut:
    """A trial ends at once, a paid subscription at its period end. 409 ``next_period_invoiced``
    while a period after that end has a numbered invoice: the school would be reminded and
    marked overdue for days it does not have."""
    with platform_session() as s, db_errors():
        sub = _sub_or_404(s, sub_id)
        if sub["status"] == "cancelled":
            raise Conflict("Already cancelled.", code="invalid_state")
        if sub["status"] == "trial":
            values: dict[str, Any] = {
                "status": "cancelled",
                "cancelled_at": now(),
                "cancel_reason": reason,
            }
        else:
            _refuse_when_invoiced(s, sub)
            values = {"cancel_at_period_end": True, "cancel_reason": reason}
        sub = repo.update_row(s, m.subscriptions, sub_id, values)
        audit_platform(
            s,
            actor,
            "subscription.cancelled",
            "subscription",
            sub_id,
            {"at_period_end": sub["status"] != "cancelled"},
            tenant_id=sub["tenant_id"],
        )
        return SubscriptionOut.model_validate(dict(sub))


def keep_subscription(actor: Actor, sub_id: uuid.UUID) -> SubscriptionOut:
    """Take back a cancellation at period end before it happens (FR-PYR-005): the subscription
    goes on and its next period is billed as usual. 409 ``invalid_state`` when nothing is
    pending; after the end a new subscription is started instead."""
    with platform_session() as s, db_errors():
        sub = _sub_or_404(s, sub_id)
        if sub["status"] == "cancelled" or not sub["cancel_at_period_end"]:
            raise Conflict("No cancellation is pending.", code="invalid_state")
        sub = repo.update_row(
            s, m.subscriptions, sub_id, {"cancel_at_period_end": False, "cancel_reason": None}
        )
        audit_platform(
            s,
            actor,
            "subscription.cancel_withdrawn",
            "subscription",
            sub_id,
            {},
            tenant_id=sub["tenant_id"],
        )
        return SubscriptionOut.model_validate(dict(sub))


def start_subscription(
    actor: Actor, tenant_id: uuid.UUID, data: SubscriptionStartIn, *, today: dt.date | None = None
) -> SubscriptionOut:
    """A new subscription for a school that has none any more (FR-PYR-006): a trial that was
    ended or a paid plan that was cancelled, and the school stays or comes back. Uses the
    school's billing account. A school suspended for billing is lifted, like a reactivation,
    unless it is on a security hold.

    409 ``subscription_exists``, ``invalid_state`` (the school is closing), ``tier_change`` (a
    plan of the other tier) and ``overdue_invoices`` (what the earlier subscription still owes is
    paid or voided first)."""
    today = today or today_ist()
    with platform_session() as s, db_errors():
        dep = repo.get_by(s, m.deployments, m.deployments.c.tenant_id == tenant_id, for_update=True)
        if dep is None:
            raise NotFound("School not found")
        if dep["tenant_status"] in CLOSED_SCHOOL_STATUSES:
            raise Conflict("The school is closing.", code="invalid_state")
        if repo.live_subscription(s, tenant_id) is not None:
            raise Conflict("The school already has a subscription.", code="subscription_exists")
        plan = published_plan(s, data.plan_id)
        if plan["tier"] != dep["mode"]:
            raise Conflict("Moving between tiers needs a migration project.", code="tier_change")
        earlier: list[uuid.UUID] = list(
            s.execute(
                select(m.subscriptions.c.id).where(m.subscriptions.c.tenant_id == tenant_id)
            ).scalars()
        )
        if any(repo.overdue_invoices(s, sub_id, today) for sub_id in earlier):
            raise Conflict("Overdue invoices must be paid first.", code="overdue_invoices")
        account = must(
            repo.get_by(s, m.billing_accounts, m.billing_accounts.c.tenant_id == tenant_id)
        )
        sub = insert_subscription(
            s,
            tenant_id=tenant_id,
            account_id=account["id"],
            plan=plan,
            start_as=data.start_as,
            price_override=None,
            override_reason=None,
            today=today,
        )
        audit_platform(
            s,
            actor,
            "subscription.started",
            "subscription",
            sub["id"],
            {"plan_id": str(plan["id"]), "start_as": data.start_as},
            tenant_id=tenant_id,
        )
        if sub["status"] == "active":  # billing in advance, as at provisioning
            create_draft(s, SYSTEM, sub, today)
        resumed = _lift_billing_suspension(s, actor, dep)
        out = SubscriptionOut.model_validate(dict(sub))
    if resumed:
        tenant_audit.deliver_now(tenant_id)
    return out


def _lift_billing_suspension(s: Session, actor: Actor, dep: Mapping[Any, Any]) -> bool:
    """A shared school suspended for billing, and not on a security hold, is active again (the
    caller holds the deployment lock and delivers the school's audit copy after the commit)."""
    if not (
        dep["mode"] == "shared"
        and dep["tenant_status"] == "suspended"
        and dep["tenant_status_reason"] == "billing"
        and not dep["security_hold"]
    ):
        return False
    tenancy.reactivate_tenant(s, dep["tenant_id"])
    repo.update_row(
        s, m.deployments, dep["id"], {"tenant_status": "active", "tenant_status_reason": None}
    )
    tenant_audit.enqueue(s, dep["tenant_id"], actor, "tenant.reactivated", {"cause": "billing"})
    return True


def end_subscription_for_closure(
    s: Session, actor: Actor, tenant_id: uuid.UUID, *, reason: str
) -> None:
    """End the school's live subscription at once because the school is closing (offboarding
    approved; audit 2026-10-05 hardening "invoices for closed schools"). Called in the
    offboarding transaction. Issued invoices stay as they are; open drafts are left for the
    billing admin to discard. No-op without a live subscription."""
    sub = repo.live_subscription(s, tenant_id, for_update=True)
    if sub is None:
        return
    repo.update_row(
        s,
        m.subscriptions,
        sub["id"],
        {"status": "cancelled", "cancelled_at": now(), "cancel_reason": reason},
    )
    audit_platform(
        s,
        actor,
        "subscription.cancelled",
        "subscription",
        sub["id"],
        {"at_period_end": False, "school_closing": True},
        tenant_id=tenant_id,
    )


CLOSED_SCHOOL_STATUSES: Final = ("offboarding", "deleted")
# usage_threshold_events.metric of the AI answer quota alerts (usage.check_ai_quota).
AI_QUOTA_METRIC: Final = "ai_answers"


@dataclass(frozen=True, slots=True)
class ProtectedWindow:
    """A board window in which a billing suspension needs a platform owner (docs/16 §9.3).

    Seeded from the portal calendar (ADR-0057): ``verified`` is ``False`` while its dates are
    the calendar's expectation, not an official one; the refusal and the audit say so."""

    key: str
    name: str
    boards: tuple[str, ...]
    start: dt.date
    end: dt.date
    verified: bool

    def described(self) -> str:
        """``name (expected dates, not verified)`` for an operator-facing refusal."""
        if self.verified:
            return self.name
        dates = f"{self.start:%d/%m/%Y} to {self.end:%d/%m/%Y}"
        return f"{self.name}, expected {dates}, not verified"


def protected_windows() -> list[ProtectedWindow]:
    """``billing.yaml`` ``protected_windows`` (a copy of the portal calendar's board windows,
    kept equal by tests/platform/test_board_sync.py; ADR-0057)."""
    out: list[ProtectedWindow] = []
    for window in billing_cfg().get("protected_windows") or []:
        name = str(window["name"])
        out.append(
            ProtectedWindow(
                key=str(window.get("key") or name),
                name=name,
                boards=tuple(str(b) for b in window.get("boards") or ()),
                start=dt.date.fromisoformat(str(window["start"])),
                end=dt.date.fromisoformat(str(window["end"])),
                # A hand-entered window without the flag was checked by whoever entered it.
                verified=bool(window.get("verified", True)),
            )
        )
    return out


def protected_window(boards: Sequence[str], day: dt.date) -> ProtectedWindow | None:
    """The first window containing ``day`` that applies to a school with ``boards`` (a window
    with no boards applies to every school). ``boards`` = ``platform.deployments.boards``,
    kept current by the daily usage collector (ADR-0057)."""
    own = set(boards)
    for window in protected_windows():
        applies = not window.boards or bool(own.intersection(window.boards))
        if window.start <= day <= window.end and applies:
            return window
    return None


def in_protected_window(boards: Sequence[str], day: dt.date) -> str | None:
    window = protected_window(boards, day)
    return window.name if window is not None else None


def suspend_subscription(
    actor: Actor,
    sub_id: uuid.UUID,
    reason: str,
    *,
    actor_is_owner: bool,
    exam_window_override: bool,
    today: dt.date | None = None,
) -> SubscriptionOut:
    """Billing suspension: only from past_due after grace; never automatic (docs/16 §9)."""
    today = today or today_ist()
    with platform_session() as ps:
        sub0 = repo.get(ps, m.subscriptions, sub_id)
        dep = (
            repo.get_by(ps, m.deployments, m.deployments.c.tenant_id == sub0["tenant_id"])
            if sub0
            else None
        )
    if sub0 is None or dep is None:
        raise NotFound("Subscription not found")
    with platform_session() as s, db_errors():
        sub = _sub_or_404(s, sub_id)
        # Under the deployment lock, as reactivate_subscription (R-18): a security hold or an
        # offboarding placed meanwhile is never overwritten with reason "billing" (FR-PLT-014).
        dep = must(repo.get(s, m.deployments, dep["id"], for_update=True))
        shared_active = dep["mode"] == "shared" and dep["tenant_status"] == "active"
        if sub["status"] != "past_due":
            raise Conflict("Only a past-due subscription can be suspended.", code="invalid_state")
        if sub["grace_ends_on"] is None or today < sub["grace_ends_on"]:
            raise Conflict("The 15-day grace period has not ended.", code="grace_not_over")
        if not repo.overdue_invoices(s, sub_id, today):
            raise Conflict("Nothing is overdue any more.", code="nothing_overdue")
        window = protected_window(dep["boards"], today)
        override_by = None
        if window is not None:
            if not (exam_window_override and actor_is_owner):
                raise Conflict(
                    f"Today is inside a protected exam window ({window.described()}); "
                    "a platform owner must approve.",
                    code="exam_window",
                )
            override_by = actor.operator_id
        sub = repo.update_row(
            s,
            m.subscriptions,
            sub_id,
            {
                "status": "suspended",
                "suspended_at": now(),
                "suspended_by": actor.operator_id,
                "suspension_reason": reason,
                "exam_window_override_by": override_by,
            },
        )
        if shared_active:
            tenancy.suspend_tenant(s, sub["tenant_id"])
            repo.update_row(
                s,
                m.deployments,
                dep["id"],
                {"tenant_status": "suspended", "tenant_status_reason": "billing"},
            )
            tenant_audit.enqueue(
                s, sub["tenant_id"], actor, "tenant.suspended", {"cause": "billing"}
            )
        audit_platform(
            s,
            actor,
            "subscription.suspended",
            "subscription",
            sub_id,
            {
                "exam_window_override": override_by is not None,
                **(
                    {"exam_window": window.key, "exam_window_verified": window.verified}
                    if window is not None
                    else {}
                ),
            },
            tenant_id=sub["tenant_id"],
        )
        out = SubscriptionOut.model_validate(dict(sub))
    if shared_active:
        tenant_audit.deliver_now(out.tenant_id)
    return out


def reactivate_subscription(
    actor: Actor, sub_id: uuid.UUID, *, today: dt.date | None = None
) -> SubscriptionOut:
    today = today or today_ist()
    with platform_session() as ps:
        sub0 = repo.get(ps, m.subscriptions, sub_id)
        dep = (
            repo.get_by(ps, m.deployments, m.deployments.c.tenant_id == sub0["tenant_id"])
            if sub0
            else None
        )
    if sub0 is None or dep is None:
        raise NotFound("Subscription not found")
    with platform_session() as s, db_errors():
        sub = _sub_or_404(s, sub_id)
        # Under the deployment lock: a security hold placed meanwhile keeps the school
        # suspended; paying never lifts a hold (audit 2026-10-06 R-18).
        dep = must(repo.get(s, m.deployments, dep["id"], for_update=True))
        if sub["status"] != "suspended":
            raise Conflict(
                "Only a suspended subscription can be reactivated.", code="invalid_state"
            )
        if repo.overdue_invoices(s, sub_id, today):
            raise Conflict("Overdue invoices must be paid first.", code="overdue_invoices")
        sub = repo.update_row(
            s,
            m.subscriptions,
            sub_id,
            {
                "status": "active",
                "suspended_at": None,
                "suspended_by": None,
                "suspension_reason": None,
                "exam_window_override_by": None,
                "past_due_since": None,
                "grace_ends_on": None,
            },
        )
        resume_tenant = _lift_billing_suspension(s, actor, dep)
        audit_platform(
            s,
            actor,
            "subscription.reactivated",
            "subscription",
            sub_id,
            {},
            tenant_id=sub["tenant_id"],
        )
        out = SubscriptionOut.model_validate(dict(sub))
    if resume_tenant:
        tenant_audit.deliver_now(out.tenant_id)
    return out


def mark_past_due(*, today: dt.date | None = None) -> int:
    """Daily sweep: active subscriptions with an issued invoice unpaid after its due date become
    past_due (grace 15 days). It never suspends anything."""
    today = today or today_ist()
    grace = int(billing_cfg()["grace_days"])
    count = 0
    with platform_session() as s:
        for sub in repo.subscriptions_with_overdue(s, today):
            repo.update_row(
                s,
                m.subscriptions,
                sub["id"],
                {
                    "status": "past_due",
                    "past_due_since": today,
                    "grace_ends_on": today + dt.timedelta(days=grace),
                },
            )
            audit_platform(
                s,
                SYSTEM,
                "subscription.past_due",
                "subscription",
                sub["id"],
                {"grace_ends_on": (today + dt.timedelta(days=grace)).isoformat()},
                tenant_id=sub["tenant_id"],
            )
            count += 1
    log.info("billing.past_due.sweep", count=count, outcome="ok")
    return count


def roll_periods(*, today: dt.date | None = None) -> int:
    """Advance ended periods: apply pending plan changes and period-end cancellations.

    One transaction per subscription (FR-DDA-226): one that fails is logged by id and tried again
    the next day, and the others still roll."""
    today = today or today_ist()
    count = 0
    with platform_session() as s:
        due = [sub["id"] for sub in repo.subscriptions_to_roll(s, today)]
    for sub_id in due:
        try:
            with platform_session() as s, db_errors():
                sub = repo.get(s, m.subscriptions, sub_id, for_update=True)
                # Re-check under the lock: another run or an operator may have been here since.
                if (
                    sub is None
                    or sub["status"] not in ("active", "past_due", "suspended")
                    or sub["current_period_end"] > today
                ):
                    continue
                _roll_one(s, sub, today)
            count += 1
        except Exception:
            log.exception("billing.period.roll_failed", resource_id=str(sub_id))
    return count


def _roll_one(s: Session, sub: Mapping[Any, Any], today: dt.date) -> None:
    if sub["cancel_at_period_end"]:
        repo.update_row(
            s, m.subscriptions, sub["id"], {"status": "cancelled", "cancelled_at": now()}
        )
        audit_platform(
            s,
            SYSTEM,
            "subscription.cancelled",
            "subscription",
            sub["id"],
            {"at_period_end": True},
            tenant_id=sub["tenant_id"],
        )
        _discard_drafts_after_end(s, sub)
        _closing_draft(s, sub)
        return
    plan = must(repo.get(s, m.plans, sub["pending_plan_id"] or sub["plan_id"]))
    anchor = sub["billing_anchor_day"]
    start = sub["current_period_end"]
    end = _period_end(start, plan, anchor)
    periods = [(start, end)]
    while end <= today:  # catch up if the job did not run for a while
        start, end = end, _period_end(end, plan, anchor)
        periods.append((start, end))
    if sub["status"] in ("active", "past_due"):
        # Billing in advance: each period gets its draft, also the ones a stopped job skipped
        # (create_draft is idempotent per period; audit L-11).
        for period_start, period_end in periods:
            create_draft(s, SYSTEM, sub, period_start, period_end=period_end)
    repo.update_row(
        s,
        m.subscriptions,
        sub["id"],
        {
            "plan_id": plan["id"],
            "pending_plan_id": None,
            "current_period_start": start,
            "current_period_end": end,
        },
    )


# --- invoices ---------------------------------------------------------------------------------


def _recipient(account: Mapping[Any, Any]) -> dict[str, Any]:
    return {
        k: account[k]
        for k in ("address_line1", "address_line2", "city", "district", "postal_code", "state_code")
    }


def _line_rows(lines: Sequence[InvoiceLineIn], plan: Mapping[Any, Any]) -> list[dict[str, Any]]:
    rows = []
    for i, line in enumerate(lines, start=1):
        amount = round_paise(line.quantity * line.unit_price_inr)
        if line.kind == "discount" and amount > 0:
            amount = -amount
        rows.append(
            {
                "id": new_id(),
                "line_no": i,
                "kind": line.kind,
                "description": line.description,
                "sac_code": plan["sac_code"],
                "quantity": line.quantity,
                "unit_price_inr": line.unit_price_inr,
                "amount_inr": amount,
                "gst_rate": plan["gst_rate"],
                "usage_month": line.usage_month,
            }
        )
    return rows


def _default_lines(
    s: Session,
    sub: Mapping[Any, Any],
    plan: Mapping[Any, Any],
    period_start: dt.date,
    period_end: dt.date,
) -> list[InvoiceLineIn]:
    price = (
        sub["price_override_inr"]
        if sub["price_override_inr"] is not None
        else plan["base_price_inr"]
    )
    last_day = period_end - dt.timedelta(days=1)
    lines = [
        InvoiceLineIn(
            kind="subscription",
            description=(
                f"SchoolOS {plan['name']} ({period_start:%d/%m/%Y} to {last_day:%d/%m/%Y})"
            ),
            quantity=Decimal("1"),
            unit_price_inr=Decimal(price),
        )
    ]
    fee = Decimal(plan["one_time_fee_inr"] or 0)
    if fee > 0 and not repo.subscription_has_line(s, sub["id"], kind="one_time_fee"):
        lines.append(
            InvoiceLineIn(kind="one_time_fee", description=ONE_TIME_FEE_TEXT, unit_price_inr=fee)
        )
    if plan["pricing_model"] == "per_student":
        usage = repo.usage_on_or_before(s, sub["tenant_id"], period_start - dt.timedelta(days=1))
        students = int(usage["students_active"]) if usage else 0
        included = int(plan["included_students"] or 0)
        extra = max(students, included) - included
        if extra > 0:
            lines.append(
                InvoiceLineIn(
                    kind="per_student",
                    description="Students above the included count",
                    quantity=Decimal(extra),
                    unit_price_inr=Decimal(plan["per_student_price_inr"]),
                )
            )
    if sub["ai_bundle_id"] is not None:
        lines.extend(_ai_lines(s, sub, period_start, last_day))
    return lines


def _ai_lines(
    s: Session, sub: Mapping[Any, Any], period_start: dt.date, last_day: dt.date
) -> list[InvoiceLineIn]:
    """The bundle (in advance, for this period) and last calendar month's overage (in arrears).

    Overage for month M goes on an invoice whose period starts in M + 1, only from the month the
    bundle counts from, and only when no live invoice of the subscription already bills M.
    """
    bundle = must(repo.get(s, m.ai_bundles, sub["ai_bundle_id"]))
    lines = [
        InvoiceLineIn(
            kind="addon",
            description=bundle_description(bundle, period_start, last_day),
            unit_price_inr=Decimal(bundle["price_inr"]),
        )
    ]
    overage = _overage_line(s, sub, bundle, add_months(period_start.replace(day=1), -1))
    if overage is not None:
        lines.append(overage)
    return lines


def _overage_line(
    s: Session, sub: Mapping[Any, Any], bundle: Mapping[Any, Any], month: dt.date
) -> InvoiceLineIn | None:
    """The overage line of calendar month ``month``, unless the bundle did not count yet,
    a live invoice of the subscription already bills that month (one line per month, ever),
    or nothing went over the quota."""
    if (
        sub["ai_bundle_from"] is None
        or month < sub["ai_bundle_from"]
        or repo.subscription_has_line(s, sub["id"], kind="usage_overage", usage_month=month)
    ):
        return None
    answers = repo.ai_answers_between(s, sub["tenant_id"], month, next_month(month))
    rate = Decimal(bundle["overage_rate_inr"])
    extra, _ = ai_overage(answers, int(bundle["included_answers"]), rate)
    if extra <= 0:
        return None
    return InvoiceLineIn(
        kind="usage_overage",
        description=overage_description(bundle["name"], month, extra, rate),
        quantity=Decimal(extra),
        unit_price_inr=rate,
        usage_month=month,
    )


def _discard_drafts_after_end(s: Session, sub: Mapping[Any, Any]) -> int:
    """A subscription ending at period end: discard its drafts for periods from the end on.

    The monthly run (the 1st) drafts the coming period in advance, so a cancel at period end
    asked later in the month left a draft billing service after the end; its period also
    blocked the closing draft, so the last months' AI overage was never billed (audit A1).
    Drafts a group's consolidated invoice bills are left for the billing admin. Audited
    ``invoice.draft_discarded`` (cause ``subscription_ended``)."""
    i = m.invoices
    ids: list[uuid.UUID] = list(
        s.execute(
            select(i.c.id)
            .where(
                i.c.subscription_id == sub["id"],
                i.c.status == "draft",
                i.c.consolidated_into_id.is_(None),
                i.c.period_start >= sub["current_period_end"],
            )
            .order_by(i.c.id)
            .with_for_update()
        ).scalars()
    )
    for invoice_id in ids:
        repo.delete_row(s, i, invoice_id)
        audit_platform(
            s,
            SYSTEM,
            "invoice.draft_discarded",
            "invoice",
            invoice_id,
            {"cause": "subscription_ended", "subscription_id": str(sub["id"])},
            tenant_id=sub["tenant_id"],
        )
    return len(ids)


def _closing_draft(s: Session, sub: Mapping[Any, Any]) -> RowMapping | None:
    """A subscription ending at period end (audit 2026-10-17 L-11): one closing draft with
    the AI overage of every month not billed yet, from the month before its last period
    began to the month of its last day. Its period is the day after the end (it bills no
    service days and overlaps no invoice). None without a bundle or anything to bill."""
    if sub["ai_bundle_id"] is None:
        return None
    bundle = must(repo.get(s, m.ai_bundles, sub["ai_bundle_id"]))
    end = sub["current_period_end"]
    last = (end - dt.timedelta(days=1)).replace(day=1)
    month = add_months(sub["current_period_start"].replace(day=1), -1)
    lines: list[InvoiceLineIn] = []
    while month <= last:
        line = _overage_line(s, sub, bundle, month)
        if line is not None:
            lines.append(line)
        month = next_month(month)
    if not lines:
        return None
    return create_draft(s, SYSTEM, sub, end, lines=lines, period_end=end + dt.timedelta(days=1))


def ai_answers_in_month(tenant_id: uuid.UUID, month: dt.date) -> int:
    """Billable AI answers of one school in one calendar month (counts from usage_daily)."""
    start = month.replace(day=1)
    with platform_session() as s:
        return repo.ai_answers_between(s, tenant_id, start, next_month(start))


def school_ai_bundle(
    tenant_id: uuid.UUID, subscription_id: uuid.UUID, *, today: dt.date | None = None
) -> SchoolAiBundle | None:
    """The calling school's AI answer bundle for its "Plan and billing" page (FR-PLT-030).

    Platform data only (``platform.subscriptions``, ``ai_bundles``, ``usage_daily``), read for
    the subscription that ``core.current_subscription()`` returned to the school's own session
    and pinned to the caller's ``tenant_id``; ``None`` without a bundle. This month's answer
    count is shown only once the month counts against the bundle (``ai_bundle_from``).
    """
    month = (today or today_ist()).replace(day=1)
    with platform_session() as s:
        row = (
            s.execute(
                select(
                    m.ai_bundles.c.code,
                    m.ai_bundles.c.name,
                    m.ai_bundles.c.included_answers,
                    m.ai_bundles.c.price_inr,
                    m.ai_bundles.c.overage_rate_inr,
                    m.subscriptions.c.ai_bundle_from,
                    m.subscriptions.c.status,
                )
                .select_from(
                    m.subscriptions.join(
                        m.ai_bundles, m.ai_bundles.c.id == m.subscriptions.c.ai_bundle_id
                    )
                )
                .where(
                    m.subscriptions.c.id == subscription_id,
                    m.subscriptions.c.tenant_id == tenant_id,
                )
            )
            .mappings()
            .first()
        )
        if row is None:
            return None
        used: int | None = None
        counted_to: dt.date | None = None
        extra: int | None = None
        overage: Decimal | None = None
        alert: int | None = None
        # Trial answers are free, whatever month was stored when the bundle was chosen
        # (FR-DDA-156; activation moves it to the month after).
        if row["ai_bundle_from"] <= month and row["status"] != "trial":
            used, counted_to = repo.ai_answers_to_date(s, tenant_id, month, next_month(month))
            extra, overage = ai_overage(
                used, row["included_answers"], Decimal(row["overage_rate_inr"])
            )
            t = m.usage_threshold_events
            alert = s.execute(
                select(func.max(t.c.threshold)).where(
                    t.c.tenant_id == tenant_id,
                    t.c.metric == AI_QUOTA_METRIC,
                    t.c.period_start == month,
                )
            ).scalar_one()
    return SchoolAiBundle(
        code=row["code"],
        name=row["name"],
        included_answers=row["included_answers"],
        price_inr=row["price_inr"],
        overage_rate_inr=row["overage_rate_inr"],
        counts_from=row["ai_bundle_from"],
        month_start=month,
        answers_used=used,
        answers_counted_to=counted_to,
        extra_answers=extra,
        overage_so_far_inr=overage,
        quota_alert=alert,
    )


def tenant_ai_answers(tenant_id: uuid.UUID, *, today: dt.date | None = None) -> TenantAiAnswersOut:
    """Operators: a school's AI answers this month against its bundle (docs/18 R4, FR-PLT-020).

    The same numbers the school sees on its "Plan and billing" page (:func:`school_ai_bundle`),
    for the school's live subscription; ``bundle`` is ``None`` without one. 404 for a school
    the control plane does not know. Platform tables only (ADR-0020)."""
    with platform_session() as s:
        if repo.get_by(s, m.deployments, m.deployments.c.tenant_id == tenant_id) is None:
            raise NotFound("School not found")
        sub = repo.live_subscription(s, tenant_id)
    bundle = None if sub is None else school_ai_bundle(tenant_id, sub["id"], today=today)
    return TenantAiAnswersOut(tenant_id=tenant_id, bundle=bundle)


# --- the billing summary a dedicated host shows (ADR-0058; docs/16 §19 Q7) ----------------------


def next_invoice(s: Session, sub: Mapping[Any, Any]) -> tuple[dt.date | None, Decimal | None]:
    """(day, estimated total incl. GST) of the subscription's next invoice, the one drafted for
    the period starting at ``current_period_end`` (billing in advance; :func:`roll_periods`).
    A period whose invoice was already issued is not "next" any more: the school sees that invoice
    in its list, and the one after it is the next (FR-PYR-011).

    ``(None, None)`` when no such invoice follows: in trial, suspended, cancelled or ending at
    the period end. The estimate is the plan price (or the override) and the AI answer bundle
    counting by then, taxed as :func:`create_draft` would; per-student lines and last month's
    overage are added only when the invoice is drafted."""
    if sub["status"] not in ("active", "past_due") or sub["cancel_at_period_end"]:
        return None, None
    start = sub["current_period_end"]
    for row in _coming_invoices(s, sub):
        if row["period_start"] == start and _numbered(s, row) is not None:
            start = row["period_end"]
    plan = _plan_for_period(s, sub, start)
    price = (
        sub["price_override_inr"]
        if sub["price_override_inr"] is not None
        else plan["base_price_inr"]
    )
    amounts = [Decimal(price)]
    if sub["ai_bundle_id"] is not None and (
        sub["ai_bundle_from"] is None or sub["ai_bundle_from"] <= start
    ):
        bundle = repo.get(s, m.ai_bundles, sub["ai_bundle_id"])
        if bundle is not None:
            amounts.append(Decimal(bundle["price_inr"]))
    account = repo.get(s, m.billing_accounts, sub["billing_account_id"])
    supplier = get_settings().billing_supplier_state_code
    tax = compute_tax(
        ((a, Decimal(plan["gst_rate"])) for a in amounts),
        supplier_state=supplier,
        place_of_supply=account["state_code"] if account is not None else supplier,
    )
    return start, tax.total_inr


def billing_summary(s: Session, tenant_id: uuid.UUID) -> HbBillingSummary | None:
    """The school's live subscription as a :class:`HbBillingSummary` (platform rows only, read
    for this one ``tenant_id``); ``None`` without a live subscription."""
    sub = repo.live_subscription(s, tenant_id)
    if sub is None:
        return None
    plan = must(repo.get(s, m.plans, sub["plan_id"]))
    i = m.invoices
    due: Any = s.execute(
        select(func.coalesce(func.sum(i.c.total_inr - i.c.amount_paid_inr - i.c.tds_inr), 0)).where(
            i.c.tenant_id == tenant_id, i.c.status == "issued"
        )
    ).scalar_one()
    on, amount = next_invoice(s, sub)
    latest = repo.latest_usage(s, tenant_id)
    return HbBillingSummary(
        plan_code=plan["code"],
        plan_name=plan["name"],
        tier=plan["tier"],
        billing_period=plan["billing_period"],
        status=sub["status"],
        current_period_start=sub["current_period_start"],
        current_period_end=sub["current_period_end"],
        trial_ends_at=sub["trial_ends_at"],
        past_due_since=sub["past_due_since"],
        grace_ends_on=sub["grace_ends_on"],
        cancel_at_period_end=bool(sub["cancel_at_period_end"]),
        amount_due_inr=round_paise(max(Decimal(due), Decimal("0.00"))),
        next_invoice_on=on,
        next_invoice_amount_inr=amount,
        # ADR-0076: the latest counts (from the host's own heartbeat) against the plan's limits.
        usage_date=latest["usage_date"] if latest is not None else None,
        usage=(
            meters.against_limits(dict(plan["limits"] or {}), meters.usage_fields(latest))
            if latest is not None
            else []
        ),
        stored_files=meters.stored_files(latest),
    )


def school_next_invoice(
    tenant_id: uuid.UUID, subscription_id: uuid.UUID
) -> tuple[dt.date | None, Decimal | None]:
    """:func:`next_invoice` for the calling school's own subscription (shared tier page)."""
    with platform_session() as s:
        sub = repo.get_by(
            s,
            m.subscriptions,
            m.subscriptions.c.id == subscription_id,
            m.subscriptions.c.tenant_id == tenant_id,
        )
        return (None, None) if sub is None else next_invoice(s, sub)


def _totals(s: Session, invoice: Mapping[Any, Any]) -> dict[str, Any]:
    lines = repo.invoice_lines(s, invoice["id"])
    tax = compute_tax(
        ((Decimal(r["amount_inr"]), Decimal(r["gst_rate"])) for r in lines),
        supplier_state=invoice["supplier_state_code"],
        place_of_supply=invoice["place_of_supply_state_code"],
    )
    return {
        "tax_type": tax.tax_type,
        "taxable_value_inr": tax.taxable_value_inr,
        "cgst_inr": tax.cgst_inr,
        "sgst_inr": tax.sgst_inr,
        "igst_inr": tax.igst_inr,
        "total_inr": tax.total_inr,
    }


def invoice_totals(s: Session, invoice: Mapping[Any, Any]) -> dict[str, Any]:
    """Tax and totals of ``invoice`` from its stored lines (also for group invoices)."""
    return _totals(s, invoice)


def recipient_address(account: Mapping[Any, Any]) -> dict[str, Any]:
    """The recipient address snapshot an invoice keeps of its billing account."""
    return _recipient(account)


def _plan_for_period(s: Session, sub: Mapping[Any, Any], period_start: dt.date) -> RowMapping:
    """The plan that bills the period starting on ``period_start``: the scheduled (pending)
    plan for a period from the next period start on, else the current plan."""
    use_pending = sub["pending_plan_id"] is not None and period_start >= sub["current_period_end"]
    return must(repo.get(s, m.plans, sub["pending_plan_id"] if use_pending else sub["plan_id"]))


def _draft_period_end(
    sub: Mapping[Any, Any], plan: Mapping[Any, Any], period_start: dt.date
) -> dt.date:
    """The anchor day applies to the subscription's own periods; a manual draft for some other
    start date covers plain months from that date (FR-PLT-015)."""
    anchor = sub["billing_anchor_day"]
    own = period_start in (sub["current_period_start"], sub["current_period_end"])
    if not own and anchor is not None:
        month_len = calendar.monthrange(period_start.year, period_start.month)[1]
        own = period_start.day == min(anchor, month_len)
    return _period_end(period_start, plan, anchor if own else None)


def create_draft(
    s: Session,
    actor: Actor,
    sub: Mapping[Any, Any],
    period_start: dt.date,
    *,
    lines: Sequence[InvoiceLineIn] | None = None,
    period_end: dt.date | None = None,
) -> RowMapping | None:
    """Create a draft for (subscription, period) unless a live invoice already covers any part
    of that period, or the school is closing. Returns the draft, or None.

    Audit 2026-10-05 hardening: a live (not void) invoice whose period overlaps the new one
    blocks it, not only one with the same start, so a manual draft cannot bill days twice; a
    school that is offboarding or deleted is never invoiced again."""
    dep = repo.get_by(s, m.deployments, m.deployments.c.tenant_id == sub["tenant_id"])
    if dep is not None and dep["tenant_status"] in CLOSED_SCHOOL_STATUSES:
        return None
    account = repo.get(s, m.billing_accounts, sub["billing_account_id"])
    plan = _plan_for_period(s, sub, period_start)
    account = must(account)
    if period_end is None:
        period_end = _draft_period_end(sub, plan, period_start)
    existing = repo.get_by(
        s,
        m.invoices,
        m.invoices.c.subscription_id == sub["id"],
        m.invoices.c.period_start < period_end,
        m.invoices.c.period_end > period_start,
        m.invoices.c.status != "void",
    )
    if existing is not None:
        return None
    settings = get_settings()
    supplier_state = settings.billing_supplier_state_code
    place = account["state_code"]
    invoice = repo.insert_row(
        s,
        m.invoices,
        {
            "id": new_id(),
            "tenant_id": sub["tenant_id"],
            "subscription_id": sub["id"],
            "billing_account_id": account["id"],
            "status": "draft",
            "period_start": period_start,
            "period_end": period_end,
            "supplier_legal_name": settings.billing_supplier_legal_name,
            "supplier_gstin": settings.billing_supplier_gstin,
            "supplier_state_code": supplier_state,
            "recipient_legal_name": account["legal_name"],
            "recipient_gstin": account["gstin"],
            "recipient_address": _recipient(account),
            "place_of_supply_state_code": place,
            "tax_type": "cgst_sgst" if place == supplier_state else "igst",
        },
    )
    rows = _line_rows(lines or _default_lines(s, sub, plan, period_start, period_end), plan)
    repo.replace_invoice_lines(s, invoice["id"], rows)
    invoice = repo.update_row(s, m.invoices, invoice["id"], _totals(s, invoice), bump_version=False)
    audit_platform(
        s,
        actor,
        "invoice.generated" if actor.operator_id is None else "invoice.created",
        "invoice",
        invoice["id"],
        {"subscription_id": str(sub["id"]), "period_start": period_start.isoformat()},
        tenant_id=sub["tenant_id"],
    )
    return invoice


def _invoice_out(s: Session, row: Mapping[Any, Any]) -> InvoiceOut:
    balance = Decimal("0.00")
    if row["status"] == "issued":
        balance = max(
            Decimal(row["total_inr"]) - Decimal(row["amount_paid_inr"]) - Decimal(row["tds_inr"]),
            Decimal("0.00"),
        )
    lines = [dict(r) for r in repo.invoice_lines(s, row["id"])]
    return InvoiceOut.model_validate({**dict(row), "balance_due_inr": balance, "lines": lines})


def invoice_out(s: Session, row: Mapping[Any, Any]) -> InvoiceOut:
    """The operator view of an invoice row with its lines and balance due."""
    return _invoice_out(s, row)


def list_invoices(
    *,
    status: str | None = None,
    fy: str | None = None,
    tenant_id: uuid.UUID | None = None,
    group_id: uuid.UUID | None = None,
    overdue: bool = False,
    limit: int = 50,
    cursor: str | None = None,
    today: dt.date | None = None,
) -> tuple[list[InvoiceOut], str | None]:
    """``overdue``: issued and past the due date, the invoices the dashboard's past-due tile
    counts (also those of suspended, cancelled and closed schools and of groups)."""
    limit = clamp_limit(limit)
    conds = []
    if overdue:
        conds += [m.invoices.c.status == "issued", m.invoices.c.due_date < (today or today_ist())]
    if status:
        conds.append(m.invoices.c.status == status)
    if fy:
        conds.append(m.invoices.c.financial_year == fy)
    if tenant_id:
        conds.append(m.invoices.c.tenant_id == tenant_id)
    if group_id:
        conds.append(m.invoices.c.group_id == group_id)
    with platform_session() as s:
        rows = repo.list_rows(s, m.invoices, *conds, limit=limit, cursor=parse_cursor(cursor))
        items = [_invoice_out(s, r) for r in rows[:limit]]
    return items, (str(rows[limit - 1]["id"]) if len(rows) > limit else None)


def get_invoice(invoice_id: uuid.UUID) -> InvoiceOut:
    with platform_session() as s:
        row = repo.get(s, m.invoices, invoice_id)
        if row is None:
            raise NotFound("Invoice not found")
        return _invoice_out(s, row)


def create_manual_draft(
    actor: Actor,
    sub_id: uuid.UUID,
    period_start: dt.date,
    *,
    expected_version: int | None = None,
) -> InvoiceOut:
    """``expected_version``: the subscription's, since the draft is priced from it.

    A draft that starts inside the current period and runs past its end is refused (409
    ``runs_into_next_period``): the next period would overlap it, so no run would ever bill it
    (FR-PLT-149). The whole current period is billed instead and its price line changed.
    Likewise no day after the end of a subscription that was cancelled at period end (409
    ``invalid_state``): it would bill service the school no longer has and take the place of the
    closing invoice."""
    with platform_session() as s, db_errors():
        sub = _sub_or_404(s, sub_id)
        _check_sub_version(sub, expected_version)
        if sub["status"] in ("trial", "cancelled"):
            raise Conflict(
                "Trials and cancelled subscriptions are not invoiced.", code="invalid_state"
            )
        dep = repo.get_by(s, m.deployments, m.deployments.c.tenant_id == sub["tenant_id"])
        if dep is not None and dep["tenant_status"] in CLOSED_SCHOOL_STATUSES:
            raise Conflict("A closing school is not invoiced.", code="invalid_state")
        end = sub["current_period_end"]
        plan = _plan_for_period(s, sub, period_start)
        draft_end = _draft_period_end(sub, plan, period_start)
        if sub["cancel_at_period_end"] and draft_end > end:
            raise Conflict(
                f"The subscription ends on {end.isoformat()}; later days are not billed.",
                code="invalid_state",
            )
        row = create_draft(s, actor, sub, period_start)
        if row is None:
            raise Conflict("An invoice already covers this period or part of it.", code="duplicate")
        # After the overlap check, whose answer is the useful one for a period already invoiced;
        # the refusal rolls the draft back.
        if period_start < end < draft_end:
            raise Conflict(
                "These days run into the next billing period, which would then never be billed. "
                f"Start on {sub['current_period_start'].isoformat()} and change the price line.",
                code="runs_into_next_period",
            )
        return _invoice_out(s, row)


def _draft_or_409(s: Session, invoice_id: uuid.UUID) -> RowMapping:
    row = repo.get(s, m.invoices, invoice_id, for_update=True)
    if row is None:
        raise NotFound("Invoice not found")
    if row["status"] != "draft":
        raise Conflict("Only draft invoices can change.", code="invoice_issued")
    if row["consolidated_into_id"] is not None:
        raise Conflict(
            "This draft is billed on its group's consolidated invoice. Discard or void that "
            "invoice first.",
            code="consolidated",
        )
    return row


def release_consolidated(s: Session, group_invoice_id: uuid.UUID) -> int:
    """The school drafts a consolidated invoice billed become ordinary drafts again (the group
    draft was discarded, or the issued invoice voided; ADR-0069)."""
    rows: list[uuid.UUID] = list(
        s.execute(
            m.invoices.update()
            .where(m.invoices.c.consolidated_into_id == group_invoice_id)
            .values(consolidated_into_id=None)
            .returning(m.invoices.c.id)
        ).scalars()
    )
    return len(rows)


def update_draft(
    actor: Actor,
    invoice_id: uuid.UUID,
    *,
    lines: Sequence[InvoiceLineIn] | None,
    notes: str | None,
    notes_set: bool,
    expected_version: int | None,
) -> InvoiceOut:
    with platform_session() as s, db_errors():
        row = _draft_or_409(s, invoice_id)
        if expected_version is not None and row["version"] != expected_version:
            raise PreconditionFailed()
        if lines is not None and row["group_id"] is not None:
            raise Conflict(
                "A consolidated invoice's lines come from its schools' drafts. Discard it, "
                "change the school draft and build it again.",
                code="group_invoice_lines",
            )
        fields = []
        if lines is not None:
            sub = must(repo.get(s, m.subscriptions, row["subscription_id"], for_update=True))
            # The plan of the invoice's own period (the pending one after a scheduled change),
            # as create_draft priced it; not always the current plan (FR-PLT-013).
            plan = _plan_for_period(s, sub, row["period_start"])
            _check_overage_months(s, row, lines)
            repo.replace_invoice_lines(s, invoice_id, _line_rows(lines, plan))
            fields.append("lines")
        values: dict[str, Any] = _totals(s, row)
        if notes_set:
            values["notes"] = notes
            fields.append("notes")
        row = repo.update_row(s, m.invoices, invoice_id, values)
        audit_platform(
            s,
            actor,
            "invoice.updated",
            "invoice",
            invoice_id,
            {"fields": fields},
            tenant_id=row["tenant_id"],
        )
        return _invoice_out(s, row)


def _check_overage_months(
    s: Session, invoice: Mapping[Any, Any], lines: Sequence[InvoiceLineIn]
) -> None:
    """A draft edit bills each AI overage month at most once per subscription (ADR-0038 §3):
    not twice on this draft, and not one another live invoice already bills (409
    ``usage_month_billed``). Under the subscription row lock."""
    months = [ln.usage_month for ln in lines if ln.kind == "usage_overage"]
    if len(months) != len(set(months)) or any(
        repo.subscription_has_line(
            s,
            invoice["subscription_id"],
            kind="usage_overage",
            usage_month=month,
            exclude_invoice_id=invoice["id"],
        )
        for month in months
    ):
        raise Conflict(
            "Another invoice already bills the AI answers of this month.",
            code="usage_month_billed",
        )


def discard_draft(
    actor: Actor, invoice_id: uuid.UUID, *, expected_version: int | None = None
) -> None:
    with platform_session() as s, db_errors():
        row = _draft_or_409(s, invoice_id)
        if expected_version is not None and row["version"] != expected_version:
            raise PreconditionFailed()
        released = release_consolidated(s, invoice_id) if row["group_id"] is not None else 0
        repo.delete_row(s, m.invoices, invoice_id)
        audit_platform(
            s,
            actor,
            "invoice.draft_discarded",
            "invoice",
            invoice_id,
            {"group_id": str(row["group_id"]), "released": released}
            if row["group_id"] is not None
            else {},
            tenant_id=row["tenant_id"],
        )


SERVICE_LINE_KINDS: Final = ("subscription", "one_time_fee", "per_student", "addon")


def _last_billable_start(sub: Mapping[Any, Any]) -> dt.date | None:
    """The last day a billed period may start on once a subscription ends: the day before the
    period end of a cancellation at period end, or the day it was cancelled at once (a declined
    trial, a closing school). ``None`` while it goes on."""
    last: dt.date | None = None
    if sub["cancel_at_period_end"]:
        last = sub["current_period_end"] - dt.timedelta(days=1)
    if sub["status"] == "cancelled" and sub["cancelled_at"] is not None:
        cancelled = today_ist(sub["cancelled_at"])
        last = cancelled if last is None else min(last, cancelled)
    return last


def _refuse_after_end(s: Session, invoice: Mapping[Any, Any]) -> None:
    """409 ``after_subscription_end``: a draft (or a school draft on a group's draft) that bills
    service from after its subscription ended is never numbered (FR-DDA-149). The closing
    invoice carries extra AI answers only, so it is issued as usual. Locks the subscriptions,
    so a cancellation made meanwhile is seen."""
    drafts = [invoice]
    if invoice["group_id"] is not None:
        drafts = list(
            s.execute(
                select(m.invoices)
                .where(m.invoices.c.consolidated_into_id == invoice["id"])
                .order_by(m.invoices.c.subscription_id, m.invoices.c.id)
            ).mappings()
        )
    for draft in drafts:
        sub = must(repo.get(s, m.subscriptions, draft["subscription_id"], for_update=True))
        last = _last_billable_start(sub)
        if (
            last is not None
            and draft["period_start"] > last
            and any(r["kind"] in SERVICE_LINE_KINDS for r in repo.invoice_lines(s, draft["id"]))
        ):
            raise Conflict(
                f"The subscription ends on {last.isoformat()}, before the days this draft "
                "bills. Discard the draft.",
                code="after_subscription_end",
            )


def issue_invoice(
    actor: Actor,
    invoice_id: uuid.UUID,
    *,
    today: dt.date | None = None,
    expected_version: int | None = None,
) -> InvoiceOut:
    """Assign the next gapless number of the financial year and freeze the invoice (FR-PLT-016).
    ``expected_version``: the draft the operator read (412 when it changed since)."""
    today = today or today_ist()
    cfg = billing_cfg()
    with platform_session() as s, db_errors():
        row = _draft_or_409(s, invoice_id)
        if expected_version is not None and row["version"] != expected_version:
            raise PreconditionFailed()
        _refuse_after_end(s, row)
        account = repo.get(s, m.billing_accounts, row["billing_account_id"])
        account = must(account)
        refreshed = {
            "recipient_legal_name": account["legal_name"],
            "recipient_gstin": account["gstin"],
            "recipient_address": _recipient(account),
            "place_of_supply_state_code": account["state_code"],
        }
        totals = _totals(s, {**dict(row), **refreshed})
        if Decimal(totals["total_inr"]) <= 0:
            raise Conflict("An invoice must have a positive total.", code="empty_invoice")
        fy, fy_short = financial_year(today)
        prefix = str(cfg["invoice_prefix"])
        seq = repo.next_invoice_number(s, fy, prefix)
        number = format_invoice_number(prefix, fy_short, seq)
        row = repo.update_row(
            s,
            m.invoices,
            invoice_id,
            {
                **refreshed,
                **totals,
                "status": "issued",
                "financial_year": fy,
                "sequence_no": seq,
                "invoice_number": number,
                "issue_date": today,
                "due_date": today + dt.timedelta(days=int(cfg["payment_terms_days"])),
                "issued_by": actor.operator_id,
                "issued_at": now(),
            },
        )
        audit_platform(
            s,
            actor,
            "invoice.issued",
            "invoice",
            invoice_id,
            {"invoice_number": number, "total_inr": str(row["total_inr"])},
            tenant_id=row["tenant_id"],
        )
        return _invoice_out(s, row)


def void_invoice(
    actor: Actor, invoice_id: uuid.UUID, reason: str, *, today: dt.date | None = None
) -> InvoiceOut:
    """Void an issued, unpaid invoice; it keeps its number. A subscription that was past due
    only because of it is active again, as after a payment (FR-PYR-003)."""
    today = today or today_ist()
    with platform_session() as s, db_errors():
        row = repo.get(s, m.invoices, invoice_id, for_update=True)
        if row is None:
            raise NotFound("Invoice not found")
        if row["status"] != "issued" or row["amount_paid_inr"] > 0 or row["tds_inr"] > 0:
            raise Conflict("Only an issued, unpaid invoice can be voided.", code="invalid_state")
        billed = _billed_subscriptions(s, row)  # before a group's school drafts are released
        row = repo.update_row(
            s,
            m.invoices,
            invoice_id,
            {
                "status": "void",
                "voided_by": actor.operator_id,
                "voided_at": now(),
                "void_reason": reason,
            },
        )
        summary: dict[str, Any] = {"invoice_number": row["invoice_number"]}
        if row["group_id"] is not None:
            # The school drafts it billed are drafts again: re-consolidate or issue them.
            summary["released"] = release_consolidated(s, invoice_id)
        audit_platform(
            s,
            actor,
            "invoice.voided",
            "invoice",
            invoice_id,
            summary,
            tenant_id=row["tenant_id"],
        )
        _clear_past_due(s, billed, today, cause="voided")
        return _invoice_out(s, row)


def _clear_past_due(
    s: Session, subs: Iterable[Mapping[Any, Any]], today: dt.date, *, cause: str
) -> None:
    """Past-due subscriptions (locked) with nothing overdue any more are active again."""
    for sub in subs:
        if sub["status"] != "past_due" or repo.overdue_invoices(s, sub["id"], today):
            continue
        repo.update_row(
            s,
            m.subscriptions,
            sub["id"],
            {"status": "active", "past_due_since": None, "grace_ends_on": None},
        )
        audit_platform(
            s,
            SYSTEM,
            "subscription.reactivated",
            "subscription",
            sub["id"],
            {"cause": cause},
            tenant_id=sub["tenant_id"],
        )


def _settle(s: Session, invoice: Mapping[Any, Any], today: dt.date) -> RowMapping:
    paid, tds = repo.payments_total(s, invoice["id"])
    covered = paid + tds >= Decimal(invoice["total_inr"])
    status = "paid" if covered else "issued"
    row = repo.update_row(
        s, m.invoices, invoice["id"], {"amount_paid_inr": paid, "tds_inr": tds, "status": status}
    )
    if status == "paid" and invoice["status"] != "paid":
        audit_platform(
            s, SYSTEM, "invoice.paid", "invoice", invoice["id"], {}, tenant_id=invoice["tenant_id"]
        )
    _clear_past_due(s, _billed_subscriptions(s, invoice), today, cause="paid")
    return row


def _billed_subscriptions(s: Session, invoice: Mapping[Any, Any]) -> list[RowMapping]:
    """The subscriptions an invoice bills, locked: its own, or for a group's consolidated
    invoice those of the school drafts it bills (ADR-0069)."""
    if invoice["subscription_id"] is not None:
        sub = repo.get(s, m.subscriptions, invoice["subscription_id"], for_update=True)
        return [] if sub is None else [sub]
    ids: Iterable[uuid.UUID] = s.execute(
        select(m.invoices.c.subscription_id)
        .where(m.invoices.c.consolidated_into_id == invoice["id"])
        .order_by(m.invoices.c.subscription_id)
    ).scalars()
    subs = [repo.get(s, m.subscriptions, sid, for_update=True) for sid in dict.fromkeys(ids)]
    return [sub for sub in subs if sub is not None]


def settle_invoice(
    s: Session, invoice: Mapping[Any, Any], *, today: dt.date | None = None
) -> RowMapping:
    """Re-settle ``invoice`` (caller holds its row lock) after a payment was added: ``paid`` when
    covered, the subscription's past due cleared (FR-PLT-018; FA-13 online payments, FR-PAY-021)."""
    return _settle(s, invoice, today or today_ist())


def record_payment(
    actor: Actor, invoice_id: uuid.UUID, data: PaymentIn, *, today: dt.date | None = None
) -> PaymentOut:
    """Manual payment (FR-PLT-018). Partial payments allowed; paid when payments + TDS cover it."""
    today = today or today_ist()
    if actor.operator_id is None:
        raise Conflict("Payments are recorded by an operator.", code="operator_required")
    if data.received_on > today:
        # Audit A1 (2026-11-24): a payment is recorded once received, never dated ahead.
        raise ValidationFailed(
            [{"field": "received_on", "code": "in_future", "message_key": "errors.in_future"}]
        )
    with platform_session() as s, db_errors():
        invoice = repo.get(s, m.invoices, invoice_id, for_update=True)
        if invoice is None:
            raise NotFound("Invoice not found")
        if invoice["status"] != "issued":
            raise Conflict(
                "Payments are recorded against issued, unpaid invoices.", code="invalid_state"
            )
        balance = (
            Decimal(invoice["total_inr"])
            - Decimal(invoice["amount_paid_inr"])
            - Decimal(invoice["tds_inr"])
        )
        if data.amount_inr + data.tds_inr > balance:
            raise ValidationFailed(
                [
                    {
                        "field": "amount_inr",
                        "code": "exceeds_balance",
                        "message_key": "errors.exceeds_balance",
                    }
                ]
            )
        payment = get_provider("manual").record(
            s, invoice=invoice, data=data, recorded_by=actor.operator_id
        )
        _settle(s, invoice, today)
        audit_platform(
            s,
            actor,
            "payment.recorded",
            "payment",
            payment["id"],
            {
                "invoice_id": str(invoice_id),
                "amount_inr": str(data.amount_inr),
                "method": data.method,
            },
            tenant_id=invoice["tenant_id"],
        )
        return _payment_out(s, payment["id"])


def _payment_out(s: Session, payment_id: uuid.UUID) -> PaymentOut:
    rows = repo.payments_with_names(s, payment_id=payment_id)
    if not rows:
        raise NotFound("Payment not found")
    return PaymentOut.model_validate(dict(rows[0]))


def get_payment(payment_id: uuid.UUID) -> PaymentOut:
    with platform_session() as s:
        return _payment_out(s, payment_id)


def list_payments(invoice_id: uuid.UUID) -> list[PaymentOut]:
    """An invoice's payments, newest received first, incl. reversed ones (FR-PLT-018)."""
    with platform_session() as s:
        if repo.get(s, m.invoices, invoice_id) is None:
            raise NotFound("Invoice not found")
        return [
            PaymentOut.model_validate(dict(row))
            for row in repo.payments_with_names(s, invoice_id=invoice_id)
        ]


def reverse_payment(
    actor: Actor, payment_id: uuid.UUID, reason: str, *, today: dt.date | None = None
) -> PaymentOut:
    """Reverse a recorded payment with a reason, never delete it (FR-PLT-018). The invoice is
    re-settled: with less than its total covered it is ``issued`` again (balance due grows by
    the payment's amount and TDS); the daily sweep later marks the subscription past due if the
    due date has passed."""
    today = today or today_ist()
    with platform_session() as s, db_errors():
        payment = repo.get(s, m.payments, payment_id, for_update=True)
        if payment is None:
            raise NotFound("Payment not found")
        if payment["status"] != "recorded":
            raise Conflict("The payment is already reversed.", code="invalid_state")
        invoice = repo.get(s, m.invoices, payment["invoice_id"], for_update=True)
        invoice = must(invoice)
        repo.update_row(
            s,
            m.payments,
            payment_id,
            {
                "status": "reversed",
                "reversed_by": actor.operator_id,
                "reversed_at": now(),
                "reversal_reason": reason,
            },
            bump_version=False,
        )
        _settle(s, invoice, today)
        audit_platform(
            s,
            actor,
            "payment.reversed",
            "payment",
            payment_id,
            {"invoice_id": str(invoice["id"])},
            tenant_id=invoice["tenant_id"],
        )
        return _payment_out(s, payment_id)


def generate_invoices(month: str, actor: Actor = SYSTEM) -> JobOut:
    """Monthly draft generation (docs/16 §10), idempotent per 'invoices.generate:<YYYY-MM>'.

    For each active/past-due subscription whose next period starts in ``month``: one draft
    for that coming period (billing in advance). A rerun resumes and never duplicates.
    """
    first = dt.date.fromisoformat(month + "-01")
    # FR-DDA-151: an operator's early run would bill a half-collected month of AI answers and
    # students, and the month's own run would then do nothing.
    if actor.operator_id is not None and first > today_ist():
        raise ValidationFailed(
            [{"field": "month", "code": "month_not_started", "message_key": "errors.invalid"}]
        )
    after = add_months(first, 1)
    key = f"invoices.generate:{month}"
    with platform_session() as s:
        job, created = repo.start_job(
            s,
            task_name="billing.generate_invoices",
            idempotency_key=key,
            created_by=actor.operator_id,
        )
        if not created and job["status"] == "succeeded":
            return JobOut.model_validate(dict(job))
        subs = repo.subscriptions_due_for_invoice(s, first, after)
    generated = 0
    failed = 0
    for sub in subs:
        try:
            with platform_session() as s, db_errors():
                locked = repo.get(s, m.subscriptions, sub["id"], for_update=True)
                # Re-check under the lock: the listing ran in another transaction, and a
                # subscription cancelled, suspended or rolled since is not drafted here.
                if (
                    locked is not None
                    and locked["status"] in ("active", "past_due")
                    and not locked["cancel_at_period_end"]
                    and first <= locked["current_period_end"] < after
                ) and create_draft(s, SYSTEM, locked, locked["current_period_end"]):
                    generated += 1
        except Exception:  # one bad subscription must not stop the run
            failed += 1
            log.exception("billing.invoice.generate_failed", resource_id=str(sub["id"]))
    with platform_session() as s:
        job = repo.update_row(
            s,
            m.job_runs,
            job["id"],
            {
                "status": "succeeded" if failed == 0 else "failed",
                "progress": {"due": len(subs), "generated": generated, "failed": failed},
                "finished_at": now(),
                "attempts": job["attempts"] + (0 if created else 1),
            },
            bump_version=False,
        )
    log.info(
        "billing.invoices.generated", count=generated, outcome="ok" if not failed else "partial"
    )
    return JobOut.model_validate(dict(job))


def tenant_invoice_summaries(tenant_id: uuid.UUID, limit: int = 12) -> list[InvoiceOut]:
    with platform_session() as s:
        rows = list(
            s.execute(
                select(m.invoices)
                .where(and_(m.invoices.c.tenant_id == tenant_id, m.invoices.c.status != "draft"))
                .order_by(m.invoices.c.period_start.desc())
                .limit(limit)
            ).mappings()
        )
        return [_invoice_out(s, r) for r in rows]
