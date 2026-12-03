"""Papers the fee office hands to parents: fee due slips and a student's fee statement
(FR-FIT-050, FR-FIT-051; internal: other modules use ``app.fees.service``).

- **Due slips.** The school sends small slips home with the children before a term falls due: one
  per child, six to an A4 sheet, a new sheet for each section so that its class teacher gets her
  own. Each says what is due by a day the office chooses, earlier years as one line each. A family
  whose reminders are paused (FR-FEE-251) is left out of a class run. A slip asks for payment and
  nothing else: dues never stop a child from anything (FR-FEE-030, D16).
- **Fee statement.** One A4 page of one fee account: what was charged, conceded, paid and is left,
  per instalment and fee head, then the receipts. The totals are the account's own
  (``ledger.account_out``), so it always agrees with the screen.

Both only read; each print is audited with ids and counts.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from sqlalchemy.orm import Session

from app.authz.context import UserContext
from app.core.errors import ValidationFailed
from app.fees import _common as c
from app.fees import arrears, followup_repository, ledger, parents, templates
from app.fees import repository as repo
from app.fees.followups import states_of
from app.fees.models import StudentFeeAccount
from app.fees.money import ZERO, group_indian, total
from app.students import service as students
from app.students.schemas import StudentSummary
from app.tenancy import service as tenancy

#: Lines of one slip. A child with more gets one line per instalment, and then the oldest together.
SLIP_LINES: Final = 5
SLIPS_PER_SHEET: Final = 6


@dataclass(frozen=True, slots=True)
class Slip:
    """One child's slip as display strings."""

    group: str
    name: str
    class_section: str
    admission_no: str
    parent: str
    lines: list[tuple[str, str, str]]
    amount: str


def _lines(
    dues: Sequence[ledger.Dues], years: arrears.Years, due_by: dt.date
) -> tuple[list[tuple[str, str, str]], Decimal]:
    """What a child owes by ``due_by``: (what, due date, amount), earlier years first as one line
    each. The family's part of collectable heads only, as at the counter."""
    out: list[tuple[str, str, str]] = []
    amount = ZERO
    for d in sorted(dues, key=lambda d: years.order(d.account.academic_year_id)):
        if years.earlier(d.account.academic_year_id):
            if d.collectable > 0:
                label = years.labels.get(d.account.academic_year_id)
                out.append((f"Balance of {label}", "", group_indian(d.collectable)))
                amount += d.collectable
            continue
        rows = [
            line
            for _, line in d.lines
            if line.collectable and line.due > 0 and line.due_on is not None
            if line.due_on <= due_by
        ]
        amount += total(r.due for r in rows)
        if len(out) + len(rows) <= SLIP_LINES:
            out += [
                (
                    f"{r.label}: {r.head_name or ledger.LATE_FEE_NAME}",
                    templates.format_date(r.due_on),
                    group_indian(r.due),
                )
                for r in rows
            ]
            continue
        per: dict[str, list[Decimal]] = defaultdict(list)
        first: dict[str, dt.date | None] = {}
        for r in rows:
            per[r.label].append(r.due)
            first.setdefault(r.label, r.due_on)
        out += [
            (label, templates.format_date(first[label]), group_indian(total(parts)))
            for label, parts in per.items()
        ]
        if len(out) > SLIP_LINES:
            # A monthly payer behind since June: the latest months, the older ones in one line.
            older = out[: len(out) - SLIP_LINES + 1]
            first_due = next((on for _, on, _ in older if on), "")
            part = total(Decimal(a.replace(",", "")) for _, _, a in older)
            out = [("Earlier dues", first_due, group_indian(part)), *out[len(older) :]]
    return out, amount


def _accounts(
    session: Session,
    ctx: UserContext,
    years: arrears.Years,
    *,
    class_id: uuid.UUID | None,
    section_id: uuid.UUID | None,
    account_id: uuid.UUID | None,
) -> list[StudentFeeAccount]:
    if [class_id, section_id, account_id].count(None) < 2:
        raise ValidationFailed(
            [c.error("class_id", "choose_one")],
            detail="Choose one class, one section or one student.",
        )
    if account_id is not None:
        student_id = ledger.load_account(session, account_id).student_id
        found = arrears.accounts_of(session, years, [student_id])
    else:
        found = arrears.dues_accounts(
            session, ctx, years, section_id=section_id, class_id=class_id, arrears_only=False
        )
    return [a for a in found if a.status == "open"]


