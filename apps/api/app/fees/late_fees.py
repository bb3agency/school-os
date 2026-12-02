"""Late fees (US-2104; FR-FEE-009; ADR-0042 P5, D18; internal).

The nightly job (00:30 IST) posts, per open account whose plan has a rule, for each instalment
whose fee lines (not the late fee itself, so never compounding) are still due after
``due_on + grace_days``:

- ``flat_per_instalment``: one ``late_fee`` entry keyed ``flat:<instalment>``;
- ``per_day``: one entry per overdue day keyed ``day:<instalment>:<YYYYMMDD>``, until the late
  fees of the instalment reach ``cap`` (the last one is trimmed to the cap).

Only days after the fee was asked for count (FR-WALK-005): when a plan is applied, a new version
reaches the account, or an add-on or an increase is posted after the due date, the instalment is
overdue at once, but nobody could have paid it on the days before. A ``per_day`` rule starts the
day after; a ``flat_per_instalment`` fee belongs to the day the grace ended, so it is not charged
when that day had passed.

Every entry is dated the day it is posted, also when the run catches up missed nights
(FR-FEE-283): a past day may be closed and its fee demand already in a Tally file, and neither
may change afterwards. The day an entry is for stays in its key (the statement shows it). When
today is already closed nothing is posted; the next run catches up, dated the next open day.

Keys are unique per account (index ``ledger_entries_one_late_fee``), so running the job again,
or two workers at once, posts nothing twice. A new plan version does not post the same late fee
again (the key has no plan version). Waivers are adjustments (FR-FEE-007). Each account is locked
(id order) and its dues are read after the lock, so a payment in flight is seen (YF-05).
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Mapping
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from app.core.ids import new_id
from app.fees import _common as c
from app.fees import ledger
from app.fees import repository as repo
from app.fees.money import IST, ZERO


def _posts_for(
    dues: ledger.Dues,
    rule: dict[str, Any],
    today: dt.date,
    keys: set[str],
    *,
    max_days: int,
    asked_on: Mapping[int, dt.date],
) -> list[tuple[int, str, Decimal]]:
    kind = rule.get("kind")
    if kind not in ("flat_per_instalment", "per_day"):
        return []
    amount = Decimal(str(rule["amount"]))
    grace = int(rule.get("grace_days", 0))
    principal: dict[int, Decimal] = {}
    late: dict[int, Decimal] = {}
    due_on: dict[int, dt.date] = {}
    for bucket, line in dues.lines:
        if line.due_on is not None:
            due_on[bucket.instalment_no] = line.due_on
        if bucket.head_id is None:
            late[bucket.instalment_no] = late.get(bucket.instalment_no, ZERO) + bucket.late_fee
        elif line.collectable:
            # FM-11 (FR-FEE-207): the family's part only; a sponsor's share never earns a late fee.
            principal[bucket.instalment_no] = principal.get(bucket.instalment_no, ZERO) + line.due
    out: list[tuple[int, str, Decimal]] = []
    for inst_no, owed in sorted(principal.items()):
        start = due_on.get(inst_no)
        if owed <= 0 or start is None:
            continue
        first = start + dt.timedelta(days=grace + 1)
        payable = asked_on[inst_no] + dt.timedelta(days=1)  # the first day that can be late
        if first > today or payable > today:
            continue
        if kind == "flat_per_instalment":
            key = f"flat:{inst_no}"
            if key not in keys and first >= payable:
                out.append((inst_no, key, amount))
            continue
        cap = Decimal(str(rule["cap"]))
        posted = late.get(inst_no, ZERO)
        day = max(first, payable, today - dt.timedelta(days=max_days - 1))
        while day <= today and posted < cap:
            key = f"day:{inst_no}:{day:%Y%m%d}"
            if key not in keys:
                part = min(amount, cap - posted)
                out.append((inst_no, key, part))
                posted += part
            day += dt.timedelta(days=1)
    return out


def post_for_school(session: Session, *, today: dt.date | None = None) -> dict[str, int]:
    """Post the late fees of every open account of the current school (system actor). Returns
    counts; audits ``fee.late_fees.posted`` (counts only) when anything was posted."""
    day = today or c.today(session)
    plans = {p.id: p for p in repo.list_plans(session) if p.late_fee_rule.get("kind") != "none"}
    ids = [a.id for pid in plans for a in repo.accounts_on_plan(session, pid) if a.status == "open"]
    # YF-05: lock the accounts (id order, so two runs or a counter never deadlock) and read
    # their dues after the lock: a payment in flight commits first and is seen here.
    accounts = [
        a for a in repo.lock_accounts(session, ids) if a.status == "open" and a.plan_id in plans
    ]
    try:
        c.ensure_day_open(session, day)  # after the accounts, as everywhere (FR-FEE-282)
    except c.DayClosed:
        return {"accounts": len(accounts), "posted": 0}
    dues = ledger.dues_of(session, accounts, day)
    max_days = c.settings().late_fees.max_catch_up_days
    increased = repo.last_charged_on(session, [a.id for a in accounts])
    rows: list[dict[str, Any]] = []
    touched: set[uuid.UUID] = set()
    for account in accounts:
        keys = repo.late_fee_keys(session, account.id)
        # ``updated_at`` moves only when the account gets a plan version (repo.update_account).
        on_plan = account.updated_at.astimezone(IST).date()
        asked_on = {
            b.instalment_no: max(on_plan, increased.get((account.id, b.instalment_no), on_plan))
            for b, _ in dues[account.id].lines
        }
        for inst_no, key, amount in _posts_for(
            dues[account.id],
            plans[account.plan_id].late_fee_rule,
            day,
            keys,
            max_days=max_days,
            asked_on=asked_on,
        ):
            touched.add(account.id)
            rows.append(
                {
                    "id": new_id(),
                    "tenant_id": account.tenant_id,
                    "account_id": account.id,
                    "entry_kind": "late_fee",
                    "amount": amount,
                    "instalment_no": inst_no,
                    "head_id": None,
                    "entry_date": day,
                    "late_fee_key": key,
                    "posted_by": None,
                }
            )
    posted = repo.insert_entries(session, rows)
    if posted:
        c.record(
            session,
            action="fee.late_fees.posted",
            resource_type="fee_ledger",
            resource_id=None,
            summary={"entries": posted, "accounts": len(touched), "date": day.isoformat()},
            system=True,
        )
    return {"accounts": len(accounts), "posted": posted}


__all__ = ["post_for_school"]
