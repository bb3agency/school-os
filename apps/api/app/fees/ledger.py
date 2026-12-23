"""Fee accounts and their dues, computed from the append-only ledger (FR-FEE-006, FR-FEE-020,
FR-FEE-021; internal: other modules use ``app.fees.service``).

A line is one (instalment, head) of an account; ``head_id`` None is the late-fee line of an
instalment. Its due is the plain sum of its ledger entries (charges and amounts owed positive,
credits negative), so the balance of an account is ``sum(amount)`` of its entries.

FM-11 (FR-FEE-206): an approved sponsorship's outstanding share of a line is "expected from the
sponsor" (``DueLine.sponsored``); ``DueLine.due`` is the family's part. Collectable, overdue,
reminders, links and the counter therefore see the family's part only; the balance is the whole.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections import defaultdict
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from functools import cached_property
from itertools import groupby
from operator import itemgetter

from sqlalchemy import Select
from sqlalchemy.orm import Session

from app.authz.context import UserContext
from app.core.errors import NotFound
from app.fees import _common as c
from app.fees import arrears_repository as arepo
from app.fees import parents, sponsor_shares
from app.fees import repository as repo
from app.fees.account_scope import AccountIds, AccountRef
from app.fees.models import FeeHead, FeePlan, FeePlanInstalment, StudentFeeAccount
from app.fees.money import ZERO
from app.fees.schemas import (
    AccountOut,
    AccountSearch,
    AccountSummary,
    AccountTotals,
    DueLine,
    StatementEntry,
    StatementOut,
)
from app.students import service as students
from app.students.schemas import SearchFilters, StudentSummary
from app.tenancy import service as tenancy

LATE_FEE_NAME = "Late fee"
CHEQUE_CHARGE_NAME = "Cheque return charge"
BOTH_NAME = "Late fee and cheque return charge"


def other_line_name(kinds: Collection[str]) -> str:
    """The name of a line without a fee head holding ``kinds`` (FR-QA5-043, FR-DDA-317)."""
    if "cheque_return_charge" not in kinds:
        return LATE_FEE_NAME
    return BOTH_NAME if "late_fee" in kinds else CHEQUE_CHARGE_NAME


@dataclass
class Bucket:
    instalment_no: int
    head_id: uuid.UUID | None
    charged: Decimal = ZERO
    concession: Decimal = ZERO  # negative
    late_fee: Decimal = ZERO
    adjustment: Decimal = ZERO
    payment: Decimal = ZERO  # negative
    reversal: Decimal = ZERO
    refund: Decimal = ZERO
    # FM-02: the part of ``charged`` posted by add-on assignments (FR-FEE-087). A plan and an
    # add-on may charge the same line; plan versions compare only ``plan_charged``.
    addon: Decimal = ZERO
    # The part of ``adjustment`` that new plan versions changed (FR-FEE-004).
    revised: Decimal = ZERO

    @property
    def asked(self) -> Decimal:
        """What is charged for the line today: the charges and what new plan versions changed
        (FR-DDA-214). Concessions and sponsorships are worked out on this."""
        return self.charged + self.revised

    @property
    def plan_charged(self) -> Decimal:
        return self.charged - self.addon

    @property
    def due(self) -> Decimal:
        return (
            self.charged
            + self.concession
            + self.late_fee
            + self.adjustment
            + self.payment
            + self.reversal
            + self.refund
        )

    @property
    def paid(self) -> Decimal:
        return -self.payment - self.reversal

    @property
    def charge_name(self) -> str | None:
        """What the line without a fee head is when it is more than a late fee: the bank's charge
        of a returned cheque stands on it as an adjustment above zero (FR-FIT-045, FR-QA5-043)."""
        if self.head_id is not None or self.adjustment <= 0:
            return None
        return BOTH_NAME if self.late_fee > 0 else CHEQUE_CHARGE_NAME

    def add(
        self, kind: str, amount: Decimal, *, addon: bool = False, revision: bool = False
    ) -> None:
        if addon:
            self.addon += amount
        if revision:
            self.revised += amount
        attr = {
            "charge": "charged",
            "concession": "concession",
            "late_fee": "late_fee",
            "adjustment": "adjustment",
            "payment": "payment",
            "payment_reversal": "reversal",
            "refund": "refund",
        }[kind]
        setattr(self, attr, getattr(self, attr) + amount)


@dataclass
class Dues:
    """Every line of one account, ordered for allocation (oldest due first; within an
    instalment the plan's head order, the late fee last)."""

    account: StudentFeeAccount
    plan: FeePlan
    lines: list[tuple[Bucket, DueLine]] = field(default_factory=list)
    # FM-11: per line, each approved sponsorship's outstanding share (FR-FEE-206).
    sponsor_parts: dict[sponsor_shares.Key, dict[uuid.UUID, Decimal]] = field(default_factory=dict)

    def line(self, instalment_no: int, head_id: uuid.UUID | None) -> tuple[Bucket, DueLine] | None:
        for bucket, out in self.lines:
            if bucket.instalment_no == instalment_no and bucket.head_id == head_id:
                return bucket, out
        return None

    # The aggregates below are computed once per account on first read (NFR-PERF-022,
    # FR-FEE-276): ``lines`` is set once by ``_describe`` and never changed afterwards, and the
    # dues list reads ``overdue`` several times for each of thousands of accounts.

    @cached_property
    def balance(self) -> Decimal:
        return sum((b.due for b, _ in self.lines), ZERO)

    @cached_property
    def sponsored(self) -> Decimal:
        """What sponsors still owe on this account (FM-11; not the family's)."""
        return sum((o.sponsored for _, o in self.lines), ZERO)

    @cached_property
    def collectable(self) -> Decimal:
        return sum((o.due for _, o in self.lines if o.collectable and o.due > 0), ZERO)

    @cached_property
    def overdue(self) -> Decimal:
        """Overdue amounts SchoolOS collects (taxable heads are invoiced in Tally, FR-FEE-023)."""
        return sum((o.due for _, o in self.lines if o.overdue and o.collectable), ZERO)

    @cached_property
    def oldest_due_on(self) -> dt.date | None:
        dates = [
            o.due_on for _, o in self.lines if o.overdue and o.collectable and o.due_on is not None
        ]
        return min(dates) if dates else None

    def totals(self) -> AccountTotals:
        def s(attr: str) -> Decimal:
            return sum((getattr(b, attr) for b, _ in self.lines), ZERO)

        return AccountTotals(
            charged=s("charged"),
            concessions=-s("concession"),
            late_fees=s("late_fee"),
            adjustments=s("adjustment"),
            paid=s("paid"),
            refunded=s("refund"),
            balance=self.balance,
            overdue=self.overdue,
            collectable=self.collectable,
            sponsored=self.sponsored,
        )


@dataclass(frozen=True)
class Context:
    """Heads, plans and instalments needed to describe accounts (one load per request)."""

    heads: dict[uuid.UUID, FeeHead]
    plans: dict[uuid.UUID, FeePlan]
    instalments: dict[uuid.UUID, dict[int, FeePlanInstalment]]
    head_order: dict[uuid.UUID, dict[uuid.UUID, int]]

    @classmethod
    def load(cls, session: Session, plan_ids: Collection[uuid.UUID]) -> Context:
        plans = repo.plans_by_id(session, plan_ids)
        # Earlier versions label instalments that later ones dropped.
        extra = {p.previous_plan_id for p in plans.values() if p.previous_plan_id}
        plans.update(repo.plans_by_id(session, extra - set(plans)))
        instalments: dict[uuid.UUID, dict[int, FeePlanInstalment]] = defaultdict(dict)
        for row in repo.plan_instalments(session, list(plans)):
            instalments[row.plan_id][row.instalment_no] = row
        order: dict[uuid.UUID, dict[uuid.UUID, int]] = defaultdict(dict)
        for line in repo.plan_lines(session, list(plans)):
            order[line.plan_id][line.head_id] = line.sort_order
        return cls(
            heads=repo.heads_by_id(session),
            plans=plans,
            instalments=dict(instalments),
            head_order=dict(order),
        )

    def instalment(self, plan: FeePlan, no: int) -> FeePlanInstalment | None:
        found = self.instalments.get(plan.id, {}).get(no)
        if found is None and plan.previous_plan_id is not None:
            previous = self.plans.get(plan.previous_plan_id)
            if previous is not None:
                return self.instalment(previous, no)
        return found


def _describe(
    ctx: Context,
    account: StudentFeeAccount,
    buckets: Iterable[Bucket],
    today: dt.date,
    claims: dict[sponsor_shares.Key, list[sponsor_shares.Claim]] | None = None,
) -> Dues:
    plan = ctx.plans[account.plan_id]
    order = ctx.head_order.get(plan.id, {})
    out = Dues(account=account, plan=plan)
    rows: list[tuple[tuple[object, ...], Bucket, DueLine]] = []
    for b in buckets:
        sponsored = ZERO
        if claims and (b.instalment_no, b.head_id) in claims:
            parts = sponsor_shares.split_line(claims[(b.instalment_no, b.head_id)], b.due)
            out.sponsor_parts[(b.instalment_no, b.head_id)] = parts
            sponsored = sum(parts.values(), ZERO)
        family = b.due - sponsored
        inst = ctx.instalment(plan, b.instalment_no)
        head = ctx.heads.get(b.head_id) if b.head_id else None
        due_on = inst.due_on if inst else None
        collectable = head is None or head.gst_exempt
        line = DueLine(
            instalment_no=b.instalment_no,
            label=inst.label if inst else f"Instalment {b.instalment_no}",
            due_on=due_on,
            head_id=b.head_id,
            head_code=head.code if head else None,
            head_name=head.name if head else b.charge_name,
            collectable=collectable,
            charged=b.charged,
            concession=-b.concession,
            late_fee=b.late_fee,
            adjustment=b.adjustment,
            paid=b.paid,
            due=family,
            overdue=family > 0 and due_on is not None and due_on < today,
            sponsored=sponsored,
            refunded=b.refund,
        )
        key = (
            due_on or dt.date.max,
            b.instalment_no,
            1 if b.head_id is None else 0,
            order.get(b.head_id, 10_000) if b.head_id else 0,
            head.code if head else "",
        )
        rows.append((key, b, line))
    rows.sort(key=lambda r: r[0])
    out.lines = [(b, line) for _, b, line in rows]
    return out


def buckets_by_account(
    session: Session, account_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, list[Bucket]]:
    grouped: dict[uuid.UUID, dict[tuple[int, uuid.UUID | None], Bucket]] = defaultdict(dict)
    for row in repo.bucket_sums(session, account_ids):
        key = (row.instalment_no, row.head_id)
        bucket = grouped[row.account_id].get(key)
        if bucket is None:
            bucket = grouped[row.account_id][key] = Bucket(row.instalment_no, row.head_id)
        bucket.add(row.entry_kind, row.amount, addon=row.addon, revision=row.revision)
    return {aid: list(per.values()) for aid, per in grouped.items()}


def dues_of(
    session: Session, accounts: Sequence[StudentFeeAccount], today: dt.date
) -> dict[uuid.UUID, Dues]:
    if not accounts:
        return {}
    ctx = Context.load(session, {a.plan_id for a in accounts})
    buckets = buckets_by_account(session, [a.id for a in accounts])
    claims = sponsor_shares.claims_by_account(session, [a.id for a in accounts])
    return {
        a.id: _describe(ctx, a, buckets.get(a.id, []), today, claims.get(a.id)) for a in accounts
    }


@dataclass(frozen=True, slots=True)
class DuesFigures:
    """The figures of one account that the dues list shows, without its lines (NFR-PERF-022,
    FR-FEE-276): the same values as :class:`Dues` ``balance``, ``sponsored``, ``overdue`` and
    ``oldest_due_on``."""

    balance: Decimal
    sponsored: Decimal
    overdue: Decimal
    oldest_due_on: dt.date | None


def _figures(
    plan: FeePlan,
    ctx: Context,
    lines: Iterable[tuple[int, uuid.UUID | None, Decimal]],
    today: dt.date,
    claims: dict[sponsor_shares.Key, list[sponsor_shares.Claim]] | None,
) -> DuesFigures:
    """:func:`_describe`'s totals in one pass over ``(instalment, head, due)``, building no
    lines: a line is overdue when the family's part is above zero and its instalment was due
    before ``today``; it counts when SchoolOS collects its head (FR-FEE-023)."""
    balance = sponsored = overdue = ZERO
    oldest: dt.date | None = None
    for instalment_no, head_id, due in lines:
        balance += due
        part = ZERO
        if claims and (instalment_no, head_id) in claims:
            parts = sponsor_shares.split_line(claims[(instalment_no, head_id)], due)
            part = sum(parts.values(), ZERO)
            sponsored += part
        family = due - part
        if family <= 0:
            continue
        inst = ctx.instalment(plan, instalment_no)
        due_on = inst.due_on if inst else None
        if due_on is None or due_on >= today:
            continue
        head = ctx.heads.get(head_id) if head_id else None
        if head is not None and not head.gst_exempt:
            continue
        overdue += family
        if oldest is None or due_on < oldest:
            oldest = due_on
    return DuesFigures(balance=balance, sponsored=sponsored, overdue=overdue, oldest_due_on=oldest)


_NO_FIGURES = DuesFigures(balance=ZERO, sponsored=ZERO, overdue=ZERO, oldest_due_on=None)


def figures_of(
    session: Session,
    accounts: Sequence[AccountRef],
    today: dt.date,
    *,
    selected_by: Select[uuid.UUID] | None = None,
) -> dict[uuid.UUID, DuesFigures]:
    """:func:`dues_of` reduced to the figures of each account (the dues list of the whole
    school: thousands of accounts whose lines nobody reads; NFR-PERF-022, FR-FEE-276). The
    ledger is summed per line in SQL and streamed account by account, so no bucket or line
    objects are built. ``selected_by``: the SELECT of ids that chose ``accounts`` (it may cover
    more, never fewer); the ledger and sponsorship reads then take it as a subquery instead of
    thousands of ids (FR-FEE-277), and accounts it covers beyond ``accounts`` are skipped."""
    if not accounts:
        return {}
    ctx = Context.load(session, {a.plan_id for a in accounts})
    plans = {a.id: ctx.plans[a.plan_id] for a in accounts}
    ids: AccountIds = selected_by if selected_by is not None else list(plans)
    claims = sponsor_shares.claims_by_account(session, ids)
    out: dict[uuid.UUID, DuesFigures] = {}
    for account_id, rows in groupby(repo.line_dues(session, ids), key=itemgetter(0)):
        plan = plans.get(account_id)
        if plan is None:
            continue
        lines = ((r[1], r[2], r[3]) for r in rows)
        out[account_id] = _figures(plan, ctx, lines, today, claims.get(account_id))
    return {a.id: out.get(a.id, _NO_FIGURES) for a in accounts}


def dues_for(session: Session, account: StudentFeeAccount, today: dt.date) -> Dues:
    return dues_of(session, [account], today)[account.id]


# --- reads ---------------------------------------------------------------------------------------


def load_account(
    session: Session, account_id: uuid.UUID, *, lock: bool = False
) -> StudentFeeAccount:
    row = repo.get_account(session, account_id, lock=lock)
    if row is None:
        raise NotFound("Fee account not found")
    return row


def _summary_of(
    ctx: UserContext, session: Session, student_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, StudentSummary]:
    return students.summaries(session, ctx, student_ids)


def account_out(session: Session, ctx: UserContext, account: StudentFeeAccount) -> AccountOut:
    today = c.today(session)
    dues = dues_for(session, account, today)
    student = _summary_of(ctx, session, [account.student_id]).get(account.student_id)
    return AccountOut(
        id=account.id,
        student_id=account.student_id,
        display_name=student.display_name if student else None,
        admission_no=student.admission_no if student else None,
        class_section=student.class_section if student else None,
        academic_year_id=account.academic_year_id,
        plan_id=account.plan_id,
        plan_name=dues.plan.name,
        category_code=account.category_code,
        status="closed" if account.status == "closed" else "open",
        lines=[line for _, line in dues.lines],
        totals=dues.totals(),
        pending_requests=repo.count_pending_for_account(session, account.id),
        version=account.version,
    )


def get_account(session: Session, ctx: UserContext, account_id: uuid.UUID) -> AccountOut:
    """Dues per instalment and head with late fees and the balance (FR-FEE-021; ``fee.collect``
    or ``finance.read``, school-wide)."""
    c.require_on(session, ctx)
    c.require_school_wide(ctx, c.COLLECT, c.READ)
    return account_out(session, ctx, load_account(session, account_id))


def _late_fee_day(key: str | None) -> dt.date | None:
    """The overdue day of a per-day late fee, from its key ``day:<instalment>:<YYYYMMDD>``."""
    if key is None or not key.startswith("day:"):
        return None
    return dt.date.fromisoformat(key.rsplit(":", 1)[1])


def statement(session: Session, ctx: UserContext, account_id: uuid.UUID) -> StatementOut:
    """Every ledger entry with the running balance (FR-FEE-021)."""
    c.require_on(session, ctx)
    c.require_school_wide(ctx, c.COLLECT, c.READ)
    account = load_account(session, account_id)
    heads = repo.heads_by_id(session)
    entries = repo.entries_of(session, account.id)
    numbers = {
        r.id: r.receipt_number
        for r in repo.receipts_by_id(session, c.unique_ids(e.receipt_id for e in entries)).values()
    }
    reasons = arepo.adjustment_reasons(session, c.unique_ids(e.adjustment_id for e in entries))
    running = ZERO
    out: list[StatementEntry] = []
    for e in entries:
        running += e.amount
        source = e.concession_id or e.adjustment_id or e.cancellation_id or e.refund_id
        head = heads.get(e.head_id) if e.head_id else None
        out.append(
            StatementEntry(
                id=e.id,
                entry_date=e.entry_date,
                entry_kind=e.entry_kind,
                instalment_no=e.instalment_no,
                head_code=head.code if head else None,
                amount=e.amount,
                balance=running,
                receipt_id=e.receipt_id,
                receipt_number=numbers.get(e.receipt_id) if e.receipt_id else None,
                source_id=source,
                reason_code=reasons.get(e.adjustment_id) if e.adjustment_id else None,
                late_fee_for=_late_fee_day(e.late_fee_key),
            )
        )
    return StatementOut(account_id=account.id, entries=out, balance=running)


def search_accounts(
    session: Session, ctx: UserContext, data: AccountSearch
) -> list[AccountSummary]:
    """Counter search (FR-FEE-010 AC1; ``fee.collect`` or ``finance.read``): students by part of
    a name or the admission number through ``students.search`` (ranked), then their fee account
    of the year (current unless given). A student typed for who has no account of the current
    year but still owes an earlier one (left, completed, or the new year's plan is not applied
    yet) comes with the oldest account that owes (FR-FYR-005); others without an account are left
    out."""
    c.require_on(session, ctx)
    c.require_school_wide(ctx, c.COLLECT, c.READ)
    year_id = data.academic_year_id
    if year_id is None:
        current = tenancy.get_current_academic_year(session)
        if current is None:
            return []
        year_id = current.id
    limit = c.settings().limits.counter_matches if data.query else c.settings().limits.list_max
    page = students.search(
        session,
        ctx,
        SearchFilters(
            query=data.query or None,
            section_id=data.section_id,
            class_id=data.class_id,
            academic_year_id=data.academic_year_id,
        ),
        limit=limit * 3 if data.query else limit,
    )
    found = {s.id: s for s in page.data}
    accounts = repo.accounts_for_year(session, year_id, list(found))
    today = c.today(session)
    dues = dues_of(session, accounts, today)
    earlier = _earlier_years_due(session, year_id, {a.student_id for a in accounts})
    labels: dict[uuid.UUID, str] = {}
    if data.query and data.academic_year_id is None:
        missing = set(found) - {a.student_id for a in accounts}
        older, labels = _oldest_owing(session, year_id, missing, today)
        accounts += [d.account for d in older]
        dues.update({d.account.id: d for d in older})
        earlier.update(_earlier_years_due(session, year_id, {d.account.student_id for d in older}))
    rank = {sid: i for i, sid in enumerate(found)}
    named = parents.names_of(session, {a.student_id for a in accounts}) if data.query else {}
    out: list[AccountSummary] = []
    more = page.next_cursor is not None
    for account in sorted(accounts, key=lambda a: rank.get(a.student_id, 0)):
        d = dues[account.id]
        if data.has_dues is not None and (d.balance > 0) != data.has_dues:
            continue
        if len(out) >= limit:
            more = True
            break
        s = found[account.student_id]
        out.append(
            AccountSummary(
                account_id=account.id,
                student_id=account.student_id,
                display_name=s.display_name,
                admission_no=s.admission_no,
                class_section=s.class_section,
                academic_year_id=account.academic_year_id,
                balance=d.balance,
                overdue=d.overdue,
                status="closed" if account.status == "closed" else "open",
                earlier_years_due=earlier.get(account.student_id, ZERO),
                parent_name=named.get(account.student_id),
                earlier_year=account.id in labels,
                academic_year_label=labels.get(account.id),
            )
        )
    # FR-DDA-352: a short list with no word of it reads as "these are all the Sai Kumars".
    if more:
        out = [row.model_copy(update={"more_matches": True}) for row in out]
    return out


def _oldest_owing(
    session: Session, year_id: uuid.UUID, student_ids: Collection[uuid.UUID], today: dt.date
) -> tuple[list[Dues], dict[uuid.UUID, str]]:
    """Per student, the open account of the oldest year before ``year_id`` with something left to
    collect, and the label of its year by account id."""
    years = tenancy.list_academic_years(session)
    start = next((y.starts_on for y in years if y.id == year_id), None)
    if start is None or not student_ids:
        return [], {}
    before = {y.id: y for y in years if y.starts_on < start}
    accounts = arepo.accounts_in_years(
        session, list(before), current_year_id=None, student_ids=student_ids
    )
    accounts.sort(key=lambda a: before[a.academic_year_id].starts_on)
    dues = dues_of(session, accounts, today)
    picked: dict[uuid.UUID, Dues] = {}
    for a in accounts:
        if dues[a.id].collectable > 0:
            picked.setdefault(a.student_id, dues[a.id])
    return (
        list(picked.values()),
        {d.account.id: before[d.account.academic_year_id].label for d in picked.values()},
    )


def _earlier_years_due(
    session: Session, year_id: uuid.UUID, student_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, Decimal]:
    """What each student's open accounts of years before ``year_id`` still owe (collectable;
    FM-01, FR-FEE-036): the counter shows it as "Earlier years" first."""
    years = tenancy.list_academic_years(session)
    start = next((y.starts_on for y in years if y.id == year_id), None)
    if start is None or not student_ids:
        return {}
    earlier = [y.id for y in years if y.starts_on < start]
    accounts = arepo.accounts_in_years(
        session, earlier, current_year_id=None, student_ids=student_ids
    )
    out: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    for d in dues_of(session, accounts, c.today(session)).values():
        out[d.account.student_id] += d.collectable
    return dict(out)


def accounts_of_student(
    session: Session, ctx: UserContext, student_id: uuid.UUID
) -> list[AccountSummary]:
    """Every fee account of one student, newest year first (the student page's fee card)."""
    c.require_on(session, ctx)
    c.require_school_wide(ctx, c.COLLECT, c.READ)
    student = _summary_of(ctx, session, [student_id]).get(student_id)
    if student is None:
        raise NotFound("Student not found")
    accounts = repo.accounts_of_students(session, [student_id])
    dues = dues_of(session, accounts, c.today(session))
    years = {y.id: y.starts_on for y in tenancy.list_academic_years(session)}
    accounts.sort(key=lambda a: years.get(a.academic_year_id, dt.date.min), reverse=True)
    return [
        AccountSummary(
            account_id=a.id,
            student_id=a.student_id,
            display_name=student.display_name,
            admission_no=student.admission_no,
            class_section=student.class_section,
            academic_year_id=a.academic_year_id,
            balance=dues[a.id].balance,
            overdue=dues[a.id].overdue,
            status="closed" if a.status == "closed" else "open",
        )
        for a in accounts
    ]


__all__ = [
    "Bucket",
    "Context",
    "Dues",
    "DuesFigures",
    "account_out",
    "accounts_of_student",
    "buckets_by_account",
    "dues_for",
    "dues_of",
    "figures_of",
    "get_account",
    "load_account",
    "search_accounts",
    "statement",
]
