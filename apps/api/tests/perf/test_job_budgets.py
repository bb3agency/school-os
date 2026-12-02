"""Work that runs once per family or once per school, on the large school (NFR-PERF-036..037).

A notice to 2,500 families is 2,500 sends, and each is checked again just before it goes out
(FR-MSG-120..125); ``python -m app.release check`` asks every school of the platform. Both are
measured per item: the statements one message or one school costs (counted like the hot screens,
test_query_budgets.py), and the plans of one message's statements, where a read of the school's
whole history per message would turn a minute into an hour. Synthetic data only.
"""

from __future__ import annotations

import io
import json
import sys
import uuid
from collections import Counter
from collections.abc import Iterator
from typing import Any

import pytest
from pydantic import SecretStr
from sqlalchemy import Engine, text

from app import release
from app.core.config import DeploymentMode, Environment, KeyWrapperKind, Settings
from app.core.db import tenant_session
from app.messaging.providers.fake import STATE
from app.messaging.sends import service as sends

pytestmark = [pytest.mark.db, pytest.mark.perf, pytest.mark.timeout(900)]

QB = sys.modules["sos_test_perf_query_budget"]
L = sys.modules["sos_test_perf_large_school"]
S, W = L.S, L.W

# Statements of one message (claim, re-check, deliver), a few above the measurement of 2026-12-02.
NOTICE_STATEMENTS = 54
REMINDER_STATEMENTS = 80
# Asking who gets a notice, and queueing it, per family. Queueing 2,500 takes longer than a
# browser waits: these two must go down, never up (listed in the wave R1 report).
PREVIEW_STATEMENTS = 4
CONFIRM_STATEMENTS = 21
CHECKED_SCHOOL_STATEMENTS = 12
# Rows one message's statement may read from a table of the school's history: the daily cap
# counts the messages of the last days (one notice to every family here), never all of them.
RECENT_ROWS = 3_000
HISTORY = frozenset({"messages", "inbound_events", "optins", "guardians", "student_guardians"})


@pytest.fixture
def origin(large: Any, admin_engine: Engine) -> Iterator[None]:
    """The parent origin on; what a test leaves queued is not sent by the next one."""
    STATE.sent.clear()
    with S.public_origin():
        yield
    STATE.sent.clear()
    with admin_engine.begin() as c:
        c.execute(
            text(
                "UPDATE msg.messages SET status = 'skipped', skip_reason = 'too_late' "
                "WHERE tenant_id = :t AND status = 'queued'"
            ),
            {"t": large.tenant_id},
        )


def _send(large: Any, engine: Engine) -> tuple[Any, int]:
    """One sender run at 11:00 today: the statements it sent and how many messages went out."""
    with QB.counting(engine) as captured:
        totals = sends.send_due(large.tenant_id, now=S.at(11))
    assert set(totals) == {"sent"}, totals
    return captured, totals["sent"]


def _reads(plan: dict[str, Any]) -> Iterator[tuple[str, float]]:
    """(table, rows the node reads) of every history table in the plan."""
    if plan.get("Relation Name") in HISTORY:
        rows = float(plan["Actual Rows"]) + float(plan.get("Rows Removed by Filter", 0))
        yield plan["Relation Name"], rows * float(plan["Actual Loops"])
    for child in plan.get("Plans", []):
        yield from _reads(child)


def _whole_history_reads(large: Any, captured: Any) -> list[str]:
    """SELECTs of the run that read more than ``RECENT_ROWS`` rows of a history table."""
    problems: list[str] = []
    distinct = {" ".join(sql.split()): (sql, params) for sql, params in captured.statements}
    with tenant_session(large.tenant_id, large.people["owner"].user_id) as db:
        conn = db.connection()
        for short, (sql, params) in distinct.items():
            if not short.startswith("SELECT") or any(
                x in short for x in (" FOR ", "set_config", "advisory")
            ):
                continue
            doc: Any = conn.exec_driver_sql(
                "EXPLAIN (ANALYZE, FORMAT JSON, TIMING OFF) " + sql, params
            ).scalar_one()
            doc = doc if isinstance(doc, list) else json.loads(doc)
            problems += [
                f"{rows:.0f} rows of {table} <- {short[:300]}"
                for table, rows in _reads(doc[0]["Plan"])
                if rows > RECENT_ROWS
            ]
    return problems


