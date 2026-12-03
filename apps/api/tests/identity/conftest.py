"""Fixtures of the accounts and sign-in tests (ADR-0080): see ``auth_support.py``.

``W`` (tests/api/world.py) and ``A`` (auth_support.py) are in ``sys.modules`` under
``sos_test_api_world`` and ``sos_test_auth_support`` (tests are not importable packages here).
"""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from sqlalchemy import Engine

TESTS = Path(__file__).resolve().parents[1]


def _load(name: str, path: Path) -> ModuleType:
    module = sys.modules.get(name)
    if module is None:
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return module


W = _load("sos_test_api_world", TESTS / "api" / "world.py")
A = _load("sos_test_auth_support", TESTS / "identity" / "auth_support.py")
P = _load("sos_test_people_support", TESTS / "identity" / "people_support.py")


@pytest.fixture(scope="session")
def auth_app() -> Any:
    """One real app for every sign-in test: real guards, verifiers and tokens."""
    from app.main import create_app

    return create_app()


@pytest.fixture
def make_bff(
    auth_app: Any, app_engine: Engine, platform_engine: Engine, auth_engine: Engine
) -> Iterator[Any]:
    """``make_bff()``: the web server, for a browser at a new address each time."""
    from app.authz.kv import InMemoryKV, set_kv_store

    del app_engine, platform_engine, auth_engine
    set_kv_store(InMemoryKV())
    yield lambda address=None: A.Bff(auth_app, address or A.new_address())
    set_kv_store(None)


@pytest.fixture
def bff(make_bff: Any) -> Any:
    return make_bff()


@pytest.fixture
def school(app_engine: Engine, platform_engine: Engine) -> Any:
    """The id of a fresh active school with its system roles."""
    del app_engine, platform_engine
    return W.provision_school()
