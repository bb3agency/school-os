"""Statement budgets of the hot screens on the large school (NFR-PERF-017, NFR-PERF-018).

Each hot path (hot_paths.py) is called once to warm caches (permission catalogue, config,
settings), then counted: the request must answer 2xx, stay within its statement budget and
send no statement more than ``REPEAT_LIMIT`` times (an N+1: one query per student, mark or
row). The counts do not depend on the machine, so they are asserted; wall-clock time is not
(docs/perf/large-school.md has the measured p50/p95). Synthetic data only.
"""

from __future__ import annotations

import sys
from typing import Any

import pytest
from sqlalchemy import Engine

pytestmark = [pytest.mark.db, pytest.mark.perf, pytest.mark.timeout(900)]

QB = sys.modules["sos_test_perf_query_budget"]
HP = sys.modules["sos_test_perf_hot_paths"]


@pytest.mark.parametrize("hp", HP.HOT_PATHS, ids=lambda hp: hp.key)
def test_NFR_PERF_017_hot_path_statement_budget(
    hp: Any, large: Any, api: Any, app_engine: Engine
) -> None:
    warm = HP.call(api, large, hp)
    assert warm.status_code < 300, (hp.key, warm.status_code, warm.text[:300])
    with QB.counting(app_engine) as captured:
        res = HP.call(api, large, hp)
    assert res.status_code < 300, (hp.key, res.status_code, res.text[:300])
    QB.assert_within(captured, hp.budget, hp.key, repeat_limit=hp.repeat_limit)


def test_FR_CERT_014_issuing_a_certificate_is_a_budgeted_write() -> None:
    """Issuing (NFR-PERF-002, a write) is measured like the hot screens: the statement budget
    above runs it on the large school, and the latency report prints its p50/p95."""
    issue = next(hp for hp in HP.HOT_PATHS if hp.key == "certificate_issue")
    assert issue.method == "POST"
    assert issue.body is not None
    assert issue.body(None)["certificate_type"] == "bonafide"  # issues at once, no approval
    assert issue.budget <= 60
    assert issue.repeat_limit == 8  # four audit events, never a loop over rows
