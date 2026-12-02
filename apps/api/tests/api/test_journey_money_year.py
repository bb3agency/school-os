"""Journey: the money of one whole school year and the first month of the next (wave Y1-2;
docs/03 §3.111; FR-FYR-001..008, FR-FYR-010).

The accountant and the owner of one synthetic school of 120 students, over HTTP, with the clock
of the fee module moved through the year:

- June: three class plans applied, the first term paid in cash, by cheque, UPI and transfer;
- July: a cheque bounces, a day that was forgotten is closed later, late fees begin;
- August to October: a hardship concession, a sponsor, a child who leaves with dues, a child who
  leaves having paid the whole year (refund), a fee plan lowered after receipts exist;
- November to March: part payments, a waiver, receipts cancelled the same day and a month later,
  the second and third term, the financial year end (31 March) inside the academic year;
- April to June: arrears paid in the new financial year, promotion, the new year's plans, and
  last year's dues paid at the counter by promoted, detained and left children.

**At every month end every screen, report and export that shows the same amount is compared**
(:meth:`Books.month_end`): the day books, the collection report in all its parts, the registers,
the weekly brief's figures, the Tally feed, the ledger, the account statements, the DCB report,
the dues list, its CSV, the ageing and the "left with dues" report, and an independent count kept
here from what was typed. They agree to the paisa; where two figures differ by design the
difference is computed and checked too.

Synthetic data only (invariant 11). The years are in the past and fixed, so the journey is the
same on every day it is run.
"""

from __future__ import annotations

import csv
import datetime as dt
import importlib.util
import io
import sys
import uuid
import zipfile
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from openpyxl import load_workbook
from sqlalchemy import Engine, text

from app.brief import service as brief
from app.core import ratelimit
from app.core.db import tenant_session
from app.fees import late_fees, ledger
from app.fees import service as fees
from app.tenancy import service as tenancy
from app.tenancy.schemas import AcademicYearCreate, ClassCreate, SectionCreate

pytestmark = pytest.mark.db

D = Decimal
ZERO = D("0.00")
IST = ZoneInfo("Asia/Kolkata")
TESTS = Path(__file__).resolve().parents[1]
FEES = "/api/v1/fees"
REASON = "Synthetic reason for the year of money"


def _load(name: str, path: Path) -> ModuleType:
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


F = _load("sos_test_fees_support", TESTS / "fees" / "support.py")
W = F.W
SW = F.SW
U = _load("sos_test_fees_upi_support", TESTS / "fees" / "upi_support.py")

Y1 = (dt.date(2025, 6, 12), dt.date(2026, 4, 23))
Y2 = (dt.date(2026, 6, 12), dt.date(2027, 4, 23))
DUE1 = (dt.date(2025, 6, 30), dt.date(2025, 10, 10), dt.date(2026, 1, 12))
DUE2 = (dt.date(2026, 6, 30), dt.date(2026, 10, 12), dt.date(2027, 1, 11))
SIZE = {"VIII": 50, "IX": 20, "X": 50}


def _dmy(iso: str) -> str:
    return dt.date.fromisoformat(iso).strftime("%d/%m/%Y")


class Clock:
    """The school's wall clock: 11:00 IST of the day the journey has reached."""

    def __init__(self, day: dt.date) -> None:
        self.day = day

    def now(self, _session: Any = None) -> dt.datetime:
        return dt.datetime.combine(self.day, dt.time(11, 0), tzinfo=IST)

    def today(self) -> dt.date:
        return self.day


@dataclass
class Pupil:
    name: str
    student: uuid.UUID
    klass: str
    account: str = ""  # the account of the first year
    account2: str = ""


