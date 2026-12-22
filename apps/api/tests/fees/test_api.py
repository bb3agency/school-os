"""Fee routes over HTTP: guards, school-wide permissions, other-school 404, step-up, idempotent
receipts, problem codes, print and CSV headers, audit in the same transaction (docs/09 "Fees";
FR-FEE-001, FR-FEE-010, FR-FEE-018..020, FR-FEE-024, FR-FEE-025; invariants 2, 3, 7)."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from sqlalchemy import Engine

from app.fees.money import financial_year

pytestmark = pytest.mark.db

F: Any = __import__("sys").modules["sos_test_fees_support"]
W = F.W


def _receipt_body(account_id: uuid.UUID, amount: str = "100.00") -> dict[str, Any]:
    return {"account_id": str(account_id), "amount": amount, "mode": "cash"}


def test_FR_FEE_001_hidden_module_answers_404_module_hidden(world: Any, api: Any) -> None:
    res = api.call(world.person("accountant"), "GET", "/api/v1/fees/heads")
    assert res.status_code == 404
    assert res.json()["code"] == "module_hidden"


def test_FR_FEE_010_receipt_over_http_is_idempotent(
    school: Any, api: Any, admin_engine: Engine
) -> None:
    account_id = F.account(school)
    who = school.people["office_staff"]
    headers = {"Idempotency-Key": f"rcpt-{uuid.uuid4().hex}"}
    first = api.call(
        who, "POST", "/api/v1/fees/receipts", json=_receipt_body(account_id), headers=headers
    )
    assert first.status_code == 201, first.text
    again = api.call(
        who, "POST", "/api/v1/fees/receipts", json=_receipt_body(account_id), headers=headers
    )
    assert again.status_code == 201
    assert again.headers.get("Idempotent-Replayed") == "true"
    assert again.json()["receipt_number"] == first.json()["receipt_number"]
    count = F.scalar(
        admin_engine,
        "SELECT count(*) FROM fin.receipts WHERE account_id = :a",
        a=account_id,
    )
    assert count == 1
    # Audit in the same transaction: the receipt event names the number, mode and amount only.
    events = W.audit_events(admin_engine, school.tenant_id, "fee.receipt.issued")
    mine = [e for e in events if e["resource_id"] == uuid.UUID(first.json()["id"])]
    assert len(mine) == 1
    summary = mine[0]["summary"]
    assert summary["receipt_number"] == first.json()["receipt_number"]
    assert summary["amount"] == "100.00"
    assert summary["mode"] == "cash"
    assert "name" not in str(summary).lower()


def test_FR_FEE_010_amount_is_exact_decimal_string(school: Any, api: Any) -> None:
    account_id = F.account(school)
    who = school.people["office_staff"]
    res = api.call(
        who,
        "POST",
        "/api/v1/fees/receipts",
        json=_receipt_body(account_id, "10.005"),
        headers={"Idempotency-Key": uuid.uuid4().hex},
    )
    assert res.status_code == 422
    ok = api.call(
        who,
        "POST",
        "/api/v1/fees/receipts",
        json=_receipt_body(account_id, "10.5"),
        headers={"Idempotency-Key": uuid.uuid4().hex},
    )
    assert ok.status_code == 201
    assert ok.json()["amount"] == "10.50"


def test_FR_FEE_024_teachers_have_no_fee_access(school: Any, api: Any) -> None:
    account_id = F.account(school)
    for role in ("class_teacher", "teacher"):
        res = api.call(school.people[role], "GET", f"/api/v1/fees/accounts/{account_id}")
        assert res.status_code == 403, (role, res.text)


def test_FR_FEE_024_section_scoped_collector_is_refused(school: Any, api: Any) -> None:
    account_id = F.account(school)
    who = school.people["scoped_collector"]
    assert (
        api.call(who, "POST", "/api/v1/fees/receipts", json=_receipt_body(account_id)).status_code
        == 403
    )
    assert api.call(who, "GET", f"/api/v1/fees/accounts/{account_id}").status_code == 403


def test_other_school_gets_404(school: Any, world: Any, api: Any, admin_engine: Engine) -> None:
    account_id = F.account(school)
    receipt = F.issue(school, account_id)
    with F.fees_on(admin_engine, world.b.tenant_id):
        owner_b = world.b.people["owner"]
        for path in (
            f"/api/v1/fees/receipts/{receipt.id}",
            f"/api/v1/fees/receipts/{receipt.id}/print",
            f"/api/v1/fees/accounts/{account_id}",
            f"/api/v1/fees/accounts/{account_id}/statement",
        ):
            res = api.call(owner_b, "GET", path)
            assert res.status_code == 404, (path, res.text)
            assert res.json()["code"] == "not_found"


def test_FR_FEE_012_approval_needs_step_up_and_another_person(school: Any, api: Any) -> None:
    receipt = F.issue(school, F.account(school), role="accountant")
    who = school.people["accountant"]
    req = api.call(
        who,
        "POST",
        f"/api/v1/fees/receipts/{receipt.id}/cancellation",
        json={"reason_code": "wrong_student", "reason": "Receipt made for the wrong child"},
        headers={"Idempotency-Key": uuid.uuid4().hex},
    )
    assert req.status_code == 201, req.text
    cid = req.json()["id"]
    stale = api.call(
        school.people["principal"],
        "POST",
        f"/api/v1/fees/cancellations/{cid}/approve",
        json={},
        auth_age_s=301,
    )
    assert stale.status_code == 428
    own = api.call(who, "POST", f"/api/v1/fees/cancellations/{cid}/approve", json={})
    assert own.status_code == 403
    assert own.json()["code"] == "self_approval_forbidden"
    ok = api.call(
        school.people["principal"], "POST", f"/api/v1/fees/cancellations/{cid}/approve", json={}
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["status"] == "approved"


def test_FR_UX_OFF_020_receipts_of_one_amount(school: Any, api: Any) -> None:
    """Matching a bank credit by hand reads the receipts of its amount, not the school's all."""
    account_id, who = F.account(school), school.people["accountant"]
    for amount in ("101.50", "101.50", "102.00"):
        made = api.call(
            school.people["office_staff"],
            "POST",
            "/api/v1/fees/receipts",
            json=_receipt_body(account_id, amount),
            headers={"Idempotency-Key": uuid.uuid4().hex},
        )
        assert made.status_code == 201, made.text
    path = f"/api/v1/fees/receipts?account_id={account_id}&limit=1&amount=101.50"
    first = api.call(who, "GET", path).json()
    second = api.call(who, "GET", f"{path}&cursor={first['next_cursor']}").json()
    rows = [*first["data"], *second["data"]]
    assert [r["amount"] for r in rows] == ["101.50", "101.50"]
    assert rows[0]["id"] != rows[1]["id"]
    assert second["next_cursor"] is None
    assert api.call(who, "GET", "/api/v1/fees/receipts?amount=-1").status_code == 422


