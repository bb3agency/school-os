"""School groups: trusts and societies running several schools (FA-09; ADR-0069;
FR-PLT-035..FR-PLT-060; docs/16 §5.12).

Control plane only (``platform`` schema, ``platform_session()``). Nothing here reads a school's
own data: a group's schools are ``platform.deployments`` rows, their state is the platform's own
subscription row, and the consolidated invoice is built from the platform's own school drafts.

Rules:
- A school belongs to at most one group (DB primary key). An operator with
  ``platform.groups.manage`` (step-up) attaches and detaches it; a closing school is not attached.
  roles.yaml names no two-person rule for these actions, so one operator does them (ADR-0069).
- A group may have one billing account (``platform.billing_accounts.group_id``). Without one,
  its schools are invoiced one by one as before.
- Consolidated invoice for a month: the drafts of the group's schools whose period starts in that
  month (made per subscription by the usual monthly run) are copied into ONE draft invoice of the
  group, one block of lines per school ("<school>: <line>"), plus the group discount of
  ``billing.yaml`` ``groups.discount`` (``verified: false``). GST is computed on the whole invoice
  at the group's place of supply. The school drafts stay drafts, marked ``consolidated_into_id``,
  so they keep blocking a second invoice for their period, their one-time fee and their AI
  overage months, and can never be issued while marked. Issuing, payments, payment links, the
  PDF and voiding are the ordinary invoice flows; voiding or discarding the group invoice frees
  the school drafts again.
- A school never sees a group invoice: it has no ``tenant_id``, so the school's billing page and
  ``core.current_subscription()`` (rows of the caller's own tenant) do not include it.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Final

from sqlalchemy import RowMapping, and_, func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import platform_session
from app.core.errors import Conflict, NotFound, PreconditionFailed
from app.core.ids import new_id
from app.platform import billing
from app.platform import models as m
from app.platform import repository as repo
from app.platform.common import (
    Actor,
    add_months,
    audit_platform,
    clamp_limit,
    config,
    db_errors,
    if_match_required,
    must,
    parse_cursor,
)
from app.platform.schemas import (
    BillingAccountIn,
    BillingAccountOut,
    GroupInvoicePreviewOut,
    GroupInvoiceSchoolOut,
    InvoiceLineOut,
    InvoiceOut,
    SchoolGroupDetailOut,
    SchoolGroupIn,
    SchoolGroupOut,
    SchoolGroupPatch,
    SchoolGroupSchoolOut,
)

DESCRIPTION_MAX: Final = 200


def groups_cfg() -> dict[str, Any]:
    section: dict[str, Any] = config()["groups"]
    return section


# --- consolidation (pure) ---------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class DiscountBand:
    from_school: int
    percent: Decimal


@dataclass(frozen=True, slots=True)
class DiscountRule:
    applies_to: frozenset[str]
    bands: tuple[DiscountBand, ...]
    description: str
    verified: bool

    def percent_for(self, position: int) -> Decimal:
        """The percentage of the highest band the school's position reaches (0 below all)."""
        reached = [b.percent for b in self.bands if position >= b.from_school]
        return max(reached, default=Decimal("0.00"))


def discount_rule(cfg: Mapping[str, Any] | None = None) -> DiscountRule:
    raw = (cfg or groups_cfg())["discount"]
    bands = tuple(
        sorted(
            (DiscountBand(int(b["from_school"]), Decimal(str(b["percent"]))) for b in raw["bands"]),
            key=lambda b: b.from_school,
        )
    )
    for band in bands:
        if band.from_school < 1 or not Decimal("0") <= band.percent <= Decimal("100"):
            raise ValueError("billing.yaml groups.discount: bad band")
    return DiscountRule(
        applies_to=frozenset(str(k) for k in raw["applies_to"]),
        bands=bands,
        description=str(raw["description"]),
        verified=bool(raw.get("verified", False)),
    )


@dataclass(frozen=True, slots=True)
class SourceLine:
    """One line of a school draft (amounts already rounded to paise, discounts negative)."""

    kind: str
    description: str
    sac_code: str
    quantity: Decimal
    unit_price_inr: Decimal
    amount_inr: Decimal
    gst_rate: Decimal
    usage_month: dt.date | None = None