def slips_page(
    session: Session,
    ctx: UserContext,
    *,
    class_id: uuid.UUID | None = None,
    section_id: uuid.UUID | None = None,
    account_id: uuid.UUID | None = None,
    due_by: dt.date | None = None,
) -> str:
    """Due slips of a class, a section, one student or the school (``finance.read``, school-wide)
    for what is due by ``due_by`` (default today; at most ``dues_slip.max_days_ahead`` ahead). 422
    ``class_id`` ``choose_one``, ``due_by`` ``too_far_ahead``; 404 for another school's account.
    Audit ``fee.due_slips.printed`` (counts, day)."""
    c.require_on(session, ctx)
    c.require_school_wide(ctx, c.READ)
    cfg = c.settings().dues_slip
    today = c.today(session)
    until = max(due_by or today, today)
    if until > today + dt.timedelta(days=cfg.max_days_ahead):
        raise ValidationFailed([c.error("due_by", "too_far_ahead")])
    years = arrears.years_in_view(session)
    accounts = (
        _accounts(
            session, ctx, years, class_id=class_id, section_id=section_id, account_id=account_id
        )
        if years is not None
        else []
    )
    paused: set[uuid.UUID] = set()
    if account_id is None and accounts:
        states = states_of(followup_repository.state_entries(session, [a.id for a in accounts]))
        on_hold = {i for i, s in states.items() if s.paused_on(today)}
        paused = {a.student_id for a in accounts if a.id in on_hold}
    dues = ledger.dues_of(session, accounts, today)
    per_student: dict[uuid.UUID, list[ledger.Dues]] = defaultdict(list)
    for a in accounts:
        if a.student_id not in paused:
            per_student[a.student_id].append(dues[a.id])
    people = students.summaries(session, ctx, set(per_student))
    named = parents.names_of(session, set(people))
    slips: list[Slip] = []
    for student_id, mine in per_student.items():
        s: StudentSummary | None = people.get(student_id)
        if s is None or years is None:
            continue
        lines, amount = _lines(mine, years, until)
        if amount <= 0:
            continue
        slips.append(
            Slip(
                group=s.class_section or "",
                name=s.display_name or "",
                class_section=s.class_section or "",
                admission_no=s.admission_no or "",
                parent=named.get(student_id, ""),
                lines=lines,
                amount=group_indian(amount),
            )
        )
    slips.sort(key=lambda x: (x.group, x.name))
    c.record(
        session,
        action="fee.due_slips.printed",
        resource_type="fee_due_slips",
        resource_id=account_id or section_id or class_id,
        summary={"slips": len(slips), "paused": len(paused), "due_by": until.isoformat()},
    )
    return templates.render_due_slips(
        school_name=tenancy.get_tenant(session).name,
        today=today,
        due_by=until,
        slips=slips,
        per_sheet=SLIPS_PER_SHEET,
        left_out=len(paused),
        pay_note=cfg.pay_note,
    )


def statement_page(session: Session, ctx: UserContext, account_id: uuid.UUID) -> str:
    """The fee statement of one account on A4 (``fee.collect`` or ``finance.read``, school-wide):
    for the parent, a bank loan, an employer or the auditor. Audit ``fee.statement.printed``."""
    c.require_on(session, ctx)
    c.require_school_wide(ctx, c.COLLECT, c.READ)
    row = ledger.load_account(session, account_id)
    account = ledger.account_out(session, ctx, row)
    today = c.today(session)
    receipts = sorted(
        repo.list_receipts(session, account_id=account_id, limit=c.settings().limits.list_max),
        key=lambda r: (r.receipt_date, r.financial_year, r.receipt_no),
    )
    refunds = [
        x for x in repo.refunds_of(session, [r.id for r in receipts]) if x.status == "processed"
    ]
    numbers = {r.id: r.receipt_number for r in receipts}
    t = account.totals
    page = templates.render_fee_statement(
        school_name=tenancy.get_tenant(session).name,
        year=tenancy.get_academic_year(session, row.academic_year_id).label,
        today=today,
        student=(
            account.display_name or "",
            account.class_section or "",
            account.admission_no or "",
            parents.names_of(session, [row.student_id]).get(row.student_id, ""),
        ),
        lines=[
            (
                line.label,
                line.head_name or ledger.LATE_FEE_NAME,
                templates.format_date(line.due_on),
                group_indian(line.charged + line.late_fee + line.adjustment),
                group_indian(line.concession),
                group_indian(line.paid),
                *([group_indian(line.refunded)] if t.refunded else []),
                group_indian(line.due + line.sponsored),
            )
            for line in account.lines
        ],
        totals=(
            group_indian(t.charged + t.late_fees + t.adjustments),
            group_indian(t.concessions),
            group_indian(t.paid),
            *([group_indian(t.refunded)] if t.refunded else []),
            group_indian(t.balance),
        ),
        returned=bool(t.refunded),
        receipts=[
            (
                templates.format_date(r.receipt_date),
                r.receipt_number,
                templates.MODE_LABELS.get(r.mode, r.mode),
                group_indian(r.amount),
                r.status == "cancelled",
            )
            for r in receipts
        ],
        refunds=[
            (
                templates.format_date(x.voucher_date),
                x.voucher_number or "",
                numbers[x.receipt_id],
                group_indian(x.amount),
            )
            for x in refunds
        ],
    )
    c.record(
        session,
        action="fee.statement.printed",
        resource_type="fee_account",
        resource_id=account_id,
        summary={"receipts": len(receipts)},
    )
    return page


__all__ = ["Slip", "slips_page", "statement_page"]
