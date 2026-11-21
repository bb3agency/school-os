"""Fixtures for the WhatsApp messaging tests (R2-1C; ADR-0043; synthetic data only).

The shared synthetic world (tests/api/world.py): school A with one member per role (class
teacher scoped to 9A, teacher to class X) and school B for cross-school checks. Messaging is on
(tests/conftest.py) with the fake provider; ``M`` is tests/messaging/support.py.
"""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest

from app.messaging.providers.fake import STATE


def _load(name: str, path: Path) -> ModuleType:
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


TESTS = Path(__file__).resolve().parents[1]
SW = _load("sos_test_student_world", TESTS / "students" / "student_world.py")
D = _load("sos_test_documents_support", TESTS / "documents" / "support.py")
M = _load("sos_test_messaging_support", Path(__file__).with_name("support.py"))
W = SW.W
world = W.world
api = W.api


@pytest.fixture(autouse=True)
def _keyring() -> None:
    SW.configure_keyring()


@pytest.fixture
def fake_state() -> Iterator[object]:
    """The fake provider's record of calls, emptied around the test (templates survive in the
    shared schools: their rows were created already)."""
    STATE.sent.clear()
    STATE.failing.clear()
    STATE.forced.clear()
    yield STATE
    STATE.sent.clear()
    STATE.failing.clear()
    STATE.forced.clear()


# --- R2-3G sending: a school of its own (counts stay exact) ----------------------------------

F = _load("sos_test_fees_support", TESTS / "fees" / "support.py")
S = _load("sos_test_messaging_sends_support", Path(__file__).with_name("sends_support.py"))


@pytest.fixture(scope="session")
def send_school(world: object, admin_engine: object) -> object:
    """A separate synthetic school (structure of tests/api/world.py, fees on, WhatsApp connected
    with every template approved, a synthetic public origin for URL buttons) so broadcasts,
    caps and runs count only this suite's messages."""
    return S.make_school(admin_engine)


@pytest.fixture(autouse=True)
def _send_school_origin(request: pytest.FixtureRequest) -> Iterator[None]:
    """The synthetic public origin on for each test that uses ``send_school`` (its URL-button
    templates were created for it, ADR-0072), and off again after the test, so tests and modules
    that do not ask for it see ``SOS_PUBLIC_BASE_URL`` unset whatever ran before them."""
    if "send_school" not in request.fixturenames:
        yield
        return
    with S.public_origin():
        yield