@dataclass
class Books:
    """The school, its people, and what was really typed: the independent count."""

    api: Any
    admin: Engine
    school: Any
    clock: Clock
    pupils: list[Pupil] = field(default_factory=list)
    heads: dict[str, str] = field(default_factory=dict)
    plans: dict[tuple[str, str], str] = field(default_factory=dict)
    # (day, mode, kind) -> amount; kind: receipt, cancellation, refund
    cash: dict[tuple[dt.date, str, str], Decimal] = field(
        default_factory=lambda: defaultdict(lambda: ZERO)
    )
    owed: dict[str, Decimal] = field(default_factory=lambda: defaultdict(lambda: ZERO))
    touched: set[dt.date] = field(default_factory=set)
    closed: set[dt.date] = field(default_factory=set)
    numbers: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))
    cheques: int = 100000
    utr: int = 500000000000

    # --- calls ---------------------------------------------------------------------------------

    def call(
        self, role: str, method: str, path: str, *, ok: tuple[int, ...] = (200, 201), **kw: Any
    ) -> Any:
        if method != "GET":
            kw.setdefault("headers", {}).setdefault("Idempotency-Key", uuid.uuid4().hex)
        res = self.api.call(self.school.people[role], method, path, **kw)
        assert res.status_code in ok, f"{method} {path}: {res.status_code} {res.text[:600]}"
        if "application/json" in res.headers.get("content-type", "") or "problem" in (
            res.headers.get("content-type", "")
        ):
            return res.json()
        return res

    def get(self, path: str, role: str = "owner", **params: Any) -> Any:
        return self.call(role, "GET", path, params=params)

    # --- what people do ------------------------------------------------------------------------

    def pay(self, account: str, amount: str | Decimal, mode: str = "cash", **extra: Any) -> Any:
        body: dict[str, Any] = {"account_id": account, "amount": str(amount), "mode": mode}
        if mode == "cheque":
            self.cheques += 1
            body["mode_details"] = {
                "cheque_number": str(self.cheques),
                "bank_name": "Synthetic Co-operative Bank",
                "cheque_date": self.clock.day.isoformat(),
            }
        elif mode == "upi_qr":
            self.utr += 1
            body["utr"] = str(self.utr)
        elif mode == "bank_transfer":
            self.utr += 1
            body["mode_details"] = {"reference": f"SYNT{self.utr}"}
        body.update(extra)
        out = self.call("office_staff", "POST", f"{FEES}/receipts", json=body)
        assert out["receipt_date"] == self.clock.day.isoformat()
        self.took(account, D(out["amount"]), mode, "receipt")
        self.numbers[out["financial_year"]].append(out["receipt_number"])
        return out

    def took(self, account: str, amount: Decimal, mode: str, kind: str) -> None:
        self.cash[(self.clock.day, mode, kind)] += amount
        self.owed[account] += -amount if kind == "receipt" else amount
        self.touched.add(self.clock.day)

    def approve(self, what: str, row_id: str) -> Any:
        return self.call("principal", "POST", f"{FEES}/{what}/{row_id}/approve", json={})

    def cancel(self, receipt: Any, code: str) -> None:
        row = self.call(
            "accountant",
            "POST",
            f"{FEES}/receipts/{receipt['id']}/cancellation",
            json={"reason_code": code, "reason": REASON},
        )
        self.approve("cancellations", row["id"])
        self.took(receipt["account_id"], D(receipt["amount"]), receipt["mode"], "cancellation")

    def refund(self, receipt: Any, amount: str, mode: str = "bank_transfer") -> Any:
        details = {"cheque_number": "900001"} if mode == "cheque" else {}
        row = self.call(
            "accountant",
            "POST",
            f"{FEES}/receipts/{receipt['id']}/refunds",
            json={"amount": amount, "mode": mode, "mode_details": details, "reason": REASON},
        )
        out = self.approve("refunds", row["id"])
        self.took(receipt["account_id"], D(amount), mode, "refund")
        return out

    def adjust(self, account: str, no: int, head: str | None, amount: str, code: str) -> None:
        row = self.call(
            "accountant",
            "POST",
            f"{FEES}/accounts/{account}/adjustments",
            json={
                "instalment_no": no,
                "head_id": self.heads[head] if head else None,
                "amount": amount,
                "reason_code": code,
                "reason": REASON,
            },
        )
        self.approve("adjustments", row["id"])
        self.owed[account] += D(amount)

    def account(self, account: str) -> Any:
        return self.get(f"{FEES}/accounts/{account}", role="accountant")

    def close(self, day: dt.date) -> Any:
        out = self.call("accountant", "POST", f"{FEES}/day-closes", json={"date": day.isoformat()})
        self.closed.add(day)
        return out

    def close_all(self, *, but: set[dt.date] | None = None) -> None:
        """Every day with money on it, as the accountant does each evening."""
        for d in sorted(self.touched - self.closed - (but or set())):
            self.close(d)

    def positions(self) -> dict[str, Any]:
        """The totals of every account page, read in one go."""
        accounts = [uuid.UUID(a) for p in self.pupils for a in (p.account, p.account2) if a]
        with tenant_session(self.school.tenant_id) as s:
            rows = [ledger.load_account(s, a) for a in accounts]
            dues = ledger.dues_of(s, rows, self.clock.day)
            return {str(k): d.totals() for k, d in dues.items()}

    def groups(self) -> dict[str, list[Pupil]]:
        return {k: [p for p in self.pupils if p.klass == k] for k in TERMS}

    def night(self) -> int:
        """The nightly late-fee job (beat ``fees.post_late_fees``), dated the clock's day."""
        with tenant_session(self.school.tenant_id) as s:
            posted = late_fees.post_for_school(s)["posted"]
        for account, amount in self._late(self.clock.day).items():
            self.owed[account] += amount
        return posted

    def _late(self, day: dt.date) -> dict[str, Decimal]:
        with self.admin.connect() as c:
            rows = c.execute(
                text(
                    "SELECT account_id, sum(amount) FROM fin.ledger_entries WHERE tenant_id = :t "
                    "AND entry_kind = 'late_fee' AND entry_date = :d GROUP BY 1"
                ),
                {"t": self.school.tenant_id, "d": day},
            ).all()
        return {str(r[0]): D(r[1]) for r in rows}

    def stamp(self) -> None:
        """Late fees read "on this plan since" from the account's ``updated_at``, which the
        database writes with its own clock: move it to the journey's day."""
        with self.admin.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(
                text(
                    "UPDATE fin.student_fee_accounts SET updated_at = :n "
                    "WHERE tenant_id = :t AND updated_at > now() - interval '1 hour'"
                ),
                {"t": self.school.tenant_id, "n": self.clock.now()},
            )

    # --- the comparison ------------------------------------------------------------------------

    def _sum(self, first: dt.date, last: dt.date, kind: str, mode: str | None = None) -> Decimal:
        return sum(
            (
                v
                for (d, m, k), v in self.cash.items()
                if first <= d <= last and k == kind and mode in (None, m)
            ),
            ZERO,
        )

    def typed(self, first: dt.date, last: dt.date, mode: str | None = None) -> Decimal:
        return self._sum(first, last, "receipt", mode)

    def net(self, first: dt.date, last: dt.date) -> Decimal:
        return self.typed(first, last) - sum(
            (self._sum(first, last, k) for k in ("cancellation", "refund")), ZERO
        )

    def month_end(self, year: str = "year1") -> None:
        """Everything that shows money, on the last day of the month (or the clock's day)."""
        store = ratelimit.get_rate_limiter().store
        assert isinstance(store, ratelimit.InMemoryRateLimitStore)
        store.reset()  # the month is over: every download budget is full again
        last = self.clock.day
        first = last.replace(day=1)
        self.cash_agrees(first, last)
        self.dues_agree(year)

    def cash_agrees(self, first: dt.date, last: dt.date) -> None:  # noqa: PLR0915
        typed = {k: self._sum(first, last, k) for k in ("receipt", "cancellation", "refund")}
        net = typed["receipt"] - typed["cancellation"] - typed["refund"]
        span = {"from": first.isoformat(), "to": last.isoformat()}
        period = self.get(f"{FEES}/reports/collections", **span)
        assert D(period["receipts_total"]) == typed["receipt"]
        assert D(period["cancelled_total"]) == typed["cancellation"]
        assert D(period["refunded_total"]) == typed["refund"]
        assert D(period["net_total"]) == net
        # its own parts
        for part, gross in (("by_day", "gross"), ("by_mode", "gross"), ("by_head", "collected")):
            assert sum((D(x[gross]) for x in period[part]), ZERO) == typed["receipt"], part
            assert sum((D(x["cancelled"]) for x in period[part]), ZERO) == typed["cancellation"]
            assert sum((D(x["refunded"]) for x in period[part]), ZERO) == typed["refund"], part
            assert sum((D(x["net"]) for x in period[part]), ZERO) == net, part
        assert sum((D(x["gross"]) for x in period["by_collector"]), ZERO) == typed["receipt"]
        for x in period["by_mode"]:
            for kind, key in (
                ("receipt", "gross"),
                ("cancellation", "cancelled"),
                ("refund", "refunded"),
            ):
                assert D(x[key]) == self._sum(first, last, kind, x["mode"]), x
        # the downloads
        for part in ("receipts", "heads", "days", "modes", "collectors"):
            res = self.get(
                f"{FEES}/reports/collections/download", role="accountant", part=part, **span
            )
            rows = list(csv.DictReader(io.StringIO(res.content.decode("utf-8-sig"))))
            if part == "receipts":
                assert sum((D(r["amount"]) for r in rows), ZERO) == net
            elif part == "collectors":
                assert sum((D(r["gross"]) for r in rows), ZERO) == typed["receipt"]
            else:
                assert sum((D(r["net"]) for r in rows), ZERO) == net
        # the day books, one by one, and their CSV
        days = sorted(d for d in self.touched if first <= d <= last)
        day_net = ZERO
        for n, day in enumerate(days):
            book = self.get(f"{FEES}/reports/daily", date=day.isoformat())
            day_net += D(book["net_total"])
            by_day = next(x for x in period["by_day"] if x["date"] == day.isoformat())
            assert D(book["net_total"]) == D(by_day["net"])
            assert D(book["receipts_total"]) == D(by_day["gross"])
            assert (book["closed"] is not None) == (day in self.closed)
            if book["closed"]:
                assert D(book["closed"]["receipt_total"]) == D(book["receipts_total"])
            if n % 4:
                continue
            res = self.get(f"{FEES}/reports/daily.csv", role="accountant", date=day.isoformat())
            rows = list(csv.DictReader(io.StringIO(res.text)))
            assert sum((D(r["amount"]) for r in rows), ZERO) == D(book["net_total"])
        assert day_net == net
        # registers, the weekly brief's figure, the Tally file, the ledger
        regs = self.get(f"{FEES}/reports/registers", **span)
        assert D(regs["cancelled_total"]) == typed["cancellation"]
        assert D(regs["refunded_total"]) == typed["refund"]
        with tenant_session(self.school.tenant_id) as s:
            assert fees.collected_between(s, first, last)[2] == net
            feed = fees.tally_feed_for(s, first, last, demand=True)
        signs = {"receipt": 1, "cancellation": -1, "refund": -1}
        assert sum((signs[v.kind] * v.amount for v in feed.cash), ZERO) == net
        assert set(feed.open_days) == {d for d in days if d not in self.closed}
        ledger = self._ledger(first, last)
        moved = ledger["payment"] + ledger["payment_reversal"] + ledger["refund"]
        assert -moved == net
        demand: dict[str, Decimal] = defaultdict(lambda: ZERO)
        for x in feed.demand:
            demand[x.kind] += x.amount
        for kind in ("charge", "late_fee", "concession", "adjustment"):
            assert demand[kind] == ledger[kind], kind
        assert D(regs["concessions_total"]) == -ledger["concession"]
        assert (
            sum((D(x["total"]) for x in regs["adjustments_by_reason"]), ZERO)
            == ledger["adjustment"]
        )

    def _ledger(self, first: dt.date, last: dt.date) -> dict[str, Decimal]:
        with self.admin.connect() as c:
            rows = c.execute(
                text(
                    "SELECT entry_kind, sum(amount) FROM fin.ledger_entries WHERE tenant_id = :t "
                    "AND entry_date BETWEEN :a AND :b GROUP BY 1"
                ),
                {"t": self.school.tenant_id, "a": first, "b": last},
            ).all()
        out: dict[str, Decimal] = defaultdict(lambda: ZERO)
        out.update({str(r[0]): D(r[1]) for r in rows})
        return out

    def dues_agree(self, year: str) -> None:  # noqa: PLR0915
        """What is owed, everywhere it is shown, against the count kept here."""
        today = self.clock.day
        accounts = [a for p in self.pupils for a in (p.account, p.account2) if a]
        year_of = {p.account: "year1" for p in self.pupils if p.account}
        year_of.update({p.account2: "year2" for p in self.pupils if p.account2})
        with tenant_session(self.school.tenant_id) as s:
            on_day = fees.balances_as_of(s, today)
        # What the account page shows of every account, read in one go; a sample over HTTP.
        with tenant_session(self.school.tenant_id) as s:
            rows = [ledger.load_account(s, uuid.UUID(a)) for a in accounts]
            totals = {str(k): d.totals() for k, d in ledger.dues_of(s, rows, today).items()}
        lines_in_credit: dict[str, Decimal] = {}
        with tenant_session(self.school.tenant_id) as s:
            for k, d in ledger.dues_of(s, rows, today).items():
                lines_in_credit[str(k)] = sum((max(-x.due, ZERO) for x, _ in d.lines), ZERO)
        for i, a in enumerate(accounts):
            assert totals[a].balance == self.owed[a], a
            if i % 40 == 0:
                page = self.account(a)["totals"]
                assert {k: D(v) for k, v in page.items()} == dict(totals[a])
                st = self.get(f"{FEES}/accounts/{a}/statement", role="accountant")
                assert D(st["balance"]) == self.owed[a]
                assert sum((D(e["amount"]) for e in st["entries"]), ZERO) == self.owed[a]
        per_student: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
        for p in self.pupils:
            for a in (p.account, p.account2):
                if a:
                    per_student[p.student] += self.owed[a]
        assert {k: v for k, v in on_day.items() if v} == {k: v for k, v in per_student.items() if v}

        # DCB: the year's accounts, and the earlier years still open
        dcb = self.get(f"{FEES}/reports/dcb")
        mine = [a for a in accounts if year_of[a] == year]
        total = dcb["totals"]
        assert total["accounts"] == len(mine)
        assert D(total["balance"]) == sum((self.owed[a] for a in mine), ZERO)
        assert sum((D(r["balance"]) for r in dcb["rows"]), ZERO) == D(total["balance"])
        for key, name in (
            ("demand", "charged"),
            ("concessions", "concessions"),
            ("late_fees", "late_fees"),
            ("collected", "paid"),
            ("refunded", "refunded"),
        ):
            assert D(total[key]) == sum((getattr(totals[a], name) for a in mine), ZERO), key
        assert D(total["adjustments"]) - D(total["written_off"]) == sum(
            (totals[a].adjustments for a in mine), ZERO
        )
        # Balance and "left to pay" differ by what was paid above a lowered fee (shown on the
        # screen, FR-FYR-008) and by what a sponsor still owes.
        assert D(dcb["credit_total"]) == sum((lines_in_credit[a] for a in mine), ZERO)
        assert dcb["credit_accounts"] == sum(1 for a in mine if lines_in_credit[a] > 0)
        assert D(total["balance"]) + D(dcb["credit_total"]) == sum(
            (totals[a].collectable + totals[a].sponsored for a in mine), ZERO
        )
        for r in (*dcb["rows"], total):  # the columns of the screen add up
            net = D(r["demand"]) - D(r["concessions"]) + D(r["late_fees"]) + D(r["adjustments"])
            assert net - D(r["written_off"]) == D(r["net_demand"])
            assert D(r["net_demand"]) - D(r["collected"]) + D(r["refunded"]) == D(r["balance"])
        before = [a for a in accounts if year_of[a] != year]
        assert D(dcb["earlier_years_balance"]) == sum((self.owed[a] for a in before), ZERO)

        # The dues list, its CSV and the ageing: what is overdue now
        overdue = {a: totals[a].overdue for a in accounts}
        dues = self.get(f"{FEES}/dues")
        assert D(dues["total_overdue"]) == sum(overdue.values(), ZERO)
        assert {r["account_id"]: D(r["overdue"]) for r in dues["rows"]} == {
            a: v for a, v in overdue.items() if v > 0
        }
        for r in dues["rows"]:
            assert D(r["balance"]) == self.owed[r["account_id"]]
        res = self.get(f"{FEES}/dues.csv", role="accountant")
        listed = list(csv.DictReader(io.StringIO(res.text)))
        assert sum((D(r["overdue"]) for r in listed), ZERO) == D(dues["total_overdue"])
        age = self.get(f"{FEES}/reports/ageing")
        assert D(age["overdue_total"]) == D(dues["total_overdue"])
        assert D(age["earlier_years_total"]) == D(dues["arrears_total"])
        assert sum((D(x) for x in age["totals"]), ZERO) + D(age["earlier_years_total"]) == D(
            age["overdue_total"]
        )
        assert sum((D(x["overdue"]) for x in age["by_class"]), ZERO) == D(age["overdue_total"])
        # What the family side of the year's accounts owes, due or not, is the collectable part.
        assert D(age["overdue_total"]) - D(age["earlier_years_total"]) + D(
            age["not_yet_due_total"]
        ) == sum((totals[a].collectable for a in mine), ZERO)

        # The owner's brief ("Still due this year") and Ask the school
        owner = F.ctx(self.school, self.school.people["owner"], "owner")
        with tenant_session(self.school.tenant_id) as s:
            ask = fees.ask_school_fees(s, owner)
        credit = sum((-self.owed[a] for a in mine if self.owed[a] < 0), ZERO)
        assert ask.overdue == sum((overdue[a] for a in mine if self.owed[a] > 0), ZERO)
        assert ask.balance == D(total["balance"]) + credit
        assert ask.earlier_years_due == D(dues["arrears_total"])
        assert ask.earlier_years_students == dues["arrears_students"]
        # left with dues
        left = self.get(f"{FEES}/reports/left-with-dues")
        for r in left["rows"]:
            assert D(r["balance"]) == per_student[uuid.UUID(r["student_id"])]

    def series(self, financial_year: str) -> None:
        """Every number once, in order, none missing."""
        out = self.get(f"{FEES}/reports/receipt-series", financial_year=financial_year)
        assert out["gap_free"] is True
        receipts = out["series"][0]
        numbers = sorted(self.numbers[financial_year])
        assert (receipts["used"], receipts["counter"]) == (len(numbers), len(numbers))
        assert [int(n.rsplit("/", 1)[1]) for n in numbers] == list(range(1, len(numbers) + 1))

    def year_end(self, financial_year: str, first: dt.date, last: dt.date) -> None:
        """The pack the CA gets: each file adds up to the same figures (FR-FYR-001)."""
        res = self.get(
            f"{FEES}/reports/year-end-pack", role="accountant", financial_year=financial_year
        )
        pack = zipfile.ZipFile(io.BytesIO(res.content))

        def column(name: str, key: str) -> list[Decimal]:
            text_ = pack.read(name).decode("utf-8-sig")
            return [D(r[key]) for r in csv.DictReader(io.StringIO(text_))]

        net = self.net(first, last)
        assert sum(column("collections-receipts.csv", "amount"), ZERO) == net
        for part in ("heads", "days", "modes"):
            assert sum(column(f"collections-{part}.csv", "net"), ZERO) == net
        assert f"Net collected: {net}" in pack.read("README.txt").decode()
        adjustments = self._ledger(first, last)["adjustment"]
        assert sum(column("register-adjustments.csv", "amount"), ZERO) == adjustments
        dcb = self.get(f"{FEES}/reports/dcb")
        assert column("dcb-2025-26.csv", "balance")[-1] == D(dcb["totals"]["balance"])
        # The same in Excel: amounts are numbers, so a total over the column works.
        res = self.get(
            f"{FEES}/reports/collections/download",
            role="accountant",
            **{"from": first.isoformat(), "to": last.isoformat()},
            part="receipts",
            format="xlsx",
        )
        sheet = load_workbook(io.BytesIO(res.content)).active
        assert sheet is not None
        rows = list(sheet.iter_rows(values_only=True))
        at = rows[0].index("amount")
        assert all(isinstance(r[at], int | float) for r in rows[1:])
        assert sum((D(str(r[at])) for r in rows[1:]), ZERO) == net


