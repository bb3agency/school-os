"""Latency of the hot screens on the large school, for docs/perf/large-school.md (NFR-PERF-021).

Opt-in: runs only with ``SOS_PERF_REPORT=1`` (it measures, it does not judge: wall-clock time
depends on the machine, so nothing here is asserted). Each hot path is called ``ROUNDS`` times
in process through the API (TestClient, real PostgreSQL in a testcontainer, no network hop),
after one warm-up call; the p50 and p95 per path are printed as a markdown table to copy into
the report by hand. Synthetic data only.

    SOS_PERF_REPORT=1 uv run pytest apps/api/tests/perf/test_latency_report.py -s -p no:logging

``SOS_PERF_REPORT_FILE=<path>`` also writes the table as markdown to that file (the nightly job
uploads it as an artifact; NFR-PERF-027).
"""

from __future__ import annotations

import os
import statistics
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from app.core import ratelimit

pytestmark = [
    pytest.mark.db,
    pytest.mark.perf,
    pytest.mark.timeout(900),
    pytest.mark.skipif(
        os.environ.get("SOS_PERF_REPORT") != "1", reason="latency report: SOS_PERF_REPORT=1"
    ),
]

HP = sys.modules["sos_test_perf_hot_paths"]
ROUNDS = 30


def _fresh_budgets() -> None:
    """Each call is timed with full rate-limit budgets, like a fresh minute: the warm-up and
    ``ROUNDS`` calls of one parent link are 31 calls in a few seconds, over the handle's own
    budget of 30 a minute (``public_token``), which answered 429 every night (FR-QA5-137). The
    limiter itself is proven by tests/core/test_ratelimit.py; here it would only measure itself."""
    limiter = ratelimit.get_rate_limiter()
    if isinstance(limiter.store, ratelimit.InMemoryRateLimitStore):
        limiter.store.reset()
    limiter.fallback.reset()


def test_NFR_PERF_021_latency_report(large: Any, api: Any) -> None:
    lines = [
        "| Screen | Request | Statements | p50 ms | p95 ms |",
        "|---|---|---|---|---|",
    ]
    for hp in HP.HOT_PATHS:
        _fresh_budgets()
        HP.call(api, large, hp)
        timings = []
        for _ in range(ROUNDS):
            _fresh_budgets()  # outside the timing
            start = time.perf_counter()
            res = HP.call(api, large, hp)
            timings.append((time.perf_counter() - start) * 1000)
            assert res.status_code < 300, (hp.key, res.status_code)
        p50 = statistics.median(timings)
        p95 = statistics.quantiles(timings, n=20)[18]
        path = hp.path(large).split("?")[0]
        lines.append(
            f"| {hp.screen} | `{hp.method} {path}` | {hp.budget} | {p50:.0f} | {p95:.0f} |"
        )
    print("\nLATENCY REPORT\n" + "\n".join(lines))  # noqa: T201 (report)
    print("\nFIXTURE " + repr(large.counts))  # noqa: T201 (report)
    out = os.environ.get("SOS_PERF_REPORT_FILE", "")
    if out:
        target = Path(out)
        target.parent.mkdir(parents=True, exist_ok=True)
        body = "\n".join(lines)
        target.write_text(
            f"# Latency report (synthetic large school)\n\n{body}\n\nFixture: {large.counts!r}\n",
            encoding="utf-8",
        )
