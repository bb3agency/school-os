"""The perf checks themselves catch what they claim to catch, and the fixture is the size the
pilots expect (NFR-PERF-016..020). Synthetic data only."""

from __future__ import annotations

import sys
import uuid
from typing import Any

import pytest
from sqlalchemy import Engine, text

pytestmark = [pytest.mark.db, pytest.mark.perf, pytest.mark.timeout(900)]

QB = sys.modules["sos_test_perf_query_budget"]
L = sys.modules["sos_test_perf_large_school"]


def _plans() -> Any:
    import importlib.util
    from pathlib import Path

    name = "sos_test_perf_plans_module"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(
            name, Path(__file__).with_name("test_hot_path_plans.py")
        )
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def test_NFR_PERF_018_repeated_statements_are_an_n_plus_one(app_engine: Engine) -> None:
    with QB.counting(app_engine) as captured, app_engine.connect() as c:
        for i in range(QB.REPEAT_LIMIT + 1):
            c.execute(text("SELECT CAST(:i AS int)"), {"i": i})
    assert captured.total == QB.REPEAT_LIMIT + 1
    assert captured.repeats(), "one statement per row must be reported"
    with pytest.raises(AssertionError, match="N\\+1"):
        QB.assert_within(captured, 100, "loop")
    with QB.counting(app_engine) as few, app_engine.connect() as c:
        c.execute(text("SELECT 1"))
    QB.assert_within(few, 1, "one")
    with pytest.raises(AssertionError, match="budget"):
        QB.assert_within(few, 0, "none")


def test_NFR_PERF_019_plan_check_sees_a_missing_index(admin_engine: Engine) -> None:
    """With sequential scans priced out, a predicate no index serves still plans a Seq Scan:
    the signal test_hot_path_plans.py fails on."""
    plans = _plans()
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL enable_seqscan = off"))
        missing: Any = c.execute(
            text(
                "EXPLAIN (FORMAT JSON, VERBOSE) SELECT id FROM sis.attendance_marks "
                "WHERE source = 'import'"
            )
        ).scalar_one()
        indexed: Any = c.execute(
            text(
                "EXPLAIN (FORMAT JSON, VERBOSE) SELECT id FROM sis.attendance_marks "
                "WHERE tenant_id = CAST(:t AS uuid) AND student_id = CAST(:s AS uuid)"
            ),
            {"t": str(uuid.uuid4()), "s": str(uuid.uuid4())},
        ).scalar_one()
    assert [t for t, _ in plans.seq_scans(missing)] == ["sis.attendance_marks"]
    assert plans.seq_scans(indexed) == []


def test_NFR_PERF_016_large_school_size(large: Any) -> None:
    counts = large.counts
    assert counts["students"] == L.LARGE.students
    assert len(large.sections) == 60 * L.LARGE.years
    assert counts["attendance_marks"] > 1_000_000
    assert counts["exam_marks"] > 100_000
    assert counts["fin_student_fee_accounts"] == L.LARGE.students
    assert counts["fin_ledger_entries"] >= 4 * L.LARGE.students
    assert counts["fin_receipts"] == L.RECEIPTS
    assert counts["dq_findings"] > 1000
    assert counts["certificates"] > 500
    assert counts["documents"] == 1500
    assert len(large.probe_students) == L.PROBE_STUDENTS