def test_print_view_is_script_free_with_csp(school: Any, api: Any) -> None:
    receipt = F.issue(school, F.account(school))
    res = api.call(school.people["accountant"], "GET", f"/api/v1/fees/receipts/{receipt.id}/print")
    assert res.status_code == 200
    assert "default-src 'none'" in res.headers["Content-Security-Policy"]
    assert res.headers["Cache-Control"] == "no-store"
    assert "<script" not in res.text


def test_FR_FEE_018_day_book_csv_needs_step_up(school: Any, api: Any) -> None:
    F.issue(school, F.account(school))
    who = school.people["accountant"]
    assert api.call(who, "GET", "/api/v1/fees/reports/daily.csv", auth_age_s=301).status_code == 428
    res = api.call(who, "GET", "/api/v1/fees/reports/daily.csv")
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/csv")
    assert "attachment" in res.headers["content-disposition"]
    assert (
        api.call(school.people["office_staff"], "GET", "/api/v1/fees/reports/daily.csv").status_code
        == 403
    )


def test_FR_FEE_020_dues_list_and_csv(school: Any, api: Any) -> None:
    F.account(school)
    who = school.people["accountant"]
    res = api.call(
        who, "GET", "/api/v1/fees/dues", params={"section_id": str(school.ids["section_9a"])}
    )
    assert res.status_code == 200
    assert res.json()["students"] >= 1
    csv = api.call(who, "GET", "/api/v1/fees/dues.csv")
    assert csv.status_code == 200
    assert "overdue" in csv.text


# SQL statements per request: measured 26 and 46 on 2026-11-22, set a few above (raise only
# with a note saying which statements were added, NFR-PERF-024).
COUNTER_BUDGET = {"open": 30, "save": 52}


