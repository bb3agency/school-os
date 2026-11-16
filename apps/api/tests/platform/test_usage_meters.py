"""Usage meters: student, document and storage counts (ADR-0076; FR-PLT-070..073).

The counts are taken in the school's own ``tenant_session`` (RLS applies) by
``platform/usage.py`` and nothing else; only numbers leave. A dedicated host sends the same
counts in its heartbeat, and the signed answer carries them back, measured against the plan's
limits, for the school's own Plan and billing page.
"""

from __future__ import annotations

import ast
import re
import uuid
from collections.abc import Callable
from decimal import Decimal
from typing import Any

import pytest

from app.core.db import platform_session
from app.platform import heartbeat_apply, heartbeat_client, meters, tenant_api, usage
from app.platform import repository as repo
from app.platform.common import today_ist

from .test_boundaries import FINDINGS, PLATFORM_DIR, SQL_ALLOWED, TENANT_SESSION_FILES
from .test_heartbeat_answer import _beat, _host, _school

# ADR-0076 §2: the exact tenant-side relations the usage meters may name, and nothing else.
ADR_0076_USAGE_RELATIONS = frozenset(
    {
        "audit.events",  # distinct active users that day (ADR-0020)
        "kb.queries",  # questions and billable AI answers that day (ADR-0020 B2)
        "sis.students",  # active students (status only)
        "kb.documents",  # active documents (status only)
        "kb.document_versions",  # stored bytes (size_bytes and status only)
        # ADR-0076 amendment of 2026-11-16 (FR-PLT-074..079): generated files in stored bytes
        "ops.export_files",  # export, pre-check and print-job files (size_bytes only)
        "ops.exports",  # ... until the export's files are purged (files_deleted_at only)
        "ops.tenant_exports",  # the full data export archive until it is purged
    }
)

# ADR-0076 §3: the only columns the holdings query may read.
ADR_0076_HOLDINGS_COLUMNS = frozenset({"tenant_id", "status"})

# ADR-0076 §3 as amended: the only columns the stored-bytes query may read, per alias.
ADR_0076_STORED_BYTES_COLUMNS = {
    "v": frozenset({"tenant_id", "document_id", "status", "size_bytes"}),
    "d": frozenset({"tenant_id", "id", "purpose"}),
    "f": frozenset({"tenant_id", "export_id", "size_bytes"}),
    "e": frozenset({"tenant_id", "id", "files_deleted_at"}),
    "x": frozenset({"tenant_id", "size_bytes", "files_deleted_at"}),
}


def test_FR_PLT_070_usage_meters_name_exactly_the_adr_0076_relations() -> None:
    named = {rel for path, rel in FINDINGS.sql_relations if path == "usage.py"}
    assert named == ADR_0076_USAGE_RELATIONS
    pinned = {rel for path, rel in SQL_ALLOWED if path == "usage.py"}
    assert pinned == ADR_0076_USAGE_RELATIONS
    # No other platform file names a student or document relation.
    others = {
        (path, rel)
        for path, rel in FINDINGS.sql_relations
        if path != "usage.py" and rel.startswith(("sis.", "kb."))
    }
    assert others == set()
    assert "usage.py" in TENANT_SESSION_FILES


def test_FR_PLT_070_holdings_query_reads_counts_only() -> None:
    sql = str(usage._HOLDINGS_SQL)
    columns = set(re.findall(r"\b(?:st|d)\.([a-z_]+)\b", sql))
    assert columns == ADR_0076_HOLDINGS_COLUMNS
    # Aggregates only: every selected value is a count.
    assert "SELECT *" not in sql.upper()
    selected = re.findall(r"\(SELECT ([a-z]+)\(", sql)
    assert sorted(selected) == ["count", "count"]


def test_FR_PLT_074_stored_bytes_query_reads_sizes_only() -> None:
    """Sums of recorded sizes only: no key, name, title or student column is read."""
    sql = str(usage._STORED_BYTES_SQL)
    for alias, allowed in ADR_0076_STORED_BYTES_COLUMNS.items():
        assert set(re.findall(rf"\b{alias}\.([a-z_]+)\b", sql)) == allowed, alias
    assert "SELECT *" not in sql.upper()
    assert "object_key" not in sql
    assert re.findall(r"\(SELECT ([a-z]+)\(", sql) == ["coalesce"] * 4
    assert sql.count("sum(") == 4
    # Every subquery is bound to the school (RLS applies as well).
    assert sql.count("tenant_id = :t") == 4


def test_FR_PLT_070_no_definer_function_or_policy_was_added_for_the_meters() -> None:
    """ADR-0076 §1: the meters use the pinned tenant_session path, not a definer function."""
    source = (PLATFORM_DIR / "usage.py").read_text("utf-8")
    tree = ast.parse(source)
    texts = [
        n.args[0].value
        for n in ast.walk(tree)
        if isinstance(n, ast.Call)
        and getattr(n.func, "id", getattr(n.func, "attr", None)) == "text"
        and n.args
        and isinstance(n.args[0], ast.Constant)
        and isinstance(n.args[0].value, str)
    ]
    assert texts, "the scan found the usage SQL"
    assert not [t for t in texts if "tenant_usage_summary" in t or "SECURITY" in t.upper()]


