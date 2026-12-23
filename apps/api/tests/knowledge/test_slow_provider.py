"""A model that answers slowly (but inside its own timeout) must not cost the person the answer
(FR-DDA-463). ``sos_app`` is ended by the database when a transaction sits idle
(``idle_in_transaction_session_timeout``, 30 s), while the model may take 60 s; the test
shortens the database limit to 1 s and makes the fake model take longer. Synthetic data."""

from __future__ import annotations

import importlib.util
import sys
import time
from collections.abc import Iterator, Mapping
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.core.db import get_engine
from app.knowledge import composition
from app.knowledge.gateway.fake import FakeTransport
from app.knowledge.gateway.transport import MessagesRequest

pytestmark = pytest.mark.db


def _load(name: str, path: Path) -> ModuleType:
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


K = _load("sos_test_ask_support", Path(__file__).with_name("ask_support.py"))
world = K.W.world
api = K.W.api
SPORTS = "Sports day will be held on 28/11/2026 on the school ground. All classes take part."
PAUSE_S = 1.5


class SlowTransport(FakeTransport):
    """Every model call takes longer than the (shortened) idle limit of the database."""

    def send(self, request: MessagesRequest) -> Mapping[str, Any]:
        time.sleep(PAUSE_S)
        return super().send(request)


def _idle_limit(admin: Engine, value: str) -> None:
    with admin.begin() as c:
        c.execute(text(f"ALTER ROLE sos_app SET idle_in_transaction_session_timeout = '{value}'"))
    get_engine("app").dispose()  # a role setting applies to new connections


@pytest.fixture
def short_idle_limit(admin_engine: Engine) -> Iterator[None]:
    _idle_limit(admin_engine, "1s")
    try:
        yield
    finally:
        _idle_limit(admin_engine, "30s")


def test_FR_DDA_463_a_slow_model_still_gives_its_answer(
    world: Any, api: Any, admin_engine: Engine, request: pytest.FixtureRequest
) -> None:
    K.install_runtime()
    K.text_document(
        admin_engine,
        world.a,
        SPORTS,
        title="Sports day",
        acl=[("role", "office_staff")],
    )
    K.enable_ai(admin_engine, world.a.tenant_id)
    K.install_runtime(transport=SlowTransport(record=True))
    request.getfixturevalue("short_idle_limit")
    try:
        res, events = K.ask(api, world.person("office_staff"), "When is sports day?")
        assert res.status_code == 200, res.text
        assert events[-1][0] == "done"
        assert events[-1][1]["status"] == "answered", [e for e in events if e[0] != "delta"]
    finally:
        composition.set_runtime(None)


def test_FR_DDA_464_a_document_is_indexed_although_embedding_it_takes_long(
    world: Any,
    admin_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    """The real Vertex provider takes one text per request, so a long document is many requests
    in a row. The pipeline must not hold a transaction open across them."""
    runtime, _ = K.install_runtime()
    provider = runtime.embedder._provider
    real = provider.embed

    def slow(texts: Any, input_type: Any) -> Any:
        time.sleep(PAUSE_S)
        return real(texts, input_type)

    monkeypatch.setattr(provider, "embed", slow)
    request.getfixturevalue("short_idle_limit")
    try:
        K.text_document(admin_engine, world.a, "Synthetic timetable of the library. " * 20)
    finally:
        composition.set_runtime(None)


def test_FR_DDA_542_FR_DDA_463_a_slow_model_still_saves_a_typed_memory_item(
    world: Any, api: Any, admin_engine: Engine, request: pytest.FixtureRequest
) -> None:
    """Saving and editing a memory item call the model inside the request's transaction too."""
    K.enable_ai(admin_engine, world.a.tenant_id)
    K.install_runtime(transport=SlowTransport(record=True))
    who = world.person("office_staff")
    request.getfixturevalue("short_idle_limit")
    try:
        added = api.call(
            who, "POST", "/api/v1/knowledge/memories", json={"text": "Keep answers short."}
        )
        assert added.status_code == 201, added.text
        item = added.json()
        edited = api.call(
            who,
            "PATCH",
            f"/api/v1/knowledge/memories/{item['id']}",
            json={"text": "Keep answers very short."},
            headers={"If-Match": f'W/"{item["version"]}"'},
        )
        assert edited.status_code == 200, edited.text
    finally:
        composition.set_runtime(None)