@dataclass(slots=True)
class SchoolBlock:
    """One school's drafts of the month, in attach order."""

    tenant_id: uuid.UUID
    label: str
    drafts: list[tuple[uuid.UUID, list[SourceLine]]] = field(default_factory=list)


def _cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _percent_text(percent: Decimal) -> str:
    return f"{percent.normalize():f}"


def consolidate(
    blocks: Sequence[SchoolBlock], rule: DiscountRule, *, label_max: int
) -> tuple[list[dict[str, Any]], dict[uuid.UUID, tuple[Decimal, Decimal]]]:
    """The consolidated invoice's line rows and, per school, (discount %, taxable value).

    Each school block keeps its drafts' lines in order, each prefixed with the school's label
    (cut to ``label_max``; the description to 200 characters). The school at position ``p``
    (1-based, in the given order) gets ``rule.percent_for(p)`` off the sum of its lines whose
    kind is in ``rule.applies_to``, one ``discount`` line per (SAC, GST rate), rounded half-up to
    paise, before GST."""
    rows: list[dict[str, Any]] = []
    per_school: dict[uuid.UUID, tuple[Decimal, Decimal]] = {}
    for position, block in enumerate(blocks, start=1):
        label = _cut(block.label, label_max)
        bases: dict[tuple[str, Decimal], Decimal] = {}
        taxable = Decimal("0.00")
        for source_id, lines in block.drafts:
            for line in lines:
                rows.append(
                    {
                        "kind": line.kind,
                        "description": _cut(f"{label}: {line.description}", DESCRIPTION_MAX),
                        "sac_code": line.sac_code,
                        "quantity": line.quantity,
                        "unit_price_inr": line.unit_price_inr,
                        "amount_inr": line.amount_inr,
                        "gst_rate": line.gst_rate,
                        "usage_month": line.usage_month,
                        "tenant_id": block.tenant_id,
                        "source_invoice_id": source_id,
                    }
                )
                taxable += line.amount_inr
                if line.kind in rule.applies_to:
                    key = (line.sac_code, Decimal(line.gst_rate))
                    bases[key] = bases.get(key, Decimal("0.00")) + line.amount_inr
        percent = rule.percent_for(position)
        if percent > 0:
            for (sac, rate), base in sorted(bases.items()):
                amount = billing.round_paise(base * percent / Decimal(100))
                if amount <= 0:
                    continue
                text = rule.description.format(percent=_percent_text(percent), school=label)
                rows.append(
                    {
                        "kind": "discount",
                        "description": _cut(text, DESCRIPTION_MAX),
                        "sac_code": sac,
                        "quantity": Decimal("1"),
                        "unit_price_inr": amount,
                        "amount_inr": -amount,
                        "gst_rate": rate,
                        "usage_month": None,
                        "tenant_id": block.tenant_id,
                        "source_invoice_id": None,
                    }
                )
                taxable -= amount
        per_school[block.tenant_id] = (percent, billing.round_paise(taxable))
    for i, row in enumerate(rows, start=1):
        row["line_no"] = i
    return rows, per_school


# --- groups -----------------------------------------------------------------------------------


def _group_or_404(s: Session, group_id: uuid.UUID, *, for_update: bool = False) -> RowMapping:
    row = repo.get(s, m.school_groups, group_id, for_update=for_update)
    if row is None:
        raise NotFound("Group not found")
    return row


def _school_count(s: Session, group_id: uuid.UUID) -> int:
    count: Any = s.execute(
        select(func.count())
        .select_from(m.school_group_members)
        .where(m.school_group_members.c.group_id == group_id)
    ).scalar_one()
    return int(count)


def _group_account(
    s: Session, group_id: uuid.UUID, *, for_update: bool = False
) -> RowMapping | None:
    return repo.get_by(
        s, m.billing_accounts, m.billing_accounts.c.group_id == group_id, for_update=for_update
    )


def _group_out(s: Session, row: Mapping[Any, Any]) -> SchoolGroupOut:
    return SchoolGroupOut.model_validate(
        {
            **dict(row),
            "school_count": _school_count(s, row["id"]),
            "has_billing_account": _group_account(s, row["id"]) is not None,
        }
    )