# --- setup ----------------------------------------------------------------------------------------


@pytest.fixture
def books(world: Any, api: Any, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch) -> Books:
    F.install()
    school = W.School(W.provision_school())
    for role in ("owner", "principal", "office_admin", "office_staff", "accountant"):
        school.people[role] = W.add_member(admin_engine, school.tenant_id, [role])
    F.enable(admin_engine, school.tenant_id)
    clock = Clock(Y1[0])
    monkeypatch.setattr("app.fees._common.now", clock.now)
    monkeypatch.setattr("app.students.service._today", clock.today)
    owner = school.people["owner"]
    with tenant_session(school.tenant_id, owner.user_id) as db:
        for key, (start, end) in (("year1", Y1), ("year2", Y2)):
            school.ids[key] = tenancy.create_academic_year(
                db,
                AcademicYearCreate(
                    label=W.year_label(start),
                    starts_on=start,
                    ends_on=end,
                    is_current=key == "year1",
                ),
            ).id
        for n, code in enumerate(SIZE):
            klass = tenancy.create_class(
                db, ClassCreate(code=code, display_en=f"Class {code}", sort_order=110 + 10 * n)
            )
            school.ids[code] = klass.id
            for key in ("year1", "year2"):
                school.ids[f"{key}:{code}"] = tenancy.create_section(
                    db,
                    SectionCreate(academic_year_id=school.ids[key], class_id=klass.id, name="A"),
                ).id
    b = Books(api=api, admin=admin_engine, school=school, clock=clock)
    for code, size in SIZE.items():
        for i in range(size):
            name = f"Synthetica {code} Pupil {chr(65 + i // 26)}{chr(65 + i % 26)}"
            sid = SW.create(
                school,
                name=name,
                section_key=f"year1:{code}",
                admission_no=f"Y/{code}/{i:03d}",
            )
            b.pupils.append(Pupil(name=name, student=sid, klass=code))
    return b