# --- meters against plan limits (FR-PLT-072) ---------------------------------------------------


def _row(**kw: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "usage_date": "2026-11-15",
        "staff_users": 7,
        "students_active": 450,
        "documents": 12,
        "storage_bytes": 2_500_000_000,
        "ai_tokens": 0,
        "ai_cost_inr": Decimal("0"),
    }
    base.update(kw)
    return base


def test_FR_PLT_072_meters_measure_counts_against_plan_limits() -> None:
    out = {
        m.metric: m
        for m in meters.against_limits({"students": 500, "storage_gb": 10, "documents": 0}, _row())
    }
    assert set(out) == set(meters.USAGE_FOR_LIMIT)
    assert (out["students"].used, out["students"].limit, out["students"].percent) == (
        Decimal(450),
        Decimal(500),
        90,
    )
    assert (out["storage_gb"].used, out["storage_gb"].percent) == (Decimal("2.50"), 25)
    # 0 or a missing limit means "no limit": the count is still shown.
    assert (out["documents"].used, out["documents"].percent) == (Decimal(12), None)
    assert (out["staff_users"].limit, out["staff_users"].percent) == (None, None)


def test_FR_PLT_072_meters_without_a_usage_row_are_zero() -> None:
    out = meters.against_limits({"students": 100}, None)
    assert {m.metric: m.used for m in out}["students"] == Decimal(0)


def test_FR_PLT_072_meter_fields_carry_no_personal_data() -> None:
    names = set(meters.UsageMeter.model_json_schema()["properties"])
    assert names == {"metric", "used", "limit", "percent"}


@pytest.mark.db
def test_FR_PLT_071_dedicated_answer_carries_the_heartbeat_counts_against_limits(
    api: Any, owner: Any, make_plan: Callable[..., uuid.UUID]
) -> None:
    """A dedicated host's heartbeat counts come back in the signed answer's billing summary,
    measured against the plan's limits, so the school's own page shows them (ADR-0076 §4)."""

    school = _school(api, owner, make_plan)
    res, nonce = _beat(api, school)

    answer = heartbeat_client.verify_answer(
        _host(school), res.headers, res.content, request_nonce=nonce
    )
    summary = answer.billing
    assert summary is not None
    assert summary.usage_date is not None
    shown = {m.metric: m for m in summary.usage}
    # The heartbeat (tests/platform/test_heartbeat.py _payload) reported these counts.
    assert shown["students"].used == Decimal(120)
    assert shown["documents"].used == Decimal(4)
    assert shown["storage_gb"].used == Decimal("0.00")
    assert shown["staff_users"].used == Decimal(7)


@pytest.mark.db
def test_FR_PLT_071_dedicated_school_page_shows_its_counts(
    api: Any, owner: Any, make_plan: Callable[..., uuid.UUID], monkeypatch: pytest.MonkeyPatch
) -> None:
    """GET /tenant/billing on a dedicated host shows the counts of the last verified answer."""

    school = _school(api, owner, make_plan)
    with platform_session() as s:  # what an earlier heartbeat of this host reported
        repo.upsert_usage(
            s,
            {
                "tenant_id": uuid.UUID(school["tenant_id"]),
                "usage_date": today_ist(),
                "source": "heartbeat",
                "active_users": 3,
                "staff_users": 7,
                "students_active": 120,
                "storage_bytes": 10_000,
                "documents": 4,
                "ai_queries": 0,
                "ai_answers": 0,
                "ai_input_tokens": 0,
                "ai_output_tokens": 0,
                "ai_cost_usd": Decimal("0"),
                "ai_cost_inr": Decimal("0"),
            },
        )
    store = heartbeat_apply.InMemoryBillingSummaryStore()
    monkeypatch.setattr(heartbeat_apply, "get_billing_store", lambda: store)
    host = _host(school)
    assert heartbeat_client.send(host, client=api.client, include_usage=False)["answer"] == (
        "verified"
    )
    monkeypatch.setattr(tenant_api, "get_settings", lambda: host)
    shown = tenant_api._dedicated_billing()
    assert shown is not None
    assert shown.usage_date is not None
    assert {m.metric: m.used for m in shown.usage}["students"] == Decimal(120)


def test_FR_PLT_073_what_each_count_means() -> None:
    """D94: active students by record status; active documents; every stored, non-quarantined
    version's recorded size (the database behaviour is in test_flags_usage.py L-09)."""
    sql = " ".join(str(usage._HOLDINGS_SQL).split())
    assert "st.status = 'active'" in sql
    assert "d.status = 'active'" in sql
    stored = " ".join(str(usage._STORED_BYTES_SQL).split())
    assert stored.count("v.status <> 'quarantined'") == 2
    assert "enrollments" not in sql
    assert "academic_years" not in sql