def test_NFR_PERF_036_a_notice_to_every_family_costs_the_same_per_message(
    large: Any, api: Any, app_engine: Engine, origin: None
) -> None:
    notice = S.notice(large)
    sender = large.people["office_admin"]
    sections = [str(i) for (label, _, _), i in large.sections.items() if label == L.YEARS[-1][0]]
    path = f"/api/v1/notices/{notice}/broadcasts"
    with QB.counting(app_engine) as asked:
        preview = api.call(sender, "POST", f"{path}/preview", json={"section_ids": sections})
    assert preview.status_code == 200, preview.text
    assert preview.json()["recipients"] == len(large.guardians)
    with QB.counting(app_engine) as queued:
        confirmed = api.call(
            sender,
            "POST",
            path,
            json={"section_ids": sections, "preview_token": preview.json()["preview_token"]},
            headers={"Idempotency-Key": str(uuid.uuid4())},
        )
    assert confirmed.status_code == 202, confirmed.text

    families = len(large.guardians)
    assert asked.total / families <= PREVIEW_STATEMENTS, asked.total
    assert queued.total / families <= CONFIRM_STATEMENTS, queued.total
    # The same cost with nobody reached yet and with hundreds already sent today.
    first, sent = _send(large, app_engine)
    again, sent_again = _send(large, app_engine)
    assert sent == sent_again == 300  # config.yaml sending.batch_per_run
    for captured in (first, again):
        per_message = captured.total / sent
        assert per_message <= NOTICE_STATEMENTS, (
            per_message,
            Counter(" ".join(s.split())[:120] for s, _ in captured.statements).most_common(30),
        )
    assert not (problems := _whole_history_reads(large, again)), "\n".join(problems)


def test_NFR_PERF_036_a_fee_reminder_is_checked_against_todays_dues_at_a_fixed_cost(
    large: Any, api: Any, app_engine: Engine, origin: None
) -> None:
    principal = large.people["principal"]
    chosen = {"account_ids": [str(a) for a in large.accounts]}
    preview = api.call(principal, "POST", "/api/v1/fees/reminders/preview", json=chosen)
    assert preview.status_code == 200, preview.text
    confirmed = api.call(
        principal,
        "POST",
        "/api/v1/fees/reminders",
        json={**chosen, "preview_token": preview.json()["preview_token"]},
        headers={"Idempotency-Key": str(uuid.uuid4())},
    )
    assert confirmed.status_code == 202, confirmed.text
    captured, sent = _send(large, app_engine)
    assert sent == preview.json()["recipients"] > 20
    assert captured.total / sent <= REMINDER_STATEMENTS
    assert not (problems := _whole_history_reads(large, captured)), "\n".join(problems)


def test_NFR_PERF_037_a_release_check_asks_each_school_a_few_questions(
    large: Any, test_database: Any, app_engine: Engine
) -> None:
    """FR-REL-001: adding schools adds the same few statements each."""
    settings = Settings(
        env=Environment.CI,
        deployment_mode=DeploymentMode.SHARED,
        key_wrapper=KeyWrapperKind.LOCAL_DEV,
        local_dev_master_key=SecretStr("synthetic-ci-master-key-0123456789abcdef"),
        migrator_database_url=SecretStr(test_database.migrator_url),
    )

    def check() -> int:
        out = io.StringIO()
        with QB.counting(app_engine) as captured:
            code = release.run(apply=False, settings=settings, out=out)
        assert code in (release.EXIT_OK, release.EXIT_TO_DO), out.getvalue()
        return int(captured.total)

    before = check()
    added = 10
    for _ in range(added):
        W.provision_school()
    assert (check() - before) / added <= CHECKED_SCHOOL_STATEMENTS
