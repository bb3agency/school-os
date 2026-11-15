"""Fixtures for the holistic progress card tests (ADR-0066). Synthetic data only."""

from __future__ import annotations

import importlib.util
import sys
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


H = _load("sos_test_hpc_support", Path(__file__).with_name("support.py"))
S = H.insights_support()
W = S.W
world = W.world
api = W.api


@pytest.fixture(autouse=True)
def installed() -> Any:
    return S.install()


@pytest.fixture
def school(admin_engine: Engine, app_engine: Engine, platform_engine: Engine) -> Any:
    """A fresh school per test with holistic progress cards switched on."""
    return H.hpc_school(admin_engine)