def _heads(b: Books) -> None:
    for code, name, kind, exempt in (
        ("TUI", "Tuition fee", "tuition", True),
        ("EXM", "Exam fee", "exam", True),
    ):
        b.heads[code] = b.call(
            "accountant",
            "POST",
            f"{FEES}/heads",
            json={"code": code, "name": name, "kind": kind, "gst_exempt": exempt},
        )["id"]


TERMS = {  # per class: tuition and exam fee of each term, with paise on purpose
    "VIII": (D("4000.00"), D("250.50")),
    "IX": (D("5000.35"), D("300.00")),
    "X": (D("6000.00"), D("450.25")),
}
RULES: dict[str, dict[str, Any]] = {
    "VIII": {"kind": "none"},
    "IX": {"kind": "per_day", "amount": "5.00", "cap": "150.00", "grace_days": 10},
    "X": {"kind": "flat_per_instalment", "amount": "100.00", "grace_days": 5},
}


def _plan(b: Books, year: str, code: str, dues: tuple[dt.date, ...], more: Decimal = ZERO) -> None:
    tui, exm = TERMS[code]
    tui += more
    body = {
        "academic_year_id": str(b.school.ids[year]),
        "class_id": str(b.school.ids[code]),
        "name": f"Class {code} fees",
        "lines": [
            {"head_id": b.heads["TUI"], "annual_amount": str(tui * 3)},
            {"head_id": b.heads["EXM"], "annual_amount": str(exm * 3)},
        ],
        "instalments": [
            {
                "instalment_no": i + 1,
                "label": f"Term {i + 1}",
                "due_on": d.isoformat(),
                "amounts": {b.heads["TUI"]: str(tui), b.heads["EXM"]: str(exm)},
            }
            for i, d in enumerate(dues)
        ],
        "late_fee_rule": RULES[code],
    }
    plan = b.call("accountant", "POST", f"{FEES}/plans", json=body)
    b.call(
        "accountant",
        "POST",
        f"{FEES}/plans/{plan['id']}/activate",
        headers={"If-Match": f'W/"{plan["version"]}"'},
    )
    b.plans[(year, code)] = plan["id"]