def _members(s: Session, group_id: uuid.UUID) -> list[RowMapping]:
    """The group's schools in attach order, with their deployment (platform rows only)."""
    gm, d = m.school_group_members, m.deployments
    return list(
        s.execute(
            select(
                gm.c.tenant_id,
                gm.c.attached_at,
                d.c.tenant_code,
                d.c.school_name,
                d.c.mode,
                d.c.tenant_status,
            )
            .select_from(gm.join(d, d.c.tenant_id == gm.c.tenant_id))
            .where(gm.c.group_id == group_id)
            .order_by(gm.c.attached_at, gm.c.tenant_id)
        ).mappings()
    )


def _detail(s: Session, row: Mapping[Any, Any]) -> SchoolGroupDetailOut:
    schools = []
    for member in _members(s, row["id"]):
        sub = repo.live_subscription(s, member["tenant_id"])
        schools.append(
            SchoolGroupSchoolOut.model_validate(
                {**dict(member), "subscription_status": None if sub is None else sub["status"]}
            )
        )
    base = _group_out(s, row)
    return SchoolGroupDetailOut.model_validate({**base.model_dump(), "schools": schools})


def list_groups(
    *, status: str | None = None, limit: int = 50, cursor: str | None = None
) -> tuple[list[SchoolGroupOut], str | None]:
    limit = clamp_limit(limit)
    conds = [m.school_groups.c.status == status] if status else []
    with platform_session() as s:
        rows = repo.list_rows(s, m.school_groups, *conds, limit=limit, cursor=parse_cursor(cursor))
        items = [_group_out(s, r) for r in rows[:limit]]
    return items, (str(rows[limit - 1]["id"]) if len(rows) > limit else None)


def get_group(group_id: uuid.UUID) -> SchoolGroupDetailOut:
    with platform_session() as s:
        return _detail(s, _group_or_404(s, group_id))


def create_group(actor: Actor, data: SchoolGroupIn) -> SchoolGroupDetailOut:
    if actor.operator_id is None:
        raise Conflict("Groups are created by an operator.", code="operator_required")
    with platform_session() as s, db_errors():
        row = repo.insert_row(
            s,
            m.school_groups,
            {
                **data.model_dump(),
                "id": new_id(),
                "status": "active",
                "created_by": actor.operator_id,
            },
        )
        audit_platform(s, actor, "group.created", "school_group", row["id"], {"kind": row["kind"]})
        return _detail(s, row)


def update_group(
    actor: Actor,
    group_id: uuid.UUID,
    data: SchoolGroupPatch,
    *,
    expected_version: int | None,
) -> SchoolGroupDetailOut:
    """Edit the group; ``status: archived`` only once no school is attached (409
    ``group_has_schools``). Fields sent as null are cleared (gstin, pan, notes)."""
    values = {k: getattr(data, k) for k in data.model_fields_set}
    for required in ("name", "legal_name", "kind", "status"):
        if required in values and values[required] is None:
            values.pop(required)
    with platform_session() as s, db_errors():
        row = _group_or_404(s, group_id, for_update=True)
        if expected_version is not None and row["version"] != expected_version:
            raise PreconditionFailed()
        if values.get("status") == "archived" and _school_count(s, group_id) > 0:
            raise Conflict(
                "Detach every school before archiving the group.", code="group_has_schools"
            )
        gstin = values.get("gstin", row["gstin"])
        pan = values.get("pan", row["pan"])
        if gstin is not None and pan is not None and gstin[2:12] != pan:
            raise Conflict("GSTIN must contain the PAN.", code="gstin_pan_mismatch")
        changed = sorted(k for k, v in values.items() if row[k] != v)
        if changed:
            row = repo.update_row(s, m.school_groups, group_id, values)
            audit_platform(s, actor, "group.updated", "school_group", group_id, {"fields": changed})
        return _detail(s, row)


# --- the group's billing account --------------------------------------------------------------


def get_group_billing_account(group_id: uuid.UUID) -> BillingAccountOut:
    with platform_session() as s:
        _group_or_404(s, group_id)
        row = _group_account(s, group_id)
    if row is None:
        raise NotFound("Billing account not found")
    return BillingAccountOut.model_validate(dict(row))


