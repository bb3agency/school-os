"""Query plans of the hot screens on the large school (NFR-PERF-019, NFR-PERF-020).

Every SELECT a hot path sends (hot_paths.py) is captured with its parameters and planned again
with ``EXPLAIN (FORMAT JSON)`` in a tenant session of the same school (RLS adds
``tenant_id = core.current_tenant()`` exactly as in the request). No plan may read a large tenant
table (:data:`LARGE_TABLES`) with a sequential scan: with a second school in the tables and
statistics fresh (``ANALYZE`` after the build), each must be reached through a tenant-leading
index. Plans depend on the data and statistics, not on the machine, so this is asserted.
Synthetic data only.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import Engine

from app.core.db import tenant_session

pytestmark = [pytest.mark.db, pytest.mark.perf, pytest.mark.timeout(900)]

QB = sys.modules["sos_test_perf_query_budget"]
HP = sys.modules["sos_test_perf_hot_paths"]

# Tables that grow with the school (tens of thousands of rows to millions on the large school).
LARGE_TABLES = frozenset(
    {
        "students",
        "student_profiles",
        "enrollments",
        "attribute_values",
        "guardians",
        "attendance_marks",
        "exam_marks",
        "exam_mark_history",
        "dq_findings",
        "certificates",
        "documents",
        "document_versions",
        "student_fee_accounts",
        "ledger_entries",
        "receipts",
        "receipt_allocations",
        "events",
    }
)


# A sequential scan on a table this big is a missing index whatever the planner's estimate.
BIG_ROWS = 50_000


def _nodes(plan: dict[str, Any]) -> Iterator[dict[str, Any]]:
    yield plan
    for child in plan.get("Plans", []):
        yield from _nodes(child)


def seq_scans(plan_json: Any) -> list[tuple[str, float]]:
    """(``schema.table``, estimated rows) of every sequential scan on a large table."""
    doc = plan_json if isinstance(plan_json, list) else json.loads(plan_json)
    return [
        (f"{n.get('Schema', '?')}.{n['Relation Name']}", float(n.get("Plan Rows", 0)))
        for n in _nodes(doc[0]["Plan"])
        if n.get("Node Type") == "Seq Scan" and n.get("Relation Name") in LARGE_TABLES
    ]


def _selects(captured: Any) -> list[tuple[str, Any]]:
    out = []
    for sql, params in captured.statements:
        head = sql.lstrip()[:6].upper()
        if head in ("SELECT", "WITH  ", "WITH\n") or sql.lstrip().upper().startswith("WITH "):
            if "set_config(" in sql:
                continue
            out.append((sql, params))
    return out


@pytest.mark.parametrize("hp", HP.HOT_PATHS, ids=lambda hp: hp.key)
def test_NFR_PERF_019_hot_path_plans_use_indexes(
    hp: Any, large: Any, api: Any, app_engine: Engine
) -> None:
    HP.call(api, large, hp)  # warm (first-call lookups are planned too, in the second call)
    with QB.counting(app_engine) as captured:
        res = HP.call(api, large, hp)
    assert res.status_code < 300, (hp.key, res.status_code)
    person = large.people[hp.who]
    problems: list[str] = []
    with tenant_session(large.tenant_id, person.user_id) as db:
        conn = db.connection()
        for sql, params in _selects(captured):
            short = " ".join(sql.split())[:240]
            plan = conn.exec_driver_sql("EXPLAIN (FORMAT JSON, VERBOSE) " + sql, params)
            for table, _rows in seq_scans(plan.scalar_one()):
                size: float = conn.exec_driver_sql(
                    "SELECT reltuples FROM pg_class WHERE oid = CAST(%(t)s AS regclass)",
                    {"t": table},
                ).scalar_one()
                if size >= BIG_ROWS:
                    problems.append(f"seq scan on {table} ({size:.0f} rows) <- {short}")
            # Small tables are read sequentially when that is cheaper; they must still have an
            # index the plan can take once they grow (no seq scan left with seq scans priced out).
            conn.exec_driver_sql("SET LOCAL enable_seqscan = off")
            forced = conn.exec_driver_sql("EXPLAIN (FORMAT JSON, VERBOSE) " + sql, params)
            conn.exec_driver_sql("SET LOCAL enable_seqscan = on")
            for table, _rows in seq_scans(forced.scalar_one()):
                problems.append(f"no usable index on {table} <- {short}")
    assert not problems, f"{hp.key}:\n" + "\n".join(problems)
