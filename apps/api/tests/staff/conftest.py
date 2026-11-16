"""Fixtures for the staff register tests (ADR-0067). Synthetic data only (invariant 11)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from sqlalchemy import Engine

TESTS = Path(__file__).resolve().parents[1]


def _load(name: str, path: Path) -> ModuleType:
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


C = _load("sos_test_compliance_support", TESTS / "compliance" / "support.py")
X = _load("sos_test_staff_support", TESTS / "staff" / "support.py")
W = C.W
world = W.world
api = W.api


@pytest.fixture
def school(admin_engine: Engine, app_engine: Engine, platform_engine: Engine) -> Any:
    """A fresh school per test (one member per system role) with the staff register on."""
    C.D.memory_store()
    s = C.make_school(admin_engine)
    X.set_enabled(admin_engine, s.tenant_id, True)
    return s