def put_group_billing_account(
    actor: Actor, group_id: uuid.UUID, data: BillingAccountIn, *, expected_version: int | None
) -> tuple[BillingAccountOut, bool]:
    """Create the group's billing account, or replace it (``If-Match`` required once it
    exists). Changes apply to future invoices only. Returns (account, created)."""
    with platform_session() as s, db_errors():
        group = _group_or_404(s, group_id, for_update=True)
        row = _group_account(s, group_id, for_update=True)
        values = data.model_dump()
        if row is None:
            if group["status"] != "active":
                raise Conflict("The group is archived.", code="group_archived")
            row = repo.insert_row(
                s, m.billing_accounts, {**values, "id": new_id(), "group_id": group_id}
            )
            audit_platform(
                s,
                actor,
                "billing_account.created",
                "billing_account",
                row["id"],
                {"group_id": str(group_id)},
            )
            return BillingAccountOut.model_validate(dict(row)), True
        if expected_version is None:
            raise if_match_required()
        if row["version"] != expected_version:
            raise PreconditionFailed()
        changed = sorted(k for k, v in values.items() if row[k] != v)
        row = repo.update_row(s, m.billing_accounts, row["id"], values)
        audit_platform(
            s,
            actor,
            "billing_account.updated",
            "billing_account",
            row["id"],
            {"group_id": str(group_id), "fields": changed},
        )
        return BillingAccountOut.model_validate(dict(row)), False


# --- schools of a group -----------------------------------------------------------------------


def attach_school(actor: Actor, group_id: uuid.UUID, tenant_id: uuid.UUID) -> SchoolGroupDetailOut:
    """Attach a school (FR-PLT-038). 404 unknown school; 409 ``group_archived``,
    ``school_closing``, ``group_full`` (billing.yaml groups.max_schools) or
    ``already_in_group`` (any group, this one included)."""
    if actor.operator_id is None:
        raise Conflict("Schools are attached by an operator.", code="operator_required")
    with platform_session() as s, db_errors():
        group = _group_or_404(s, group_id, for_update=True)
        if group["status"] != "active":
            raise Conflict("The group is archived.", code="group_archived")
        dep = repo.get_by(s, m.deployments, m.deployments.c.tenant_id == tenant_id)
        if dep is None:
            raise NotFound("School not found")
        if dep["tenant_status"] in billing.CLOSED_SCHOOL_STATUSES:
            raise Conflict("A school that is leaving cannot join a group.", code="school_closing")
        existing = repo.get_by(
            s, m.school_group_members, m.school_group_members.c.tenant_id == tenant_id
        )
        if existing is not None:
            raise Conflict("This school already belongs to a group.", code="already_in_group")
        if _school_count(s, group_id) >= int(groups_cfg()["max_schools"]):
            raise Conflict("The group has the most schools allowed.", code="group_full")
        repo.insert_row(
            s,
            m.school_group_members,
            {"tenant_id": tenant_id, "group_id": group_id, "attached_by": actor.operator_id},
        )
        audit_platform(
            s,
            actor,
            "group.school_attached",
            "school_group",
            group_id,
            {"group_id": str(group_id)},
            tenant_id=tenant_id,
        )
        return _detail(s, group)


def detach_school(actor: Actor, group_id: uuid.UUID, tenant_id: uuid.UUID) -> SchoolGroupDetailOut:
    """Detach a school (FR-PLT-039). 404 when it is not in this group; 409
    ``group_draft_open`` while a consolidated draft of the group bills one of its drafts
    (discard or issue that draft first). Issued group invoices stay as they are."""
    with platform_session() as s, db_errors():
        group = _group_or_404(s, group_id, for_update=True)
        member = repo.get_by(
            s,
            m.school_group_members,
            m.school_group_members.c.tenant_id == tenant_id,
            m.school_group_members.c.group_id == group_id,
            for_update=True,
        )
        if member is None:
            raise NotFound("The school is not in this group")
        g = m.invoices.alias("group_invoice")
        open_draft: Any = s.execute(
            select(
                select(m.invoices.c.id)
                .select_from(m.invoices.join(g, g.c.id == m.invoices.c.consolidated_into_id))
                .where(m.invoices.c.tenant_id == tenant_id, g.c.status == "draft")
                .exists()
            )
        ).scalar_one()
        if open_draft:
            raise Conflict(
                "A consolidated draft of this group bills this school. Discard or issue it first.",
                code="group_draft_open",
            )
        s.execute(
            m.school_group_members.delete().where(m.school_group_members.c.tenant_id == tenant_id)
        )
        audit_platform(
            s,
            actor,
            "group.school_detached",
            "school_group",
            group_id,
            {"group_id": str(group_id)},
            tenant_id=tenant_id,
        )
        return _detail(s, group)


