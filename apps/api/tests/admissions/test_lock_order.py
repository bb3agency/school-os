"""Admitting with the admission fee takes the fee locks before anything is audited (FR-FEE-282).

Creating the student writes audit events, so the admission held the school's audit chain while it
asked for the fee plan, the day and the receipt number. A counter receipt takes its number first
and the audit chain last: each waited for the other, and PostgreSQL ended one of them. Real
connections in threads; synthetic data only.
"""

from __future__ import annotations

import datetime as dt
import sys
import threading
import time
import uuid
from collections.abc import Callable
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Engine

from app.admissions import service
from app.admissions.schemas import AdmissionFeeIn, AdmitIn
from app.core.db import tenant_session
from app.fees import reports
from app.fees import service as fees
from app.fees.schemas import ReceiptCreate

pytestmark = pytest.mark.db

S: Any = sys.modules["sos_test_admissions_support"]
WAIT = 20.0


def _receipt(fx: Any, school: Any, account: uuid.UUID) -> Callable[[], Any]:
    body = ReceiptCreate(account_id=account, amount=Decimal("10.00"), mode="cash")
    return lambda: fx.call(school, "office_staff", fees.issue_receipt, body)


def _close(fx: Any, school: Any, _account: uuid.UUID) -> Callable[[], Any]:
    return lambda: fx.call(school, "accountant", reports.close_day, fx.today())


@pytest.mark.parametrize("other", [_receipt, _close], ids=["counter_receipt", "day_close"])
def test_FR_FEE_282_admission_fee_never_deadlocks_with_the_counter(
    school: Any,
    admin_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    other: Callable[..., Callable[[], Any]],
) -> None:
    fx = S.fees_support()
    fx.enable(admin_engine, school.tenant_id)
    setup = fx.ensure_setup(school)
    account = fx.account(school)
    enquiry = S.enquiry(school)
    data = AdmitIn(
        full_name="Synthetica Lock Child",
        admission_no=f"LK/{uuid.uuid4().hex[:6]}",
        admission_date=dt.date(2026, 6, 10),
        section_id=school.ids["section_9a"],
        fee=AdmissionFeeIn(plan_id=setup.plan_id, amount=Decimal("100.00"), mode="cash"),
    )
    created, go = threading.Event(), threading.Event()
    collect = fees.collect_admission_fee

    def slow_collect(*args: Any, **kw: Any) -> Any:
        created.set()  # the student is created and audited; the fee comes next
        assert go.wait(WAIT)
        return collect(*args, **kw)

    monkeypatch.setattr(fees, "collect_admission_fee", slow_collect)
    results: dict[str, Any] = {}

    def run(name: str, work: Callable[[], Any]) -> threading.Thread:
        def body() -> None:
            try:
                results[name] = work()
            except Exception as exc:
                results[name] = exc

        thread = threading.Thread(target=body, daemon=True)
        thread.start()
        return thread

    def admit() -> Any:
        person = school.people["principal"]
        with tenant_session(school.tenant_id, person.user_id) as s:
            ctx = fx.ctx(school, person, "principal")
            return service.admit(s, ctx, enquiry, data, expected_version=1)

    admitting = run("admit", admit)
    assert created.wait(WAIT), results
    second = run("other", other(fx, school, account))
    end = time.monotonic() + WAIT
    while not fx.scalar(
        admin_engine,
        "SELECT count(*) FROM pg_stat_activity WHERE cardinality(pg_blocking_pids(pid)) > 0",
    ):
        assert time.monotonic() < end, "nothing waited"
        time.sleep(0.02)
    go.set()
    admitting.join(WAIT)
    second.join(WAIT)
    assert not isinstance(results["admit"], Exception), results["admit"]
    assert results["admit"].receipt_number
    assert not isinstance(results["other"], Exception), results["other"]
