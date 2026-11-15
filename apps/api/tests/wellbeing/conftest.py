"""Fixtures for the student wellbeing referral register tests (ADR-0062). Synthetic data only."""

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


S = _load("sos_test_compliance_support", TESTS / "compliance" / "support.py")
X = _load("sos_test_compliance_wellbeing_support", TESTS / "compliance" / "wellbeing_support.py")
W = S.W
world = W.world
api = W.api


@pytest.fixture
def school(admin_engine: Engine, app_engine: Engine, platform_engine: Engine) -> Any:
    """A fresh school per test with one student in 9A and one mental health service."""
    S.D.memory_store()
    s = S.make_school(admin_engine)
    s.ids["student"] = X.SW.create(s, name="Synthetica Referral Kumar", section_key="section_9a")
    s.ids["service"] = X.service(admin_engine, s)
    return s