def _apply(b: Books, year: str, code: str) -> Any:
    out = b.call(
        "accountant",
        "POST",
        f"{FEES}/plans/{b.plans[(year, code)]}/apply",
        json={"include_past_instalments": True},
    )
    b.stamp()
    return out


def _accounts(b: Books, year: str) -> dict[uuid.UUID, str]:
    with b.admin.connect() as c:
        rows = c.execute(
            text(
                "SELECT student_id, id FROM fin.student_fee_accounts "
                "WHERE tenant_id = :t AND academic_year_id = :y"
            ),
            {"t": b.school.tenant_id, "y": b.school.ids[year]},
        ).all()
    return {r[0]: str(r[1]) for r in rows}


def _autumn_plan(b: Books) -> None:
    """The management lowers the Class IX tuition by 500 a term, after receipts exist."""
    old = b.plans[("year1", "IX")]
    v = b.call("accountant", "POST", f"{FEES}/plans/{old}/new-version")
    tui = b.heads["TUI"]
    body = {
        "lines": [
            {
                "head_id": x["head_id"],
                "annual_amount": str(
                    D(x["annual_amount"]) - (D(1500) if x["head_id"] == tui else 0)
                ),
            }
            for x in v["lines"]
        ],
        "instalments": [
            {
                "instalment_no": x["instalment_no"],
                "label": x["label"],
                "due_on": x["due_on"],
                "amounts": {
                    h: str(D(a) - (D(500) if h == tui else 0)) for h, a in x["amounts"].items()
                },
            }
            for x in v["instalments"]
        ],
    }
    path = f"{FEES}/plans/{v['id']}"
    v = b.call("accountant", "PATCH", path, json=body, headers=_ifm(v))
    b.call("accountant", "POST", f"{path}/activate", headers=_ifm(v))
    out = b.call("accountant", "POST", f"{path}/adjustments", json={"reason": REASON})
    assert out["proposed"] == SIZE["IX"] * 3
    b.stamp()
    for x in b.get(f"{FEES}/approvals", role="principal"):
        assert x["summary_code"] == "plan_change"
        b.approve("adjustments", x["id"])
        b.owed[x["account_id"]] += D(x["amount"])
    assert b.get(f"{FEES}/approvals", role="principal") == []


def _ifm(row: dict[str, Any]) -> dict[str, str]:
    return {"If-Match": f'W/"{row["version"]}"'}


def _leaves(b: Books, p: Pupil) -> None:
    path = f"/api/v1/students/{p.student}"
    row = b.call("office_admin", "GET", path)
    body = {"status": "left", "left_on": b.clock.day.isoformat()}
    b.call("office_admin", "PATCH", path, json=body, headers=_ifm(row))


def _find(b: Books, p: Pupil) -> list[dict[str, Any]]:
    """What the clerk sees at the counter for the student's name."""
    found = b.call("office_staff", "POST", f"{FEES}/accounts/search", json={"query": p.name})
    return [x for x in found if x["student_id"] == str(p.student)]


def _due(acc: Any) -> dict[tuple[int, str | None], Decimal]:
    return {(x["instalment_no"], x["head_code"]): D(x["due"]) for x in acc["lines"]}


