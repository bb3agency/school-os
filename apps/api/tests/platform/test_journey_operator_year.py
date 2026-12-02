"""Journey: a subscription year as the people who run SchoolOS live it (wave Y1-4; docs/03 §3.113,
FR-PYR-001..009; docs/16 §9, §10).

Eight synthetic schools, April 2041 to April 2042, through the operator API with the clock moved
day by day and the beat jobs run each morning in their real order (usage row 01:30, monthly run
02:00, roll and past due 06:00). A billing admin issues the drafts and records the payments, a
second operator acts on the same schools. At every month end the books must agree:

- every day a school was served on a paid plan is billed exactly once (no gap, no overlap);
- invoices, payments and what is outstanding add up, on the invoice list, on the overdue list and
  on the dashboard;
- the school's own Plan and billing page says the same as the operator's.

The jobs look at every subscription of the database; here they are given this year's schools only,
so the other tests' schools are not moved fifteen years ahead. Synthetic data only."""

from __future__ import annotations

import datetime as dt
import itertools
import uuid
from collections.abc import Callable
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import text

from app.core.db import platform_session, tenant_session
from app.platform import (
    billing,
    common,
    dashboard,
    groups,
    offboarding,
    service,
    support,
    tenants,
    two_person,
)
from app.platform import repository as repo

from .conftest import Api, MakeOperator, Operator, billing_account_payload, provision_payload

pytestmark = pytest.mark.db

D = Decimal
IST = ZoneInfo("Asia/Kolkata")
START = dt.date(2041, 4, 1)
REASON = {"reason": "Synthetic reason for the year"}
PATCHED = (billing, common, dashboard, groups, offboarding, support, tenants, two_person)