# --- consolidated invoice ---------------------------------------------------------------------


def _month_bounds(month: str) -> tuple[dt.date, dt.date]:
    first = dt.date.fromisoformat(month + "-01")
    return first, add_months(first, 1)


@dataclass(slots=True)
class _Plan:
    """What a consolidated invoice of the month would hold now."""

    blocks: list[SchoolBlock]
    schools: list[dict[str, Any]]
    sources: list[RowMapping]


def _collect(s: Session, group_id: uuid.UUID, month: str, *, lock: bool) -> _Plan:
    """The group's school drafts whose period starts in ``month`` and that no consolidated
    invoice bills yet (locked with ``lock``), per school in attach order."""
    first, after = _month_bounds(month)
    plan = _Plan(blocks=[], schools=[], sources=[])
    for member in _members(s, group_id):
        info: dict[str, Any] = {
            "tenant_id": member["tenant_id"],
            "tenant_code": member["tenant_code"],
            "school_name": member["school_name"],
        }
        stmt = (
            select(m.invoices)
            .where(
                and_(
                    m.invoices.c.tenant_id == member["tenant_id"],
                    m.invoices.c.status == "draft",
                    m.invoices.c.period_start >= first,
                    m.invoices.c.period_start < after,
                )
            )
            .order_by(m.invoices.c.period_start, m.invoices.c.id)
        )
        if lock:
            stmt = stmt.with_for_update()
        drafts = list(s.execute(stmt).mappings())
        free = [d for d in drafts if d["consolidated_into_id"] is None]
        if member["tenant_status"] in billing.CLOSED_SCHOOL_STATUSES:
            plan.schools.append({**info, "skipped": "closing"})
            continue
        if not free:
            plan.schools.append({**info, "skipped": "already_billed" if drafts else "no_draft"})
            continue
        block = SchoolBlock(tenant_id=member["tenant_id"], label=member["school_name"])
        for draft in free:
            lines = [
                SourceLine(
                    kind=r["kind"],
                    description=r["description"],
                    sac_code=r["sac_code"],
                    quantity=Decimal(r["quantity"]),
                    unit_price_inr=Decimal(r["unit_price_inr"]),
                    amount_inr=Decimal(r["amount_inr"]),
                    gst_rate=Decimal(r["gst_rate"]),
                    usage_month=r["usage_month"],
                )
                for r in repo.invoice_lines(s, draft["id"])
            ]
            block.drafts.append((draft["id"], lines))
            plan.sources.append(draft)
        plan.blocks.append(block)
        plan.schools.append(
            {**info, "position": len(plan.blocks), "source_invoice_ids": [d["id"] for d in free]}
        )
    return plan


def _require_account(s: Session, group_id: uuid.UUID, *, for_update: bool = False) -> RowMapping:
    account = _group_account(s, group_id, for_update=for_update)
    if account is None:
        raise Conflict(
            "Add the group's billing account before invoicing its schools together.",
            code="no_group_billing_account",
        )
    return account


