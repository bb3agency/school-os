"""Fee financing report: fees settled through partners per month, the school's financing cost,
clawbacks, unmatched settlements and financed payments still awaited (FR-FEE-174..176;
ADR-0063). Internal: other modules use ``app.fees.service``.

Read-only. The view is for ``finance.read``, ``fee.reconcile`` or ``fee.manage``; the CSV is
``fee.report`` with a recent MFA sign-in and audited ``fee.report.downloaded`` like every fee
download. Months are IST calendar months of the receipt date (the day the settlement was
recorded) and, for clawbacks, of the cancellation date. Totals only: no student names.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import uuid
from collections import defaultdict
from decimal import Decimal
from typing import Final

from sqlalchemy.orm import Session

from app.authz.context import UserContext
from app.core.errors import ValidationFailed
from app.core.spreadsheet import safe_cell
from app.fees import _common as c
from app.fees import financing as fin
from app.fees import financing_repository as frepo
from app.fees.financing_schemas import (
    FinancingMonthOut,
    FinancingPartnerTotalOut,
    FinancingReportOut,
)
from app.fees.money import ZERO, total

READERS: Final = (c.READ, c.RECONCILE, c.MANAGE)


def _month(day: dt.date) -> str:
    return f"{day.year:04d}-{day.month:02d}"


def _months_between(start: dt.date, end: dt.date) -> list[str]:
    out = []
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        out.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def _range(
    session: Session, date_from: dt.date | None, date_to: dt.date | None
) -> tuple[dt.date, dt.date]:
    today = c.today(session)
    end = date_to or today
    if date_from is None:
        year, month = end.year, end.month - 11
        while month < 1:
            month += 12
            year -= 1
        start = dt.date(year, month, 1)
    else:
        start = date_from
    errors = []
    if start > end:
        errors.append(c.error("to", "before_start"))
    if len(_months_between(start, end)) > fin.config().limits.report_months_max:
        errors.append(c.error("from", "period_too_long"))
    if errors:
        raise ValidationFailed(errors)
    return start, end


def build(session: Session, start: dt.date, end: dt.date) -> FinancingReportOut:
    receipts = frepo.financing_receipts_between(session, start, end)
    clawbacks = frepo.clawbacks_between(session, start, end)
    costs = frepo.costs_between(session, start, end)
    lines = frepo.line_of_receipt(session, {r.id for r in receipts})
    partner_of = {r.id: uuid.UUID(str(r.mode_details.get("partner_id"))) for r in receipts}

    months: dict[str, dict[str, Decimal]] = {
        m: defaultdict(lambda: ZERO) for m in _months_between(start, end)
    }
    counts: dict[str, dict[str, int]] = {m: defaultdict(int) for m in months}
    by_partner: dict[uuid.UUID, dict[str, Decimal]] = defaultdict(lambda: defaultdict(lambda: ZERO))
    partner_counts: dict[uuid.UUID, int] = defaultdict(int)
    for r in receipts:
        m = _month(r.receipt_date)
        line = lines.get(r.id)
        months[m]["financed"] += r.amount
        months[m]["received"] += line.amount if line else r.amount
        counts[m]["settled"] += 1
        pid = partner_of[r.id]
        by_partner[pid]["financed"] += r.amount
        partner_counts[pid] += 1
    for x, r in clawbacks:
        if x.cancelled_on is None:
            continue
        m = _month(x.cancelled_on)
        months[m]["clawed_back"] += r.amount
        counts[m]["clawed_back"] += 1
    for e in costs:
        m = _month(e.entry_date)
        if e.entry_kind == "subvention":
            months[m]["subvention"] += e.amount
            by_partner[e.partner_id]["subvention"] += e.amount
        else:
            months[m]["subvention_reversed"] -= e.amount
    names = {p.id: p.display_name for p in frepo.partners_by_id(session, set(by_partner)).values()}
    unmatched = frepo.lines_by_status(session, "needs_review", 100000)
    awaiting = frepo.list_financed(session, status="awaiting", limit=100000)
    month_rows = [
        FinancingMonthOut(
            month=m,
            settled_count=counts[m]["settled"],
            financed=v["financed"],
            received=v["received"],
            subvention=v["subvention"],
            clawed_back_count=counts[m]["clawed_back"],
            clawed_back=v["clawed_back"],
            subvention_reversed=v["subvention_reversed"],
        )
        for m, v in months.items()
    ]
    return FinancingReportOut(
        date_from=start,
        date_to=end,
        months=month_rows,
        partners=[
            FinancingPartnerTotalOut(
                partner_id=pid,
                partner_name=names.get(pid, ""),
                settled_count=partner_counts.get(pid, 0),
                financed=v["financed"],
                subvention=v["subvention"],
            )
            for pid, v in sorted(by_partner.items(), key=lambda kv: names.get(kv[0], ""))
        ],
        financed=total(x.financed for x in month_rows),
        received=total(x.received for x in month_rows),
        subvention=total(x.subvention for x in month_rows),
        clawed_back=total(x.clawed_back for x in month_rows),
        unmatched_count=len(unmatched),
        unmatched_total=total(x.gross_amount for x in unmatched),
        awaiting_count=len(awaiting),
        awaiting_total=total(x.amount for x in awaiting),
    )


def report(
    session: Session, ctx: UserContext, *, date_from: dt.date | None, date_to: dt.date | None
) -> FinancingReportOut:
    """The report for a range of whole months (default the last 12 months; at most 24)."""
    c.require_on(session, ctx)
    c.require_school_wide(ctx, *READERS)
    start, end = _range(session, date_from, date_to)
    return build(session, start, end)


def report_csv(
    session: Session, ctx: UserContext, *, date_from: dt.date | None, date_to: dt.date | None
) -> tuple[str, str]:
    """The report as CSV (``fee.report``, recent MFA sign-in; audited). Returns (filename, text)."""
    c.require_on(session, ctx)
    c.require_school_wide(ctx, c.REPORT)
    c.require_recent_mfa(ctx)
    start, end = _range(session, date_from, date_to)
    out = build(session, start, end)
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\r\n")
    writer.writerow(
        [
            "month",
            "settled",
            "financed",
            "received",
            "financing_cost",
            "clawed_back_count",
            "clawed_back",
            "financing_cost_reversed",
        ]
    )
    for m in out.months:
        writer.writerow(
            [
                safe_cell(v)
                for v in (
                    m.month,
                    m.settled_count,
                    f"{m.financed:.2f}",
                    f"{m.received:.2f}",
                    f"{m.subvention:.2f}",
                    m.clawed_back_count,
                    f"{m.clawed_back:.2f}",
                    f"{m.subvention_reversed:.2f}",
                )
            ]
        )
    writer.writerow([])
    writer.writerow(["partner", "settled", "financed", "financing_cost"])
    for p in out.partners:
        writer.writerow(
            [
                safe_cell(v)
                for v in (
                    p.partner_name,
                    p.settled_count,
                    f"{p.financed:.2f}",
                    f"{p.subvention:.2f}",
                )
            ]
        )
    writer.writerow([])
    writer.writerow(["unmatched_settlements", out.unmatched_count, f"{out.unmatched_total:.2f}"])
    writer.writerow(["awaiting_financed_payments", out.awaiting_count, f"{out.awaiting_total:.2f}"])
    c.record(
        session,
        action="fee.report.downloaded",
        resource_type="fee_report",
        resource_id=None,
        summary={"report": "financing", "from": start.isoformat(), "to": end.isoformat()},
    )
    return f"fee-financing-{start.isoformat()}-{end.isoformat()}.csv", buf.getvalue()


__all__ = ["build", "report", "report_csv"]