def test_FR_FEE_029_counter_flow_is_two_bounded_requests(
    school: Any, api: Any, app_engine: Engine
) -> None:
    """The counter flow (US-2102) is one read to open the student's dues and one write to save
    the receipt; each sends a bounded number of SQL statements with no statement repeated per
    instalment (the N+1 shape), the server-side part of NFR-PERF-008. The time targets
    themselves (save p95 <= 800 ms, receipt in <= 60 s) are measured, not asserted (D,
    docs/perf/large-school.md; NFR-PERF-022)."""
    from collections import Counter

    from sqlalchemy import event

    account = F.account(school)
    who = school.people["office_staff"]
    seen: list[str] = []

    def record(_c: Any, _cur: Any, statement: str, *_rest: Any) -> None:
        seen.append(" ".join(statement.split()))

    def counted(*args: Any, **kwargs: Any) -> tuple[Any, list[str]]:
        seen.clear()
        event.listen(app_engine, "before_cursor_execute", record)
        try:
            res = api.call(who, *args, **kwargs)
        finally:
            event.remove(app_engine, "before_cursor_execute", record)
        return res, list(seen)

    opened, open_sql = counted("GET", f"/api/v1/fees/accounts/{account}")
    assert opened.status_code == 200, opened.text
    saved, save_sql = counted(
        "POST",
        "/api/v1/fees/receipts",
        json={"account_id": str(account), "amount": "1500.00", "mode": "cash"},
        headers={"Idempotency-Key": uuid.uuid4().hex},
    )
    assert saved.status_code == 201, saved.text
    for label, sql in (("open", open_sql), ("save", save_sql)):
        repeated = {s[:120]: n for s, n in Counter(sql).items() if n > 3}
        assert not repeated, (label, repeated)
        assert len(sql) <= COUNTER_BUDGET[label], (label, len(sql))


DUES_PARAMS = {"section_id", "class_id", "arrears_only"}
DUES_FIELDS = {
    "arrears_students",
    "arrears_total",
    "as_of",
    "followups",
    "rows",
    "students",
    "total_overdue",
}
DUES_ROW_FIELDS = {
    "academic_year_id",
    "academic_year_label",
    "account_id",
    "admission_no",
    "balance",
    "class_section",
    "display_name",
    "earlier_year",
    "last_contact_on",
    "last_payment_on",
    "oldest_due_on",
    "overdue",
    "paused_until",
    "promise_status",
    "promised_by",
    "sponsored",
    "student_id",
}


def test_FR_FEE_279_dues_contract_unchanged_and_every_row_returned(school: Any, api: Any) -> None:
    """The F12-F speed-up of the dues list (FR-FEE-276..278) changed no contract: the same
    parameters and fields (pinned here; the committed OpenAPI document is kept equal to the app
    by its freshness test), every row in the JSON (below ``limits.dues_max_rows``) and the same
    rows in the CSV. No paging or cap (lead decision D95)."""
    import json
    from pathlib import Path

    from app.fees.config import load_config

    doc = json.loads((Path(__file__).parents[2] / "openapi.json").read_text("utf-8"))
    # The CSV also takes the screen's follow-up filter, so the file matches the list (FR-QA5-166).
    wanted = {"/api/v1/fees/dues": DUES_PARAMS, "/api/v1/fees/dues.csv": DUES_PARAMS | {"followup"}}
    for path, expected in wanted.items():
        params = {p["name"] for p in doc["paths"][path]["get"].get("parameters", [])}
        assert params == expected, path
    schemas = doc["components"]["schemas"]
    assert set(schemas["DuesOut"]["properties"]) == DUES_FIELDS
    assert set(schemas["DuesRow"]["properties"]) == DUES_ROW_FIELDS

    for _ in range(3):
        F.account(school)
    who = school.people["accountant"]
    body = api.call(who, "GET", "/api/v1/fees/dues").json()
    assert set(body) == DUES_FIELDS
    rows = body["rows"]
    assert 3 <= len(rows) < load_config().limits.dues_max_rows
    assert all(set(r) == DUES_ROW_FIELDS for r in rows)
    csv = api.call(who, "GET", "/api/v1/fees/dues.csv")
    assert csv.status_code == 200
    data_lines = [line for line in csv.text.lstrip("﻿").splitlines()[1:] if line.strip()]
    assert len(data_lines) == len(rows)