class Year:
    """The clock, the two operators and this year's schools."""

    def __init__(self, api: Api, owner: Operator, admin: Operator) -> None:
        self.api, self.owner, self.admin = api, owner, admin
        self.today = START
        self.schools: dict[str, dict[str, Any]] = {}
        self.students: dict[str, int] = {}
        self.slow: set[str] = set()  # does not pay by itself

    # --- clock ------------------------------------------------------------------------------

    def now(self) -> dt.datetime:
        return dt.datetime.combine(self.today, dt.time(11, 0), IST).astimezone(dt.UTC)

    def today_ist(self, at: dt.datetime | None = None) -> dt.date:
        return (at or self.now()).astimezone(IST).date()

    # --- calls ------------------------------------------------------------------------------

    def ok(self, method: str, path: str, *, by: Operator | None = None, **kw: Any) -> Any:
        res = self.api.call(method, path, by or self.admin, **kw)
        assert res.status_code in (200, 201, 202, 204), (self.today, path, res.text)
        return res.json() if res.content else None

    def refused(self, method: str, path: str, code: str, **kw: Any) -> None:
        res = self.api.call(method, path, kw.pop("by", self.admin), **kw)
        assert (res.status_code, res.json()["code"]) == (409, code), (self.today, path, res.text)

    def matched(self, method: str, path: str, *, of: str, **kw: Any) -> Any:
        return self.ok(method, path, headers=self.api.if_match(of, self.admin), **kw)

    # --- schools ----------------------------------------------------------------------------

    def provision(self, name: str, plan: uuid.UUID, start_as: str = "active") -> None:
        body = provision_payload(plan, start_as=start_as, boards=[])
        body["billing_account"] = billing_account_payload()
        out = self.ok("POST", "/tenants", by=self.owner, json=body)
        self.ok("POST", f"/tenants/{out['tenant_id']}/activate", by=self.owner)
        self.schools[name] = out

    def tid(self, name: str) -> uuid.UUID:
        return uuid.UUID(self.schools[name]["tenant_id"])

    def detail(self, name: str) -> Any:
        return self.ok("GET", f"/tenants/{self.tid(name)}")

    def sub(self, name: str) -> Any:
        return self.detail(name)["subscription"]

    def sub_path(self, name: str) -> str:
        return f"/subscriptions/{self.sub(name)['id']}"

    def invoices(self, name: str, status: str | None = None) -> list[dict[str, Any]]:
        """The invoice list's rows (the service the route calls: a year of reads would meet the
        operators' request limit)."""
        rows, _ = billing.list_invoices(status=status, tenant_id=self.tid(name), limit=200)
        out = [r.model_dump(mode="json") for r in rows]
        return sorted(out, key=lambda r: (r["period_start"], r["id"]))

    def issue(self, invoice: dict[str, Any]) -> dict[str, Any]:
        path = f"/invoices/{invoice['id']}"
        out: dict[str, Any] = self.matched("POST", f"{path}/issue", of=path)
        return out

    def pay(self, invoice: dict[str, Any], amount: str | None = None) -> None:
        self.ok(
            "POST",
            f"/invoices/{invoice['id']}/payments",
            json={
                "amount_inr": amount or invoice["balance_due_inr"],
                "method": "bank_transfer",
                "received_on": self.today.isoformat(),
                "reference": f"utr-{uuid.uuid4().hex[:12]}",
            },
        )

    # --- a day ------------------------------------------------------------------------------

    def morning(self) -> None:
        """What beat runs before anybody is at work."""
        with platform_session() as s:
            for name in self.schools:
                repo.upsert_usage(
                    s,
                    {
                        "tenant_id": self.tid(name),
                        "usage_date": self.today - dt.timedelta(days=1),
                        "source": "shared_collector",
                        "active_users": 2,
                        "staff_users": 5,
                        "students_active": self.students.get(name, 100),
                        "storage_bytes": 0,
                        "documents": 0,
                        "ai_queries": 0,
                        "ai_answers": 0,
                        "ai_input_tokens": 0,
                        "ai_output_tokens": 0,
                        "ai_cost_usd": D("0"),
                        "ai_cost_inr": D("0"),
                    },
                )
        billing.generate_invoices(self.today.strftime("%Y-%m"))
        billing.roll_periods(today=self.today)
        billing.mark_past_due(today=self.today)

    def until(self, day: dt.date) -> None:
        """Live on to ``day``: on the 5th the billing admin issues every draft of a period that has
        started or starts this month; schools pay ten days later, except the slow ones."""
        while self.today < day:
            self.today += dt.timedelta(days=1)
            self.morning()
            if self.today.day == 5:
                for name in self.schools:
                    for invoice in self.invoices(name, "draft"):
                        if invoice["period_start"] <= self.today.isoformat():
                            self.issue(invoice)
            if self.today.day == 15:
                for name in set(self.schools) - self.slow:
                    for invoice in self.invoices(name, "issued"):
                        self.pay(invoice)
            if (self.today + dt.timedelta(days=1)).day == 1:
                self.books_agree()

    # --- month end --------------------------------------------------------------------------

    def books_agree(self) -> None:
        overdue_total, overdue_count = D(0), 0
        with platform_session() as s:
            received = {
                r.invoice_id: r.paid
                for r in s.execute(
                    text(
                        "SELECT invoice_id, sum(amount_inr + tds_inr) AS paid "
                        "FROM platform.payments WHERE status = 'recorded' AND tenant_id = ANY(:t) "
                        "GROUP BY invoice_id"
                    ),
                    {"t": [self.tid(n) for n in self.schools]},
                )
            }
        for name in self.schools:
            rows = self.invoices(name)
            self._every_day_billed_once(name, rows)
            owed = D(0)
            for inv in rows:
                assert D(inv["total_inr"]) == D(inv["taxable_value_inr"]) + D(inv["cgst_inr"]) + D(
                    inv["sgst_inr"]
                ) + D(inv["igst_inr"])
                assert D(inv["taxable_value_inr"]) == sum(
                    D(ln["amount_inr"]) for ln in inv["lines"]
                )
                paid = received.get(uuid.UUID(inv["id"]), D(0))
                assert paid == D(inv["amount_paid_inr"]) + D(inv["tds_inr"])
                if inv["status"] == "issued":
                    assert D(inv["balance_due_inr"]) == D(inv["total_inr"]) - paid
                    owed += D(inv["balance_due_inr"])
                    if inv["due_date"] < self.today.isoformat():
                        overdue_total += D(inv["balance_due_inr"])
                        overdue_count += 1
                elif inv["status"] == "paid":
                    assert paid == D(inv["total_inr"])
            self._school_sees_the_same(name, owed)
        board = self.ok("GET", "/dashboard")
        assert board["past_due_count"] == self.others[0] + overdue_count, self.today
        assert D(board["past_due_amount_inr"]) == self.others[1] + overdue_total, self.today
        listed = self.ok("GET", "/invoices?overdue=true&limit=200")["data"]
        mine = {str(self.tid(n)) for n in self.schools}
        assert len([i for i in listed if i["tenant_id"] in mine]) == overdue_count

    def baseline(self) -> None:
        board = self.ok("GET", "/dashboard")
        self.others = (int(board["past_due_count"]), D(board["past_due_amount_inr"]))

    def _every_day_billed_once(self, name: str, rows: list[dict[str, Any]]) -> None:
        """From the first paid day to the end of the current period (or of the plan): one live
        invoice a day."""
        with platform_session() as s:
            subs = list(
                s.execute(
                    text(
                        "SELECT id, status, current_period_end FROM platform.subscriptions "
                        "WHERE tenant_id = :t ORDER BY created_at"
                    ),
                    {"t": self.tid(name)},
                ).mappings()
            )
        for sub in subs:
            live = [
                (dt.date.fromisoformat(i["period_start"]), dt.date.fromisoformat(i["period_end"]))
                for i in rows
                if i["subscription_id"] == str(sub["id"]) and i["status"] != "void"
            ]
            if not live:
                assert sub["status"] in ("trial", "cancelled"), (name, self.today)
                continue
            spans = sorted(live)
            for (_, end), (start, _) in itertools.pairwise(spans):
                assert end == start, (name, self.today, spans)
            assert spans[-1][1] >= sub["current_period_end"], (name, self.today, spans)

    def _school_sees_the_same(self, name: str, owed: Decimal) -> None:
        with tenant_session(self.tid(name)) as s:
            seen = service.current_subscription(s)
        assert seen is not None
        assert sum(D(str(i["amount_due_inr"])) for i in seen["invoices"]) == owed, (
            name,
            self.today,
        )
        operator = self.sub(name)
        assert seen["status"] == (operator["status"] if operator else "cancelled")
        if operator:
            assert str(seen["current_period_end"]) == operator["current_period_end"]


