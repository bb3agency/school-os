"""Fixtures for the large-school performance suites (NFR-PERF-016..025): the synthetic large
school and a noise school (built once per session by large_school.py) and an API client.
Synthetic data only."""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from sqlalchemy import Engine


def _load(name: str, path: Path) -> ModuleType:
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


_HERE = Path(__file__).resolve().parent
L = _load("sos_test_perf_large_school", _HERE / "large_school.py")
QB = _load("sos_test_perf_query_budget", _HERE / "query_budget.py")
HP = _load("sos_test_perf_hot_paths", _HERE / "hot_paths.py")
W = L.W


@pytest.fixture(scope="session")
def large(admin_engine: Engine, app_engine: Engine, platform_engine: Engine) -> Any:
    """The large school (2,500 students, 3 years) plus a noise school sharing the tables."""
    school = L.build(admin_engine, L.LARGE)
    L.build(admin_engine, L.NOISE)
    L.analyze(admin_engine)
    return school


@pytest.fixture
def api(app_engine: Engine, platform_engine: Engine) -> Iterator[Any]:
    L.F.install()
    yield from W.make_client()