def test_journey_money_year(books: Books) -> None:  # noqa: PLR0912, PLR0915 - one year
    b = books
    clock = b.clock
    modes = ("cash", "cheque", "upi_qr", "bank_transfer")

    # --- June 2025: plans, then term 1 is paid by nearly half of the families
    clock.day = dt.date(2025, 6, 16)
    _heads(b)
    for code in TERMS:
        _plan(b, "year1", code, DUE1)
        assert _apply(b, "year1", code)["accounts_created"] == SIZE[code]
    found = _accounts(b, "year1")
    for p in b.pupils:
        p.account = found[p.student]
        b.owed[p.account] = sum(TERMS[p.klass], ZERO) * 3
    eighth, ninth, tenth = ([p for p in b.pupils if p.klass == k] for k in TERMS)
    first_term: dict[str, Any] = {}
    for i, p in enumerate(b.pupils):
        if i % 3 == 2 or (i > 51 and i % 2):
            continue
        clock.day = dt.date(2025, 6, 18 + i % 5)
        term = sum(TERMS[p.klass], ZERO)
        amount = (term / 2).quantize(D("0.01")) if i % 7 == 0 else term
        first_term[p.account] = b.pay(p.account, amount, modes[i % 4])
    forgotten = dt.date(2025, 6, 19)
    clock.day = dt.date(2025, 6, 30)
    b.close_all(but={forgotten})
    b.month_end()

    # --- July: a cheque bounces; the bank statement; late fees begin
    cheques = [r for r in first_term.values() if r["mode"] == "cheque"]
    clock.day = dt.date(2025, 7, 1)
    body = {"receipt_ids": [r["id"] for r in cheques], "deposited_on": "2025-07-01"}
    b.call("office_staff", "POST", f"{FEES}/cheques/deposited", json=body)
    clock.day = dt.date(2025, 7, 8)
    bounced = cheques[0]
    back = b.call(
        "accountant",
        "POST",
        f"{FEES}/cheques/{bounced['id']}/returned",
        json={"reason": REASON, "returned_on": "2025-07-08"},
    )
    b.approve("cancellations", back["cancellation"]["id"])
    b.took(bounced["account_id"], D(bounced["amount"]), "cheque", "cancellation")
    # FR-FYR-002: the returned cheque was handed over in June; today's drawer is empty, not minus.
    book = b.get(f"{FEES}/reports/daily")
    assert D(book["net_total"]) == -D(bounced["amount"])
    assert D(book["cheque_to_hand_over"]) == ZERO
    assert D(book["cash_to_hand_over"]) == ZERO

    clock.day = dt.date(2025, 7, 10)
    upi = [r for r in first_term.values() if r["mode"] == "upi_qr"]
    rows = [(r["receipt_date"], f"UPI/CR/{r['utr']}/FEES", r["utr"], r["amount"]) for r in upi]
    rows.append(("2025-07-02", "UPI/CR/700000000001/UNKNOWN", "700000000001", "1234.00"))
    table: list[list[Any]] = [
        ["Account Name", "SYNTHETIC PUBLIC SCHOOL"],
        [],
        ["Date", "Description", "Reference", "Debit", "Credit", "Balance"],
        *([_dmy(d), n, ref, "", amount, "100000.00"] for d, n, ref, amount in rows),
    ]
    doc = U.upload(b.admin, b.school, U.csv_bytes(table))
    statement = b.call(
        "accountant",
        "POST",
        f"{FEES}/bank-statements",
        json={"document_id": str(doc), "preset": "generic"},
    )
    assert (statement["credit_count"], statement["proposed_count"]) == (len(upi) + 1, len(upi))
    detail = b.get(f"{FEES}/bank-statements/{statement['id']}", role="accountant")
    proposed = [x["id"] for x in detail["lines"] if x["match_status"] == "proposed"]
    b.call(
        "accountant",
        "POST",
        f"{FEES}/bank-statements/{statement['id']}/confirm",
        json={"line_ids": proposed},
    )
    seen = b.get(f"{FEES}/reports/upi", date_from="2025-06-01", date_to="2025-07-10")
    assert D(seen["confirmed_total"]) == b.typed(dt.date(2025, 6, 1), clock.day, "upi_qr")
    assert D(seen["unconfirmed_total"]) == ZERO

    for n in (11, 12, 20, 29, 31):  # missed nights are caught up
        clock.day = dt.date(2025, 7, n)
        b.night()
    # Class X: 100 once; Class IX: 5 a day from the 11th (10 days of grace); Class VIII: nothing.
    unpaid = {k: next(p for p in g if p.account not in first_term) for k, g in b.groups().items()}
    late = {k: D(b.account(p.account)["totals"]["late_fees"]) for k, p in unpaid.items()}
    assert late == {"VIII": ZERO, "IX": D(5 * 21), "X": D(100)}
    b.close_all(but={forgotten})
    b.month_end()

    # --- August: the forgotten day, a concession, a sponsor, a family
    # FR-FYR-004: 45 days later the day can still be closed, the daily report names it, and the
    # Tally file of the period needs it.
    clock.day = dt.date(2025, 8, 4)
    period = {"period_from": "2025-06-01", "period_to": "2025-07-31"}
    tally = b.get("/api/v1/tally/vouchers/preview", role="accountant", **period)
    assert tally["open_days"] == [forgotten.isoformat()]
    assert b.get(f"{FEES}/reports/daily")["open_days"] == [forgotten.isoformat()]
    b.close(forgotten)
    assert b.get(f"{FEES}/reports/daily")["open_days"] == []
    tally = b.get("/api/v1/tally/vouchers/preview", role="accountant", **period)
    assert tally["open_days"] == []
    assert D(tally["cash_in"]) - D(tally["cash_out"]) == b.net(dt.date(2025, 6, 1), clock.day)

    poor = eighth[2]
    targets = [{"instalment_no": n, "head_id": b.heads["TUI"]} for n in (2, 3)]
    row = b.call(
        "office_admin",
        "POST",
        f"{FEES}/accounts/{poor.account}/concessions",
        json={
            "concession_type": "hardship",
            "basis": "percent",
            "value": "33.33",
            "targets": targets,
            "reason": REASON,
        },
    )
    given = D(b.approve("concessions", row["id"])["total_amount"])
    assert given == D("1333.20") * 2
    b.owed[poor.account] -= given

    sponsored = ninth[5]
    sponsor = b.call(
        "accountant",
        "POST",
        f"{FEES}/sponsors",
        json={"name": "Synthetic Education Trust", "sponsor_type": "trust"},
    )
    row = b.call(
        "accountant",
        "POST",
        f"{FEES}/accounts/{sponsored.account}/sponsorships",
        json={
            "sponsor_id": sponsor["id"],
            "basis": "percent",
            "value": "50",
            "reason": REASON,
        },
    )
    b.approve("sponsorships", row["id"])
    share = D(b.account(sponsored.account)["totals"]["sponsored"])
    assert share > 0
    clock.day = dt.date(2025, 8, 20)
    out = b.call(
        "accountant",
        "POST",
        f"{FEES}/sponsor-payments",
        json={
            "sponsor_id": sponsor["id"],
            "amount": "2500.00",
            "mode": "bank_transfer",
            "mode_details": {"reference": "SYNTRUST0000001"},
        },
    )
    b.took(sponsored.account, D("2500.00"), "bank_transfer", "receipt")
    b.numbers["2025-26"] += [r["receipt_number"] for r in out["receipts"]]
    assert D(b.account(sponsored.account)["totals"]["sponsored"]) == share - D("2500.00")

    # Two brothers pay together: one receipt each, numbered one after the other.
    pair = (eighth[8], tenth[7])
    guardian = SW.add_guardian(b.school, pair[0].student, full_name="Synthetica Parent")
    SW.add_guardian(b.school, pair[1].student, guardian_id=guardian)
    family = b.get(f"{FEES}/students/{pair[0].student}/family", role="office_staff")
    assert {m["student_id"] for m in family["members"]} == {str(p.student) for p in pair}
    out = b.call(
        "office_staff",
        "POST",
        f"{FEES}/family-payments",
        json={
            "mode": "cash",
            "parts": [{"account_id": p.account, "amount": "700.10"} for p in pair],
        },
    )
    for r in out["receipts"]:
        b.took(r["account_id"], D(r["amount"]), "cash", "receipt")
        b.numbers["2025-26"].append(r["receipt_number"])
    clock.day = dt.date(2025, 8, 31)
    b.close_all()
    b.month_end()

    # --- September: one child leaves with dues, one who paid the whole year
    clock.day = dt.date(2025, 9, 5)
    owes, ahead = eighth[5], tenth[1]
    whole = b.pay(ahead.account, b.owed[ahead.account])
    _leaves(b, owes)
    _leaves(b, ahead)
    left = b.get(f"{FEES}/reports/left-with-dues")
    assert [(r["student_id"], D(r["balance"])) for r in left["rows"]] == [
        (str(owes.student), b.owed[owes.account])
    ]
    two_terms = sum(TERMS["X"], ZERO) * 2
    b.refund(whole, str(two_terms))
    # The fee itself is still charged: what went back is due again until the terms are lowered.
    assert D(b.account(ahead.account)["totals"]["balance"]) == two_terms
    for p, klass in ((ahead, "X"), (owes, "VIII")):
        for no in (2, 3):
            for head, amount in zip(("TUI", "EXM"), TERMS[klass], strict=True):
                b.adjust(p.account, no, head, str(-amount), "other")
    assert b.owed[ahead.account] == ZERO
    assert b.owed[owes.account] == sum(TERMS["VIII"], ZERO)
    clock.day = dt.date(2025, 9, 10)
    early = ninth[1]
    year_paid = b.pay(early.account, b.owed[early.account], "cheque")
    clock.day = dt.date(2025, 9, 30)
    b.close_all()
    b.month_end()

    # --- October: the Class IX fee is lowered after families paid
    clock.day = dt.date(2025, 10, 3)
    _autumn_plan(b)
    assert b.owed[early.account] == D("-1500.00")
    dcb = b.get(f"{FEES}/reports/dcb")
    assert dcb["credit_accounts"] > 1  # FR-FYR-008: everyone who had paid term 1 in full
    # FR-FYR-003: the refund goes to the lines in credit, so nothing falls due again.
    b.refund(year_paid, "1000.00", mode="cheque")  # terms 2 and 3
    b.refund(first_term[early.account], "500.00", mode="cheque")  # term 1, its own receipt
    acc = b.account(early.account)
    assert set(_due(acc).values()) == {ZERO}
    assert D(acc["totals"]["collectable"]) == ZERO
    book = b.get(f"{FEES}/reports/daily")
    assert D(book["cheque_to_hand_over"]) == ZERO  # the school's own cheque, not one it received
    clock.day = dt.date(2025, 10, 31)
    b.night()
    b.close_all()
    b.month_end()

    # --- November: second term, part payments, a waiver, two cancelled receipts
    second: list[Any] = []
    owed_now = b.positions()
    for i, p in enumerate(b.pupils):
        if p in (owes, ahead) or i % 5 not in (0, 2):
            continue
        clock.day = dt.date(2025, 11, 3 + i % 4)
        want = owed_now[p.account].overdue
        if i % 5 == 0:
            want = (want / 3).quantize(D("0.01"))
        if want > 0:
            second.append(b.pay(p.account, want, modes[i % 4]))
    clock.day = dt.date(2025, 11, 12)
    b.cancel(b.pay(ninth[7].account, "100.00"), "wrong_amount")
    b.close(clock.day)
    clock.day = dt.date(2025, 11, 20)
    b.cancel(next(r for r in second if r["mode"] == "cash"), "duplicate_entry")
    b.night()
    waived = next(p for p in tenth if D(_due(b.account(p.account)).get((2, None), ZERO)) > 0)
    b.adjust(waived.account, 2, None, "-100.00", "late_fee_waiver")
    assert _due(b.account(waived.account))[(2, None)] == ZERO
    clock.day = dt.date(2025, 11, 30)
    b.close_all()
    b.month_end()

    # --- January: the third term falls due; what is due before the exam
    exam = b.call(
        "principal", "POST", "/api/v1/exams", json={"name": "Pre-final", "held_on": "2026-02-10"}
    )
    clock.day = dt.date(2026, 1, 20)
    b.night()
    picture = b.get(f"{FEES}/before-exams", exam=f"exam:{exam['id']}")
    dues = b.get(f"{FEES}/dues")
    gone = sum(
        (D(r["overdue"]) for r in dues["rows"] if r["student_id"] == str(owes.student)), ZERO
    )
    assert gone == b.owed[owes.account]  # who left sits no exam: the only difference
    assert D(picture["overdue_total"]) == D(dues["total_overdue"]) - gone
    assert picture["students_with_dues"] == dues["students"] - 1
    with tenant_session(b.school.tenant_id) as s:  # the reminder job, 7 days after the due date
        waiting = fees.reminder_dues(s, DUE1[2] + dt.timedelta(days=7))
    assert waiting
    assert not {w.student_id for w in waiting} & {owes.student, ahead.student}
    clock.day = dt.date(2026, 1, 31)
    b.month_end()

    # --- March: a third of the families settle; the financial year ends inside the school year
    owed_now = b.positions()
    for i, p in enumerate(b.pupils):
        if p in (owes, ahead) or i % 3:
            continue
        clock.day = dt.date(2026, 3, 2 + i % 7)
        want = owed_now[p.account].collectable
        if want > 0:
            b.pay(p.account, want, modes[i % 4])
    clock.day = dt.date(2026, 3, 31)
    b.close_all()
    b.month_end()
    b.year_end("2025-26", dt.date(2025, 4, 1), clock.day)
    tax = b.call(
        "office_staff",
        "POST",
        f"{FEES}/tax-certificates",
        json={"financial_year": "2025-26", "student_id": str(early.student)},
    )
    # Tuition taken less what went back: three terms at the lowered fee, no exam or late fee.
    assert D(tax["amount"]) == (TERMS["IX"][0] - D(500)) * 3

    # --- April: the new financial year, still the old school year
    clock.day = dt.date(2026, 4, 6)
    owing = [p for p in b.pupils if b.owed[p.account] > 0 and p is not owes]
    held = next(p for p in owing if p.klass == "IX")
    passed = next(p for p in owing if p.klass == "VIII")
    done = next(p for p in owing if p.klass == "X")
    assert b.pay(held.account, "500.00")["receipt_number"].endswith("2026-27/000001")
    clock.day = dt.date(2026, 4, 30)
    b.close_all()
    b.month_end()

    # --- June 2026: promotion, then the counter before the new plans are applied
    clock.day = dt.date(2026, 6, 12)
    years = f"/api/v1/academic-years/{b.school.ids['year1']}"
    body = {
        "to_academic_year_id": str(b.school.ids["year2"]),
        "held_back_student_ids": [str(held.student)],
    }
    plan = b.call("owner", "POST", f"{years}/promotions:preview", json=body)
    assert plan["counts"]["held_back"] == 1
    body["plan_fingerprint"] = plan["plan_fingerprint"]
    b.call("owner", "POST", f"{years}/promotions:commit", json=body)
    version = W.version_of(b.admin, "core.academic_years", b.school.ids["year2"])
    b.call(
        "owner",
        "POST",
        f"/api/v1/academic-years/{b.school.ids['year2']}/make-current",
        headers={"If-Match": f'W/"{version}"'},
    )
    # FR-FYR-005: nobody has an account of the new year yet; whoever owes last year's is found.
    for p in (held, passed, done, owes):
        hits = _find(b, p)
        assert [(x["account_id"], D(x["balance"])) for x in hits] == [
            (p.account, b.owed[p.account])
        ]
        assert (hits[0]["earlier_year"], hits[0]["academic_year_label"]) == (True, "2025-26")
        assert D(hits[0]["earlier_years_due"]) >= b.owed[p.account]
    assert _find(b, ahead) == []  # settled: nothing to take
    b.month_end("year2")
    # FR-FYR-006: the note beside a transfer certificate counts last year's dues.
    note = b.get(
        f"/api/v1/students/{passed.student}/certificates/preview",
        role="principal",
        certificate_type="transfer",
    )["fee_note"]
    assert (D(note["balance"]), note["account_id"]) == (b.owed[passed.account], passed.account)

    clock.day = dt.date(2026, 6, 15)
    for code in TERMS:
        _plan(b, "year2", code, DUE2, D("300.00"))
        _apply(b, "year2", code)
    found = _accounts(b, "year2")
    assert str(found[held.student]) != held.account
    assert not {owes.student, ahead.student, done.student} & set(found)
    for p in b.pupils:
        if p.student in found:
            p.account2 = found[p.student]
            klass = p.klass if p is held else {"VIII": "IX", "IX": "X"}[p.klass]
            b.owed[p.account2] = (sum(TERMS[klass], ZERO) + D(300)) * 3

    # Last year's money arrives in the new year: on last year's account, in this year's books.
    clock.day = dt.date(2026, 6, 22)
    hit = _find(b, passed)[0]
    assert (hit["account_id"], hit["earlier_year"]) == (passed.account2, False)
    assert D(hit["earlier_years_due"]) == D(b.account(passed.account)["totals"]["collectable"])
    due = hit["earlier_years_due"]
    split = b.get(
        f"{FEES}/students/{passed.student}/years",
        role="office_staff",
        split_amount=str(D(due) + D(1000)),
    )["split"]
    assert [(x["account_id"], D(x["amount"])) for x in split] == [
        (passed.account, D(due)),
        (passed.account2, D(1000)),
    ]
    for part in split:
        b.pay(part["account_id"], part["amount"])
    b.pay(owes.account, "1000.00")
    b.adjust(done.account, 3, "TUI", "-50.00", "write_off")
    clock.day = dt.date(2026, 6, 30)
    b.close_all()
    b.month_end("year2")
    left = b.get(f"{FEES}/reports/left-with-dues")
    mine = {r["student_id"]: r for r in left["rows"]}
    assert mine[str(owes.student)]["status"] == "left"
    assert mine[str(done.student)]["status"] == "graduated"
    assert D(left["written_off_total"]) == D("50.00")

    # FR-FYR-007: the owner's brief keeps last year's dues in sight, with the dues list's figure.
    with tenant_session(b.school.tenant_id) as s:
        monday = dt.date(2026, 6, 22)
        counts = brief.gather(s, week_start=monday, as_of=clock.day)["fees"]
    dues = b.get(f"{FEES}/dues")
    assert D(counts["earlier_years_due"]) == D(dues["arrears_total"]) > 0
    assert counts["earlier_years_students"] == dues["arrears_students"]
    assert D(counts["collected"]) == b.net(monday, dt.date(2026, 6, 28))
    b.series("2025-26")
    b.series("2026-27")