@pytest.fixture
def year(
    api: Api, owner: Operator, make_operator: MakeOperator, monkeypatch: pytest.MonkeyPatch
) -> Year:
    y = Year(api, owner, make_operator("billing_admin"))
    for module in PATCHED:
        if hasattr(module, "now"):
            monkeypatch.setattr(module, "now", y.now)
        if hasattr(module, "today_ist"):
            monkeypatch.setattr(module, "today_ist", y.today_ist)
    from app.platform import provisioning

    monkeypatch.setattr(provisioning, "today_ist", y.today_ist)
    for fn in (
        "subscriptions_to_roll",
        "subscriptions_with_overdue",
        "subscriptions_due_for_invoice",
    ):
        real = getattr(repo, fn)

        def mine(*a: Any, _real: Callable[..., Any] = real) -> Any:
            ids = {y.tid(n) for n in y.schools}
            return [r for r in _real(*a) if r["tenant_id"] in ids]

        monkeypatch.setattr(repo, fn, mine)
    y.baseline()
    return y


def test_FR_PYR_009_a_subscription_year_of_eight_schools(  # noqa: PLR0915 - one year
    year: Year, make_plan: Callable[..., uuid.UUID]
) -> None:
    y = year
    flat = make_plan(one_time_fee_inr="15000.00")
    bigger = make_plan(base_price_inr="9000.00")
    yearly = make_plan(billing_period="annual", base_price_inr="50000.00")
    per_student = make_plan(
        pricing_model="per_student", per_student_price_inr="20.00", included_students=100
    )
    y.provision("steady", flat)
    y.provision("growing", per_student)
    y.provision("yearly", yearly)
    y.provision("trial", flat, "trial")
    y.provision("undecided", flat, "trial")
    y.until(dt.date(2041, 4, 18))
    y.provision("late", flat)
    y.provision("mover", flat)
    y.provision("leaver", flat)
    y.students = {"growing": 100}

    # May: one trial becomes a paying school, one runs out and nobody decides.
    y.until(dt.date(2041, 4, 25))
    y.ok("POST", f"{y.sub_path('trial')}/activate")
    y.until(dt.date(2041, 5, 10))
    ended = y.ok("GET", "/tenants?trial_ended=true&limit=200")["data"]
    assert str(y.tid("undecided")) in {t["tenant_id"] for t in ended}
    assert y.ok("GET", "/dashboard")["trials_ended"] >= 1
    y.ok("POST", f"{y.sub_path('undecided')}/cancel", json=REASON)
    assert y.sub("undecided") is None
    without = y.ok("GET", "/tenants?no_subscription=true&limit=200")["data"]
    assert str(y.tid("undecided")) in {t["tenant_id"] for t in without}

    # June: "mover" goes up in the middle of a period, after the run already drafted the next one.
    y.until(dt.date(2041, 6, 8))
    path = y.sub_path("mover")
    y.matched("POST", f"{path}/change-plan", of=path, json={"plan_id": str(bigger)})
    y.until(dt.date(2041, 6, 30))
    june = [i for i in y.invoices("mover") if i["period_start"] == "2041-06-18"]
    assert [i["taxable_value_inr"] for i in june] == ["9000.00"]

    # July: the school of the lapsed trial comes back after all and pays from today.
    y.until(dt.date(2041, 7, 3))
    y.ok(
        "POST",
        f"/tenants/{y.tid('undecided')}/subscription",
        json={"plan_id": str(flat), "start_as": "active"},
    )
    y.refused(
        "POST",
        f"/tenants/{y.tid('undecided')}/subscription",
        "subscription_exists",
        json={"plan_id": str(flat)},
    )

    # August: "growing" passes its included number; the invoice follows the count.
    y.students["growing"] = 130
    y.until(dt.date(2041, 8, 31))
    august = [i for i in y.invoices("growing") if i["period_start"] == "2041-08-01"][-1]
    assert [ln["kind"] for ln in august["lines"]] == ["subscription", "per_student"]
    assert august["taxable_value_inr"] == "5600.00"

    # September: "late" stops paying; a mistake is made on "steady" and put right.
    y.slow.add("late")
    y.until(dt.date(2041, 9, 5))
    wrong = y.invoices("steady", "issued")[-1]
    y.ok("POST", f"/invoices/{wrong['id']}/void", json=REASON)
    path = y.sub_path("steady")
    y.matched(
        "POST",
        "/invoices",
        of=path,
        json={"subscription_id": y.sub("steady")["id"], "period_start": wrong["period_start"]},
    )
    y.until(dt.date(2041, 9, 30))

    # October: "late" pays a part, is past due, then suspended by one operator; the other cannot
    # lift it before the rest is paid.
    due = y.invoices("late", "issued")
    y.pay(due[0], "1000.00")
    assert y.sub("late")["status"] == "past_due"
    y.refused("POST", f"{y.sub_path('late')}/suspend", "grace_not_over", json=REASON)
    y.until(dt.date(2041, 10, 12))
    y.ok("POST", f"{y.sub_path('late')}/suspend", json=REASON)
    assert y.detail("late")["tenant_status"] == "suspended"
    y.refused("POST", f"{y.sub_path('late')}/reactivate", "overdue_invoices", by=y.owner)
    y.until(dt.date(2041, 11, 25))
    for invoice in y.invoices("late", "issued"):
        y.pay(invoice)
    y.ok("POST", f"{y.sub_path('late')}/reactivate", by=y.owner)
    assert y.detail("late")["tenant_status"] == "active"
    # The period it came back in is not billed by itself (an open product question): the operator
    # drafts it by hand, as docs/16 §5.8 says.
    path = y.sub_path("late")
    back = y.sub("late")
    y.matched(
        "POST",
        "/invoices",
        of=path,
        json={"subscription_id": back["id"], "period_start": back["current_period_start"]},
    )
    y.slow.discard("late")

    # December: "leaver" asks to leave, changes its mind, then leaves for good in January.
    y.until(dt.date(2041, 12, 10))
    y.ok("POST", f"{y.sub_path('leaver')}/cancel", json=REASON)
    y.ok("POST", f"{y.sub_path('leaver')}/keep", by=y.owner)
    y.until(dt.date(2042, 1, 10))
    assert y.sub("leaver")["status"] == "active"
    y.ok("POST", f"{y.sub_path('leaver')}/cancel", json=REASON)
    y.until(dt.date(2042, 1, 31))
    assert y.sub("leaver") is None
    last = y.invoices("leaver")[-1]
    assert last["period_end"] == "2042-01-18"

    # February: "mover" goes over to yearly billing after the run drafted the next month.
    y.until(dt.date(2042, 2, 7))
    path = y.sub_path("mover")
    y.matched("POST", f"{path}/change-plan", of=path, json={"plan_id": str(yearly)})

    # April: the yearly school renews; the financial year starts its numbers again.
    y.until(dt.date(2042, 4, 30))
    mover = y.invoices("mover")[-1]
    assert (mover["period_start"], mover["period_end"]) == ("2042-02-18", "2043-02-18")
    renewal = y.invoices("yearly")
    assert [(i["period_start"], i["taxable_value_inr"]) for i in renewal] == [
        ("2041-04-01", "50000.00"),
        ("2042-04-01", "50000.00"),
    ]
    assert renewal[1]["invoice_number"].startswith("SOS/42-43/")

    # Nothing was billed twice by a job that ran again.
    before = {n: len(y.invoices(n)) for n in y.schools}
    y.morning()
    assert {n: len(y.invoices(n)) for n in y.schools} == before