def _preview(
    s: Session, group_id: uuid.UUID, month: str, *, lock: bool
) -> tuple[GroupInvoicePreviewOut, _Plan, list[dict[str, Any]], RowMapping]:
    account = _require_account(s, group_id)
    plan = _collect(s, group_id, month, lock=lock)
    rule = discount_rule()
    rows, per_school = consolidate(
        plan.blocks, rule, label_max=int(groups_cfg()["school_label_max"])
    )
    supplier = get_settings().billing_supplier_state_code
    tax = billing.compute_tax(
        ((Decimal(r["amount_inr"]), Decimal(r["gst_rate"])) for r in rows),
        supplier_state=supplier,
        place_of_supply=account["state_code"],
    )
    schools = []
    for info in plan.schools:
        pct, taxable = per_school.get(info["tenant_id"], (Decimal("0.00"), Decimal("0.00")))
        schools.append(
            GroupInvoiceSchoolOut.model_validate(
                {**info, "discount_percent": pct, "taxable_value_inr": taxable}
            )
        )
    out = GroupInvoicePreviewOut(
        group_id=group_id,
        month=month,
        recipient_legal_name=account["legal_name"],
        recipient_gstin=account["gstin"],
        place_of_supply_state_code=account["state_code"],
        tax_type="cgst_sgst" if tax.tax_type == "cgst_sgst" else "igst",
        period_start=min((d["period_start"] for d in plan.sources), default=None),
        period_end=max((d["period_end"] for d in plan.sources), default=None),
        schools=schools,
        lines=[InvoiceLineOut.model_validate(r) for r in rows],
        taxable_value_inr=tax.taxable_value_inr,
        cgst_inr=tax.cgst_inr,
        sgst_inr=tax.sgst_inr,
        igst_inr=tax.igst_inr,
        total_inr=tax.total_inr,
        discount_verified=rule.verified,
    )
    return out, plan, rows, account


def preview_invoice(group_id: uuid.UUID, month: str) -> GroupInvoicePreviewOut:
    """FR-PLT-045: the consolidated invoice ``month`` would get now; nothing is written."""
    with platform_session() as s:
        _group_or_404(s, group_id)
        return _preview(s, group_id, month, lock=False)[0]


def create_group_invoice(actor: Actor, group_id: uuid.UUID, month: str) -> InvoiceOut:
    """FR-PLT-046: one consolidated draft of the group for ``month``. 409
    ``no_group_billing_account``, ``group_archived``, ``nothing_to_consolidate`` (no free school
    draft starts in the month) or ``empty_invoice`` (the total is not positive). Issue it with
    the ordinary ``POST /invoices/{id}/issue``."""
    with platform_session() as s, db_errors():
        group = _group_or_404(s, group_id, for_update=True)
        if group["status"] != "active":
            raise Conflict("The group is archived.", code="group_archived")
        preview, plan, rows, account = _preview(s, group_id, month, lock=True)
        if not plan.sources:
            raise Conflict(
                "No school of this group has a draft invoice starting in this month.",
                code="nothing_to_consolidate",
            )
        if preview.total_inr <= 0:
            raise Conflict("An invoice must have a positive total.", code="empty_invoice")
        settings = get_settings()
        supplier_state = settings.billing_supplier_state_code
        place = account["state_code"]
        invoice = repo.insert_row(
            s,
            m.invoices,
            {
                "id": new_id(),
                "tenant_id": None,
                "subscription_id": None,
                "group_id": group_id,
                "billing_account_id": account["id"],
                "status": "draft",
                "period_start": must(preview.period_start),
                "period_end": must(preview.period_end),
                "supplier_legal_name": settings.billing_supplier_legal_name,
                "supplier_gstin": settings.billing_supplier_gstin,
                "supplier_state_code": supplier_state,
                "recipient_legal_name": account["legal_name"],
                "recipient_gstin": account["gstin"],
                "recipient_address": billing.recipient_address(account),
                "place_of_supply_state_code": place,
                "tax_type": "cgst_sgst" if place == supplier_state else "igst",
            },
        )
        repo.replace_invoice_lines(s, invoice["id"], [{**r, "id": new_id()} for r in rows])
        for source in plan.sources:
            repo.update_row(s, m.invoices, source["id"], {"consolidated_into_id": invoice["id"]})
        invoice = repo.update_row(
            s, m.invoices, invoice["id"], billing.invoice_totals(s, invoice), bump_version=False
        )
        audit_platform(
            s,
            actor,
            "invoice.group_created",
            "invoice",
            invoice["id"],
            {
                "group_id": str(group_id),
                "month": month,
                "schools": len(plan.blocks),
                "drafts": len(plan.sources),
                "total_inr": str(invoice["total_inr"]),
            },
        )
        return billing.invoice_out(s, invoice)


__all__ = [
    "DiscountBand",
    "DiscountRule",
    "SchoolBlock",
    "SourceLine",
    "attach_school",
    "consolidate",
    "create_group",
    "create_group_invoice",
    "detach_school",
    "discount_rule",
    "get_group",
    "get_group_billing_account",
    "list_groups",
    "preview_invoice",
    "put_group_billing_account",
    "update_group",
]