def test_status_says_today_and_fy(school: Any, api: Any) -> None:
    res = api.call(school.people["office_staff"], "GET", "/api/v1/fees/status")
    assert res.status_code == 200
    body = res.json()
    assert body["enabled"] is True
    assert body["financial_year"] == financial_year(F.today())
    assert body["online_payments"] == "off"


def test_approvals_inbox_marks_mine(school: Any, api: Any) -> None:
    receipt = F.issue(school, F.account(school), role="accountant")
    api.call(
        school.people["accountant"],
        "POST",
        f"/api/v1/fees/receipts/{receipt.id}/cancellation",
        json={"reason_code": "other", "reason": "Checking the approvals inbox"},
        headers={"Idempotency-Key": uuid.uuid4().hex},
    )
    mine = api.call(school.people["accountant"], "GET", "/api/v1/fees/approvals").json()
    item = next(i for i in mine if i["receipt_id"] == str(receipt.id))
    assert item["mine"] is True
    assert item["can_decide"] is False
    theirs = api.call(school.people["principal"], "GET", "/api/v1/fees/approvals").json()
    item = next(i for i in theirs if i["receipt_id"] == str(receipt.id))
    assert item["mine"] is False
    assert item["can_decide"] is True


def test_FR_LIVE_012_the_approver_sees_what_is_decided(school: Any, api: Any) -> None:
    """The principal was asked to approve "Concession, Synthetica Divya Sri" with no amount, no
    percentage and no fee line."""
    setup = F.ensure_setup(school)
    account_id = F.account(school)
    for path, body in (
        (
            "concessions",
            {
                "concession_type": "merit",
                "basis": "percent",
                "value": "10.00",
                "targets": [{"instalment_no": 2, "head_id": str(setup.tui)}],
                "reason": "School topper last year",
            },
        ),
        (
            "adjustments",
            {
                "instalment_no": 1,
                "head_id": str(setup.tui),
                "amount": "-50.00",
                "reason_code": "correction",
                "reason": "Charged twice by mistake",
            },
        ),
    ):
        made = api.call(
            school.people["accountant"],
            "POST",
            f"/api/v1/fees/accounts/{account_id}/{path}",
            json=body,
            headers={"Idempotency-Key": uuid.uuid4().hex},
        )
        assert made.status_code == 201, made.text
    inbox = api.call(school.people["principal"], "GET", "/api/v1/fees/approvals").json()
    mine = {i["kind"]: i for i in inbox if i["account_id"] == str(account_id)}
    labels = {
        line["instalment_no"]: line["label"]
        for line in api.call(
            school.people["principal"], "GET", f"/api/v1/fees/accounts/{account_id}"
        ).json()["lines"]
    }
    assert (mine["concession"]["amount"], mine["concession"]["percent"]) == (None, "10.00")
    assert mine["concession"]["lines"] == [f"{labels[2]} · Tuition fee"]
    assert (mine["adjustment"]["amount"], mine["adjustment"]["percent"]) == ("-50.00", None)
    assert mine["adjustment"]["lines"] == [f"{labels[1]} · Tuition fee"]


MONEY_POSTS = (
    "/api/v1/fees/receipts",
    "/api/v1/fees/receipts/{receipt_id}/refunds",
    "/api/v1/fees/receipts/{receipt_id}/cancellation",
    "/api/v1/fees/accounts/{account_id}/concessions",
    "/api/v1/fees/accounts/{account_id}/adjustments",
    "/api/v1/fees/accounts/{account_id}/payment-intents",
)


@pytest.mark.parametrize("route", MONEY_POSTS)
def test_FR_FEE_010_money_posts_require_an_idempotency_key(
    school: Any, api: Any, route: str
) -> None:
    """Lead decision 2026-11-09 (audit YF, outside-area item): every POST that creates a money
    record needs ``Idempotency-Key`` (400 ``idempotency_key_required``), so a double submit
    never makes two receipts, refunds, requests or links. Nothing runs without it."""
    account_id = F.account(school)
    path = route.format(account_id=account_id, receipt_id=uuid.uuid4())
    res = api.call(school.people["accountant"], "POST", path, json={})
    assert res.status_code == 400, res.text
    assert res.json()["code"] == "idempotency_key_required"
